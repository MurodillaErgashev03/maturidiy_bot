"""
Yangi kanal postlari: faqat /connect qilingan kanallar + bot admin bo'lganidan keyin.
"""
from __future__ import annotations

import logging

from aiogram import Router
from aiogram.types import Message, MessageReactionCountUpdated

from database.db import Database
from services.bot_ingest import (
    message_to_post_row,
    reaction_list_total,
    should_skip_channel_message,
)

logger = logging.getLogger(__name__)

router = Router(name="channel_updates")

_db: Database | None = None


def inject_channel_db(db: Database) -> None:
    global _db
    _db = db


def _dbx() -> Database:
    if _db is None:
        raise RuntimeError("channel_updates not initialized")
    return _db


@router.channel_post()
async def on_channel_post(message: Message) -> None:
    db = _dbx()
    cid = message.chat.id
    if cid not in await db.get_connected_channel_ids():
        return
    if should_skip_channel_message(message):
        return
    if message.message_id == 0:
        return

    text, date_utc, views, reactions, comments = message_to_post_row(message)
    try:
        await db.upsert_post(
            channel_id=cid,
            message_id=message.message_id,
            text=text,
            date_utc=date_utc,
            views=views,
            reactions_total=reactions,
            comments_count=comments,
            raw_meta=None,
        )
    except Exception as e:  # noqa: BLE001
        logger.exception("upsert channel_post: %s", e)


@router.edited_channel_post()
async def on_edited_channel_post(message: Message) -> None:
    db = _dbx()
    cid = message.chat.id
    if cid not in await db.get_connected_channel_ids():
        return
    if message.message_id == 0:
        return

    text, date_utc, views, reactions, comments = message_to_post_row(message)
    try:
        await db.upsert_post(
            channel_id=cid,
            message_id=message.message_id,
            text=text,
            date_utc=date_utc,
            views=views,
            reactions_total=reactions,
            comments_count=comments,
            raw_meta=None,
        )
    except Exception as e:  # noqa: BLE001
        logger.exception("upsert edited_channel_post: %s", e)


@router.message_reaction_count()
async def on_reaction_count(event: MessageReactionCountUpdated) -> None:
    db = _dbx()
    cid = event.chat.id
    if cid not in await db.get_connected_channel_ids():
        return
    total = reaction_list_total(event.reactions)
    try:
        await db.update_post_metrics(
            cid,
            event.message_id,
            reactions_total=total,
        )
    except Exception as e:  # noqa: BLE001
        logger.exception("update reactions: %s", e)
