"""Persistent PostgreSQL backend. SQLite remains available for local offline tests."""
import os
from decimal import Decimal
from pathlib import Path

import mechanics as game


def backend(env):
    url = env.get("DATABASE_URL", "").strip()
    if url:
        if not url.startswith(("postgresql://", "postgres://")):
            raise RuntimeError("Invalid PostgreSQL DATABASE_URL")
        return url
    if env.get("RENDER") or env.get("RENDER_SERVICE_ID") or "DATABASE_URL" in env:
        raise RuntimeError("DATABASE_URL required. Refusing ephemeral storage.")
    return env.get("DB_PATH", "upgrader.db").strip()


def is_pg(target):
    return str(target).startswith(("postgresql://", "postgres://"))


class Row(dict):
    """Existing handlers use both named columns and positional SQLite indexes."""
    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(key)


def row_factory(cursor):
    names = [col.name for col in cursor.description or ()]
    return lambda values: Row(zip(names, (float(v) if isinstance(v, Decimal) else v for v in values)))


class Postgres:
    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, params=()):
        # All statements are static SQL, using the same placeholders as SQLite.
        args = tuple(Decimal(str(v)) if isinstance(v, float) else v for v in params)
        return self.conn.execute(sql.replace("?", "%s"), args or None)


def connect(url):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    options = conninfo_to_dict(url)
    if options.get("host") not in ("127.0.0.1", "::1", "localhost"):
        if options.get("sslmode") not in ("verify-ca", "verify-full"):
            options["sslmode"] = "require"
    options["connect_timeout"] = "8"
    return psycopg.connect(**options, prepare_threshold=None, row_factory=row_factory)


def transaction(target, action, *args):
    if not is_pg(target):
        return game.transaction(target, action, *args)
    with connect(target) as conn:
        db = Postgres(conn)
        db.execute("SET LOCAL lock_timeout = '8s'")
        db.execute("SET LOCAL statement_timeout = '20s'")
        # Equivalent to SQLite BEGIN IMMEDIATE across workers, including stock and referrals.
        db.execute("SELECT pg_advisory_xact_lock(761029303)")
        db.execute("SET LOCAL search_path TO upgrader, pg_catalog")
        return action(db, *args)


def create_schema(db, seed=True):
    schema = Path(__file__).with_name("postgres.sql").read_text(encoding="utf8")
    # No query parameters here. Send the complete DDL in one transaction.
    db.execute(schema)
    if not seed:
        return
    with db.conn.cursor() as cur:
        cur.executemany("INSERT INTO promocodes(code,reward,max_uses) VALUES(%s,%s,%s) "
                        "ON CONFLICT(code) DO NOTHING", game.INITIAL_PROMOS)


def stats(db):
    return db.execute("""SELECT (SELECT count(*) FROM users) AS users,
        (SELECT count(*) FROM payments) AS payments,
        (SELECT count(*) FROM withdrawals WHERE status='pending') AS pending""").fetchone()


def bootstrap(db, allow_empty=False):
    if not db.execute("SELECT to_regclass('upgrader.users')").fetchone()[0]:
        if db.execute("SELECT to_regclass('public.users')").fetchone()[0]:
            if db.execute("SELECT EXISTS(SELECT 1 FROM public.users)").fetchone()[0]:
                raise RuntimeError("Legacy public.users found. Review and migrate before startup.")
        if not allow_empty:
            raise RuntimeError("No upgrader.users. Review backups before setting INIT_EMPTY_DB=1 once.")
    create_schema(db)
    return stats(db)


def initialize(target):
    if is_pg(target):
        if Path(os.getenv("DB_PATH","upgrader.db")).is_file():
            raise RuntimeError("SQLite file exists. Review or import before switching to PostgreSQL.")
        return transaction(target, bootstrap, os.getenv("INIT_EMPTY_DB") == "1")
    if (not Path(target).is_file() or not Path(target).stat().st_size) and (
            os.getenv("GITHUB_REPO") or os.getenv("REQUIRE_EXISTING_DB") == "1"):
        raise RuntimeError("Не найдена прежняя база. Восстановите проверенную копию в DB_PATH.")
    game.initialize(target)
    return transaction(target, stats)


def find_user(db, raw):
    if raw.isdigit():
        return db.execute("SELECT user_id,username,stars FROM users WHERE user_id=?", (int(raw),)).fetchone()
    return db.execute("SELECT user_id,username,stars FROM users WHERE lower(username)=?", (raw.lower(),)).fetchone()


def change_balance(db, uid, op, amount):
    row = find_user(db, str(uid))
    if not row:
        return False, "Игрок не найден", 0.0
    game.adjust(db, uid, amount if op == "add" else -min(amount, row["stars"]))
    return True, row["username"] or str(uid), find_user(db, str(uid))["stars"]


def save_promo(db, code, reward, limit):
    db.execute("""INSERT INTO promocodes(code,reward,max_uses,used_count) VALUES(?,?,?,0)
        ON CONFLICT(code) DO UPDATE SET reward=excluded.reward,max_uses=excluded.max_uses,used_count=0""",
               (code, reward, limit))


def list_promos(db):
    return [tuple(r[i] for i in range(4)) for r in db.execute(
        "SELECT code,reward,max_uses,used_count FROM promocodes ORDER BY rowid DESC LIMIT 25")]


def check_account(db, uid):
    return db.execute("""SELECT stars,deposited_stars,
        (SELECT count(*) FROM payments WHERE uid=users.user_id) AS charges,
        (SELECT count(*) FROM operations WHERE uid=users.user_id) AS actions
        FROM users WHERE user_id=?""", (uid,)).fetchone()
