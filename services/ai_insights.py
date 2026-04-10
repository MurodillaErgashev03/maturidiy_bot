"""
Haftalik postlar bo'yicha LLM tahlili (OpenAI-ga mos Chat Completions API).
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import aiohttp

from database.db import PostRow

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Sen Telegram kanal analitikasi bo'yicha rasmiy maslahatchisan. Foydalanuvchiga faqat o'zbek tilida, rasmiy uslubda javob berasan.

QAT'IY QOIDALAR (FORMAT VA DIZAYN):
1. UMUMAN yulduzcha (** yoki *) va reshyotka (#, ##, ###) belgilarini ishlatma! Bular qat'iyan taqiqlanadi. 
2. Hech qanday emojilardan foydalanma.
3. Keng qamrovli umumiy gaplarni (masalan "Umumiy tahlil") umuman yozma. Faqat pastdagi savollarga aniq va lo'nda javob ber.
4. Postlarga ishora qilganda faqat oddiy havola shaklida yoz. (Masalan: Post manzili: https://t.me/kanal/123).

MAZMUN BO'YICHA QAT'IY QOLIP:
Sen yuboriladigan postlar jadvaliga qarab, FAQAT va QAT'IY ravishda quyidagi 4 ta tuzilmaga javob yozishing shart (boshqa ortiqcha muqaddimasiz):

1. Hafta davomidagi eng yaxshi post qaysi va uning ko'rsatkichlari qanday? (Uning havolasi, ko'rishlar soni, kommentlar soni va reaksiya sonini kiriting).
2. Nega bu post yaxshi natija qayd etdi va odamlarga nima uchun qiziq bo'ldi? (To'g'ri qilingan ishlar).
3. Eng yomon (zaif) post qaysi va uning ko'rsatkichlari qanday? (Havolasi, ko'rishlar, kommentlar va reaksiyalar soni. Agar faqat 1 ta post bo'lsa ham uning nisbatan zaif tomonini yoz).
4. Bu postda nima xatolar qilingan va nima sababdan yomon ko'rsatkich qayd etdi? (Agar ko'rishlar 0 bo'lsa, Telegram API kechikishini sabab qilib ko'rsat).

Eslatma: Agar postlarning izohlari (komment matnlari) berilgan bo'lsa, ularni ham tahlilga kiritib, auditoriya qaytaloqiga baho ber."""


def _posts_to_prompt_table(
    posts: list[PostRow],
    channel_url_prefix: str,
    max_text: int = 280,
    comments_map: dict[int, list[str]] | None = None,
) -> str:
    lines: list[str] = []
    for p in posts:
        snippet = (p.text or "").replace("\n", " ").strip()[:max_text]
        if len((p.text or "")) > max_text:
            snippet += "\u2026"
        er = (p.reactions_total + p.comments_count) / p.views if p.views > 0 else 0.0
        post_url = f"{channel_url_prefix}{p.message_id}"
        line = (
            f"- Havola (URL): {post_url} | ko'rish={p.views} | reaksiya={p.reactions_total} | "
            f"izoh={p.comments_count} | ER={er:.4f} | matn: {snippet}"
        )
        if comments_map and p.message_id in comments_map:
            comment_texts = comments_map[p.message_id]
            line += f"\n  Kommentlar ({len(comment_texts)} ta):"
            for ct in comment_texts[:10]:
                short = ct.replace("\n", " ").strip()[:150]
                line += f"\n    - {short}"
        lines.append(line)
    return "\n".join(lines)


def _retry_wait_sec(resp: aiohttp.ClientResponse, attempt: int) -> float:
    ra = resp.headers.get("Retry-After")
    if ra:
        try:
            return min(120.0, float(ra))
        except ValueError:
            pass
    # RPM uchun: 3s, 8s, 20s
    return [3.0, 8.0, 20.0][min(attempt, 2)]


def _fail_message(status: int, raw: str) -> str:
    if status == 404 and "models/" in raw and "not found" in raw.lower():
        return (
            "Model topilmadi (404). .env da OPENAI_MODEL=gemini-2.5-flash qiling "
            "(gemini-1.5-flash endi yo'q). Ro'yxat: ai.google.dev/gemini-api/docs/models"
        )
    if status == 429:
        return (
            "AI limiti (429): daqiqalik/kunlik quota tugagan yoki juda ko'p so'rov. "
            "1–2 daqiqa kutib qayta /tahlil yozing; "
            "aistudio.google.com → Plan & Billing dan limitni tekshiring."
        )
    if status == 503:
        return "AI vaqtincha band (503). Bir ozdan keyin qayta urinib ko'ring."
    snippet = raw[:280].replace("\n", " ")
    return f"AI xizmati xatosi ({status}): {snippet}"


async def analyze_weekly_posts(
    posts: list[PostRow],
    channel_title: str,
    channel_url_prefix: str,
    *,
    api_key: str,
    model: str,
    base_url: str,
    timeout_sec: int = 120,
    comments_map: dict[int, list[str]] | None = None,
) -> str:
    if not posts:
        return "Tahlil uchun post yo'q."

    table = _posts_to_prompt_table(
        sorted(posts, key=lambda x: x.date_utc, reverse=True),
        channel_url_prefix,
        comments_map=comments_map,
    )
    user_msg = (
        f"Kanal: {channel_title}\n"
        f"Postlar soni (oxirgi 7 kun): {len(posts)}\n\n"
        f"Postlar (jadval):\n{table}\n\n"
        "Yuqoridagi ma'lumotlar bo'yicha haftalik tahlil va tavsiyalar yoz."
    )

    url = f"{base_url}/chat/completions"
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
        "temperature": 0.5,
        "max_tokens": 2500,
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    max_attempts = 4
    raw = ""

    async with aiohttp.ClientSession() as session:
        for attempt in range(max_attempts):
            async with session.post(
                url,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=timeout_sec),
            ) as resp:
                raw = await resp.text()
                if resp.status == 200:
                    break
                if resp.status in (429, 503) and attempt < max_attempts - 1:
                    wait = _retry_wait_sec(resp, attempt)
                    logger.warning(
                        "AI API %s, %.0fs kutib qayta urinamiz (attempt %s/%s)",
                        resp.status,
                        wait,
                        attempt + 1,
                        max_attempts,
                    )
                    await asyncio.sleep(wait)
                    continue
                logger.error("AI API error %s: %s", resp.status, raw[:500])
                raise ValueError(_fail_message(resp.status, raw))

    data = json.loads(raw)
    try:
        text = str(data["choices"][0]["message"]["content"]).strip()
        # Strictly remove markdown artifacts if the AI fails to follow instructions
        text = text.replace("**", "").replace("*", "").replace("###", "").replace("##", "").replace("#", "")
        return text
    except (KeyError, IndexError, TypeError) as e:
        logger.error("Bad AI response: %s", raw[:500])
        raise ValueError("AI javobini o'qib bo'lmadi") from e


def split_for_telegram(text: str, limit: int = 4000) -> list[str]:
    """Telegram xabari ~4096 belgi; bo‘limlarga bo‘lish."""
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    rest = text
    while rest:
        if len(rest) <= limit:
            parts.append(rest)
            break
        cut = rest.rfind("\n\n", 0, limit)
        if cut < limit // 2:
            cut = rest.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        parts.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    return [p for p in parts if p]
