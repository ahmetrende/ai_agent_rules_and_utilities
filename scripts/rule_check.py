#!/usr/bin/env python3
"""Wrapper for hooks/rule_check.py, the answer format checker.

The checker lives in hooks/ because the rule-watch.py hook imports it. This file keeps
the old command working: python3 scripts/rule_check.py --selftest (or --check, --live).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks"))

from rule_check import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
