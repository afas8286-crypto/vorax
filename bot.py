from app.config import settings
from app.services.group_fun import handle_group_fun
from app.db import read_consent, save_consent, start_quiz, submit_quiz_answer, player_stats, leaderboard, start_riddle, submit_riddle_answer, get_group_settings, set_group_rules, set_group_welcome

WELCOME = (
    "سلام! من VØRAX هستم. ⚡\n\n"
    "می‌توانی مثل یک گفت‌وگوی معمولی برایم پیام بفرستی؛ لازم نیست همیشه دستور بنویسی. "
    "فعلاً پاسخ‌گویی من بر پایهٔ راهنمای داخلی و تشخیص موضوع‌های ساده است.\n\n"
    "برای دیدن امکانات بنویس «راهنما» یا /راهنما."
)

QUIZZES = {
    "1": ("آزمون امنیت", "کدام گزینه برای امن نگه داشتن رمز عبور بهتر است؟", ["استفاده از یک رمز برای همه‌جا", "رمز طولانی و متفاوت برای هر حساب", "فرستادن رمز برای دوستان"], "2", "رمز طولانی و متفاوت برای هر حساب انتخاب امن‌تری است."),
    "2": ("آزمون حریم خصوصی", "کدام کار برای حفظ حریم خصوصی مناسب‌تر است؟", ["انتشار اطلاعات شخصی در گروه عمومی", "ارسال رمز برای افراد ناشناس", "محدود کردن اطلاعات شخصیِ قابل مشاهده"], "3", "بهتر است اطلاعات شخصیِ قابل مشاهده را محدود کنی."),
    "3": ("آزمون پیام مشکوک", "اگر پیامی ناشناس لینک عجیب فرستاد، چه کار بهتر است؟", ["بدون بررسی روی لینک نزن", "فوراً اطلاعات حسابت را وارد کن", "پیام را برای همه بازنشر کن"], "1", "لینک ناشناس را باز نکن و فرستنده را از راه مطمئن بررسی کن."),
    "4": ("آزمون پشتیبان‌گیری", "برای داشتن نسخهٔ پشتیبان مطمئن چه کاری بهتر است؟", ["همه نسخه‌ها را فقط در یک دستگاه نگه دار", "یک نسخهٔ جداگانه و امن هم نگه دار", "نسخهٔ اصلی را پس از کپی حذف کن"], "2", "نگهداری یک نسخهٔ جداگانه و امن، احتمال از دست رفتن داده‌ها را کمتر می‌کند.")
}
RIDDLES = {
    "1": ("آن چیست که هرچه بیشتر از آن برداری، بزرگ‌تر می‌شود؟", ("گودال", "چاله")),
    "2": ("دندان دارد اما غذا نمی‌خورد؛ چیست؟", ("شانه",)),
    "3": ("همیشه حرکت می‌کند اما پا ندارد؛ چیست؟", ("ساعت",)),
    "4": ("در روشنایی همراه توست اما شبِ تاریک ناپدید می‌شود؛ چیست؟", ("سایه",))
}

def _number(value: str) -> str | None:
    digits = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    normalized = value.translate(digits)
    return normalized if normalized in ("1", "2", "3", "4") else None

def _quiz_text(quiz_id: str) -> str:
    title, question, options, correct, explanation = QUIZZES[quiz_id]
    choices = "\n".join(f"{i}) {option}" for i, option in enumerate(options, 1))
    return (f"🎯 {title} — شمارهٔ {quiz_id}\n{question}\n{choices}\n\n"
            f"پاسخ: /پاسخ شماره‌گزینه {quiz_id}\n"
            "برای آزمون دیگر، /آزمون ۱ تا /آزمون ۴ را بفرست.")

def _riddle_text(riddle_id: str) -> str:
    question, answers = RIDDLES[riddle_id]
    return (f"🧩 معمای شمارهٔ {riddle_id}\n{question}\n"
            f"پاسخ: /پاسخ-معما {riddle_id} جواب")

