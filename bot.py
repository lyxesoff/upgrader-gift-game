import asyncio
import json
import logging
import os
import random
import time
import aiosqlite
import asyncpg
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

BOT_TOKEN = os.getenv("BOT_TOKEN", "9046903041:AAEzqkR1iKykzHv0RP9YndcAiulX4sMzYC0")
BOT_USERNAME = os.getenv("BOT_USERNAME", "UpgraderGiftGame_bot")
WEBAPP_URL = os.getenv("WEBAPP_URL", "https://upgrader-gift-game.onrender.com")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "huylop")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
DB_PATH = os.getenv("DB_PATH", "upgrader.db")

WITHDRAW_MIN_REFERRALS = 4
WITHDRAW_MIN_DEPOSIT = 25.0
REF_SPIN_BONUS_STARS = 15.0

INACTIVE_AFTER_SECONDS = int(os.getenv("INACTIVE_AFTER_SECONDS", str(24 * 3600)))
REMINDER_COOLDOWN_SECONDS = int(os.getenv("REMINDER_COOLDOWN_SECONDS", str(24 * 3600)))
REMINDER_CHECK_INTERVAL = int(os.getenv("REMINDER_CHECK_INTERVAL", str(6 * 3600)))

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

try:
    ADMIN_CHAT_ID = int(os.getenv("ADMIN_ID", "0"))
except ValueError:
    ADMIN_CHAT_ID = 0

REGULAR_GIFTS_BY_STARS: dict[int, list[str]] = {}
PG_POOL: asyncpg.Pool | None = None

INITIAL_PROMOS = [
    ("SNOW15", 15, 50),
    ("WINTER15", 15, 50),
    ("GIFT15", 15, 50),
    ("STAR15", 15, 50),
    ("XMAS15", 15, 50),
    ("SANTA15", 15, 50),
    ("FROST15", 15, 50),
    ("NY2027", 15, 50),
    ("LUCK15", 15, 50),
    ("BONUS15", 15, 50),
    ("MAGIC25", 25, 30),
    ("TREE25", 25, 30),
    ("ELKA25", 25, 30),
    ("VIP25", 25, 30),
    ("TOP25", 25, 30),
    ("MEGA50", 50, 15),
    ("SUPER50", 50, 15),
    ("GOLD50", 50, 15),
    ("KING100", 100, 5),
    ("LEGEND100", 100, 5),
]

INACTIVE_REMINDER_TEMPLATES = [
    (
        "❄️ Привет! Давно не заходил в <b>UpgraderGift</b> — подарки сами себя не улучшат!\n\n"
        "Пополняй баланс по промокоду <code>V1P</code> и получи <b>+5%</b> к звёздам.\n"
        "Зелёная полоска внизу ждёт твой залёт!"
    ),
    (
        "👀 Эй, давно тебя не было в <b>UpgraderGift</b>!\n\n"
        "Залетай крутить апгрейды и фри-спин. При пополнении баланса вводи промокод <code>V1P</code> — забирай <b>+5%</b> сверху!"
    ),
    (
        "🎁 Подарки заждались! Давно не заходил в игру?\n\n"
        "Пополняй баланс с промокодом <code>V1P</code> (<b>+5%</b> бонус) и лови залёт на зелёной полоске внизу!"
    ),
]


class AdminStates(StatesGroup):
    waiting_promo_code = State()
    waiting_promo_reward = State()
    waiting_promo_uses = State()
    waiting_rig_username = State()
    waiting_bal_username = State()
    waiting_bal_amount = State()


def is_admin_check(user_id: int, username: str = "") -> bool:
    if ADMIN_CHAT_ID and int(user_id) == ADMIN_CHAT_ID:
        return True
    if username and username.lstrip("@").lower() == ADMIN_USERNAME.lower():
        return True
    return False


async def refresh_telegram_gifts():
    try:
        res = await bot.get_available_gifts()
        by_stars: dict[int, list[str]] = {}
        for g in res.gifts:
            total_cnt = getattr(g, "total_count", None)
            rem_cnt = getattr(g, "remaining_count", None)
            if total_cnt is not None or rem_cnt is not None:
                continue
            stars = int(g.star_count)
            by_stars.setdefault(stars, []).append(g.id)
        REGULAR_GIFTS_BY_STARS.clear()
        REGULAR_GIFTS_BY_STARS.update(by_stars)
        logging.info(
            "Загружены обычные подарки по ценам: %s",
            {k: len(v) for k, v in REGULAR_GIFTS_BY_STARS.items()},
        )
    except Exception as e:
        logging.error("Ошибка загрузки подарков Telegram API: %s", e)


def pick_regular_gift_id(price: int) -> str | None:
    if price in REGULAR_GIFTS_BY_STARS and REGULAR_GIFTS_BY_STARS[price]:
        return random.choice(REGULAR_GIFTS_BY_STARS[price])
    candidates = [(s, ids) for s, ids in REGULAR_GIFTS_BY_STARS.items() if s <= price and ids]
    if not candidates:
        return None
    _, best_ids = max(candidates, key=lambda x: x[0])
    return random.choice(best_ids)


async def get_pg_pool() -> asyncpg.Pool:
    global PG_POOL
    if PG_POOL is None:
        PG_POOL = await asyncpg.create_pool(
            dsn=DATABASE_URL,
            min_size=1,
            max_size=8,
            statement_cache_size=0,
        )
    return PG_POOL


async def init_db():
    now_ts = int(time.time())
    if DATABASE_URL:
        pool = await get_pg_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS users (
                    user_id BIGINT PRIMARY KEY,
                    username TEXT NOT NULL DEFAULT '',
                    stars DOUBLE PRECISION NOT NULL DEFAULT 0,
                    deposited_stars DOUBLE PRECISION NOT NULL DEFAULT 0,
                    inventory TEXT NOT NULL DEFAULT '[]',
                    referrer_id BIGINT DEFAULT NULL,
                    ref_counted INTEGER NOT NULL DEFAULT 0,
                    referrals_count INTEGER NOT NULL DEFAULT 0,
                    last_daily_spin BIGINT NOT NULL DEFAULT 0,
                    rig_mode TEXT NOT NULL DEFAULT 'normal',
                    last_seen BIGINT NOT NULL DEFAULT {now_ts},
                    last_reminder BIGINT NOT NULL DEFAULT 0
                )
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS promocodes (
                    code TEXT PRIMARY KEY,
                    reward DOUBLE PRECISION NOT NULL,
                    max_uses INTEGER NOT NULL,
                    used_count INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS promo_activations (
                    user_id BIGINT NOT NULL,
                    code TEXT NOT NULL,
                    PRIMARY KEY (user_id, code)
                )
                """
            )
            for code, reward, max_uses in INITIAL_PROMOS:
                await conn.execute(
                    """
                    INSERT INTO promocodes (code, reward, max_uses, used_count)
                    VALUES ($1, $2, $3, 0)
                    ON CONFLICT (code) DO NOTHING
                    """,
                    code,
                    float(reward),
                    int(max_uses),
                )
        logging.info("База PostgreSQL (Supabase) подключена и готова!")
        return

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            f"""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT NOT NULL DEFAULT '',
                stars REAL NOT NULL DEFAULT 0,
                deposited_stars REAL NOT NULL DEFAULT 0,
                inventory TEXT NOT NULL DEFAULT '[]',
                referrer_id INTEGER DEFAULT NULL,
                ref_counted INTEGER NOT NULL DEFAULT 0,
                referrals_count INTEGER NOT NULL DEFAULT 0,
                last_daily_spin INTEGER NOT NULL DEFAULT 0,
                rig_mode TEXT NOT NULL DEFAULT 'normal',
                last_seen INTEGER NOT NULL DEFAULT {now_ts},
                last_reminder INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS promocodes (
                code TEXT PRIMARY KEY,
                reward REAL NOT NULL,
                max_uses INTEGER NOT NULL,
                used_count INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS promo_activations (
                user_id INTEGER NOT NULL,
                code TEXT NOT NULL,
                PRIMARY KEY (user_id, code)
            )
            """
        )
        for code, reward, max_uses in INITIAL_PROMOS:
            await db.execute(
                "INSERT OR IGNORE INTO promocodes (code, reward, max_uses, used_count) VALUES (?, ?, ?, 0)",
                (code, reward, max_uses),
            )
        await db.commit()


async def get_user_data(user_id: int, username: str = "", ref_id: int | None = None) -> dict:
    clean_uname = username.lstrip("@").lower() if username else ""
    now_ts = int(time.time())

    if DATABASE_URL:
        pool = await get_pg_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT stars, inventory, referrals_count, last_daily_spin, rig_mode,
                       username, deposited_stars, referrer_id, ref_counted
                FROM users WHERE user_id = $1
                """,
                user_id,
            )
            if not row:
                valid_ref = ref_id if (ref_id and ref_id != user_id) else None
                if valid_ref:
                    ref_exists = await conn.fetchval("SELECT 1 FROM users WHERE user_id = $1", valid_ref)
                    if not ref_exists:
                        valid_ref = None
                await conn.execute(
                    """
                    INSERT INTO users (
                        user_id, username, stars, deposited_stars, inventory,
                        referrer_id, ref_counted, referrals_count, last_daily_spin,
                        rig_mode, last_seen, last_reminder
                    )
                    VALUES ($1, $2, 0, 0, '[]', $3, 0, 0, 0, 'normal', $4, 0)
                    ON CONFLICT (user_id) DO NOTHING
                    """,
                    user_id,
                    clean_uname,
                    valid_ref,
                    now_ts,
                )
                return {
                    "is_new": True,
                    "stars": 0.0,
                    "deposited_stars": 0.0,
                    "inventory": [],
                    "referrals": 0,
                    "ref_pending_spin": bool(valid_ref),
                    "daily_cd": 0,
                    "last_daily_spin": 0,
                    "rig_mode": "normal",
                }

            if clean_uname and clean_uname != (row["username"] or ""):
                await conn.execute(
                    "UPDATE users SET last_seen = $1, username = $2 WHERE user_id = $3",
                    now_ts,
                    clean_uname,
                    user_id,
                )
            else:
                await conn.execute(
                    "UPDATE users SET last_seen = $1 WHERE user_id = $2",
                    now_ts,
                    user_id,
                )

            try:
                inv = json.loads(row["inventory"]) if row["inventory"] else []
            except Exception:
                inv = []
            last_spin_ts = int(row["last_daily_spin"] or 0)
            daily_cd = max(0, 86400 - (now_ts - last_spin_ts))
            has_referrer = row["referrer_id"] is not None
            ref_counted = int(row["ref_counted"] or 0) == 1
            return {
                "is_new": False,
                "stars": round(float(row["stars"]), 2),
                "inventory": inv,
                "referrals": int(row["referrals_count"] or 0),
                "daily_cd": daily_cd,
                "last_daily_spin": last_spin_ts,
                "rig_mode": row["rig_mode"] or "normal",
                "deposited_stars": round(float(row["deposited_stars"] or 0), 2),
                "ref_pending_spin": bool(has_referrer and not ref_counted),
            }

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT stars, inventory, referrals_count, last_daily_spin, rig_mode,
                   username, deposited_stars, referrer_id, ref_counted
            FROM users WHERE user_id = ?
            """,
            (user_id,),
        )
        row = await cur.fetchone()
        if not row:
            valid_ref = ref_id if (ref_id and ref_id != user_id) else None
            if valid_ref:
                ref_cur = await db.execute("SELECT 1 FROM users WHERE user_id = ?", (valid_ref,))
                if not await ref_cur.fetchone():
                    valid_ref = None
            await db.execute(
                """
                INSERT INTO users (
                    user_id, username, stars, deposited_stars, inventory,
                    referrer_id, ref_counted, referrals_count, last_daily_spin,
                    rig_mode, last_seen, last_reminder
                )
                VALUES (?, ?, 0, 0, '[]', ?, 0, 0, 0, 'normal', ?, 0)
                """,
                (user_id, clean_uname, valid_ref, now_ts),
            )
            await db.commit()
            return {
                "is_new": True,
                "stars": 0.0,
                "deposited_stars": 0.0,
                "inventory": [],
                "referrals": 0,
                "ref_pending_spin": bool(valid_ref),
                "daily_cd": 0,
                "last_daily_spin": 0,
                "rig_mode": "normal",
            }

        updates = ["last_seen = ?"]
        params: list = [now_ts]
        if clean_uname and clean_uname != (row[5] or ""):
            updates.append("username = ?")
            params.append(clean_uname)
        params.append(user_id)
        await db.execute(f"UPDATE users SET {', '.join(updates)} WHERE user_id = ?", params)
        await db.commit()

        try:
            inv = json.loads(row[1]) if row[1] else []
        except Exception:
            inv = []
        last_spin_ts = int(row[3] or 0)
        daily_cd = max(0, 86400 - (now_ts - last_spin_ts))
        has_referrer = row[7] is not None
        ref_counted = int(row[8] or 0) == 1
        return {
            "is_new": False,
            "stars": round(float(row[0]), 2),
            "inventory": inv,
            "referrals": int(row[2] or 0),
            "daily_cd": daily_cd,
            "last_daily_spin": last_spin_ts,
            "rig_mode": row[4] or "normal",
            "deposited_stars": round(float(row[6] or 0), 2),
            "ref_pending_spin": bool(has_referrer and not ref_counted),
        }


async def send_inactive_reminders_once():
    now_ts = int(time.time())
    cutoff_seen = now_ts - INACTIVE_AFTER_SECONDS
    cutoff_rem = now_ts - REMINDER_COOLDOWN_SECONDS

    if DATABASE_URL:
        pool = await get_pg_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT user_id FROM users
                WHERE user_id > 0
                  AND last_seen <= $1
                  AND last_reminder <= $2
                """,
                cutoff_seen,
                cutoff_rem,
            )
            uids = [int(r["user_id"]) for r in rows]
    else:
        async with aiosqlite.connect(DB_PATH) as db:
            cur = await db.execute(
                """
                SELECT user_id FROM users
                WHERE user_id > 0
                  AND last_seen <= ?
                  AND last_reminder <= ?
                """,
                (cutoff_seen, cutoff_rem),
            )
            uids = [int(r[0]) for r in await cur.fetchall()]

    kb = InlineKeyboardBuilder()
    kb.button(text="❄️ Зайти в UpgraderGift", web_app=WebAppInfo(url=WEBAPP_URL))
    markup = kb.as_markup()

    for uid in uids:
        text = random.choice(INACTIVE_REMINDER_TEMPLATES)
        try:
            await bot.send_message(chat_id=uid, text=text, parse_mode="HTML", reply_markup=markup)
            if DATABASE_URL:
                pool = await get_pg_pool()
                async with pool.acquire() as conn:
                    await conn.execute("UPDATE users SET last_reminder = $1 WHERE user_id = $2", now_ts, uid)
            else:
                async with aiosqlite.connect(DB_PATH) as db:
                    await db.execute("UPDATE users SET last_reminder = ? WHERE user_id = ?", (now_ts, uid))
                    await db.commit()
            await asyncio.sleep(0.15)
        except Exception as e:
            logging.debug("Не удалось отправить напоминание игроку %s: %s", uid, e)


