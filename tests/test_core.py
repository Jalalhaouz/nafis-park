import unittest, tempfile, io, concurrent.futures
from pathlib import Path
from openpyxl import load_workbook, Workbook
from core import *
from store import Store, Conflict
from ocr import parse_boxes

def car(n="123",l="ب",r="26",**kw):
    return dict(plate_number=n,plate_letter=l,plate_region=r,**kw)

class TestCore(unittest.TestCase):
    def test_plate_normalization(self):
        self.assertEqual(plate_key("٠٠١٢٣","ا","۰۲"),"123|أ|2")
        self.assertIsNone(plate_key("123","","1"))
    def test_phone(self):
        self.assertEqual(phone("+212 612-345-678"),"0612345678")
        self.assertTrue(valid_phone("612345678"))
        self.assertFalse(valid_phone("123"))
    def test_literal_search(self):
        self.assertEqual(search([{"x":"["}],"[",["x"]),[{"x":"["}])
    def test_excel(self):
        d=normalize_record(car(notes="=1+1",phone="0612345678"))
        b=excel_bytes([d])
        ws=load_workbook(io.BytesIO(b)).active
        self.assertEqual(ws.cell(2,COLS.index("notes")+1).data_type,"s")
        self.assertEqual(read_cars(io.BytesIO(b))[0]["phone"],"0612345678")
        with self.assertRaises(ValueError): read_cars(io.BytesIO(excel_bytes([d,d])))
    def test_directory(self):
        w=Workbook(); s=w.active
        s.append(["title"]); s.append(["Immeuble","Appartement","Type","Nom","Téléphone"])
        s.append(["01","2","F3","Test","0612345678"])
        s.append(["02","2","F4","Test 2",""])
        b=io.BytesIO(); w.save(b); b.seek(0)
        d=directory(b); self.assertEqual(len(apartment_matches(d,"",2)),2)
        self.assertEqual(apartment_matches(d,"1","2")[0]["apartment_type"],"F3")
    def test_ocr_parser(self):
        def box(x,t,p=.9): return ([[x,0],[x+10,0],[x+10,10],[x,10]],t,p)
        self.assertEqual(parse_boxes([box(0,"12345"),box(20,"ب"),box(40,"26")])[:3],("12345","ب","26"))
        self.assertEqual(parse_boxes([box(0,"١٢٣ | أ | ٢٦")])[:3],("123","أ","26"))
        self.assertEqual(parse_boxes([box(0,"12345")])[:3],("12345","",""))
    def test_validation(self):
        with self.assertRaises(ValueError): normalize_record(car(l=""),True)
        with self.assertRaises(ValueError): normalize_record(car(phone="abc"),True)

class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.s=Store(self.tmp.name)
        self.s.set_user("admin","test-password-123","admin")
        self.s.set_user("guard","test-password-456","guard")
        self.s.initialize()
    def tearDown(self): self.tmp.cleanup()
    def test_permissions(self):
        i=self.s.add("guard",car())
        with self.assertRaises(PermissionError): self.s.delete("guard",i,1)
        with self.assertRaises(PermissionError): self.s.update("guard",i,1,car())
        with self.assertRaises(PermissionError): self.s.replace("guard",[])
        self.assertEqual(self.s.authenticate("guard","test-password-456"),("guard",1))
        self.assertIsNone(self.s.authenticate("guard","wrong"))
    def test_duplicates_and_regions(self):
        self.s.add("guard",car())
        with self.assertRaises(Conflict): self.s.add("guard",car("٠١٢٣","ب","26"))
        self.s.add("guard",car(r="27"))
        self.assertEqual(len(self.s.rows()),2)
    def test_concurrent_insert(self):
        def f(i):
            try: self.s.add("guard",car()); return True
            except Conflict: return False
        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            self.assertEqual(sum(pool.map(f,range(10))),1)
        self.assertEqual(len(self.s.rows()),1)
    def test_stale_edit_and_restore(self):
        i=self.s.add("guard",car())
        self.s.update("admin",i,1,car(notes="new"))
        with self.assertRaises(Conflict): self.s.update("admin",i,1,car(notes="old"))
        self.s.delete("admin",i,2)
        self.assertEqual(len(self.s.rows()),0); self.s.restore("admin",i)
        self.assertEqual(self.s.rows()[0]["notes"],"new")
    def test_restore_conflict(self):
        i=self.s.add("guard",car()); self.s.delete("admin",i,1)
        self.s.add("guard",car())
        with self.assertRaises(Conflict): self.s.restore("admin",i)
        self.assertEqual(len(self.s.rows(True)),1)
    def test_replace_rollback_and_archive(self):
        self.s.add("guard",car())
        with self.assertRaises(Conflict): self.s.replace("admin",[car("456"),car("456")])
        self.assertEqual(self.s.rows()[0]["plate_number"],"123")
        rev=self.s.revision(); self.s.add("guard",car("777"))
        with self.assertRaises(Conflict): self.s.replace("admin",[car("456")],rev)
        self.s.replace("admin",[car("456")])
        self.assertEqual(len(self.s.rows(True)),2)
    def test_sync_backup(self):
        self.s.add("guard",car())
        self.s.sync_excel()
        self.assertEqual(len(read_cars(self.s.mirror)),1)
        self.assertTrue(self.s.backup("admin").exists())
    def test_enrich_ambiguity(self):
        self.s.add("guard",car(apartment="2"))
        d=[dict(building="1",apartment="2",resident_name="A",phone="",apartment_type="F2"),dict(building="2",apartment="2",resident_name="B",phone="",apartment_type="F3")]
        self.assertEqual(self.s.enrich("admin",d),0)
        self.assertEqual(self.s.enrich("admin",d[:1]),1)
        self.assertEqual(self.s.rows()[0]["resident_name"],"A")
    def test_lockout(self):
        for _ in range(5): self.assertIsNone(self.s.authenticate("guard","wrong"))
        self.assertIsNone(self.s.authenticate("guard","test-password-456"))
        self.s.set_user("guard","new-password-456","guard")
        self.assertEqual(self.s.authenticate("guard","new-password-456"),("guard",2))
    def test_legacy_migration(self):
        other=Store(Path(self.tmp.name)/"legacy")
        self.assertTrue(other.initialize(Path(__file__).parents[1]/"legacy_seed.xlsx"))
        self.assertEqual(len(other.rows()),17)
        self.assertFalse(other.initialize())
        self.assertEqual(len(other.rows()),17)
if __name__=="__main__": unittest.main()
