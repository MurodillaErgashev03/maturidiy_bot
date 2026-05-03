"""
Telegram klienti (Telethon) orqali kanal xabarlaridagi views — ilovada ko'rinadigan raqamga yaqin.
Bot API o'zi har doim yangi views yubormaydi; bu ixtiyoriy qatlam.
Kommentlar matnini ham olish imkoniyati.
"""
from __future__ import annotations

import logging
from pathlib import Path

from config import Settings
from database.db import Database, PostRow

logger = logging.getLogger(__name__)

_CHUNK = 100
_MAX_COMMENTS_PER_POST = 20


async def merge_telethon_views(
    settings: Settings,
    db: Database,
    username: str,
    channel_id: int,
    posts: list[PostRow],
) -> list[PostRow]:
    """Sessiya va kanal mavjud bo'lsa, views ni klient API dan o'qib bazaga yozadi."""
    if not posts:
        return posts
    if not settings.telethon_api_id or not settings.telethon_api_hash or not settings.telethon_session_path:
        return posts
    print(f'merge_telethon_views: username={username}, posts={len(posts)}')
    session_path = Path(settings.telethon_session_path)
    # Telethon avtomatik .session qo'shadi, shuning uchun ikkalasini tekshiramiz
    session_file = session_path.with_suffix(".session") if session_path.suffix != ".session" else session_path
    if not session_file.is_file() and not session_path.is_file():
        logger.debug("Telethon sessiya fayli yo'q: %s", session_file)
        return posts

    try:
        from telethon import TelegramClient  # type: ignore[import-untyped]
    except ImportError:
        logger.warning("telethon o'rnatilmagan — pip install telethon")
        return posts

    mapping: dict[int, tuple[int, int]] = {}
    client = TelegramClient(
        str(session_path),
        settings.telethon_api_id,
        settings.telethon_api_hash,
    )
    await client.connect()
    try:
        if not await client.is_user_authorized():
            logger.warning("Telethon: foydalanuvchi sessiyasi yo'q — login_telethon.py ni bajarib ko'ring")
            return posts
        entity = await client.get_entity(username)
        ids = [p.message_id for p in posts]
        print(f'fetching views for {len(ids)} posts...')
        for i in range(0, len(ids), _CHUNK):
            batch = ids[i : i + _CHUNK]
            msgs = await client.get_messages(entity, ids=batch)
            for m in msgs:
                if m is None:
                    continue
                v = getattr(m, "views", None)
                c = 0
                replies = getattr(m, "replies", None)
                if replies is not None:
                    c = getattr(replies, "replies", 0) or 0
                
                if v is not None or c > 0:
                    mapping[m.id] = (int(v or 0), int(c))
    except Exception:
        logger.exception("Telethon views yangilash")
        return posts
    finally:
        await client.disconnect()

    if not mapping:
        return posts

    updated: list[PostRow] = []
    for p in posts:
        nv_data = mapping.get(p.message_id)
        if nv_data is not None:
            nv, nc = nv_data
            await db.update_post_metrics(channel_id, p.message_id, views=nv, comments_count=nc)
            updated.append(PostRow(
                channel_id=p.channel_id,
                message_id=p.message_id,
                text=p.text,
                date_utc=p.date_utc,
                views=max(p.views, nv),
                reactions_total=p.reactions_total,
                comments_count=max(p.comments_count, nc),
            ))
        else:
            updated.append(p)
    print(f'views yangilandi: {len(updated)} posts, mapping={len(mapping)}')
    return updated


async def fetch_post_comments(
    settings: Settings,
    channel_id: int,
    message_ids: list[int],
) -> dict[int, list[str]]:
    """Har bir post uchun kommentlar matnini qaytaradi: {message_id: [text, ...]}."""
    result: dict[int, list[str]] = {}
    if not settings.telethon_api_id or not settings.telethon_api_hash or not settings.telethon_session_path:
        return result
    session_path = Path(settings.telethon_session_path)
    session_file = session_path.with_suffix(".session") if session_path.suffix != ".session" else session_path
    if not session_file.is_file() and not session_path.is_file():
        return result

    try:
        from telethon import TelegramClient
    except ImportError:
        return result

    client = TelegramClient(
        str(session_path),
        settings.telethon_api_id,
        settings.telethon_api_hash,
    )
    await client.connect()
    try:
        if not await client.is_user_authorized():
            return result
        entity = await client.get_entity(channel_id)
        for mid in message_ids:
            comments: list[str] = []
            try:
                async for comment in client.iter_messages(entity, reply_to=mid, limit=_MAX_COMMENTS_PER_POST):
                    text = (comment.text or "").strip()
                    if text:
                        comments.append(text)
            except Exception:
                logger.debug("Komment olishda xatolik: post %s", mid)
            if comments:
                result[mid] = comments
    except Exception:
        logger.exception("Telethon kommentlar olish")
    finally:
        await client.disconnect()
    return result

    out: list[PostRow] = []
    for p in posts:
        nv_data = mapping.get(p.message_id)
        if nv_data is not None:
            nv, nc = nv_data
            views = max(p.views, nv)
            comments = max(p.comments_count, nc)
        else:
            views = p.views
            comments = p.comments_count
            
        out.append(
            PostRow(
                channel_id=p.channel_id,
                message_id=p.message_id,
                text=p.text,
                date_utc=p.date_utc,
                views=views,
                reactions_total=p.reactions_total,
                comments_count=comments,
            )
        )
    return out
