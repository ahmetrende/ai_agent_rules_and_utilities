# /oturum içerik araması: uygulama planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** /oturum paneline ve `/oturum ara <sorgu>` komutuna transcript, devir notu ve memory içinde makineler arası arama eklemek.

**Architecture:** Yeni `bin/content_search.py` modülü dosyalarda eşleşme bulur (sorgu, katlama, kayıt seçimi, dosya tarama, not bulma). `bin/sessions.py` eşleşmeleri oturumlara bağlar, makineleri SSH ile paralel sorgular, sonuçları birleştirir ve JSON veya Markdown yazar. Mod (`hooks/register.tsx`) script'i `--all --search=<sorgu> --json` ile çalıştırır ve sonuçları panelde gösterir.

**Tech Stack:** Python 3 (yalnız standart kütüphane: mmap, re, concurrent.futures), TypeScript/TSX mod (`claude-code` engine API), `claude plugin test`, `python3 -m unittest`.

**Spec:** `docs/superpowers/specs/2026-12-07-notlarda-arama-design.md`

## Global Constraints

- Python yalnız standart kütüphane kullanır.
- Code, yorum ve isimler İngilizce. Kullanıcıya görünen metinler Türkçe ve spec'teki biçimde.
- Sabitler: panelde en çok 30 sonuç, komut metninde en çok 15 sonuç, alıntı en çok 160 karakter, en çok 6 sözcük, en az 2 harf.
- Süreç sayısı `min(8, os.cpu_count())`. Panel bekleme sınırı 150000 ms. SSH bekleme sınırı 120 sn (mevcut `SSH_TIMEOUT`).
- Yeni state atom'u: `search`, shape `oturum-search-1`.
- İndeks, durum dosyası veya arka plan işi yok.
- Repo'ya kişisel bilgi yazılmaz: IP, kullanıcı adı, makine adı, ev klasörü yolu.
- Claude Code transcript'leri Türkçe karakterleri ham UTF-8 yazar. Test transcript'leri `json.dumps(..., ensure_ascii=False)` ile yazılır. `ensure_ascii=True` ile yazılan dosyada Türkçe sözcük bytes regex'ine takılmaz.
- Panel ve uzak makine sorguyu `--search=<sorgu>` biçiminde verir. Böylece `-` ile başlayan sorgu seçenek sanılmaz.
- Her commit'ten sonra push ve clone güncelleme yapılır (`local/repo-rules.md`). Komut: `git push -q origin HEAD:main`, sonra ana checkout'ta ve `local/machines.md` makinelerinde `git pull -q`.
- Python testleri `local-mods/oturum/bin` içinde çalışır: `cd local-mods/oturum/bin && python3 -m unittest <modül>`.

## Review Focus

1. Sorgu `-` ile başlar (örnek `-xy`). Kullanıcı aramanın çalışmasını bekler, argparse hatası beklemez. Test: Task 5, `test_search_empty_query_and_dash_query`.
2. Sorguda tek tırnak, `$` veya `;` var. Uzak makinede sözcük olduğu gibi aranmalı, shell komutu çalışmamalı. Test: Task 5, `test_fetch_remote_search_quotes_the_query`.
3. Oturum yazarken transcript'in son satırı yarım JSON. Arama çökmemeli, öteki satırlar sayılmalı. Test: Task 2, `test_bot_empty_missing_and_half_written_files`.
4. `$HOME` altında izni olmayan klasör veya symlink döngüsü var. Not araması durmamalı. Test: Task 3, `test_find_notes_survives_locked_folders_and_link_loops`.
5. Aynı oturumun notu hem `.claude` hem `handoff-archive` içinde. Satır tek kalmalı, prompt en yeni notu göstermeli. Test: Task 4, `test_archived_copy_of_a_note_keeps_one_row_and_the_newest_prompt`.

## Dosya yapısı

| Dosya | Görev |
|---|---|
| `local-mods/oturum/bin/content_search.py` (yeni) | Sorgu, katlama, bytes regex, kayıt seçimi, alıntı, transcript tarama, metin dosyası tarama, not ve döküm bulma, süreç havuzu |
| `local-mods/oturum/bin/test_content_search.py` (yeni) | Modül testleri |
| `local-mods/oturum/bin/sessions.py` | `search_local`, `run_remote` (ortak SSH), `fetch_remote_search`, `load_machines`, `search_all`, `finish_search`, `render_search_text`, `run_search`, `--search` seçeneği |
| `local-mods/oturum/bin/test_sessions.py` | Arama testleri |
| `local-mods/oturum/hooks/register.tsx` | `search` atom'u, `runSearch`, panel bölümü, `/oturum ara` |
| `local-mods/oturum/hooks/register.test.tsx` | Mod testleri |
| `local-mods/oturum/types/index.d.ts` | `OturumHit`, `OturumSearch`, `PluginState.oturum.search` |
| `docs/oturum_mod.md`, `local-mods/oturum/README.md` | Doküman |
| `scripts/install_hooks.sh` | `MOD_FILES`, `EXPECT_SESSIONS_PY`, `EXPECT_MOD_OTURUM` |

Spec'te arama `sessions.py` içinde anlatılır. Plan tarama kısmını ayrı modüle koyar, çünkü `sessions.py` 751 satırdır ve süreç havuzu işçisi ayrı modülde temiz pickle edilir. Komut arayüzü spec'teki gibi kalır.

---

### Task 1: Sorgu, katlama, kayıt seçimi ve alıntı

**Files:**
- Create: `local-mods/oturum/bin/content_search.py`
- Create: `local-mods/oturum/bin/test_content_search.py`

**Interfaces:**
- Consumes: yok.
- Produces:
  - `EMPTY_QUERY: str` = `"Sorgu boş: en az 2 harfli bir sözcük yaz."`
  - `fold(text: str) -> str`
  - `parse_query(text: str) -> list[str]` (katlanmış sözcükler, boşsa `ValueError(EMPTY_QUERY)`)
  - `word_regex(word: str) -> re.Pattern[bytes]`
  - `record_texts(record) -> list[str]`
  - `record_time(record: dict) -> int | None`
  - `excerpt(text: str, word: str, limit: int = 160) -> str`

- [ ] **Step 1: Testleri yaz**

`local-mods/oturum/bin/test_content_search.py`:

```python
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
```

- [ ] **Step 2: Testlerin fail ettiğini gör**

Run: `cd local-mods/oturum/bin && python3 -m unittest test_content_search -v`
Expected: FAIL, `ModuleNotFoundError: No module named 'content_search'`.

- [ ] **Step 3: Modülü yaz**

`local-mods/oturum/bin/content_search.py`:

```python
"""Content search in Claude transcripts, handoff notes and memory files.

This module finds matches in files. sessions.py links the matches to sessions and machines.
Python 3 standard library only.
"""

import calendar
import concurrent.futures
import json
import mmap
import os
import re
import time

MIN_WORD = 2
MAX_WORDS = 6
EXCERPT_CHARS = 160
EMPTY_QUERY = "Sorgu boş: en az 2 harfli bir sözcük yaz."

# A folded letter and the letters of the text it stands for.
VARIANTS = {"i": "iIıİ", "ş": "şŞ", "ç": "çÇ", "ö": "öÖ", "ü": "üÜ", "ğ": "ğĞ"}
# User records that are command output, not something the user typed.
COMMAND_PREFIXES = ("<command-name>", "<command-message>", "<local-command-")


def fold(text):
    """Lower case in which the four Turkish i letters are one letter: İ, I, ı and i become i."""
    return text.replace("İ", "i").replace("I", "i").replace("ı", "i").lower()


def parse_query(text):
    """The folded words of a query, at most MAX_WORDS. Quotes and backslashes are removed and
    words shorter than MIN_WORD are dropped. Raise ValueError(EMPTY_QUERY) when no word is left."""
    words = []
    for raw in (text or "").split():
        word = fold(raw.replace('"', "").replace("\\", ""))
        if len(word) >= MIN_WORD and word not in words:
            words.append(word)
    if not words:
        raise ValueError(EMPTY_QUERY)
    return words[:MAX_WORDS]


def word_regex(word):
    """A bytes regex that finds a folded word in UTF-8 text in any letter case."""
    parts = []
    for char in word:
        if char in VARIANTS:
            forms = list(VARIANTS[char])
        else:
            forms = sorted({char, char.upper()})
        encoded = [re.escape(form.encode("utf-8")) for form in forms]
        parts.append(encoded[0] if len(encoded) == 1 else b"(?:" + b"|".join(encoded) + b")")
    return re.compile(b"".join(parts))


def record_texts(record):
    """The texts of one transcript record that the search reads: what the user typed, the
    assistant's text and the input of its tool calls. Tool results, thinking, attachments,
    meta records and command output are not read."""
    if not isinstance(record, dict) or record.get("isMeta"):
        return []
    kind = record.get("type")
    if kind not in ("user", "assistant"):
        return []
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        if kind == "user" and content.lstrip().startswith(COMMAND_PREFIXES):
            return []
        return [content]
    texts = []
    if isinstance(content, list):
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                if kind == "user" and block["text"].lstrip().startswith(COMMAND_PREFIXES):
                    continue
                texts.append(block["text"])
            elif kind == "assistant" and block.get("type") == "tool_use":
                texts.append(json.dumps(block.get("input"), ensure_ascii=False))
    return texts


def record_time(record):
    """Epoch seconds of the record's timestamp (UTC), or None."""
    value = record.get("timestamp")
    if not isinstance(value, str):
        return None
    try:
        return calendar.timegm(time.strptime(value[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None


def excerpt(text, word, limit=EXCERPT_CHARS):
    """At most limit characters of text on one line, around the first place of word.
    fold() keeps the length of almost every letter, so the place in the folded text is the
    place in the text."""
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    at = max(0, fold(flat).find(word))
    start = max(0, min(at - limit // 3, len(flat) - limit))
    end = start + limit
    out = flat[start:end]
    if start > 0:
        out = "…" + out[1:]
    if end < len(flat):
        out = out[:-1] + "…"
    return out
```

- [ ] **Step 4: Testlerin geçtiğini gör**

Run: `cd local-mods/oturum/bin && python3 -m unittest test_content_search -v`
Expected: 7 test, OK.

- [ ] **Step 5: Commit**

```bash
git add local-mods/oturum/bin/content_search.py local-mods/oturum/bin/test_content_search.py
git commit -m "oturum: content search query, folding and record selection"
```

Sonra push ve clone güncelleme (Global Constraints).

---

### Task 2: Transcript tarama ve süreç havuzu

**Files:**
- Modify: `local-mods/oturum/bin/content_search.py`
- Modify: `local-mods/oturum/bin/test_content_search.py`

