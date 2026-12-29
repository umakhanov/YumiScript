import asyncio
import os
import sqlite3

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.filters import Command
from aiogram.types import Message

file = os.environ.get("YUMI_DB", "bot.sqlite")
with sqlite3.connect(file) as con:
    con.execute("CREATE TABLE IF NOT EXISTS profiles (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")

dp = Dispatcher()


@dp.message(Command("start"))
async def start(message: Message):
    with sqlite3.connect(file) as con:
        con.execute("INSERT INTO profiles VALUES (?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name", (message.from_user.id, "guest"))
    await message.answer("Hello!")


@dp.message(Command("profile"))
async def profile(message: Message):
    with sqlite3.connect(file) as con:
        rows = con.execute("SELECT name FROM profiles WHERE id=?", (message.from_user.id,)).fetchall()
    await message.answer(rows[0][0] if rows else "Empty. Send /start.")


async def main():
    api = TelegramAPIServer.from_base(os.environ["TELEGRAM_API_URL"])
    bot = Bot(os.environ["TELEGRAM_BOT_TOKEN"], session=AiohttpSession(api=api))
    await dp.start_polling(bot, polling_timeout=1)


asyncio.run(main())
