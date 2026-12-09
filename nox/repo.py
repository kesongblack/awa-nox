"""AWA: understand a code repository well enough to answer questions about it (read-only, runs locally).

Two kinds of context are built from the repo:
  * an OVERVIEW (README, project files, folder tree, language mix, the start of the main entry files), for "what is this?"
  * RETRIEVED passages (the files and lines that best match the words of a question), for "where is X handled?"
Secrets, dependencies, build output, binaries and huge files are never read. Nothing is ever written.
"""
import json, os, re
from collections import Counter
from pathlib import Path

SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "vendor", "dist", "build", "out", "target", "__pycache__", ".venv", "venv", "env",
             ".next", ".nuxt", ".svelte-kit", "coverage", ".cache", ".idea", ".vscode", ".gradle", "bin", "obj", "Pods", ".terraform",
             ".pytest_cache", ".mypy_cache", ".tox", "site-packages", ".awa-versions", "bower_components", ".parcel-cache", "tmp", "logs"}
SKIP_NAME = re.compile(r"(^\.env(\..*)?$|\.pem$|\.key$|\.p12$|\.pfx$|\.jks$|\.keystore$|^id_(rsa|dsa|ecdsa|ed25519)|^credentials?|^secrets?|\.secret|"
                       r"\.min\.(js|css)$|\.map$|\.lock$|^package-lock\.json$|^pnpm-lock\.yaml$|^yarn\.lock$|^go\.sum$|\.sqlite3?$|\.db$|\.log$|\.DS_Store$)", re.I)
TEXT_EXT = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".vue", ".svelte", ".php", ".rb", ".go", ".rs", ".java", ".kt", ".cs", ".cpp", ".c", ".h",
            ".hpp", ".swift", ".sql", ".sh", ".ps1", ".bat", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".json", ".xml", ".html", ".css", ".scss", ".md",
            ".txt", ".rst", ".blade.php", ".twig", ".env.example", ".gradle", ".lua", ".dart", ".r", ".scala", ".ex", ".exs"}
MANIFESTS = ["package.json", "composer.json", "pyproject.toml", "requirements.txt", "setup.py", "Pipfile", "Cargo.toml", "go.mod", "pom.xml",
             "build.gradle", "Gemfile", "Dockerfile", "docker-compose.yml", "docker-compose.yaml", "Makefile", "artisan", "manage.py"]
ENTRY_HINTS = ["main", "app", "index", "server", "cli", "manage", "artisan", "routes", "web", "api", "program", "startup", "__main__"]
STOP = set("the a an and or of to in on for with is are was were be this that it its how what where when why who which do does did i you we can "
           "could should would about from into by as at not no yes me my our your their there here code project repo repository file files "
           "function functions class classes".split())
MAX_FILE = 200 * 1024
MAX_FILES = 6000


def check_dir(path):
    p = Path(path)
    if not p.is_dir():
        raise ValueError("That isn't a folder.")
    return p


def iter_files(root):
    """Yields (relative path, Path) for readable source/doc files, skipping dependencies, build output, secrets and big files."""
    n = 0
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith(".") or d in (".github",))
        for name in sorted(names):
            if SKIP_NAME.search(name):
                continue
            p = Path(dirpath) / name
            ext = p.suffix.lower()
            if ext not in TEXT_EXT and name not in MANIFESTS and not name.startswith(("README", "LICENSE", "CHANGELOG", "Makefile", "Dockerfile")):
                continue
            try:
                if p.stat().st_size > MAX_FILE:
                    continue
            except OSError:
                continue
            n += 1
            if n > MAX_FILES:
                return
            yield str(p.relative_to(root)).replace("\\", "/"), p


def read(p, limit=None):
    try:
        t = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return t[:limit] if limit else t


def tree(root, files):
    dirs = Counter()
    for rel, _ in files:
        parts = rel.split("/")
        for i in range(1, min(len(parts), 3)):
            dirs["/".join(parts[:i])] += 1
    top = sorted([r for r, _ in files if "/" not in r])
    lines = ["%s/  (%d files)" % (d, c) for d, c in sorted(dirs.items()) if d.count("/") < 2][:70]
    return "\n".join(lines + ["%s" % f for f in top[:30]])


