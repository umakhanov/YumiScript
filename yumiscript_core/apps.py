"""Public application libraries. Each import receives a fresh export mapping."""
def get_module(name):
    if name == "web":
        from .apps_web import BINDINGS
    elif name == "ui":
        from .apps_ui import BINDINGS
    elif name == "game":
        from .apps_game import BINDINGS
    elif name == "telegram":
        from .apps_telegram import BINDINGS
    elif name == "ai":
        from .apps_ai import BINDINGS
    else:
        raise KeyError(name)
    return BINDINGS.copy()
