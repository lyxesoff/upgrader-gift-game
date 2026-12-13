
import asyncio
import logging
import os
import aiosqlite
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message, LabeledPrice, PreCheckoutQuery, WebAppInfo, MenuButtonWebApp
from aiogram.utils.keyboard import InlineKeyboardBuilder

BOT_TOKEN = "9046903041:AAEzqkR1iKykzHv0RP9YndcAiulX4sMzYC0"
WEBAPP_URL = "https://upgrader-gift-game.onrender.com"
DB_PATH = "upgrader.db"

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                stars REAL NOT NULL DEFAULT 100
            )
            """
        )
        await db.commit()


async def get_stars(user_id: int) -> float:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT stars FROM users WHERE user_id = ?", (user_id,))
        row = await cur.fetchone()
        if not row:
            await db.execute("INSERT INTO users (user_id, stars) VALUES (?, 100)", (user_id,))
            await db.commit()
            return 100.0
        return round(float(row[0]), 2)


@dp.message(CommandStart())
async def cmd_start(message: Message):
    await get_stars(message.from_user.id)
    kb = InlineKeyboardBuilder()
    kb.button(text="⚡ Запустить UpgraderGift App", web_app=WebAppInfo(url=WEBAPP_URL))
    await message.answer(
        "⚡ <b>UpgraderGift Mini App</b>\n\n"
        "Улучшай подарки Telegram, выбирай шанс апгрейда и забирай редкие NFT!\n"
        "Нажми кнопку ниже, чтобы открыть приложение:",
        parse_mode="HTML",
        reply_markup=kb.as_markup(),
    )


@dp.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery):
    await query.answer(ok=True)


@dp.message(F.successful_payment)
async def success_pay(message: Message):
    payload = message.successful_payment.invoice_payload
    user_id = message.from_user.id
    await get_stars(user_id)
    if payload.startswith("upg_topup_"):
        amount = int(payload.split("_")[-1])
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE users SET stars = ROUND(stars + ?, 2) WHERE user_id = ?", (amount, user_id))
            await db.commit()
        bal = await get_stars(user_id)
        await message.answer(f"✅ Пополнено на <b>+{amount} ⭐️</b>! Баланс в App: <b>{bal} ⭐️</b>", parse_mode="HTML")


APP_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>UpgraderGift</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; user-select: none; }
  body {
    min-height: 100vh;
    background: radial-gradient(circle at 50% 15%, #1e1b4b 0%, #090d16 70%);
    color: #fff;
    padding: 14px 12px 30px;
  }
  .top-bar {
    display: flex; justify-content: space-between; align-items: center;
    background: rgba(15, 23, 42, 0.85); border: 1px solid rgba(56, 189, 248, 0.25);
    padding: 10px 14px; border-radius: 16px; margin-bottom: 16px;
  }
  .logo { font-size: 17px; font-weight: 900; letter-spacing: 0.5px; }
  .logo span { color: #38bdf8; }
  .bal-box { display: flex; align-items: center; gap: 8px; font-weight: 900; font-size: 14px; }
  .plus-btn {
    width: 28px; height: 28px; border-radius: 50%; border: none;
    background: linear-gradient(135deg, #38bdf8, #2563eb); color: #fff; font-size: 18px; font-weight: 900; cursor: pointer;
  }
  .wheel-wrap {
    position: relative; width: 220px; height: 220px; margin: 10px auto 18px;
    border-radius: 50%; display: flex; align-items: center; justify-content: center;
    box-shadow: 0 0 35px rgba(56, 189, 248, 0.25);
  }
  .wheel-ring {
    position: absolute; inset: 0; border-radius: 50%;
    background: conic-gradient(#22c55e 0deg 144deg, #1e293b 144deg 360deg);
  }
  .wheel-inner {
    position: relative; width: 172px; height: 172px; border-radius: 50%;
    background: #0b1120; display: flex; flex-direction: column; align-items: center; justify-content: center;
    border: 2px solid rgba(255,255,255,0.1); z-index: 2;
  }
  .pointer {
    position: absolute; top: -10px; left: 50%; transform: translateX(-50%);
    border-left: 11px solid transparent; border-right: 11px solid transparent; border-top: 18px solid #fbbf24; z-index: 5;
  }
  .spinner-arm { position: absolute; inset: 0; border-radius: 50%; z-index: 4; }
  .spinner-dot {
    position: absolute; top: 4px; left: 50%; transform: translateX(-50%);
    width: 14px; height: 14px; border-radius: 50%; background: #fff; box-shadow: 0 0 10px #fff;
  }
  .panel {
    background: rgba(15, 23, 42, 0.8); border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 18px; padding: 14px; margin-bottom: 12px;
  }
  .row-between { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; font-size: 13px; font-weight: 800; }
  input {
    width: 100%; background: #090d16; border: 1px solid rgba(56, 189, 248, 0.3);
    color: #fff; padding: 11px; border-radius: 12px; font-size: 15px; font-weight: 900; margin-bottom: 10px; outline: none;
  }
  .targets-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 8px; }
  .target-card {
    background: #0f172a; border: 1px solid rgba(255,255,255,0.12); border-radius: 14px;
    padding: 8px 4px; text-align: center; cursor: pointer; transition: 0.15s;
  }
  .target-card.selected { border-color: #38bdf8; background: rgba(56, 189, 248, 0.18); }
  .target-card img { width: 48px; height: 48px; object-fit: contain; margin-bottom: 4px; }
  .target-card .t-name { font-size: 9px; font-weight: 900; }
  .target-card .t-price { font-size: 11px; font-weight: 900; color: #fbbf24; margin-top: 2px; }
  .btn-upgrade {
    width: 100%; border: none; border-radius: 14px; padding: 14px;
    background: linear-gradient(135deg, #22c55e, #16a34a); color: #fff;
    font-size: 15px; font-weight: 900; cursor: pointer; text-transform: uppercase;
    box-shadow: 0 4px 18px rgba(34, 197, 94, 0.4);
  }
  .btn-upgrade:disabled { opacity: 0.5; cursor: not-allowed; }
  .status-banner {
    text-align: center; font-size: 13px; font-weight: 900; padding: 10px; border-radius: 12px;
    margin-bottom: 12px; display: none;
  }
</style>
</head>
<body>
  <div class="top-bar">
    <div class="logo">UPGRADER<span>GIFT</span></div>
    <div class="bal-box">
      <span id="starsVal">100</span> ⭐️
      <button class="plus-btn" onclick="topUpStars()">+</button>
    </div>
  </div>

  <div class="status-banner" id="statusBanner"></div>

  <div class="wheel-wrap">
    <div class="pointer"></div>
    <div class="wheel-ring" id="wheelRing"></div>
    <div class="spinner-arm" id="spinnerArm"><div class="spinner-dot"></div></div>
    <div class="wheel-inner">
      <div style="font-size:28px;font-weight:900;color:#22c55e;" id="chanceText">50.0%</div>
      <div style="font-size:11px;color:#94a3b8;font-weight:800;">ШАНС УСПЕХА</div>
    </div>
  </div>

  <div class="panel">
    <div class="row-between">
      <span>ТВОЯ СТАВКА (⭐️):</span>
      <span style="color:#38bdf8;" id="multLabel">x2.0</span>
    </div>
    <input type="number" id="betInput" value="50" min="5" oninput="recalcChance()">
    <button class="btn-upgrade" id="upgBtn" onclick="startUpgrade()">⚡ УЛУЧШИТЬ ПОДАРОК</button>
  </div>

  <div class="panel">
    <div class="row-between"><span>ВЫБЕРИ ЦЕЛЕВОЙ ПОДАРОК:</span></div>
    <div class="targets-grid" id="targetsGrid"></div>
  </div>

<script>
const tg = window.Telegram.WebApp;
tg.ready();
tg.expand();

const userId = tg.initDataUnsafe?.user?.id || 999999;
let balance = 100;
let spinning = false;

const TARGETS = [
  { name: "CHILL FLAME", price: 100, img: "https://nft.fragment.com/gift/chillflame-1.medium.jpg" },
  { name: "HEX POT", price: 200, img: "https://nft.fragment.com/gift/hexpot-1.medium.jpg" },
  { name: "TRAPPED HEART", price: 500, img: "https://nft.fragment.com/gift/trappedheart-1.medium.jpg" },
  { name: "KISSED FROG", price: 1200, img: "https://nft.fragment.com/gift/kissedfrog-1.medium.jpg" },
  { name: "ION GEM", price: 2500, img: "https://nft.fragment.com/gift/iongem-1.medium.jpg" },
  { name: "PLUSH PEPE", price: 10000, img: "https://nft.fragment.com/gift/plushpepe-1.medium.jpg" }
];

let selectedTarget = TARGETS[0];

function renderTargets() {
  const grid = document.getElementById("targetsGrid");
  grid.innerHTML = TARGETS.map((t, i) => `
    <div class="target-card ${t.name === selectedTarget.name ? 'selected' : ''}" onclick="selectTarget(${i})">
      <img src="${t.img}">
      <div class="t-name">${t.name}</div>
      <div class="t-price">${t.price} ⭐️</div>
    </div>
  `).join("");
}

function selectTarget(idx) {
  if (spinning) return;
  selectedTarget = TARGETS[idx];
  renderTargets();
  recalcChance();
}

function recalcChance() {
  const bet = parseFloat(document.getElementById("betInput").value) || 0;
  let chance = (bet / selectedTarget.price) * 92;
  if (chance > 85) chance = 85;
  if (chance < 1) chance = 1;
  const mult = bet > 0 ? (selectedTarget.price / bet).toFixed(2) : "0";

  document.getElementById("chanceText").innerText = chance.toFixed(1) + "%";
  document.getElementById("multLabel").innerText = "x" + mult;
  const deg = (chance / 100) * 360;
  document.getElementById("wheelRing").style.background = `conic-gradient(#22c55e 0deg ${deg}deg, #1e293b ${deg}deg 360deg)`;
  return chance;
}

async function syncServer() {
  try {
    const r = await fetch(`/api/stars?user_id=${userId}`);
    const d = await r.json();
    balance = d.stars;
    document.getElementById("starsVal").innerText = balance;
  } catch (e) {}
}

function showStatus(text, isWin) {
  const b = document.getElementById("statusBanner");
  b.innerText = text;
  b.style.display = "block";
  b.style.background = isWin ? "rgba(34, 197, 94, 0.25)" : "rgba(239, 68, 68, 0.25)";
  b.style.border = isWin ? "1px solid #22c55e" : "1px solid #ef4444";
}

async function startUpgrade() {
  if (spinning) return;
  const bet = parseFloat(document.getElementById("betInput").value);
  if (isNaN(bet) || bet < 5) return showStatus("Минимальная ставка 5 ⭐️", false);
  if (bet > balance) return showStatus("Недостаточно ⭐️ на балансе", false);
  if (bet >= selectedTarget.price) return showStatus("Выбери подарок дороже твоей ставки!", false);

  const chance = recalcChance();
  balance = Math.round((balance - bet) * 100) / 100;
  document.getElementById("starsVal").innerText = balance;
  document.getElementById("statusBanner").style.display = "none";

  spinning = true;
  document.getElementById("upgBtn").disabled = true;

  const isWin = (Math.random() * 100) < chance;
  const winZoneDeg = (chance / 100) * 360;
  const stopDeg = isWin
    ? (Math.random() * (winZoneDeg - 8) + 4)
    : (winZoneDeg + 6 + Math.random() * (360 - winZoneDeg - 12));

  const totalDeg = 360 * 6 + stopDeg;
  const arm = document.getElementById("spinnerArm");
  arm.style.transition = "none";
  arm.style.transform = "rotate(0deg)";

  requestAnimationFrame(() => {
    arm.style.transition = "transform 3.6s cubic-bezier(0.12, 0.85, 0.2, 1)";
    arm.style.transform = `rotate(${totalDeg}deg)`;
  });

  setTimeout(async () => {
    spinning = false;
    document.getElementById("upgBtn").disabled = false;
    if (isWin) {
      balance = Math.round((balance + selectedTarget.price) * 100) / 100;
      document.getElementById("starsVal").innerText = balance;
      showStatus(`🎉 УСПЕХ! Получен ${selectedTarget.name} (+${selectedTarget.price} ⭐️)`, true);
    } else {
      showStatus("💥 Неудача! Попробуй еще раз", false);
    }
    await fetch("/api/stars", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: userId, stars: balance })
    }).catch(() => {});
  }, 3750);
}

async function topUpStars() {
  try {
    const r = await fetch(`/api/invoice?amount=100`);
    const d = await r.json();
    if (d.link && tg.openInvoice) {
      tg.openInvoice(d.link, (st) => {
        if (st === "paid") {
          balance += 100;
          document.getElementById("starsVal").innerText = balance;
          showStatus("✅ Баланс пополнен на +100 ⭐️!", true);
        }
      });
    }
  } catch (e) {}
}

renderTargets();
recalcChance();
syncServer();
</script>
</body>
</html>
"""


async def handle_index(request):
    return web.Response(text=APP_HTML, content_type="text/html")


async def api_get_stars(request):
    uid = int(request.query.get("user_id", 0))
    val = await get_stars(uid)
    return web.json_response({"stars": val})


async def api_set_stars(request):
    data = await request.json()
    uid = int(data.get("user_id", 0))
    val = float(data.get("stars", 0))
    await get_stars(uid)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET stars = ? WHERE user_id = ?", (round(val, 2), uid))
        await db.commit()
    return web.json_response({"ok": True})


async def api_invoice(request):
    amount = int(request.query.get("amount", 100))
    link = await bot.create_invoice_link(
        title=f"Пополнение UpgraderGift: {amount} ⭐️",
        description=f"Зачисление {amount} звезд на баланс апгрейдера",
        payload=f"upg_topup_{amount}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label="Stars", amount=amount)],
    )
    return web.json_response({"link": link})


async def start_web():
    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/stars", api_get_stars)
    app.router.add_post("/api/stars", api_set_stars)
    app.router.add_get("/api/invoice", api_invoice)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()


async def main():
    await init_db()
    await start_web()
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text="⚡ Upgrader", web_app=WebAppInfo(url=WEBAPP_URL))
    )
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
