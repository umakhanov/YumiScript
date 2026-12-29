# The API of todobackend.com: a list of things to do, each with its own address.
from itertools import count

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel


class NewTodo(BaseModel):
    title: str
    order: int = 0


class Change(BaseModel):
    title: str = ""
    order: int = 0
    completed: bool = False


app = FastAPI()
todos = {}
numbers = count(1)


@app.get("/todos")
def list_todos():
    return list(todos.values())


@app.post("/todos", status_code=201)
def add(new: NewTodo, request: Request):
    id = next(numbers)
    url = str(request.url_for("find", id=id))
    todos[id] = {"id": id, **new.model_dump(), "completed": False, "url": url}
    return todos[id]


@app.delete("/todos", status_code=204)
def clear():
    todos.clear()


@app.get("/todos/{id}")
def find(id: int):
    if id not in todos:
        raise HTTPException(404)
    return todos[id]


@app.patch("/todos/{id}")
def change(id: int, new: Change):
    find(id).update(new.model_dump(exclude_unset=True))
    return todos[id]


@app.delete("/todos/{id}", status_code=204)
def delete(id: int):
    find(id)
    del todos[id]


uvicorn.run(app, port=8000)
