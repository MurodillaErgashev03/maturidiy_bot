# Telegram Channel Analytics Bot

Python 3.10+ bot: **faqat bot kanalga admin qilingandan keyin** chiqadigan **yangi** postlarni saqlaydi (kanal tarixini emas). Telethon, `API_ID` yoki telefon bilan login **kerak emas**.

## Qanday ishlaydi

- Foydalanuvchi `/connect @kanal` qiladi (bot o‘sha kanalda **admin** bo‘lishi kerak).
- Keyin yangi postlar **`channel_post`** yangilanishi orqali bazaga yoziladi.
- `/weekly` va `/monthly` hisobotlar faqat saqlangan postlar bo‘yicha.
- **Reaksiya** yangilanishi `message_reaction_count` bilan yangilanadi (mumkin bo‘lsa).
- **Izohlar soni** Bot API cheklovi tufayli odatda **0** (alohida hisoblanmaydi).

## O‘rnatish

```bash
cd moturidiy_bot
python -m venv .venv
# Windows:
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
# .env da faqat BOT_TOKEN majburiy
python bot.py
```

## Buyruqlar

| Buyruq   | Tavsif                                      |
|----------|---------------------------------------------|
| `/start` | Qisqa yo‘riqnoma                            |
| `/connect @kanal` | Kanalni ulash (`get_chat`)             |
| `/sync`  | Endi kerak emas — ma’lumot xabari           |
| `/weekly` / `/monthly` | Hisobot                        |
| `/tahlil` / `/analyze` | **AI** — oxirgi 7 kun postlari bo‘yicha tahlil (`.env` da `OPENAI_API_KEY`) |

### AI tahlil

`.env` ga qo‘ying: `OPENAI_API_KEY` (OpenAI, OpenRouter, Groq va hokazo — `OPENAI_BASE_URL` ni moslang). Model: `OPENAI_MODEL` (masalan `gpt-4o-mini`).

Post matnlari tashqi API ga yuboriladi — maxfiylik siyosatini o‘qing.

## Reja

- **Haftalik**: har yakshanba (`WEEKLY_REPORT_*`, `TZ`).
- **Oylik**: oyning oxirgi kuni (`MONTHLY_REPORT_*`).

## Loyiha tuzilishi

```
moturidiy_bot/
  bot.py
  config.py
  database/db.py
  handlers/commands.py
  handlers/channel_updates.py   # channel_post, edited_channel_post, message_reaction_count
  handlers/callbacks.py
  services/analytics.py
  services/bot_ingest.py
  services/report_formatter.py
  services/scheduler_service.py
```

## Xavfsizlik

`.env` va `data/` ni jamoatchilikga chiqarmang.
