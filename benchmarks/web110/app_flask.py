"""Flask under gunicorn, one process with eight threads: gunicorn -k gthread --threads 8 app_flask:app"""
import os
import sqlite3
import threading

from flask import Flask, abort, jsonify, request

place = threading.local()
app = Flask(__name__)


def db():
    if not hasattr(place, "db"):
        place.db = sqlite3.connect(os.environ.get("DB", "items.db"), timeout=30)
        place.db.row_factory = sqlite3.Row
        place.db.execute("PRAGMA journal_mode=WAL")
        place.db.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, title TEXT NOT NULL)")
    return place.db


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/items")
def items():
    return jsonify([dict(row) for row in db().execute("SELECT id, title FROM items ORDER BY id LIMIT 20")])


@app.get("/items/<int:id>")
def item(id):
    row = db().execute("SELECT * FROM items WHERE id = ?", (id,)).fetchone()
    return dict(row) if row else abort(404)


@app.post("/items")
def add():
    title = request.get_json().get("title", "")
    if not isinstance(title, str) or not 0 < len(title) <= 180:
        abort(422)
    with db() as open_db:
        made = open_db.execute("INSERT INTO items (title) VALUES (?)", (title,))
    return {"id": made.lastrowid, "title": title}, 201
