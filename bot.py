import asyncio
import base64
import json
import logging
import os
import random
import time
import aiohttp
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

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

BOT_TOKEN = os.getenv("BOT_TOKEN", "9046903041:AAEzqkR1iKykzHv0RP9YndcAiulX4sMzYC0").strip()
if not BOT_TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN в переменных окружения!")

BOT_USERNAME = os.getenv("BOT_USERNAME", "UpgraderGiftGame_bot").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "https://upgrader-gift-game.onrender.com").strip()
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "huylop").strip()
DB_PATH = os.getenv("DB_PATH", "upgrader.db").strip()

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
GITHUB_REPO = os.getenv("GITHUB_REPO", "lyxesoff/upgrader-gift-game").strip()
GITHUB_BRANCH = os.getenv("GITHUB_BRANCH", "main").strip()
GITHUB_DB_PATH = os.getenv("GITHUB_DB_PATH", "backups/upgrader.db").strip()

WITHDRAW_MIN_REFERRALS = 4
WITHDRAW_MIN_DEPOSIT = 25.0
REF_JOIN_BONUS_STARS = 0.0
REF_SPIN_BONUS_STARS = 15.0
EXTRA_CASE_REWARD_STARS = 10.0

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
ADMIN_CHAT_ID = int(os.getenv("ADMIN_ID", "0"))

DB_SYNC_LOCK = asyncio.Lock()
REGULAR_GIFTS_BY_STARS: dict[int, list[str]] = {}


def gift_img(slug: str) -> str:
    return f"https://fragments.tools/gifts/{slug}/thumb.webp"


STANDARD_GIFTS = [
    {"id": "heart_15", "name": "СЕРДЕЧКО", "price": 15, "isNft": False, "emoji": "❤️", "img": ""},
    {"id": "bear_15", "name": "МИШКА", "price": 15, "isNft": False, "emoji": "🧸", "img": ""},
    {"id": "box_25", "name": "ПОДАРОК", "price": 25, "isNft": False, "emoji": "🎁", "img": ""},
    {"id": "rose_25", "name": "РОЗА", "price": 25, "isNft": False, "emoji": "🌹", "img": ""},
    {"id": "cake_50", "name": "ТОРТИК", "price": 50, "isNft": False, "emoji": "🎂", "img": ""},
    {"id": "bouquet_50", "name": "БУКЕТ ЦВЕТОВ", "price": 50, "isNft": False, "emoji": "💐", "img": ""},
    {"id": "rocket_50", "name": "РАКЕТА", "price": 50, "isNft": False, "emoji": "🚀", "img": ""},
    {"id": "champagne_50", "name": "ШАМПАНСКОЕ", "price": 50, "isNft": False, "emoji": "🍾", "img": ""},
    {"id": "trophy_100", "name": "КУБОК", "price": 100, "isNft": False, "emoji": "🏆", "img": ""},
    {"id": "ring_100", "name": "КОЛЬЦО", "price": 100, "isNft": False, "emoji": "💍", "img": ""},
    {"id": "diamond_100", "name": "БРИЛЛИАНТ", "price": 100, "isNft": False, "emoji": "💎", "img": ""},
]

