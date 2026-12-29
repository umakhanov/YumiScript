"""std.decimal: exact decimal numbers for money. No floating point anywhere.

A `Dec` is immutable. Addition, subtraction and multiplication are exact; division always needs a number of decimal
places and a rounding mode, so no rounding ever happens silently. Conversion to storage is explicit and lossless:
a canonical plain string (TEXT in SQLite, NUMERIC in PostgreSQL) or an integer count of minor units (kopecks, cents).
"""
import decimal
import re

PLAIN = re.compile(r"-?[0-9]{1,1000}(\.[0-9]{1,1000})?")
MAX_PLACES = 1000
MAX_DIGITS = 2000  # a result with more digits than this is refused instead of eating memory
MODES = ("half_up", "half_even", "half_down", "up", "down", "ceiling", "floor")
MODE_HELP = "rounding mode must be one of: " + ", ".join(MODES)
FLOAT_HELP = "decimal and float cannot be mixed; write the number as text: decimal.parse(\"1.50\")"


def _parts(d):
    """(integer, exponent) with value = integer * 10**exponent."""
    sign, digits, exponent = d.as_tuple()
    number = int("".join(map(str, digits)) or "0")
    return (-number if sign else number), exponent


def _make(number, exponent):
    if abs(exponent) > MAX_DIGITS * 2 or len(str(abs(number))) > MAX_DIGITS:
        raise ValueError("number is too large")
    return Dec(decimal.Decimal((1 if number < 0 else 0, tuple(map(int, str(abs(number)))), exponent)))


def round_ratio(numerator, denominator, mode):
    """Round the exact fraction numerator/denominator to an integer with the named mode. Pure integer arithmetic."""
    if mode not in MODES:
        raise ValueError(MODE_HELP)
    if denominator < 0:
        numerator, denominator = -numerator, -denominator
    quotient, remainder = divmod(abs(numerator), denominator)
    negative = numerator < 0
    if remainder:
        twice = remainder * 2
        if mode == "up":
            quotient += 1
        elif mode == "ceiling":
            quotient += 0 if negative else 1
        elif mode == "floor":
            quotient += 1 if negative else 0
        elif mode == "half_up":
            quotient += 1 if twice >= denominator else 0
        elif mode == "half_down":
            quotient += 1 if twice > denominator else 0
        elif mode == "half_even":
            quotient += 1 if twice > denominator or (twice == denominator and quotient % 2) else 0
        # "down" truncates toward zero: nothing to add
    return -quotient if negative else quotient


def _mode(mode):
    if mode not in MODES:  # checked first: a typo must fail even when no rounding turns out to be needed
        raise ValueError(MODE_HELP)
    return mode


def _places(places):
    if type(places) is not int or not 0 <= places <= MAX_PLACES:
        raise ValueError(f"places must be a whole number from 0 to {MAX_PLACES}")
    return places


