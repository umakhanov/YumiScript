goods = [
    {"name": "tea", "price": 3},
    {"name": "cake", "price": 12},
    {"name": "ring", "price": 90},
]
for item in goods:
    if item["price"] > 10:
        print(item["name"])
