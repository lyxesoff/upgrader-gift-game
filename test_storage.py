import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing

import audit_stars
import mechanics as game
import migrate_db
import storage


class StorageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = str(Path(folder.name)/"source.db")
        game.initialize(self.path)

    def tx(self, fn, *args):
        return storage.transaction(self.path,fn,*args)

    def test_no_silent_fallback(self):
        for env in ({"RENDER":"true"},{"DATABASE_URL":""},{"DATABASE_URL":"bad"}):
            with self.assertRaises(RuntimeError):
                storage.backend(env)
        self.assertTrue(storage.is_pg(storage.backend({"DATABASE_URL":"postgresql://host/db"})))

    def test_audit_scopes_payment_and_gifts(self):
        def entry(uid,kind):
            return {"transaction_type":kind,"user":{"id":uid}}
        rows = [{"id":"sensitive","date":1,"source":entry(12,"invoice_payment"),"amount":100},
                {"id":"second","date":2,"receiver":entry(12,"gift_purchase"),"amount":15},
                {"id":"third","date":3,"receiver":entry(12,"gift_purchase"),"amount":15},
                {"id":"other","date":4,"source":entry(13,"invoice_payment"),"amount":10}]
        result = list(audit_stars.entries(rows,12))
        self.assertEqual(len(result),3)
        self.assertIn("+100",result[0])
        self.assertIn("-15",result[1])
        self.assertNotIn("sensitive",result[0])

    def test_payment_two_gifts_restart_and_import(self):
        self.tx(game.credit,123,"unique","upg:123:100","XTR",100)
        self.tx(lambda db: db.execute("UPDATE users SET referrals_count=4"))
        for i in (1,2):
            result = self.tx(game.operate,123,"buy",{"gift_id":"heart_15"},f"purchase-key-{i}",{}, {})
            item = result["purchased"]
            key = f"withdraw-key-{i}"
            self.tx(game.operate,123,"withdraw",{"instance_id":item["instance_id"]},key,{},{"heart_15":"test"})
            self.tx(game.settle,123,key,True)
        game.initialize(self.path)
        self.assertEqual(self.tx(storage.check_account,123)["stars"],70)
        target = self.path+".target"
        game.initialize(target)
        with closing(sqlite3.connect(self.path)) as source:
            source.row_factory = sqlite3.Row
            def copy(db):
                db.execute("DELETE FROM promocodes")
                return migrate_db.copy_records(source,db,"",set(migrate_db.COLUMNS))
            storage.transaction(target,copy)
        self.assertFalse(storage.transaction(target,game.credit,123,"unique","upg:123:100","XTR",100))
        self.assertEqual(dict(storage.transaction(target,storage.check_account,123)),
                         dict(stars=70,deposited_stars=100,charges=1,actions=4))

    def test_admin_uses_common_database(self):
        self.tx(game.account,123,"Player")
        self.assertEqual(self.tx(storage.find_user,"player")[0],123)
        self.assertEqual(self.tx(storage.change_balance,123,"add",1.25)[2],1.25)
        self.tx(storage.save_promo,"TEST",3,5)
        self.assertIn(("TEST",3,5,0),self.tx(storage.list_promos))
        self.assertEqual(self.tx(storage.stats)["users"],1)
