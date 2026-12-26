"""Tests of the task folder, its state file, the requests and the queue."""
import json
import multiprocessing
import os
import subprocess
import unittest

from uzun_gorev.task import Task, TaskError, all_tasks, find, next_queued, slug, submit
from uzun_gorev.tests.helpers import APPROVAL, TaskCase


def _add_many(folder, field, times):
    task = Task(folder)
    for _ in range(times):
        task.update(**{field: task.state().get(field, 0) + 1})


class SlugTest(unittest.TestCase):
    def test_slug_turns_turkish_names_into_ascii(self):
        self.assertEqual(slug("Güvenlik Testi: IŞIK/şube"), "guvenlik-testi-isik-sube")

    def test_slug_is_short_and_never_empty(self):
        self.assertEqual(slug("a" * 39 + " bcd"), "a" * 39)
        self.assertEqual(slug("..."), "gorev")


class SubmitTest(TaskCase):
    def test_submit_queues_numbers_rows_and_closes_the_folder_to_others(self):
        task = submit(self.make_task(rows="- [ ] a\n"))
        self.assertEqual(task.state()["durum"], "kuyrukta")
        self.assertIn("- [ ] 1. a", task.list_text())
        self.assertEqual(os.stat(task.folder).st_mode & 0o777, 0o700)
        for name in ("bulgular", "notlar", "istekler"):
            self.assertTrue(os.path.isdir(task.path(name)), name)

    def test_settings_have_defaults(self):
        task = submit(self.make_task())
        self.assertEqual(task.settings, {"ad": "Deneme", "klasor": self.project, "organizasyon": "org-1",
                                         "worktree": False, "mcp": False, "model": "", "haftalik-tavan": 80,
                                         "izinler": []})

    def test_given_settings(self):
        subprocess.run("git init -q && git -c user.name=t -c user.email=t@example.com commit -q --allow-empty -m x",
                       shell=True, check=True, cwd=self.project)
        task = submit(self.make_task(worktree="evet", mcp="Evet", model="opus", haftalik_tavan="90 # yüzde",
                                     izinler="Bash(git push origin a, b), Read"))
        self.assertEqual([task.settings[k] for k in ("worktree", "mcp", "model", "haftalik-tavan", "izinler")],
                         [True, True, "opus", 90, ["Bash(git push origin a, b)", "Read"]])

    def test_submit_refuses(self):
        cases = (({"klasor": "/yok/boyle"}, "klasör"), ({"haftalik_tavan": "96"}, "95"),
                 ({"haftalik_tavan": "çok"}, "95"), ({"haftalik_tavan": "0"}, "95"),
                 ({"organizasyon": ""}, "organizasyon"), ({"ad": ""}, "ad"), ({"worktree": "belki"}, "worktree"),
                 ({"rows": "metin\n"}, "iş"), ({"rows": "- [x] 1. a\n"}, "iş"))
        for number, (change, word) in enumerate(cases):
            with self.subTest(change), self.assertRaisesRegex(TaskError, word):
                submit(self.make_task(folder="g%d" % number, **change))

    def test_submit_twice_is_refused(self):
        folder = self.make_task()
        submit(folder)
        with self.assertRaisesRegex(TaskError, "zaten"):
            submit(folder)

    def test_submit_refuses_a_folder_outside_the_root(self):
        with self.assertRaisesRegex(TaskError, "altında"):
            submit(self.project)

    def test_submit_needs_both_files(self):
        folder = self.make_task()
        os.remove(os.path.join(folder, "liste.md"))
        with self.assertRaisesRegex(TaskError, "liste.md"):
            submit(folder)


