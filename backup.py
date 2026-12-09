#!/usr/bin/env python3
"""Entry point kept at the top level so `python3 backup.py` still works. The code lives in nox/backup.py."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import runpy

if __name__ == "__main__":
    runpy.run_module("nox.backup", run_name="__main__", alter_sys=True)