HELP = (
    "📚 راهنمای VØRAX\n\n"
    "/شروع — شروع کار با ربات\n"
    "/راهنما — نمایش این راهنما\n"
    "/راهنمایی — راهنمای شروع (نام قدیمی: /guide)\n"
    "/وضعیت — وضعیت واقعی قابلیت‌ها\n"
    "/درباره — معرفی VØRAX\n"
    "/بازی — نمایش بازی‌ها\n"
    "/دوز — شروع بازی دوز دکمه‌ای در گروه\n"
    "/تاس — تاس مجازی بدون شرط‌بندی\n"
    "/سنگ-کاغذ-قیچی — بازی دکمه‌ای با ربات\n"
    "/تیم نام۱،نام۲،نام۳ — تقسیم تصادفی تیم‌ها\n"
    "/نوبت-تصادفی نام۱،نام۲ — تعیین ترتیب نوبت\n"
    "/پانتومیم — موضوع اجرا\n"
    "/سؤال-گروه — موضوع گفت‌وگوی جمعی\n"
    "/داستان — شروع داستان گروهی\n"
    "/چالش-کلمه — مرتب کردن حروف\n"
    "/ایموجی — حدس ترکیب ایموجی\n"
    "/ریاضی-سریع — چالش محاسباتی\n"
    "/دانستنی — نمایش دانستنی کوتاه\n"
    "/انرژی — پیام مثبت کوتاه\n"
    "/این-یا-اون — انتخاب بین دو گزینه\n"
    "/حدس-حیوان — حدس از روی سرنخ\n"
    "/موضوع-نقاشی — ایدهٔ نقاشی\n"
    "/جمله-ناقص — کامل کردن جمله\n"
    "/اسم-کشور — زنجیرهٔ نام کشورها\n"
    "/کلمه-زنجیره — زنجیرهٔ واژه‌ها\n"
    "/چیستان-سریع — چیستان کوتاه\n"
    "/حافظه-کوتاه — تمرین حافظه\n"
    "/تمرین-تمرکز — تمرین تمرکز\n"
    "/ایده-گروهی — مأموریت همکاری\n"
    "/نقش-بازی — گفت‌وگوی نمایشی\n"
    "/نظرسنجی-متنی — رأی‌گیری ساده با پیام\n"
    "/گروه — راهنمای امکانات گروه\n"
    "/قوانین — نمایش قوانین ثبت‌شده\n"
    "/تنظیم-قوانین متن — ثبت قوانین (شناسه‌های مدیر مجاز)\n"
    "/خوشامد روشن|خاموش — تنظیم پیام ورود و خروج\n"
    "/آمار — آمار امروز گروه (بر اساس رویدادهای دریافتی)\n"
    "/تگ — فهرست حداکثر ۲۰ عضوِ دیده‌شده (فقط مدیران مجاز)\n"
    "/تگ-ادمین — نمایش مدیران ثبت‌شده (فقط مدیران مجاز)\n"
    "/قفل لینک|فوروارد|استیکر|گیف|فایل|رسانه|ویس — فعال‌سازی محدودیت\n"
    "/بازکردن لینک — برداشتن محدودیت؛ /قفل‌ها — وضعیت قفل‌ها\n"
    "/فیلتر افزودن عبارت | /فیلتر حذف عبارت | /فیلتر لیست — فیلتر واژه\n"
    "برای اخطار: روی پیام عضو پاسخ بده و /اخطار را بفرست.\n"
    "/نظر — امتیازدهی یک تا پنج ستاره به VØRAX\n"
    "/آزمون — پرسش دانستنی\n"
    "/پاسخ ۲ — پاسخ به آزمون اول (برای شمارهٔ دیگر: /پاسخ گزینه شماره‌آزمون)\n"
    "/رتبه — نمایش امتیاز و سطح شما\n"
    "/برترین‌ها — جدول ۱۰ نفر برتر همین گفتگو\n"
    "/معما ۱ تا ۴ — دریافت یکی از چهار معما\n"
    "/پاسخ-معما ۱ گودال — پاسخ معما (شماره و جواب)\n"
    "/حریم‌خصوصی — وضعیت ترجیحات ذخیره‌شده\n"
    "/رضایت صوت روشن — ثبت ترجیح پردازش صوت\n"
    "/رضایت تصویر خاموش — لغو ترجیح پردازش تصویر\n\n"
    "همچنین می‌توانی بدون دستور، سؤال یا درخواستت را عادی بنویسی. "
    "برای نمونه: «تو چه کارهایی بلدی؟» یا «یک معما بگو».\n\n"
    "بازی‌های گروهی، پیام ورود و خروج، آمار روزانهٔ پایه و امتیازدهی ربات فعال‌اند. مدیریت سکوت/بن و تشخیص کامل مدیران بله هنوز در این نسخه فعال نیست."
)

