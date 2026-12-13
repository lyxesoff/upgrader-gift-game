"""Persistent PostgreSQL backend. SQLite remains available for local offline tests."""
import atexit
import os
import logging
import time
from threading import Lock
from decimal import Decimal
from pathlib import Path

import mechanics as game
import roles


def mode():
    value = os.getenv("GAME_MODE", "legacy")
    if value not in ("legacy", "pilot", "live"):
        raise RuntimeError("Invalid GAME_MODE")
    return value


def schema_name():
    return "upgrader" if mode() == "legacy" else "upgrader_live"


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


def connection_options(url):
    from psycopg.conninfo import conninfo_to_dict
    options = conninfo_to_dict(url)
    if options.get("host") not in ("127.0.0.1", "::1", "localhost"):
        if options.get("sslmode") not in ("verify-ca", "verify-full"):
            options["sslmode"] = "require"
    options["connect_timeout"] = "8"
    return dict(options, prepare_threshold=None, row_factory=row_factory)


def connect(url):
    import psycopg
    return psycopg.connect(**connection_options(url))


_pool_lock = Lock()
_pool = None
_pool_target = None


def close_pool():
    global _pool, _pool_target
    with _pool_lock:
        pool, _pool, _pool_target = _pool, None, None
    if pool is not None:
        pool.close()


def pool_for(target):
    from psycopg_pool import ConnectionPool
    global _pool, _pool_target
    with _pool_lock:
        if _pool is None:
            _pool = ConnectionPool(kwargs=connection_options(target), min_size=1,
                                   max_size=4, timeout=8, max_idle=90, open=True,
                                   check=ConnectionPool.check_connection)
            _pool_target = target
            atexit.register(close_pool)
        if target != _pool_target:
            raise RuntimeError("Database target changed during runtime")
        return _pool


def transaction(target, action, *args):
    if not is_pg(target):
        return game.transaction(target, action, *args)
    start = time.monotonic()
    # Only the single-DB Render service pools connections. Keep CLI tools isolated.
    source = pool_for(target).connection() if os.getenv("RENDER") else connect(target)
    with source as conn:
        db = Postgres(conn)
        # One round trip for setup. SET LOCAL and the lock expire at commit/rollback.
        db.execute(f"""SET LOCAL lock_timeout = '8s';
            SET LOCAL statement_timeout = '20s';
            SET LOCAL search_path TO {schema_name()}, pg_catalog;
            SELECT pg_advisory_xact_lock(761029303)""")
        ready = time.monotonic()
        result = action(db, *args)
    elapsed = time.monotonic() - start
    if elapsed > 0.25:
        logging.info("DB %s total_ms=%.0f setup_ms=%.0f", action.__name__,
                     elapsed * 1000, (ready - start) * 1000)
    return result


def create_schema(db, seed=True):
    schema = Path(__file__).with_name("postgres.sql").read_text(encoding="utf8")
    # No query parameters here. Send the complete DDL in one transaction.
    db.execute(schema.replace("upgrader", schema_name()))
    db.execute(roles.DDL)
    db.execute(roles.INDEX)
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
    if db.execute("SELECT to_regnamespace('upgrader_live')").fetchone()[0]:
        raise RuntimeError("Live bank exists. Restore GAME_MODE=pilot or live before restarting.")
    if not db.execute("SELECT to_regclass('upgrader.users')").fetchone()[0]:
        if db.execute("SELECT to_regclass('public.users')").fetchone()[0]:
            if db.execute("SELECT EXISTS(SELECT 1 FROM public.users)").fetchone()[0]:
                raise RuntimeError("Legacy public.users found. Review and migrate before startup.")
        if not allow_empty:
            raise RuntimeError("No upgrader.users. Review backups before setting INIT_EMPTY_DB=1 once.")
    create_schema(db)
    return stats(db)


def open_live(db, bot_id, opening_nano, allow_create):
    # The initial reserve belongs to the previous period and is immutable across restarts.
    exists = db.execute("SELECT to_regnamespace('upgrader_live')").fetchone()[0]
    if not exists:
        if not allow_create or opening_nano < 0:
            raise RuntimeError("New live schema requires pilot mode and INIT_EMPTY_DB=1")
        create_schema(db, seed=False)
        db.execute("""CREATE TABLE opening_reserve (
            singleton boolean PRIMARY KEY CHECK(singleton), bot_id bigint NOT NULL,
            nano numeric(30,0) NOT NULL CHECK(nano >= 0), created timestamptz DEFAULT now())""")
        db.execute("INSERT INTO opening_reserve(singleton,bot_id,nano) VALUES(true,?,?)",
                   (bot_id, str(opening_nano)))
    row = db.execute("SELECT bot_id,nano::text FROM opening_reserve WHERE singleton").fetchone()
    if not row or row[0] != bot_id:
        raise RuntimeError("Wrong Telegram bot for this database")
    if exists:
        for table in LIVE_TABLES:
            if not db.execute("SELECT to_regclass(?)", ("upgrader_live." + table,)).fetchone()[0]:
                raise RuntimeError("Missing live table: " + table)
    db.execute("REVOKE ALL ON SCHEMA upgrader_live FROM PUBLIC")
    db.execute("REVOKE ALL ON ALL TABLES IN SCHEMA upgrader_live FROM PUBLIC")
    for role in ("anon", "authenticated", "service_role"):
        if db.execute("SELECT 1 FROM pg_roles WHERE rolname=?", (role,)).fetchone():
            db.execute(f"REVOKE ALL ON SCHEMA upgrader_live FROM {role}")
            db.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA upgrader_live FROM {role}")
            db.execute(f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA upgrader_live FROM {role}")
    for table in LIVE_TABLES:
        db.execute(f"ALTER TABLE upgrader_live.{table} ENABLE ROW LEVEL SECURITY")
    roles.bootstrap(db, int(os.environ["ADMIN_ID"]))
    return dict(stats(db), opening=int(row[1]))


LIVE_TABLES = ("staff_roles", "users", "referral_links_used", "promocodes", "promo_activations",
               "operations", "payments", "withdrawals", "ledger", "stock", "checkout_holds",
               "opening_reserve")


def initialize_live(target, bot_id, opening_nano):
    if not is_pg(target) or mode() == "legacy":
        raise RuntimeError("Live bank requires PostgreSQL and GAME_MODE=pilot or live")
    return transaction(target, open_live, bot_id, opening_nano,
                       mode() == "pilot" and os.getenv("INIT_EMPTY_DB") == "1")


def initialize(target):
    if mode() != "legacy":
        raise RuntimeError("Use initialize_live for the live bank")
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