NFT_GIFTS = [
    {"id": "bdaycandle", "name": "B-DAY CANDLE", "price": 379, "isNft": True, "emoji": "🕯️", "img": gift_img("bdaycandle")},
    {"id": "happybrownie", "name": "HAPPY BROWNIE", "price": 420, "isNft": True, "emoji": "🍫", "img": gift_img("happybrownie")},
    {"id": "lolpop", "name": "LOL POP", "price": 480, "isNft": True, "emoji": "🍭", "img": gift_img("lolpop")},
    {"id": "gingercookie", "name": "GINGER COOKIE", "price": 540, "isNft": True, "emoji": "🍪", "img": gift_img("gingercookie")},
    {"id": "homemadecake", "name": "HOMEMADE CAKE", "price": 620, "isNft": True, "emoji": "🧁", "img": gift_img("homemadecake")},
    {"id": "lunar_snake", "name": "LUNAR SNAKE", "price": 690, "isNft": True, "emoji": "🐍", "img": gift_img("lunarsnake")},
    {"id": "eternalcandle", "name": "ETERNAL CANDLE", "price": 780, "isNft": True, "emoji": "🕯️", "img": gift_img("eternalcandle")},
    {"id": "faithamulet", "name": "FAITH AMULET", "price": 860, "isNft": True, "emoji": "🧿", "img": gift_img("faithamulet")},
    {"id": "deskcalendar", "name": "DESK CALENDAR", "price": 950, "isNft": True, "emoji": "📅", "img": gift_img("deskcalendar")},
    {"id": "party_sparkler", "name": "PARTY SPARKLER", "price": 1050, "isNft": True, "emoji": "✨", "img": gift_img("partysparkler")},
    {"id": "evileye", "name": "EVIL EYE", "price": 1180, "isNft": True, "emoji": "👁️", "img": gift_img("evileye")},
    {"id": "hangingstar", "name": "HANGING STAR", "price": 1320, "isNft": True, "emoji": "⭐", "img": gift_img("hangingstar")},
    {"id": "jinglebells", "name": "JINGLE BELLS", "price": 1480, "isNft": True, "emoji": "🔔", "img": gift_img("jinglebells")},
    {"id": "spicedwine", "name": "SPICED WINE", "price": 1650, "isNft": True, "emoji": "🍷", "img": gift_img("spicedwine")},
    {"id": "cookieheart", "name": "COOKIE HEART", "price": 1850, "isNft": True, "emoji": "🤎", "img": gift_img("cookieheart")},
    {"id": "winterwreath", "name": "WINTER WREATH", "price": 2100, "isNft": True, "emoji": "🎄", "img": gift_img("winterwreath")},
    {"id": "starnotepad", "name": "STAR NOTEPAD", "price": 2400, "isNft": True, "emoji": "📓", "img": gift_img("starnotepad")},
    {"id": "chillflame", "name": "CHILL FLAME", "price": 2800, "isNft": True, "emoji": "🔥", "img": gift_img("chillflame")},
    {"id": "witchhat", "name": "WITCH HAT", "price": 3150, "isNft": True, "emoji": "🧙", "img": gift_img("witchhat")},
    {"id": "hexpot", "name": "HEX POT", "price": 3500, "isNft": True, "emoji": "🧪", "img": gift_img("hexpot")},
    {"id": "candy_cane", "name": "CANDY CANE", "price": 4200, "isNft": True, "emoji": "🍬", "img": gift_img("candycane")},
    {"id": "santa_hat", "name": "SANTA HAT", "price": 4800, "isNft": True, "emoji": "🎅", "img": gift_img("santahat")},
    {"id": "jack_in_box", "name": "JACK IN BOX", "price": 5500, "isNft": True, "emoji": "🃏", "img": gift_img("jackinthebox")},
    {"id": "eternalrose", "name": "ETERNAL ROSE", "price": 6000, "isNft": True, "emoji": "🥀", "img": gift_img("eternalrose")},
    {"id": "trappedheart", "name": "TRAPPED HEART", "price": 6500, "isNft": True, "emoji": "💘", "img": gift_img("trappedheart")},
    {"id": "jester_hat", "name": "JESTER HAT", "price": 7800, "isNft": True, "emoji": "🎩", "img": gift_img("jesterhat")},
    {"id": "recordplayer", "name": "RECORD PLAYER", "price": 8600, "isNft": True, "emoji": "📻", "img": gift_img("recordplayer")},
    {"id": "electricskull", "name": "ELECTRIC SKULL", "price": 9500, "isNft": True, "emoji": "💀", "img": gift_img("electricskull")},
    {"id": "voodoodoll", "name": "VOODOO DOLL", "price": 11000, "isNft": True, "emoji": "🪡", "img": gift_img("voodoodoll")},
    {"id": "light_sword", "name": "LIGHT SWORD", "price": 12500, "isNft": True, "emoji": "⚔️", "img": gift_img("lightsword")},
    {"id": "crystalball", "name": "CRYSTAL BALL", "price": 14200, "isNft": True, "emoji": "🔮", "img": gift_img("crystalball")},
    {"id": "kissedfrog", "name": "KISSED FROG", "price": 16000, "isNft": True, "emoji": "🐸", "img": gift_img("kissedfrog")},
    {"id": "snoop_dogg", "name": "SNOOP DOGG", "price": 20000, "isNft": True, "emoji": "🐶", "img": gift_img("snoopdogg")},
    {"id": "iongem", "name": "ION GEM", "price": 24000, "isNft": True, "emoji": "💎", "img": gift_img("iongem")},
    {"id": "swisswatch", "name": "SWISS WATCH", "price": 28000, "isNft": True, "emoji": "⌚", "img": gift_img("swisswatch")},
    {"id": "magicpotion", "name": "MAGIC POTION", "price": 33000, "isNft": True, "emoji": "⚗️", "img": gift_img("magicpotion")},
    {"id": "scaredcat", "name": "SCARED CAT", "price": 38000, "isNft": True, "emoji": "🐈‍⬛", "img": gift_img("scaredcat")},
    {"id": "signetring", "name": "SIGNET RING", "price": 45000, "isNft": True, "emoji": "💍", "img": gift_img("signetring")},
    {"id": "preciouspeach", "name": "PRECIOUS PEACH", "price": 55000, "isNft": True, "emoji": "🍑", "img": gift_img("preciouspeach")},
    {"id": "durovscap", "name": "DUROV'S CAP", "price": 70000, "isNft": True, "emoji": "🧢", "img": gift_img("durovscap")},
    {"id": "heartlocket", "name": "HEART LOCKET", "price": 82000, "isNft": True, "emoji": "💖", "img": gift_img("heartlocket")},
    {"id": "plushpepe", "name": "PLUSH PEPE", "price": 95000, "isNft": True, "emoji": "🐸", "img": gift_img("plushpepe")},
]

GIFTS_BY_ID = {g["id"]: g for g in (STANDARD_GIFTS + NFT_GIFTS)}

NO_NFT_PRIZE_POOL = [
    dict(g) for g in STANDARD_GIFTS
    if g["id"] in ("ring_100", "diamond_100", "trophy_100", "champagne_50")
] or [dict(g) for g in STANDARD_GIFTS if not g["isNft"]]


def resolve_upgrade_payout_item(target_item: dict) -> dict:
    if not target_item.get("isNft"):
        return dict(target_item)
    target_price = float(target_item.get("price", 100))
    fitting = [g for g in NO_NFT_PRIZE_POOL if float(g["price"]) <= target_price]
    pool = fitting if fitting else NO_NFT_PRIZE_POOL
    return dict(random.choice(pool))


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


def calc_upgrade_chance(inv_price: float, target_price: float) -> float:
    if inv_price <= 0 or target_price <= inv_price:
        return 0.0
    chance = (inv_price / target_price) * 85.0
    if chance > 80.0:
        chance = 80.0
    if chance < 1.2:
        chance = 1.2
    return round(chance, 2)


async def restore_db_from_github():
    if not GITHUB_TOKEN or not GITHUB_REPO:
        return
    try:
        url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{GITHUB_DB_PATH}"
        headers = {
            "Authorization": f"Bearer {GITHUB_TOKEN}",
            "Accept": "application/vnd.github+json",
        }
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers, params={"ref": GITHUB_BRANCH}) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    content_b64 = data.get("content", "")
                    if content_b64:
                        raw_bytes = base64.b64decode(content_b64)
                        with open(DB_PATH, "wb") as f:
                            f.write(raw_bytes)
                        logging.info("БД успешно восстановлена из GitHub backup.")
    except Exception as e:
        logging.warning(f"Не удалось восстановить БД с GitHub: {e}")


