# The addresses of urls.txt, five at a time: STATUS SIZE ADDRESS in the order of the file.
import asyncio
from pathlib import Path

import httpx


async def check(client, limit, url):
    async with limit:
        try:
            answer = await client.get(url)
            return f"{answer.status_code} {len(answer.text)} {url}"
        except httpx.TransportError:
            return f"failed {url}"


async def main():
    limit = asyncio.Semaphore(5)
    async with httpx.AsyncClient() as client:
        urls = Path("urls.txt").read_text().split()
        for line in await asyncio.gather(*(check(client, limit, url) for url in urls)):
            print(line)


asyncio.run(main())