class Dec:
    __slots__ = ("_d",)

    def __init__(self, value):
        d = value
        if d.is_zero():  # no negative zero: "-0.00" would be a nasty surprise in a ledger
            d = decimal.Decimal((0, (0,), d.as_tuple().exponent))
        object.__setattr__(self, "_d", d)

    def __setattr__(self, name, value):
        raise AttributeError("decimal values are immutable")

    # -- text
    def __str__(self):
        return format(self._d, "f")

    def __repr__(self):
        return f"decimal({self})"

    def __hash__(self):
        return hash(self._d)

    # -- arithmetic: exact, with Dec or int; floats are refused everywhere
    @staticmethod
    def coerce(other):
        if isinstance(other, Dec):
            return other
        if type(other) is int:
            return _make(other, 0)
        if isinstance(other, float):
            raise TypeError(FLOAT_HELP)
        return None

    def __add__(self, other):
        o = Dec.coerce(other)
        if o is None:
            return NotImplemented
        (a, ae), (b, be) = _parts(self._d), _parts(o._d)
        low = min(ae, be)
        return _make(a * 10 ** (ae - low) + b * 10 ** (be - low), low)

    __radd__ = __add__

    def __sub__(self, other):
        o = Dec.coerce(other)
        if o is None:
            return NotImplemented
        return self + (-o)

    def __rsub__(self, other):
        o = Dec.coerce(other)
        if o is None:
            return NotImplemented
        return o + (-self)

    def __mul__(self, other):
        o = Dec.coerce(other)
        if o is None:
            return NotImplemented
        (a, ae), (b, be) = _parts(self._d), _parts(o._d)
        return _make(a * b, ae + be)

    __rmul__ = __mul__

    def __neg__(self):
        a, e = _parts(self._d)
        return _make(-a, e)

    def __pos__(self):
        return self

    def __abs__(self):
        return -self if self._d < 0 else self

    def __truediv__(self, other):
        raise TypeError("use decimal.div(a, b, places, mode): division must say how to round")

    __rtruediv__ = __floordiv__ = __rfloordiv__ = __mod__ = __rmod__ = __pow__ = __rpow__ = __truediv__

    # -- comparison
    def _cmp(self, other):
        o = Dec.coerce(other)
        if o is None:
            return None
        return (self._d > o._d) - (self._d < o._d)

    def __eq__(self, other):
        c = self._cmp(other)
        return False if c is None else c == 0

    def __ne__(self, other):
        return not self == other

    def __lt__(self, other):
        c = self._cmp(other)
        return NotImplemented if c is None else c < 0

    def __le__(self, other):
        c = self._cmp(other)
        return NotImplemented if c is None else c <= 0

    def __gt__(self, other):
        c = self._cmp(other)
        return NotImplemented if c is None else c > 0

    def __ge__(self, other):
        c = self._cmp(other)
        return NotImplemented if c is None else c >= 0

    def __bool__(self):
        return not self._d.is_zero()

    def __float__(self, *_):
        raise TypeError("a decimal cannot be turned into a float or int implicitly; use decimal.to_str, decimal.to_minor or decimal.round")

    __int__ = __index__ = __round__ = __trunc__ = __floor__ = __ceil__ = __float__

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self


def _dec(value, what="value"):
    if not isinstance(value, Dec):
        if isinstance(value, float):
            raise ValueError(FLOAT_HELP)
        raise ValueError(f"{what} must be a decimal; make one with decimal.parse")
    return value


def parse(value):
    """Text like "12.50", "-0.005" or "1000" (or a whole number) -> decimal. Strict: no exponent, spaces, "+" or "5."."""
    if isinstance(value, Dec):
        return value
    if type(value) is int:
        return _make(value, 0)
    if isinstance(value, float):
        raise ValueError(FLOAT_HELP)
    if type(value) is not str or not PLAIN.fullmatch(value):
        raise ValueError("expected plain decimal text such as \"12.50\" or \"-3\"")
    return Dec(decimal.Decimal(value))


def from_minor(amount, exponent=2):
    """Integer minor units -> decimal: from_minor(1250) is 12.50."""
    if type(amount) is not int or type(exponent) is not int or not 0 <= exponent <= MAX_PLACES:
        raise ValueError("expected a whole number of minor units and a number of places 0.." + str(MAX_PLACES))
    return _make(amount, -exponent)


def to_minor(value, exponent=2, mode=None):
    """Decimal -> integer minor units. Without `mode` the value must fit exactly (12.505 is an error for 2 places);
    with a mode it is rounded the way you name."""
    value = _dec(value)
    if type(exponent) is not int or not 0 <= exponent <= MAX_PLACES:
        raise ValueError(f"places must be a whole number from 0 to {MAX_PLACES}")
    if mode is not None:
        _mode(mode)
    number, e = _parts(value._d)
    shift = e + exponent
    if shift >= 0:
        return number * 10 ** shift
    denominator = 10 ** (-shift)
    if mode is None:
        if number % denominator:
            raise ValueError(f"{value} does not fit exactly into {exponent} places; pass a rounding mode")
        return number // denominator
    return round_ratio(number, denominator, mode)


