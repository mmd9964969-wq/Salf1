import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import translation as tr


class ParseTests(unittest.TestCase):
    def test_seven_languages(self):
        self.assertEqual(len(tr.LANGUAGES), 7)
        for name, code in [("فارسی", "fa"), ("انگلیسی", "en"),
                           ("عربی", "ar"), ("روسی", "ru"),
                           ("چینی", "zh"), ("اسپانیایی", "es"),
                           ("فرانسوی", "fr")]:
            action, payload = tr.parse_command(f"ترجمه به {name} سلام")
            self.assertEqual(action, "translate")
            self.assertEqual(payload, {"target": code, "text": "سلام"})

    def test_forms(self):
        self.assertEqual(tr.parse_command("ترجمه"),
                         ("translate", {"target": None, "text": ""}))
        self.assertEqual(tr.parse_command("ترجمه به انگلیسی"),
                         ("translate", {"target": "en", "text": ""}))
        self.assertEqual(tr.parse_command("ترجمه انگلیسی سلام دنیا"),
                         ("translate", {"target": "en", "text": "سلام دنیا"}))
        self.assertEqual(tr.parse_command("ترجمه سلام دنیا"),
                         ("translate", {"target": None, "text": "سلام دنیا"}))
        self.assertEqual(tr.parse_command("ترجمه به English Hello"),
                         ("translate", {"target": "en", "text": "Hello"}))
        self.assertEqual(tr.parse_command("تنظیمات ترجمه")[0], "settings")
        self.assertEqual(tr.parse_command("زبان پیش فرض ترجمه روسی"),
                         ("set_default", "ru"))
        self.assertIsNone(tr.parse_command("سلام"))
        with self.assertRaises(ValueError):
            tr.parse_command("ترجمه به آلمانی سلام")

    def test_validation_and_detect(self):
        with self.assertRaises(ValueError):
            tr.validate_text("   ")
        with self.assertRaises(ValueError):
            tr.validate_text("x" * 2001)
        self.assertEqual(tr.detect_language("你好世界"), "zh")
        self.assertEqual(tr.detect_language("Привет"), "ru")
        self.assertEqual(tr.detect_language("سلام چطوری"), "fa")
        self.assertEqual(tr.detect_language("مرحبا بالعالم"), "ar")

    def test_chunk_and_protect(self):
        chunks = tr.chunk_text("\n".join(["سلام دنیا"] * 100))
        self.assertTrue(all(len(c) <= tr.CHUNK_LENGTH for c in chunks))
        protected, saved = tr.protect("ببین https://example.com و {first_name}")
        self.assertNotIn("example.com", protected)
        self.assertEqual(tr.restore(protected, saved),
                         "ببین https://example.com و {first_name}")


class TranslateTests(unittest.TestCase):
    def test_translate_with_fetcher_and_cache(self):
        calls = []

        async def fetcher(chunk, target):
            calls.append((chunk, target))
            return ("Hello [[0]]", "fa")

        result = asyncio.run(tr.translate_text(
            "سلام https://example.com", "en", fetcher=fetcher))
        self.assertEqual(result["text"], "Hello https://example.com")
        self.assertEqual(result["source"], "fa")
        again = asyncio.run(tr.translate_text(
            "سلام https://example.com", "en", fetcher=fetcher))
        self.assertEqual(again["text"], result["text"])
        self.assertEqual(len(calls), 1)  # second call served from cache

    def test_microsoft_fetch_parsing(self):
        class Response:
            status = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def json(self, content_type=None):
                return [{"detectedLanguage": {"language": "fa"},
                         "translations": [{"text": "Hi &amp; bye",
                                           "to": "en"}]}]

        class Session:
            def post(self, url, params=None, json=None):
                assert "edge.microsoft.com" in url
                assert params == {"to": "en"}
                assert json == ["سلام"]
                return Response()

        text, source = asyncio.run(
            tr._fetch_microsoft(Session(), "سلام", "en"))
        self.assertEqual(text, "Hi & bye")
        self.assertEqual(source, "fa")

    def test_invalid_target(self):
        with self.assertRaises(ValueError):
            asyncio.run(tr.translate_text("سلام", "de"))


if __name__ == "__main__":
    unittest.main()


class ResultLayoutTests(unittest.TestCase):
    def test_rich_layout(self):
        lines = tr.result_lines(
            "سلام به انگلیسی",
            {"text": "Hello in English", "source": "fa", "target": "en"},
            True)
        text = "\n".join(lines)
        self.assertEqual(lines[0], "<b>« مرکز ترجمه »</b>")
        self.assertIn("زبان مبدا : فارسی", lines)
        self.assertIn("زبان مقصد : انگلیسی", lines)
        self.assertIn("<b>ترجمه</b>", lines)
        self.assertIn("<blockquote>Hello in English</blockquote>", lines)
        self.assertIn("<b>متن اصلی</b>", lines)
        self.assertIn("<blockquote>سلام به انگلیسی</blockquote>", lines)
        self.assertEqual(text.count("[[RICH_DIVIDER]]"), 2)

    def test_user_text_stays_verbatim_and_escaped(self):
        lines = tr.result_lines(
            "قیمت : 5 - تومان <b>x</b>",
            {"text": "Price : 5 - tomans", "source": None, "target": "en"},
            True)
        self.assertIn("<blockquote>Price : 5 - tomans</blockquote>", lines)
        self.assertIn(
            "<blockquote>قیمت : 5 - تومان &lt;b&gt;x&lt;/b&gt;</blockquote>",
            lines)
        self.assertNotIn("زبان مبدا : فارسی", lines)

    def test_original_hidden(self):
        lines = tr.result_lines(
            "سلام", {"text": "Hello", "source": "fa", "target": "en"},
            False)
        self.assertNotIn("<b>متن اصلی</b>", lines)
