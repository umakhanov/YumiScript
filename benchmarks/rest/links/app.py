# Short addresses: make one, follow it, see how often it was used, delete it.
import secrets

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field


class NewLink(BaseModel):
    url: str = Field(pattern="^https://")


app = FastAPI()
links = {}


@app.post("/links", status_code=201)
def add(new: NewLink):
    code = secrets.token_hex(4)
    links[code] = {"code": code, "url": new.url, "visits": 0}
    return links[code]


@app.get("/links/{code}")
def find(code: str):
    if code not in links:
        raise HTTPException(404)
    return links[code]


@app.delete("/links/{code}", status_code=204)
def delete(code: str):
    find(code)
    del links[code]


@app.get("/{code}")
def follow(code: str):
    find(code)["visits"] += 1
    return RedirectResponse(links[code]["url"])


uvicorn.run(app, port=8000)
