"""The command line `yumiscript` of this tree, for the tests of programs that only the native tools know: std.ui (ui.html, ui.run) and web.program.  The Python reference does not have
these names (docs/stages/j.md, "Программы только для нативного `yumiscript`"), so the projects are created, tested and run the way a user does it.

YUMI_TEST_EXE names a finished `yumiscript`; without it the tools are built once from the seed of the tree (tree_tools.build_tools)."""
import atexit
import functools
import os
import tempfile

import test_workflow

_built = None


def native():
    """[path of yumiscript]: put it in front of the arguments"""
    global _built
    if "YUMI_TEST_EXE" in os.environ:
        return [os.environ["YUMI_TEST_EXE"]]
    if _built is None:
        from tree_tools import build_tools
        folder = tempfile.TemporaryDirectory(prefix="yumiscript-native-")
        atexit.register(folder.cleanup)
        _built = str(build_tools(folder.name) / "yumiscript")
    return [_built]


# a run builds the program first, so its first words come later than those of the reference
@functools.wraps(test_workflow.cli)
def cli(*args, **options):
    return test_workflow.cli(*args, command=native(), timeout=180, **options)


@functools.wraps(test_workflow.serve)
def serve(*args):
    return test_workflow.serve(*args, command=native(), wait=90)
