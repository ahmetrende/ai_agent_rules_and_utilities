#!/usr/bin/env bash
# UserPromptSubmit, PostToolBatch and Stop hook: warn Claude when the main-thread context
# gets large. The same script serves all three events and answers with the event name it
# was called for, so a long tool loop gets the warning without waiting for the next user
# prompt.
#
# TARGET: Linux and macOS, one file. Bash 3.2 compatible. It never branches on
# uname: it probes each tool (sha1sum or shasum, tac or tail -r).
#
# Reads the hook payload from stdin, finds the newest main-thread assistant
# record in the transcript tail, and sums its input tokens. When that total
# first enters a new 100K bucket above the threshold, it injects a note that
# asks Claude to save memory, then write a per-session handoff file:
#   <project>/.claude/<session name>-handoff-<session_id>.md
# and leaves a pending marker for that session. handoff-load.sh (SessionStart)
# reads the markers after the user types /clear. The session name is the name the
# app shows for the session (without one: the project folder name).
# Inside a bucket, each new 10K step gets a one-line size note, so the final
# CLEAR or COMPACT line can name the current context size.
#
# Threshold (2026-11-23): CTX_PRESSURE_THRESHOLD when set. Otherwise 300000 tokens, or
# CTX_PRESSURE_WINDOW_PCT (default 60) percent of the session's context window when that
# is lower. The window comes from the usage mod (<config>/usage-feed/context-<id>.json);
# without the mod the threshold stays 300000, so a 200K window gets no warning.
#
# Handoff check (2026-11-07): once the pending marker exists, every reply that ends
# with the CLEAR or COMPACT line must update the handoff in the same turn. Each
# UserPromptSubmit of such a session stores the turn start (<state>/<session>.turn).
# On Stop, when the reply (last_assistant_message) holds the CLEAR or COMPACT line and
# the newest handoff of the session is older than the turn start (the stored time or
# the newest prompt or event record of the transcript, whichever is later), the hook
# sends the reply back once with decision "block". stop_hook_active stops a loop.
#
# Handoff time (2026-11-13): the CLEAR or COMPACT line names the handoff's last write
# time in Turkey time, as "handoff HH:MM". After the handoff request, each PostToolBatch
# that finds a newer write of the handoff (newer than the request and than the last
# note, <state>/<session>.hnote) tells Claude that time. On Stop, when the handoff was
# written in this turn but the line names no time or another time, the hook sends the
# reply back once with the right time. Turkey keeps UTC+3 all year (since 2016), so the
# hook adds TR_OFFSET and needs no zone file.
#
# Three files per handoff (2026-11-23): next to the handoff H sits a detail note D
# (<H without .md>.detay.md, written by the model, size target 12000 characters), and a hook writes a
# transcript dump X ($CFG/handoff-dumps/<H name>.transcript.md) with handoff-dump.py. A
# fresh session on another account, or Codex (which loads no memory), must go on without
# losing anything. D must hold the eight required headings (detail_missing). On a new write
# of H the hook adds the line "Ek dosyalar: ..." after the title, checks D and starts the
# dump. On Stop, a reply with the CLEAR or COMPACT line is also sent back once when D is
# missing or incomplete. The dump runs in the background (the hook timeout is short and a
# transcript can be tens of MB). HANDOFF_DUMP_SYNC=1 runs it in the foreground (tests).
# No python3, no handoff-dump.py or a dump error is logged and never stops the hook.
#
# Fresh notes (2026-12-22): on Stop, a reply with the CLEAR or COMPACT line is also sent back
# once when tool calls did work after the last write of the handoff, or between the last
# writes of the detail note and of the handoff (JQ_WORK says which calls count). The next
# session read such work as open. The note after a write of the handoff names an old D too.
# Early note (2027-01-02): the user saw two answers each time. So the first tool batch with work
# after the notes gets a "Notes check" note (early_note) while the turn still runs. When the
# model then leaves the notes as they are and no more work runs, the line passes. Reads through
# connectors (Slack, for example) are no work.
#
# One-click clear (2026-12-27): the first turn that ends above the threshold must leave the
# notes ready, so that the user can clear at once and the next session goes on. On Stop a reply
# without the CLEAR or COMPACT line is sent back once when its turn did work. When the notes
# are ready (handoff, complete detail note, no work after them, no running background work, no
# COMPACT line), the hook writes <state>/<session>.ready: {"handoff", "written", "tokens",
# "ts"}. The clear-flow mod draws its buttons from that file. Every other event of the main
# thread removes it. When only running background work or a wake-up holds the file back, the
# hook writes <state>/<session>.held: {"kinds", "ts"}, and the mod shows that reason. The
# watch that a published artifact arms is no such work (JQ_BG). Local slash commands such as
# /devam run no UserPromptSubmit hook (tested with 2.1.354), so /devam still finds the file.
# A turn that an event started (the result of background work) counts as work when the notes
# are older. Not sent back: a long task, running background work, a scheduled wake-up, and a
# reply that asks the user for the words "Devir notlarını yaz" (auto mode denied the write of a
# note). When the work changed nothing that the notes should say, the model may leave them: the
# reason offers that, <state>/<session>.asked holds the time, and the line in the second end
# then says that the notes are current.
#
# Bulk handoff (2026-11-25): a message from another session (or the user) that holds the
# fixed marker [oturum:toplu-devir] asks this session for its handoff at once. On
# UserPromptSubmit the hook then needs no threshold: it creates the pending marker, writes
# the bulk flag (<state>/<session>.bulk) and the turn start, and sends the same rules,
# paths and later checks as the threshold request, under a "Bulk handoff request" header.
# A session whose handoff is still current only touches the two notes (2026-12-14): the
# /oturum pane reads the file time to see that the request is done. The hook allows the touch
# only when the message holds [oturum:not-guncel <this session id>] (the pane saw at most 2
# minutes of activity after the note and the session idle) and both notes exist. In a worktree
# the touch goes to the files in <project>/.claude/: a touched draft would be newer than its
# target and promote_drafts would copy the old draft over it. A draft of the session that is not
# copied yet allows no touch (the touched target would look newer than the draft). A marker that
# does not apply gets a sentence that says to write both notes.
# The threshold reset (context below the threshold) keeps the pending marker, the turn file
# and the checks of such a turn while the bulk flag and the marker exist. The next
# UserPromptSubmit without the marker removes the bulk flag with the other files.
#
# Handoff ask (2026-12-17): a short prompt that asks for this session's handoff ("devir
# notunu yenile", "write the handoff") gets the same paths, rules and turn checks as the bulk
# request, with no threshold. Without them a session picked a name of its own
# (RDS-Inventory-handoff-20261217.md), and the /oturum pane, which finds a note only by the
# session id in its name, showed the session as closed with no note. "clear'a hazırlan" is the
# same ask (2026-12-27).
#
# Long tasks (2026-12-24): a pentest that the user started with "bitene kadar durma" took the
# 300K note for a reason to finish after 20 minutes. A prompt with #durma, or with a phrase of
# LONG_RE, makes the session a long task: <state>/<session>.long holds the path of its work
# list, "on" or "off" for the Stop check, and the open items at the last block. Then
#   - the note comes at 550000 tokens (CTX_PRESSURE_LONG_THRESHOLD), at most 80 percent of the
#     window, and asks for a pause, not for an end,
#   - on Stop, a reply that leaves open items ("- [ ]") in the list is sent back, again and
#     again while the list gets shorter. It passes with a line "DURAKLADI: ...", with running
#     background work, or when the user's prompt was a question or a stop,
#   - handoff-load.sh hands the flag and the list to the session after /clear.
# The flag goes away when the list has no open item. No compaction: the user chose that.
#
# Worktree drafts (2026-12-03): in a Desktop worktree session (cwd under
# <project>/.claude/worktrees/<wt>) the app refuses Write and Edit in <project>/.claude/. The
# requests and the Stop reason then name draft paths in <project>/.claude/worktrees/<wt>/.claude
# (same file names). Before the handoff note (PostToolBatch) and the Stop check, the hook copies
# the drafts of the session to <project>/.claude/ and removes them (promote_drafts), also when
# no request is open (since 2026-12-22: a compaction removes the request marker). A draft
# older than an existing target is kept and not copied. Same idea as usage-limit.sh.
#
# No set -e and no ERR trap. Every path exits 0 and errors go to the log.

umask 077

# A section of the long-task CLI (uzun_gorev/): its runner watches the context and the notes.
[ "${UZUN_GOREV-}" = "1" ] && exit 0

CFG="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
LOG="$CFG/hooks/context-pressure.log"
STATE_DIR="${CTX_PRESSURE_STATE_DIR:-$CFG/hooks/state}"
PENDING_DIR="$STATE_DIR/pending.d"
BUCKET=100000
STEP=10000
TAIL_LINES=500
TR_OFFSET=10800
BULK_MARKER='[oturum:toplu-devir]'
NOTE_CURRENT_PREFIX='[oturum:not-guncel '
HNOTE=""
LNOTE=""
# Phrases that ask for work without a stop. Measured on 5895 prompts of 30 days: 24 matches,
# all of them such a request. (ç|c) in place of a bracket: a bracket is one byte in the C locale.
LONG_RE="hi(ç|c) durma(dan)?([^[:alnum:]]|\$)"
LONG_RE="$LONG_RE|(bitmeden|(bitene|bitirene|bitinceye|bitirinceye|tamamlanana) kadar) (hi(ç|c) |sakın |asla )?durma([^[:alnum:]]|\$)"
LONG_RE="$LONG_RE|durmadan .{0,30}(bitir|yap|devam et|çalış|başla|ilerle|hallet)"
LONG_RE="$LONG_RE|(don't|do not|never) stop (until|till)|keep (going|working) (until|till)"
# "clear'a hazırlan": the user wants the notes for a clear. A negated verb is no ask. No
# bracket with a Turkish letter (see handoff_ask).
CLEAR_ASK_RE="(^|[^[:alnum:]])clear(('|’| )?y?(a|e)| için) +hazırlan"
CLEAR_NEG_RE="${CLEAR_ASK_RE}m(a([^[:alnum:]]|\$|y|d|z|m(ı|i)ş)|(ı|i)yor)"
# The words that denied_write_text asks the user for.
DENIED_WORDS='Devir notlarını yaz'
OPEN_ITEM_RE='^[[:space:]]*[-*] \[ \]'
case "$0" in */*) HOOK_DIR="${0%/*}" ;; *) HOOK_DIR="." ;; esac
DUMP_PY="$HOOK_DIR/handoff-dump.py"
DETAIL_HEADINGS='## Decisions and reasons
## User requests in their words
## Open tasks
## Background jobs
## Ruled out and why
## Lessons learned
## Memory changes
## Environment'

mkdir -p "${LOG%/*}" 2>/dev/null

# Strip control characters and cap the length of a value before it is logged.
clean() {
    printf '%s' "$1" | tr -d '\000-\037\177' | cut -c1-"${2:-200}"
}

log() {
    printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" >> "$LOG" 2>/dev/null
}

# Keep the log under 1 MB: when it is larger, keep the last 200 lines.
trim_log() {
    local size
    [ -f "$LOG" ] || return 0
    size=$(wc -c < "$LOG" 2>/dev/null | tr -d ' ')
    case "$size" in ''|*[!0-9]*) return 0 ;; esac
    if [ "$size" -gt 1048576 ]; then
        tail -n 200 "$LOG" > "$LOG.tmp.$$" 2>/dev/null \
            && mv -f "$LOG.tmp.$$" "$LOG" 2>/dev/null
    fi
}

sha1_16() {
    if command -v sha1sum >/dev/null 2>&1; then
        printf '%s' "$1" | sha1sum | cut -c1-16
    else
        printf '%s' "$1" | shasum -a 1 | cut -c1-16
    fi
}

reverse_lines() {
    if command -v tac >/dev/null 2>&1; then tac; else tail -r; fi
}

# Project name for the handoff file name: last path segment, safe characters only.
proj_name() {
    local b n
    b="${1%/}"
    b="${b##*/}"
    n=$(printf '%s' "$b" | tr -c 'A-Za-z0-9_-' '_' | cut -c1-40)
    [ -n "$n" ] || n="proje"
    printf '%s' "$n"
}

