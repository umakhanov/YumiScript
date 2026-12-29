# A Telegram bot: greets, explains itself, repeats every other text.  The token is in TELEGRAM_BOT_TOKEN.
import asyncio
import os

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import Message

dp = Dispatcher()


@dp.message(CommandStart())
async def start(message: Message):
    await message.answer("Hi! Send me a text.")


@dp.message(Command("help"))
async def help_text(message: Message):
    await message.answer("I repeat what you write.")


@dp.message(F.text)
async def echo(message: Message):
    await message.answer(f"You said: {message.text}")


asyncio.run(dp.start_polling(Bot(os.environ["TELEGRAM_BOT_TOKEN"])))
