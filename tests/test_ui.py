import os,tempfile,unittest
from pathlib import Path
try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest=None
from store import Store

@unittest.skipIf(AppTest is None,"Streamlit is not installed")
class TestUI(unittest.TestCase):
    def test_login_and_register(self):
        with tempfile.TemporaryDirectory() as tmp:
            old=os.environ.get("NAFIS_DATA_DIR")
            os.environ["NAFIS_DATA_DIR"]=tmp
            try:
                db=Store(tmp)
                db.set_user("guard","test-password-456","guard")
                db.set_user("admin","test-password-123","admin")
                at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"),default_timeout=20).run()
                self.assertFalse(at.exception)
                at.text_input[0].set_value("guard"); at.text_input[1].set_value("test-password-456")
                at.button[0].click().run()
                self.assertFalse(at.exception)
                self.assertNotIn("الإدارة",at.radio(key="page").options)
                at.radio(key="page").set_value("تسجيل سيارة").run()
                self.assertFalse(at.exception)
                at.text_input(key="manual_plate_number").set_value("12345")
                at.selectbox(key="manual_letter").set_value("ب")
                at.text_input(key="manual_plate_region").set_value("26")
                at.button(key="manual_save").click().run()
                self.assertFalse(at.exception)
                self.assertEqual(len(db.rows()),1)
                # Fresh independent admin session.
                admin=AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"),default_timeout=20).run()
                admin.text_input[0].set_value("admin"); admin.text_input[1].set_value("test-password-123")
                admin.button[0].click().run()
                self.assertFalse(admin.exception)
                admin.radio(key="page").set_value("الإدارة").run()
                self.assertFalse(admin.exception)
                self.assertTrue(db.mirror_current())
            finally:
                if old is None: os.environ.pop("NAFIS_DATA_DIR",None)
                else: os.environ["NAFIS_DATA_DIR"]=old
if __name__=="__main__": unittest.main()
