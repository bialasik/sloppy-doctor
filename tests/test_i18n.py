import ast
import re
import unittest
from pathlib import Path

import sloppydoctor
from sloppydoctor import i18n, store
from sloppydoctor.polish import POLISH
from engine import build

PACKAGE = Path(sloppydoctor.__file__).parent


def fields(text):
    return sorted(re.findall(r"{[^}]*}", text))


class TranslationTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, "en")

    def test_every_text_has_a_polish_version(self):
        used, constants = set(), set()
        for path in PACKAGE.glob("*.py"):
            if path.name == "polish.py":
                continue
            for node in ast.walk(ast.parse(path.read_text("utf-8"))):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    constants.add(node.value)
                if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr" \
                        and isinstance(node.args[0], ast.Constant):
                    used.add(node.args[0].value)
        self.assertGreater(len(used), 150)
        self.assertEqual(used - set(POLISH), set())
        root, plain = PACKAGE.parent, {build.plain_marks(text): text for text in POLISH}
        sources = [*root.glob("engine/*.c"), *root.glob("win9x/*.c")]
        used_in_c = set().union(*map(build.translated, sources))
        self.assertGreater(len(used_in_c), 150)
        self.assertEqual(used_in_c - set(plain), set())
        for text in set().union(*map(build.strings, sources)) & set(plain):
            constants.add(plain[text])
        self.assertEqual(set(POLISH) - constants, set(), "translations that nothing uses")

    def test_translations_keep_the_placeholders(self):
        for english, polish in POLISH.items():
            self.assertEqual(fields(english), fields(polish), english)
            self.assertEqual(english[:1].isspace(), polish[:1].isspace(), english)

    def test_switching(self):
        self.assertEqual(i18n.tr("legend|After:"), "After:")
        i18n.set_language("pl")
        self.assertEqual(i18n.tr("legend|After:"), "Stan po:")
        self.assertEqual(i18n.tr("Side {0}", 1), "Strona 1")
        i18n.set_language("xx")
        self.assertEqual(i18n.language(), "en")

    def test_labels_of_old_scans(self):
        old = Path("2026-01-02_030405_Po naprawie sektorów (A).json")
        self.assertEqual(store.title(old), "2026-01-02 03:04:05  After sector repair (A)")
        new = Path("2026-01-02_030405_After sector repair (A)_2.json")
        i18n.set_language("pl")
        self.assertEqual(store.title(new), "2026-01-02 03:04:05  Po naprawie sektorów (A)_2")
        self.assertEqual(store.title(Path("2026-01-02_030405_Scan (Simulation).json")),
                         "2026-01-02 03:04:05  Skan (Symulacja)")


if __name__ == "__main__":
    unittest.main()
