import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

from fastapi import Header, HTTPException

from app.config import settings


def validate_telegram_init_data(init_data: str) -> dict:
    if not settings.telegram_bot_token:
        raise HTTPException(status_code=503, detail="Telegram authentication is not configured")
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
        received_hash = pairs.pop("hash")
        auth_date = int(pairs["auth_date"])
    except (ValueError, KeyError):
        raise HTTPException(status_code=401, detail="Invalid Telegram initData")

    if time.time() - auth_date > 86400 or auth_date > time.time() + 60:
        raise HTTPException(status_code=401, detail="Telegram initData has expired")

    check_string = "\n".join(f"{key}={value}" for key, value in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", settings.telegram_bot_token.encode(), hashlib.sha256).digest()
    expected_hash = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_hash, received_hash):
        raise HTTPException(status_code=401, detail="Telegram initData signature mismatch")

    try:
        user = json.loads(pairs["user"])
        telegram_id = int(user["id"])
    except (KeyError, ValueError, TypeError, json.JSONDecodeError):
        raise HTTPException(status_code=401, detail="Telegram user data is missing")
    return {"telegram_id": telegram_id, "user": user}


async def require_telegram_user(x_telegram_init_data: str = Header(default="", alias="X-Telegram-Init-Data")) -> dict:
    if not x_telegram_init_data:
        raise HTTPException(status_code=401, detail="Telegram authorization required")
    return validate_telegram_init_data(x_telegram_init_data)
