"""VORAX group moderation rules: deterministic, opt-in and fail-safe."""
from __future__ import annotations
import re, time
from db import connect

LOCKS = {"links", "forwards", "stickers", "gifs", "files", "media", "voice"}
URL_RE = re.compile(r"(?:https?://|www\.|t\.me/|ble\.ir/|bale\.ai/)", re.I)


def init_moderation_db():
    with connect() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS moderation_settings(
            chat_key TEXT NOT NULL, lock_key TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(chat_key,lock_key))''')
        db.execute('''CREATE TABLE IF NOT EXISTS moderation_filters(
            chat_key TEXT NOT NULL, phrase TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(chat_key,phrase))''')
        db.execute('''CREATE TABLE IF NOT EXISTS moderation_warnings(
            chat_key TEXT NOT NULL, user_id TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(chat_key,user_id))''')
        db.execute('''CREATE TABLE IF NOT EXISTS moderation_rate(
            chat_key TEXT NOT NULL, user_id TEXT NOT NULL, last_at REAL NOT NULL, burst INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY(chat_key,user_id))''')


def set_lock(chat: str, key: str, enabled: bool):
    init_moderation_db()
    if key not in LOCKS: raise ValueError("unknown lock")
    with connect() as db:
        db.execute('''INSERT INTO moderation_settings(chat_key,lock_key,enabled) VALUES(?,?,?)
          ON CONFLICT(chat_key,lock_key) DO UPDATE SET enabled=excluded.enabled''', (str(chat),key,int(enabled)))
    return enabled


def get_locks(chat: str):
    init_moderation_db()
    with connect() as db:
        rows = db.execute("SELECT lock_key,enabled FROM moderation_settings WHERE chat_key=?", (str(chat),)).fetchall()
    return {r['lock_key']: bool(r['enabled']) for r in rows}


def add_filter(chat: str, phrase: str):
    init_moderation_db()
    phrase = " ".join(str(phrase).split()).strip().casefold()
    if not 2 <= len(phrase) <= 64: raise ValueError("phrase length must be 2..64")
    with connect() as db:
        db.execute("INSERT OR IGNORE INTO moderation_filters(chat_key,phrase) VALUES(?,?)", (str(chat),phrase))
    return phrase


def remove_filter(chat: str, phrase: str):
    init_moderation_db()
    with connect() as db:
        return db.execute("DELETE FROM moderation_filters WHERE chat_key=? AND phrase=?", (str(chat)," ".join(phrase.split()).casefold())).rowcount > 0


def get_filters(chat: str):
    init_moderation_db()
    with connect() as db:
        return [r['phrase'] for r in db.execute("SELECT phrase FROM moderation_filters WHERE chat_key=? ORDER BY phrase", (str(chat),)).fetchall()]


def add_warning(chat: str, user: str):
    init_moderation_db()
    with connect() as db:
        db.execute('''INSERT INTO moderation_warnings(chat_key,user_id,count) VALUES(?,?,1)
          ON CONFLICT(chat_key,user_id) DO UPDATE SET count=count+1,updated_at=CURRENT_TIMESTAMP''',(str(chat),str(user)))
        row=db.execute("SELECT count FROM moderation_warnings WHERE chat_key=? AND user_id=?",(str(chat),str(user))).fetchone()
    return int(row['count'])


def warning_count(chat: str, user: str):
    init_moderation_db()
    with connect() as db:
        row=db.execute("SELECT count FROM moderation_warnings WHERE chat_key=? AND user_id=?",(str(chat),str(user))).fetchone()
    return int(row['count']) if row else 0


def inspect_message(chat: str, user: str, text: str, flags: dict):
    init_moderation_db()
    """Return a reason when a configured rule matches. Rate limit is 5 messages / 6 sec."""
    locks=get_locks(chat); text=(text or "").casefold()
    if locks.get('links') and URL_RE.search(text): return 'link'
    if locks.get('forwards') and flags.get('forwarded'): return 'forward'
    for key in ('stickers','gifs','files','media','voice'):
        if locks.get(key) and flags.get(key): return key
    for phrase in get_filters(chat):
        if phrase in text: return 'filtered_word'
    now=time.time()
    with connect() as db:
        row=db.execute("SELECT last_at,burst FROM moderation_rate WHERE chat_key=? AND user_id=?",(str(chat),str(user))).fetchone()
        if row and now-float(row['last_at']) < 6:
            burst=int(row['burst'])+1
        else: burst=1
        db.execute('''INSERT INTO moderation_rate(chat_key,user_id,last_at,burst) VALUES(?,?,?,?)
          ON CONFLICT(chat_key,user_id) DO UPDATE SET last_at=excluded.last_at,burst=excluded.burst''',(str(chat),str(user),now,burst))
    if burst > 5: return 'flood'
    return None
