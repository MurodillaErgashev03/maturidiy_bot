"""
Buyruqlar: /start, /connect, /sync (ma'lumot), /weekly, /monthly, /tahlil (AI).
Tarix va Telethon yo'q — faqat bot admin + /connect dan keyingi yangi postlar saqlanadi.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aiogram import Router, F
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from telethon.errors import SessionPasswordNeededError

from config import Settings
from database.db import Database
from services.ai_insights import analyze_weekly_posts, split_for_telegram
from services.analytics import AnalyticsService
from services.report_formatter import format_report_html
from services.telethon_views import merge_telethon_views

logger = logging.getLogger(__name__)

router = Router(name="commands")

class AddChannelStates(StatesGroup):
    waiting_for_channel = State()

class TelethonLoginStates(StatesGroup):
    wait_phone = State()
    wait_code = State()
    wait_password = State()

_settings: Settings | None = None
_db: Database | None = None

MENU_BUTTON_TEXTS = {
    "📊 Haftalik hisobot",
    "📈 Oylik hisobot",
    "🤖 AI Tahlil",
    "📂 Mening kanallarim",
    "🔗 Kanal qo'shish",
    "🔑 Telegramga kirish",
}

# Telethon profil keshi: {session_path: (first_name, username)} — bot ishga tushganda yangilanadi
_telethon_profile_cache: dict[str, tuple[str, str | None]] | None = None


async def _get_telethon_profile(settings: Settings) -> tuple[str, str | None] | None:
    """Telethon sessiya mavjud va authorized bo'lsa, (first_name, username) qaytaradi."""
    global _telethon_profile_cache
    if not settings.telethon_api_id or not settings.telethon_api_hash or not settings.telethon_session_path:
        return None
    session_path = Path(settings.telethon_session_path)
    session_file = session_path.with_suffix(".session") if session_path.suffix != ".session" else session_path
    if not session_file.is_file() and not session_path.is_file():
        return None
    cache_key = str(session_path)
    if _telethon_profile_cache is not None and cache_key in _telethon_profile_cache:
        return _telethon_profile_cache[cache_key]
    try:
        from telethon import TelegramClient
        client = TelegramClient(str(session_path), settings.telethon_api_id, settings.telethon_api_hash)
        await client.connect()
        try:
            if not await client.is_user_authorized():
                return None
            me = await client.get_me()
            name = getattr(me, 'first_name', '') or ''
            uname = getattr(me, 'username', None)
            if _telethon_profile_cache is None:
                _telethon_profile_cache = {}
            _telethon_profile_cache[cache_key] = (name, uname)
            return (name, uname)
        finally:
            await client.disconnect()
    except Exception:
        logger.debug("Telethon profil olishda xatolik", exc_info=True)
        return None


def _invalidate_telethon_profile_cache() -> None:
    global _telethon_profile_cache
    _telethon_profile_cache = None


def _set_telethon_profile_cache(settings: Settings, name: str, uname: str | None) -> None:
    """Profil keshini to'g'ridan-to'g'ri o'rnatish (login muvaffaqiyatli bo'lganda)."""
    global _telethon_profile_cache
    cache_key = str(settings.telethon_session_path or "sessions/user_session")
    if _telethon_profile_cache is None:
        _telethon_profile_cache = {}
    _telethon_profile_cache[cache_key] = (name, uname)


async def _build_menu_kb(settings: Settings) -> ReplyKeyboardMarkup:
    """Dinamik menyu — login qilingan bo'lsa profil nomi ko'rsatiladi."""
    profile = await _get_telethon_profile(settings)
    if profile:
        name, uname = profile
        label = f"👤 {name}"
        if uname:
            label += f" (@{uname})"
    else:
        label = "🔑 Telegramga kirish"

    return ReplyKeyboardMarkup(
        keyboard=[
        [KeyboardButton(text="📊 Haftalik hisobot"), KeyboardButton(text="📈 Oylik hisobot")],
        [KeyboardButton(text="🤖 AI Tahlil")],
        [KeyboardButton(text="🔗 Kanal qo'shish"), KeyboardButton(text="📂 Mening kanallarim")],
        [KeyboardButton(text=label)]
        ],
        resize_keyboard=True,
        is_persistent=True
    )

