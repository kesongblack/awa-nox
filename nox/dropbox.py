"""AWA: the Files area, a drop folder you can reach from the phone or the laptop (upload, browse, make folders, rename, move, download).
It is backed by ONE folder, <Windows profile>\\AWA-Drop (or <AWA data>/Drop without Windows). Nothing outside it can be reached: every path is
relative to it and checked after resolving (.., absolute paths and symlinks cannot escape). Programs and scripts are refused, and nothing
here ever runs a file. Delete moves a file into a hidden trash folder inside the drop folder; nothing is erased."""
import os, re, shutil, time
from pathlib import Path

from . import files

MAX_FILE = 25 * 1024 * 1024
TRASH = ".trash"
BLOCKED_EXT = {".exe", ".bat", ".cmd", ".com", ".msi", ".scr", ".pif", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".sh", ".bash",
               ".lnk", ".reg", ".dll", ".sys", ".jar", ".apk", ".app", ".hta", ".cpl", ".msc", ".appx", ".iso", ".dmg"}
_root_override = None     # tests only


def path():
    if _root_override is not None:
        return Path(_root_override)
    if os.environ.get("AWA_DROP"):      # for throwaway test instances
        return Path(os.environ["AWA_DROP"])
    wh = files.windows_home()
    return (wh / "AWA-Drop") if wh else (files.DATA / "Drop")


def root():
    d = path()
    d.mkdir(parents=True, exist_ok=True)
    return d.resolve()


def clean_name(name):
    n = re.sub(r"[^\w .()\-]", "", str(name or "").replace("\\", "/").split("/")[-1]).strip(" .")
    if not n or n.startswith(".") or n.lower() == TRASH:
        raise ValueError("That name can't be used.")
    return n[:120]


def resolve(rel, must_exist=True):
    """A path relative to the drop folder -> an absolute path inside it, or ValueError."""
    r = root()
    rel = str(rel or "").replace("\\", "/").strip("/")
    parts = [p for p in rel.split("/") if p]
    if any(p in ("..", ".") or p.startswith(".") for p in parts):
        raise ValueError("That location can't be used.")
    p = (r.joinpath(*parts)).resolve() if parts else r
    if p != r and r not in p.parents:
        raise ValueError("That location can't be used.")
    if must_exist and not p.exists():
        raise FileNotFoundError(rel)
    return p


def rel_of(p):
    r = root()
    return "" if p == r else str(p.relative_to(r)).replace("\\", "/")


def listing(rel=""):
    d = resolve(rel)
    if not d.is_dir():
        raise ValueError("That isn't a folder.")
    dirs, fl = [], []
    for e in sorted(d.iterdir(), key=lambda x: x.name.lower()):
        if e.name.startswith(".") or e.is_symlink():
            continue
        st = e.stat()
        if e.is_dir():
            dirs.append({"name": e.name, "path": rel_of(e), "items": sum(1 for _ in e.iterdir() if not _.name.startswith("."))})
        else:
            fl.append({"name": e.name, "path": rel_of(e), "size": st.st_size, "mtime": int(st.st_mtime), "abs": str(e)})
    return {"path": rel_of(d), "parent": None if d == root() else rel_of(d.parent), "dirs": dirs, "files": fl, "root": str(root())}


def _free(target):
    n = 1
    base = target
    while target.exists():
        n += 1
        target = base.with_name("%s (%d)%s" % (base.stem, n, base.suffix) if base.is_file() or base.suffix else "%s (%d)" % (base.name, n))
    return target


def upload(rel, name, data):
    if len(data) > MAX_FILE:
        raise ValueError("That file is larger than %d MB." % (MAX_FILE // 1024 // 1024))
    n = clean_name(name)
    if Path(n).suffix.lower() in BLOCKED_EXT:
        raise ValueError("Programs and scripts (%s) can't be put here." % Path(n).suffix.lower())
    d = resolve(rel)
    if not d.is_dir():
        raise ValueError("That isn't a folder.")
    t = _free(d / n)
    t.write_bytes(data)
    return {"path": rel_of(t), "name": t.name, "size": len(data)}


def mkdir(rel, name):
    d = resolve(rel)
    t = d / clean_name(name)
    if t.exists():
        raise ValueError("“%s” already exists here." % t.name)
    t.mkdir()
    return {"path": rel_of(t), "name": t.name}


def rename(rel, new):
    p = resolve(rel)
    if p == root():
        raise ValueError("The drop folder itself can't be renamed.")
    n = clean_name(new)
    if p.is_file() and Path(n).suffix.lower() in BLOCKED_EXT:
        raise ValueError("Programs and scripts (%s) can't be put here." % Path(n).suffix.lower())
    t = p.with_name(n)
    if t.exists():
        raise ValueError("“%s” already exists here." % n)
    p.rename(t)
    return {"path": rel_of(t), "name": t.name}


def move(rel, to_rel):
    p = resolve(rel)
    dest = resolve(to_rel)
    if p == root() or not dest.is_dir():
        raise ValueError("Pick a folder to move it into.")
    if dest == p or p in dest.parents:
        raise ValueError("A folder can't be moved into itself.")
    t = _free(dest / p.name)
    shutil.move(str(p), str(t))
    return {"path": rel_of(t), "name": t.name}


def delete(rel):
    """Moves to <drop>/.trash (never erased). Returns where it went."""
    p = resolve(rel)
    if p == root():
        raise ValueError("The drop folder itself can't be deleted.")
    tr = root() / TRASH
    tr.mkdir(exist_ok=True)
    t = _free(tr / (time.strftime("%Y%m%d-%H%M%S") + " " + p.name))
    shutil.move(str(p), str(t))
    return {"trashed": t.name}


def read_for_download(rel):
    p = resolve(rel)
    if not p.is_file():
        raise ValueError("That isn't a file.")
    return p
