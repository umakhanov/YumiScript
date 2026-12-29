# All items of a web service that gives them in pages.  Arguments: address, token.
import sys
from itertools import count

import httpx


def all_items(client):
    for page in count(1):
        answer = client.get("/items", params={"page": page}).raise_for_status()
        items = answer.json()["items"]
        if not items:
            return
        yield from items


address, token = sys.argv[1:]
with httpx.Client(
    base_url=address, headers={"Authorization": f"Bearer {token}"}
) as client:
    items = list(all_items(client))
for item in items:
    print(item["name"])
print(f"{len(items)} items")
