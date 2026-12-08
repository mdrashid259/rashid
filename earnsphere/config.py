from __future__ import annotations

import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    token: str
    database_url: str
    owner_telegram_id: int
    ledger_currency: str
    log_level: str


def load_settings() -> Settings:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    url = os.getenv("DATABASE_URL", "").strip()
    owner = os.getenv("OWNER_TELEGRAM_ID", "").strip()
    if not token or token == "replace_with_token_from_BotFather":
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN in your private .env file.")
    if not url:
        raise RuntimeError("Set DATABASE_URL to a PostgreSQL connection string.")
    if not owner.isdigit() or int(owner) < 1:
        raise RuntimeError("OWNER_TELEGRAM_ID must be the designated owner's numeric Telegram ID.")
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://"):]
    if not url.startswith("postgresql+asyncpg://"):
        raise RuntimeError("Only PostgreSQL URLs are supported.")
    currency = os.getenv("LEDGER_CURRENCY", "BDT").strip().upper()
    if not currency.isalnum() or len(currency) > 8:
        raise RuntimeError("LEDGER_CURRENCY must be a short alphanumeric currency code.")
    return Settings(token, url, int(owner), currency, os.getenv("LOG_LEVEL", "INFO").upper())