def inject_deps(settings: Settings, db: Database) -> None:
    global _settings, _db
    _settings = settings
    _db = db


def _deps() -> tuple[Settings, Database]:
    if _settings is None or _db is None:
        raise RuntimeError("Handlers not initialized")
    return _settings, _db


def _telethon_session_file(settings: Settings) -> Path:
    session_path = Path(settings.telethon_session_path or "sessions/user_session")
    if session_path.suffix != ".session":
        session_path = session_path.with_suffix(".session")
    return session_path


def _should_auto_prompt_telethon_login(settings: Settings) -> bool:
    if not settings.telethon_api_id or not settings.telethon_api_hash:
        return False
    return not _telethon_session_file(settings).exists()


async def _start_telethon_login_prompt(message: Message, state: FSMContext, *, auto_started: bool = False) -> None:
    settings, _ = _deps()
    if not settings.telethon_api_id or not settings.telethon_api_hash:
        await message.answer("API_ID va API_HASH .env faylida kiritilmagan. Login qilish imkonsiz.")
        return

    await state.clear()
    intro = "Start bosilgani uchun Telegram login boshlandi.\n\n" if auto_started else "Ko'rishlar va kommentlar sonini 100% to'g'ri olish uchun akkauntni ulaymiz.\n\n"
    await message.answer(
        intro
        + "Iltimos, Telegram raqamingizni xalqaro formatda kiriting:\n"
        + "(Masalan: <code>+998901234567</code>)\n\n"
        + "<i>Bekor qilish uchun menyudagi boshqa tugmani bosing.</i>",
        parse_mode="HTML",
    )
    await state.set_state(TelethonLoginStates.wait_phone)


async def _route_menu_action(message: Message, state: FSMContext) -> bool:
    text = (message.text or "").strip()
    if not text:
        return False

    if text == "/start":
        await cmd_start(message, state)
        return True
    if text == "📊 Haftalik hisobot":
        await state.clear()
        await cmd_weekly(message)
        return True
    if text == "📈 Oylik hisobot":
        await state.clear()
        await cmd_monthly(message)
        return True
    if text == "🤖 AI Tahlil":
        await state.clear()
        await cmd_ai_weekly(message)
        return True
    if text == "📂 Mening kanallarim":
        await state.clear()
        await txt_my_channels(message)
        return True
    if text == "🔗 Kanal qo'shish":
        await state.clear()
        await txt_add_channel(message, state)
        return True
    if text == "🔑 Telegramga kirish":
        await _start_telethon_login_prompt(message, state)
        return True
    if text.startswith("👤 "):
        # Profil tugmasi bosildi — profil ma'lumotini ko'rsatish
        await _show_profile_info(message)
        return True
    return False


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    settings, _ = _deps()
    await state.clear()
    kb = await _build_menu_kb(settings)
    await message.answer(
        "👋 <b>Channel Analytics Bot</b>\n\n"
        "Faqat <b>bot kanalga admin qilingandan keyin</b> chiqadigan yangi postlar "
        "hisobga olinadi (eski tarix yo'q, telefon bilan login shart emas).\n\n"
        "<b>Tartib</b>\n"
        "1) Meni kanalga <b>admin</b> qiling\n"
        "2) <code>/connect @kanal</code> yoki <code>/connect -100...</code>\n"
        "3) Keyin chiqqan postlar avtomatik saqlanadi\n\n"
        "Hisobotlar: <code>/weekly</code>, <code>/monthly</code>, CSV tugmalari.\n\n"
        "AI tahlil (kalit kerak): <code>/tahlil</code> yoki <code>/analyze</code> — "
        "oxirgi 7 kun postlari bo'yicha tavsiyalar.\n\n"
        "Ko'rishlarni ilovaga yaqin qilish (ixtiyoriy): <code>API_ID</code> + "
        "<code>API_HASH</code> + Telethon sessiya, keyin <code>python login_telethon.py</code> "
        "(bir marta).",
        parse_mode="HTML",
        reply_markup=kb
    )
    if _should_auto_prompt_telethon_login(settings):
        await _start_telethon_login_prompt(message, state, auto_started=True)


