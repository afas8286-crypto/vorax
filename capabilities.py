def report(bot_configured: bool = False, admin_configured: bool = False, fal_key_present: bool = False):
    """Return implementation states; configured does not mean field-tested."""
    return {
        "dashboard": "ready",
        "backend_api": "ready",
        "consent_storage": "ready",
        "bale_bot": "configured_waiting_for_webhook_test" if bot_configured else "not_configured_missing_bot_token_and_webhook_secret",
        "admin_security": "configured" if admin_configured else "locked_until_admin_api_key_is_set",
        "fal_ai": "key_present_model_not_selected_or_verified" if fal_key_present else "not_configured_optional",
        "group_games": "tic_tac_toe_rps_and_24_group_activities_with_quiz_riddle_scores",
        "group_moderation": "opt_in_link_forward_media_sticker_gif_file_voice_locks_keyword_filter_flood_detection_warnings; deletion_best_effort_bale_api; mute_ban_not_implemented",
        "group_xp_ranking": "quiz_xp_points_and_chat_leaderboard_ready",
        "channel_post_review": "planned_not_implemented",
        "channel_comments": "planned_not_implemented",
        "audio_engine": "synthetic_farsi_tts_requires_fal_key",
        "voice_to_song": "opt_in_voice_analysis_vocal_cleanup_original_instrumental_and_mp3_mix_requires_fal_key",
        "avatar_engine": "interface_only_no_model",
        "lip_sync": "not_implemented",
        "bale_live_call": "unverified_not_connected",
    }
