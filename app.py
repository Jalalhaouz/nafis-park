"""NAFIS PARK V2.0 — mobile-first, Arabic Streamlit interface."""
import os, time, io, hashlib, shutil
from pathlib import Path
from urllib.parse import urlencode
from html import escape
import pandas as pd
import streamlit as st
from PIL import Image
from core import *
from store import Store, Conflict
from ocr import recognize

st.set_page_config(page_title="NAFIS PARK V2.0",page_icon="🚗",layout="wide",initial_sidebar_state="collapsed")
BASE=Path(__file__).resolve().parent
ROOT=Path(os.environ.get("NAFIS_DATA_DIR",str(BASE/"data"))).resolve()
st.markdown("""<style>
.stApp {background:#f5f7f5;color:#172b27}
.block-container {max-width:1050px;padding-top:2rem;padding-bottom:3rem;direction:rtl}
[data-testid="stMarkdownContainer"],[data-testid="stWidgetLabel"] {text-align:right}
[data-testid="stHeader"] {background:transparent}
[data-testid="stMetric"] {background:white;border:1px solid #dde6e0;border-radius:14px;padding:14px}
[data-testid="stVerticalBlockBorderWrapper"] {background:white;border-radius:14px}
.stButton button,.stDownloadButton button {min-height:46px;border-radius:10px;font-weight:600}
.stTextInput input {min-height:43px}
.brand {background:#12382f;color:white;border-radius:18px;padding:22px 24px;margin-bottom:14px;direction:rtl}
.brand strong {font-size:25px;letter-spacing:1px;display:block;direction:ltr;text-align:right;color:white}
.brand span {color:#c8e4d7;font-size:14px}
.plate {display:inline-flex;direction:ltr;align-items:center;background:#fff;border:2px solid #23342d;border-radius:7px;font-size:23px;font-weight:800;color:#182c25;gap:10px;padding:8px 13px;max-width:100%;overflow-wrap:anywhere}
.plate b {color:#22634e}
@media(max-width:640px){.block-container{padding:1rem .75rem 2rem}.brand{padding:16px}.brand strong{font-size:21px}.plate{font-size:19px}}
</style>""",unsafe_allow_html=True)
st.markdown('<div class="brand"><strong>NAFIS PARK · V2.0</strong><span>إقامة نفيس | منظومة تدبير السيارات والسكان</span></div>',unsafe_allow_html=True)

db=Store(ROOT)
# Hosted deployments have no shell for manage.py: first accounts come from secrets.
import cloud_bootstrap
cloud_bootstrap.ensure_accounts(db,st)
auth=st.session_state.get("auth")
if auth and (time.time()-auth["last"]>1800 or db.identity(auth["user"])!=(auth["role"],auth["generation"])):
    st.session_state.clear(); auth=None
if not auth:
    st.subheader("تسجيل الدخول")
    with st.form("login"):
        username=st.text_input("اسم المستخدم")
        pw=st.text_input("كلمة المرور",type="password")
        submit=st.form_submit_button("دخول",type="primary",width="stretch")
    if submit:
        result=db.authenticate(username.strip(),pw)
        if result:
            st.session_state["auth"]={"user":username.strip(),"role":result[0],"generation":result[1],"last":time.time()}; st.rerun()
        else: st.error("تعذر الدخول. تحقق من البيانات أو انتظر خمس دقائق بعد المحاولات المتكررة.")
    st.stop()
auth["last"]=time.time()
actor=auth["user"]; admin=auth["role"]=="admin"

def notify_error(e):
    st.error(str(e) if isinstance(e,(ValueError,PermissionError)) else "تعذرت العملية. تحقق من الملفات وسجل الخادم.")
def sync():
    try: db.sync_excel()
    except Exception: st.session_state["mirror_warning"]=True
    else: st.session_state.pop("mirror_warning",None)
def complete(msg):
    sync(); st.session_state["flash"]=msg; st.rerun()
