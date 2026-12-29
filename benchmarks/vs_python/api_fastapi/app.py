import os
import sqlite3

import uvicorn
from fastapi import FastAPI, HTTPException, Path
from pydantic import BaseModel, Field

path = os.environ.get("YUMI_DB", "api.sqlite")
with sqlite3.connect(path) as con:
    con.execute("PRAGMA journal_mode=WAL")  # bench-only: YumiScript' database layer uses WAL by default, so the others must too
    con.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, title TEXT NOT NULL)")

app = FastAPI()


class Item(BaseModel):
    title: str = Field(min_length=1, max_length=180)


def rows(sql, args=()):
    con = sqlite3.connect(path)
    try:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute(sql, args)]
    finally:
        con.close()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/items")
def list_items():
    return rows("SELECT id,title FROM items ORDER BY id LIMIT 50")


@app.get("/items/{item_id}")
def one(item_id: int = Path(ge=1, le=10**18)):
    found = rows("SELECT id,title FROM items WHERE id=?", (item_id,))
    if not found:
        raise HTTPException(404, "not found")
    return found[0]


@app.post("/items", status_code=201)
def create(item: Item):
    con = sqlite3.connect(path)
    try:
        con.execute("INSERT INTO items(title) VALUES (?)", (item.title,))
        con.commit()
    finally:
        con.close()
    return {"title": item.title}


if __name__ == "__main__":
    uvicorn.run("app:app", host="127.0.0.1", port=int(os.environ.get("YUMI_PORT", "8123")), log_level="warning", workers=int(os.environ.get("BENCH_WORKERS", "1")))
