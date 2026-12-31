from flask import Flask

app = Flask(__name__)


@app.get("/")
def home():
    return """<!doctype html>
<html lang="en">
<title>Hello</title>
<h1>Hello</h1>
<p>It works</p>
</html>"""


app.run(port=8000)
