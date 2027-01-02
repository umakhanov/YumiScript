from dataclasses import dataclass
from math import pi


@dataclass
class Circle:
    r: float

    def area(self):
        return pi * self.r**2


@dataclass
class Square:
    a: float

    def area(self):
        return self.a**2


for shape in [Circle(1), Square(2)]:
    print(f"{shape.area():.2f}")