async def sync_db_to_github():
    if not GITHUB_TOKEN or not GITHUB_REPO or not os.path.exists(DB_PATH):
        return
    async with DB_SYNC_LOCK:
        try:
            with open(DB_PATH, "rb") as f:
                content_b64 = base64.b64encode(f.read()).decode("utf-8")

            url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{GITHUB_DB_PATH}"
            headers = {
                "Authorization": f"Bearer {GITHUB_TOKEN}",
                "Accept": "application/vnd.github+json",
            }
            async with aiohttp.ClientSession() as session:
                sha = None
                async with session.get(url, headers=headers, params={"ref": GITHUB_BRANCH}) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        sha = data.get("sha")

                payload = {
                    "message": f"Sync database state ({int(time.time())})",
                    "content": content_b64,
                    "branch": GITHUB_BRANCH,
                }
                if sha:
                    payload["sha"] = sha

                async with session.put(url, headers=headers, json=payload) as put_resp:
                    if put_resp.status in (200, 201):
                        logging.info("База данных синхронизирована с GitHub.")
        except Exception as e:
            logging.warning(f"Ошибка синхронизации с GitHub: {e}")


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
    except Exception as e:
        logging.error(f"Ошибка загрузки подарков Telegram API: {e}")


def pick_regular_gift_id(price: int) -> str | None:
    if price in REGULAR_GIFTS_BY_STARS and REGULAR_GIFTS_BY_STARS[price]:
        return random.choice(REGULAR_GIFTS_BY_STARS[price])
    candidates = [(s, ids) for s, ids in REGULAR_GIFTS_BY_STARS.items() if s <= price and ids]
    if not candidates:
        return None
    best_stars, best_ids = max(candidates, key=lambda x: x[0])
    return random.choice(best_ids)


