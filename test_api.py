"""Offline API tests. Replace Telegram transport and aiohttp response wrappers only."""
import ast
import re
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import mechanics as game
import storage
import bank
import roles
from test_mechanics import signed


class Rejected(Exception):
    pass


def offline(test):
    """Run immediate mocked awaits without opening event-loop sockets."""
    def run(self):
        task = test(self)
        try:
            task.send(None)
        except StopIteration:
            return
        finally:
            task.close()
        self.fail("A real asynchronous dependency was not mocked")
    return run


async def inline(fn,*args):
    return fn(*args)


class API(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = str(Path(temp.name)/"db")
        game.initialize(self.db)
        self.bot = SimpleNamespace(get_my_star_balance=AsyncMock(return_value=SimpleNamespace(amount=500,nanostar_amount=0)),
                                   send_gift=AsyncMock(return_value=True),
                                   transfer_gift=AsyncMock(return_value=True),
                                   create_invoice_link=AsyncMock(return_value="test_link"))
        import logging
        import re
        import time
        self.env = dict(POLL_GUARD=None,roles=roles,MODE="legacy",OPENING=None,INVOICE_PREFIX="upg",bank=bank,UI_DIR=Path(__file__).resolve().parent,json=json, asyncio=SimpleNamespace(to_thread=inline), game=game, logging=logging, re=re, time=time,
                        bot=self.bot, DATABASE=self.db, storage=storage, os=SimpleNamespace(getenv={"BANK_HOLD_STARS":"0","PAYMENTS_ENABLED":"1"}.get), BOT_TOKEN="test", ADMIN_CHAT_ID=0,
                        BUSINESS_ID="test", MAX_FEE=5, ALLOWED_NFT={"PlushPepe-1"},
                        BOT_USERNAME="test", GIFT_IDS={}, stock={},regular={"heart_15":"heart"},
                        TelegramBadRequest=Rejected, TelegramForbiddenError=Rejected,
                        TelegramRetryAfter=Rejected, LabeledPrice=SimpleNamespace,
                        web=SimpleNamespace(json_response=lambda value,status=200,**kw:(status,value),
                                            Response=SimpleNamespace))
        tree = ast.parse(Path(__file__).with_name("bot.py").read_text(encoding="utf8"))
        names = {"permitted","allowed","payments_ready","bank_hold","api_handler","match_regular","refresh_gifts","settle","deliver","snapshot","tx",
                 "history","handle_index","is_admin_check"}
        tree.body = [n for n in tree.body if getattr(n,"name","") in names or
                     (isinstance(n,ast.Assign) and getattr(n.targets[0],"id","")=="APP_HTML")]
        exec(compile(tree,"bot.py","exec"),self.env)
        game.transaction(self.db,game.credit,1,"charge","upg:1:500","XTR",500)
        game.transaction(self.db,lambda db:db.execute("UPDATE users SET referrals_count=4"))

    async def call(self,kind,key="request-00001",auth=None,**kwargs):
        request = SimpleNamespace(headers={"X-Telegram-Init-Data":signed() if auth is None else auth,
                                  "Idempotency-Key":key},path="/api/"+kind,
                                  query=kwargs,json=AsyncMock(return_value=kwargs))
        return await self.env["api_handler"](request)

    @offline
    async def test_closed_launch(self):
        self.env.update(MODE="pilot",ADMIN_CHAT_ID=3,OPENING=70*bank.UNIT,INVOICE_PREFIX="upg-live-v1")
        tx = self.env["tx"]
        await tx(roles.bootstrap,3)
        self.assertEqual((await self.call("state"))[0],403)
        self.assertEqual((await self.call("invoice",amount="25"))[0],403)
        self.bot.create_invoice_link.assert_not_awaited()
        auth = signed(3)
        self.assertTrue((await self.call("state",auth=auth))[1]["is_owner"])
        # The fixture has 500 in legacy player liabilities, the opening reserve is separate.
        funds = self.bot.get_my_star_balance.return_value
        funds.amount = 570
        self.assertIn("link",(await self.call("invoice",auth=auth,amount="25"))[1])
        payload = self.bot.create_invoice_link.await_args.kwargs["payload"]
        self.assertEqual(payload,"upg-live-v1:3:25")
        with self.assertRaises(game.Reject):
            await tx(game.credit,3,"old","upg:3:25","XTR",25,"upg-live-v1")
        await tx(bank.reserve_checkout,"q",3,25)
        for expected in (True,False):
            self.assertEqual(await tx(game.credit,3,"real",payload,"XTR",25,"upg-live-v1"),expected)
        funds.amount += 25
        self.assertFalse((await self.call("buy",auth=auth,gift_id="bear_15"))[1]["ok"])
        item = (await self.call("buy",auth=auth,gift_id="heart_15"))[1]["purchased"]
        storage.initialize(self.db)
        data = (await self.call("state",auth=auth))[1]
        self.assertEqual((data["stars"],data["inventory"]),(10,[item]))
        self.env["MODE"]="live"
        other = (await self.call("withdraw","wrong-user-01",instance_id=item["instance_id"]))[1]
        self.assertFalse(other["ok"])
        self.bot.send_gift.assert_not_awaited()
        for _ in range(2):
            res = (await self.call("withdraw","owner-gift-01",auth=auth,instance_id=item["instance_id"]))[1]
            self.assertTrue(res["sent"])
        self.bot.send_gift.assert_awaited_once_with(user_id=3,gift_id="heart",text="🎁 Ваш подарок от UpgraderGift!")
        funds.amount -= 15
        report = await tx(bank.report,await bank.read_balance(self.bot,tx),self.env["OPENING"])
        self.assertEqual(report["free"],0)

    @offline
    async def test_bank_gift(self):
        tx = self.env["tx"]
        self.env.update(MODE="live",ADMIN_CHAT_ID=11,OPENING=0)
        await tx(roles.bootstrap,11)
        gift = (await self.call("buy",gift_id="heart_15"))[1]["purchased"]
        async def donate(key="bank-gift-001"):
            return (await self.call("bank-gift",key,instance_id=gift["instance_id"],amount=999))[1]
        for role in ("user","moderator","admin"):
            await tx(roles.assign,11,1,role)
            self.assertEqual((await self.call("state"))[1]["can_fund"],role=="admin")
            if role!="admin":
                self.assertFalse((await donate())["ok"])
        self.env["MODE"]="pilot"
        funds = await bank.read_balance(self.bot,tx)
        before = (await tx(bank.report,funds,0))["free"]
        for _ in range(2):
            r = await donate()
            self.assertEqual((r["amount"],r["stars"],r["inventory"]),(15,485,[]))
        self.assertFalse((await donate("bank-gift-002"))["ok"])
        self.assertEqual((await tx(bank.report,funds,0))["free"],before+15*bank.UNIT)
        await tx(roles.assign,11,1,"user")
        self.assertEqual((await self.call("state"))[0],403)

    @offline
    async def test_permissions(self):
        tx = self.env["tx"]
        self.env["ADMIN_CHAT_ID"]=11
        await tx(roles.bootstrap,11)
        allowed = self.env["permitted"]
        for uid,role in ((2,"admin"),(3,"admin"),(4,"moderator")):
            await tx(roles.assign,11,uid,role)
            event = SimpleNamespace(chat=SimpleNamespace(type="private"),from_user=SimpleNamespace(id=uid))
            self.assertTrue(await allowed(event,"moderator"))
            self.assertEqual(await allowed(event,"admin"),role=="admin")
            self.assertFalse(await allowed(event,"owner"))
            with self.assertRaises(PermissionError):
                await tx(roles.assign,uid,5,"admin")
            event.chat.type="group"
            self.assertFalse(await allowed(event,"moderator"))
            await tx(game.credit,uid,str(uid),f"upg:{uid}:15","XTR",15)
            self.bot.get_my_star_balance.return_value.amount += 15
            gift = (await self.call("buy",auth=signed(uid),gift_id="heart_15"))[1]["purchased"]
            result = (await self.call("withdraw","withdraw-0001",auth=signed(uid),
                           is_owner=True,instance_id=gift["instance_id"]))[1]
            self.assertEqual(result.get("sent",False),role=="admin")
        self.assertEqual(self.bot.send_gift.await_count,2)
        await tx(roles.assign,11,2,"user")
        self.assertEqual(await tx(roles.role,2),"user")
        with self.assertRaises(ValueError):
            await tx(roles.assign,11,11,"admin")
        with self.assertRaises(RuntimeError):
            await tx(roles.bootstrap,2)

    @offline
    async def test_api(self):
        self.assertEqual((await self.call("state",auth=""))[0],401)
        self.assertFalse((await self.call("buy",user_id=2,gift_id="heart_15"))[1]["ok"])
        self.assertEqual((await self.call("invoice",amount="25"))[1]["link"],"test_link")
        self.assertEqual(self.bot.create_invoice_link.await_args.kwargs["payload"],"upg:1:25")
        self.assertFalse((await self.call("invoice",amount="-1"))[1]["ok"])
        item = (await self.call("buy",gift_id="heart_15"))[1]["inventory"][0]
        for _ in range(2):
            status,result = await self.call("withdraw","withdraw-0001",instance_id=item["instance_id"])
            self.assertTrue(result["sent"])
            self.assertEqual(status,200)
        self.bot.send_gift.assert_awaited_once()
        self.assertEqual((await self.call("history"))[1]["withdrawals"][0]["status"],"sent")

    @offline
    async def test_ambiguous_withdrawal(self):
        self.bot.send_gift.side_effect = TimeoutError()
        item = (await self.call("buy",gift_id="heart_15"))[1]["inventory"][0]
        with self.assertLogs(level="ERROR"):
            for _ in range(2):
                result = (await self.call("withdraw","withdraw-0001",instance_id=item["instance_id"]))[1]
                self.assertTrue(result["pending"])
                self.assertEqual(result["inventory"],[])
        self.bot.send_gift.assert_awaited_once()

    @offline
    async def test_rejection(self):
        self.bot.send_gift.side_effect = Rejected()
        item = (await self.call("buy",gift_id="heart_15"))[1]["inventory"][0]
        with self.assertLogs(level="WARNING"):
            result = (await self.call("withdraw","withdraw-0001",instance_id=item["instance_id"]))[1]
        self.assertFalse(result["sent"])
        self.assertEqual(result["inventory"],[item])

    @offline
    async def test_reserved_seventy_and_paid_balance(self):
        self.env.update(MODE="live", OPENING=70*bank.UNIT)
        funds = self.bot.get_my_star_balance.return_value
        funds.amount = 570  # 500 purchased, 70 held
        before = (await self.call("state"))[1]
        with patch.object(game.secrets, "randbelow", return_value=0) as draw:
            denied = (await self.call("daily-spin"))[1]
            self.assertFalse(denied["ok"])
            draw.assert_not_called()
            self.assertEqual(before, (await self.call("state"))[1])
            funds.amount += 25
            first = (await self.call("daily-spin"))[1]
            self.assertTrue(first["ok"])
            self.assertEqual(first["stars"], 500)
            self.assertEqual(first, (await self.call("daily-spin"))[1])
            draw.assert_called_once()
            self.assertFalse((await self.call("daily-spin","daily-second"))[1]["ok"])

    @offline
    async def test_bank(self):
        item = (await self.call("buy",gift_id="heart_15"))[1]["inventory"][0]
        args = dict(instance_id=item["instance_id"],target_id="cake_50")
        funds = self.bot.get_my_star_balance.return_value
        with patch.object(game.secrets,"randbelow",return_value=0) as draw:
            for funds.amount, funds.nanostar_amount in [(500,0),(535,-1)]:
                result = (await self.call("upgrade-prepare","upgrade-00001",**args))[1]
                self.assertFalse(result["ok"])
                self.assertIn("банке",result["error"])
                draw.assert_not_called()
            funds.nanostar_amount = 0
            result = (await self.call("upgrade-prepare","upgrade-00001",**args))[1]
            self.assertTrue(result["win"])
            self.bot.get_my_star_balance.side_effect = TimeoutError()
            self.assertTrue((await self.call("upgrade-prepare","upgrade-00001",**args))[1]["win"])
            draw.assert_called_once()
            self.assertFalse((await self.call("daily-spin","daily-000001"))[1]["ok"])

    @offline
    async def test_checkout_reservations(self):
        tx = self.env["tx"]
        for key in ["first", "first", "second"]:
            await tx(bank.reserve_checkout, key, 1, 100)
        self.bot.get_my_star_balance.return_value.amount = 700
        snapshot = await bank.read_balance(self.bot, tx)
        for charge, expected in [("one",100),("one",100),("two",0)]:
            await tx(game.credit, 1, charge, "upg:1:100", "XTR", 100)
            info = await tx(bank.report, snapshot, "0")
            self.assertEqual(info["checkout"],expected * bank.UNIT)
            self.assertEqual(info["free"],0)

    @offline
    async def test_hold(self):
        for hold in (None, "476", "-1", "bad"):
            self.env["os"].getenv = lambda name: hold
            self.bot.get_my_star_balance.return_value.amount = 1000
            self.assertFalse((await self.call("daily-spin"))[1]["ok"])
        self.env["os"].getenv = lambda name: "475"
        self.assertTrue((await self.call("daily-spin"))[1]["ok"])

    @offline
    async def test_stock(self):
        self.bot.get_my_star_balance.return_value.amount = 100000
        regular = SimpleNamespace(star_count=15,sticker=SimpleNamespace(emoji="🧸"),id="bear")
        self.bot.get_available_gifts = AsyncMock(return_value=SimpleNamespace(gifts=[regular]))
        nft = SimpleNamespace(type="unique",can_be_transferred=True,owned_gift_id="owned",
                              next_transfer_date=None,gift=SimpleNamespace(name="PlushPepe-1"),transfer_star_count=5)
        self.bot.get_business_account_gifts = AsyncMock(return_value=SimpleNamespace(gifts=[nft],next_offset=None))
        await self.env["refresh_gifts"]()
        self.assertEqual(self.env["regular"],{"bear_15":"bear"})
        self.assertEqual((await self.call("state"))[1]["available_nft"],["plushpepe"])
        item = (await self.call("buy",gift_id="heart_15"))[1]["inventory"][0]
        with patch.object(game.secrets,"randbelow",return_value=0):
            result = (await self.call("upgrade-prepare","upgrade-00001",instance_id=item["instance_id"],
                                      target_id="plushpepe"))[1]
        self.assertTrue(result["win"])
        self.assertEqual((await self.call("state"))[1]["available_nft"],[])
        await self.call("withdraw","withdraw-0001",instance_id=result["won_gift"]["instance_id"])
        self.bot.transfer_gift.assert_awaited_once_with(business_connection_id="test",
            owned_gift_id="owned",new_owner_chat_id=1,star_count=5)

    @offline
    async def test_mini_app_markup(self):
        html = (await self.env["handle_index"](None)).text
        markup, script = html.split("<script>")[-2:]
        ids = re.findall(r' id="([^"]+)"', markup)
        self.assertEqual(len(set(ids)), len(ids))
        self.assertFalse(set(re.findall(r'getElementById\("([^"]+)"\)',script))-set(ids))
        self.assertFalse(set(re.findall(r'href="#(i-[a-z]+)"',html))-set(ids))
        self.assertIn("<style>",markup)
        self.assertNotIn('href="style.css"',markup)
        self.assertIn("@media (max-width:350px)",markup)
        self.assertNotIn("__STANDARD__",html)

    @unittest.skipUnless(shutil.which("node"),"Node is not installed")
    @offline
    async def test_client(self):
        html = (await self.env["handle_index"](None)).text
        js = html.split("<script>")[-1].split("</script>")[0]
        prices = sorted({g["price"] for g in game.GIFTS_BY_ID.values()})
        pairs = [[a,b,game.chance_bp(a,b)] for a in prices for b in prices if a<b]
        harness = """
const assert = require('node:assert/strict');
const nodes = {};
const document = {addEventListener(){},querySelectorAll(){return []},
  getElementById(id){return nodes[id]??={style:{},classList:{toggle(){},add(){},remove(){}}}}};
const window = {scrollTo(){},addEventListener(){},Telegram:{WebApp:{ready(){},expand(){},initData:'signed',initDataUnsafe:{user:{id:1}}}}};
const setInterval = ()=>{};
const setTimeout = (f,ms)=>{if (ms===5300) queueMicrotask(f)};
const localStorage = {getItem(){},setItem(){},removeItem(){}};
let inv = [], roundId, requests = [], closed = false, fullReply = false;
async function fetch(url,opts){
  requests.push(url);
  if (closed) return {ok:false,status:403};
  assert.equal(opts.headers["X-Telegram-Init-Data"],"signed");
  let response = {ok:true,inventory:inv,stars:100};
  if(url==="/api/buy" || url==="/api/sell"){
    inv = url.endsWith("buy") ? [{...STANDARD_GIFTS[0],instance_id:"a"}] : [];
    response = {ok:true,stars:inv.length?85:100,inventory:inv,dop_progress:40,sold_price:15};
  }
  if(url==="/api/upgrade-prepare"){
    roundId = opts.headers["Idempotency-Key"];
    assert.equal(JSON.parse(opts.body).instance_id,"a");
    inv = [{...STANDARD_GIFTS[4],instance_id:"b"}];
    response = {ok:true,win:true,chance:25.5};
    if(fullReply) Object.assign(response,{inventory:inv,stars:85,won_gift:inv[0]});
  }
  if(url==="/api/upgrade-finalize"){
    assert.equal(JSON.parse(opts.body).round_id,roundId);
    response = {ok:true,win:true,won_gift:inv[0],inventory:inv};
  }
  return {ok:true,json:async()=>response};
}
"""
        check = """
setImmediate(async()=>{
  for(const [a,b,bp] of pairs) assert.equal(Math.round(calcChanceForPair(a,b)*100),bp);
  closed = true;
  const start = requests.length;
  await loadState();
  assert.equal(requests.length,start+1);
  assert.match(nodes.connectionNote.textContent,/Закрытая проверка/);
  assert.equal(nodes.starsVal.innerText,"—");
  assert.equal(nodes.dailySpinBtn.disabled,true);
  await Promise.all([previewUpgrade(),previewUpgrade()]);
  assert.equal(requests.length,start+1);
  assert.equal(state.currentRotorDeg,137);
  assert.equal(state.upgradingLock,false);
  assert.equal(nodes.upgBtn.disabled,true);
  closed = false;
  await loadState();
  assert.equal(nodes.connectionNote.hidden,true);
  assert.equal(ALL_GIFTS.length,53);
  assert.ok(Math.abs(getBottomGreenRange(1.2).arcDeg-4.32)<0.001);
  inv = [{...STANDARD_GIFTS[0],instance_id:"a"}];
  await loadState();
  openProfileView();
  assert.equal(nodes.profileScreen.style.display,"block");
  assert.equal(nodes.profStarsBig.innerText,100);
  assert.ok(nodes.withdrawReqBanner.innerHTML.includes("Для вывода"));
  state.depositedStars = 76;
  state.referrals = 6;
  updateWithdrawBanner();
  assert.ok(nodes.withdrawReqBanner.innerHTML.includes("Вывод доступен"));
  buildDailyTape({kind:"stars",reward:7});
  const slots = nodes.dailyTape.innerHTML.split('class="drum-slot">').slice(1);
  assert.equal(slots.length,42);
  assert.ok(slots[34].includes("+7 "));
  buildDailyTape({kind:"gift",emoji:"🎁"});
  assert.ok(nodes.dailyTape.innerHTML.split('class="drum-slot">')[35].includes("Подарок"));
  showMainView();
  switchTab("shop");
  setSubFilter("nft");
  assert.ok(nodes.mainGrid.innerHTML.includes("Нет в наличии"));
  switchTab("inv");
  await runUpgrade();
  assert.ok(requests.includes("/api/upgrade-finalize"));
  assert.equal(state.inventory[0].instance_id,"b");
  requests = [];
  await sellGift(0);
  await buyGift(STANDARD_GIFTS[0].id);
  assert.deepEqual(requests,["/api/sell","/api/buy"]);
  assert.equal(state.stars,85);
  assert.equal(state.dopProgress,40);
  fullReply = true;
  requests = [];
  await runUpgrade();
  assert.deepEqual(requests,["/api/upgrade-prepare","/api/state"]);
  assert.equal(state.inventory[0].instance_id,"b");
  assert.equal(state.upgradingLock,false);
});
"""
        result = subprocess.run(["node","-"],input=harness+js+"\nconst pairs="+json.dumps(pairs)+";"+check,
                                capture_output=True,encoding="utf8",timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)


if __name__ == "__main__":
    unittest.main()
