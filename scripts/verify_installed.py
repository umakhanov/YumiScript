"""Run project acceptance against an installed yumiscript executable."""
from pathlib import Path
import os
import shutil
import sys
import unittest

if __name__ == '__main__':
    executable = shutil.which('yumiscript')
    if not executable:
        raise SystemExit('Put the installed yumiscript executable on PATH first')
    os.environ['YUMI_TEST_EXE'] = executable
    tests = Path(__file__).resolve().parents[1] / 'tests'
    sys.path.insert(0, str(tests))
    sys.path.insert(0, str(tests.parent))
    ok = True
    for pattern in ('test_workflow.py', 'test_templates.py', 'test_platform.py', 'test_workers.py', 'test_web_schema.py', 'test_sessions.py'):
        suite = unittest.defaultTestLoader.discover(str(tests), pattern=pattern)
        ok = unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() and ok
    raise SystemExit(not ok)
