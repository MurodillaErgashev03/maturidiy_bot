"""
Telegram HTML text for analytics reports and CSV export helpers.
"""
from __future__ import annotations

import csv
import io

from database.db import PostRow
from services.analytics import ReportData, format_number


def _escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def format_report_html(data: ReportData, title: str) -> str:
    """Build a readable Telegram message (HTML)."""
    kind_label = "Weekly" if data.kind == "weekly" else "Monthly"
    lines: list[str] = [
        f"📊 <b>{_escape_html(title)}</b>",
        "",
        f"🗓 <i>{kind_label} window</i>: {_escape_html(data.start.strftime('%Y-%m-%d'))} → {_escape_html(data.end.strftime('%Y-%m-%d'))}",
        f"📝 Posts in period: <b>{len(data.posts)}</b>",
        "",
    ]

    if data.top_post:
        tp = data.top_post
        views_line = (
            f"Views: {format_number(tp.views)}"
            if tp.views > 0
            else "Views: <i>0 (Telegram ba'zan keyin yuboradi — postni yengil tahrir qilib saqlang)</i>"
        )
        lines += [
            "🔥 <b>Top Post</b>",
            f"Post ID: <code>{tp.message_id}</code>",
            views_line,
            f"Reactions: {format_number(tp.reactions_total)}",
            f"Comments: {format_number(tp.comments_count)}",
            "",
        ]
    if data.best_engagement and (
        data.top_post is None or data.best_engagement.post.message_id != data.top_post.message_id
    ):
        bp = data.best_engagement.post
        er = data.best_engagement.engagement_rate
        lines += [
            "⭐ <b>Best engagement rate</b>",
            f"Post ID: <code>{bp.message_id}</code> — {er * 100:.2f}%",
            "",
        ]

    lines.append(f"📈 <b>Top 5 by views</b>")
    if not data.top_views:
        lines.append("<i>No data — run /sync after connecting the channel.</i>")
    else:
        for i, p in enumerate(data.top_views, 1):
            lines.append(f"{i}. Post #{p.message_id} — {format_number(p.views)} views")

    lines += ["", "❤️ <b>Top 5 by reactions</b>"]
    if not data.top_reactions:
        lines.append("<i>No data.</i>")
    else:
        for i, p in enumerate(data.top_reactions, 1):
            lines.append(f"{i}. Post #{p.message_id} — {format_number(p.reactions_total)} reactions")

    lines += ["", "💬 <b>Top 5 by comments</b>"]
    if not data.top_comments:
        lines.append("<i>No data.</i>")
    else:
        for i, p in enumerate(data.top_comments, 1):
            lines.append(f"{i}. Post #{p.message_id} — {format_number(p.comments_count)} comments")

    lines += ["", f"📐 <b>Average engagement rate</b>: {data.avg_engagement_rate * 100:.2f}%"]
    if data.posts and all(p.views == 0 for p in data.posts):
        lines.append(
            "<i>Eslatma: barcha postlarda ko'rishlar hali 0 — Bot API yangi postda ko'pincha ko'rishni yubormaydi. "
            "Keyin yangilanadi yoki postni tahrir qiling.</i>"
        )
    if data.trend_delta_engagement is not None and data.prev_avg_engagement is not None:
        sign = "↑" if data.trend_delta_engagement >= 0 else "↓"
        lines.append(
            f"📉 <b>Trend vs previous period</b>: {sign} "
            f"{abs(data.trend_delta_engagement) * 100:.2f} pp "
            f"(prev avg {data.prev_avg_engagement * 100:.2f}%)"
        )

    return "\n".join(lines)


def posts_to_csv_bytes(rows: list[PostRow]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["message_id", "date_utc", "views", "reactions_total", "comments_count", "engagement_rate", "text"])
    for p in rows:
        er = (
            (p.reactions_total + p.comments_count) / p.views
            if p.views > 0
            else 0.0
        )
        text = (p.text or "").replace("\r\n", "\n")
        w.writerow(
            [
                p.message_id,
                p.date_utc.isoformat(),
                p.views,
                p.reactions_total,
                p.comments_count,
                f"{er:.6f}",
                text[:5000],
            ]
        )
    return buf.getvalue().encode("utf-8")
