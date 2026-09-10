import unittest

from app.glob import glob_match


class GlobTests(unittest.TestCase):
    def test_literal(self):
        self.assertTrue(glob_match(b"hello", b"hello"))
        self.assertFalse(glob_match(b"hello", b"hello!"))

    def test_star(self):
        self.assertTrue(glob_match(b"*", b""))
        self.assertTrue(glob_match(b"user:*", b"user:42"))
        self.assertTrue(glob_match(b"*:name", b"user:42:name"))
        self.assertFalse(glob_match(b"user:*", b"order:42"))

    def test_question_mark(self):
        self.assertTrue(glob_match(b"h?llo", b"hello"))
        self.assertFalse(glob_match(b"h?llo", b"hllo"))

    def test_character_classes(self):
        self.assertTrue(glob_match(b"h[ae]llo", b"hallo"))
        self.assertFalse(glob_match(b"h[ae]llo", b"hillo"))
        self.assertTrue(glob_match(b"h[a-c]llo", b"hbllo"))
        self.assertTrue(glob_match(b"h[^e]llo", b"hallo"))
        self.assertFalse(glob_match(b"h[^e]llo", b"hello"))

    def test_escapes(self):
        self.assertTrue(glob_match(b"a\\*b", b"a*b"))
        self.assertFalse(glob_match(b"a\\*b", b"axb"))

    def test_regex_metacharacters_are_literal(self):
        self.assertTrue(glob_match(b"a.b+c", b"a.b+c"))
        self.assertFalse(glob_match(b"a.b", b"axb"))

    def test_unterminated_class_is_literal(self):
        self.assertTrue(glob_match(b"a[b", b"a[b"))

    def test_matches_across_newlines(self):
        self.assertTrue(glob_match(b"a*b", b"a\nb"))
