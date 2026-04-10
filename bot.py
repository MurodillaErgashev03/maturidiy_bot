"""
Kirish: aiogram + SQLite + APScheduler. Kanal postlari faqat Bot API orqali (yangi postlar).
"""
from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from config import Settings, ensure_data_dirs, load_settings
from database.db import Database
from handlers import setup_routers
from handlers.callbacks import inject_deps as inject_callbacks
from handlers.channel_updates import inject_channel_db
from handlers.commands import inject_deps as inject_commands
from services.scheduler_service import setup_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)


async def main() -> None:
    try:
        settings: Settings = load_settings()
    except ValueError as e:
        logger.error("Configuration error: %s", e)
        sys.exit(1)

    ensure_data_dirs(settings)

    db = Database(settings.database_path)
    await db.connect()

    inject_commands(settings, db)
    inject_callbacks(settings, db)
    inject_channel_db(db)

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    
    from aiogram.types import BotCommand
    await bot.set_my_commands([
        BotCommand(command="start", description="Botni ishga tushirish"),
        BotCommand(command="connect", description="Kanalni ulash"),
        BotCommand(command="weekly", description="Haftalik hisobot"),
        BotCommand(command="monthly", description="Oylik hisobot"),
        BotCommand(command="tahlil", description="AI haftalik tahlil"),
    ])

    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(setup_routers())

    sched = setup_scheduler(bot, settings, db)
    sched.start()

    logger.info("Bot starting; timezone=%s", settings.timezone)
    try:
        await dp.start_polling(bot)
    finally:
        sched.shutdown(wait=False)
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