async def init_db():
    await restore_db_from_github()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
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
                dop_progress INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS referral_links_used (
                invited_user_id INTEGER PRIMARY KEY,
                referrer_id INTEGER NOT NULL,
                created_at INTEGER NOT NULL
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
        for col_sql in [
            "ALTER TABLE users ADD COLUMN username TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE users ADD COLUMN deposited_stars REAL NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN inventory TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE users ADD COLUMN referrer_id INTEGER DEFAULT NULL",
            "ALTER TABLE users ADD COLUMN ref_counted INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN referrals_count INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN last_daily_spin INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE users ADD COLUMN rig_mode TEXT NOT NULL DEFAULT 'normal'",
            "ALTER TABLE users ADD COLUMN dop_progress INTEGER NOT NULL DEFAULT 0",
        ]:
            try:
                await db.execute(col_sql)
            except Exception:
                pass

        for code, reward, max_uses in INITIAL_PROMOS:
            await db.execute(
                "INSERT OR IGNORE INTO promocodes (code, reward, max_uses, used_count) VALUES (?, ?, ?, 0)",
                (code, reward, max_uses),
            )
        await db.commit()


async def get_user_data(user_id: int, username: str = "", ref_id: int | None = None) -> dict:
    clean_uname = username.lstrip("@").lower() if username else ""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT stars, inventory, referrals_count, last_daily_spin, rig_mode,
                   username, deposited_stars, referrer_id, ref_counted, dop_progress
            FROM users WHERE user_id = ?
            """,
            (user_id,),
        )
        row = await cur.fetchone()
        if not row:
            used_cur = await db.execute(
                "SELECT referrer_id FROM referral_links_used WHERE invited_user_id = ?",
                (user_id,),
            )
            used_row = await used_cur.fetchone()

            valid_ref = None
            if not used_row and ref_id and ref_id != user_id:
                ref_cur = await db.execute("SELECT 1 FROM users WHERE user_id = ?", (ref_id,))
                if await ref_cur.fetchone():
                    valid_ref = ref_id

            await db.execute(
                """
                INSERT INTO users (
                    user_id, username, stars, deposited_stars, inventory,
                    referrer_id, ref_counted, referrals_count, last_daily_spin, rig_mode, dop_progress
                )
                VALUES (?, ?, 0, 0, '[]', ?, 0, 0, 0, 'normal', 0)
                """,
                (user_id, clean_uname, valid_ref),
            )

            if valid_ref:
                await db.execute(
                    """
                    INSERT OR IGNORE INTO referral_links_used (invited_user_id, referrer_id, created_at)
                    VALUES (?, ?, ?)
                    """,
                    (user_id, valid_ref, int(time.time())),
                )
                await db.execute(
                    """
                    UPDATE users
                    SET referrals_count = referrals_count + 1,
                        stars = ROUND(stars + ?, 2),
                        dop_progress = MIN(100, dop_progress + 25)
                    WHERE user_id = ?
                    """,
                    (REF_JOIN_BONUS_STARS, valid_ref),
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
                "rig_mode": "normal",
                "dop_progress": 0,
            }

        if clean_uname and clean_uname != (row[5] or ""):
            await db.execute("UPDATE users SET username = ? WHERE user_id = ?", (clean_uname, user_id))
            await db.commit()

        try:
            inv = json.loads(row[1]) if row[1] else []
        except Exception:
            inv = []
        now = int(time.time())
        daily_cd = max(0, 86400 - (now - int(row[3] or 0)))
        has_referrer = row[7] is not None
        ref_counted = int(row[8] or 0) == 1
        dop_prog = max(0, min(100, int(row[9] if row[9] is not None else 0)))

        return {
            "is_new": False,
            "stars": round(float(row[0]), 2),
            "inventory": inv,
            "referrals": int(row[2] or 0),
            "ref_pending_spin": bool(has_referrer and not ref_counted),
            "daily_cd": daily_cd,
            "rig_mode": row[4] or "normal",
            "deposited_stars": round(float(row[6] or 0), 2),
            "dop_progress": dop_prog,
        }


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
    if user.username and user.username.lower() == ADMIN_USERNAME.lower():
        ADMIN_CHAT_ID = user.id

    ref_id = None
    if command.args and command.args.startswith("ref_"):
        try:
            ref_id = int(command.args.split("_")[1])
        except ValueError:
            ref_id = None

    await get_user_data(user.id, username=user.username or "", ref_id=ref_id)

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
    global ADMIN_CHAT_ID
    user = message.from_user
    if not is_admin_check(user.id, user.username or ""):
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
    async with aiosqlite.connect(DB_PATH) as db:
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
    asyncio.create_task(sync_db_to_github())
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
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO promocodes (code, reward, max_uses, used_count) VALUES (?, ?, ?, 0)",
            (code, reward, max_uses),
        )
        await db.commit()
    asyncio.create_task(sync_db_to_github())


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
    kb.button(text="🔥 Попадать в зелёную зону (1 раз)", callback_data=f"adm:setrig:{target_uid}:win_once")
    kb.button(text="🔥 Попадать в зелёную зону (всегда)", callback_data=f"adm:setrig:{target_uid}:win_always")
    kb.button(text="⚖️ Обычный шанс (сброс)", callback_data=f"adm:setrig:{target_uid}:normal")
    kb.button(text="💀 Всегда мимо зелёной зоны", callback_data=f"adm:setrig:{target_uid}:lose_always")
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
        "win_once": "🔥 В зелёную зону на 1 апгрейд",
        "win_always": "🔥 Всегда в зелёную зону",
        "normal": "⚖️ Обычный шанс",
        "lose_always": "💀 Всегда мимо зелёной зоны",
    }

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET rig_mode = ? WHERE user_id = ?", (mode, target_uid))
        await db.commit()
    asyncio.create_task(sync_db_to_github())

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
        amount = int(payload.split("_")[-1])
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                """
                UPDATE users
                SET stars = ROUND(stars + ?, 2),
                    deposited_stars = ROUND(deposited_stars + ?, 2),
                    dop_progress = MIN(100, dop_progress + 25)
                WHERE user_id = ?
                """,
                (amount, amount, user_id),
            )
            await db.commit()
        asyncio.create_task(sync_db_to_github())
        data = await get_user_data(user_id)
        await message.answer(
            f"✅ Баланс пополнен на <b>+{amount} ⭐️</b>!\n"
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
      <button class="friend-gift-btn" onclick="claimFriendGift()">🎁 ПОЛУЧИТЬ ЗА ДРУГА ПОДАРОК</button>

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

const tgUser = tg.initDataUnsafe?.user || { id: 999999, first_name: "Игрок", username: "" };
const refUrl = `https://t.me/UpgraderGiftGame_bot?start=ref_${tgUser.id}`;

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
  { id: "bdaycandle", name: "B-DAY CANDLE", price: 379, isNft: true, emoji: "🕯️", img: giftImg("bdaycandle") },
  { id: "happybrownie", name: "HAPPY BROWNIE", price: 420, isNft: true, emoji: "🍫", img: giftImg("happybrownie") },
  { id: "lolpop", name: "LOL POP", price: 480, isNft: true, emoji: "🍭", img: giftImg("lolpop") },
  { id: "gingercookie", name: "GINGER COOKIE", price: 540, isNft: true, emoji: "🍪", img: giftImg("gingercookie") },
  { id: "homemadecake", name: "HOMEMADE CAKE", price: 620, isNft: true, emoji: "🧁", img: giftImg("homemadecake") },
  { id: "lunar_snake", name: "LUNAR SNAKE", price: 690, isNft: true, emoji: "🐍", img: giftImg("lunarsnake") },
  { id: "eternalcandle", name: "ETERNAL CANDLE", price: 780, isNft: true, emoji: "🕯️", img: giftImg("eternalcandle") },
  { id: "faithamulet", name: "FAITH AMULET", price: 860, isNft: true, emoji: "🧿", img: giftImg("faithamulet") },
  { id: "deskcalendar", name: "DESK CALENDAR", price: 950, isNft: true, emoji: "📅", img: giftImg("deskcalendar") },
  { id: "party_sparkler", name: "PARTY SPARKLER", price: 1050, isNft: true, emoji: "✨", img: giftImg("partysparkler") },
  { id: "evileye", name: "EVIL EYE", price: 1180, isNft: true, emoji: "👁️", img: giftImg("evileye") },
  { id: "hangingstar", name: "HANGING STAR", price: 1320, isNft: true, emoji: "⭐", img: giftImg("hangingstar") },
  { id: "jinglebells", name: "JINGLE BELLS", price: 1480, isNft: true, emoji: "🔔", img: giftImg("jinglebells") },
  { id: "spicedwine", name: "SPICED WINE", price: 1650, isNft: true, emoji: "🍷", img: giftImg("spicedwine") },
  { id: "cookieheart", name: "COOKIE HEART", price: 1850, isNft: true, emoji: "🤎", img: giftImg("cookieheart") },
  { id: "winterwreath", name: "WINTER WREATH", price: 2100, isNft: true, emoji: "🎄", img: giftImg("winterwreath") },
  { id: "starnotepad", name: "STAR NOTEPAD", price: 2400, isNft: true, emoji: "📓", img: giftImg("starnotepad") },
  { id: "chillflame", name: "CHILL FLAME", price: 2800, isNft: true, emoji: "🔥", img: giftImg("chillflame") },
  { id: "witchhat", name: "WITCH HAT", price: 3150, isNft: true, emoji: "🧙", img: giftImg("witchhat") },
  { id: "hexpot", name: "HEX POT", price: 3500, isNft: true, emoji: "🧪", img: giftImg("hexpot") },
  { id: "candy_cane", name: "CANDY CANE", price: 4200, isNft: true, emoji: "🍬", img: giftImg("candycane") },
  { id: "santa_hat", name: "SANTA HAT", price: 4800, isNft: true, emoji: "🎅", img: giftImg("santahat") },
  { id: "jack_in_box", name: "JACK IN BOX", price: 5500, isNft: true, emoji: "🃏", img: giftImg("jackinthebox") },
  { id: "eternalrose", name: "ETERNAL ROSE", price: 6000, isNft: true, emoji: "🥀", img: giftImg("eternalrose") },
  { id: "trappedheart", name: "TRAPPED HEART", price: 6500, isNft: true, emoji: "💘", img: giftImg("trappedheart") },
  { id: "jester_hat", name: "JESTER HAT", price: 7800, isNft: true, emoji: "🎩", img: giftImg("jesterhat") },
  { id: "recordplayer", name: "RECORD PLAYER", price: 8600, isNft: true, emoji: "📻", img: giftImg("recordplayer") },
  { id: "electricskull", name: "ELECTRIC SKULL", price: 9500, isNft: true, emoji: "💀", img: giftImg("electricskull") },
  { id: "voodoodoll", name: "VOODOO DOLL", price: 11000, isNft: true, emoji: "🪡", img: giftImg("voodoodoll") },
  { id: "light_sword", name: "LIGHT SWORD", price: 12500, isNft: true, emoji: "⚔️", img: giftImg("lightsword") },
  { id: "crystalball", name: "CRYSTAL BALL", price: 14200, isNft: true, emoji: "🔮", img: giftImg("crystalball") },
  { id: "kissedfrog", name: "KISSED FROG", price: 16000, isNft: true, emoji: "🐸", img: giftImg("kissedfrog") },
  { id: "snoop_dogg", name: "SNOOP DOGG", price: 20000, isNft: true, emoji: "🐶", img: giftImg("snoopdogg") },
  { id: "iongem", name: "ION GEM", price: 24000, isNft: true, emoji: "💎", img: giftImg("iongem") },
  { id: "swisswatch", name: "SWISS WATCH", price: 28000, isNft: true, emoji: "⌚", img: giftImg("swisswatch") },
  { id: "magicpotion", name: "MAGIC POTION", price: 33000, isNft: true, emoji: "⚗️", img: giftImg("magicpotion") },
  { id: "scaredcat", name: "SCARED CAT", price: 38000, isNft: true, emoji: "🐈‍⬛", img: giftImg("scaredcat") },
  { id: "signetring", name: "SIGNET RING", price: 45000, isNft: true, emoji: "💍", img: giftImg("signetring") },
  { id: "preciouspeach", name: "PRECIOUS PEACH", price: 55000, isNft: true, emoji: "🍑", img: giftImg("preciouspeach") },
  { id: "durovscap", name: "DUROV'S CAP", price: 70000, isNft: true, emoji: "🧢", img: giftImg("durovscap") },
  { id: "heartlocket", name: "HEART LOCKET", price: 82000, isNft: true, emoji: "💖", img: giftImg("heartlocket") },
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
    const uname = encodeURIComponent(tgUser.username || "");
    const r = await fetch(`/api/state?user_id=${tgUser.id}&username=${uname}`);
    const d = await r.json();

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
  if (state.dopProgress < 100) return;
  try {
    const res = await fetch("/api/dop-claim", {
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
  let c = (invPrice / targetPrice) * 85;
  if (c > 80) c = 80;
  if (c < 1.2) c = 1.2;
  return Math.round(c * 100) / 100;
}

function getBottomGreenRange(chancePct) {
  const arcDeg = chancePct > 0 ? Math.min(356, Math.max(8, (chancePct / 100) * 360)) : 0;
  const half = arcDeg / 2;
  return {
    arcDeg,
    half,
    startDeg: 180 - half,
    endDeg: 180 + half
  };
}

function getPointerCircleAngle(rotorDeg) {
  return ((180 + rotorDeg) % 360 + 360) % 360;
}

function isAngleInBottomGreenZone(circleAngleDeg, chancePct) {
  const { arcDeg, half } = getBottomGreenRange(chancePct);
  if (arcDeg <= 0) return false;
  let diff = Math.abs(((circleAngleDeg - 180 + 540) % 360) - 180);
  return diff <= half;
}

function findGiftForPreset(invPrice, preset) {
  const higher = ALL_GIFTS.filter(g => g.price > invPrice);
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
  if (state.spinning || state.upgradingLock) return;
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
    const res = await fetch("/api/friend-gift", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: tgUser.id })
    });
    const d = await res.json();
    if (d.ok) {
      if (Array.isArray(d.inventory)) state.inventory = d.inventory;
      refreshAll();
      notify(`Получен подарок за друга: ${d.gift_name || "СЕРДЕЧКО"}`);
    } else {
      notify(d.error || "Нет доступных наград за друзей");
    }
  } catch (e) {
    notify("Ошибка запроса");
  }
}

async function activatePromo() {
  const input = document.getElementById("promoCodeInput");
  const code = (input.value || "").trim().toUpperCase();
  if (!code) {
    notify("Введи промокод");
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

  if (targetItem.price <= invItem.price) {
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
      const tooCheap = invItem && g.price <= invItem.price;
      return `
        <div class="gift-card ${g.isNft ? 'nft-border' : ''} ${g.id === state.selectedTargetId ? 'selected-target' : ''} ${tooCheap ? 'invalid-target' : ''}" onclick="selectTarget('${g.id}')">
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
  if (state.spinning || state.upgradingLock) return;
  state.selectedInvIdx = idx;
  state.activeTab = "inv";
  autoFixTargetIfNeeded();
  showMainView();
  notify("Предмет выбран");
}

async function withdrawGift(idx) {
  if (state.spinning || state.upgradingLock) return;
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
    const res = await fetch("/api/withdraw", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: tgUser.id,
        username: tgUser.username || tgUser.first_name || "Игрок",
        inv_idx: idx
      })
    });
    const d = await res.json();
    if (!d.ok) {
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
    notify("Цель должна быть дороже текущего предмета");
    return;
  }

  state.activePresetKey = null;
  state.selectedTargetId = id;
  refreshAll();
}

async function buyGift(id) {
  if (state.spinning || state.upgradingLock) return;
  const gift = ALL_GIFTS.find(g => g.id === id);
  if (!gift) return;
  if (state.stars < gift.price) {
    notify("Недостаточно ⭐️");
    return;
  }

  state.upgradingLock = true;
  try {
    const res = await fetch("/api/buy", {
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
  }
}

async function sellGift(idx) {
  if (state.spinning || state.upgradingLock) return;
  const item = state.inventory[idx];
  if (!item) return;

  state.upgradingLock = true;
  try {
    const res = await fetch("/api/sell", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: tgUser.id, inv_idx: idx })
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
  }
}

async function runUpgrade() {
  if (state.spinning || state.upgradingLock) return;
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

  let rigMode = "normal";
  try {
    const preRes = await fetch("/api/upgrade-prepare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: tgUser.id,
        inv_idx: state.selectedInvIdx,
        target_id: targetItem.id
      })
    });
    const preData = await preRes.json();
    if (preData.ok && preData.rig_mode) {
      rigMode = preData.rig_mode;
    }
  } catch (e) {}

  const { half } = getBottomGreenRange(displayChance);
  let targetCircleAngle;

  if (rigMode === "win_always" || rigMode === "win_once") {
    const offset = (Math.random() * 2 - 1) * Math.max(1, half * 0.75);
    targetCircleAngle = (180 + offset + 360) % 360;
  } else if (rigMode === "lose_always") {
    const minOut = half + 8;
    const maxOut = 180;
    const span = Math.max(5, maxOut - minOut);
    const sign = Math.random() < 0.5 ? -1 : 1;
    targetCircleAngle = (180 + sign * (minOut + Math.random() * span) + 360) % 360;
  } else {
    targetCircleAngle = Math.random() * 360;
  }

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

  const landedCircleAngle = getPointerCircleAngle(finalRotorDeg);
  const hitGreenZone = isAngleInBottomGreenZone(landedCircleAngle, displayChance);

  setTimeout(async () => {
    let serverInv = null;
    let wonGiftObj = null;
    try {
      const finRes = await fetch("/api/upgrade-finalize", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          user_id: tgUser.id,
          inv_idx: state.selectedInvIdx,
          target_id: targetItem.id,
          hit_green: hitGreenZone
        })
      });
      const finData = await finRes.json();
      if (finData.ok && Array.isArray(finData.inventory)) {
        serverInv = finData.inventory;
        wonGiftObj = finData.won_gift || null;
      }
    } catch (e) {}

    state.spinning = false;
    state.upgradingLock = false;
    state._lockedChance = 0;
    state.currentRotorDeg = finalRotorDeg % 360;

    if (serverInv) {
      state.inventory = serverInv;
    } else {
      state.inventory.splice(state.selectedInvIdx, 1);
      if (hitGreenZone) {
        const fallbackPool = STANDARD_GIFTS.filter(g => !g.isNft && ["ring_100", "diamond_100", "trophy_100", "champagne_50"].includes(g.id));
        const safeWin = targetItem.isNft
          ? (fallbackPool[Math.floor(Math.random() * fallbackPool.length)] || targetItem)
          : targetItem;
        wonGiftObj = safeWin;
        state.inventory.unshift({ ...safeWin });
      }
    }
    state.selectedInvIdx = 0;
    autoFixTargetIfNeeded();

    if (hitGreenZone) {
      const shownWin = wonGiftObj || targetItem;
      notify(`ПОПАЛ В ЗЕЛЁНУЮ ЗОНУ! Выигрыш: ${shownWin.name} (${shownWin.price} ⭐️)`);
    } else {
      notify("МИМО ЗЕЛЁНОЙ ЗОНЫ: предмет сгорел");
    }
    refreshAll();
  }, 5300);
}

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
  if (state.dailySpinning) return;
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
    const res = await fetch("/api/daily-spin", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: tgUser.id })
    });
    d = await res.json();
  } catch (e) {
    state.dailySpinning = false;
    btn.disabled = false;
    btn.innerText = "КРУТИТЬ РУЛЕТКУ";
    notify("Ошибка соединения");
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
    if (wonKind === "gift" && wonGift) {
      notify(`Рулетка: ${wonGift.name} ${wonGift.emoji}`);
    } else {
      notify(`Рулетка: +${wonStars} ⭐️`);
    }
  }, 4400);
}

async function buyStars(amount) {
  try {
    const r = await fetch(`/api/invoice?amount=${amount}`);
    const d = await r.json();
    if (d.link && tg.openInvoice) {
      closeTopupModal();
      tg.openInvoice(d.link, (status) => {
        if (status === "paid") {
          setTimeout(() => loadState(), 800);
          notify(`Оплата принята: +${amount} ⭐️`);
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
loadState();
</script>
</body>
</html>
"""


async def handle_index(request):
    return web.Response(text=APP_HTML, content_type="text/html")


async def api_get_state(request):
    uid = int(request.query.get("user_id", 0))
    uname = request.query.get("username", "")
    data = await get_user_data(uid, username=uname)
    return web.json_response(data)


async def api_buy(request):
    body = await request.json()
    uid = int(body.get("user_id", 0))
    gift_id = str(body.get("gift_id", "")).strip()

    gift = GIFTS_BY_ID.get(gift_id)
    if uid <= 0 or not gift:
        return web.json_response({"ok": False, "error": "Подарок не найден"})

    data = await get_user_data(uid)
    price = float(gift["price"])
    if data["stars"] < price:
        return web.json_response({"ok": False, "error": "Недостаточно ⭐️"})

    new_stars = round(data["stars"] - price, 2)
    inv = data["inventory"]
    inv.insert(0, dict(gift))

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET stars = ?, inventory = ? WHERE user_id = ?",
            (new_stars, json.dumps(inv), uid),
        )
        await db.commit()

    asyncio.create_task(sync_db_to_github())
    return web.json_response({"ok": True, "stars": new_stars, "inventory": inv})


