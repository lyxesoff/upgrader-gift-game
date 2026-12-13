import asyncio
import json
import logging
import os
import time
import aiosqlite
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, CommandObject, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message,
    CallbackQuery,
    LabeledPrice,
    PreCheckoutQuery,
    WebAppInfo,
    MenuButtonWebApp,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

import re
from pathlib import Path
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
import mechanics as game

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN в переменных окружения!")

BOT_USERNAME = os.getenv("BOT_USERNAME", "UpgraderGiftGame_bot").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "https://upgrader-gift-game.onrender.com").strip()
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin").strip()
DB_PATH = os.getenv("DB_PATH", "upgrader.db").strip()
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
ADMIN_CHAT_ID = int(os.getenv("ADMIN_ID", "0"))

BUSINESS_ID = os.getenv("BUSINESS_CONNECTION_ID", "")
ALLOWED_NFT = set(json.loads(os.getenv("NFT_SERIALS", "[]")))
MAX_FEE = int(os.getenv("MAX_TRANSFER_STARS", "0"))
GIFT_IDS = json.loads(os.getenv("GIFT_IDS", "{}"))
regular, stock = {}, {}


async def tx(action, *args):
    return await asyncio.to_thread(game.transaction, DB_PATH, action, *args)


def is_admin_check(user_id, username=""):
    return ADMIN_CHAT_ID > 0 and user_id == ADMIN_CHAT_ID


class AdminStates(StatesGroup):
    waiting_promo_code = State()
    waiting_promo_reward = State()
    waiting_promo_uses = State()

    waiting_bal_username = State()
    waiting_bal_amount = State()

def admin_main_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="🎟 Сделать промокод", callback_data="adm:new_promo")
    kb.button(text="💰 Балансы игроков", callback_data="adm:bal_user")
    kb.button(text="📋 Список промокодов", callback_data="adm:list_promos")
    kb.adjust(1)
    return kb.as_markup()


def fmt_num(val: float) -> str:
    return str(int(val)) if float(val).is_integer() else str(round(float(val), 2))


@dp.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject):
    user = message.from_user

    ref_id = None
    if command.args and command.args.startswith("ref_"):
        try:
            ref_id = int(command.args.split("_")[1])
        except ValueError:
            ref_id = None

    if ref_id is not None and not 0 < ref_id < 2**63:
        ref_id = None
    await tx(game.account, user.id, user.username or "", ref_id)
    kb = InlineKeyboardBuilder()
    kb.button(text="⚡ Открыть UpgraderGift App", web_app=WebAppInfo(url=WEBAPP_URL))
    await message.answer(
        "⚡ <b>UpgraderGift</b>\n\n"
        "• Апгрейд подарков до NFT\n"
        "• Ежедневная рулетка и промокоды в Профиле",
        parse_mode="HTML",
        reply_markup=kb.as_markup(),
    )


@dp.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext):
    user = message.from_user
    if not is_admin_check(user.id, user.username or ""):
        return
    await state.clear()
    await message.answer(
        f"👑 <b>Админ-панель UpgraderGift (@{ADMIN_USERNAME})</b>\n\nВыбери действие:",
        parse_mode="HTML",
        reply_markup=admin_main_kb(),
    )


@dp.callback_query(F.data == "adm:menu")
async def cb_admin_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin_check(call.from_user.id, call.from_user.username or ""):
        return
    await state.clear()
    await call.message.edit_text(
        f"👑 <b>Админ-панель UpgraderGift (@{ADMIN_USERNAME})</b>\n\nВыбери действие:",
        parse_mode="HTML",
        reply_markup=admin_main_kb(),
    )
    await call.answer()


@dp.callback_query(F.data == "adm:bal_user")
async def cb_bal_user(call: CallbackQuery, state: FSMContext):
    if not is_admin_check(call.from_user.id, call.from_user.username or ""):
        return
    await state.set_state(AdminStates.waiting_bal_username)
    kb = InlineKeyboardBuilder()
    kb.button(text="❌ Отмена", callback_data="adm:menu")
    await call.message.edit_text(
        "💰 <b>Управление балансом игрока</b>\n\n"
        "Напиши <code>@username</code> игрока (или его числовой ID).\n"
        "<i>Важно: игрок должен хотя бы 1 раз зайти в бота.</i>",
        parse_mode="HTML",
        reply_markup=kb.as_markup(),
    )
    await call.answer()


def build_bal_action_kb(target_uid: int):
    kb = InlineKeyboardBuilder()
    for s in [15, 50, 100, 250, 500]:
        kb.button(text=f"➕ {s} ⭐️", callback_data=f"adm:balop:{target_uid}:add:{s}")
    for s in [15, 50, 100, 250, 500]:
        kb.button(text=f"➖ {s} ⭐️", callback_data=f"adm:balop:{target_uid}:sub:{s}")
    kb.button(text="✏️ Своя сумма (+ / -)", callback_data=f"adm:balcustom:{target_uid}")
    kb.button(text="⬅️ Назад в админку", callback_data="adm:menu")
    kb.adjust(3, 2, 3, 2, 1, 1)
    return kb.as_markup()


@dp.message(F.text, AdminStates.waiting_bal_username)
async def step_bal_username(message: Message, state: FSMContext):
    if not is_admin_check(message.from_user.id, message.from_user.username or ""):
        return
    raw = (message.text or "").strip().lstrip("@")
    if not raw:
        await message.answer("Напиши @username или ID игрока:")
        return

    async with aiosqlite.connect(DB_PATH) as db:
        if raw.isdigit():
            cur = await db.execute("SELECT user_id, username, stars FROM users WHERE user_id = ?", (int(raw),))
        else:
            cur = await db.execute("SELECT user_id, username, stars FROM users WHERE LOWER(username) = ?", (raw.lower(),))
        row = await cur.fetchone()

    if not row:
        await message.answer(
            f"❌ Игрок <code>@{raw}</code> не найден в базе бота.\n"
            "Пусть он сначала зайдёт в бота, и попробуй снова:",
            parse_mode="HTML",
        )
        return

    target_uid, target_uname, cur_stars = int(row[0]), row[1] or str(row[0]), round(float(row[2] or 0), 2)
    await state.clear()

    await message.answer(
        f"💰 Игрок: <b>@{target_uname}</b> (ID: <code>{target_uid}</code>)\n"
        f"Текущий баланс: <b>{fmt_num(cur_stars)} ⭐️</b>\n\n"
        "Выбери действие (добавить или убрать звёзды):",
        parse_mode="HTML",
        reply_markup=build_bal_action_kb(target_uid),
    )


async def apply_balance_delta(target_uid: int, op: str, amount: float) -> tuple[bool, str, float]:
    if not 0 < amount <= 10**10:
        return False, "Сумма должна быть больше нуля", 0.0
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute("SELECT stars, username FROM users WHERE user_id = ?", (target_uid,))
        row = await cur.fetchone()
        if not row:
            return False, "Игрок не найден", 0.0
        old_stars = float(row[0] or 0)
        uname = row[1] or str(target_uid)
        if op == "add":
            new_stars = round(old_stars + amount, 2)
        else:
            new_stars = round(max(0.0, old_stars - amount), 2)
        await db.execute("UPDATE users SET stars = ? WHERE user_id = ?", (new_stars, target_uid))
        await db.commit()
    return True, uname, new_stars


@dp.callback_query(F.data.startswith("adm:balop:"))
async def cb_bal_op(call: CallbackQuery):
    if not is_admin_check(call.from_user.id, call.from_user.username or ""):
        return
    parts = call.data.split(":")
    target_uid = int(parts[2])
    op = parts[3]
    amount = float(parts[4])

    ok, uname, new_stars = await apply_balance_delta(target_uid, op, amount)
    if not ok:
        await call.answer(uname, show_alert=True)
        return

    sign = "+" if op == "add" else "-"
    await call.message.edit_text(
        f"✅ <b>Баланс обновлён!</b>\n\n"
        f"👤 Игрок: <b>@{uname}</b> (ID: <code>{target_uid}</code>)\n"
        f"📊 Изменение: <b>{sign}{fmt_num(amount)} ⭐️</b>\n"
        f"💰 Новый баланс: <b>{fmt_num(new_stars)} ⭐️</b>",
        parse_mode="HTML",
        reply_markup=build_bal_action_kb(target_uid),
    )
    await call.answer("Готово!")


@dp.callback_query(F.data.startswith("adm:balcustom:"))
async def cb_bal_custom(call: CallbackQuery, state: FSMContext):
    if not is_admin_check(call.from_user.id, call.from_user.username or ""):
        return
    target_uid = int(call.data.split(":")[-1])
    await state.update_data(bal_target_uid=target_uid)
    await state.set_state(AdminStates.waiting_bal_amount)

    kb = InlineKeyboardBuilder()
    kb.button(text="❌ Отмена", callback_data="adm:menu")
    await call.message.edit_text(
        f"✏️ <b>Своя сумма для игрока ID <code>{target_uid}</code></b>\n\n"
        "Напиши число:\n"
        "• Чтобы <b>добавить</b>: напиши просто число (например: <code>120</code>)\n"
        "• Чтобы <b>убрать</b>: напиши с минусом (например: <code>-120</code>)",
        parse_mode="HTML",
        reply_markup=kb.as_markup(),
    )
    await call.answer()


@dp.message(F.text, AdminStates.waiting_bal_amount)
async def step_bal_amount(message: Message, state: FSMContext):
    if not is_admin_check(message.from_user.id, message.from_user.username or ""):
        return
    raw = (message.text or "").replace(",", ".").strip()
    try:
        delta = float(raw)
        if delta == 0:
            raise ValueError
    except ValueError:
        await message.answer("Введи ненулевое число (например: <code>75</code> или <code>-75</code>):", parse_mode="HTML")
        return

    data = await state.get_data()
    target_uid = int(data["bal_target_uid"])
    await state.clear()

    op = "add" if delta > 0 else "sub"
    amount = abs(delta)
    ok, uname, new_stars = await apply_balance_delta(target_uid, op, amount)
    if not ok:
        await message.answer(f"❌ {uname}", reply_markup=admin_main_kb())
        return

    sign = "+" if op == "add" else "-"
    await message.answer(
        f"✅ <b>Баланс обновлён!</b>\n\n"
        f"👤 Игрок: <b>@{uname}</b> (ID: <code>{target_uid}</code>)\n"
        f"📊 Изменение: <b>{sign}{fmt_num(amount)} ⭐️</b>\n"
        f"💰 Новый баланс: <b>{fmt_num(new_stars)} ⭐️</b>",
        parse_mode="HTML",
        reply_markup=build_bal_action_kb(target_uid),
    )


@dp.callback_query(F.data == "adm:new_promo")
async def cb_new_promo(call: CallbackQuery, state: FSMContext):
    if not is_admin_check(call.from_user.id, call.from_user.username or ""):
        return
    await state.set_state(AdminStates.waiting_promo_code)
    kb = InlineKeyboardBuilder()
    kb.button(text="❌ Отмена", callback_data="adm:menu")
    await call.message.edit_text(
        "🎟 <b>Создание промокода (Шаг 1/3)</b>\n\nНапиши название промокода (например: <code>WOLF100</code>):",
        parse_mode="HTML",
        reply_markup=kb.as_markup(),
    )
    await call.answer()


