"""FastAPI in the form that is quickest for it: async handlers and one connection that stays open."""
import os
import sqlite3

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

db = sqlite3.connect(os.environ.get("DB", "items.db"), check_same_thread=False)
db.row_factory = sqlite3.Row
db.execute("PRAGMA journal_mode=WAL")
db.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, title TEXT NOT NULL)")
app = FastAPI()


class Item(BaseModel):
    title: str = Field(min_length=1, max_length=180)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/items")
async def items():
    return [dict(row) for row in db.execute("SELECT id, title FROM items ORDER BY id LIMIT 20")]


@app.get("/items/{id}")
async def item(id: int):
    row = db.execute("SELECT * FROM items WHERE id = ?", (id,)).fetchone()
    if row is None:
        raise HTTPException(404)
    return dict(row)


@app.post("/items", status_code=201)
async def add(new: Item):
    with db:
        made = db.execute("INSERT INTO items (title) VALUES (?)", (new.title,))
    return {"id": made.lastrowid, "title": new.title}


uvicorn.run(app, port=int(os.environ.get("PORT", "8000")), access_log=False, log_level="warning")
