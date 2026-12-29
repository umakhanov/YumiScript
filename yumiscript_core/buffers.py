"""Mutable growth buffers: ListBuilder, StringBuilder and ByteBuffer (`std.collections`).

Lists, strings and bytes in YumiScript are values: `xs = append(xs, x)` builds a new list. These three are explicit mutable
objects with identity semantics (like class instances), so a loop that adds n items costs O(n) instead of O(n^2).
Bytes are lists of integers in 0..255; a ByteBuffer packs and unpacks fixed-width integers.
"""
import re

from .frontend import YumiScriptError

MAX_ITEMS = 1 << 28   # a growth buffer never holds more than this many items (a sanity limit, not a quota)
_NUMERIC = re.compile(r"(put|set|read)_([ui])(8|16|32|64)(?:_(le|be))?\Z")


def _index(label, value, what="index"):
    if type(value) is not int:
        raise ValueError(f"{label}: {what} must be an integer")
    return value


def _check_room(label, size, extra):
    if size + extra > MAX_ITEMS:
        raise ValueError(f"{label}: size limit exceeded")


def _p(label):
    return label + ": " if label else ""


def int_to_bytes(label, value, size, order, signed):
    if type(value) is not int:
        raise ValueError(f"{_p(label)}expected an integer")
    bits = size * 8
    low, high = (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if signed else (0, (1 << bits) - 1)
    if not low <= value <= high:
        raise ValueError(f"{_p(label)}value out of range for {'signed' if signed else 'unsigned'} {bits}-bit integer")
    return list(value.to_bytes(size, order, signed=signed))


def bytes_to_int(label, items, order, signed):
    if order not in ("little", "big"):
        raise ValueError(f"{_p(label)}byte order must be \"little\" or \"big\"")
    if not isinstance(items, list) or not all(type(v) is int and 0 <= v <= 255 for v in items):
        raise ValueError(f"{_p(label)}expected list of bytes (integers in 0..255)")
    if not items:
        raise ValueError(f"{_p(label)}expected at least one byte")
    return int.from_bytes(bytes(items), order, signed=signed)


def _byte_list(label, items):
    if not isinstance(items, list) or not all(type(v) is int and 0 <= v <= 255 for v in items):
        raise ValueError(f"{label}: expected list of bytes (integers in 0..255)")
    return items


class Buffer:
    label = "buffer"

    def member(self, name):
        method = getattr(self, "m_" + name, None) if re.fullmatch(r"[a-z_0-9]+", name) else None
        if method is None:
            numeric = _NUMERIC.fullmatch(name) if isinstance(self, ByteBuffer) else None
            if numeric is None:
                raise YumiScriptError(f"unknown {self.label} method: {name}")
            return self._numeric(name, *numeric.groups())
        return method

    def __repr__(self):
        return f"<{self.label} of {len(self)}>"

    __str__ = __repr__


class ListBuilder(Buffer):
    label = "list_builder"

    def __init__(self):
        self.items = []

    def __len__(self):
        return len(self.items)

    def m_push(self, value):
        _check_room(self.label, len(self.items), 1)
        self.items.append(value)

    def m_extend(self, values):
        if not isinstance(values, list):
            raise ValueError("list_builder.extend: expected a list")
        _check_room(self.label, len(self.items), len(values))
        self.items.extend(values)

    def m_pop(self):
        if not self.items:
            raise ValueError("list_builder.pop: empty")
        return self.items.pop()

    def m_last(self):
        if not self.items:
            raise ValueError("list_builder.last: empty")
        return self.items[-1]

    def m_get(self, i):
        i = _index(self.label + ".get", i)
        if not 0 <= i < len(self.items):
            raise ValueError("list_builder.get: index out of range")
        return self.items[i]

    def m_set(self, i, value):
        i = _index(self.label + ".set", i)
        if not 0 <= i < len(self.items):
            raise ValueError("list_builder.set: index out of range")
        self.items[i] = value

    def m_len(self):
        return len(self.items)

    def m_clear(self):
        self.items.clear()

    def m_reserve(self, n):
        if type(n) is not int or n < 0 or n > MAX_ITEMS:
            raise ValueError("list_builder.reserve: expected a size in 0..%d" % MAX_ITEMS)

    def m_to_list(self):
        return list(self.items)

    def m_take(self):
        items, self.items = self.items, []
        return items


class StringBuilder(Buffer):
    label = "string_builder"

    def __init__(self):
        self.parts = []
        self.size = 0

    def __len__(self):
        return self.size

    def m_push(self, text):
        if not isinstance(text, str):
            raise ValueError("string_builder.push: expected text")
        _check_room(self.label, self.size, len(text))
        self.parts.append(text)
        self.size += len(text)

    def m_len(self):
        return self.size

    def m_clear(self):
        self.parts, self.size = [], 0

    def m_reserve(self, n):
        if type(n) is not int or n < 0 or n > MAX_ITEMS:
            raise ValueError("string_builder.reserve: expected a size in 0..%d" % MAX_ITEMS)

    def m_to_string(self):
        text = "".join(self.parts)
        self.parts = [text] if text else []
        return text

    def m_take(self):
        text = "".join(self.parts)
        self.parts, self.size = [], 0
        return text


class ByteBuffer(Buffer):
    label = "byte_buffer"

    def __init__(self):
        self.data = bytearray()

    def __len__(self):
        return len(self.data)

    def _numeric(self, name, action, kind, bits, order):
        size, signed = int(bits) // 8, kind == "i"
        endian = "big" if order == "be" else "little"
        label = f"{self.label}.{name}"
        if action == "put":
            def put(value):
                _check_room(self.label, len(self.data), size)
                self.data.extend(int_to_bytes(label, value, size, endian, signed))
            return put
        if action == "set":
            def put_at(offset, value):
                offset = _index(label, offset, "offset")
                if not 0 <= offset <= len(self.data) - size:
                    raise ValueError(f"{label}: offset out of range")
                self.data[offset:offset + size] = int_to_bytes(label, value, size, endian, signed)
            return put_at

        def read(offset):
            offset = _index(label, offset, "offset")
            if not 0 <= offset <= len(self.data) - size:
                raise ValueError(f"{label}: offset out of range")
            return int.from_bytes(self.data[offset:offset + size], endian, signed=signed)
        return read

    def m_push(self, value):
        if type(value) is not int or not 0 <= value <= 255:
            raise ValueError("byte_buffer.push: expected an integer in 0..255")
        _check_room(self.label, len(self.data), 1)
        self.data.append(value)

    def m_extend(self, values):
        _byte_list("byte_buffer.extend", values)
        _check_room(self.label, len(self.data), len(values))
        self.data.extend(values)

    def m_put_text(self, text):
        if not isinstance(text, str):
            raise ValueError("byte_buffer.put_text: expected text")
        try:
            encoded = text.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("byte_buffer.put_text: text is not valid Unicode") from None
        _check_room(self.label, len(self.data), len(encoded))
        self.data.extend(encoded)

    def m_pad_to(self, alignment, fill=0):
        if type(alignment) is not int or not 1 <= alignment <= 1 << 20:
            raise ValueError("byte_buffer.pad_to: expected an alignment in 1..1048576")
        if type(fill) is not int or not 0 <= fill <= 255:
            raise ValueError("byte_buffer.pad_to: fill must be a byte")
        extra = -len(self.data) % alignment
        _check_room(self.label, len(self.data), extra)
        self.data.extend(bytes([fill]) * extra)

    def m_get(self, i):
        i = _index(self.label + ".get", i)
        if not 0 <= i < len(self.data):
            raise ValueError("byte_buffer.get: index out of range")
        return self.data[i]

    def m_set(self, i, value):
        i = _index(self.label + ".set", i)
        if not 0 <= i < len(self.data):
            raise ValueError("byte_buffer.set: index out of range")
        if type(value) is not int or not 0 <= value <= 255:
            raise ValueError("byte_buffer.set: expected an integer in 0..255")
        self.data[i] = value

    def m_slice(self, start, stop):
        start, stop = _index(self.label + ".slice", start), _index(self.label + ".slice", stop)
        if not 0 <= start <= stop <= len(self.data):
            raise ValueError("byte_buffer.slice: range out of bounds")
        return list(self.data[start:stop])

    def m_pop(self):
        if not self.data:
            raise ValueError("byte_buffer.pop: empty")
        return self.data.pop()

    def m_len(self):
        return len(self.data)

    def m_clear(self):
        self.data.clear()

    def m_reserve(self, n):
        if type(n) is not int or n < 0 or n > MAX_ITEMS:
            raise ValueError("byte_buffer.reserve: expected a size in 0..%d" % MAX_ITEMS)

    def m_to_list(self):
        return list(self.data)

    def m_take(self):
        items = list(self.data)
        self.data.clear()
        return items

    def m_to_text(self):
        try:
            return self.data.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("byte_buffer.to_text: invalid UTF-8") from None
