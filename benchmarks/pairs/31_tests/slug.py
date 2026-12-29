# slug("Hello, World!") is "hello-world": the part of an address made from a title.
import re


def slug(title, longest=40):
    words = re.sub(r"[^a-z0-9]+", "-", title.lower())
    out = words.strip("-")[:longest].strip("-")
    if not out:
        raise ValueError("the title has no letters")
    return out
