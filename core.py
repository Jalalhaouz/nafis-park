"""Data normalization and Excel compatibility. No UI dependencies."""
import re
import io
import unicodedata
from datetime import datetime, timezone
import pandas as pd
from openpyxl import Workbook

COLS = ["id", "building", "apartment", "apartment_type", "resident_name", "phone", "plate_number", "plate_letter", "plate_region", "full_plate", "car_type", "car_info", "created_at", "notes"]
FIELDS = [c for c in COLS if c != "id"]
DIR_COLS = ["building", "apartment", "apartment_type", "resident_name", "phone"]
LETTERS = ["", "أ", "ب", "د", "هـ", "و", "ج", "ح", "ي", "ز", "ر", "م", "WW"]
STATUSES = ["مالك", "مكتري", "زائر"]
APTS = ["", "F2", "F3", "F4", "F5", "أخرى"]
TRANS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def clean(v):
    if v is None or pd.isna(v):
        return ""
    s = unicodedata.normalize("NFKC", str(v)).strip()
    return re.sub(r"^(\d+)\.0$", r"\1", s)

def digits(v):
    return clean(v).translate(TRANS)

def norm_num(v):
    s = digits(v)
    return (s.lstrip("0") or "0") if s.isdigit() else s.casefold()

def letter(v):
    s = clean(v).replace("ـ", "").upper()
    return {"ا":"أ","إ":"أ","آ":"أ","ه":"هـ","ى":"ي"}.get(s,s)

def phone(v):
    s = re.sub(r"[\s\-().]", "", digits(v))
    if s.startswith("00212"): s = "0" + s[5:]
    elif s.startswith("+212"): s = "0" + s[4:]
    elif s.startswith("212") and len(s)==12: s = "0" + s[3:]
    elif len(s)==9 and s.startswith(("5","6","7")): s = "0"+s
    return s

def valid_phone(v):
    return bool(re.fullmatch(r"0[567]\d{8}", phone(v)))

def apt_type(v):
    s = clean(v).upper().replace(" ", "")
    return next((t for t in APTS[1:5] if t in s), s)

def plate_key(n,l,r):
    n,l,r = norm_num(n),letter(l),norm_num(r)
    return f"{n}|{l}|{r}" if n and l and r else None

def normalize_record(raw, strict=False):
    d = {k: clean(raw.get(k,"")) for k in FIELDS}
    # Accept original component columns or a legacy combined plate.
    if not d["plate_number"] and d["full_plate"]:
        p = d["full_plate"].split("|")
        if len(p)==3: d["plate_number"],d["plate_letter"],d["plate_region"] = map(str.strip,p)
    for k in ("plate_number","plate_region","building","apartment"):
        d[k] = digits(d[k])
    d["plate_letter"] = letter(d["plate_letter"])
    d["phone"] = phone(d["phone"])
    d["apartment_type"] = apt_type(d["apartment_type"])
    d["car_type"] = d["car_type"] or STATUSES[0]
    if not d["plate_number"]: raise ValueError("رقم اللوحة مطلوب.")
    if strict:
        if not re.fullmatch(r"[0-9]{1,5}",d["plate_number"]) or int(d["plate_number"]) == 0:
            raise ValueError("رقم اللوحة يجب أن يكون من 1 إلى 5 أرقام.")
        if d["plate_letter"] not in LETTERS[1:] or not re.fullmatch(r"[0-9]{1,2}",d["plate_region"]) or int(d["plate_region"])==0:
            raise ValueError("أكمل الحرف ورقم العمالة (رقم أو رقمان).")
        if d["phone"] and not valid_phone(d["phone"]): raise ValueError("رقم الهاتف المغربي غير صحيح.")
        if d["car_type"] not in STATUSES: raise ValueError("صفة السيارة غير صحيحة.")
    d["full_plate"] = " | ".join(d[k] for k in ("plate_number","plate_letter","plate_region"))
    d["created_at"] = d["created_at"] or now()
    return d

def read_cars(source):
    df = pd.read_excel(source, dtype=str, keep_default_na=False)
    df.columns = [clean(x).lower() for x in df.columns]
    if not {"plate_number","full_plate"}.intersection(df.columns): raise ValueError("أعمدة residence.xlsx غير متوافقة.")
    if df.columns.duplicated().any(): raise ValueError("أعمدة مكررة في Excel.")
    result, seen = [], set()
    for i, row in enumerate(df.to_dict("records"),2):
        if not any(clean(row.get(k,"")) for k in FIELDS): continue
        try:
            d = normalize_record(row)
            key = plate_key(d["plate_number"],d["plate_letter"],d["plate_region"])
            if key and key in seen: raise ValueError("لوحة كاملة مكررة.")
            if key: seen.add(key)
            result.append(d)
        except ValueError as e: raise ValueError(f"السطر {i}: {e}") from e
    return result

def excel_bytes(rows, columns=COLS):
    wb=Workbook(); ws=wb.active; ws.title="السيارات"
    ws.append(columns); ws.freeze_panes="A2"
    for row in rows:
        ws.append([clean(row.get(c,"")) for c in columns])
        for cell in ws[ws.max_row]:
            cell.data_type = "s" # no formula injection from imported/user text
            cell.number_format = "@"
    ws.auto_filter.ref=ws.dimensions
    out=io.BytesIO(); wb.save(out); return out.getvalue()

def directory(source):
    if not source: return []
    raw = pd.read_excel(source, header=None, dtype=str, keep_default_na=False)
    aliases = {
        "apartment_type": ["apartment_type","type","typologie","صنف","نوع"],
        "building": ["building","bld","imm","عمارة","عماره","batiment","bâtiment"],
        "apartment": ["apartment","apt","app","شقة","شقه","logement","porte"],
        "resident_name": ["resident_name","nom","name","prenom","prénom","ساكن","مالك","اسم","resident","client"],
        "phone": ["tel","tél","gsm","phone","هاتف","جوال","contact"],
    }
    best = {}
    for i in range(min(6,len(raw))):
        mapping={}
        for j,v in enumerate(raw.iloc[i]):
            t=clean(v).lower()
            for field, names in aliases.items():
                if any(t==a or (len(a)>2 and a in t) for a in names):
                    mapping.setdefault(field,j); break
        if "apartment" in mapping and len(mapping)>len(best): best, header = mapping,i
    if not best: raise ValueError("لم يتم العثور على أعمدة دليل fm6.")
    out=[]
    for _,r in raw.iloc[header+1:].iterrows():
        d={k:clean(r[best[k]]) if k in best else "" for k in DIR_COLS}
        if d["apartment"]:
            d["phone"]=phone(d["phone"]); d["apartment_type"]=apt_type(d["apartment_type"]); out.append(d)
    return out

def apartment_matches(rows,b,a):
    if not norm_num(a): return []
    return [r for r in rows if norm_num(r["apartment"])==norm_num(a) and (not b or norm_num(r["building"])==norm_num(b))]

def search(rows, query, fields):
    q=digits(query).casefold()
    if not q: return []
    return [r for r in rows if any(q in digits(r.get(k,"")).casefold() for k in fields)]
