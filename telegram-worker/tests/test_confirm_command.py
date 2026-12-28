import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from confirm_command import is_confirm_command


def test_command_words():
    assert is_confirm_command("تأیید")
    assert is_confirm_command("  تایید ")
    assert is_confirm_command("تائید")
    assert not is_confirm_command("تأیید کن")
    assert not is_confirm_command("تأیید شد")
    assert not is_confirm_command("کپی")
    assert not is_confirm_command("")


if __name__ == "__main__":
    test_command_words()
    print("confirm_command tests passed")
