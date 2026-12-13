"""Read-only Telegram Stars audit. No polling, writes, refunds or balance changes."""
import argparse
import getpass
import warnings
import hashlib
import json
import os
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


def entries(transactions, uid):
    for tx in transactions:
        outgoing = bool(tx.get("receiver"))
        partner = tx.get("receiver") if outgoing else tx.get("source")
        if not partner or partner.get("user", {}).get("id") != uid:
            continue
        kind = partner.get("transaction_type", "unknown")
        if kind == "gift_purchase" and outgoing:
            label = "отправка подарка"
        elif kind == "invoice_payment":
            label = "возврат счёта" if outgoing else "оплата счёта"
        else:
            label = kind
        when = datetime.fromtimestamp(tx["date"],timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        fingerprint = hashlib.sha256(tx["id"].encode()).hexdigest()[:12]
        amount = abs(tx["amount"])
        yield f"{when} | {label} | {'-' if outgoing else '+'}{amount} ⭐ | {fingerprint}"


def request(token, method, **params):
    url = f"https://api.telegram.org/bot{token}/{method}"
    req = Request(url, data=urlencode(params).encode())
    with urlopen(req,timeout=15) as response:
        data = json.load(response)
    if not data.get("ok"):
        raise RuntimeError("Telegram API error")
    return data["result"]


def main():
    warnings.simplefilter("error", getpass.GetPassWarning)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("uid",type=int,nargs="?")
    args = parser.parse_args()
    uid = args.uid or int(input("Telegram ID плательщика: ").strip())
    token = (os.getenv("BOT_TOKEN") or getpass.getpass("BOT_TOKEN (ввод скрыт): ")).strip()
    me = request(token,"getMe")
    print("Бот @" + me["username"])
    offset = count = 0
    while True:
        batch = request(token,"getStarTransactions",offset=offset,limit=100)["transactions"]
        if not batch:
            break
        for line in entries(batch,uid):
            print(line)
            count += 1
        offset += len(batch)
    print(f"Просмотрено {offset}, совпадений {count}. Время UTC. Это операции бота, не игровой остаток.")


if __name__ == "__main__":
    try:
        main()
    except HTTPError as exc:
        raise SystemExit(f"Telegram HTTP {exc.code}. Проверьте токен и доступ.")
    except (URLError,TimeoutError,RuntimeError,ValueError,OSError):
        raise SystemExit("Не удалось завершить проверку. Проверьте соединение и ID.")