async def api_sell(request):
    body = await request.json()
    uid = int(body.get("user_id", 0))
    inv_idx = int(body.get("inv_idx", -1))

    if uid <= 0:
        return web.json_response({"ok": False, "error": "Некорректный пользователь"})

    data = await get_user_data(uid)
    inv = data["inventory"]
    if not (0 <= inv_idx < len(inv)):
        return web.json_response({"ok": False, "error": "Предмет не найден"})

    item = inv.pop(inv_idx)
    sold_price = round(float(item.get("price", 0)), 2)
    new_stars = round(data["stars"] + sold_price, 2)

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET stars = ?, inventory = ? WHERE user_id = ?",
            (new_stars, json.dumps(inv), uid),
        )
        await db.commit()

    asyncio.create_task(sync_db_to_github())
    return web.json_response({
        "ok": True,
        "sold_price": sold_price,
        "stars": new_stars,
        "inventory": inv,
    })


async def api_daily_spin(request):
    body = await request.json()
    uid = int(body.get("user_id", 0))
    if uid <= 0:
        return web.json_response({"ok": False, "error": "Некорректный пользователь"})

    data = await get_user_data(uid)
    if data["daily_cd"] > 0:
        return web.json_response({
            "ok": False,
            "error": "Рулетка доступна раз в 24 часа",
            "daily_cd": data["daily_cd"],
        })

    roll = random.random()
    won_kind = "stars"
    won_stars = 0.0
    won_gift = None

    if roll < 0.16:
        won_kind = "gift"
        won_gift = dict(GIFTS_BY_ID["box_25"])
    elif roll < 0.34:
        won_kind = "gift"
        won_gift = dict(GIFTS_BY_ID["heart_15"])
    else:
        rewards = [1, 2, 3, 4, 5, 6, 7, 8]
        weights = [35.0, 26.0, 15.0, 10.0, 6.0, 4.0, 2.5, 1.5]
        won_stars = float(random.choices(rewards, weights=weights, k=1)[0])

    inv = list(data["inventory"])
    if won_gift is not None:
        inv.insert(0, won_gift)

    now_ts = int(time.time())
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE users
            SET stars = ROUND(stars + ?, 2),
                inventory = ?,
                last_daily_spin = ?,
                dop_progress = MIN(100, dop_progress + 15)
            WHERE user_id = ?
            """,
            (won_stars, json.dumps(inv), now_ts, uid),
        )
        cur = await db.execute("SELECT referrer_id, ref_counted FROM users WHERE user_id = ?", (uid,))
        ref_row = await cur.fetchone()
        if ref_row and ref_row[0] is not None and int(ref_row[1] or 0) == 0:
            ref_uid = int(ref_row[0])
            await db.execute("UPDATE users SET ref_counted = 1 WHERE user_id = ?", (uid,))
            ref_cur = await db.execute("SELECT inventory FROM users WHERE user_id = ?", (ref_uid,))
            ref_u_row = await ref_cur.fetchone()
            try:
                ref_inv = json.loads(ref_u_row[0]) if ref_u_row and ref_u_row[0] else []
            except Exception:
                ref_inv = []
            ref_inv.insert(0, dict(GIFTS_BY_ID["heart_15"]))
            await db.execute(
                """
                UPDATE users
                SET stars = ROUND(stars + ?, 2),
                    inventory = ?,
                    dop_progress = MIN(100, dop_progress + 10)
                WHERE user_id = ?
                """,
                (REF_SPIN_BONUS_STARS, json.dumps(ref_inv), ref_uid),
            )
        await db.commit()

    asyncio.create_task(sync_db_to_github())
    updated = await get_user_data(uid)
    return web.json_response({
        "ok": True,
        "kind": won_kind,
        "reward": won_stars,
        "gift": won_gift,
        "stars": updated["stars"],
        "inventory": updated["inventory"],
        "daily_cd": updated["daily_cd"],
        "dop_progress": updated["dop_progress"],
    })


async def api_friend_gift(request):
    body = await request.json()
    uid = int(body.get("user_id", 0))
    if uid <= 0:
        return web.json_response({"ok": False, "error": "Некорректный пользователь"})

    data = await get_user_data(uid)
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT COUNT(*)
            FROM users u
            WHERE u.referrer_id = ?
              AND u.ref_counted = 1
              AND u.user_id NOT IN (
                  SELECT invited_user_id FROM referral_links_used
                  WHERE referrer_id = ? AND invited_user_id = -1
              )
            """,
            (uid, uid),
        )
        # Проверяем сколько раз друг крутил рулетку и сколько раз пригласившему уже выдан подарок
        cur_spun = await db.execute(
            "SELECT COUNT(*) FROM users WHERE referrer_id = ? AND ref_counted = 1",
            (uid,),
        )
        spun_cnt = int((await cur_spun.fetchone())[0] or 0)

        inv = list(data["inventory"])
        already_hearts = sum(1 for it in inv if it.get("id") == "heart_15")

        if spun_cnt <= 0:
            return web.json_response({
                "ok": False,
                "error": "Друг ещё не перешёл по ссылке и не открыл ежедневный кейс",
            })

        if already_hearts >= spun_cnt:
            return web.json_response({
                "ok": False,
                "error": "Подарок за приглашённого друга уже получен",
            })

        heart_gift = dict(GIFTS_BY_ID["heart_15"])
        inv.insert(0, heart_gift)
        await db.execute(
            "UPDATE users SET inventory = ? WHERE user_id = ?",
            (json.dumps(inv), uid),
        )
        await db.commit()

    asyncio.create_task(sync_db_to_github())
    return web.json_response({
        "ok": True,
        "gift_name": heart_gift["name"],
        "inventory": inv,
    })


