"""Tests of the work list parser and its repairs."""
import os
import shutil
import tempfile
import unittest

from uzun_gorev.worklist import (answer, closed_between, counts, findings_path, number_rows, parse,
                                 reopen_dropped,
                                 reopen_without_findings, restore_lost)

LIST = ("# İş listesi\n\n- [ ] 1. A → bulgular/01.md\n- [ ] 2. B → bulgular/02.md\n"
        "- [ ] 3. C → bulgular/03.md\n")


class ParseTest(unittest.TestCase):
    def test_counts_all_marks(self):
        text = "- [ ] 1. a\n- [x] 2. b\n- [-] 3. c\n- [?] 4. d\n- [!] 5. e\nmetin [ ] değil\n"
        self.assertEqual(counts(text), {" ": 1, "x": 1, "-": 1, "?": 1, "!": 1})

    def test_counts_of_an_empty_list(self):
        self.assertEqual(counts(""), {" ": 0, "x": 0, "-": 0, "?": 0, "!": 0})

    def test_keys(self):
        rows = parse("- [X] 3. a\n  - [ ] 3.1 b → bulgular/1.md\n- [ ] Yedekleri kontrol et (üç server) → bulgular/2.md\n"
                     "- [ ] 2 dosyayı oku\n")
        self.assertEqual([(r.line, r.mark, r.key) for r in rows],
                         [(0, "x", "3"), (1, " ", "3.1"), (2, " ", "Yedekleri kontrol et"), (3, " ", "2 dosyayı oku")])

    def test_unknown_marks_and_bullets_are_open_jobs(self):
        text = "- [~] 1. a\n+ [ ] 2. b\n- [] 3. c\n4. [ ] d\n- [✓] 5. e\n- [Rapor](rapor.md)\n- [abc] f\n"
        self.assertEqual([(r.mark, r.text) for r in parse(text)],
                         [(" ", "1. a"), (" ", "2. b"), (" ", "3. c"), (" ", "d"), (" ", "5. e")])

    def test_windows_line_ends(self):
        self.assertEqual(parse("- [ ] 1. a\r\n- [x] 2. b\r\n")[1].text, "2. b")


class NumberRowsTest(unittest.TestCase):
    def test_number_rows_keeps_numbers_and_fills_the_rest(self):
        self.assertEqual(number_rows("- [ ] 2. a\n- [ ] b\n  - [ ] c\n"), "- [ ] 2. a\n- [ ] 3. b\n  - [ ] 3.1. c\n")

    def test_repeated_numbers_become_unique(self):
        # Markdown writers often number every row "1."
        self.assertEqual(number_rows("- [ ] 1. a\n- [ ] 1. b\n- [ ] 1. c\n"), "- [ ] 1. a\n- [ ] 2. b\n- [ ] 3. c\n")

    def test_sub_rows_continue_after_the_given_ones(self):
        self.assertEqual(number_rows("- [ ] a\n  - [ ] 1.4. b\n  - [ ] c\n    - [ ] d\n- [ ] e\n"),
                         "- [ ] 1. a\n  - [ ] 1.4. b\n  - [ ] 1.5. c\n    - [ ] 1.5.1. d\n- [ ] 2. e\n")

    def test_other_lines_stay(self):
        self.assertEqual(number_rows("# Liste\n\nmetin\n- madde\n"), "# Liste\n\nmetin\n- madde\n")


class RestoreLostTest(unittest.TestCase):
    def test_edited_row_is_not_restored_twice(self):
        after = LIST.replace("bulgular/02.md", "bulgular/02.md (yarım: iki dosya okundu)")
        self.assertEqual(restore_lost(LIST, after), (after, []))

    def test_lost_row_comes_back_open(self):
        before = LIST.replace("- [ ] 2.", "- [x] 2.")
        after = before.replace("- [x] 2. B → bulgular/02.md\n", "")
        text, lost = restore_lost(before, after)
        self.assertEqual(lost, ["2. B → bulgular/02.md"])
        self.assertEqual(counts(text)[" "], 3)

    def test_star_bullets_and_emptied_list_keep_open_jobs(self):
        self.assertEqual(counts("  * [ ] 1. a\n")[" "], 1)
        text, lost = restore_lost(LIST, "")
        self.assertEqual((counts(text)[" "], len(lost)), (3, 3))

    def test_list_without_a_last_line_end(self):
        text, _ = restore_lost(LIST, "- [ ] 1. A\n- [ ] 2. B")
        self.assertEqual(text, "- [ ] 1. A\n- [ ] 2. B\n- [ ] 3. C → bulgular/03.md\n")


