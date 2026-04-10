"""
APScheduler: haftalik (yakshanba) va oylik (oy oxirgi kuni) hisobotlar.
Tarix tortilmaydi — bazada bor postlar bo'yicha hisobot.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from config import Settings
from database.db import Database
from services.analytics import AnalyticsService
from services.report_formatter import format_report_html

logger = logging.getLogger(__name__)


def _is_last_day_of_month(dt: datetime) -> bool:
    next_day = dt.date() + timedelta(days=1)
    return next_day.day == 1


async def _send_scheduled_reports(
    bot: Bot,
    settings: Settings,
    db: Database,
    kind: str,
) -> None:
    user_ids = await db.get_all_bound_user_ids()
    extra = set(settings.admin_user_ids)
    targets = list(dict.fromkeys(list(user_ids) + list(extra)))
    if not targets:
        logger.info("Scheduled %s report: no recipients", kind)
        return

    pairs: list[tuple[int, int]] = []
    for uid in targets:
        row = await db.get_user_channel(uid)
        if row:
            pairs.append((uid, row[0]))

    if not pairs:
        logger.info("Scheduled %s report: no connected channels", kind)
        return

    svc = AnalyticsService(db)
    from services.analytics import ReportKind

    rk: ReportKind = "weekly" if kind == "weekly" else "monthly"
    label = "Haftalik hisobot" if kind == "weekly" else "Oylik hisobot"

    for uid, cid in pairs:
        try:
            title = (await db.get_user_channel(uid) or (None, None, None))[1]
            data = await svc.build_report(cid, rk)
            if not data.posts:
                await bot.send_message(
                    uid,
                    f"📭 <b>{label}</b>: bu davrda post yo'q.",
                    parse_mode="HTML",
                )
                continue
            text = format_report_html(data, f"{label} — {title or cid}")
            await bot.send_message(uid, text, parse_mode="HTML")
        except Exception as e:  # noqa: BLE001
            logger.exception("Failed to send %s report to %s: %s", kind, uid, e)


def setup_scheduler(
    bot: Bot,
    settings: Settings,
    db: Database,
) -> AsyncIOScheduler:
    tz = ZoneInfo(settings.timezone)
    sched = AsyncIOScheduler(timezone=tz)

    sched.add_job(
        _send_scheduled_reports,
        trigger=CronTrigger(
            day_of_week="sun",
            hour=settings.weekly_report_hour,
            minute=settings.weekly_report_minute,
            timezone=tz,
        ),
        kwargs={
            "bot": bot,
            "settings": settings,
            "db": db,
            "kind": "weekly",
        },
        id="weekly_report",
        replace_existing=True,
    )

    async def monthly_gate() -> None:
        now = datetime.now(tz)
        if _is_last_day_of_month(now):
            await _send_scheduled_reports(bot, settings, db, "monthly")

    sched.add_job(
        monthly_gate,
        trigger=CronTrigger(
            hour=settings.monthly_report_hour,
            minute=settings.monthly_report_minute,
            timezone=tz,
        ),
        id="monthly_report_gate",
        replace_existing=True,
    )

    return sched
