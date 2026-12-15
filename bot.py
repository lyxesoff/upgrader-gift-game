import asyncio
import os
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command, CommandObject
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    WebAppInfo,
)

TOKEN = os.getenv("BOT_TOKEN")
WEBAPP_URL = os.getenv("RENDER_EXTERNAL_URL", "https://nftgiftupgrader.onrender.com")
ADMIN_USERNAME = "huylop"

REQUIRED_REFERRALS_FOR_WITHDRAW = 4
REQUIRED_TOPUP_FOR_WITHDRAW = 43

if not TOKEN:
    raise RuntimeError("Не найдена переменная окружения BOT_TOKEN")

bot = Bot(token=TOKEN)
dp = Dispatcher()

bot_state = {
    "bank": 0,
    "rig_mode": "neutral",
    "maintenance": False,
}

# {user_id: {"username": str, "balance": int, "topup_total": int, "referrals": int, "referred_by": int | None, "inventory": list[dict]}}
users_db: dict[int, dict] = {}
promocodes_db: dict[str, dict] = {}
admin_awaiting: dict[int, str] = {}

# Подарки, скинутые ботом в чат: {gift_id: {"owner_id": int | None, "title": str, "emoji": str, "stars": int, "sold": bool}}
dropped_gifts_db: dict[str, dict] = {}
gift_counter = 0


def is_admin(username: str | None) -> bool:
    return bool(username and username.lstrip("@").lower() == ADMIN_USERNAME)


def ensure_user(user_id: int, username: str | None = None, ref_id: int | None = None) -> dict:
    clean_name = (username or "").lstrip("@")
    if user_id not in users_db:
        valid_ref = ref_id if (ref_id and ref_id != user_id and ref_id in users_db) else None
        users_db[user_id] = {
            "username": clean_name,
            "balance": 0,
            "topup_total": 0,
            "referrals": 0,
            "referred_by": valid_ref,
            "inventory": [],
        }
        if valid_ref is not None:
            users_db[valid_ref]["referrals"] += 1
    else:
        if clean_name:
            users_db[user_id]["username"] = clean_name
    return users_db[user_id]


def find_user_by_target(target: str) -> tuple[int, dict] | None:
    clean = target.strip().lstrip("@")
    if clean.isdigit():
        uid = int(clean)
        if uid in users_db:
            return uid, users_db[uid]
    low = clean.lower()
    for uid, data in users_db.items():
        if data.get("username", "").lower() == low:
            return uid, data
    return None


def rig_label(mode: str) -> str:
    if mode == "plus":
        return "В ПЛЮС (+)"
    if mode == "minus":
        return "В МИНУС (-)"
    return "ОБЫЧНЫЙ (0)"


def maint_label(enabled: bool) -> str:
    return "ВКЛЮЧЕНЫ 🔴" if enabled else "ВЫКЛЮЧЕНЫ 🟢"


def user_start_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⚡ Открыть UPGRADERGIFT",
                    web_app=WebAppInfo(url=WEBAPP_URL),
                )
            ]
        ]
    )


def gift_drop_keyboard(gift_id: str, stars: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"⭐ Продать за {stars} ⭐",
                    callback_data=f"sell_gift:{gift_id}",
                )
            ]
        ]
    )


def admin_panel_keyboard() -> InlineKeyboardMarkup:
    maint_btn_text = (
        "🟢 Закончить техработы" if bot_state["maintenance"] else "🔴 Начать техработы"
    )
    maint_btn_cb = "adm_maint_off" if bot_state["maintenance"] else "adm_maint_on"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📈 Подкрут в +", callback_data="adm_rig_plus"),
                InlineKeyboardButton(text="📉 Подкрут в -", callback_data="adm_rig_minus"),
                InlineKeyboardButton(text="⚖️ Сброс", callback_data="adm_rig_zero"),
            ],
            [
                InlineKeyboardButton(text="💸 Выдать баланс игроку", callback_data="adm_give_bal"),
                InlineKeyboardButton(text="🏦 Пополнить казну бота", callback_data="adm_add_bank"),
            ],
            [
                InlineKeyboardButton(text="🎟️ Создать промокод", callback_data="adm_make_promo"),
                InlineKeyboardButton(text="📋 Список промокодов", callback_data="adm_list_promo"),
            ],
            [
                InlineKeyboardButton(text=maint_btn_text, callback_data=maint_btn_cb),
            ],
        ]
    )


def format_admin_text() -> str:
    return (
        "👑 <b>АДМИН-ПАНЕЛЬ (@huylop)</b>\n\n"
        f"🏦 Баланс бота: <b>{bot_state['bank']} ⭐</b>\n"
        f"🎲 Режим подкрута: <b>{rig_label(bot_state['rig_mode'])}</b>\n"
        f"🛠️ Техработы: <b>{maint_label(bot_state['maintenance'])}</b>\n"
        f"👥 Игроков в базе: <b>{len(users_db)}</b>"
    )


