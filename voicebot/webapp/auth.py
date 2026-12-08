"""Verification of Telegram Mini App ``initData``.

A Mini App page can claim to be any user. Telegram signs the data it hands to the page; the server
must check that signature before trusting the user id, otherwise anyone who finds the API URL could
spend other people's credits or use the service for free.

Algorithm (from Telegram's documentation):
    secret = HMAC_SHA256(key="WebAppData", message=bot_token)
    check  = HMAC_SHA256(key=secret, message="\\n".join(sorted "key=value" pairs without 'hash'))
    valid  if check == hash
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl


class InvalidInitData(Exception):
    pass


def verify_init_data(init_data: str, bot_token: str, max_age_s: int = 86_400, now: float | None = None) -> dict:
    """Return the Telegram user dict if ``init_data`` is genuine and fresh; raise InvalidInitData otherwise."""
    if not init_data:
        raise InvalidInitData("missing init data")
    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received = pairs.pop("hash", None)
    if not received:
        raise InvalidInitData("missing hash")
    check_string = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        raise InvalidInitData("bad signature")
    try:
        age = (time.time() if now is None else now) - int(pairs.get("auth_date", "0"))
    except ValueError:
        raise InvalidInitData("bad auth_date") from None
    if age > max_age_s or age < -60:
        raise InvalidInitData("init data expired")
    try:
        user = json.loads(pairs["user"])
        user["id"] = int(user["id"])
    except (KeyError, ValueError, TypeError):
        raise InvalidInitData("no user in init data") from None
    return user


def sign_init_data(fields: dict, bot_token: str) -> str:
    """Build a correctly signed initData string. Used by the tests; real ones come from Telegram."""
    from urllib.parse import urlencode
    check_string = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    digest = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": digest})
