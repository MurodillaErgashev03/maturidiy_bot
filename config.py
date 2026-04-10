"""
Muhit o'zgaruvchilari. Faqat BOT_TOKEN majburiy; qolganlari ixtiyoriy.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    bot_token: str
    database_path: str
    timezone: str
    weekly_report_hour: int
    weekly_report_minute: int
    monthly_report_hour: int
    monthly_report_minute: int
    admin_user_ids: frozenset[int]
    # Ixtiyoriy: /tahlil uchun OpenAI-ga mos API
    openai_api_key: str | None
    openai_model: str
    openai_base_url: str
    # Ixtiyoriy: Telegram klienti (Telethon) — kanal postlaridagi views ni ilovaga yaqin yangilash
    telethon_api_id: int | None
    telethon_api_hash: str | None
    telethon_session_path: str | None


def load_settings() -> Settings:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise ValueError("BOT_TOKEN is required")

    db_path = os.getenv("DATABASE_PATH", "data/analytics.db").strip()
    tz = os.getenv("TZ", "UTC").strip() or "UTC"

    wh = int(os.getenv("WEEKLY_REPORT_HOUR", "9"))
    wm = int(os.getenv("WEEKLY_REPORT_MINUTE", "0"))
    mh = int(os.getenv("MONTHLY_REPORT_HOUR", "9"))
    mm = int(os.getenv("MONTHLY_REPORT_MINUTE", "0"))

    admins_raw = os.getenv("ADMIN_USER_IDS", "").strip()
    admin_ids: set[int] = set()
    if admins_raw:
        for part in admins_raw.split(","):
            part = part.strip()
            if part.isdigit():
                admin_ids.add(int(part))

    key = os.getenv("OPENAI_API_KEY", "").strip()
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
    base = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/") or "https://api.openai.com/v1"

    api_id_raw = os.getenv("API_ID", "").strip()
    api_hash = os.getenv("API_HASH", "").strip()
    sess = os.getenv("TELETHON_USER_SESSION", "sessions/user_session").strip() or "sessions/user_session"
    tid: int | None = None
    if api_id_raw.isdigit():
        tid = int(api_id_raw)
    th_id = tid if tid and api_hash else None
    th_hash = api_hash if th_id else None
    th_sess = sess if th_id else None

    return Settings(
        bot_token=token,
        database_path=db_path,
        timezone=tz,
        weekly_report_hour=max(0, min(23, wh)),
        weekly_report_minute=max(0, min(59, wm)),
        monthly_report_hour=max(0, min(23, mh)),
        monthly_report_minute=max(0, min(59, mm)),
        admin_user_ids=frozenset(admin_ids),
        openai_api_key=key or None,
        openai_model=model,
        openai_base_url=base,
        telethon_api_id=th_id,
        telethon_api_hash=th_hash,
        telethon_session_path=th_sess,
    )


def ensure_data_dirs(settings: Settings) -> None:
    Path(settings.database_path).parent.mkdir(parents=True, exist_ok=True)
    if settings.telethon_session_path:
        Path(settings.telethon_session_path).parent.mkdir(parents=True, exist_ok=True)
