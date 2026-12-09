"""Self-test for repo.py with a made-up repository. Run: python3 test_repo.py"""
import json, os, shutil, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nox import repo

root = Path.home() / "awa-repotest" / "shopapp"
shutil.rmtree(root.parent, ignore_errors=True)
def w(rel, text, binary=False):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text) if binary else p.write_text(text, encoding="utf-8")

w("README.md", "# ShopApp\nA small web shop that lets customers browse products and pay by card. Built for the Bakery Co.\n")
w("package.json", json.dumps({"name": "shopapp", "description": "Bakery web shop", "scripts": {"start": "node server.js"}, "dependencies": {"express": "^4", "stripe": "^12"}}))
w("server.js", "const express = require('express');\nconst app = express();\napp.use('/api', require('./src/routes/orders'));\napp.listen(3000);\n")
w("src/routes/orders.js", "// Order handling\nrouter.post('/checkout', async (req, res) => {\n  const total = computeTotal(req.body.items);\n  await chargeCard(req.body.token, total);\n  res.json({ ok: true });\n});\n")
w("src/auth/login.js", "function login(user, password) {\n  // verifies the password hash and starts a session\n  return startSession(user);\n}\n")
w("src/util/format.js", "export const money = n => '$' + n.toFixed(2);\n")
w(".env", "STRIPE_KEY=sk_live_SECRET123\n")
w("config/credentials.json", '{"password":"hunter2"}')
w("id_rsa", "-----BEGIN PRIVATE KEY-----\nSECRETKEY\n")
w("node_modules/left-pad/index.js", "module.exports = function leftpad() { return 'NODE_MODULES_JUNK' }")
w("dist/bundle.js", "var BUILD_OUTPUT_JUNK = 1;")
w("assets/logo.png", b"\x89PNG\r\n\x1a\nBINARY", binary=True)
w("data/huge.json", "x" * (repo.MAX_FILE + 10))
w("package-lock.json", '{"lockfile": "LOCK_JUNK"}')
(root / ".git").mkdir()
w(".git/config", "[core]\nGIT_JUNK")

ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

files = dict(repo.iter_files(root))
names = set(files)
check("source and docs are read", {"README.md", "package.json", "server.js", "src/routes/orders.js", "src/auth/login.js"} <= names)
for bad in (".env", "config/credentials.json", "id_rsa", "node_modules/left-pad/index.js", "dist/bundle.js", "assets/logo.png", "data/huge.json", "package-lock.json", ".git/config"):
    check("never read: " + bad, bad not in names)

text, src, n = repo.build_context(root, "What is this project for?")
check("overview has the README purpose", "pay by card" in text and "Bakery Co" in text)
check("overview has project info and dependencies", "stripe" in text and "express" in text)
check("overview has the folder tree", "src/routes" in text and "ShopApp" in text or "shopapp" in text)
check("overview shows the start of the main file", "app.listen(3000)" in text)
for junk in ("sk_live_SECRET123", "hunter2", "SECRETKEY", "NODE_MODULES_JUNK", "BUILD_OUTPUT_JUNK", "LOCK_JUNK", "GIT_JUNK"):
    check("secret/junk never in the context: " + junk, junk not in text)

text2, src2, _ = repo.build_context(root, "Where is the card payment and checkout handled?")
check("retrieval finds the checkout file", "src/routes/orders.js" in src2 and "chargeCard" in text2)
text3, src3, _ = repo.build_context(root, "How does login verify the password?")
check("retrieval finds the login file", "src/auth/login.js" in src3 and "startSession" in text3)
check("keywords ignore filler and split names", repo.keywords("Where is computeTotal used in the checkout_handler?") == ["computetotal"[:0] or "compute", "total", "used", "checkout", "handler"] or set(repo.keywords("Where is computeTotal used in the checkout_handler?")) >= {"compute", "total", "checkout", "handler"})

try:
    repo.check_dir(root / "server.js"); check("a file is not accepted as a repo", False)
except ValueError:
    check("a file is not accepted as a repo", True)
empty = root.parent / "empty"; empty.mkdir()
try:
    repo.build_context(empty, "hi"); check("empty folder gives a clear error", False)
except ValueError:
    check("empty folder gives a clear error", True)
check("context stays small", len(text) < 20000 and len(text2) < 45000)

shutil.rmtree(root.parent, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
