import os, sys
sys.path.insert(0, os.environ.get("AWA_CODE", "/mnt/c/Users/rocal/test/awa"))
import server
s = server.nox_system(sys.argv[1])
print(len(s)); print(s[:6000])