**Interfaces:**
- Consumes: Task 1 fonksiyonları.
- Produces:
  - `scan_transcript_file(path: str, words: list[str]) -> dict | None`. Eşleşme yoksa, bot oturumuysa veya dosya boşsa `None`. Okunamazsa `{"unreadable": True}`. Eşleşmede anahtarlar: `matches: int`, `lastMatch: int | None`, `excerpt: str`, `orgId: str | None` (en yeni eşleşme anındaki hesap), `title: str | None`, `cwd: str | None`, `startCwd: str | None`.
  - `transcript_meta(path: str) -> dict | None`: `{"bot", "title", "cwd", "startCwd", "orgId"}` (`orgId` son hesap). Okunamazsa `None`.
  - `first_cwd(path: str) -> str | None`
  - `scan_many(paths: list[str], words: list[str], workers: int | None = None) -> list[dict | None]` (sıra `paths` sırasıdır)

- [ ] **Step 1: Testleri ekle**

`test_content_search.py` içinde `if __name__` satırından önce:

```python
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
```

- [ ] **Step 2: Testlerin fail ettiğini gör**

Run: `cd local-mods/oturum/bin && python3 -m unittest test_content_search -v`
Expected: 6 yeni test `AttributeError: module 'content_search' has no attribute 'scan_transcript_file'` (veya `transcript_meta`, `scan_many`) ile fail eder.

- [ ] **Step 3: Kodu ekle**

`content_search.py` içinde `COMMAND_PREFIXES` satırının altına sabitleri ekle:

```python
TAIL_BYTES = 1 << 20
HEAD_BYTES = 65536
BOT_HEAD_LINES = 50
BOT_PREFIX = "sdk-"
MAX_WORKERS = 8

# The same patterns as in sessions.py.
CUSTOM_TITLE = re.compile(rb'"customTitle"\s*:\s*"((?:[^"\\]|\\.)*)"')
AI_TITLE = re.compile(rb'"aiTitle"\s*:\s*"((?:[^"\\]|\\.)*)"')
CWD = re.compile(rb'"cwd"\s*:\s*"((?:[^"\\]|\\.)*)"')
ORG = re.compile(rb'"credential_org"\s*,\s*"organizationUuid"\s*:\s*"([A-Za-z0-9-]{8,64})"')
ENTRYPOINT = re.compile(rb'"entrypoint"\s*:\s*"([^"\\]*)"')
# Records without searchable text. The raw line is checked before JSON decoding, so a large
# tool output is not decoded. Claude Code writes transcript JSON without spaces.
SKIP_MARKS = (b'"tool_result"', b'"type":"attachment"', b'"type":"api-request-blob"')
```

Dosyanın sonuna fonksiyonları ekle:

```python
def _decode(raw):
    """Decode the inside of a JSON string literal (bytes). Return None on failure."""
    try:
        value = json.loads(b'"' + raw + b'"')
    except ValueError:
        return None
    return value if isinstance(value, str) else None


def _last(pattern, data):
    last = None
    for found in pattern.finditer(data):
        last = found.group(1)
    return None if last is None else _decode(last)


def _is_bot(handle):
    """True when the first entrypoint in the first BOT_HEAD_LINES lines starts with BOT_PREFIX."""
    for number, line in enumerate(handle):
        if number >= BOT_HEAD_LINES:
            return False
        found = ENTRYPOINT.search(line)
        if found:
            return found.group(1).decode("utf-8", "replace").startswith(BOT_PREFIX)
    return False


def _meta(data):
    """Title, last cwd, first cwd and last account of a mapped transcript. Every record has a
    cwd, so the last one is read from the end of the file."""
    title = _last(CUSTOM_TITLE, data) or _last(AI_TITLE, data)
    cwd = _last(CWD, data[max(0, len(data) - TAIL_BYTES):]) or _last(CWD, data)
    first = CWD.search(data)
    orgs = ORG.findall(data)
    return {
        "title": title,
        "cwd": cwd,
        "startCwd": _decode(first.group(1)) if first else None,
        "orgId": orgs[-1].decode("ascii") if orgs else None,
    }


def _org_at(data, position):
    """The account of the last credential record before position, else the first one after it.
    A user can change the account in a session: this is the account of the moment of the match."""
    before = after = None
    for found in ORG.finditer(data):
        if found.start() < position:
            before = found.group(1)
        else:
            after = found.group(1)
            break
    value = before or after
    return value.decode("ascii") if value else None


def _scan(data, words):
    first = word_regex(words[0])
    others = [word_regex(word) for word in words[1:]]
    seen = set()
    count = 0
    best = None  # (time, line start, text)
    for found in first.finditer(data):
        start = data.rfind(b"\n", 0, found.start()) + 1
        if start in seen:
            continue
        seen.add(start)
        end = data.find(b"\n", found.end())
        line = data[start:] if end < 0 else data[start:end]
        if any(mark in line for mark in SKIP_MARKS) or not all(rx.search(line) for rx in others):
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        for text in record_texts(record):
            folded = fold(text)
            if all(word in folded for word in words):
                count += 1
                when = record_time(record) or 0
                if best is None or when >= best[0]:
                    best = (when, start, text)
                break
    if not count:
        return None
    when, start, text = best
    hit = _meta(data)
    hit.update(matches=count, lastMatch=when or None, excerpt=excerpt(text, words[0]), orgId=_org_at(data, start))
    return hit


def scan_transcript_file(path, words):
    """Search one transcript. A record matches when one of its texts holds every word.
    Return None for no match, a bot session or an empty file, and {"unreadable": True}
    when the file cannot be read."""
    try:
        with open(path, "rb") as handle:
            if _is_bot(handle) or os.fstat(handle.fileno()).st_size == 0:
                return None
            with mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
                return _scan(data, words)
    except (OSError, ValueError):
        return {"unreadable": True}


def transcript_meta(path):
    """{"bot", "title", "cwd", "startCwd", "orgId"} of a transcript, or None when it cannot be read."""
    empty = {"title": None, "cwd": None, "startCwd": None, "orgId": None}
    try:
        with open(path, "rb") as handle:
            if _is_bot(handle):
                return dict(empty, bot=True)
            if os.fstat(handle.fileno()).st_size == 0:
                return dict(empty, bot=False)
            with mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
                meta = _meta(data)
    except (OSError, ValueError):
        return None
    meta["bot"] = False
    return meta


def first_cwd(path):
    """The first cwd in the head of a transcript, or None."""
    try:
        with open(path, "rb") as handle:
            found = CWD.search(handle.read(HEAD_BYTES))
    except OSError:
        return None
    return _decode(found.group(1)) if found else None


def _job(job):
    return scan_transcript_file(*job)


def scan_many(paths, words, workers=None):
    """scan_transcript_file() for each path, in path order. Worker processes share the work.
    When the pool cannot start or breaks, this process does all of it."""
    jobs = [(path, words) for path in paths]
    count = workers if workers else min(MAX_WORKERS, os.cpu_count() or 1)
    if count > 1 and len(jobs) > 1:
        try:
            with concurrent.futures.ProcessPoolExecutor(max_workers=count) as pool:
                return list(pool.map(_job, jobs, chunksize=8))
        except Exception:
            pass
    return [_job(job) for job in jobs]
```

- [ ] **Step 4: Testlerin geçtiğini gör**

Run: `cd local-mods/oturum/bin && python3 -m unittest test_content_search -v`
Expected: 13 test, OK.

- [ ] **Step 5: Commit**

```bash
git add local-mods/oturum/bin/content_search.py local-mods/oturum/bin/test_content_search.py
git commit -m "oturum: content search in transcripts with a process pool"
```

Sonra push ve clone güncelleme.

---

### Task 3: Not, döküm ve memory dosyaları

**Files:**
- Modify: `local-mods/oturum/bin/content_search.py`
- Modify: `local-mods/oturum/bin/test_content_search.py`

**Interfaces:**
- Consumes: Task 1 `fold`, `excerpt`.
- Produces:
  - `scan_text_file(path: str, words: list[str]) -> dict | None`: `{"matches", "lastMatch" (mtime), "excerpt"}`, eşleşme yoksa `None`, okunamazsa `{"unreadable": True}`.
  - `memory_title(path: str) -> str`
  - `find_notes(roots: list[str], cfg: str, extra_dirs=()) -> list[tuple[str, str, str]]`: `(kind, path, session id)`, kind `"not"` veya `"detay"`, yola göre sıralı.
  - `find_dumps(cfg: str) -> dict[str, list[str]]`: oturum id → döküm yolları.

- [ ] **Step 1: Testleri ekle**

```python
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
```

- [ ] **Step 2: Testlerin fail ettiğini gör**

Run: `cd local-mods/oturum/bin && python3 -m unittest test_content_search -v`
Expected: 5 yeni test `AttributeError` ile fail eder.

- [ ] **Step 3: Kodu ekle**

Sabitler (`SKIP_MARKS` altına):

```python
NOTE_DEPTH = 6
SKIP_DIRS = frozenset({"node_modules", ".git", "Library", ".Trash", ".cache", ".npm", "worktrees"})
NOTE_NAME = re.compile(r"handoff-([^./]+?)(\.detay)?\.md$")
DUMP_NAME = re.compile(r"handoff-([^./]+?)\.transcript\.md$")
MEMORY_NAME = re.compile(r"^name:\s*(.+?)\s*$", re.MULTILINE)
```

Fonksiyonlar (dosya sonuna):

```python
def scan_text_file(path, words):
    """Search a Markdown file line by line. A line matches when it holds every word.
    Return None when no line matches and {"unreadable": True} when the file cannot be read.
    lastMatch is the file time: a line has no time of its own."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        written = int(os.stat(path).st_mtime)
    except OSError:
        return {"unreadable": True}
    count = 0
    first = None
    for line in text.splitlines():
        folded = fold(line)
        if all(word in folded for word in words):
            count += 1
            if first is None:
                first = line
    if not count:
        return None
    return {"matches": count, "lastMatch": written, "excerpt": excerpt(first, words[0])}


def memory_title(path):
    """The name: line of the front matter, or the file name without .md."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            found = MEMORY_NAME.search(handle.read(4096))
    except OSError:
        found = None
    if found:
        return found.group(1)
    name = os.path.basename(path)
    return name[:-3] if name.endswith(".md") else name


def find_notes(roots, cfg, extra_dirs=()):
    """Handoff notes as [(kind, path, session id)], sorted by path. kind is "not" or "detay".
    A note is a file named *handoff-<id>.md or *handoff-<id>.detay.md in a .claude folder or
    anywhere under <cfg>/handoff-archive. The walk goes NOTE_DEPTH folders down from each root,
    skips SKIP_DIRS and <cfg>/projects, <cfg>/plugins and <cfg>/handoff-dumps, does not follow
    links and goes on after a folder it cannot read. extra_dirs are read without a walk."""
    cfg = os.path.normpath(cfg)
    skip = {os.path.join(cfg, name) for name in ("projects", "plugins", "handoff-dumps")}
    archive = os.path.join(cfg, "handoff-archive")
    found = {}

    def take(folder, names):
        for name in names:
            match = NOTE_NAME.search(name)
            if match:
                path = os.path.join(folder, name)
                found[path] = ("detay" if match.group(2) else "not", path, match.group(1))

    for root in roots:
        root = os.path.normpath(root)
        base = root.count(os.sep)
        for folder, dirs, names in os.walk(root):
            depth = folder.count(os.sep) - base
            if depth >= NOTE_DEPTH:
                dirs[:] = []
            else:
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS and os.path.join(folder, d) not in skip]
            if os.path.basename(folder) == ".claude" or folder == archive or folder.startswith(archive + os.sep):
                take(folder, names)
    for folder in extra_dirs:
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        take(folder, names)
    return sorted(found.values(), key=lambda item: item[1])


def find_dumps(cfg):
    """Session id -> the paths of its dumps in <cfg>/handoff-dumps."""
    folder = os.path.join(cfg, "handoff-dumps")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return {}
    dumps = {}
    for name in names:
        match = DUMP_NAME.search(name)
        if match:
            dumps.setdefault(match.group(1), []).append(os.path.join(folder, name))
    return dumps
```

