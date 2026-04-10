"""
Async SQLite access: schema, user-channel bindings, post metrics.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Sequence

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS user_channels (
    user_id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL,
    channel_title TEXT,
    username TEXT,
    connected_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_saved_channels (
    user_id INTEGER,
    channel_id INTEGER NOT NULL,
    channel_title TEXT,
    username TEXT,
    connected_at TEXT NOT NULL,
    PRIMARY KEY (user_id, channel_id)
);

CREATE TABLE IF NOT EXISTS posts (
    channel_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    text TEXT,
    date_utc TEXT NOT NULL,
    views INTEGER NOT NULL DEFAULT 0,
    reactions_total INTEGER NOT NULL DEFAULT 0,
    comments_count INTEGER NOT NULL DEFAULT 0,
    raw_meta TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (channel_id, message_id)
);

CREATE INDEX IF NOT EXISTS idx_posts_channel_date ON posts (channel_id, date_utc);
"""


@dataclass(frozen=True)
class PostRow:
    channel_id: int
    message_id: int
    text: str | None
    date_utc: datetime
    views: int
    reactions_total: int
    comments_count: int


class Database:
    def __init__(self, path: str) -> None:
        self._path = path

    async def connect(self) -> None:
        self._db = await aiosqlite.connect(self._path)
        self._db.row_factory = aiosqlite.Row
        await self._db.executescript(SCHEMA)
        await self._db.commit()

    async def close(self) -> None:
        await self._db.close()

    async def set_user_channel(
        self,
        user_id: int,
        channel_id: int,
        channel_title: str | None,
        username: str | None,
    ) -> None:
        now = _utc_now_iso()
        await self._db.execute(
            """
            INSERT INTO user_channels (user_id, channel_id, channel_title, username, connected_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                channel_id = excluded.channel_id,
                channel_title = excluded.channel_title,
                username = excluded.username,
                updated_at = excluded.updated_at
            """,
            (user_id, channel_id, channel_title, username, now, now),
        )
        await self._db.execute(
            """
            INSERT INTO user_saved_channels (user_id, channel_id, channel_title, username, connected_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id, channel_id) DO UPDATE SET
                channel_title = excluded.channel_title,
                username = excluded.username
            """,
            (user_id, channel_id, channel_title, username, now),
        )
        await self._db.commit()

    async def get_user_channel(self, user_id: int) -> tuple[int, str | None, str | None] | None:
        cur = await self._db.execute(
            "SELECT channel_id, channel_title, username FROM user_channels WHERE user_id = ?",
            (user_id,),
        )
        row = await cur.fetchone()
        if not row:
            return None
        return int(row["channel_id"]), row["channel_title"], row["username"]

    async def get_all_bound_user_ids(self) -> list[int]:
        cur = await self._db.execute("SELECT user_id FROM user_channels")
        rows = await cur.fetchall()
        return [int(r["user_id"]) for r in rows]

    async def get_connected_channel_ids(self) -> set[int]:
        """Kanallar ro'yxati — faqat /connect qilingan kanallardagi postlar saqlanadi."""
        cur = await self._db.execute("SELECT DISTINCT channel_id FROM user_channels UNION SELECT DISTINCT channel_id FROM user_saved_channels")
        rows = await cur.fetchall()
        return {int(r["channel_id"]) for r in rows}

    async def get_user_saved_channels(self, user_id: int) -> list[tuple[int, str | None, str | None]]:
        cur = await self._db.execute(
            "SELECT channel_id, channel_title, username FROM user_saved_channels WHERE user_id = ?",
            (user_id,),
        )
        rows = await cur.fetchall()
        return [(int(r["channel_id"]), r["channel_title"], r["username"]) for r in rows]

    async def set_active_channel_from_saved(self, user_id: int, channel_id: int) -> bool:
        cur = await self._db.execute(
            "SELECT channel_title, username FROM user_saved_channels WHERE user_id = ? AND channel_id = ?",
            (user_id, channel_id),
        )
        row = await cur.fetchone()
        if not row:
            return False
        
        await self.set_user_channel(user_id, channel_id, row["channel_title"], row["username"])
        return True

    async def upsert_post(
        self,
        channel_id: int,
        message_id: int,
        text: str | None,
        date_utc: datetime,
        views: int,
        reactions_total: int,
        comments_count: int,
        raw_meta: dict[str, Any] | None = None,
    ) -> None:
        now = _utc_now_iso()
        raw = json.dumps(raw_meta, ensure_ascii=False) if raw_meta else None
        await self._db.execute(
            """
            INSERT INTO posts (
                channel_id, message_id, text, date_utc, views, reactions_total, comments_count, raw_meta, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(channel_id, message_id) DO UPDATE SET
                text = excluded.text,
                date_utc = excluded.date_utc,
                views = MAX(COALESCE(posts.views, 0), COALESCE(excluded.views, 0)),
                reactions_total = excluded.reactions_total,
                comments_count = excluded.comments_count,
                raw_meta = excluded.raw_meta,
                updated_at = excluded.updated_at
            """,
            (
                channel_id,
                message_id,
                text,
                date_utc.replace(tzinfo=timezone.utc).isoformat(),
                views,
                reactions_total,
                comments_count,
                raw,
                now,
            ),
        )
        await self._db.commit()

    async def update_post_metrics(
        self,
        channel_id: int,
        message_id: int,
        *,
        views: int | None = None,
        reactions_total: int | None = None,
        comments_count: int | None = None,
        raw_meta: dict[str, Any] | None = None,
    ) -> None:
        """Mavjud qatorni yangilash (tahrir / reaksiya yangilanishi)."""
        if views is None and reactions_total is None and comments_count is None and raw_meta is None:
            return
        now = _utc_now_iso()
        parts: list[str] = ["updated_at = ?"]
        params: list[Any] = [now]
        if views is not None:
            parts.append("views = MAX(COALESCE(views, 0), ?)")
            params.append(views)
        if reactions_total is not None:
            parts.append("reactions_total = ?")
            params.append(reactions_total)
        if comments_count is not None:
            parts.append("comments_count = MAX(COALESCE(comments_count, 0), ?)")
            params.append(comments_count)
        if raw_meta is not None:
            parts.append("raw_meta = ?")
            params.append(json.dumps(raw_meta, ensure_ascii=False))
            
        params.extend([channel_id, message_id])
        await self._db.execute(
            f"UPDATE posts SET {', '.join(parts)} WHERE channel_id = ? AND message_id = ?",
            params,
        )
        await self._db.commit()

    async def fetch_posts_in_range(
        self,
        channel_id: int,
        start: datetime,
        end: datetime,
    ) -> list[PostRow]:
        """Posts with date_utc in [start, end), stored as ISO strings for stable ordering."""
        cur = await self._db.execute(
            """
            SELECT channel_id, message_id, text, date_utc, views, reactions_total, comments_count
            FROM posts
            WHERE channel_id = ? AND date_utc >= ? AND date_utc < ?
            ORDER BY date_utc DESC
            """,
            (
                channel_id,
                start.replace(tzinfo=timezone.utc).isoformat(),
                end.replace(tzinfo=timezone.utc).isoformat(),
            ),
        )
        rows = await cur.fetchall()
        out: list[PostRow] = []
        for r in rows:
            out.append(
                PostRow(
                    channel_id=int(r["channel_id"]),
                    message_id=int(r["message_id"]),
                    text=r["text"],
                    date_utc=datetime.fromisoformat(r["date_utc"]),
                    views=int(r["views"] or 0),
                    reactions_total=int(r["reactions_total"] or 0),
                    comments_count=int(r["comments_count"] or 0),
                )
            )
        return out

    async def export_posts_csv_rows(
        self,
        channel_id: int,
        start: datetime,
        end: datetime,
    ) -> Sequence[aiosqlite.Row]:
        cur = await self._db.execute(
            """
            SELECT message_id, text, date_utc, views, reactions_total, comments_count
            FROM posts
            WHERE channel_id = ? AND date_utc >= ? AND date_utc < ?
            ORDER BY date_utc ASC
            """,
            (
                channel_id,
                start.replace(tzinfo=timezone.utc).isoformat(),
                end.replace(tzinfo=timezone.utc).isoformat(),
            ),
        )
        return await cur.fetchall()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