async def inactive_reminder_loop():
    await asyncio.sleep(25)
    while True:
        try:
            await send_inactive_reminders_once()
        except Exception as e:
            logging.warning("Ошибка в цикле напоминаний: %s", e)
        await asyncio.sleep(REMINDER_CHECK_INTERVAL)


def admin_main_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="🎟 Сделать промокод", callback_data="adm:new_promo")
    kb.button(text="💰 Балансы игроков", callback_data="adm:bal_user")
    kb.button(text="🎯 Сделать подкрут игроку", callback_data="adm:new_rig")
    kb.button(text="📋 Список промокодов", callback_data="adm:list_promos")
    kb.adjust(1)
    return kb.as_markup()


def fmt_num(val: float) -> str:
    return str(int(val)) if float(val).is_integer() else str(round(float(val), 2))


@dp.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject):
    global ADMIN_CHAT_ID
    user = message.from_user
    if user and user.username and user.username.lower() == ADMIN_USERNAME.lower():
        ADMIN_CHAT_ID = user.id

    ref_id = None
    if command.args and command.args.startswith("ref_"):
        try:
            ref_id = int(command.args.split("_")[1])
        except ValueError:
            ref_id = None

    await get_user_data(user.id, username=user.username or "", ref_id=ref_id)

    kb = InlineKeyboardBuilder()
    kb.button(text="❄️ Открыть UpgraderGift App", web_app=WebAppInfo(url=WEBAPP_URL))
    await message.answer(
        "❄️ <b>UpgraderGift — Зимний Апгрейдер Подарков!</b>\n\n"
        "• Покупай подарки в магазине и улучшай их\n"
        "• Зелёная полоска внизу — твой залёт\n"
        "• Пополняй баланс по промокоду <code>V1P</code> и получай <b>+5%</b>",
        parse_mode="HTML",
        reply_markup=kb.as_markup(),
    )


@dp.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext):
    global ADMIN_CHAT_ID
    user = message.from_user
    if not user or not is_admin_check(user.id, user.username or ""):
        return
    ADMIN_CHAT_ID = user.id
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


@dp.message(AdminStates.waiting_bal_username)
async def step_bal_username(message: Message, state: FSMContext):
    if not is_admin_check(message.from_user.id, message.from_user.username or ""):
        return
    raw = (message.text or "").strip().lstrip("@")
    if not raw:
        await message.answer("Напиши @username или ID игрока:")
        return

    if DATABASE_URL:
        pool = await get_pg_pool()
        async with pool.acquire() as conn:
            if raw.isdigit():
                row = await conn.fetchrow("SELECT user_id, username, stars FROM users WHERE user_id = $1", int(raw))
            else:
                row = await conn.fetchrow("SELECT user_id, username, stars FROM users WHERE LOWER(username) = $1", raw.lower())
        if not row:
            await message.answer(
                f"❌ Игрок <code>@{raw}</code> не найден в базе бота.\n"
                "Пусть он сначала зайдёт в бота, и попробуй снова:",
                parse_mode="HTML",
            )
            return
        target_uid, target_uname, cur_stars = int(row["user_id"]), row["username"] or str(row["user_id"]), round(float(row["stars"] or 0), 2)
    else:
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
    if amount <= 0:
        return False, "Сумма должна быть больше нуля", 0.0
    if DATABASE_URL:
        pool = await get_pg_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow("SELECT stars, username FROM users WHERE user_id = $1", target_uid)
            if not row:
                return False, "Игрок не найден", 0.0
            old_stars = float(row["stars"] or 0)
            uname = row["username"] or str(target_uid)
            new_stars = round(old_stars + amount, 2) if op == "add" else round(max(0.0, old_stars - amount), 2)
            await conn.execute("UPDATE users SET stars = $1 WHERE user_id = $2", new_stars, target_uid)
        return True, uname, new_stars

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT stars, username FROM users WHERE user_id = ?", (target_uid,))
        row = await cur.fetchone()
        if not row:
            return False, "Игрок не найден", 0.0
        old_stars = float(row[0] or 0)
        uname = row[1] or str(target_uid)
        new_stars = round(old_stars + amount, 2) if op == "add" else round(max(0.0, old_stars - amount), 2)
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


@dp.message(AdminStates.waiting_bal_amount)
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


@dp.message(AdminStates.waiting_promo_code)
async def step_promo_code(message: Message, state: FSMContext):
    if not is_admin_check(message.from_user.id, message.from_user.username or ""):
        return
    code = (message.text or "").strip().upper().replace(" ", "")
    if not code:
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