@dp.message(F.text, AdminStates.waiting_promo_code)
async def step_promo_code(message: Message, state: FSMContext):
    if not is_admin_check(message.from_user.id, message.from_user.username or ""):
        return
    code = (message.text or "").strip().upper().replace(" ", "")
    if not re.fullmatch(r"[A-ZА-ЯЁІЇЄ0-9_-]{1,64}", code):
        await message.answer("Напиши нормальное слово для промокода:")
        return
    await state.update_data(code=code)
    await state.set_state(AdminStates.waiting_promo_reward)

    kb = InlineKeyboardBuilder()
    for s in [15, 25, 50, 100, 250, 500]:
        kb.button(text=f"{s} ⭐️", callback_data=f"adm:preward:{s}")
    kb.button(text="❌ Отмена", callback_data="adm:menu")
    kb.adjust(3, 3, 1)

    await message.answer(
        f"🎟 Промокод: <code>{code}</code>\n\n<b>Шаг 2/3:</b> Выбери сколько звёзд он даёт (или напиши своё число в чат):",
        parse_mode="HTML",
        reply_markup=kb.as_markup(),
    )


def promo_uses_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="1 (кто 1 успеет)", callback_data="adm:puses:1")
    kb.button(text="3 чел.", callback_data="adm:puses:3")
    kb.button(text="5 чел.", callback_data="adm:puses:5")
    kb.button(text="6 чел.", callback_data="adm:puses:6")
    kb.button(text="8 чел.", callback_data="adm:puses:8")
    kb.button(text="15 чел.", callback_data="adm:puses:15")
    kb.button(text="50 чел.", callback_data="adm:puses:50")
    kb.button(text="♾ Неограниченно", callback_data="adm:puses:-1")
    kb.button(text="❌ Отмена", callback_data="adm:menu")
    kb.adjust(2, 3, 2, 1, 1)
    return kb.as_markup()


@dp.callback_query(AdminStates.waiting_promo_reward, F.data.startswith("adm:preward:"))
async def cb_promo_reward(call: CallbackQuery, state: FSMContext):
    if not is_admin_check(call.from_user.id):
        return
    reward = float(call.data.split(":")[-1])
    data = await state.get_data()
    await state.update_data(reward=reward)
    await state.set_state(AdminStates.waiting_promo_uses)
    await call.message.edit_text(
        f"🎟 Промокод: <code>{data['code']}</code> на <b>{fmt_num(reward)} ⭐️</b>\n\n"
        "<b>Шаг 3/3:</b> Сколько человек сможет использовать промокод? (Выбери кнопкой или напиши своё число):",
        parse_mode="HTML",
        reply_markup=promo_uses_kb(),
    )
    await call.answer()


@dp.message(F.text, AdminStates.waiting_promo_reward)
async def msg_promo_reward(message: Message, state: FSMContext):
    if not is_admin_check(message.from_user.id):
        return
    try:
        reward = float((message.text or "").replace(",", ".").strip())
        if not 0 < reward <= 10**10:
            raise ValueError
    except ValueError:
        await message.answer("Введи число больше нуля (например: 30):")
        return
    data = await state.get_data()
    await state.update_data(reward=reward)
    await state.set_state(AdminStates.waiting_promo_uses)
    await message.answer(
        f"🎟 Промокод: <code>{data['code']}</code> на <b>{fmt_num(reward)} ⭐️</b>\n\n"
        "<b>Шаг 3/3:</b> Сколько человек сможет использовать промокод? (Выбери кнопкой или напиши своё число):",
        parse_mode="HTML",
        reply_markup=promo_uses_kb(),
    )


async def save_new_promo(code: str, reward: float, max_uses: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO promocodes (code, reward, max_uses, used_count) VALUES (?, ?, ?, 0)",
            (code, reward, max_uses),
        )
        await db.commit()


@dp.callback_query(AdminStates.waiting_promo_uses, F.data.startswith("adm:puses:"))
async def cb_promo_uses(call: CallbackQuery, state: FSMContext):
    if not is_admin_check(call.from_user.id):
        return
    max_uses = int(call.data.split(":")[-1])
    data = await state.get_data()
    code = data["code"]
    reward = data["reward"]
    await save_new_promo(code, reward, max_uses)
    await state.clear()

    uses_text = "♾ Неограниченно" if max_uses == -1 else f"{max_uses} чел."
    await call.message.edit_text(
        f"✅ <b>Промокод создан!</b>\n\n"
        f"🔑 Код: <code>{code}</code>\n"
        f"⭐️ Награда: <b>{fmt_num(reward)} ⭐️</b>\n"
        f"👥 Лимит: <b>{uses_text}</b>",
        parse_mode="HTML",
        reply_markup=admin_main_kb(),
    )
    await call.answer()


@dp.message(F.text, AdminStates.waiting_promo_uses)
async def msg_promo_uses(message: Message, state: FSMContext):
    if not is_admin_check(message.from_user.id):
        return
    try:
        max_uses = int((message.text or "").strip())
        if max_uses == 0 or max_uses < -1:
            raise ValueError
    except ValueError:
        await message.answer("Напиши целое число (например: 10) или нажми кнопку выше:")
        return
    data = await state.get_data()
    code = data["code"]
    reward = data["reward"]
    await save_new_promo(code, reward, max_uses)
    await state.clear()

    uses_text = "♾ Неограниченно" if max_uses == -1 else f"{max_uses} чел."
    await message.answer(
        f"✅ <b>Промокод создан!</b>\n\n"
        f"🔑 Код: <code>{code}</code>\n"
        f"⭐️ Награда: <b>{fmt_num(reward)} ⭐️</b>\n"
        f"👥 Лимит: <b>{uses_text}</b>",
        parse_mode="HTML",
        reply_markup=admin_main_kb(),
    )


@dp.callback_query(F.data == "adm:list_promos")
async def cb_list_promos(call: CallbackQuery):
    if not is_admin_check(call.from_user.id, call.from_user.username or ""):
        return
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT code, reward, max_uses, used_count FROM promocodes ORDER BY rowid DESC LIMIT 25")
        rows = await cur.fetchall()

    lines = ["📋 <b>Последние промокоды:</b>\n"]
    for code, reward, max_uses, used in rows:
        lim = "♾" if max_uses == -1 else str(max_uses)
        lines.append(f"• <code>{code}</code> — <b>{fmt_num(reward)} ⭐️</b> ({used}/{lim})")

    kb = InlineKeyboardBuilder()
    kb.button(text="⬅️ Назад в админку", callback_data="adm:menu")
    await call.message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=kb.as_markup())
    await call.answer()



@dp.message(Command("pending"))
async def pending(message: Message):
    if not is_admin_check(message.from_user.id) or message.chat.type != "private":
        return
    rows = await tx(lambda db: db.execute(
        "SELECT uid,key,item FROM withdrawals WHERE status='pending' ORDER BY created LIMIT 20").fetchall())
    await message.answer(chr(10).join(f"{r[0]} {r[1]} {json.loads(r[2])['id']}" for r in rows)
                         or "Нет незавершённых выводов")


@dp.message(Command("resolve"))
async def resolve(message: Message, command: CommandObject):
    if not is_admin_check(message.from_user.id) or message.chat.type != "private":
        return
    try:
        uid, key, status = (command.args or "").split()
        if status not in ("sent","returned"):
            raise ValueError
        await tx(game.settle,int(uid),key,status=="sent")
    except (ValueError, OverflowError):
        await message.answer("Проверьте статус в Telegram. /resolve ID ключ sent|returned")
        return
    await message.answer("Статус вывода сохранён")


@dp.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery):
    ok = game.valid_invoice(query.from_user.id, query.invoice_payload, query.currency, query.total_amount)
    await query.answer(ok=ok,error_message=None if ok else "Создайте новый счёт")


@dp.message(F.successful_payment)
async def success_pay(message: Message):
    payment = message.successful_payment
    uid = message.from_user.id
    try:
        added = await tx(game.credit,uid,payment.telegram_payment_charge_id,payment.invoice_payload,
                         payment.currency,payment.total_amount)
    except Exception:
        logging.exception("Payment requires reconciliation uid=%s charge=%s",uid,payment.telegram_payment_charge_id)
        if ADMIN_CHAT_ID:
            await bot.send_message(ADMIN_CHAT_ID, f"Проверить платёж {uid} {payment.telegram_payment_charge_id}")
        return
    if added:
        await message.answer(f"Баланс пополнен на {payment.total_amount} ⭐")