async def api_dop_claim(request):
    body = await request.json()
    uid = int(body.get("user_id", 0))
    if uid <= 0:
        return web.json_response({"ok": False, "error": "Некорректный пользователь"})

    data = await get_user_data(uid)
    if int(data["dop_progress"]) < 100:
        return web.json_response({"ok": False, "error": "Полоска ещё не заполнена до 100%"})

    new_stars = round(float(data["stars"]) + EXTRA_CASE_REWARD_STARS, 2)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET stars = ?, dop_progress = 0 WHERE user_id = ?",
            (new_stars, uid),
        )
        await db.commit()

    asyncio.create_task(sync_db_to_github())
    return web.json_response({
        "ok": True,
        "stars": new_stars,
        "dop_progress": 0,
    })


async def api_upgrade_prepare(request):
    body = await request.json()
    uid = int(body.get("user_id", 0))
    inv_idx = int(body.get("inv_idx", 0))
    target_id = str(body.get("target_id", "")).strip()

    target_item = GIFTS_BY_ID.get(target_id)
    if uid <= 0 or not target_item:
        return web.json_response({"ok": False, "error": "Неверная цель апгрейда"})

    data = await get_user_data(uid)
    inv = data["inventory"]
    if not (0 <= inv_idx < len(inv)):
        return web.json_response({"ok": False, "error": "Предмет не найден в инвентаре"})

    inv_price = float(inv[inv_idx].get("price", 0))
    target_price = float(target_item["price"])
    if target_price <= inv_price:
        return web.json_response({"ok": False, "error": "Цель должна быть дороже"})

    rig_mode = data["rig_mode"]
    if rig_mode == "win_once":
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE users SET rig_mode = 'normal' WHERE user_id = ?", (uid,))
            await db.commit()
        asyncio.create_task(sync_db_to_github())

    return web.json_response({"ok": True, "rig_mode": rig_mode})


