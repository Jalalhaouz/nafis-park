"""Run locally on the trusted server to manage accounts."""
import argparse, getpass, os
from pathlib import Path
from store import Store
p=argparse.ArgumentParser()
p.add_argument("username"); p.add_argument("role",choices=["admin","guard"])
a=p.parse_args()
pw=getpass.getpass("Password (12+ characters): ")
if pw!=getpass.getpass("Confirm password: "): raise SystemExit("Passwords differ.")
store=Store(Path(os.getenv("NAFIS_DATA_DIR",str(Path(__file__).parent/"data"))))
store.set_user(a.username,pw,a.role)
print("Account saved. Previous sessions for this account are invalidated.")