APP_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>UpgraderGift</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
  * {
    box-sizing: border-box;
    margin: 0;
    padding: 0;
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    user-select: none;
    -webkit-tap-highlight-color: transparent;
  }
  body {
    min-height: 100vh;
    background: linear-gradient(180deg, #07090d 0%, #0b0e14 50%, #05070a 100%);
    color: #e2e8f0;
    padding: 10px 10px 36px;
    overflow-x: hidden;
  }
  .app-wrap {
    position: relative;
    z-index: 2;
    max-width: 460px;
    margin: 0 auto;
  }
  .top-bar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    background: #0d1118;
    border: 1px solid #1e2636;
    padding: 8px 10px;
    border-radius: 6px;
    margin-bottom: 10px;
    gap: 6px;
  }
  .logo {
    font-size: 13px;
    font-weight: 900;
    letter-spacing: 1px;
    cursor: pointer;
    white-space: nowrap;
    color: #f8fafc;
  }
  .logo span { color: #ef4444; }
  .top-right {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .profile-btn {
    background: #131924;
    border: 1px solid #263146;
    color: #cbd5e1;
    border-radius: 6px;
    padding: 5px 9px;
    font-size: 11px;
    font-weight: 800;
    text-transform: uppercase;
    cursor: pointer;
  }
  .profile-btn.active {
    background: #1c1216;
    border-color: #ef4444;
    color: #fca5a5;
  }
  .bal-pill {
    background: #080b10;
    border: 1px solid #2d3748;
    border-radius: 6px;
    padding: 4px 8px;
    font-size: 12px;
    font-weight: 900;
    color: #f59e0b;
    display: flex;
    align-items: center;
    gap: 5px;
  }
  .plus-btn {
    width: 20px;
    height: 20px;
    border-radius: 4px;
    border: 1px solid #3b82f6;
    background: #1d4ed8;
    color: #fff;
    font-size: 13px;
    font-weight: 900;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .duel-row {
    display: grid;
    grid-template-columns: 1fr auto 1fr;
    align-items: center;
    gap: 8px;
    margin-bottom: 10px;
  }
  .slot-card {
    background: #0d1118;
    border: 1px solid #1e2636;
    border-radius: 6px;
    padding: 10px 6px;
    text-align: center;
    min-height: 104px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
  }
  .slot-card.active-left { border-color: #334155; }
  .slot-card.active-right { border-color: #4d7c0f; }
  .cutout-img {
    object-fit: contain;
    background: transparent !important;
    border-radius: 0 !important;
    mix-blend-mode: normal;
    filter: drop-shadow(0 4px 8px rgba(0, 0, 0, 0.75));
  }
  .slot-card img.cutout-img { width: 48px; height: 48px; margin-bottom: 4px; }
  .slot-emoji { font-size: 36px; line-height: 1.1; margin-bottom: 4px; }
  .slot-card .s-title { font-size: 9px; font-weight: 900; text-transform: uppercase; letter-spacing: 0.4px; max-width: 115px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #f1f5f9; }
  .slot-card .s-price { font-size: 11px; font-weight: 900; color: #f59e0b; margin-top: 2px; }
  .duel-arrow { font-size: 16px; font-weight: 900; color: #475569; }

  .wheel-stage {
    position: relative;
    width: 244px;
    height: 244px;
    margin: 4px auto 10px;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .outer-ticks {
    position: absolute;
    inset: 0;
    border-radius: 50%;
    background: repeating-conic-gradient(
      from 0deg,
      rgba(148, 163, 184, 0.25) 0deg 1.4deg,
      transparent 1.4deg 10deg
    );
    -webkit-mask: radial-gradient(farthest-side, transparent calc(100% - 6px), #000 calc(100% - 5px));
    mask: radial-gradient(farthest-side, transparent calc(100% - 6px), #000 calc(100% - 5px));
    pointer-events: none;
  }
  .scale-label {
    position: absolute;
    font-size: 9px;
    font-weight: 800;
    color: #64748b;
    pointer-events: none;
    z-index: 4;
  }
  .scale-bot { bottom: 24px; left: 50%; transform: translateX(-50%); }
  .scale-left { left: 9px; top: 50%; transform: translateY(-50%); }
  .scale-right { right: 9px; top: 50%; transform: translateY(-50%); }

  .wheel-ring {
    position: absolute;
    inset: 16px;
    border-radius: 50%;
    background: #141923;
    -webkit-mask: radial-gradient(farthest-side, transparent calc(100% - 19px), #000 calc(100% - 18px));
    mask: radial-gradient(farthest-side, transparent calc(100% - 19px), #000 calc(100% - 18px));
    transition: background 0.2s ease;
  }
  .wheel-backdrop-disc {
    position: absolute;
    inset: 16px;
    border-radius: 50%;
    background: #0b0e14;
    border: 1px solid #1e2636;
  }
  .wheel-inner {
    position: relative;
    width: 156px;
    height: 156px;
    border-radius: 50%;
    background: #080b10;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    border: 1px solid #1e293b;
    z-index: 5;
    text-align: center;
    padding: 0 8px;
  }
  .arrow-rotor {
    position: absolute;
    inset: 14px;
    border-radius: 50%;
    z-index: 8;
    transform: rotate(0deg);
    pointer-events: none;
  }
  .bottom-pointer {
    position: absolute;
    bottom: -3px;
    left: 50%;
    transform: translateX(-50%);
    width: 0;
    height: 0;
    border-left: 8px solid transparent;
    border-right: 8px solid transparent;
    border-bottom: 18px solid #ef4444;
    filter: drop-shadow(0 0 8px rgba(239, 68, 68, 0.85));
  }

  .presets-card {
    background: #0d1118;
    border: 1px solid #1e2636;
    border-radius: 6px;
    padding: 8px;
    margin-bottom: 8px;
  }
  .presets-row {
    display: grid;
    grid-template-columns: repeat(7, 1fr);
    gap: 4px;
  }
  .preset-btn {
    border: 1px solid #232c3d;
    background: #121722;
    color: #94a3b8;
    border-radius: 5px;
    padding: 8px 2px;
    font-size: 11px;
    font-weight: 900;
    cursor: pointer;
    transition: 0.12s;
    text-align: center;
  }
  .preset-btn:hover:not(:disabled) {
    border-color: #475569;
    color: #f8fafc;
  }
  .preset-btn.active {
    background: #1a2610;
    border-color: #84cc16;
    color: #bef264;
  }
  .preset-btn:disabled {
    opacity: 0.25;
    cursor: not-allowed;
  }
  .preset-hint {
    margin-top: 6px;
    font-size: 10px;
    font-weight: 700;
    color: #64748b;
    text-align: center;
    min-height: 14px;
  }

  .btn-upgrade {
    width: 100%;
    border: 1px solid #ef4444;
    border-radius: 6px;
    padding: 12px;
    background: linear-gradient(180deg, #dc2626 0%, #991b1b 100%);
    color: #fff;
    font-size: 12px;
    font-weight: 900;
    cursor: pointer;
    text-transform: uppercase;
    letter-spacing: 0.8px;
    margin-bottom: 10px;
    transition: 0.12s;
  }
  .btn-upgrade:disabled {
    background: #111620;
    border-color: #1e2636;
    color: #475569;
    cursor: not-allowed;
  }

  .tabs-bar {
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    gap: 5px;
    background: #0d1118;
    border: 1px solid #1e2636;
    padding: 4px;
    border-radius: 6px;
    margin-bottom: 8px;
  }
  .tab-btn {
    border: 1px solid transparent;
    background: transparent;
    color: #64748b;
    font-size: 11px;
    font-weight: 900;
    text-transform: uppercase;
    padding: 8px 4px;
    border-radius: 4px;
    cursor: pointer;
  }
  .tab-btn.active {
    background: #171f2e;
    border-color: #334155;
    color: #f8fafc;
  }

  .filter-pills {
    display: flex;
    gap: 5px;
    margin-bottom: 8px;
  }
  .f-pill {
    flex: 1;
    border: 1px solid #1e2636;
    background: #0d1118;
    color: #64748b;
    font-size: 10px;
    font-weight: 900;
    padding: 6px;
    border-radius: 5px;
    cursor: pointer;
  }
  .f-pill.active {
    border-color: #f59e0b;
    color: #fbbf24;
    background: #1a150b;
  }

  .panel {
    background: #0d1118;
    border: 1px solid #1e2636;
    border-radius: 6px;
    padding: 10px;
    margin-bottom: 10px;
  }
  .gifts-grid {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 7px;
  }
  .gift-card {
    background: #111622;
    border: 1px solid #1e2636;
    border-radius: 6px;
    padding: 8px 5px;
    text-align: center;
    cursor: pointer;
    transition: 0.12s;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: space-between;
    position: relative;
  }
  .gift-card.nft-border {
    border-color: #581c87;
    background: #130f1d;
  }
  .gift-card.selected {
    border-color: #38bdf8;
    background: #0f1d2b;
  }
  .gift-card.selected-target {
    border-color: #84cc16;
    background: #15200d;
  }
  .gift-card.invalid-target {
    opacity: 0.35;
  }
  .nft-tag {
    position: absolute;
    top: 4px;
    right: 4px;
    background: #6b21a8;
    color: #f3e8ff;
    font-size: 7px;
    font-weight: 900;
    padding: 2px 4px;
    border-radius: 3px;
  }
  .gift-card img.cutout-img {
    width: 48px;
    height: 48px;
    margin-bottom: 4px;
  }
  .card-emoji {
    font-size: 34px;
    line-height: 1.15;
    margin-bottom: 4px;
  }
  .gift-card .g-name {
    font-size: 9px;
    font-weight: 900;
    text-transform: uppercase;
    line-height: 1.15;
    margin-bottom: 4px;
    color: #e2e8f0;
  }
  .gift-card .g-price {
    font-size: 10px;
    font-weight: 900;
    color: #f59e0b;
    background: #17130a;
    border: 1px solid #33270d;
    padding: 2px 6px;
    border-radius: 4px;
  }
  .mini-actions {
    width: 100%;
    display: flex;
    flex-direction: column;
    gap: 4px;
    margin-top: 6px;
  }
  .act-btn {
    width: 100%;
    border: none;
    border-radius: 4px;
    padding: 5px 2px;
    font-size: 9px;
    font-weight: 900;
    cursor: pointer;
    color: #fff;
  }
  .act-upgrade { background: #15803d; }
  .act-sell { background: #272010; border: 1px solid #78350f; color: #fbbf24; }
  .act-withdraw { background: #0f2438; border: 1px solid #1d4ed8; color: #7dd3fc; }
  .buy-mini-btn {
    margin-top: 5px;
    width: 100%;
    border: 1px solid #2563eb;
    border-radius: 4px;
    padding: 5px 0;
    background: #1e3a8a;
    color: #fff;
    font-size: 9px;
    font-weight: 900;
    cursor: pointer;
  }

  .dop-bar-card {
    background: #0d1118;
    border: 1px solid #263146;
    border-radius: 6px;
    padding: 10px;
    margin-top: 4px;
  }
  .dop-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 6px;
  }
  .dop-title {
    font-size: 11px;
    font-weight: 900;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    color: #e2e8f0;
  }
  .dop-pct {
    font-size: 11px;
    font-weight: 900;
    color: #ef4444;
  }
  .dop-track {
    width: 100%;
    height: 10px;
    background: #07090d;
    border: 1px solid #1e2636;
    border-radius: 3px;
    overflow: hidden;
  }
  .dop-fill {
    height: 100%;
    width: 0%;
    background: linear-gradient(90deg, #991b1b 0%, #ef4444 100%);
    transition: width 0.3s ease;
  }
  .dop-footer {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    margin-top: 7px;
    font-size: 10px;
    color: #64748b;
    font-weight: 700;
  }
  .dop-claim-btn {
    border: 1px solid #dc2626;
    border-radius: 4px;
    padding: 5px 9px;
    background: #991b1b;
    color: #fff;
    font-size: 10px;
    font-weight: 900;
    cursor: pointer;
    flex-shrink: 0;
  }
  .dop-claim-btn:disabled {
    background: #111620;
    border-color: #1e2636;
    color: #475569;
    cursor: not-allowed;
  }

  .prof-header-card {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-bottom: 10px;
  }
  .prof-avatar {
    width: 52px;
    height: 52px;
    border-radius: 6px;
    background: #141b29;
    border: 1px solid #334155;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 20px;
    font-weight: 900;
    overflow: hidden;
    flex-shrink: 0;
  }
  .prof-avatar img { width: 100%; height: 100%; object-fit: cover; }
  .stats-two-col {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
    margin-bottom: 10px;
  }
  .stat-tile {
    background: #111622;
    border: 1px solid #1e2636;
    border-radius: 6px;
    padding: 9px;
    text-align: center;
  }
  .stat-tile .lbl { font-size: 10px; font-weight: 800; color: #64748b; text-transform: uppercase; }
  .stat-tile .val { font-size: 17px; font-weight: 900; color: #f59e0b; margin-top: 2px; }
  .stat-tile .val.cyan { color: #38bdf8; }

  .req-banner {
    background: #111622;
    border: 1px solid #1e2636;
    border-radius: 6px;
    padding: 8px 10px;
    font-size: 11px;
    color: #94a3b8;
    margin-bottom: 10px;
    line-height: 1.4;
  }
  .req-banner b { color: #f8fafc; }

  .promo-row {
    display: flex;
    gap: 6px;
    margin-top: 6px;
  }
  .clean-input {
    width: 100%;
    background: #080b10;
    border: 1px solid #232c3d;
    border-radius: 5px;
    padding: 8px 10px;
    color: #f8fafc;
    font-size: 12px;
    font-weight: 800;
    outline: none;
    user-select: text;
  }
  .promo-btn {
    background: #15803d;
    border: 1px solid #22c55e;
    border-radius: 5px;
    padding: 0 12px;
    color: #fff;
    font-size: 10px;
    font-weight: 900;
    cursor: pointer;
    flex-shrink: 0;
  }

  .ref-box {
    background: #111622;
    border: 1px solid #232c3d;
    border-radius: 6px;
    padding: 7px 9px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    margin-top: 6px;
  }
  .ref-link-text {
    font-size: 11px;
    color: #cbd5e1;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    flex: 1;
    min-width: 0;
  }
  .ref-btns {
    display: flex;
    gap: 4px;
    flex-shrink: 0;
  }
  .copy-btn {
    background: #1d4ed8;
    border: 1px solid #3b82f6;
    border-radius: 4px;
    padding: 5px 8px;
    color: #fff;
    font-size: 9px;
    font-weight: 900;
    cursor: pointer;
    flex-shrink: 0;
  }
  .invite-btn {
    background: #15803d;
    border: 1px solid #22c55e;
    border-radius: 4px;
    padding: 5px 8px;
    color: #fff;
    font-size: 9px;
    font-weight: 900;
    cursor: pointer;
    flex-shrink: 0;
  }
  .friend-gift-btn {
    width: 100%;
    margin-top: 6px;
    background: #1e293b;
    border: 1px solid #38bdf8;
    border-radius: 5px;
    padding: 8px 10px;
    color: #e0f2fe;
    font-size: 10px;
    font-weight: 900;
    text-transform: uppercase;
    cursor: pointer;
  }

  .daily-drum-wrap {
    position: relative;
    width: 100%;
    height: 88px;
    background: #080b10;
    border: 1px solid #263146;
    border-radius: 6px;
    overflow: hidden;
    margin: 8px 0;
  }
  .drum-pin-top {
    position: absolute;
    top: 0;
    left: 50%;
    transform: translateX(-50%);
    border-left: 7px solid transparent;
    border-right: 7px solid transparent;
    border-top: 9px solid #ef4444;
    z-index: 10;
  }
  .drum-pin-bot {
    position: absolute;
    bottom: 0;
    left: 50%;
    transform: translateX(-50%);
    border-left: 7px solid transparent;
    border-right: 7px solid transparent;
    border-bottom: 9px solid #ef4444;
    z-index: 10;
  }
  .daily-tape {
    display: flex;
    align-items: center;
    height: 100%;
    will-change: transform;
  }
  .drum-slot {
    width: 84px;
    height: 72px;
    margin: 0 4px;
    border-radius: 5px;
    flex-shrink: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    border: 1px solid #1e2636;
    background: #111622;
  }
  .drum-slot.star-win {
    background: #17130a;
    border-color: #78350f;
  }
  .drum-slot img.cutout-img { width: 42px; height: 42px; }
  .drum-slot .star-num { font-size: 16px; font-weight: 900; color: #f59e0b; }
  .drum-slot .drum-emoji { font-size: 24px; line-height: 1.1; }
  .drum-slot .sub-txt { font-size: 8px; font-weight: 900; color: #94a3b8; margin-top: 2px; }

  .topup-grid {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 5px;
    margin-top: 6px;
  }
  .topup-item {
    background: #111622;
    border: 1px solid #232c3d;
    border-radius: 5px;
    padding: 8px 4px;
    text-align: center;
    font-size: 11px;
    font-weight: 900;
    color: #f59e0b;
    cursor: pointer;
  }

  .modal-backdrop {
    position: fixed;
    inset: 0;
    background: rgba(3, 5, 9, 0.88);
    z-index: 150;
    display: none;
    align-items: center;
    justify-content: center;
    padding: 16px;
  }
  .modal-backdrop.open {
    display: flex;
  }
  .modal-card {
    width: 100%;
    max-width: 360px;
    background: #0d1118;
    border: 1px solid #263146;
    border-radius: 6px;
    padding: 14px;
  }
  .modal-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 10px;
  }
  .modal-close {
    background: #141b29;
    border: 1px solid #263146;
    color: #cbd5e1;
    width: 24px;
    height: 24px;
    border-radius: 4px;
    font-size: 13px;
    font-weight: 900;
    cursor: pointer;
  }
  .custom-pay-row {
    display: flex;
    gap: 6px;
    margin-top: 8px;
  }

  .toast {
    position: fixed;
    top: 12px;
    left: 50%;
    transform: translateX(-50%);
    background: #0d1118;
    border: 1px solid #ef4444;
    color: #f8fafc;
    padding: 9px 14px;
    border-radius: 6px;
    font-size: 11px;
    font-weight: 800;
    z-index: 200;
    display: none;
    max-width: 92vw;
    text-align: center;
  }
</style>
</head>
<body>

<div class="toast" id="toast"></div>

<div class="modal-backdrop" id="topupModal" onclick="if(event.target===this)closeTopupModal()">
  <div class="modal-card">
    <div class="modal-head">
      <span style="font-size:13px;font-weight:900;text-transform:uppercase;">⭐️ Пополнение баланса</span>
      <button class="modal-close" onclick="closeTopupModal()">✕</button>
    </div>
    <div style="font-size:11px;color:#64748b;">
      Выбери сумму или введи своё число:
    </div>
    <div class="topup-grid">
      <div class="topup-item" onclick="buyStars(25)">+25 ⭐️</div>
      <div class="topup-item" onclick="buyStars(50)">+50 ⭐️</div>
      <div class="topup-item" onclick="buyStars(150)">+150 ⭐️</div>
      <div class="topup-item" onclick="buyStars(500)">+500 ⭐️</div>
    </div>
    <div class="custom-pay-row">
      <input type="number" min="1" max="100000" class="clean-input" id="customTopupInput" placeholder="Своё число (например: 30)">
      <button class="promo-btn" onclick="buyCustomStars()">ОПЛАТИТЬ</button>
    </div>
  </div>
</div>

<div class="app-wrap">
  <div class="top-bar">
    <div class="logo" onclick="showMainView()">⚡ UPGRADER<span>GIFT</span></div>
    <div class="top-right">
      <button class="profile-btn" id="topProfBtn" onclick="toggleProfileView()">Профиль</button>
      <div class="bal-pill">
        <span id="starsVal">0</span> ⭐️
        <button class="plus-btn" onclick="openTopupModal()" title="Пополнить баланс">+</button>
      </div>
    </div>
  </div>

  <div id="mainScreen">
    <div class="duel-row">
      <div class="slot-card active-left" id="leftSlot"></div>
      <div class="duel-arrow">➔</div>
      <div class="slot-card active-right" id="rightSlot"></div>
    </div>

    <div class="wheel-stage">
      <div class="outer-ticks"></div>
      <div class="scale-label scale-bot">0%</div>
      <div class="scale-label scale-left">50%</div>
      <div class="scale-label scale-right">50%</div>
      <div class="wheel-backdrop-disc"></div>
      <div class="wheel-ring" id="wheelRing"></div>
      <div class="arrow-rotor" id="arrowRotor">
        <div class="bottom-pointer"></div>
      </div>
      <div class="wheel-inner">
        <div style="font-size:25px;font-weight:900;color:#a3e635;" id="chanceText">0.00%</div>
        <div style="font-size:9px;color:#64748b;font-weight:800;text-transform:uppercase;margin-top:2px;" id="multText">ВЫБЕРИ ПРЕДМЕТ</div>
      </div>
    </div>

    <div class="presets-card">
      <div class="presets-row">
        <button class="preset-btn" id="preset-x2" onclick="selectPreset('mult', 2)">x2</button>
        <button class="preset-btn" id="preset-x4" onclick="selectPreset('mult', 4)">x4</button>
        <button class="preset-btn" id="preset-x5" onclick="selectPreset('mult', 5)">x5</button>
        <button class="preset-btn" id="preset-x8" onclick="selectPreset('mult', 8)">x8</button>
        <button class="preset-btn" id="preset-30" onclick="selectPreset('chance', 30)">30%</button>
        <button class="preset-btn" id="preset-50" onclick="selectPreset('chance', 50)">50%</button>
        <button class="preset-btn" id="preset-75" onclick="selectPreset('chance', 75)">75%</button>
      </div>
      <div class="preset-hint" id="presetHint">Выбор множителя или шанса подбирает цель</div>
    </div>

    <button class="btn-upgrade" id="upgBtn" onclick="runUpgrade()" disabled>⚡ ВЫБЕРИ ПРЕДМЕТ И ЦЕЛЬ</button>

    <div class="tabs-bar">
      <button class="tab-btn active" id="tab-inv" onclick="switchTab('inv')">Инвентарь (<span id="invBadge">0</span>)</button>
      <button class="tab-btn" id="tab-target" onclick="switchTab('target')">Цель</button>
      <button class="tab-btn" id="tab-shop" onclick="switchTab('shop')">Магазин</button>
    </div>

    <div class="filter-pills" id="subFilterBar" style="display:none;">
      <button class="f-pill active" id="flt-all" onclick="setSubFilter('all')">ВСЕ</button>
      <button class="f-pill" id="flt-std" onclick="setSubFilter('std')">ОБЫЧНЫЕ (15–100 ⭐️)</button>
      <button class="f-pill" id="flt-nft" onclick="setSubFilter('nft')">NFT ПОДАРКИ</button>
    </div>

    <div class="panel">
      <div class="gifts-grid" id="mainGrid"></div>
    </div>

    <div class="dop-bar-card">
      <div class="dop-header">
        <span class="dop-title">ПОЛОСКА ДОПА // +10 ⭐️</span>
        <span class="dop-pct" id="dopPctText">0%</span>
      </div>
      <div class="dop-track">
        <div class="dop-fill" id="dopFillBar"></div>
      </div>
      <div class="dop-footer">
        <span id="dopInfoText">Прогресс за активность и пополнения</span>
        <button class="dop-claim-btn" id="dopClaimBtn" onclick="claimDopBonus()" disabled>ЗАБРАТЬ +10 ⭐️</button>
      </div>
    </div>
  </div>

  <div id="profileScreen" style="display:none;">
    <button onclick="showMainView()" style="background:#0d1118;border:1px solid #232c3d;color:#cbd5e1;padding:7px 12px;border-radius:6px;font-size:10px;font-weight:900;text-transform:uppercase;cursor:pointer;margin-bottom:8px;">← НАЗАД</button>

    <div class="panel">
      <div class="prof-header-card">
        <div class="prof-avatar" id="profAvatarBox">🐺</div>
        <div>
          <div style="font-size:16px;font-weight:900;color:#f8fafc;" id="profFullName">Игрок</div>
          <div style="font-size:11px;color:#38bdf8;font-weight:800;" id="profUsername">@player</div>
          <div style="font-size:10px;color:#64748b;margin-top:2px;">ID: <span id="profIdText">0</span></div>
        </div>
      </div>

      <div class="stats-two-col">
        <div class="stat-tile">
          <div class="lbl">Баланс</div>
          <div class="val"><span id="profStarsBig">0</span> ⭐️</div>
        </div>
        <div class="stat-tile">
          <div class="lbl">Рефералов</div>
          <div class="val cyan"><span id="profRefsBig">0</span></div>
        </div>
      </div>

      <div class="req-banner" id="withdrawReqBanner">
        📤 <b>Вывод:</b> от <b>4 уникальных рефералов</b> и пополнений от <b>25 ⭐️</b>.
      </div>

      <div style="font-size:10px;font-weight:900;text-transform:uppercase;color:#94a3b8;margin-top:4px;">Промокод</div>
      <div class="promo-row">
        <input type="text" class="clean-input" id="promoCodeInput" placeholder="ВВЕДИ КОД">
        <button class="promo-btn" onclick="activatePromo()">АКТИВИРОВАТЬ</button>
      </div>

      <div style="font-size:10px;font-weight:900;text-transform:uppercase;color:#94a3b8;margin-top:10px;">Реферальная ссылка</div>
      <div class="ref-box">
        <div class="ref-link-text" id="refLinkText">https://t.me/UpgraderGiftGame_bot?start=ref_0</div>
        <div class="ref-btns">
          <button class="copy-btn" onclick="copyRefLink()">КОПИРОВАТЬ</button>
          <button class="invite-btn" onclick="inviteFriend()">ПРИГЛАСИТЬ</button>
        </div>
      </div>
      <button class="friend-gift-btn" onclick="claimFriendGift()">🎁 ПРОВЕРИТЬ НАГРАДЫ ЗА ДРУЗЕЙ</button>

      <div style="font-size:10px;font-weight:900;text-transform:uppercase;color:#94a3b8;margin-top:10px;">Пополнено: <span id="profDepBig">0</span> / 25 ⭐️</div>
      <div class="topup-grid">
        <div class="topup-item" onclick="buyStars(50)">+50 ⭐️</div>
        <div class="topup-item" onclick="buyStars(150)">+150 ⭐️</div>
        <div class="topup-item" onclick="buyStars(500)">+500 ⭐️</div>
        <div class="topup-item" onclick="buyStars(1500)">+1500 ⭐️</div>
      </div>
    </div>

    <div class="panel">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <span style="font-size:12px;font-weight:900;text-transform:uppercase;letter-spacing:0.5px;">🎡 ЕЖЕДНЕВНАЯ РУЛЕТКА</span>
        <span style="font-size:9px;font-weight:900;color:#f59e0b;">24 ЧАСА</span>
      </div>
      <div style="font-size:11px;color:#64748b;margin-top:3px;">
        Испытай удачу раз в сутки — может выпасть ценный бонус.
      </div>

      <div class="daily-drum-wrap">
        <div class="drum-pin-top"></div>
        <div class="drum-pin-bot"></div>
        <div class="daily-tape" id="dailyTape"></div>
      </div>

      <button class="btn-upgrade" id="dailySpinBtn" style="margin-bottom:0;" onclick="spinDailyBonus()">КРУТИТЬ РУЛЕТКУ</button>
    </div>

    <div class="panel">
      <div style="font-size:12px;font-weight:900;text-transform:uppercase;margin-bottom:8px;">Инвентарь (<span id="profInvCount">0</span>)</div>
      <div class="gifts-grid" id="profileInvGrid"></div>
    </div>
  </div>
</div>

<script>
const tg = window.Telegram.WebApp;
tg.ready();
tg.expand();

const tgUser = tg.initDataUnsafe?.user || {};
const refUrl = 'https://t.me/__BOT__?start=ref_' + tgUser.id;

function operationId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), x=>x.toString(16).padStart(2,"0")).join("");
}

async function api(url, options={}, key=operationId()) {
  const headers = {...options.headers, "X-Telegram-Init-Data": tg.initData || "", "Idempotency-Key": key};
  for (let n=0; n<2; n++) {
    const controller = new AbortController();
    const timer = setTimeout(()=>controller.abort(),15000);
    try {
      const response = await fetch(url,{...options,headers,signal:controller.signal,cache:"no-store"});
      if (response.status===401) return {json:async()=>({ok:false,error:"Перезапусти приложение в Telegram"})};
      if (!response.ok) throw Error("Проверяем состояние операции");
      const result = await response.json();
      return {json:async()=>result};
    } catch (e) {
      if (n || url.startsWith("/api/invoice")) throw e;
    } finally { clearTimeout(timer); }
  }
}


document.getElementById("profFullName").innerText = [tgUser.first_name, tgUser.last_name].filter(Boolean).join(" ") || "Игрок";
document.getElementById("profUsername").innerText = tgUser.username ? `@${tgUser.username}` : "Без юзернейма";
document.getElementById("profIdText").innerText = tgUser.id;
document.getElementById("refLinkText").innerText = refUrl;

if (tgUser.photo_url) {
  const avatar = document.createElement("img");
  avatar.src = tgUser.photo_url;
  document.getElementById("profAvatarBox").replaceChildren(avatar);
} else if (tgUser.first_name) {
  document.getElementById("profAvatarBox").innerText = tgUser.first_name[0].toUpperCase();
}

const STANDARD_GIFTS = __STANDARD__;
const NFT_GIFTS = __NFT__;
const ALL_GIFTS = [...STANDARD_GIFTS, ...NFT_GIFTS];

const PRESET_DEFS = [
  { key: "x2", type: "mult", val: 2 },
  { key: "x4", type: "mult", val: 4 },
  { key: "x5", type: "mult", val: 5 },
  { key: "x8", type: "mult", val: 8 },
  { key: "30", type: "chance", val: 30 },
  { key: "50", type: "chance", val: 50 },
  { key: "75", type: "chance", val: 75 }
];

let state = {
  readVersion:0, availableNft:new Set(),
  stars: 0,
  depositedStars: 0,
  inventory: [],
  referrals: 0,
  dailyCd: 0,
  dopProgress: 0,
  selectedInvIdx: 0,
  selectedTargetId: "cake_50",
  activePresetKey: null,
  activeTab: "inv",
  subFilter: "all",
  spinning: false,
  upgradingLock: false,
  dailySpinning: false,
  inProfile: false,
  currentRotorDeg: 0
};

setInterval(() => {
  if (state.dailyCd > 0 && !state.dailySpinning) {
    state.dailyCd = Math.max(0, state.dailyCd - 1);
    if (state.inProfile) updateSlotsAndWheel();
  }
}, 1000);

function resolveGiftSrc(item) {
  if (item.img) return item.img;
  if (item.id) {
    const cleanSlug = item.id.replace(/[^a-zA-Z0-9]/g, "").toLowerCase();
    const matched = ALL_GIFTS.find(g => g.id === item.id || g.id.replace(/[^a-zA-Z0-9]/g, "") === cleanSlug);
    if (matched && matched.img) return matched.img;
  }
  return "";
}

function renderMedia(item, isSlot = false) {
  const src = resolveGiftSrc(item);
  const fbEmoji = item.emoji || "🎁";
  if (src) {
    return `<img class="cutout-img" src="${src}" alt="${item.name || 'gift'}" onerror="this.outerHTML='<div class=\\'${isSlot ? 'slot-emoji' : 'card-emoji'}\\'>${fbEmoji}</div>'">`;
  }
  return `<div class="${isSlot ? 'slot-emoji' : 'card-emoji'}">${fbEmoji}</div>`;
}

function notify(text) {
  const t = document.getElementById("toast");
  t.innerText = text;
  t.style.display = "block";
  clearTimeout(window._t);
  window._t = setTimeout(() => { t.style.display = "none"; }, 3000);
}

function openTopupModal() {
  document.getElementById("topupModal").classList.add("open");
}

function closeTopupModal() {
  document.getElementById("topupModal").classList.remove("open");
}

function buyCustomStars() {
  const inp = document.getElementById("customTopupInput");
  const amt = parseInt((inp.value || "").trim(), 10);
  if (!amt || amt < 1 || amt > 100000) {
    notify("Введи число от 1 до 100000");
    return;
  }
  buyStars(amt);
}

async function loadState() {
  try {
    const version = ++state.readVersion;
    const r = await api("/api/state");
    const d = await r.json();
    if (version !== state.readVersion) return;
    if (d.error) throw Error(d.error);
    state.availableNft = new Set(d.available_nft || []);

    state.stars = d.stars || 0;
    state.depositedStars = d.deposited_stars || 0;
    state.inventory = d.inventory || [];
    state.referrals = d.referrals || 0;
    state.dailyCd = d.daily_cd || 0;
    state.dopProgress = typeof d.dop_progress === "number" ? d.dop_progress : 0;

    if (state.selectedInvIdx >= state.inventory.length) state.selectedInvIdx = 0;
    autoFixTargetIfNeeded();
    refreshAll();
  } catch (e) {
    refreshAll();
    notify(e.message || "Не удалось обновить данные");
  }
}

function updateDopBarUI() {
  const prog = Math.max(0, Math.min(100, Number(state.dopProgress || 0)));
  const pctEl = document.getElementById("dopPctText");
  const fillEl = document.getElementById("dopFillBar");
  const claimBtn = document.getElementById("dopClaimBtn");
  const infoEl = document.getElementById("dopInfoText");

  if (pctEl) pctEl.innerText = `${prog}%`;
  if (fillEl) fillEl.style.width = `${prog}%`;
  if (claimBtn) claimBtn.disabled = prog < 100;
  if (infoEl) {
    infoEl.innerText = prog >= 100
      ? "Доступен бонус +10 ⭐️"
      : "Прогресс за активность и пополнения";
  }
}

async function claimDopBonus() {
  if (state.dopProgress < 100 || state.dailySpinning || state.upgradingLock) return;
  try {
    const res = await api("/api/dop-claim", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: tgUser.id })
    });
    const d = await res.json();
    if (d.ok) {
      state.stars = d.stars;
      state.dopProgress = d.dop_progress;
      refreshAll();
      notify("Бонус +10 ⭐️ зачислен");
    } else {
      notify(d.error || "Шкала ещё не заполнена");
    }
  } catch (e) {
    notify("Ошибка запроса");
  }
}

function calcChanceForPair(invPrice, targetPrice) {
  if (!invPrice || !targetPrice || targetPrice <= invPrice) return 0;
  let c = Math.round(invPrice * 8500 / targetPrice) / 100;
  if (c > 80) c = 80;
  if (c < 1.2) c = 1.2;
  return Math.round(c * 100) / 100;
}

function getBottomGreenRange(chancePct) {
  const arcDeg = chancePct > 0 ? chancePct * 3.6 : 0;
  const half = arcDeg / 2;
  return {
    arcDeg,
    half,
    startDeg: 180 - half,
    endDeg: 180 + half
  };
}

function findGiftForPreset(invPrice, preset) {
  const higher = ALL_GIFTS.filter(g => g.price > invPrice && inStock(g));
  if (!higher.length) return null;

  if (preset.type === "mult") {
    const desiredPrice = invPrice * preset.val;
    const candidates = higher.filter(g => g.price >= desiredPrice * 0.72 && g.price <= desiredPrice * 1.45);
    if (!candidates.length) return null;
    candidates.sort((a, b) => Math.abs(a.price - desiredPrice) - Math.abs(b.price - desiredPrice));
    return candidates[0];
  }

  if (preset.type === "chance") {
    const desiredChance = preset.val;
    const candidates = higher.filter(g => Math.abs(calcChanceForPair(invPrice, g.price) - desiredChance) <= 12);
    if (!candidates.length) return null;
    candidates.sort((a, b) => Math.abs(calcChanceForPair(invPrice, a.price) - desiredChance) - Math.abs(calcChanceForPair(invPrice, b.price) - desiredChance));
    return candidates[0];
  }

  return null;
}

function applyActivePresetToTarget() {
  const hintEl = document.getElementById("presetHint");
  const invItem = getSelectedInvItem();

  PRESET_DEFS.forEach(p => {
    const btn = document.getElementById(`preset-${p.key}`);
    if (!btn) return;
    const available = !!(invItem && findGiftForPreset(invItem.price, p));
    btn.disabled = !available;
    if (!available && state.activePresetKey === p.key) {
      state.activePresetKey = null;
    }
    btn.classList.toggle("active", available && state.activePresetKey === p.key);
  });

  if (!state.activePresetKey) {
    if (hintEl) {
      hintEl.innerText = invItem
        ? "Выбор множителя или шанса подбирает цель"
        : "Выбери подарок в инвентаре";
    }
    return;
  }

  const preset = PRESET_DEFS.find(p => p.key === state.activePresetKey);
  if (!invItem || !preset) {
    state.activePresetKey = null;
    return;
  }

  const matchedGift = findGiftForPreset(invItem.price, preset);
  if (!matchedGift) {
    state.activePresetKey = null;
    return;
  }

  state.selectedTargetId = matchedGift.id;
  if (hintEl) {
    hintEl.innerText = `${preset.key.toUpperCase()} -> ${matchedGift.name} (${matchedGift.price} ⭐️)`;
  }
}

function selectPreset(type, val) {
  if (state.spinning || state.upgradingLock || state.dailySpinning) return;
  const key = type === "mult" ? `x${val}` : `${val}`;
  const invItem = getSelectedInvItem();
  if (!invItem) return;

  const preset = PRESET_DEFS.find(p => p.key === key);
  const matched = findGiftForPreset(invItem.price, preset);
  if (!matched) return;

  if (state.activePresetKey === key) {
    state.activePresetKey = null;
    refreshAll();
    return;
  }

  state.activePresetKey = key;
  state.selectedTargetId = matched.id;
  refreshAll();
}

function autoFixTargetIfNeeded() {
  const invItem = getSelectedInvItem();
  if (!invItem) return;

  applyActivePresetToTarget();

  const targetItem = getSelectedTargetItem();
  if (!targetItem || !inStock(targetItem) || targetItem.price <= invItem.price) {
    const nextHigher = ALL_GIFTS.find(g => g.price > invItem.price && inStock(g));
    if (nextHigher) state.selectedTargetId = nextHigher.id;
  }
}

function openProfileView() {
  state.inProfile = true;
  document.getElementById("mainScreen").style.display = "none";
  document.getElementById("profileScreen").style.display = "block";
  document.getElementById("topProfBtn").classList.add("active");
  if (!state.dailySpinning) buildDailyTape();
  refreshAll();
}

function showMainView() {
  state.inProfile = false;
  document.getElementById("profileScreen").style.display = "none";
  document.getElementById("mainScreen").style.display = "block";
  document.getElementById("topProfBtn").classList.remove("active");
  refreshAll();
}

function toggleProfileView() {
  if (state.inProfile) showMainView();
  else openProfileView();
}

function copyRefLink() {
  navigator.clipboard?.writeText(refUrl);
  notify("Ссылка скопирована");
}

function inviteFriend() {
  const shareLink = `https://t.me/share/url?url=${encodeURIComponent(refUrl)}&text=${encodeURIComponent("⚡ UpgraderGift — апгрейд подарков до NFT")}`;
  if (tg.openTelegramLink) {
    tg.openTelegramLink(shareLink);
  } else {
    window.open(shareLink, "_blank");
  }
}

async function claimFriendGift() {
  if (state.upgradingLock || state.dailySpinning) return;
  try {
    const res = await api("/api/friend-gift", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: tgUser.id })
    });
    const d = await res.json();
    if (d.ok) {
      await loadState();
      notify("Друзей с первым спином: " + d.credited_friends + ". Сердце и 15 ⭐ начисляются автоматически");
    } else {
      notify(d.error || "Нет доступных наград за друзей");
    }
  } catch (e) {
    notify("Ошибка запроса");
  }
}

async function activatePromo() {
  if (state.dailySpinning || state.upgradingLock) return;
  const input = document.getElementById("promoCodeInput");
  const code = (input.value || "").trim().toUpperCase();
  if (!code) {
    notify("Введи промокод");
    return;
  }
  try {
    const res = await api("/api/promo", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: tgUser.id, code })
    });
    const d = await res.json();
    if (d.ok) {
      state.stars = d.stars;
      if (typeof d.dop_progress === "number") state.dopProgress = d.dop_progress;
      input.value = "";
      refreshAll();
      notify(`Промокод активирован: +${d.reward} ⭐️`);
    } else {
      notify(d.error || "Ошибка промокода");
    }
  } catch (e) {
    notify("Ошибка соединения");
  }
}

function switchTab(tab) {
  state.activeTab = tab;
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
  document.getElementById(`tab-${tab}`).classList.add("active");
  document.getElementById("subFilterBar").style.display = (tab === "target" || tab === "shop") ? "flex" : "none";
  renderGrid();
}

function setSubFilter(flt) {
  state.subFilter = flt;
  document.querySelectorAll(".f-pill").forEach(p => p.classList.remove("active"));
  document.getElementById(`flt-${flt}`).classList.add("active");
  renderGrid();
}

function getSelectedInvItem() {
  if (!state.inventory.length) return null;
  if (state.selectedInvIdx < 0 || state.selectedInvIdx >= state.inventory.length) {
    state.selectedInvIdx = 0;
  }
  return state.inventory[state.selectedInvIdx];
}

function getSelectedTargetItem() {
  return ALL_GIFTS.find(g => g.id === state.selectedTargetId) || NFT_GIFTS[0];
}

function updateWithdrawBanner() {
  const needRefs = Math.max(0, 4 - state.referrals);
  const needDep = Math.max(0, 25 - state.depositedStars);
  const banner = document.getElementById("withdrawReqBanner");
  if (!banner) return;
  if (needRefs === 0 && needDep === 0) {
    banner.innerHTML = `✅ <b>Вывод доступен:</b> рефералов <b>${state.referrals}</b>, пополнено <b>${state.depositedStars}/25 ⭐️</b>.`;
  } else {
    const parts = [];
    if (needRefs > 0) parts.push(`рефералов: ещё <b>${needRefs}</b>`);
    if (needDep > 0) parts.push(`пополнить: ещё <b>${needDep} ⭐️</b>`);
    banner.innerHTML = `🔒 <b>Для вывода нужно:</b> ${parts.join(", ")}.`;
  }
}

function renderBottomArc(chancePct) {
  const ring = document.getElementById("wheelRing");
  if (!ring || chancePct <= 0) {
    if (ring) ring.style.background = "#141923";
    return;
  }
  const { arcDeg } = getBottomGreenRange(chancePct);
  const half = arcDeg / 2;
  const startA = (180 - half + 360) % 360;
  const endA = (180 + half) % 360;

  if (startA > endA) {
    ring.style.background = `conic-gradient(from 0deg, #84cc16 0deg ${endA}deg, #141923 ${endA}deg ${startA}deg, #84cc16 ${startA}deg 360deg)`;
  } else {
    ring.style.background = `conic-gradient(from ${startA}deg, #84cc16 0deg ${arcDeg}deg, #141923 ${arcDeg}deg 360deg)`;
  }
}

function updateSlotsAndWheel() {
  document.getElementById("starsVal").innerText = state.stars;
  document.getElementById("profStarsBig").innerText = state.stars;
  document.getElementById("profRefsBig").innerText = state.referrals;
  document.getElementById("profDepBig").innerText = state.depositedStars;
  document.getElementById("invBadge").innerText = state.inventory.length;
  document.getElementById("profInvCount").innerText = state.inventory.length;
  updateWithdrawBanner();
  updateDopBarUI();
  applyActivePresetToTarget();

  const dailyBtn = document.getElementById("dailySpinBtn");
  if (state.dailyCd > 0) {
    const hrs = Math.floor(state.dailyCd / 3600);
    const mins = Math.floor((state.dailyCd % 3600) / 60);
    const secs = state.dailyCd % 60;
    dailyBtn.innerText = `КУЛДАУН ${hrs}Ч ${mins}М ${secs}С`;
    dailyBtn.disabled = true;
  } else if (!state.dailySpinning) {
    dailyBtn.innerText = "КРУТИТЬ РУЛЕТКУ";
    dailyBtn.disabled = false;
  }

  if (state.spinning || state.upgradingLock) return state._lockedChance || 0;

  const invItem = getSelectedInvItem();
  const targetItem = getSelectedTargetItem();
  const upgBtn = document.getElementById("upgBtn");

  const leftEl = document.getElementById("leftSlot");
  if (invItem) {
    leftEl.innerHTML = `
      ${renderMedia(invItem, true)}
      <div class="s-title">${invItem.name}</div>
      <div class="s-price">${invItem.price} ⭐️</div>
    `;
  } else {
    leftEl.innerHTML = `<div style="font-size:10px;color:#64748b;font-weight:800;">Инвентарь пуст</div>`;
  }

  const rightEl = document.getElementById("rightSlot");
  rightEl.innerHTML = `
    ${renderMedia(targetItem, true)}
    <div class="s-title">${targetItem.name}</div>
    <div class="s-price">${targetItem.price} ⭐️</div>
  `;

  if (!invItem) {
    document.getElementById("chanceText").innerText = "0.00%";
    document.getElementById("multText").innerText = "НЕТ ПРЕДМЕТА";
    renderBottomArc(0);
    upgBtn.disabled = true;
    upgBtn.innerText = "ВЫБЕРИ ПРЕДМЕТ В МАГАЗИНЕ";
    return 0;
  }

  if (!inStock(targetItem) || targetItem.price <= invItem.price) {
    document.getElementById("chanceText").innerText = "0.00%";
    document.getElementById("multText").innerText = "ЦЕЛЬ ДОЛЖНА БЫТЬ ВЫШЕ";
    renderBottomArc(0);
    upgBtn.disabled = true;
    upgBtn.innerText = "ЦЕЛЬ ДОЛЖНА БЫТЬ ДОРОЖЕ";
    return 0;
  }

  const displayChance = calcChanceForPair(invItem.price, targetItem.price);
  const mult = (targetItem.price / invItem.price).toFixed(2);
  document.getElementById("chanceText").innerText = displayChance.toFixed(2) + "%";
  document.getElementById("multText").innerText = `МНОЖИТЕЛЬ x${mult}`;

  renderBottomArc(displayChance);

  upgBtn.disabled = false;
  upgBtn.innerText = "ЗАПУСТИТЬ АПГРЕЙД";
  return displayChance;
}

function inStock(g) { return !g.isNft || state.availableNft.has(g.id); }

function getFilteredList() {
  if (state.subFilter === "std") return STANDARD_GIFTS;
  if (state.subFilter === "nft") return NFT_GIFTS;
  return ALL_GIFTS;
}

function renderGrid() {
  const grid = document.getElementById("mainGrid");
  const invItem = getSelectedInvItem();

  if (state.activeTab === "inv") {
    if (!state.inventory.length) {
      grid.innerHTML = `
        <div style="grid-column:span 3;text-align:center;padding:16px 8px;">
          <div style="font-size:11px;color:#64748b;margin-bottom:8px;">Инвентарь пуст</div>
          <button class="buy-mini-btn" style="padding:9px;font-size:10px;" onclick="switchTab('shop')">МАГАЗИН</button>
        </div>
      `;
    } else {
      grid.innerHTML = state.inventory.map((item, idx) => `
        <div class="gift-card ${item.isNft ? 'nft-border' : ''} ${idx === state.selectedInvIdx ? 'selected' : ''}" onclick="selectInv(${idx})">
          ${item.isNft ? '<div class="nft-tag">NFT</div>' : ''}
          ${renderMedia(item)}
          <div class="g-name">${item.name}</div>
          <div class="g-price">${item.price} ⭐️</div>
          <div class="mini-actions">
            <button class="act-btn act-sell" onclick="event.stopPropagation(); sellGift(${idx})">Продать</button>
          </div>
        </div>
      `).join("");
    }
  } else if (state.activeTab === "target") {
    const list = getFilteredList();
    grid.innerHTML = list.map(g => {
      const tooCheap = !inStock(g) || (invItem && g.price <= invItem.price);
      return `
        <div class="gift-card ${g.isNft ? 'nft-border' : ''} ${g.id === state.selectedTargetId ? 'selected-target' : ''} ${tooCheap ? 'invalid-target' : ''}" onclick="selectTarget('${g.id}')">
          ${g.isNft ? '<div class="nft-tag">NFT</div>' : ''}
          ${renderMedia(g)}
          <div class="g-name">${g.name}</div>
          <div class="g-price">${inStock(g) ? g.price+' ⭐️' : 'Нет в наличии'}</div>
        </div>
      `;
    }).join("");
  } else if (state.activeTab === "shop") {
    const list = getFilteredList();
    grid.innerHTML = list.map(g => `
      <div class="gift-card ${g.isNft ? 'nft-border' : ''}" onclick="buyGift('${g.id}')">
        ${g.isNft ? '<div class="nft-tag">NFT</div>' : ''}
        ${renderMedia(g)}
        <div class="g-name">${g.name}</div>
        <div class="g-price">${inStock(g) ? g.price+' ⭐️' : 'Нет в наличии'}</div>
        <button class="buy-mini-btn">КУПИТЬ</button>
      </div>
    `).join("");
  }

  const profGrid = document.getElementById("profileInvGrid");
  if (!state.inventory.length) {
    profGrid.innerHTML = `<div style="grid-column:span 3;text-align:center;font-size:11px;color:#64748b;padding:10px;">Пусто</div>`;
  } else {
    profGrid.innerHTML = state.inventory.map((item, idx) => `
      <div class="gift-card ${item.isNft ? 'nft-border' : ''}">
        ${item.isNft ? '<div class="nft-tag">NFT</div>' : ''}
        ${renderMedia(item)}
        <div class="g-name">${item.name}</div>
        <div class="g-price">${item.price} ⭐️</div>
        <div class="mini-actions">
          <button class="act-btn act-upgrade" onclick="upgradeFromProfile(${idx})">Апгрейд</button>
          <button class="act-btn act-sell" onclick="sellGift(${idx})">Продать</button>
          <button class="act-btn act-withdraw" onclick="withdrawGift(${idx})">Вывести</button>
        </div>
      </div>
    `).join("");
  }
}

function refreshAll() {
  updateSlotsAndWheel();
  renderGrid();
}

function upgradeFromProfile(idx) {
  if (state.spinning || state.upgradingLock || state.dailySpinning) return;
  state.selectedInvIdx = idx;
  state.activeTab = "inv";
  autoFixTargetIfNeeded();
  showMainView();
  notify("Предмет выбран");
}

async function withdrawGift(idx) {
  if (state.spinning || state.upgradingLock || state.dailySpinning) return;
  const item = state.inventory[idx];
  if (!item) return;

  const needRefs = Math.max(0, 4 - state.referrals);
  const needDep = Math.max(0, 25 - state.depositedStars);
  if (needRefs > 0 || needDep > 0) {
    const msgs = [];
    if (needRefs > 0) msgs.push(`рефералов: ещё ${needRefs}`);
    if (needDep > 0) msgs.push(`пополнить: ещё ${needDep} ⭐️`);
    notify(`Не выполнено: ${msgs.join(", ")}`);
    return;
  }

  state.upgradingLock = true;
  try {
    const res = await api("/api/withdraw", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: tgUser.id,
        username: tgUser.username || tgUser.first_name || "Игрок",
        instance_id: item.instance_id
      })
    });
    const d = await res.json();
    if (!d.ok) {
      if (Array.isArray(d.inventory)) state.inventory = d.inventory;
      notify(d.error || "Вывод недоступен");
      return;
    }
    if (Array.isArray(d.inventory)) {
      state.inventory = d.inventory;
    }
    if (state.selectedInvIdx >= state.inventory.length) state.selectedInvIdx = 0;
    autoFixTargetIfNeeded();
    refreshAll();
    notify(`Подарок ${item.name} отправлен`);
  } catch (e) {
    notify("Ошибка вывода");
  } finally {
    state.upgradingLock = false;
    await loadState();
  }
}

function selectInv(idx) {
  if (state.spinning || state.upgradingLock || state.dailySpinning) return;
  state.selectedInvIdx = idx;
  autoFixTargetIfNeeded();
  refreshAll();
}

function selectTarget(id) {
  if (state.spinning || state.upgradingLock || state.dailySpinning) return;
  const invItem = getSelectedInvItem();
  const target = ALL_GIFTS.find(g => g.id === id);
  if (!target) return;
  if (!inStock(target)) return notify("Подарка нет в наличии");

  if (invItem && target.price <= invItem.price) {
    notify("Цель должна быть дороже текущего предмета");
    return;
  }

  state.activePresetKey = null;
  state.selectedTargetId = id;
  refreshAll();
}

async function buyGift(id) {
  if (state.spinning || state.upgradingLock || state.dailySpinning) return;
  const gift = ALL_GIFTS.find(g => g.id === id);
  if (!gift) return;
  if (!inStock(gift)) return notify("Подарка нет в наличии");
  if (state.stars < gift.price) {
    notify("Недостаточно ⭐️");
    return;
  }

  state.upgradingLock = true;
  try {
    const res = await api("/api/buy", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: tgUser.id, gift_id: id })
    });
    const d = await res.json();
    if (!d.ok) {
      notify(d.error || "Ошибка покупки");
      return;
    }
    state.stars = d.stars;
    state.inventory = d.inventory || [];
    state.selectedInvIdx = 0;
    autoFixTargetIfNeeded();
    notify(`Куплено: ${gift.name} (${gift.price} ⭐️)`);
    refreshAll();
  } catch (e) {
    notify("Ошибка соединения");
  } finally {
    state.upgradingLock = false;
    await loadState();
  }
}

async function sellGift(idx) {
  if (state.spinning || state.upgradingLock || state.dailySpinning) return;
  const item = state.inventory[idx];
  if (!item) return;

  state.upgradingLock = true;
  try {
    const res = await api("/api/sell", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: tgUser.id, instance_id: item.instance_id })
    });
    const d = await res.json();
    if (!d.ok) {
      notify(d.error || "Ошибка продажи");
      return;
    }
    state.stars = d.stars;
    state.inventory = d.inventory || [];
    if (state.selectedInvIdx >= state.inventory.length) state.selectedInvIdx = 0;
    autoFixTargetIfNeeded();
    notify(`Продано: +${d.sold_price} ⭐️`);
    refreshAll();
  } catch (e) {
    notify("Ошибка соединения");
  } finally {
    state.upgradingLock = false;
    await loadState();
  }
}

async function runUpgrade() {
  if (state.spinning || state.upgradingLock || state.dailySpinning) return;
  const invItem = getSelectedInvItem();
  const targetItem = getSelectedTargetItem();

  if (!invItem) {
    notify("Нет предмета в инвентаре");
    switchTab("shop");
    return;
  }
  if (!targetItem || targetItem.price <= invItem.price) {
    notify("Выбери цель дороже");
    switchTab("target");
    return;
  }

  const displayChance = updateSlotsAndWheel();
  if (displayChance <= 0) return;

  state.spinning = true;
  state.upgradingLock = true;
  state._lockedChance = displayChance;
  const upgBtn = document.getElementById("upgBtn");
  upgBtn.disabled = true;
  upgBtn.innerText = "ВРАЩЕНИЕ...";


  const key = operationId();
  const storageKey = "round-" + tgUser.id;
  try {
    try { localStorage.setItem(storageKey,key); } catch {}
    const response = await api("/api/upgrade-prepare", {
      method:"POST",headers:{"Content-Type":"application/json"},
      body: JSON.stringify({instance_id:invItem.instance_id, target_id:targetItem.id})
    },key);
    const round = await response.json();
    if (!round.ok) {
      try { localStorage.removeItem(storageKey); } catch {}
      notify(round.error);
      return;
    }
    const {half} = getBottomGreenRange(round.chance);
    const side = Math.random()<0.5 ? -1 : 1;
    const distance = round.win ? half*(0.05+Math.random()*0.9)
                               : half+(180-half)*(0.05+Math.random()*0.9);
    const targetCircleAngle = 180+side*distance;
    const desiredRotorAngle = ((targetCircleAngle - 180) % 360 + 360) % 360;

    const rotor = document.getElementById("arrowRotor");
    const startDeg = state.currentRotorDeg % 360;
    rotor.style.transition = "none";
    rotor.style.transform = `rotate(${startDeg}deg)`;
    void rotor.offsetWidth;

    const deltaDeg = 360 * 7 + ((desiredRotorAngle - startDeg + 360) % 360);
    const finalRotorDeg = startDeg + deltaDeg;

    rotor.style.transition = "transform 5.2s cubic-bezier(0.08, 0.88, 0.14, 1)";
    rotor.style.transform = `rotate(${finalRotorDeg}deg)`;

    state.currentRotorDeg = finalRotorDeg % 360;
    await new Promise(resolve=>setTimeout(resolve,5300));
    await recoverRound(key);
  } catch(e) {
    notify("Проверяем результат…");
    await recoverRound(key).catch(()=>notify("Связь потеряна. Открой приложение повторно"));
  } finally {
    state.spinning = state.upgradingLock = false;
    state._lockedChance = 0;
    await loadState();
    refreshAll();
  }
}

async function recoverRound(key) {
  const res = await api("/api/upgrade-finalize", {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({round_id:key})
  });
  const d = await res.json();
  if (d.ok) {
    state.inventory = d.inventory;
    state.selectedInvIdx = 0;
    notify(d.win ? "Выигрыш: "+d.won_gift.name+" ("+d.won_gift.price+" ⭐)" : "Предмет сгорел");
  } else { notify(d.error); if (d.error !== "Раунд не найден") return; }
  try { localStorage.removeItem("round-"+tgUser.id); } catch {}
}

async function resumeGame() {
  if (state.upgradingLock || state.dailySpinning) return;
  let key;
  try { key = localStorage.getItem("round-"+tgUser.id); } catch {}
  if (key) {
    state.upgradingLock = true;
    try { await recoverRound(key); }
    catch { notify("Ожидаем подтверждения раунда"); }
    finally { state.upgradingLock = false; }
  }
  await loadState();
}
window.addEventListener("online", resumeGame);
document.addEventListener("visibilitychange",()=>{if (!document.hidden) resumeGame();});

const STAR_PRIZES = [1, 2, 3, 4, 5, 6, 7, 8];
const DAILY_GIFT_PRIZES = [
  { kind: "gift", gift_id: "box_25", label: "ПОДАРОК", emoji: "🎁" },
  { kind: "gift", gift_id: "heart_15", label: "СЕРДЕЧКО", emoji: "❤️" }
];

function buildDailyTape(forcedOutcome = null) {
  const tape = document.getElementById("dailyTape");
  tape.style.transition = "none";
  tape.style.transform = "translateX(0px)";

  let html = "";
  for (let i = 0; i < 42; i++) {
    if (i === 34 && forcedOutcome) {
      if (forcedOutcome.kind === "gift") {
        html += `
          <div class="drum-slot star-win">
            <div class="drum-emoji">${forcedOutcome.emoji || "🎁"}</div>
            <div class="sub-txt">${forcedOutcome.label || "ПОДАРОК"}</div>
          </div>
        `;
      } else {
        html += `
          <div class="drum-slot star-win">
            <div class="star-num">+${forcedOutcome.reward || 1} ⭐️</div>
            <div class="sub-txt">ВЫИГРЫШ</div>
          </div>
        `;
      }
    } else if (i % 3 === 0) {
      const gp = DAILY_GIFT_PRIZES[Math.floor(Math.random() * DAILY_GIFT_PRIZES.length)];
      html += `
        <div class="drum-slot star-win">
          <div class="drum-emoji">${gp.emoji}</div>
          <div class="sub-txt">${gp.label}</div>
        </div>
      `;
    } else {
      const s = STAR_PRIZES[Math.floor(Math.random() * STAR_PRIZES.length)];
      html += `
        <div class="drum-slot star-win">
          <div class="star-num">+${s} ⭐️</div>
          <div class="sub-txt">ЗВЁЗДЫ</div>
        </div>
      `;
    }
  }
  tape.innerHTML = html;
  void tape.offsetWidth;
}

async function spinDailyBonus() {
  if (state.dailySpinning || state.upgradingLock) return;
  if (state.dailyCd > 0) {
    notify("Рулетка доступна раз в 24 часа");
    return;
  }

  state.dailySpinning = true;
  const btn = document.getElementById("dailySpinBtn");
  btn.disabled = true;
  btn.innerText = "ЗАПУСК...";

  let d;
  try {
    const res = await api("/api/daily-spin", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: tgUser.id })
    });
    d = await res.json();
  } catch (e) {
    state.dailySpinning = false;
    btn.disabled = false;
    btn.innerText = "КРУТИТЬ РУЛЕТКУ";
    await loadState();
    notify("Проверьте состояние рулетки");
    return;
  }

  if (!d || !d.ok) {
    state.dailySpinning = false;
    if (d && typeof d.daily_cd === "number") state.dailyCd = d.daily_cd;
    refreshAll();
    notify((d && d.error) || "Рулетка пока недоступна");
    return;
  }

  const wonKind = d.kind || "stars";
  const wonStars = Number(d.reward || 0);
  const wonGift = d.gift || null;
  btn.innerText = "ВРАЩЕНИЕ...";

  buildDailyTape({
    kind: wonKind,
    reward: wonStars,
    label: wonGift ? wonGift.name : "ПОДАРОК",
    emoji: wonGift ? wonGift.emoji : "🎁"
  });

  const slotWidth = 92;
  const drumWrap = document.querySelector(".daily-drum-wrap");
  const centerView = (drumWrap ? drumWrap.offsetWidth : 320) / 2;
  const offset = (34 * slotWidth) + (slotWidth / 2) - centerView + (Math.random() * 14 - 7);

  requestAnimationFrame(() => {
    const tape = document.getElementById("dailyTape");
    tape.style.transition = "transform 4.2s cubic-bezier(0.12, 0.85, 0.18, 1)";
    tape.style.transform = `translateX(-${offset}px)`;
  });

  setTimeout(() => {
    state.dailySpinning = false;
    state.stars = d.stars;
    if (Array.isArray(d.inventory)) state.inventory = d.inventory;
    state.dailyCd = d.daily_cd || 86400;
    if (typeof d.dop_progress === "number") state.dopProgress = d.dop_progress;
    refreshAll();
    loadState();
    if (wonKind === "gift" && wonGift) {
      notify(`Рулетка: ${wonGift.name} ${wonGift.emoji}`);
    } else {
      notify(`Рулетка: +${wonStars} ⭐️`);
    }
  }, 4400);
}

