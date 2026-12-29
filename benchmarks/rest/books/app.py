# A REST API for books: list (also by author), add, read, delete.
from itertools import count

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


class NewBook(BaseModel):
    title: str = Field(min_length=1)
    author: str


class Book(NewBook):
    id: int


app = FastAPI()
books: dict[int, Book] = {}
numbers = count(1)


@app.get("/books")
def list_books(author: str = "") -> list[Book]:
    return [book for book in books.values() if author in ("", book.author)]


@app.post("/books", status_code=201)
def add(new: NewBook) -> Book:
    book = Book(id=next(numbers), **new.model_dump())
    books[book.id] = book
    return book


@app.get("/books/{id}")
def find(id: int) -> Book:
    if id not in books:
        raise HTTPException(404, "no such book")
    return books[id]


@app.delete("/books/{id}", status_code=204)
def delete(id: int) -> None:
    find(id)
    del books[id]


uvicorn.run(app, port=8000)
