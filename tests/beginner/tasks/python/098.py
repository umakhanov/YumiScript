from flask import Flask, abort

app = Flask(__name__)
products = {"tea": 3, "cake": 12}


@app.get("/<name>")
def product(name):
    if name not in products:
        abort(404)
    return f"""<!doctype html>
<html lang="en">
<title>{name.title()}</title>
<h1>{name.title()}</h1>
<p>{products[name]} €</p>
</html>"""


app.run(port=8000)
