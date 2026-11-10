"""Import helper for the member 2 test suite.

The service is shipped as a rootfs overlay, not as an installed package, so
the tests simply add the overlay directory to sys.path - exactly like
sensord.py does when it runs on the target.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
OVERLAY = os.path.join(ROOT, "board", "plugnode", "rootfs-overlay")
OPTDIR = os.path.join(OVERLAY, "opt", "plugnode")
FIXTURES = os.path.join(HERE, "fixtures")

if OPTDIR not in sys.path:
    sys.path.insert(0, OPTDIR)


def fixture(name):
    return os.path.join(FIXTURES, name)
