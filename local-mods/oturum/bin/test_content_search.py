import calendar
import concurrent.futures
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import content_search as cs  # noqa: E402


def write(path, text, mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def jsonl(*records):
    # Claude Code writes Turkish letters as raw UTF-8, not as \u escapes.
    return "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n"


def say(content, ts="2026-12-01T10:00:00Z", **extra):
    record = {"type": "user", "timestamp": ts, "message": {"role": "user", "content": content}}
    record.update(extra)
    return record


def answer(*blocks, ts="2026-12-01T10:01:00Z"):
    return {"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": list(blocks)}}


def org(uuid):
    return {"type": "attachment", "attachment": {"type": "credential_org", "organizationUuid": uuid}}


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.realpath(self.tmp.name)

    def file(self, name, text, mtime=None):
        path = os.path.join(self.root, name)
        write(path, text, mtime)
        return path


class QueryTests(unittest.TestCase):
    def test_fold_joins_the_four_i_letters(self):
        self.assertEqual(cs.fold("İNDEX Işık ılık ŞEMA"), "index işik ilik şema")

    def test_parse_query_cleans_words(self):
        self.assertEqual(
            cs.parse_query('a "kart" AKIŞ\\ x1 bb kart cc dd ee'),
            ["kart", "akiş", "x1", "bb", "cc", "dd"],
        )

    def test_parse_query_without_words_raises(self):
        with self.assertRaises(ValueError) as caught:
            cs.parse_query(' a " \\ ')
        self.assertEqual(str(caught.exception), cs.EMPTY_QUERY)

    def test_word_regex_finds_every_case_form(self):
        rx = cs.word_regex(cs.fold("ŞEMA"))
        for text in ("şema", "Şema", "ŞEMA"):
            self.assertTrue(rx.search(text.encode()), text)
        rx = cs.word_regex("index")
        for text in ("index", "INDEX", "İndex", "ındex"):
            self.assertTrue(rx.search(text.encode()), text)
        self.assertIsNone(rx.search("indeks".encode()))
        self.assertTrue(cs.word_regex("a.b").search(b"A.B"))
        self.assertIsNone(cs.word_regex("a.b").search(b"axb"))


class RecordTests(unittest.TestCase):
    def test_record_texts_reads_prompts_text_and_tool_calls(self):
        self.assertEqual(cs.record_texts(say("kart")), ["kart"])
        self.assertEqual(cs.record_texts(say([{"type": "text", "text": "kart"}])), ["kart"])
        record = answer(
            {"type": "text", "text": "Tamam"},
            {"type": "tool_use", "name": "Bash", "input": {"command": "ls şema"}},
        )
        self.assertEqual(cs.record_texts(record), ["Tamam", "ls şema"])
        nested = answer({"type": "tool_use", "name": "Edit", "input": {
            "file_path": "/a.py", "edits": [{"old": "x\ny", "n": 2}], "flag": True}})
        self.assertEqual(cs.record_texts(nested), ["/a.py x\ny"])
        self.assertEqual(cs.record_time(say("x", "2026-12-01T10:00:00.123Z")), calendar.timegm((2026, 12, 1, 10, 0, 0)))
        self.assertIsNone(cs.record_time({"timestamp": "dün"}))

    def test_record_texts_skips_the_rest(self):
        skipped = [
            say([{"type": "tool_result", "tool_use_id": "x", "content": "kart"}]),
            answer({"type": "thinking", "thinking": "kart"}),
            {"type": "attachment", "attachment": {"type": "hook_success", "content": "kart"}},
            say("kart", isMeta=True),
            say("<command-name>/oturum</command-name> kart"),
            say("<local-command-stdout>kart</local-command-stdout>"),
            say([{"type": "text", "text": "<command-message>kart</command-message>"}]),
            {"type": "custom-title", "customTitle": "kart"},
            "kart",
        ]
        for record in skipped:
            self.assertEqual(cs.record_texts(record), [], record)

    def test_excerpt_is_one_line_and_at_most_160(self):
        text = "x " * 200 + "Kart\nakışı" + " y" * 200
        out = cs.excerpt(text, "kart")
        self.assertLessEqual(len(out), 160)
        self.assertIn("Kart akışı", out)
        self.assertTrue(out.startswith("…"))
        self.assertTrue(out.endswith("…"))
        self.assertEqual(cs.excerpt("kısa\n  metin", "kisa"), "kısa metin")