@router.message(Command("connect"))
async def cmd_connect(message: Message) -> None:
    _, db = _deps()
    if not message.from_user:
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer(
            "Format: <code>/connect @kanal</code> yoki <code>/connect -1001234567890</code>",
            parse_mode="HTML",
        )
        return
    ref = parts[1].strip()
    try:
        chat = await message.bot.get_chat(ref)
        cid = int(chat.id)
        title = chat.title
        uname = chat.username
        await db.set_user_channel(
            message.from_user.id,
            channel_id=cid,
            channel_title=title,
            username=uname,
        )
        await message.answer(
            f"✅ Kanal ulandi: <b>{title or ref}</b>\n"
            f"<code>channel_id={cid}</code>\n\n"
            f"Endi shu kanalga chiqadigan <b>yangi</b> postlar avtomatik saqlanadi.",
            parse_mode="HTML",
        )
    except Exception as e:  # noqa: BLE001
        logger.exception("connect failed")
        await message.answer(
            f"❌ Kanal topilmadi yoki bot kanalda admin emas: {e}",
            parse_mode="HTML",
        )


@router.message(Command("sync"))
async def cmd_sync(message: Message) -> None:
    await message.answer(
        "ℹ️ <b>/sync</b> endi shart emas.\n\n"
        "Postlar kanalga chiqishi bilan <b>avtomatik</b> yoziladi "
        "(oldingi tarix emas — faqat ulanishdan keyingi yangi postlar).\n\n"
        "Hisobot: <code>/weekly</code> yoki <code>/monthly</code>",
        parse_mode="HTML",
    )


@router.message(F.text == "🔗 Kanal qo'shish")
async def txt_add_channel(message: Message, state: FSMContext) -> None:
    await message.answer(
        "<b>Kanal qo'shish:</b>\n\n"
        "1. Avval botni o'z kanalingizga <b>admin</b> qilib qo'shing.\n"
        "2. Keyin shu yerga kanalning silkasi/userini (masalan: <b>@kanalingiz</b> yoki <b>t.me/kanalingiz</b>) yoki maxsus ID'sini yuboring.\n\n"
        "<i>Bekor qilish uchun boshqa istalgan tugmani bosing.</i>",
        parse_mode="HTML"
    )
    await state.set_state(AddChannelStates.waiting_for_channel)


@router.message(AddChannelStates.waiting_for_channel)
async def process_channel_input(message: Message, state: FSMContext) -> None:
    _, db = _deps()
    if not message.from_user or not message.text:
        return
        
    text = message.text.strip()
    if text in MENU_BUTTON_TEXTS or text == "/start" or text.startswith("👤 "):
        await _route_menu_action(message, state)
        return

    # Clear state immediately so subsequent messages aren't trapped
    await state.clear()
    
    # Extract username if it's a link
    if "t.me/" in text:
        username = text.split("t.me/")[-1].split("/")[0]
        ref = f"@{username}"
    elif text.startswith("https://"):
        ref = text # Should be handled by t.me logic above, but fallback
    else:
        ref = text

    try:
        chat = await message.bot.get_chat(ref)
        cid = int(chat.id)
        title = chat.title
        uname = chat.username
        await db.set_user_channel(
            message.from_user.id,
            channel_id=cid,
            channel_title=title,
            username=uname,
        )
        await message.answer(
            f"✅ Kanal ulandi: <b>{title or ref}</b>\n"
            f"<code>channel_id={cid}</code>\n\n"
            f"Endi shu kanalga chiqadigan <b>yangi</b> postlar avtomatik saqlanadi.",
            parse_mode="HTML",
        )
    except Exception as e:  # noqa: BLE001
        logger.exception("connect failed via state input")
        await message.answer(
            f"❌ Kanal topilmadi yoki bot kanalda admin emas: {e}\n\nIltimos, qayta urinib ko'ring (<code>/connect</code>).",
            parse_mode="HTML",
        )

