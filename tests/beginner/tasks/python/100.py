from flask import Flask

app = Flask(__name__)

PAGE = """<!doctype html>
<html lang="en">
<head>
  <title>Fade in</title>
  <style>
    h1 { margin-top: 120vh; opacity: 0; transition: opacity 1s; }
    h1.visible { opacity: 1; }
    button { transition: transform 0.2s; }
    button:hover { transform: translateY(-4px); }
  </style>
</head>
<body>
  <p>Scroll down</p>
  <h1>Welcome</h1>
  <button>Press me</button>
  <script>
    const heading = document.querySelector("h1");
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) heading.classList.add("visible");
    });
    observer.observe(heading);
  </script>
</body>
</html>"""


@app.get("/")
def home():
    return PAGE


app.run(port=8000)
