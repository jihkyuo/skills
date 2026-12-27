import hashlib
import os
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mirror  # noqa: E402
from tests.helpers import tmpdir  # noqa: E402

# Written here independently of mirror.EXPECTED: changing a prompt needs both edits.
AWARDS = ("21744f984690857f74b49a5bfaf361a3b831d26b17784d4611b17252a114f33d", 2338)
GALLERY = ("6f603e56ddef959729b502449188ae93b5a95e396d384495903f5add60a1b30c", 3346)


class Prompts(unittest.TestCase):
    def test_files_are_the_originals(self):
        for name, (digest, size) in (("prompt-awards.txt", AWARDS), ("prompt-gallery.txt", GALLERY)):
            data = open(os.path.join(mirror.REF, name), "rb").read()
            self.assertEqual(len(data), size, name)
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest, name)
            self.assertFalse(data.endswith(b"\n"), name)

    def test_code_constants_match(self):
        self.assertEqual(mirror.EXPECTED["prompt-awards.txt"], AWARDS)
        self.assertEqual(mirror.EXPECTED["prompt-gallery.txt"], GALLERY)

    def test_one_character_change_is_caught(self):
        d = tmpdir()
        for n in mirror.EXPECTED:
            shutil.copy(os.path.join(mirror.REF, n), d)
        data = open(os.path.join(d, "prompt-awards.txt"), "rb").read()
        open(os.path.join(d, "prompt-awards.txt"), "wb").write(data.replace("멍청상".encode(), "멍청한상".encode(), 1))
        self.assertTrue(mirror.verify(d))

    def test_added_newline_is_caught(self):
        d = tmpdir()
        for n in mirror.EXPECTED:
            shutil.copy(os.path.join(mirror.REF, n), d)
        with open(os.path.join(d, "prompt-gallery.txt"), "ab") as fh:
            fh.write(b"\n")
        self.assertTrue(any("gallery" in p for p in mirror.verify(d)))


if __name__ == "__main__":
    unittest.main()
