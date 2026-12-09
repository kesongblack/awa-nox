#!/bin/bash
# Nightly AWA backup (see backup.py for what it saves). Run by the Windows task "AWA nightly backup".
cd "$HOME/awa" && exec python3 backup.py
