from flask import Flask, render_template_string

app = Flask(__name__)
goods = {"Tea": 3, "Milk": 2, "Cake": 12}

PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Shop</title>
  <style>
    body { background: #f3efe6; font-family: sans-serif; }
    .cards { display: flex; gap: 1rem; }
    .card { flex: 1; padding: 1rem; background: white; border-radius: 1rem; }
    @media (max-width: 600px) {
      .cards { flex-direction: column; }
    }
  </style>
</head>
<body>
  <div class="cards">
    {% for name, price in goods.items() %}
    <div class="card">
      <h2>{{ name }}</h2>
      <p>{{ price }}</p>
    </div>
    {% endfor %}
  </div>
</body>
</html>"""


@app.get("/")
def home():
    return render_template_string(PAGE, goods=goods)


app.run(port=8000)