async function buyStars(amount) {
  try {
    const r = await api(`/api/invoice?amount=${amount}`);
    const d = await r.json();
    if (d.error) return notify(d.error);
    if (d.link && tg.openInvoice) {
      closeTopupModal();
      tg.openInvoice(d.link, (status) => {
        if (status === "paid") {
          setTimeout(() => loadState(), 800);
          notify("Платёж принят, проверяем зачисление");
        }
      });
    } else {
      notify("Открой приложение в Telegram для оплаты");
    }
  } catch (e) {
    notify("Ошибка создания счёта");
  }
}

buildDailyTape();
resumeGame();
</script>
</body>
</html>
"""


def match_regular(gifts):
    mapping = {}
    for item in game.STANDARD_GIFTS:
        configured = GIFT_IDS.get(item["id"])
        matches = [g.id for g in gifts if g.star_count == item["price"]
                   and getattr(g,"remaining_count",None) is None
                   and (g.id == str(configured) if configured else
                        (g.sticker.emoji or "").replace("\ufe0f","") == item["emoji"].replace("\ufe0f",""))]
        if len(matches) == 1:
            mapping[item["id"]] = matches[0]
    return mapping


async def refresh_gifts():
    global regular, stock
    try:
        regular = match_regular((await bot.get_available_gifts()).gifts)
    except Exception:
        regular = {}
        logging.exception("Cannot refresh regular gifts")
    if not BUSINESS_ID or not ALLOWED_NFT:
        return
    try:
        offset = ""
        found = {}
        slugs = {g["img"].split("/")[-2]:g["id"] for g in game.NFT_GIFTS}
        while True:
            page = await bot.get_business_account_gifts(business_connection_id=BUSINESS_ID,
                                                        offset=offset,limit=100)
            for entry in page.gifts:
                if entry.type != "unique" or not entry.can_be_transferred or not entry.owned_gift_id:
                    continue
                if entry.next_transfer_date and entry.next_transfer_date.timestamp() > time.time():
                    continue
                serial = entry.gift.name
                slug = serial.rsplit("-",1)[0].lower()
                fee = entry.transfer_star_count
                if serial in ALLOWED_NFT and slug in slugs and fee is not None and 0 <= fee <= MAX_FEE:
                    found[serial] = dict(id=slugs[slug],owned_gift_id=entry.owned_gift_id,star_count=fee)
            offset = page.next_offset
            if not offset:
                break
        stock = found
    except Exception:
        stock = {}
        logging.exception("Cannot refresh business gifts")


async def deliver(uid, key, result):
    dest = result.pop("_send")
    try:
        if isinstance(dest,dict):
            sent = await bot.transfer_gift(business_connection_id=BUSINESS_ID,
                                           owned_gift_id=dest["owned_gift_id"],
                                           new_owner_chat_id=uid,star_count=dest["star_count"])
        else:
            sent = await bot.send_gift(user_id=uid,gift_id=dest,text="🎁 Ваш подарок от UpgraderGift!")
    except (TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter):
        logging.warning("Telegram rejected withdrawal %s %s",uid,key)
        sent = False
    except Exception:
        logging.exception("Withdrawal needs reconciliation %s %s",uid,key)
        if ADMIN_CHAT_ID:
            try:
                await bot.send_message(ADMIN_CHAT_ID,f"Сверить вывод /pending {uid} {key}")
            except Exception:
                logging.exception("Admin notification failed")
        return result
    return await tx(game.settle,uid,key,bool(sent))


def history(db, uid):
    def rows(sql):
        return [dict(r) for r in db.execute(sql,(uid,))]
    data = dict(operations=rows("SELECT key,kind,result,created FROM operations WHERE uid=? ORDER BY rowid DESC LIMIT 50"),
                ledger=rows("SELECT delta_cents,balance_cents,created FROM ledger WHERE uid=? ORDER BY rowid DESC LIMIT 50"),
                withdrawals=rows("SELECT key,status,created FROM withdrawals WHERE uid=? ORDER BY rowid DESC LIMIT 50"))


    for entry in data["operations"]:
        entry["result"] = json.loads(entry["result"])
    return data


def snapshot(db,uid,username):
    result = game.account(db,uid,username)
    reserved = {r[0] for r in db.execute("SELECT serial FROM stock")}
    result["available_nft"] = sorted({entry["id"] for serial,entry in stock.items() if serial not in reserved})
    return result


async def api_handler(request):
    try:
        user = game.authenticate(request.headers.get("X-Telegram-Init-Data",""),BOT_TOKEN)
    except (KeyError,TypeError,ValueError,AttributeError,IndexError):
        return web.json_response({"ok":False,"error":"Перезапустите Mini App"},status=401)
    uid = user["id"]
    kind = request.path.split("/")[-1]
    try:
        if kind == "state":
            result = await tx(snapshot,uid,user.get("username",""))
        elif kind == "history":
            result = await tx(history,uid)
        elif kind == "invoice":
            raw = request.query.get("amount","")
            if not re.fullmatch("[0-9]{1,6}",raw) or not 1 <= int(raw) <= 100000:
                raise game.Reject("Сумма должна быть от 1 до 100000 ⭐")
            amount = int(raw)
            link = await bot.create_invoice_link(title=f"Пополнение UpgraderGift: {amount} ⭐",
                description=f"Зачисление {amount} Stars",payload=f"upg:{uid}:{amount}",
                provider_token="",currency="XTR",prices=[LabeledPrice(label="Stars",amount=amount)])
            result = dict(link=link)
        else:
            try:
                body = await request.json()
            except (ValueError,RecursionError):
                raise game.Reject("Некорректный запрос")
            if not isinstance(body,dict) or any(type(v) not in (int,str,bool) or (type(v) is int and abs(v) >= 2**63) for v in body.values()):
                raise game.Reject("Некорректный запрос")
            if any(not isinstance(body[k],str) for k in ("round_id","gift_id","target_id","instance_id","code") if k in body):
                raise game.Reject("Некорректные поля")
            if body.get("user_id",uid) != uid:
                raise game.Reject("Обновите приложение")
            key = request.headers.get("Idempotency-Key","")
            if not re.fullmatch("[a-zA-Z0-9_-]{12,100}",key):
                raise game.Reject("Обновите приложение")
            result = await tx(game.operate,uid,kind,body,key,stock,regular)
            if "_send" in result:
                result = await deliver(uid,key,result)
    except game.Reject as exc:
        result = dict(ok=False,error=str(exc))
    except Exception:
        logging.exception("Request failed: %s uid=%s",kind,uid)
        return web.json_response(dict(ok=False,error="Операция требует проверки"),status=503)
    return web.json_response(result,headers={"Cache-Control":"no-store"})


async def handle_index(request):
    html = (APP_HTML.replace("__STANDARD__",json.dumps(game.STANDARD_GIFTS))
            .replace("__NFT__",json.dumps(game.NFT_GIFTS)).replace("__BOT__",BOT_USERNAME.lstrip("@")))
    return web.Response(text=html,content_type="text/html",headers={"Cache-Control":"no-store"})


def application():
    app = web.Application(client_max_size=8192)
    app.router.add_get("/",handle_index)
    for action in ("state","invoice","history"):
        app.router.add_get("/api/"+action,api_handler,allow_head=False)
    for action in ("buy","sell","daily-spin","friend-gift","dop-claim","upgrade-prepare",
                   "upgrade-finalize","promo","withdraw"):
        app.router.add_post("/api/"+action,api_handler)
    return app


async def maintenance():
    last_backup = 0
    while True:
        if time.time()-last_backup >= 3600:
            try:
                folder = Path(os.getenv("BACKUP_DIR",str(Path(DB_PATH).parent/"backups")))
                folder.mkdir(parents=True,exist_ok=True)
                slot = int(time.time()//3600)%24
                dest = folder / f"{Path(DB_PATH).name}.{slot}.bak"
                temp = str(dest)+".tmp"
                await asyncio.to_thread(game.backup,DB_PATH,temp)
                os.replace(temp,dest)
                last_backup = time.time()
            except Exception:
                logging.exception("Backup failed")
        await asyncio.sleep(120)
        await refresh_gifts()


async def main():
    if (not Path(DB_PATH).is_file() or not Path(DB_PATH).stat().st_size) and (os.getenv("GITHUB_REPO") or os.getenv("REQUIRE_EXISTING_DB") == "1"):
        raise RuntimeError("Не найдена прежняя база. Восстановите проверенную копию в DB_PATH.")
    await asyncio.to_thread(game.initialize,DB_PATH)
    await refresh_gifts()
    runner = web.AppRunner(application())
    await runner.setup()
    site = web.TCPSite(runner,"0.0.0.0",int(os.getenv("PORT",10000)))
    await site.start()
    task = asyncio.create_task(maintenance())
    try:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="⚡ Upgrader",web_app=WebAppInfo(url=WEBAPP_URL)))
        await bot.delete_webhook(drop_pending_updates=False)
        await dp.start_polling(bot)
    finally:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