async def api_upgrade_finalize(request):
    body = await request.json()
    uid = int(body.get("user_id", 0))
    inv_idx = int(body.get("inv_idx", 0))
    target_id = str(body.get("target_id", "")).strip()
    hit_green = bool(body.get("hit_green", False))

    target_item = GIFTS_BY_ID.get(target_id)
    if uid <= 0 or not target_item:
        return web.json_response({"ok": False, "error": "Неверная цель апгрейда"})

    data = await get_user_data(uid)
    inv = data["inventory"]
    if not (0 <= inv_idx < len(inv)):
        return web.json_response({"ok": False, "error": "Предмет не найден", "inventory": inv})

    inv_price = float(inv[inv_idx].get("price", 0))
    target_price = float(target_item["price"])
    if target_price <= inv_price:
        return web.json_response({"ok": False, "error": "Цель должна быть дороже", "inventory": inv})

    inv.pop(inv_idx)
    won_gift = None
    if hit_green:
        won_gift = resolve_upgrade_payout_item(target_item)
        inv.insert(0, won_gift)

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET inventory = ? WHERE user_id = ?", (json.dumps(inv), uid))
        await db.commit()

    asyncio.create_task(sync_db_to_github())
    return web.json_response({"ok": True, "win": hit_green, "won_gift": won_gift, "inventory": inv})


