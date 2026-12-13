"""Inspect first. Import one reviewed snapshot into a new private PostgreSQL schema."""
import argparse
from contextlib import closing
import getpass
import warnings
import os
from pathlib import Path
import sqlite3
import tempfile

import mechanics
import storage


COLUMNS = {
    "users": "user_id,username,stars,deposited_stars,inventory,referrer_id,ref_counted,referrals_count,last_daily_spin,dop_progress",
    "referral_links_used": "invited_user_id,referrer_id,created_at",
    "promocodes": "code,reward,max_uses,used_count",
    "promo_activations": "user_id,code",
    "checkout_holds": "query_id,uid,amount,created",
    "payments": "charge,uid,amount,payload,created",
    "operations": "uid,key,kind,params,result,created",
    "withdrawals": "uid,key,item,destination,status,created",
    "stock": "serial,instance,sent",
    "ledger": "uid,delta_cents,balance_cents,created",
}


def summary(db, prefix=""):
    return dict(db.execute(f"""SELECT count(*) AS accounts,
        coalesce(sum(CAST(round(100*stars) AS BIGINT)),0) AS stars_cents,
        coalesce(sum(CAST(round(100*deposited_stars) AS BIGINT)),0) AS deposit_cents
        FROM {prefix}users""").fetchone())


def copy_records(src, dest, prefix, tables):
    before = summary(src,prefix)
    if not before["accounts"]:
        raise RuntimeError("No accounts in source")
    for name, columns in COLUMNS.items():
        if name not in tables:
            continue
        projection = columns
        if prefix and name == "users":
            has_progress = src.execute("""SELECT 1 FROM information_schema.columns
                WHERE table_schema='public' AND table_name='users' AND column_name='dop_progress'""").fetchone()
            if not has_progress:
                projection = columns.replace("dop_progress","0 AS dop_progress")
        order = " ORDER BY rowid" if name in ("ledger","operations","withdrawals") and not prefix else ""
        rows = src.execute(f"SELECT {projection} FROM {prefix}{name}{order}").fetchall()
        marks = ",".join("?" for _ in columns.split(","))
        for row in rows:
            dest.execute(f"INSERT INTO {name}({columns}) VALUES({marks})",
                         tuple(row[col] for col in columns.split(",")))
        if dest.execute(f"SELECT count(*) FROM {name}").fetchone()[0] != len(rows):
            raise RuntimeError(f"Count mismatch for {name}")
    for row in dest.execute("SELECT user_id FROM users").fetchall():
        mechanics.account(dest,row[0])
    if summary(dest) != before:
        raise RuntimeError("Balance mismatch")
    return before


def migrate(db, sqlite_source, apply):
    if db.execute("SELECT to_regclass('upgrader.users')").fetchone()[0]:
        raise RuntimeError("Target already exists. Automatic merging is disabled.")
    if sqlite_source is None:
        source = db
        prefix = "public."
        tables = {r[0] for r in db.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema='public'")}
        if not {"users","promocodes","promo_activations"} <= tables:
            raise RuntimeError("Legacy game schema not found")
        if tables.intersection({"payments","operations","withdrawals","stock","ledger"}):
            raise RuntimeError("Unexpected public tables. Review manually before importing.")
        if apply:
            for name in sorted(tables.intersection(COLUMNS)):
                db.execute(f"LOCK TABLE public.{name} IN SHARE MODE")
    else:
        source = sqlite_source
        prefix = ""
        tables = set(COLUMNS)
    if not apply:
        return summary(source,prefix)
    storage.create_schema(db, seed=False)
    return copy_records(source,db,prefix,tables)


def main():
    warnings.simplefilter("error", getpass.GetPassWarning)
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--public",action="store_true")
    group.add_argument("--sqlite",type=Path)
    parser.add_argument("--apply",action="store_true")
    args = parser.parse_args()
    url = os.getenv("DATABASE_URL") or getpass.getpass("DATABASE_URL: ")
    if not storage.is_pg(url):
        raise SystemExit("PostgreSQL URL required")
    if args.sqlite:
        path = args.sqlite.resolve(strict=True)
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp)/"migration.db"
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as source:
                if not source.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'").fetchone():
                    raise RuntimeError("Missing users table")
                with closing(sqlite3.connect(copy)) as target:
                    source.backup(target)
            mechanics.initialize(copy)
            with closing(sqlite3.connect(copy)) as source:
                source.row_factory = sqlite3.Row
                result = storage.transaction(url,migrate,source,args.apply)
    else:
        result = storage.transaction(url,migrate,None,args.apply)
    print("Imported" if args.apply else "Preview only",result)


if __name__ == "__main__":
    main()