ABOUT = (
    "VØRAX یک دستیار و ربات کمکی برای بله است. ⚡\n\n"
    "نسخهٔ فعلی شامل داشبورد وب، API، ذخیرهٔ ترجیحات حریم خصوصی، وب‌هوک پایه، "
    "گفت‌وگوی راهنمایی‌شده و بازی‌های متنی ساده است.\n\n"
    "امتیاز آزمون و معما در هر گفتگو ذخیره می‌شود.\n\n"
    "پاسخ‌گویی این نسخه هنوز به مدل زبانی هوش مصنوعی متصل نیست؛ بنابراین در سؤال‌های "
    "پیچیده ممکن است از تو توضیح بیشتری بخواهد.\n\n"
    "قفل‌های اختیاری لینک/فوروارد/رسانه، فیلتر واژه، تشخیص رگبار و ثبت اخطار اضافه شده‌اند؛ حذف پیام وابسته به پشتیبانی و مجوز Bale است و سکوت/بن خودکار هنوز فعال نیست."
)

GUIDE = (
    "راهنمای شروع VØRAX\n\n"
    "۱) /شروع را بفرست.\n"
    "۲) برای دیدن امکانات /راهنما را بفرست.\n"
    "۳) برای گفت‌وگو، پیام عادی بنویس؛ مثلاً «سلام» یا «چه کارهایی بلدی؟».\n"
    "۴) /آزمون یک پرسش و /معما یک معما نمایش می‌دهد.\n"
    "۵) /وضعیت، وضعیت واقعی ماژول‌ها را نشان می‌دهد.\n"
    "۶) /حریم‌خصوصی تنظیمات ذخیره‌شدهٔ همین گفتگو را نشان می‌دهد.\n\n"
    "پاسخ‌گویی فعلی داخلی و ساده است و هنوز مدل هوش مصنوعی خارجی متصل نشده است."
)

FAL_INFO = (
    "fal.ai یک سرویس ابری برای اجرای مدل‌های هوش مصنوعی تصویر، ویدئو و صداست.\n\n"
    "سرور VØRAX می‌تواند در آینده درخواست مجاز را به مدل انتخاب‌شده بفرستد. "
    "fal.ai میزبان ربات بله نیست.\n\n"
    "کلید FAL_KEY را فقط در بخش Environment/Secrets میزبان تنظیم کن؛ "
    "آن را در کد مرورگر، مخزن یا چت قرار نده.\n\n"
    "در این نسخه هیچ مدل یا درخواست پولی انتخاب و اجرا نشده است."
)

STATUS = (
    "وضعیت VØRAX 0.9.5:\n"
    "• داشبورد و API: پیاده‌سازی شده\n"
    "• ذخیرهٔ تنظیمات رضایت: پیاده‌سازی شده\n"
    "• وب‌هوک و فرمان‌های پایهٔ بله: آمادهٔ پیکربندی؛ نیازمند آزمون واقعی\n"
    "• گفت‌وگوی داخلی و تشخیص درخواست‌های ساده: فعال\n"
    "• اتصال به مدل زبانی هوش مصنوعی: هنوز انجام نشده\n"
    "• آزمون متنی با امتیاز و XP ذخیره‌شده: فعال\n"
    "• دوز دکمه‌ای و سنگ‌کاغذقیچی: دکمه‌ای در شاخهٔ توسعه\n"
    "• ۲۴ سرگرمی و فعالیت گروهی: پیاده‌سازی شده؛ نیازمند آزمون واقعی بله\n"
    "• نمایش و تنظیم قوانین گروه: فعال با فهرست مجاز مدیران\n"
    "• حذف پیام، سکوت و مسدودسازی: هنوز فعال نشده\n"
    "• رتبه‌بندی کاربران در هر گفتگو: فعال\n"
    "• بررسی پست‌های کانال و پیشنهاد واکنش: هنوز پیاده‌سازی نشده\n"
    "• پاسخ‌گویی به کامنت‌ها: هنوز پیاده‌سازی نشده\n"
    "• پردازش زندهٔ صدا و تصویر و تماس بله: متصل نیست"
)


