"""
Bir marta ishga tushiring: Telegram foydalanuvchi sessiyasi yaratiladi (.session).
Shundan keyin /tahlil kanal postlaridagi ko'rishlarni klient (ilova) tomondan o'qib oladi.

.env da API_ID, API_HASH, TELETHON_USER_SESSION bo'lishi kerak.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


async def main() -> None:
    raw = os.getenv("API_ID", "").strip()
    api_hash = os.getenv("API_HASH", "").strip()
    if not raw.isdigit() or not api_hash:
        print("API_ID va API_HASH .env da to'ldirilgan bo'lishi kerak.", file=sys.stderr)
        sys.exit(1)
    api_id = int(raw)
    path = os.getenv("TELETHON_USER_SESSION", "sessions/user_session").strip() or "sessions/user_session"
    Path(path).parent.mkdir(parents=True, exist_ok=True)

    from telethon import TelegramClient

    client = TelegramClient(path, api_id, api_hash)
    await client.start()
    me = await client.get_me()
    print("OK:", getattr(me, "phone", None) or me.id)
    await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
