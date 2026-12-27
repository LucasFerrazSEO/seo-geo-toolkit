"""Same input, same result as the scripts of the seo-geo-skills plugin."""
import sys
import unittest
from importlib.util import find_spec
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import originals  # noqa: E402

HAS_PACKAGES = bool(find_spec("bs4") and find_spec("markdownify"))


class Originals(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.server, cls.site = originals.start_site()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def compare(self, name: str, expected: str):
        if name == "snippet":  # the closing note has other words, on purpose
            expected = expected.strip().rsplit("\n", 1)[0]
        self.assertTrue(expected.strip())
        # "in", not "==": lint and serp-overlap join the output of two scripts
        self.assertIn(expected.strip(), originals.toolkit(name, self.site))

    def test_recorded(self):
        for name in originals.CASES:
            if name in originals.NEEDS_PACKAGES and not HAS_PACKAGES:
                continue
            with self.subTest(name):
                self.compare(name, (originals.GOLDEN / f"{name}.txt").read_text(encoding="utf-8"))

    @unittest.skipUnless(originals.SKILLS.is_dir() and HAS_PACKAGES and find_spec("requests"),
                         "seo-geo-skills is not next to this repository")
    def test_live(self):
        for name in originals.CASES:
            with self.subTest(name):
                self.compare(name, originals.original(name, self.site))


if __name__ == "__main__":
    unittest.main()
