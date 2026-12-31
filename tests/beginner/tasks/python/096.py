from flask import Flask, redirect, render_template_string, request

app = Flask(__name__)
entries = []

PAGE = """<!doctype html>
<html lang="en">
<title>Guest book</title>
<h1>Guest book</h1>
<form method="post">
  <input name="text" aria-label="Your words" required>
  <button>Send</button>
</form>
{% for entry in entries %}
<p>{{ entry }}</p>
{% endfor %}
</html>"""


@app.get("/")
def show():
    return render_template_string(PAGE, entries=entries)


@app.post("/")
def add():
    entries.append(request.form["text"])
    return redirect("/")


app.run(port=8000)
