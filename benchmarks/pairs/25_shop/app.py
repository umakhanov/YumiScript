# The model of a shop: products with a stock, a cart, a discount of 10 % from 100.00 on.
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal


class OutOfStock(Exception):
    pass


@dataclass
class Product:
    name: str
    price: Decimal
    stock: int


@dataclass
class Cart:
    lines: list[tuple[Product, int]] = field(default_factory=list)

    def add(self, product: Product, count: int = 1):
        if count > product.stock:
            raise OutOfStock(f"only {product.stock} of {product.name} left")
        product.stock -= count
        self.lines.append((product, count))

    def total(self) -> Decimal:
        total = sum(product.price * count for product, count in self.lines)
        if total >= 100:
            total *= Decimal("0.9")
        return Decimal(total).quantize(Decimal("0.01"), ROUND_HALF_UP)


tea = Product("tea", Decimal("4.25"), 30)
cup = Product("cup", Decimal("12.99"), 3)
cart = Cart()
cart.add(tea, 10)
cart.add(cup)
print(cart.total())
cart.add(tea, 15)
print(cart.total(), tea.stock)
try:
    cart.add(cup, 3)
except OutOfStock as problem:
    print("error:", problem)
