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


if __name__ == "__main__":
    unittest.main()
