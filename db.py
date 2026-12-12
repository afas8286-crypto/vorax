import sqlite3
from pathlib import Path
from app.config import settings


def connect():
    path = Path(settings.database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    with connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute('''CREATE TABLE IF NOT EXISTS consent (
            user_key TEXT PRIMARY KEY,
            audio INTEGER NOT NULL DEFAULT 0 CHECK(audio IN (0,1)),
            avatar INTEGER NOT NULL DEFAULT 0 CHECK(avatar IN (0,1)),
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS processed_updates (
            update_id INTEGER PRIMARY KEY,
            processed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS player_stats (
            chat_key TEXT NOT NULL,
            user_key TEXT NOT NULL,
            xp INTEGER NOT NULL DEFAULT 0 CHECK(xp >= 0),
            points INTEGER NOT NULL DEFAULT 0 CHECK(points >= 0),
            correct_answers INTEGER NOT NULL DEFAULT 0 CHECK(correct_answers >= 0),
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(chat_key, user_key)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS quiz_sessions (
            chat_key TEXT NOT NULL,
            user_key TEXT NOT NULL,
            quiz_id TEXT NOT NULL,
            completed INTEGER NOT NULL DEFAULT 0 CHECK(completed IN (0,1)),
            PRIMARY KEY(chat_key, user_key, quiz_id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS ttt_games (
            game_id TEXT PRIMARY KEY,
            chat_key TEXT NOT NULL,
            creator_key TEXT NOT NULL,
            opponent_key TEXT,
            board TEXT NOT NULL DEFAULT '---------',
            turn TEXT NOT NULL DEFAULT 'X',
            status TEXT NOT NULL DEFAULT 'waiting',
            winner TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )''')
        db.execute('''CREATE INDEX IF NOT EXISTS idx_ttt_chat_status ON ttt_games(chat_key,status)''')
        db.execute('''CREATE TABLE IF NOT EXISTS group_settings (
            chat_key TEXT PRIMARY KEY,
            rules_text TEXT NOT NULL DEFAULT '',
            welcome_enabled INTEGER NOT NULL DEFAULT 1 CHECK(welcome_enabled IN (0,1)),
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS riddle_sessions (
            chat_key TEXT NOT NULL,
            user_key TEXT NOT NULL,
            riddle_id TEXT NOT NULL,
            completed INTEGER NOT NULL DEFAULT 0 CHECK(completed IN (0,1)),
            PRIMARY KEY(chat_key, user_key, riddle_id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS group_daily_stats (
            chat_key TEXT NOT NULL,
            day TEXT NOT NULL,
            messages INTEGER NOT NULL DEFAULT 0,
            joins INTEGER NOT NULL DEFAULT 0,
            leaves INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(chat_key, day)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS bot_feedback (
            user_key TEXT PRIMARY KEY,
            rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS group_members (
            chat_key TEXT NOT NULL, user_id TEXT NOT NULL, first_name TEXT NOT NULL,
            username TEXT NOT NULL DEFAULT '', last_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(chat_key,user_id)
        )''')


def save_consent(user_key: str, audio: bool, avatar: bool):
    with connect() as db:
        db.execute('''INSERT INTO consent(user_key,audio,avatar,updated_at)
            VALUES(?,?,?,CURRENT_TIMESTAMP)
            ON CONFLICT(user_key) DO UPDATE SET audio=excluded.audio,
            avatar=excluded.avatar, updated_at=CURRENT_TIMESTAMP''',
            (user_key, int(audio), int(avatar)))


def read_consent(user_key: str):
    with connect() as db:
        row = db.execute("SELECT audio,avatar,updated_at FROM consent WHERE user_key=?", (user_key,)).fetchone()
    if row is None:
        return {"audio_processing": False, "avatar_processing": False, "updated_at": None}
    return {"audio_processing": bool(row["audio"]), "avatar_processing": bool(row["avatar"]), "updated_at": row["updated_at"]}


def delete_consent(user_key: str):
    with connect() as db:
        cur = db.execute("DELETE FROM consent WHERE user_key=?", (user_key,))
        return cur.rowcount > 0


def mark_update_processed(update_id: int) -> bool:
    """Atomically claim an update; False means it was already handled."""
    with connect() as db:
        cur = db.execute("INSERT OR IGNORE INTO processed_updates(update_id) VALUES(?)", (update_id,))
        return cur.rowcount == 1


def log_event(event_type: str, detail: str = ""):
    with connect() as db:
        db.execute("INSERT INTO events(event_type,detail) VALUES(?,?)", (event_type[:80], detail[:300]))


def recent_events(limit: int = 20):
    limit = max(1, min(int(limit), 50))
    with connect() as db:
        rows = db.execute("SELECT event_type,detail,created_at FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def unmark_update_processed(update_id: int):
    with connect() as db:
        db.execute("DELETE FROM processed_updates WHERE update_id=?", (update_id,))



def start_quiz(chat_key: str, user_key: str, quiz_id: str = "security-basics"):
    """Create a one-time quiz attempt; a completed quiz cannot be farmed again."""
    with connect() as db:
        db.execute(
            "INSERT OR IGNORE INTO quiz_sessions(chat_key,user_key,quiz_id,completed) VALUES(?,?,?,0)",
            (chat_key, user_key, quiz_id),
        )
        row = db.execute(
            "SELECT completed FROM quiz_sessions WHERE chat_key=? AND user_key=? AND quiz_id=?",
            (chat_key, user_key, quiz_id),
        ).fetchone()
    return bool(row and row["completed"])


def submit_quiz_answer(chat_key: str, user_key: str, quiz_id: str = "security-basics"):
    """Award points atomically once for a correct answer to an active quiz."""
    with connect() as db:
        row = db.execute(
            "SELECT completed FROM quiz_sessions WHERE chat_key=? AND user_key=? AND quiz_id=?",
            (chat_key, user_key, quiz_id),
        ).fetchone()
        if row is None:
            return {"status": "not_started"}
        if row["completed"]:
            return {"status": "already_completed"}
        claimed = db.execute(
            "UPDATE quiz_sessions SET completed=1 WHERE chat_key=? AND user_key=? AND quiz_id=? AND completed=0",
            (chat_key, user_key, quiz_id),
        )
        if claimed.rowcount != 1:
            return {"status": "already_completed"}
        db.execute(
            '''INSERT INTO player_stats(chat_key,user_key,xp,points,correct_answers)
               VALUES(?,?,25,10,1)
               ON CONFLICT(chat_key,user_key) DO UPDATE SET
               xp=xp+25, points=points+10, correct_answers=correct_answers+1,
               updated_at=CURRENT_TIMESTAMP''',
            (chat_key, user_key),
        )
        stats = db.execute(
            "SELECT xp,points,correct_answers FROM player_stats WHERE chat_key=? AND user_key=?",
            (chat_key, user_key),
        ).fetchone()
    result = dict(stats)
    result["level"] = result["xp"] // 100 + 1
    result["status"] = "awarded"
    return result


def player_stats(chat_key: str, user_key: str):
    with connect() as db:
        row = db.execute(
            "SELECT xp,points,correct_answers FROM player_stats WHERE chat_key=? AND user_key=?",
            (chat_key, user_key),
        ).fetchone()
    stats = dict(row) if row else {"xp": 0, "points": 0, "correct_answers": 0}
    stats["level"] = stats["xp"] // 100 + 1
    return stats


def leaderboard(chat_key: str, limit: int = 10):
    limit = max(1, min(int(limit), 10))
    with connect() as db:
        rows = db.execute(
            '''SELECT user_key,xp,points,correct_answers FROM player_stats
               WHERE chat_key=? ORDER BY points DESC,xp DESC,correct_answers DESC LIMIT ?''',
            (chat_key, limit),
        ).fetchall()
    return [dict(row) for row in rows]



def start_riddle(chat_key: str, user_key: str, riddle_id: str = "first-riddle"):
    with connect() as db:
        db.execute(
            "INSERT OR IGNORE INTO riddle_sessions(chat_key,user_key,riddle_id,completed) VALUES(?,?,?,0)",
            (chat_key, user_key, riddle_id),
        )
        row = db.execute(
            "SELECT completed FROM riddle_sessions WHERE chat_key=? AND user_key=? AND riddle_id=?",
            (chat_key, user_key, riddle_id),
        ).fetchone()
    return bool(row and row["completed"])


def submit_riddle_answer(chat_key: str, user_key: str, riddle_id: str = "first-riddle"):
    with connect() as db:
        row = db.execute(
            "SELECT completed FROM riddle_sessions WHERE chat_key=? AND user_key=? AND riddle_id=?",
            (chat_key, user_key, riddle_id),
        ).fetchone()
        if row is None:
            return {"status": "not_started"}
        if row["completed"]:
            return {"status": "already_completed"}
        claimed = db.execute(
            "UPDATE riddle_sessions SET completed=1 WHERE chat_key=? AND user_key=? AND riddle_id=? AND completed=0",
            (chat_key, user_key, riddle_id),
        )
        if claimed.rowcount != 1:
            return {"status": "already_completed"}
        db.execute(
            '''INSERT INTO player_stats(chat_key,user_key,xp,points,correct_answers)
               VALUES(?,?,10,5,1)
               ON CONFLICT(chat_key,user_key) DO UPDATE SET
               xp=xp+10, points=points+5, correct_answers=correct_answers+1,
               updated_at=CURRENT_TIMESTAMP''',
            (chat_key, user_key),
        )
        stats = db.execute(
            "SELECT xp,points,correct_answers FROM player_stats WHERE chat_key=? AND user_key=?",
            (chat_key, user_key),
        ).fetchone()
    result = dict(stats)
    result["level"] = result["xp"] // 100 + 1
    result["status"] = "awarded"
    return result


def create_ttt_game(game_id: str, chat_key: str, creator_key: str):
    with connect() as db:
        db.execute(
            "INSERT INTO ttt_games(game_id,chat_key,creator_key) VALUES(?,?,?)",
            (game_id, chat_key, creator_key),
        )
    return get_ttt_game(game_id)


def get_ttt_game(game_id: str):
    with connect() as db:
        row = db.execute("SELECT * FROM ttt_games WHERE game_id=?", (game_id,)).fetchone()
    return dict(row) if row else None


def join_ttt_game(game_id: str, user_key: str):
    with connect() as db:
        row = db.execute("SELECT * FROM ttt_games WHERE game_id=?", (game_id,)).fetchone()
        if row is None:
            return {"status": "missing"}
        if row["status"] != "waiting":
            return {"status": "closed", "game": dict(row)}
        if user_key == row["creator_key"]:
            return {"status": "same_player", "game": dict(row)}
        changed = db.execute(
            "UPDATE ttt_games SET opponent_key=?,status='playing',updated_at=CURRENT_TIMESTAMP WHERE game_id=? AND status='waiting'",
            (user_key, game_id),
        ).rowcount
        updated = db.execute("SELECT * FROM ttt_games WHERE game_id=?", (game_id,)).fetchone()
        if changed != 1:
            return {"status": "closed", "game": dict(updated) if updated else None}
    return {"status": "joined", "game": dict(updated)}


def move_ttt_game(game_id: str, user_key: str, cell: int):
    wins = ((0,1,2),(3,4,5),(6,7,8),(0,3,6),(1,4,7),(2,5,8),(0,4,8),(2,4,6))
    if not isinstance(cell, int) or cell < 0 or cell > 8:
        return {"status": "invalid_cell"}
    with connect() as db:
        row = db.execute("SELECT * FROM ttt_games WHERE game_id=?", (game_id,)).fetchone()
        if row is None:
            return {"status": "missing"}
        game = dict(row)
        if game["status"] != "playing":
            return {"status": "closed", "game": game}
        mark = "X" if user_key == game["creator_key"] else "O" if user_key == game["opponent_key"] else None
        if mark is None:
            return {"status": "not_player", "game": game}
        if mark != game["turn"]:
            return {"status": "not_turn", "game": game}
        board = list(game["board"])
        if board[cell] != "-":
            return {"status": "occupied", "game": game}
        board[cell] = mark
        winner = mark if any(all(board[i] == mark for i in line) for line in wins) else None
        status = "won" if winner else "draw" if "-" not in board else "playing"
        next_turn = "O" if mark == "X" else "X"
        changed = db.execute(
            """UPDATE ttt_games SET board=?,turn=?,status=?,winner=?,updated_at=CURRENT_TIMESTAMP
               WHERE game_id=? AND status='playing' AND board=? AND turn=?""",
            ("".join(board), next_turn, status, winner, game_id, game["board"], mark),
        ).rowcount
        updated = db.execute("SELECT * FROM ttt_games WHERE game_id=?", (game_id,)).fetchone()
        if changed != 1:
            return {"status": "conflict", "game": dict(updated) if updated else None}
    return {"status": "moved", "game": dict(updated)}


def get_group_settings(chat_key: str):
    with connect() as db:
        row = db.execute("SELECT * FROM group_settings WHERE chat_key=?", (chat_key,)).fetchone()
    if row is None:
        return {"chat_key": chat_key, "rules_text": "", "welcome_enabled": True}
    result = dict(row)
    result["welcome_enabled"] = bool(result["welcome_enabled"])
    return result


def set_group_rules(chat_key: str, rules_text: str):
    rules_text = " ".join(rules_text.split())[:1500]
    with connect() as db:
        db.execute(
            """INSERT INTO group_settings(chat_key,rules_text) VALUES(?,?)
               ON CONFLICT(chat_key) DO UPDATE SET rules_text=excluded.rules_text,updated_at=CURRENT_TIMESTAMP""",
            (chat_key, rules_text),
        )
    return get_group_settings(chat_key)


def set_group_welcome(chat_key: str, enabled: bool):
    with connect() as db:
        db.execute(
            """INSERT INTO group_settings(chat_key,welcome_enabled) VALUES(?,?)
               ON CONFLICT(chat_key) DO UPDATE SET welcome_enabled=excluded.welcome_enabled,updated_at=CURRENT_TIMESTAMP""",
            (chat_key, int(enabled)),
        )
    return get_group_settings(chat_key)


def record_group_activity(chat_key: str, kind: str):
    """Record only events actually delivered to the webhook."""
    if kind not in ("message", "join", "leave"):
        return
    column = {"message": "messages", "join": "joins", "leave": "leaves"}[kind]
    with connect() as db:
        db.execute(
            f"""INSERT INTO group_daily_stats(chat_key,day,{column})
                VALUES(?,date('now'),1)
                ON CONFLICT(chat_key,day) DO UPDATE SET {column}={column}+1""",
            (str(chat_key),),
        )


def get_group_daily_stats(chat_key: str):
    with connect() as db:
        row = db.execute(
            "SELECT messages,joins,leaves,day FROM group_daily_stats WHERE chat_key=? AND day=date('now')",
            (str(chat_key),),
        ).fetchone()
    return dict(row) if row else {"messages": 0, "joins": 0, "leaves": 0, "day": None}


def save_bot_feedback(user_key: str, rating: int):
    if not isinstance(rating, int) or not 1 <= rating <= 5:
        raise ValueError("rating must be between 1 and 5")
    with connect() as db:
        db.execute(
            """INSERT INTO bot_feedback(user_key,rating,updated_at) VALUES(?,?,CURRENT_TIMESTAMP)
               ON CONFLICT(user_key) DO UPDATE SET rating=excluded.rating,updated_at=CURRENT_TIMESTAMP""",
            (str(user_key)[:120], rating),
        )
    return True


def feedback_summary():
    with connect() as db:
        row = db.execute("SELECT COUNT(*) AS votes, ROUND(AVG(rating),2) AS average FROM bot_feedback").fetchone()
    return {"votes": row["votes"], "average": row["average"]}


def remember_group_member(chat_key: str, user_id: str | None, first_name: str, username: str = ""):
    """Remember users the bot has actually seen in this group; no member scraping."""
    if not user_id:
        return
    name = " ".join(str(first_name or "عضو").split())[:80]
    handle = str(username or "").lstrip("@").strip()[:64]
    with connect() as db:
        db.execute('''INSERT INTO group_members(chat_key,user_id,first_name,username,last_seen)
            VALUES(?,?,?,?,CURRENT_TIMESTAMP)
            ON CONFLICT(chat_key,user_id) DO UPDATE SET first_name=excluded.first_name,
            username=excluded.username,last_seen=CURRENT_TIMESTAMP''',
            (str(chat_key), str(user_id)[:100], name, handle))


def get_seen_group_members(chat_key: str, limit: int = 20):
    limit = max(1, min(int(limit), 20))
    with connect() as db:
        rows = db.execute('''SELECT user_id,first_name,username FROM group_members
            WHERE chat_key=? ORDER BY last_seen DESC LIMIT ?''', (str(chat_key), limit)).fetchall()
    return [dict(row) for row in rows]


# Moderation exports are implemented in a separate module to keep the game DB focused.