def initialize():
    candidates=[ROOT/n for n in ("residence.xlsx","Residence.xlsx","residence.xls","Residence.xls")]+[BASE/n for n in ("residence.xlsx","Residence.xlsx","residence.xls","Residence.xls")]
    src=next((p for p in candidates if p.is_file()),None)
    # Preserve exact original workbook; never silently overwrite a damaged one.
    if src:
        backup=ROOT/("migration-original"+src.suffix)
        if not backup.exists(): shutil.copy2(src,backup)
    if db.initialize(src): sync()
try:
    # Only select migration source once; avoid copying an existing projection.
    with db.connect() as c: initialized=c.execute("SELECT 1 FROM meta WHERE key='initialized'").fetchone()
    if not initialized: initialize()
    elif not db.mirror_current(): sync()
except Exception as e:
    notify_error(e); st.warning("لم يتم استبدال الملف الأصلي. أصلح ملف الاستيراد ثم أعد المحاولة."); st.stop()

def read_directory():
    for root in (ROOT,BASE):
        path=next((p for p in sorted(root.glob("*")) if "fm6" in p.name.lower() and p.suffix.lower() in (".xlsx",".xls")),None)
        if path:
            try: return directory(path),None
            except Exception: return [],"تعذر قراءة دليل fm6. تحقق من الأعمدة والملف."
    return [],"ملف fm6.xlsx غير موجود."
residents,dir_warning=read_directory()
rows=db.rows()
left,right=st.columns([3,1])
with left: st.caption(f"المستخدم: {actor} · {'مسؤول' if admin else 'حارس'}")
with right:
    if st.button("خروج",width="stretch"): st.session_state.clear(); st.rerun()
flash=st.session_state.pop("flash",None)
if flash: st.success(flash)
if st.session_state.get("mirror_warning") or not db.mirror_current(): st.warning("تم حفظ البيانات في SQLite، لكن تعذر تحديث Excel. أعد المزامنة من الإدارة.")
pages=["الرئيسية","مسح اللوحة","البحث","تسجيل سيارة"]+(["الإدارة"] if admin else [])
page=st.radio("التنقل",pages,horizontal=True,label_visibility="collapsed",key="page")

def contact(row,plate=False):
    p=phone(row.get("phone",""))
    if valid_phone(p):
        a,b=st.columns(2)
        a.link_button("☎ اتصال","tel:+212"+p[1:],width="stretch")
        query=urlencode({"text":f"السلام عليكم، بخصوص سيارتكم رقم ({row['full_plate']}) المتوقفة في موقف إقامة نفيس، يرجى التكرم بتحريكها وشكراً."}) if plate else ""
        b.link_button("WhatsApp","https://wa.me/212"+p[1:]+("?"+query if query else ""),width="stretch")

def text_details(row):
    st.text(f"العمارة: {row.get('building') or '—'}  |  الشقة: {row.get('apartment') or '—'}  {row.get('apartment_type','')}")
    st.text(f"الساكن: {row.get('resident_name') or 'غير محدد'}")
    st.text(f"الهاتف: {row.get('phone') or 'غير متوفر'}")

def options(field,current,presets):
    return list(dict.fromkeys([*presets,current])) if current not in presets else presets