class ClosedBetweenTest(unittest.TestCase):
    def test_closed_between_counts_sub_rows_added_and_closed(self):
        after = LIST.replace("- [ ] 1.", "- [x] 1.") + "  - [x] 3.1. alt → bulgular/031.md\n"
        self.assertEqual(closed_between(LIST, after), 2)
        self.assertEqual(closed_between(LIST, LIST.replace("- [ ] 1.", "- [?] 1.")), 1)

    def test_rows_closed_before_do_not_count_again(self):
        before = LIST.replace("- [ ] 1.", "- [x] 1.")
        self.assertEqual(closed_between(before, before.replace("- [x] 1.", "- [!] 1.")), 0)

    def test_a_question_answered_and_done_in_one_section_counts(self):
        before = LIST.replace("- [ ] 1.", "- [?] 1.").replace("- [ ] 2.", "- [?] 2.")
        after = before.replace("- [?] 1.", "- [x] 1.").replace("- [?] 2.", "- [-] 2.")
        self.assertEqual(closed_between(before, after), 1)


class DroppedTest(unittest.TestCase):
    def test_a_job_that_only_the_section_dropped_is_opened(self):
        before = LIST + "- [-] 4. D\n- [ ] 5. E\n"
        after = before.replace("[ ] 1.", "[-] 1.").replace("[ ] 5. E", "[-] 5. E Karar: vazgeç")
        text, opened = reopen_dropped(before, after)
        self.assertEqual(opened, ["1. A → bulgular/01.md"])
        self.assertEqual([r.mark for r in parse(text)], [" ", " ", " ", "-", "-"])


class FindingsTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        os.mkdir(os.path.join(self.folder, "bulgular"))
        with open(os.path.join(self.folder, "bulgular", "01.md"), "w", encoding="utf-8") as f:
            f.write("bulgu\n")
        open(os.path.join(self.folder, "bulgular", "02.md"), "w").close()

    def test_closed_row_without_findings_is_opened(self):
        text = LIST.replace("[ ] 1.", "[x] 1.").replace("[ ] 2.", "[!] 2.")
        out, opened = reopen_without_findings(text, self.folder)
        self.assertEqual([r.mark for r in parse(out)], ["x", " ", " "])
        self.assertEqual(opened, ["2. B → bulgular/02.md"])

    def test_closed_row_without_a_path_is_opened(self):
        out, opened = reopen_without_findings("- [x] 1. A\n- [-] 2. B\n- [?] 3. C\n", self.folder)
        self.assertEqual(out, "- [ ] 1. A\n- [-] 2. B\n- [?] 3. C\n")
        self.assertEqual(opened, ["1. A"])

    def test_findings_path_forms(self):
        for text in ("1. a → bulgular/01.md", "1. a → `bulgular/01.md`", "1. a → bulgular/01.md (iki hata)",
                     "1. a → [not](bulgular/01.md)"):
            with self.subTest(text):
                self.assertEqual(findings_path(parse("- [x] " + text)[0]), "bulgular/01.md")

    def test_findings_path_stays_inside_the_folder(self):
        self.assertIsNone(findings_path(parse("- [x] 1. a → bulgular/../../x.md\n")[0]))


class AnswerTest(unittest.TestCase):
    def test_answer_opens_the_row_and_adds_the_decision(self):
        text = answer("- [?] 4. Push edilsin mi?\n", "4", "Evet, main'e")
        self.assertEqual(text, "- [ ] 4. Push edilsin mi? Karar: Evet, main'e\n")
        with self.assertRaises(ValueError):
            answer(LIST, "1", "x")
        with self.assertRaises(ValueError):
            answer(LIST, "9", "x")

    def test_answer_keeps_one_line_and_special_characters(self):
        text = answer("- [?] 4. Hangi yol?\n- [ ] 5. b\n", "4.", "ilk\n satır \\1 ve \\g<0>")
        self.assertEqual(text, "- [ ] 4. Hangi yol? Karar: ilk satır \\1 ve \\g<0>\n- [ ] 5. b\n")


if __name__ == "__main__":
    unittest.main()
