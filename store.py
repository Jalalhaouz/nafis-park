"""SQLite is authoritative; Excel is an atomic, recoverable projection."""
import sqlite3, os, tempfile, hmac, hashlib, secrets, time
from pathlib import Path
from contextlib import contextmanager
from core import FIELDS, normalize_record, plate_key, excel_bytes, read_cars, now, apartment_matches

class Conflict(ValueError): pass
class Store:
    def __init__(self, root):
        self.root=Path(root); self.root.mkdir(parents=True,exist_ok=True)
        self.db=self.root/"nafis.sqlite3"; self.mirror=self.root/"residence.xlsx"
        with self.connect() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(f"""
            CREATE TABLE IF NOT EXISTS cars(id INTEGER PRIMARY KEY AUTOINCREMENT,
            {','.join(k+" TEXT NOT NULL DEFAULT ''" for k in FIELDS)},
            plate_key TEXT, version INTEGER NOT NULL DEFAULT 1, deleted_at TEXT);
            CREATE UNIQUE INDEX IF NOT EXISTS unique_active_plate ON cars(plate_key) WHERE deleted_at IS NULL AND plate_key IS NOT NULL;
            CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, at TEXT, actor TEXT, action TEXT, target TEXT);
            CREATE TABLE IF NOT EXISTS users(username TEXT PRIMARY KEY, role TEXT NOT NULL, salt TEXT NOT NULL, digest TEXT NOT NULL, generation INTEGER NOT NULL DEFAULT 1);
            CREATE TABLE IF NOT EXISTS attempts(username TEXT PRIMARY KEY, count INTEGER, until REAL);
            CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT);
            """)
    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.db, timeout=30, isolation_level=None); c.row_factory=sqlite3.Row
        c.execute("PRAGMA busy_timeout=30000"); c.execute("PRAGMA synchronous=FULL")
        try: yield c
        finally: c.close()
    @contextmanager
    def tx(self):
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            try: yield c; c.commit()
            except BaseException: c.rollback(); raise
    def audit(self,c,actor,action,target=""):
        c.execute("INSERT INTO audit(at,actor,action,target) VALUES(?,?,?,?)",(now(),actor,action,str(target)))
    def role(self,c,actor,roles):
        row=c.execute("SELECT role FROM users WHERE username=?",(actor,)).fetchone()
        if not row or row["role"] not in roles: raise PermissionError("هذه العملية غير مسموح بها.")
    def insert(self,c,d):
        key=plate_key(d["plate_number"],d["plate_letter"],d["plate_region"])
        try:
            cur=c.execute(f"INSERT INTO cars({','.join(FIELDS)},plate_key) VALUES({','.join('?' for _ in range(len(FIELDS)+1))})",(*[d[k] for k in FIELDS],key))
        except sqlite3.IntegrityError as e: raise Conflict("هذه اللوحة الكاملة مسجلة مسبقاً.") from e
        return cur.lastrowid
    def initialize(self,source=None):
        with self.tx() as c:
            if c.execute("SELECT 1 FROM meta WHERE key='initialized'").fetchone(): return False
            rows=read_cars(source) if source else []
            for d in rows: self.insert(c,d)
            c.execute("INSERT INTO meta VALUES('initialized',?)",(now(),))
            self.audit(c,"system","initialize",len(rows))
        return True
    def rows(self,deleted=False):
        with self.connect() as c:
            return [dict(r) for r in c.execute("SELECT * FROM cars WHERE deleted_at IS "+("NOT NULL" if deleted else "NULL")+" ORDER BY id DESC")]
    def add(self,actor,raw):
        d=normalize_record(raw,strict=True)
        with self.tx() as c:
            self.role(c,actor,("admin","guard"))
            i=self.insert(c,d); self.audit(c,actor,"add",i)
        return i
    def update(self,actor,i,version,raw):
        d=normalize_record(raw,strict=True)
        with self.tx() as c:
            self.role(c,actor,("admin",))
            old=c.execute("SELECT * FROM cars WHERE id=? AND version=? AND deleted_at IS NULL",(i,version)).fetchone()
            if not old: raise Conflict("تم تعديل السجل من مستخدم آخر. أعد فتحه.")
            d["created_at"]=old["created_at"]
            try:
                c.execute(f"UPDATE cars SET {','.join(k+'=?' for k in FIELDS)}, plate_key=?,version=version+1 WHERE id=?",(*[d[k] for k in FIELDS],plate_key(d["plate_number"],d["plate_letter"],d["plate_region"]),i))
            except sqlite3.IntegrityError as e: raise Conflict("هذه اللوحة الكاملة مسجلة مسبقاً.") from e
            self.audit(c,actor,"update",i)
    def delete(self,actor,i,version):
        with self.tx() as c:
            self.role(c,actor,("admin",))
            r=c.execute("UPDATE cars SET deleted_at=?,version=version+1 WHERE id=? AND version=? AND deleted_at IS NULL",(now(),i,version))
            if r.rowcount!=1: raise Conflict("السجل تغير. أعد فتحه.")
            self.audit(c,actor,"delete",i)
    def restore(self,actor,i):
        with self.tx() as c:
            self.role(c,actor,("admin",))
            try: r=c.execute("UPDATE cars SET deleted_at=NULL,version=version+1 WHERE id=? AND deleted_at IS NOT NULL",(i,))
            except sqlite3.IntegrityError as e: raise Conflict("اللوحة موجودة بالفعل.") from e
            if r.rowcount!=1: raise Conflict("السجل غير موجود في المحذوفات.")
            self.audit(c,actor,"restore",i)
    def replace(self,actor,rows,expected=None):
        with self.tx() as c:
            self.role(c,actor,("admin",))
            current=c.execute("SELECT COALESCE(MAX(id),0) FROM audit").fetchone()[0]
            if expected is not None and current!=expected: raise Conflict("تغيرت البيانات منذ المعاينة. أعد تحميل الملف.")
            c.execute("UPDATE cars SET deleted_at=?,version=version+1 WHERE deleted_at IS NULL",(now(),))
            for d in rows: self.insert(c,normalize_record(d))
            self.audit(c,actor,"replace",len(rows))
    def revision(self):
        with self.connect() as c: return c.execute("SELECT COALESCE(MAX(id),0) FROM audit").fetchone()[0]
    def enrich(self,actor,directory):
        count=0
        with self.tx() as c:
            self.role(c,actor,("admin",))
            for row in c.execute("SELECT * FROM cars WHERE deleted_at IS NULL").fetchall():
                if row["car_type"]=="زائر": continue
                matches=apartment_matches(directory,row["building"],row["apartment"])
                if len(matches)!=1: continue
                changes={k:matches[0][k] for k in ("resident_name","phone","apartment_type","building") if not row[k] and matches[0][k]}
                if changes:
                    c.execute(f"UPDATE cars SET {','.join(k+'=?' for k in changes)},version=version+1 WHERE id=?",(*changes.values(),row["id"])); count+=1
            self.audit(c,actor,"enrich",count)
        return count
    def history(self,actor):
        with self.connect() as c:
            self.role(c,actor,("admin",))
            return [dict(r) for r in c.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 500")]
    def sync_excel(self):
        # Serialized by the same SQLite writer lock; always writes latest snapshot.
        with self.tx() as c:
            rows=[dict(r) for r in c.execute("SELECT * FROM cars WHERE deleted_at IS NULL ORDER BY id DESC")]
            data=excel_bytes(rows)
            fd,path=tempfile.mkstemp(suffix=".xlsx",dir=self.root)
            try:
                with os.fdopen(fd,"wb") as f: f.write(data); f.flush(); os.fsync(f.fileno())
                os.replace(path,self.mirror)
                rev=c.execute("SELECT COALESCE(MAX(id),0) FROM audit").fetchone()[0]
                c.execute("INSERT OR REPLACE INTO meta VALUES('mirror_revision',?)",(str(rev),))
            finally:
                if os.path.exists(path): os.unlink(path)
    def mirror_current(self):
        with self.connect() as c:
            r=c.execute("SELECT value FROM meta WHERE key='mirror_revision'").fetchone()
            rev=c.execute("SELECT COALESCE(MAX(id),0) FROM audit").fetchone()[0]
            return self.mirror.is_file() and r is not None and int(r[0])==rev
    def backup(self,actor):
        with self.connect() as source:
            self.role(source,actor,("admin",))
            path=self.root/"backups"; path.mkdir(exist_ok=True)
            dest=path/f"nafis-{time.time_ns()}.sqlite3"
            with sqlite3.connect(dest) as target: source.backup(target)
            return dest
    def set_user(self,user,password,role):
        if role not in ("admin","guard") or not user.strip() or len(user)>64 or len(password)<12:
            raise ValueError("Username required; password minimum 12 characters; role admin/guard.")
        salt=secrets.token_hex(16); digest=self.hash(password,salt)
        with self.tx() as c:
            c.execute("INSERT INTO users VALUES(?,?,?,?,1) ON CONFLICT(username) DO UPDATE SET role=excluded.role,salt=excluded.salt,digest=excluded.digest,generation=users.generation+1",(user,role,salt,digest))
            c.execute("DELETE FROM attempts WHERE username=?",(user,))
    @staticmethod
    def hash(password,salt):
        return hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=2**14,r=8,p=1).hex()
    def authenticate(self,user,password):
        if len(user)>64 or len(password)>256: return None
        with self.tx() as c:
            row=c.execute("SELECT * FROM users WHERE username=?",(user,)).fetchone()
            # Unknown users do not grow the attempts table.
            if not row: self.hash(password,"0"*32); return None
            attempt=c.execute("SELECT * FROM attempts WHERE username=?",(user,)).fetchone()
            t=time.time()
            if attempt and attempt["until"]>t: return None
            if hmac.compare_digest(self.hash(password,row["salt"]),row["digest"]):
                c.execute("DELETE FROM attempts WHERE username=?",(user,)); return (row["role"],row["generation"])
            n=(attempt["count"] if attempt and not attempt["until"] else 0)+1
            c.execute("INSERT OR REPLACE INTO attempts VALUES(?,?,?)",(user,n,t+300 if n>=5 else 0))
            return None
    def identity(self,user):
        with self.connect() as c:
            r=c.execute("SELECT role,generation FROM users WHERE username=?",(user,)).fetchone()
            return tuple(r) if r else None