def record_form(prefix,initial=None,editing=False):
    initial=initial or {}
    def text(label,k): return st.text_input(label,value=initial.get(k,""),key=f"{prefix}_{k}")
    c1,c2,c3=st.columns([2,1,1])
    with c1: n=text("رقم اللوحة *","plate_number")
    with c2:
        opts=options("plate_letter",initial.get("plate_letter",""),LETTERS)
        l=st.selectbox("الحرف *",opts,index=opts.index(initial.get("plate_letter","")),key=prefix+"_letter")
    with c3: r=text("العمالة *","plate_region")
    a,b=st.columns(2)
    with a: building=text("العمارة","building")
    with b: apartment=text("الشقة","apartment")
    if st.button("جلب بيانات الشقة من fm6",key=prefix+"_fetch",width="stretch"):
        matches=apartment_matches(residents,building,apartment)
        if len(matches)==1:
            for k in ("resident_name","phone","apartment_type"):
                st.session_state[f"{prefix}_{k}"]=matches[0][k]
            st.success("تم جلب المعطيات. تحقق منها قبل الحفظ.")
        elif not matches: st.warning(dir_warning or "لا توجد شقة مطابقة.")
        else: st.warning("توجد عدة مطابقات. حدد العمارة أو أدخل البيانات يدوياً.")
    a,b=st.columns(2)
    with a: name=text("اسم الساكن","resident_name")
    with b: p=text("الهاتف","phone")
    a,b=st.columns(2)
    with a:
        current=st.session_state.get(prefix+"_apartment_type",initial.get("apartment_type",""))
        opts=options("apartment_type",current,APTS)
        apt=st.selectbox("نوع الشقة",opts,index=opts.index(current),key=prefix+"_apartment_type")
    with b:
        current=initial.get("car_type",STATUSES[0]); opts=options("car_type",current,STATUSES)
        status=st.selectbox("الصفة",opts,index=opts.index(current),key=prefix+"_status")
    desc=text("نوع ولون السيارة","car_info")
    notes=st.text_area("ملاحظات",value=initial.get("notes",""),key=prefix+"_notes")
    if st.button("حفظ التعديلات" if editing else "تسجيل السيارة",type="primary",width="stretch",key=prefix+"_save"):
        try:
            data=dict(building=building,apartment=apartment,apartment_type=apt,resident_name=name,phone=p,plate_number=n,plate_letter=l,plate_region=r,car_type=status,car_info=desc,notes=notes)
            if editing: db.update(actor,initial["id"],initial["version"],data)
            else: db.add(actor,data)
        except Exception as e: notify_error(e)
        else:
            st.session_state["clear_prefix"]=prefix
            complete("تم حفظ السيارة بنجاح.")

@st.dialog("تعديل السيارة")
def edit(row):
    if not admin or db.identity(actor)!=(auth["role"],auth["generation"]) or time.time()-auth["last"]>1800: st.error("انتهت الجلسة أو تغيرت الصلاحيات. أعد تسجيل الدخول."); return
    # Preserve original version for optimistic concurrency.
    record_form(f"edit_{row['id']}_{row['version']}",row,True)
    st.divider()
    confirm=st.checkbox("أؤكد نقل السيارة إلى المحذوفات",key=f"confirm_{row['id']}")
    if st.button("نقل إلى المحذوفات",disabled=not confirm,key=f"del_{row['id']}"):
        try: db.delete(actor,row["id"],row["version"])
        except Exception as e: notify_error(e)
        else: complete("تم نقل السجل إلى المحذوفات.")

def car_card(row,prefix):
    with st.container(border=True):
        n,l,r=(escape(row.get(k,"") or "—") for k in ("plate_number","plate_letter","plate_region"))
        st.markdown(f'<div class="plate">{n} | <b>{l}</b> | {r}</div>',unsafe_allow_html=True)
        st.caption(row.get("car_type","") + (" · لوحة ناقصة" if not row.get("plate_key") else ""))
        text_details(row)
        st.text("السيارة: "+(row.get("car_info") or "—"))
        if row.get("notes"): st.text("ملاحظات: "+row["notes"])
        contact(row,True)
        if admin and st.button("تعديل / حذف",key=f"{prefix}_{row['id']}",width="stretch"): edit(row)

def dir_card(row):
    with st.container(border=True):
        st.caption("دليل السكان · fm6")
        text_details(row); contact(row)