- [ ] **Step 4: Testlerin geçtiğini gör**

Run: `cd local-mods/oturum/bin && python3 -m unittest test_content_search -v`
Expected: 18 test, OK.

- [ ] **Step 5: Commit**

```bash
git add local-mods/oturum/bin/content_search.py local-mods/oturum/bin/test_content_search.py
git commit -m "oturum: content search in handoff notes, dumps and memory files"
```

Sonra push ve clone güncelleme.

---

### Task 4: Bu makinede arama (`search_local`)

**Files:**
- Modify: `local-mods/oturum/bin/sessions.py` (import bölümü, `drop_copies`, yeni "search" bölümü `usage` bölümünden önce)
- Modify: `local-mods/oturum/bin/test_sessions.py`

**Interfaces:**
- Consumes: Task 1-3 fonksiyonları. `sessions.py` içinden: `config_dir`, `session_folder`, `handoff_dirs`, `is_dir`, `read_head`, `parse_handoff`, `handoff_prompt`, `short_host`.
- Produces:
  - `content_search` modülü veya `None` (modül yoksa).
  - `SEARCH_LIMIT = 30`, `SOURCE_ORDER = ("transcript", "not", "detay", "döküm", "memory")`.
  - `under(path: str, folder: str) -> bool`
  - `search_local(words: list[str], workers: int | None = None) -> dict`: `{"host", "results", "count", "unreadable"}`.
  - Oturum satırı anahtarları: `kind="session"`, `sessionId`, `title`, `cwd`, `folder`, `orgId`, `lastMatch`, `matches`, `sources`, `excerpt`, `handoff` (`{"path", "prompt"}` veya `None`), `cwdExists`.
  - Memory satırı anahtarları: `kind="memory"`, `path`, `title`, `folder=None`, `orgId=None`, `lastMatch`, `matches`, `sources=["memory"]`, `excerpt`, `handoff=None`, `cwdExists=True`.
  - `drop_copies(machines_out, field="sessions")`: `field` ile `results` listesine de uygulanır.

- [ ] **Step 1: Testleri ekle**

`test_sessions.py` import'larına ekle: `import calendar`, `import shlex` ve `import sessions` satırının altına `import content_search  # noqa: E402`.

`transcript()` yardımcısının altına:

```python
def utf8_transcript(*records):
    return "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n"


def say(text, ts):
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}}
```

`DropCopiesTest` sınıfından önce:

```python
class SearchTests(Base):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"HOME": self.work})
        patcher.start()
        self.addCleanup(patcher.stop)

    def chat(self, sid, *records, project="-p"):
        path = os.path.join(self.cfg, "projects", project, sid + ".jsonl")
        write(path, utf8_transcript(*records))
        return path

    def search(self, query):
        return sessions.search_local(content_search.parse_query(query), workers=1)

    def test_transcript_note_and_detail_make_one_row(self):
        cwd = os.path.join(self.work, "proj")
        self.chat("s1", {"cwd": cwd, "type": "custom-title", "customTitle": "Kartlar"},
                  say("kart akışı kararı", "2026-12-01T10:00:00Z"))
        note = os.path.join(cwd, ".claude", "k-handoff-s1.md")
        write(note, "# Devir\n\n- Karar: kart akışı tek kuyruk.\n", OLD_EPOCH)
        write(note[:-3] + ".detay.md", "Kart akışı ayrıntısı\nbaşka satır\n", OLD_EPOCH)
        result = self.search("KART akışı")
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["unreadable"], 0)
        row = result["results"][0]
        self.assertEqual(row["kind"], "session")
        self.assertEqual(row["sessionId"], "s1")
        self.assertEqual(row["title"], "Kartlar")
        self.assertEqual(row["sources"], ["transcript", "not", "detay"])
        self.assertEqual(row["matches"], 3)
        self.assertEqual(row["folder"], cwd)
        self.assertEqual(row["lastMatch"], calendar.timegm((2026, 12, 1, 10, 0, 0)))
        self.assertEqual(row["excerpt"], "kart akışı kararı")
        self.assertEqual(row["handoff"]["path"], note)
        self.assertTrue(row["handoff"]["prompt"].startswith("Önceki oturumun işine devam ediyorum."))
        self.assertTrue(row["cwdExists"])

    def test_note_without_transcript_and_dumps(self):
        old = os.path.join(self.work, "old")
        write(os.path.join(old, ".claude", "k-handoff-s2.md"), "# Eski iş\n\nkart akışı burada\n", OLD_EPOCH)
        dumps = os.path.join(self.cfg, "handoff-dumps")
        write(os.path.join(dumps, "k-handoff-s2.transcript.md"), "kullanıcı: kart akışı\n", OLD_EPOCH + 60)
        self.chat("s1", {"cwd": os.path.join(self.work, "p")}, say("başka", "2026-12-01T10:00:00Z"))
        write(os.path.join(dumps, "k-handoff-s1.transcript.md"), "kart akışı kopyası\n")
        rows = self.search("kart akışı")["results"]
        self.assertEqual([r["sessionId"] for r in rows], ["s2"])
        row = rows[0]
        self.assertEqual(row["title"], "Eski iş")
        self.assertEqual(row["sources"], ["not", "döküm"])
        self.assertIsNone(row["orgId"])
        self.assertEqual(row["folder"], old)
        self.assertEqual(row["lastMatch"], OLD_EPOCH + 60)
        self.assertEqual(row["excerpt"], "kullanıcı: kart akışı")

    def test_bot_session_and_its_note_are_skipped(self):
        cwd = os.path.join(self.work, "bot")
        self.chat("b1", {"entrypoint": "sdk-py", "cwd": cwd}, say("kart akışı", "2026-12-01T10:00:00Z"))
        write(os.path.join(cwd, ".claude", "k-handoff-b1.md"), "kart akışı\n")
        self.assertEqual(self.search("kart akışı")["results"], [])

    def test_memory_file_is_its_own_row(self):
        path = os.path.join(self.cfg, "projects", "-p", "memory", "kart.md")
        write(path, "---\nname: kart-notu\n---\nKart akışı tek kuyruk.\n", OLD_EPOCH)
        row = self.search("kart akışı")["results"][0]
        self.assertEqual(row["kind"], "memory")
        self.assertEqual(row["path"], path)
        self.assertEqual(row["title"], "kart-notu")
        self.assertEqual(row["sources"], ["memory"])
        self.assertEqual(row["lastMatch"], OLD_EPOCH)
        self.assertNotIn("sessionId", row)

    def test_newest_first_and_at_most_30(self):
        for number in range(32):
            self.chat("s%02d" % number, {"cwd": self.work}, say("kart akışı", "2026-11-01T10:%02d:00Z" % number))
        result = self.search("kart")
        self.assertEqual(result["count"], 32)
        self.assertEqual(len(result["results"]), 30)
        self.assertEqual(result["results"][0]["sessionId"], "s31")
        self.assertEqual(result["results"][-1]["sessionId"], "s02")

    def test_note_in_a_project_outside_home(self):
        outside = os.path.join(self.root, "srv", "proj")
        self.chat("s9", {"cwd": outside}, say("başka", "2026-12-01T10:00:00Z"))
        note = os.path.join(outside, ".claude", "k-handoff-s9.md")
        write(note, "# Sunucu\n\nkart akışı\n")
        row = self.search("kart akışı")["results"][0]
        self.assertEqual(row["sessionId"], "s9")
        self.assertEqual(row["title"], "Sunucu")
        self.assertEqual(row["sources"], ["not"])
        self.assertEqual(row["folder"], outside)
        self.assertEqual(row["handoff"]["path"], note)

    def test_archived_copy_of_a_note_keeps_one_row_and_the_newest_prompt(self):
        cwd = os.path.join(self.work, "proj")
        live = os.path.join(cwd, ".claude", "k-handoff-s1.md")
        archived = os.path.join(self.cfg, "handoff-archive", "proj", "k-handoff-s1.md")
        write(archived, "# Devir\n\nkart akışı eski\n", OLD_EPOCH)
        write(live, "# Devir\n\nkart akışı yeni\n", OLD_EPOCH + 100)
        rows = self.search("kart akışı")["results"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["matches"], 2)
        self.assertEqual(rows[0]["handoff"]["path"], live)
        self.assertEqual(rows[0]["excerpt"], "kart akışı yeni")
        self.assertEqual(rows[0]["folder"], cwd)
```

`DropCopiesTest` sınıfına ekle:

```python
    def test_drop_copies_works_on_search_results(self):
        machines = [
            {"name": "mac", "results": [
                {"kind": "session", "sessionId": "a", "cwdExists": False},
                {"kind": "memory", "path": "/m.md", "cwdExists": True},
            ]},
            {"name": "ubuntu", "results": [{"kind": "session", "sessionId": "a", "cwdExists": True}]},
        ]
        sessions.drop_copies(machines, "results")
        self.assertEqual([r.get("path") for r in machines[0]["results"]], ["/m.md"])
        self.assertEqual(len(machines[1]["results"]), 1)
```

- [ ] **Step 2: Testlerin fail ettiğini gör**

Run: `cd local-mods/oturum/bin && python3 -m unittest test_sessions -v`
Expected: 8 yeni test fail eder (`search_local` yok, `drop_copies()` ikinci argüman almıyor). Eski 51 test geçer.

- [ ] **Step 3: Kodu ekle**

Import bölümünün sonuna (`import time` altına):

```python

try:
    import content_search
except ImportError:  # an install without the search module: only --search fails
    content_search = None
```

Sabitler (`STALE_AFTER` altına):

```python
# Content search: at most this many rows in the pane, newest match first.
SEARCH_LIMIT = 30
SOURCE_ORDER = ("transcript", "not", "detay", "döküm", "memory")
```

`drop_copies` fonksiyonunu bununla değiştir:

```python
def drop_copies(machines_out, field="sessions"):
    """Keep one row per session: the machine whose disk holds the session's folder.

    The Desktop app keeps the transcript of an SSH session on this machine too, so the
    same session id can come from two machines. A row whose cwd does not exist on its
    machine goes when another machine has the same session with an existing cwd. field is
    "sessions" for the session list and "results" for the content search. Rows without a
    session id (memory files) always stay.
    """
    owned = set()
    for machine in machines_out:
        for item in machine.get(field) or []:
            if item.get("cwdExists") and item.get("sessionId"):
                owned.add(item.get("sessionId"))
    for machine in machines_out:
        rows = machine.get(field) or []
        machine[field] = [
            item
            for item in rows
            if item.get("cwdExists", True) or item.get("sessionId") not in owned
        ]
```

`# ---------------------------------------------------------------- usage` satırından önce yeni bölüm:

```python
# ---------------------------------------------------------------- search


def under(path, folder):
    """True when path is folder or inside it."""
    folder = folder.rstrip("/")
    return path == (folder or "/") or path.startswith(folder + "/")


def note_folder(path):
    """The project folder of a note in <project>/.claude, else None."""
    parent = os.path.dirname(path)
    return os.path.dirname(parent) if os.path.basename(parent) == ".claude" else None


def note_folders_outside(cfg, home):
    """handoff_dirs() of each project folder that is not under home: the walk of home does not
    see them. One transcript head per project is read: its first cwd is the start folder."""
    dirs = []
    for project in sorted(glob.glob(os.path.join(glob.escape(cfg), "projects", "*"))):
        paths = sorted(glob.glob(os.path.join(glob.escape(project), "*.jsonl")))
        cwd = content_search.first_cwd(paths[-1]) if paths else None
        if not cwd or under(cwd, home):
            continue
        for folder in handoff_dirs(cwd):
            if folder not in dirs and is_dir(folder):
                dirs.append(folder)
    return dirs


def new_search_row(session_id):
    return {
        "kind": "session",
        "sessionId": session_id,
        "title": None,
        "cwd": None,
        "folder": None,
        "orgId": None,
        "lastMatch": None,
        "matches": 0,
        "sources": [],
        "excerpt": None,
        "handoff": None,
        "cwdExists": True,
    }


def add_hit(row, source, hit):
    """Add the hit of one source to a row. The newest hit gives the excerpt. The transcript
    comes first, so on a tie a note wins over it."""
    row["matches"] += hit["matches"]
    if source not in row["sources"]:
        row["sources"].append(source)
        row["sources"].sort(key=SOURCE_ORDER.index)
    when = hit.get("lastMatch") or 0
    best = row["lastMatch"] or 0
    if row["excerpt"] is None or when > best or (when == best and source != "transcript"):
        row["excerpt"] = hit["excerpt"]
    row["lastMatch"] = max(best, when) or None


def search_local(words, workers=None):
    """Search this machine: transcripts, handoff notes, dumps and memory files. Return
    {"host", "results", "count", "unreadable"}: the newest SEARCH_LIMIT rows and the number
    of all rows. Bot sessions and their notes are skipped. A dump is read only when its
    session has no transcript here."""
    cfg = config_dir()
    home = os.path.expanduser("~")
    transcripts = {}
    for path in glob.glob(os.path.join(glob.escape(cfg), "projects", "*", "*.jsonl")):
        transcripts[os.path.basename(path)[: -len(".jsonl")]] = path
    rows = {}
    skipped = set()
    unreadable = 0

    def take_meta(row, meta):
        row["title"] = meta["title"]
        row["cwd"] = meta["cwd"]
        row["folder"] = session_folder(meta["startCwd"] or meta["cwd"])
        row["orgId"] = meta["orgId"]

    paths = sorted(transcripts.values())
    for path, hit in zip(paths, content_search.scan_many(paths, words, workers)):
        if not hit:
            continue
        if hit.get("unreadable"):
            unreadable += 1
            continue
        session_id = os.path.basename(path)[: -len(".jsonl")]
        row = rows.setdefault(session_id, new_search_row(session_id))
        take_meta(row, hit)
        add_hit(row, "transcript", hit)

    roots = [home] if under(cfg, home) else [home, cfg]
    notes = content_search.find_notes(roots, cfg, note_folders_outside(cfg, home))
    newest = {}
    for kind, path, session_id in notes:
        if kind != "not":
            continue
        try:
            written = os.stat(path).st_mtime
        except OSError:
            continue
        if session_id not in newest or written > newest[session_id][0]:
            newest[session_id] = (written, path)

    def text_hit(source, path, session_id):
        nonlocal unreadable
        hit = content_search.scan_text_file(path, words)
        if not hit:
            return
        if hit.get("unreadable"):
            unreadable += 1
            return
        if session_id not in rows:
            meta = None
            if session_id in transcripts:
                meta = content_search.transcript_meta(transcripts[session_id])
                if meta and meta["bot"]:
                    skipped.add(session_id)
                    return
            row = rows.setdefault(session_id, new_search_row(session_id))
            if meta:
                take_meta(row, meta)
        row = rows[session_id]
        if row["folder"] is None:
            row["folder"] = note_folder(path)
        add_hit(row, source, hit)

    for kind, path, session_id in notes:
        if session_id not in skipped:
            text_hit(kind, path, session_id)
    for session_id, dump_paths in content_search.find_dumps(cfg).items():
        if session_id in transcripts or session_id in skipped:
            continue
        for path in dump_paths:
            text_hit("döküm", path, session_id)

    for session_id, row in rows.items():
        if session_id in newest:
            path = newest[session_id][1]
            row["handoff"] = {"path": path, "prompt": handoff_prompt(path)}
            if not row["title"]:
                try:
                    row["title"] = parse_handoff(read_head(path))[0]
                except OSError:
                    pass
        if not row["title"]:
            row["title"] = session_id[:8]
        row["cwdExists"] = is_dir(row["cwd"]) if row["cwd"] else True

    for path in sorted(glob.glob(os.path.join(glob.escape(cfg), "projects", "*", "memory", "*.md"))):
        hit = content_search.scan_text_file(path, words)
        if not hit:
            continue
        if hit.get("unreadable"):
            unreadable += 1
            continue
        rows[path] = {
            "kind": "memory",
            "path": path,
            "title": content_search.memory_title(path),
            "folder": None,
            "orgId": None,
            "lastMatch": hit["lastMatch"],
            "matches": hit["matches"],
            "sources": ["memory"],
            "excerpt": hit["excerpt"],
            "handoff": None,
            "cwdExists": True,
        }
    ordered = sorted(rows.values(), key=lambda r: (r["lastMatch"] or 0, r["title"] or ""), reverse=True)
    return {"host": short_host(), "results": ordered[:SEARCH_LIMIT], "count": len(ordered), "unreadable": unreadable}
```

- [ ] **Step 4: Testlerin geçtiğini gör**

Run: `cd local-mods/oturum/bin && python3 -m unittest test_sessions test_content_search`
Expected: 59 + 18 = 77 test, OK.

- [ ] **Step 5: Commit**

```bash
git add local-mods/oturum/bin/sessions.py local-mods/oturum/bin/test_sessions.py
git commit -m "oturum: search_local links content matches to sessions and memory files"
```

Sonra push ve clone güncelleme.

---

### Task 5: `--search` komutu, uzak makineler ve metin

**Files:**
- Modify: `local-mods/oturum/bin/sessions.py` (`fetch_remote`, `collect_all`, search bölümü, `main`)
- Modify: `local-mods/oturum/bin/test_sessions.py`

**Interfaces:**
- Consumes: Task 4 `search_local`, `drop_copies(field)`, `SEARCH_LIMIT`.
- Produces:
  - `OLD_SCRIPT = "sessions.py eski, --search yok. Kurulumu güncelle."`, `NO_SEARCH_MODULE = "content_search.py yok. Kurulumu güncelle."`, `SEARCH_TEXT_LIMIT = 15`.
  - `run_remote(machine, args: str) -> tuple[dict | None, str | None]`
  - `load_machines() -> tuple[list, list[str]]`
  - `fetch_remote_search(machine, query: str) -> dict`: `{"name", "host", "ok", "error", "results", "count", "unreadable"}`.
  - `search_entry(local: dict) -> dict` (aynı biçim, bu makine).
  - `finish_search(machines_out: list, notes: list) -> dict`: `{"results", "more", "machines", "notes"}`. Her satıra `machine` yazar. `machines` girdilerinde `results` kalmaz.
  - `search_all(query: str, words: list[str], workers=None) -> dict` (aynı biçim).
  - `render_search_text(data: dict) -> str`
  - `run_search(query: str, everywhere: bool, as_text: bool, workers=None) -> int`
  - CLI: `--search SORGU`. JSON anahtarları: `generated`, `query`, `words`, `elapsedMs`, `results`, `more`, `machines`, `notes`, `text`, hata varsa `error`.

- [ ] **Step 1: Testleri ekle**

`SearchTests` sınıfından sonra:

