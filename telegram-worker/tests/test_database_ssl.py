import ssl
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from database_ssl import database_connect_kwargs


def test_altare_require_uses_encrypted_no_verify_context():
    kwargs = database_connect_kwargs(
        "postgresql://user:pass@db.go.altare.global:5432/salf1?sslmode=require",
        {},
    )
    assert kwargs["ssl"].verify_mode == ssl.CERT_NONE
    assert kwargs["ssl"].check_hostname is False
    assert "sslmode" not in parse_qs(urlsplit(kwargs["dsn"]).query)


def test_non_altare_require_and_altare_verify_full_stay_strict():
    assert database_connect_kwargs(
        "postgresql://user:pass@db.example.com/salf1?sslmode=require", {}
    ) == {}
    assert database_connect_kwargs(
        "postgresql://user:pass@db.go.altare.global/salf1?sslmode=verify-full", {}
    ) == {}


def test_explicit_no_verify_forms():
    for url in (
        "postgresql://user:pass@db.example.com/salf1?uselibpqcompat=true&sslmode=require",
        "postgresql://user:pass@db.example.com/salf1?sslmode=no-verify",
    ):
        kwargs = database_connect_kwargs(url, {})
        assert kwargs["ssl"].verify_mode == ssl.CERT_NONE