# One string or number field of the payload; empty for anything else.
jget() {
    jq -r --arg k "$1" '
        if type == "object" then
            (.[$k] | if type == "string" or type == "number" then tostring else empty end)
        else empty end' <<<"$input"
}

file_mtime() {
    local m
    m=$(stat -c %Y "$1" 2>/dev/null)
    if [ -n "$m" ]; then printf '%s' "$m"; return 0; fi
    m=$(stat -f %m "$1" 2>/dev/null)
    if [ -n "$m" ]; then printf '%s' "$m"; return 0; fi
    return 1
}

# Detail note D of a handoff H: <H without .md>.detay.md in the same folder. The handoff
# globs end in "-handoff-<id>.md", so D is never taken for a handoff.
detail_path() { # handoff path
    printf '%s' "${1%.md}.detay.md"
}

# Transcript dump X of a handoff: written by handoff-dump.py, never by the model.
dump_path() { # handoff path
    printf '%s' "$CFG/handoff-dumps/$(basename "${1%.md}").transcript.md"
}

# The required headings of D that the file lacks, joined by ", " (all of them when the
# file does not exist). Pure bash and grep: it works without python3.
detail_missing() { # detail note path
    local f="$1" h out
    out=""
    while IFS= read -r h; do
        [ -n "$h" ] || continue
        if [ ! -f "$f" ] || ! grep -q -x -F -- "$h" "$f" 2>/dev/null; then
            out="${out:+$out, }$h"
        fi
    done <<EOF
$DETAIL_HEADINGS
EOF
    printf '%s' "$out"
}

# Empty when D is complete, else "does not exist" or "misses sections: ...".
detail_state() { # detail note path
    local m
    m=$(detail_missing "$1")
    [ -n "$m" ] || return 0
    if [ -f "$1" ]; then printf 'misses sections: %s' "$m"; else printf 'does not exist'; fi
}

# The line after the title of H. The loader and the next session read it.
extras_line() { # handoff path
    printf 'Ek dosyalar: detay notu %s · tam döküm %s' "$(detail_path "$1")" "$(dump_path "$1")"
}

# Put the "Ek dosyalar" line right after the title line of H, after the "Son güncelleme:"
# line when there is one. An older "Ek dosyalar" line is replaced, never doubled. A file
# that is already right is not rewritten (a rewrite would change its write time).
add_extras_line() { # handoff path
    local f="$1" line second third have
    [ -f "$f" ] || return 1
    line=$(extras_line "$f")
    second=$(sed -n 2p "$f" 2>/dev/null)
    third=$(sed -n 3p "$f" 2>/dev/null)
    case "$second" in "Son güncelleme:"*) have="$third" ;; *) have="$second" ;; esac
    [ "$have" = "$line" ] && return 0
    awk -v line="$line" '
        function put() { if (!done) { print line; done = 1 } }
        NR == 1 { print; next }
        /^Ek dosyalar:/ { next }
        NR <= 3 && !done && /^Son güncelleme:/ { print; put(); next }
        { put(); print }
        END { put() }' "$f" > "$f.tmp.$$" 2>/dev/null \
        && cat "$f.tmp.$$" > "$f" 2>/dev/null
    rm -f "$f.tmp.$$" 2>/dev/null
    return 0
}

# Run handoff-dump.py. Any failure is logged. Same function body in usage-limit.sh.
dump_run() { # transcript, out, title
    local err
    err=$(python3 "$DUMP_PY" --transcript "$1" --out "$2" --session "$session" \
        --project "$proj" --title "$3" --config "$CFG" 2>&1 >/dev/null </dev/null) \
        || log "handoff dump failed: $(clean "$err" 300)"
}

# Write the transcript dump of a handoff. It runs in the background, unless
# HANDOFF_DUMP_SYNC=1. No python3 or no script: logged once per session.
start_dump() { # handoff path
    local x title mark
    mark="$STATE_DIR/$session.nodump"
    if ! command -v python3 >/dev/null 2>&1 || [ ! -f "$DUMP_PY" ]; then
        if [ ! -e "$mark" ]; then
            mkdir -p "$STATE_DIR" 2>/dev/null
            : > "$mark" 2>/dev/null
            log "handoff dump skipped for $(clean "$session" 60): python3 or $(clean "$DUMP_PY" 160) is missing"
        fi
        return 0
    fi
    x=$(dump_path "$1")
    title=$(session_title "$transcript")
    [ -n "$title" ] || title=$(name_part "" "$proj")
    if [ "${HANDOFF_DUMP_SYNC:-}" = "1" ]; then
        dump_run "$transcript" "$x" "$title"
    else
        ( dump_run "$transcript" "$x" "$title" ) >/dev/null 2>&1 </dev/null &
    fi
    return 0
}

# The session name the user sees in the app. Order: the payload's session_title, the
# newest customTitle record of the transcript (the sidebar title, renames included),
# CLAUDE_CODE_SESSION_NAME (set by the Desktop app at launch, seen in SSH sessions),
# the newest aiTitle record. Empty when none is set. Same function in usage-limit.sh.
session_title() { # transcript path
    local t m
    t=$(jget session_title)
    if [ -z "$t" ] && [ -n "$1" ] && [ -r "$1" ]; then
        m=$(grep -o '"customTitle":"[^"]*"' "$1" 2>/dev/null | tail -n 1)
        [ -n "$m" ] && t=$(printf '{%s}' "$m" | jq -r '.customTitle // empty' 2>/dev/null)
    fi
    [ -n "$t" ] || t="${CLAUDE_CODE_SESSION_NAME:-}"
    if [ -z "$t" ] && [ -n "$1" ] && [ -r "$1" ]; then
        m=$(grep -o '"aiTitle":"[^"]*"' "$1" 2>/dev/null | tail -n 1)
        [ -n "$m" ] && t=$(printf '{%s}' "$m" | jq -r '.aiTitle // empty' 2>/dev/null)
    fi
    printf '%s' "$t" | LC_ALL=C tr -d '\000-\037\177'
}

# Session name to the first part of the handoff file name: Turkish letters to ASCII,
# every other character outside A-Z a-z 0-9 _ - to "-", case kept, at most 50
# characters. Without a session name: the project folder name.
name_part() { # session name, project dir
    local s
    s=$(printf '%s' "$1" | sed -e 's/ç/c/g' -e 's/Ç/C/g' -e 's/ğ/g/g' -e 's/Ğ/G/g' \
        -e 's/ı/i/g' -e 's/İ/I/g' -e 's/ö/o/g' -e 's/Ö/O/g' -e 's/ş/s/g' -e 's/Ş/S/g' \
        -e 's/ü/u/g' -e 's/Ü/U/g' | LC_ALL=C tr -c 'A-Za-z0-9_-' '-' | tr -s '-' | cut -c1-50)
    while [ "${s#-}" != "$s" ]; do s="${s#-}"; done
    while [ "${s%-}" != "$s" ]; do s="${s%-}"; done
    [ -n "$s" ] || s=$(proj_name "$2")
    printf '%s' "$s"
}

# Handoff path of a session: <project>/.claude/<name part>-handoff-<session id>.md.
# The hooks find the file by session id. A file of this session under another name (an
# older session name, the project folder name, or the older handoff-<session id>.md) is
# renamed to this path, so the file follows the name in the app. When the target
# exists too, nothing is renamed. Same function in usage-limit.sh.
resolve_handoff() { # project dir, name part, session id
    local want f have ht t
    want="$1/.claude/$2-handoff-$3.md"
    have=""
    ht=-1
    for f in "$1/.claude/"*-handoff-"$3".md "$1/.claude/handoff-$3.md"; do
        [ -f "$f" ] && [ "$f" != "$want" ] || continue
        t=$(file_mtime "$f")
        case "$t" in ''|*[!0-9]*) t=0 ;; esac
        if [ "$t" -gt "$ht" ]; then have="$f"; ht="$t"; fi
    done
    if [ -n "$have" ] && [ ! -e "$want" ]; then
        if mv "$have" "$want" 2>/dev/null; then
            log "handoff renamed to the session name: $(clean "${have##*/}" 120) -> $(clean "${want##*/}" 120)"
            # The detail note follows its handoff.
            if [ -f "$(detail_path "$have")" ] && [ ! -e "$(detail_path "$want")" ]; then
                mv "$(detail_path "$have")" "$(detail_path "$want")" 2>/dev/null \
                    || log "could not rename the detail note of $(clean "${have##*/}" 120)"
            fi
        else
            log "could not rename handoff $(clean "$have" 200)"
            want="$have"
        fi
    fi
    printf '%s' "$want"
}

# Hook output: <event name> <note for Claude>. A pending handoff time note (HNOTE) is
# added to the note, so one run gives one JSON object.
emit() {
    local msg="$2"
    if [ -n "$LNOTE" ]; then
        msg="${LNOTE}${msg:+
$msg}"
        LNOTE=""
    fi
    if [ -n "$HNOTE" ]; then
        msg="${msg:+$msg
}$HNOTE"
        HNOTE=""
    fi
    jq -n -c --arg ev "$1" --arg msg "$msg" \
        '{hookSpecificOutput: {hookEventName: $ev, additionalContext: $msg}}' \
        || log "could not build output JSON"
}