def show_results(result,prefix):
    st.caption(f"{len(result)} سيارة")
    if not result: st.info("لا توجد نتائج مطابقة.")
    # Page size prevents rendering thousands of cards on phones.
    if len(result)>20:
        p=st.number_input("الصفحة",1,(len(result)+19)//20,1,key=prefix+"_page")
    else: p=1
    for row in result[(p-1)*20:p*20]: car_card(row,prefix)

clear=st.session_state.pop("clear_prefix",None)
if clear:
    for k in list(st.session_state):
        if k.startswith(clear+"_"): del st.session_state[k]

if page=="الرئيسية":
    st.subheader("لوحة القيادة")
    a,b=st.columns(2); a.metric("السيارات المسجلة",len(rows)); b.metric("الملاك",sum(r["car_type"]=="مالك" for r in rows))
    a,b=st.columns(2); a.metric("المكترون",sum(r["car_type"]=="مكتري" for r in rows)); b.metric("الزوار",sum(r["car_type"]=="زائر" for r in rows))
    st.caption(f"لوحات تحتاج استكمالاً: {sum(not r['plate_key'] for r in rows)}")
    if dir_warning: st.warning(dir_warning)
    st.subheader("آخر السيارات المسجلة")
    for row in rows[:5]: car_card(row,"home")
elif page=="تسجيل سيارة":
    st.subheader("تسجيل سيارة يدوياً"); record_form("manual")
elif page=="البحث":
    st.subheader("استعلام عن السيارات والسكان")
    with st.expander("البحث بالعمارة والشقة",expanded=True):
        a,b=st.columns(2)
        building=a.text_input("العمارة",key="search_b"); apartment=b.text_input("الشقة",key="search_a")
        if apartment:
            rm=apartment_matches(residents,building,apartment)
            if len(rm)>1: st.warning("عدة مطابقات في الدليل؛ يرجى تحديد العمارة.")
            for r in rm[:20]: dir_card(r)
            show_results(apartment_matches(rows,building,apartment),"apt")
    q=st.text_input("بحث عام: لوحة، اسم، هاتف، عمارة، شقة أو نوع السيارة")
    if q.strip():
        show_results(search(rows,q,COLS),"general")
        matches=search(residents,q,DIR_COLS)
        if matches:
            st.subheader(f"دليل السكان ({len(matches)})")
            p=st.number_input("صفحة السكان",1,(len(matches)+19)//20,1,key="dir_page") if len(matches)>20 else 1
            for r in matches[(p-1)*20:p*20]: dir_card(r)
elif page=="مسح اللوحة":
    st.subheader("التعرف على لوحة الترقيم")
    mode=st.radio("مصدر الصورة",["الكاميرا","رفع صورة"],horizontal=True)
    f=st.camera_input("التقط صورة واضحة للوحة") if mode=="الكاميرا" else st.file_uploader("صورة اللوحة",type=["jpg","jpeg","png","webp"])
    @st.cache_resource
    def reader():
        import easyocr
        import threading
        return easyocr.Reader(["ar","en"],gpu=False),threading.Lock()
    if f:
        raw=f.getvalue(); digest=hashlib.sha256(raw).hexdigest()
        if len(raw)>10*1024*1024: st.error("الصورة أكبر من 10 MB.")
        elif st.button("تحليل الصورة",type="primary",width="stretch"):
            try:
                with st.spinner("جاري تحليل اللوحة محلياً…"):
                    im=Image.open(io.BytesIO(raw))
                    if im.width*im.height>25_000_000: raise ValueError("الصورة كبيرة جداً.")
                    model,lock=reader()
                    with lock: result=recognize(im,model)
                    st.session_state["ocr_result"]=(digest,result)
            except Exception: st.error("تعذر تحليل الصورة. تحقق من تثبيت OCR ونماذجه أو سجّل اللوحة يدوياً.")
        saved=st.session_state.get("ocr_result")
        if saved and saved[0]==digest:
            n,l,r,conf=saved[1]
            st.info(f"اقتراح OCR: {n or '—'} | {l or '—'} | {r or '—'} · تقدير الثقة {conf:.0%}")
            st.warning("راجع اللوحة الأصلية يدوياً قبل الاعتماد على النتيجة.")
            key=plate_key(n,l,r)
            exact=[v for v in rows if key and v["plate_key"]==key]
            nearby=[v for v in rows if n and norm_num(v["plate_number"])==norm_num(n) and v not in exact]
            if exact: st.subheader("تطابق اللوحة الكاملة"); show_results(exact,"ocr_exact")
            if nearby: st.subheader("احتمالات حسب الرقم فقط — ليست تطابقاً مؤكداً"); show_results(nearby,"ocr_partial")
            st.subheader("تسجيل أو تصحيح اللوحة")
            record_form("ocr_"+digest[:12],dict(plate_number=n,plate_letter=l,plate_region=r))
    else: st.info("يمكنك أيضاً الانتقال إلى التسجيل اليدوي.")
elif page=="الإدارة" and admin:
    st.subheader("إدارة البيانات")
    if dir_warning: st.warning(dir_warning)
    else: st.success(f"دليل السكان جاهز: {len(residents)} سجل")
    a,b=st.columns(2)
    if a.button("إكمال البيانات من fm6",width="stretch"):
        try: count=db.enrich(actor,residents)
        except Exception as e: notify_error(e)
        else: complete(f"تم إكمال بيانات {count} سيارة.")
    if b.button("إعادة مزامنة Excel",width="stretch"):
        sync(); st.rerun()
    st.download_button("تنزيل residence.xlsx",excel_bytes(rows),file_name="residence.xlsx",mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",width="stretch")
    if st.button("إنشاء نسخة احتياطية SQLite",width="stretch"):
        try: db.backup(actor); st.success("تم حفظ النسخة في مجلد backups على الخادم.")
        except Exception as e: notify_error(e)
    tab1,tab2,tab3,tab4=st.tabs(["السيارات","استيراد Excel","المحذوفات","سجل العمليات"])
    with tab1:
        st.dataframe(pd.DataFrame(rows,columns=COLS),hide_index=True,width="stretch")
        show_results(rows,"admin")
    with tab2:
        st.warning("الاستبدال ينقل السجلات الحالية إلى المحذوفات ثم يضيف الملف الجديد. لا ترفع ملفاً قديماً دون مراجعته.")
        up=st.file_uploader("ملف residence.xlsx أو xls",type=["xlsx","xls"],key="import")
        if up:
            h=hashlib.sha256(up.getvalue()).hexdigest()
            if st.button("معاينة الملف"):
                try:
                    imported=read_cars(io.BytesIO(up.getvalue()))
                    st.session_state["import_preview"]=(h,db.revision(),imported)
                except Exception as e: st.session_state.pop("import_preview",None); notify_error(e)
            prev=st.session_state.get("import_preview")
            if prev and prev[0]==h:
                st.write(f"عدد السجلات: {len(prev[2])} · لوحات ناقصة: {sum(not plate_key(v['plate_number'],v['plate_letter'],v['plate_region']) for v in prev[2])}")
                st.dataframe(pd.DataFrame(prev[2],columns=FIELDS),hide_index=True)
                agree=st.checkbox("أؤكد استبدال القائمة الحالية",key="replace_confirm_"+h)
                if st.button("استبدال وتحديث البيانات",disabled=not agree or not prev[2],type="primary"):
                    try:
                        db.backup(actor); db.replace(actor,prev[2],prev[1])
                    except Exception as e: notify_error(e)
                    else:
                        st.session_state.pop("import_preview",None)
                        try: count=db.enrich(actor,residents)
                        except Exception: complete("تم الاستيراد. تعذر الإكمال التلقائي؛ أعد المحاولة من الإدارة.")
                        else: complete(f"تم الاستيراد وإكمال {count} سيارة.")
    with tab3:
        deleted=db.rows(True)
        st.caption(f"{len(deleted)} سجل مؤرشف")
        if deleted:
            choices={r["id"]:r for r in deleted}
            i=st.selectbox("اختر سجلاً للاسترجاع",list(choices),format_func=lambda i:f"#{i} · {choices[i]['full_plate']} · {choices[i]['deleted_at']}")
            if st.button("استرجاع السجل"):
                try: db.restore(actor,i)
                except Exception as e: notify_error(e)
                else: complete("تم استرجاع السجل.")
    with tab4:
        st.dataframe(pd.DataFrame(db.history(actor)),hide_index=True,width="stretch")
