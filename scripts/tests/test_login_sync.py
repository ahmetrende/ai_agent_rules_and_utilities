"""Tests of scripts/login_sync.py. Every test works in a temporary folder."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import login_sync as ls  # noqa: E402

ACC = "aaaaaaaa-0000-4000-8000-000000000001"
A = "aaaaaaaa-0000-4000-8000-00000000000a"
B = "bbbbbbbb-0000-4000-8000-00000000000b"
OTHER = "cccccccc-0000-4000-8000-00000000000c"
NOW = 1_800_000_000_000
HOUR = 3_600_000
DAY = 24 * HOUR


def org_line(old, new):
    return f"2026-01-01 00:00:00 [info] [LocalSessionManager] Org changed from {old} to {new}, reinitializing sessions\n"


def init_line(org, account=ACC):
    return ("2026-01-01 00:00:00 [info] [LocalSessionManager] Initialization succeeded — "
            f"accountId={account}, orgId={org}, existingSessions=3\n")


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.base = os.path.join(tmp.name, "sessions")
        self.logs = os.path.join(tmp.name, "logs")
        self.home = os.path.join(tmp.name, "home")
        for org in (A, B):
            os.makedirs(os.path.join(self.base, ACC, org))
        os.makedirs(self.logs)
        os.makedirs(self.home)
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"account": ACC, "orgs": [A, B], "days": 7}, f)
        self.count = 0
        self.notes = []
        self.show(A)

    def show(self, org):
        """The app switches to a login."""
        with open(os.path.join(self.logs, "main.log"), "a") as f:
            f.write(org_line(B if org == A else A, org) + init_line(org))

    def file(self, org, sid):
        return os.path.join(self.base, ACC, org, sid + ".json")

    def put(self, org, title="Work", chat="chat-1", ago=HOUR, **more):
        self.count += 1
        sid = more.pop("sid", f"local_00000000-0000-4000-8000-{self.count:012d}")
        rec = {
            "sessionId": sid, "recordKind": "ccd", "cliSessionId": chat, "cwd": "/w", "originCwd": "/w",
            "createdAt": NOW - 30 * DAY, "lastActivityAt": NOW - ago, "model": "m", "effort": "high",
            "isArchived": False, "title": title, "titleSource": "auto", "permissionMode": "default",
            "completedTurns": 1, "lastAssistantUuid": "u-" + str(chat), "enabledMcpTools": {"x": True},
            "remoteMcpServersConfig": [{"name": org}], "alwaysAllowedReasons": [], "sessionPermissionUpdates": [],
        }
        rec.update(more)
        rec = {k: v for k, v in rec.items() if v is not None}
        with open(self.file(org, sid), "w") as f:
            json.dump(rec, f)
        return sid

    def edit(self, org, sid, **more):
        rec = self.get(org, sid)
        rec.update(more)
        rec = {k: v for k, v in rec.items() if v is not None}
        with open(self.file(org, sid), "w") as f:
            json.dump(rec, f)

    def get(self, org, sid):
        with open(self.file(org, sid)) as f:
            return json.load(f)

    def ids(self, org):
        return sorted(n[:-5] for n in os.listdir(os.path.join(self.base, ACC, org)) if n.startswith("local_"))

    def sync(self, **kw):
        kw.setdefault("now", lambda: NOW)
        return ls.Sync(self.home, self.base, self.logs, notify=self.notes.append, **kw)

    def kinds(self, actions):
        return sorted(a["kind"] for a in actions)


class LiveLogin(Case):
    def test_last_switch_wins(self):
        self.show(B)
        self.assertEqual(self.sync().live(), B)

    def test_older_log_is_read_when_the_new_one_has_no_line(self):
        os.rename(os.path.join(self.logs, "main.log"), os.path.join(self.logs, "main1.log"))
        with open(os.path.join(self.logs, "main.log"), "w") as f:
            f.write("nothing here\n")
        self.assertEqual(self.sync().live(), A)

    def test_no_line_means_unknown_and_nothing_is_written(self):
        os.remove(os.path.join(self.logs, "main.log"))
        self.put(A)
        s = self.sync()
        self.assertIsNone(s.live())
        self.assertEqual(s.step(), [])
        self.assertEqual(self.ids(B), [])

    def test_other_login_waits_and_goes_on_later(self):
        self.put(A)
        self.show(OTHER)
        s = self.sync()
        self.assertEqual(s.step(), [])
        self.assertEqual(self.ids(B), [])
        self.show(A)
        s.step()
        self.assertEqual(len(self.ids(B)), 1)

    def test_same_org_of_another_account_is_not_ours(self):
        with open(os.path.join(self.logs, "main.log"), "a") as f:
            f.write(init_line(A, account=OTHER))
        self.assertIsNone(self.sync().live())

    def test_new_lines_and_a_rotated_log_are_followed(self):
        s = self.sync()
        self.assertEqual(s.live(), A)
        self.show(B)
        self.assertEqual(s.live(), B)
        os.rename(os.path.join(self.logs, "main.log"), os.path.join(self.logs, "main1.log"))
        self.assertEqual(s.live(), B)
        self.show(A)
        self.assertEqual(s.live(), A)


class Pairing(Case):
    def test_missing_twin_is_made_with_its_own_id(self):
        sid = self.put(A, sshConfig={"sshHost": "h"}, sshRemoteTranscriptPath="/t", sshRemoteProcessId="p1",
                       sshReattach={"processId": "p1"}, spawnedFrom={"sessionId": "x"}, postTurnSummary={"a": 1})
        self.sync().step()
        (twin,) = self.ids(B)
        rec = self.get(B, twin)
        self.assertNotEqual(twin, sid)
        self.assertEqual(rec["sessionId"], twin)
        self.assertEqual(rec["cliSessionId"], "chat-1")
        self.assertEqual(rec["sshRemoteTranscriptPath"], "/t")
        self.assertEqual(rec["sshRemoteProcessId"], "p1")
        self.assertEqual(rec["remoteMcpServersConfig"], [])
        self.assertEqual(rec["enabledMcpTools"], {})
        for gone in ("sshReattach", "spawnedFrom", "postTurnSummary"):
            self.assertNotIn(gone, rec)
        self.assertEqual(os.stat(self.file(B, twin)).st_mode & 0o777, 0o600)

    def test_second_step_makes_no_second_twin(self):
        self.put(A)
        self.sync().step()
        self.sync().step()
        self.assertEqual(len(self.ids(B)), 1)

    def test_same_name_same_host_gets_the_newer_chat(self):
        self.put(A, chat="new", cwd="/new", worktreePath=None, ago=HOUR)
        twin = self.put(B, chat="old", cwd="/old", worktreePath="/old/wt", ago=5 * HOUR, error="e",
                        clearHistory={"x": 1}, isStarred=True)
        self.sync().step()
        rec = self.get(B, twin)
        self.assertEqual(self.ids(B), [twin])
        self.assertEqual((rec["cliSessionId"], rec["cwd"]), ("new", "/new"))
        self.assertNotIn("worktreePath", rec)
        self.assertNotIn("error", rec)
        self.assertNotIn("clearHistory", rec)
        self.assertTrue(rec["isStarred"])
        self.assertEqual(rec["remoteMcpServersConfig"], [{"name": B}])

    def test_newer_twin_is_never_overwritten(self):
        sid = self.put(A, chat="old", ago=5 * HOUR)
        twin = self.put(B, chat="new", ago=HOUR)
        s = self.sync()
        self.assertEqual(self.kinds(s.step()), ["wait"])
        self.assertEqual(self.get(B, twin)["cliSessionId"], "new")
        self.show(B)
        self.sync().step()
        self.assertEqual(self.get(A, sid)["cliSessionId"], "new")

    def test_same_name_on_another_host_is_another_session(self):
        self.put(A)
        self.put(B, chat="other", sshConfig={"sshHost": "h"})
        self.sync().step()
        self.assertEqual(len(self.ids(B)), 2)

    def test_same_chat_beats_the_name(self):
        self.put(A, title="New name", chat="c")
        twin = self.put(B, title="Old name", chat="c", ago=2 * HOUR)
        self.sync().step()
        self.assertEqual(self.ids(B), [twin])
        self.assertEqual(self.get(B, twin)["title"], "New name")

    def test_ambiguous_names_are_left_alone(self):
        self.put(A)
        self.put(B, chat="x")
        self.put(B, chat="y")
        self.assertEqual(self.kinds(self.sync().step()), ["skip"])
        self.assertEqual(len(self.ids(B)), 2)
        self.put(A, title="Two", chat="p")
        self.put(A, title="Two", chat="q")
        self.assertEqual(self.kinds(self.sync().step()), ["skip"] * 3)

    def test_old_archived_unstarted_and_side_sessions_are_not_paired(self):
        self.put(A, title="old", ago=8 * DAY)
        self.put(A, title="archived", isArchived=True)
        self.put(A, title="unstarted", chat=None)
        self.put(A, title="kind", recordKind=None)
        self.put(A, title="btw", spawnedFrom={"btw": True})
        self.assertEqual(self.sync().step(), [])
        self.assertEqual(self.ids(B), [])

    def test_a_newer_archived_twin_is_not_brought_back(self):
        self.put(A, ago=2 * DAY)
        self.put(B, chat="y", isArchived=True, ago=HOUR)
        self.assertEqual(self.kinds(self.sync().step()), ["skip"])
        self.assertEqual(len(self.ids(B)), 1)

    def test_an_older_archived_name_does_not_stop_a_new_twin(self):
        self.put(A)
        self.put(B, chat="y", isArchived=True, ago=20 * DAY)
        self.sync().step()
        self.assertEqual(len(self.ids(B)), 2)

    def test_a_twin_that_was_deleted_is_not_made_again(self):
        self.put(A)
        self.sync().step()
        os.remove(self.file(B, self.ids(B)[0]))
        self.sync().step()
        self.assertEqual(self.ids(B), [])

    def test_a_record_of_an_unknown_shape_is_not_used(self):
        self.put(A, lastActivityAt="yesterday")
        self.put(A, title="Two", cwd=None)
        with open(self.file(A, "local_00000000-0000-4000-8000-999999999999"), "w") as f:
            f.write("{broken")
        self.assertEqual(self.sync().step(), [])
        self.assertEqual(self.ids(B), [])


class Following(Case):
    def pair(self, **more):
        a = self.put(A, **more)
        self.sync().step()
        return a, self.ids(B)[0]

    def test_a_new_chat_after_clear_reaches_the_twin(self):
        a, b = self.pair()
        self.edit(A, a, cliSessionId="chat-2", lastActivityAt=NOW - 10)
        self.sync().step()
        self.assertEqual(self.get(B, b)["cliSessionId"], "chat-2")

    def test_the_way_back(self):
        a, b = self.pair(sshConfig={"sshHost": "h"}, sshRemoteProcessId="pa", sshReattach={"processId": "pa", "midTurn": False})
        self.show(B)
        self.edit(B, b, completedTurns=2, lastAssistantUuid="u2", lastActivityAt=NOW - 5, sshRemoteProcessId="pb",
                  sshReattach={"processId": "pb"})
        self.sync().step()
        rec = self.get(A, a)
        self.assertEqual((rec["completedTurns"], rec["lastAssistantUuid"], rec["sshRemoteProcessId"]), (2, "u2", "pb"))
        self.assertNotIn("sshReattach", rec)

    def test_a_visit_without_a_turn_keeps_the_running_process(self):
        a, _ = self.pair(sshConfig={"sshHost": "h"}, sshRemoteProcessId="pa", sshReattach={"processId": "pa", "midTurn": True})
        self.show(B)
        self.sync().step()
        self.assertEqual(self.get(A, a)["sshReattach"], {"processId": "pa", "midTurn": True})

    def test_progress_without_a_process_id_still_drops_the_old_handle(self):
        a, b = self.pair(sshConfig={"sshHost": "h"}, sshRemoteProcessId="pa", sshReattach={"processId": "pa"})
        self.show(B)
        self.edit(B, b, completedTurns=2, lastAssistantUuid="u2", lastActivityAt=NOW - 5, sshRemoteProcessId=None)
        self.sync().step()
        self.assertNotIn("sshReattach", self.get(A, a))
        self.assertEqual(self.get(A, a)["sshRemoteProcessId"], "pa")

    def test_the_login_on_screen_is_never_written(self):
        a, b = self.pair()
        self.show(B)
        before = self.get(B, b)
        self.edit(A, a, cliSessionId="late", lastActivityAt=NOW)
        self.sync().step()
        self.assertEqual(self.get(B, b), before)

    def test_a_switch_between_plan_and_write_stops_the_write(self):
        self.put(A)
        s = self.sync()
        real = s.plan

        def plan(live):
            actions = real(live)
            self.show(B)
            return actions
        s.plan = plan
        s.step()
        self.assertEqual(self.ids(B), [])

    def test_archive_and_unarchive_follow(self):
        a, b = self.pair()
        self.edit(A, a, isArchived=True, archiveSetAtMs=NOW)
        self.sync().step()
        self.assertTrue(self.get(B, b)["isArchived"])
        index = os.path.join(self.base, ACC, B, "archived-sessions.idx")
        with open(index, "w") as f:
            json.dump({"v": 1, "archived": [b, "local_x"]}, f)
        self.edit(A, a, isArchived=False)
        self.sync().step()
        self.assertFalse(self.get(B, b)["isArchived"])
        with open(index) as f:
            self.assertEqual(json.load(f), {"v": 1, "archived": ["local_x"]})

    def test_small_progress_waits_but_a_new_chat_does_not(self):
        clock = [NOW]
        a, b = self.pair()
        s = self.sync(now=lambda: clock[0])
        self.edit(A, a, completedTurns=2, lastAssistantUuid="u2", lastActivityAt=NOW)
        s.step()
        self.assertEqual(self.get(B, b)["completedTurns"], 2)
        clock[0] += 5000
        self.edit(A, a, completedTurns=3, lastAssistantUuid="u3", lastActivityAt=clock[0])
        s.step()
        self.assertEqual(self.get(B, b)["completedTurns"], 2)
        self.edit(A, a, cliSessionId="fresh", lastActivityAt=clock[0])
        s.step()
        self.assertEqual(self.get(B, b)["cliSessionId"], "fresh")

    def test_nothing_changed_writes_nothing(self):
        _, b = self.pair()
        before = os.stat(self.file(B, b)).st_mtime_ns, os.stat(self.file(B, b)).st_ino
        self.sync().step()
        self.assertEqual((os.stat(self.file(B, b)).st_mtime_ns, os.stat(self.file(B, b)).st_ino), before)

    def test_after_a_switch_it_waits_and_names_the_running_turns(self):
        clock = [NOW]
        self.pair(title="Busy", sshConfig={"sshHost": "h"}, sshRemoteProcessId="pa",
                  sshReattach={"processId": "pa", "midTurn": True})
        s = self.sync(now=lambda: clock[0])
        s.step()
        self.show(B)
        self.put(B, title="Only B", chat="b")
        self.assertEqual(s.step(), [])
        clock[0] += ls.SETTLE_MS
        s.step()
        self.assertEqual(len(self.ids(A)), 2)
        self.assertEqual(len(self.notes), 1)
        self.assertIn("Busy", self.notes[0])


class Safety(Case):
    def test_dry_run_writes_nothing(self):
        self.put(A)
        s = self.sync()
        self.assertEqual(self.kinds(s.plan(A)), ["create"])
        self.assertEqual(self.ids(B), [])
        self.assertFalse(os.path.exists(os.path.join(self.home, "state.json")))

    def test_backup_keeps_the_first_version_and_restore_brings_it_back(self):
        a = self.put(A, chat="new")
        twin = self.put(B, chat="old", ago=5 * HOUR)
        self.put(A, title="Alone", chat="z")
        self.sync().step()
        self.edit(A, a, cliSessionId="newer", lastActivityAt=NOW)
        self.sync().step()
        self.assertEqual(self.get(B, twin)["cliSessionId"], "newer")
        done, left = self.sync().restore()
        self.assertEqual((done, left), (2, 0))
        self.assertEqual(self.ids(B), [twin])
        self.assertEqual(self.get(B, twin)["cliSessionId"], "old")
        self.assertFalse(os.path.exists(os.path.join(self.home, "state.json")))

    def test_restore_leaves_the_login_on_screen(self):
        self.put(A, chat="new")
        twin = self.put(B, chat="old", ago=5 * HOUR)
        self.sync().step()
        self.show(B)
        self.assertEqual(self.sync().restore(), (0, 1))
        self.assertEqual(self.get(B, twin)["cliSessionId"], "new")

    def test_config_must_name_two_logins(self):
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"account": ACC, "orgs": [A]}, f)
        with self.assertRaises(ls.ConfigError):
            self.sync()

    def test_make_config_takes_the_two_logins_with_sessions(self):
        self.put(A)
        self.put(B)
        os.makedirs(os.path.join(self.base, ACC, OTHER))
        self.assertEqual(ls.make_config(self.base), {"account": ACC, "orgs": [A, B], "days": 7})
        self.put(A)
        os.makedirs(os.path.join(self.base, OTHER, A))
        with open(os.path.join(self.base, OTHER, A, "local_1.json"), "w") as f:
            f.write("{}")
        with self.assertRaises(ls.ConfigError):
            ls.make_config(self.base)

    def test_an_unreadable_state_file_stops_instead_of_pairing_again(self):
        self.put(A)
        with open(os.path.join(self.home, "state.json"), "w") as f:
            f.write("{broken")
        with self.assertRaises(ls.ConfigError):
            self.sync()


if __name__ == "__main__":
    unittest.main()
