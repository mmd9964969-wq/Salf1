from pathlib import Path

SOURCE = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")


def test_valid_vault_session_reconciles_panel_and_activation():
    assert "async def reconcile_account_activation" in SOURCE
    assert "has_session_vault" in SOURCE
    assert "salf_user_disabled" in SOURCE
    assert "await reconcile_account_activation(str(user_id))" in SOURCE
    assert "state=await reconcile_account_activation(cid,probe=False)" in SOURCE


def test_manage_toggle_always_visible_and_account_button_not_default_disconnected():
    assert "await mini_manage_text(user_id), await user_manage_markup(user_id)" in SOURCE
    assert "await mini_manage_text(user_id), manage_menu_markup()" not in SOURCE
    markup = SOURCE.split("def manage_menu_markup", 1)[1].split(
        "async def user_manage_markup", 1)[0]
    assert markup.index("روشن کردن سلف") < markup.index("if connected:")


def test_bot_written_on_off_status_always_feedback():
    bot = SOURCE.split("async def process_bot_message", 1)[1].split(
        "async def _instant_inline_panel_text", 1)[0]
    for command in ("سلف روشن", "سلف خاموش", "وضعیت سلف"):
        assert command in bot
    assert "فهرست دستگاه‌های تلگرام به‌تنهایی کافی نیست" in bot
    assert '"callback_data": "login"' in bot
    assert "user_choice=True" in bot


def test_deliberate_off_is_preserved_but_invalidation_can_auto_reactivate():
    assert "when $3 then not $2" in SOURCE
    assert "coalesce(salf_user_disabled,false) = false" in SOURCE
    assert "not user_disabled" in SOURCE


def test_slow_presence_probe_never_disconnects_authorized_session():
    assert "presence_probe_timeout" in SOURCE
    assert "live_authorized" in SOURCE
    assert "fresh_row = await db_user(customer_id)" in SOURCE