```python
class SearchMergeTests(Base):
    def test_fetch_remote_search_quotes_the_query(self):
        payload = json.dumps({
            "results": [{"kind": "session", "sessionId": "a"}], "more": False,
            "machines": [{"name": "x", "host": "box", "ok": True, "count": 3, "unreadable": 1}],
        })
        done = subprocess.CompletedProcess([], 0, stdout=payload + "\n", stderr="")
        query = "-x'; rm $y"
        with mock.patch.object(sessions.subprocess, "run", return_value=done) as run:
            result = sessions.fetch_remote_search(("box", "u@h", "~/repo"), query)
        command = run.call_args[0][0][-1]
        self.assertIn("sessions.py --search=" + shlex.quote(query) + " --json", command)
        self.assertEqual(shlex.split(command.split("sessions.py ", 1)[1])[0], "--search=" + query)
        self.assertTrue(result["ok"])
        self.assertEqual((result["host"], result["count"], result["unreadable"]), ("box", 3, 1))
        self.assertEqual(result["results"], [{"kind": "session", "sessionId": "a"}])

    def test_fetch_remote_search_old_script_and_remote_error(self):
        done = subprocess.CompletedProcess(
            [], 2, stdout="", stderr="usage: sessions.py [-h]\nsessions.py: error: unrecognized arguments: --search=kart\n"
        )
        with mock.patch.object(sessions.subprocess, "run", return_value=done):
            result = sessions.fetch_remote_search(("box", "u@h", "~/repo"), "kart")
        self.assertEqual(result["error"], sessions.OLD_SCRIPT)
        payload = json.dumps({"results": [], "error": sessions.NO_SEARCH_MODULE})
        done = subprocess.CompletedProcess([], 0, stdout=payload, stderr="")
        with mock.patch.object(sessions.subprocess, "run", return_value=done):
            result = sessions.fetch_remote_search(("box", "u@h", "~/repo"), "kart")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], sessions.NO_SEARCH_MODULE)

    def test_search_all_merges_machines_and_sets_more(self):
        local = {"host": "mac", "count": 1, "unreadable": 0, "results": [
            {"kind": "session", "sessionId": "a", "title": "A", "lastMatch": 100, "cwdExists": True}]}
        remote = {"name": "ubuntu", "host": "u", "ok": True, "error": None, "count": 40, "unreadable": 2,
                  "results": [{"kind": "session", "sessionId": "b", "title": "B", "lastMatch": 200, "cwdExists": True}]}
        broken = {"name": "far", "host": None, "ok": False, "error": "ssh timeout (120 s)", "count": 0,
                  "unreadable": 0, "results": []}
        by_name = {"ubuntu": remote, "far": broken}
        machines = [("ubuntu", "u@h", "~/r"), ("far", "f@h", "~/r")]
        with mock.patch.object(sessions, "load_machines", return_value=(machines, [])), \
                mock.patch.object(sessions, "search_local", return_value=local), \
                mock.patch.object(sessions, "fetch_remote_search", side_effect=lambda m, q: by_name[m[0]]):
            data = sessions.search_all("kart", ["kart"])
        here = sessions.local_name("mac")
        self.assertEqual([(r["machine"], r["sessionId"]) for r in data["results"]], [("ubuntu", "b"), (here, "a")])
        self.assertTrue(data["more"])
        self.assertEqual([m["name"] for m in data["machines"]], [here, "ubuntu", "far"])
        self.assertNotIn("results", data["machines"][0])


class SearchTextTests(unittest.TestCase):
    def test_render_search_text(self):
        rows = [
            {"kind": "session", "machine": "mac", "account": None, "title": "Kart", "lastMatch": OLD_EPOCH,
             "matches": 2, "sources": ["transcript", "not"], "excerpt": "kart akışı", "folder": "/w/p",
             "handoff": {"path": "/w/p/.claude/k-handoff-s1.md", "prompt": "PROMPT"}},
            {"kind": "memory", "machine": "ubuntu", "title": "kart-notu", "lastMatch": None, "matches": 1,
             "sources": ["memory"], "excerpt": None, "path": "/m/kart.md", "folder": None, "handoff": None},
        ]
        data = {"query": "kart", "elapsedMs": 9800, "more": False, "results": rows, "notes": ["not 1"],
                "machines": [{"name": "mac", "ok": True, "unreadable": 2},
                             {"name": "far", "ok": False, "error": "ssh timeout (120 s)"}]}
        self.assertEqual(sessions.render_search_text(data), "\n".join([
            'Arama "kart": 2 sonuç · 9,8 sn',
            "",
            "1. Kart",
            "   mac · hesap bilinmiyor · son eşleşme 2023-11-15 01:13 TR · 2 eşleşme · transcript, not",
            "   Alıntı: kart akışı",
            "   Klasör: /w/p",
            "   Prompt: PROMPT",
            "2. kart-notu",
            "   ubuntu · zaman bilinmiyor · 1 eşleşme · memory",
            "   Yol: /m/kart.md",
            "Hata: far: ssh timeout (120 s)",
            "Okunamayan 2 dosya.",
            "Not: not 1",
        ]) + "\n")

    def test_render_search_text_more_limit_and_error(self):
        rows = [{"kind": "memory", "machine": "m", "title": "t%d" % n, "lastMatch": None, "matches": 1,
                 "sources": ["memory"], "path": "/p%d" % n} for n in range(30)]
        text = sessions.render_search_text(
            {"query": "x", "elapsedMs": 0, "more": True, "results": rows, "machines": [], "notes": []}
        )
        self.assertTrue(text.startswith('Arama "x": 30+ sonuç, ilk 30 gösteriliyor · 0,0 sn\n'))
        self.assertIn("15. t14", text)
        self.assertNotIn("16. t15", text)
        self.assertIn("Panelde 30 sonuç var.", text)
        self.assertEqual(sessions.render_search_text({"error": sessions.content_search.EMPTY_QUERY}),
                         sessions.content_search.EMPTY_QUERY + "\n")
```

`CliTests` sınıfına ekle:

```python
    def test_search_json_shape_and_account_names(self):
        with mock.patch.dict(os.environ, {"HOME": self.work}):
            write(os.path.join(self.cfg, "projects", "-p", "s1.jsonl"), utf8_transcript(
                {"type": "attachment", "attachment": {"type": "credential_org", "organizationUuid": "aaaaaaaa-1111"}},
                {"cwd": self.work, "type": "user", "timestamp": "2026-12-01T10:00:00Z",
                 "message": {"role": "user", "content": "kart akışı"}},
            ))
            write(os.path.join(self.root, "repo", "local", "accounts.md"), "- aaaaaaaa-1111: work\n")
            done = self.run_cli("--search=kart", "--json")
        self.assertEqual(done.returncode, 0)
        data = json.loads(done.stdout)
        self.assertEqual(
            set(data),
            {"generated", "query", "words", "elapsedMs", "results", "more", "machines", "notes", "text"},
        )
        self.assertEqual(data["words"], ["kart"])
        self.assertEqual(data["results"][0]["account"], "work")
        self.assertTrue(data["results"][0]["machine"].endswith("(bu makine)"))
        self.assertEqual(data["machines"][0]["count"], 1)
        self.assertTrue(data["text"].startswith('Arama "kart": 1 sonuç · '))

    def test_search_empty_query_and_dash_query(self):
        with mock.patch.dict(os.environ, {"HOME": self.work}):
            done = self.run_cli("--search", " a ")
            dash = self.run_cli("--search=-xy", "--text")
        self.assertEqual(done.returncode, 0)
        data = json.loads(done.stdout)
        self.assertEqual(data["error"], "Sorgu boş: en az 2 harfli bir sözcük yaz.")
        self.assertEqual(data["results"], [])
        self.assertEqual(dash.returncode, 0)
        self.assertTrue(dash.stdout.startswith('Arama "-xy": 0 sonuç · '))
        self.assertIn("Sonuç yok.", dash.stdout)
```

- [ ] **Step 2: Testlerin fail ettiğini gör**

Run: `cd local-mods/oturum/bin && python3 -m unittest test_sessions -v`
Expected: 7 yeni test fail eder (`fetch_remote_search`, `search_all`, `render_search_text`, `--search` yok).

- [ ] **Step 3: SSH çağrısını ortak fonksiyona al**

`fetch_remote` fonksiyonunu bu iki fonksiyonla değiştir. Mevcut `fetch_remote` testleri değişmeden geçmelidir.

```python
def run_remote(machine, args):
    """Run sessions.py with args on a machine over SSH. Return (data, error): data is the
    last output line that starts with "{", decoded, or None with a short error."""
    name, ssh_args, repo_path = machine
    command = "cd %s && python3 local-mods/oturum/bin/sessions.py %s" % (remote_cd_path(repo_path), args)
    argv = ["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
    argv += shlex.split(ssh_args)
    argv.append(command)
    try:
        done = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=SSH_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return None, "ssh timeout (%d s)" % SSH_TIMEOUT
    except Exception as error:
        return None, str(error).splitlines()[0] if str(error) else type(error).__name__
    if done.returncode != 0:
        if "unrecognized arguments" in done.stderr and "--search" in done.stderr:
            return None, OLD_SCRIPT
        lines = [line for line in done.stderr.splitlines() if line.strip()]
        return None, lines[0].strip() if lines else "exit code %d" % done.returncode
    data = None
    for line in reversed(done.stdout.splitlines()):
        if line.startswith("{"):
            try:
                data = json.loads(line)
            except ValueError:
                data = None
            break
    if not isinstance(data, dict):
        return None, "çıktı JSON değil"
    return data, None


def fetch_remote(machine, days):
    result = {"name": machine[0], "host": None, "ok": False, "error": None, "sessions": [], "botsHidden": 0}
    data, error = run_remote(machine, "--json --days %d" % days)
    if error is None and not isinstance(data.get("sessions"), list):
        error = "çıktı JSON değil"
    if error:
        result["error"] = error
        return result
    result["ok"] = True
    result["host"] = data.get("host")
    result["sessions"] = data["sessions"]
    # An older script on that machine sends no count.
    result["botsHidden"] = int_or_none(data.get("botsHidden")) or 0
    return result
```

`OLD_SCRIPT` ve öteki sabitleri `SOURCE_ORDER` altına ekle:

```python
SEARCH_TEXT_LIMIT = 15
OLD_SCRIPT = "sessions.py eski, --search yok. Kurulumu güncelle."
NO_SEARCH_MODULE = "content_search.py yok. Kurulumu güncelle."
```

`collect_all` içindeki `machines.md` okuma bloğunu `load_machines()` fonksiyonuna taşı:

```python
def load_machines():
    """The machines of local/machines.md and notes about the file. Return (machines, notes)."""
    notes = []
    repo = repo_dir(config_dir())
    machines_file = os.path.join(repo, "local", "machines.md") if repo else None
    machines = []
    if machines_file and os.path.isfile(machines_file):
        try:
            with open(machines_file, encoding="utf-8", errors="replace") as handle:
                machines, notes = parse_machines(handle.read())
        except OSError as error:
            notes.append("local/machines.md okunamadı: %s" % error)
    else:
        notes.append(
            "local/machines.md yok, yalnız bu makine gösteriliyor. Örnek: local.example/machines.md"
        )
    return machines, notes


def collect_all(days):
    local = collect_local(days)
    machines_out = [
        {
            "name": local_name(local["host"]),
            "host": local["host"],
            "ok": True,
            "error": None,
            "sessions": local["sessions"],
            "botsHidden": local["botsHidden"],
        }
    ]
    machines, notes = load_machines()
    if machines:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(machines))) as pool:
            machines_out.extend(pool.map(lambda item: fetch_remote(item, days), machines))
    drop_copies(machines_out)
    return {"generated": local["generated"], "machines": machines_out, "notes": notes}
```

- [ ] **Step 4: Arama fonksiyonlarını ekle**

Search bölümünün sonuna (`search_local` altına):

