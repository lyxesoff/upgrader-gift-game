"""Treasury checks for the bot's own Telegram Stars account, in nano-Stars."""
import json
from decimal import Decimal
import time

import mechanics as game

UNIT = 10**9
PROTECTED = {"buy", "withdraw", "upgrade-prepare", "daily-spin", "promo", "dop-claim"}


def units(value):
    try:
        scaled = Decimal(str(value)) * UNIT
    except ArithmeticError as exc:
        raise game.Reject("Проверьте суммы в базе и настройки резерва") from exc
    if not scaled.is_finite() or scaled < 0 or scaled != int(scaled):
        raise game.Reject("Проверьте суммы в базе и настройки резерва")
    return int(scaled)


def amount(n):
    return format(Decimal(n) / UNIT, "f")


def configured(hold):
    try:
        return bool(hold and hold.strip()) and units(hold) >= 0
    except game.Reject:
        return False


def reserve_checkout(db, query_id, uid, amount):
    db.execute("""INSERT INTO checkout_holds(query_id,uid,amount,created)
        VALUES(?,?,?,?) ON CONFLICT DO NOTHING""", (query_id, uid, amount, int(time.time())))


def sent_count(db):
    return db.execute("SELECT count(*) FROM withdrawals WHERE status='sent'").fetchone()[0]


async def current_total(bot):
    try:
        result = await bot.get_my_star_balance(request_timeout=6)
        total = result.amount * UNIT + (result.nanostar_amount or 0)
    except Exception as exc:
        raise game.Reject("Telegram не подтвердил баланс банка. Повтори позже.") from exc
    return total


async def read_balance(bot, tx):
    sent = await tx(sent_count)
    stamp = time.monotonic()
    return await current_total(bot), sent, stamp


def report(db, snapshot, hold):
    if snapshot is None:
        raise game.Reject("Telegram не подтвердил баланс банка. Повтори позже.")
    total, sent, stamp = snapshot
    if time.monotonic() - stamp > 10 or sent_count(db) != sent:
        raise game.Reject("Состояние банка изменилось. Повтори запрос.")
    balances = inventory = pending = 0
    for row in db.execute("SELECT stars,inventory FROM users"):
        balances += units(row["stars"])
        # Even an owned NFT can be sold back in the app for its full price.
        inventory += sum(units(g["price"]) for g in json.loads(row["inventory"]))
    for row in db.execute("SELECT item FROM withdrawals WHERE status='pending'"):
        pending += units(json.loads(row["item"])["price"])
    checkout = units(db.execute("SELECT coalesce(sum(amount),0) FROM checkout_holds").fetchone()[0])
    unpaid = balances + inventory + pending + checkout
    if isinstance(hold, int):
        reserve = hold
    else:
        reserve = None if hold is None or not hold.strip() else units(hold)
    return dict(total=total, balances=balances, inventory=inventory, pending=pending,
                checkout=checkout, hold=reserve, free=None if reserve is None else total-unpaid-reserve)


def describe(data):
    lines = ["Банк Telegram · Stars", "На счёте бота: " + amount(data["total"]) + " ⭐",
             "Балансы игроков: " + amount(data["balances"]),
             "Инвентарь по цене продажи: " + amount(data["inventory"]),
             "Ожидают подтверждения оплаты: " + amount(data["checkout"]),
             "Выводы в обработке: " + amount(data["pending"])]
    if data["hold"] is None:
        lines.append("Резерв старых обязательств не задан. Покупки, выводы и награды приостановлены.")
    else:
        lines.append("Исключено из игры: " + amount(data["hold"]))
        lines.append("Игровой банк: " + amount(data["total"] - data["hold"]) + " ⭐")
        free = data["free"]
        lines.append(("Свободно: " if free >= 0 else "Дефицит: ") + amount(abs(free)) + " ⭐")
    return "\n".join(lines)


def execute(db, uid, kind, body, key, stock, regular, snapshot, hold):
    # Replayed requests only read their committed result. Never send a second gift.
    if kind not in PROTECTED or db.execute(
            "SELECT 1 FROM operations WHERE uid=? AND key=?", (uid,key)).fetchone():
        return game.operate(db,uid,kind,body,key,stock,regular)
    data = game.account(db,uid)
    free = report(db,snapshot,hold)["free"]
    if free is None:
        raise game.Reject("Идёт сверка банка. Операция приостановлена.")
    if isinstance(hold, int) and kind in ("buy", "upgrade-prepare"):
        gift = game.GIFTS_BY_ID.get(body.get("gift_id" if kind == "buy" else "target_id"))
        if gift and not gift["isNft"] and gift["id"] not in regular:
            raise game.Reject("Telegram сейчас не предлагает этот подарок")
    extra = 0
    if kind == "upgrade-prepare":
        source = next((i for i in data["inventory"] if i["instance_id"] == body.get("instance_id")),None)
        target = game.GIFTS_BY_ID.get(body.get("target_id"))
        if not source or not target:
            raise game.Reject("Проверьте предмет и цель")
        extra = max(0, units(target["price"])-units(source["price"]))
    elif kind == "daily-spin":
        if data["daily_cd"]:
            raise game.Reject("Рулетка доступна раз в 24 часа")
        extra = units(max(8,game.GIFTS_BY_ID["box_25"]["price"],game.GIFTS_BY_ID["heart_15"]["price"]))
        if data["ref_pending_spin"]:
            extra += units(game.REF_SPIN_BONUS_STARS) + units(game.GIFTS_BY_ID["heart_15"]["price"])
    elif kind == "dop-claim":
        extra = units(game.EXTRA_CASE_REWARD_STARS)
    elif kind == "promo":
        row = db.execute("SELECT reward FROM promocodes WHERE code=?", (body.get("code","").strip().upper(),)).fetchone()
        if row:
            extra = units(row["reward"])
    if free < extra:
        raise game.Reject("Недостаточно свободных Stars в банке. Списания не было.")
    return game.operate(db,uid,kind,body,key,stock,regular)
