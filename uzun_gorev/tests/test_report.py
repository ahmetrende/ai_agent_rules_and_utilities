"""Tests of the short report that needs no model."""
import unittest

from uzun_gorev.report import short_report, suffix
from uzun_gorev.task import submit
from uzun_gorev.tests.helpers import TaskCase

ROWS = ("".join("- [x] %d. İş %d → bulgular/%02d.md\n" % (n, n, n) for n in range(1, 12))
        + "- [?] 12. Push edilsin mi? A: evet, B: hayır\n- [?] 13. Hangi db?\n"
        + "- [!] 14. Yedek dönülemedi: disk dolu → bulgular/14.md\n")
START = 1798221600.0  # 2026-12-25 18:00 UTC, 21:00 in Turkey


class ShortReportTest(TaskCase):
    def report(self, rows=ROWS, state=None, now=START + 3 * 3600 + 20 * 60):
        task = submit(self.make_task(rows="- [ ] 1. x\n"))
        task.write_list(rows)
        task.update(**dict({"durum": "karar-bekliyor", "basladi": START}, **(state or {})))
        return short_report(task, now)

    def test_short_report(self):
        denied = {"arac": "Bash", "ne": "Eski dosyaları sil"}
        text = self.report(state={"bolumler": [
            {"no": 1, "tur": "is", "retler": [denied], "limit_once": [10, 20], "limit_sonra": [40, 23]},
            {"no": 2, "tur": "is", "retler": [denied], "limit_once": [90, 23], "limit_sonra": [15, 25]},
            {"no": 3, "tur": "rapor"}]})
        lines = text.splitlines()
        self.assertEqual(lines[0], "# Sabah raporu: Deneme")
        self.assertIn("14 işin 11'i bitti, 2'si karar bekliyor, 1'i yapılamadı.", lines)
        places = [text.index(part) for part in ("## Kararını bekleyenler", "- 12. Push edilsin mi? A: evet, B: hayır",
                                                "- 13. Hangi db?", "## Bulgular", "[1. İş 1](bulgular/01.md)",
                                                "## Yapılamayanlar", "14. Yedek dönülemedi: disk dolu",
                                                "Bash: Eski dosyaları sil (2 kez)", "## Süre ve limit")]
        self.assertEqual(places, sorted(places))
        self.assertIn("Süre: 3 saat 20 dakika. Bölüm sayısı: 3.", text)
        # 30 in section 1. The window opened again in section 2: 15 at least.
        self.assertIn("5 saatlik limit 45 puan, haftalık limit 5 puan arttı", text)
        self.assertIn("2026-12-26 00:20 TR", text)
        self.assertNotIn("UTC", text)

    def test_reason_of_a_denied_call(self):
        denied = [{"arac": "Bash", "ne": "Sil", "neden": "deny kuralı"}, {"arac": "Bash", "ne": "Sil"}]
        text = self.report(state={"bolumler": [{"no": 1, "tur": "is", "retler": denied + denied[:1]}]})
        self.assertIn("- Reddedilen çağrı. Bash: Sil. Neden: deny kuralı (2 kez)\n", text)
        self.assertIn("- Reddedilen çağrı. Bash: Sil (1 kez)\n", text)

    def test_a_rounding_difference_is_no_new_window(self):
        # /usage said 24 and the event 23 percent, seconds apart (2026-12-25).
        text = self.report(state={"bolumler": [{"no": 1, "tur": "is", "limit_once": [54, 24], "limit_sonra": [54, 23]},
                                               {"no": 2, "tur": "is", "limit_once": [54, 24], "limit_sonra": [57, 22]}]})
        self.assertIn("5 saatlik limit 3 puan, haftalık limit 0 puan arttı", text)

    def test_reason_and_open_jobs(self):
        text = self.report(rows="- [x] 1. a → bulgular/1.md\n- [ ] 2. b\n- [ ] 3. c\n- [-] 4. d\n",
                           state={"durum": "durdu", "neden": "Diskte yer yok."})
        self.assertIn("4 işin 1'i bitti, 2'si açık, 1'inden vazgeçildi.", text)
        self.assertIn("Diskte yer yok.", text)
        self.assertIn("## Açık işler\n- 2. b\n- 3. c\n", text)
        self.assertNotIn("Kararını bekleyenler", text)
        self.assertIn("## Vazgeçilenler\n- 4. d\n", text)

    def test_dropped_jobs_follow_the_vowel(self):
        text = self.report(rows="".join("- [-] %d. x\n" % n for n in range(1, 7)))
        self.assertIn("6 işin 6'sından vazgeçildi.", text)

    def test_a_task_that_did_not_start(self):
        text = self.report(rows="- [ ] 1. a\n", state={"durum": "kuyrukta", "basladi": None})
        self.assertIn("1 işin 1'i açık.", text)
        self.assertNotIn("Süre:", text)

    def test_suffixes(self):
        want = ("1'i 2'si 3'ü 4'ü 5'i 6'sı 7'si 8'i 9'u 10'u 20'si 30'u 40'ı 50'si 60'ı 70'i 80'i 90'ı 100'ü "
                "11'i 46'sı 120'si 200'ü").split()
        for text in want:
            with self.subTest(text):
                self.assertEqual(suffix(int(text.split("'")[0])), text)


if __name__ == "__main__":
    unittest.main()
