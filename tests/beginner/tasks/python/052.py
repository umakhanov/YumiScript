prices = {"tea": 3, "milk": 2}
for name in prices:
    prices[name] += 1
for name, price in prices.items():
    print(name, price)
