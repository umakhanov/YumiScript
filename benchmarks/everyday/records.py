from collections import Counter
from dataclasses import dataclass

@dataclass(frozen=True)
class Sale:
    id: int
    shop: str
    price: int

x = 1
sales = []
for i in range(1000000):
    x = (x * 1103515245 + 12345) % 2147483648
    sales.append(Sale(i, "shop" + str(x % 1000), x // 1000 % 100000))
dear = sorted(sales, key=lambda s: s.price)
sums = Counter()
for s in sales:
    sums[s.shop] += s.price
print(dear[0].price, dear[500000].price, dear[-1].price, "{" + ", ".join(f"{k}: {v}" for k, v in sums.most_common(3)) + "}")