def round_to(value, places=2, mode="half_even"):
    value = _dec(value)
    places = _places(places)
    _mode(mode)
    number, e = _parts(value._d)
    shift = e + places
    if shift >= 0:
        return _make(number * 10 ** shift, -places)
    return _make(round_ratio(number, 10 ** (-shift), mode), -places)


def div(a, b, places=2, mode="half_even"):
    """a / b rounded to `places` decimal places with `mode`; the rounding is applied once, to the exact quotient."""
    a, b = _dec(a, "dividend"), _dec(b, "divisor")
    places = _places(places)
    _mode(mode)
    if b._d.is_zero():
        raise ValueError("division by zero")
    (x, xe), (y, ye) = _parts(a._d), _parts(b._d)
    power = xe - ye + places
    numerator, denominator = (x * 10 ** power, y) if power >= 0 else (x, y * 10 ** (-power))
    if power > MAX_DIGITS * 2 or -power > MAX_DIGITS * 2:
        raise ValueError("number is too large")
    return _make(round_ratio(numerator, denominator, mode), -places)


def fmt(value, places=2, mode="half_even", thousands="", point="."):
    """Text for people: rounded explicitly to `places`, optional thousands separator, e.g. fmt(x, 2, "half_up", " ", ",")."""
    for sep in (thousands, point):
        if type(sep) is not str or len(sep) > 3 or any(c.isdigit() or c in "-+" for c in sep):
            raise ValueError("separators are up to 3 characters and cannot contain digits or signs")
    if not point or point == thousands:
        raise ValueError("the decimal point must be non-empty and different from the thousands separator")
    rounded = round_to(value, places, mode)
    text = str(abs(rounded))
    whole, _, fraction = text.partition(".")
    if thousands:
        groups = []
        while len(whole) > 3:
            groups.insert(0, whole[-3:])
            whole = whole[:-3]
        whole = thousands.join([whole, *groups])
    out = whole + (point + fraction if fraction else "")
    return ("-" if rounded < 0 else "") + out


def compare(a, b):
    a, b = _dec(a), _dec(b)
    return (a._d > b._d) - (a._d < b._d)


def total(values):
    if not isinstance(values, list):
        raise ValueError("expected a list of decimals")
    out = _make(0, 0)
    for item in values:
        out = out + _dec(item, "list item")
    return out


def scale(value):
    """How many digits are written after the point (12.50 -> 2)."""
    return max(0, -_dec(value)._d.as_tuple().exponent)


def strip(value):
    """The same number without trailing zeros (12.50 -> 12.5, 100 stays 100)."""
    number, e = _parts(_dec(value)._d)
    while number and number % 10 == 0 and e < 0:
        number //= 10
        e += 1
    return _make(number, e) if number else _make(0, 0)


def to_int(value):
    """Whole-number value as an int; error if there is a fractional part."""
    return to_minor(value, 0)


BINDINGS = {
    "parse": parse, "to_str": lambda v: str(_dec(v)), "from_minor": from_minor, "to_minor": to_minor, "round": round_to,
    "div": div, "format": fmt, "compare": compare, "sum": total, "scale": scale, "strip": strip, "to_int": to_int,
    "add": lambda a, b: _dec(a) + _dec(b), "sub": lambda a, b: _dec(a) - _dec(b), "mul": lambda a, b: _dec(a) * _dec(b),
    "neg": lambda a: -_dec(a), "abs": lambda a: abs(_dec(a)), "sign": lambda a: compare(a, _make(0, 0)),
    "is_zero": lambda a: not _dec(a), "is_decimal": lambda v: isinstance(v, Dec),
    "min": lambda a, b: a if compare(a, b) <= 0 else b, "max": lambda a, b: a if compare(a, b) >= 0 else b,
    "modes": list(MODES),
}
