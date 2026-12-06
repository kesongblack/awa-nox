"""Reset or set the AWA app PIN from the Ubuntu terminal (for a forgotten PIN).
  python3 ~/awa/awa_pin.py reset     remove the PIN and sign every device out (the app is then open until you set a new PIN in Settings)
  python3 ~/awa/awa_pin.py set       choose a new PIN (asks you to type it)
  python3 ~/awa/awa_pin.py status
"""
import getpass, os, sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auth

a = auth.Auth(os.environ.get("AWA_DATA", Path.home() / "AWA-data"))
cmd = (sys.argv[1] if len(sys.argv) > 1 else "status").lower()
if cmd == "reset":
    a._save({})
    print("The PIN is removed and all devices are signed out. Set a new PIN in the app: Settings, App lock.")
elif cmd == "set":
    p1, p2 = getpass.getpass("New PIN: "), getpass.getpass("Again: ")
    if p1 != p2:
        sys.exit("The two entries differ. Nothing changed.")
    a._save({})
    try:
        a.set_pin(p1)
    except auth.AuthError as e:
        sys.exit(str(e))
    print("The PIN is set and all devices are signed out.")
else:
    print("A PIN is set." if a.pin_set() else "No PIN is set: the app is open to anyone on your network.")