class TranscriptTests(Temp):
    def test_matches_newest_time_excerpt_and_meta(self):
        path = self.file("t.jsonl", jsonl(
            {"type": "user", "cwd": "/w/start"},
            org("aaaaaaaa-1111"),
            say("kart akışı ilk", "2026-12-01T10:00:00Z"),
            org("bbbbbbbb-2222"),
            answer({"type": "text", "text": "Kart AKIŞI ikinci"}, ts="2026-12-01T11:00:00Z"),
            say([{"type": "tool_result", "tool_use_id": "x", "content": "kart akışı"}], "2026-12-01T12:00:00Z"),
            {"type": "custom-title", "customTitle": "Kartlar"},
            {"type": "user", "cwd": "/w/start/sub"},
        ))
        hit = cs.scan_transcript_file(path, cs.parse_query("kart akışı"))
        self.assertEqual(hit["matches"], 2)
        self.assertEqual(hit["lastMatch"], calendar.timegm((2026, 12, 1, 11, 0, 0)))
        self.assertEqual(hit["excerpt"], "Kart AKIŞI ikinci")
        self.assertEqual(hit["orgId"], "bbbbbbbb-2222")
        self.assertEqual(hit["title"], "Kartlar")
        self.assertEqual(hit["cwd"], "/w/start/sub")
        self.assertEqual(hit["startCwd"], "/w/start")

    def test_account_is_the_last_one_before_the_newest_match(self):
        path = self.file("t.jsonl", jsonl(org("aaaaaaaa-1111"), say("kart"), org("bbbbbbbb-2222")))
        self.assertEqual(cs.scan_transcript_file(path, ["kart"])["orgId"], "aaaaaaaa-1111")
        path = self.file("u.jsonl", jsonl(say("kart"), org("cccccccc-3333")))
        self.assertEqual(cs.scan_transcript_file(path, ["kart"])["orgId"], "cccccccc-3333")

    def test_every_word_must_be_in_one_record(self):
        path = self.file("t.jsonl", jsonl(say("kart"), answer({"type": "text", "text": "akış"})))
        self.assertIsNone(cs.scan_transcript_file(path, cs.parse_query("kart akış")))

    def test_bot_empty_missing_and_half_written_files(self):
        bot = self.file("bot.jsonl", jsonl({"type": "user", "entrypoint": "sdk-py"}, say("kart")))
        self.assertIsNone(cs.scan_transcript_file(bot, ["kart"]))
        empty = self.file("empty.jsonl", "")
        self.assertIsNone(cs.scan_transcript_file(empty, ["kart"]))
        missing = os.path.join(self.root, "no.jsonl")
        self.assertEqual(cs.scan_transcript_file(missing, ["kart"]), {"unreadable": True})
        half = self.file("half.jsonl", jsonl(say("kart bir")) + '{"type": "user", "message": {"content": "kart iki')
        hit = cs.scan_transcript_file(half, ["kart"])
        self.assertEqual(hit["matches"], 1)
        self.assertEqual(hit["excerpt"], "kart bir")

    def test_a_long_line_with_many_matches_is_read_once(self):
        big = say([{"type": "tool_result", "tool_use_id": "x", "content": "kart " * 60000}])
        path = self.file("t.jsonl", jsonl(big, say("kart sonra")))
        searches = []
        real = cs.word_regex

        class Counting:
            def __init__(self, rx):
                self.rx = rx

            def search(self, *args):
                searches.append(args[1:])
                return self.rx.search(*args)

        with mock.patch.object(cs, "word_regex", lambda word: Counting(real(word))):
            hit = cs.scan_transcript_file(path, ["kart"])
        # One search per line and one that finds nothing more: no search inside a line.
        self.assertEqual(len(searches), 3)
        self.assertEqual(hit["matches"], 1)
        self.assertEqual(hit["excerpt"], "kart sonra")

    def test_scan_many_in_processes_keeps_the_order(self):
        paths = [
            self.file("a.jsonl", jsonl(say("kart a"))),
            self.file("b.jsonl", jsonl(say("yok"))),
            self.file("c.jsonl", jsonl(say("kart c"))),
        ]
        serial = cs.scan_many(paths, ["kart"], workers=1)
        self.assertEqual([hit and hit["excerpt"] for hit in serial], ["kart a", None, "kart c"])
        pooled = []

        class Pool(concurrent.futures.ProcessPoolExecutor):
            def map(self, *args, **kwargs):
                results = list(super().map(*args, **kwargs))
                pooled.append(len(results))
                return iter(results)

        with mock.patch.object(cs.concurrent.futures, "ProcessPoolExecutor", Pool):
            self.assertEqual(cs.scan_many(paths, ["kart"], workers=2), serial)
        # The pool gave every result: the serial fallback did not run.
        self.assertEqual(pooled, [3])

    def test_scan_many_starts_its_processes_without_a_fork(self):
        # The SSH threads of a search run at this time: a fork of a process with threads can lock.
        paths = [self.file("a.jsonl", jsonl(say("kart a"))), self.file("b.jsonl", jsonl(say("kart b")))]
        with mock.patch.object(cs.concurrent.futures, "ProcessPoolExecutor", side_effect=OSError) as pool:
            cs.scan_many(paths, ["kart"], workers=2)
        self.assertEqual(pool.call_args[1]["mp_context"].get_start_method(), "spawn")

    def test_transcript_meta_and_first_cwd(self):
        path = self.file("t.jsonl", jsonl(
            {"type": "user", "cwd": "/w/a"}, {"aiTitle": "Başlık"}, org("aaaaaaaa-1111"), {"cwd": "/w/b"},
        ))
        self.assertEqual(
            cs.transcript_meta(path),
            {"bot": False, "title": "Başlık", "cwd": "/w/b", "startCwd": "/w/a", "orgId": "aaaaaaaa-1111"},
        )
        self.assertEqual(cs.first_cwd(path), "/w/a")
        bot = self.file("bot.jsonl", jsonl({"entrypoint": "sdk-ts"}))
        self.assertTrue(cs.transcript_meta(bot)["bot"])
        self.assertIsNone(cs.transcript_meta(os.path.join(self.root, "no.jsonl")))


