import json
import os
from urllib.request import Request, urlopen

token = os.environ["TELEGRAM_BOT_TOKEN"]
endpoint = os.environ["TELEGRAM_API_URL"]

def call(method, params):
    body = json.dumps(params).encode()
    req = Request(f"{endpoint}/bot{token}/{method}", body,
                  {"Content-Type": "application/json"}, method="POST")
    with urlopen(req, timeout=11) as response:
        payload = json.load(response)
    if not payload["ok"]:
        raise RuntimeError("Telegram API error")
    return payload["result"]

offset = 0
for _ in range(2):
    updates = call("getUpdates", {"offset": offset, "timeout": 1})
    for update in sorted(updates, key=lambda x: x["update_id"]):
        message = update.get("message", {})
        if message.get("text") == "/start":
            call("sendMessage", {"chat_id": message["chat"]["id"], "text": "Hello"})
        offset = update["update_id"] + 1
