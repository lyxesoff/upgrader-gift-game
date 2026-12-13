import asyncio
import json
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
                stars REAL NOT NULL DEFAULT 100,
                inventory TEXT NOT NULL DEFAULT '[]'
            )
            """
        )
        # На случай если таблица осталась от старой версии без колонки inventory
        try:
            await db.execute("ALTER TABLE users ADD COLUMN inventory TEXT NOT NULL DEFAULT '[]'")
        except Exception:
            pass
        await db.commit()


async def get_user_data(user_id: int) -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT stars, inventory FROM users WHERE user_id = ?", (user_id,))
        row = await cur.fetchone()
        if not row:
            default_inv = json.dumps([
                {"id": "homemadecake", "name": "HOMEMADE CAKE", "price": 25, "img": "https://nft.fragment.com/gift/homemadecake-1.medium.jpg"}
            ])
            await db.execute(
                "INSERT INTO users (user_id, stars, inventory) VALUES (?, 100, ?)",
                (user_id, default_inv),
            )
            await db.commit()
            return {"stars": 100.0, "inventory": json.loads(default_inv)}
        try:
            inv = json.loads(row[1]) if row[1] else []
        except Exception:
            inv = []
        return {"stars": round(float(row[0]), 2), "inventory": inv}


@dp.message(CommandStart())
async def cmd_start(message: Message):
    await get_user_data(message.from_user.id)
    kb = InlineKeyboardBuilder()
    kb.button(text="🎄 Открыть UpgraderGift App", web_app=WebAppInfo(url=WEBAPP_URL))
    await message.answer(
        "🎄 <b>UpgraderGift — Новогодний Апгрейдер Подарков!</b>\n\n"
        "Покупай классические подарки в магазине, выбирай их в инвентаре и улучшай до редких NFT!\n"
        "Нажми кнопку ниже, чтобы запустить приложение:",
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
    await get_user_data(user_id)
    if payload.startswith("upg_topup_"):
        amount = int(payload.split("_")[-1])
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE users SET stars = ROUND(stars + ?, 2) WHERE user_id = ?", (amount, user_id))
            await db.commit()
        data = await get_user_data(user_id)
        await message.answer(
            f"✅ Баланс пополнен на <b>+{amount} ⭐️</b>!\nТекущий баланс: <b>{data['stars']} ⭐️</b>",
            parse_mode="HTML",
        )


APP_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>UpgraderGift</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
  * {
    box-sizing: border-box;
    margin: 0;
    padding: 0;
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    user-select: none;
    -webkit-tap-highlight-color: transparent;
  }
  body {
    min-height: 100vh;
    background:
      radial-gradient(circle at 50% 0%, rgba(56, 189, 248, 0.25) 0%, transparent 48%),
      radial-gradient(circle at 15% 30%, rgba(251, 191, 36, 0.14) 0%, transparent 40%),
      radial-gradient(circle at 85% 35%, rgba(239, 68, 68, 0.14) 0%, transparent 40%),
      linear-gradient(180deg, #061021 0%, #0b1d3a 48%, #071226 100%);
    background-attachment: fixed;
    color: #fff;
    padding: 12px 12px 32px;
    overflow-x: hidden;
  }

  /* Новогодний атмосферный фон: гирлянда, сугробы, ёлки и падающий снег */
  .xmas-bg {
    position: fixed;
    inset: 0;
    pointer-events: none;
    z-index: 0;
    overflow: hidden;
  }
  .garland-lights {
    position: absolute;
    top: -6px;
    left: 0;
    right: 0;
    height: 18px;
    display: flex;
    justify-content: space-around;
    opacity: 0.85;
  }
  .bulb {
    width: 8px;
    height: 12px;
    border-radius: 50%;
    animation: blink 1.8s infinite alternate;
  }
  .bulb:nth-child(4n+1) { background: #ef4444; box-shadow: 0 0 10px #ef4444; }
  .bulb:nth-child(4n+2) { background: #fbbf24; box-shadow: 0 0 10px #fbbf24; animation-delay: 0.4s; }
  .bulb:nth-child(4n+3) { background: #22c55e; box-shadow: 0 0 10px #22c55e; animation-delay: 0.8s; }
  .bulb:nth-child(4n+4) { background: #38bdf8; box-shadow: 0 0 10px #38bdf8; animation-delay: 1.2s; }
  @keyframes blink { from { opacity: 0.45; } to { opacity: 1; } }

  .snow-hill {
    position: absolute;
    bottom: -20px;
    left: -10%;
    right: -10%;
    height: 110px;
    background: radial-gradient(ellipse at 50% 30%, rgba(224, 242, 254, 0.16) 0%, rgba(15, 23, 42, 0.92) 75%);
    border-top: 1px solid rgba(186, 230, 253, 0.18);
  }
  .tree-deco {
    position: absolute;
    bottom: 18px;
    font-size: 54px;
    opacity: 0.24;
    filter: drop-shadow(0 0 12px rgba(34, 197, 94, 0.4));
  }
  .tree-deco.left { left: 8px; }
  .tree-deco.right { right: 8px; font-size: 46px; }

  #snowCanvas {
    position: fixed;
    inset: 0;
    pointer-events: none;
    z-index: 50;
  }

  .app-wrap {
    position: relative;
    z-index: 2;
    max-width: 460px;
    margin: 0 auto;
  }

  /* Верхняя шапка с кнопкой Профиль */
  .top-bar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    background: rgba(12, 20, 40, 0.85);
    border: 1px solid rgba(148, 197, 255, 0.22);
    padding: 8px 10px;
    border-radius: 16px;
    margin-bottom: 12px;
    backdrop-filter: blur(12px);
  }
  .logo {
    font-size: 15px;
    font-weight: 900;
    letter-spacing: 0.4px;
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .logo span { color: #38bdf8; }
  .top-right {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .profile-btn {
    background: rgba(56, 189, 248, 0.16);
    border: 1px solid rgba(56, 189, 248, 0.35);
    color: #fff;
    border-radius: 12px;
    padding: 5px 10px;
    font-size: 11px;
    font-weight: 900;
    cursor: pointer;
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .bal-pill {
    background: rgba(15, 23, 42, 0.9);
    border: 1px solid rgba(251, 191, 36, 0.35);
    border-radius: 12px;
    padding: 5px 9px;
    font-size: 12px;
    font-weight: 900;
    color: #fbbf24;
    display: flex;
    align-items: center;
    gap: 5px;
  }
  .plus-btn {
    width: 24px;
    height: 24px;
    border-radius: 50%;
    border: none;
    background: linear-gradient(135deg, #38bdf8, #2563eb);
    color: #fff;
    font-size: 16px;
    font-weight: 900;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: center;
  }

  /* Блок выбранных предметов (Мой подарок -> Целевой подарок) */
  .duel-row {
    display: grid;
    grid-template-columns: 1fr auto 1fr;
    align-items: center;
    gap: 8px;
    margin-bottom: 10px;
  }
  .slot-card {
    background: rgba(12, 20, 40, 0.82);
    border: 1px solid rgba(148, 197, 255, 0.22);
    border-radius: 16px;
    padding: 10px 6px;
    text-align: center;
    backdrop-filter: blur(10px);
    min-height: 106px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
  }
  .slot-card.active-left { border-color: rgba(56, 189, 248, 0.55); }
  .slot-card.active-right { border-color: rgba(34, 197, 94, 0.55); }
  .slot-card img { width: 46px; height: 46px; object-fit: contain; margin-bottom: 4px; }
  .slot-card .s-title { font-size: 9px; font-weight: 900; text-transform: uppercase; max-width: 110px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .slot-card .s-price { font-size: 11px; font-weight: 900; color: #fbbf24; margin-top: 2px; }
  .duel-arrow { font-size: 18px; font-weight: 900; color: #38bdf8; }

  /* Колесо апгрейда со стрелкой */
  .wheel-wrap {
    position: relative;
    width: 214px;
    height: 214px;
    margin: 4px auto 14px;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    box-shadow: 0 0 38px rgba(34, 197, 94, 0.22), inset 0 0 20px rgba(0, 0, 0, 0.7);
  }
  .wheel-ring {
    position: absolute;
    inset: 0;
    border-radius: 50%;
    background: conic-gradient(#22c55e 0deg 144deg, #16223b 144deg 360deg);
    border: 3px solid rgba(255, 255, 255, 0.14);
  }
  .wheel-inner {
    position: relative;
    width: 162px;
    height: 162px;
    border-radius: 50%;
    background: radial-gradient(circle, #101c36 0%, #080f1e 100%);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    border: 2px solid rgba(148, 197, 255, 0.18);
    z-index: 2;
  }

  /* Вращающаяся стрелка */
  .arrow-rotor {
    position: absolute;
    inset: 0;
    border-radius: 50%;
    z-index: 6;
  }
  .arrow-pointer {
    position: absolute;
    top: -11px;
    left: 50%;
    transform: translateX(-50%);
    width: 0;
    height: 0;
    border-left: 11px solid transparent;
    border-right: 11px solid transparent;
    border-top: 22px solid #fbbf24;
    filter: drop-shadow(0 0 8px rgba(251, 191, 36, 0.95));
  }
  .arrow-pointer::after {
    content: "";
    position: absolute;
    top: -24px;
    left: -4px;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #fff;
  }

  .btn-upgrade {
    width: 100%;
    border: none;
    border-radius: 14px;
    padding: 13px;
    background: linear-gradient(135deg, #22c55e, #15803d);
    color: #fff;
    font-size: 14px;
    font-weight: 900;
    cursor: pointer;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    box-shadow: 0 5px 18px rgba(34, 197, 94, 0.38);
    margin-bottom: 12px;
  }
  .btn-upgrade:disabled { opacity: 0.45; cursor: not-allowed; }

  /* Переключатель категорий: Инвентарь / Магазин / Цели апгрейда */
  .tabs-bar {
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    gap: 6px;
    background: rgba(10, 17, 34, 0.88);
    border: 1px solid rgba(148, 197, 255, 0.2);
    padding: 5px;
    border-radius: 14px;
    margin-bottom: 10px;
  }
  .tab-btn {
    border: none;
    background: transparent;
    color: #94a3b8;
    font-size: 11px;
    font-weight: 900;
    padding: 8px 4px;
    border-radius: 10px;
    cursor: pointer;
    transition: 0.15s;
  }
  .tab-btn.active {
    background: linear-gradient(135deg, #2563eb, #0284c7);
    color: #fff;
    box-shadow: 0 2px 10px rgba(37, 99, 235, 0.45);
  }

  .panel {
    background: rgba(12, 20, 40, 0.82);
    border: 1px solid rgba(148, 197, 255, 0.18);
    border-radius: 18px;
    padding: 12px;
    backdrop-filter: blur(12px);
  }
  .gifts-grid {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 8px;
  }
  .gift-card {
    background: rgba(15, 25, 48, 0.92);
    border: 1px solid rgba(255, 255, 255, 0.1);
    border-radius: 14px;
    padding: 8px 5px;
    text-align: center;
    cursor: pointer;
    transition: 0.15s;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: space-between;
  }
  .gift-card:active { transform: scale(0.96); }
  .gift-card.selected {
    border-color: #38bdf8;
    background: rgba(56, 189, 248, 0.18);
    box-shadow: 0 0 12px rgba(56, 189, 248, 0.3);
  }
  .gift-card.selected-target {
    border-color: #22c55e;
    background: rgba(34, 197, 94, 0.18);
    box-shadow: 0 0 12px rgba(34, 197, 94, 0.3);
  }
  .gift-card img {
    width: 48px;
    height: 48px;
    object-fit: contain;
    margin-bottom: 4px;
  }
  .gift-card .g-name {
    font-size: 9px;
    font-weight: 900;
    text-transform: uppercase;
    line-height: 1.15;
    margin-bottom: 4px;
  }
  .gift-card .g-price {
    font-size: 10px;
    font-weight: 900;
    color: #fbbf24;
    background: rgba(251, 191, 36, 0.12);
    border: 1px solid rgba(251, 191, 36, 0.25);
    padding: 2px 7px;
    border-radius: 6px;
  }
  .buy-mini-btn {
    margin-top: 5px;
    width: 100%;
    border: none;
    border-radius: 7px;
    padding: 4px 0;
    background: linear-gradient(135deg, #38bdf8, #2563eb);
    color: #fff;
    font-size: 9px;
    font-weight: 900;
    cursor: pointer;
  }
  .sell-mini-btn {
    margin-top: 5px;
    width: 100%;
    border: none;
    border-radius: 7px;
    padding: 4px 0;
    background: rgba(239, 68, 68, 0.25);
    border: 1px solid rgba(239, 68, 68, 0.45);
    color: #fca5a5;
    font-size: 9px;
    font-weight: 900;
    cursor: pointer;
  }

  /* Модалка Профиля */
  .modal-bg {
    position: fixed;
    inset: 0;
    background: rgba(4, 9, 20, 0.85);
    backdrop-filter: blur(8px);
    z-index: 120;
    display: none;
    align-items: center;
    justify-content: center;
    padding: 16px;
  }
  .modal-card {
    background: linear-gradient(180deg, #102042 0%, #091226 100%);
    border: 1px solid rgba(56, 189, 248, 0.4);
    border-radius: 22px;
    padding: 18px;
    max-width: 380px;
    width: 100%;
    box-shadow: 0 12px 40px rgba(0, 0, 0, 0.75);
  }
  .topup-grid {
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 8px;
    margin: 12px 0 14px;
  }
  .topup-item {
    background: rgba(56, 189, 248, 0.14);
    border: 1px solid rgba(56, 189, 248, 0.35);
    border-radius: 12px;
    padding: 11px 8px;
    text-align: center;
    font-size: 13px;
    font-weight: 900;
    color: #fbbf24;
    cursor: pointer;
  }
  .topup-item:active { transform: scale(0.97); }

  .toast {
    position: fixed;
    top: 14px;
    left: 50%;
    transform: translateX(-50%);
    background: rgba(10, 18, 36, 0.96);
    border: 1px solid #38bdf8;
    color: #fff;
    padding: 9px 16px;
    border-radius: 12px;
    font-size: 12px;
    font-weight: 800;
    z-index: 200;
    display: none;
    white-space: nowrap;
  }
</style>
</head>
<body>

<canvas id="snowCanvas"></canvas>

<div class="xmas-bg">
  <div class="garland-lights">
    <div class="bulb"></div><div class="bulb"></div><div class="bulb"></div><div class="bulb"></div>
    <div class="bulb"></div><div class="bulb"></div><div class="bulb"></div><div class="bulb"></div>
    <div class="bulb"></div><div class="bulb"></div><div class="bulb"></div><div class="bulb"></div>
  </div>
  <div class="tree-deco left">🎄</div>
  <div class="tree-deco right">🎄</div>
  <div class="snow-hill"></div>
</div>

<div class="toast" id="toast"></div>

<!-- Модальное окно Профиля и Пополнения -->
<div class="modal-bg" id="profileModal">
  <div class="modal-card">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
      <div style="font-size:16px;font-weight:900;">👤 ПРОФИЛЬ ИГРОКА</div>
      <button onclick="closeProfile()" style="background:none;border:none;color:#94a3b8;font-size:20px;font-weight:900;cursor:pointer;">✕</button>
    </div>

    <div style="background:rgba(15,23,42,0.85);border:1px solid rgba(255,255,255,0.1);border-radius:14px;padding:12px;margin-bottom:12px;">
      <div style="font-size:15px;font-weight:900;" id="profUserName">Игрок</div>
      <div style="font-size:12px;color:#94a3b8;margin-top:4px;">ID: <span id="profUserId">0</span></div>
      <div style="font-size:13px;font-weight:900;color:#fbbf24;margin-top:6px;">Баланс: <span id="profBal">100</span> ⭐️</div>
      <div style="font-size:12px;color:#38bdf8;margin-top:2px;">Подарков в инвентаре: <span id="profInvCount">1</span> шт.</div>
    </div>

    <div style="font-size:11px;font-weight:900;color:#cbd5e1;letter-spacing:0.5px;">ПОПОЛНИТЬ ЗВЁЗДЫ (TELEGRAM STARS):</div>
    <div class="topup-grid">
      <div class="topup-item" onclick="buyStars(50)">+50 ⭐️</div>
      <div class="topup-item" onclick="buyStars(150)">+150 ⭐️</div>
      <div class="topup-item" onclick="buyStars(500)">+500 ⭐️</div>
      <div class="topup-item" onclick="buyStars(1500)">+1500 ⭐️</div>
    </div>

    <button class="btn-upgrade" style="margin-bottom:0;background:linear-gradient(135deg,#2563eb,#1d4ed8);" onclick="closeProfile()">ЗАКРЫТЬ</button>
  </div>
</div>

<div class="app-wrap">
  <!-- Верхняя панель -->
  <div class="top-bar">
    <div class="logo">🎄 UPGRADER<span>GIFT</span></div>
    <div class="top-right">
      <button class="profile-btn" onclick="openProfile()">👤 Профиль</button>
      <div class="bal-pill">
        <span id="starsVal">100</span> ⭐️
        <button class="plus-btn" onclick="openProfile()">+</button>
      </div>
    </div>
  </div>

  <!-- Сравнение: Твой подарок -> Целевой подарок -->
  <div class="duel-row">
    <div class="slot-card active-left" id="leftSlot">
      <div style="font-size:11px;color:#94a3b8;font-weight:800;">Выбери подарок из инвентаря</div>
    </div>
    <div class="duel-arrow">➔</div>
    <div class="slot-card active-right" id="rightSlot">
      <div style="font-size:11px;color:#94a3b8;font-weight:800;">Выбери цель апгрейда</div>
    </div>
  </div>

  <!-- Колесо со стрелкой -->
  <div class="wheel-wrap">
    <div class="wheel-ring" id="wheelRing"></div>
    <div class="arrow-rotor" id="arrowRotor">
      <div class="arrow-pointer"></div>
    </div>
    <div class="wheel-inner">
      <div style="font-size:27px;font-weight:900;color:#22c55e;" id="chanceText">0.0%</div>
      <div style="font-size:10px;color:#94a3b8;font-weight:900;letter-spacing:0.5px;" id="multText">КОЭФ. x0.00</div>
    </div>
  </div>

  <button class="btn-upgrade" id="upgBtn" onclick="runUpgrade()">⚡ УЛУЧШИТЬ ПОДАРОК</button>

  <!-- Выбор категорий: Инвентарь / Цель / Магазин -->
  <div class="tabs-bar">
    <button class="tab-btn active" id="tab-inv" onclick="switchTab('inv')">🎒 Инвентарь (<span id="invBadge">1</span>)</button>
    <button class="tab-btn" id="tab-target" onclick="switchTab('target')">🎯 Цель</button>
    <button class="tab-btn" id="tab-shop" onclick="switchTab('shop')">🛒 Магазин</button>
  </div>

  <div class="panel">
    <div class="gifts-grid" id="mainGrid"></div>
  </div>
</div>

<script>
const tg = window.Telegram.WebApp;
tg.ready();
tg.expand();

const tgUser = tg.initDataUnsafe?.user || { id: 999999, first_name: "Игрок" };
document.getElementById("profUserName").innerText = tgUser.first_name || "Игрок";
document.getElementById("profUserId").innerText = tgUser.id;

// Полная база классических подарков Telegram (без скинов, от самых дешёвых)
const CLASSIC_GIFTS = [
  { id: "bdaycandle", name: "B-DAY CANDLE", price: 15, img: "https://nft.fragment.com/gift/bdaycandle-1.medium.jpg" },
  { id: "deskcalendar", name: "DESK CALENDAR", price: 18, img: "https://nft.fragment.com/gift/deskcalendar-1.medium.jpg" },
  { id: "homemadecake", name: "HOMEMADE CAKE", price: 25, img: "https://nft.fragment.com/gift/homemadecake-1.medium.jpg" },
  { id: "lolpop", name: "LOL POP", price: 30, img: "https://nft.fragment.com/gift/lolpop-1.medium.jpg" },
  { id: "candycane", name: "CANDY CANE", price: 35, img: "https://nft.fragment.com/gift/candycane-1.medium.jpg" },
  { id: "santahat", name: "SANTA HAT", price: 45, img: "https://nft.fragment.com/gift/santahat-1.medium.jpg" },
  { id: "xmasstocking", name: "XMAS STOCKING", price: 50, img: "https://nft.fragment.com/gift/xmasstocking-1.medium.jpg" },
  { id: "jinglebells", name: "JINGLE BELLS", price: 60, img: "https://nft.fragment.com/gift/jinglebells-1.medium.jpg" },
  { id: "snowmittens", name: "SNOW MITTENS", price: 75, img: "https://nft.fragment.com/gift/snowmittens-1.medium.jpg" },
  { id: "gingercookie", name: "GINGER COOKIE", price: 85, img: "https://nft.fragment.com/gift/gingercookie-1.medium.jpg" },
  { id: "partysparkler", name: "PARTY SPARKLER", price: 95, img: "https://nft.fragment.com/gift/partysparkler-1.medium.jpg" },
  { id: "chillflame", name: "CHILL FLAME", price: 110, img: "https://nft.fragment.com/gift/chillflame-1.medium.jpg" },
  { id: "snakebox", name: "SNAKE BOX", price: 130, img: "https://nft.fragment.com/gift/snakebox-1.medium.jpg" },
  { id: "lunarsnake", name: "LUNAR SNAKE", price: 150, img: "https://nft.fragment.com/gift/lunarsnake-1.medium.jpg" },
  { id: "spyagaric", name: "SPY AGARIC", price: 175, img: "https://nft.fragment.com/gift/spyagaric-1.medium.jpg" },
  { id: "hexpot", name: "HEX POT", price: 210, img: "https://nft.fragment.com/gift/hexpot-1.medium.jpg" },
  { id: "jellybunny", name: "JELLY BUNNY", price: 250, img: "https://nft.fragment.com/gift/jellybunny-1.medium.jpg" },
  { id: "evileye", name: "EVIL EYE", price: 300, img: "https://nft.fragment.com/gift/evileye-1.medium.jpg" },
  { id: "tamagadget", name: "TAMA GADGET", price: 360, img: "https://nft.fragment.com/gift/tamagadget-1.medium.jpg" },
  { id: "starnotepad", name: "STAR NOTEPAD", price: 420, img: "https://nft.fragment.com/gift/starnotepad-1.medium.jpg" },
  { id: "lovecandle", name: "LOVE CANDLE", price: 500, img: "https://nft.fragment.com/gift/lovecandle-1.medium.jpg" },
  { id: "cookieheart", name: "COOKIE HEART", price: 580, img: "https://nft.fragment.com/gift/cookieheart-1.medium.jpg" },
  { id: "snowglobe", name: "SNOW GLOBE", price: 690, img: "https://nft.fragment.com/gift/snowglobe-1.medium.jpg" },
  { id: "sleighbell", name: "SLEIGH BELL", price: 820, img: "https://nft.fragment.com/gift/sleighbell-1.medium.jpg" },
  { id: "swagbag", name: "SWAG BAG", price: 950, img: "https://nft.fragment.com/gift/swagbag-1.medium.jpg" },
  { id: "eternalrose", name: "ETERNAL ROSE", price: 1150, img: "https://nft.fragment.com/gift/eternalrose-1.medium.jpg" },
  { id: "trappedheart", name: "TRAPPED HEART", price: 1400, img: "https://nft.fragment.com/gift/trappedheart-1.medium.jpg" },
  { id: "skullflower", name: "SKULL FLOWER", price: 1750, img: "https://nft.fragment.com/gift/skullflower-1.medium.jpg" },
  { id: "electricskull", name: "ELECTRIC SKULL", price: 2200, img: "https://nft.fragment.com/gift/electricskull-1.medium.jpg" },
  { id: "voodoodoll", name: "VOODOO DOLL", price: 2800, img: "https://nft.fragment.com/gift/voodoodoll-1.medium.jpg" },
  { id: "sharptongue", name: "SHARP TONGUE", price: 3500, img: "https://nft.fragment.com/gift/sharptongue-1.medium.jpg" },
  { id: "kissedfrog", name: "KISSED FROG", price: 4200, img: "https://nft.fragment.com/gift/kissedfrog-1.medium.jpg" },
  { id: "iongem", name: "ION GEM", price: 6000, img: "https://nft.fragment.com/gift/iongem-1.medium.jpg" },
  { id: "toybear", name: "TOY BEAR", price: 8500, img: "https://nft.fragment.com/gift/toybear-1.medium.jpg" },
  { id: "scaredcat", name: "SCARED CAT", price: 12000, img: "https://nft.fragment.com/gift/scaredcat-1.medium.jpg" },
  { id: "preciouspeach", name: "PRECIOUS PEACH", price: 18000, img: "https://nft.fragment.com/gift/preciouspeach-1.medium.jpg" },
  { id: "durovscap", name: "DUROV'S CAP", price: 26000, img: "https://nft.fragment.com/gift/durovscap-1.medium.jpg" },
  { id: "plushpepe", name: "PLUSH PEPE", price: 50000, img: "https://nft.fragment.com/gift/plushpepe-1.medium.jpg" }
];

let state = {
  stars: 100,
  inventory: [CLASSIC_GIFTS[2]], // Стартовый подарок Homemade Cake
  selectedInvIdx: 0,
  selectedTargetId: "chillflame",
  activeTab: "inv",
  spinning: false
};

function notify(text) {
  const t = document.getElementById("toast");
  t.innerText = text;
  t.style.display = "block";
  clearTimeout(window._t);
  window._t = setTimeout(() => { t.style.display = "none"; }, 2400);
}

async function loadState() {
  try {
    const r = await fetch(`/api/state?user_id=${tgUser.id}`);
    const d = await r.json();
    state.stars = d.stars;
    state.inventory = d.inventory || [];
    if (state.selectedInvIdx >= state.inventory.length) state.selectedInvIdx = 0;
    refreshAll();
  } catch (e) {
    refreshAll();
  }
}

async function saveState() {
  try {
    await fetch("/api/state", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: tgUser.id,
        stars: state.stars,
        inventory: state.inventory
      })
    });
  } catch (e) {}
}

function openProfile() {
  document.getElementById("profBal").innerText = state.stars;
  document.getElementById("profInvCount").innerText = state.inventory.length;
  document.getElementById("profileModal").style.display = "flex";
}

function closeProfile() {
  document.getElementById("profileModal").style.display = "none";
}

function switchTab(tab) {
  state.activeTab = tab;
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
  document.getElementById(`tab-${tab}`).classList.add("active");
  renderGrid();
}

function getSelectedInvItem() {
  if (!state.inventory.length) return null;
  return state.inventory[state.selectedInvIdx] || state.inventory[0];
}

function getSelectedTargetItem() {
  return CLASSIC_GIFTS.find(g => g.id === state.selectedTargetId) || CLASSIC_GIFTS[11];
}

function updateSlotsAndWheel() {
  document.getElementById("starsVal").innerText = state.stars;
  document.getElementById("invBadge").innerText = state.inventory.length;

  const invItem = getSelectedInvItem();
  const targetItem = getSelectedTargetItem();

  const leftEl = document.getElementById("leftSlot");
  if (invItem) {
    leftEl.innerHTML = `
      <img src="${invItem.img}">
      <div class="s-title">${invItem.name}</div>
      <div class="s-price">${invItem.price} ⭐️</div>
    `;
  } else {
    leftEl.innerHTML = `<div style="font-size:11px;color:#94a3b8;font-weight:800;">Инвентарь пуст.<br>Купи подарок в Магазине!</div>`;
  }

  const rightEl = document.getElementById("rightSlot");
  rightEl.innerHTML = `
    <img src="${targetItem.img}">
    <div class="s-title">${targetItem.name}</div>
    <div class="s-price">${targetItem.price} ⭐️</div>
  `;

  if (!invItem || targetItem.price <= invItem.price) {
    document.getElementById("chanceText").innerText = "0.0%";
    document.getElementById("multText").innerText = "ВЫБЕРИ ЦЕЛЬ ДОРОЖЕ";
    document.getElementById("wheelRing").style.background = "#16223b";
    return 0;
  }

  let chance = (invItem.price / targetItem.price) * 92;
  if (chance > 82) chance = 82;
  if (chance < 1) chance = 1;

  const mult = (targetItem.price / invItem.price).toFixed(2);
  document.getElementById("chanceText").innerText = chance.toFixed(1) + "%";
  document.getElementById("multText").innerText = `КОЭФ. x${mult}`;

  const deg = (chance / 100) * 360;
  document.getElementById("wheelRing").style.background = `conic-gradient(#22c55e 0deg ${deg}deg, #16223b ${deg}deg 360deg)`;
  return chance;
}

function renderGrid() {
  const grid = document.getElementById("mainGrid");

  if (state.activeTab === "inv") {
    if (!state.inventory.length) {
      grid.innerHTML = `
        <div style="grid-column:span 3;text-align:center;padding:18px 8px;">
          <div style="font-size:12px;color:#94a3b8;margin-bottom:10px;">У тебя пока нет подарков в инвентаре</div>
          <button class="buy-mini-btn" style="padding:10px;font-size:11px;" onclick="switchTab('shop')">ПЕРЕЙТИ В МАГАЗИН 🛒</button>
        </div>
      `;
      return;
    }
    grid.innerHTML = state.inventory.map((item, idx) => `
      <div class="gift-card ${idx === state.selectedInvIdx ? 'selected' : ''}" onclick="selectInv(${idx})">
        <img src="${item.img}">
        <div class="g-name">${item.name}</div>
        <div class="g-price">${item.price} ⭐️</div>
        <button class="sell-mini-btn" onclick="event.stopPropagation(); sellGift(${idx})">Продать</button>
      </div>
    `).join("");
  } else if (state.activeTab === "target") {
    grid.innerHTML = CLASSIC_GIFTS.map(g => `
      <div class="gift-card ${g.id === state.selectedTargetId ? 'selected-target' : ''}" onclick="selectTarget('${g.id}')">
        <img src="${g.img}">
        <div class="g-name">${g.name}</div>
        <div class="g-price">${g.price} ⭐️</div>
      </div>
    `).join("");
  } else if (state.activeTab === "shop") {
    grid.innerHTML = CLASSIC_GIFTS.map(g => `
      <div class="gift-card" onclick="buyGift('${g.id}')">
        <img src="${g.img}">
        <div class="g-name">${g.name}</div>
        <div class="g-price">${g.price} ⭐️</div>
        <button class="buy-mini-btn">КУПИТЬ</button>
      </div>
    `).join("");
  }
}

function refreshAll() {
  updateSlotsAndWheel();
  renderGrid();
}

function selectInv(idx) {
  if (state.spinning) return;
  state.selectedInvIdx = idx;
  refreshAll();
}

function selectTarget(id) {
  if (state.spinning) return;
  state.selectedTargetId = id;
  refreshAll();
}

function buyGift(id) {
  if (state.spinning) return;
  const gift = CLASSIC_GIFTS.find(g => g.id === id);
  if (!gift) return;
  if (state.stars < gift.price) {
    notify("Недостаточно ⭐️! Пополни баланс в Профиле");
    return;
  }
  state.stars = Math.round((state.stars - gift.price) * 100) / 100;
  state.inventory.unshift({ ...gift });
  state.selectedInvIdx = 0;
  notify(`Куплен ${gift.name} за ${gift.price} ⭐️!`);
  refreshAll();
  saveState();
}

function sellGift(idx) {
  if (state.spinning) return;
  const item = state.inventory[idx];
  if (!item) return;
  state.inventory.splice(idx, 1);
  state.stars = Math.round((state.stars + item.price) * 100) / 100;
  if (state.selectedInvIdx >= state.inventory.length) state.selectedInvIdx = 0;
  notify(`Продано: +${item.price} ⭐️`);
  refreshAll();
  saveState();
}

function runUpgrade() {
  if (state.spinning) return;
  const invItem = getSelectedInvItem();
  const targetItem = getSelectedTargetItem();

  if (!invItem) {
    notify("Сначала купи подарок в Магазине!");
    switchTab("shop");
    return;
  }
  if (targetItem.price <= invItem.price) {
    notify("Выбери цель дороже твоего подарка!");
    switchTab("target");
    return;
  }

  const chance = updateSlotsAndWheel();
  // Забираем старый подарок из инвентаря перед прокруткой
  state.inventory.splice(state.selectedInvIdx, 1);
  if (state.selectedInvIdx >= state.inventory.length) state.selectedInvIdx = 0;
  refreshAll();

  state.spinning = true;
  document.getElementById("upgBtn").disabled = true;

  const isWin = (Math.random() * 100) < chance;
  const winDeg = (chance / 100) * 360;
  const stopAngle = isWin
    ? (Math.random() * (winDeg - 6) + 3)
    : (winDeg + 6 + Math.random() * (360 - winDeg - 12));

  const totalRotation = 360 * 6 + stopAngle;
  const rotor = document.getElementById("arrowRotor");
  rotor.style.transition = "none";
  rotor.style.transform = "rotate(0deg)";

  requestAnimationFrame(() => {
    rotor.style.transition = "transform 3.6s cubic-bezier(0.12, 0.85, 0.18, 1)";
    rotor.style.transform = `rotate(${totalRotation}deg)`;
  });

  setTimeout(() => {
    state.spinning = false;
    document.getElementById("upgBtn").disabled = false;

    if (isWin) {
      state.inventory.unshift({ ...targetItem });
      state.selectedInvIdx = 0;
      notify(`🎉 УСПЕХ! Выигран ${targetItem.name} (${targetItem.price} ⭐️)!`);
    } else {
      notify("💥 Не повезло! Подарок сгорел");
    }
    refreshAll();
    saveState();
  }, 3750);
}

async function buyStars(amount) {
  try {
    const r = await fetch(`/api/invoice?amount=${amount}`);
    const d = await r.json();
    if (d.link && tg.openInvoice) {
      tg.openInvoice(d.link, (status) => {
        if (status === "paid") {
          state.stars += amount;
          document.getElementById("profBal").innerText = state.stars;
          refreshAll();
          notify(`✅ Баланс пополнен на +${amount} ⭐️!`);
        }
      });
    } else {
      notify("Открой приложение внутри Telegram для оплаты");
    }
  } catch (e) {
    notify("Ошибка создания счёта");
  }
}

/* Анимация падающего снега на фоне */
(function initSnow() {
  const canvas = document.getElementById("snowCanvas");
  const ctx = canvas.getContext("2d");
  let w = canvas.width = window.innerWidth;
  let h = canvas.height = window.innerHeight;

  window.addEventListener("resize", () => {
    w = canvas.width = window.innerWidth;
    h = canvas.height = window.innerHeight;
  });

  const flakes = Array.from({ length: 55 }, () => ({
    x: Math.random() * w,
    y: Math.random() * h,
    r: Math.random() * 2.4 + 1,
    d: Math.random() * 0.8 + 0.4,
    drift: Math.random() * 0.6 - 0.3
  }));

  function drawSnow() {
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "rgba(255, 255, 255, 0.72)";
    ctx.beginPath();
    for (const f of flakes) {
      ctx.moveTo(f.x, f.y);
      ctx.arc(f.x, f.y, f.r, 0, Math.PI * 2);
      f.y += f.d;
      f.x += f.drift;
      if (f.y > h) {
        f.y = -5;
        f.x = Math.random() * w;
      }
      if (f.x > w) f.x = 0;
      if (f.x < 0) f.x = w;
    }
    ctx.fill();
    requestAnimationFrame(drawSnow);
  }
  drawSnow();
})();

loadState();
</script>
</body>
</html>
"""


async def handle_index(request):
    return web.Response(text=APP_HTML, content_type="text/html")


async def api_get_state(request):
    uid = int(request.query.get("user_id", 0))
    data = await get_user_data(uid)
    return web.json_response(data)


async def api_set_state(request):
    body = await request.json()
    uid = int(body.get("user_id", 0))
    stars = float(body.get("stars", 0))
    inv = json.dumps(body.get("inventory", []))
    await get_user_data(uid)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET stars = ?, inventory = ? WHERE user_id = ?",
            (round(stars, 2), inv, uid),
        )
        await db.commit()
    return web.json_response({"ok": True})


async def api_invoice(request):
    amount = int(request.query.get("amount", 100))
    link = await bot.create_invoice_link(
        title=f"Пополнение UpgraderGift: {amount} ⭐️",
        description=f"Зачисление {amount} звезд на баланс UpgraderGift",
        payload=f"upg_topup_{amount}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label="Stars", amount=amount)],
    )
    return web.json_response({"link": link})


async def start_web():
    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/state", api_get_state)
    app.router.add_post("/api/state", api_set_state)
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
