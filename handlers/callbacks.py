"""
Inline callbacks: switch weekly/monthly, export CSV.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import BufferedInputFile, CallbackQuery

from config import Settings
from database.db import Database
from services.analytics import AnalyticsService
from services.report_formatter import format_report_html, posts_to_csv_bytes
from services.telethon_views import merge_telethon_views

logger = logging.getLogger(__name__)

router = Router(name="callbacks")

_settings: Settings | None = None
_db: Database | None = None


def inject_deps(settings: Settings, db: Database) -> None:
    global _settings, _db
    _settings = settings
    _db = db


def _deps() -> tuple[Settings, Database]:
    if _settings is None or _db is None:
        raise RuntimeError("Callbacks not initialized")
    return _settings, _db


@router.callback_query(F.data.startswith("report:"))
async def cb_report_switch(query: CallbackQuery) -> None:
    settings, db = _deps()
    if not query.from_user or not query.message:
        await query.answer()
        return
    kind = (query.data or "").split(":", 1)[-1]
    row = await db.get_user_channel(query.from_user.id)
    if not row:
        await query.answer("Avval /connect", show_alert=True)
        return
    channel_id, title, username = row
    svc = AnalyticsService(db)
    from services.analytics import ReportKind

    rk: ReportKind = "weekly" if kind == "weekly" else "monthly"
    data = await svc.build_report(channel_id, rk)
    if data.posts:
        from dataclasses import replace as dc_replace
        from services.analytics import _top_n, _pick_best_post, _engagement_rate
        updated_posts = await merge_telethon_views(settings, db, username, channel_id, list(data.posts))
        top_views = _top_n(updated_posts, lambda p: p.views, 5)
        top_reactions = _top_n(updated_posts, lambda p: p.reactions_total, 5)
        top_comments = _top_n(updated_posts, lambda p: p.comments_count, 5)
        hero = top_views[0] if top_views else None
        best = _pick_best_post(updated_posts)
        posts_with_views = [p for p in updated_posts if p.views > 0]
        avg_e = sum(_engagement_rate(p) for p in posts_with_views) / len(posts_with_views) if posts_with_views else 0.0
        data = dc_replace(data, posts=updated_posts, top_views=top_views, top_reactions=top_reactions, top_comments=top_comments, top_post=hero, best_engagement=best, avg_engagement_rate=avg_e)
    if not data.posts:
        await query.answer("Ma'lumot yo'q", show_alert=True)
        return
    label = "Haftalik hisobot" if kind == "weekly" else "Oylik hisobot"
    text = format_report_html(data, f"{label} — {title or channel_id}")

    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📅 Weekly", callback_data="report:weekly"),
                InlineKeyboardButton(text="📆 Monthly", callback_data="report:monthly"),
            ],
            [
                InlineKeyboardButton(text="📄 Export CSV", callback_data=f"csv:{kind}"),
            ],
        ]
    )
    try:
        await query.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    except TelegramBadRequest as e:
        if "message is not modified" not in str(e).lower():
            raise
    await query.answer()


@router.callback_query(F.data.startswith("csv:"))
async def cb_csv(query: CallbackQuery) -> None:
    _, db = _deps()
    if not query.from_user or not query.message:
        await query.answer()
        return
    kind = (query.data or "").split(":", 1)[-1]
    row = await db.get_user_channel(query.from_user.id)
    if not row:
        await query.answer("Avval /connect", show_alert=True)
        return
    channel_id, _, _ = row
    from services.analytics import ReportKind

    rk: ReportKind = "weekly" if kind == "weekly" else "monthly"

    now = datetime.now(timezone.utc)
    length = timedelta(days=7) if rk == "weekly" else timedelta(days=30)
    start = now - length
    posts = await db.fetch_posts_in_range(channel_id, start, now)
    if not posts:
        await query.answer("Export uchun ma'lumot yo'q", show_alert=True)
        return
    raw = posts_to_csv_bytes(posts)
    fname = f"analytics_{kind}_{now.strftime('%Y%m%d')}.csv"
    await query.message.answer_document(
        BufferedInputFile(raw, filename=fname),
        caption=f"📄 CSV ({kind})",
    )
    await query.answer()

@router.callback_query(F.data.startswith("set_channel:"))
async def cb_set_channel(query: CallbackQuery) -> None:
    _, db = _deps()
    if not query.from_user or not query.message:
        await query.answer()
        return
    channel_id_str = (query.data or "").split(":", 1)[-1]
    
    try:
        channel_id = int(channel_id_str)
        success = await db.set_active_channel_from_saved(query.from_user.id, channel_id)
        if success:
            await query.answer("✅ Aktiv kanal o'zgartirildi!", show_alert=True)
            # Remove the inline keyboard to indicate selection is done
            await query.message.edit_text(
                f"{query.message.html_text}\n\n<i>Kanal muvaffaqiyatli tanlandi.</i>",
                reply_markup=None,
                parse_mode="HTML"
            )
        else:
            await query.answer("❌ Kanal topilmadi.", show_alert=True)
    except ValueError:
        await query.answer("❌ Noto'g'ri kanal ID", show_alert=True)
