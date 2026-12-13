import asyncio
import json
import logging
import os
import time
import storage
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
DATABASE = storage.backend(os.environ)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
ADMIN_CHAT_ID = int(os.getenv("ADMIN_ID", "0"))

BUSINESS_ID = os.getenv("BUSINESS_CONNECTION_ID", "")
ALLOWED_NFT = set(json.loads(os.getenv("NFT_SERIALS", "[]")))
MAX_FEE = int(os.getenv("MAX_TRANSFER_STARS", "0"))
GIFT_IDS = json.loads(os.getenv("GIFT_IDS", "{}"))
regular, stock = {}, {}


async def tx(action, *args):
    return await asyncio.to_thread(storage.transaction, DATABASE, action, *args)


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


@dp.message(Command("dbstatus"))
async def dbstatus(message: Message, command: CommandObject):
    if not is_admin_check(message.from_user.id) or message.chat.type != "private":
        return
    raw = (command.args or str(message.from_user.id)).strip()
    if not raw.isdecimal() or not 0 < int(raw) < 2**63:
        await message.answer("/dbstatus ID")
        return
    info = await tx(storage.stats)
    row = await tx(storage.check_account,int(raw))
    backend = "PostgreSQL / upgrader" if storage.is_pg(DATABASE) else "SQLite / локально"
    text = (f"{backend} · пользователей {info['users']} · платежей {info['payments']}\n"
            f"ID {raw} · ")
    if row:
        text += (f"баланс {row['stars']} ⭐ · пополнено {row['deposited_stars']} ⭐\n"
                 f"Записано платежей {row['charges']}, операций {row['actions']}")
    else:
        text += "нет записи"
    await message.answer(text)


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

    row = await tx(storage.find_user, raw)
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
    return await tx(storage.change_balance, target_uid, op, amount)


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
    await tx(storage.save_promo, code, reward, max_uses)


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
    rows = await tx(storage.list_promos)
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
    ok = os.getenv("PAYMENTS_ENABLED") == "1" and game.valid_invoice(
        query.from_user.id, query.invoice_payload, query.currency, query.total_amount)
    if ok:
        try:
            await asyncio.wait_for(tx(storage.check_account, query.from_user.id), timeout=4)
        except Exception:
            logging.error("Checkout blocked: database unavailable")
            ok = False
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


# Serve one self-contained page, with no extra network request for the stylesheet.
UI_DIR = Path(__file__).resolve().parent
APP_HTML = (UI_DIR / "index.html").read_text(encoding="utf8").replace(
    '<link rel="stylesheet" href="style.css">',
    "<style>" + (UI_DIR / "style.css").read_text(encoding="utf8") + "</style>",
)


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
            if os.getenv("PAYMENTS_ENABLED") != "1":
                raise game.Reject("Пополнения временно отключены на время сверки платежей")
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
        if not storage.is_pg(DATABASE) and time.time()-last_backup >= 3600:
            try:
                folder = Path(os.getenv("BACKUP_DIR",str(Path(DATABASE).parent/"backups")))
                folder.mkdir(parents=True,exist_ok=True)
                slot = int(time.time()//3600)%24
                dest = folder / f"{Path(DATABASE).name}.{slot}.bak"
                temp = str(dest)+".tmp"
                await asyncio.to_thread(game.backup,DATABASE,temp)
                os.replace(temp,dest)
                last_backup = time.time()
            except Exception:
                logging.exception("Backup failed")
        await asyncio.sleep(120)
        await refresh_gifts()


async def main():
    info = await asyncio.to_thread(storage.initialize,DATABASE)
    logging.info("Database ready: %s users=%s payments=%s pending=%s",
                 "PostgreSQL (upgrader)" if storage.is_pg(DATABASE) else "local SQLite",
                 info["users"],info["payments"],info["pending"])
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