```python
def fetch_remote_search(machine, query):
    """Search one machine over SSH. The query goes as --search=<query>, so a query that starts
    with "-" is not read as an option."""
    result = {"name": machine[0], "host": None, "ok": False, "error": None, "results": [], "count": 0, "unreadable": 0}
    data, error = run_remote(machine, "--search=%s --json" % shlex.quote(query))
    if error is None and data.get("error"):
        error = str(data["error"])
    if error is None and not isinstance(data.get("results"), list):
        error = "çıktı JSON değil"
    if error:
        result["error"] = error
        return result
    machines = data.get("machines") if isinstance(data.get("machines"), list) else []
    own = machines[0] if machines and isinstance(machines[0], dict) else {}
    result["ok"] = True
    result["host"] = own.get("host")
    result["results"] = data["results"]
    result["count"] = int_or_none(own.get("count")) or len(data["results"])
    result["unreadable"] = int_or_none(own.get("unreadable")) or 0
    return result


def search_entry(local):
    """The search result of this machine in the shape of a remote one."""
    return {
        "name": local_name(local["host"]),
        "host": local["host"],
        "ok": True,
        "error": None,
        "results": local["results"],
        "count": local["count"],
        "unreadable": local["unreadable"],
    }


def finish_search(machines_out, notes):
    """Merge the rows of all machines: one row per session, newest match first, at most
    SEARCH_LIMIT. more is True when a machine had more rows than it sent or the merge cut rows."""
    truncated = any(m["ok"] and m["count"] > len(m["results"]) for m in machines_out)
    drop_copies(machines_out, "results")
    merged = []
    for machine in machines_out:
        for row in machine.pop("results"):
            row["machine"] = machine["name"]
            merged.append(row)
    merged.sort(key=lambda r: (r.get("lastMatch") or 0, r.get("title") or ""), reverse=True)
    return {
        "results": merged[:SEARCH_LIMIT],
        "more": truncated or len(merged) > SEARCH_LIMIT,
        "machines": machines_out,
        "notes": notes,
    }


def search_all(query, words, workers=None):
    """Search this machine and the machines of local/machines.md at the same time."""
    machines, notes = load_machines()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(8, len(machines)))) as pool:
        futures = [pool.submit(fetch_remote_search, machine, query) for machine in machines]
        local = search_local(words, workers)
        remote = [future.result() for future in futures]
    return finish_search([search_entry(local)] + remote, notes)


def render_search_text(data):
    """Markdown for /oturum ara: a head line, then at most SEARCH_TEXT_LIMIT rows."""
    if data.get("error"):
        return data["error"] + "\n"
    rows = data.get("results") or []
    seconds = ("%.1f" % ((data.get("elapsedMs") or 0) / 1000.0)).replace(".", ",")
    if data.get("more"):
        count = "%d+ sonuç, ilk %d gösteriliyor" % (len(rows), len(rows))
    else:
        count = "%d sonuç" % len(rows)
    out = ['Arama "%s": %s · %s sn' % (data.get("query", ""), count, seconds), ""]
    if not rows:
        out.append("Sonuç yok.")
    for number, row in enumerate(rows[:SEARCH_TEXT_LIMIT], 1):
        parts = [row.get("machine") or "?"]
        if row.get("kind") == "session":
            parts.append(row.get("account") or "hesap bilinmiyor")
        if row.get("lastMatch"):
            parts.append("son eşleşme %s TR" % tr_datetime(row["lastMatch"]))
        else:
            parts.append("zaman bilinmiyor")
        parts.append("%d eşleşme" % (row.get("matches") or 0))
        parts.append(", ".join(row.get("sources") or []))
        out.append("%d. %s" % (number, row.get("title") or "adsız"))
        out.append("   " + " · ".join(parts))
        if row.get("excerpt"):
            out.append("   Alıntı: " + row["excerpt"])
        if row.get("kind") == "memory" and row.get("path"):
            out.append("   Yol: " + row["path"])
        elif row.get("folder"):
            out.append("   Klasör: " + row["folder"])
        if row.get("handoff"):
            out.append("   Prompt: " + row["handoff"]["prompt"])
    if len(rows) > SEARCH_TEXT_LIMIT:
        out.append("")
        out.append("Panelde %d sonuç var." % len(rows))
    for machine in data.get("machines") or []:
        if not machine.get("ok"):
            out.append("Hata: %s: %s" % (machine.get("name"), machine.get("error") or "bilinmiyor"))
    unreadable = sum(machine.get("unreadable") or 0 for machine in data.get("machines") or [])
    if unreadable:
        out.append("Okunamayan %d dosya." % unreadable)
    for note in data.get("notes") or []:
        out.append("Not: " + note)
    return "\n".join(out) + "\n"


def run_search(query, everywhere, as_text, workers=None):
    """--search: search, then print JSON or the text. Exit code 0 also on a bad query."""
    started = time.time()
    words = []
    data = {"results": [], "more": False, "machines": [], "notes": []}
    if content_search is None:
        data["error"] = NO_SEARCH_MODULE
    else:
        try:
            words = content_search.parse_query(query)
        except ValueError as error:
            data["error"] = str(error)
    if not data.get("error"):
        if everywhere:
            data = search_all(query, words, workers)
        else:
            data = finish_search([search_entry(search_local(words, workers))], [])
    names = load_accounts(repo_dir(config_dir()))
    for row in data["results"]:
        if row.get("kind") == "session":
            row["account"] = names.get(row.get("orgId") or "")
    data.update(generated=int(started), query=query, words=words, elapsedMs=int((time.time() - started) * 1000))
    data["text"] = render_search_text(data)
    if as_text:
        sys.stdout.write(data["text"])
    else:
        print(json.dumps(data, ensure_ascii=False))
    return 0
```

`main()` içinde `--days` satırının altına:

```python
    parser.add_argument("--search", metavar="SORGU", help="search transcripts, handoff notes and memory files")
```

`days = max(1, args.days)` satırının altına:

```python
    if args.search is not None:
        return run_search(args.search, args.all, args.text)
```

- [ ] **Step 5: Testlerin geçtiğini gör**

Run: `cd local-mods/oturum/bin && python3 -m unittest test_sessions test_content_search`
Expected: 66 + 18 = 84 test, OK.

- [ ] **Step 6: Commit**

```bash
git add local-mods/oturum/bin/sessions.py local-mods/oturum/bin/test_sessions.py
git commit -m "oturum: sessions.py --search on this machine and over SSH"
```

Sonra push ve clone güncelleme. Uzak makinelerin `--search` çalıştırabilmesi için bu adım gerekir.

---

### Task 6: Gerçek veride ölçüm

**Files:**
- Modify (yalnız ölçüm hedefi tutmazsa): `local-mods/oturum/bin/content_search.py` (`MAX_WORKERS`)

**Interfaces:**
- Consumes: Task 5 CLI.
- Produces: süre ve bellek ölçümü. Sonuç devir notuna ve Task 8 dokümanına yazılır.

- [ ] **Step 1: Mac'te ölç**

Run:

```bash
/usr/bin/time -l python3 local-mods/oturum/bin/sessions.py --search=partition --json 2>&1 >/dev/null | grep -E "real|maximum resident"
```

```bash
python3 local-mods/oturum/bin/sessions.py --search=partition --json | python3 -c 'import json,sys; d=json.load(sys.stdin); print(len(d["results"]), d["more"], d["elapsedMs"], d["machines"][0]["unreadable"])'
```

İlk komut süreyi ve belleği, ikinci komut sonucu verir. İkinci çalışma page cache'ten okuduğu için daha hızlı olabilir. İlk komutun süresini kullan.

Expected: `elapsedMs` 15000 veya daha az. Sonuç sayısı 0'dan büyük.

- [ ] **Step 2: Uzak makinelerde ölç**

`local/machines.md` içindeki her makine için:

```bash
ssh -n <ssh argümanları> 'cd <repo yolu> && cat /proc/pressure/memory && /usr/bin/time -v python3 local-mods/oturum/bin/sessions.py --search=partition --json 2>&1 >/dev/null | grep -E "Elapsed|Maximum resident" && cat /proc/pressure/memory'
```

`<ssh argümanları>` ve `<repo yolu>` değerleri `local/machines.md` satırından gelir.

Expected: `elapsedMs` 30000 veya daha az. Maximum resident set size 1 GB'tan az.

- [ ] **Step 3: Hedef tutmazsa Linux'ta süreç sayısını düşür**

Yalnız Step 2'de süre 30 sn'yi veya bellek 1 GB'ı geçerse `content_search.py` içinde `MAX_WORKERS = 8` satırını değiştir ve `import sys` ekle:

```python
# Linux machines with memory pressure (systemd-oomd) get fewer workers.
MAX_WORKERS = 8 if sys.platform == "darwin" else 4
```

Sonra Step 2'yi tekrarla. Testleri çalıştır: `cd local-mods/oturum/bin && python3 -m unittest test_sessions test_content_search`. Commit: `oturum: fewer search workers on Linux`. Sonra push ve clone güncelleme.

- [ ] **Step 4: `--all` ile ölç**

Run: `time python3 local-mods/oturum/bin/sessions.py --all --search=partition --text | head -5`
Expected: başlık satırı `Arama "partition": ...`. Hata satırı yok. Süre 150 sn'den çok kısa (panel sınırı).

---

### Task 7: Mod: panel bölümü ve `/oturum ara`

**Files:**
- Modify: `local-mods/oturum/types/index.d.ts`
- Modify: `local-mods/oturum/hooks/register.tsx`
- Modify: `local-mods/oturum/hooks/register.test.tsx`

**Interfaces:**
- Consumes: Task 5 JSON (`results`, `more`, `machines`, `elapsedMs`, `error`, `text`).
- Produces: `search` atom'u, `runSearch($, input): Promise<string>`, panelde `Input key="search"`, `Button key="search:close"`, kart düğmeleri `hit:prompt:<anahtar>`, `hit:folder:<anahtar>`, `hit:path:<anahtar>` (anahtar `<makine>:<oturum id>` veya `<makine>:<memory yolu>`).

- [ ] **Step 1: Tipleri ekle**

`types/index.d.ts` içinde `OturumDesktop` satırının altına:

```ts
export type OturumHit = {
  kind: 'session' | 'memory'
  machine: string
  sessionId?: string
  title: string | null
  folder?: string | null
  path?: string
  cwd?: string | null
  orgId?: string | null
  account?: string | null
  lastMatch: number | null
  matches: number
  sources: string[]
  excerpt: string | null
  handoff?: { path: string; prompt: string } | null
  cwdExists?: boolean
}

export type OturumSearchMachine = {
  name: string
  host?: string | null
  ok: boolean
  error: string | null
  count?: number
  unreadable?: number
}

export type OturumSearch = {
  at: number
  query: string
  running?: boolean
  error?: string
  elapsedMs?: number
  more?: boolean
  results: OturumHit[]
  machines: OturumSearchMachine[]
  text?: string
}
```

`PluginState.oturum` içine `showCleared` satırının altına:

```ts
      search: Shaped<OturumSearch | null>
```

- [ ] **Step 2: Mod testlerini yaz**

`register.test.tsx` içinde `headings` tanımının altına:

```ts
// 2026-11-22 11:22 UTC is 14:22 in Turkey.
const HIT_AT = Date.parse('2026-11-22T11:22:00Z') / 1000

const SEARCH_OUTPUT = {
  generated: ACTIVE,
  query: 'kart akışı',
  words: ['kart', 'akişi'],
  elapsedMs: 9800,
  more: false,
  results: [
    {
      kind: 'session',
      machine: 'mac',
      sessionId: 'aaaaaaaa-1111',
      title: 'Kart akışı',
      folder: '/w/cards',
      orgId: 'org-w',
      account: 'work',
      lastMatch: HIT_AT,
      matches: 5,
      sources: ['transcript', 'not'],
      excerpt: '… kart akışı kararı …',
      handoff: { path: '/w/cards/.claude/k-handoff-aaaaaaaa-1111.md', prompt: 'PROMPT A' },
    },
    {
      kind: 'memory',
      machine: 'ubuntu',
      title: 'kart-notu',
      path: '/h/.claude/projects/-w/memory/kart.md',
      folder: null,
      orgId: null,
      account: null,
      lastMatch: HIT_AT - 3600,
      matches: 1,
      sources: ['memory'],
      excerpt: 'kart akışı memory satırı',
      handoff: null,
    },
  ],
  machines: [
    { name: 'mac', ok: true, error: null, count: 1, unreadable: 2 },
    { name: 'far', ok: false, error: 'sessions.py eski, --search yok. Kurulumu güncelle.', count: 0, unreadable: 0 },
  ],
  notes: [],
  text: 'ARAMA METNİ',
}

const MEMORY_KEY = 'ubuntu:/h/.claude/projects/-w/memory/kart.md'

// The titles of the search cards ("1) Title"), in the order drawn.
const hitTitles = async (ui: { findAll: (q: { type: 'Text'; text: RegExp }) => Promise<{ text?: string }[]> }) =>
  (await ui.findAll({ type: 'Text', text: /^\d+\) / })).map(f => f.text)
```

