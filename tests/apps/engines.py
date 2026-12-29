"""engines.py firefox|webkit MODULE[.Class.test] ...: the browser tests of this directory in the engine of Firefox, or of Safari (and of every browser of an iPhone), instead of Chromium.

Needs Playwright's own browsers: python3 -m playwright install firefox webkit.  Where a test asks for something that Playwright has only in Chromium, it is an error of the test and not
of the page: read what it says."""
import os
import sys
import unittest

from playwright.sync_api import BrowserType, _context_manager

engine = sys.argv[1]
os.environ["YUMI_TEST_ENGINE"] = engine
started = BrowserType.launch
begun = _context_manager.PlaywrightContextManager.__enter__
play = None


def launch(self, **options):
    for name in ("executable_path", "args", "channel"):
        options.pop(name, None)
    if engine == "firefox":
        options.setdefault("firefox_user_prefs", {"media.navigator.streams.fake": True, "media.navigator.permission.disabled": True, "dom.events.testing.asyncClipboard": True})
    return started(getattr(play, engine), **options)


def begin(manager):
    global play
    play = begun(manager)
    return play


if __name__ == "__main__":
    BrowserType.launch = launch
    _context_manager.PlaywrightContextManager.__enter__ = _context_manager.PlaywrightContextManager.start = begin
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    unittest.main(module=None, argv=["engines.py", *sys.argv[2:]])
