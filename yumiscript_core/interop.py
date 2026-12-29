"""Explicit embedding bridge. Host callables are trusted and opt-in."""
import math

from .frontend import YumiScriptError


def value_copy(value, remaining, depth=0):
    remaining[0] -= 1
    if remaining[0] < 0 or depth > 64:
        raise YumiScriptError("Python bridge value exceeds limits")
    kind = type(value)
    if value is None or kind in (bool, int, str):
        return value
    if kind is float and math.isfinite(value):
        return value
    if kind is list:
        return [value_copy(item, remaining, depth + 1) for item in value]
    if kind is tuple:
        return tuple(value_copy(item, remaining, depth + 1) for item in value)
    if kind is dict and all(type(key) is str for key in value):
        return {key: value_copy(val, remaining, depth + 1) for key, val in value.items()}
    raise YumiScriptError(f"unsupported Python bridge value: {kind.__name__}")


def bridge(capabilities):
    callbacks = dict(capabilities)

    def call(name, *args):
        if type(name) is not str or name not in callbacks:
            raise YumiScriptError("Python capability not granted")
        budget = [100_000]
        copied = [value_copy(arg, budget) for arg in args]
        try:
            result = callbacks[name](*copied)
        except Exception as exc:
            raise YumiScriptError(f"Python capability failed ({type(exc).__name__})") from None
        return value_copy(result, [100_000])

    return {"call": call}