async def send_sellable_gift_drop(
    chat_id: int,
    emoji: str,
    title: str,
    stars: int,
    owner_id: int | None = None,
) -> None:
    global gift_counter
    gift_counter += 1
    gift_id = f"g_{gift_counter}"
    dropped_gifts_db[gift_id] = {
        "owner_id": owner_id,
        "title": title,
        "emoji": emoji,
        "stars": stars,
        "sold": False,
    }
    await bot.send_message(
        chat_id=chat_id,
        text=(
            f"🎁 <b>Подарок от бота:</b> {emoji} <b>{title}</b>\n"
            f"Цена продажи: <b>{stars} ⭐</b>\n\n"
            f"Нажмите кнопку ниже, чтобы продать подарок и зачислить звёзды на баланс."
        ),
        parse_mode="HTML",
        reply_markup=gift_drop_keyboard(gift_id, stars),
    )


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>UPGRADERGIFT</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
  :root {
    --bg-base: #06070a;
    --bg-vignette: radial-gradient(circle at 50% 0%, #161822 0%, #090a0f 52%, #050608 100%);
    --card-bg: rgba(15, 17, 24, 0.92);
    --card-elev: rgba(22, 25, 35, 0.96);
    --hairline: rgba(255, 255, 255, 0.08);
    --hairline-strong: rgba(255, 255, 255, 0.16);
    --gold: #eab308;
    --gold-bright: #facc15;
    --gold-dim: rgba(234, 179, 8, 0.12);
    --accent-steel: #6366f1;
    --text-main: #f3f4f6;
    --text-sub: #8b92a5;
  }

  * {
    box-sizing: border-box;
    margin: 0;
    padding: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Inter", "SF Pro Display", "Segoe UI", Roboto, sans-serif;
    -webkit-tap-highlight-color: transparent;
    user-select: none;
  }

  body {
    background: var(--bg-vignette);
    color: var(--text-main);
    min-height: 100vh;
    overflow-x: hidden;
    padding: 12px 12px 86px;
    position: relative;
  }

  .snow-layer {
    position: fixed;
    inset: 0;
    pointer-events: none;
    z-index: 1;
    overflow: hidden;
  }

  .flake {
    position: absolute;
    top: -16px;
    color: rgba(210, 218, 235, 0.36);
    animation: snowFall linear infinite;
  }

  @keyframes snowFall {
    0% { transform: translate3d(0, -16px, 0) rotate(0deg); }
    50% { transform: translate3d(12px, 50vh, 0) rotate(180deg); }
    100% { transform: translate3d(-10px, 108vh, 0) rotate(360deg); }
  }

  .maint-overlay {
    display: none;
    position: fixed;
    inset: 0;
    background: #050608;
    z-index: 100;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
    padding: 24px;
  }

  .maint-overlay.show { display: flex; }

  .container {
    position: relative;
    z-index: 2;
    max-width: 440px;
    margin: 0 auto;
  }

  .header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    background: var(--card-bg);
    border: 1px solid var(--hairline);
    backdrop-filter: blur(18px);
    border-radius: 16px;
    padding: 9px 11px;
    margin-bottom: 12px;
  }

  .brand {
    display: flex;
    align-items: center;
    gap: 7px;
    font-weight: 800;
    font-size: 12px;
    letter-spacing: 0.7px;
    text-transform: uppercase;
  }

  .brand-icon {
    width: 26px;
    height: 26px;
    border-radius: 8px;
    background: linear-gradient(145deg, #232736, #101218);
    border: 1px solid var(--hairline-strong);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 13px;
    color: var(--gold);
  }

  .santa-trigger { font-size: 16px; cursor: pointer; opacity: 0.9; }

  .header-right { display: flex; align-items: center; gap: 6px; }

  .pill-btn {
    background: var(--card-elev);
    border: 1px solid var(--hairline);
    color: var(--text-main);
    border-radius: 11px;
    padding: 6px 10px;
    font-size: 11px;
    font-weight: 700;
    cursor: pointer;
    letter-spacing: 0.2px;
  }

  .balance-pill {
    display: flex;
    align-items: center;
    gap: 6px;
    background: var(--gold-dim);
    border: 1px solid rgba(234, 179, 8, 0.32);
    border-radius: 11px;
    padding: 4px 5px 4px 9px;
    color: var(--gold-bright);
    font-weight: 800;
    font-size: 12px;
  }

  .add-star-btn {
    width: 22px;
    height: 22px;
    border-radius: 7px;
    border: 1px solid rgba(234, 179, 8, 0.45);
    background: linear-gradient(180deg, #eab308, #ca8a04);
    color: #090a0f;
    font-weight: 900;
    font-size: 14px;
    line-height: 1;
    cursor: pointer;
  }

  .view { display: none; animation: fadeIn 0.2s ease; }
  .view.active { display: block; }

  @keyframes fadeIn {
    from { opacity: 0; transform: translateY(4px); }
    to { opacity: 1; transform: translateY(0); }
  }

  .slots-grid {
    display: grid;
    grid-template-columns: 1fr 18px 1fr;
    align-items: center;
    gap: 6px;
    margin-bottom: 14px;
  }

  .slot-box {
    background: var(--card-bg);
    border: 1px solid var(--hairline);
    border-radius: 16px;
    height: 116px;
    padding: 10px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
    cursor: pointer;
  }

  .slot-box.target {
    border-color: rgba(234, 179, 8, 0.28);
    background: linear-gradient(175deg, rgba(234, 179, 8, 0.06), rgba(15, 17, 24, 0.96));
  }

  .slot-ico { font-size: 32px; margin-bottom: 5px; }
  .slot-name { font-size: 10px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.4px; }
  .slot-val { font-size: 11px; font-weight: 800; color: var(--gold-bright); margin-top: 3px; }
  .slot-divider { text-align: center; color: var(--text-sub); font-size: 15px; font-weight: 700; }

  .radar-stage {
    position: relative;
    width: 228px;
    height: 228px;
    margin: 6px auto 14px;
    display: flex;
    align-items: center;
    justify-content: center;
  }

  .radar-ring {
    width: 100%;
    height: 100%;
    border-radius: 50%;
    background: conic-gradient(
      from 0deg,
      rgba(234, 179, 8, 0.92) 0deg var(--win-angle, 90deg),
      rgba(255, 255, 255, 0.05) var(--win-angle, 90deg) 360deg
    );
    padding: 14px;
    box-shadow: 0 0 36px rgba(0, 0, 0, 0.65);
  }

  .radar-core {
    width: 100%;
    height: 100%;
    border-radius: 50%;
    background: radial-gradient(circle at top, #181b26 0%, #090a0f 100%);
    border: 1px solid var(--hairline);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
  }

  .radar-percent { font-size: 29px; font-weight: 900; letter-spacing: -0.5px; }
  .radar-caption { font-size: 10px; color: var(--text-sub); margin-top: 3px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; }

  .radar-needle-wrap {
    position: absolute;
    inset: 0;
    border-radius: 50%;
    transform: rotate(0deg);
    transition: transform 4.2s cubic-bezier(0.11, 0.89, 0.14, 1);
    pointer-events: none;
  }

  .radar-needle {
    position: absolute;
    top: -5px;
    left: 50%;
    transform: translateX(-50%);
    width: 0;
    height: 0;
    border-left: 9px solid transparent;
    border-right: 9px solid transparent;
    border-top: 17px solid var(--gold-bright);
  }

  .presets-bar {
    display: grid;
    grid-template-columns: repeat(7, 1fr);
    gap: 5px;
    margin-bottom: 10px;
  }

  .preset-btn {
    background: var(--card-bg);
    border: 1px solid var(--hairline);
    color: var(--text-sub);
    border-radius: 9px;
    padding: 8px 0;
    font-size: 11px;
    font-weight: 800;
    cursor: pointer;
  }

  .preset-btn.active {
    background: var(--gold-dim);
    border-color: rgba(234, 179, 8, 0.5);
    color: var(--gold-bright);
  }

  .sub-hint { text-align: center; font-size: 11px; color: var(--text-sub); margin-bottom: 9px; }

  .primary-btn {
    width: 100%;
    padding: 13px 16px;
    border-radius: 14px;
    border: 1px solid rgba(234, 179, 8, 0.45);
    background: linear-gradient(180deg, #facc15 0%, #ca8a04 100%);
    color: #07080b;
    font-size: 13px;
    font-weight: 900;
    text-transform: uppercase;
    letter-spacing: 0.4px;
    cursor: pointer;
    margin-bottom: 8px;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
  }

  .primary-btn:disabled { opacity: 0.45; cursor: not-allowed; }

  .ghost-btn {
    width: 100%;
    padding: 11px 14px;
    border-radius: 14px;
    background: var(--card-bg);
    border: 1px solid var(--hairline);
    color: var(--text-sub);
    font-size: 11px;
    font-weight: 700;
    cursor: pointer;
    margin-bottom: 10px;
  }

  .tabs-switch {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 5px;
    background: var(--card-bg);
    border: 1px solid var(--hairline);
    border-radius: 14px;
    padding: 4px;
    margin-bottom: 10px;
  }

  .tab-pill {
    padding: 8px 4px;
    text-align: center;
    font-size: 11px;
    font-weight: 800;
    color: var(--text-sub);
    border-radius: 10px;
    cursor: pointer;
  }

  .tab-pill.active {
    background: var(--card-elev);
    border: 1px solid var(--hairline-strong);
    color: var(--text-main);
  }

  .items-grid {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 8px;
    margin-bottom: 12px;
  }

  .card-item {
    background: var(--card-bg);
    border: 1px solid var(--hairline);
    border-radius: 14px;
    padding: 9px 6px;
    text-align: center;
    cursor: pointer;
  }

  .card-item.active {
    border-color: rgba(234, 179, 8, 0.55);
    background: linear-gradient(175deg, rgba(234, 179, 8, 0.08), rgba(15, 17, 24, 0.96));
  }

  .card-item .ic { font-size: 26px; display: block; margin-bottom: 4px; }
  .card-item .nm { font-size: 10px; font-weight: 800; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .card-item .pr { font-size: 11px; font-weight: 800; color: var(--gold-bright); margin-top: 2px; }

  .item-actions {
    display: flex;
    flex-direction: column;
    gap: 4px;
    margin-top: 6px;
  }

  .btn-sell-item {
    width: 100%;
    padding: 5px 4px;
    border-radius: 8px;
    border: 1px solid rgba(234, 179, 8, 0.45);
    background: rgba(234, 179, 8, 0.14);
    color: var(--gold-bright);
    font-size: 9px;
    font-weight: 900;
    text-transform: uppercase;
    cursor: pointer;
  }

  .btn-withdraw-item {
    width: 100%;
    padding: 5px 4px;
    border-radius: 8px;
    border: 1px solid var(--hairline-strong);
    background: rgba(255, 255, 255, 0.05);
    color: var(--text-main);
    font-size: 9px;
    font-weight: 800;
    text-transform: uppercase;
    cursor: pointer;
  }

  .progress-panel {
    background: var(--card-bg);
    border: 1px solid var(--hairline);
    border-radius: 15px;
    padding: 12px;
  }

  .progress-top { display: flex; justify-content: space-between; font-size: 11px; font-weight: 800; margin-bottom: 8px; }
  .progress-track { height: 6px; border-radius: 999px; background: rgba(255, 255, 255, 0.06); overflow: hidden; margin-bottom: 8px; }
  .progress-fill { height: 100%; width: 0%; border-radius: 999px; background: linear-gradient(90deg, #ca8a04, #facc15); }
  .progress-note { font-size: 11px; color: var(--text-sub); }

  /* 3 кейса в ряд на фоне */
  .cases-row-3 {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 8px;
    margin-bottom: 12px;
  }

  .case-tile {
    background: var(--card-bg);
    border: 1px solid var(--hairline);
    border-radius: 15px;
    padding: 10px 6px;
    text-align: center;
    cursor: pointer;
    transition: transform 0.18s ease, border-color 0.2s ease;
  }

  .case-tile.selected {
    border-color: rgba(234, 179, 8, 0.6);
    background: linear-gradient(175deg, rgba(234, 179, 8, 0.09), rgba(15, 17, 24, 0.96));
    transform: translateY(-2px);
  }

  .case-tile-ico { font-size: 32px; margin-bottom: 4px; }
  .case-tile-title { font-size: 10px; font-weight: 900; letter-spacing: 0.4px; text-transform: uppercase; }
  .case-tile-price {
    display: inline-block;
    margin-top: 6px;
    background: var(--gold-dim);
    border: 1px solid rgba(234, 179, 8, 0.35);
    color: var(--gold-bright);
    font-size: 10px;
    font-weight: 900;
    padding: 3px 9px;
    border-radius: 8px;
  }

  @keyframes caseDropToGround {
    0% {
      opacity: 0;
      transform: translate3d(0, -180px, 0) scale(0.85) rotate(-5deg);
    }
    68% {
      opacity: 1;
      transform: translate3d(0, 5px, 0) scale(1.02) rotate(1.5deg);
    }
    84% {
      transform: translate3d(0, -3px, 0) scale(0.99) rotate(-1deg);
    }
    100% {
      opacity: 1;
      transform: translate3d(0, 0, 0) scale(1) rotate(0deg);
    }
  }

  .case-drop-anim {
    animation: caseDropToGround 0.65s cubic-bezier(0.22, 1, 0.36, 1) forwards;
  }

  .ground-shadow {
    width: 108px;
    height: 10px;
    margin: 0 auto 8px;
    border-radius: 50%;
    background: radial-gradient(ellipse at center, rgba(234, 179, 8, 0.25) 0%, rgba(0, 0, 0, 0) 75%);
  }

  .case-stage {
    background: var(--card-bg);
    border: 1px solid var(--hairline);
    border-radius: 18px;
    padding: 14px;
    margin-bottom: 12px;
    text-align: center;
  }

  .container-lid {
    display: inline-block;
    font-size: 22px;
    transition: transform 0.55s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.45s ease;
    transform-origin: left bottom;
  }

  .case-stage.unboxing .container-lid {
    transform: translate3d(-22px, -20px, 0) rotate(-36deg);
    opacity: 0.45;
  }

  .case-hero-ico {
    font-size: 44px;
    transition: transform 0.55s cubic-bezier(0.22, 1, 0.36, 1);
  }

  .case-stage.unboxing .case-hero-ico {
    transform: scale(1.14) translateY(-3px);
  }

  .case-heading { font-size: 16px; font-weight: 900; letter-spacing: 0.5px; margin: 4px 0 6px; text-transform: uppercase; }

  .strip-viewport {
    position: relative;
    overflow: hidden;
    height: 102px;
    border-radius: 14px;
    background: #07080c;
    border: 1px solid var(--hairline);
    margin: 8px 0 12px;
    transition: border-color 0.35s ease, box-shadow 0.35s ease;
  }

  .case-stage.unboxing .strip-viewport {
    border-color: rgba(234, 179, 8, 0.55);
    box-shadow: 0 0 24px rgba(234, 179, 8, 0.14);
  }

  .strip-center-marker {
    position: absolute;
    top: 0;
    bottom: 0;
    left: 50%;
    width: 2px;
    background: var(--gold-bright);
    z-index: 6;
  }

  .strip-track {
    display: flex;
    align-items: center;
    height: 100%;
    gap: 8px;
    padding-left: 50%;
    transform: translate3d(0, 0, 0);
    transition: transform 4.5s cubic-bezier(0.08, 0.9, 0.14, 1);
  }

  .strip-card {
    min-width: 82px;
    height: 82px;
    border-radius: 12px;
    background: linear-gradient(180deg, #171a24 0%, #0d0f16 100%);
    border: 1px solid var(--hairline);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }

  .open-case-btn {
    background: linear-gradient(180deg, #facc15 0%, #ca8a04 100%);
    color: #07080b;
    border: 1px solid rgba(234, 179, 8, 0.5);
    border-radius: 12px;
    padding: 11px 26px;
    font-size: 13px;
    font-weight: 900;
    text-transform: uppercase;
    letter-spacing: 0.4px;
    cursor: pointer;
  }

  .open-case-btn:disabled { opacity: 0.45; cursor: not-allowed; }

  .panel-card {
    background: var(--card-bg);
    border: 1px solid var(--hairline);
    border-radius: 16px;
    padding: 14px;
    margin-bottom: 12px;
  }

  .profile-top { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }

  .avatar-box {
    width: 54px;
    height: 54px;
    border-radius: 15px;
    background: linear-gradient(145deg, #222634, #0f1118);
    border: 1px solid var(--hairline-strong);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 22px;
    font-weight: 900;
    color: var(--gold-bright);
  }

  .stats-row { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }

  .stat-cell {
    background: rgba(255, 255, 255, 0.025);
    border: 1px solid var(--hairline);
    border-radius: 12px;
    padding: 10px;
    text-align: center;
  }

  .stat-label { font-size: 11px; color: var(--text-sub); font-weight: 600; }
  .stat-num { font-size: 17px; font-weight: 900; margin-top: 3px; }

  .ref-box {
    margin-top: 8px;
    background: #07080c;
    border: 1px solid var(--hairline);
    border-radius: 11px;
    padding: 9px 10px;
    font-size: 11px;
    color: var(--text-sub);
    word-break: break-all;
    cursor: pointer;
  }

  .input-row { display: flex; gap: 8px; margin-top: 8px; }

  .text-input {
    width: 100%;
    background: #07080c;
    border: 1px solid var(--hairline);
    border-radius: 11px;
    padding: 10px 12px;
    color: var(--text-main);
    font-size: 13px;
    outline: none;
  }

  .input-row .text-input { flex: 1; }

  .gold-btn {
    background: linear-gradient(180deg, #facc15, #ca8a04);
    color: #07080b;
    border: none;
    border-radius: 11px;
    padding: 0 15px;
    font-weight: 900;
    font-size: 11px;
    text-transform: uppercase;
    cursor: pointer;
  }

  .bottom-bar {
    position: fixed;
    bottom: 0;
    left: 0;
    right: 0;
    background: rgba(7, 8, 12, 0.96);
    border-top: 1px solid var(--hairline);
    backdrop-filter: blur(18px);
    display: flex;
    justify-content: space-around;
    padding: 8px 0 12px;
    z-index: 25;
  }

  .nav-btn {
    color: var(--text-sub);
    font-size: 10px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.4px;
    text-align: center;
    cursor: pointer;
  }

  .nav-btn.active { color: var(--gold-bright); }
  .nav-btn span { display: block; font-size: 17px; margin-bottom: 2px; }

  .modal-backdrop {
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(2, 3, 6, 0.82);
    backdrop-filter: blur(6px);
    z-index: 60;
    align-items: center;
    justify-content: center;
    padding: 16px;
  }

  .modal-backdrop.open { display: flex; }

  .modal-box {
    width: 100%;
    max-width: 340px;
    background: #0e1017;
    border: 1px solid var(--hairline-strong);
    border-radius: 18px;
    padding: 20px 18px;
    text-align: center;
  }
</style>
</head>
<body>
<div class="maint-overlay" id="maintOverlay">
  <div style="font-size:44px; margin-bottom:10px;">🛠️</div>
  <div style="font-size:18px; font-weight:900; margin-bottom:8px;">Ведутся технические работы</div>
  <div style="font-size:12px; color:#8b92a5; max-width:300px; line-height:1.45;">
    Доступ временно ограничен для всех пользователей, кроме администратора.
  </div>
</div>

<div class="snow-layer" id="snowLayer"></div>

<div class="container">
  <div class="header">
    <div class="brand">
      <div class="brand-icon">⚡</div>
      <span>UPGRADERGIFT</span>
      <span class="santa-trigger" id="santaTrigger" title="С Новым годом!">🎅</span>
    </div>
    <div class="header-right">
      <button class="pill-btn" onclick="switchView('profile')">Профиль</button>
      <div class="balance-pill">
        <span>⭐ <b id="topBalance">0</b></span>
        <button class="add-star-btn" onclick="openTopupInfo()">+</button>
      </div>
    </div>
  </div>

  <!-- АПГРЕЙДЕР -->
  <div id="view-upgrader" class="view active">
    <div class="slots-grid">
      <div class="slot-box" onclick="setSubTab('inv')">
        <div class="slot-ico" id="leftSlotIco">📦</div>
        <div class="slot-name" id="leftSlotName">Инвентарь пуст</div>
        <div class="slot-val" id="leftSlotVal">Выберите предмет</div>
      </div>
      <div class="slot-divider">›</div>
      <div class="slot-box target" onclick="setSubTab('target')">
        <div class="slot-ico" id="rightSlotIco">🎂</div>
        <div class="slot-name" id="rightSlotName">ТОРТИК</div>
        <div class="slot-val" id="rightSlotVal">50 ⭐</div>
      </div>
    </div>

    <div class="radar-stage">
      <div class="radar-ring" id="radarRing" style="--win-angle: 90deg;">
        <div class="radar-core">
          <div class="radar-percent" id="radarPercent">25.00%</div>
          <div class="radar-caption">Шанс апгрейда</div>
        </div>
      </div>
      <div class="radar-needle-wrap" id="radarNeedleWrap">
        <div class="radar-needle"></div>
      </div>
    </div>

    <div class="presets-bar">
      <button class="preset-btn" onclick="chooseTargetByMinPrice(50, this)">x2</button>
      <button class="preset-btn" onclick="chooseTargetByMinPrice(100, this)">x4</button>
      <button class="preset-btn" onclick="chooseTargetByMinPrice(150, this)">x5</button>
      <button class="preset-btn" onclick="chooseTargetByMinPrice(250, this)">x8</button>
      <button class="preset-btn" onclick="chooseTargetByMinPrice(50, this)">30%</button>
      <button class="preset-btn" onclick="chooseTargetByMinPrice(50, this)">50%</button>
      <button class="preset-btn" onclick="chooseTargetByMinPrice(25, this)">75%</button>
    </div>

    <div class="sub-hint">Выберите подарок в инвентаре или магазине</div>

    <button class="primary-btn" id="upgradeRunBtn" onclick="startUpgrade(false)">Апгрейдить подарок</button>
    <button class="ghost-btn" onclick="startUpgrade(true)">Тест вращения · без ставки и приза</button>

    <div class="tabs-switch">
      <div class="tab-pill active" id="subTab-inv" onclick="setSubTab('inv')">Инвентарь (<span id="invBadgeCount">0</span>)</div>
      <div class="tab-pill" id="subTab-target" onclick="setSubTab('target')">Цель</div>
      <div class="tab-pill" id="subTab-shop" onclick="setSubTab('shop')">Магазин</div>
    </div>

    <div class="items-grid" id="subGrid"></div>

    <button class="ghost-btn" style="border-color: rgba(234,179,8,0.28); color: var(--gold-bright); font-weight: 800;" onclick="switchView('cases')">
      Перейти к кейсам ›
    </button>

    <div class="progress-panel">
      <div class="progress-top">
        <span>Бонус за активность</span>
        <span style="color:var(--gold-bright)">0%</span>
      </div>
      <div class="progress-track">
        <div class="progress-fill"></div>
      </div>
      <div class="progress-note">Прогресс за активность и пополнения</div>
    </div>
  </div>

  <!-- КЕЙСЫ: 3 КЕЙСА В РЯД, ПАДЕНИЕ С НЕБА НА ЗЕМЛЮ И РАСКРЫТИЕ КОНТЕЙНЕРА -->
  <div id="view-cases" class="view">
    <div class="cases-row-3">
      <div class="case-tile selected" id="tile-santa" onclick="selectCase('santa', true)">
        <div class="case-tile-ico">🎅</div>
        <div class="case-tile-title">САНТА</div>
        <div class="case-tile-price">99 ⭐</div>
      </div>
      <div class="case-tile" id="tile-common" onclick="selectCase('common', true)">
        <div class="case-tile-ico">🎩</div>
        <div class="case-tile-title">ОБЫЧНЫЙ</div>
        <div class="case-tile-price">89 ⭐</div>
      </div>
      <div class="case-tile" id="tile-gta" onclick="selectCase('gta', true)">
        <div class="case-tile-ico">🕶️</div>
        <div class="case-tile-title">GTA</div>
        <div class="case-tile-price">199 ⭐</div>
      </div>
    </div>

    <div class="case-stage" id="caseStage">
      <div id="caseDropWrapper">
        <div class="container-lid" id="containerLid">📦</div>
        <div class="case-hero-ico" id="caseHeroIco">🎅</div>
        <div class="ground-shadow"></div>
      </div>
      <div class="case-heading" id="caseHeading">КЕЙС «САНТА»</div>

      <div class="strip-viewport">
        <div class="strip-center-marker"></div>
        <div class="strip-track" id="stripTrack"></div>
      </div>

      <button class="open-case-btn" id="openCaseBtn" onclick="openCase()">ОТКРЫТЬ ЗА 99 ⭐</button>
    </div>

    <div style="font-size:10px; font-weight:800; color:var(--text-sub); text-align:center; letter-spacing:0.6px; margin-bottom:8px;">
      ВОЗМОЖНЫЙ ДРОП ИЗ КЕЙСА
    </div>
    <div class="items-grid" id="caseDropsGrid"></div>
  </div>

  <!-- ПРОФИЛЬ (ЧИСТЫЙ, БЕЗ БЛОКА УСЛОВИЙ И КНОПКИ ВЫВОДА В ПРОФИЛЕ) -->
  <div id="view-profile" class="view">
    <div class="panel-card">
      <div class="profile-top">
        <div class="avatar-box" id="profAvatar">U</div>
        <div>
          <div style="font-weight:900; font-size:16px;" id="profName">Игрок</div>
          <div style="font-size:12px; color:var(--text-sub);" id="profHandle">@player</div>
          <div style="font-size:11px; color:var(--text-sub);" id="profId">ID: 0</div>
        </div>
      </div>

      <div class="stats-row">
        <div class="stat-cell">
          <div class="stat-label">Баланс</div>
          <div class="stat-num" style="color:var(--gold-bright);"><span id="profBalance">0</span> ⭐</div>
        </div>
        <div class="stat-cell">
          <div class="stat-label">Рефералов</div>
          <div class="stat-num" id="profRefs">0</div>
        </div>
      </div>

      <div style="font-size:11px; color:var(--text-sub); margin-top:12px; font-weight:700;">Ваша реферальная ссылка (нажмите, чтобы скопировать):</div>
      <div class="ref-box" id="refLinkBox" onclick="copyRefLink()">https://t.me/NFTGIFTUPGRADERGAME_bot?start=ref_0</div>
    </div>

    <div class="panel-card">
      <div style="font-size:12px; font-weight:800;">🎟️ Промокод</div>
      <div class="input-row">
        <input class="text-input" id="promoField" placeholder="Введите промокод">
        <button class="gold-btn" onclick="applyPromo()">Активировать ›</button>
      </div>
    </div>

    <div class="panel-card">
      <div style="display:flex; justify-content:space-between; font-size:12px; font-weight:800; margin-bottom:8px;">
        <span>🎲 Ежедневная рулетка</span>
        <span style="color:var(--text-sub);">24 часа</span>
      </div>
      <div style="display:grid; grid-template-columns:repeat(4,1fr); gap:6px; margin-bottom:10px;">
        <div class="stat-cell" style="padding:8px 4px; font-size:11px;">🤍<br>Сердечко</div>
        <div class="stat-cell" style="padding:8px 4px; font-size:11px;">⭐<br>+4 Звезды</div>
        <div class="stat-cell" style="padding:8px 4px; font-size:11px; border-color:rgba(234,179,8,0.5);">⭐<br>+1 Звезда</div>
        <div class="stat-cell" style="padding:8px 4px; font-size:11px;">🤍<br>Сердечко</div>
      </div>
      <button class="primary-btn" style="margin-bottom:0;" onclick="spinDailyWheel()">Крутить рулетку</button>
    </div>
  </div>
</div>

<div class="bottom-bar">
  <div class="nav-btn active" id="nav-upgrader" onclick="switchView('upgrader')"><span>⚡</span>Апгрейд</div>
  <div class="nav-btn" id="nav-cases" onclick="switchView('cases')"><span>📦</span>Кейсы</div>
  <div class="nav-btn" id="nav-profile" onclick="switchView('profile')"><span>👤</span>Профиль</div>
</div>

<div class="modal-backdrop" id="modalBackdrop" onclick="closeDialog()">
  <div class="modal-box" onclick="event.stopPropagation()">
    <div style="font-size:40px; margin-bottom:8px;" id="dialogEmoji">⚡</div>
    <div style="font-size:16px; font-weight:900; margin-bottom:6px;" id="dialogTitle">Уведомление</div>
    <div style="font-size:12px; color:var(--text-sub); margin-bottom:14px; line-height:1.45;" id="dialogBody">Текст</div>
    <button class="primary-btn" style="margin-bottom:0;" onclick="closeDialog()">Закрыть</button>
  </div>
</div>

<script>
  const ADMIN_HANDLE = "huylop";
  const MIN_REFS_WITHDRAW = 4;
  const MIN_TOPUP_WITHDRAW = 43;

  let adminAccess = false;
  let currentRig = "neutral";
  let currentUsername = "";
  let currentUserId = 0;

  const snowLayer = document.getElementById("snowLayer");
  for (let i = 0; i < 24; i++) {
    const el = document.createElement("div");
    el.className = "flake";
    el.textContent = ["❄", "❅", "❆"][i % 3];
    el.style.left = (Math.random() * 100) + "vw";
    el.style.fontSize = (9 + Math.random() * 8) + "px";
    el.style.animationDuration = (7 + Math.random() * 8) + "s";
    el.style.animationDelay = (-Math.random() * 8) + "s";
    snowLayer.appendChild(el);
  }

  let santaTapCount = 0;
  document.getElementById("santaTrigger").addEventListener("click", () => {
    santaTapCount++;
    if (santaTapCount % 5 === 0) {
      openDialog("🎅", "С Новым годом!", "Праздничный привет.");
    }
  });

  const ITEMS_CATALOG = [
    { id: "heart", name: "СЕРДЦЕ", emoji: "💖", price: 15 },
    { id: "rose", name: "РОЗА", emoji: "🌹", price: 25 },
    { id: "gift", name: "ПОДАРОК", emoji: "🎁", price: 25 },
    { id: "cake", name: "ТОРТИК", emoji: "🎂", price: 50 },
    { id: "champ", name: "ШАМПАНСКОЕ", emoji: "🍾", price: 50 },
    { id: "rocket", name: "РАКЕТА", emoji: "🚀", price: 50 },
    { id: "diamond", name: "АЛМАЗ", emoji: "💎", price: 100 },
    { id: "ring", name: "КОЛЬЦО", emoji: "💍", price: 100 },
    { id: "stocking", name: "XMAS STOCKING", emoji: "🧦", price: 424 },
    { id: "hat", name: "SANTA HAT", emoji: "🎅", price: 629 },
    { id: "globe", name: "SNOW GLOBE", emoji: "🔮", price: 834 },
    { id: "bells", name: "JINGLE BELLS", emoji: "🔔", price: 1640 },
    { id: "cookie", name: "GINGER COOKIE", emoji: "🍪", price: 1952 },
    { id: "oscar", name: "MINI OSCAR", emoji: "🏆", price: 4384 }
  ];

  const CASES_DATA = {
    santa: {
      title: "КЕЙС «САНТА»",
      icon: "🎅",
      price: 99,
      drops: [
        { name: "MINI OSCAR", emoji: "🏆", price: 4384 },
        { name: "GINGER COOKIE", emoji: "🍪", price: 1952 },
        { name: "JINGLE BELLS", emoji: "🔔", price: 1640 },
        { name: "SNOW GLOBE", emoji: "🔮", price: 834 },
        { name: "SANTA HAT", emoji: "🎅", price: 629 },
        { name: "АЛМАЗ", emoji: "💎", price: 100 },
        { name: "ТОРТ", emoji: "🎂", price: 50 },
        { name: "ПОДАРОК", emoji: "🎁", price: 25 },
        { name: "СЕРДЦЕ", emoji: "💖", price: 15 }
      ]
    },
    common: {
      title: "ОБЫЧНЫЙ КЕЙС",
      icon: "🎩",
      price: 89,
      drops: [
        { name: "LOVE CANDLE", emoji: "🕯️", price: 1027 },
        { name: "TOP HAT", emoji: "🎩", price: 852 },
        { name: "HANGING STAR", emoji: "⭐", price: 781 },
        { name: "MONEY POT", emoji: "🍯", price: 459 },
        { name: "LOL POP", emoji: "🍭", price: 425 },
        { name: "КУБОК", emoji: "🏆", price: 100 },
        { name: "РАКЕТА", emoji: "🚀", price: 50 },
        { name: "РОЗА", emoji: "🌹", price: 25 },
        { name: "СЕРДЦЕ", emoji: "💖", price: 15 }
      ]
    },
    gta: {
      title: "КЕЙС «GTA»",
      icon: "🕶️",
      price: 199,
      drops: [
        { name: "JOLLY CHIMP", emoji: "🐵", price: 1952 },
        { name: "SWAG BAG", emoji: "💰", price: 1589 },
        { name: "SNOOP CIGAR", emoji: "🚬", price: 1394 },
        { name: "LIGHT SWORD", emoji: "⚔️", price: 750 },
        { name: "SNOOP DOGG", emoji: "🐶", price: 357 },
        { name: "250 ЗВЕЗД", emoji: "⭐", price: 250 },
        { name: "КОЛЬЦО", emoji: "💍", price: 100 },
        { name: "ПОДАРОК", emoji: "🎁", price: 25 },
        { name: "РОЗА", emoji: "🌹", price: 25 }
      ]
    }
  };

  let balance = 0;
  let topupTotal = 0;
  let referralsCount = 0;
  let inventory = [];
  let selectedInvUid = null;
  let selectedTarget = ITEMS_CATALOG[3];
  let activeSubTab = "inv";
  let activeCaseId = "santa";
  let busy = false;
  let needleAngle = 0;

  const tg = window.Telegram?.WebApp;
  if (tg) {
    tg.expand();
    const u = tg.initDataUnsafe?.user;
    if (u) {
      const firstName = u.first_name || "Игрок";
      currentUsername = u.username || "";
      currentUserId = u.id || 0;
      const handle = currentUsername ? "@" + currentUsername : "@user";
      document.getElementById("profName").textContent = firstName;
      document.getElementById("profHandle").textContent = handle;
      document.getElementById("profId").textContent = "ID: " + u.id;
      document.getElementById("profAvatar").textContent = firstName[0].toUpperCase();
      document.getElementById("refLinkBox").textContent = `https://t.me/NFTGIFTUPGRADERGAME_bot?start=ref_${u.id}`;
      if (currentUsername.toLowerCase() === ADMIN_HANDLE) {
        adminAccess = true;
      }
    }
  }

  async function syncState() {
    try {
      const resp = await fetch(`/api/state?username=${encodeURIComponent(currentUsername)}&user_id=${currentUserId}`);
      const data = await resp.json();
      if (data.maintenance && !adminAccess) {
        document.getElementById("maintOverlay").classList.add("show");
      } else {
        document.getElementById("maintOverlay").classList.remove("show");
      }
      currentRig = data.rig_mode || "neutral";
      if (typeof data.user_balance === "number") balance = data.user_balance;
      if (typeof data.user_referrals === "number") referralsCount = data.user_referrals;
      if (typeof data.user_topup === "number") topupTotal = data.user_topup;
      renderAll();
    } catch (_) {}
  }

  function renderAll() {
    document.getElementById("topBalance").textContent = balance;
    document.getElementById("profBalance").textContent = balance;
    document.getElementById("profRefs").textContent = referralsCount;
    document.getElementById("invBadgeCount").textContent = inventory.length;

    const chosenInv = inventory.find(x => x.uid === selectedInvUid);
    if (chosenInv) {
      document.getElementById("leftSlotIco").textContent = chosenInv.emoji;
      document.getElementById("leftSlotName").textContent = chosenInv.name;
      document.getElementById("leftSlotVal").textContent = chosenInv.price + " ⭐";
    } else {
      document.getElementById("leftSlotIco").textContent = "📦";
      document.getElementById("leftSlotName").textContent = "Инвентарь пуст";
      document.getElementById("leftSlotVal").textContent = "Выберите предмет";
    }

    document.getElementById("rightSlotIco").textContent = selectedTarget.emoji;
    document.getElementById("rightSlotName").textContent = selectedTarget.name;
    document.getElementById("rightSlotVal").textContent = selectedTarget.price + " ⭐";

    let chance = 25;
    if (chosenInv) {
      chance = Math.min(75, Math.max(5, Number(((chosenInv.price / selectedTarget.price) * 75).toFixed(2))));
    }
    document.getElementById("radarPercent").textContent = chance.toFixed(2) + "%";
    document.getElementById("radarRing").style.setProperty("--win-angle", ((chance / 100) * 360) + "deg");

    renderSubGrid();
  }

  function renderSubGrid() {
    const box = document.getElementById("subGrid");
    box.innerHTML = "";

    if (activeSubTab === "inv") {
      if (!inventory.length) {
        box.innerHTML = '<div style="grid-column:1/-1; text-align:center; font-size:11px; color:#8b92a5; padding:16px;">Инвентарь пуст</div>';
        return;
      }
      inventory.forEach(item => {
        const el = document.createElement("div");
        el.className = "card-item" + (item.uid === selectedInvUid ? " active" : "");
        el.innerHTML =
          `<span class="ic">${item.emoji}</span>` +
          `<div class="nm">${item.name}</div>` +
          `<div class="pr">${item.price} ⭐</div>` +
          `<div class="item-actions">` +
            `<button class="btn-sell-item">Продать за ${item.price} ⭐</button>` +
            `<button class="btn-withdraw-item">Вывести</button>` +
          `</div>`;

        el.onclick = () => {
          selectedInvUid = item.uid;
          renderAll();
        };

        el.querySelector(".btn-sell-item").onclick = (ev) => {
          ev.stopPropagation();
          sellGiftToBotBalance(item.uid);
        };

        el.querySelector(".btn-withdraw-item").onclick = (ev) => {
          ev.stopPropagation();
          withdrawSpecificGift(item.uid);
        };

        box.appendChild(el);
      });
    } else if (activeSubTab === "target") {
      ITEMS_CATALOG.forEach(item => {
        const el = document.createElement("div");
        el.className = "card-item" + (item.id === selectedTarget.id ? " active" : "");
        el.innerHTML = `<span class="ic">${item.emoji}</span><div class="nm">${item.name}</div><div class="pr">${item.price} ⭐</div>`;
        el.onclick = () => {
          selectedTarget = item;
          renderAll();
        };
        box.appendChild(el);
      });
    } else {
      ITEMS_CATALOG.slice(0, 6).forEach(item => {
        const el = document.createElement("div");
        el.className = "card-item";
        el.innerHTML = `<span class="ic">${item.emoji}</span><div class="nm">${item.name}</div><div class="pr">Купить ${item.price} ⭐</div>`;
        el.onclick = () => purchaseItem(item);
        box.appendChild(el);
      });
    }
  }

  async function sellGiftToBotBalance(uid) {
    const gift = inventory.find(x => x.uid === uid);
    if (!gift) return;

    inventory = inventory.filter(x => x.uid !== uid);
    if (selectedInvUid === uid) {
      selectedInvUid = inventory[0]?.uid || null;
    }
    balance += gift.price;
    renderAll();

    try {
      const resp = await fetch("/api/sell-gift", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          user_id: currentUserId,
          username: currentUsername,
          stars: gift.price
        })
      });
      const data = await resp.json();
      if (data && typeof data.balance === "number") {
        balance = data.balance;
        renderAll();
      }
    } catch (_) {}

    openDialog("⭐", "Подарок продан", `На ваш баланс в боте зачислено +${gift.price} ⭐ за ${gift.emoji} ${gift.name}.`);
  }

  function withdrawSpecificGift(uid) {
    const gift = inventory.find(x => x.uid === uid);
    if (!gift) return;

    if (!adminAccess) {
      if (referralsCount < MIN_REFS_WITHDRAW || topupTotal < MIN_TOPUP_WITHDRAW) {
        openDialog(
          "🔒",
          "Не выполнены условия вывода",
          `Для вывода подарков требуется минимум ${MIN_REFS_WITHDRAW} реферала (${referralsCount}/${MIN_REFS_WITHDRAW}) и пополнение на ${MIN_TOPUP_WITHDRAW} ⭐ (${topupTotal}/${MIN_TOPUP_WITHDRAW} ⭐).`
        );
        return;
      }
    }

    inventory = inventory.filter(x => x.uid !== uid);
    if (selectedInvUid === uid) {
      selectedInvUid = inventory[0]?.uid || null;
    }
    renderAll();
    openDialog("🎁", "Вывод оформлен", `Подарок ${gift.emoji} ${gift.name} отправлен на вывод.`);
  }

  function setSubTab(tab) {
    activeSubTab = tab;
    ["inv", "target", "shop"].forEach(t => {
      document.getElementById("subTab-" + t).classList.toggle("active", t === tab);
    });
    renderSubGrid();
  }

  function chooseTargetByMinPrice(minPrice, btnEl) {
    document.querySelectorAll(".preset-btn").forEach(b => b.classList.remove("active"));
    if (btnEl) btnEl.classList.add("active");
    selectedTarget = ITEMS_CATALOG.find(x => x.price >= minPrice) || ITEMS_CATALOG[3];
    renderAll();
  }

  function purchaseItem(item) {
    if (balance < item.price) {
      openDialog("⭐", "Недостаточно звёзд", `Для покупки нужно ${item.price} ⭐. Баланс: ${balance} ⭐.`);
      return;
    }
    balance -= item.price;
    const created = { uid: Date.now() + Math.random(), name: item.name, emoji: item.emoji, price: item.price };
    inventory.push(created);
    selectedInvUid = created.uid;
    setSubTab("inv");
    renderAll();
  }

  function startUpgrade(isDemo) {
    if (busy) return;
    const chosenInv = inventory.find(x => x.uid === selectedInvUid);
    if (!isDemo && !chosenInv) {
      openDialog("📦", "Предмет не выбран", "Выберите подарок в инвентаре для апгрейда.");
      return;
    }

    busy = true;
    document.getElementById("upgradeRunBtn").disabled = true;
    const needleWrap = document.getElementById("radarNeedleWrap");

    const chance = parseFloat(document.getElementById("radarPercent").textContent);
    const winDeg = (chance / 100) * 360;

    let effectiveChance = chance;
    if (currentRig === "plus") effectiveChance = Math.min(85, chance + 20);
    if (currentRig === "minus") effectiveChance = Math.max(1, chance - 20);

    // Ничего дороже 25 ⭐ не выпадает
    const success = !isDemo && (selectedTarget.price <= 25) && (Math.random() * 100 < effectiveChance);

    const finalAngle = success
      ? Math.max(4, Math.random() * Math.max(8, winDeg - 5))
      : Math.min(354, winDeg + 7 + Math.random() * 26);

    needleAngle += 1800 + (finalAngle - (needleAngle % 360));
    needleWrap.style.transform = `rotate(${needleAngle}deg)`;

    setTimeout(() => {
      busy = false;
      document.getElementById("upgradeRunBtn").disabled = false;

      if (isDemo) {
        openDialog("🎡", "Тест завершён", "Пробное вращение выполнено без списания предметов.");
        return;
      }

      inventory = inventory.filter(x => x.uid !== chosenInv.uid);
      selectedInvUid = inventory[0]?.uid || null;

      if (success) {
        const wonGift = { uid: Date.now(), name: selectedTarget.name, emoji: selectedTarget.emoji, price: selectedTarget.price };
        inventory.push(wonGift);
        selectedInvUid = wonGift.uid;
        openDialog("🎉", "Успешный апгрейд", `Получен ${selectedTarget.emoji} ${selectedTarget.name} (${selectedTarget.price} ⭐) в инвентарь.`);
      } else {
        openDialog("❄️", "Не хватило совсем чуть-чуть", "Стрелка остановилась рядом с зоной успеха.");
      }
      renderAll();
    }, 4250);
  }

  function triggerCaseDropAnimation() {
    const dropWrapper = document.getElementById("caseDropWrapper");
    const stage = document.getElementById("caseStage");
    stage.classList.remove("unboxing");
    dropWrapper.classList.remove("case-drop-anim");
    void dropWrapper.offsetWidth;
    dropWrapper.classList.add("case-drop-anim");
  }

  function selectCase(caseKey, animateDrop = false) {
    if (busy) return;
    activeCaseId = caseKey;
    ["santa", "common", "gta"].forEach(k => {
      document.getElementById("tile-" + k).classList.toggle("selected", k === caseKey);
    });
    const info = CASES_DATA[caseKey];
    document.getElementById("caseHeroIco").textContent = info.icon;
    document.getElementById("caseHeading").textContent = info.title;
    document.getElementById("openCaseBtn").textContent = `ОТКРЫТЬ ЗА ${info.price} ⭐`;

    const dropsGrid = document.getElementById("caseDropsGrid");
    dropsGrid.innerHTML = "";
    info.drops.forEach(d => {
      const card = document.createElement("div");
      card.className = "card-item";
      card.innerHTML = `<span class="ic">${d.emoji}</span><div class="nm">${d.name}</div><div class="pr">${d.price} ⭐</div>`;
      dropsGrid.appendChild(card);
    });

    fillRouletteTrack(info.drops, null);
    if (animateDrop) {
      triggerCaseDropAnimation();
    }
  }

  function pickCheapDrop(drops) {
    const minPrice = Math.min(...drops.map(x => x.price));
    const cheapestItems = drops.filter(x => x.price === minPrice);
    const upTo25 = drops.filter(x => x.price <= 25);

    const cheapestProb = currentRig === "minus" ? 0.95 : (currentRig === "plus" ? 0.65 : 0.85);
    if (Math.random() < cheapestProb || !upTo25.length) {
      return cheapestItems[Math.floor(Math.random() * cheapestItems.length)];
    }
    return upTo25[Math.floor(Math.random() * upTo25.length)];
  }

  function fillRouletteTrack(drops, prizeItem) {
    const track = document.getElementById("stripTrack");
    track.style.transition = "none";
    track.style.transform = "translate3d(0px, 0, 0)";
    track.innerHTML = "";

    for (let i = 0; i < 40; i++) {
      let item;
      if (i === 32 && prizeItem) {
        item = prizeItem;
      } else if (i === 31 || i === 33) {
        item = drops[0];
      } else {
        item = drops[Math.floor(Math.random() * drops.length)];
      }
      const slot = document.createElement("div");
      slot.className = "strip-card";
      slot.innerHTML = `<div style="font-size:28px;">${item.emoji}</div><div style="font-size:10px;font-weight:800;margin-top:4px;">${item.price} ⭐</div>`;
      track.appendChild(slot);
    }
  }

  function openCase() {
    if (busy) return;
    const info = CASES_DATA[activeCaseId];
    if (balance < info.price) {
      openDialog("⭐", "Недостаточно звёзд", `Для открытия кейса нужно ${info.price} ⭐. Баланс: ${balance} ⭐.`);
      return;
    }

    balance -= info.price;
    renderAll();
    busy = true;
    document.getElementById("openCaseBtn").disabled = true;

    const stage = document.getElementById("caseStage");
    stage.classList.add("unboxing");

    const prize = pickCheapDrop(info.drops);
    fillRouletteTrack(info.drops, prize);

    const track = document.getElementById("stripTrack");
    const offset = (32 * 90) + 41;

    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        track.style.transition = "transform 4.5s cubic-bezier(0.08, 0.9, 0.14, 1)";
        track.style.transform = `translate3d(-${offset}px, 0, 0)`;
      });
    });

    setTimeout(() => {
      busy = false;
      stage.classList.remove("unboxing");
      document.getElementById("openCaseBtn").disabled = false;
      const added = { uid: Date.now(), name: prize.name, emoji: prize.emoji, price: prize.price };
      inventory.push(added);
      selectedInvUid = added.uid;
      renderAll();
      openDialog(prize.emoji, "Дроп в инвентаре", `${prize.name} (${prize.price} ⭐) добавлен в инвентарь. Там можно продать за звёзды или вывести.`);
    }, 4650);
  }

  async function applyPromo() {
    const rawCode = document.getElementById("promoField").value.trim().toUpperCase();
    if (!rawCode) {
      openDialog("🎟️", "Пустое поле", "Введите промокод.");
      return;
    }
    try {
      const resp = await fetch("/api/promo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: rawCode, username: currentUsername })
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        openDialog("❌", "Ошибка промокода", data.error || "Не удалось активировать промокод.");
        return;
      }
      balance = data.balance;
      renderAll();
      openDialog("🎟️", "Промокод активирован", `Начислено +${data.reward} ⭐.`);
    } catch (_) {
      openDialog("❌", "Ошибка сети", "Не удалось проверить промокод.");
    }
  }

  let wheelSpunToday = false;
  function spinDailyWheel() {
    if (wheelSpunToday) {
      openDialog("⏳", "Уже крутили", "Ежедневная рулетка доступна раз в 24 часа.");
      return;
    }
    wheelSpunToday = true;
    balance += 1;
    renderAll();
    openDialog("⭐", "Ежедневная рулетка", "Вам выпало +1 ⭐ на баланс.");
  }

  function copyRefLink() {
    const txt = document.getElementById("refLinkBox").textContent;
    navigator.clipboard?.writeText(txt);
    openDialog("🔗", "Ссылка скопирована", "Ваша реферальная ссылка скопирована.");
  }

  function openTopupInfo() {
    openDialog("⭐", "Баланс", `Текущий баланс: ${balance} ⭐.`);
  }

  function switchView(viewName) {
    ["upgrader", "cases", "profile"].forEach(v => {
      document.getElementById("view-" + v).classList.toggle("active", v === viewName);
      document.getElementById("nav-" + v).classList.toggle("active", v === viewName);
    });
    if (viewName === "cases") {
      selectCase(activeCaseId, true);
    }
  }

  function openDialog(emoji, title, body) {
    document.getElementById("dialogEmoji").textContent = emoji;
    document.getElementById("dialogTitle").textContent = title;
    document.getElementById("dialogBody").textContent = body;
    document.getElementById("modalBackdrop").classList.add("open");
  }

  function closeDialog() {
    document.getElementById("modalBackdrop").classList.remove("open");
  }

  renderAll();
  syncState();
</script>
</body>
</html>
"""


async def handle_index(request: web.Request) -> web.Response:
    return web.Response(text=HTML_PAGE, content_type="text/html", charset="utf-8")


async def handle_api_state(request: web.Request) -> web.Response:
    uname = (request.query.get("username") or "").lstrip("@").lower()
    raw_uid = request.query.get("user_id") or ""
    user_bal = 0
    user_refs = 0
    user_topup = 0

    if raw_uid.isdigit() and int(raw_uid) in users_db:
        u_obj = users_db[int(raw_uid)]
        user_bal = u_obj["balance"]
        user_refs = u_obj["referrals"]
        user_topup = u_obj.get("topup_total", 0)
    elif uname:
        for data in users_db.values():
            if data.get("username", "").lower() == uname:
                user_bal = data["balance"]
                user_refs = data["referrals"]
                user_topup = data.get("topup_total", 0)
                break

    return web.json_response({
        "maintenance": bot_state["maintenance"],
        "rig_mode": bot_state["rig_mode"],
        "bank": bot_state["bank"],
        "user_balance": user_bal,
        "user_referrals": user_refs,
        "user_topup": user_topup,
    })


async def handle_api_sell_gift(request: web.Request) -> web.Response:
    payload = await request.json()
    stars = int(payload.get("stars") or 0)
    if stars <= 0:
        return web.json_response({"ok": False, "error": "Некорректная сумма"}, status=400)

    raw_uid = payload.get("user_id")
    uname = (payload.get("username") or "").lstrip("@").lower()

    matched_uid = None
    if isinstance(raw_uid, int) and raw_uid in users_db:
        matched_uid = raw_uid
    elif isinstance(raw_uid, str) and raw_uid.isdigit() and int(raw_uid) in users_db:
        matched_uid = int(raw_uid)
    elif uname:
        for uid, data in users_db.items():
            if data.get("username", "").lower() == uname:
                matched_uid = uid
                break

    if matched_uid is not None:
        users_db[matched_uid]["balance"] += stars
        return web.json_response({"ok": True, "balance": users_db[matched_uid]["balance"]})

    return web.json_response({"ok": True, "balance": stars})


async def handle_api_promo(request: web.Request) -> web.Response:
    payload = await request.json()
    code = (payload.get("code") or "").strip().upper()
    uname = (payload.get("username") or "").lstrip("@").lower()

    promo = promocodes_db.get(code)
    if not promo or promo["left"] <= 0:
        return web.json_response({"ok": False, "error": "Промокод не найден или закончился."})

    matched_uid = None
    for uid, data in users_db.items():
        if data.get("username", "").lower() == uname and uname:
            matched_uid = uid
            break

    if matched_uid is not None and matched_uid in promo["used_by"]:
        return web.json_response({"ok": False, "error": "Вы уже активировали этот промокод."})

    promo["left"] -= 1
    reward = promo["reward"]
    new_bal = reward
    if matched_uid is not None:
        promo["used_by"].add(matched_uid)
        users_db[matched_uid]["balance"] += reward
        new_bal = users_db[matched_uid]["balance"]

    return web.json_response({"ok": True, "reward": reward, "balance": new_bal})


def blocked_by_maintenance(username: str | None) -> bool:
    return bool(bot_state["maintenance"] and not is_admin(username))


@dp.callback_query(F.data.startswith("sell_gift:"))
async def cb_sell_dropped_gift(cb: CallbackQuery) -> None:
    u = cb.from_user
    if blocked_by_maintenance(u.username):
        await cb.answer("🛠️ Ведутся технические работы.", show_alert=True)
        return

    gift_id = cb.data.removeprefix("sell_gift:")
    gift = dropped_gifts_db.get(gift_id)
    if not gift:
        await cb.answer("Подарок не найден.", show_alert=True)
        return
    if gift["sold"]:
        await cb.answer("Этот подарок уже продан.", show_alert=True)
        return
    if gift["owner_id"] is not None and gift["owner_id"] != u.id and not is_admin(u.username):
        await cb.answer("Этот подарок принадлежит другому игроку.", show_alert=True)
        return

    stars = int(gift["stars"])
    user_data = ensure_user(u.id, u.username)
    user_data["balance"] += stars
    gift["sold"] = True

    try:
        await cb.message.edit_text(
            f"✅ <b>Подарок продан:</b> {gift['emoji']} <b>{gift['title']}</b>\n"
            f"На ваш баланс зачислено: <b>+{stars} ⭐</b> (текущий баланс: <b>{user_data['balance']} ⭐</b>).",
            parse_mode="HTML",
        )
    except Exception:
        pass
    await cb.answer(f"Зачислено +{stars} ⭐ на баланс", show_alert=True)


@dp.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject) -> None:
    u = message.from_user
    if blocked_by_maintenance(u.username):
        await message.answer("🛠️ Ведутся технические работы. Доступ временно закрыт для всех, кроме администратора.")
        return

    ref_id: int | None = None
    if command.args and command.args.startswith("ref_"):
        raw_id = command.args.removeprefix("ref_")
        if raw_id.isdigit():
            ref_id = int(raw_id)

    user_data = ensure_user(u.id, u.username, ref_id=ref_id)
    await message.answer(
        f"⚡ <b>UPGRADERGIFT</b>\n\n"
        f"Ваш баланс: <b>{user_data['balance']} ⭐</b>\n"
        f"Рефералов: <b>{user_data['referrals']}</b>\n\n"
        f"Нажмите кнопку ниже, чтобы открыть приложение 👇",
        parse_mode="HTML",
        reply_markup=user_start_keyboard(),
    )


@dp.message(Command("admin"))
async def cmd_admin(message: Message) -> None:
    u = message.from_user
    ensure_user(u.id, u.username)
    if not is_admin(u.username):
        await message.answer("⛔ Доступ к админ-панели разрешён только администратору.")
        return

    await message.answer(
        format_admin_text(),
        parse_mode="HTML",
        reply_markup=admin_panel_keyboard(),
    )


@dp.callback_query(F.data.startswith("adm_"))
async def cb_admin_actions(cb: CallbackQuery) -> None:
    u = cb.from_user
    if not is_admin(u.username):
        await cb.answer("Нет доступа", show_alert=True)
        return

    action = cb.data
    if action == "adm_rig_plus":
        bot_state["rig_mode"] = "plus"
    elif action == "adm_rig_minus":
        bot_state["rig_mode"] = "minus"
    elif action == "adm_rig_zero":
        bot_state["rig_mode"] = "neutral"
    elif action == "adm_maint_on":
        bot_state["maintenance"] = True
    elif action == "adm_maint_off":
        bot_state["maintenance"] = False
    elif action == "adm_give_bal":
        admin_awaiting[u.id] = "give_balance"
        await cb.message.answer(
            "💸 Введите одним сообщением: <code>@username сумма</code> или <code>ID сумма</code>\n"
            "Средства спишутся с баланса бота и засчитаются в пополнение игрока.",
            parse_mode="HTML",
        )
        await cb.answer()
        return
    elif action == "adm_add_bank":
        admin_awaiting[u.id] = "add_bank"
        await cb.message.answer(
            "🏦 Введите число — на сколько звёзд пополнить баланс самого бота (например: <code>5000</code>):",
            parse_mode="HTML",
        )
        await cb.answer()
        return
    elif action == "adm_make_promo":
        admin_awaiting[u.id] = "create_promo"
        await cb.message.answer(
            "🎟️ Введите одним сообщением: <code>КОД СУММА КОЛ_ВО_АКТИВАЦИЙ</code>\n"
            "Например: <code>NY2026 50 10</code> (общая сумма <code>500 ⭐</code> спишется с баланса бота).",
            parse_mode="HTML",
        )
        await cb.answer()
        return
    elif action == "adm_list_promo":
        if not promocodes_db:
            await cb.message.answer("📋 Активных промокодов пока нет.")
        else:
            lines = [
                f"• <code>{code}</code> — <b>{info['reward']} ⭐</b> (осталось активаций: <b>{info['left']}</b>)"
                for code, info in promocodes_db.items()
            ]
            await cb.message.answer("📋 <b>Промокоды:</b>\n" + "\n".join(lines), parse_mode="HTML")
        await cb.answer()
        return

    await cb.message.edit_text(
        format_admin_text(),
        parse_mode="HTML",
        reply_markup=admin_panel_keyboard(),
    )
    await cb.answer("Обновлено")


@dp.message()
async def handle_messages(message: Message) -> None:
    u = message.from_user
    if blocked_by_maintenance(u.username):
        await message.answer("🛠️ Ведутся технические работы. Доступ временно закрыт для всех, кроме администратора.")
        return

    ensure_user(u.id, u.username)
    wait_mode = admin_awaiting.get(u.id)
    if not wait_mode or not is_admin(u.username) or not message.text:
        return

    txt = message.text.strip()

    if wait_mode == "add_bank":
        if not txt.isdigit() or int(txt) <= 0:
            await message.answer("❌ Введите положительное целое число.")
            return
        add_val = int(txt)
        bot_state["bank"] += add_val
        admin_awaiting.pop(u.id, None)
        await message.answer(
            f"✅ Баланс бота пополнен на <b>{add_val} ⭐</b>. Текущий баланс бота: <b>{bot_state['bank']} ⭐</b>.",
            parse_mode="HTML",
            reply_markup=admin_panel_keyboard(),
        )
        return

    if wait_mode == "give_balance":
        parts = txt.split()
        if len(parts) < 2:
            await message.answer("❌ Формат: <code>@username 100</code>", parse_mode="HTML")
            return
        target_token, amount_str = parts[0], parts[1]
        if not amount_str.isdigit() or int(amount_str) <= 0:
            await message.answer("❌ Сумма должна быть положительным целым числом.")
            return
        amount = int(amount_str)
        if bot_state["bank"] < amount:
            await message.answer(
                f"❌ Неудачно: не хватает средств на боте! На балансе бота: <b>{bot_state['bank']} ⭐</b>, требуется: <b>{amount} ⭐</b>.",
                parse_mode="HTML",
            )
            return

        found = find_user_by_target(target_token)
        if not found:
            await message.answer("❌ Игрок не найден. Он должен хотя бы раз нажать /start в боте.")
            return

        target_uid, target_data = found
        bot_state["bank"] -= amount
        target_data["balance"] += amount
        target_data["topup_total"] = target_data.get("topup_total", 0) + amount
        admin_awaiting.pop(u.id, None)
        await message.answer(
            f"✅ Выдано <b>{amount} ⭐</b> игроку <code>{target_uid}</code>.\n"
            f"Пополнено у игрока: <b>{target_data['topup_total']} ⭐</b>.\n"
            f"🏦 Остаток на балансе бота: <b>{bot_state['bank']} ⭐</b>.",
            parse_mode="HTML",
            reply_markup=admin_panel_keyboard(),
        )
        return

    if wait_mode == "create_promo":
        parts = txt.split()
        if len(parts) < 3:
            await message.answer("❌ Формат: <code>КОД СУММА КОЛ_ВО_АКТИВАЦИЙ</code>", parse_mode="HTML")
            return
        code = parts[0].upper()
        if not parts[1].isdigit() or not parts[2].isdigit():
            await message.answer("❌ Сумма и количество активаций должны быть числами.")
            return
        reward = int(parts[1])
        activations = int(parts[2])
        if reward <= 0 or activations <= 0:
            await message.answer("❌ Значения должны быть больше нуля.")
            return

        total_cost = reward * activations
        if bot_state["bank"] < total_cost:
            await message.answer(
                f"❌ Неудачно: не хватает средств на боте для создания промокода!\n"
                f"Требуется: <b>{total_cost} ⭐</b> ({reward} ⭐ × {activations}), на балансе бота: <b>{bot_state['bank']} ⭐</b>.",
                parse_mode="HTML",
            )
            return

        bot_state["bank"] -= total_cost
        promocodes_db[code] = {
            "reward": reward,
            "left": activations,
            "used_by": set(),
        }
        admin_awaiting.pop(u.id, None)
        await message.answer(
            f"✅ Промокод <code>{code}</code> создан!\n"
            f"Награда: <b>{reward} ⭐</b> · Активаций: <b>{activations}</b>\n"
            f"Списано с баланса бота: <b>{total_cost} ⭐</b> · Остаток на боте: <b>{bot_state['bank']} ⭐</b>.",
            parse_mode="HTML",
            reply_markup=admin_panel_keyboard(),
        )
        return


async def main() -> None:
    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/state", handle_api_state)
    app.router.add_post("/api/sell-gift", handle_api_sell_gift)
    app.router.add_post("/api/promo", handle_api_promo)

    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()

    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
