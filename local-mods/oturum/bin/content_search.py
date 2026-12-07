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
