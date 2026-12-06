#!/bin/bash
PY=$(cat ~/awa/.stt-python-venv)/bin/python
$PY -c 'from huggingface_hub import snapshot_download; p=snapshot_download(repo_id="Systran/faster-whisper-large-v3", local_dir="/home/rocal/awa/models/whisper-large-v3"); print("done:", p)' > /tmp/dl-v3.log 2>&1
