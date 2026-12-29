"""Small, bounded source excerpts for command-line errors."""
from pathlib import Path
import re
from . import fsprobe


def who_called(error):
    """Who called the function that failed (docs/yep/YEP-0024-who-called.md): one line a call, the innermost first; the same call again is counted, of more than ten lines the middle is left out."""
    folded = []
    for name, token in error.calls:
        if token is None:
            continue
        place = f"{token.source}:{token.line}:{token.col}" if token.source else f"{token.line}:{token.col}"
        line = f"  {'fn' if name == '<lambda>' else name} called at {place}"
        if folded and folded[-1][0] == line:
            folded[-1][1] += 1
        else:
            folded.append([line, 1])
    lines = [line if often == 1 else f"{line} ({often} times)" for line, often in folded]
    if len(lines) > 10:
        lines[8:-1] = [f"  ... {sum(often for _, often in folded[8:-1])} more calls"]
    return "".join("\n" + line for line in lines)


def describe(error, inline=None):
    token = error.token
    if token is None:
        return str(error) + who_called(error)
    line = None
    if token.source and token.line <= 100_000:
        try:
            path = Path(token.source)
            if path.suffix == ".yus" and fsprobe.is_file(path) and path.stat().st_size <= 1024 * 1024:
                with path.open(encoding='utf-8') as stream:
                    for current, text in enumerate(stream, 1):
                        if current == token.line:
                            line = text.rstrip('\r\n')
                            break
        except (OSError, ValueError):
            pass
    elif inline is not None:
        lines = inline.split('\n')
        if token.line <= len(lines):
            line = lines[token.line-1]
    result = str(error)
    if line is not None:
        offset = min(max(token.col-1, 0), len(line))
        start = max(0, offset - 60)
        rest = line[start:start+160]
        clean = ''.join(c if c.isprintable() or c == '\t' else '?' for c in rest).expandtabs(4)
        width = len(rest[:offset-start].expandtabs(4))
        result += '\n  ' + clean + '\n  ' + ' ' * width + '^'
    result += who_called(error)
    detail = error.detail
    if re.search(r'expected [)\]}](?:,|$)', detail):
        result += '\n  Hint: check the matching opening and closing brackets.'
    elif detail.endswith(', incompatible value of type list') and 'list[float]' in detail:
        result += '\n  Hint: a list that exists keeps its whole numbers. Write xs.map(float) to give a list of floats.'
    elif detail.endswith(', incompatible value of type dict') and re.search(r'map\[.*float\]', detail):
        result += '\n  Hint: a map that exists keeps its whole numbers. Where it is made, write them as 1.0 or float(n).'
    elif 'incompatible value of type' in detail:
        result += '\n  Hint: check the annotation and the value. Convert it explicitly if needed.'
    elif detail.startswith('unknown standard module'):
        result += '\n  Hint: check the name after std. See STANDARD_LIBRARY.md.'
    elif 'No such file or directory' in detail:
        result += '\n  Hint: check the file path. Relative imports start in the importing file\'s directory.'
    return result
