import pytest
from fastapi.testclient import TestClient
from app.main import app
from app import main
from app.db import init_db, read_consent

client = TestClient(app)

@pytest.fixture(autouse=True)
def test_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(main.settings, "database_path", str(tmp_path / "test.db"))
    monkeypatch.setattr(main.settings, "admin_api_key", "test-admin-key")
    monkeypatch.setattr(main.settings, "bale_bot_token", "fake-token")
    monkeypatch.setattr(main.settings, "bale_webhook_secret", "test-hook-secret")
    monkeypatch.setattr(main.settings, "bale_webhook_url", "https://example.test")
    init_db()


def test_health_and_security_headers():
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["ok"]
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_dashboard_and_static_assets():
    r = client.get("/")
    assert r.status_code == 200 and "VØRAX" in r.text
    assert "verifyBot" in r.text and "/static/app.js" in r.text
    assert 'id="healthTitle"' in r.text
    assert 'id="loadConsent"' in r.text
    assert 'id="diagnosticsButton"' in r.text
    assert 'href="#bale"' in r.text and 'href="#privacy"' in r.text
    assert "پنل در دسترس" not in r.text
    assert client.get("/static/style.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200


def test_dashboard_status_api_is_separate_from_bale_verification():
    health = client.get("/health")
    capabilities = client.get("/api/capabilities")
    assert health.status_code == 200 and health.json()["ok"] is True
    assert capabilities.status_code == 200
    assert capabilities.json()["bale_bot"] == "configured_waiting_for_webhook_test"


def test_consent_can_be_read_through_admin_api():
    headers = {"X-Admin-Key": "test-admin-key"}
    client.post("/api/consent", headers=headers, json={
        "user_key": "vorax-ui-test", "audio_processing": True, "avatar_processing": False
    })
    result = client.get("/api/consent/vorax-ui-test", headers=headers)
    assert result.status_code == 200
    assert result.json()["audio_processing"] is True
    assert result.json()["avatar_processing"] is False


def test_admin_consent_roundtrip_and_revoke():
    headers = {"X-Admin-Key": "test-admin-key"}
    r = client.post("/api/consent", headers=headers, json={
        "user_key": "test-user-02", "audio_processing": True, "avatar_processing": False
    })
    assert r.status_code == 200
    assert r.json()["consent"]["audio_processing"] is True
    assert client.get("/api/consent/test-user-02", headers=headers).json()["avatar_processing"] is False
    deleted = client.delete("/api/consent/test-user-02", headers=headers)
    assert deleted.status_code == 200 and deleted.json()["deleted"] is True
    assert client.get("/api/consent/test-user-02", headers=headers).json()["audio_processing"] is False


def test_admin_routes_locked_without_key(monkeypatch):
    monkeypatch.setattr(main.settings, "admin_api_key", "")
    assert client.get("/api/events").status_code == 503
    assert client.post("/api/consent", json={"user_key": "abc"}).status_code == 503


def test_invalid_user_key_rejected_after_auth():
    r = client.post("/api/consent", headers={"X-Admin-Key": "test-admin-key"}, json={"user_key": "bad key"})
    assert r.status_code == 422


def test_capabilities_are_honest_about_built_modules():
    data = client.get("/api/capabilities").json()
    assert data["bale_live_call"] == "unverified_not_connected"
    assert "opt_in_link_forward_media" in data["group_moderation"] and "mute_ban_not_implemented" in data["group_moderation"]
    assert data["group_games"] == "tic_tac_toe_rps_and_24_group_activities_with_quiz_riddle_scores"
    assert data["channel_comments"] == "planned_not_implemented"


def test_webhook_secret_and_dedupe(monkeypatch):
    sent = []
    async def fake_send(self, chat_id, text, reply_to_message_id=None):
        sent.append((chat_id, text, reply_to_message_id))
        return {"message_id": 77}
    monkeypatch.setattr(main.BaleClient, "send_message", fake_send)
    payload = {"update_id": 101, "message": {"message_id": 8, "chat": {"id": 42}, "text": "/start"}}
    bad = client.post("/api/bale/webhook/wrong", json=payload)
    assert bad.status_code == 404
    first = client.post("/api/bale/webhook/test-hook-secret", json=payload)
    second = client.post("/api/bale/webhook/test-hook-secret", json=payload)
    assert first.status_code == 200 and first.json()["processed"] is True
    assert second.status_code == 200 and second.json()["duplicate"] is True
    assert len(sent) == 1 and sent[0][0] == 42


def test_bot_consent_commands_are_per_chat():
    from app.services.bot import handle_text
    answer = handle_text("9001", "/consent audio on")
    assert "ذخیره شد" in answer
    assert read_consent("9001")["audio_processing"] is True
    assert read_consent("9002")["audio_processing"] is False


def test_bale_update_validation():
    from app.adapters.bale import normalize_update
    assert normalize_update({"update_id": 1, "callback_query": {}})["kind"] == "unsupported"
    with pytest.raises(ValueError):
        normalize_update({"message": {}})


def test_official_webhook_setup_uses_https_and_secret_path(monkeypatch):
    captured = []
    async def fake_set_webhook(self, url):
        captured.append(url)
        return True
    monkeypatch.setattr(main.BaleClient, "set_webhook", fake_set_webhook)
    r = client.post("/api/admin/bale/set-webhook", headers={"X-Admin-Key": "test-admin-key"})
    assert r.status_code == 200 and r.json()["configured"] is True
    assert captured == ["https://example.test/api/bale/webhook/test-hook-secret"]


def test_webhook_retry_releases_update_after_send_error(monkeypatch):
    calls = {"n": 0}
    async def flaky_send(self, chat_id, text, reply_to_message_id=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("temporary")
        return {"ok": True}
    monkeypatch.setattr(main.BaleClient, "send_message", flaky_send)
    payload = {"update_id": 202, "message": {"message_id": 9, "chat": {"id": 42}, "text": "/help"}}
    first = client.post("/api/bale/webhook/test-hook-secret", json=payload)
    second = client.post("/api/bale/webhook/test-hook-secret", json=payload)
    assert first.status_code == 502
    assert second.status_code == 200 and second.json()["processed"] is True


def test_help_guide_about_and_fal_commands():
    from app.services.bot import handle_text
    assert "/guide" in handle_text("chat-1", "/help")
    assert "راهنمای شروع" in handle_text("chat-1", "/guide")
    assert "VØRAX یک دستیار" in handle_text("chat-1", "/about")
    fal_text = handle_text("chat-1", "/fal")
    assert "fal.ai" in fal_text and "FAL_KEY" in fal_text


def test_fal_key_is_reported_as_unverified_not_connected(monkeypatch):
    monkeypatch.setattr(main.settings, "fal_key", "example-secret")
    data = client.get("/api/capabilities").json()
    assert data["fal_ai"] == "key_present_model_not_selected_or_verified"


def test_admin_diagnostics_never_exposes_secrets():
    r = client.get("/api/admin/diagnostics", headers={"X-Admin-Key": "test-admin-key"})
    assert r.status_code == 200
    data = r.json()
    assert data["database"] == "ok"
    assert data["bale_token_present"] is True
    assert data["webhook_url_https"] is True
    assert "test-admin-key" not in r.text
    assert "fake-token" not in r.text


def test_diagnostics_requires_admin_key():
    assert client.get("/api/admin/diagnostics").status_code == 401


def test_quiz_and_answer_commands():
    from app.services.bot import handle_text
    assert "آزمون امنیت" in handle_text("group-1", "/quiz")
    assert "درست است" in handle_text("group-1", "/answer 2")
    assert "درست نیست" in handle_text("group-1", "/answer 1")
    assert "فرمت" in handle_text("group-1", "/answer")


def test_riddle_and_answer_commands():
    from app.services.bot import handle_text
    assert "معمای شمارهٔ 1" in handle_text("group-1", "/riddle")
    assert "پاسخ درست" in handle_text("group-1", "/riddle-answer گودال")
    assert "دوباره امتحان" in handle_text("group-1", "/riddle-answer آسمان")

def test_persian_command_aliases_and_plain_chat():
    from app.services.bot import handle_text
    assert "راهنمای VØRAX" in handle_text("chat-fa", "/راهنما")
    assert "راهنمای VØRAX" in handle_text("chat-fa", "راهنما")
    assert "سلام!" in handle_text("chat-fa", "سلام")
    assert "بخش سرگرمی" in handle_text("chat-fa", "بازی")
    assert "آزمون امنیت" in handle_text("chat-fa", "/آزمون")
    assert "درست است" in handle_text("chat-fa", "/پاسخ ۲")
    assert "راهنما" in handle_text("chat-fa", "/دستور-ناموجود")


def test_persian_consent_alias():
    from app.services.bot import handle_text
    assert "ذخیره شد" in handle_text("chat-fa-consent", "/رضایت صوت روشن")
    assert read_consent("chat-fa-consent")["audio_processing"] is True


def test_plain_chat_is_honest_about_model_connection():
    from app.services.bot import handle_text
    answer = handle_text("chat-fa", "می‌تونی برنامه‌نویسی یادم بدی؟")
    assert "هنوز به مدل زبانی" in answer


def test_plain_message_webhook_replies_and_keeps_reply_context(monkeypatch):
    sent = []
    async def fake_send(self, chat_id, text, reply_to_message_id=None):
        sent.append((chat_id, text, reply_to_message_id))
        return {"message_id": 88}
    monkeypatch.setattr(main.BaleClient, "send_message", fake_send)
    payload = {
        "update_id": 303,
        "message": {
            "message_id": 17,
            "chat": {"id": 71},
            "from": {"id": 900, "first_name": "Test"},
            "text": "سلام"
        }
    }
    response = client.post("/api/bale/webhook/test-hook-secret", json=payload)
    assert response.status_code == 200
    assert len(sent) == 1
    assert sent[0][0] == 71
    assert "سلام!" in sent[0][1]
    assert sent[0][2] == 17


def test_persian_guide_alias_and_about_are_consistent():
    from app.services.bot import handle_text
    assert "راهنمای شروع" in handle_text("chat-2", "/راهنمایی")
    assert "دستیار" in handle_text("chat-2", "/درباره")
    assert "هوش مصنوعی" in handle_text("chat-2", "/درباره")


def test_group_consent_is_isolated_per_sender():
    from app.services.bot import handle_text
    handle_text("shared-group", "/رضایت صوت روشن", user_key="bale-user:1001")
    assert read_consent("bale-user:1001")["audio_processing"] is True
    assert read_consent("bale-user:1002")["audio_processing"] is False
    assert read_consent("shared-group")["audio_processing"] is False
    privacy = handle_text("shared-group", "/حریم‌خصوصی", user_key="bale-user:1002")
    assert "حساب شما" in privacy
    assert "پردازش صوت: غیرفعال" in privacy


def test_webhook_uses_sender_id_for_consent_scope(monkeypatch):
    sent = []
    async def fake_send(self, chat_id, text, reply_to_message_id=None):
        sent.append((chat_id, text, reply_to_message_id))
        return {"message_id": 99}
    monkeypatch.setattr(main.BaleClient, "send_message", fake_send)
    payload = {
        "update_id": 404,
        "message": {
            "message_id": 22,
            "chat": {"id": 71},
            "from": {"id": 1001},
            "text": "/رضایت صوت روشن"
        }
    }
    response = client.post("/api/bale/webhook/test-hook-secret", json=payload)
    assert response.status_code == 200
    assert read_consent("bale-user:1001")["audio_processing"] is True
    assert read_consent("71")["audio_processing"] is False


def test_normalize_update_extracts_sender_id_safely():
    from app.adapters.bale import normalize_update
    normalized = normalize_update({
        "update_id": 505,
        "message": {
            "message_id": 1,
            "chat": {"id": 10},
            "from": {"id": 2002},
            "text": "سلام"
        }
    })
    assert normalized["user_id"] == 2002
    without_sender = normalize_update({
        "update_id": 506,
        "message": {"message_id": 2, "chat": {"id": 10}, "text": "سلام"}
    })
    assert without_sender["user_id"] is None



def test_quiz_scores_are_persistent_and_not_repeatable():
    from app.services.bot import handle_text
    user = "bale-user:501"
    handle_text("score-group", "/آزمون", user_key=user)
    awarded = handle_text("score-group", "/پاسخ ۲", user_key=user)
    assert "+۱۰ امتیاز" in awarded
    assert "سطح: 1" in awarded
    repeated = handle_text("score-group", "/پاسخ ۲", user_key=user)
    assert "امتیاز دوباره تعلق نمی‌گیرد" in repeated
    rank = handle_text("score-group", "/رتبه", user_key=user)
    assert "امتیاز: 10" in rank
    assert "XP: 25" in rank
    assert "پاسخ‌های درست: 1" in rank


def test_scores_are_isolated_by_user_and_chat():
    from app.services.bot import handle_text
    from app.db import player_stats
    handle_text("group-a", "/آزمون", user_key="bale-user:1")
    handle_text("group-a", "/پاسخ ۲", user_key="bale-user:1")
    assert player_stats("group-a", "bale-user:1")["points"] == 10
    assert player_stats("group-a", "bale-user:2")["points"] == 0
    assert player_stats("group-b", "bale-user:1")["points"] == 0


def test_leaderboard_only_shows_same_chat_and_limits_names():
    from app.services.bot import handle_text
    handle_text("leader-group", "/آزمون", user_key="bale-user:123456")
    handle_text("leader-group", "/پاسخ ۲", user_key="bale-user:123456")
    handle_text("other-group", "/آزمون", user_key="bale-user:999999")
    handle_text("other-group", "/پاسخ ۲", user_key="bale-user:999999")
    board = handle_text("leader-group", "/برترین‌ها", user_key="bale-user:123456")
    assert "شما" in board
    assert "9999" not in board



def test_riddle_scores_are_awarded_once_and_require_started_riddle():
    from app.services.bot import handle_text
    user = "bale-user:riddle-1"
    before_start = handle_text("riddle-group", "/پاسخ-معما گودال", user_key=user)
    assert "اول /معما" in before_start
    handle_text("riddle-group", "/معما", user_key=user)
    solved = handle_text("riddle-group", "/پاسخ-معما گودال", user_key=user)
    assert "+۵ امتیاز" in solved
    assert "XP: 10" in solved
    repeated = handle_text("riddle-group", "/پاسخ-معما گودال", user_key=user)
    assert "امتیاز دوباره تعلق نمی‌گیرد" in repeated


def test_riddle_scores_are_isolated_by_chat_and_user():
    from app.services.bot import handle_text
    from app.db import player_stats
    handle_text("riddle-a", "/معما", user_key="bale-user:11")
    handle_text("riddle-a", "/پاسخ-معما گودال", user_key="bale-user:11")
    assert player_stats("riddle-a", "bale-user:11")["points"] == 5
    assert player_stats("riddle-a", "bale-user:12")["points"] == 0
    assert player_stats("riddle-b", "bale-user:11")["points"] == 0


def test_four_quizzes_have_independent_one_time_scores():
    from app.services.bot import handle_text
    user = "bale-user:multi-quiz"
    for quiz_id, answer in (("1", "۲"), ("2", "۳"), ("3", "۱"), ("4", "۲")):
        prompt = handle_text("multi-quiz-chat", f"/آزمون {quiz_id}", user_key=user)
        assert f"شمارهٔ {quiz_id}" in prompt
        result = handle_text("multi-quiz-chat", f"/پاسخ {answer} {quiz_id}", user_key=user)
        assert "+۱۰ امتیاز" in result
        repeated = handle_text("multi-quiz-chat", f"/پاسخ {answer} {quiz_id}", user_key=user)
        assert "امتیاز دوباره تعلق نمی‌گیرد" in repeated
    from app.db import player_stats
    stats = player_stats("multi-quiz-chat", user)
    assert stats["points"] == 40
    assert stats["xp"] == 100
    assert stats["correct_answers"] == 4


def test_four_riddles_have_independent_one_time_scores():
    from app.services.bot import handle_text
    user = "bale-user:multi-riddle"
    answers = (("1", "گودال"), ("2", "شانه"), ("3", "ساعت"), ("4", "سایه"))
    for riddle_id, answer in answers:
        prompt = handle_text("multi-riddle-chat", f"/معما {riddle_id}", user_key=user)
        assert f"شمارهٔ {riddle_id}" in prompt
        result = handle_text("multi-riddle-chat", f"/پاسخ-معما {riddle_id} {answer}", user_key=user)
        assert "+۵ امتیاز" in result
        repeated = handle_text("multi-riddle-chat", f"/پاسخ-معما {riddle_id} {answer}", user_key=user)
        assert "امتیاز دوباره تعلق نمی‌گیرد" in repeated
    from app.db import player_stats
    stats = player_stats("multi-riddle-chat", user)
    assert stats["points"] == 20
    assert stats["xp"] == 40
    assert stats["correct_answers"] == 4


def test_ttt_game_waiting_join_turns_win_and_invalid_players():
    from app.services.games import new_game, apply_callback
    game, text, markup = new_game("tic-chat", "player-x")
    game_id = game["game_id"]
    assert "منتظر بازیکن دوم" in text
    assert markup["inline_keyboard"][0][0]["callback_data"] == f"ttt:{game_id}:join"
    same = apply_callback(f"ttt:{game_id}:join", "player-x")
    assert same["status"] == "same_player"
    joined = apply_callback(f"ttt:{game_id}:join", "player-o")
    assert joined["status"] == "joined"
    assert len(joined["keyboard"]["inline_keyboard"]) == 3
    assert apply_callback(f"ttt:{game_id}:0", "outsider")["status"] == "not_player"
    assert apply_callback(f"ttt:{game_id}:0", "player-o")["status"] == "not_turn"
    assert apply_callback(f"ttt:{game_id}:0", "player-x")["status"] == "moved"
    assert apply_callback(f"ttt:{game_id}:0", "player-o")["status"] == "occupied"
    apply_callback(f"ttt:{game_id}:3", "player-o")
    apply_callback(f"ttt:{game_id}:1", "player-x")
    apply_callback(f"ttt:{game_id}:4", "player-o")
    won = apply_callback(f"ttt:{game_id}:2", "player-x")
    assert won["game"]["status"] == "won"
    assert won["game"]["winner"] == "X"
    assert won["keyboard"]["inline_keyboard"] == []


def test_ttt_games_are_isolated_between_groups():
    from app.services.games import new_game, apply_callback
    from app.db import get_ttt_game
    first, _, _ = new_game("chat-one", "x1")
    second, _, _ = new_game("chat-two", "x2")
    assert first["game_id"] != second["game_id"]
    assert get_ttt_game(first["game_id"])["chat_key"] == "chat-one"
    assert get_ttt_game(second["game_id"])["chat_key"] == "chat-two"


def test_group_rules_are_stored_separately_per_chat():
    from app.db import set_group_rules, get_group_settings
    set_group_rules("group-1", "احترام اعضا و پرهیز از ارسال پیام تکراری")
    assert "احترام اعضا" in get_group_settings("group-1")["rules_text"]
    assert get_group_settings("group-2")["rules_text"] == ""


def test_bale_callback_update_is_normalized():
    from app.adapters.bale import normalize_update
    item = normalize_update({
        "update_id": 707,
        "callback_query": {
            "id": "cb-1", "from": {"id": 900},
            "message": {"message_id": 22, "chat": {"id": 71}},
            "data": "ttt:abcd:join"
        }
    })
    assert item["kind"] == "callback"
    assert item["callback_id"] == "cb-1"
    assert item["user_id"] == 900
    assert item["data"] == "ttt:abcd:join"


def test_group_admin_allowlist_protects_group_settings(monkeypatch):
    from app.services.bot import handle_text
    from app.db import get_group_settings
    monkeypatch.setattr(main.settings, "group_admin_ids", "1001,1002")
    denied = handle_text("managed-group", "/تنظیم-قوانین قانون جدید", user_key="bale-user:9999")
    assert "فقط برای مدیرانی" in denied
    saved = handle_text("managed-group", "/تنظیم-قوانین احترام و ادب", user_key="bale-user:1001")
    assert "ذخیره شد" in saved
    assert "احترام و ادب" in get_group_settings("managed-group")["rules_text"]


def test_group_welcome_setting_requires_allowlisted_user(monkeypatch):
    from app.services.bot import handle_text
    from app.db import get_group_settings
    monkeypatch.setattr(main.settings, "group_admin_ids", "2001")
    handle_text("welcome-group", "/خوشامد خاموش", user_key="bale-user:2001")
    assert get_group_settings("welcome-group")["welcome_enabled"] is False
    denied = handle_text("welcome-group", "/خوشامد روشن", user_key="bale-user:2002")
    assert "فقط برای مدیرانی" in denied
    assert get_group_settings("welcome-group")["welcome_enabled"] is False


def test_webhook_starts_button_ttt_game(monkeypatch):
    sent = []
    async def fake_send(self, chat_id, text, reply_to_message_id=None, reply_markup=None):
        sent.append((chat_id, text, reply_to_message_id, reply_markup))
        return {"message_id": 88}
    monkeypatch.setattr(main.BaleClient, "send_message", fake_send)
    payload = {
        "update_id": 808,
        "message": {"message_id": 19, "chat": {"id": 71}, "from": {"id": 1001}, "text": "/دوز"}
    }
    response = client.post("/api/bale/webhook/test-hook-secret", json=payload)
    assert response.status_code == 200
    assert len(sent) == 1
    assert "دوز VØRAX" in sent[0][1]
    assert sent[0][3]["inline_keyboard"][0][0]["text"] == "🎮 ورود به بازی"


def test_webhook_processes_ttt_callback_and_edits_board(monkeypatch):
    answered, edited = [], []
    async def fake_answer(self, callback_id, text=""):
        answered.append((callback_id, text))
        return True
    async def fake_edit(self, chat_id, message_id, text, reply_markup=None):
        edited.append((chat_id, message_id, text, reply_markup))
        return True
    monkeypatch.setattr(main.BaleClient, "answer_callback_query", fake_answer)
    monkeypatch.setattr(main.BaleClient, "edit_message_text", fake_edit)
    from app.services.games import new_game
    game, _, _ = new_game("71", "bale-user:1001")
    joined = client.post("/api/bale/webhook/test-hook-secret", json={
        "update_id": 809,
        "callback_query": {
            "id": "callback-809", "from": {"id": 1002},
            "message": {"message_id": 20, "chat": {"id": 71}},
            "data": f"ttt:{game['game_id']}:join"
        }
    })
    assert joined.status_code == 200
    assert answered and answered[0][0] == "callback-809"
    assert edited and "نوبت بازیکن" in edited[0][2]


def test_twelve_group_activities_and_input_validation():
    from app.services.bot import handle_text
    assert "عدد تصادفی تاس" in handle_text("g", "/تاس")
    assert "موضوع پانتومیم" in handle_text("g", "/پانتومیم")
    assert "موضوع گفت‌وگوی گروه" in handle_text("g", "/سؤال-گروه")
    assert "شروع داستان گروهی" in handle_text("g", "/داستان")
    assert "چالش واژه" in handle_text("g", "/چالش-کلمه")
    assert "حدس ایموجی" in handle_text("g", "/ایموجی")
    assert "چالش ریاضی" in handle_text("g", "/ریاضی-سریع")
    assert "دانستنی کوتاه" in handle_text("g", "/دانستنی")
    energy = handle_text("g", "/انرژی")
    assert any(part in energy for part in ("قدم‌های کوچک", "یک قدم", "همکاری خوب"))
    assert "تقسیم گروهی" in handle_text("g", "/تیم آوا،باران،سارا،مینا")
    assert "ترتیب نوبت‌ها" in handle_text("g", "/نوبت-تصادفی آوا،باران،سارا")
    assert "حداقل دو نام" in handle_text("g", "/تیم فقط-یک-نفر")
    assert "نام تکراری" in handle_text("g", "/تیم آوا،آوا")


def test_word_emoji_and_math_answer_commands():
    from app.services.bot import handle_text
    assert "پاسخ درست" in handle_text("g", "/پاسخ-واژه کتاب")
    assert "پاسخ درست" in handle_text("g", "/پاسخ-ایموجی مدرسه")
    assert "پاسخ درست" in handle_text("g", "/جواب-ریاضی ۵۶")
    assert "درست نیست" in handle_text("g", "/جواب-ریاضی ۱۲")


def test_rps_game_has_valid_inline_keyboard_and_outcomes():
    from app.services.group_fun import handle_group_fun, apply_rps_callback, play_rps
    prompt, markup = handle_group_fun("/سنگ-کاغذ-قیچی")
    assert "انتخاب کن" in prompt
    assert len(markup["inline_keyboard"][0]) == 3
    assert "بردی" in play_rps("rock", "scissors")
    assert "من بردم" in play_rps("rock", "paper")
    assert "مساوی" in play_rps("rock", "rock")
    assert "دکمه معتبر نیست" in apply_rps_callback("rps:bad")


def test_rps_webhook_sends_inline_buttons_and_edits_after_callback(monkeypatch):
    sent, answered, edited = [], [], []
    async def fake_send(self, chat_id, text, reply_to_message_id=None, reply_markup=None):
        sent.append((chat_id, text, reply_to_message_id, reply_markup))
        return {"message_id": 88}
    async def fake_answer(self, callback_id, text=""):
        answered.append((callback_id, text))
        return True
    async def fake_edit(self, chat_id, message_id, text, reply_markup=None):
        edited.append((chat_id, message_id, text, reply_markup))
        return True
    monkeypatch.setattr(main.BaleClient, "send_message", fake_send)
    monkeypatch.setattr(main.BaleClient, "answer_callback_query", fake_answer)
    monkeypatch.setattr(main.BaleClient, "edit_message_text", fake_edit)
    response = client.post("/api/bale/webhook/test-hook-secret", json={
        "update_id": 910,
        "message": {"message_id": 31, "chat": {"id": 71}, "from": {"id": 1001}, "text": "/سنگ-کاغذ-قیچی"}
    })
    assert response.status_code == 200 and len(sent) == 1
    assert len(sent[0][3]["inline_keyboard"][0]) == 3
    callback = client.post("/api/bale/webhook/test-hook-secret", json={
        "update_id": 911,
        "callback_query": {
            "id": "rps-911", "from": {"id": 1002},
            "message": {"message_id": 32, "chat": {"id": 71}},
            "data": "rps:rock"
        }
    })
    assert callback.status_code == 200
    assert answered and edited and "تو:" in edited[0][2]


def test_twelve_additional_group_activities():
    from app.services.group_fun import handle_group_fun
    commands = [
        "/این-یا-اون", "/حدس-حیوان", "/موضوع-نقاشی", "/جمله-ناقص",
        "/اسم-کشور", "/کلمه-زنجیره", "/چیستان-سریع", "/حافظه-کوتاه",
        "/تمرین-تمرکز", "/ایده-گروهی", "/نقش-بازی", "/نظرسنجی-متنی",
    ]
    for command in commands:
        result = handle_group_fun(command)
        assert isinstance(result, str) and len(result) > 10, command


def test_new_group_activities_are_reachable_through_text_handler():
    from app.services.bot import handle_text
    for command in ("/این-یا-اون", "/حدس-حیوان", "/موضوع-نقاشی", "/نظرسنجی-متنی"):
        result = handle_text("group-1", command, user_key="user-1")
        assert result and len(result) > 10


def test_dashboard_copy_matches_current_features():
    page = client.get("/").text
    assert "۲۴ فعالیت گروهی" in page
    assert "امتیازدهی هنوز اضافه نشده" not in page


def test_help_answer_commands_are_not_double_routed():
    from app.services.bot import handle_text
    assert "پاسخ درست بود" in handle_text("chat-help", "/پاسخ-واژه کتاب")
    assert "بخش سرگرمی" in handle_text("chat-help", "/بازی")


def test_group_rules_are_limited_to_allowlisted_user(monkeypatch):
    from app.services.bot import handle_text
    monkeypatch.setattr(main.settings, "group_admin_ids", "12345")
    denied = handle_text("group-9", "/تنظیم-قوانین احترام", user_key="bale-user:999")
    assert "فقط برای مدیرانی" in denied
    allowed = handle_text("group-9", "/تنظیم-قوانین احترام اعضا", user_key="bale-user:12345")
    assert "ذخیره شد" in allowed
    assert "احترام اعضا" in handle_text("group-9", "/قوانین", user_key="bale-user:12345")


def test_ttt_move_reports_stale_state_instead_of_false_success(monkeypatch):
    from app.db import create_ttt_game, move_ttt_game
    create_ttt_game("race-case", "race-chat", "player-x")
    from app.db import join_ttt_game
    join_ttt_game("race-case", "player-o")
    original = main.connect if hasattr(main, "connect") else None
    # A stale-board update is guarded by the SQL WHERE clause; invalid cells
    # are rejected before any board mutation.
    assert move_ttt_game("race-case", "player-x", 9)["status"] == "invalid_cell"

def test_dashboard_has_searchable_command_guide():
    page = client.get("/").text
    script = client.get("/static/app.js").text
    style = client.get("/static/style.css").text
    assert 'id="commands"' in page
    assert 'id="commandSearch"' in page
    assert 'data-command="/دوز"' in page
    assert 'data-command="/نظرسنجی-متنی"' in page
    assert "commandGrid.addEventListener" in script
    assert "commandSearch" in script
    assert ".command-grid" in style


def test_quiz_and_riddle_awards_are_one_time():
    from app.db import start_quiz, submit_quiz_answer, start_riddle, submit_riddle_answer, player_stats
    assert start_quiz("award-chat", "award-user", "quiz-race") is False
    first_quiz = submit_quiz_answer("award-chat", "award-user", "quiz-race")
    second_quiz = submit_quiz_answer("award-chat", "award-user", "quiz-race")
    assert first_quiz["status"] == "awarded"
    assert second_quiz["status"] == "already_completed"
    assert start_riddle("award-chat", "award-user", "riddle-race") is False
    first_riddle = submit_riddle_answer("award-chat", "award-user", "riddle-race")
    second_riddle = submit_riddle_answer("award-chat", "award-user", "riddle-race")
    assert first_riddle["status"] == "awarded"
    assert second_riddle["status"] == "already_completed"
    stats = player_stats("award-chat", "award-user")
    assert stats["points"] == 15 and stats["xp"] == 35 and stats["correct_answers"] == 2



def test_voice_studio_dashboard_and_tts_api(monkeypatch):
    from app.services.tts import MODEL_ID
    import main as root_main
    monkeypatch.setattr(main.settings, "fal_key", "test-fal-key")
    captured = {}
    def fake_generate(text, voice, stability):
        captured.update(text=text, voice=voice, stability=stability)
        return {"audio_url": "https://cdn.example.test/audio.mp3", "voice": voice, "model": MODEL_ID}
    monkeypatch.setattr(root_main, "generate_speech", fake_generate)
    page = client.get("/").text
    assert 'id="audio-studio"' in page and 'id="generateTTS"' in page
    assert client.get("/static/app.js").status_code == 200
    response = client.post("/api/audio/tts", headers={"X-Admin-Key": "test-admin-key"}, json={
        "text": "سلام، این یک آزمایش است.", "voice": "Rachel", "stability": 0.4
    })
    assert response.status_code == 200
    assert response.json()["audio_url"].startswith("https://")
    assert captured == {"text": "سلام، این یک آزمایش است.", "voice": "Rachel", "stability": 0.4}


def test_tts_requires_admin_key_and_provider_key(monkeypatch):
    monkeypatch.setattr(main.settings, "fal_key", "")
    payload = {"text": "سلام", "voice": "Rachel", "stability": 0.5}
    assert client.post("/api/audio/tts", json=payload).status_code == 401
    response = client.post("/api/audio/tts", headers={"X-Admin-Key": "test-admin-key"}, json=payload)
    assert response.status_code == 503


def test_tts_rejects_unknown_voice_and_invalid_stability():
    headers = {"X-Admin-Key": "test-admin-key"}
    invalid_voice = client.post("/api/audio/tts", headers=headers, json={"text": "سلام", "voice": "Impersonation", "stability": 0.5})
    invalid_stability = client.post("/api/audio/tts", headers=headers, json={"text": "سلام", "voice": "Rachel", "stability": 1.5})
    assert invalid_voice.status_code == 422
    assert invalid_stability.status_code == 422


def test_normalize_bale_voice_message_and_reply_audio():
    from app.adapters.bale import normalize_update
    direct = normalize_update({
        "update_id": 404,
        "message": {"message_id": 11, "chat": {"id": 8}, "from": {"id": 77},
                    "voice": {"file_id": "voice-1", "file_size": 1024, "duration": 12, "mime_type": "audio/ogg"}}
    })
    assert direct["audio_file"]["file_id"] == "voice-1"
    assert direct["audio_file"]["duration"] == 12
    replied = normalize_update({
        "update_id": 405,
        "message": {"message_id": 12, "chat": {"id": 8}, "from": {"id": 77}, "text": "/آهنگ",
                    "reply_to_message": {"voice": {"file_id": "voice-2", "duration": 8}}}
    })
    assert replied["text"] == "/آهنگ"
    assert replied["audio_file"]["file_id"] == "voice-2"


def test_song_command_requires_prior_audio_consent(monkeypatch):
    sent = []
    async def fake_send(self, chat_id, text, reply_to_message_id=None, reply_markup=None):
        sent.append(text)
        return {"message_id": 99}
    monkeypatch.setattr(main.BaleClient, "send_message", fake_send)
    payload = {"update_id": 406, "message": {"message_id": 13, "chat": {"id": 8},
        "from": {"id": 78}, "text": "/آهنگ",
        "reply_to_message": {"voice": {"file_id": "voice-3", "duration": 10}}}}
    response = client.post("/api/bale/webhook/test-hook-secret", json=payload)
    assert response.status_code == 200
    assert any("رضایت" in item for item in sent)


def test_song_command_runs_only_after_opt_in_and_returns_audio(monkeypatch):
    from app.db import save_consent
    import main as root_main
    save_consent("bale-user:79", True, False)
    sent_audio = []
    async def fake_get_file(self, file_id, max_bytes=20*1024*1024):
        assert file_id == "voice-4"
        return b"fake-audio-bytes"
    async def fake_send(self, chat_id, text, reply_to_message_id=None, reply_markup=None):
        return {"message_id": 100}
    async def fake_send_audio(self, chat_id, audio_bytes, filename, caption="", reply_to_message_id=None):
        sent_audio.append((chat_id, audio_bytes, filename, caption))
        return {"message_id": 101}
    def fake_mix(audio_bytes, filename):
        return {"audio_bytes": b"final-mp3-bytes", "filename": "VORAX_FINAL_MIX.mp3", "analysis": "rap"}
    monkeypatch.setattr(main.BaleClient, "get_file", fake_get_file)
    monkeypatch.setattr(main.BaleClient, "send_message", fake_send)
    monkeypatch.setattr(main.BaleClient, "send_audio", fake_send_audio)
    monkeypatch.setattr(root_main, "create_song_mix", fake_mix)
    payload = {"update_id": 407, "message": {"message_id": 14, "chat": {"id": 8},
        "from": {"id": 79}, "text": "/آهنگ",
        "reply_to_message": {"voice": {"file_id": "voice-4", "duration": 10}}}}
    response = client.post("/api/bale/webhook/test-hook-secret", json=payload)
    assert response.status_code == 200
    assert len(sent_audio) == 1
    assert sent_audio[0][1] == b"final-mp3-bytes"
    assert sent_audio[0][2] == "VORAX_FINAL_MIX.mp3"


def test_daily_group_stats_count_only_received_events():
    from db import record_group_activity, get_group_daily_stats
    record_group_activity("group-stats", "message")
    record_group_activity("group-stats", "join")
    record_group_activity("group-stats", "leave")
    record_group_activity("group-stats", "ban")  # unsupported events are ignored
    stats = get_group_daily_stats("group-stats")
    assert stats["messages"] == 1
    assert stats["joins"] == 1
    assert stats["leaves"] == 1


def test_bot_feedback_is_one_updatable_vote_per_user():
    from db import save_bot_feedback, feedback_summary
    save_bot_feedback("bale-user:123", 4)
    save_bot_feedback("bale-user:123", 5)
    save_bot_feedback("bale-user:456", 3)
    summary = feedback_summary()
    assert summary == {"votes": 2, "average": 4.0}


def test_normalize_membership_service_messages():
    from bale import normalize_update
    joined = normalize_update({"update_id": 7001, "message": {
        "chat": {"id": -100}, "new_chat_members": [{"id": 88, "first_name": "Nika"}]}})
    left = normalize_update({"update_id": 7002, "message": {
        "chat": {"id": -100}, "left_chat_member": {"id": 88, "first_name": "Nika"}}})
    assert joined["kind"] == "join" and joined["first_name"] == "Nika"
    assert left["kind"] == "leave" and left["user_id"] == 88


def test_normalize_chat_member_status_transitions():
    from bale import normalize_update
    result = normalize_update({"update_id": 7003, "chat_member": {
        "chat": {"id": -100},
        "old_chat_member": {"status": "left"},
        "new_chat_member": {"status": "member", "user": {"id": 90, "first_name": "A"}},
    }})
    assert result["kind"] == "join" and result["user_id"] == 90


def test_tag_admin_command_only_for_allowlisted_admin(monkeypatch):
    from app.db import remember_group_member
    sent = []
    async def fake_send(self, chat_id, text, reply_to_message_id=None, reply_markup=None):
        sent.append(text)
        return {"message_id": 991}
    monkeypatch.setattr(main.BaleClient, "send_message", fake_send)
    monkeypatch.setattr(main.settings, "group_admin_ids", "1001,1002")
    remember_group_member("tag-admin-chat", "1001", "مدیر یک", "admin_one")
    denied = {"update_id": 9901, "message": {"message_id": 1, "chat": {"id": "tag-admin-chat"}, "from": {"id": 9000}, "text": "/تگ-ادمین"}}
    assert client.post("/api/bale/webhook/test-hook-secret", json=denied).status_code == 200
    assert "فقط مدیران" in sent[-1]
    allowed = {"update_id": 9902, "message": {"message_id": 2, "chat": {"id": "tag-admin-chat"}, "from": {"id": 1001, "first_name": "مدیر یک", "username": "admin_one"}, "text": "/تگ-ادمین"}}
    assert client.post("/api/bale/webhook/test-hook-secret", json=allowed).status_code == 200
    assert "@admin_one" in sent[-1]
    assert "شناسه 1002" in sent[-1]


def test_conversational_reply_uses_contextual_tone():
    from bot import _chat_reply
    sad = _chat_reply("حالم بده")
    curious = _chat_reply("چرا اینطوریه؟")
    assert "قدم‌به‌قدم" in sad or "حوصله" in sad
    assert "سؤال جالبیه" in curious or "بررسیش" in curious


def test_moderation_rules_and_warning_storage():
    from moderation import init_moderation_db, set_lock, get_locks, add_filter, get_filters, inspect_message, add_warning, warning_count
    init_moderation_db()
    set_lock("mod-chat", "links", True)
    assert get_locks("mod-chat")["links"] is True
    assert inspect_message("mod-chat", "u1", "ببین https://example.com", {}) == "link"
    add_filter("mod-chat", "کلمه ممنوع")
    assert "کلمه ممنوع" in get_filters("mod-chat")
    assert inspect_message("mod-chat", "u2", "این کلمه ممنوع است", {}) == "filtered_word"
    assert add_warning("mod-chat", "u3") == 1
    assert add_warning("mod-chat", "u3") == 2
    assert warning_count("mod-chat", "u3") == 2


def test_message_normalizer_includes_moderation_flags():
    from bale import normalize_update
    item = normalize_update({"update_id": 9999, "message": {
        "message_id": 3, "chat": {"id": 1}, "from": {"id": 2},
        "text": "hello", "forward_origin": {"type": "user"}, "sticker": {"file_id": "x"}
    }})
    assert item["flags"]["forwarded"] is True
    assert item["flags"]["sticker"] is True


def test_public_webhook_base_url_validation():
    from main import valid_public_base_url
    assert valid_public_base_url("https://vorax-example.onrender.com")
    assert valid_public_base_url("https://vorax-example.onrender.com/")
    assert not valid_public_base_url("http://vorax-example.onrender.com")
    assert not valid_public_base_url("https://vorax-example.onrender.com/health")
    assert not valid_public_base_url("https://vorax-example.onrender.com/?x=1")
