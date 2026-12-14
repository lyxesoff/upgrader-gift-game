"""Transactional game operations. Every write runs inside one BEGIN IMMEDIATE."""
import hashlib
import hmac
import json
import roles
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qsl

WITHDRAW_MIN_REFERRALS = 4
WITHDRAW_MIN_DEPOSIT = 25.0
REF_JOIN_BONUS_STARS = 0.0
REF_SPIN_BONUS_STARS = 15.0
EXTRA_CASE_REWARD_STARS = 10.0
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


class Reject(ValueError):
    pass


def authenticate(raw, token):
    fields = parse_qsl(raw, strict_parsing=True, max_num_fields=32)
    data = dict(fields)
    if len(fields) != len(data):
        raise Reject("invalid fields")
    digest = data.pop("hash")
    check = chr(10).join(f"{k}={v}" for k, v in sorted(data.items()))
    key = hmac.digest(b"WebAppData", token.encode(), "sha256")
    if not hmac.compare_digest(hmac.new(key, check.encode(), hashlib.sha256).hexdigest(), digest):
        raise Reject("invalid signature")
    if not -30 <= time.time() - int(data["auth_date"]) <= 3600:
        raise Reject("expired")
    user = json.loads(data["user"])
    if type(user["id"]) is not int or not 0 < user["id"] < 2**63:
        raise Reject("invalid user")
    return user


def chance_bp(price, target):
    if not 0 < price < target:
        raise Reject("Цель должна быть дороже предмета")
    return max(120, min(8000, int(price * 8500 / target + 0.5)))


def transaction(path, action, *args):
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.create_function("least", 2, min)
        db.execute("BEGIN IMMEDIATE")
        return action(db, *args)


def backup(path, dest):
    with closing(sqlite3.connect(path)) as src, closing(sqlite3.connect(dest)) as dst:
        src.backup(dst)
        if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("Backup failed verification")


