#!/usr/bin/env python3
"""Entry point kept at the top level so `python3 server.py` still works. The code lives in nox/server.py."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from nox import server

if __name__ == "__main__":
    server.main()