def _clean(value: str) -> str:
    value = value.strip().replace("ي", "ی").replace("ك", "ک")
    for mark in ("\u200c", "\u200f", "\u0640"):
        value = value.replace(mark, " ")
    return " ".join(value.split()).lower()


def _chat_reply_base(message: str) -> str:
    text = _clean(message).strip(" ؟?!.,،")
    if not text:
        return "پیامت خالی بود. هر سؤالی داری بنویس تا راهنمایی‌ات کنم."
    if any(word in text for word in ("سلام", "درود", "صبح بخیر", "شب بخیر")):
        return "سلام! 👋 خوش اومدی. چه کمکی از دستم برمیاد؟ می‌تونی سؤالت رو مستقیم بنویسی یا بپرسی «چه کارهایی بلدی؟»"
    if any(phrase in text for phrase in ("چه کار", "چیکار", "امکانات", "بلدی", "کمک")):
        return "می‌تونم راهنمای فرمان‌ها رو نشون بدم، آزمون و معما اجرا کنم، وضعیت امکانات رو توضیح بدم و دربارهٔ حریم خصوصی راهنمایی کنم. برای فهرست کامل بنویس «راهنما». گفت‌وگوی آزادِ مبتنی بر مدل هوش مصنوعی هنوز متصل نشده."
    if any(word in text for word in ("بازی", "سرگرمی", "بازی کنیم")):
        return "حتماً! 🎮 برای آزمون دانستنی بنویس «آزمون» و برای معما بنویس «معما»."
    if any(word in text for word in ("معما", "چیستان")):
        return _riddle_text("1")
    if any(word in text for word in ("آزمون", "سؤال", "سوال", "کوییز")):
        return _quiz_text("1")
    if any(phrase in text for phrase in ("تو کی هستی", "اسمت چیه", "معرفی کن")):
        return ABOUT
    if any(word in text for word in ("وضعیت", "قابلیت", "فعال")):
        return STATUS
    if any(word in text for word in ("ممنون", "مرسی", "سپاس")):
        return "خواهش می‌کنم! هر وقت سؤال دیگری داشتی بنویس. 😊"
    return (
        "پیامت رو دریافت کردم. برای اینکه درست‌تر کمکت کنم، کمی بیشتر توضیح بده یا دقیق بگو "
        "چه چیزی می‌خوای بدونی.\n\n"
        "نکته: در حال حاضر پاسخ‌گویی من بر پایهٔ راهنمای داخلی است و هنوز به مدل زبانی "
        "هوش مصنوعی متصل نشده‌ام."
    )


def _chat_reply(message: str) -> str:
    """Add varied, context-sensitive conversational phrasing without claiming to know a user's feelings."""
    import random
    normalized = _clean(message)
    reply = _chat_reply_base(message)
    if any(word in normalized for word in ("ناراحتم", "غمگین", "حالم بده", "خسته شدم", "استرس", "نگرانم")):
        openers = ["متوجه‌ام؛ آروم و قدم‌به‌قدم پیش بریم. 🌿", "باشه، این بار با حوصله و بدون عجله بررسیش می‌کنیم. 🤍"]
    elif any(word in normalized for word in ("خخ", "😂", "شوخی", "باحال", "خنده")):
        openers = ["😂 خب، بریم ببینیم چی داریم!", "وای، این یکی حال‌وهوای شوخی داشت! 😄"]
    elif any(word in normalized for word in ("چرا", "چطور", "چجوری", "واقعاً", "جدی؟")):
        openers = ["🤔 سؤال جالبیه؛ بذار روشنش کنیم.", "اوه، بریم دقیق‌تر بررسیش کنیم! 🔎"]
    elif any(word in normalized for word in ("عالی", "دمت گرم", "مرسی", "ممنون", "خوبه")):
        openers = ["😎 خوشحالم که به کارت اومد!", "✨ عالیه؛ بزن بریم مرحلهٔ بعد."]
    else:
        openers = ["👀 خب، گوشم با توئه!", "🙂 بگو ببینم دقیقاً چی تو ذهنته؟", "🔎 بذار با هم بازش کنیم."]
    return random.choice(openers) + "\n" + reply


