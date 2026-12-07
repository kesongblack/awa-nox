#!/usr/bin/env python3
"""Entry point kept at the top level so `python3 restore.py` still works. The code lives in nox/restore.py."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import runpy

if __name__ == "__main__":
    runpy.run_module("nox.restore", run_name="__main__", alter_sys=True)