class StateTest(TaskCase):
    def test_broken_state_file_is_reported_not_overwritten(self):
        task = submit(self.make_task())
        self.write(task.path("durum.json"), "{")
        with self.assertRaisesRegex(TaskError, "durum.json"):
            task.state()
        with self.assertRaises(TaskError):
            task.update(durum="calisiyor")
        self.assertEqual(self.read(task.path("durum.json")), "{")

    def test_change_moves_only_from_an_allowed_state(self):
        task = submit(self.make_task())
        self.assertFalse(task.change(("durdu",), durum="iptal"))
        self.assertEqual(task.state()["durum"], "kuyrukta")
        self.assertTrue(task.change(("kuyrukta",), durum="iptal"))
        self.assertEqual(task.state()["durum"], "iptal")

    def test_two_writers_do_not_lose_each_other_s_fields(self):
        task = submit(self.make_task())
        context = multiprocessing.get_context("spawn")
        workers = [context.Process(target=_add_many, args=(task.folder, name, 60)) for name in ("a", "b")]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        state = json.loads(self.read(task.path("durum.json")))
        self.assertEqual((state["a"], state["b"], state["durum"]), (60, 60, "kuyrukta"))

    def test_list_keeps_bytes_that_are_not_utf8(self):
        task = submit(self.make_task())
        with open(task.path("liste.md"), "ab") as f:
            f.write(b"- [ ] 4. \xff\n")
        task.write_list(task.list_text())
        with open(task.path("liste.md"), "rb") as f:
            self.assertTrue(f.read().endswith(b"- [ ] 4. \xff\n"))

    def test_log_line_is_one_line_with_turkey_time(self):
        task = submit(self.make_task())
        task.log("bir\niki")
        self.assertRegex(self.read(task.path("olaylar.log")), r"\n\d{4}-\d\d-\d\d \d\d:\d\d:\d\d bir iki\n$")

    def test_approvals_hold_the_full_text(self):
        text = ("# Görev\n\n## Önceden onaylananlar\n%s\n\n- \"evet, sil\"\n\n## Sınırlar\n- Silme.\n\n"
                "## Kararlar\n- 4. Push edilsin mi? Karar: Evet\n") % APPROVAL
        approvals = submit(self.make_task(text=text)).approvals()
        for part in (APPROVAL, '- "evet, sil"', "- 4. Push edilsin mi? Karar: Evet"):
            self.assertIn(part, approvals)
        self.assertNotIn("Silme", approvals)
        self.assertNotIn("Görev", approvals)

    def test_a_section_cannot_write_its_own_approval(self):
        task = submit(self.make_task(izinler="Read"))
        path = task.path("gorev.md")
        given = self.read(path)
        self.write(path, given.replace("izinler: Read", "izinler: Bash").replace("## Sınırlar", "## Kararlar\n- sil\n\n## Sınırlar"))
        self.assertEqual(task.settings["izinler"], ["Read"])
        self.assertNotIn("- sil", task.approvals())
        self.assertTrue(task.restore_text())
        self.assertEqual(self.read(path), given)
        self.assertFalse(task.restore_text())

    def test_decisions_survive_a_changed_task_file(self):
        task = submit(self.make_task())
        self.write(task.path("gorev.md"), "bozuk")
        task.add_decision("- 4. Karar: evet")
        self.assertIn(APPROVAL, self.read(task.path("gorev.md")))
        self.assertTrue(task.approvals().endswith("- 4. Karar: evet"))

    def test_the_approved_copy_is_private_and_needed(self):
        task = submit(self.make_task())
        copy = os.path.join(self.root, ".onaylar", task.name + ".md")
        self.assertEqual((os.stat(copy).st_mode & 0o777, os.stat(os.path.dirname(copy)).st_mode & 0o777), (0o600, 0o700))
        os.remove(copy)
        with self.assertRaisesRegex(TaskError, "onay"):
            task.approvals()

    def test_limits_text(self):
        self.assertEqual(submit(self.make_task()).boundaries(), "## Sınırlar\n- Repo'daki dosyaları değiştirme.")

    def test_lock_can_be_taken_twice_by_one_owner(self):
        task = submit(self.make_task())
        with task.locked():
            task.update(durum="durdu")
            self.assertTrue(task.change(("durdu",), durum="kuyrukta"))

    def test_no_approvals(self):
        self.assertEqual(submit(self.make_task(text="# Görev\n\n## Önceden onaylananlar\n\n")).approvals(), "")


    def test_decisions_go_under_one_heading(self):
        task = submit(self.make_task())
        task.add_decision("- bir")
        task.add_decision("- iki")
        text = self.read(task.path("gorev.md"))
        self.assertTrue(text.endswith("\n\n## Kararlar\n- bir\n- iki\n"), text[-60:])
        self.assertTrue(task.approvals().endswith("## Kararlar\n- bir\n- iki"))

    def test_decision_before_a_later_section(self):
        task = submit(self.make_task(text="# G\n\n## Kararlar\n- bir\n\n## Son\nx\n"))
        task.add_decision("- iki")
        self.assertTrue(self.read(task.path("gorev.md")).endswith("# G\n\n## Kararlar\n- bir\n- iki\n\n## Son\nx\n"))

    def test_set_setting_replaces_or_adds_one_line(self):
        task = submit(self.make_task(model="opus"))
        body = self.read(task.path("gorev.md")).split("---\n", 2)[2]
        task.set_setting("haftalik-tavan", "90")
        task.set_setting("model", "sonnet")
        self.assertEqual((task.settings["haftalik-tavan"], task.settings["model"]), (90, "sonnet"))
        self.assertEqual(self.read(task.path("gorev.md")).split("---\n", 2)[2], body)