@router.message(F.text == "📂 Mening kanallarim")
async def txt_my_channels(message: Message) -> None:
    _, db = _deps()
    if not message.from_user:
        return
        
    channels = await db.get_user_saved_channels(message.from_user.id)
    if not channels:
        await message.answer("Sizda hali ulangan kanallar yo'q. Avval '🔗 Kanal qo'shish' tugmasi orqali kanal ulang.", parse_mode="HTML")
        return
        
    buttons = []
    for cid, title, uname in channels:
        name = title or uname or str(cid)
        buttons.append([InlineKeyboardButton(text=name, callback_data=f"set_channel:{cid}")])
        
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await message.answer("<b>Mening kanallarim</b>\n\nHaftalik yoki oylik hisobotini ko'rmoqchi bo'lgan active kanalni tanlang:", reply_markup=kb, parse_mode="HTML")


async def _send_report(message: Message, kind: str) -> None:
    settings, db = _deps()
    if not message.from_user:
        return
    row = await db.get_user_channel(message.from_user.id)
    if not row:
        await message.answer("Avval <code>/connect</code> qiling.", parse_mode="HTML")
        return
    channel_id, title, username = row
    svc = AnalyticsService(db)
    from services.analytics import ReportKind

    rk: ReportKind = "weekly" if kind == "weekly" else "monthly"
    data = await svc.build_report(channel_id, rk)
    # Telethon orqali views va comments yangilash
    if data.posts:
        from dataclasses import replace as dc_replace
        updated_posts = await merge_telethon_views(settings, db, username,channel_id,  list(data.posts))
        # top listlarni ham yangilash
        data = dc_replace(data, posts=updated_posts)
        # top_views, top_reactions, top_comments, top_post, best_engagement ham qayta hisoblash
        from services.analytics import _top_n, _pick_best_post, _engagement_rate
        top_views = _top_n(updated_posts, lambda p: p.views, 5)
        top_reactions = _top_n(updated_posts, lambda p: p.reactions_total, 5)
        top_comments = _top_n(updated_posts, lambda p: p.comments_count, 5)
        hero = top_views[0] if top_views else None
        best = _pick_best_post(updated_posts)
        posts_with_views = [p for p in updated_posts if p.views > 0]
        avg_e = (
            sum(_engagement_rate(p) for p in posts_with_views) / len(posts_with_views)
            if posts_with_views
            else 0.0
        )
        data = dc_replace(
            data,
            top_views=top_views,
            top_reactions=top_reactions,
            top_comments=top_comments,
            top_post=hero,
            best_engagement=best,
            avg_engagement_rate=avg_e,
        )
    if not data.posts:
        await message.answer(
            "📭 Bu davrda ma'lumot yo'q. Kanalga yangi post chiqishini kuting "
            "(yoki /connect va bot admin ekanini tekshiring).",
            parse_mode="HTML",
        )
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
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.message(Command("weekly"))
@router.message(F.text == "📊 Haftalik hisobot")
async def cmd_weekly(message: Message) -> None:
    await _send_report(message, "weekly")


@router.message(Command("monthly"))
@router.message(F.text == "📈 Oylik hisobot")
async def cmd_monthly(message: Message) -> None:
    await _send_report(message, "monthly")


