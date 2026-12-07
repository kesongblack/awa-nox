#!/usr/bin/env python3
"""Entry point kept at the top level so `python3 awa_pin.py` still works. The code lives in nox/awa_pin.py."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import runpy

if __name__ == "__main__":
    runpy.run_module("nox.awa_pin", run_name="__main__", alter_sys=True)
