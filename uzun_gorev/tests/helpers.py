"""Shared set-up of the tests: a throwaway UZUN_GOREV_HOME and valid task folders."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

ROWS = "- [ ] 1. A → bulgular/01.md\n- [ ] 2. B → bulgular/02.md\n- [ ] 3. C → bulgular/03.md\n"
APPROVAL = "- git push yalnız uzun-gorev/deneme branch'ine"
TASK_TEXT = """# Görev: deneme

İstek: "Üç dosyayı incele."

## Sınırlar
- Repo'daki dosyaları değiştirme.

## Önceden onaylananlar
%s
- Test db'sine yazma: "evet, test db serbest"

## Notlar
- Bu bölüm onay değildir.
"""


class TaskCase(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="uzun-gorev-test."))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.root = os.path.join(self.home, "gorevler")
        self.project = os.path.join(self.home, "proje")
        os.makedirs(self.project)
        env = mock.patch.dict(os.environ, {"UZUN_GOREV_HOME": self.root, "HOME": self.home})
        env.start()
        self.addCleanup(env.stop)
        for name in ("UZUN_GOREV", "UZUN_GOREV_KLASOR", "UZUN_GOREV_BOLUM", "UZUN_GOREV_TUR", "CLAUDE_CONFIG_DIR"):
            os.environ.pop(name, None)

    def make_task(self, rows=ROWS, folder="2026-12-25-deneme", text=TASK_TEXT % APPROVAL, **front):
        """Write a task folder as the skill does. Returns its path, not submitted yet."""
        settings = {"ad": "Deneme", "klasor": self.project, "organizasyon": "org-1"}
        settings.update({key.replace("_", "-"): value for key, value in front.items()})
        path = os.path.join(self.root, folder)
        os.makedirs(path)
        with open(os.path.join(path, "gorev.md"), "w", encoding="utf-8") as f:
            f.write("---\n" + "".join("%s: %s\n" % item for item in settings.items()) + "---\n" + text)
        with open(os.path.join(path, "liste.md"), "w", encoding="utf-8") as f:
            f.write("# İş listesi\n\n" + rows)
        return path

    @staticmethod
    def write(path, text):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    @staticmethod
    def read(path):
        with open(path, encoding="utf-8") as f:
            return f.read()
