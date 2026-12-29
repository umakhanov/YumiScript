"""Starts a Python program of a pair for the shared test: `python local.py app.py ARGUMENTS`.

The programs are written as for real use (port 8000, the real Telegram); only the test needs another port and a local Bot API, so they are put in from outside, as the variables
YUMI_PORT and TELEGRAM_API_URL do for the YumiScript programs.  The program itself is not changed.  Nothing here counts as code of the pair."""
import os
import runpy
import sys
from pathlib import Path

program = sys.argv[1]
text = Path(program).read_text(encoding="utf-8")
port = int(os.environ.get("PAIRS_PORT", "0"))


def with_port(owner, name, **more):
    plain = getattr(owner, name)
    setattr(owner, name, lambda *args, **options: plain(*args, **{**options, "port": port, **more}))


if "import uvicorn" in text:
    import uvicorn

    with_port(uvicorn, "run")
if "from flask" in text:
    import flask

    with_port(flask.Flask, "run")
if "from nicegui" in text:
    from nicegui import ui

    with_port(ui, "run", show=False)
if "from aiogram" in text:
    from aiogram import Bot
    from aiogram.client.session.aiohttp import AiohttpSession
    from aiogram.client.telegram import TelegramAPIServer
    from aiogram.types import User

    plain = Bot.__init__

    def local(self, token, **options):
        plain(self, token, session=AiohttpSession(api=TelegramAPIServer.from_base(os.environ["TELEGRAM_API_URL"])), **options)

    async def me(self, **_):
        # the local Bot API answers getMe with fewer fields than this version of aiogram asks for
        return User(id=self.id, is_bot=True, first_name="Simulator", username="test_bot")

    Bot.__init__ = local
    Bot.get_me = Bot.me = me
if "import pygame" in text:
    import game

    game.prepare()

sys.argv = sys.argv[1:]
sys.path[0] = str(Path(program).resolve().parent)
runpy.run_path(program, run_name="__main__")
