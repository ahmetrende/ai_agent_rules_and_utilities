"""Tests of the texts that a section gets."""
import os
import re
import unittest

from uzun_gorev import prompts
from uzun_gorev.prompts import HEADINGS, first_message, note_paths, report_message, stop_request
from uzun_gorev.task import submit
from uzun_gorev.tests.helpers import APPROVAL, TaskCase

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class FirstMessageTest(TaskCase):
    def setUp(self):
        super().setUp()
        self.task = submit(self.make_task())

    def note(self, n, kind, text="x"):
        path = self.task.path("notlar", "bolum-%d-%s.md" % (n, kind))
        self.write(path, text)
        return path

    def test_first_message_carries_marker_approvals_and_paths(self):
        text = first_message(self.task, 1, [])
        self.assertTrue(text.startswith("[uzun-gorev bölüm 1]\n"))
        for part in (APPROVAL, '- Test db\'sine yazma: "evet, test db serbest"', self.task.path("gorev.md"),
                     self.task.path("liste.md"), self.task.path("bulgular")):
            self.assertIn(part, text)
        self.assertNotIn(self.task.path("notlar"), text)

    def test_first_message_carries_the_boundaries_and_asks_to_read_the_task(self):
        text = first_message(self.task, 1, [])
        self.assertIn("## Sınırlar\n- Repo'daki dosyaları değiştirme.", text)
        self.assertIn("1. Önce gorev.md dosyasını tamamen oku.", text)

    def test_a_cut_section_with_an_old_note_shows_its_dump_too(self):
        paths = [self.note(1, kind) for kind in ("devir", "detay", "dokum")]
        self.task.update(bolumler=[{"no": 1, "tur": "is", "hata": True}])
        text = first_message(self.task, 2, [])
        for path in paths:
            self.assertIn(path, text)
        self.task.update(bolumler=[{"no": 1, "tur": "is", "hata": False}])
        self.assertNotIn(paths[2], first_message(self.task, 2, []))

    def test_no_approval_is_said(self):
        task = submit(self.make_task(folder="b", text="# G\n"))
        self.assertIn("Önceden onaylanan bir iş yok.", first_message(task, 1, []))

    def test_decisions_are_in_the_message(self):
        self.task.add_decision("- 4. Push edilsin mi? Karar: Evet, main'e")
        self.assertIn("Karar: Evet, main'e", first_message(self.task, 2, []))

    def test_notes_come_from_the_last_section_that_wrote_them(self):
        wanted = [self.note(1, "devir"), self.note(1, "detay"), self.note(2, "dokum")]
        unwanted = [self.note(1, "dokum"), self.note(2, "devir", "")]
        text = first_message(self.task, 3, [])
        for path in wanted:
            self.assertIn(path, text)
        for path in unwanted:
            self.assertNotIn(path, text)

    def test_only_dumps(self):
        dump = self.note(1, "dokum")
        self.assertIn(dump, first_message(self.task, 2, []))

    def test_dump_of_a_report_section_is_not_named(self):
        self.note(1, "devir")
        dump = self.note(2, "dokum")
        self.task.update(bolumler=[{"no": 1, "tur": "is"}, {"no": 2, "tur": "rapor"}])
        self.assertNotIn(dump, first_message(self.task, 3, []))

    def test_reopened_rows_are_named(self):
        text = first_message(self.task, 2, ["2. B"])
        self.assertIn("- 2. B\n", text)
        self.assertIn("bulgu dosyası", text)
        self.assertNotIn("yeniden aç", first_message(self.task, 2, []))

    def test_jobs_that_wait_for_this_section_are_named(self):
        text = first_message(self.task, 2, [], ["4. Push edilsin mi? Karar: Evet"])
        self.assertIn("- 4. Push edilsin mi? Karar: Evet", text)
        self.assertIn("İşi bu bölümde yeniden dene", text)
        self.assertNotIn("yeniden dene", first_message(self.task, 2, []))

    def test_worktree_branch_is_named(self):
        self.assertNotIn("branch: ", first_message(self.task, 1, []))
        self.task.update(branch="uzun-gorev/deneme")
        self.assertIn("uzun-gorev/deneme", first_message(self.task, 1, []))


class StopRequestTest(TaskCase):
    def setUp(self):
        super().setUp()
        self.task = submit(self.make_task())

    def test_every_request_names_the_notes_and_the_headings(self):
        handoff, detail, _ = note_paths(self.task, 3)
        for kind in ("dur", "dur-2", "dur-limit", "duraklat", "not-haftalik"):
            text = stop_request(self.task, 3, kind)
            with self.subTest(kind):
                for part in (handoff, detail, self.task.path("liste.md")) + HEADINGS:
                    self.assertIn(part, text)
                self.assertEqual(text.endswith("Dur."), kind != "not-haftalik")

    def test_only_the_first_request_lets_the_section_finish_a_job(self):
        self.assertIn("ilk açık işi bitir", stop_request(self.task, 1, "dur"))
        for kind in ("dur-2", "dur-limit", "duraklat"):
            text = stop_request(self.task, 1, kind)
            with self.subTest(kind):
                self.assertIn("yarım bırak", text)
                self.assertNotIn("işi bitir", text)

    def test_weekly_note_goes_on(self):
        self.assertTrue(stop_request(self.task, 1, "not-haftalik").endswith("Sonra işe devam et."))

    def test_report_section_is_told_to_write_the_report(self):
        text = stop_request(self.task, 1, "dur", report=True)
        self.assertIn(self.task.path("rapor.md"), text)
        self.assertNotIn(HEADINGS[0], text)
        self.assertTrue(text.endswith("Dur."))

    def test_headings_match_the_handoff_hook(self):
        with open(os.path.join(REPO, "hooks", "context-pressure.sh"), encoding="utf-8") as f:
            block = re.search(r"^DETAIL_HEADINGS='(.*?)'", f.read(), re.S | re.M).group(1)
        self.assertEqual(list(HEADINGS), block.split("\n"))


class ReportMessageTest(TaskCase):
    def test_report_message(self):
        task = submit(self.make_task())
        text = report_message(task, 5)
        self.assertTrue(text.startswith("[uzun-gorev bölüm 5]\n"))
        places = [text.index(part) for part in ("1. Durum", "2. Kararını bekleyenler", "3. Bulgular",
                                                "4. Yüzeysel kalan işler", "5. Yapılamayanlar", "6. Süre")]
        self.assertEqual(places, sorted(places))
        for part in ("rapor.md", "bulgular", "liste.md", "gorev.md"):
            self.assertIn(task.path(part), text)


class UserMessageTest(unittest.TestCase):
    def test_decision_is_an_approval(self):
        text = prompts.decision_message("4. Push edilsin mi? Karar: Evet")
        self.assertIn("onaydır", text)
        self.assertIn("4. Push edilsin mi? Karar: Evet", text)

    def test_a_denied_job_with_a_decision_is_left_for_the_next_section(self):
        text = prompts.decision_message("4. Push edilsin mi? Karar: Evet")
        for part in ("reddederse", "Satırı `[ ]` bırak", "`[?]`", "Sonraki bölüm"):
            self.assertIn(part, text)

    def test_message_is_no_approval(self):
        text = prompts.user_message("prod'a yaz\n  $HOME")
        self.assertIn("onay değildir", text)
        self.assertIn("prod'a yaz\n  $HOME", text)


if __name__ == "__main__":
    unittest.main()