def initialize(path):
    if Path(path).is_file() and Path(path).stat().st_size:
        temp = Path(str(path) + ".startup.bak.tmp")
        backup(path, temp)
        temp.replace(str(path) + ".startup.bak")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("BEGIN IMMEDIATE")
        db.execute(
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
                dop_progress INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS referral_links_used (
                invited_user_id INTEGER PRIMARY KEY,
                referrer_id INTEGER NOT NULL,
                created_at INTEGER NOT NULL
            )
            """
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS promocodes (
                code TEXT PRIMARY KEY,
                reward REAL NOT NULL,
                max_uses INTEGER NOT NULL,
                used_count INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        db.execute(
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
            "ALTER TABLE users ADD COLUMN dop_progress INTEGER NOT NULL DEFAULT 0",
        ]:
            if col_sql.split()[5] not in {r[1] for r in db.execute("PRAGMA table_info(users)")}:
                db.execute(col_sql)
        db.executemany("INSERT OR IGNORE INTO promocodes(code,reward,max_uses) VALUES(?,?,?)", INITIAL_PROMOS)
        db.execute(roles.DDL)
        db.execute(roles.INDEX)
        db.execute("""CREATE TABLE IF NOT EXISTS operations(
            uid INTEGER, key TEXT, kind TEXT, params TEXT, result TEXT, created INTEGER,
            PRIMARY KEY(uid,key))""")
        db.execute("""CREATE TABLE IF NOT EXISTS checkout_holds(
            query_id TEXT PRIMARY KEY, uid INTEGER, amount INTEGER, created INTEGER)""")
        db.execute("""CREATE TABLE IF NOT EXISTS payments(
            charge TEXT PRIMARY KEY, uid INTEGER, amount INTEGER, payload TEXT, created INTEGER)""")
        db.execute("""CREATE TABLE IF NOT EXISTS withdrawals(
            uid INTEGER, key TEXT, item TEXT, destination TEXT, status TEXT, created INTEGER,
            PRIMARY KEY(uid,key))""")
        db.execute("""CREATE TABLE IF NOT EXISTS stock(
            serial TEXT PRIMARY KEY, instance TEXT UNIQUE, sent INTEGER DEFAULT 0)""")
        db.execute("""CREATE TABLE IF NOT EXISTS ledger(
            uid INTEGER, delta_cents INTEGER, balance_cents INTEGER, created INTEGER)""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS balance_log AFTER UPDATE OF stars ON users
            WHEN OLD.stars != NEW.stars BEGIN
            INSERT INTO ledger VALUES(NEW.user_id,round(100*(NEW.stars-OLD.stars)),
            round(100*NEW.stars),strftime('%s','now')); END""")
        db.execute("CREATE INDEX IF NOT EXISTS referrals ON users(referrer_id,ref_counted)")
        db.execute("CREATE INDEX IF NOT EXISTS ledger_uid ON ledger(uid,created)")


def new_item(gift):
    return dict(gift, instance_id=secrets.token_hex(16))


def save_inv(db, uid, inv):
    db.execute("UPDATE users SET inventory=? WHERE user_id=?", (json.dumps(inv), uid))


def account(db, uid, username="", ref=None):
    row = db.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()
    if not row:
        if ref and ref != uid and db.execute("SELECT 1 FROM users WHERE user_id=?", (ref,)).fetchone():
            if db.execute("INSERT INTO referral_links_used VALUES(?,?,?) ON CONFLICT DO NOTHING",
                          (uid, ref, int(time.time()))).rowcount:
                db.execute("""UPDATE users SET referrals_count=referrals_count+1,
                    stars=round(stars+?,2),dop_progress=least(100,dop_progress+25) WHERE user_id=?""",
                           (REF_JOIN_BONUS_STARS, ref))
            else:
                ref = None
        else:
            ref = None
        db.execute("INSERT INTO users(user_id,username,referrer_id) VALUES(?,?,?)",
                   (uid, username.lower(), ref))
        row = db.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()
    elif username and username.lower() != row["username"]:
        db.execute("UPDATE users SET username=? WHERE user_id=?", (username.lower(), uid))
    inv = json.loads(row["inventory"])
    if not isinstance(inv, list) or any(not isinstance(x,dict) or x.get("id") not in GIFTS_BY_ID
                                       or type(x.get("price")) not in (int,float) or not 0 < x["price"] <= 10**10
                                       for x in inv):
        raise Reject("Инвентарь требует проверки администратором")
    existing = [x["instance_id"] for x in inv if x.get("instance_id")]
    if len(set(existing)) != len(existing):
        raise Reject("Неоднозначные идентификаторы предметов")
    if any(not item.get("instance_id") for item in inv):
        inv = [item if item.get("instance_id") else new_item(item) for item in inv]
        save_inv(db, uid, inv)
    return dict(stars=row["stars"], inventory=inv, deposited_stars=row["deposited_stars"],
                referrals=row["referrals_count"], dop_progress=row["dop_progress"],
                ref_pending_spin=bool(row["referrer_id"] and not row["ref_counted"]),
                daily_cd=max(0, row["last_daily_spin"]+86400-int(time.time())))


def adjust(db, uid, amount, progress=0):
    if not -10**10 <= amount <= 10**10:
        raise Reject("Некорректная сумма")
    if not db.execute("""UPDATE users SET stars=round((round(stars*100)+round(CAST(? AS NUMERIC)*100))/100.0,2),
        dop_progress=least(100,dop_progress+?) WHERE user_id=? AND round(stars*100)+round(CAST(? AS NUMERIC)*100)>=0""",
                      (amount, progress, uid, amount)).rowcount:
        raise Reject("Недостаточно ⭐️")


def valid_invoice(uid, payload, currency, amount, prefix='upg'):
    return (currency == "XTR" and type(amount) is int and 1 <= amount <= 100000
            and payload == f"{prefix}:{uid}:{amount}")


def credit(db, uid, charge, payload, currency, amount, prefix="upg"):
    # Legacy invoices already issued before deployment can still be settled.
    if not charge or not (valid_invoice(uid, payload, currency, amount, prefix) or
                          (prefix == "upg" and payload == f"upg_topup_{amount}" and currency == "XTR" and 0 < amount <= 10**10)):
        raise Reject("Проверьте платёж")
    if not db.execute("INSERT INTO payments VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING",
                      (charge, uid, amount, payload, int(time.time()))).rowcount:
        return False
    db.execute("INSERT INTO users(user_id) VALUES(?) ON CONFLICT DO NOTHING", (uid,))
    # A repeated charge must never clear another checkout's reservation.
    db.execute("""DELETE FROM checkout_holds WHERE query_id=(
        SELECT query_id FROM checkout_holds WHERE uid=? AND amount=?
        ORDER BY created,query_id LIMIT 1)""", (uid, amount))
    adjust(db, uid, amount, 25)
    db.execute("UPDATE users SET deposited_stars=deposited_stars+? WHERE user_id=?", (amount,uid))
    return True


def spin(db, uid, data):
    if data["daily_cd"]:
        raise Reject("Рулетка доступна раз в 24 часа")
    roll = secrets.randbelow(100)
    reward, item = 0, None
    if roll < 34:
        item = new_item(GIFTS_BY_ID["box_25" if roll < 16 else "heart_15"])
        save_inv(db, uid, [item]+data["inventory"])
    else:
        n = secrets.randbelow(200)
        reward = next(i for i, limit in enumerate([70,122,152,172,184,192,197,200],1) if n < limit)
    adjust(db, uid, reward, 15)
    db.execute("UPDATE users SET last_daily_spin=? WHERE user_id=?", (int(time.time()), uid))
    if data["ref_pending_spin"]:
        ref = db.execute("SELECT referrer_id FROM users WHERE user_id=?", (uid,)).fetchone()[0]
        db.execute("UPDATE users SET ref_counted=1 WHERE user_id=?", (uid,))
        parent = account(db, ref)
        save_inv(db, ref, [new_item(GIFTS_BY_ID["heart_15"])]+parent["inventory"])
        adjust(db, ref, REF_SPIN_BONUS_STARS, 10)
    return dict(kind="gift" if item else "stars", reward=reward, gift=item)


def promo(db, uid, code):
    code = str(code).strip().upper()
    row = db.execute("SELECT * FROM promocodes WHERE code=?", (code,)).fetchone()
    if not row or (row["max_uses"] != -1 and row["used_count"] >= row["max_uses"]):
        raise Reject("Промокод недоступен")
    if not db.execute("INSERT INTO promo_activations VALUES(?,?) ON CONFLICT DO NOTHING", (uid,code)).rowcount:
        raise Reject("Ты уже активировал этот код")
    db.execute("UPDATE promocodes SET used_count=used_count+1 WHERE code=?", (code,))
    adjust(db, uid, row["reward"], 20)
    return dict(reward=row["reward"])


def available(db, gift, stock, instance=None):
    for serial, entry in stock.items():
        if entry["id"] != gift["id"]:
            continue
        row = db.execute("SELECT instance,sent FROM stock WHERE serial=?", (serial,)).fetchone()
        if not row or (not row["sent"] and row["instance"] in (None,instance)):
            return serial
    raise Reject("Этот коллекционный подарок сейчас недоступен")


def reserve(db, serial, item):
    db.execute("INSERT INTO stock(serial,instance) VALUES(?,?) "
               "ON CONFLICT(serial) DO UPDATE SET instance=excluded.instance",
               (serial,item["instance_id"]))


def operate(db, uid, kind, body, key, stock, regular):
    if kind == "bank-gift" and roles.role(db,uid) not in ("owner","admin"):
        raise Reject("Нет доступа")
    data = account(db, uid)
    inv = data["inventory"]
    if kind == "upgrade-finalize":
        row = db.execute("SELECT result FROM operations WHERE uid=? AND key=? AND kind='upgrade-prepare'",
                         (uid,body.get("round_id"))).fetchone()
        if not row:
            raise Reject("Раунд не найден")
        return dict(data, **json.loads(row[0]))
    if kind == "friend-gift":
        count = db.execute("SELECT COUNT(*) FROM users WHERE referrer_id=? AND ref_counted=1",
                           (uid,)).fetchone()[0]
        return dict(data,ok=True,credited_friends=count,automatic=True)
    if not isinstance(key,str) or not 12 <= len(key) <= 100 or not key.isascii():
        raise Reject("Обновите приложение")
    params = json.dumps(body,sort_keys=True)
    prior = db.execute("SELECT * FROM operations WHERE uid=? AND key=?", (uid,key)).fetchone()
    if prior:
        if prior["kind"] != kind or prior["params"] != params:
            raise Reject("Идентификатор операции уже использован")
        return dict(data, **json.loads(prior["result"]))
    result = {"ok": True}
    if kind in ("sell","bank-gift","upgrade-prepare","withdraw"):
        item = next((x for x in inv if x["instance_id"] == body.get("instance_id")), None)
        if not item:
            raise Reject("Предмет недоступен. Обновите инвентарь")
        inv.remove(item)
        result["source"] = item
    if kind in ("buy","upgrade-prepare"):
        gift = GIFTS_BY_ID.get(body.get("gift_id" if kind == "buy" else "target_id"))
        if not gift:
            raise Reject("Подарок не найден")
        serial = available(db,gift,stock) if gift["isNft"] else None
        if kind == "buy":
            adjust(db,uid,-gift["price"])
            won = True
        else:
            bp = chance_bp(item["price"],gift["price"])
            won = secrets.randbelow(10000) < bp
            result.update(round_id=key,win=won,chance=bp/100,target_id=gift["id"],won_gift=None)
        if won:
            prize = new_item(gift)
            if serial:
                reserve(db,serial,prize)
                prize["serial"] = serial
            inv.insert(0,prize)
            result["won_gift" if kind=="upgrade-prepare" else "purchased"] = prize
    elif kind == "bank-gift":
        # Removing the inventory liability frees its value exactly once.
        result["amount"] = item["price"]
    elif kind == "sell":
        adjust(db,uid,item["price"])
        result["sold_price"] = item["price"]
    elif kind == "daily-spin":
        result.update(spin(db,uid,data))
    elif kind == "promo":
        result.update(promo(db,uid,body.get("code","")))
    elif kind == "dop-claim":
        if data["dop_progress"] < 100:
            raise Reject("Шкала ещё не заполнена")
        adjust(db,uid,EXTRA_CASE_REWARD_STARS)
        db.execute("UPDATE users SET dop_progress=0 WHERE user_id=?", (uid,))
    elif kind == "withdraw":
        if roles.role(db,uid) not in ("owner","admin") and (
                data["referrals"] < WITHDRAW_MIN_REFERRALS or data["deposited_stars"] < WITHDRAW_MIN_DEPOSIT):
            raise Reject("Для вывода нужно 4 реферала и пополнение на 25 ⭐")
        if item["isNft"]:
            serial = item.get("serial") or available(db,item,stock,item["instance_id"])
            if serial not in stock or stock[serial]["id"] != item["id"]:
                raise Reject("Коллекционный подарок недоступен")
            if item.get("serial") and not db.execute(
                    "SELECT 1 FROM stock WHERE serial=? AND instance=? AND sent=0",
                    (serial,item["instance_id"])).fetchone():
                raise Reject("Проверьте резерв подарка")
            reserve(db,serial,item)
            item["serial"] = serial
            dest = stock[serial]
        else:
            dest = regular.get(item["id"])
            if not dest:
                raise Reject("Точного подарка сейчас нет. Предмет сохранён")
        db.execute("INSERT INTO withdrawals(uid,key,item,destination,status,created) VALUES(?,?,?,?,?,?)",
                   (uid,key,json.dumps(item),json.dumps(dest),"pending",int(time.time())))
        result.update(ok=False,pending=True,withdrawal_id=key,error="Вывод на проверке")
    else:
        raise Reject("Неизвестная операция")
    if kind in ("sell","bank-gift","upgrade-prepare"):
        db.execute("DELETE FROM stock WHERE instance=? AND sent=0", (item["instance_id"],))
    if kind in ("sell","bank-gift","upgrade-prepare","buy","withdraw"):
        save_inv(db,uid,inv)
    db.execute("INSERT INTO operations(uid,key,kind,params,result,created) VALUES(?,?,?,?,?,?)",
               (uid,key,kind,params,json.dumps(result),int(time.time())))
    response = dict(account(db,uid), **result)
    if kind == "withdraw":
        response["_send"] = dest
    return response


def settle(db,uid,key,sent):
    row = db.execute("SELECT * FROM withdrawals WHERE uid=? AND key=? AND status='pending'",
                     (uid,key)).fetchone()
    if not row:
        raise Reject("Заявка уже обработана или не найдена")
    item = json.loads(row["item"])
    if sent:
        db.execute("UPDATE stock SET sent=1 WHERE instance=?", (item["instance_id"],))
    else:
        save_inv(db,uid,[item]+account(db,uid)["inventory"])
    result = dict(ok=sent,sent=sent,withdrawal_id=key,source=item)
    if not sent:
        result["error"] = "Telegram отклонил вывод. Подарок возвращён"
    db.execute("UPDATE withdrawals SET status=? WHERE uid=? AND key=?",
               ("sent" if sent else "returned",uid,key))
    db.execute("UPDATE operations SET result=? WHERE uid=? AND key=?", (json.dumps(result),uid,key))
    return dict(account(db,uid), **result)
