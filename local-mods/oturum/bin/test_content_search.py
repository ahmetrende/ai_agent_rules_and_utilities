import calendar
import json
import os
import sys
import tempfile
import unittest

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
        self.assertEqual(cs.record_texts(record), ["Tamam", '{"command": "ls şema"}'])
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

    def test_scan_many_in_processes_keeps_the_order(self):
        paths = [
            self.file("a.jsonl", jsonl(say("kart a"))),
            self.file("b.jsonl", jsonl(say("yok"))),
            self.file("c.jsonl", jsonl(say("kart c"))),
        ]
        serial = cs.scan_many(paths, ["kart"], workers=1)
        self.assertEqual([hit and hit["excerpt"] for hit in serial], ["kart a", None, "kart c"])
        self.assertEqual(cs.scan_many(paths, ["kart"], workers=2), serial)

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


if __name__ == "__main__":
    unittest.main()
