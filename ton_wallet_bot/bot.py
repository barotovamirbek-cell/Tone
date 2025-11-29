import asyncio
import json
import time
import os
from typing import Optional, List, Dict

import aiohttp
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.types import ParseMode
from aiogram.utils.keyboard import ReplyKeyboardBuilder

# ------------------- Load config from ENV -------------------
TELEGRAM_TOKEN = os.getenv("BOT_TOKEN")
TON_API_KEY = os.getenv("TON_API_KEY", "")
DEFAULT_ADDRESS = os.getenv("DEFAULT_ADDRESS", "")
POLL_INTERVAL = float(os.getenv("POLL_INTERVAL", 8))

if not TELEGRAM_TOKEN:
    raise SystemExit("Укажите BOT_TOKEN в переменных окружения")

TONCENTER_BASE = "https://toncenter.com/api/v2"
HEADERS = {"X-API-Key": TON_API_KEY} if TON_API_KEY else {}

# ------------------- HTTP Helpers -------------------
async def http_get(session, path, params=None):
    url = f"{TONCENTER_BASE}/{path}"
    async with session.get(url, params=params, headers=HEADERS, timeout=20) as resp:
        return await resp.json()

async def get_balance(session, address: str) -> Optional[int]:
    try:
        res = await http_get(session, "getAddressInformation", {"address": address})
        if res.get("ok"):
            balance = res["result"].get("balance")
            return int(balance)
    except:
        pass
    return None

async def get_transactions(session, address, limit=20, to_lt=None):
    params = {"address": address, "limit": limit}
    if to_lt:
        params["to_lt"] = to_lt
    try:
        res = await http_get(session, "getTransactions", params)
        return res.get("result", []) if res.get("ok") else []
    except:
        return []

# ------------------- Formatters -------------------
def nanotons_to_ton(nano: int) -> float:
    return nano / 1_000_000_000

def fmt_amount(nano: int) -> str:
    return f"{nanotons_to_ton(nano):,.9f} TON".rstrip("0").rstrip(".")

def fmt_time(ts: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))

# ------------------- Telegram Bot -------------------
bot = Bot(token=TELEGRAM_TOKEN, parse_mode=ParseMode.HTML)
dp = Dispatcher()

# Временное хранилище в памяти
state = {"chat_monitors": {}}

def get_monitor(chat_id: int) -> dict:
    return state["chat_monitors"].get(str(chat_id))

def set_monitor(chat_id: int, address: str, last_lt: Optional[str]):
    state["chat_monitors"][str(chat_id)] = {"address": address, "last_lt": last_lt}

def clear_monitor(chat_id: int):
    state["chat_monitors"].pop(str(chat_id), None)

# /start
@dp.message(Command("start"))
async def cmd_start(msg: types.Message):
    kb = ReplyKeyboardBuilder()
    kb.button(text="/balance")
    kb.button(text="/transactions")
    kb.button(text="/monitor_start")
    kb.button(text="/monitor_stop")
    await msg.answer(
        "Привет! Я бот для отслеживания баланса и транзакций TON.\n"
        "Доступные команды:\n"
        "/balance\n"
        "/transactions [N]\n"
        "/setaddr <address>\n"
        "/monitor_start\n"
        "/monitor_stop\n",
        reply_markup=kb.as_markup(resize_keyboard=True)
    )

# /setaddr
@dp.message(Command("setaddr"))
async def cmd_setaddr(msg: types.Message):
    parts = msg.text.split()
    if len(parts) < 2:
        await msg.answer("Использование: /setaddr <TON address>")
        return
    addr = parts[1].strip()
    mon = get_monitor(msg.chat.id)
    last_lt = mon["last_lt"] if mon else None
    set_monitor(msg.chat.id, addr, last_lt)
    await msg.answer(f"Адрес для этого чата установлен: <code>{addr}</code>")

# /balance
@dp.message(Command("balance"))
async def cmd_balance(msg: types.Message):
    mon = get_monitor(msg.chat.id)
    address = mon["address"] if mon else DEFAULT_ADDRESS
    if not address:
        await msg.answer("Адрес не задан. Используйте /setaddr <address> или DEFAULT_ADDRESS в ENV.")
        return
    await msg.answer("Запрашиваю баланс...")
    async with aiohttp.ClientSession() as sess:
        bal = await get_balance(sess, address)
    if bal is None:
        await msg.answer("Не удалось получить баланс (api error).")
        return
    await msg.answer(f"Адрес: <code>{address}</code>\nБаланс: <b>{fmt_amount(bal)}</b>\n(nanotons: {bal})")

# /transactions
@dp.message(Command("transactions"))
async def cmd_transactions(msg: types.Message):
    parts = msg.text.split()
    n = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 10
    mon = get_monitor(msg.chat.id)
    address = mon["address"] if mon else DEFAULT_ADDRESS
    if not address:
        await msg.answer("Адрес не задан. Используйте /setaddr <address>.")
        return
    await msg.answer(f"Запрашиваю последние {n} транзакций для {address} ...")
    async with aiohttp.ClientSession() as sess:
        txs = await get_transactions(sess, address, limit=n)
    if not txs:
        await msg.answer("Транзакций не найдено или ошибка API.")
        return
    texts = [f"{fmt_time(tx.get('utime', 0))} | {tx.get('in_msg', {}).get('value', 0)} nanotons" for tx in txs]
    await msg.answer("\n".join(texts))

# /monitor_start
@dp.message(Command("monitor_start"))
async def cmd_monitor_start(msg: types.Message):
    mon = get_monitor(msg.chat.id)
    address = mon["address"] if mon else DEFAULT_ADDRESS
    if not address:
        await msg.answer("Адрес не задан. Используйте /setaddr <address>.")
        return
    set_monitor(msg.chat.id, address, None)
    await msg.answer(f"Мониторинг включён для {address}")

# /monitor_stop
@dp.message(Command("monitor_stop"))
async def cmd_monitor_stop(msg: types.Message):
    clear_monitor(msg.chat.id)
    await msg.answer("Мониторинг отключен для этого чата.")

# ------------------- Polling -------------------
async def poll_loop():
    await bot.wait_until_ready()
    async with aiohttp.ClientSession() as sess:
        while True:
            monitors = dict(state.get("chat_monitors", {}))
            for chat_id_str, info in monitors.items():
                chat_id = int(chat_id_str)
                address = info.get("address")
                if not address:
                    continue
            await asyncio.sleep(POLL_INTERVAL)

async def main():
    asyncio.create_task(poll_loop())
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
