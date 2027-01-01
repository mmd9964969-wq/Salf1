"""Postgres TLS handling for Altare's self-signed managed Postgres.

asyncpg/libpq-style ``sslmode=require`` is interpreted as certificate
verification by the drivers used here. Altare requires TLS but presents a
self-signed certificate, so for Altare hosts (or an explicit no-verify
request) we keep encryption and disable certificate verification only.
Strict verify-ca/verify-full URLs are left untouched.
"""

from __future__ import annotations

import os
import ssl
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_NO_VERIFY_MODES = {"allow", "prefer", "require"}
_TRUTHY = {"1", "true", "yes", "on"}


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in _TRUTHY


def database_connect_kwargs(database_url: str, environ=None) -> dict:
    """Return asyncpg kwargs; empty means use DATABASE_URL unchanged."""
    if not database_url:
        return {}
    env = os.environ if environ is None else environ
    try:
        parts = urlsplit(database_url)
    except ValueError:
        return {}
    if not parts.hostname:
        return {}

    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    sslmode = str(query.get("sslmode", "")).strip().lower()
    host = parts.hostname.lower()
    explicit_no_verify = (
        sslmode == "no-verify"
        or _truthy(env.get("SALF1_DATABASE_SSL_NO_VERIFY"))
        or (_truthy(query.get("uselibpqcompat")) and sslmode == "require")
    )
    altare_self_signed = (
        (host == "altare.global" or host.endswith(".altare.global"))
        and sslmode in _NO_VERIFY_MODES
    )
    if not explicit_no_verify and not altare_self_signed:
        return {}

    query.pop("sslmode", None)
    query.pop("uselibpqcompat", None)
    dsn = urlunsplit(parts._replace(query=urlencode(query)))
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return {"dsn": dsn, "ssl": context}