Dosyanın sonuna:

```ts
test('the search box runs the content search and draws the result cards', async ($, on) => {
  const w = world(on, [ok(OUTPUT), ok(SEARCH_OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Input', key: 'search' })).toBeDefined()

  await ui.input({ key: 'search', text: '  kart akışı ' })
  await ui.redraw()

  expect(w.runs.length).toBe(2)
  expect(w.runs[1]!.argv.slice(2)).toEqual(['--all', '--search=kart akışı', '--json'])
  expect(w.runs[1]!.timeoutMs).toBe(150000)
  expect(await ui.find({ type: 'Text', text: /^Arama "kart akışı": 2 sonuç · 9,8 sn$/ })).toBeDefined()
  expect(await hitTitles(ui)).toEqual(['1) Kart akışı', '2) kart-notu'])
  expect(
    await ui.find({ type: 'Text', text: /^mac · work · son eşleşme 2026-11-22 14:22 TR · 5 eşleşme · transcript, not$/ }),
  ).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^ubuntu · son eşleşme 2026-11-22 13:22 TR · 1 eşleşme · memory$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^… kart akışı kararı …$/ })).toBeDefined()
  expect(
    await ui.find({ type: 'Text', text: /^Hata: far: sessions\.py eski, --search yok\. Kurulumu güncelle\.$/ }),
  ).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^okunamayan 2 dosya$/ })).toBeDefined()
  // The session list under the search is still drawn.
  expect((await headings(ui)).length).toBeGreaterThan(0)
})

test('the result cards copy the prompt, the folder and the memory path', async ($, on) => {
  const w = world(on, [ok(OUTPUT), ok(SEARCH_OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.input({ key: 'search', text: 'kart akışı' })
  await ui.redraw()

  expect(await ui.find({ type: 'Button', key: 'hit:path:mac:aaaaaaaa-1111' })).toBeUndefined()
  expect(await ui.find({ type: 'Button', key: `hit:prompt:${MEMORY_KEY}` })).toBeUndefined()
  expect(await ui.find({ type: 'Button', key: `hit:folder:${MEMORY_KEY}` })).toBeUndefined()
  await ui.press({ key: 'hit:prompt:mac:aaaaaaaa-1111' })
  await ui.press({ key: 'hit:folder:mac:aaaaaaaa-1111' })
  await ui.press({ key: `hit:path:${MEMORY_KEY}` })
  expect(w.copied.map(c => c.text)).toEqual(['PROMPT A', '/w/cards', '/h/.claude/projects/-w/memory/kart.md'])
  expect(w.toasts).toEqual(['Prompt kopyalandı', 'Klasör kopyalandı', 'Yol kopyalandı'])
})

test('"Aramayı kapat" hides the search section and keeps the box', async ($, on) => {
  world(on, [ok(OUTPUT), ok(SEARCH_OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.input({ key: 'search', text: 'kart akışı' })
  await ui.redraw()

  await ui.press({ key: 'search:close' })
  await ui.redraw()
  expect(await ui.findAll({ type: 'Text', text: /^Arama "/ })).toHaveLength(0)
  expect(await hitTitles(ui)).toEqual([])
  expect(await ui.find({ type: 'Input', key: 'search' })).toBeDefined()
})

test('/oturum ara runs only the search, opens the pane and answers the text', async ($, on) => {
  const w = world(on, [ok(SEARCH_OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const result = await $.command.run({ ...RUN, args: 'ara kart akışı' })

  expect(w.runs.length).toBe(1)
  expect(w.runs[0]!.argv.slice(2)).toEqual(['--all', '--search=kart akışı', '--json'])
  expect(w.opened).toEqual([{ id: 'oturum', title: 'Oturumlar' }])
  expect(result.text).toBe('ARAMA METNİ')
  // No session data yet: the pane still shows the search.
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /^Henüz veri yok/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^Arama "kart akışı": 2 sonuç/ })).toBeDefined()
  expect(await hitTitles(ui)).toEqual(['1) Kart akışı', '2) kart-notu'])
})

test('an empty query runs nothing and a failed run shows its error', async ($, on) => {
  const w = world(on, [() => ({ exitCode: 1, stdout: '', stderr: 'Traceback\nboom' })])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  const empty = await $.command.run({ ...RUN, args: 'ara  ' })
  expect(empty.text).toBe('Sorgu boş: en az 2 harfli bir sözcük yaz.')
  expect(w.runs.length).toBe(0)

  const broken = await $.command.run({ ...RUN, args: 'ara kart' })
  expect(broken.text).toBe('Arama yapılamadı: python3 çıkış kodu 1: Traceback')
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /^Hata: python3 çıkış kodu 1: Traceback$/ })).toBeDefined()
})

test('an older search that ends late does not replace the newer one', async ($, on) => {
  let release: () => void = () => undefined
  const gate = new Promise<void>(resolve => (release = resolve))
  mock.clock(on, { now: NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.log', () => ({ value: undefined }))
  const first = SEARCH_OUTPUT.results[0]!
  const older = { ...SEARCH_OUTPUT, query: 'eski', results: [{ ...first, title: 'Eski sonuç' }] }
  const newer = { ...SEARCH_OUTPUT, query: 'yeni', results: [{ ...first, title: 'Yeni sonuç' }] }
  on('process.run', async (_, e) => {
    const isOld = e.argv.includes('--search=eski')
    if (isOld) await gate
    return {
      value: {
        exitCode: 0,
        stdout: JSON.stringify(isOld ? older : newer),
        stderr: '',
        isStdoutTruncated: false,
        isStderrTruncated: false,
      },
    }
  })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  const oldRun = $.command.run({ ...RUN, args: 'ara eski' })
  const newRun = $.command.run({ ...RUN, args: 'ara yeni' })
  release()
  await Promise.all([oldRun, newRun])

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await hitTitles(ui)).toEqual(['1) Yeni sonuç'])
})
```

Son test async `process.run` handler'ı kullanır. Test aracı async handler'ı kabul etmezse test `process.run` ile ilgili bir hatayla fail eder. O durumda bu testi sil ve sonucu raporda yaz. Guard kodu yine eklenir.

- [ ] **Step 3: Testlerin fail ettiğini gör**

Run: `claude plugin test local-mods/oturum`
Expected: 6 yeni test fail eder (`Input key="search"` yok, `/oturum ara` arama yapmıyor). Eski 60 test geçer.

- [ ] **Step 4: Modu yaz**

`register.tsx` type import listesine `OturumHit` ve `OturumSearch` ekle (alfabetik sıra).

Sabitler (`DAYS_SELECT` altına):

```ts
// The content search reads every transcript of every machine: 7-10 s on a Mac (2026-12-07).
const SEARCH_TIMEOUT_MS = 150_000
const EMPTY_QUERY = 'Sorgu boş: en az 2 harfli bir sözcük yaz.'
```

