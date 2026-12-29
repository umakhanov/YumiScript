"""Client for JSON and SSE chat-completions endpoints."""
import base64
import http.client
import json
import math
import ssl
from contextlib import contextmanager
from urllib.parse import urlsplit


class Client:
    __slots__ = ("url", "token", "model")

    def __repr__(self):
        return "<Client>"

    def __init__(self, base_url, token, model):
        if not isinstance(base_url, str):
            # urlsplit(5) used to raise a Python AttributeError that no YumiScript program can catch
            raise ValueError("use an HTTPS provider URL or a loopback HTTP endpoint")
        url = urlsplit(base_url)
        if (not url.hostname or url.username or url.password or url.query or url.fragment
                or not (url.scheme == "https" or (url.scheme == "http" and
                        url.hostname in ("localhost", "127.0.0.1", "::1")))):
            raise ValueError("use an HTTPS provider URL or a loopback HTTP endpoint")
        if not isinstance(model, str) or not model:
            raise ValueError("model ID must be a nonempty string")
        if not isinstance(token, str) or not token.isascii() or not token.isprintable():
            if token != "":
                raise ValueError("invalid access token")
        self.url = url
        self.token = token
        self.model = model


MAX_BYTES = 4 * 1024 * 1024


@contextmanager
def completion(client, messages, **opts):
    if not isinstance(client, Client):
        raise ValueError("expected an AI client")
    if isinstance(messages, str):       # one text is the shortest conversation (1.0)
        messages = [{"role": "user", "content": messages}]
    if not isinstance(messages, list):
        raise ValueError("expected a list of chat messages")
    body = json.dumps(dict(model=client.model, messages=messages, **opts), allow_nan=False).encode()
    if len(body) > MAX_BYTES:
        raise ValueError("AI request exceeds size limit")
    url = client.url
    transport = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    conn = transport(url.hostname, port=url.port, timeout=30)
    headers = {"Content-Type": "application/json"}
    if client.token:
        headers["Authorization"] = "Bearer " + client.token
    try:
        try:
            conn.request("POST", url.path.rstrip("/") + "/chat/completions", body, headers)
            reply = conn.getresponse()
        except (OSError, ssl.SSLError, http.client.HTTPException):
            raise ValueError("AI provider connection failed") from None
        if not 200 <= reply.status < 300:
            raise ValueError(f"AI provider returned HTTP {reply.status}")
        yield reply
    except (OSError, http.client.HTTPException):
        raise ValueError("AI response interrupted") from None
    finally:
        conn.close()


def answer(client, messages, **opts):
    with completion(client, messages, **opts) as reply:
        raw = reply.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("AI response exceeds size limit")
    try:
        result = json.loads(raw)["choices"][0]["message"]["content"]
    except (KeyError, IndexError, ValueError, UnicodeError, TypeError):
        raise ValueError("invalid AI response") from None
    if not isinstance(result, str):
        raise ValueError("expected text in AI response")
    return result


def structured(client, messages):
    value = json.loads(answer(client, messages, response_format={"type": "json_object"}))
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object in AI response")
    return value


def stream(client, messages, on_text):
    if not callable(on_text):
        raise ValueError("expected a callback for token chunks")
    total = 0
    event = []
    with completion(client, messages, stream=True) as reply:
        while True:
            line = reply.readline(65537)
            total += len(line)
            if total > MAX_BYTES or len(line) > 65536:
                raise ValueError("AI stream exceeds size limit")
            if not line:
                raise ValueError("AI stream ended before [DONE]")
            line = line.rstrip(b"\r\n")
            if line.startswith(b"data:"):
                event.append(line[5:].lstrip(b" "))
            elif not line and event:
                data = b"\n".join(event)
                event.clear()
                if data == b"[DONE]":
                    return
                try:
                    choices = json.loads(data)["choices"]
                    chunk = choices[0]["delta"].get("content") if choices else None
                    if chunk is not None and not isinstance(chunk, str):
                        raise TypeError
                except (KeyError, IndexError, TypeError, AttributeError, ValueError):
                    raise ValueError("invalid AI stream event") from None
                if chunk:
                    on_text(chunk)


def image_part(mime_type, encoded):
    if mime_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise ValueError("unsupported image MIME type")
    if len(encoded) > MAX_BYTES or not isinstance(encoded, str):
        raise ValueError("invalid encoded image")
    base64.b64decode(encoded, validate=True)
    return {"type": "image_url", "image_url": {"url": "data:" + mime_type + ";base64," + encoded}}


def dot(left, right):
    if (not isinstance(left, list) or not isinstance(right, list) or len(left) != len(right)
            or not all(type(v) in (float, int) and math.isfinite(v) for seq in (left, right) for v in seq)):
        raise ValueError("expected equal-length finite numeric vectors")
    return math.fsum(a * b for a, b in zip(left, right))


BINDINGS = {"client": Client, "chat": answer, "stream": stream,
            "structured": structured, "image": image_part, "dot": dot}
