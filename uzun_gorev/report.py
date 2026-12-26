"""The short report: written after every section, without a model.

It makes the state of the night readable at any moment. The report section replaces it with
the full report and takes the duration, the limits and the denied calls from it.
"""
import collections
from typing import Any, Dict, List

from uzun_gorev import worklist
from uzun_gorev.task import Task, stamp

STATE_TEXT = {
    "kuyrukta": "Görev kuyrukta bekliyor.",
    "calisiyor": "Görev sürüyor.",
    "limit-bekliyor": "Görev 5 saatlik limitin açılmasını bekliyor. Limit açılınca kendisi sürer.",
    "haftalik-limit": "Görev haftalık limit tavanında durdu. Kendisi sürmez.",
    "karar-bekliyor": "Görev kararını bekliyor.",
    "duraklatildi": "Görevi kullanıcı duraklattı.",
    "durdu": "Görev durdu.",
    "iptal": "Görevi kullanıcı iptal etti.",
    "bitti": "Görev bitti.",
}
ROUNDING_POINTS = 2  # /usage and the limit events round in different ways
_ONES = ("", "i", "si", "ü", "ü", "i", "sı", "si", "i", "u")
_TENS = ("", "u", "si", "u", "ı", "si", "ı", "i", "i", "ı")


def suffix(number: int) -> str:
    """The number with its possessive ending: 3'ü, 6'sı, 40'ı."""
    if number % 10:
        ending = _ONES[number % 10]
    elif number % 100:
        ending = _TENS[number // 10 % 10]
    elif number % 1000:
        ending = "ü"  # yüz
    else:
        ending = "i" if number else "ı"  # bin, sıfır
    return "%d'%s" % (number, ending)


def summary(text: str) -> str:
    """One sentence about the list: "14 işin 11'i bitti, 2'si karar bekliyor, 1'i yapılamadı." """
    found = worklist.counts(text)
    parts = [(worklist.DONE, "%s bitti"), (worklist.QUESTION, "%s karar bekliyor"), (worklist.FAILED, "%s yapılamadı"),
             (worklist.OPEN, "%s açık")]
    said = [form % suffix(found[mark]) for mark, form in parts if found[mark]]
    if found[worklist.DROPPED]:
        ending = suffix(found[worklist.DROPPED])
        said.append(ending + ("ndan" if ending[-1] in "ıu" else "nden") + " vazgeçildi")
    return "%d işin %s." % (sum(found.values()), ", ".join(said)) if said else "Listede iş yok."


def _bullet(row: worklist.Row, link: bool = False) -> str:
    path = worklist.findings_path(row)
    title = row.text.split(" → ")[0]
    if link and path:
        return "- [%s](%s)" % (title, path)
    return "- " + row.text


def _denied(call: Dict[str, str]) -> str:
    text = ": ".join(part for part in (call.get("arac"), call.get("ne")) if part)
    return text + (". Neden: " + call["neden"] if call.get("neden") else "")


def _duration(seconds: float) -> str:
    minutes = int(seconds) // 60
    hours, minutes = divmod(minutes, 60)
    return "%d saat %d dakika" % (hours, minutes) if hours else "%d dakika" % minutes


def limit_growth(sections: List[Dict[str, Any]]) -> List[int]:
    """Points that the (5 hour, weekly) limits grew during the sections."""
    total = [0, 0]
    for number, section in enumerate(sections):
        following = sections[number + 1] if number + 1 < len(sections) else {}
        before = section.get("limit_once") or [None, None]
        after = section.get("limit_sonra") or following.get("limit_once") or [None, None]
        for index in (0, 1):
            if before[index] is not None and after[index] is not None:
                grown = after[index] - before[index]
                # A clearly lower value means that the window opened again: all of it is new.
                total[index] += after[index] if grown < -ROUNDING_POINTS else max(grown, 0)
    return total


def short_report(task: Task, now: float) -> str:
    state = task.state()
    text = task.list_text()
    rows = worklist.parse(text)
    sections = state.get("bolumler") or []
    lines = ["# Sabah raporu: %s" % task.settings["ad"], "", summary(text), "",
             STATE_TEXT.get(state.get("durum", ""), "")]
    lines += [state[key] for key in ("neden", "limit_uyarisi") if state.get(key)]
    lines += ["Rapor saati: %s TR." % stamp(now, "%Y-%m-%d %H:%M")]

    def block(title: str, items: List[str]) -> None:
        if items:
            lines.extend(["", "## " + title] + items)

    questions = [row for row in rows if row.mark == worklist.QUESTION]
    block("Kararını bekleyenler", [_bullet(row) for row in questions])
    block("Bulgular", [_bullet(row, link=True) for row in rows if row.mark == worklist.DONE])
    denied = collections.Counter(_denied(call) for section in sections for call in section.get("retler") or [])
    block("Yapılamayanlar", [_bullet(row, link=False) for row in rows if row.mark == worklist.FAILED]
          + ["- Reddedilen çağrı. %s (%d kez)" % item for item in denied.items()])
    block("Vazgeçilenler", [_bullet(row) for row in rows if row.mark == worklist.DROPPED])
    block("Açık işler", [_bullet(row) for row in rows if row.mark == worklist.OPEN])
    if state.get("basladi"):
        five, weekly = limit_growth(sections)
        block("Süre ve limit", [
            "- Süre: %s. Bölüm sayısı: %d." % (_duration(now - state["basladi"]), len(sections)),
            "- Bölümler sürerken 5 saatlik limit %d puan, haftalık limit %d puan arttı. "
            "Artışta aynı organizasyondaki başka oturumların payı da olabilir." % (five, weekly)])
    return "\n".join(lines) + "\n"
