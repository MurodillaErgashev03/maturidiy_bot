"""
Kanal postlarini Bot API `channel_post` / `edited_channel_post` dan metrikalarga aylantirish.
Eski tarix yo'q — faqat bot admin bo'lgandan keyin kelgan yangilanishlar.
"""
from __future__ import annotations

from datetime import datetime, timezone

from aiogram.enums import ContentType
from aiogram.types import Message

# Izohlar soni Bot API orqali kanal postida odatda berilmaydi
COMMENTS_PLACEHOLDER = 0


def _msg_views(message: Message) -> int:
    """Telegram ko'pincha yangi postda views=0 yoki maydalab yuboradi; keyin edited_channel_post kelishi mumkin."""
    v = getattr(message, "views", None)
    if v is not None:
        return int(v)
    extra = getattr(message, "__pydantic_extra__", None) or {}
    if isinstance(extra, dict) and "views" in extra and extra["views"] is not None:
        return int(extra["views"] or 0)
    try:
        dumped = message.model_dump(mode="python")
        if isinstance(dumped, dict) and dumped.get("views") is not None:
            return int(dumped["views"] or 0)
    except Exception:
        pass
    return 0


def _msg_reactions_total(message: Message) -> int:
    rx = getattr(message, "reactions", None)
    if rx is None:
        extra = getattr(message, "__pydantic_extra__", None) or {}
        if isinstance(extra, dict):
            rx = extra.get("reactions")
    if not rx:
        return 0
    total = 0
    if isinstance(rx, list):
        for item in rx:
            total += int(getattr(item, "total_count", getattr(item, "count", 0)) or 0)
    return total


def _msg_text(message: Message) -> str | None:
    if message.text:
        return message.text
    if message.caption:
        return message.caption
    if message.poll:
        return message.poll.question
    return f"[{message.content_type}]"


def _msg_date_utc(message: Message) -> datetime:
    d = message.date
    if d.tzinfo is None:
        return d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)


def should_skip_channel_message(message: Message) -> bool:
    """Servis xabarlarni saqlamaymiz."""
    if message.content_type in (
        ContentType.LEFT_CHAT_MEMBER,
        ContentType.NEW_CHAT_MEMBERS,
        ContentType.NEW_CHAT_TITLE,
        ContentType.NEW_CHAT_PHOTO,
        ContentType.DELETE_CHAT_PHOTO,
        ContentType.PINNED_MESSAGE,
        ContentType.GROUP_CHAT_CREATED,
        ContentType.SUPERGROUP_CHAT_CREATED,
        ContentType.CHANNEL_CHAT_CREATED,
    ):
        return True
    return False


def message_to_post_row(message: Message) -> tuple[str | None, datetime, int, int, int]:
    text = _msg_text(message)
    date_utc = _msg_date_utc(message)
    views = _msg_views(message)
    reactions = _msg_reactions_total(message)
    return text, date_utc, views, reactions, COMMENTS_PLACEHOLDER


def reaction_list_total(reactions: list) -> int:
    return sum(int(getattr(r, "total_count", 0)) for r in reactions)
