import asyncio
import json
import logging
import os
import sqlite3
from urllib.parse import parse_qsl

from aiohttp import web
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    MenuButtonWebApp,
    Message,
    PreCheckoutQuery,
    WebAppInfo,
)

logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.getenv("BOT_TOKEN", "ВСТАВ_СЮДИ_ТОКЕН_ВІД_BOTFATHER")
WEBAPP_URL = os.getenv("WEBAPP_URL", "https://твій-логін.github.io/твій-репозиторій/")
DB_PATH = os.getenv("DB_PATH", "upgradergift.db")
REFERRAL_BONUS_STARS = 5  # Бонус за запрошеного друга

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
router = Router()
dp.include_router(router)


# ================= БАЗА ДАНИХ SQLITE =================
def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            balance INTEGER DEFAULT 0,
            deposited INTEGER DEFAULT 0,
            referrer_id INTEGER DEFAULT NULL,
            claimed_refs INTEGER DEFAULT 0
        )
    """)
    conn.commit()
    conn.close()


def get_or_create_user(user_id: int, username: str = "", first_name: str = "", referrer_id: int | None = None):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT user_id, username, first_name, balance, deposited, referrer_id, claimed_refs FROM users WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    if not row:
        valid_ref = referrer_id if (referrer_id and referrer_id != user_id) else None
        c.execute(
            "INSERT INTO users (user_id, username, first_name, balance, deposited, referrer_id, claimed_refs) VALUES (?, ?, ?, 0, 0, ?, 0)",
            (user_id, username, first_name, valid_ref),
        )
        conn.commit()
        c.execute("SELECT user_id, username, first_name, balance, deposited, referrer_id, claimed_refs FROM users WHERE user_id = ?", (user_id,))
        row = c.fetchone()
    else:
        c.execute("UPDATE users SET username = ?, first_name = ? WHERE user_id = ?", (username or row[1], first_name or row[2], user_id))
        conn.commit()

    c.execute("SELECT COUNT(*) FROM users WHERE referrer_id = ?", (user_id,))
    ref_count = c.fetchone()[0]
    conn.close()
    return {
        "user_id": row[0],
        "username": row[1],
        "first_name": row[2],
        "balance": row[3],
        "deposited": row[4],
        "referrer_id": row[5],
        "claimed_refs": row[6],
        "referrals_count": ref_count,
    }


def add_stars(user_id: int, amount: int, is_deposit: bool = False):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    if is_deposit:
        c.execute("UPDATE users SET balance = balance + ?, deposited = deposited + ? WHERE user_id = ?", (amount, amount, user_id))
    else:
        c.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
    conn.commit()
    conn.close()


# ================= TELEGRAM BOT HANDLERS =================
@router.message(CommandStart())
async def cmd_start(message: Message):
    user = message.from_user
    ref_id = None
    args = message.text.split(maxsplit=1)
    if len(args) > 1 and args[1].startswith("ref_"):
        try:
            ref_id = int(args[1].replace("ref_", "").strip())
        except ValueError:
            ref_id = None

    get_or_create_user(user.id, user.username or "", user.first_name or "Игрок", ref_id)

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⚡ Открыть UPGRADERGIFT", web_app=WebAppInfo(url=WEBAPP_URL))]
        ]
    )
    await message.answer(
        f"🎄 <b>Добро пожаловать в UPGRADERGIFT, {user.first_name}!</b>\n\n"
        f"🎁 Открывай новогодние кейсы <b>Санта</b>, <b>Обычный</b> и <b>GTA</b>\n"
        f"⚡ Крути апгрейдер и забирай подарки Telegram!\n\n"
        f"👇 Нажми кнопку ниже, чтобы запустить игру:",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.pre_checkout_query()
async def process_pre_checkout(pre_checkout_query: PreCheckoutQuery):
    # Обязательно подтверждаем платёж Telegram Stars
    await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)


@router.message(F.successful_payment)
async def process_successful_payment(message: Message):
    payment = message.successful_payment
    if payment.currency == "XTR":
        stars_amount = payment.total_amount
        user_id = message.from_user.id
        get_or_create_user(user_id, message.from_user.username or "", message.from_user.first_name or "")
        add_stars(user_id, stars_amount, is_deposit=True)
        await message.answer(
            f"✅ <b>Оплата прошла успешно!</b>\n"
            f"На ваш баланс зачислено <b>+{stars_amount} ★</b>.",
            parse_mode="HTML",
        )


# ================= HTTP API ДЛЯ MINI APP =================
def cors_headers():
    return {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type",
    }


async def handle_options(request: web.Request):
    return web.Response(status=204, headers=cors_headers())


async def api_sync(request: web.Request):
    data = await request.json()
    user_id = int(data.get("user_id", 0))
    if not user_id:
        return web.json_response({"error": "no user_id"}, status=400, headers=cors_headers())
    u = get_or_create_user(
        user_id,
        data.get("username", ""),
        data.get("first_name", "Игрок"),
        int(data["ref_id"]) if data.get("ref_id") else None,
    )
    me = await bot.get_me()
    return web.json_response(
        {
            "ok": True,
            "bot_username": me.username,
            "balance": u["balance"],
            "deposited": u["deposited"],
            "referrals_count": u["referrals_count"],
        },
        headers=cors_headers(),
    )


async def api_create_invoice(request: web.Request):
    data = await request.json()
    user_id = int(data.get("user_id", 0))
    amount = int(data.get("amount", 20))

    # Строгий минимум 20 Stars
    if amount < 20:
        return web.json_response({"error": "Минимальное пополнение 20 ★"}, status=400, headers=cors_headers())

    invoice_link = await bot.create_invoice_link(
        title=f"Пополнение баланса на {amount} ★",
        description=f"Пополнение игрового баланса UPGRADERGIFT на {amount} Telegram Stars",
        payload=f"topup_{user_id}_{amount}",
        provider_token="",  # Для Telegram Stars (XTR) всегда пустая строка!
        currency="XTR",
        prices=[LabeledPrice(label=f"{amount} Stars", amount=amount)],
    )
    return web.json_response({"ok": True, "invoice_link": invoice_link}, headers=cors_headers())


async def api_claim_referrals(request: web.Request):
    data = await request.json()
    user_id = int(data.get("user_id", 0))
    u = get_or_create_user(user_id)
    unclaimed = max(0, u["referrals_count"] - u["claimed_refs"])
    if unclaimed <= 0:
        return web.json_response({"ok": True, "reward": 0, "referrals_count": u["referrals_count"]}, headers=cors_headers())

    reward = unclaimed * REFERRAL_BONUS_STARS
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("UPDATE users SET claimed_refs = ?, balance = balance + ? WHERE user_id = ?", (u["referrals_count"], reward, user_id))
    conn.commit()
    conn.close()
    return web.json_response({"ok": True, "reward": reward, "referrals_count": u["referrals_count"]}, headers=cors_headers())


async def main():
    init_db()
    try:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="Играть", web_app=WebAppInfo(url=WEBAPP_URL))
        )
    except Exception as e:
        logging.warning(f"Menu button setup skipped: {e}")

    app = web.Application()
    app.router.add_route("OPTIONS", "/{tail:.*}", handle_options)
    app.router.add_post("/api/sync", api_sync)
    app.router.add_post("/api/create-invoice", api_create_invoice)
    app.router.add_post("/api/claim-referrals", api_claim_referrals)

    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logging.info(f"API сервер запущен на порту {port}")

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
