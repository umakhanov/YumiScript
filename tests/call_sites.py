"""Checked removal of the call-site positions (`FILE:LINE:COL: `) that native programs put in front of runtime error texts.

The native runtime names the innermost call site in user code in front of a runtime error, like the reference (`yumiscript run`): `p3.yus:11:15: std.files.read_text:
file exceeds 8 MiB`.  Tests whose expected texts are written out by hand (std.process.spawn, std.net, std.poll, ... have no reference counterpart; the security
probes) compare the texts without the positions, AFTER every position has been checked here:
  * it names one of the program's own sources (by file name; the directory may be absent (default build) or the real one (--absolute-paths));
  * the line exists and the column lies inside it;
  * in front of a library failure `std.MODULE.fn: ...` the source text from that column on calls `fn` (the position is the call site of that function);
  * with require=True every library failure text `std.MODULE.fn: ` in the output carries such a position (a missing position is a failure).
A wrong file, line, column or a missing position fails the test (mutation: change one line number in a position or drop it -> AssertionError)."""
import re

POSITION = re.compile(r"((?:/[^\s:'\"]*/)?([^\s:/'\"]+\.yus)):(\d+):(\d+): ")
LIBRARY = re.compile(r"std\.[a-z_]+\.([a-z_0-9]+): ")


def strip_checked(text, sources, require=True, where="output"):
    """text without its positions; sources: {file name: source text}.  Raises AssertionError on a position that does not check."""
    parts = []
    last = 0
    for m in POSITION.finditer(text):
        name, line, col = m.group(2), int(m.group(3)), int(m.group(4))
        if name not in sources:
            raise AssertionError("%s: position %r names no source of the program (%s)" % (where, m.group(0), ", ".join(sorted(sources))))
        lines = sources[name].split("\n")
        if not 1 <= line <= len(lines) or not 1 <= col <= len(lines[line - 1]) + 1:
            raise AssertionError("%s: position %r is outside %s" % (where, m.group(0), name))
        lib = LIBRARY.match(text, m.end())
        if lib and lib.group(1) + "(" not in lines[line - 1][col - 1:]:
            raise AssertionError("%s: position %r does not point at a call of %s (line: %r)" % (where, m.group(0), lib.group(1), lines[line - 1]))
        parts.append(text[last:m.start()])
        last = m.end()
    parts.append(text[last:])
    plain = "".join(parts)
    if require:
        for lib in LIBRARY.finditer(text):
            before = text[:lib.start()]
            # the outermost library text of a line carries the position (an inner one, `std.a.f: std.b.g: ...`, is part of its message)
            if not re.search(r"\.yus:\d+:\d+: $", before) and not re.search(r"std\.[a-z_]+\.[a-z_0-9]+: $", before):
                raise AssertionError("%s: library failure without its call-site position at %r" % (where, text[max(0, lib.start() - 40):lib.end() + 20]))
    return plain
