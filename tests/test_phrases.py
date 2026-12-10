"""The private chat's phrases live in a text file on the laptop. Run: python3 test_phrases.py"""
import os, shutil, sys, tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from nox import phrases   # noqa: E402

work = Path(tempfile.mkdtemp(prefix="awa-phrases-"))
ok = fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name)

first = phrases.private_phrases(work)
check("the file is made with the defaults", (work / "private-phrases.txt").exists() and first == phrases.DEFAULTS)
(work / "private-phrases.txt").write_text("# a note\n\n  my own words  \n", encoding="utf-8")
check("your edits are used, notes and blank lines skipped", phrases.private_phrases(work) == ["my own words"])
shutil.rmtree(work)
print("%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