class TextFileTests(Temp):
    def test_scan_text_file_counts_lines_with_every_word(self):
        path = self.file("n.md", "# Devir\n- Kart akışı karar\n- kart\n- akış kart tekrar\n", 1700000000)
        self.assertEqual(
            cs.scan_text_file(path, cs.parse_query("kart akış")),
            {"matches": 2, "lastMatch": 1700000000, "excerpt": "- Kart akışı karar"},
        )
        self.assertIsNone(cs.scan_text_file(path, ["yok"]))
        self.assertEqual(cs.scan_text_file(os.path.join(self.root, "no.md"), ["xx"]), {"unreadable": True})

    def test_memory_title(self):
        named = self.file("m/kart.md", "---\nname: kart-notu\ndescription: x\n---\nbody\n")
        plain = self.file("m/düz.md", "body\n")
        self.assertEqual(cs.memory_title(named), "kart-notu")
        self.assertEqual(cs.memory_title(plain), "düz")

    def test_find_notes_walks_claude_folders(self):
        home = os.path.join(self.root, "home")
        cfg = os.path.join(home, ".claude")
        keep = {
            os.path.join(home, "p", ".claude", "k-handoff-s1.md"): "not",
            os.path.join(home, "p", ".claude", "k-handoff-s1.detay.md"): "detay",
            os.path.join(home, "a", "b", "c", "d", "e", ".claude", "handoff-s7.md"): "not",
            os.path.join(cfg, "handoff-archive", "x", "y-handoff-s4.md"): "not",
            os.path.join(self.root, "srv", ".claude", "k-handoff-s8.md"): "not",
        }
        drop = [
            os.path.join(home, "p", "node_modules", "q", ".claude", "k-handoff-s2.md"),
            os.path.join(home, "a", "b", "c", "d", "e", "f", ".claude", "k-handoff-s3.md"),
            os.path.join(cfg, "projects", "-p", ".claude", "k-handoff-s5.md"),
            os.path.join(home, "q", "notes", "k-handoff-s6.md"),
            os.path.join(cfg, "handoff-dumps", "k-handoff-s1.transcript.md"),
            os.path.join(home, "p", ".claude", "plan.md"),
        ]
        for path in list(keep) + drop:
            write(path, "x")
        found = cs.find_notes([home], cfg, [os.path.join(self.root, "srv", ".claude")])
        self.assertEqual({path: kind for kind, path, _ in found}, keep)
        self.assertEqual(sorted(sid for _, _, sid in found), ["s1", "s1", "s4", "s7", "s8"])

    def test_a_session_name_that_holds_handoff_does_not_change_the_session_id(self):
        home = os.path.join(self.root, "home")
        folder = os.path.join(home, "p", ".claude")
        for name in ("x-handoff-summary-handoff-s1.md", "x-handoff-summary-handoff-s1.detay.md"):
            write(os.path.join(folder, name), "x")
        found = cs.find_notes([home], os.path.join(home, ".claude"))
        self.assertEqual([(kind, sid) for kind, _, sid in found], [("detay", "s1"), ("not", "s1")])
        dump = self.file("cfg/handoff-dumps/x-handoff-summary-handoff-s1.transcript.md", "x")
        self.assertEqual(cs.find_dumps(os.path.join(self.root, "cfg")), {"s1": [dump]})

    def test_find_notes_survives_locked_folders_and_link_loops(self):
        home = os.path.join(self.root, "home")
        write(os.path.join(home, "p", ".claude", "k-handoff-s1.md"), "x")
        locked = os.path.join(home, "locked")
        os.makedirs(locked)
        os.symlink(home, os.path.join(home, "p", "loop"))
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o700)
        found = cs.find_notes([home], os.path.join(self.root, "cfg"))
        self.assertEqual([sid for _, _, sid in found], ["s1"])

    def test_find_dumps(self):
        cfg = os.path.join(self.root, "cfg")
        dump = self.file("cfg/handoff-dumps/k-handoff-s1.transcript.md", "x")
        self.file("cfg/handoff-dumps/notes.md", "x")
        self.assertEqual(cs.find_dumps(cfg), {"s1": [dump]})
        self.assertEqual(cs.find_dumps(os.path.join(self.root, "none")), {})


if __name__ == "__main__":
    unittest.main()
