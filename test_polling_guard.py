import unittest
from unittest.mock import AsyncMock, patch

import polling_guard as pg
from test_api import offline


class Updates:
    pass


class PollingTests(unittest.TestCase):
    @offline
    async def test_new_worker_waits_and_releases_own_lease(self):
        tx = AsyncMock(side_effect=[False, True, None])
        guard = pg.PollingGuard(tx, 42, Updates)
        with patch.object(pg.asyncio, "sleep", new_callable=AsyncMock) as sleep:
            await guard.wait()
            await guard.wait()
        sleep.assert_awaited_once_with(3)
        self.assertEqual(tx.await_count, 2)
        self.assertTrue(guard.ready)
        await guard.close()
        tx.assert_awaited_with(pg.release, 42, guard.holder)
        self.assertFalse(guard.ready)

    @offline
    async def test_db_failure_does_not_dispatch_updates(self):
        tx = AsyncMock(side_effect=[True, ConnectionError()])
        guard = pg.PollingGuard(tx, 42, Updates)
        request = AsyncMock(return_value=True)
        await guard.wait()
        guard.renew_at = 0
        with self.assertRaises(ConnectionError):
            await guard(request, None, Updates())
        request.assert_not_awaited()
        self.assertFalse(guard.ready)
        self.assertTrue(await guard(request, None, "sendGift"))
        request.assert_awaited_once()

    @offline
    async def test_handoff_before_dispatch(self):
        tx = AsyncMock(side_effect=[False, True])
        guard = pg.PollingGuard(tx, 42, Updates)
        request = AsyncMock(return_value=["ok"])
        async def waiting(delay):
            self.assertFalse(guard.ready)
            request.assert_not_awaited()
        with patch.object(pg.asyncio, "sleep", waiting), patch.object(pg.asyncio, "timeout"):
            self.assertEqual(await guard(request, None, Updates()), ["ok"])
        request.assert_awaited_once()
