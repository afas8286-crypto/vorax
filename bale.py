"""Small async adapter for the documented official Bale Bot HTTP API.

Reference: https://docs.bale.ai/ (getMe, sendMessage, Update, setWebhook).
No user-account session, call interception, or private client protocol is used.
"""
from __future__ import annotations
import httpx

BASE_URL = "https://tapi.bale.ai/bot{token}/{method}"

class BaleAPIError(RuntimeError):
    pass

class BaleClient:
    def __init__(self, token: str, timeout: float = 12.0):
        if not token:
            raise ValueError("Bale bot token is not configured")
        self.token = token
        self.timeout = timeout

    async def call(self, method: str, payload: dict | None = None):
        url = BASE_URL.format(token=self.token, method=method)
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(url, json=payload or {})
            response.raise_for_status()
            data = response.json()
        if not isinstance(data, dict) or data.get("ok") is not True:
            description = data.get("description", "Unknown Bale API error") if isinstance(data, dict) else "Invalid API response"
            raise BaleAPIError(str(description)[:200])
        return data.get("result")

    async def get_file(self, file_id: str, max_bytes: int = 20 * 1024 * 1024) -> bytes:
        """Download a user-sent audio file through Bale's documented getFile flow."""
        info = await self.call("getFile", {"file_id": file_id})
        file_path = info.get("file_path") if isinstance(info, dict) else None
        file_size = info.get("file_size") if isinstance(info, dict) else None
        if not isinstance(file_path, str) or not file_path or ".." in file_path:
            raise BaleAPIError("Bale returned an invalid file path")
        if isinstance(file_size, int) and (file_size < 1 or file_size > max_bytes):
            raise BaleAPIError("Audio file exceeds the 20 MB limit")
        url = f"https://tapi.bale.ai/file/bot{self.token}/{file_path}"
        async with httpx.AsyncClient(timeout=45.0, follow_redirects=False) as client:
            response = await client.get(url)
            response.raise_for_status()
            if len(response.content) > max_bytes:
                raise BaleAPIError("Downloaded file exceeds the 20 MB limit")
            return response.content

    async def send_audio(self, chat_id: int | str, audio_bytes: bytes, filename: str = "vorax_mix.mp3", caption: str = "", reply_to_message_id: int | None = None):
        """Upload an MP3 result with the official sendAudio method."""
        data = {"chat_id": str(chat_id), "caption": caption[:900]}
        if reply_to_message_id is not None:
            data["reply_to_message_id"] = str(reply_to_message_id)
        files = {"audio": (filename, audio_bytes, "audio/mpeg")}
        url = BASE_URL.format(token=self.token, method="sendAudio")
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(url, data=data, files=files)
            response.raise_for_status()
            result = response.json()
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise BaleAPIError("Bale sendAudio failed")
        return result.get("result")

    async def get_me(self):
        return await self.call("getMe")

    async def send_message(self, chat_id: int | str, text: str, reply_to_message_id: int | None = None, reply_markup: dict | None = None):
        payload = {"chat_id": chat_id, "text": text[:4096]}
        if reply_to_message_id is not None:
            payload["reply_to_message_id"] = reply_to_message_id
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return await self.call("sendMessage", payload)

    async def edit_message_text(self, chat_id: int | str, message_id: int, text: str, reply_markup: dict | None = None):
        payload = {"chat_id": chat_id, "message_id": message_id, "text": text[:4096]}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return await self.call("editMessageText", payload)

    async def answer_callback_query(self, callback_query_id: str, text: str = ""):
        payload = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = text[:180]
        return await self.call("answerCallbackQuery", payload)

    async def set_webhook(self, url: str):
        if not url.startswith("https://"):
            raise ValueError("Bale webhook URL must use HTTPS")
        return await self.call("setWebhook", {"url": url})


