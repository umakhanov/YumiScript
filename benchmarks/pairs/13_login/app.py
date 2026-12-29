# A site with sign-up, sign-in and a page only for people who are signed in.
import secrets

from flask import Flask, redirect, render_template_string, request, session
from werkzeug.security import check_password_hash, generate_password_hash

PAGE = """<!doctype html>
<title>Club</title>
{% if name %}
<p>Hello, {{ name }}!</p>
<form method="post" action="/logout"><button>Sign out</button></form>
{% else %}
{% if problem %}<p>{{ problem }}</p>{% endif %}
<form method="post" action="/login">
  <input name="name" required><input name="password" type="password" required>
  <button>Sign in</button><button formaction="/register">Sign up</button>
</form>
{% endif %}
"""

app = Flask(__name__)
app.secret_key = secrets.token_bytes()
users = {}


def page(problem=""):
    return render_template_string(PAGE, name=session.get("name"), problem=problem)


@app.get("/")
def home():
    return page()


@app.post("/register")
def register():
    name = request.form["name"]
    if name in users:
        return page("This name is taken"), 409
    users[name] = generate_password_hash(request.form["password"])
    session["name"] = name
    return redirect("/")


@app.post("/login")
def login():
    name = request.form["name"]
    if name not in users or not check_password_hash(
        users[name], request.form["password"]
    ):
        return page("Wrong name or password"), 401
    session["name"] = name
    return redirect("/")


@app.post("/logout")
def logout():
    session.clear()
    return redirect("/")


app.run(port=8000)
