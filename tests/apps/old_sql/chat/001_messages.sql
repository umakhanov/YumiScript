-- Chat history: one row per message.  cid is the id the browser invented for the message; (room, nick, cid) is unique, so a message that
-- the browser sends again after a reconnect (the first answer was lost) is stored once.
CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room TEXT NOT NULL,
    nick TEXT NOT NULL,
    text TEXT NOT NULL,
    ts INTEGER NOT NULL,
    cid TEXT NOT NULL DEFAULT ''
);
CREATE INDEX messages_room_id ON messages (room, id);
CREATE UNIQUE INDEX messages_cid ON messages (room, nick, cid) WHERE cid <> '';
