"""Checks that the project runs on the pinned interpreter."""

import sys


def test_python_312():
    assert sys.version_info[:2] == (3, 12)
