"""
Analytics: aggregates over stored posts for weekly/monthly windows.
Engagement rate = (reactions + comments) / max(views, 1).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

from database.db import Database, PostRow

ReportKind = Literal["weekly", "monthly"]


@dataclass(frozen=True)
class PostScore:
    post: PostRow
    engagement_rate: float


@dataclass(frozen=True)
class ReportData:
    kind: ReportKind
    start: datetime
    end: datetime
    posts: list[PostRow]
    top_views: list[PostRow]
    top_reactions: list[PostRow]
    top_comments: list[PostRow]
    # Hero: highest views in the window
    top_post: PostRow | None
    # Highest engagement rate among posts with views > 0
    best_engagement: PostScore | None
    avg_engagement_rate: float
    # Bonus: trend vs previous period of the same length
    trend_delta_engagement: float | None
    prev_avg_engagement: float | None


def _engagement_rate(p: PostRow) -> float:
    """Ko'rishlar 0 bo'lsa (API hali bermagan) — foizni noto'g'ri ko'rsatmaslik uchun 0."""
    if p.views <= 0:
        return 0.0
    return (p.reactions_total + p.comments_count) / p.views


def _pick_best_post(posts: list[PostRow]) -> PostScore | None:
    if not posts:
        return None
    # Prefer meaningful reach: require at least 1 view; pick max engagement rate
    scored = [PostScore(p, _engagement_rate(p)) for p in posts if p.views > 0]
    if not scored:
        scored = [PostScore(p, _engagement_rate(p)) for p in posts]
    if not scored:
        return None
    return max(scored, key=lambda x: x.engagement_rate)


def _top_n(posts: list[PostRow], key, n: int = 5) -> list[PostRow]:
    return sorted(posts, key=key, reverse=True)[:n]


class AnalyticsService:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def build_report(
        self,
        channel_id: int,
        kind: ReportKind,
        *,
        now: datetime | None = None,
    ) -> ReportData:
        now = now or datetime.now(timezone.utc)
        if kind == "weekly":
            length = timedelta(days=7)
        else:
            length = timedelta(days=30)

        end = now
        start = end - length
        posts = await self._db.fetch_posts_in_range(channel_id, start, end)

        # Previous window for trend (same length, immediately before `start`)
        prev_end = start
        prev_start = prev_end - length
        prev_posts = await self._db.fetch_posts_in_range(channel_id, prev_start, prev_end)

        top_views = _top_n(posts, lambda p: p.views, 5)
        top_reactions = _top_n(posts, lambda p: p.reactions_total, 5)
        top_comments = _top_n(posts, lambda p: p.comments_count, 5)
        hero = top_views[0] if top_views else None
        best = _pick_best_post(posts)

        posts_with_views = [p for p in posts if p.views > 0]
        avg_e = (
            sum(_engagement_rate(p) for p in posts_with_views) / len(posts_with_views)
            if posts_with_views
            else 0.0
        )
        prev_with_views = [p for p in prev_posts if p.views > 0]
        prev_avg = (
            sum(_engagement_rate(p) for p in prev_with_views) / len(prev_with_views)
            if prev_with_views
            else None
        )
        trend = (avg_e - prev_avg) if prev_avg is not None else None

        return ReportData(
            kind=kind,
            start=start,
            end=end,
            posts=posts,
            top_views=top_views,
            top_reactions=top_reactions,
            top_comments=top_comments,
            top_post=hero,
            best_engagement=best,
            avg_engagement_rate=avg_e,
            trend_delta_engagement=trend,
            prev_avg_engagement=prev_avg,
        )


def format_number(n: int) -> str:
    return f"{n:,}"
