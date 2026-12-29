-- The bot's own data.  (The Telegram library keeps its state, dialogue steps, offset and the list of handled updates in its telegram_* tables of the same file.)
CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    first_name TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    lang TEXT NOT NULL DEFAULT 'en',
    created INTEGER NOT NULL
);
CREATE TABLE notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    text TEXT NOT NULL,
    created INTEGER NOT NULL
);
CREATE INDEX notes_user ON notes (user_id, id);
-- updates that already arrived through the webhook (Telegram sends an update again when it did not get a 200 in time)
CREATE TABLE seen_updates (
    update_id INTEGER PRIMARY KEY,
    at INTEGER NOT NULL
);
