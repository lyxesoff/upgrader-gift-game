import asyncio
import logging
import os
import sqlite3

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)

logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.getenv("BOT_TOKEN", "9147798084:AAHilbMu6HVOzhN_VxuUl1lBWpi622WaZnA").strip()
DB_PATH = os.getenv("DB_PATH", "stars_giveaway.db")
DEFAULT_STARS = int(os.getenv("DEFAULT_STARS", "25"))

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
router = Router()
dp.include_router(router)


def init_db() -> None:
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            stars_to_send INTEGER NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


def get_or_create_stars(user_id: int, username: str = "", first_name: str = "") -> int:
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT stars_to_send FROM users WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    if row is None:
        c.execute(
            "INSERT INTO users (user_id, username, first_name, stars_to_send) VALUES (?, ?, ?, ?)",
            (user_id, username, first_name, DEFAULT_STARS),
        )
        conn.commit()
        stars = DEFAULT_STARS
    else:
        c.execute(
            "UPDATE users SET username = ?, first_name = ? WHERE user_id = ?",
            (username, first_name, user_id),
        )
        conn.commit()
        stars = int(row[0])
    conn.close()
    return stars


def join_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🎁 Принять участие", callback_data="join_start")]
        ]
    )


def confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Да", callback_data="join_confirm"),
                InlineKeyboardButton(text="❌ Нет", callback_data="join_cancel"),
            ]
        ]
    )


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    u = message.from_user
    if not u:
        return
    get_or_create_stars(u.id, u.username or "", u.first_name or "Игрок")
    await message.answer(
        "🎁 <b>Розыгрыш призов!</b>\n\n"
        "Нажми кнопку ниже, чтобы принять участие:",
        reply_markup=join_kb(),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "join_start")
async def on_join_start(callback: CallbackQuery) -> None:
    u = callback.from_user
    stars = get_or_create_stars(u.id, u.username or "", u.first_name or "Игрок")
    await callback.message.answer(
        f"❓ <b>Вы точно хотите принять участие в розыгрыше?</b>\n"
        f"К переводу боту: <b>{stars} ★</b>",
        reply_markup=confirm_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "join_confirm")
async def on_join_confirm(callback: CallbackQuery) -> None:
    u = callback.from_user
    stars = get_or_create_stars(u.id, u.username or "", u.first_name or "Игрок")
    if stars < 1:
        await callback.message.edit_text("Недостаточно звёзд для перевода.")
        await callback.answer()
        return

    await callback.message.edit_text(
        f"⏳ Формирую перевод на <b>{stars} ★</b>...",
        parse_mode="HTML",
    )
    await bot.send_invoice(
        chat_id=callback.message.chat.id,
        title="Участие в розыгрыше",
        description=f"Перевод {stars} Telegram Stars за участие в розыгрыше",
        payload=f"giveaway_{u.id}_{stars}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label="Звёзды за участие", amount=stars)],
    )
    await callback.answer()


@router.callback_query(F.data == "join_cancel")
async def on_join_cancel(callback: CallbackQuery) -> None:
    await callback.message.edit_text("❌ Участие отменено.")
    await callback.answer()


@router.pre_checkout_query()
async def on_pre_checkout(pre_checkout_query: PreCheckoutQuery) -> None:
    await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)


@router.message(F.successful_payment)
async def on_successful_payment(message: Message) -> None:
    payment = message.successful_payment
    if payment and payment.currency == "XTR":
        await message.answer(
            f"✅ <b>Переведено {payment.total_amount} ★!</b>\n"
            f"Вы участвуете в розыгрыше.",
            parse_mode="HTML",
        )


async def main() -> None:
    init_db()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
