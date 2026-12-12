from contextlib import asynccontextmanager
import asyncio
from pathlib import Path
from urllib.parse import urlsplit
import hmac
import time
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from app.config import settings
from app.db import (
    init_db, save_consent, read_consent, delete_consent, log_event,
    recent_events, mark_update_processed, unmark_update_processed, connect,
    record_group_activity, get_group_daily_stats, save_bot_feedback, feedback_summary,
    get_group_settings, remember_group_member, get_seen_group_members,
    init_moderation_db, set_lock, get_locks, add_filter, remove_filter, get_filters,
    add_warning, warning_count, inspect_message,
)
from app.adapters.bale import BaleClient, normalize_update
from app.services.bot import handle_text
from app.services.games import new_game, apply_callback
from app.services.group_fun import handle_group_fun, apply_rps_callback
from app.services.capabilities import report
from app.services.tts import generate_speech, VOICES
from app.services.music import create_song_mix

# main.py lives at the repository root; do not walk one directory above it.
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    init_moderation_db()
    yield

app = FastAPI(title=settings.app_name, version=settings.app_version, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cache-Control"] = "no-store"
    return response



# Short-lived cache prevents a membership lookup for every single group message.
_bot_admin_cache: dict[str, tuple[float, bool]] = {}
_bot_admin_notice_at: dict[str, float] = {}

async def bot_is_group_admin(client: BaleClient, chat_id: int | str) -> bool:
    """Fail closed: group features stay disabled unless Bale confirms bot admin status."""
    key = str(chat_id)
    now = time.monotonic()
    cached = _bot_admin_cache.get(key)
    if cached and now - cached[0] < 30:
        return cached[1]
    try:
        me = await client.get_me()
        bot_id = me.get("id") if isinstance(me, dict) else None
        if bot_id is None:
            raise RuntimeError("Bale getMe did not return bot id")
        member = await client.call("getChatMember", {"chat_id": chat_id, "user_id": bot_id})
        status = member.get("status") if isinstance(member, dict) else None
        is_admin = status in ("administrator", "creator")
    except Exception:
        # Unknown API support or network state must never grant moderation privileges.
        is_admin = False
    _bot_admin_cache[key] = (now, is_admin)
    return is_admin

async def remind_to_promote_bot(client: BaleClient, chat_id: int | str):
    now = time.monotonic()
    key = str(chat_id)
    if now - _bot_admin_notice_at.get(key, 0) < 300:
        return
    _bot_admin_notice_at[key] = now
    await client.send_message(chat_id,
        "👋 سلام! برای فعال‌شدن امکانات مدیریتی VØRAX، لطفاً من را مدیر گروه کنید.\n"
        "بعد از مدیرشدن، دسترسی‌های لازم مثل مدیریت پیام‌ها را هم فعال کنید؛ سپس یک پیام بفرستید تا وضعیت را دوباره بررسی کنم.\n"
        "🔒 تا وقتی مدیرشدنم از طرف بله تأیید نشود، هیچ اقدامی روی اعضا یا پیام‌های گروه انجام نمی‌دهم.")

def valid_public_base_url(value: str) -> bool:
    """Accept only a bare public HTTPS origin; no credentials, path, query or fragment."""
    try:
        parsed = urlsplit(value.strip())
        return (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and parsed.port in (None, 443)
            and parsed.path in ("", "/")
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        return False


def require_admin(key: str | None):
    if not settings.admin_api_key:
        raise HTTPException(503, "Admin API is locked: configure ADMIN_API_KEY")
    if not key or not hmac.compare_digest(key, settings.admin_api_key):
        raise HTTPException(401, "Invalid admin key")

class TTSBody(BaseModel):
    text: str = Field(min_length=1, max_length=1200)
    voice: str = Field(default="Rachel", pattern=r"^(Rachel|Aria|Sarah|Laura|Charlotte|Alice|Matilda|Lily|Roger|Charlie|George|Liam|Will|Eric|Chris|Brian|Daniel)$")
    stability: float = Field(default=0.5, ge=0, le=1)

class ConsentBody(BaseModel):
    user_key: str = Field(min_length=3, max_length=100, pattern=r"^[a-zA-Z0-9._-]+$")
    audio_processing: bool = False
    avatar_processing: bool = False

@app.get("/", response_class=HTMLResponse)
def dashboard():
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")

@app.get("/health")
def health():
    return {"ok": True, "version": settings.app_version}

@app.get("/api/capabilities")
def capabilities():
    return report(bool(settings.bale_bot_token and settings.bale_webhook_secret and settings.bale_webhook_url), bool(settings.admin_api_key), bool(settings.fal_key))

@app.post("/api/audio/tts")
async def create_tts(body: TTSBody, x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    if not settings.fal_key:
        raise HTTPException(503, "FAL_KEY is not configured; audio generation is unavailable")
    try:
        result = await asyncio.to_thread(generate_speech, body.text, body.voice, body.stability)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        log_event("tts_generation_failed", type(exc).__name__)
        raise HTTPException(502, "Audio generation failed; check the provider configuration and try again later") from exc
    log_event("tts_generated", f"voice={body.voice}; chars={len(body.text)}")
    return result

@app.get("/api/events")
def events(x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    return {"items": recent_events()}

@app.get("/api/admin/diagnostics")
def admin_diagnostics(x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    try:
        with connect() as db:
            db.execute("SELECT 1").fetchone()
        database = "ok"
    except Exception:
        database = "error"
    return {
        "database": database,
        "bale_token_present": bool(settings.bale_bot_token),
        "webhook_secret_present": bool(settings.bale_webhook_secret),
        "webhook_url_https": valid_public_base_url(settings.bale_webhook_url),
        "admin_key_present": bool(settings.admin_api_key),
        "admin_key_strength_ok": len(settings.admin_api_key) >= 32,
        "fal_key_present": bool(settings.fal_key),
        "live_call_integration": "not_available_via_current_official_bot_adapter",
    }

@app.get("/api/consent/{user_key}")
def get_consent(user_key: str, x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    if not user_key or len(user_key) > 100:
        raise HTTPException(422, "Invalid local user key")
    return read_consent(user_key)

@app.post("/api/consent")
def put_consent(body: ConsentBody, x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    save_consent(body.user_key, body.audio_processing, body.avatar_processing)
    log_event("consent_updated", "Local processing preferences changed")
    return {"saved": True, "consent": read_consent(body.user_key)}

@app.delete("/api/consent/{user_key}")
def revoke_consent(user_key: str, x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    if not user_key or len(user_key) > 100:
        raise HTTPException(422, "Invalid local user key")
    deleted = delete_consent(user_key)
    log_event("consent_revoked", "Local processing preferences removed")
    return {"deleted": deleted, "consent": read_consent(user_key)}

@app.post("/api/admin/bale/verify")
async def verify_bale(x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    if not settings.bale_bot_token:
        raise HTTPException(503, "BALE_BOT_TOKEN is not configured")
    try:
        me = await BaleClient(settings.bale_bot_token).get_me()
    except Exception as exc:
        log_event("bale_verify_failed", type(exc).__name__)
        raise HTTPException(502, "Bale API verification failed; check token and network") from exc
    log_event("bale_verified", "Bot token accepted by official getMe endpoint")
    return {"verified": True, "bot": {"id": me.get("id"), "username": me.get("username"), "first_name": me.get("first_name")}}

@app.post("/api/admin/bale/set-webhook")
async def setup_bale_webhook(x_admin_key: str | None = Header(default=None)):
    require_admin(x_admin_key)
    if not settings.bale_bot_token or not settings.bale_webhook_secret or not settings.bale_webhook_url:
        raise HTTPException(503, "Configure BALE_BOT_TOKEN, BALE_WEBHOOK_SECRET and BALE_WEBHOOK_URL first")
    base = settings.bale_webhook_url.rstrip("/")
    if not valid_public_base_url(base):
        raise HTTPException(422, "BALE_WEBHOOK_URL must be a bare public HTTPS origin, without path, query or fragment")
    target = f"{base}/api/bale/webhook/{settings.bale_webhook_secret}"
    try:
        result = await BaleClient(settings.bale_bot_token).set_webhook(target)
    except Exception as exc:
        log_event("bale_webhook_setup_failed", type(exc).__name__)
        raise HTTPException(502, "Bale webhook setup failed; check public HTTPS URL and token") from exc
    log_event("bale_webhook_configured", "Official setWebhook method accepted the URL")
    return {"configured": bool(result), "webhook_path": "/api/bale/webhook/<secret>"}

@app.post("/api/bale/webhook/{hook_secret}")
async def bale_webhook(hook_secret: str, payload: dict):
    if not settings.bale_webhook_secret or not hmac.compare_digest(hook_secret, settings.bale_webhook_secret):
        raise HTTPException(404, "Not found")
    if not settings.bale_bot_token:
        raise HTTPException(503, "Bale bot is not configured")
    try:
        update = normalize_update(payload)
    except ValueError as exc:
        raise HTTPException(400, "Invalid Bale update") from exc
    if not mark_update_processed(update["update_id"]):
        return {"ok": True, "duplicate": True}
    try:
        client = BaleClient(settings.bale_bot_token)
        if update["kind"] in ("join", "leave"):
            _bot_admin_cache.pop(str(update["chat_id"]), None)
            if not await bot_is_group_admin(client, update["chat_id"]):
                await remind_to_promote_bot(client, update["chat_id"])
                return {"ok": True, "processed": True, "reason": "bot_not_admin"}
            record_group_activity(str(update["chat_id"]), update["kind"])
            name = " ".join(str(update.get("first_name") or "دوست").split())[:80]
            group_settings = get_group_settings(str(update["chat_id"]))
            if group_settings.get("welcome_enabled", True):
                if update["kind"] == "join":
                    welcome = f"✨ خوش اومدی {name}!\nجمعمون با تو کامل‌تر شد 🖤"
                    await client.send_message(update["chat_id"], welcome)
                else:
                    goodbye = f"🥀 فعلاً بدرود {name}!\nسیکتو بزن، هر وقت خواستی برگرد؛ جات محفوظ! 🖤"
                    await client.send_message(update["chat_id"], goodbye)
            log_event("group_member_joined" if update["kind"] == "join" else "group_member_left",
                      f"chat={update['chat_id']}; user={update.get('user_id')}")
        elif update["kind"] == "message":
            # In groups/supergroups, VORAX must first be confirmed as an administrator.
            if update.get("chat_type") in ("group", "supergroup"):
                if not await bot_is_group_admin(client, update["chat_id"]):
                    await remind_to_promote_bot(client, update["chat_id"])
                    return {"ok": True, "processed": True, "reason": "bot_not_admin"}
            if update.get("user_id") is not None:
                remember_group_member(str(update["chat_id"]), str(update["user_id"]),
                                      update.get("first_name", "عضو"), update.get("username", ""))
            if update.get("user_id") is not None and update.get("text", "").strip():
                record_group_activity(str(update["chat_id"]), "message")
            if update["text"].strip():
                user_key = f"bale-user:{update['user_id']}" if update.get("user_id") is not None else None
            # Moderation is opt-in per group; trusted command IDs are configured by the owner.
            if update.get("user_id") is not None and update.get("message_id") is not None:
                sender_id = str(update["user_id"])
                trusted = {x.strip() for x in settings.group_admin_ids.split(",") if x.strip()}
                text_for_mod = update.get("text", "") or update.get("caption", "")
                first_mod_token = text_for_mod.strip().split()[0].split("@",1)[0].lower() if text_for_mod.strip() else ""
                if first_mod_token in ("/قفل", "/بازکردن", "/بازگشایی") and sender_id in trusted:
                    parts = text_for_mod.strip().split()
                    aliases = {"لینک":"links", "فوروارد":"forwards", "استیکر":"stickers", "گیف":"gifs", "فایل":"files", "رسانه":"media", "ویس":"voice"}
                    if len(parts) >= 2 and parts[1] in aliases:
                        enabled = first_mod_token == "/قفل"
                        set_lock(str(update["chat_id"]), aliases[parts[1]], enabled)
                        await client.send_message(update["chat_id"], ("🔒 قفل فعال شد: " if enabled else "🔓 قفل برداشته شد: ") + parts[1], update["message_id"])
                    else:
                        await client.send_message(update["chat_id"], "فرمان: /قفل لینک | فوروارد | استیکر | گیف | فایل | رسانه | ویس\nبرای بازکردن: /بازکردن لینک", update["message_id"])
                    return {"ok": True, "processed": True}
                if first_mod_token in ("/قفلها", "/قفل‌ها", "/locks") and sender_id in trusted:
                    labels = {"links":"لینک", "forwards":"فوروارد", "stickers":"استیکر", "gifs":"گیف", "files":"فایل", "media":"رسانه", "voice":"ویس"}
                    current = get_locks(str(update["chat_id"]))
                    lines = ["🛡️ وضعیت قفل‌های VØRAX"]
                    lines.extend(("🔒 " if current.get(k) else "🔓 ") + v for k,v in labels.items())
                    lines.append("تنظیم با /قفل لینک و بازکردن با /بازکردن لینک")
                    await client.send_message(update["chat_id"], "\n".join(lines), update["message_id"])
                    return {"ok": True, "processed": True}
                if first_mod_token in ("/فیلتر", "/filter") and sender_id in trusted:
                    parts = text_for_mod.strip().split(maxsplit=2)
                    try:
                        if len(parts) == 3 and parts[1] in ("افزودن", "add"):
                            add_filter(str(update["chat_id"]), parts[2]); reply = "✅ عبارت به فیلتر اضافه شد."
                        elif len(parts) == 3 and parts[1] in ("حذف", "remove"):
                            reply = "عبارت حذف شد." if remove_filter(str(update["chat_id"]), parts[2]) else "این عبارت در فهرست نبود."
                        elif len(parts) == 2 and parts[1] in ("لیست", "list"):
                            words = get_filters(str(update["chat_id"]))
                            reply = "📋 فیلترها:\n" + ("\n".join("• "+w for w in words) if words else "هنوز عبارتی ثبت نشده.")
                        else: reply = "فرمان‌ها: /فیلتر افزودن عبارت | /فیلتر حذف عبارت | /فیلتر لیست"
                    except ValueError: reply = "عبارت باید بین ۲ تا ۶۴ نویسه باشد."
                    await client.send_message(update["chat_id"], reply, update["message_id"])
                    return {"ok": True, "processed": True}
                if first_mod_token in ("/اخطارها", "/warnings") and sender_id in trusted:
                    target = update.get("reply_to_user_id") or ""
                    if target:
                        count = warning_count(str(update["chat_id"]), str(target))
                        await client.send_message(update["chat_id"], f"📋 تعداد اخطارهای این عضو: {count}", update["message_id"])
                    else:
                        await client.send_message(update["chat_id"], "برای دیدن اخطارها، روی پیام عضو پاسخ بده و /اخطارها را بفرست.", update["message_id"])
                    return {"ok": True, "processed": True}
                if first_mod_token in ("/اخطار", "/warn") and sender_id in trusted:
                    target = (update.get("reply_to_user_id") or "")
                    if target:
                        count = add_warning(str(update["chat_id"]), str(target))
                        await client.send_message(update["chat_id"], f"⚠️ اخطار ثبت شد. تعداد اخطارها: {count}", update["message_id"])
                    else:
                        await client.send_message(update["chat_id"], "برای اخطار، روی پیام عضو پاسخ بده و /اخطار را بفرست.", update["message_id"])
                    return {"ok": True, "processed": True}
                if sender_id not in trusted and update.get("flags"):
                    reason = inspect_message(str(update["chat_id"]), sender_id, text_for_mod, update["flags"])
                    if reason:
                        # Bale method availability/permissions vary; do not claim deletion unless API confirms it.
                        try:
                            await client.call("deleteMessage", {"chat_id": update["chat_id"], "message_id": update["message_id"]})
                            action_note = "پیام مطابق قوانین حذف شد."
                        except Exception:
                            action_note = "پیام خلاف قانون شناسایی شد؛ حذف خودکار در API/مجوز فعلی در دسترس نبود."
                        count = add_warning(str(update["chat_id"]), sender_id)
                        await client.send_message(update["chat_id"], f"🛡️ {action_note}\nدلیل: {reason} | اخطار: {count}", update["message_id"])
                        log_event("moderation_match", f"chat={update['chat_id']}; reason={reason}")
                        return {"ok": True, "processed": True}
            if update["text"].strip():
                first_token = update["text"].strip().split()[0].split("@", 1)[0].lower()
                if first_token in ("/نظر", "/رأی", "/رای", "/feedback"):
                    if not user_key:
                        await client.send_message(update["chat_id"], "برای ثبت نظر، شناسه کاربری لازم است.", update["message_id"])
                    else:
                        markup = {"inline_keyboard": [[
                            {"text": "⭐ 1", "callback_data": "vorax_rate:1"},
                            {"text": "⭐ 2", "callback_data": "vorax_rate:2"},
                            {"text": "⭐ 3", "callback_data": "vorax_rate:3"},
                            {"text": "⭐ 4", "callback_data": "vorax_rate:4"},
                            {"text": "⭐ 5", "callback_data": "vorax_rate:5"},
                        ]]}
                        await client.send_message(update["chat_id"], "به VØRAX از ۱ تا ۵ ستاره امتیاز بده:", update["message_id"], reply_markup=markup)
                elif first_token in ("/تگ", "/تگ-همه", "/tagall"):
                    allowed = {x.strip() for x in settings.group_admin_ids.split(",") if x.strip()}
                    if str(update.get("user_id") or "") not in allowed:
                        await client.send_message(update["chat_id"], "⛔ این دستور فقط برای مدیرانِ ثبت‌شده در GROUP_ADMIN_IDS فعال است.", update["message_id"])
                    else:
                        members = get_seen_group_members(str(update["chat_id"]), 20)
                        if not members:
                            await client.send_message(update["chat_id"], "هنوز عضوی در این گروه توسط ربات شناسایی نشده است.", update["message_id"])
                        else:
                            lines = ["📣 اعضای شناسایی‌شدهٔ گروه (حداکثر ۲۰ نفر):"]
                            for member in members:
                                label = "@" + member["username"] if member["username"] else member["first_name"]
                                lines.append(f"• {label} — شناسه: {member['user_id']}")
                            lines.append("فقط اعضایی نمایش داده می‌شوند که ربات قبلاً آن‌ها را دیده است؛ نامِ بدون شناسهٔ کاربری ممکن است اعلان تگ ایجاد نکند.")
                            await client.send_message(update["chat_id"], "\n".join(lines), update["message_id"])
                elif first_token in ("/تگ-ادمین", "/تگ-مدیران", "/tagadmins", "/admin-tag"):
                    allowed = {x.strip() for x in settings.group_admin_ids.split(",") if x.strip()}
                    if str(update.get("user_id") or "") not in allowed:
                        await client.send_message(update["chat_id"], "⛔ فقط مدیران ثبت‌شده در GROUP_ADMIN_IDS می‌توانند مدیران را تگ کنند.", update["message_id"])
                    elif not allowed:
                        await client.send_message(update["chat_id"], "هنوز شناسه‌ای برای مدیران در تنظیمات ثبت نشده است.", update["message_id"])
                    else:
                        known = {m["user_id"]: m for m in get_seen_group_members(str(update["chat_id"]), 20)}
                        lines = ["🛡️ توجه مدیران گروه:"]
                        for admin_id in sorted(allowed):
                            member = known.get(admin_id)
                            if member and member.get("username"):
                                label = "@" + member["username"]
                            elif member:
                                label = member["first_name"]
                            else:
                                label = f"مدیر (شناسه {admin_id})"
                            lines.append("• " + label)
                        lines.append("تگِ دارای اعلان فقط با نام کاربری قابل اتکاست؛ نام یا شناسهٔ ساده تضمین اعلان نمی‌دهد.")
                        await client.send_message(update["chat_id"], "\n".join(lines), update["message_id"])
                elif first_token in ("/آمار", "/امار", "/stats"):
                    stats = get_group_daily_stats(str(update["chat_id"]))
                    await client.send_message(update["chat_id"],
                        "📊 آمار امروز گروه\n"
                        f"💬 پیام‌های ثبت‌شده: {stats['messages']}\n"
                        f"🟢 ورودها: {stats['joins']}\n"
                        f"🚪 خروج‌ها: {stats['leaves']}\n"
                        "_آمار بر اساس رویدادهایی است که به ربات رسیده‌اند._", update["message_id"])
                elif first_token in ("/آهنگ", "/رپ", "/song", "/rap"):
                    audio_file = update.get("audio_file")
                    if not user_key or not audio_file:
                        await client.send_message(update["chat_id"], "اول یک ویس بفرست و سپس روی همان ویس پاسخ بده: /آهنگ", update["message_id"])
                    elif not read_consent(user_key).get("audio_processing", False):
                        await client.send_message(update["chat_id"], "ابتدا رضایت پردازش صدای خودت را فعال کن: /رضایت صوت روشن\nفایل صدا برای تحلیل و ساخت موسیقی به سرویس بیرونی ارسال می‌شود و ممکن است هزینه داشته باشد.", update["message_id"])
                    elif isinstance(audio_file.get("file_size"), int) and audio_file["file_size"] > 20 * 1024 * 1024:
                        await client.send_message(update["chat_id"], "حجم ویس باید کمتر از ۲۰ مگابایت باشد.", update["message_id"])
                    elif isinstance(audio_file.get("duration"), int) and audio_file["duration"] > 90:
                        await client.send_message(update["chat_id"], "برای این نسخه، ویس باید حداکثر ۹۰ ثانیه باشد.", update["message_id"])
                    else:
                        await client.send_message(update["chat_id"], "ویس دریافت شد. سبک و ریتم را بررسی می‌کنم، وکال را تمیز می‌کنم و بیت اختصاصی می‌سازم. این کار ممکن است چند دقیقه طول بکشد و از سرویس خارجی استفاده می‌کند.", update["message_id"])
                        try:
                            audio_bytes = await client.get_file(audio_file["file_id"])
                            mime = audio_file.get("mime_type", "").lower()
                            suffix = ".ogg" if "ogg" in mime or not mime else (".mp3" if "mpeg" in mime else ".m4a")
                            result = await asyncio.to_thread(create_song_mix, audio_bytes, "voice" + suffix)
                            await client.send_audio(update["chat_id"], result["audio_bytes"], result["filename"], "میکس اختصاصی VØRAX؛ وکال اصلی حفظ شده و بیت بر اساس اجرای تو ساخته شده است.", update["message_id"])
                            log_event("music_mix_completed", f"user={update.get('user_id')}; bytes={len(result['audio_bytes'])}")
                        except Exception as exc:
                            log_event("music_mix_failed", type(exc).__name__)
                            await client.send_message(update["chat_id"], "ساخت آهنگ کامل نشد. ممکن است کلید سرویس، اعتبار حساب یا یکی از سرویس‌های صوتی آماده نباشد. بعداً دوباره امتحان کن.", update["message_id"])
                elif first_token in ("/دوز", "دوز", "/ttt") and user_key:
                    _, game_text, markup = new_game(str(update["chat_id"]), user_key)
                    await client.send_message(update["chat_id"], game_text, update["message_id"], reply_markup=markup)
                elif first_token in ("/سنگ-کاغذ-قیچی", "/سنگکاغذقیچی", "/rps"):
                    extra = handle_group_fun(first_token)
                    if isinstance(extra, tuple):
                        await client.send_message(update["chat_id"], extra[0], update["message_id"], reply_markup=extra[1])
                else:
                    answer = handle_text(str(update["chat_id"]), update["text"], user_key=user_key)
                    if answer:
                        await client.send_message(update["chat_id"], answer, update["message_id"])
        elif update["kind"] == "callback":
            sender_key = f"bale-user:{update['user_id']}" if update.get("user_id") is not None else ""
            if update["data"].startswith("vorax_rate:"):
                try:
                    rating = int(update["data"].split(":", 1)[1])
                    if not sender_key or not 1 <= rating <= 5:
                        raise ValueError("invalid feedback")
                    save_bot_feedback(sender_key, rating)
                    summary = feedback_summary()
                    await client.answer_callback_query(update["callback_id"], "رأی تو ثبت شد؛ ممنون!")
                    await client.edit_message_text(update["chat_id"], update["message_id"],
                        f"🖤 ممنون از نظرت! امتیازت ثبت شد.\nمیانگین فعلی: {summary['average'] or '—'} از ۵ ({summary['votes']} رأی)",
                        reply_markup={"inline_keyboard": []})
                except (ValueError, TypeError):
                    await client.answer_callback_query(update["callback_id"], "این امتیاز معتبر نیست.")
                log_event("bot_feedback_received", f"rating={rating if 'rating' in locals() else 'invalid'}")
                return {"ok": True, "processed": True}
            rps_result = apply_rps_callback(update["data"])
            if rps_result is not None:
                await client.answer_callback_query(update["callback_id"], "انتخابت ثبت شد.")
                await client.edit_message_text(update["chat_id"], update["message_id"], rps_result, reply_markup={"inline_keyboard": []})
                log_event("bale_update_processed", "rps_callback")
                return {"ok": True, "processed": True}
            result = apply_callback(update["data"], sender_key)
            messages = {
                "joined": "وارد بازی شدی؛ نوبت بازیکن ❌ است.",
                "moved": "حرکت ثبت شد.",
                "same_player": "سازندهٔ بازی نمی‌تواند با حساب خودش وارد شود.",
                "not_player": "این دکمه فقط برای دو بازیکن همین بازی است.",
                "not_turn": "هنوز نوبت تو نیست!",
                "occupied": "این خانه قبلاً انتخاب شده است.",
                "closed": "این بازی تمام شده یا بسته است.",
                "missing": "این بازی دیگر در دسترس نیست.",
                "invalid": "این دکمه معتبر نیست.",
                "invalid_cell": "شمارهٔ خانه معتبر نیست.",
                "conflict": "وضعیت بازی تغییر کرده؛ صفحه را دوباره بررسی کن."
            }
            await client.answer_callback_query(update["callback_id"], messages.get(result["status"], "درخواست دریافت شد."))
            if result.get("game") and result["status"] in ("joined", "moved"):
                await client.edit_message_text(update["chat_id"], update["message_id"], result["text"], reply_markup=result["keyboard"])
        log_event("bale_update_processed", update["kind"])
    except Exception as exc:
        unmark_update_processed(update["update_id"])
        log_event("bale_update_failed", type(exc).__name__)
        raise HTTPException(502, "Update processing failed; Bale may retry") from exc
    return {"ok": True, "processed": True}
