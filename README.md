# Nox / AWA

A local work assistant: tasks, topics and chats, files, meeting recordings, and Nox, the assistant that proposes changes you accept or dismiss.
It runs on one laptop (Ubuntu in WSL) and is used from a phone or browser. Nothing leaves the laptop unless you approve it.

## Layout

| Folder / file | What it holds |
| --- | --- |
| `nox/` | The Python backend: `server.py` (HTTP server and routes) plus one module per feature (`noxtasks`, `noxactions`, `files`, `gworkspace`, `stt`, ...). |
| `ui/` | The Vue 3 app (Vite + Tailwind). `npm run build` writes the built app into `static/`. |
| `static/` | The built app that the server serves (made by `bash deploy-ui.sh`, not in git). |
| `nox/web/` | The FastAPI app. Routes are in `nox/web/routes/`; the ones not moved yet are still in `nox/server.py` and reached through `nox/web/bridge.py`. |
| `tests/` | `test_*.py` (backend) and `test_*.mjs` (app logic). Each is a plain script: `python3 tests/test_nox.py`. |
| `scripts/` | Helper shell scripts for running the tests and a throwaway test instance. |
| `docs/` | Setup notes (for example Google Workspace). |
| `server.py`, `backup.py`, `restore.py`, `awa_pin.py` | Thin entry points kept at the top level so the existing commands keep working. The code is in `nox/`. |
| `backup.sh` | What the nightly backup task runs. |

## Run

```
python3 server.py            # the app, on 127.0.0.1:$AWA_PORT
python3 backup.py            # nightly backup (see nox/backup.py for what is saved)
python3 restore.py check     # restore the newest backup into a scratch folder and compare
python3 awa_pin.py status    # app PIN: status | set | reset
```

## Tests

```
bash scripts/_runtests.sh
```

Run tests with throwaway folders: `AWA_DATA`, `AWA_PORT`, `AWA_DROP` and `AWA_BACKUP_DIR` should all point somewhere temporary.
`backup.py` writes to the real `AWA-backup` folder unless `AWA_BACKUP_DIR` says otherwise.

## Not in this repository

Secrets and local data stay out (see `.gitignore`): `auth.json`, `.env*`, `AWA-data/`, models, recordings, and the installed libraries (`pdf/lib2`, `passkey/lib`, `diar/`, `cuda-libs/`).