async def api_promo(request):
    body = await request.json()
    uid = int(body.get("user_id", 0))
    code = str(body.get("code", "")).strip().upper()
    if uid <= 0 or not code:
        return web.json_response({"ok": False, "error": "Некорректный промокод"})

    await get_user_data(uid)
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
        await db.execute(
            """
            UPDATE users
            SET stars = ROUND(stars + ?, 2),
                dop_progress = MIN(100, dop_progress + 20)
            WHERE user_id = ?
            """,
            (reward, uid),
        )
        await db.commit()

    asyncio.create_task(sync_db_to_github())
    updated = await get_user_data(uid)
    return web.json_response({
        "ok": True,
        "reward": reward,
        "stars": updated["stars"],
        "dop_progress": updated["dop_progress"],
    })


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
            parts.append(f"рефералов: ещё {need_refs}")
        if need_dep > 0:
            dep_str = int(need_dep) if need_dep.is_integer() else need_dep
            parts.append(f"пополнить: ещё {dep_str} ⭐️")
        return web.json_response({
            "ok": False,
            "error": f"Для вывода нужно: {', '.join(parts)}"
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
        logging.warning(f"Не удалось выдать подарок {gname} для {user_label}: {e}")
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
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET inventory = ? WHERE user_id = ?", (json.dumps(inv), uid))
        await db.commit()

    asyncio.create_task(sync_db_to_github())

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
    amount = int(request.query.get("amount", 100))
    if amount < 1:
        amount = 1
    link = await bot.create_invoice_link(
        title=f"Пополнение UpgraderGift: {amount} ⭐️",
        description=f"Зачисление {amount} звезд на баланс UpgraderGift",
        payload=f"upg_topup_{amount}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label="Stars", amount=amount)],
    )
    return web.json_response({"link": link})


async def start_web():
    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/state", api_get_state)
    app.router.add_post("/api/buy", api_buy)
    app.router.add_post("/api/sell", api_sell)
    app.router.add_post("/api/daily-spin", api_daily_spin)
    app.router.add_post("/api/friend-gift", api_friend_gift)
    app.router.add_post("/api/dop-claim", api_dop_claim)
    app.router.add_post("/api/upgrade-prepare", api_upgrade_prepare)
    app.router.add_post("/api/upgrade-finalize", api_upgrade_finalize)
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
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text="⚡ Upgrader", web_app=WebAppInfo(url=WEBAPP_URL))
    )
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