class RequestTest(TaskCase):
    def setUp(self):
        super().setUp()
        self.task = submit(self.make_task())

    def test_requests_are_taken_once_in_order(self):
        self.task.add_request("mesaj", "bir")
        self.task.add_request("dur", "iki")
        self.assertEqual([t for _, t in self.task.take_requests()], ["bir", "iki"])
        self.assertEqual(self.task.take_requests(), [])

    def test_text_is_kept_byte_for_byte(self):
        text = "tek ' çift \" $HOME\r\n  ikinci satır ğüşıöç\n"
        self.task.add_request("mesaj", text)
        self.assertEqual(self.task.take_requests(), [("mesaj", text)])

    def test_kill_requests_are_not_given_to_the_section(self):
        for kind in ("iptal", "duraklat-hemen", "mesaj"):
            self.task.add_request(kind, "x")
        self.assertEqual(self.task.take_requests(), [("mesaj", "x")])
        self.assertEqual([kind for kind, _ in self.task.pending_requests()], ["iptal", "duraklat-hemen"])

    def test_user_stop_stays_until_it_is_closed(self):
        self.assertIsNone(self.task.user_stop())
        self.task.add_request("duraklat", "")
        self.task.take_requests()  # the section hook delivered it
        self.assertEqual(self.task.user_stop(), "duraklat")
        self.task.add_request("iptal", "")
        self.assertEqual(self.task.user_stop(), "iptal")
        self.task.close_user_stop()
        self.assertIsNone(self.task.user_stop())
        self.assertEqual(self.task.pending_requests(), [])

    def test_stop_requests_of_an_old_section_are_dropped(self):
        for kind in ("dur", "not-haftalik", "mesaj", "duraklat"):
            self.task.add_request(kind, kind)
        self.task.drop_section_requests()
        self.assertEqual([kind for kind, _ in self.task.pending_requests()], ["mesaj", "duraklat"])

    def test_messages_of_a_cut_section_come_again(self):
        self.task.add_request("mesaj", "bir")
        self.task.take_requests()
        self.task.settle_messages(lost=True)
        self.assertEqual(self.task.pending_requests(), [("mesaj", "bir")])
        self.task.take_requests()
        self.task.settle_messages(lost=False)
        self.task.settle_messages(lost=True)
        self.assertEqual(self.task.pending_requests(), [])
        self.assertTrue(self.task.had_message())

    def test_delivered_decisions_belong_to_the_running_section(self):
        self.task.add_request("karar", "4. Karar: evet")
        self.assertEqual(self.task.delivered_decisions(), [])
        self.task.take_requests()
        self.task.add_request("mesaj", "bir")
        self.task.add_request("karar", "5. Karar: hayır")
        self.assertEqual(self.task.delivered_decisions(), ["4. Karar: evet"])
        self.task.close_decisions()
        self.assertEqual(self.task.delivered_decisions(), [])
        self.assertEqual(self.task.pending_requests(), [("mesaj", "bir")])

    def test_had_message(self):
        self.task.add_request("duraklat", "")
        self.assertFalse(self.task.had_message())

    def test_unknown_kind(self):
        with self.assertRaises(ValueError):
            self.task.add_request("baska", "x")


class QueueTest(TaskCase):
    def test_find_needs_a_name_only_when_two_tasks_are_active(self):
        old = submit(self.make_task(folder="2026-12-24-eski", ad="Eski"))
        old.update(durum="bitti")
        first = submit(self.make_task(folder="2026-12-25-bir", ad="Bir"))
        self.assertEqual(find(None).folder, first.folder)
        submit(self.make_task(folder="2026-12-25-iki", ad="İki"))
        with self.assertRaisesRegex(TaskError, "(?s)2026-12-25-bir.*2026-12-25-iki"):
            find(None)
        for name in ("Bir", "bir", "2026-12-25-bir"):
            self.assertEqual(find(name).folder, first.folder)

    def test_find_gives_the_last_task_when_none_is_active(self):
        for number, name in enumerate(("a", "b")):
            submit(self.make_task(folder="2026-12-2%d-%s" % (number, name), ad=name)).update(durum="bitti",
                                                                                            queued_at=number)
        self.assertEqual(find(None).name, "2026-12-21-b")

    def test_find_without_tasks_or_with_a_wrong_name(self):
        with self.assertRaisesRegex(TaskError, "görev yok"):
            find(None)
        submit(self.make_task())
        with self.assertRaisesRegex(TaskError, "olmayan"):
            find("olmayan")

    def test_same_name_twice_gives_the_active_one(self):
        submit(self.make_task(folder="2026-12-24-deneme")).update(durum="bitti")
        new = submit(self.make_task(folder="2026-12-25-deneme"))
        self.assertEqual(find("deneme").folder, new.folder)

    def test_next_queued_is_the_oldest(self):
        self.assertIsNone(next_queued())
        late = submit(self.make_task(folder="2026-12-24-a"))
        early = submit(self.make_task(folder="2026-12-25-b"))
        late.update(queued_at=20.0)
        early.update(queued_at=10.0)
        self.assertEqual(next_queued().folder, early.folder)
        early.update(durum="calisiyor")
        self.assertEqual(next_queued().folder, late.folder)

    def test_a_broken_folder_does_not_hide_the_others(self):
        os.makedirs(os.path.join(self.root, "2026-12-20-bozuk"))
        self.write(os.path.join(self.root, "2026-12-20-bozuk", "durum.json"), "{")
        self.make_task(folder="2026-12-21-hazir")  # not submitted: no state file
        good = submit(self.make_task(folder="2026-12-25-iyi"))
        self.assertEqual([task.folder for task in all_tasks()], [good.folder])


if __name__ == "__main__":
    unittest.main()
