"""Small declarative HTML renderer with escaped values and a bounded tag set."""
from dataclasses import dataclass
from html import escape
import re
import os

TAGS = frozenset("main section article nav header footer h1 h2 h3 p span div ul ol li table thead tbody tr th td form dialog label input button a img strong em".split())
VOID = {"img", "input"}
ATTR = {"class", "id", "name", "value", "type", "method", "action", "href", "src",
        "alt", "placeholder", "required", "for", "title", "aria-label", "disabled", "open", "role", "aria-live"}
THEME = """
:root{color-scheme:light dark;font:17px/1.5 system-ui,sans-serif}
body{max-width:65rem;margin:auto;padding:clamp(1rem,4vw,4rem)}
main,section,form{display:grid;gap:.8rem}h1,h2,p{margin:0}
input,button{box-sizing:border-box;font:inherit;padding:.45em .7em;max-width:100%}
button{cursor:pointer}img{max-width:100%;height:auto}table{border-collapse:collapse}
th,td{text-align:start;padding:.4em;border-bottom:1px solid #888}
.grid{display:grid;gap:1rem;grid-template-columns:repeat(auto-fit,minmax(min(100%,16rem),1fr))}
"""


@dataclass(frozen=True)
class Node:
    tag: str
    attrs: tuple
    children: tuple


def element(tag, attrs, children):
    if tag not in TAGS or not isinstance(attrs, dict) or not isinstance(children, list):
        raise ValueError("invalid UI element")
    if tag in VOID and children:
        raise ValueError("empty element cannot have children")
    fields = []
    for key, value in attrs.items():
        if key not in ATTR:
            raise ValueError("unsupported HTML attribute")
        if key in {"href", "action", "src"}:
            if not isinstance(value, str) or not re.fullmatch(r"/(?!/|%(?:[01]|2[Ff]|5[Cc]))(?:[A-Za-z0-9/_.?&=%+#~:@!$,;()*-]|(?=[^\x00-\xbf])[^\W\d_])*|#[A-Za-z0-9_-]+", value):
                raise ValueError("expected a local URL")
        if value is not None and value is not False:
            fields.append((key, key if value is True else str(value)))
    return Node(tag, tuple(fields), tuple(children))


def render(node):
    if not isinstance(node, Node):
        return escape(str(node), quote=True)
    attrs = "".join(f' {k}="{escape(v, quote=True)}"' for k, v in node.attrs)
    opening = f"<{node.tag}{attrs}>"
    if node.tag in VOID:
        return opening
    return opening + "".join(map(render, node.children)) + f"</{node.tag}>"


def page(title, root, css="", js=""):
    from .apps_web import RELOAD_ID
    if not isinstance(css, str) or not isinstance(js, str):
        raise ValueError("expected trusted CSS and JS strings")
    if re.search(r"</style", css, re.I) or re.search(r"</script", js, re.I):
        raise ValueError("use inline CSS/JS without closing HTML tags")
    if os.environ.get("YUMI_DEV_RELOAD") == "1":
        js += f""";
setInterval(async () => {{
    try {{
        const r = await fetch('/__yumiscript_reload', {{cache:'no-store'}});
        if (r.ok && (await r.text()) !== '{RELOAD_ID}') location.reload();
    }} catch (_) {{}}
}}, 1200);
"""
    script = f"<script>{js}</script>" if js else ""
    return ('<!doctype html><html><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(str(title))}</title><style>{THEME}{css}</style>'
            f'</head><body>{render(root)}{script}</body></html>')


BINDINGS = {"element": element, "render": render, "page": page}