@router.message(Command("tahlil", "analyze"))
@router.message(F.text == "🤖 AI Tahlil")
async def cmd_ai_weekly(message: Message) -> None:
    """Oxirgi 7 kun postlari + metrikalar → LLM tahlili (OpenAI-ga mos API)."""
    settings, db = _deps()
    if not message.from_user:
        return

    if not settings.openai_api_key:
        await message.answer(
            "🤖 AI tahlil uchun <code>OPENAI_API_KEY</code> kerak (`.env` faylida).\n\n"
            "OpenAI, OpenRouter yoki boshqa OpenAI-ga mos API ishlatish mumkin.\n"
            "Ixtiyoriy: <code>OPENAI_MODEL</code>, <code>OPENAI_BASE_URL</code>.",
            parse_mode="HTML",
        )
        return

    row = await db.get_user_channel(message.from_user.id)
    if not row:
        await message.answer("Avval <code>/connect</code> qiling.", parse_mode="HTML")
        return

    channel_id, title, username = row
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=7)
    posts = await db.fetch_posts_in_range(channel_id, start, now)
    posts = posts[:50]
    if not posts:
        await message.answer("Oxirgi 7 kunda post yo'q — tahlil uchun ma'lumot kam.", parse_mode="HTML")
        return

    status = await message.answer("⏳ AI haftalik tahlil tayyorlanmoqda… (bir necha soniya)")
    posts = await merge_telethon_views(settings, db, username, channel_id, posts)
    
    # Komment matnlarini olish
    from services.telethon_views import fetch_post_comments
    comment_ids = [p.message_id for p in posts if p.comments_count > 0]
    comments_map: dict[int, list[str]] = {}
    if comment_ids:
        comments_map = await fetch_post_comments(settings, channel_id, comment_ids)
    
    if username:
        prefix = f"https://t.me/{username.replace('@', '')}/"
    else:
        # channel_id format -100xxxxxxxxxx -> xxxxxxxxxx
        clean_id = str(channel_id).replace("-100", "")
        prefix = f"https://t.me/c/{clean_id}/"

    try:
        text = await analyze_weekly_posts(
            posts,
            title or str(channel_id),
            prefix,
            api_key=settings.openai_api_key,
            model=settings.openai_model,
            base_url=settings.openai_base_url,
            comments_map=comments_map,
        )
        await status.delete()
        for chunk in split_for_telegram(text):
            await message.answer(chunk, disable_web_page_preview=True)
    except ValueError as e:
        await status.edit_text(f"❌ {e}")
    except Exception as e:  # noqa: BLE001
        logger.exception("AI weekly report failed")
        await status.edit_text(f"❌ Xatolik yuz berdi: {e}")

@router.message(F.text == "🔑 Telegramga kirish")
async def txt_telethon_login(message: Message, state: FSMContext) -> None:
    await _start_telethon_login_prompt(message, state)


@router.message(F.text.startswith("👤 "))
async def txt_profile_button(message: Message) -> None:
    await _show_profile_info(message)


async def _show_profile_info(message: Message) -> None:
    settings, _ = _deps()
    profile = await _get_telethon_profile(settings)
    if not profile:
        await message.answer("Profil topilmadi. Qaytadan login qiling.")
        return
    name, uname = profile
    text = f"👤 <b>Ulangan akkaunt</b>\n\nIsm: <b>{name}</b>"
    if uname:
        text += f"\nUsername: @{uname}"
    text += "\n\n<i>Bu akkaunt orqali ko'rishlar va kommentlar olinadi.</i>"
    await message.answer(text, parse_mode="HTML")