def normalize_update(payload: dict) -> dict:
    """Extract only the documented Update fields needed by the command bot."""
    if not isinstance(payload, dict):
        raise ValueError("Expected JSON object")
    update_id = payload.get("update_id")
    if not isinstance(update_id, int) or update_id < 0:
        raise ValueError("Missing or invalid update_id")
    callback = payload.get("callback_query")
    if isinstance(callback, dict):
        sender = callback.get("from") or {}
        message = callback.get("message") or {}
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        message_id = message.get("message_id")
        callback_id = callback.get("id") or callback.get("callback_query_id")
        data = callback.get("data", "")
        if not isinstance(chat_id, (int, str)) or not isinstance(message_id, int):
            return {"update_id": update_id, "kind": "unsupported"}
        if not isinstance(callback_id, str) or not isinstance(data, str):
            return {"update_id": update_id, "kind": "unsupported"}
        user_id = sender.get("id") if isinstance(sender, dict) else None
        return {
            "update_id": update_id, "kind": "callback", "chat_id": chat_id,
            "message_id": message_id, "callback_id": callback_id,
            "user_id": user_id if isinstance(user_id, (int, str)) else None,
            "data": data[:128],
        }
    # Membership updates may be delivered either as service messages or as
    # chat_member/my_chat_member status transitions by Bale-compatible gateways.
    for event_key in ("chat_member",):
        event = payload.get(event_key)
        if isinstance(event, dict):
            chat = event.get("chat") or {}
            old = (event.get("old_chat_member") or {}).get("status")
            new = (event.get("new_chat_member") or {}).get("status")
            chat_id = chat.get("id")
            member = (event.get("new_chat_member") or {}).get("user") or {}
            if isinstance(chat_id, (int, str)) and old and new:
                kind = "join" if old in ("left", "kicked") and new in ("member", "administrator", "creator") else "leave" if old in ("member", "administrator", "creator") and new in ("left", "kicked") else "unsupported"
                if kind != "unsupported":
                    return {"update_id": update_id, "kind": kind, "chat_id": chat_id,
                            "user_id": member.get("id"), "first_name": str(member.get("first_name") or "دوست")[:80]}
    message = payload.get("message")
    if not isinstance(message, dict):
        return {"update_id": update_id, "kind": "unsupported"}
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    if not isinstance(chat_id, (int, str)) or not str(chat_id).strip():
        raise ValueError("Message has no valid chat id")
    sender = message.get("from") or {}
    user_id = sender.get("id") if isinstance(sender, dict) else None
    if not isinstance(user_id, (int, str)) or not str(user_id).strip():
        user_id = None
    new_members = message.get("new_chat_members")
    if isinstance(new_members, list) and new_members:
        member = next((m for m in new_members if isinstance(m, dict)), {})
        return {"update_id": update_id, "kind": "join", "chat_id": chat_id,
                "user_id": member.get("id"), "first_name": str(member.get("first_name") or "دوست")[:80]}
    left_member = message.get("left_chat_member")
    if isinstance(left_member, dict):
        return {"update_id": update_id, "kind": "leave", "chat_id": chat_id,
                "user_id": left_member.get("id"), "first_name": str(left_member.get("first_name") or "دوست")[:80]}
    voice = message.get("voice") or message.get("audio")
    if not isinstance(voice, dict):
        reply = message.get("reply_to_message") or {}
        voice = (reply.get("voice") or reply.get("audio")) if isinstance(reply, dict) else None
    audio_file = None
    if isinstance(voice, dict):
        file_id = voice.get("file_id")
        file_size = voice.get("file_size")
        duration = voice.get("duration")
        mime_type = voice.get("mime_type")
        if isinstance(file_id, str) and file_id and (file_size is None or isinstance(file_size, int)) and (duration is None or isinstance(duration, int)):
            audio_file = {"file_id": file_id, "file_size": file_size, "duration": duration, "mime_type": mime_type if isinstance(mime_type, str) else ""}
    caption = message.get("caption", "")
    if not isinstance(caption, str):
        caption = ""
    text = message.get("text", "")
    if not isinstance(text, str):
        text = ""
    photo = bool(message.get("photo"))
    sticker = bool(message.get("sticker"))
    animation = bool(message.get("animation"))
    document = bool(message.get("document"))
    video = bool(message.get("video"))
    voice_flag = bool(message.get("voice") or message.get("audio"))
    forwarded = any(k in message for k in ("forward_from", "forward_from_chat", "forward_sender_name", "forward_origin"))
    return {
        "update_id": update_id,
        "kind": "message",
        "chat_id": chat_id,
        "chat_type": str(chat.get("type") or ""),
        "user_id": user_id,
        "first_name": str(sender.get("first_name") or "عضو")[:80] if isinstance(sender, dict) else "عضو",
        "username": str(sender.get("username") or "")[:64] if isinstance(sender, dict) else "",
        "message_id": message.get("message_id") if isinstance(message.get("message_id"), int) else None,
        "reply_to_user_id": ((message.get("reply_to_message") or {}).get("from") or {}).get("id"),
        "text": text[:4096],
        "caption": caption[:1000],
        "audio_file": audio_file,
        "flags": {"photo": photo, "sticker": sticker, "gifs": animation, "files": document,
                  "media": photo or sticker or animation or document or video or voice_flag,
                  "voice": voice_flag, "forwarded": forwarded},
    }
