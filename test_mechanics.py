import hashlib
import hmac
import json
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

import mechanics as m


def signed(uid=1, age=0, token="test"):
    params = dict(auth_date=str(int(time.time())-age),user=json.dumps({"id":uid}),query_id="a+b")
    secret = hmac.new(b"WebAppData",token.encode(),hashlib.sha256).digest()
    data = "\n".join(f"{k}={params[k]}" for k in sorted(params))
    return urlencode(dict(params,hash=hmac.digest(secret,data.encode(),"sha256").hex()))


class Mechanics(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = str(Path(temp.name)/"test.db")
        m.initialize(self.path)
        self.stock = {}
        self.regular = {"heart_15":"heart"}
        self.tx(m.credit,1,"order","upg:1:500","XTR",500)

    def tx(self, fn, *args):
        return m.transaction(self.path,fn,*args)

    def op(self, kind, key=None, uid=1, **body):
        return self.tx(m.operate,uid,kind,body,key or uuid4().hex,self.stock,self.regular)

    def buy(self, gid="heart_15"):
        return self.op("buy",gift_id=gid)["purchased"]["instance_id"]

    def state(self):
        return self.tx(m.account,1)

    def allow(self):
        self.tx(lambda db:db.execute("UPDATE users SET referrals_count=4 WHERE user_id=1"))

    def test_auth(self):
        self.assertEqual(m.authenticate(signed(),"test")["id"],1)
        for raw in (signed(age=3700),signed(token="other"),signed()+"&auth_date=1",signed(age=-90)):
            with self.assertRaises(m.Reject):
                m.authenticate(raw,"test")

    def test_old_inventory_survives_restart(self):
        self.tx(m.save_inv,1,[m.GIFTS_BY_ID["heart_15"]]*2)
        m.initialize(self.path)
        a,b = self.state()["inventory"]
        self.assertNotEqual(a["instance_id"],b["instance_id"])
        m.initialize(self.path)
        self.assertEqual(self.state()["inventory"],[a,b])
        self.assertEqual(m.transaction(self.path+".startup.bak",m.account,1)["stars"],500)

    def test_corrupt_inventory_not_overwritten(self):
        self.tx(lambda db:db.execute("UPDATE users SET inventory='broken'"))
        with self.assertRaises(ValueError):
            self.buy()
        self.assertEqual(self.tx(lambda db:db.execute("SELECT inventory FROM users").fetchone()[0]),"broken")

    def test_charges(self):
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(lambda _:self.tx(m.credit,1,"2","upg:1:50","XTR",50),range(12)))
        self.assertEqual(sum(results),1)
        self.assertEqual(self.state()["deposited_stars"],550)
        for payload,currency in (("upg:2:50","XTR"),("upg:1:51","XTR"),("upg:1:50","USD")):
            with self.assertRaises(m.Reject):
                self.tx(m.credit,1,"3",payload,currency,50)
        self.assertEqual(self.state()["stars"],550)

    def test_concurrent_buy_sell(self):
        key = uuid4().hex
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda _:self.op("buy",key,gift_id="heart_15"),range(15)))
        self.assertEqual(self.state()["stars"],485)
        item = self.state()["inventory"][0]["instance_id"]
        self.buy("cake_50")
        def sell(_):
            try:
                return self.op("sell",instance_id=item)["ok"]
            except m.Reject:
                return False
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(sell,range(16))),1)
        self.assertEqual(self.state()["stars"],450)
        self.assertEqual(self.state()["inventory"][0]["id"],"cake_50")

    def test_no_overdraft(self):
        def buy(_):
            try:
                self.buy("ring_100")
                return True
            except m.Reject:
                return False
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(buy,range(22))),5)
        self.assertEqual(self.state()["stars"],0)

    def test_round_recovery(self):
        self.assertEqual(m.chance_bp(15,95000),120)
        self.assertEqual(m.chance_bp(99,100),8000)
        for roll,won in ((2549,True),(2550,False)):
            data = dict(instance_id=self.buy(),target_id="cake_50",hit_green=not won)
            key = uuid4().hex
            with patch.object(m.secrets,"randbelow",return_value=roll) as rng:
                for _ in range(2):
                    self.assertEqual(self.op("upgrade-prepare",key,**data)["win"],won)
                rng.assert_called_once_with(10000)
            result = self.op("upgrade-finalize",round_id=key)
            self.assertEqual(result["win"],won)
            with self.assertRaises(m.Reject):
                self.op("upgrade-finalize",uid=2,round_id=key)
        self.assertEqual([i["id"] for i in self.state()["inventory"]],["cake_50"])

    def test_nft_stock(self):
        self.allow()
        item = self.buy()
        data = dict(instance_id=item,target_id="plushpepe")
        with self.assertRaises(m.Reject):
            self.op("upgrade-prepare",**data)
        self.assertEqual(self.state()["inventory"][0]["instance_id"],item)
        self.stock["PlushPepe-12"] = dict(id="plushpepe",owned_gift_id="123",star_count=0)
        with patch.object(m.secrets,"randbelow",return_value=0):
            prize = self.op("upgrade-prepare",**data)["won_gift"]
        self.assertEqual(prize["serial"],"PlushPepe-12")
        other = self.buy()
        with self.assertRaises(m.Reject):
            self.op("upgrade-prepare",instance_id=other,target_id="plushpepe")
        request = self.op("withdraw",instance_id=prize["instance_id"])
        self.assertEqual(request["_send"]["owned_gift_id"],"123")
        self.tx(m.settle,1,request["withdrawal_id"],True)
        with self.assertRaises(m.Reject):
            self.op("upgrade-prepare",instance_id=other,target_id="plushpepe")

    def test_withdraw_retry(self):
        item = self.buy()
        with self.assertRaises(m.Reject):
            self.op("withdraw",instance_id=item)
        self.allow()
        key = uuid4().hex
        self.assertIn("_send",self.op("withdraw",key,instance_id=item))
        self.assertNotIn("_send",self.op("withdraw",key,instance_id=item))
        with self.assertRaises(m.Reject):
            self.op("sell",instance_id=item)
        self.tx(m.settle,1,key,False)
        self.assertEqual(self.state()["inventory"][0]["instance_id"],item)
        with self.assertRaises(m.Reject):
            self.tx(m.settle,1,key,False)
        self.assertNotIn("_send",self.op("withdraw",key,instance_id=item))

    def test_referrals(self):
        self.tx(m.account,2,"friend",1)
        self.op("daily-spin",uid=2)
        with self.assertRaises(m.Reject):
            self.op("daily-spin",uid=2)
        self.assertEqual(self.state()["stars"],515)
        self.op("sell",instance_id=self.state()["inventory"][0]["instance_id"])
        self.assertEqual(self.op("friend-gift")["credited_friends"],1)
        self.assertEqual(self.state()["inventory"],[])

    def test_legacy_schema(self):
        path = self.path + ".legacy"
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE users(user_id INTEGER PRIMARY KEY, stars REAL, inventory TEXT, rig_mode TEXT)")
        db.execute("INSERT INTO users VALUES(1,27.5,?,'lose_always')",
                   (json.dumps([m.GIFTS_BY_ID["heart_15"]]),))
        db.commit()
        db.close()
        m.initialize(path)
        data = m.transaction(path,m.account,1)
        self.assertEqual(data["stars"],27.5)
        self.assertNotIn("rig_mode",data)
        with patch.object(m.secrets,"randbelow",return_value=0):
            result = m.transaction(path,m.operate,1,"upgrade-prepare",dict(
                instance_id=data["inventory"][0]["instance_id"],target_id="cake_50"),
                uuid4().hex,{}, {})
        self.assertTrue(result["win"])

    def test_promo_limit_concurrency(self):
        self.tx(lambda db: db.execute("INSERT INTO promocodes VALUES('ONE',25,1,0)"))
        def activate(uid):
            try:
                return self.op("promo",uid=uid,code="ONE")["ok"]
            except m.Reject:
                return False
        with ThreadPoolExecutor(6) as pool:
            self.assertEqual(sum(pool.map(activate,range(2,14))),1)

    def test_bonuses(self):
        self.op("promo",code="SNOW15")
        with self.assertRaises(m.Reject):
            self.op("promo",code="SNOW15")
        self.tx(m.adjust,1,0,100)
        self.op("dop-claim")
        with self.assertRaises(m.Reject):
            self.op("dop-claim")
        self.assertEqual(self.state()["stars"],525)


if __name__ == "__main__":
    unittest.main()