Atom (`sent` atom'unun altına):

```ts
// The last content search. Change the shape tag when OturumSearch changes.
const search = atom({ plugin: 'oturum', key: 'search' } as const, null as OturumSearch | null, {
  shape: 'oturum-search-1',
})
```

`refresh` fonksiyonunun altına:

```ts
const searchFailed = (at: number, query: string, error: string): OturumSearch => ({
  at,
  query,
  error,
  results: [],
  machines: [],
})

const parseSearch = (at: number, query: string, stdout: string): OturumSearch => {
  let raw: unknown
  try {
    raw = JSON.parse(stdout)
  } catch {
    return searchFailed(at, query, 'sessions.py çıktısı JSON değil')
  }
  const obj = raw as Partial<OturumSearch> | null
  if (!obj || typeof obj !== 'object' || !Array.isArray(obj.results)) {
    return searchFailed(at, query, 'sessions.py çıktısında results yok')
  }
  return {
    at,
    query,
    error: typeof obj.error === 'string' ? obj.error : undefined,
    elapsedMs: typeof obj.elapsedMs === 'number' ? obj.elapsedMs : undefined,
    more: obj.more === true,
    results: obj.results,
    machines: Array.isArray(obj.machines) ? obj.machines : [],
    text: typeof obj.text === 'string' ? obj.text : undefined,
  }
}

const searchText = (s: OturumSearch): string =>
  s.text ?? (s.error ? `Arama yapılamadı: ${s.error}` : 'Arama yapılamadı: sessions.py çıktısında text yok')

// Runs the content search on every machine and keeps the result in $.state. The result is
// written only while the state still holds this search: a newer search or "Aramayı kapat"
// wins. The query goes as --search=<query>, so a query that starts with "-" is not an option.
// It never throws.
const runSearch = async ($: EngineInterface, input: string): Promise<string> => {
  const query = input.trim()
  let at = 0
  try {
    at = await $.clock.now()
  } catch {
    at = 0
  }
  if (!query) {
    await update($, search, () => searchFailed(at, '', EMPTY_QUERY))
    return EMPTY_QUERY
  }
  await update($, search, () => ({ at, query, running: true, results: [], machines: [] }))
  let result: OturumSearch
  try {
    const script = `${$.plugin.root}/bin/sessions.py`
    const run = await $.process.run(['python3', script, '--all', `--search=${query}`, '--json'], {
      timeoutMs: SEARCH_TIMEOUT_MS,
    })
    result =
      run.exitCode === 0
        ? parseSearch(at, query, run.stdout)
        : searchFailed(at, query, `python3 çıkış kodu ${run.exitCode}: ${firstLine(run.stderr)}`)
  } catch (err) {
    result = searchFailed(at, query, String(err).slice(0, 200))
  }
  try {
    await update($, search, cur => (cur && cur.at === at && cur.query === query ? result : cur))
  } catch (err) {
    $.ui.log(`oturum: search not written: ${String(err).slice(0, 200)}`, { to: 'debug' })
  }
  return searchText(result)
}

const hitKey = (h: OturumHit): string => `${h.machine}:${h.kind === 'memory' ? (h.path ?? '') : (h.sessionId ?? '')}`

const hitCaption = (h: OturumHit): string =>
  [
    h.machine,
    ...(h.kind === 'session' ? [h.account || NO_ACCOUNT_LABEL] : []),
    h.lastMatch ? `son eşleşme ${trTime(h.lastMatch)} TR` : 'zaman bilinmiyor',
    `${h.matches} eşleşme`,
    h.sources.join(', '),
  ].join(' · ')

const searchHead = (s: OturumSearch): string => {
  const n = s.results.length
  const count = s.more ? `${n}+ sonuç, ilk ${n} gösteriliyor` : `${n} sonuç`
  const secs = typeof s.elapsedMs === 'number' ? ` · ${(s.elapsedMs / 1000).toFixed(1).replace('.', ',')} sn` : ''
  return `Arama "${s.query}": ${count}${secs}`
}
```

`command.run` handler'ını bununla değiştir:

```tsx
  on('command.run', { command: 'oturum' }, async ($, e) => {
    const asked = /^ara(?:\s+([\s\S]*))?$/.exec(String(e.args ?? '').trim())
    const text = asked ? await runSearch($, asked[1] ?? '') : await refreshAll($)
    try {
      await $.ui.open({ id: PANE, title: TITLE })
    } catch (err) {
      $.ui.log(`oturum: pane not opened: ${String(err).slice(0, 200)}`, { to: 'debug' })
    }
    return { text }
  })
```

`ui.render` handler'ının başını (`const d = await read($, data)` satırından `if (!d) {...}` bloğunun sonuna kadar) bununla değiştir:

```tsx
    const d = await read($, data)
    const sr = (await read($, search)) ?? null

    const searchBox = (
      <Input
        key="search"
        value={sr?.query ?? ''}
        placeholder="İçerikte ara: notlar, memory, transcript (bütün makineler)"
        onSubmit={v => runSearch($, v).then(() => undefined)}
      />
    )
    const hitCard = (h: OturumHit, i: number) => {
      const id = hitKey(h)
      const handoff = h.handoff
      const folder = h.folder
      const path = h.path
      return [
        <Text bold>{`${i + 1}) ${h.title || (h.sessionId ?? '').slice(0, 8) || 'adsız'}`}</Text>,
        <Text dimColor size="caption">{hitCaption(h)}</Text>,
        ...(h.excerpt ? [<Text>{h.excerpt}</Text>] : []),
        <Box flexDirection="row" gap={1}>
          {!!handoff && (
            <Button key={`hit:prompt:${id}`} onPress={press => copy($, handoff.prompt, press.surface, 'Prompt')}>
              Prompt'u kopyala
            </Button>
          )}
          {!!folder && (
            <Button key={`hit:folder:${id}`} onPress={press => copy($, folder, press.surface, 'Klasör')}>
              Klasörü kopyala
            </Button>
          )}
          {h.kind === 'memory' && !!path && (
            <Button key={`hit:path:${id}`} onPress={press => copy($, path, press.surface, 'Yol')}>
              Yolu kopyala
            </Button>
          )}
        </Box>,
      ]
    }
    const unreadable = (sr?.machines ?? []).reduce((n, m) => n + (m.unreadable ?? 0), 0)
    const searchPart = !sr
      ? []
      : sr.running
        ? [<Text dimColor>{`Aranıyor: ${sr.query}…`}</Text>]
        : [
            <Box flexDirection="row" gap={1} alignItems="center">
              <Text bold>{searchHead(sr)}</Text>
              <Button key="search:close" onPress={() => update($, search, () => null).then(() => undefined)}>
                Aramayı kapat
              </Button>
            </Box>,
            ...(sr.error ? [<Text>{`Hata: ${sr.error}`}</Text>] : []),
            ...sr.results.flatMap(hitCard),
            ...sr.machines
              .filter(m => !m.ok)
              .map(m => <Text>{`Hata: ${m.name}: ${m.error ?? 'bilinmiyor'}`}</Text>),
            ...(unreadable > 0 ? [<Text dimColor size="caption">{`okunamayan ${unreadable} dosya`}</Text>] : []),
          ]

    if (!d) {
      return (
        <Box flexDirection="column" gap={1}>
          <Button key="refresh" variant="primary" onPress={() => refreshAll($).then(() => undefined)}>
            Yenile
          </Button>
          <Text dimColor>Henüz veri yok. Yenile'ye bas veya /oturum çalıştır.</Text>
          {searchBox}
          {searchPart}
        </Box>
      )
    }
```

Ana dönüşte `Input key="q"` öğesinin hemen altına ekle:

```tsx
        {searchBox}
        {searchPart}
```

`session.start` içindeki komut açıklamasını değiştir:

```ts
        description: 'Claude oturumları, son devir notları ve içerik araması (yerel ve SSH)',
```

- [ ] **Step 5: Testlerin geçtiğini gör**

Run: `claude plugin test local-mods/oturum`
Expected: 66 test geçer.

Run: `claude plugin validate local-mods/oturum`
Expected: hata yok.

- [ ] **Step 6: Commit**

```bash
git add local-mods/oturum/types/index.d.ts local-mods/oturum/hooks/register.tsx local-mods/oturum/hooks/register.test.tsx
git commit -m "oturum: content search box in the pane and /oturum ara"
```

Sonra push ve clone güncelleme.

---

### Task 8: Doküman, kurulum listesi ve üç makinede kurulum

**Files:**
- Modify: `docs/oturum_mod.md`
- Modify: `local-mods/oturum/README.md`
- Modify: `scripts/install_hooks.sh` (`MOD_FILES`, `EXPECT_SESSIONS_PY`, `EXPECT_MOD_OTURUM`)

**Interfaces:**
- Consumes: Task 1-7.
- Produces: kurulu mod, güncel doküman.

- [ ] **Step 1: Dokümanı yaz**

`docs/oturum_mod.md` içinde `## Toplu devir notu` başlığından önce:

```markdown
## İçerikte arama

Panelde ikinci bir kutu vardır: "İçerikte ara: notlar, memory, transcript (bütün makineler)". Sözcüğü yaz ve Enter'a bas. Komutla da çalışır: `/oturum ara <sorgu>`.

Arama bu makinede ve `local/machines.md` makinelerinde aynı anda çalışır. İndeks yoktur. Her arama dosyaları yeniden okur. Ölçüm (2026-12-07): Mac'te 5,5 GB transcript 8 süreçle 7-10 sn.

Aranan yerler:

- Transcript'ler: senin yazdığın mesajlar, Claude'un metni ve araç girdileri (komut, SQL). Araç çıktıları, thinking ve eklenen bağlam aranmaz. Bot oturumları aranmaz.
- Devir notları ve detay notları: `.claude` klasörleri ve `~/.claude/handoff-archive`. Transcript silinse de not bulunur.
- Dökümler (`~/.claude/handoff-dumps`): yalnız oturumun transcript'i artık yoksa.
- Memory dosyaları: `~/.claude/projects/*/memory/*.md`.

Kurallar:

- Büyük/küçük harf ayrımı yoktur. `İ`, `I`, `ı` ve `i` aynı harf sayılır.
- Sözcükler VE ile bağlanır. Bütün sözcükler aynı mesajda veya aynı satırda geçmelidir.
- 2 harften kısa sözcük atılır. En çok 6 sözcük kullanılır.

Sonuç kartında başlık, `makine · hesap · son eşleşme · N eşleşme · kaynaklar` satırı, alıntı ve kopyalama düğmeleri vardır. Hesap, eşleşmenin olduğu andaki hesaptır. En yeni eşleşme üsttedir. Panel en çok 30 sonuç, komut cevabı en çok 15 sonuç gösterir. "Aramayı kapat" sonuç bölümünü gizler.

Alıntı, komut veya SQL içinden gizli bilgi gösterebilir. `/oturum ara` cevabı çalışan oturumun transcript'ine girer.
```

Task 6 ölçümü farklı çıktıysa "Ölçüm" cümlesini ölçülen değerle yaz.

`local-mods/oturum/README.md` içinde ilk paragrafın altına:

```markdown
Panelde ve `/oturum ara <sorgu>` komutunda içerik araması vardır: transcript, devir notu ve memory, bütün makinelerde. Ayrıntı: `docs/oturum_mod.md`, "İçerikte arama".
```

Aynı dosyada "Dosyalar" listesini güncelle:

```markdown
- `bin/sessions.py`: oturumları ve devir notlarını tarar. `--json`, `--text`, `--all`, `--days N`, `--search SORGU`.
- `bin/content_search.py`: içerik araması: transcript, not, döküm ve memory dosyalarında eşleşme bulur.
- `bin/test_sessions.py`, `bin/test_content_search.py`: script testleri.
```

- [ ] **Step 2: Kurulum listesini ve test sayılarını güncelle**

`scripts/install_hooks.sh` içinde `MOD_FILES` satırında `oturum/bin/sessions.py` sözcüğünün önüne `oturum/bin/content_search.py ` ve `oturum/bin/test_sessions.py` sözcüğünün önüne `oturum/bin/test_content_search.py ` ekle.

Test sayılarını ölç:

Run: `cd local-mods/oturum/bin && python3 -m unittest discover -s . -p 'test_*.py' 2>&1 | tail -3`
Expected: `Ran 84 tests` ve `OK`. Sayı farklıysa ölçülen sayıyı kullan.

`EXPECT_SESSIONS_PY=51` satırını ölçülen sayıyla, `EXPECT_MOD_OTURUM=60` satırını Task 7 Step 5'teki sayıyla (66) değiştir.

- [ ] **Step 3: Doğrula**

Run: `scripts/verify.sh`
Expected: `verify: 9 ok, 0 failed, 0 skipped`.

- [ ] **Step 4: Commit ve push**

```bash
git add docs/oturum_mod.md local-mods/oturum/README.md scripts/install_hooks.sh
git commit -m "oturum: document content search, install the search module"
git push -q origin HEAD:main
```

Ana checkout'ta ve `local/machines.md` makinelerinde `git pull -q` çalıştır. Her clone'da `git status -sb` çıktısı `## main...origin/main` olmalı.

- [ ] **Step 5: Üç makinede kur**

Uzak makinelerde kurmadan önce o makinedeki `~/.claude/CLAUDE.md` dosyasını oku (memory: remote SSH machines).

Mac'te ana checkout'ta:

```bash
./install.sh
./install.sh --check
```

Her uzak makinede:

```bash
ssh -n <ssh argümanları> 'cd <repo yolu> && ./install.sh && ./install.sh --check'
```

Expected: her makinede `--check` farksız (in sync). Worktree'den `--check` çalıştırma: kurallar worktree yoluna göre "differs" görünür.

- [ ] **Step 6: Kullanıcıdan panelde denemesini iste**

Panel Desktop uygulamasında çizilir. Bu adımı kullanıcı yapar:

1. Desktop'ta `/oturum ara devir notu` çalıştır.
2. Panelde "Arama ..." başlığını, kartları ve makine hata satırlarını kontrol et.
3. Panelde arama kutusuna başka bir sözcük yaz, Enter'a bas.
4. "Aramayı kapat" düğmesine bas.

Kullanıcı sonucu bildirir: süre, sonuç sayısı, hata satırları.