def overview(root, files=None, budget=14000):
    root = check_dir(root)
    files = files if files is not None else list(iter_files(root))
    langs = Counter(Path(rel).suffix.lower() for rel, _ in files if Path(rel).suffix)
    out, sources = ["REPOSITORY: %s" % root.name, "FILES READ: %d | main types: %s" % (len(files), ", ".join("%s %d" % (e, c) for e, c in langs.most_common(6)))], []
    out += ["", "FOLDER TREE:", tree(root, files)]

    def add(title, rel, text):
        if text and sum(len(x) for x in out) < budget:
            out.extend(["", "== %s ==" % title, text.strip()])
            sources.append(rel)

    for rel, p in files:  # README first
        if "/" not in rel and rel.upper().startswith("README"):
            add(rel, rel, read(p, 5000))
            break
    by_name = {rel: p for rel, p in files}
    for m in MANIFESTS:
        if m in by_name:
            t = read(by_name[m], 2500)
            if m == "package.json":
                try:
                    d = json.loads(read(by_name[m]))
                    t = json.dumps({k: d.get(k) for k in ("name", "description", "scripts") if d.get(k)} |
                                   {"dependencies": sorted(d.get("dependencies", {}))[:25], "devDependencies": sorted(d.get("devDependencies", {}))[:15]}, indent=1)
                except ValueError:
                    pass
            add(m, m, t)
    for rel, p in files:  # a couple of docs
        if rel.startswith("docs/") and rel.endswith(".md") and rel.count("/") == 1 and len(sources) < 14:
            add(rel, rel, read(p, 1500))
    entries = [rel for rel, _ in files if Path(rel).stem.lower() in ENTRY_HINTS and rel.count("/") <= 2 and Path(rel).suffix.lower() in TEXT_EXT]
    for rel in entries[:6]:
        add("start of " + rel, rel, "\n".join(read(by_name[rel], 6000).split("\n")[:60]))
    return "\n".join(out)[:budget + 4000], sources


def keywords(question):
    words = re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", question)
    out = []
    for w in words:
        for part in re.sub(r"([a-z])([A-Z])", r"\1 \2", w).replace("_", " ").split():
            part = part.lower()
            if len(part) >= 3 and part not in STOP and part not in out:
                out.append(part)
    return out[:10]


def retrieve(root, question, files=None, budget=26000, per_file=3):
    """The passages that best match the question: files scored by name and content matches, then windows around the hits."""
    root = check_dir(root)
    files = files if files is not None else list(iter_files(root))
    kws = keywords(question)
    if not kws:
        return "", []
    scored = []
    for rel, p in files:
        text = read(p)
        if not text:
            continue
        low = text.lower()
        score = sum(5 for k in kws if k in rel.lower()) + sum(min(low.count(k), 8) for k in kws)
        if score:
            scored.append((score, rel, text))
    scored.sort(key=lambda x: -x[0])
    out, used, chars = [], [], 0
    for score, rel, text in scored[:10]:
        lines = text.split("\n")
        hits = [i for i, l in enumerate(lines) if any(k in l.lower() for k in kws)][:per_file * 4]
        spans, last = [], -99
        for i in hits:
            if i > last + 20 and len(spans) < per_file:
                spans.append((max(0, i - 6), min(len(lines), i + 14)))
                last = i
        if not spans:
            spans = [(0, min(40, len(lines)))]
        block = "\n\n".join("--- %s (lines %d-%d) ---\n%s" % (rel, a + 1, b, "\n".join(lines[a:b])) for a, b in spans)
        if chars + len(block) > budget:
            block = block[:max(0, budget - chars)]
        if block:
            out.append(block)
            used.append(rel)
            chars += len(block)
        if chars >= budget:
            break
    return "\n\n".join(out), used


def build_context(root, question):
    """Overview + best-matching passages for one question. Returns (text, sources)."""
    root = check_dir(root)
    files = list(iter_files(root))
    if not files:
        raise ValueError("I found no readable source files in that folder.")
    ov, src = overview(root, files, budget=12000)
    passages, used = retrieve(root, question, files)
    text = ov + ("\n\nEXCERPTS MOST RELEVANT TO THE QUESTION:\n" + passages if passages else "")
    return text, list(dict.fromkeys(src + used)), len(files)
