"""Coordinate long polling across rolling deploys, including transaction poolers."""
import asyncio
import logging
import time
from uuid import uuid4


def setup(db):
    # Shared across game modes. No game records or secrets in this schema.
    db.execute("CREATE SCHEMA IF NOT EXISTS upgrader_runtime")
    db.execute("REVOKE ALL ON SCHEMA upgrader_runtime FROM PUBLIC")
    db.execute("""CREATE TABLE IF NOT EXISTS upgrader_runtime.pollers(
        bot_id bigint PRIMARY KEY, holder text NOT NULL, expires timestamptz NOT NULL)""")
    db.execute("REVOKE ALL ON upgrader_runtime.pollers FROM PUBLIC")
    db.execute("ALTER TABLE upgrader_runtime.pollers ENABLE ROW LEVEL SECURITY")


def claim(db, bot_id, holder):
    row = db.execute("""INSERT INTO upgrader_runtime.pollers AS p (bot_id,holder,expires)
        VALUES (?, ?, clock_timestamp() + interval '45 seconds')
        ON CONFLICT (bot_id) DO UPDATE SET holder=excluded.holder,
            expires=clock_timestamp() + interval '45 seconds'
        WHERE p.holder=excluded.holder OR p.expires <= clock_timestamp()
        RETURNING bot_id""", (bot_id, holder)).fetchone()
    return row is not None


def release(db, bot_id, holder):
    db.execute("DELETE FROM upgrader_runtime.pollers WHERE bot_id=? AND holder=?", (bot_id,holder))


class PollingGuard:
    def __init__(self, tx, bot_id, updates_type):
        self.tx = tx
        self.bot_id = bot_id
        self.holder = uuid4().hex
        self.updates_type = updates_type
        self.renew_at = 0
        self.ready = False

    async def wait(self):
        logged = False
        while time.monotonic() >= self.renew_at:
            start = time.monotonic()
            try:
                acquired = await self.tx(claim, self.bot_id, self.holder)
            except Exception:
                self.ready = False
                raise
            if acquired and time.monotonic() - start < 10:
                self.renew_at = start + 10
                if not self.ready:
                    logging.info("Polling lease acquired bot=%s", self.bot_id)
                self.ready = True
                return
            self.ready = False
            if not logged:
                logging.info("Waiting for previous poller bot=%s", self.bot_id)
                logged = True
            await asyncio.sleep(3)

    async def __call__(self, make_request, bot, method):
        if not isinstance(method, self.updates_type):
            return await make_request(bot, method)
        await self.wait()
        # Telegram long poll is 10s. Bound transport delays within the 45s lease.
        async with asyncio.timeout(25):
            return await make_request(bot, method)

    async def close(self):
        self.ready = False
        try:
            await self.tx(release, self.bot_id, self.holder)
        except Exception:
            logging.warning("Polling lease will expire automatically bot=%s", self.bot_id)