@dp.message(AdminStates.waiting_promo_reward)
async def msg_promo_reward(message: Message, state: FSMContext):
    try:
        reward = float((message.text or "").replace(",", ".").strip())
        if reward <= 0:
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
    if DATABASE_URL:
        pool = await get_pg_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO promocodes (code, reward, max_uses, used_count)
                VALUES ($1, $2, $3, 0)
                ON CONFLICT (code) DO UPDATE
                SET reward = EXCLUDED.reward, max_uses = EXCLUDED.max_uses, used_count = 0
                """,
                code,
                float(reward),
                int(max_uses),
            )
        return

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO promocodes (code, reward, max_uses, used_count) VALUES (?, ?, ?, 0)",
            (code, reward, max_uses),
        )
        await db.commit()


@dp.callback_query(AdminStates.waiting_promo_uses, F.data.startswith("adm:puses:"))
async def cb_promo_uses(call: CallbackQuery, state: FSMContext):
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


@dp.message(AdminStates.waiting_promo_uses)
async def msg_promo_uses(message: Message, state: FSMContext):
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
    if DATABASE_URL:
        pool = await get_pg_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch("SELECT code, reward, max_uses, used_count FROM promocodes ORDER BY code DESC LIMIT 25")
        items = [(r["code"], r["reward"], r["max_uses"], r["used_count"]) for r in rows]
    else:
        async with aiosqlite.connect(DB_PATH) as db:
            cur = await db.execute("SELECT code, reward, max_uses, used_count FROM promocodes ORDER BY rowid DESC LIMIT 25")
            items = await cur.fetchall()

    lines = ["📋 <b>Последние промокоды:</b>\n"]
    for code, reward, max_uses, used in items:
        lim = "♾" if max_uses == -1 else str(max_uses)
        lines.append(f"• <code>{code}</code> — <b>{fmt_num(reward)} ⭐️</b> ({used}/{lim})")

    kb = InlineKeyboardBuilder()
    kb.button(text="⬅️ Назад в админку", callback_data="adm:menu")
    await call.message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=kb.as_markup())
    await call.answer()


@dp.callback_query(F.data == "adm:new_rig")
async def cb_new_rig(call: CallbackQuery, state: FSMContext):
    if not is_admin_check(call.from_user.id, call.from_user.username or ""):
        return
    await state.set_state(AdminStates.waiting_rig_username)
    kb = InlineKeyboardBuilder()
    kb.button(text="❌ Отмена", callback_data="adm:menu")
    await call.message.edit_text(
        "🎯 <b>Подкрут игроку (Шаг 1/2)</b>\n\n"
        "Напиши <code>@username</code> игрока в Telegram (или его числовой ID).\n"
        "<i>Важно: игрок должен хотя бы 1 раз зайти в бота.</i>",
        parse_mode="HTML",
        reply_markup=kb.as_markup(),
    )
    await call.answer()


@dp.message(AdminStates.waiting_rig_username)
async def step_rig_username(message: Message, state: FSMContext):
    if not is_admin_check(message.from_user.id, message.from_user.username or ""):
        return
    raw = (message.text or "").strip().lstrip("@")
    if not raw:
        await message.answer("Напиши @username или ID игрока:")
        return

    if DATABASE_URL:
        pool = await get_pg_pool()
        async with pool.acquire() as conn:
            if raw.isdigit():
                row = await conn.fetchrow("SELECT user_id, username, rig_mode FROM users WHERE user_id = $1", int(raw))
            else:
                row = await conn.fetchrow("SELECT user_id, username, rig_mode FROM users WHERE LOWER(username) = $1", raw.lower())
        if not row:
            await message.answer(
                f"❌ Игрок <code>@{raw}</code> не найден в базе бота.\n"
                "Пусть он сначала зайдёт в бота, и попробуй снова:",
                parse_mode="HTML",
            )
            return
        target_uid, target_uname, cur_mode = row["user_id"], row["username"] or str(row["user_id"]), row["rig_mode"] or "normal"
    else:
        async with aiosqlite.connect(DB_PATH) as db:
            if raw.isdigit():
                cur = await db.execute("SELECT user_id, username, rig_mode FROM users WHERE user_id = ?", (int(raw),))
            else:
                cur = await db.execute("SELECT user_id, username, rig_mode FROM users WHERE LOWER(username) = ?", (raw.lower(),))
            row = await cur.fetchone()
        if not row:
            await message.answer(
                f"❌ Игрок <code>@{raw}</code> не найден в базе бота.\n"
                "Пусть он сначала зайдёт в бота, и попробуй снова:",
                parse_mode="HTML",
            )
            return
        target_uid, target_uname, cur_mode = row[0], row[1] or str(row[0]), row[2] or "normal"

    await state.clear()
    kb = InlineKeyboardBuilder()
    kb.button(text="🔥 100% — Всё залетает", callback_data=f"adm:setrig:{target_uid}:win100")
    kb.button(text="📈 +35% к шансу", callback_data=f"adm:setrig:{target_uid}:boost35")
    kb.button(text="📈 +15% к шансу", callback_data=f"adm:setrig:{target_uid}:boost15")
    kb.button(text="⚖️ Обычный шанс (сброс)", callback_data=f"adm:setrig:{target_uid}:normal")
    kb.button(text="💀 0% — Ничего не залетает", callback_data=f"adm:setrig:{target_uid}:lose0")
    kb.button(text="⬅️ Назад в админку", callback_data="adm:menu")
    kb.adjust(1)

    await message.answer(
        f"🎯 Игрок найден: <b>@{target_uname}</b> (ID: <code>{target_uid}</code>)\n"
        f"Текущий режим: <code>{cur_mode}</code>\n\n"
        "<b>Шаг 2/2:</b> Выбери режим подкрута:",
        parse_mode="HTML",
        reply_markup=kb.as_markup(),
    )


@dp.callback_query(F.data.startswith("adm:setrig:"))
async def cb_set_rig(call: CallbackQuery):
    if not is_admin_check(call.from_user.id, call.from_user.username or ""):
        return
    parts = call.data.split(":")
    target_uid = int(parts[2])
    mode = parts[3]

    mode_names = {
        "win100": "🔥 100% — Всё залетает",
        "boost35": "📈 +35% к шансу",
        "boost15": "📈 +15% к шансу",
        "normal": "⚖️ Обычный шанс",
        "lose0": "💀 0% — Ничего не залетает",
    }

    if DATABASE_URL:
        pool = await get_pg_pool()
        async with pool.acquire() as conn:
            await conn.execute("UPDATE users SET rig_mode = $1 WHERE user_id = $2", mode, target_uid)
    else:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE users SET rig_mode = ? WHERE user_id = ?", (mode, target_uid))
            await db.commit()

    await call.message.edit_text(
        f"✅ <b>Подкрут применён!</b>\n\n"
        f"👤 Игрок ID: <code>{target_uid}</code>\n"
        f"🎛 Режим: <b>{mode_names.get(mode, mode)}</b>",
        parse_mode="HTML",
        reply_markup=admin_main_kb(),
    )
    await call.answer("Сохранено!")


@dp.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery):
    await query.answer(ok=True)


@dp.message(F.successful_payment)
async def success_pay(message: Message):
    payload = message.successful_payment.invoice_payload
    user_id = message.from_user.id
    await get_user_data(user_id, username=message.from_user.username or "")
    if payload.startswith("upg_topup_"):
        parts = payload.split("_")
        base_amount = int(parts[2])
        bonus_pct = int(parts[3]) if len(parts) > 3 else 0
        credited = round(base_amount * (1.0 + bonus_pct / 100.0), 2)
        if DATABASE_URL:
            pool = await get_pg_pool()
            async with pool.acquire() as conn:
                await conn.execute(
                    """
                    UPDATE users
                    SET stars = ROUND((stars + $1)::numeric, 2)::double precision,
                        deposited_stars = ROUND((deposited_stars + $2)::numeric, 2)::double precision
                    WHERE user_id = $3
                    """,
                    credited,
                    float(base_amount),
                    user_id,
                )
        else:
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    """
                    UPDATE users
                    SET stars = ROUND(stars + ?, 2),
                        deposited_stars = ROUND(deposited_stars + ?, 2)
                    WHERE user_id = ?
                    """,
                    (credited, base_amount, user_id),
                )
                await db.commit()
        data = await get_user_data(user_id)
        bonus_line = f" (включая +{bonus_pct}% по промокоду V1P)" if bonus_pct > 0 else ""
        await message.answer(
            f"✅ Баланс пополнен на <b>+{fmt_num(credited)} ⭐️</b>{bonus_line}!\n"
            f"Текущий баланс: <b>{data['stars']} ⭐️</b>\n"
            f"Всего пополнено: <b>{data['deposited_stars']} ⭐️</b>",
            parse_mode="HTML",
        )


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
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    user-select: none;
    -webkit-tap-highlight-color: transparent;
  }
  body {
    min-height: 100vh;
    background:
      radial-gradient(circle at 50% 18%, rgba(34, 197, 94, 0.08) 0%, transparent 45%),
      radial-gradient(circle at 50% 0%, rgba(56, 189, 248, 0.12) 0%, transparent 52%),
      linear-gradient(180deg, #0b0e14 0%, #101520 55%, #090c12 100%);
    background-attachment: fixed;
    color: #f1f5f9;
    padding: 12px 12px 32px;
    overflow-x: hidden;
  }

  .snow-layer {
    position: fixed;
    inset: 0;
    pointer-events: none;
    z-index: 1;
    overflow: hidden;
  }
  .snowflake {
    position: absolute;
    top: -12px;
    border-radius: 50%;
    background: rgba(248, 250, 252, 0.78);
    box-shadow: 0 0 6px rgba(186, 230, 253, 0.45);
    animation: snowFall linear infinite;
  }
  @keyframes snowFall {
    0% { transform: translate3d(0, -12px, 0); }
    50% { transform: translate3d(14px, 50vh, 0); }
    100% { transform: translate3d(-10px, 105vh, 0); }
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
    background: rgba(18, 23, 35, 0.94);
    border: 1px solid rgba(255, 255, 255, 0.09);
    padding: 8px 10px;
    border-radius: 16px;
    margin-bottom: 12px;
    gap: 6px;
  }
  .logo {
    font-size: 14px;
    font-weight: 900;
    letter-spacing: 0.3px;
    cursor: pointer;
    white-space: nowrap;
  }
  .logo span { color: #22c55e; }
  .top-right { display: flex; align-items: center; gap: 6px; }
  .profile-btn {
    background: rgba(255, 255, 255, 0.06);
    border: 1px solid rgba(255, 255, 255, 0.14);
    color: #e2e8f0;
    border-radius: 11px;
    padding: 5px 9px;
    font-size: 11px;
    font-weight: 800;
    cursor: pointer;
  }
  .profile-btn.active {
    background: rgba(34, 197, 94, 0.18);
    border-color: #22c55e;
    color: #dcfce7;
  }
  .bal-pill {
    background: rgba(11, 14, 20, 0.95);
    border: 1px solid rgba(251, 191, 36, 0.3);
    border-radius: 11px;
    padding: 4px 8px;
    font-size: 12px;
    font-weight: 900;
    color: #fbbf24;
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .plus-btn {
    width: 21px;
    height: 21px;
    border-radius: 50%;
    border: none;
    background: #2563eb;
    color: #fff;
    font-size: 14px;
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
    margin-bottom: 12px;
  }
  .slot-card {
    background: rgba(18, 23, 35, 0.92);
    border: 1px solid rgba(255, 255, 255, 0.09);
    border-radius: 16px;
    padding: 10px 6px;
    text-align: center;
    min-height: 108px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
  }
  .slot-card.active-left { border-color: rgba(148, 163, 184, 0.35); }
  .slot-card.active-right { border-color: rgba(34, 197, 94, 0.42); }

  .cutout-img {
    object-fit: contain;
    background: transparent !important;
    border-radius: 0 !important;
    mix-blend-mode: normal;
    filter: drop-shadow(0 6px 10px rgba(0, 0, 0, 0.55));
  }
  .slot-card img.cutout-img { width: 50px; height: 50px; margin-bottom: 4px; }
  .slot-emoji { font-size: 38px; line-height: 1.1; margin-bottom: 4px; filter: drop-shadow(0 6px 10px rgba(0, 0, 0, 0.55)); }
  .slot-card .s-title { font-size: 9px; font-weight: 900; text-transform: uppercase; max-width: 115px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .slot-card .s-price { font-size: 11px; font-weight: 900; color: #fbbf24; margin-top: 2px; }
  .duel-arrow { font-size: 18px; font-weight: 900; color: #64748b; }

  .wheel-stage {
    position: relative;
    width: 244px;
    height: 244px;
    margin: 2px auto 12px;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .outer-ticks {
    position: absolute;
    inset: 0;
    border-radius: 50%;
    background: repeating-conic-gradient(
      from -180deg,
      rgba(255, 255, 255, 0.22) 0deg 1.4deg,
      transparent 1.4deg 10deg
    );
    -webkit-mask: radial-gradient(farthest-side, transparent calc(100% - 7px), #000 calc(100% - 6px));
    mask: radial-gradient(farthest-side, transparent calc(100% - 7px), #000 calc(100% - 6px));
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
  .scale-top { top: 8px; left: 50%; transform: translateX(-50%); }
  .scale-left { left: 9px; top: 50%; transform: translateY(-50%); }
  .scale-right { right: 9px; top: 50%; transform: translateY(-50%); }

  .wheel-ring {
    position: absolute;
    inset: 16px;
    border-radius: 50%;
    background: #1c2029;
    -webkit-mask: radial-gradient(farthest-side, transparent calc(100% - 20px), #000 calc(100% - 19px));
    mask: radial-gradient(farthest-side, transparent calc(100% - 20px), #000 calc(100% - 19px));
    transition: background 0.25s ease, box-shadow 0.25s ease;
  }
  .wheel-ring.has-zone { box-shadow: 0 0 18px rgba(34, 197, 94, 0.35); }
  .wheel-backdrop-disc {
    position: absolute;
    inset: 16px;
    border-radius: 50%;
    background: #151922;
    border: 1px solid rgba(255, 255, 255, 0.06);
  }
  .wheel-inner {
    position: relative;
    width: 158px;
    height: 158px;
    border-radius: 50%;
    background: radial-gradient(circle, #181d28 0%, #10141c 100%);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    border: 1px solid rgba(255, 255, 255, 0.08);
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
    border-bottom: 18px solid #22c55e;
    filter: drop-shadow(0 0 8px rgba(34, 197, 94, 0.9));
  }

  .presets-card {
    background: rgba(18, 23, 35, 0.92);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 14px;
    padding: 8px;
    margin-bottom: 10px;
  }
  .presets-row { display: grid; grid-template-columns: repeat(7, 1fr); gap: 5px; }
  .preset-btn {
    border: 1px solid rgba(255, 255, 255, 0.1);
    background: #141923;
    color: #94a3b8;
    border-radius: 9px;
    padding: 8px 2px;
    font-size: 11px;
    font-weight: 900;
    cursor: pointer;
    transition: 0.14s;
    text-align: center;
  }
  .preset-btn:hover:not(:disabled) { border-color: rgba(255, 255, 255, 0.25); color: #e2e8f0; }
  .preset-btn.active {
    background: rgba(34, 197, 94, 0.18);
    border-color: #22c55e;
    color: #dcfce7;
    box-shadow: 0 0 12px rgba(34, 197, 94, 0.24);
  }
  .preset-btn:disabled { opacity: 0.32; cursor: not-allowed; }
  .preset-hint {
    margin-top: 6px;
    font-size: 10px;
    font-weight: 700;
    color: #94a3b8;
    text-align: center;
    min-height: 14px;
  }
  .preset-hint.warn { color: #f87171; }

  .btn-upgrade {
    width: 100%;
    border: none;
    border-radius: 14px;
    padding: 13px;
    background: linear-gradient(135deg, #22c55e, #15803d);
    color: #fff;
    font-size: 13px;
    font-weight: 900;
    cursor: pointer;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    box-shadow: 0 4px 16px rgba(34, 197, 94, 0.28);
    margin-bottom: 12px;
    transition: 0.15s;
  }
  .btn-upgrade:disabled { background: #1b212e; color: #64748b; box-shadow: none; cursor: not-allowed; }

  .tabs-bar {
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    gap: 6px;
    background: rgba(18, 23, 35, 0.92);
    border: 1px solid rgba(255, 255, 255, 0.08);
    padding: 5px;
    border-radius: 14px;
    margin-bottom: 10px;
  }
  .tab-btn {
    border: none;
    background: transparent;
    color: #94a3b8;
    font-size: 11px;
    font-weight: 900;
    padding: 8px 4px;
    border-radius: 10px;
    cursor: pointer;
    transition: 0.15s;
  }
  .tab-btn.active { background: #2563eb; color: #fff; }

  .filter-pills { display: flex; gap: 6px; margin-bottom: 10px; }
  .f-pill {
    flex: 1;
    border: 1px solid rgba(255, 255, 255, 0.1);
    background: rgba(18, 23, 35, 0.85);
    color: #94a3b8;
    font-size: 10px;
    font-weight: 900;
    padding: 6px;
    border-radius: 9px;
    cursor: pointer;
  }
  .f-pill.active { border-color: #fbbf24; color: #fbbf24; background: rgba(251, 191, 36, 0.12); }

  .panel {
    background: rgba(18, 23, 35, 0.9);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 18px;
    padding: 12px;
    margin-bottom: 12px;
  }
  .gifts-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
  .gift-card {
    background: #141a26;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 14px;
    padding: 8px 5px;
    text-align: center;
    cursor: pointer;
    transition: 0.15s;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: space-between;
    position: relative;
  }
  .gift-card.nft-border {
    border-color: rgba(168, 85, 247, 0.35);
    background: radial-gradient(circle at 50% 20%, rgba(168, 85, 247, 0.14), #141a26);
  }
  .gift-card.selected { border-color: #38bdf8; background: rgba(56, 189, 248, 0.14); }
  .gift-card.selected-target { border-color: #22c55e; background: rgba(34, 197, 94, 0.14); }
  .gift-card.invalid-target { opacity: 0.42; }
  .nft-tag {
    position: absolute;
    top: 4px;
    right: 4px;
    background: linear-gradient(135deg, #9333ea, #4f46e5);
    color: #fff;
    font-size: 7px;
    font-weight: 900;
    padding: 2px 5px;
    border-radius: 5px;
  }
  .gift-card img.cutout-img { width: 50px; height: 50px; margin-bottom: 4px; }
  .card-emoji { font-size: 36px; line-height: 1.15; margin-bottom: 4px; filter: drop-shadow(0 6px 10px rgba(0, 0, 0, 0.55)); }
  .gift-card .g-name { font-size: 9px; font-weight: 900; text-transform: uppercase; line-height: 1.15; margin-bottom: 4px; }
  .gift-card .g-price {
    font-size: 10px;
    font-weight: 900;
    color: #fbbf24;
    background: rgba(251, 191, 36, 0.1);
    border: 1px solid rgba(251, 191, 36, 0.22);
    padding: 2px 7px;
    border-radius: 6px;
  }
  .mini-actions { width: 100%; display: flex; flex-direction: column; gap: 4px; margin-top: 6px; }
  .act-btn {
    width: 100%;
    border: none;
    border-radius: 7px;
    padding: 5px 2px;
    font-size: 9px;
    font-weight: 900;
    cursor: pointer;
    color: #fff;
  }
  .act-upgrade { background: linear-gradient(135deg, #22c55e, #16a34a); }
  .act-sell { background: rgba(245, 158, 11, 0.2); border: 1px solid rgba(245, 158, 11, 0.4); color: #fcd34d; }
  .act-withdraw { background: rgba(56, 189, 248, 0.18); border: 1px solid rgba(56, 189, 248, 0.4); color: #7dd3fc; }
  .buy-mini-btn {
    margin-top: 5px;
    width: 100%;
    border: none;
    border-radius: 7px;
    padding: 5px 0;
    background: #2563eb;
    color: #fff;
    font-size: 9px;
    font-weight: 900;
    cursor: pointer;
  }

  .prof-header-card { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }
  .prof-avatar {
    width: 58px;
    height: 58px;
    border-radius: 50%;
    background: linear-gradient(135deg, #38bdf8, #2563eb);
    border: 2px solid rgba(125, 211, 252, 0.6);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 22px;
    font-weight: 900;
    overflow: hidden;
    flex-shrink: 0;
  }
  .prof-avatar img { width: 100%; height: 100%; object-fit: cover; }
  .stats-two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 10px; }
  .stat-tile {
    background: #141a26;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 14px;
    padding: 10px;
    text-align: center;
  }
  .stat-tile .lbl { font-size: 10px; font-weight: 800; color: #94a3b8; text-transform: uppercase; }
  .stat-tile .val { font-size: 18px; font-weight: 900; color: #fbbf24; margin-top: 3px; }
  .stat-tile .val.cyan { color: #38bdf8; }

  .req-banner {
    background: #141a26;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 12px;
    padding: 9px 11px;
    font-size: 11px;
    color: #cbd5e1;
    margin-bottom: 10px;
    line-height: 1.45;
  }
  .req-banner b { color: #fff; }

  .promo-row { display: flex; gap: 6px; margin-top: 8px; }
  .clean-input {
    width: 100%;
    background: #0c1018;
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 10px;
    padding: 9px 11px;
    color: #fff;
    font-size: 12px;
    font-weight: 800;
    outline: none;
    user-select: text;
  }
  .promo-btn {
    background: linear-gradient(135deg, #22c55e, #16a34a);
    border: none;
    border-radius: 10px;
    padding: 0 14px;
    color: #fff;
    font-size: 11px;
    font-weight: 900;
    cursor: pointer;
    flex-shrink: 0;
  }

  .ref-box {
    background: #141a26;
    border: 1px dashed rgba(148, 163, 184, 0.35);
    border-radius: 12px;
    padding: 8px 10px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    margin-top: 8px;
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
  .ref-btns { display: flex; gap: 5px; flex-shrink: 0; }
  .copy-btn {
    background: #2563eb;
    border: none;
    border-radius: 8px;
    padding: 6px 9px;
    color: #fff;
    font-size: 10px;
    font-weight: 900;
    cursor: pointer;
    flex-shrink: 0;
  }
  .invite-btn {
    background: #16a34a;
    border: none;
    border-radius: 8px;
    padding: 6px 9px;
    color: #fff;
    font-size: 10px;
    font-weight: 900;
    cursor: pointer;
    flex-shrink: 0;
  }

  .daily-drum-wrap {
    position: relative;
    width: 100%;
    height: 92px;
    background: #0c1018;
    border: 1px solid rgba(251, 191, 36, 0.28);
    border-radius: 14px;
    overflow: hidden;
    margin: 10px 0;
  }
  .drum-pin-top {
    position: absolute;
    top: 0;
    left: 50%;
    transform: translateX(-50%);
    border-left: 7px solid transparent;
    border-right: 7px solid transparent;
    border-top: 9px solid #fbbf24;
    z-index: 10;
  }
  .drum-pin-bot {
    position: absolute;
    bottom: 0;
    left: 50%;
    transform: translateX(-50%);
    border-left: 7px solid transparent;
    border-right: 7px solid transparent;
    border-bottom: 9px solid #fbbf24;
    z-index: 10;
  }
  .daily-tape { display: flex; align-items: center; height: 100%; will-change: transform; }
  .drum-slot {
    width: 84px;
    height: 76px;
    margin: 0 4px;
    border-radius: 12px;
    flex-shrink: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    border: 1px solid rgba(255, 255, 255, 0.1);
    background: #141a26;
  }
  .drum-slot.star-win { background: rgba(251, 191, 36, 0.12); border-color: rgba(251, 191, 36, 0.42); }
  .drum-slot img.cutout-img { width: 44px; height: 44px; }
  .drum-slot .star-num { font-size: 17px; font-weight: 900; color: #fbbf24; }
  .drum-slot .sub-txt { font-size: 8px; font-weight: 900; color: #cbd5e1; margin-top: 2px; }

  .topup-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-top: 8px; }
  .topup-item {
    background: rgba(37, 99, 235, 0.16);
    border: 1px solid rgba(56, 189, 248, 0.3);
    border-radius: 10px;
    padding: 9px 4px;
    text-align: center;
    font-size: 11px;
    font-weight: 900;
    color: #fbbf24;
    cursor: pointer;
  }

  .modal-backdrop {
    position: fixed;
    inset: 0;
    background: rgba(5, 8, 14, 0.82);
    backdrop-filter: blur(4px);
    z-index: 150;
    display: none;
    align-items: center;
    justify-content: center;
    padding: 16px;
  }
  .modal-backdrop.open { display: flex; }
  .modal-card {
    width: 100%;
    max-width: 360px;
    background: #121723;
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 18px;
    padding: 16px;
    box-shadow: 0 12px 36px rgba(0, 0, 0, 0.65);
  }
  .modal-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
  .modal-close {
    background: rgba(255, 255, 255, 0.08);
    border: none;
    color: #cbd5e1;
    width: 26px;
    height: 26px;
    border-radius: 8px;
    font-size: 14px;
    font-weight: 900;
    cursor: pointer;
  }
  .custom-pay-row { display: flex; gap: 6px; margin-top: 10px; }

  .toast {
    position: fixed;
    top: 14px;
    left: 50%;
    transform: translateX(-50%);
    background: #141a26;
    border: 1px solid #22c55e;
    color: #fff;
    padding: 9px 16px;
    border-radius: 12px;
    font-size: 12px;
    font-weight: 800;
    z-index: 200;
    display: none;
    max-width: 92vw;
    text-align: center;
  }
</style>
</head>
<body>

<div class="snow-layer" id="snowLayer"></div>
<div class="toast" id="toast"></div>

<div class="modal-backdrop" id="topupModal" onclick="if(event.target===this)closeTopupModal()">
  <div class="modal-card">
    <div class="modal-head">
      <span style="font-size:14px;font-weight:900;">⭐️ Пополнение баланса</span>
      <button class="modal-close" onclick="closeTopupModal()">✕</button>
    </div>
    <div style="font-size:11px;color:#94a3b8;">
      Выбери количество звёзд или введи своё число:
    </div>
    <div class="topup-grid">
      <div class="topup-item" onclick="buyStars(25)">+25 ⭐️</div>
      <div class="topup-item" onclick="buyStars(50)">+50 ⭐️</div>
      <div class="topup-item" onclick="buyStars(150)">+150 ⭐️</div>
      <div class="topup-item" onclick="buyStars(500)">+500 ⭐️</div>
    </div>
    <div style="margin-top:10px;">
      <input type="text" class="clean-input" id="topupPromoInput" placeholder="Промокод при пополнении (например: V1P → +5%)">
    </div>
    <div class="custom-pay-row">
      <input type="number" min="1" max="100000" class="clean-input" id="customTopupInput" placeholder="Своё число (например: 30)">
      <button class="promo-btn" onclick="buyCustomStars()">ОПЛАТИТЬ</button>
    </div>
  </div>
</div>

<div class="app-wrap">
  <div class="top-bar">
    <div class="logo" onclick="showMainView()">❄️ UPGRADER<span>GIFT</span></div>
    <div class="top-right">
      <button class="profile-btn" id="topProfBtn" onclick="toggleProfileView()">👤 Профиль</button>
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
      <div class="scale-label scale-top">100%</div>
      <div class="scale-label scale-left">50%</div>
      <div class="scale-label scale-right">50%</div>
      <div class="wheel-backdrop-disc"></div>
      <div class="wheel-ring" id="wheelRing"></div>
      <div class="arrow-rotor" id="arrowRotor">
        <div class="bottom-pointer"></div>
      </div>
      <div class="wheel-inner">
        <div style="font-size:26px;font-weight:900;color:#22c55e;" id="chanceText">0.00%</div>
        <div style="font-size:10px;color:#94a3b8;font-weight:800;margin-top:2px;" id="multText">ВЫБЕРИ ПРЕДМЕТ</div>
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
      <div class="preset-hint" id="presetHint">Зелёная полоска внизу = залёт · Нажми x2–x8 или %</div>
    </div>

    <button class="btn-upgrade" id="upgBtn" onclick="runUpgrade()" disabled>⚡ ВЫБЕРИ ПРЕДМЕТ И ЦЕЛЬ</button>

    <div class="tabs-bar">
      <button class="tab-btn active" id="tab-inv" onclick="switchTab('inv')">🎒 Инвентарь (<span id="invBadge">0</span>)</button>
      <button class="tab-btn" id="tab-target" onclick="switchTab('target')">🎯 Цель</button>
      <button class="tab-btn" id="tab-shop" onclick="switchTab('shop')">🛒 Магазин</button>
    </div>

    <div class="filter-pills" id="subFilterBar" style="display:none;">
      <button class="f-pill active" id="flt-all" onclick="setSubFilter('all')">ВСЕ</button>
      <button class="f-pill" id="flt-std" onclick="setSubFilter('std')">🎁 ОБЫЧНЫЕ (15–100 ⭐️)</button>
      <button class="f-pill" id="flt-nft" onclick="setSubFilter('nft')">💎 NFT ПОДАРКИ</button>
    </div>

    <div class="panel">
      <div class="gifts-grid" id="mainGrid"></div>
    </div>
  </div>

  <div id="profileScreen" style="display:none;">
    <button onclick="showMainView()" style="background:#141a26;border:1px solid rgba(255,255,255,0.12);color:#fff;padding:7px 14px;border-radius:10px;font-size:11px;font-weight:900;cursor:pointer;margin-bottom:10px;">← НАЗАД К АПГРЕЙДЕРУ</button>

    <div class="panel">
      <div class="prof-header-card">
        <div class="prof-avatar" id="profAvatarBox">🐺</div>
        <div>
          <div style="font-size:17px;font-weight:900;" id="profFullName">Игрок</div>
          <div style="font-size:12px;color:#38bdf8;font-weight:800;" id="profUsername">@player</div>
          <div style="font-size:10px;color:#94a3b8;margin-top:2px;">ID: <span id="profIdText">0</span></div>
        </div>
      </div>

      <div class="stats-two-col">
        <div class="stat-tile">
          <div class="lbl">Ваши звёзды</div>
          <div class="val"><span id="profStarsBig">0</span> ⭐️</div>
        </div>
        <div class="stat-tile">
          <div class="lbl">Приглашено друзей</div>
          <div class="val cyan"><span id="profRefsBig">0</span></div>
        </div>
      </div>

      <div class="req-banner" id="withdrawReqBanner">
        📤 <b>Для вывода подарка нужно:</b> пригласить <b>4 друзей</b> (с прокрученным фри-спином) и пополнить баланс на <b>25 ⭐️</b>.
      </div>

      <div style="font-size:11px;font-weight:900;color:#cbd5e1;margin-top:4px;">🎟 ВВЕСТИ ПРОМОКОД НА ЗВЁЗДЫ:</div>
      <div class="promo-row">
        <input type="text" class="clean-input" id="promoCodeInput" placeholder="Например: WINTER15">
        <button class="promo-btn" onclick="activatePromo()">АКТИВИРОВАТЬ</button>
      </div>

      <div style="font-size:11px;font-weight:900;color:#cbd5e1;margin-top:12px;">РЕФЕРАЛЬНАЯ ССЫЛКА (ЗАСЧИТЫВАЕТСЯ ПОСЛЕ ФРИ-СПИНА):</div>
      <div class="ref-box">
        <div class="ref-link-text" id="refLinkText">https://t.me/UpgraderGiftGame_bot?start=ref_0</div>
        <div class="ref-btns">
          <button class="copy-btn" onclick="copyRefLink()">КОПИРОВАТЬ</button>
          <button class="invite-btn" onclick="inviteFriend()">ПРИГЛАСИТЬ</button>
        </div>
      </div>

      <div style="font-size:11px;font-weight:900;color:#cbd5e1;margin-top:12px;">ПОПОЛНЕНО ЗВЁЗД: <span id="profDepBig">0</span> / 25 ⭐️</div>
      <div class="topup-grid">
        <div class="topup-item" onclick="buyStars(50)">+50 ⭐️</div>
        <div class="topup-item" onclick="buyStars(150)">+150 ⭐️</div>
        <div class="topup-item" onclick="buyStars(500)">+500 ⭐️</div>
        <div class="topup-item" onclick="buyStars(1500)">+1500 ⭐️</div>
      </div>
    </div>

    <div class="panel">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <span style="font-size:13px;font-weight:900;">🎡 ЕЖЕДНЕВНЫЙ БАРАБАН (ФРИ-СПИН)</span>
        <span style="font-size:10px;font-weight:900;color:#fbbf24;">РАЗ В 24 ЧАСА</span>
      </div>
      <div style="font-size:11px;color:#94a3b8;margin-top:3px;">
        Крути фри-спин и забирай от <b>1 ⭐️</b> до <b>8 ⭐️</b> каждый день!
      </div>

      <div class="daily-drum-wrap">
        <div class="drum-pin-top"></div>
        <div class="drum-pin-bot"></div>
        <div class="daily-tape" id="dailyTape"></div>
      </div>

      <button class="btn-upgrade" id="dailySpinBtn" style="margin-bottom:0;" onclick="spinDailyBonus()">🎁 КРУТИТЬ БАРАБАН</button>
    </div>

    <div class="panel">
      <div style="font-size:13px;font-weight:900;margin-bottom:10px;">🎒 ВАШ ИНВЕНТАРЬ (<span id="profInvCount">0</span>)</div>
      <div class="gifts-grid" id="profileInvGrid"></div>
    </div>
  </div>
</div>

<script>
const tg = window.Telegram.WebApp;
tg.ready();
tg.expand();

const tgUser = tg.initDataUnsafe?.user || { id: 999999, first_name: "Игрок", username: "" };
const refUrl = `https://t.me/UpgraderGiftGame_bot?start=ref_${tgUser.id}`;
const STORAGE_KEY = `upg_backup_${tgUser.id}`;

function initSnow() {
  const layer = document.getElementById("snowLayer");
  if (!layer) return;
  const flakesCount = 26;
  for (let i = 0; i < flakesCount; i++) {
    const flake = document.createElement("div");
    flake.className = "snowflake";
    const size = 2 + Math.random() * 3.5;
    flake.style.width = `${size}px`;
    flake.style.height = `${size}px`;
    flake.style.left = `${Math.random() * 100}%`;
    flake.style.opacity = `${0.25 + Math.random() * 0.55}`;
    flake.style.animationDuration = `${7 + Math.random() * 9}s`;
    flake.style.animationDelay = `${-Math.random() * 12}s`;
    layer.appendChild(flake);
  }
}

document.getElementById("profFullName").innerText = [tgUser.first_name, tgUser.last_name].filter(Boolean).join(" ") || "Игрок";
document.getElementById("profUsername").innerText = tgUser.username ? `@${tgUser.username}` : "Без юзернейма";
document.getElementById("profIdText").innerText = tgUser.id;
document.getElementById("refLinkText").innerText = refUrl;

if (tgUser.photo_url) {
  document.getElementById("profAvatarBox").innerHTML = `<img src="${tgUser.photo_url}">`;
} else if (tgUser.first_name) {
  document.getElementById("profAvatarBox").innerText = tgUser.first_name[0].toUpperCase();
}

function giftImg(slug) {
  return `https://fragments.tools/gifts/${slug}/thumb.webp`;
}

const STANDARD_GIFTS = [
  { id: "heart_15", name: "СЕРДЕЧКО", price: 15, isNft: false, emoji: "❤️", img: "" },
  { id: "bear_15", name: "МИШКА", price: 15, isNft: false, emoji: "🧸", img: "" },
  { id: "box_25", name: "ПОДАРОК", price: 25, isNft: false, emoji: "🎁", img: "" },
  { id: "rose_25", name: "РОЗА", price: 25, isNft: false, emoji: "🌹", img: "" },
  { id: "cake_50", name: "ТОРТИК", price: 50, isNft: false, emoji: "🎂", img: "" },
  { id: "bouquet_50", name: "БУКЕТ ЦВЕТОВ", price: 50, isNft: false, emoji: "💐", img: "" },
  { id: "rocket_50", name: "РАКЕТА", price: 50, isNft: false, emoji: "🚀", img: "" },
  { id: "champagne_50", name: "ШАМПАНСКОЕ", price: 50, isNft: false, emoji: "🍾", img: "" },
  { id: "trophy_100", name: "КУБОК", price: 100, isNft: false, emoji: "🏆", img: "" },
  { id: "ring_100", name: "КОЛЬЦО", price: 100, isNft: false, emoji: "💍", img: "" },
  { id: "diamond_100", name: "БРИЛЛИАНТ", price: 100, isNft: false, emoji: "💎", img: "" }
];

const NFT_GIFTS = [
  { id: "bdaycandle", name: "B-DAY CANDLE", price: 1500, isNft: true, emoji: "🕯️", img: giftImg("bdaycandle") },
  { id: "lolpop", name: "LOL POP", price: 1800, isNft: true, emoji: "🍭", img: giftImg("lolpop") },
  { id: "homemadecake", name: "HOMEMADE CAKE", price: 2200, isNft: true, emoji: "🧁", img: giftImg("homemadecake") },
  { id: "chillflame", name: "CHILL FLAME", price: 2800, isNft: true, emoji: "🔥", img: giftImg("chillflame") },
  { id: "hexpot", name: "HEX POT", price: 3500, isNft: true, emoji: "🧪", img: giftImg("hexpot") },
  { id: "candy_cane", name: "CANDY CANE", price: 4200, isNft: true, emoji: "🍬", img: giftImg("candycane") },
  { id: "santa_hat", name: "SANTA HAT", price: 4800, isNft: true, emoji: "🎅", img: giftImg("santahat") },
  { id: "jack_in_box", name: "JACK IN BOX", price: 5500, isNft: true, emoji: "🃏", img: giftImg("jackinthebox") },
  { id: "trappedheart", name: "TRAPPED HEART", price: 6500, isNft: true, emoji: "💘", img: giftImg("trappedheart") },
  { id: "jester_hat", name: "JESTER HAT", price: 7800, isNft: true, emoji: "🎩", img: giftImg("jesterhat") },
  { id: "electricskull", name: "ELECTRIC SKULL", price: 9500, isNft: true, emoji: "💀", img: giftImg("electricskull") },
  { id: "light_sword", name: "LIGHT SWORD", price: 12500, isNft: true, emoji: "⚔️", img: giftImg("lightsword") },
  { id: "kissedfrog", name: "KISSED FROG", price: 16000, isNft: true, emoji: "🐸", img: giftImg("kissedfrog") },
  { id: "snoop_dogg", name: "SNOOP DOGG", price: 20000, isNft: true, emoji: "🐶", img: giftImg("snoopdogg") },
  { id: "iongem", name: "ION GEM", price: 24000, isNft: true, emoji: "🔮", img: giftImg("iongem") },
  { id: "scaredcat", name: "SCARED CAT", price: 38000, isNft: true, emoji: "🐈‍⬛", img: giftImg("scaredcat") },
  { id: "preciouspeach", name: "PRECIOUS PEACH", price: 55000, isNft: true, emoji: "🍑", img: giftImg("preciouspeach") },
  { id: "durovscap", name: "DUROV'S CAP", price: 70000, isNft: true, emoji: "🧢", img: giftImg("durovscap") },
  { id: "plushpepe", name: "PLUSH PEPE", price: 95000, isNft: true, emoji: "🐸", img: giftImg("plushpepe") }
];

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
  stars: 0,
  depositedStars: 0,
  inventory: [],
  referrals: 0,
  dailyCd: 0,
  lastDailySpin: 0,
  selectedInvIdx: 0,
  selectedTargetId: "cake_50",
  activePresetKey: null,
  presetImpossible: false,
  activeTab: "inv",
  subFilter: "all",
  spinning: false,
  upgradingLock: false,
  dailySpinning: false,
  inProfile: false,
  currentRotorDeg: 0
};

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
  window._t = setTimeout(() => { t.style.display = "none"; }, 3100);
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

function saveLocalBackup() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
      stars: state.stars,
      depositedStars: state.depositedStars,
      referrals: state.referrals,
      lastDailySpin: state.lastDailySpin || 0,
      inventory: state.inventory
    }));
  } catch (e) {}
}

function loadLocalBackup() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    return JSON.parse(raw);
  } catch (e) {
    return null;
  }
}

async function loadState() {
  try {
    const uname = encodeURIComponent(tgUser.username || "");
    const r = await fetch(`/api/state?user_id=${tgUser.id}&username=${uname}`);
    const d = await r.json();
    const backup = loadLocalBackup();
    const nowSec = Math.floor(Date.now() / 1000);

    if (d.is_new && backup && (backup.stars > 0 || (backup.inventory && backup.inventory.length > 0) || backup.referrals > 0 || backup.lastDailySpin > 0)) {
      state.stars = backup.stars || 0;
      state.depositedStars = backup.depositedStars || 0;
      state.referrals = backup.referrals || 0;
      state.lastDailySpin = backup.lastDailySpin || 0;
      state.inventory = backup.inventory || [];
      state.dailyCd = state.lastDailySpin ? Math.max(0, 86400 - (nowSec - state.lastDailySpin)) : 0;
      await saveState();
    } else {
      state.stars = d.stars || 0;
      state.depositedStars = Math.max(d.deposited_stars || 0, (backup && backup.depositedStars) || 0);
      state.referrals = Math.max(d.referrals || 0, (backup && backup.referrals) || 0);
      state.lastDailySpin = Math.max(d.last_daily_spin || 0, (backup && backup.lastDailySpin) || 0);
      state.dailyCd = state.lastDailySpin ? Math.max(0, 86400 - (nowSec - state.lastDailySpin)) : (d.daily_cd || 0);
      state.inventory = d.inventory || [];
      saveLocalBackup();
    }

    if (state.selectedInvIdx >= state.inventory.length) state.selectedInvIdx = 0;
    autoFixTargetIfNeeded();
    refreshAll();
  } catch (e) {
    const backup = loadLocalBackup();
    const nowSec = Math.floor(Date.now() / 1000);
    if (backup) {
      state.stars = backup.stars || 0;
      state.depositedStars = backup.depositedStars || 0;
      state.referrals = backup.referrals || 0;
      state.lastDailySpin = backup.lastDailySpin || 0;
      state.dailyCd = state.lastDailySpin ? Math.max(0, 86400 - (nowSec - state.lastDailySpin)) : 0;
      state.inventory = backup.inventory || [];
    }
    refreshAll();
  }
}

async function saveState(dailyUsed = false, addedDeposit = 0) {
  saveLocalBackup();
  try {
    const res = await fetch("/api/state", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: tgUser.id,
        stars: state.stars,
        inventory: state.inventory,
        daily_used: dailyUsed,
        added_deposit: addedDeposit
      })
    });
    const d = await res.json();
    if (typeof d.referrals === "number") state.referrals = Math.max(d.referrals, state.referrals || 0);
    if (typeof d.deposited_stars === "number") state.depositedStars = Math.max(d.deposited_stars, state.depositedStars || 0);
    if (typeof d.stars === "number") state.stars = d.stars;
    saveLocalBackup();
    updateSlotsAndWheel();
  } catch (e) {}
}

function calcChanceForPair(invPrice, targetPrice) {
  if (!invPrice || !targetPrice || targetPrice <= invPrice) return 0;
  let c = (invPrice / targetPrice) * 85;
  if (c > 80) c = 80;
  if (c < 1.2) c = 1.2;
  return c;
}

function findGiftForPreset(invPrice, preset) {
  const higher = ALL_GIFTS.filter(g => g.price > invPrice);
  if (!higher.length) return null;

  if (preset.type === "mult") {
    const desiredPrice = invPrice * preset.val;
    const candidates = higher.filter(g => g.price >= desiredPrice * 0.7 && g.price <= desiredPrice * 1.6);
    if (!candidates.length) return null;
    candidates.sort((a, b) => Math.abs(a.price - desiredPrice) - Math.abs(b.price - desiredPrice));
    return candidates[0];
  }

  if (preset.type === "chance") {
    const desiredChance = preset.val;
    const candidates = higher.filter(g => Math.abs(calcChanceForPair(invPrice, g.price) - desiredChance) <= 14);
    if (!candidates.length) return null;
    candidates.sort((a, b) => Math.abs(calcChanceForPair(invPrice, a.price) - desiredChance) - Math.abs(calcChanceForPair(invPrice, b.price) - desiredChance));
    return candidates[0];
  }

  return null;
}

function applyActivePresetToTarget() {
  state.presetImpossible = false;
  const hintEl = document.getElementById("presetHint");
  const invItem = getSelectedInvItem();

  PRESET_DEFS.forEach(p => {
    const btn = document.getElementById(`preset-${p.key}`);
    if (!btn) return;
    btn.classList.toggle("active", state.activePresetKey === p.key);
    btn.disabled = !invItem || !findGiftForPreset(invItem.price, p);
  });

  if (!state.activePresetKey) {
    if (hintEl) {
      hintEl.className = "preset-hint";
      hintEl.innerText = "Зелёная полоска внизу = залёт · Нажми x2–x8 или %";
    }
    return;
  }

  const preset = PRESET_DEFS.find(p => p.key === state.activePresetKey);
  if (!invItem || !preset) {
    state.presetImpossible = true;
    if (hintEl) {
      hintEl.className = "preset-hint warn";
      hintEl.innerText = "В таком режиме поставить нельзя";
    }
    return;
  }

  const matchedGift = findGiftForPreset(invItem.price, preset);
  if (!matchedGift) {
    state.presetImpossible = true;
    if (hintEl) {
      hintEl.className = "preset-hint warn";
      hintEl.innerText = `Для ${invItem.name} (${invItem.price} ⭐️) нет подарка в режиме ${preset.key.toUpperCase()} — поставить нельзя`;
    }
    return;
  }

  state.selectedTargetId = matchedGift.id;
  if (hintEl) {
    hintEl.className = "preset-hint";
    hintEl.innerText = `Выбрано в ${preset.key.toUpperCase()}: ${matchedGift.name} (${matchedGift.price} ⭐️)`;
  }
}

function selectPreset(type, val) {
  if (state.spinning || state.upgradingLock) return;
  const key = type === "mult" ? `x${val}` : `${val}`;
  const invItem = getSelectedInvItem();

  if (state.activePresetKey === key) {
    state.activePresetKey = null;
    state.presetImpossible = false;
    refreshAll();
    return;
  }

  state.activePresetKey = key;

  if (!invItem) {
    state.presetImpossible = true;
    refreshAll();
    notify("Сначала выбери подарок в инвентаре");
    return;
  }

  const preset = PRESET_DEFS.find(p => p.key === key);
  const matched = findGiftForPreset(invItem.price, preset);
  if (!matched) {
    state.presetImpossible = true;
    refreshAll();
    notify(`В режиме ${key.toUpperCase()} для этого подарка поставить нельзя`);
    return;
  }

  state.selectedTargetId = matched.id;
  state.presetImpossible = false;
  refreshAll();
}

function autoFixTargetIfNeeded() {
  const invItem = getSelectedInvItem();
  if (!invItem) return;

  if (state.activePresetKey) {
    applyActivePresetToTarget();
    return;
  }

  const targetItem = getSelectedTargetItem();
  if (!targetItem || targetItem.price <= invItem.price) {
    const nextHigher = ALL_GIFTS.find(g => g.price > invItem.price);
    if (nextHigher) state.selectedTargetId = nextHigher.id;
  }
}

function openProfileView() {
  state.inProfile = true;
  document.getElementById("mainScreen").style.display = "none";
  document.getElementById("profileScreen").style.display = "block";
  document.getElementById("topProfBtn").classList.add("active");
  buildDailyTape();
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
  notify("📋 Реферальная ссылка скопирована!");
}

function inviteFriend() {
  const shareLink = `https://t.me/share/url?url=${encodeURIComponent(refUrl)}&text=${encodeURIComponent("⚡ Залетай в UpgraderGift! Крути фри-спин и улучшай подарки до 95 000 ⭐️")}`;
  if (tg.openTelegramLink) {
    tg.openTelegramLink(shareLink);
  } else {
    window.open(shareLink, "_blank");
  }
}

async function activatePromo() {
  const input = document.getElementById("promoCodeInput");
  const code = (input.value || "").trim().toUpperCase();
  if (!code) {
    notify("Введи промокод!");
    return;
  }
  try {
    const res = await fetch("/api/promo", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: tgUser.id, code })
    });
    const d = await res.json();
    if (d.ok) {
      state.stars = d.stars;
      input.value = "";
      saveLocalBackup();
      refreshAll();
      notify(`🎉 Промокод активирован! +${d.reward} ⭐️`);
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
  return ALL_GIFTS.find(g => g.id === state.selectedTargetId) || STANDARD_GIFTS[4];
}

function updateWithdrawBanner() {
  const needRefs = Math.max(0, 4 - state.referrals);
  const needDep = Math.max(0, 25 - state.depositedStars);
  const banner = document.getElementById("withdrawReqBanner");
  if (!banner) return;
  if (needRefs === 0 && needDep === 0) {
    banner.innerHTML = `✅ <b>Условия вывода выполнены:</b> приглашено друзей: <b>${state.referrals}</b>, пополнено <b>${state.depositedStars}/25 ⭐️</b>. Бот выдаст обычный подарок сам.`;
  } else {
    const parts = [];
    if (needRefs > 0) parts.push(`пригласить ещё <b>${needRefs}</b> друг(а/ей) после фри-спина`);
    if (needDep > 0) parts.push(`пополнить баланс ещё на <b>${needDep} ⭐️</b>`);
    banner.innerHTML = `🔒 <b>Для вывода осталось:</b> ${parts.join(" и ")}.`;
  }
}

function renderBottomArc(chancePct) {
  const ring = document.getElementById("wheelRing");
  if (!ring || chancePct <= 0) {
    if (ring) {
      ring.style.background = "#1c2029";
      ring.classList.remove("has-zone");
    }
    return;
  }
  ring.classList.add("has-zone");
  const arcDeg = Math.min(356, Math.max(10, (chancePct / 100) * 360));
  const half = arcDeg / 2;
  const startA = (360 - half) % 360;
  const endA = half;

  if (startA > endA) {
    ring.style.background = `conic-gradient(from 0deg, #22c55e 0deg ${endA}deg, #16201c ${endA}deg ${startA}deg, #22c55e ${startA}deg 360deg)`;
  } else {
    ring.style.background = `conic-gradient(from ${startA}deg, #22c55e 0deg ${arcDeg}deg, #16201c ${arcDeg}deg 360deg)`;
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
  applyActivePresetToTarget();

  const dailyBtn = document.getElementById("dailySpinBtn");
  if (state.dailyCd > 0) {
    const hrs = Math.floor(state.dailyCd / 3600);
    const mins = Math.floor((state.dailyCd % 3600) / 60);
    dailyBtn.innerText = `⏳ ДОСТУПНО ЧЕРЕЗ ${hrs} Ч. ${mins} МИН.`;
    dailyBtn.disabled = true;
  } else if (!state.dailySpinning) {
    dailyBtn.innerText = "🎁 КРУТИТЬ БАРАБАН (1–8 ⭐️)";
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
    leftEl.innerHTML = `<div style="font-size:11px;color:#94a3b8;font-weight:800;">Инвентарь пуст.<br>Купи подарок в Магазине!</div>`;
  }

  const rightEl = document.getElementById("rightSlot");
  if (state.presetImpossible && invItem) {
    rightEl.innerHTML = `<div style="font-size:11px;color:#f87171;font-weight:800;">Нет в таком<br>режиме</div>`;
  } else {
    rightEl.innerHTML = `
      ${renderMedia(targetItem, true)}
      <div class="s-title">${targetItem.name}</div>
      <div class="s-price">${targetItem.price} ⭐️</div>
    `;
  }

  if (!invItem) {
    document.getElementById("chanceText").innerText = "0.00%";
    document.getElementById("multText").innerText = "НЕТ ПОДАРКА";
    renderBottomArc(0);
    upgBtn.disabled = true;
    upgBtn.innerText = "⚡ КУПИ ПОДАРОК В МАГАЗИНЕ";
    return 0;
  }

  if (state.presetImpossible) {
    document.getElementById("chanceText").innerText = "0.00%";
    document.getElementById("multText").innerText = "НЕДОСТУПНО";
    renderBottomArc(0);
    upgBtn.disabled = true;
    upgBtn.innerText = "🚫 В ТАКОМ РЕЖИМЕ НЕЛЬЗЯ ПОСТАВИТЬ";
    return 0;
  }

  if (targetItem.price <= invItem.price) {
    document.getElementById("chanceText").innerText = "0.00%";
    document.getElementById("multText").innerText = "НУЖНА ЦЕЛЬ ДОРОЖЕ";
    renderBottomArc(0);
    upgBtn.disabled = true;
    upgBtn.innerText = "🚫 ВЫБЕРИ ЦЕЛЬ ДОРОЖЕ";
    return 0;
  }

  const displayChance = calcChanceForPair(invItem.price, targetItem.price);
  const mult = (targetItem.price / invItem.price).toFixed(2);
  document.getElementById("chanceText").innerText = displayChance.toFixed(2) + "%";
  document.getElementById("multText").innerText = `зелёная зона = залёт · x${mult}`;

  renderBottomArc(displayChance);

  upgBtn.disabled = false;
  upgBtn.innerText = "⚡ УЛУЧШИТЬ ПОДАРОК";
  return displayChance;
}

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
        <div style="grid-column:span 3;text-align:center;padding:18px 8px;">
          <div style="font-size:12px;color:#94a3b8;margin-bottom:10px;">У тебя пока нет подарков в инвентаре</div>
          <button class="buy-mini-btn" style="padding:10px;font-size:11px;" onclick="switchTab('shop')">ПЕРЕЙТИ В МАГАЗИН 🛒</button>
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
      const tooCheap = invItem && g.price <= invItem.price;
      return `
        <div class="gift-card ${g.isNft ? 'nft-border' : ''} ${g.id === state.selectedTargetId && !state.presetImpossible ? 'selected-target' : ''} ${tooCheap ? 'invalid-target' : ''}" onclick="selectTarget('${g.id}')">
          ${g.isNft ? '<div class="nft-tag">NFT</div>' : ''}
          ${renderMedia(g)}
          <div class="g-name">${g.name}</div>
          <div class="g-price">${g.price} ⭐️</div>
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
        <div class="g-price">${g.price} ⭐️</div>
        <button class="buy-mini-btn">КУПИТЬ</button>
      </div>
    `).join("");
  }

  const profGrid = document.getElementById("profileInvGrid");
  if (!state.inventory.length) {
    profGrid.innerHTML = `<div style="grid-column:span 3;text-align:center;font-size:12px;color:#94a3b8;padding:12px;">Инвентарь пуст</div>`;
  } else {
    profGrid.innerHTML = state.inventory.map((item, idx) => `
      <div class="gift-card ${item.isNft ? 'nft-border' : ''}">
        ${item.isNft ? '<div class="nft-tag">NFT</div>' : ''}
        ${renderMedia(item)}
        <div class="g-name">${item.name}</div>
        <div class="g-price">${item.price} ⭐️</div>
        <div class="mini-actions">
          <button class="act-btn act-upgrade" onclick="upgradeFromProfile(${idx})">⚡ Улучшить</button>
          <button class="act-btn act-sell" onclick="sellGift(${idx})">💰 Продать</button>
          <button class="act-btn act-withdraw" onclick="withdrawGift(${idx})">📤 Вывести</button>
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
  if (state.spinning || state.upgradingLock) return;
  state.selectedInvIdx = idx;
  state.activeTab = "inv";
  autoFixTargetIfNeeded();
  showMainView();
  notify("Подарок выбран для апгрейда!");
}

async function withdrawGift(idx) {
  if (state.spinning || state.upgradingLock) return;
  const item = state.inventory[idx];
  if (!item) return;

  const needRefs = Math.max(0, 4 - state.referrals);
  const needDep = Math.max(0, 25 - state.depositedStars);
  if (needRefs > 0 || needDep > 0) {
    const msgs = [];
    if (needRefs > 0) msgs.push(`пригласи ещё ${needRefs} друг(а/ей) после фри-спина`);
    if (needDep > 0) msgs.push(`пополни баланс ещё на ${needDep} ⭐️`);
    notify(`🔒 Для вывода нужно: ${msgs.join(" и ")}`);
    return;
  }

  state.upgradingLock = true;
  try {
    const res = await fetch("/api/withdraw", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: tgUser.id,
        username: tgUser.username || tgUser.first_name || "Игрок",
        inv_idx: idx,
        gift_name: item.name,
        gift_price: item.price,
        gift_emoji: item.emoji || "🎁"
      })
    });
    const d = await res.json();
    if (!d.ok) {
      notify(d.error || "На боте нет звёзд для выдачи подарка");
      return;
    }
    if (Array.isArray(d.inventory)) {
      state.inventory = d.inventory;
    } else {
      state.inventory.splice(idx, 1);
    }
    if (state.selectedInvIdx >= state.inventory.length) state.selectedInvIdx = 0;
    autoFixTargetIfNeeded();
    saveLocalBackup();
    refreshAll();
    notify(`✅ Бот отправил обычный подарок ${item.name} тебе в Telegram!`);
  } catch (e) {
    notify("Ошибка при отправке подарка");
  } finally {
    state.upgradingLock = false;
  }
}

function selectInv(idx) {
  if (state.spinning || state.upgradingLock) return;
  state.selectedInvIdx = idx;
  autoFixTargetIfNeeded();
  refreshAll();
}

function selectTarget(id) {
  if (state.spinning || state.upgradingLock) return;
  const invItem = getSelectedInvItem();
  const target = ALL_GIFTS.find(g => g.id === id);
  if (!target) return;

  if (invItem && target.price <= invItem.price) {
    notify("Нельзя выбрать одинаковый или более дешёвый подарок!");
    return;
  }

  state.activePresetKey = null;
  state.presetImpossible = false;
  state.selectedTargetId = id;
  refreshAll();
}

function buyGift(id) {
  if (state.spinning || state.upgradingLock) return;
  const gift = ALL_GIFTS.find(g => g.id === id);
  if (!gift) return;
  if (state.stars < gift.price) {
    notify("Недостаточно ⭐️! Нажми + чтобы пополнить");
    return;
  }
  state.stars = Math.round((state.stars - gift.price) * 100) / 100;
  state.inventory.unshift({ ...gift });
  state.selectedInvIdx = 0;
  autoFixTargetIfNeeded();
  notify(`Куплен ${gift.name} за ${gift.price} ⭐️!`);
  refreshAll();
  saveState();
}

function sellGift(idx) {
  if (state.spinning || state.upgradingLock) return;
  const item = state.inventory[idx];
  if (!item) return;
  state.inventory.splice(idx, 1);
  state.stars = Math.round((state.stars + item.price) * 100) / 100;
  if (state.selectedInvIdx >= state.inventory.length) state.selectedInvIdx = 0;
  autoFixTargetIfNeeded();
  notify(`Продано: +${item.price} ⭐️`);
  refreshAll();
  saveState();
}

async function runUpgrade() {
  if (state.spinning || state.upgradingLock || state.presetImpossible) return;
  const invItem = getSelectedInvItem();
  const targetItem = getSelectedTargetItem();

  if (!invItem) {
    notify("Сначала купи подарок в Магазине!");
    switchTab("shop");
    return;
  }
  if (!targetItem || targetItem.price <= invItem.price) {
    notify("Нельзя крутить одинаковый или дешёвый подарок!");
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
  upgBtn.innerText = "🎯 ПРОКРУТ...";

  let isWin = false;
  let serverInv = null;
  try {
    const res = await fetch("/api/upgrade", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: tgUser.id,
        inv_idx: state.selectedInvIdx,
        target_id: targetItem.id,
        target_name: targetItem.name,
        target_price: targetItem.price,
        target_is_nft: !!targetItem.isNft,
        target_emoji: targetItem.emoji || "",
        target_img: targetItem.img || "",
        display_chance: displayChance
      })
    });
    const d = await res.json();
    isWin = !!d.win;
    if (Array.isArray(d.inventory)) serverInv = d.inventory;
  } catch (e) {
    isWin = false;
  }

  const winHalfDeg = Math.min(175, Math.max(6, ((displayChance / 100) * 360) / 2));
  const stopAngle = isWin
    ? ((360 - winHalfDeg * 0.7 + Math.random() * (winHalfDeg * 1.4)) % 360)
    : (winHalfDeg + 14 + Math.random() * Math.max(10, 360 - winHalfDeg * 2 - 28));

  const rotor = document.getElementById("arrowRotor");
  const startDeg = state.currentRotorDeg % 360;
  rotor.style.transition = "none";
  rotor.style.transform = `rotate(${startDeg}deg)`;
  void rotor.offsetWidth;

  const deltaDeg = 360 * 7 + ((stopAngle - startDeg + 360) % 360);
  const targetDeg = startDeg + deltaDeg;

  rotor.style.transition = "transform 5.2s cubic-bezier(0.08, 0.88, 0.14, 1)";
  rotor.style.transform = `rotate(${targetDeg}deg)`;

  setTimeout(() => {
    rotor.style.transition = "transform 0.55s cubic-bezier(0.22, 1, 0.36, 1)";
    rotor.style.transform = `rotate(${targetDeg + (isWin ? 4 : -4)}deg)`;

    setTimeout(() => {
      rotor.style.transition = "transform 0.35s ease-out";
      rotor.style.transform = "rotate(0deg)";
      state.currentRotorDeg = 0;

      setTimeout(() => {
        state.spinning = false;
        state.upgradingLock = false;
        state._lockedChance = 0;

        if (serverInv) {
          state.inventory = serverInv;
        } else {
          state.inventory.splice(state.selectedInvIdx, 1);
          if (isWin) state.inventory.unshift({ ...targetItem });
        }
        state.selectedInvIdx = 0;
        autoFixTargetIfNeeded();
        saveLocalBackup();

        if (isWin) {
          notify(`🎉 ЗАЛЁТ! Выигран ${targetItem.name} (${targetItem.price} ⭐️)!`);
        } else {
          notify("💥 Мимо зелёной полоски! Подарок сгорел");
        }
        refreshAll();
      }, 360);
    }, 560);
  }, 5250);
}

const STAR_PRIZES = [1, 2, 4, 8];

function buildDailyTape(forcedStar = null) {
  const tape = document.getElementById("dailyTape");
  tape.style.transition = "none";
  tape.style.transform = "translateX(0px)";

  let html = "";
  for (let i = 0; i < 42; i++) {
    if (i === 34 && forcedStar !== null) {
      html += `
        <div class="drum-slot star-win">
          <div class="star-num">+${forcedStar} ⭐️</div>
          <div class="sub-txt">БОНУС</div>
        </div>
      `;
    } else if (i % 2 === 0) {
      const g = NFT_GIFTS[Math.floor(Math.random() * NFT_GIFTS.length)];
      html += `
        <div class="drum-slot">
          ${renderMedia(g, false)}
          <div class="sub-txt">${g.name}</div>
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
}

function spinDailyBonus() {
  if (state.dailySpinning) return;
  if (state.dailyCd > 0) {
    notify("Барабан доступен раз в 24 часа!");
    return;
  }

  const weightedPool = [1, 1, 1, 2, 2, 2, 4, 4, 8];
  const wonStars = weightedPool[Math.floor(Math.random() * weightedPool.length)];
  const nowSec = Math.floor(Date.now() / 1000);

  state.dailySpinning = true;
  state.lastDailySpin = nowSec;
  state.dailyCd = 86400;
  const btn = document.getElementById("dailySpinBtn");
  btn.disabled = true;
  btn.innerText = "🎡 КРУТИМ...";

  buildDailyTape(wonStars);

  const slotWidth = 92;
  const centerView = document.querySelector(".daily-drum-wrap").offsetWidth / 2;
  const offset = (34 * slotWidth) + (slotWidth / 2) - centerView + (Math.random() * 16 - 8);

  requestAnimationFrame(() => {
    const tape = document.getElementById("dailyTape");
    tape.style.transition = "transform 4.2s cubic-bezier(0.12, 0.85, 0.18, 1)";
    tape.style.transform = `translateX(-${offset}px)`;
  });

  setTimeout(() => {
    state.dailySpinning = false;
    state.stars = Math.round((state.stars + wonStars) * 100) / 100;
    refreshAll();
    saveState(true, 0);
    notify(`🎉 Выпало +${wonStars} ⭐️ в ежедневном барабане!`);
  }, 4400);
}

async function buyStars(amount) {
  try {
    const promoEl = document.getElementById("topupPromoInput");
    const promo = encodeURIComponent((promoEl ? promoEl.value : "").trim().toUpperCase());
    const r = await fetch(`/api/invoice?amount=${amount}&promo=${promo}`);
    const d = await r.json();
    const credited = typeof d.credited === "number" ? d.credited : amount;
    if (d.link && tg.openInvoice) {
      closeTopupModal();
      tg.openInvoice(d.link, (status) => {
        if (status === "paid") {
          state.stars = Math.round((state.stars + credited) * 100) / 100;
          state.depositedStars = Math.round((state.depositedStars + amount) * 100) / 100;
          refreshAll();
          saveState(false, amount);
          notify(`✅ Баланс пополнен на +${credited} ⭐️!`);
        }
      });
    } else {
      notify("Открой приложение внутри Telegram для оплаты");
    }
  } catch (e) {
    notify("Ошибка создания счёта");
  }
}

initSnow();
buildDailyTape();
loadState();
</script>
</body>
</html>
"""


