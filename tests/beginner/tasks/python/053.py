basket = {"tea": 2, "milk": 3}
prices = {"tea": 3, "milk": 2}
print(sum(count * prices[name] for name, count in basket.items()))
