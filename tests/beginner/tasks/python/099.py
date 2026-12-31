from flask import Flask, request

app = Flask(__name__)


@app.get("/sum")
def add():
    try:
        return {"sum": int(request.args["a"]) + int(request.args["b"])}
    except ValueError:
        return {"error": "a and b must be numbers"}, 422


app.run(port=8000)