async def handle_index(request):
    return web.Response(text=APP_HTML, content_type="text/html")


async def api_get_state(request):
    try:
        uid = int(request.query.get("user_id", 0))
    except ValueError:
        uid = 0
    uname = request.query.get("username", "")
    data = await get_user_data(uid, username=uname)
    return web.json_response(data)


async def api_set_state(request):
    body = await request.json()
    uid = int(body.get("user_id", 0))
    stars = round(float(body.get("stars", 0)), 2)
    inv = json.dumps(body.get("inventory", []))
    daily_used = bool(body.get("daily_used", False))
    added_deposit = round(max(0.0, float(body.get("added_deposit", 0) or 0)), 2)
    now_ts = int(time.time())

    await get_user_data(uid)

    if DATABASE_URL:
        pool = await get_pg_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE users
                SET stars = $1,
                    inventory = $2,
                    deposited_stars = ROUND((deposited_stars + $3)::numeric, 2)::double precision,
                    last_seen = $4
                WHERE user_id = $5
                """,
                stars,
                inv,
                added_deposit,
                now_ts,
                uid,
            )
            if daily_used:
                await conn.execute("UPDATE users SET last_daily_spin = $1 WHERE user_id = $2", now_ts, uid)
                ref_row = await conn.fetchrow("SELECT referrer_id, ref_counted FROM users WHERE user_id = $1", uid)
                if ref_row and ref_row["referrer_id"] is not None and int(ref_row["ref_counted"] or 0) == 0:
                    ref_uid = int(ref_row["referrer_id"])
                    await conn.execute("UPDATE users SET ref_counted = 1 WHERE user_id = $1", uid)
                    await conn.execute(
                        """
                        UPDATE users
                        SET referrals_count = referrals_count + 1,
                            stars = ROUND((stars + $1)::numeric, 2)::double precision
                        WHERE user_id = $2
                        """,
                        REF_SPIN_BONUS_STARS,
                        ref_uid,
                    )
    else:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                """
                UPDATE users
                SET stars = ?,
                    inventory = ?,
                    deposited_stars = ROUND(deposited_stars + ?, 2),
                    last_seen = ?
                WHERE user_id = ?
                """,
                (stars, inv, added_deposit, now_ts, uid),
            )
            if daily_used:
                await db.execute("UPDATE users SET last_daily_spin = ? WHERE user_id = ?", (now_ts, uid))
                cur = await db.execute("SELECT referrer_id, ref_counted FROM users WHERE user_id = ?", (uid,))
                ref_row = await cur.fetchone()
                if ref_row and ref_row[0] is not None and int(ref_row[1] or 0) == 0:
                    ref_uid = int(ref_row[0])
                    await db.execute("UPDATE users SET ref_counted = 1 WHERE user_id = ?", (uid,))
                    await db.execute(
                        """
                        UPDATE users
                        SET referrals_count = referrals_count + 1,
                            stars = ROUND(stars + ?, 2)
                        WHERE user_id = ?
                        """,
                        (REF_SPIN_BONUS_STARS, ref_uid),
                    )
            await db.commit()

    updated = await get_user_data(uid)
    return web.json_response({
        "ok": True,
        "stars": updated["stars"],
        "deposited_stars": updated["deposited_stars"],
        "referrals": updated["referrals"],
    })


async def api_upgrade(request):
    body = await request.json()
    uid = int(body.get("user_id", 0))
    inv_idx = int(body.get("inv_idx", 0))
    display_chance = float(body.get("display_chance", 0))
    target_is_nft = bool(body.get("target_is_nft", False))
    target_price = float(body.get("target_price", 0))

    target_item = {
        "id": body.get("target_id", ""),
        "name": body.get("target_name", ""),
        "price": target_price,
        "isNft": target_is_nft,
        "emoji": body.get("target_emoji", ""),
        "img": body.get("target_img", ""),
    }

    data = await get_user_data(uid)
    inv = data["inventory"]
    rig_mode = data["rig_mode"]

    if not (0 <= inv_idx < len(inv)):
        return web.json_response({"ok": False, "win": False, "inventory": inv})

    source_item = inv[inv_idx]
    if target_price <= float(source_item.get("price", 0)):
        return web.json_response({"ok": False, "win": False, "inventory": inv})

    inv.pop(inv_idx)

    if rig_mode == "lose0":
        is_win = False
    elif rig_mode == "win100":
        is_win = True
    else:
        effective_chance = display_chance
        if rig_mode == "boost35":
            effective_chance = min(95.0, display_chance + 35.0)
        elif rig_mode == "boost15":
            effective_chance = min(90.0, display_chance + 15.0)
        is_win = (random.random() * 100.0) < effective_chance

    if is_win:
        inv.insert(0, target_item)

    now_ts = int(time.time())
    if DATABASE_URL:
        pool = await get_pg_pool()
        async with pool.acquire() as conn:
            await conn.execute("UPDATE users SET inventory = $1, last_seen = $2 WHERE user_id = $3", json.dumps(inv), now_ts, uid)
    else:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE users SET inventory = ?, last_seen = ? WHERE user_id = ?", (json.dumps(inv), now_ts, uid))
            await db.commit()

    return web.json_response({"ok": True, "win": is_win, "inventory": inv})


async def api_promo(request):
    body = await request.json()
    uid = int(body.get("user_id", 0))
    code = str(body.get("code", "")).strip().upper()
    if uid <= 0 or not code:
        return web.json_response({"ok": False, "error": "Некорректный промокод"})

    await get_user_data(uid)
    now_ts = int(time.time())

    if DATABASE_URL:
        pool = await get_pg_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow("SELECT reward, max_uses, used_count FROM promocodes WHERE code = $1", code)
            if not row:
                return web.json_response({"ok": False, "error": "Такого промокода нет"})

            reward, max_uses, used_count = float(row["reward"]), int(row["max_uses"]), int(row["used_count"])
            if max_uses != -1 and used_count >= max_uses:
                return web.json_response({"ok": False, "error": "Лимит активаций исчерпан"})

            already = await conn.fetchval("SELECT 1 FROM promo_activations WHERE user_id = $1 AND code = $2", uid, code)
            if already:
                return web.json_response({"ok": False, "error": "Ты уже активировал этот код"})

            await conn.execute("INSERT INTO promo_activations (user_id, code) VALUES ($1, $2)", uid, code)
            await conn.execute("UPDATE promocodes SET used_count = used_count + 1 WHERE code = $1", code)
            await conn.execute(
                """
                UPDATE users
                SET stars = ROUND((stars + $1)::numeric, 2)::double precision, last_seen = $2
                WHERE user_id = $3
                """,
                reward,
                now_ts,
                uid,
            )
            new_stars_raw = await conn.fetchval("SELECT stars FROM users WHERE user_id = $1", uid)
            new_stars = round(float(new_stars_raw or 0), 2)
        return web.json_response({"ok": True, "reward": reward, "stars": new_stars})

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT reward, max_uses, used_count FROM promocodes WHERE code = ?", (code,))
        row = await cur.fetchone()
        if not row:
            return web.json_response({"ok": False, "error": "Такого промокода нет"})

        reward, max_uses, used_count = float(row[0]), int(row[1]), int(row[2])
        if max_uses != -1 and used_count >= max_uses:
            return web.json_response({"ok": False, "error": "Лимит активаций исчерпан"})

        cur2 = await db.execute("SELECT 1 FROM promo_activations WHERE user_id = ? AND code = ?", (uid, code))
        if await cur2.fetchone():
            return web.json_response({"ok": False, "error": "Ты уже активировал этот код"})

        await db.execute("INSERT INTO promo_activations (user_id, code) VALUES (?, ?)", (uid, code))
        await db.execute("UPDATE promocodes SET used_count = used_count + 1 WHERE code = ?", (code,))
        await db.execute("UPDATE users SET stars = ROUND(stars + ?, 2), last_seen = ? WHERE user_id = ?", (reward, now_ts, uid))
        await db.commit()

        cur3 = await db.execute("SELECT stars FROM users WHERE user_id = ?", (uid,))
        new_stars = round(float((await cur3.fetchone())[0]), 2)

    return web.json_response({"ok": True, "reward": reward, "stars": new_stars})


async def api_withdraw(request):
    body = await request.json()
    uid = int(body.get("user_id", 0))
    raw_uname = str(body.get("username", "")).strip().lstrip("@")
    user_label = f"@{raw_uname}" if raw_uname else f"ID {uid}"
    inv_idx = int(body.get("inv_idx", -1))

    data = await get_user_data(uid, username=raw_uname)
    inv = data["inventory"]
    refs = data["referrals"]
    dep = data["deposited_stars"]

    need_refs = max(0, WITHDRAW_MIN_REFERRALS - refs)
    need_dep = max(0.0, WITHDRAW_MIN_DEPOSIT - dep)
    if need_refs > 0 or need_dep > 0:
        parts = []
        if need_refs > 0:
            parts.append(f"пригласить ещё {need_refs} друг(а/ей) после фри-спина")
        if need_dep > 0:
            dep_str = int(need_dep) if need_dep.is_integer() else need_dep
            parts.append(f"пополнить баланс ещё на {dep_str} ⭐️")
        return web.json_response({
            "ok": False,
            "error": f"Для вывода нужно: {' и '.join(parts)}"
        })

    if not (0 <= inv_idx < len(inv)):
        return web.json_response({"ok": False, "error": "Подарок не найден в инвентаре"})

    item = inv[inv_idx]
    gname = item.get("name", "Подарок")
    gprice = int(round(float(item.get("price", 0))))

    if not REGULAR_GIFTS_BY_STARS:
        await refresh_telegram_gifts()

    gift_id = pick_regular_gift_id(gprice)
    if not gift_id or uid <= 0:
        if ADMIN_CHAT_ID:
            try:
                await bot.send_message(
                    chat_id=ADMIN_CHAT_ID,
                    text=(
                        f"⚠️ На боте нет звёзд или подходящего обычного подарка, "
                        f"и он не может выдать <b>{user_label}</b> подарок <b>{gname}</b> ({gprice} ⭐️)."
                    ),
                    parse_mode="HTML",
                )
            except Exception:
                pass
        return web.json_response({
            "ok": False,
            "error": "На боте нет звёзд для выдачи подарка"
        })

    try:
        await bot.send_gift(
            user_id=uid,
            gift_id=gift_id,
            text="🎁 Ваш обычный подарок из UpgraderGift!",
        )
    except Exception as e:
        logging.warning("Не удалось выдать подарок %s для %s: %s", gname, user_label, e)
        if ADMIN_CHAT_ID:
            try:
                await bot.send_message(
                    chat_id=ADMIN_CHAT_ID,
                    text=(
                        f"⚠️ На боте нет звёзд, и он не может выдать <b>{user_label}</b> "
                        f"подарок <b>{gname}</b> ({gprice} ⭐️).\n"
                        f"Причина: <code>{e}</code>"
                    ),
                    parse_mode="HTML",
                )
            except Exception:
                pass
        return web.json_response({
            "ok": False,
            "error": "На боте нет звёзд для выдачи подарка"
        })

    inv.pop(inv_idx)
    if DATABASE_URL:
        pool = await get_pg_pool()
        async with pool.acquire() as conn:
            await conn.execute("UPDATE users SET inventory = $1 WHERE user_id = $2", json.dumps(inv), uid)
    else:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE users SET inventory = ? WHERE user_id = ?", (json.dumps(inv), uid))
            await db.commit()

    try:
        await bot.send_message(
            chat_id=uid,
            text=f"🎁 Бот отправил вам обычный подарок за <b>{gname}</b> ({gprice} ⭐️)!",
            parse_mode="HTML",
        )
    except Exception:
        pass

    return web.json_response({"ok": True, "sent": True, "inventory": inv})


async def api_invoice(request):
    try:
        amount = int(request.query.get("amount", 100))
    except ValueError:
        amount = 100
    if amount < 1:
        amount = 1
    promo = str(request.query.get("promo", "")).strip().upper()
    bonus_pct = 5 if promo == "V1P" else 0
    credited = round(amount * (1.0 + bonus_pct / 100.0), 2)

    desc = f"Зачисление {fmt_num(credited)} звезд на баланс UpgraderGift"
    if bonus_pct > 0:
        desc += " (+5% по промокоду V1P)"

    link = await bot.create_invoice_link(
        title=f"Пополнение UpgraderGift: {fmt_num(credited)} ⭐️",
        description=desc,
        payload=f"upg_topup_{amount}_{bonus_pct}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label="Stars", amount=amount)],
    )
    return web.json_response({"link": link, "credited": credited, "bonus_pct": bonus_pct})


async def start_web():
    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/state", api_get_state)
    app.router.add_post("/api/state", api_set_state)
    app.router.add_post("/api/upgrade", api_upgrade)
    app.router.add_post("/api/promo", api_promo)
    app.router.add_post("/api/withdraw", api_withdraw)
    app.router.add_get("/api/invoice", api_invoice)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()


async def main():
    await init_db()
    await refresh_telegram_gifts()
    await start_web()
    asyncio.create_task(inactive_reminder_loop())
    try:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="❄️ Upgrader", web_app=WebAppInfo(url=WEBAPP_URL))
        )
    except Exception as e:
        logging.warning("Не удалось обновить MenuButton: %s", e)
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