@router.message(TelethonLoginStates.wait_phone)
async def process_phone(message: Message, state: FSMContext) -> None:
    if not message.text:
        return
    if await _route_menu_action(message, state):
        return

    phone = message.text.strip().replace(" ", "").replace("-", "")
    await state.update_data(phone=phone)
    
    settings, _ = _deps()
    from telethon import TelegramClient
    path = settings.telethon_session_path or "sessions/user_session"
    
    client = TelegramClient(path, settings.telethon_api_id, settings.telethon_api_hash)
    await client.connect()
    try:
        res = await client.send_code_request(phone)
        await state.update_data(phone_code_hash=res.phone_code_hash)
        await message.answer("Raqamingizga Telegram orqali maxsus tasdiqlash kodi jo'natildi.\nIltimos, o'sha kodni menga yozing:")
        await state.set_state(TelethonLoginStates.wait_code)
    except Exception as e:
        await message.answer(f"❌ Xatolik yuz berdi: {e}\nQaytadan '🔑 Telegramga kirish' tugmasini bosing.")
        await state.clear()
    finally:
        await client.disconnect()

@router.message(TelethonLoginStates.wait_code)
async def process_code(message: Message, state: FSMContext) -> None:
    if not message.text:
        return
    if await _route_menu_action(message, state):
        return

    code = message.text.strip()
    data = await state.get_data()
    phone = data.get("phone")
    phone_code_hash = data.get("phone_code_hash")
    
    settings, _ = _deps()
    from telethon import TelegramClient
    path = settings.telethon_session_path or "sessions/user_session"
    
    client = TelegramClient(path, settings.telethon_api_id, settings.telethon_api_hash)
    await client.connect()
    try:
        await client.sign_in(phone=phone, code=code, phone_code_hash=phone_code_hash)
        me = await client.get_me()
        pname = getattr(me, 'first_name', '') or ''
        puname = getattr(me, 'username', None)
        _set_telethon_profile_cache(settings, pname, puname)
        await state.clear()
    except SessionPasswordNeededError:
        await message.answer("Sizning akkauntingizda 2 bosqichli tekshirish (parol) yoqilgan ekan.\nIltimos, o'sha parolingizni yozing:")
        await state.set_state(TelethonLoginStates.wait_password)
    except Exception as e:
        await message.answer(f"\u274c Kod xato yoki boshqa xatolik yuz berdi: {e}\nQaytadan urinib ko'ring.")
        await state.clear()
    finally:
        await client.disconnect()

    # Menyuni login natijasidan keyin yangilash (client disconnect bo'lgandan keyin)
    profile = await _get_telethon_profile(settings)
    if profile:
        kb = await _build_menu_kb(settings)
        await message.answer("\u2705 Muvaffaqiyatli! Akkauntingiz tizimga ulandi. Endi hisobot va tahlillar aniq ko'rishlar hamda kommentlar bilan ishlaydi.", reply_markup=kb)

@router.message(TelethonLoginStates.wait_password)
async def process_password(message: Message, state: FSMContext) -> None:
    if not message.text:
        return
    if await _route_menu_action(message, state):
        return

    pwd = message.text.strip()
    
    settings, _ = _deps()
    from telethon import TelegramClient
    path = settings.telethon_session_path or "sessions/user_session"
    
    client = TelegramClient(path, settings.telethon_api_id, settings.telethon_api_hash)
    await client.connect()
    try:
        await client.sign_in(password=pwd)
        me = await client.get_me()
        pname = getattr(me, 'first_name', '') or ''
        puname = getattr(me, 'username', None)
        _set_telethon_profile_cache(settings, pname, puname)
        
        # O'chirish zarur - xatoda qolmaslik uchun o'zgaruvchilarni tozalaymiz
        await message.delete() # foydalanuvchining parolini guruh/bot yozishmalaridan o'chirish u-n
    except Exception as e:
        await message.answer(f"\u274c Parol xato yoki boshqa xatolik yuz berdi: {e}\nQaytadan ishlarni boshlang.")
    finally:
        await state.clear()
        await client.disconnect()

    # Menyuni login natijasidan keyin yangilash
    profile = await _get_telethon_profile(settings)
    if profile:
        kb = await _build_menu_kb(settings)
        await message.answer("\u2705 Parol to'g'ri! Muvaffaqiyatli tizimga kirdingiz. Endi tahlillar 100% ishonchli olinadi.", reply_markup=kb)
