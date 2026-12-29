# A client of a web API: all pages of a list, a call that is repeated after 503, a checked answer, a file in each direction, a status.
# Arguments: address, file to send, file to write.
import os
import sys

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

base, source, target = sys.argv[1:4]
base += "/v1"
session = requests.Session()
session.headers["Authorization"] = "Bearer demo-token"
session.mount("http", HTTPAdapter(max_retries=Retry(total=3, backoff_factor=0.2, status_forcelist=[429, 500, 502, 503, 504])))


def call(method, path, **options):
    answer = session.request(method, base + path, timeout=10, **options)
    answer.raise_for_status()
    return answer


items, params = [], {}
while True:
    page = call("GET", "/cursor", params=params).json()
    items += page["data"]
    if page["next"] is None:
        break
    params = {"after": page["next"]}
print(items)
flaky = call("GET", "/flaky").json()
if not isinstance(flaky, dict) or not isinstance(flaky.get("ok"), bool):
    raise TypeError("ok: expected bool")
if flaky["ok"]:
    print("ready")
with open(source, "rb") as file:
    sent = call("POST", "/upload", files={"file": file}, data={"title": "Report"}).json()
print(sent["files"][0][3])
size = 0
with call("GET", "/big", params={"pieces": 160}, stream=True) as answer, open(target + ".part", "wb") as file:
    for piece in answer.iter_content(65536):
        size += file.write(piece)
os.replace(target + ".part", target)
print(size)
print(session.get(base + "/missing", timeout=10).status_code)
