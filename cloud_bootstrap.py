"""Create the first accounts from Streamlit secrets (hosted deployments).

`manage.py` is the normal way to create accounts, but Streamlit Community Cloud
has no shell to run it in. When the user table is still empty and the app's
secrets define NAFIS_ADMIN_USER / NAFIS_ADMIN_PASSWORD (and optionally
NAFIS_GUARD_USER / NAFIS_GUARD_PASSWORD), those accounts are created once.
Nothing happens on a normal install that already has accounts.
"""


def _get(secrets, key, strip=True):
    try:
        value = secrets.get(key, "")
    except Exception:
        return ""
    if value is None:
        return ""
    value = str(value)
    return value.strip() if strip else value


def ensure_accounts(store, st):
    try:
        with store.connect() as c:
            if c.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]:
                return
    except Exception:
        return
    try:
        secrets = st.secrets
    except Exception:
        return
    admin_user = _get(secrets, "NAFIS_ADMIN_USER")
    admin_pw = _get(secrets, "NAFIS_ADMIN_PASSWORD", strip=False)
    guard_user = _get(secrets, "NAFIS_GUARD_USER")
    guard_pw = _get(secrets, "NAFIS_GUARD_PASSWORD", strip=False)
    try:
        if admin_user and len(admin_pw) >= 12:
            store.set_user(admin_user, admin_pw, "admin")
        if guard_user and len(guard_pw) >= 12:
            store.set_user(guard_user, guard_pw, "guard")
    except Exception:
        pass
