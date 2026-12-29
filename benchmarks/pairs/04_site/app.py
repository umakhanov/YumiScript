# A small site: a guest book with a form.
from flask import Flask, redirect, render_template_string, request

PAGE = """<!doctype html>
<title>Guest book</title>
<h1>Guest book</h1>
<form method="post" action="/add"><input name="text" required><button>Add</button></form>
<ul>{% for note in notes %}<li>{{ note }}</li>{% endfor %}</ul>
"""

app = Flask(__name__)
notes = []


@app.get("/")
def home():
    return render_template_string(PAGE, notes=notes)


@app.post("/add")
def add():
    notes.append(request.form["text"])
    return redirect("/")


app.run(port=8000)
