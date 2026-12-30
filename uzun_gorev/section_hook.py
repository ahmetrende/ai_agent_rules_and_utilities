#!/usr/bin/env python3
"""PostToolBatch and Stop hook of one section. The runner registers it with --settings.

PostToolBatch gives the pending requests (istekler/) to the main thread. Stop sends back an
answer that ends too early: open jobs and no stop request, missing notes after a stop
request, or no new report in the report section. Every case has an upper bound, because a
section that cannot go on must be able to end. The runner looks at the list afterwards.

The script always exits 0. An error goes to olaylar.log and the section goes on.
"""
import json
import os
import sys

if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from uzun_gorev import prompts, worklist  # noqa: E402
from uzun_gorev.task import Task  # noqa: E402

MAX_OPEN_BLOCKS = 3  # in a row, without a closed job in between
ENDED_WORK = ("completed", "failed", "killed", "stopped")
# The watch that the artifact server arms when a page is published. Its entry in the Stop
# payload: {"type": "monitor", "status": "running", "description": "live updates for artifact
# <url> (auto-armed on publish)"}, without a "command". It never ends, so it is no running work.
# Same rule as JQ_BG in hooks/context-pressure.sh.
ARTIFACT_WATCH = "live updates for artifact"


def is_artifact_watch(work) -> bool:
    return (isinstance(work, dict) and work.get("type") == "monitor" and "command" not in work
            and str(work.get("description") or "").startswith(ARTIFACT_WATCH))


class SectionHook:
    def __init__(self, task: Task, section: int, report: bool) -> None:
        self.task, self.section, self.report = task, section, report
        self.path = task.path("istekler", "bolum-%d-stop" % section)
        # istendi: a stop request reached the section. The others count the blocked answers.
        self.memory = {"istendi": False, "acik_geri": 0, "acik": None, "not_geri": 0, "rapor_geri": 0}
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as handle:
                self.memory.update(json.load(handle))

    def _save(self, **changes) -> None:
        self.memory.update(changes)
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(self.memory, handle)

    def _requests(self) -> str:
        """Take the pending requests and return their text for the model."""
        texts = []
        for kind, text in self.task.take_requests():
            if kind == "mesaj":
                text = prompts.user_message(text)
            elif kind == "karar":
                text = prompts.decision_message(text, self.report)
            elif kind == "duraklat":
                text = prompts.stop_request(self.task, self.section, kind, self.report)
            if kind in prompts.STOP_KINDS:
                self._save(istendi=True)
            self.task.log("bölüm %d: istek iletildi (%s)" % (self.section, kind))
            texts.append(text)
        return "\n\n".join(texts)

    def post_tool_batch(self):
        text = self._requests()
        if not text:
            return None
        return {"hookSpecificOutput": {"hookEventName": "PostToolBatch", "additionalContext": text}}

    def stop(self, payload):
        reason = self._requests() or (self._report_reason() if self.report else self._work_reason(payload))
        if not reason:
            return None
        self.task.log("bölüm %d: biten cevap geri gönderildi" % self.section)
        return {"decision": "block", "reason": reason}

    def _report_reason(self) -> str:
        if self.memory["rapor_geri"] or self.task.report_is_new(self.section):
            return ""
        self._save(rapor_geri=1)
        return "Rapor yazılmadı. Raporu bu dosyaya yaz: %s" % self.task.path("rapor.md")

    def _work_reason(self, payload) -> str:
        still_open = worklist.counts(self.task.list_text())[worklist.OPEN]
        if not still_open:
            return ""
        if self.memory["istendi"]:
            missing = self._missing_notes()
            if not missing or self.memory["not_geri"]:
                return ""
            self._save(not_geri=1)
            return "Durmadan önce notları tamamla. Eksik: %s" % ". ".join(missing)
        running = [work for work in payload.get("background_tasks") or []
                   if not isinstance(work, dict)
                   or (work.get("status") not in ENDED_WORK and not is_artifact_watch(work))]
        if running:  # the end of the background work wakes the section again
            return ""
        # The next section gets these decisions in its first message and does what was denied here.
        waiting = [row.key for row in self.task.decided_rows()]
        still_open -= len(waiting)
        if not still_open:
            return ""
        last = self.memory["acik"]
        blocks = 0 if last is None or still_open < last else self.memory["acik_geri"]
        if blocks >= MAX_OPEN_BLOCKS:
            return ""
        self._save(acik_geri=blocks + 1, acik=still_open)
        skip = " İzin sisteminin reddettiği işleri atla: %s." % ", ".join(waiting) if waiting else ""
        return ("Listede %d açık iş var. Durma isteği gelmedi. İlk açık işten sür.%s "
                "Listeyi ve bulgu dosyalarını güncel tut." % (still_open, skip))

    def _missing_notes(self):
        handoff, detail, _ = prompts.note_paths(self.task, self.section)
        missing = []
        if not os.path.isfile(handoff) or not os.path.getsize(handoff):
            missing.append("devir notu yok: " + handoff)
        lines = set()
        if os.path.isfile(detail):
            with open(detail, encoding="utf-8", errors="replace") as handle:
                lines = {line.rstrip() for line in handle}
        headings = [heading for heading in prompts.HEADINGS if heading not in lines]
        if not lines:
            missing.append("detay notu yok: " + detail)
        elif headings:
            missing.append("detay notunda eksik başlıklar: " + ", ".join(headings))
        return missing


def main() -> None:
    folder = os.environ.get("UZUN_GOREV_KLASOR", "")
    if not os.path.isdir(folder):
        return
    task = Task(folder)
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        event = payload.get("hook_event_name")
        if payload.get("agent_id") or event not in ("PostToolBatch", "Stop"):
            return
        section = int(os.environ["UZUN_GOREV_BOLUM"])
        # The runner learns the window of the model here. The result event comes too late.
        task.save_window(section, (payload.get("context_window") or {}).get("context_window_size"))
        hook = SectionHook(task, section, os.environ.get("UZUN_GOREV_TUR") == "rapor")
        answer = hook.post_tool_batch() if event == "PostToolBatch" else hook.stop(payload)
        if answer:
            sys.stdout.buffer.write(json.dumps(answer, ensure_ascii=False).encode("utf-8", "replace"))
    except Exception as exc:  # a hook error must never stop the section
        task.log("bölüm hook'u hata verdi: %r" % exc)


if __name__ == "__main__":
    main()
