import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from login_phone import normalize_country_code, normalize_login_phone

SRC = pathlib.Path(__file__).resolve().parents[1].joinpath("main.py").read_text()


class LoginPhoneTests(unittest.TestCase):
    def test_bangladesh_country_first(self):
        self.assertEqual(normalize_login_phone("+880", "1410764718"), "+8801410764718")

    def test_bangladesh_trunk_zero_and_spaces(self):
        self.assertEqual(normalize_login_phone("880", "01410 764-718"), "+8801410764718")

    def test_full_number_not_duplicated(self):
        self.assertEqual(normalize_login_phone("+880", "+8801410764718"), "+8801410764718")

    def test_iran(self):
        self.assertEqual(normalize_login_phone("+98", "09123456789"), "+989123456789")

    def test_persian_digits(self):
        self.assertEqual(normalize_login_phone("+۸۸۰", "۱۴۱۰۷۶۴۷۱۸"), "+8801410764718")

    def test_legacy_full_international(self):
        self.assertEqual(normalize_login_phone("", "+8801410764718"), "+8801410764718")

    def test_country_code_required(self):
        with self.assertRaises(ValueError):
            normalize_login_phone("", "1410764718")

    def test_bangladesh_length_validated(self):
        with self.assertRaises(ValueError):
            normalize_login_phone("+880", "141076471")

    def test_country_code_forms(self):
        self.assertEqual(normalize_country_code("00880"), "+880")
        with self.assertRaises(ValueError):
            normalize_country_code("+0880")

    def test_panel_country_field_before_phone(self):
        self.assertLess(SRC.index('id="countryCode"'), SRC.index('id="phone"'))
        self.assertIn('name="country_code"', SRC)
        self.assertIn("normalize_login_phone", SRC)


if __name__ == "__main__":
    unittest.main()