# jq definitions for transcript records. Same text in handoff-load.sh.
# kind: "prompt" (a message of the user), "event" (a turn that the app or a tool
# started: task notification, CI event, side-session event, message from another
# session, automatic check, or a record that holds only system reminders) or "skip"
# (tool results, meta records, compact summaries, command output, interruptions).
# ts19: the timestamp cut to whole seconds, "YYYY-MM-DDTHH:MM:SSZ", or "".
JQ_KIND='
def ts19: (.timestamp // "") | if type == "string" and length >= 19 then .[0:19] + "Z" else "" end;
def text_of: ((try .message.content catch null) // "")
    | if type == "string" then .
      elif type == "array" then ([.[]? | select(type == "object" and .type == "text") | (.text // "") | strings] | join("\n"))
      else "" end;
def bare: text_of | gsub("<system-reminder>[\\s\\S]*?</system-reminder>"; "") | sub("^\\s+"; "");
def kind:
    if type != "object" or .type != "user" or .isMeta == true or .isCompactSummary == true or .isSidechain == true then "skip"
    else (text_of | sub("^\\s+"; "")) as $t
        | if $t == "" then "skip"
          elif ($t | test("^(<local-command-|<bash-stdout>|<bash-stderr>|\\[Request interrupted|\\[Image: )")) then "skip"
          elif ($t | test("^(<task-notification>|<ci-monitor-event>|<side-sessions-event>|<~?cross-session-message|\\[AUTOMATIC CHECK|\\[OTOMATİK KONTROL)")) then "event"
          elif bare == "" then "event"
          else "prompt" end
    end;
'

# jq definition for a tool call that did work: something the handoff notes should know.
# Left out: reads and searches, the app's task list and usage tools, writes of the notes and
# of memory files, Bash commands on a handoff file, and a plain date. at: the time of a
# record in epoch seconds, or nothing. Same text in usage-limit.sh.
JQ_WORK='
def at: (.timestamp // "") | if type == "string" and length >= 19 then (.[0:19] + "Z" | fromdateiso8601) else empty end;
# is_read: a read through a connector or the web. A name that also holds a writing verb, and a
# plain "query" (a db server can write with it), is work (2027-01-02: one slack_read_thread
# after the notes sent a reply with the CLEAR line back).
def is_read: test("^Web(Search|Fetch)$")
    or (test("^mcp__.+_(read|search|list|get|describe)(_|$)")
        and (test("_(add|create|update|delete|remove|set|send|move|edit|write|run|apply|execute)(_|$)") | not));
def is_work:
    (.name // "" | tostring) as $n
    | ((try .input.file_path catch null) // "" | tostring) as $f
    | ((try .input.command catch null) // "" | tostring) as $c
    | if ($n | test("^(Read|Glob|Grep|NotebookRead|ToolSearch|MarkChapter|SendUserFile)$|^mcp__ccd_(turn|view)__|^mcp__ccd_session__mark_chapter$|^mcp__ccd_session_mgmt__((get|list)_|clear_session$)")) then false
      elif $n == "Write" or $n == "Edit" then ($f | test("(^|[-/])handoff-[^/]*$|/memory/[^/]*$") | not)
      elif $n == "Bash" then ($c | test("(^|[-/])handoff-|^\\s*(TZ=\\S+ +)?date( [^;&|]*)?$") | not)
      else ($n | is_read | not) end;
# denied: the result of a call that auto mode refused. That call never ran, so it is no work
# (2026-12-30: one refused call after the notes sent a reply with the CLEAR line back).
def result_text: (.content // "")
    | if type == "string" then .
      elif type == "array" then ([.[]? | select(type == "object") | (.text // "") | strings] | join("\n"))
      else "" end;
def denied: type == "object" and .type == "tool_result" and .is_error == true
    and (result_text | test("^\\s*Permission for this action was denied by the Claude Code auto mode classifier"));
# work_ids: the ids of the tool calls of the main thread that did work after $a and up to $b
# (0: no end), without the refused ones. The input is the transcript records.
def work_ids($a; $b):
    reduce (inputs | fromjson? | select(type == "object")) as $d ({no: [], w: []};
        if $d.type == "user" then
            .no += [$d | (try .message.content catch null) | arrays | .[] | select(denied) | (.tool_use_id // "") | strings]
        elif $d.type == "assistant" and $d.isSidechain != true then
            .w += [$d | at as $t | select($t > $a and ($b == 0 or $t <= $b))
                   | (try .message.content catch null) | arrays | .[] | select(type == "object" and .type == "tool_use")
                   | select(is_work) | (.id // "" | tostring)]
        else . end)
    | . as $s | [$s.w[] | . as $i | select(any($s.no[]; . == $i) | not)];
'

# How many tool calls of the main thread did work after one time and up to another
# (0: no end). Counts in the last TAIL_LINES lines of the transcript.
work_calls() { # transcript, after (epoch), until (epoch or 0)
    { tail -n "$TAIL_LINES" "$1" 2>/dev/null; echo; } \
        | jq -R -n -r --argjson a "$2" --argjson b "$3" "$JQ_WORK"'work_ids($a; $b) | length' 2>/dev/null
}

# True when a line of the reply is the CLEAR or COMPACT line this hook asks for,
# for example "CLEAR ~420K tokens: …". Leading markdown marks are allowed.
has_clear_line() { # reply text
    printf '%s\n' "$1" | sed -e 's/^[[:space:]>*_`#-]*//' \
        | grep -E -q '^(CLEAR|COMPACT)([^A-Za-z].*)?~ ?[0-9]+K'
}

# CLEAR or COMPACT: the first word of the last such line of the reply.
line_kind() { # reply text
    printf '%s\n' "$1" | sed -e 's/^[[:space:]>*_`#-]*//' \
        | grep -E '^(CLEAR|COMPACT)([^A-Za-z].*)?~ ?[0-9]+K' | tail -n 1 | grep -o -E '^(CLEAR|COMPACT)'
}

# Epoch seconds to HH:MM in Turkey time (UTC+3 all year).
tr_hhmm() {
    jq -n -r --argjson t "$1" --argjson o "$TR_OFFSET" '($t + $o) | todate | .[11:16]' 2>/dev/null
}

# Newest handoff file of a session. Sets NH_T (its mtime, 0 when there is none) and NH_F.
newest_handoff() { # project dir, session id
    local f t
    NH_T=0
    NH_F=""
    for f in "$1/.claude/"*-handoff-"$2".md "$1/.claude/handoff-$2.md"; do
        [ -f "$f" ] || continue
        t=$(file_mtime "$f")
        case "$t" in ''|*[!0-9]*) t=0 ;; esac
        if [ "$t" -gt "$NH_T" ]; then NH_T="$t"; NH_F="$f"; fi
    done
}

# The time that the last CLEAR or COMPACT line of the reply gives for the handoff
# ("handoff 14:32", "handoff güncel (14:32)"), as HH:MM. Empty when it gives none.
line_handoff_time() { # reply text
    local line said
    line=$(printf '%s\n' "$1" | sed -e 's/^[[:space:]>*_`#-]*//' \
        | grep -E '^(CLEAR|COMPACT)([^A-Za-z].*)?~ ?[0-9]+K' | tail -n 1)
    said=$(printf '%s\n' "$line" | grep -o -i -E 'handoff[^0-9]{0,40}[0-9]{1,2}:[0-9]{2}' \
        | tail -n 1 | grep -o -E '[0-9]{1,2}:[0-9]{2}$')
    [ "${#said}" -eq 4 ] && said="0$said"
    printf '%s' "$said"
}

# PostToolBatch after the handoff request: when the handoff was written after the
# request and after the last note, put its write time in HNOTE. Uses the globals of main.
handoff_note() {
    local since seen hm t dm
    since=$(cat "$pending" 2>/dev/null)
    [[ $since =~ $re_num ]] || return 0
    newest_handoff "$proj" "$session"
    [ "$NH_T" -gt 0 ] && [ "$NH_T" -ge "$since" ] || return 0
    seen=$(cat "$STATE_DIR/$session.hnote" 2>/dev/null)
    [[ $seen =~ $re_num ]] || seen=0
    [ "$NH_T" -gt "$seen" ] || return 0
    hm=$(tr_hhmm "$NH_T")
    [ -n "$hm" ] || return 0
    # The extras line is a write too: read the write time again, so that the time in the
    # note is the file's own and the next batch does not see a new write.
    add_extras_line "$NH_F" || log "could not add the extras line to $(clean "$NH_F" 200)"
    t=$(file_mtime "$NH_F")
    if [[ $t =~ $re_num ]] && [ "$t" -ge "$NH_T" ]; then
        NH_T="$t"
        hm=$(tr_hhmm "$NH_T")
        [ -n "$hm" ] || return 0
    fi
    printf '%s\n' "$NH_T" > "$STATE_DIR/$session.hnote" 2>/dev/null \
        || log "could not write handoff time $(clean "$session" 60)"
    HNOTE="Handoff time: ${NH_F} was last written at ${hm} Turkey time (UTC+3). When this reply ends with the CLEAR or COMPACT line, write that time in it as \"handoff ${hm}\". After another write of the handoff this hook gives the new time."
    dm=$(detail_missing "$(detail_path "$NH_F")")
    if [ -n "$dm" ]; then
        HNOTE="${HNOTE}
Detail note $(detail_path "$NH_F"): missing sections: ${dm}. Write it before the CLEAR or COMPACT line."
    else
        dm=$(detail_age_text "$NH_F" "$NH_T")
        [ -n "$dm" ] && HNOTE="${HNOTE}
${dm# }"
    fi
    start_dump "$NH_F"
}

# PostToolBatch: work ran after the last write of the handoff, or in a turn that started after
# it. Say so while the turn still runs (HNOTE), once for each write and turn: the notes are then
# current before the answer, and the Stop hook does not have to send the answer back.
# <state>/<session>.early holds the time that the work is counted from, and the time of the
# note. Uses the globals of main.
early_note() {
    local since p base seen n what leave
    [ -z "$HNOTE" ] && [ ! -f "$STATE_DIR/$session.long" ] || return 0
    since=$(cat "$pending" 2>/dev/null)
    [[ $since =~ $re_num ]] || return 0
    newest_handoff "$proj" "$session"
    [ "$NH_T" -gt 0 ] && [ "$NH_T" -ge "$since" ] || return 0
    p=$(cat "$STATE_DIR/$session.turn" 2>/dev/null)
    [[ $p =~ $re_num ]] || p=0
    base="$NH_T"
    what=", and this turn did work after it."
    leave=" If the work changed nothing that the notes should say, leave the notes as they are."
    if [ "$p" -gt "$NH_T" ]; then
        base="$p"
        what=", before this turn started, and this turn did work."
        leave=""
    fi
    read -r seen n <<<"$(cat "$STATE_DIR/$session.early" 2>/dev/null)"
    [ "$seen" = "$base" ] && return 0
    n=$(work_calls "$transcript" "$base" 0)
    [[ $n =~ $re_num ]] && [ "$n" -gt 0 ] || return 0
    printf '%s %s\n' "$base" "$(date +%s)" > "$STATE_DIR/$session.early" 2>/dev/null \
        || { log "could not write the early note time of $(clean "$session" 60)"; return 0; }
    log "batch: notes older than the work in $session, told before the answer"
    HNOTE="Notes check: the handoff ${NH_F} was last written at $(tr_hhmm "$NH_T") Turkey time${what} Go on with the work. As the last step before the final answer, bring the detail note $(detail_path "$NH_F") and the handoff up to date with all work of this turn, and end the answer with the CLEAR or COMPACT line.${leave} A Stop hook sends an answer with older notes back, and then the user sees two answers."
}

# True when the early note named this write of the handoff and no work ran since: the model
# left the notes as they are, and the line says that they are current.
told_early() { # handoff mtime
    local base at n
    read -r base at <<<"$(cat "$STATE_DIR/$session.early" 2>/dev/null)"
    [ "$base" = "$1" ] && [[ $at =~ $re_num ]] || return 1
    n=$(work_calls "$transcript" "$at" 0)
    [ "$n" = "0" ]
}

# The sentence about a detail note that is older than the handoff while work ran between
# the two, or nothing. Same words in usage-limit.sh.
detail_age_text() { # handoff path, handoff mtime
    local d dm n
    d=$(detail_path "$1")
    dm=$(file_mtime "$d")
    [[ $dm =~ $re_num ]] && [ "$dm" -lt "$2" ] || return 0
    n=$(work_calls "$transcript" "$dm" "$2")
    [[ $n =~ $re_num ]] && [ "$n" -gt 0 ] || return 0
    printf '%s' " The detail note ${d} was last written at $(tr_hhmm "$dm") Turkey time, before the handoff, and ${n} tool call(s) did work between the two. Bring the detail note up to date (open tasks, background jobs, environment), so that it does not contradict the handoff."
}

# Work that the notes do not hold yet (2026-12-22), as sentences, or nothing: tool calls
# after the last write of the handoff, and a detail note that is older than the handoff.
stale_notes_text() { # handoff path, handoff mtime
    local n
    n=$(work_calls "$transcript" "$2" 0)
    if [[ $n =~ $re_num ]] && [ "$n" -gt 0 ]; then
        printf '%s' " After the last write of the handoff at $(tr_hhmm "$2") Turkey time, ${n} tool call(s) did work. Add to the handoff and to the detail note what they changed. If they changed nothing that the notes should say, leave the notes as they are."
    fi
    detail_age_text "$1" "$2"
}

# The text of the reply that ends the turn. Uses the globals of main.
last_reply() {
    local msg
    msg=$(jq -r '.last_assistant_message // empty | strings' <<<"$input" 2>/dev/null)
    if [ -z "$msg" ]; then
        # Versions without last_assistant_message: the newest assistant text record.
        msg=$({ tail -n "$TAIL_LINES" "$transcript"; echo; } | reverse_lines | jq -R -n -r '
            first(inputs | fromjson?
                  | select(type == "object" and .type == "assistant" and (.isSidechain != true))
                  | [(.message.content // [])[]? | select(type == "object" and .type == "text") | (.text // "") | strings]
                  | select(length > 0) | join("\n")) // empty' 2>/dev/null)
    fi
    printf '%s' "$msg"
}

# True when the prompt asks for work without a stop. The phrases count only in a prompt of at
# most 3000 characters (a long paste can quote them), the marker #durma in any prompt.
long_ask() { # prompt
    grep -q -E '(^|[[:space:]])#durma([^[:alnum:]_-]|$)' <<<"$1" && return 0
    [ "${#1}" -le 3000 ] || return 1
    grep -q -i -E "$LONG_RE" <<<"$1"
}

long_save() { # list path, on or off, open items at the last block
    mkdir -p "$STATE_DIR" 2>/dev/null && chmod 700 "$STATE_DIR" 2>/dev/null
    printf '%s\n%s\n%s\n' "$1" "$2" "$3" > "$STATE_DIR/$session.long" 2>/dev/null \
        || log "could not write the long-task flag of $(clean "$session" 60)"
}

# UserPromptSubmit: start a long task (LNOTE gets its rules), or turn the Stop check of a
# running one on or off. Events leave it as it is. Uses the globals of main.
long_prompt() {
    local prompt list dd on
    prompt=$(jget prompt)
    case "$prompt" in ''|'<'*|'[oturum:'*|'[AUTOMATIC CHECK'*|'[OTOMATİK KONTROL'*) return 0 ;; esac
    list=$(head -n 1 "$STATE_DIR/$session.long" 2>/dev/null)
    if long_ask "$prompt"; then
        if [ -z "$list" ]; then
            dd=$(draft_dir)
            list="${dd:-$proj/.claude}/$(name_part "$(session_title "$transcript")" "$proj")-uzun-gorev-$session.md"
            log "long task: $(clean "$session" 60)"
        fi
        long_save "$list" on ""
        IFS= read -r -d '' LNOTE <<EOF
Long task: the user asked for work without a stop until everything is done. If the prompt does not ask for that, ignore this note.
1. Before the work starts, write the work list to ${list}: one line per item, '- [ ]' for open, '- [x]' for done, '- [-]' for dropped by the user. List every item that the request needs at full depth. Write findings and results under their item as soon as you have them. Never commit this file.
2. Do not finish early, leave out items or lower the depth to save context. The context note of this hook comes later than usual in this session.
3. Give broad reading and independent items to subagents, within the user's subagent rules. Each one writes its result to a file and returns a short summary, so that the main context stays small.
4. End the turn only when the list has no '- [ ]' line. A pause is allowed for a decision that only the user can make, for a usage limit, for the context note, or when the user stops you: then end with a line that starts with 'DURAKLADI:' and gives the reason and the number of open items. A pause is never a final report.
A Stop hook reads the list and sends an early end back.
EOF
        return 0
    fi
    [ -n "$list" ] || return 0
    on=on
    if [[ "$prompt" == *"?"* ]] || grep -q -i -E '^[[:space:]]*(dur|bekle|stop|iptal|vazgeç|bırak)([^[:alnum:]]|$)' <<<"$prompt"; then
        on=off
    fi
    long_save "$list" "$on" ""
}

# Stop: send a reply back that ends a long task with open items. True when it was sent back.
# Uses the globals of main.
long_check() {
    local list on last open active what
    [ -f "$STATE_DIR/$session.long" ] || return 1
    { IFS= read -r list; IFS= read -r on; IFS= read -r last; } < "$STATE_DIR/$session.long"
    open=-1
    [ -f "$list" ] && open=$(grep -c -E "$OPEN_ITEM_RE" "$list" 2>/dev/null)
    if [ "$open" -eq 0 ]; then
        rm -f "$STATE_DIR/$session.long"
        log "long task done: $(clean "$session" 60)"
        return 1
    fi
    [ "$on" = "on" ] || return 1
    # Work in the background wakes the session again: this is no end. The watch of a published
    # artifact never ends, so it does not count (JQ_BG).
    [ "$(jq -r "$JQ_BG"'[(.background_tasks // [])[] | select(watcher | not)] | length' <<<"$input" 2>/dev/null)" = "0" ] || return 1
    last_reply | sed -e 's/^[[:space:]>*_`#-]*//' | grep -q '^DURAKLADI' && return 1
    active=$(jq -r '.stop_hook_active == true' <<<"$input" 2>/dev/null)
    if [ "$active" = "true" ] && [ -n "$last" ]; then
        # Sent back in this turn already: go on only while the list gets shorter (or was
        # written at last), so that the hook never holds a session in a loop.
        if [ "$open" -ge "$last" ] && [ "$last" -ne -1 -o "$open" -eq -1 ]; then
            log "long task: no progress in $(clean "$session" 60), turn ends with $open open item(s)"
            return 1
        fi
    fi
    long_save "$list" on "$open"
    if [ "$open" -eq -1 ]; then
        what="this long task has no work list yet. Write ${list} with every item that the request needs at full depth ('- [ ]' open, '- [x]' done), then do the open items."
    else
        what="${open} open item(s) are left in ${list}. Go on with the first open item, at the same depth."
    fi
    jq -n -c --arg r "Long task check (context-pressure hook): the user asked for work without a stop, and ${what} Do not shorten items to close them. Mark an item done only when its work is done. If you must pause (a decision only the user can make, a usage limit, the context note, or the user stopped you or asked for something else), end the reply with a line that starts with 'DURAKLADI:' and gives the reason and the number of open items." \
        '{decision: "block", reason: $r}' \
        || { log "could not build output JSON"; return 1; }
    log "long task: $open open item(s) in $(clean "$session" 60), reply sent back"
    return 0
}

# Print the Stop decision that sends the reply back, and log it. False when it failed.
# A third argument says that the reason lets the model leave the notes as they are.
send_back() { # reason, log text, [may leave]
    jq -n -c --arg r "$1" '{decision: "block", reason: $r}' \
        || { log "could not build output JSON"; return 1; }
    if [ -n "${3:-}" ]; then date +%s; else echo 0; fi > "$STATE_DIR/$session.asked" 2>/dev/null
    log "stop: $2, reply sent back"
}

# "<epoch seconds> <kind>": when the turn started (0: not known), and "prompt" or "event" for
# the record that started it. The time is the one stored by UserPromptSubmit, or the newest
# prompt or event record of the transcript when that is later. A turn longer than the
# transcript tail that got the handoff request itself has neither: then the time of the
# request counts. Uses the globals of main.
turn_start() {
    local p p_tr kind
    p=$(cat "$STATE_DIR/$session.turn" 2>/dev/null)
    [[ $p =~ $re_num ]] || p=0
    read -r p_tr kind <<<"$({ tail -n "$TAIL_LINES" "$transcript"; echo; } | reverse_lines | jq -R -n -r "$JQ_KIND"'
        first(inputs | fromjson? | select(type == "object") | kind as $k | select($k != "skip")
              | ts19 | select(. != "") | "\(fromdateiso8601 | floor) \($k)") // empty' 2>/dev/null)"
    [[ $p_tr =~ $re_num ]] && [ "$p_tr" -gt "$p" ] && p="$p_tr"
    if [ "$p" -eq 0 ]; then
        p=$(cat "$pending" 2>/dev/null)
        [[ $p =~ $re_num ]] || p=0
    fi
    printf '%s %s' "$p" "$kind"
}

# Stop, a reply with the CLEAR or COMPACT line: send it back when the notes do not match the
# line. True when it was sent back. Uses the variables of stop_check.
line_check() {
    local title name want what reason hm said dt

    if [ "$h" -ge "$p" ]; then
        # Written in this turn: the line must give its write time (Turkey time).
        hm=$(tr_hhmm "$h")
        [ -n "$hm" ] || return 1
        said=$(line_handoff_time "$msg")
        if [ "$said" != "$hm" ]; then
            if [ -z "$said" ]; then what="gives no handoff time"; else what="says handoff ${said}"; fi
            reason="Handoff time check (context-pressure hook): the CLEAR or COMPACT line of this reply ${what}, but the handoff ${hf} was last written at ${hm} Turkey time (UTC+3). The line shows the user when the handoff was written, so it must say \"handoff ${hm}\". End the reply with the CLEAR or COMPACT line again, alone, with \"handoff ${hm}\" in it: do not repeat the rest of the reply.$(detail_reason_tail "$hf" "$ds")${st}"
            send_back "$reason" "handoff time in the line is '$(clean "$said" 5)', not ${hm}, in $session"
            return
        fi
        if [ -n "$ds" ]; then
            reason="Detail note check (context-pressure hook): this reply ends with the CLEAR or COMPACT line, but the detail note $(detail_path "$hf") ${ds}. A fresh session on another account, or in Codex, needs that note to go on without loss. Write it now, with every required heading and the content the Context pressure request described. Then end the reply with the CLEAR or COMPACT line again, alone, with \"handoff ${hm}\" in it (the handoff time stays the same unless you write the handoff again; this hook then gives the new time): do not repeat the rest of the reply. Required headings, in this order: $(detail_headings_text).${st}"
            send_back "$reason" "detail note ${ds} in $session"
            return
        fi
        if [ -n "$st" ]; then
            reason="Handoff freshness check (context-pressure hook): this reply ends with the CLEAR or COMPACT line, but the notes are older than the work. The next session would take finished work for open work.${st} Then end the reply with the CLEAR or COMPACT line again, alone, with the last write time of the handoff as \"handoff HH:MM\" (now ${hm}; this hook gives the new time after a write): do not repeat the rest of the reply."
            send_back "$reason" "notes older than the work in $session" leave
            return
        fi
        return 1
    fi

    title=$(session_title "$transcript")
    name=$(name_part "$title" "$proj")
    want=$(resolve_handoff "$proj" "$name" "$session")
    if [ -z "$hf" ]; then
        what="does not exist"
    else
        what="was last written at $(tr_hhmm "$h") Turkey time (UTC+3), before this turn started at $(tr_hhmm "$p") Turkey time"
    fi
    dt=$(draft_text "$want" "$(detail_path "$want")")
    reason="Handoff check (context-pressure hook): this reply ends with the CLEAR or COMPACT line, but the handoff ${want} ${what}. That line tells the user that the handoff is current. Update the handoff now with this turn: the user's last request and where it stands, and any message drafted or sent, decision, approval, open question or new next step. Then end the reply with the CLEAR or COMPACT line again, alone, with the new write time of the handoff as \"handoff HH:MM\" (Turkey time; this hook gives it after the write): do not repeat the rest of the reply.${dt:+ $dt}$(detail_reason_tail "$want" "$(detail_state "$(detail_path "$want")")")"
    send_back "$reason" "handoff older than the turn in $session"
}

# Stop, a reply without the line: send it back when the turn did work above the threshold, or
# when an event started it and the notes are older. True when it was sent back. Uses the
# variables of stop_check.
no_line_check() {
    local title name want detail reason dt n lim why leave
    # A long task has its own rules. Background work wakes the session again: this is no end.
    [ -f "$STATE_DIR/$session.long" ] && return 1
    [ "$bg" = "0" ] || return 1
    lim=$(pick_threshold "$session")
    [[ $size =~ $re_num ]] && [ "$size" -ge "$lim" ] || return 1
    n=$(work_calls "$transcript" "$p" 0)
    if [[ $n =~ $re_num ]] && [ "$n" -gt 0 ]; then
        why="this turn did work"
    elif [ "$pkind" = "event" ] && [ "$h" -lt "$p" ]; then
        why="an event started this turn, for example the result of background work"
    else
        return 1
    fi

    leave=""
    title=$(session_title "$transcript")
    name=$(name_part "$title" "$proj")
    want=$(resolve_handoff "$proj" "$name" "$session")
    detail=$(detail_path "$want")
    if [ "$h" -ge "$p" ] && [ -z "$ds$st" ]; then
        reason="The handoff ${want} is current, so do not write it again: its last write time is \"handoff $(tr_hhmm "$h")\"."
    else
        dt=$(draft_text "$want" "$detail")
        reason="Write the detail note ${detail} (required headings, in this order: $(detail_headings_text)) and then the handoff ${want}, as the Context pressure request described. Put this turn into both: the user's last request and where it stands, and any message drafted or sent, decision, approval or new next step. A question that waits for the user goes into the notes too: the next session asks it again.${dt:+ $dt}"
        if [ -n "$hf" ] && [ -z "$ds" ]; then
            leave=1
            reason="${reason} If this turn brought nothing that the notes should say, leave the notes as they are (the handoff was last written at $(tr_hhmm "$h") Turkey time)."
        fi
    fi
    reason="Clear check (context-pressure hook): the main thread is above the threshold (~$(( (size + 500) / 1000 ))K tokens) and ${why}, but the reply has no CLEAR or COMPACT line. The user wants to clear with one click when a turn ends, so the notes must be ready now. ${reason} Then end the reply with ONE line, alone: CLEAR (COMPACT only for live reasoning that cannot be written down), the context size as ~$(( (size + 500) / 1000 ))K tokens, a one-line reason, the last write time of the handoff as \"handoff HH:MM\" (Turkey time; this hook gives it after a write), and the handoff path: do not repeat the rest of the reply."
    send_back "$reason" "no CLEAR line after work in $session" "$leave"
}

# Write <state>/<session>.ready for the clear-flow mod (see the header). The mod can read at
# any time, so the file appears whole. Uses the variables of stop_check.
write_ready() {
    local f="${STATE_DIR:?}/${session:?}.ready"
    mkdir -p "$STATE_DIR" 2>/dev/null && chmod 700 "$STATE_DIR" 2>/dev/null
    jq -n -c --arg h "$hf" --argjson w "$h" --arg t "$size" --argjson now "$(date +%s)" \
        '{handoff: $h, written: $w, tokens: ($t | tonumber? // null), ts: $now}' > "$f.tmp" 2>/dev/null \
        && mv -f "$f.tmp" "$f" 2>/dev/null \
        || log "could not write the ready file of $(clean "$session" 60)"
}

# The notes are ready, but work in the background or a scheduled wake-up holds the clear back.
# Write why to <state>/<session>.held and to the log: the clear-flow mod shows it after a
# /devam (2026-12-30: a /devam wrote the notes, the session was not cleared, and nothing said
# why). Uses the variables of stop_check.
write_held() {
    local f="${STATE_DIR:?}/${session:?}.held" kinds
    kinds=$(jq -r "$JQ_BG"'((.session_crons // []) | length) as $c
        | [(live | kinds), (if $c > 0 then "scheduled wake-up x\($c)" else "" end)]
        | map(select(. != "")) | join(", ")' <<<"$input" 2>/dev/null)
    kinds=$(clean "$kinds" 200)
    log "stop: notes ready in $(clean "$session" 60), no ready file: ${kinds:-background work}"
    mkdir -p "$STATE_DIR" 2>/dev/null && chmod 700 "$STATE_DIR" 2>/dev/null
    jq -n -c --arg k "$kinds" --argjson now "$(date +%s)" '{kinds: $k, ts: $now}' > "$f.tmp" 2>/dev/null \
        && mv -f "$f.tmp" "$f" 2>/dev/null \
        || log "could not write the held file of $(clean "$session" 60)"
}

# Stop: a reply is sent back at most once (stop_hook_active). When the notes are ready for a
# clear, leave the ready file. Uses the globals of main.
stop_check() {
    local active msg line p pkind h hf ds st bg size asked n

    [ -e "$pending" ] || return 0
    active=$(jq -r '.stop_hook_active == true' <<<"$input" 2>/dev/null)
    msg=$(last_reply)
    line=""
    has_clear_line "$msg" && line=$(line_kind "$msg")
    # Auto mode denied the write of a note: the user must answer first.
    [ -z "$line" ] && [[ "$msg" == *"$DENIED_WORDS"* ]] && return 0

    read -r p pkind <<<"$(turn_start)"
    if [ "$p" -eq 0 ]; then
        log "stop: no turn start for $session, no handoff check"
        return 0
    fi
    # Work in the background and scheduled wake-ups (/loop, CronCreate) start the next turn.
    # Work that ended starts no turn, so it does not count. The watch of a published artifact
    # never ends, so it does not count either (JQ_BG).
    bg=$(jq -r "$JQ_BG"'(live | length) + ((.session_crons // []) | length)' <<<"$input" 2>/dev/null)
    [[ $bg =~ $re_num ]] || log "stop: background list not readable in $(clean "$session" 60)"
    size=$(transcript_ctx "$transcript")
    newest_handoff "$proj" "$session"
    h="$NH_T"
    hf="$NH_F"
    ds=""
    st=""
    if [ -n "$hf" ]; then
        ds=$(detail_state "$(detail_path "$hf")")
        st=$(stale_notes_text "$hf" "$h")
        # Told before the answer: only an old detail note is left to check.
        if [ -n "$line" ] && [ -n "$st" ] && told_early "$h"; then
            st=$(detail_age_text "$hf" "$h")
            log "stop: notes left as they are after the early note in $session"
        fi
    fi

    if [ "$active" != "true" ]; then
        if [ -n "$line" ]; then
            line_check && return 0
        else
            no_line_check && return 0
        fi
    elif [ -n "$line" ] && [ -n "$st" ]; then
        # The reason said that the notes may stay, and the line now says that they are current.
        asked=$(cat "$STATE_DIR/$session.asked" 2>/dev/null)
        if [[ $asked =~ $re_num ]] && [ "$asked" -gt 0 ]; then
            n=$(work_calls "$transcript" "$asked" 0)
            [ "$n" = "0" ] && st=""
        fi
    fi
    # News of an event that neither the notes nor a line cover.
    [ -z "$line" ] && [ "$pkind" = "event" ] && [ "$h" -lt "$p" ] && return 0

    [ -n "$hf" ] && [ -z "$ds$st" ] || return 0
    # The notes are good: the dump gets the last turns too.
    start_dump "$hf"
    [ "$line" = "COMPACT" ] && return 0
    if [ "$bg" = "0" ]; then
        write_ready
        n=$(jq -r "$JQ_BG"'gone | kinds' <<<"$input" 2>/dev/null)
        [ -n "$n" ] && log "stop: ended background work not counted in $(clean "$session" 60): $(clean "$n" 200)"
        n=$(jq -r "$JQ_BG"'watchers | length' <<<"$input" 2>/dev/null)
        [[ $n =~ $re_num ]] && [ "$n" -gt 0 ] && log "stop: artifact watcher not counted in $(clean "$session" 60): x$n"
    elif [[ $bg =~ $re_num ]]; then
        write_held
    fi
    return 0
}

# The instructions for the detail note. Same text in usage-limit.sh (handoff_rules).
detail_rules_text() { # detail path, dump path, session name
    printf '%s' "Detail note: write ${1} before the handoff. Its first line is '# ${3} — detay notu'. Then these sections, in this order, each as a line exactly like this: $(detail_headings_text). Write 'Yok.' under a section with nothing to report: never leave a heading out. The note holds everything that a fresh session on another account, or in Codex (which loads no memory), needs to go on without loss: every decision with its reason; the user's requests and corrections quoted in their own words; every open task and its exact state; background jobs and how to check them; what was tried and ruled out, and why; lessons learned; for every memory file this session wrote or changed: its path, why, and the new or changed lines (the full text when the file is new); the environment (branches, commits, uncommitted files, machines, versions). Aim for under 12000 characters: auto mode refuses a longer write of this note more often. Past that size, shorten what is done or ruled out. Never shorten an open task or a user request. Write it in the user's language. Never put passwords, tokens or other secrets in it. Leave nothing out with an excuse. The full transcript dump ${2} is written by a hook: do not write it yourself."
}

# The required headings of D, joined by ", ".
detail_headings_text() {
    detail_missing /nonexistent-detail-note
}

# Extra text for a Stop reason that is sent back anyway: D is incomplete too. Empty when
# D is complete.
detail_reason_tail() { # handoff path, detail state
    [ -n "$2" ] || return 0
    printf ' The detail note %s also %s: write it too, before you end the reply (required headings, in this order: %s).' \
        "$(detail_path "$1")" "$2" "$(detail_headings_text)"
}

# Worktree drafts (2026-12-03). In a Desktop worktree session cwd is <proj>/.claude/worktrees/<wt>
# or a folder below it, and the app refuses Write and Edit in <proj>/.claude/. The draft folder
# is <proj>/.claude/worktrees/<wt>/.claude (nothing outside a worktree). Uses the globals of main.
draft_dir() {
    local rest
    [ -n "$cwd" ] || return 0
    case "$cwd" in "$proj"/.claude/worktrees/?*) ;; *) return 0 ;; esac
    rest="${cwd#"$proj"/.claude/worktrees/}"
    case "$rest" in /*) return 0 ;; esac
    printf '%s' "$proj/.claude/worktrees/${rest%%/*}/.claude"
}

# What the model does when auto mode denies the Write of a note. Same text in usage-limit.sh.
# The app asks the user about a denied call only when auto mode gives a reason for the denial
# (Claude Code 2.1.353), and most denials of a note give none. A user message that names
# the action clears the block, so the session asks for one.
denied_write_text() {
    printf '%s' "If auto mode denies a Write of a note, do not write the note another way. Do not use Bash, another path or smaller pieces. Leave out the CLEAR or COMPACT line. The app does not always ask the user about a denied call. Ask the user in this reply: say that auto mode denied the write of the note, and give the path of the note. Tell the user to answer with these words: ${DENIED_WORDS}. If this session has a next-step box, ask the same question there with one button: ${DENIED_WORDS}. When the user sends these words or allows the call, make the same Write call once."
}

# The paragraph about the drafts for the texts to the model, or nothing outside a worktree.
draft_text() { # handoff path, detail path
    local dd
    dd=$(draft_dir)
    [ -n "$dd" ] || return 0
    printf '%s' "This session runs in a worktree: the app refuses Write and Edit in ${proj}/.claude/. Write the handoff to ${dd}/${1##*/} and the detail note to ${dd}/${2##*/} instead. A hook copies them to ${1} and ${2} and removes the drafts. To change them later, Read the file in ${proj}/.claude/ and Write the whole text to the draft path again. Do not copy them with Bash. $(denied_write_text)"
}

# Copy the drafts of this session to <proj>/.claude/ (cat, then remove the draft). A draft
# older than an existing target is kept and not copied. Uses the globals of main.
promote_drafts() {
    local dd f target tf tt mark
    dd=$(draft_dir)
    [ -n "$dd" ] || return 0
    for f in "$dd"/*-handoff-"$session".md "$dd/handoff-$session.md" \
             "$dd"/*-handoff-"$session".detay.md "$dd/handoff-$session.detay.md"; do
        [ -f "$f" ] || continue
        target="$proj/.claude/${f##*/}"
        if [ -e "$target" ]; then
            tf=$(file_mtime "$f")
            tt=$(file_mtime "$target")
            case "$tf" in ''|*[!0-9]*) tf=0 ;; esac
            case "$tt" in ''|*[!0-9]*) tt=0 ;; esac
            if [ "$tf" -lt "$tt" ]; then
                # Log once per draft write: the mark holds the draft's mtime.
                mark="$STATE_DIR/$session.draftold.$(sha1_16 "$f")"
                if [ "$(cat "$mark" 2>/dev/null)" != "$tf" ]; then
                    log "draft older than $(clean "$target" 200), not copied"
                    mkdir -p "$STATE_DIR" 2>/dev/null
                    printf '%s\n' "$tf" > "$mark" 2>/dev/null
                fi
                continue
            fi
        fi
        mkdir -p "$proj/.claude" 2>/dev/null
        if cat "$f" > "$target" 2>/dev/null; then
            rm -f "$f" 2>/dev/null
            log "draft of $(clean "$session" 60) copied to $(clean "$target" 200)"
        else
            log "could not copy draft $(clean "$f" 200) to $(clean "$target" 200), draft kept"
        fi
    done
    return 0
}

# The context window of a session in tokens, or nothing. The usage mod writes it to
# <config>/usage-feed/context-<session id>.json (the engine knows the window, a command
# hook does not). Without the mod the file is missing.
context_window() { # session id
    local f w
    f="$CFG/usage-feed/context-$1.json"
    [ -r "$f" ] || return 0
    w=$(jq -r '.window // empty' "$f" 2>/dev/null)
    [[ $w =~ ^[0-9]{1,9}$ ]] && [ "$((10#$w))" -gt 0 ] && printf '%s' "$((10#$w))"
    return 0
}

# Print "<mtime> <path>" for each path with one stat call: the GNU form, else the BSD form.
mtimes() {
    [ $# -gt 0 ] || return 0
    stat -c '%Y %n' "$@" 2>/dev/null || stat -f '%m %N' "$@" 2>/dev/null
}

# Delete the given files that are older than <seconds>. Prints how many files it deleted.
prune_older() { # seconds, file...
    local ttl="$1" now t f n=0
    shift
    now=$(date +%s)
    while read -r t f; do
        [[ $t =~ ^[0-9]+$ ]] && [ -f "$f" ] || continue
        if [ "$(( now - t ))" -gt "$ttl" ] && rm -f "$f" 2>/dev/null; then n=$((n + 1)); fi
    done < <(mtimes "$@")
    printf '%s' "$n"
}

# At most once a day: delete the context files of the mod that are older than 7 days, and
# the transcript dumps and the session state files (<session id> and <session id>.*) that
# are older than HANDOFF_DUMP_TTL_DAYS days (default 30). A dump is a copy of a transcript
# and is not masked, so it does not stay for ever. Other files of the state folder stay.
# file_mtime keeps it portable (no find -mtime).
prune_context_files() {
    local stamp="$STATE_DIR/context-prune.stamp" now t f days dumps states
    now=$(date +%s)
    t=$(file_mtime "$stamp")
    [ "$(( now - t ))" -lt 86400 ] && return 0
    for f in "$CFG/usage-feed"/context-*.json; do
        [ -f "$f" ] || continue
        t=$(file_mtime "$f")
        [ "$t" -gt 0 ] && [ "$(( now - t ))" -gt 604800 ] && rm -f "$f" 2>/dev/null
    done
    days="${HANDOFF_DUMP_TTL_DAYS:-30}"
    if ! [[ $days =~ ^[0-9]{1,4}$ ]] || [ "$(( 10#$days ))" -lt 1 ]; then
        days=30
    fi
    days=$(( 10#$days ))
    dumps=$(prune_older $(( days * 86400 )) "$CFG/handoff-dumps"/*.transcript.md)
    states=$(prune_older $(( days * 86400 )) "$STATE_DIR"/[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]-[0-9a-f][0-9a-f][0-9a-f][0-9a-f]-*)
    [ "$dumps$states" = "00" ] || log "pruned $dumps transcript dumps and $states session state files older than $days days"
    mkdir -p "$STATE_DIR" 2>/dev/null && touch "$stamp" 2>/dev/null
    return 0
}

# The threshold in tokens. CTX_PRESSURE_THRESHOLD wins when it is set. Otherwise 300000,
# or CTX_PRESSURE_WINDOW_PCT (default 60) percent of the session's context window when
# that is lower: a 200K window warns at 120000, a 1M window at 300000. A long task has
# CTX_PRESSURE_LONG_THRESHOLD (default 550000), or 80 percent of the window when that is lower.
pick_threshold() { # session id
    local t pct w
    if [ -f "$STATE_DIR/$1.long" ]; then
        t="${CTX_PRESSURE_LONG_THRESHOLD:-}"
        { [[ $t =~ $re_num ]] && [ "${#t}" -le 9 ]; } || t=550000
        t=$(( 10#$t ))
        w=$(context_window "$1")
        [ -n "$w" ] && [ "$(( w * 80 / 100 ))" -lt "$t" ] && t=$(( w * 80 / 100 ))
        printf '%s' "$t"
        return 0
    fi
    t="${CTX_PRESSURE_THRESHOLD:-}"
    if [ -n "$t" ]; then
        if ! [[ $t =~ $re_num ]] || [ "${#t}" -gt 9 ]; then
            log "invalid CTX_PRESSURE_THRESHOLD '$(clean "$t" 40)', using 300000"
            t=300000
        fi
        # Leading zeros: 10# keeps "0300000" decimal (bash arithmetic would read it as octal).
        printf '%s' "$(( 10#$t ))"
        return 0
    fi
    t=300000
    w=$(context_window "$1")
    if [ -n "$w" ]; then
        pct="${CTX_PRESSURE_WINDOW_PCT:-60}"
        if ! [[ $pct =~ ^[0-9]{1,3}$ ]] || [ "$((10#$pct))" -lt 1 ] || [ "$((10#$pct))" -gt 100 ]; then
            log "invalid CTX_PRESSURE_WINDOW_PCT '$(clean "$pct" 40)', using 60"
            pct=60
        fi
        pct=$((10#$pct))
        [ "$(( w * pct / 100 ))" -lt "$t" ] && t=$(( w * pct / 100 ))
    fi
    printf '%s' "$t"
}

# Context size in tokens of the newest main-thread assistant record, or nothing. Newest
# record first. fromjson? skips a partial or malformed line. The extra echo matters: a last
# line written without a newline would be glued onto the previous valid record by the line
# reversal.
transcript_ctx() { # transcript path
    { tail -n "$TAIL_LINES" "$1"; echo; } | reverse_lines | jq -R -n -r '
        def n: if type == "number" then floor else 0 end;
        first(inputs
              | fromjson?
              | select(type == "object"
                       and .type == "assistant"
                       and (.isSidechain != true)
                       and ((.message | type) == "object")
                       and ((.message.usage | type) == "object"))
              | .message.usage
              | ((.input_tokens | n)
                 + (.cache_read_input_tokens | n)
                 + (.cache_creation_input_tokens | n))) // empty' 2>/dev/null
}

# A handoff inside a git work tree that is not ignored can end up in a commit. Prints the
# note, or nothing.
git_note() { # project dir, handoff path
    if command -v git >/dev/null 2>&1 \
        && git -C "$1" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
        && ! git -C "$1" check-ignore -q "$2" 2>/dev/null; then
        printf '%s' "Note: ${1} is inside a git repository and the handoff path is not git-ignored. Never commit the handoff. Tell the user once that the line '**/.claude/*handoff*.md' belongs in .git/info/exclude (this clone only) or in .gitignore."
    fi
    return 0
}

# The shared body of a handoff request (the threshold request and the bulk request): sets
# BODY, with its final newline. Same text for both.
handoff_body() { # handoff, name, title, detail, detail_rules
    local handoff="$1" name="$2" title="$3" detail="$4" detail_rules="$5" dtext
    IFS= read -r -d '' BODY <<EOF
Before that line, do these in this order: memory (First), the detail note, the handoff (Second).
First, save to memory what any future session must know beyond this task: feedback or corrections the user gave in this session (what to do or avoid, and why) and durable facts or lessons found here. Update an existing memory instead of adding a duplicate. Skip what memory already holds.
${detail_rules}
Second, write the handoff to ${handoff} so that a fresh session can read it cold. It holds only this task's open state: do not copy memory content into it. The file name starts with the session name the user sees in the app (${name}) on purpose. The first line of the file is a title that starts with that name: ${title:-$name}. A hook adds the line 'Ek dosyalar: detay notu … · tam döküm …' right after the title (and after a 'Son güncelleme:' line): you may leave it out. Put one line in READ FIRST that tells the next session to read the detail note ${detail} in full.
Keep it under 6000 characters and under 7000 bytes (check with wc -c; Turkish letters take 2 bytes): the loader injects only the first 8000 bytes, so a longer file loses its tail. Start with a READ FIRST section that holds the open items (anything still waiting on the user, unverified, or deferred) and the single next step. Then write: goal, done, key decisions, ruled out, file paths. Use absolute paths only, because scratchpad and temp directories change after /clear.
If earlier *handoff*.md files of this same task exist in the same .claude folder, carry their still-open items forward. Leave out the items of other, unrelated tasks: they stay in their own files. When you update the handoff later, never delete an open item: move it to done only once it is verified.
From now on, every reply that ends with the CLEAR or COMPACT line updates the handoff in the same turn, before that line: at least the user's last request and where it stands, and any message drafted or sent, decision, approval, open question or new next step. The line tells the user that the handoff is current, so make that true first. A Stop hook checks this: a reply with the line whose turn did not write the handoff, or whose line gives another handoff time, is sent back once.
After /clear, a SessionStart hook loads the file only when it can match this session exactly. Otherwise the new session gets just a list of handoff paths. This is not guaranteed. A 'Handoff yüklendi' line at the start of the new session's first reply confirms that it loaded.
EOF
    dtext=$(draft_text "$handoff" "$detail")
    [ -z "$dtext" ] || BODY="${BODY}${dtext}"$'\n'
    return 0
}

# True when a short prompt asks for this session's handoff: "devir not..." with a word for
# write or update, or "handoff" near write, update or refresh. A prompt that only reads a
# handoff ("...-handoff-<id>.md dosyasını oku ve devam et"), a pane text ("[oturum:...") and a
# long pasted text do not match. A negated write word reports a note that was not written
# ("bir oturum devir notu yazamadı"): the prompt is an ask only when it has more write words
# than negated ones. The patterns use no bracket with a Turkish letter: in the C locale a
# bracket matches one byte.
# "clear'a hazırlan" (CLEAR_ASK_RE) is the same ask, with the same rule for negated words.
# Background work of a Stop payload. Each entry of background_tasks has a type and a status
# ({"type":"subagent","status":"running"} seen with CLI 2.1.355). Work that ended cannot start
# a turn: live leaves it out. kinds: type and status of the entries, never their description.
# watcher: the watch that the artifact server arms by itself when a page is published. Seen
# 2026-12-30 with CLI 2.1.355: {"id","type":"monitor","status":"running","description":"live
# updates for artifact <url> (auto-armed on publish)"}. It runs for as long as the process
# does. So it held every clear back in a session that published a page. live leaves it out
# (decision of the user, 2026-12-30). A job of the Monitor tool has a "command" and counts.
JQ_BG='
def ended: type == "object" and ((.status // "" | tostring) as $s | ["completed", "failed", "killed", "stopped"] | index($s) != null);
def watcher: type == "object" and .type == "monitor" and (has("command") | not) and ((.description // "" | tostring) | startswith("live updates for artifact"));
def live: [(.background_tasks // [])[] | select((ended or watcher) | not)];
def gone: [(.background_tasks // [])[] | select(ended)];
def watchers: [(.background_tasks // [])[] | select((ended | not) and watcher)];
def kinds: map(if type == "object" then "\(.type // "task"):\(.status // "?")" else "task:?" end) | join(", ");
'
HANDOFF_WRITE_RE='yaz|yenile|güncelle|hazırla|oluştur|kaydet|kayded'
HANDOFF_NEG_RE='(yazıl|yaz|yenilen|yenile|güncellen|güncelle|hazırlan|hazırla|oluşturul|oluştur|kaydet|kayded)y?(a|e)?(ma|me|mı|mi)(dı|di|yor|mış|miş|z)'
handoff_ask() { # prompt
    local p="$1" words negated
    [ -n "$p" ] && [ "${#p}" -le 400 ] || return 1
    [[ "$p" == "[oturum:"* ]] && return 1
    if grep -qiE 'devir[[:space:]]+not' <<<"$p"; then
        words=$(grep -oiE "$HANDOFF_WRITE_RE" <<<"$p" | wc -l)
        negated=$(grep -oiE "$HANDOFF_NEG_RE" <<<"$p" | wc -l)
        [ "$((words))" -gt "$((negated))" ] && return 0
    fi
    if grep -qiE "$CLEAR_ASK_RE" <<<"$p"; then
        words=$(grep -oiE "$CLEAR_ASK_RE" <<<"$p" | wc -l)
        negated=$(grep -oiE "$CLEAR_NEG_RE" <<<"$p" | wc -l)
        [ "$((words))" -gt "$((negated))" ] && return 0
    fi
    grep -qiE '(write|update|refresh)[^.?!]{0,40}handoff|handoff[^.?!]{0,40}(write|update|refresh)' <<<"$p"
}

# The shared start of a handoff asked for in this turn (bulk request or handoff ask): the
# context size text, the paths, the markers for handoff-load.sh and the Stop check, the bulk
# flag that keeps them for this turn, and BODY. Sets main's variables.
turn_request() {
    ctx=$(transcript_ctx "$transcript")
    mkdir -p "$STATE_DIR" 2>/dev/null && chmod 700 "$STATE_DIR" 2>/dev/null
    if [[ $ctx =~ $re_num ]]; then
        ctxk="$(( (ctx + 500) / 1000 ))K"
        sizetxt="~${ctxk} tokens"
        # Above the threshold: record the bucket, so a PostToolBatch of this turn
        # does not send the threshold request again.
        if [ "$ctx" -ge "$threshold" ]; then
            echo "$(( ctx / BUCKET )) $(( ctx / STEP ))" > "$state.tmp.$$" \
                && mv -f "$state.tmp.$$" "$state" \
                || log "could not write state file $(clean "$state" 200)"
        fi
    else
        sizetxt="size unknown"
    fi

    title=$(session_title "$transcript")
    name=$(name_part "$title" "$proj")
    handoff=$(resolve_handoff "$proj" "$name" "$session")
    detail=$(detail_path "$handoff")
    detail_rules=$(detail_rules_text "$detail" "$(dump_path "$handoff")" "${title:-$name}")

    # Marker for handoff-load.sh, the bulk flag and the turn start (Stop check).
    mkdir -p "$PENDING_DIR/$phash" 2>/dev/null \
        && chmod 700 "$PENDING_DIR" "$PENDING_DIR/$phash" 2>/dev/null
    rm -f "$pending.offered" 2>/dev/null
    date +%s > "$pending" 2>/dev/null || log "could not write pending marker"
    date +%s > "$STATE_DIR/$session.bulk" 2>/dev/null \
        || log "could not write bulk flag $(clean "$session" 60)"
    date +%s > "$STATE_DIR/$session.turn" 2>/dev/null \
        || log "could not write turn start $(clean "$session" 60)"

    gitnote=$(git_note "$proj" "$handoff")
    handoff_body "$handoff" "$name" "$title" "$detail" "$detail_rules"
}

main() {
    local transcript session cwd proj phash pending threshold ctx bucket last state
    local title name handoff msg re_sid re_num ev agent gitnote step shown ctxk
    local detail detail_rules prompt sizetxt touchtxt dd draftpending f lead

    re_sid='^[A-Za-z0-9_-]{1,128}$'
    re_num='^[0-9]+$'

    input=$(cat) || { log "could not read stdin"; return; }
    if ! jq -e . >/dev/null 2>&1 <<<"$input"; then
        log "stdin is not valid JSON"
        return
    fi

    transcript=$(jget transcript_path)
    session=$(jget session_id)
    cwd=$(jget cwd)

    # The session id becomes a file name, so allow only safe characters.
    if ! [[ $session =~ $re_sid ]]; then
        log "invalid session_id: '$(clean "$session" 60)'"
        return
    fi

    # Registered for UserPromptSubmit, PostToolBatch and Stop; the output names the event
    # it answers. A subagent's batch is skipped: only the main thread's context matters.
    ev=$(jget hook_event_name)
    [ -n "$ev" ] || ev="UserPromptSubmit"
    case "$ev" in
        UserPromptSubmit|PostToolBatch|Stop) ;;
        *) log "unexpected event '$(clean "$ev" 40)'"; return ;;
    esac
    agent=$(jget agent_id)
    [ -z "$agent" ] || return

    # Something happens in this session: its notes are not known to be ready any more.
    rm -f "${STATE_DIR:?}/${session:?}.ready" "${STATE_DIR:?}/${session:?}.held" 2>/dev/null

    # Project root first: cwd follows the shell and can sit inside an unrelated
    # clone, where a handoff file could end up in someone's commit.
    proj="${CLAUDE_PROJECT_DIR:-$cwd}"
    if [ -z "$proj" ]; then
        log "no project dir: CLAUDE_PROJECT_DIR and cwd are both empty"
        return
    fi

    if [ -z "$transcript" ]; then
        log "payload has no transcript_path"
        return
    fi
    [ "$ev" = "UserPromptSubmit" ] && long_prompt
    # The first prompt of a session can arrive before the transcript file exists.
    [ -e "$transcript" ] || return
    if [ ! -r "$transcript" ]; then
        log "transcript not readable: '$(clean "$transcript" 200)'"
        return
    fi

    phash=$(sha1_16 "$proj")
    pending="$PENDING_DIR/$phash/$session"

    [ "$ev" = "UserPromptSubmit" ] && prune_context_files

    # A session that was asked for a handoff: note when each turn starts (Stop check).
    if [ "$ev" = "UserPromptSubmit" ] && [ -e "$pending" ]; then
        date +%s > "$STATE_DIR/$session.turn" 2>/dev/null \
            || log "could not write turn start $(clean "$session" 60)"
    fi
    if [ "$ev" = "Stop" ]; then
        # Worktree drafts first: the check must see the copied files.
        promote_drafts
        long_check || stop_check
        return
    fi
    # Drafts are copied without a request too: a compaction removes the request marker, and
    # the session can still write its notes after it.
    [ "$ev" = "PostToolBatch" ] && promote_drafts
    # A handoff written in this tool batch: give its time (sent with any other note).
    if [ "$ev" = "PostToolBatch" ] && [ -e "$pending" ]; then
        mkdir -p "$STATE_DIR" 2>/dev/null && chmod 700 "$STATE_DIR" 2>/dev/null
        handoff_note
        early_note
    fi

    threshold=$(pick_threshold "$session")
    state="$STATE_DIR/$session"

    # Bulk handoff request: the marker in the prompt asks for the handoff at once, with no
    # threshold. Same rules, paths and later checks as the threshold request below.
    if [ "$ev" = "UserPromptSubmit" ]; then
        prompt=$(jget prompt)
        if [[ "$prompt" == *"$BULK_MARKER"* ]]; then
            turn_request
            # A touch in place of a new write: only when the pane saw the note as current and
            # both notes exist.
            touchtxt=""
            if [[ "$prompt" == *"$NOTE_CURRENT_PREFIX"* ]]; then
                dd=$(draft_dir)
                draftpending=""
                if [ -n "$dd" ]; then
                    for f in "$dd"/*-handoff-"$session".md "$dd/handoff-$session.md" \
                             "$dd"/*-handoff-"$session".detay.md "$dd/handoff-$session.detay.md"; do
                        [ -f "$f" ] && draftpending=1
                    done
                fi
                if [[ "$prompt" == *"${NOTE_CURRENT_PREFIX}${session}]"* ]] && [ -f "$handoff" ] && [ -f "$detail" ] && [ -z "$draftpending" ]; then
                    touchtxt=" The pane saw at most 2 minutes of activity after the last handoff, and both notes exist. If nothing new happened since the handoff was last written (no new work, decision, approval, open question or next step), do not rewrite the notes: run 'touch -c' with Bash on ${handoff} and ${detail}${dd:+ (touch these paths in ${proj}/.claude/, never the draft paths in ${dd})} (the pane sees the request done from the file time), and say 'zaten güncel' in one line."
                else
                    touchtxt=" The message allows a touch of the notes, but that does not apply here (it names another session, a note is missing, or a draft is not copied yet): write both notes."
                fi
            fi
            IFS= read -r -d '' msg <<EOF
Bulk handoff request: the user asked from the /oturum pane of another session that this session writes its handoff now (a usage limit or an account switch is near). Do not start new work. Pause the current work at a safe point in this reply.${touchtxt} End this reply with ONE final line: CLEAR, the context size as ${sizetxt}, the reason 'toplu devir', the handoff's last write time as "handoff HH:MM" in Turkey time (UTC+3; this hook sends a 'Handoff time' note after each write of the handoff), and the handoff path. Passwords, tokens and other secrets never go into the handoff.
EOF
            msg="${msg}${BODY}${gitnote}"
            log "bulk handoff request for $(clean "$session" 60)"
            emit "$ev" "$msg"
            return
        fi
        if handoff_ask "$prompt"; then
            turn_request
            IFS= read -r -d '' msg <<EOF
Handoff request: the user's prompt seems to ask for this session's handoff (it names the handoff with a word for write or update, or it tells this session to get ready for a clear). If it does not, ignore this note. If it does, write the notes now, at the exact paths below: the /oturum pane finds a handoff only by this file name, so a name of your own (for example with a date) leaves the session without a note in the pane. End this reply with ONE final line: CLEAR, the context size as ${sizetxt}, a one-line reason, the handoff's last write time as "handoff HH:MM" in Turkey time (UTC+3; this hook sends a 'Handoff time' note after each write of the handoff), and the handoff path. Passwords, tokens and other secrets never go into the handoff.
EOF
            msg="${msg}${BODY}${gitnote}"
            log "handoff ask for $(clean "$session" 60)"
            emit "$ev" "$msg"
            return
        fi
    fi

    ctx=$(transcript_ctx "$transcript")

    # No usage yet (for example the first prompt of a session) is not an error.
    [[ $ctx =~ $re_num ]] || return

    mkdir -p "$STATE_DIR" 2>/dev/null && chmod 700 "$STATE_DIR" 2>/dev/null

    # Back under the threshold (for example after /compact): reset, so a later
    # rise warns again, and drop the pending marker of this session. A bulk handoff turn
    # keeps its marker, turn file and checks: only a later prompt without the bulk marker
    # (a new turn) resets it.
    if [ "$ctx" -lt "$threshold" ]; then
        if [ -e "$STATE_DIR/$session.bulk" ] && [ -e "$pending" ] && [ "$ev" != "UserPromptSubmit" ]; then
            # HNOTE stays: a handoff time note of this batch still goes out.
            return
        fi
        rm -f "$state" "$pending" "$pending.offered" "$STATE_DIR/$session.turn" \
            "$STATE_DIR/$session.hnote" "$STATE_DIR/$session.early" "$STATE_DIR/$session.nodump" \
            "$STATE_DIR/$session.bulk" 2>/dev/null
        HNOTE=""
        return
    fi

    bucket=$(( ctx / BUCKET ))
    step=$(( ctx / STEP ))
    ctxk="$(( (ctx + 500) / 1000 ))K"
    # State file: "<bucket> <step>". A file of an older version holds only the bucket.
    read -r last shown <<<"$(cat "$state" 2>/dev/null)"
    [[ $last =~ $re_num ]] || last=-1
    [[ $shown =~ $re_num ]] || shown=-1

    if [ "$bucket" -le "$last" ]; then
        # Same bucket, or the context shrank but is still above the threshold:
        # no new handoff request. The mark follows the bucket down, so the next
        # bucket up warns again. A new 10K step gets a one-line size note.
        [ "$step" -eq "$shown" ] && return
        echo "$bucket $step" > "$state"
        emit "$ev" "Context size: the main thread is now at about ${ctx} tokens (~${ctxk}). End this turn with the CLEAR or COMPACT line when it did work. Write the size in it as ~${ctxk} tokens and the handoff time as 'handoff HH:MM' (Turkey time, from this hook's 'Handoff time' note), and first update the handoff with this turn."
        return
    fi

    echo "$bucket $step" > "$state.tmp.$$" && mv -f "$state.tmp.$$" "$state" \
        || log "could not write state file $(clean "$state" 200)"

    title=$(session_title "$transcript")
    name=$(name_part "$title" "$proj")
    handoff=$(resolve_handoff "$proj" "$name" "$session")
    detail=$(detail_path "$handoff")
    detail_rules=$(detail_rules_text "$detail" "$(dump_path "$handoff")" "${title:-$name}")

    # Marker for handoff-load.sh: this session was asked to write a handoff now.
    mkdir -p "$PENDING_DIR/$phash" 2>/dev/null \
        && chmod 700 "$PENDING_DIR" "$PENDING_DIR/$phash" 2>/dev/null
    rm -f "$pending.offered" 2>/dev/null
    date +%s > "$pending" 2>/dev/null || log "could not write pending marker"

    gitnote=$(git_note "$proj" "$handoff")
    handoff_body "$handoff" "$name" "$title" "$detail" "$detail_rules"

    if [ -f "$STATE_DIR/$session.long" ]; then
        f=$(head -n 1 "$STATE_DIR/$session.long")
        IFS= read -r -d '' lead <<EOF
This is a pause of a long task, not its end. Finish the item you are on at full depth. Do not write a final report, do not drop or shorten open items and do not lower the depth. Bring the work list ${f} up to date: open items, findings so far, next step. Say in READ FIRST of the handoff that the long task goes on from the first open item of that list, at the same depth. Then end your reply with a line 'DURAKLADI: ...' that gives the number of open items and tells the user to type /clear and then 'devam'. After it comes
EOF
    else
        IFS= read -r -d '' lead <<EOF
Keep working on the current request as usual. This note is no reason to end the task, to shorten it or to lower its depth. If the user asked to go on until the work is done, go on: write the notes below and keep working. The user wants to clear the session with one click as soon as a turn ends, and the next session goes on from the notes. So when this turn ends, also when it ends with a question to the user, write the notes with all of its work and end your reply the way described here. End each later turn that did work the same way: a Stop hook sends the reply back once when the line is missing. The end of the reply is
EOF
    fi
    lead="${lead%$'\n'}"

    IFS= read -r -d '' msg <<EOF
Context pressure: the main thread is at about ${ctx} tokens (threshold ${threshold}).
${lead} ONE final line: CLEAR or COMPACT, the context size as ~${ctxk} tokens (a later 'Context size' note of this hook gives a newer number: use the newest one), a one-line reason, the handoff's last write time as "handoff HH:MM" in Turkey time (UTC+3; after each write of the handoff this hook sends a 'Handoff time' note with it), and the handoff path. If a usage-limit hook also asks for a warning line and a prompt block at the end of the reply, put the CLEAR or COMPACT line right before that block: the block stays last.
Default to CLEAR. Choose COMPACT only when live reasoning or unsaved material exists that cannot be written down. Passwords, tokens and other secrets count: never put them in the handoff.
EOF
    msg="${msg}${BODY}${gitnote}"

    emit "$ev" "$msg"
}

trim_log
main 2>>"$LOG"
# A handoff time note that no other note carried goes out alone (PostToolBatch only).
[ -n "$HNOTE" ] && emit PostToolBatch "" 2>>"$LOG"
# So do the rules of a long task (UserPromptSubmit only).
[ -n "$LNOTE" ] && emit UserPromptSubmit "" 2>>"$LOG"
exit 0
