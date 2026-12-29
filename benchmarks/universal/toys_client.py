# A program with a client generated from /openapi.json (toy_shop_client: openapi-python-client generate --url ADDRESS/openapi.json).  Argument: the address.
import sys

from toy_shop_client import Client
from toy_shop_client.api.toys import delete_v1_toys_id, get_v1_toys, get_v1_toys_id, post_v1_toys
from toy_shop_client.models import PostV1ToysBody


def good(answer):
    if answer.status_code >= 400:
        raise RuntimeError("HTTP %d" % answer.status_code)
    return answer


client = Client(base_url=sys.argv[1])
print(good(post_v1_toys.sync_detailed(client=client, body=PostV1ToysBody(name="car", tags=["red"]))).parsed["id"])
good(post_v1_toys.sync_detailed(client=client, body=PostV1ToysBody(name="ball")))
for toy in good(get_v1_toys.sync_detailed(client=client, tag="red")).parsed:
    print(toy["name"])
good(delete_v1_toys_id.sync_detailed("1", client=client))
try:
    good(get_v1_toys_id.sync_detailed("1", client=client))
except RuntimeError:
    print("gone")