def handle_text(chat_key: str, text: str, user_key: str | None = None) -> str | None:
    # Consent is per sender, not shared by everyone in a group.
    consent_key = user_key or chat_key
    raw = text.strip()
    if not raw:
        return "پیامت خالی بود. هر سؤالی داری بنویس."
    command = raw.split()
    head = command[0].split("@", 1)[0].lower()
    if head in ("/پاسخ-واژه", "/جواب-ریاضی", "/پاسخ-ایموجی"):
        answer = _clean(" ".join(command[1:]))
        expected = {"/پاسخ-واژه": "کتاب", "/جواب-ریاضی": "56", "/پاسخ-ایموجی": "مدرسه"}[head]
        if answer.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")) == expected:
            return "✅ آفرین! پاسخ درست بود."
        return "هنوز درست نیست؛ یک بار دیگر فکر کن."
    extra = handle_group_fun(head, command[1:])
    if extra is not None:
        return extra[0] if isinstance(extra, tuple) else extra
    aliases = {
        "/start": "/start", "شروع": "/start", "/شروع": "/start",
        "/help": "/help", "راهنما": "/help", "/راهنما": "/help",
        "/guide": "/guide", "راهنمایی": "/guide", "/راهنمایی": "/guide", "/راهنما-شروع": "/guide",
        "/about": "/about", "درباره": "/about", "/درباره": "/about",
        "/status": "/status", "وضعیت": "/status", "/وضعیت": "/status",
        "/fal": "/fal", "/quiz": "/quiz", "آزمون": "/quiz", "/آزمون": "/quiz",
        "/بازی": "/games", "بازی": "/games", "/games": "/games",
        "/answer": "/answer", "/پاسخ": "/answer",
        "/رتبه": "/rank", "رتبه": "/rank", "/برترین‌ها": "/leaderboard", "برترین‌ها": "/leaderboard",
        "/riddle": "/riddle", "معما": "/riddle", "/معما": "/riddle",
        "/riddle-answer": "/riddle-answer", "/پاسخ-معما": "/riddle-answer",
        "/privacy": "/privacy", "/حریم‌خصوصی": "/privacy", "/حریم-خصوصی": "/privacy",
        "/consent": "/consent", "/رضایت": "/consent",
        "/دوز": "/ttt", "دوز": "/ttt", "/ttt": "/ttt",
        "/گروه": "/group", "گروه": "/group", "/group": "/group",
        "/قوانین": "/rules", "قوانین": "/rules", "/rules": "/rules",
        "/تنظیم-قوانین": "/set-rules", "/خوشامد": "/welcome",
        "/نظر": "/feedback", "/رأی": "/feedback", "/رای": "/feedback",
        "/آمار": "/stats", "/امار": "/stats",
    }
    head = aliases.get(head, head)
    if head == "/start":
        return WELCOME
    if head == "/help":
        return HELP
    if head == "/guide":
        return GUIDE
    if head == "/about":
        return ABOUT
    if head == "/fal":
        return FAL_INFO
    if head == "/status":
        return STATUS
    if head == "/games":
        return ("🎮 بخش سرگرمی VØRAX — بازی‌ها و فعالیت‌های گروهی\n/دوز — دوز دونفره\n/سنگ-کاغذ-قیچی — بازی دکمه‌ای\n"
                "/تاس — تاس مجازی | /تیم نام‌ها — تقسیم تیم\n/نوبت-تصادفی نام‌ها — ترتیب نوبت\n"
                "/پانتومیم — موضوع اجرا | /سؤال-گروه — موضوع گفتگو\n/داستان — داستان گروهی\n"
                "/چالش-کلمه — واژه‌یابی | /ایموجی — حدس ایموجی\n/ریاضی-سریع — چالش ریاضی\n"
                "/دانستنی — نکته کوتاه | /انرژی — پیام مثبت\n"
                "/این-یا-اون، /حدس-حیوان، /موضوع-نقاشی، /جمله-ناقص\n"
                "/اسم-کشور، /کلمه-زنجیره، /چیستان-سریع، /حافظه-کوتاه\n"
                "/تمرین-تمرکز، /ایده-گروهی، /نقش-بازی، /نظرسنجی-متنی\n/آزمون و /معما — بازی‌های امتیازی")
    if head == "/ttt":
        return "برای ساخت صفحهٔ دوز در گروه، /دوز را بفرست. یک نفر دیگر باید دکمهٔ «ورود به بازی» را بزند؛ سپس بازیکنان به نوبت خانه‌ها را انتخاب می‌کنند."
    if head == "/group":
        return ("👥 راهنمای گروه VØRAX\n/قوانین — نمایش قوانین ثبت‌شده\n/دوز — بازی دونفره با دکمه\n"
                "امتیاز و رتبهٔ هر گروه جدا نگهداری می‌شود.\n"
                "حذف پیام، سکوت و مسدودسازی هنوز فعال نیست.")
    if head == "/feedback":
        return "برای امتیازدادن به VØRAX دستور /نظر را بفرست تا دکمه‌های رأی نمایش داده شوند."
    if head == "/stats":
        return "برای دیدن آمار زندهٔ امروز گروه، دستور /آمار را بفرست."
    if head == "/rules":
        group_settings = get_group_settings(str(chat_key))
        return "📌 قوانین گروه\n" + (group_settings["rules_text"] or "هنوز قانونی برای این گروه ثبت نشده است.")
    trusted_admins = {item.strip() for item in settings.group_admin_ids.split(",") if item.strip()}
    sender_id = user_key.removeprefix("bale-user:") if user_key else ""
    if head in ("/set-rules", "/welcome") and sender_id not in trusted_admins:
        return "⛔ این دستور فقط برای مدیرانی فعال است که شناسه‌شان در تنظیمات امن سرور ثبت شده باشد."
    if head == "/set-rules":
        rules_text = " ".join(command[1:]).strip()
        if not rules_text:
            return "نمونه: /تنظیم-قوانین احترام اعضا، پرهیز از توهین و پیام تکراری"
        set_group_rules(str(chat_key), rules_text)
        return "✅ قوانین این گروه ذخیره شد. برای مشاهده /قوانین را بفرست."
    if head == "/welcome":
        if len(command) != 2 or command[1] not in ("روشن", "خاموش"):
            return "فرمت: /خوشامد روشن یا /خوشامد خاموش"
        set_group_welcome(str(chat_key), command[1] == "روشن")
        return "تنظیم خوشامدگویی ذخیره شد؛ ارسال خودکار پیام ورود هنوز به رویداد عضویت نیاز دارد."
    if head == "/quiz":
        quiz_id = _number(command[1]) if len(command) == 2 else ("1" if len(command) == 1 else None)
        if not quiz_id:
            return "شمارهٔ آزمون باید از ۱ تا ۴ باشد؛ نمونه: /آزمون ۳"
        if user_key:
            completed = start_quiz(str(chat_key), user_key, f"quiz-{quiz_id}")
            if completed:
                return _quiz_text(quiz_id) + "\n\n🏁 این آزمون را قبلاً با موفقیت گذرانده‌ای؛ امتیاز دوباره داده نمی‌شود."
        return _quiz_text(quiz_id)
    if head == "/answer":
        if len(command) not in (2, 3):
            return "فرمت: /پاسخ شماره‌گزینه شماره‌آزمون — نمونه: /پاسخ ۲ ۱"
        answer = _number(command[1])
        quiz_id = _number(command[2]) if len(command) == 3 else "1"
        if not answer or not quiz_id:
            return "شمارهٔ گزینه و آزمون باید از ۱ تا ۴ باشند."
        correct = QUIZZES[quiz_id][3]
        if answer == correct:
            if user_key:
                result = submit_quiz_answer(str(chat_key), user_key, f"quiz-{quiz_id}")
                if result["status"] == "not_started":
                    return f"اول /آزمون {quiz_id} را بفرست تا تلاش تو ثبت شود؛ بعد پاسخ بده."
                if result["status"] == "already_completed":
                    return "این آزمون را قبلاً پاسخ داده‌ای؛ امتیاز دوباره تعلق نمی‌گیرد. /رتبه"
                return (f"✅ درست است! {QUIZZES[quiz_id][4]}\n+۱۰ امتیاز و +۲۵ XP\n"
                        f"سطح: {result['level']} | امتیاز: {result['points']} | XP: {result['xp']}\n"
                        "برای رتبه بنویس /برترین‌ها.")
            return f"✅ درست است! {QUIZZES[quiz_id][4]}"
        return "این گزینه درست نیست؛ دوباره فکر کن یا آزمون را دوباره ببین."
    if head == "/rank":
        if not user_key:
            return "برای نمایش رتبهٔ شخصی، این فرمان را در گفتگویی بفرست که بله شناسهٔ فرستنده را ارسال می‌کند."
        stats = player_stats(str(chat_key), user_key)
        return (f"🏅 وضعیت شما در این گفتگو\nامتیاز: {stats['points']}\n"
                f"XP: {stats['xp']}\nسطح: {stats['level']}\n"
                f"پاسخ‌های درست: {stats['correct_answers']}")
    if head == "/leaderboard":
        rows = leaderboard(str(chat_key))
        if not rows:
            return "هنوز کسی امتیازی نگرفته است. /آزمون را شروع کن!"
        lines = ["🏆 برترین‌های این گفتگو"]
        for index, row in enumerate(rows, 1):
            label = "شما" if user_key and row['user_key'] == user_key else f"بازیکن {index}"
            lines.append(f"{index}) {label} — {row['points']} امتیاز | {row['xp']} XP")
        return "\n".join(lines)
    if head == "/riddle":
        riddle_id = _number(command[1]) if len(command) == 2 else ("1" if len(command) == 1 else None)
        if not riddle_id:
            return "شمارهٔ معما باید از ۱ تا ۴ باشد؛ نمونه: /معما ۲"
        if user_key and start_riddle(str(chat_key), user_key, f"riddle-{riddle_id}"):
            return _riddle_text(riddle_id) + "\n\n🏁 این معما را قبلاً حل کرده‌ای؛ امتیاز دوباره داده نمی‌شود."
        return _riddle_text(riddle_id)
    if head == "/riddle-answer":
        if len(command) < 2:
            return "نمونه: /پاسخ-معما ۱ گودال"
        riddle_id = _number(command[1]) if len(command) >= 3 else "1"
        answer = _clean(" ".join(command[2:])) if len(command) >= 3 else _clean(" ".join(command[1:]))
        if not riddle_id or not answer:
            return "فرمت: /پاسخ-معما شماره جواب — نمونه: /پاسخ-معما ۲ شانه"
        if answer in RIDDLES[riddle_id][1]:
            if user_key:
                result = submit_riddle_answer(str(chat_key), user_key, f"riddle-{riddle_id}")
                if result["status"] == "not_started":
                    return f"اول /معما {riddle_id} را بفرست تا تلاش تو ثبت شود؛ بعد پاسخ بده."
                if result["status"] == "already_completed":
                    return "این معما را قبلاً حل کرده‌ای؛ امتیاز دوباره تعلق نمی‌گیرد."
                return (f"🎉 آفرین! پاسخ درست است؛ +۵ امتیاز و +۱۰ XP.\n"
                        f"سطح: {result['level']} | امتیاز: {result['points']} | XP: {result['xp']}")
            return "🎉 آفرین! پاسخ درست است."
        return "این جواب با پاسخ معما جور نیست؛ دوباره امتحان کن!"
    if head == "/privacy":
        c = read_consent(consent_key)
        return (
            "تنظیمات رضایت ثبت‌شده برای حساب شما:\n"
            f"• پردازش صوت: {'مجاز' if c['audio_processing'] else 'غیرفعال'}\n"
            f"• پردازش تصویر: {'مجاز' if c['avatar_processing'] else 'غیرفعال'}\n\n"
            "این تنظیمات فقط ترجیح شما را ذخیره می‌کنند؛ هیچ رسانه‌ای در این نسخه پردازش نمی‌شود."
        )
    if head == "/consent":
        if len(command) == 3 and command[1].lower() in ("audio", "avatar") and command[2].lower() in ("on", "off"):
            kind, state = command[1].lower(), command[2].lower()
        elif len(command) == 3 and command[1] in ("صوت", "صدا", "تصویر") and command[2] in ("روشن", "خاموش"):
            kind = "audio" if command[1] in ("صوت", "صدا") else "avatar"
            state = "on" if command[2] == "روشن" else "off"
        else:
            return "فرمت: /رضایت صوت روشن یا /رضایت تصویر خاموش"
        current = read_consent(consent_key)
        audio = current["audio_processing"]
        avatar = current["avatar_processing"]
        enabled = state == "on"
        if kind == "audio":
            audio = enabled
        else:
            avatar = enabled
        save_consent(consent_key, audio, avatar)
        return "ترجیح شما ذخیره شد. توجه: موتور پردازش رسانه هنوز فعال نیست."
    if head.startswith("/"):
        return "این فرمان را نمی‌شناسم. برای دیدن فرمان‌های موجود بنویس «راهنما»."
    return _chat_reply(raw)
