import pathlib, unittest
SRC=pathlib.Path(__file__).resolve().parents[1].joinpath('main.py').read_text()
class OwnerTests(unittest.TestCase):
 def test_builtin_owner(self):
  self.assertIn('BUILTIN_OWNER_USER_IDS = {9286109307}',SRC)
  self.assertIn('result = set(BUILTIN_OWNER_USER_IDS)',SRC)
 def test_panel_owner_not_masked_by_row(self):
  self.assertNotIn('else await is_owner_account',SRC)
  self.assertGreaterEqual(SRC.count('unlimited = bool(row and row["unlimited"]) or await is_owner_account'),2)
 def test_owner_row_upsert_infinite(self):
  self.assertIn('insert into salf1_bot_users',SRC)
  self.assertIn('on conflict (telegram_user_id) do update',SRC)
if __name__=='__main__': unittest.main()
