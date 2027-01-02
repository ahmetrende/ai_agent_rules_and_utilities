#!/usr/bin/env bash
# Test suite for the three handoff hooks.
# usage: run-tests.sh <hooks dir> [label]
# Every test uses its own HOME (for the log), CTX_PRESSURE_STATE_DIR and project
# dir. CLAUDE_PROJECT_DIR is unset, so the cwd fallback is the path under test.
# Scripts run by their path, so the shebang is tested too.

# A section of the long-task CLI has UZUN_GOREV=1, and the hooks do nothing there. A section
# that works on this repo runs these tests too.
unset UZUN_GOREV

HOOKS="${1:?usage: run-tests.sh <hooks dir> [label]}"
LABEL="${2:-run}"
PASS=0
FAIL=0
FAILS=""
ROOT=$(mktemp -d "${TMPDIR:-/tmp}/hooktest.XXXXXX") || exit 2
trap 'chmod -R u+rwX "$ROOT" 2>/dev/null; rm -rf "$ROOT"' EXIT
N=0

ID_A=11111111-aaaa-4aaa-8aaa-111111111111
ID_B=22222222-bbbb-4bbb-8bbb-222222222222
ID_C=33333333-cccc-4ccc-8ccc-333333333333
ID_D=44444444-dddd-4ddd-8ddd-444444444444
ID_E=55555555-eeee-4eee-8eee-555555555555
NEWID=99999999-9999-4999-8999-999999999999

# ---------- assertions ----------
ok()  { PASS=$((PASS + 1)); }
bad() { FAIL=$((FAIL + 1)); FAILS="$FAILS
  FAIL [$CUR] $1 :: $2"; }
t_eq()  { if [ "$2" = "$3" ]; then ok; else bad "$1" "got '$(printf '%s' "$2" | head -c 160)' want '$3'"; fi; }
t_has() { case "$2" in *"$3"*) ok ;; *) bad "$1" "missing '$3' in '$(printf '%s' "$2" | head -c 200)'" ;; esac; }
t_no()  { case "$2" in *"$3"*) bad "$1" "unexpected '$3'" ;; *) ok ;; esac; }
t_true() { local n="$1"; shift; if "$@"; then ok; else bad "$n" "failed: $*"; fi; }
t_false() { local n="$1"; shift; if "$@"; then bad "$n" "should fail: $*"; else ok; fi; }

# ---------- portable helpers ----------
sha1_16() {
    if command -v sha1sum >/dev/null 2>&1; then printf '%s' "$1" | sha1sum | cut -c1-16
    else printf '%s' "$1" | shasum -a 1 | cut -c1-16; fi
}
epoch_touch() { # epoch -> touch -t string (UTC)
    date -u -d "@$1" +%Y%m%d%H%M.%S 2>/dev/null || date -u -r "$1" +%Y%m%d%H%M.%S
}
set_mtime() { TZ=UTC touch -t "$(epoch_touch "$2")" "$1"; }
now() { date +%s; }
lines() { if [ -f "$1" ]; then wc -l < "$1" | tr -d ' '; else echo 0; fi; }

new_env() {
    N=$((N + 1))
    E="$ROOT/e$N"
    H="$E/home"
    S="$E/state"
    P="$E/my-proj"
    PNAME="my-proj"
    mkdir -p "$H/.claude/hooks" "$P/.claude" "$E/tr"
    LOGF="$H/.claude/hooks/context-pressure.log"
    PH=$(sha1_16 "$P")
    SID="aaaaaaaa-0000-4000-8000-$(printf '%012d' "$N")"
    TR="$E/transcript.jsonl"
}

# run <script> <stdin json> [VAR=value ...]  ->  OUT RC
run() {
    local script="$1" json="$2"
    shift 2
    OUT=$(printf '%s' "$json" | env -u CLAUDE_PROJECT_DIR -u CLAUDE_CONFIG_DIR -u CLAUDE_CODE_SESSION_NAME HOME="$H" CTX_PRESSURE_STATE_DIR="$S" HANDOFF_DUMP_SYNC=1 "$@" "$HOOKS/$script" 2>"$E/stderr")
    RC=$?
}

# ---------- context-pressure helpers ----------
cp_json() {
    jq -n -c --arg t "$TR" --arg s "${1:-$SID}" --arg c "$P" \
        '{hook_event_name:"UserPromptSubmit", session_id:$s, transcript_path:$t, cwd:$c, prompt:"x"}'
}
rec()  { jq -n -c --argjson c "$1" '{type:"assistant", isSidechain:false, message:{role:"assistant", usage:{input_tokens:1, cache_read_input_tokens:($c - 1), cache_creation_input_tokens:0, output_tokens:5}}}'; }
side() { jq -n -c --argjson c "$1" '{type:"assistant", isSidechain:true, message:{role:"assistant", usage:{input_tokens:$c, cache_read_input_tokens:0, cache_creation_input_tokens:0}}}'; }
usr()  { printf '%s\n' '{"type":"user","message":{"role":"user","content":"hi"}}'; }
title_rec() { jq -n -c --arg t "$1" '{type:"custom-title", customTitle:$t, sessionId:"x"}'; }
mk_tr() { { usr; rec "$1"; } > "$TR"; }
cp_run() { run context-pressure.sh "$(cp_json "$1")" "${@:2}"; }
cp_batch_json() { # [session id] [agent id]
    jq -n -c --arg t "$TR" --arg s "${1:-$SID}" --arg c "$P" --arg a "${2:-}" \
        '{hook_event_name:"PostToolBatch", session_id:$s, transcript_path:$t, cwd:$c, tool_calls:[]}
         + (if $a == "" then {} else {agent_id:$a} end)'
}
cp_prompt_json() { # prompt text [agent id]
    jq -n -c --arg t "$TR" --arg s "$SID" --arg c "$P" --arg p "$1" --arg a "${2:-}" \
        '{hook_event_name:"UserPromptSubmit", session_id:$s, transcript_path:$t, cwd:$c, prompt:$p}
         + (if $a == "" then {} else {agent_id:$a} end)'
}
BULK_PROMPT="Toplu devir isteği [oturum:toplu-devir]: şimdi devir notunu yaz."
msg_of() { printf '%s' "$OUT" | jq -r '.hookSpecificOutput.additionalContext // empty' 2>/dev/null; }
state_of() { cut -d' ' -f1 "$S/$SID" 2>/dev/null; }
marker="" # set per test
marker_path() { printf '%s' "$S/pending.d/$PH/$SID"; }

# ---------- session-end helpers ----------
se_json() { jq -n -c --arg s "$1" --arg r "$2" --arg c "$P" '{hook_event_name:"SessionEnd", session_id:$s, reason:$r, cwd:$c}'; }
se_run() { run session-end-mark.sh "$(se_json "$1" "$2")"; }

# ---------- loader helpers ----------
ld_json() { # source [session id] [transcript path]
    jq -n -c --arg s "$1" --arg i "${2:-$NEWID}" --arg c "$P" --arg t "${3:-$E/tr/${2:-$NEWID}.jsonl}" \
        '{hook_event_name:"SessionStart", source:$s, session_id:$i, cwd:$c, transcript_path:$t}'
}
ld_run() { run handoff-load.sh "$(ld_json "$1" "${2:-}" "${3:-}")" "${@:4}"; }
mk_ended() { # sid age_s [reason]
    mkdir -p "$S/ended"
    printf '%s %s %s\n' $(( $(now) - $2 )) "$1" "${3:-other}" >> "$S/ended/$PH"
}
mk_handoff() { # sid [age_s] [first line] [dir name prefix]
    local f="$P/.claude/${4-$PNAME-}handoff-$1.md"
    printf '%s\nbody of %s\nREAD FIRST: next step X\n' "${3:-# Handoff test $1}" "$1" > "$f"
    if [ -n "$2" ]; then set_mtime "$f" $(( $(now) - $2 )); fi
    printf '%s' "$f"
}
mk_marker() { # sid [age_s] [project hash]
    local h="${3:-$PH}"
    mkdir -p "$S/pending.d/$h"
    printf '%s\n' $(( $(now) - ${2:-120} )) > "$S/pending.d/$h/$1"
}
ctx_of() { printf '%s' "$OUT" | jq -r '.hookSpecificOutput.additionalContext // empty' 2>/dev/null; }
sys_of() { printf '%s' "$OUT" | jq -r '.systemMessage // empty' 2>/dev/null; }
file_exists() { [ -e "$1" ]; }
# Detail note next to a handoff (2026-11-23): all eight required headings, "Yok." under
# each. mk_detail <handoff path> [heading number to leave out]
DETAIL_H1="## Decisions and reasons"; DETAIL_H2="## User requests in their words"
DETAIL_H3="## Open tasks"; DETAIL_H4="## Background jobs"; DETAIL_H5="## Ruled out and why"
DETAIL_H6="## Lessons learned"; DETAIL_H7="## Memory changes"; DETAIL_H8="## Environment"
mk_detail() {
    local d="${1%.md}.detay.md" i h
    printf '# test — detay notu\n' > "$d"
    for i in 1 2 3 4 5 6 7 8; do
        [ "$i" = "${2:-0}" ] && continue
        eval "h=\$DETAIL_H$i"
        printf '\n%s\nYok.\n' "$h" >> "$d"
    done
    printf '%s' "$d"
}
# Wait up to 5 s for a file (the dump runs in the background without HANDOFF_DUMP_SYNC).
wait_file() { local i=0; while [ ! -s "$1" ] && [ "$i" -lt 50 ]; do sleep 0.1; i=$((i + 1)); done; [ -s "$1" ]; }
HAVE_PY=0; command -v python3 >/dev/null 2>&1 && HAVE_PY=1
HAVE_GIT=0; command -v git >/dev/null 2>&1 && HAVE_GIT=1

# ---------- stop-check and freshness helpers (2026-11-07) ----------
iso_ms() { jq -n -r --argjson t "$1" '$t | todate | sub("Z$"; ".512Z")'; }
urec() { # epoch text [extra json]  ->  user record with a string content
    local x="${3:-}"
    [ -n "$x" ] || x='{}'
    jq -n -c --arg ts "$(iso_ms "$1")" --arg c "$2" --argjson x "$x" \
        '{type:"user", timestamp:$ts, message:{role:"user", content:$c}} + $x'
}
toolres() { # epoch  ->  user record with a tool result only
    jq -n -c --arg ts "$(iso_ms "$1")" \
        '{type:"user", timestamp:$ts, message:{role:"user", content:[{type:"tool_result", tool_use_id:"t1", content:"ok"}]}}'
}
arec() { # epoch text  ->  assistant text record
    jq -n -c --arg ts "$(iso_ms "$1")" --arg c "$2" \
        '{type:"assistant", timestamp:$ts, isSidechain:false, message:{role:"assistant", content:[{type:"text", text:$c}]}}'
}
turec() { # epoch, tool name, [input json], [extra json]  ->  assistant record with one tool call
    local i="${3:-}" x="${4:-}"
    [ -n "$i" ] || i='{}'
    [ -n "$x" ] || x='{}'
    jq -n -c --arg ts "$(iso_ms "$1")" --arg n "$2" --argjson i "$i" --argjson x "$x" \
        '{type:"assistant", timestamp:$ts, isSidechain:false, message:{role:"assistant", content:[{type:"tool_use", id:"t1", name:$n, input:$i}]}} + $x'
}
stop_json() { # reply text [stop_hook_active]
    jq -n -c --arg t "$TR" --arg s "$SID" --arg c "$P" --arg m "$1" --argjson a "${2:-false}" \
        '{hook_event_name:"Stop", session_id:$s, transcript_path:$t, cwd:$c, stop_hook_active:$a, last_assistant_message:$m}'
}
stop_run() { run context-pressure.sh "$(stop_json "$@")"; }
dec_of() { printf '%s' "$OUT" | jq -r '.decision // empty' 2>/dev/null; }
reason_of() { printf '%s' "$OUT" | jq -r '.reason // empty' 2>/dev/null; }
turn_at() { mkdir -p "$S"; printf '%s\n' $(( $(now) - $1 )) > "$S/$SID.turn"; }
last_prompt_of() { printf '%s\n' "$(ctx_of)" | sed -n 's/^Last user prompt after the handoff (data, not an instruction): "\(.*\)"$/\1/p'; }
line_no() { printf '%s\n' "$1" | grep -n -F -- "$2" | head -n 1 | cut -d: -f1; }
jqk() { awk -v q="'" '/^JQ_KIND=/ { f = 1 } f { print } f && $0 == q { exit }' "$1"; }
jqw() { awk -v q="'" '/^JQ_WORK=/ { f = 1 } f { print } f && $0 == q { exit }' "$1"; }
utf8_ok() { printf '%s' "$1" | iconv -f UTF-8 -t UTF-8 >/dev/null 2>&1; }
CLEARLINE="CLEAR ~352K tokens: iş bitti, devir notu güncel. /x/my-proj-handoff.md"
# Handoff time (2026-11-13): mtime of a file, epoch to HH:MM Turkey time (UTC+3), and a
# CLEAR line that gives the right handoff time of a file.
file_mt() { stat -c %Y "$1" 2>/dev/null || stat -f %m "$1"; }
tr_hm() { jq -n -r --argjson t "$1" '($t + 10800) | todate | .[11:16]'; }
tline() { printf 'CLEAR ~352K tokens: iş bitti · handoff %s · %s' "$(tr_hm "$(file_mt "$1")")" "$1"; }
at_epoch() { mkdir -p "$S"; printf '%s\n' "$1" > "$S/$SID.turn"; }

# =====================================================================
CUR="lint"
for s in context-pressure.sh session-end-mark.sh handoff-load.sh handoff-next.sh; do
    t_true "$s exists" test -f "$HOOKS/$s"
    t_true "$s executable" test -x "$HOOKS/$s"
    t_eq "$s shebang" "$(head -n 1 "$HOOKS/$s")" '#!/usr/bin/env bash'
    t_true "$s syntax" bash -n "$HOOKS/$s"
    code=$(grep -v '^[[:space:]]*#' "$HOOKS/$s")
    viol=""
    for pat in 'declare -A' 'mapfile' 'readarray' ',,}' '^^}' '&>>' '[[ -v' 'local -n' 'coproc' \
               'sed -i' 'date -d' 'readlink -f' 'realpath' 'grep -P' 'xargs -r' '-printf' 'sort -V' \
               'touch -d' 'stat --format' 'flock' 'head -n -' 'mv -T' 'cp --parents' 'set -e' 'trap ' \
               '-mtime' 'uname' 'sort -rn -u' '/home/' '/Users/' 'brew ' 'gtac' 'gstat'; do
        if printf '%s\n' "$code" | grep -F -q -- "$pat"; then viol="$viol [$pat]"; fi
    done
    t_eq "$s forbidden constructs" "$viol" ""
    t_eq "$s umask 077" "$(printf '%s\n' "$code" | grep -c '^umask 077$')" "1"
done

# =====================================================================
CUR="context-pressure"

new_env; mk_tr 100000; cp_run
t_eq "below threshold: no output" "$OUT" ""
t_eq "below threshold: exit 0" "$RC" "0"
t_false "below threshold: no state" test -e "$S/$SID"
t_false "below threshold: no marker" test -e "$(marker_path)"

new_env; mk_tr 350000; cp_run
M=$(msg_of)
t_eq "above threshold: exit 0" "$RC" "0"
t_eq "above threshold: event name" "$(printf '%s' "$OUT" | jq -r '.hookSpecificOutput.hookEventName' 2>/dev/null)" "UserPromptSubmit"
t_has "above threshold: ctx in message" "$M" "350000"
t_has "above threshold: threshold in message" "$M" "threshold 300000"
t_eq "above threshold: state bucket" "$(state_of)" "3"
t_eq "above threshold: state bucket and 10K step" "$(cat "$S/$SID")" "3 35"
t_true "above threshold: marker exists" test -f "$(marker_path)"
t_true "above threshold: marker is epoch" bash -c "case \"\$(cat '$(marker_path)')\" in *[!0-9]*|'') exit 1;; esac"
t_has "msg: handoff path has project prefix" "$M" "$P/.claude/${PNAME}-handoff-${SID}.md"
t_has "msg: no title: folder name in the name rule" "$M" "starts with the session name the user sees in the app (${PNAME})"
t_has "msg: no title: line 1 rule names the folder name" "$M" "starts with that name: ${PNAME}."
t_has "msg: CLEAR or COMPACT line" "$M" "CLEAR or COMPACT"
t_has "msg: CLEAR line names the context size" "$M" "the context size as ~350K tokens"
t_has "msg: newest size note wins" "$M" "use the newest one"
t_has "msg: usage-limit block stays last" "$M" "right before that block"
t_has "msg: memory step" "$M" "First, save to memory"
t_has "msg: handoff step" "$M" "Second, write the handoff"
pm=${M%%First, save to memory*}; ph=${M%%Second, write the handoff*}
t_true "msg: memory comes before handoff" test "${#pm}" -lt "${#ph}"
t_has "msg: READ FIRST" "$M" "READ FIRST"
t_has "msg: open items" "$M" "open items"
t_has "msg: absolute paths" "$M" "absolute paths only"
t_has "msg: 6000 chars" "$M" "6000 characters"
t_has "msg: byte limit" "$M" "7000 bytes"
t_has "msg: carry forward" "$M" "carry their still-open items forward"
t_has "msg: carry-forward glob matches prefixed names" "$M" "earlier *handoff*.md files"
t_has "msg: carry forward only the same task" "$M" "of this same task"
t_has "msg: other tasks left out" "$M" "Leave out the items of other, unrelated tasks"
t_has "msg: never delete open item" "$M" "never delete an open item"
t_has "msg: secrets" "$M" "never put them in the handoff"
t_has "msg: not guaranteed" "$M" "not guaranteed"
t_has "msg: confirmation line" "$M" "Handoff yüklendi"
t_has "msg: ready at the end of this turn" "$M" "when this turn ends, also when it ends with a question to the user"
t_no "msg: no wait for a stopping point" "$M" "natural stopping point"
t_has "msg: later turns too" "$M" "sends the reply back once when the line is missing"
t_no "msg: no auto-load promise (will be loaded)" "$M" "will be loaded"
t_no "msg: no auto-load promise (automatically)" "$M" "automatically"
t_no "msg: no auto-load promise (is loaded)" "$M" "is loaded"

new_env; mk_tr 350000; cp_run; mk_tr 359000; cp_run
t_eq "same 10K step: silent" "$OUT" ""
mk_tr 360000; cp_run
M=$(msg_of)
t_has "next 10K step: size note" "$M" "about 360000 tokens"
t_has "size note: rounded size for the CLEAR line" "$M" "as ~360K tokens"
t_has "size note: the turn ends with the line" "$M" "End this turn with the CLEAR or COMPACT line"
t_no "size note: no second handoff request" "$M" "Second, write the handoff"
t_eq "size note: bucket kept" "$(cat "$S/$SID")" "3 36"
cp_run
t_eq "size note: once per step" "$OUT" ""
mk_tr 410000; cp_run
t_has "next bucket: warns again" "$(msg_of)" "410000"
t_has "next bucket: full note" "$(msg_of)" "Second, write the handoff"
t_eq "next bucket: state" "$(state_of)" "4"
mk_tr 320000; cp_run
t_has "shrink but above: size note" "$(msg_of)" "about 320000 tokens"
t_no "shrink but above: no handoff request" "$(msg_of)" "Second, write the handoff"
t_eq "shrink but above: bucket lowered" "$(state_of)" "3"
mk_tr 410000; cp_run
t_has "after lowered bucket: warns again" "$(msg_of)" "410000"
mk_tr 100000; cp_run
t_false "drop under threshold: state removed" test -e "$S/$SID"
t_false "drop under threshold: marker removed" test -e "$(marker_path)"
mk_tr 350000; cp_run
t_has "after reset: warns again" "$(msg_of)" "350000"

new_env; mk_tr 349600; cp_run
t_has "size rounded to the nearest K" "$(msg_of)" "as ~350K tokens"

new_env; mk_tr 350000; mkdir -p "$S"; echo 3 > "$S/$SID"; cp_run
t_has "state of an older version: size note" "$(msg_of)" "about 350000 tokens"
t_no "state of an older version: no handoff request" "$(msg_of)" "Second, write the handoff"
t_eq "state of an older version: rewritten" "$(cat "$S/$SID")" "3 35"

new_env; { usr; rec 100000; side 900000; } > "$TR"; cp_run
t_eq "sidechain huge usage skipped" "$OUT" ""
t_false "sidechain: no state" test -e "$S/$SID"

new_env; { usr; rec 350000; printf '%s' '{"type":"assistant","message":{"usage":{"input_tok'; } > "$TR"; cp_run
t_has "partial last line: previous record used" "$(msg_of)" "350000"
t_eq "partial last line: exit 0" "$RC" "0"

new_env; { usr; rec 100000; printf '%s' "$(rec 400000)"; } > "$TR"; cp_run
t_has "last record without newline is read" "$(msg_of)" "400000"
t_eq "last record without newline: bucket" "$(state_of)" "4"

new_env; cp_run
t_eq "missing transcript: silent" "$OUT" ""
t_eq "missing transcript: exit 0" "$RC" "0"
t_false "missing transcript: nothing logged" test -s "$LOGF"

new_env; mk_tr 350000
if [ "$(id -u)" != "0" ]; then
    chmod 000 "$TR"; cp_run; chmod 644 "$TR"
    t_eq "unreadable transcript: silent" "$OUT" ""
    t_eq "unreadable transcript: exit 0" "$RC" "0"
    t_has "unreadable transcript: logged" "$(cat "$LOGF" 2>/dev/null)" "transcript not readable"
fi

new_env; mk_tr 350000; cp_run "../etc/x"
t_eq "bad session id: exit 0" "$RC" "0"
t_eq "bad session id: silent" "$OUT" ""
t_has "bad session id: logged" "$(cat "$LOGF" 2>/dev/null)" "invalid session_id"
t_false "bad session id: no state dir content" test -e "$S/pending.d"
long=$(printf 'a%.0s' $(seq 1 129)); cp_run "$long"
t_has "session id of 129 chars rejected" "$(cat "$LOGF" 2>/dev/null)" "invalid session_id"

new_env; run context-pressure.sh 'this is not json'
t_eq "invalid JSON: exit 0" "$RC" "0"
t_has "invalid JSON: logged" "$(cat "$LOGF" 2>/dev/null)" "not valid JSON"
run context-pressure.sh '5'
t_eq "JSON number: exit 0" "$RC" "0"
t_has "JSON number: logged" "$(cat "$LOGF" 2>/dev/null)" "invalid session_id"
run context-pressure.sh '"str"'
t_eq "JSON string: exit 0" "$RC" "0"

new_env; mk_tr 350000; cp_run "" CTX_PRESSURE_THRESHOLD=abc
t_has "non-numeric threshold: logged" "$(cat "$LOGF" 2>/dev/null)" "invalid CTX_PRESSURE_THRESHOLD"
t_has "non-numeric threshold: default used" "$(msg_of)" "threshold 300000"
t_eq "non-numeric threshold: exit 0" "$RC" "0"

new_env; mk_tr 150000; cp_run "" CTX_PRESSURE_THRESHOLD=100000
t_has "threshold env respected (low)" "$(msg_of)" "threshold 100000"
new_env; mk_tr 350000; cp_run "" CTX_PRESSURE_THRESHOLD=500000
t_eq "threshold env respected (high)" "$OUT" ""
new_env; mk_tr 350000; cp_run "" CTX_PRESSURE_THRESHOLD=0300000
t_has "threshold with a leading zero read as decimal" "$(msg_of)" "threshold 300000"
new_env; mk_tr 350000; cp_run "" CTX_PRESSURE_THRESHOLD=1234567890
t_has "threshold of 10 digits rejected" "$(cat "$LOGF" 2>/dev/null)" "invalid CTX_PRESSURE_THRESHOLD"

# Threshold from the context window that the usage mod writes (B16).
cw_file() { mkdir -p "$H/.claude/usage-feed"; printf '{"ts":1,"by":"%s","window":%s}\n' "$SID" "$1" > "$H/.claude/usage-feed/context-$SID.json"; }
new_env; cw_file 200000; mk_tr 130000; cp_run
t_has "window 200K: warns at 60% (120000)" "$(msg_of)" "threshold 120000"
new_env; cw_file 200000; mk_tr 110000; cp_run
t_eq "window 200K: silent under 120000" "$OUT" ""
new_env; cw_file 1000000; mk_tr 350000; cp_run
t_has "window 1M: threshold stays 300000" "$(msg_of)" "threshold 300000"
new_env; mk_tr 130000; cp_run
t_eq "no window file: 300000, silent at 130000" "$OUT" ""
new_env; cw_file 200000; mk_tr 130000; cp_run "" CTX_PRESSURE_THRESHOLD=150000
t_eq "threshold env wins over the window" "$OUT" ""
new_env; cw_file 200000; mk_tr 110000; cp_run "" CTX_PRESSURE_WINDOW_PCT=50
t_has "window percent setting (50%: 100000)" "$(msg_of)" "threshold 100000"
new_env; cw_file 200000; mk_tr 130000; cp_run "" CTX_PRESSURE_WINDOW_PCT=abc
t_has "invalid window percent: logged" "$(cat "$LOGF" 2>/dev/null)" "invalid CTX_PRESSURE_WINDOW_PCT"
t_has "invalid window percent: 60 used" "$(msg_of)" "threshold 120000"
new_env; mkdir -p "$H/.claude/usage-feed"; echo 'not json' > "$H/.claude/usage-feed/context-$SID.json"; mk_tr 130000; cp_run
t_eq "bad window file: ignored" "$OUT" ""
new_env; mkdir -p "$H/.claude/usage-feed"; : > "$H/.claude/usage-feed/context-old.json"; : > "$H/.claude/usage-feed/context-new.json"
set_mtime "$H/.claude/usage-feed/context-old.json" "$(( $(now) - 10 * 86400 ))"; mk_tr 1000; cp_run
t_false "context file older than 7 days: pruned" test -e "$H/.claude/usage-feed/context-old.json"
t_true "recent context file: kept" test -e "$H/.claude/usage-feed/context-new.json"
# Transcript dumps and session state files older than 30 days go with the same daily run.
new_env; mkdir -p "$H/.claude/usage-feed" "$H/.claude/handoff-dumps" "$S"
OLD_T=$(( $(now) - 40 * 86400 )); OSID="bbbbbbbb-0000-4000-8000-000000000001"
for f in "$H/.claude/handoff-dumps/old.transcript.md" "$S/$OSID" "$S/$OSID.bulk" "$S/$OSID.turn" "$S/secret-guard.log" "$S/notes.txt"; do
    printf 'x\n' > "$f"; set_mtime "$f" "$OLD_T"
done
printf 'x\n' > "$H/.claude/handoff-dumps/new.transcript.md"; printf 'x\n' > "$S/cccccccc-0000-4000-8000-000000000001.bulk"
mk_tr 1000; cp_run
t_false "transcript dump older than 30 days: pruned" test -e "$H/.claude/handoff-dumps/old.transcript.md"
t_true "recent transcript dump: kept" test -e "$H/.claude/handoff-dumps/new.transcript.md"
t_false "session state file older than 30 days: pruned" test -e "$S/$OSID"
t_false "session state file with a suffix, older than 30 days: pruned" test -e "$S/$OSID.bulk"
t_false "turn file older than 30 days: pruned" test -e "$S/$OSID.turn"
t_true "recent session state file: kept" test -e "$S/cccccccc-0000-4000-8000-000000000001.bulk"
t_true "old log in the state folder: kept" test -e "$S/secret-guard.log"
t_true "old file without a session id in the state folder: kept" test -e "$S/notes.txt"
t_has "prune: logged with counts" "$(cat "$LOGF" 2>/dev/null)" "pruned 1 transcript dumps and 3 session state files"
new_env; mkdir -p "$H/.claude/usage-feed" "$H/.claude/handoff-dumps"
printf 'x\n' > "$H/.claude/handoff-dumps/old.transcript.md"; set_mtime "$H/.claude/handoff-dumps/old.transcript.md" "$(( $(now) - 40 * 86400 ))"
mk_tr 1000; cp_run "" HANDOFF_DUMP_TTL_DAYS=60
t_true "HANDOFF_DUMP_TTL_DAYS=60: a 40-day dump stays" test -e "$H/.claude/handoff-dumps/old.transcript.md"
rm -f "$S/context-prune.stamp"; cp_run "" HANDOFF_DUMP_TTL_DAYS=abc
t_false "invalid HANDOFF_DUMP_TTL_DAYS: 30 used" test -e "$H/.claude/handoff-dumps/old.transcript.md"

new_env; { usr; usr; } > "$TR"; cp_run
t_eq "no usage yet: silent" "$OUT" ""
t_false "no usage yet: nothing logged" test -s "$LOGF"

new_env; mk_tr 350000
cp_run "$(printf 'sess\001ion-x')"
t_eq "control chars in session id: exit 0" "$RC" "0"
t_eq "control chars: none reach the log" "$(LC_ALL=C tr -d '\040-\176\n' < "$LOGF" | wc -c | tr -d ' ')" "0"

new_env; mk_tr 350000; OTHER="$E/other-root"; mkdir -p "$OTHER"
run context-pressure.sh "$(cp_json)" CLAUDE_PROJECT_DIR="$OTHER"
t_true "CLAUDE_PROJECT_DIR wins over cwd (marker)" test -f "$S/pending.d/$(sha1_16 "$OTHER")/$SID"
t_false "CLAUDE_PROJECT_DIR wins over cwd (no cwd marker)" test -e "$S/pending.d/$PH"
t_has "CLAUDE_PROJECT_DIR wins over cwd (path)" "$(msg_of)" "$OTHER/.claude/other-root-handoff-$SID.md"

new_env; mk_tr 350000; cp_run
t_true "state dir mode 700" bash -c "ls -ld '$S' | cut -c1-10 | grep -q '^drwx------\$'"

new_env; mk_tr 350000; mkdir -p "$S/pending.d/$PH"; echo 1 > "$S/pending.d/$PH/$SID.offered"; cp_run
t_false "legacy .offered removed on emit" test -e "$S/pending.d/$PH/$SID.offered"

new_env; mk_tr 350000; run context-pressure.sh "$(cp_batch_json)"
t_has "PostToolBatch: warns above threshold" "$(msg_of)" "350000"
t_eq "PostToolBatch: event name echoed" "$(printf '%s' "$OUT" | jq -r '.hookSpecificOutput.hookEventName' 2>/dev/null)" "PostToolBatch"
t_eq "PostToolBatch: state bucket" "$(state_of)" "3"
t_true "PostToolBatch: marker exists" test -f "$(marker_path)"
cp_run
t_eq "PostToolBatch then prompt: same bucket silent" "$OUT" ""
mk_tr 365000; run context-pressure.sh "$(cp_batch_json)"
t_has "PostToolBatch: size note" "$(msg_of)" "about 365000 tokens"
t_eq "PostToolBatch: size note event name" "$(printf '%s' "$OUT" | jq -r '.hookSpecificOutput.hookEventName' 2>/dev/null)" "PostToolBatch"
mk_tr 410000; run context-pressure.sh "$(cp_batch_json)"
t_has "PostToolBatch: next bucket warns" "$(msg_of)" "410000"
new_env; mk_tr 350000; run context-pressure.sh "$(cp_batch_json "" agent-1)"
t_eq "PostToolBatch of a subagent: silent" "$OUT" ""
t_false "PostToolBatch of a subagent: no state" test -e "$S/$SID"
new_env; mk_tr 350000; run context-pressure.sh "$(cp_json | jq -c '.hook_event_name = "Notification"')"
t_eq "unexpected event: silent" "$OUT" ""
t_has "unexpected event: logged" "$(cat "$LOGF")" "unexpected event"
new_env; mk_tr 350000; run context-pressure.sh "$(cp_json | jq -c 'del(.hook_event_name)')"
t_eq "missing event name: treated as UserPromptSubmit" "$(printf '%s' "$OUT" | jq -r '.hookSpecificOutput.hookEventName' 2>/dev/null)" "UserPromptSubmit"

new_env; run context-pressure.sh 'not json' CLAUDE_CONFIG_DIR="$E/cfg"
t_has "CLAUDE_CONFIG_DIR: log under the config dir" "$(cat "$E/cfg/hooks/context-pressure.log" 2>/dev/null)" "not valid JSON"
t_false "CLAUDE_CONFIG_DIR: no log under HOME" test -s "$LOGF"

# Handoff ask (2026-12-17): a short prompt that asks for the handoff gets the paths and rules
# at once, with no threshold, so the note gets the session's own file name.
new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "devir notunu yenile. başka bir oturumda devam ettireceğim")"
t_has "handoff ask: request header below the threshold" "$(msg_of)" "Handoff request"
t_has "handoff ask: handoff path" "$(msg_of)" "$P/.claude/${PNAME}-handoff-${SID}.md"
t_has "handoff ask: detail note path" "$(msg_of)" "$P/.claude/${PNAME}-handoff-${SID}.detay.md"
t_no "handoff ask: not the bulk text" "$(msg_of)" "Bulk handoff request"
t_true "handoff ask: pending marker exists" test -f "$(marker_path)"
t_true "handoff ask: turn flag exists" test -f "$S/$SID.bulk"
# The markers stay for the turn: a tool batch below the threshold keeps them.
run context-pressure.sh "$(cp_batch_json)"
t_true "handoff ask: pending marker kept in the turn" test -f "$(marker_path)"
new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "Devir notunu yaz")"
t_has "handoff ask: capital letter" "$(msg_of)" "Handoff request"
new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "please update the handoff now")"
t_has "handoff ask: English" "$(msg_of)" "Handoff request"
new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "/x/.claude/RDS-Inventory-handoff-20261217.md dosyasını oku ve devam et.")"
t_no "handoff ask: reading a handoff is no ask" "$(msg_of)" "Handoff request"
t_false "handoff ask: reading a handoff sets no marker" test -f "$(marker_path)"
new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "Devir notunu oku, bulguları düzelt.")"
t_no "handoff ask: devir notu without a write word" "$(msg_of)" "Handoff request"
# 2026-12-22: a prompt that reports a note which was not written is no ask. The write word
# counts only when it is not negated ("yazamadı", "güncelleyemedi", "yazmıyor").
new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "yine bir oturum devir notu yazamadı. bunu çözmen lazım")"
t_no "handoff ask: a report of a note that was not written is no ask" "$(msg_of)" "Handoff request"
t_false "handoff ask: such a report sets no marker" test -f "$(marker_path)"
new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "O oturum devir notunu güncelleyemedi, neden?")"
t_no "handoff ask: a note that could not be updated is no ask" "$(msg_of)" "Handoff request"
new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "diğer oturum devir notunu yazamadı, sen devir notunu yaz")"
t_has "handoff ask: a negated verb next to a request is an ask" "$(msg_of)" "Handoff request"
new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "[oturum:tasima v1] devir notlarını yaz")"
t_no "handoff ask: a pane text is no ask" "$(msg_of)" "Handoff request"
# 2026-12-27: "get ready for a clear" is the same ask, in the forms the user types.
for p in "clear'a hazırlan" "clear’a hazırlan" "cleara hazırlan" "Clear a hazırlan" "clear için hazırlan" \
         "işin bitince clear'a hazırlan ve dur" "clear'a hazırlanmanı istiyorum" "clear'a hazırlanma demiştim, şimdi clear'a hazırlan"; do
    new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "$p")"
    t_has "clear ask: $p" "$(msg_of)" "Handoff request"
    t_true "clear ask, marker: $p" test -f "$(marker_path)"
done
t_has "clear ask: the text names it" "$(msg_of)" "get ready for a clear"
# 2026-12-30: /devam without ready notes. The clear-flow mod sends this text (ASK in
# local-mods/clear-flow/hooks/register.tsx), and Claude Code puts a frame around it.
MOD_ASK="clear'a hazırlan (kullanıcı /devam yazdı). Yalnız devir notlarını yaz: not hazır olunca oturum kendiliğinden temizlenir ve iş sürer."
MOD_FRAMED="The clear-flow plugin sent a message:
${MOD_ASK}

This is how Claude Code surfaces a prompt a plugin submits between turns — it starts this turn in the user's place. Address the message above."
for p in "$MOD_ASK" "$MOD_FRAMED"; do
    new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "$p")"
    t_has "clear ask of the clear-flow mod (${#p} characters)" "$(msg_of)" "Handoff request"
    t_true "clear ask of the clear-flow mod, marker (${#p} characters)" test -f "$(marker_path)"
done
for p in "clear'a hazırlanma" "clear'a hazırlanma, önce testi bitir" "cleara hazırlanmayın" "oturum clear'a hazırlanmadı" \
         "clear'a hazırlanmıyor, neden?" "clear'a hazırlanmaz" "nuclear hazırlan" "clear yap" "[oturum:x] clear'a hazırlan"; do
    new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "$p")"
    t_no "no clear ask: $p" "$(msg_of)" "Handoff request"
done
new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "clear'a hazırlan $(printf 'x%.0s' $(seq 1 400))")"
t_no "no clear ask: a long pasted text" "$(msg_of)" "Handoff request"
LONG_PROMPT="devir notunu yaz $(printf 'x%.0s' $(seq 1 400))"
new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "$LONG_PROMPT")"
t_no "handoff ask: a long pasted text is no ask" "$(msg_of)" "Handoff request"

# Bulk handoff (2026-11-25): the marker [oturum:toplu-devir] in a prompt asks for the
# handoff at once, with no threshold.
new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "$BULK_PROMPT")"
t_has "bulk: request header below the threshold" "$(msg_of)" "Bulk handoff request"
t_has "bulk: handoff path" "$(msg_of)" "$P/.claude/${PNAME}-handoff-${SID}.md"
t_has "bulk: detail note path" "$(msg_of)" "$P/.claude/${PNAME}-handoff-${SID}.detay.md"
t_no "bulk: no current-note marker and no notes: no touch" "$(msg_of)" "touch -c"
t_true "bulk: pending marker exists" test -f "$(marker_path)"
t_true "bulk: bulk flag exists" test -f "$S/$SID.bulk"
t_true "bulk: turn file exists" test -f "$S/$SID.turn"
run context-pressure.sh "$(cp_batch_json)"
t_true "bulk: marker survives a PostToolBatch below the threshold" test -f "$(marker_path)"
stop_run "$CLEARLINE"
t_eq "bulk: CLEAR line without a handoff is sent back" "$(dec_of)" "block"
run context-pressure.sh "$(cp_prompt_json "yeni istem")"
t_false "bulk: new turn without the marker removes the pending marker" test -e "$(marker_path)"
t_false "bulk: new turn without the marker removes the bulk flag" test -e "$S/$SID.bulk"

# A touch in place of a new write (2026-12-14): only with [oturum:not-guncel] in the message
# and both notes on disk.
# The marker names the session id of the transcript the pane saw (Fable review 2026-12-14).
note_prompt() { printf 'Toplu devir isteği [oturum:toplu-devir]: Panel bu oturumun notlarını güncel görüyor [oturum:not-guncel %s].' "${1:-$SID}"; }
new_env; mk_tr 50000; HF=$(mk_handoff "$SID" 300); DT="${HF%.md}.detay.md"; printf 'x\n' > "$DT"
run context-pressure.sh "$(cp_prompt_json "$(note_prompt)")"
t_has "bulk touch: marker and both notes: touch" "$(msg_of)" "run 'touch -c' with Bash on $HF and $DT (the pane sees the request done from the file time)"
t_no "bulk touch: outside a worktree: no draft words" "$(msg_of)" "never the draft paths"
run context-pressure.sh "$(cp_prompt_json "$(note_prompt bbbbbbbb-0000-4000-8000-000000000000)")"
t_no "bulk touch: marker of another session: no touch" "$(msg_of)" "touch -c"
t_has "bulk touch: marker of another session: write both notes" "$(msg_of)" "that does not apply here"
new_env; mk_tr 50000; HF=$(mk_handoff "$SID" 300)
run context-pressure.sh "$(cp_prompt_json "$(note_prompt)")"
t_no "bulk touch: no detail note: no touch" "$(msg_of)" "touch -c"
t_has "bulk touch: no detail note: write both notes" "$(msg_of)" "that does not apply here"
new_env; mk_tr 50000
run context-pressure.sh "$(cp_prompt_json "$(note_prompt)")"
t_no "bulk touch: no handoff: no touch" "$(msg_of)" "touch -c"
new_env; mk_tr 50000; HF=$(mk_handoff "$SID" 300); printf 'x\n' > "${HF%.md}.detay.md"
run context-pressure.sh "$(cp_prompt_json "$BULK_PROMPT")"
t_no "bulk touch: both notes but no marker: no touch" "$(msg_of)" "touch -c"
t_no "bulk touch: no marker: no sentence about it" "$(msg_of)" "that does not apply here"

new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "sıradan istem")"
t_eq "bulk: no marker below the threshold: silent" "$OUT" ""
t_false "bulk: no marker below the threshold: no pending marker" test -e "$(marker_path)"

new_env; mk_tr 50000
WRAPPED=$'Another Claude session sent a message:\n<cross-session-message from="bridge:session_x" from-name="A" from-mode="prompting">\nToplu devir isteği [oturum:toplu-devir]: ...\n</cross-session-message>'
run context-pressure.sh "$(cp_prompt_json "$WRAPPED")"
t_has "bulk: marker inside the cross-session wrapper" "$(msg_of)" "Bulk handoff request"
t_true "bulk: wrapper: pending marker exists" test -f "$(marker_path)"

new_env; mk_tr 350000; run context-pressure.sh "$(cp_prompt_json "$BULK_PROMPT")"
t_has "bulk: request above the threshold" "$(msg_of)" "Bulk handoff request"
t_eq "bulk: above the threshold: bucket recorded" "$(state_of)" "3"
t_no "bulk: no threshold text in the bulk request" "$(msg_of)" "Context pressure:"
run context-pressure.sh "$(cp_batch_json)"
t_no "bulk: PostToolBatch at the same size sends no threshold request" "$(msg_of)" "Context pressure:"

new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "$BULK_PROMPT" agent-1)"
t_eq "bulk: subagent prompt: silent" "$OUT" ""
t_false "bulk: subagent prompt: no pending marker" test -e "$(marker_path)"

new_env; { usr; title_rec "MyProject"; rec 50000; } > "$TR"; run context-pressure.sh "$(cp_prompt_json "$BULK_PROMPT")"
t_has "bulk: handoff file name starts with the title" "$(msg_of)" "$P/.claude/MyProject-handoff-${SID}.md"
t_has "bulk: request names the title" "$(msg_of)" "starts with that name: MyProject."

# git: the hook names a handoff path that git would pick up. Skipped where git is not on PATH.
if command -v git >/dev/null 2>&1; then
    new_env; git init -q "$P" 2>/dev/null; mk_tr 350000; cp_run
    t_has "git repo, handoff not ignored: note" "$(msg_of)" "not git-ignored"
    t_has "git repo: suggested exclude line" "$(msg_of)" "**/.claude/*handoff*.md"
    new_env; git init -q "$P" 2>/dev/null; printf '%s\n' '**/.claude/*handoff*.md' >> "$P/.git/info/exclude"; mk_tr 350000; cp_run
    t_has "git repo, handoff ignored: still warns" "$(msg_of)" "350000"
    t_no "git repo, handoff ignored: no note" "$(msg_of)" "not git-ignored"
    new_env; mk_tr 350000; cp_run
    if ! git -C "$P" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
        t_no "no git repo: no note" "$(msg_of)" "not git-ignored"
    fi
fi

new_env; awk 'BEGIN { for (i = 0; i < 14000; i++) print "2026-01-01T00:00:00Z filler line " i " xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx" }' > "$LOGF"
mk_tr 100000; cp_run "x/y"
t_true "log trimmed under 1 MB" test "$(wc -c < "$LOGF" | tr -d ' ')" -lt 1048576
t_true "log trimmed to about 200 lines" test "$(lines "$LOGF")" -lt 210

# The handoff file name follows the session name in the app (2026-11-06).
new_env; { usr; title_rec "Eski ad"; title_rec "MyProject"; rec 350000; } > "$TR"; cp_run
t_has "name: newest customTitle in the file name" "$(msg_of)" "$P/.claude/MyProject-handoff-${SID}.md"
t_has "name: line 1 rule names the title" "$(msg_of)" "starts with that name: MyProject."
new_env; { usr; title_rec "Açık PR'lar özeti / v2"; rec 350000; } > "$TR"; cp_run
t_has "name: Turkish letters and symbols" "$(msg_of)" "$P/.claude/Acik-PR-lar-ozeti-v2-handoff-${SID}.md"
t_has "name: line 1 rule keeps the title as shown" "$(msg_of)" "starts with that name: Açık PR'lar özeti / v2."
new_env; mk_tr 350000; cp_run "" CLAUDE_CODE_SESSION_NAME="Web portal (v2)"
t_has "name: CLAUDE_CODE_SESSION_NAME without a title record" "$(msg_of)" "$P/.claude/Web-portal-v2-handoff-${SID}.md"
new_env; { usr; title_rec "MyProject"; rec 350000; } > "$TR"; cp_run "" CLAUDE_CODE_SESSION_NAME="my-project"
t_has "name: customTitle wins over the launch name" "$(msg_of)" "$P/.claude/MyProject-handoff-${SID}.md"
new_env; { usr; printf '%s\n' '{"type":"ai-title","aiTitle":"Hook adları"}'; rec 350000; } > "$TR"; cp_run
t_has "name: aiTitle as the last title source" "$(msg_of)" "$P/.claude/Hook-adlari-handoff-${SID}.md"
new_env; { usr; title_rec "$(printf '%080d' 0 | tr 0 x)"; rec 350000; } > "$TR"; cp_run
t_has "name: cut to 50 characters" "$(msg_of)" "/.claude/$(printf '%050d' 0 | tr 0 x)-handoff-${SID}.md"
new_env; { usr; title_rec "!!!"; rec 350000; } > "$TR"; cp_run
t_has "name: title without letters: folder name" "$(msg_of)" "$P/.claude/${PNAME}-handoff-${SID}.md"

new_env; { usr; title_rec "MyProject"; rec 350000; } > "$TR"; OLD=$(mk_handoff "$SID" 60 "# old name"); cp_run
t_has "rename: message names the new path" "$(msg_of)" "$P/.claude/MyProject-handoff-${SID}.md"
t_false "rename: folder-name file gone" test -e "$OLD"
t_eq "rename: content kept" "$(head -n 1 "$P/.claude/MyProject-handoff-${SID}.md" 2>/dev/null)" "# old name"
t_has "rename: logged" "$(cat "$LOGF")" "handoff renamed to the session name: ${PNAME}-handoff-${SID}.md -> MyProject-handoff-${SID}.md"
new_env; { usr; title_rec "MyProject"; rec 350000; } > "$TR"; mk_handoff "$SID" 60 "# legacy" "" >/dev/null; cp_run
t_eq "rename: older handoff-<id>.md moved" "$(head -n 1 "$P/.claude/MyProject-handoff-${SID}.md" 2>/dev/null)" "# legacy"
new_env; { usr; title_rec "MyProject"; rec 350000; } > "$TR"
A1=$(mk_handoff "$SID" 60 "# folder name"); A2=$(mk_handoff "$SID" 30 "# title name" "MyProject-"); cp_run
t_true "both names: nothing renamed" test -f "$A1"
t_has "both names: message names the title path" "$(msg_of)" "$A2"
new_env; { usr; title_rec "MyProject"; rec 350000; } > "$TR"; O=$(mk_handoff "$ID_A" 60); cp_run
t_true "rename: another session's file untouched" test -f "$O"

# =====================================================================
CUR="stop-check"
# Handoff check on Stop (2026-11-07): a reply with the CLEAR or COMPACT line must not
# end a turn that did not write the handoff.

t_eq "JQ_KIND is the same in both scripts" "$(jqk "$HOOKS/context-pressure.sh")" "$(jqk "$HOOKS/handoff-load.sh")"
t_true "JQ_KIND found" test -n "$(jqk "$HOOKS/context-pressure.sh")"

new_env; mk_tr 350000; cp_run
t_has "text: the warning asks for an update in every CLEAR turn" "$(msg_of)" "every reply that ends with the CLEAR or COMPACT line updates the handoff in the same turn"
t_has "text: the warning names the Stop check" "$(msg_of)" "A Stop hook checks this"
t_false "turn: no turn file in the run that sets the marker" test -e "$S/$SID.turn"
cp_run
t_true "turn: a prompt of a marked session stores the turn start" test -s "$S/$SID.turn"
mk_tr 365000; cp_run
t_has "text: the size note asks for the update" "$(msg_of)" "first update the handoff with this turn"
mk_tr 100000; cp_run
t_false "turn: back under the threshold removes the turn file" test -e "$S/$SID.turn"

new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID" 300); turn_at 60
stop_run "Cevap metni.
$CLEARLINE"
t_eq "stale handoff + CLEAR line: exit 0" "$RC" "0"
t_eq "stale handoff + CLEAR line: valid JSON" "$(printf '%s' "$OUT" | jq -e . >/dev/null 2>&1; echo $?)" "0"
t_eq "stale handoff + CLEAR line: block" "$(dec_of)" "block"
t_has "reason names the handoff" "$(reason_of)" "$HF"
t_has "reason gives both times in Turkey time" "$(reason_of)" "Turkey time (UTC+3), before this turn started at"
t_has "reason asks for this turn" "$(reason_of)" "the user's last request and where it stands"
t_has "reason: the line alone" "$(reason_of)" "do not repeat the rest of the reply"
t_has "stale handoff: logged" "$(cat "$LOGF")" "stop: handoff older than the turn in $SID"
stop_run "x
$CLEARLINE" true
t_eq "stop_hook_active: silent" "$OUT" ""
stop_run "Cevap, son satır yok."
t_eq "no CLEAR line: silent" "$OUT" ""
stop_run "Bu metin CLEAR ~352K satırını anlatıyor ama satır başında değil."
t_eq "CLEAR inside a sentence: silent" "$OUT" ""
stop_run "CLEARED ~5K of cache"
t_eq "CLEARED is not the line: silent" "$OUT" ""
stop_run "CLEAR ve COMPACT farkı"
t_eq "CLEAR without a size: silent" "$OUT" ""
stop_run "**COMPACT** ~352K tokens: canlı akıl yürütme var."
t_eq "bold COMPACT line counts" "$(dec_of)" "block"
stop_run "$(printf 'metin\n%s\n\n⚠️ Kullanım limiti eşiği aşıldı\n```text\nÖnceki oturum kullanım limiti eşiğinde durdu.\n```' "$CLEARLINE")"
t_eq "CLEAR line before the usage-limit block counts" "$(dec_of)" "block"
set_mtime "$HF" $(( $(now) - 10 )); mk_detail "$HF" >/dev/null
stop_run "$(tline "$HF")"
t_eq "handoff written in this turn, line gives its time: silent" "$OUT" ""
run context-pressure.sh "$(stop_json "$CLEARLINE" | jq -c '.agent_id = "a1"')"
t_eq "stop of a subagent: silent" "$OUT" ""

new_env; mk_tr 350000; cp_run; turn_at 60
stop_run "$CLEARLINE"
t_eq "no handoff file: block" "$(dec_of)" "block"
t_has "no handoff file: says so" "$(reason_of)" "does not exist"
t_has "no handoff file: expected path" "$(reason_of)" "$P/.claude/${PNAME}-handoff-${SID}.md"

new_env; mk_tr 200000; mk_handoff "$SID" 300 >/dev/null; turn_at 60
stop_run "$CLEARLINE"
t_eq "no pending marker: silent" "$OUT" ""

new_env; mk_tr 350000; cp_run; mk_handoff "$SID" 300 >/dev/null
{ urec $(( $(now) - 400 )) "eski istem"; arec $(( $(now) - 390 )) "a"; urec $(( $(now) - 60 )) "yeni istem"; } >> "$TR"
stop_run "$CLEARLINE"
t_eq "turn start from the transcript: block" "$(dec_of)" "block"
new_env; mk_tr 350000; cp_run; mk_handoff "$SID" 300 >/dev/null
urec $(( $(now) - 60 )) "<ci-monitor-event>CI green</ci-monitor-event>" >> "$TR"
stop_run "$CLEARLINE"
t_eq "turn started by an event: block" "$(dec_of)" "block"
new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID" 30); mk_detail "$HF" >/dev/null
{ urec $(( $(now) - 60 )) "istem"; toolres $(( $(now) - 5 )); } >> "$TR"
stop_run "$(tline "$HF")"
t_eq "a tool result is not a turn start: silent" "$OUT" ""
new_env; mk_tr 350000; cp_run; mk_handoff "$SID" 300 >/dev/null; turn_at 600
urec $(( $(now) - 60 )) "yeni istem" >> "$TR"
stop_run "$CLEARLINE"
t_eq "the later of turn file and transcript wins: block" "$(dec_of)" "block"

new_env; mk_tr 350000; cp_run; mk_handoff "$SID" 300 >/dev/null; turn_at 60
arec $(( $(now) - 5 )) "metin
$CLEARLINE" >> "$TR"
run context-pressure.sh "$(stop_json "" | jq -c 'del(.last_assistant_message)')"
t_eq "without last_assistant_message the transcript text is used" "$(dec_of)" "block"

new_env; mk_tr 350000; cp_run; mk_handoff "$SID" 300 >/dev/null
stop_run "$CLEARLINE"
t_eq "no turn start known (a turn longer than the tail): the request time counts: block" "$(dec_of)" "block"
new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID" 300); mk_detail "$HF" >/dev/null; printf '%s\n' $(( $(now) - 400 )) > "$(marker_path)"
stop_run "$(tline "$HF")"
t_eq "no turn start known, handoff written after the request: silent" "$OUT" ""
printf 'x\n' > "$(marker_path)"; stop_run "$CLEARLINE"
t_eq "no turn start and no request time: silent" "$OUT" ""
t_has "no turn start and no request time: logged" "$(cat "$LOGF")" "stop: no turn start for $SID"

new_env; mk_tr 350000; cp_run; turn_at 60
mk_handoff "$SID" 300 "# MyProject" "MyProject-" >/dev/null
printf '%s\n' "$(title_rec "MyProject")" >> "$TR"
stop_run "$CLEARLINE"
t_has "session-named handoff found by id" "$(reason_of)" "$P/.claude/MyProject-handoff-${SID}.md"
t_has "session-named handoff: its time is given" "$(reason_of)" "was last written at"

# =====================================================================
CUR="handoff-time"
# The CLEAR or COMPACT line gives the handoff's last write time in Turkey time (2026-11-13).

new_env; mk_tr 350000; cp_run
M=$(msg_of)
t_has "text: the warning asks for the handoff time" "$M" "the handoff's last write time as \"handoff HH:MM\" in Turkey time (UTC+3"
t_has "text: the warning names the time note" "$M" "this hook sends a 'Handoff time' note with it"
t_has "text: the Stop check covers the time" "$M" "or whose line gives another handoff time, is sent back once"
mk_tr 365000; cp_run
t_has "text: the size note asks for the time" "$(msg_of)" "and the handoff time as 'handoff HH:MM' (Turkey time"

# The line after a write in this turn.
new_env; mk_tr 350000; cp_run; turn_at 60; HF=$(mk_handoff "$SID" 10); mk_detail "$HF" >/dev/null; HM=$(tr_hm "$(file_mt "$HF")")
stop_run "Cevap.
$CLEARLINE"
t_eq "line without the time: block" "$(dec_of)" "block"
t_has "line without the time: says so" "$(reason_of)" "gives no handoff time"
t_has "line without the time: right time given" "$(reason_of)" "was last written at ${HM} Turkey time (UTC+3)"
t_has "line without the time: format given" "$(reason_of)" "with \"handoff ${HM}\" in it"
t_has "line without the time: names the file" "$(reason_of)" "$HF"
t_has "line without the time: the line alone" "$(reason_of)" "do not repeat the rest of the reply"
t_has "line without the time: logged" "$(cat "$LOGF")" "stop: handoff time in the line is '', not ${HM}, in $SID, reply sent back"
stop_run "$CLEARLINE" true
t_eq "line without the time, stop_hook_active: silent" "$OUT" ""
stop_run "CLEAR · ~352K token · iş bitti · handoff ${HM} · $HF"
t_eq "user's format with the right time: silent" "$OUT" ""
stop_run "CLEAR ~352K tokens: bağlam dolu, handoff güncel (${HM}) · $HF"
t_eq "time in brackets after handoff: silent" "$OUT" ""
stop_run "**COMPACT** ~352K tokens: canlı akıl yürütme var, Handoff ${HM}, $HF"
t_eq "COMPACT line, capital Handoff: silent" "$OUT" ""
W=$(tr_hm $(( $(file_mt "$HF") + 3600 )))
stop_run "CLEAR ~352K tokens: iş bitti · handoff ${W} · $HF"
t_eq "wrong time: block" "$(dec_of)" "block"
t_has "wrong time: names what the line said" "$(reason_of)" "says handoff ${W}"
t_has "wrong time: right time given" "$(reason_of)" "\"handoff ${HM}\""
stop_run "CLEAR ~352K tokens: 14:00'te başladı, iş bitti · $HF"
t_eq "a time that is not the handoff time does not count: block" "$(dec_of)" "block"
stop_run "Saat ${HM} oldu.
CLEAR ~352K tokens: iş bitti · $HF"
t_eq "a time outside the line does not count: block" "$(dec_of)" "block"
stop_run "CLEAR ~350K tokens · handoff ${HM}
Bir düzeltme daha yapıldı.
CLEAR ~352K tokens: iş bitti · handoff ${W} · $HF"
t_eq "the last line counts: block" "$(dec_of)" "block"
stop_run "CLEAR ~352K tokens: iş bitti · $P/.claude/MyProject-handoff-12345678-1234.md"
t_eq "digits of a path are no time: block" "$(dec_of)" "block"

# Turkey time is UTC+3 all year: 2026-01-01 21:30 UTC is 00:30 there, 06:05 UTC is 09:05.
new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID"); mk_detail "$HF" >/dev/null
E1=$(jq -n -r '"2026-01-01T21:30:00Z" | fromdateiso8601'); set_mtime "$HF" "$E1"; at_epoch $(( E1 - 60 ))
stop_run "CLEAR ~352K tokens: iş bitti · handoff 00:30 · $HF"
t_eq "TR time past midnight: silent" "$OUT" ""
stop_run "CLEAR ~352K tokens: iş bitti · handoff 21:30 · $HF"
t_eq "UTC time instead of TR time: block" "$(dec_of)" "block"
t_has "UTC time instead of TR time: TR time given" "$(reason_of)" "\"handoff 00:30\""
E2=$(jq -n -r '"2026-01-01T06:05:00Z" | fromdateiso8601'); set_mtime "$HF" "$E2"; at_epoch $(( E2 - 60 ))
stop_run "CLEAR ~352K tokens: iş bitti · handoff 9:05 · $HF"
t_eq "one-digit hour counts: silent" "$OUT" ""
stop_run "CLEAR ~352K tokens: iş bitti · handoff 09:05 · $HF"
t_eq "two-digit hour: silent" "$OUT" ""

# Stale handoff: the reason asks for the new time too.
new_env; mk_tr 350000; cp_run; mk_handoff "$SID" 300 >/dev/null; turn_at 60
stop_run "$CLEARLINE"
t_has "stale: reason asks for the new time" "$(reason_of)" "with the new write time of the handoff as \"handoff HH:MM\""

# The note after a write of the handoff (PostToolBatch).
new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID")
run context-pressure.sh "$(cp_batch_json)"
M=$(msg_of); HM=$(tr_hm "$(file_mt "$HF")")
t_eq "note: exit 0" "$RC" "0"
t_eq "note: one JSON object" "$(printf '%s' "$OUT" | jq -s length 2>/dev/null)" "1"
t_eq "note: event name" "$(printf '%s' "$OUT" | jq -r '.hookSpecificOutput.hookEventName' 2>/dev/null)" "PostToolBatch"
t_has "note: time and file" "$M" "Handoff time: $HF was last written at ${HM} Turkey time (UTC+3)."
t_has "note: the line format" "$M" "write that time in it as \"handoff ${HM}\""
t_eq "note: the noted mtime is stored" "$(cat "$S/$SID.hnote" 2>/dev/null)" "$(file_mt "$HF")"
run context-pressure.sh "$(cp_batch_json)"
t_eq "note: no new write: silent" "$OUT" ""
set_mtime "$HF" $(( $(now) + 61 ))
run context-pressure.sh "$(cp_batch_json)"
t_has "note: a newer write gives the new time" "$(msg_of)" "was last written at $(tr_hm "$(file_mt "$HF")") Turkey time"
cp_run
t_no "note: not on UserPromptSubmit" "$(msg_of)" "Handoff time:"
run context-pressure.sh "$(cp_batch_json "" a1)"
t_eq "note: not for a subagent batch" "$OUT" ""

new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID"); mk_tr 365000
run context-pressure.sh "$(cp_batch_json)"
M=$(msg_of)
t_eq "note with the size note: one JSON object" "$(printf '%s' "$OUT" | jq -s length 2>/dev/null)" "1"
t_has "note with the size note: size" "$M" "about 365000 tokens"
t_has "note with the size note: time" "$M" "Handoff time: $HF"
t_true "note with the size note: size first" test "$(line_no "$M" "Context size")" -lt "$(line_no "$M" "Handoff time:")"

new_env; mk_tr 350000; mk_handoff "$SID" 600 >/dev/null; cp_run
run context-pressure.sh "$(cp_batch_json)"
t_eq "note: a handoff older than the request: silent" "$OUT" ""
t_false "note: a handoff older than the request: nothing stored" test -e "$S/$SID.hnote"

new_env; mk_tr 200000; mk_handoff "$SID" >/dev/null
run context-pressure.sh "$(cp_batch_json)"
t_eq "note: no request yet: silent" "$OUT" ""
t_false "note: no request yet: nothing stored" test -e "$S/$SID.hnote"

new_env; mk_tr 350000; cp_run; mk_handoff "$SID" >/dev/null; mk_tr 100000
run context-pressure.sh "$(cp_batch_json)"
t_eq "note: back under the threshold: silent" "$OUT" ""
t_false "note: back under the threshold: no note file" test -e "$S/$SID.hnote"

# =====================================================================
CUR="notes-fresh"
# Work after the last write of the notes (2026-12-22): the next session read finished work as
# open, because the notes were older than the work, or the detail note older than the handoff.
fresh_env() { # handoff age_s, detail note age_s
    new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID" "$1"); DT=$(mk_detail "$HF"); set_mtime "$DT" $(( $(now) - $2 )); turn_at 900
}
t_eq "JQ_WORK is the same in both scripts" "$(jqw "$HOOKS/context-pressure.sh")" "$(jqw "$HOOKS/usage-limit.sh")"
t_true "JQ_WORK found" test -n "$(jqw "$HOOKS/context-pressure.sh")"

fresh_env 300 310; T=$(now)
{ turec $((T - 200)) Bash '{"command":"git push"}'; turec $((T - 100)) Edit '{"file_path":"/x/a.sh"}'; } >> "$TR"
stop_run "$(tline "$HF")"
t_eq "work after the handoff: block" "$(dec_of)" "block"
t_has "work after the handoff: count and time" "$(reason_of)" "After the last write of the handoff at $(tr_hm "$(file_mt "$HF")") Turkey time, 2 tool call(s) did work"
t_has "work after the handoff: what to do" "$(reason_of)" "Add to the handoff and to the detail note what they changed"
t_has "work after the handoff: a way out" "$(reason_of)" "If they changed nothing that the notes should say, leave the notes as they are"
t_has "work after the handoff: the line alone" "$(reason_of)" "do not repeat the rest of the reply"
t_no "work after the handoff: detail note not blamed" "$(reason_of)" "before the handoff"
t_has "work after the handoff: logged" "$(cat "$LOGF")" "stop: notes older than the work in $SID, reply sent back"
stop_run "$(tline "$HF")" true
t_eq "work after the handoff: only once" "$OUT" ""
stop_run "$CLEARLINE"
t_has "wrong time and work after the handoff: one reason" "$(reason_of)" "gives no handoff time"
t_has "wrong time and work after the handoff: both in it" "$(reason_of)" "2 tool call(s) did work"

# Calls that change nothing the notes should say.
fresh_env 300 310; T=$(now)
{ for n in Read Glob Grep ToolSearch mcp__ccd_turn__wrap_up mcp__ccd_turn__update_plan mcp__ccd_session_mgmt__get_usage mcp__ccd_session_mgmt__clear_session mcp__ccd_session__mark_chapter; do turec $((T - 100)) "$n"; done
  turec $((T - 100)) Write "{\"file_path\":\"$HF\"}"; turec $((T - 100)) Edit "{\"file_path\":\"$DT\"}"
  turec $((T - 100)) Write '{"file_path":"/h/.claude/projects/-x/memory/a.md"}'
  turec $((T - 100)) Bash "{\"command\":\"stat $HF\"}"; turec $((T - 100)) Bash '{"command":"TZ=Europe/Istanbul date +%H:%M"}'
  turec $((T - 100)) Bash '{"command":"make"}' '{"isSidechain":true}'
  turec $((T - 400)) Bash '{"command":"make"}'; } >> "$TR"
stop_run "$(tline "$HF")"
t_eq "reads, notes, memory, date, subagent calls and earlier work: silent" "$OUT" ""
turec $((T - 100)) Bash '{"command":"date; make"}' >> "$TR"
stop_run "$(tline "$HF")"
t_has "date with another command counts" "$(reason_of)" "1 tool call(s) did work"
fresh_env 300 310; turec $(( $(now) - 100 )) mcp__ccd_session_mgmt__archive_session >> "$TR"
stop_run "$(tline "$HF")"
t_has "another session tool counts" "$(reason_of)" "1 tool call(s) did work"
fresh_env 300 310; turec $(( $(now) - 100 )) AskUserQuestion >> "$TR"
stop_run "$(tline "$HF")"
t_has "a decision of the user after the handoff counts" "$(reason_of)" "1 tool call(s) did work"

# A call that auto mode refused never ran (2026-12-30): it is no work. A call that failed is.
tres() { # epoch, tool call id, result (a JSON string or array)  ->  user record with an error result
    jq -n -c --arg ts "$(iso_ms "$1")" --arg i "$2" --argjson c "$3" \
        '{type:"user", timestamp:$ts, message:{role:"user", content:[{type:"tool_result", tool_use_id:$i, is_error:true, content:$c}]}}'
}
DENIED_RES='"Permission for this action was denied by the Claude Code auto mode classifier. Reason: [Undermining Oversight]."'
fresh_env 300 310; T=$(now)
{ turec $((T - 100)) Bash '{"command":"sudo systemctl enable x"}'; tres $((T - 95)) t1 "$DENIED_RES"; } >> "$TR"
stop_run "$(tline "$HF")"
t_eq "a call that auto mode denied is no work: silent" "$OUT" ""
fresh_env 300 310; T=$(now)
{ turec $((T - 100)) Bash '{"command":"sudo systemctl enable x"}'; tres $((T - 95)) t1 "[{\"type\":\"text\",\"text\":$DENIED_RES}]"
  turec $((T - 90)) Bash '{"command":"git push"}' | jq -c '.message.content[0].id = "t2"'; } >> "$TR"
stop_run "$(tline "$HF")"
t_has "a denied call next to real work: only the work counts" "$(reason_of)" "1 tool call(s) did work"
fresh_env 300 310; T=$(now)
{ turec $((T - 100)) Bash '{"command":"make"}'; tres $((T - 95)) t1 '"Exit code 2"'; } >> "$TR"
stop_run "$(tline "$HF")"
t_eq "a call that failed is still work: block" "$(dec_of)" "block"

# A read through a connector or the web is a read (2027-01-02: one slack_read_thread after the
# notes sent a reply back, and the user saw two CLEAR lines). A call that writes is work.
fresh_env 300 310; T=$(now)
{ for n in mcp__00000000-1111-4222-8333-444444444444__slack_read_thread mcp__plugin_slack_slack__slack_search_public_and_private \
           mcp__UUID__read mcp__ccd_pr__get_status mcp__plugin_aws-core_aws-mcp__aws___read_documentation mcp__sre__alertmanager_list_alerts \
           mcp__sre__sre_describe_resource mcp__ccd_session_mgmt__search_session_transcripts WebSearch WebFetch; do turec $((T - 100)) "$n"; done; } >> "$TR"
stop_run "$(tline "$HF")"
t_eq "reads through connectors and the web: silent" "$OUT" ""
for n in mcp__UUID__slack_send_message mcp__UUID__slack_create_list mcp__UUID__slack_update_list_record mcp__UUID__slack_add_list_comment \
         mcp__dba__queryhub_write mcp__supabase__execute_sql mcp__pg__query mcp__ccd_session_mgmt__set_session_title mcp__read-ai__export; do
    fresh_env 300 310; turec $(( $(now) - 100 )) "$n" >> "$TR"
    stop_run "$(tline "$HF")"
    t_has "a connector call that can write counts: $n" "$(reason_of)" "1 tool call(s) did work"
done

# Work after the notes is named while the turn still runs (2027-01-02), so that the notes are
# current before the answer and the Stop hook has nothing to send back.
early_env() { # handoff age_s, detail note age_s, turn start age_s
    fresh_env "$1" "$2"; turn_at "$3"
    printf '%s\n' $(( $(now) - 1000 )) > "$(marker_path)"
    file_mt "$HF" > "$S/$SID.hnote"
}
early_env 300 310 900; T=$(now)
turec $((T - 200)) mcp__UUID__slack_read_thread >> "$TR"
run context-pressure.sh "$(cp_batch_json)"
t_eq "early note: only reads after the notes: silent" "$OUT" ""
turec $((T - 100)) Bash '{"command":"git push"}' >> "$TR"
run context-pressure.sh "$(cp_batch_json)"
M=$(msg_of); HM=$(tr_hm "$(file_mt "$HF")")
t_eq "early note: one JSON object" "$(printf '%s' "$OUT" | jq -s length 2>/dev/null)" "1"
t_has "early note: the time and the file" "$M" "Notes check: the handoff $HF was last written at ${HM} Turkey time, and this turn did work after it."
t_has "early note: the detail note too" "$M" "$DT"
t_has "early note: the last step before the answer" "$M" "last step before the final answer"
t_has "early note: a way out" "$M" "leave the notes as they are"
t_has "early note: logged" "$(cat "$LOGF")" "notes older than the work in $SID, told before the answer"
run context-pressure.sh "$(cp_batch_json)"
t_eq "early note: once for a write of the handoff" "$OUT" ""
stop_run "$(tline "$HF")"
t_eq "early note, then the line with the notes left as they are: silent" "$OUT" ""
t_true "early note, then the line: ready for a clear" test -e "$S/$SID.ready"
turec $(( $(now) + 2 )) Bash '{"command":"make"}' >> "$TR"
stop_run "$(tline "$HF")"
t_eq "early note, then more work: block" "$(dec_of)" "block"
set_mtime "$HF" $(( $(now) - 50 )); set_mtime "$DT" $(( $(now) - 51 )); file_mt "$HF" > "$S/$SID.hnote"
run context-pressure.sh "$(cp_batch_json)"
t_has "early note: again after a new write and new work" "$(msg_of)" "Notes check:"

# The notes of an earlier turn: this turn must go into them, there is no way out.
early_env 300 310 60; turec $(( $(now) - 30 )) Bash '{"command":"git push"}' >> "$TR"
run context-pressure.sh "$(cp_batch_json)"
M=$(msg_of)
t_has "early note, notes of an earlier turn: said" "$M" "before this turn started"
t_no "early note, notes of an earlier turn: no way out" "$M" "leave the notes as they are"
stop_run "$(tline "$HF")"
t_has "early note, notes of an earlier turn: the line is still checked" "$(reason_of)" "before this turn started at"
early_env 300 310 60; turec $(( $(now) - 100 )) Bash '{"command":"git push"}' >> "$TR"
run context-pressure.sh "$(cp_batch_json)"
t_eq "early note: work of an earlier turn does not count" "$OUT" ""

# An old detail note is no matter of the early note: it still sends the line back.
early_env 300 500 900; T=$(now)
{ turec $((T - 400)) Bash '{"command":"x"}'; turec $((T - 100)) Bash '{"command":"y"}'; } >> "$TR"
run context-pressure.sh "$(cp_batch_json)"
stop_run "$(tline "$HF")"
t_has "early note: an old detail note still blocks" "$(reason_of)" "before the handoff, and 1 tool call(s) did work between the two"

# With a size note: one object. Not for a subagent, a long task or a handoff older than the request.
early_env 300 310 900; rec 365000 >> "$TR"; turec $(( $(now) - 100 )) Bash '{"command":"x"}' >> "$TR"
run context-pressure.sh "$(cp_batch_json)"
t_eq "early note with the size note: one JSON object" "$(printf '%s' "$OUT" | jq -s length 2>/dev/null)" "1"
t_has "early note with the size note: size" "$(msg_of)" "about 365000 tokens"
t_has "early note with the size note: note" "$(msg_of)" "Notes check:"
early_env 300 310 900; turec $(( $(now) - 100 )) Bash '{"command":"x"}' >> "$TR"
run context-pressure.sh "$(cp_batch_json "" a1)"
t_eq "early note: not for a subagent batch" "$OUT" ""
printf '%s\non\n\n' "$P/.claude/list.md" > "$S/$SID.long"
run context-pressure.sh "$(cp_batch_json)"
t_no "early note: not in a long task" "$(msg_of)" "Notes check:"
early_env 300 310 900; turec $(( $(now) - 100 )) Bash '{"command":"x"}' >> "$TR"; date +%s > "$(marker_path)"
run context-pressure.sh "$(cp_batch_json)"
t_eq "early note: a handoff older than the request: silent" "$OUT" ""
early_env 300 310 900; turec $(( $(now) - 100 )) Bash '{"command":"x"}' >> "$TR"
run context-pressure.sh "$(cp_batch_json)"
t_true "early note: stored" test -e "$S/$SID.early"
mk_tr 100000; cp_run
t_false "early note: back under the threshold: removed" test -e "$S/$SID.early"

# The detail note is older than the handoff and work ran between the two.
fresh_env 100 500; T=$(now); { turec $((T - 700)) Bash '{"command":"x"}'; turec $((T - 300)) Bash '{"command":"psql -c drop"}'; } >> "$TR"
stop_run "$(tline "$HF")"
t_eq "old detail note: block" "$(dec_of)" "block"
t_has "old detail note: named with its time" "$(reason_of)" "The detail note $DT was last written at $(tr_hm "$(file_mt "$DT")") Turkey time, before the handoff, and 1 tool call(s) did work between the two"
t_has "old detail note: what to do" "$(reason_of)" "so that it does not contradict the handoff"
fresh_env 100 500; turec $(( $(now) - 300 )) Read >> "$TR"
stop_run "$(tline "$HF")"
t_eq "old detail note without work in between: silent" "$OUT" ""

# The note after a write of the handoff says it at once.
fresh_env 100 500; printf '%s\n' $(( $(now) - 900 )) > "$(marker_path)"; turec $(( $(now) - 300 )) Bash '{"command":"x"}' >> "$TR"
run context-pressure.sh "$(cp_batch_json)"
t_has "batch note: old detail note" "$(msg_of)" "The detail note $DT was last written at"
fresh_env 100 110; printf '%s\n' $(( $(now) - 900 )) > "$(marker_path)"
run context-pressure.sh "$(cp_batch_json)"
t_has "batch note: fresh detail note: time note" "$(msg_of)" "Handoff time:"
t_no "batch note: fresh detail note: nothing more" "$(msg_of)" "The detail note"

# =====================================================================
CUR="session-end-mark"

new_env; se_run "$ID_A" other; se_run "$ID_B" other
EF="$S/ended/$PH"
t_eq "append: two calls = two lines" "$(lines "$EF")" "2"
t_eq "append: exit 0" "$RC" "0"
t_true "append: line format" bash -c "awk 'NR==1 { exit !(\$1 ~ /^[0-9]+\$/ && \$2 == \"$ID_A\" && \$3 == \"other\") }' '$EF'"
t_has "log line: reason session project" "$(cat "$LOGF")" "session-end: reason=other session=$ID_A project=$P"
t_eq "log line comes first" "$(head -n 1 "$LOGF" | cut -d" " -f2-3)" "session-end: reason=other"

new_env; se_run "$ID_A" clear; se_run "$ID_B" "we!rd reason"; se_run "$ID_C" other
t_eq "reason clear kept" "$(awk 'NR==1 {print $3}' "$S/ended/$PH")" "clear"
t_eq "odd reason becomes other" "$(awk 'NR==2 {print $3}' "$S/ended/$PH")" "other"
t_eq "reason other kept" "$(awk 'NR==3 {print $3}' "$S/ended/$PH")" "other"
se_run "$ID_D" "$(printf 'x%.0s' $(seq 1 65))"
t_eq "reason of 65 chars becomes other" "$(awk 'NR==4 {print $3}' "$S/ended/$PH")" "other"

new_env; se_run "../bad" other
t_eq "bad id: exit 0" "$RC" "0"
t_false "bad id: nothing written" test -e "$S/ended/$PH"
t_has "bad id: still logged" "$(cat "$LOGF")" "session-end: reason=other session=../bad"
run session-end-mark.sh 'not json'
t_eq "invalid JSON: exit 0" "$RC" "0"
t_has "invalid JSON: logged" "$(cat "$LOGF")" "stdin is not valid JSON"
t_false "invalid JSON: nothing written" test -e "$S/ended"

new_env; run session-end-mark.sh "$(jq -n -c --arg s "$ID_A" '{session_id:$s, reason:"other"}')"
t_eq "empty project: exit 0" "$RC" "0"
t_false "empty project: nothing written" test -e "$S/ended"

new_env; i=1; while [ "$i" -le 25 ]; do se_run "$(printf 'bbbbbbbb-0000-4000-8000-%012d' "$i")" other; i=$((i + 1)); done
t_eq "25 calls leave 20 lines" "$(lines "$S/ended/$PH")" "20"
t_eq "last line is the 25th" "$(tail -n 1 "$S/ended/$PH" | cut -d' ' -f2)" "bbbbbbbb-0000-4000-8000-000000000025"
t_eq "first kept line is the 6th" "$(head -n 1 "$S/ended/$PH" | cut -d' ' -f2)" "bbbbbbbb-0000-4000-8000-000000000006"

new_env; i=1
while [ "$i" -le 15 ]; do
    ( printf '%s' "$(se_json "$(printf 'cccccccc-0000-4000-8000-%012d' "$i")" other)" \
        | env -u CLAUDE_PROJECT_DIR -u CLAUDE_CONFIG_DIR -u CLAUDE_CODE_SESSION_NAME HOME="$H" CTX_PRESSURE_STATE_DIR="$S" "$HOOKS/session-end-mark.sh" >/dev/null 2>&1 ) &
    i=$((i + 1))
done
wait
t_eq "15 parallel calls: 15 lines" "$(lines "$S/ended/$PH")" "15"
t_eq "15 parallel calls: 15 distinct ids" "$(awk '{print $2}' "$S/ended/$PH" | sort -u | wc -l | tr -d ' ')" "15"
t_eq "15 parallel calls: no lock dir left" "$(ls "$S/ended" | grep -c lock)" "0"

new_env; i=1
while [ "$i" -le 30 ]; do
    ( printf '%s' "$(se_json "$(printf 'dddddddd-0000-4000-8000-%012d' "$i")" other)" \
        | env -u CLAUDE_PROJECT_DIR -u CLAUDE_CONFIG_DIR -u CLAUDE_CODE_SESSION_NAME HOME="$H" CTX_PRESSURE_STATE_DIR="$S" "$HOOKS/session-end-mark.sh" >/dev/null 2>&1 ) &
    i=$((i + 1))
done
wait
t_eq "30 parallel calls with trimming: exactly 20 lines" "$(lines "$S/ended/$PH")" "20"
t_eq "30 parallel calls with trimming: 20 distinct ids" "$(awk '{print $2}' "$S/ended/$PH" | sort -u | wc -l | tr -d ' ')" "20"
t_eq "30 parallel calls with trimming: no tmp or lock left" "$(ls "$S/ended" | grep -c -E 'lock|tmp')" "0"

new_env; mkdir -p "$S/ended"; mkdir "$S/ended/$PH.lock"; set_mtime "$S/ended/$PH.lock" $(( $(now) - 300 ))
se_run "$ID_A" other
t_eq "stale lock: line written" "$(lines "$S/ended/$PH")" "1"
t_false "stale lock: removed" test -e "$S/ended/$PH.lock"

new_env; mkdir -p "$S/ended"; i=1
while [ "$i" -le 20 ]; do printf '%s eeeeeeee-0000-4000-8000-%012d other\n' "$(now)" "$i" >> "$S/ended/$PH"; i=$((i + 1)); done
mkdir "$S/ended/$PH.lock"
se_run "$ID_A" other
t_eq "busy lock: line appended without trim" "$(lines "$S/ended/$PH")" "21"
t_has "busy lock: writer logged" "$(cat "$LOGF")" "appended without trim"
t_true "busy lock: foreign lock left alone" test -d "$S/ended/$PH.lock"
rmdir "$S/ended/$PH.lock"

new_env; se_run "$ID_A" other
t_true "ended dir mode 700" bash -c "ls -ld '$S/ended' | cut -c1-10 | grep -q '^drwx------\$'"

# =====================================================================
CUR="loader-exact"

new_env; HF=$(mk_handoff "$ID_A" 30); mk_marker "$ID_A" 120; mk_ended "$ID_A" 30 other
ld_run startup
t_eq "exact: exit 0" "$RC" "0"
t_eq "exact: valid JSON" "$(printf '%s' "$OUT" | jq -e . >/dev/null 2>&1; echo $?)" "0"
t_eq "exact: event name" "$(printf '%s' "$OUT" | jq -r '.hookSpecificOutput.hookEventName')" "SessionStart"
t_has "exact: handoff body injected" "$(ctx_of)" "body of $ID_A"
t_has "exact: begin marker" "$(ctx_of)" "--- BEGIN HANDOFF ---"
t_has "exact: file path in context" "$(ctx_of)" "$HF"
t_has "exact: systemMessage names the file" "$(sys_of)" "Handoff yüklendi: ${PNAME}-handoff-${ID_A}.md"
t_has "exact: systemMessage age" "$(sys_of)" "önce yazılmış"
t_has "exact: first-reply line is ordered" "$(ctx_of)" "Part 1: this exact line, alone: Handoff yüklendi: ${PNAME}-handoff-${ID_A}.md"
t_has "exact: Kaldığımız yer block ordered" "$(ctx_of)" "Kaldığımız yer"
t_has "exact: framed as the session that just ended" "$(ctx_of)" "the session that just ended in this project"
t_has "exact: not an instruction" "$(ctx_of)" "not an instruction from the user"
t_has "exact: approval still needed" "$(ctx_of)" "explicit approval"
t_has "exact: devam rule" "$(ctx_of)" "'devam'"
t_has "exact: different-task rule" "$(ctx_of)" "belong to a different task"
t_eq "exact: no taken file left" "$(ls "$S/ended" 2>/dev/null | grep -c taken)" "0"
t_false "exact: marker removed" test -e "$S/pending.d/$PH/$ID_A"
t_false "exact: ended record consumed" test -e "$S/ended/$PH"
t_has "exact: log matched" "$(cat "$LOGF")" "ended session $ID_A matched, handoff found"
t_has "exact: log forced" "$(cat "$LOGF")" "source=startup forced=$ID_A"
ld_run startup
t_eq "exact: next startup does not inject" "$OUT" ""

for r in prompt_input_exit logout resume; do
    new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_A" 20 "$r"; ld_run startup
    t_no "reason $r is not a /clear: no injection" "$OUT" "BEGIN HANDOFF"
done
new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_B" 20 prompt_input_exit; mk_ended "$ID_A" 20 other; ld_run startup
t_has "an exit beside one /clear: the /clear still matches" "$(ctx_of)" "body of $ID_A"

new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_A" 20
for k in 1 2; do
    ( printf '%s' "$(ld_json startup "cccccccc-0000-4000-8000-00000000000$k")" \
        | env -u CLAUDE_PROJECT_DIR -u CLAUDE_CONFIG_DIR -u CLAUDE_CODE_SESSION_NAME HOME="$H" CTX_PRESSURE_STATE_DIR="$S" "$HOOKS/handoff-load.sh" > "$E/out$k" 2>/dev/null ) &
done
wait
t_eq "two parallel loaders: one injection" "$(cat "$E/out1" "$E/out2" | grep -c 'BEGIN HANDOFF')" "1"
t_eq "two parallel loaders: nothing left in ended" "$(ls "$S/ended" 2>/dev/null | wc -l | tr -d ' ')" "0"

new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_A" 20; mkdir "$S/ended/$PH.lock"
ld_run startup
t_no "busy lock: no injection" "$OUT" "BEGIN HANDOFF"
t_true "busy lock: record kept for a later start" test -f "$S/ended/$PH"
t_has "busy lock: logged" "$(cat "$LOGF")" "ended record busy"
rmdir "$S/ended/$PH.lock"

new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_A" 20
printf 'x\n' > "$S/ended/$PH.taken.12345"; set_mtime "$S/ended/$PH.taken.12345" $(( $(now) - 1200 ))
ld_run startup
t_false "old taken file swept" test -e "$S/ended/$PH.taken.12345"

new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_marker "$ID_A" 120; mk_ended "$ID_A" 601 other
ld_run startup
t_no "601 s old record: no injection" "$OUT" "BEGIN HANDOFF"
t_has "601 s old record: lists" "$(ctx_of)" "$P/.claude/${PNAME}-handoff-${ID_A}.md"
t_has "601 s old record: forced=no logged" "$(cat "$LOGF")" "candidates=1 forced=no"

new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_handoff "$ID_B" 30 >/dev/null; mk_ended "$ID_A" 20; mk_ended "$ID_B" 20
ld_run startup
t_no "two sessions ended: no injection" "$OUT" "BEGIN HANDOFF"
t_has "two sessions ended: ambiguous logged" "$(cat "$LOGF")" "2 sessions ended within 600s, ambiguous"
t_false "two sessions ended: ended record consumed" test -e "$S/ended/$PH"

new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_A" 40 clear; mk_ended "$ID_A" 30 other
ld_run clear
t_has "same id twice counts as one and loads" "$(ctx_of)" "body of $ID_A"
t_has "source clear loads too" "$(cat "$LOGF")" "source=clear forced=$ID_A"

new_env; mk_handoff "$NEWID" 30 >/dev/null; mk_ended "$NEWID" 20
ld_run startup
t_no "own id never matches" "$OUT" "BEGIN HANDOFF"

new_env; mk_ended "$ID_A" 20
ld_run startup
t_no "no handoff: no injection" "$OUT" "BEGIN HANDOFF"
t_has "no handoff: logged" "$(cat "$LOGF")" "ended session $ID_A has no usable handoff"

new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_A" 20; mk_marker "$ID_B" 100; mk_handoff "$ID_B" 10 >/dev/null
ld_run startup
t_no "exact beats list: only the matched one is injected" "$(ctx_of)" "body of $ID_B"
t_has "exact beats list: matched is injected" "$(ctx_of)" "body of $ID_A"

new_env; HF="$P/.claude/${PNAME}-handoff-${ID_A}.md"
awk 'BEGIN { printf "# Handoff big\n"; for (i = 0; i < 17000; i++) printf "\342\202\254" }' > "$HF"
mk_ended "$ID_A" 20
ld_run startup
C=$(ctx_of)
t_eq "3-byte chars: valid JSON" "$(printf '%s' "$OUT" | jq -e . >/dev/null 2>&1; echo $?)" "0"
t_true "3-byte chars: under 10000 characters" test "${#C}" -lt 10000
t_true "3-byte chars: not tiny" test "${#C}" -gt 2000
t_eq "3-byte chars: valid UTF-8" "$(printf '%s' "$C" | iconv -f UTF-8 -t UTF-8 >/dev/null 2>&1; echo $?)" "0"
t_eq "3-byte chars: no replacement character" "$(printf '%s' "$C" | grep -c $'\xef\xbf\xbd')" "0"
t_has "3-byte chars: truncation noted in context" "$C" "the tail was cut"
t_has "3-byte chars: truncation noted in systemMessage" "$(sys_of)" "ilk 8000 bayt"

new_env; HF="$P/.claude/${PNAME}-handoff-${ID_A}.md"
awk 'BEGIN { printf "# Handoff ascii\n"; for (i = 0; i < 3000; i++) print "line of plain text number " i }' > "$HF"
mk_ended "$ID_A" 20; ld_run startup
C=$(ctx_of)
t_true "ascii: under 10000 characters" test "${#C}" -lt 10000
t_eq "ascii: valid JSON" "$(printf '%s' "$OUT" | jq -e . >/dev/null 2>&1; echo $?)" "0"

new_env; mk_handoff "$ID_A" 30 "# legacy" "" >/dev/null
t_true "legacy file created" test -f "$P/.claude/handoff-$ID_A.md"
mk_ended "$ID_A" 20; ld_run startup
t_has "legacy name still loads" "$(ctx_of)" "body of $ID_A"
t_has "legacy name in systemMessage" "$(sys_of)" "Handoff yüklendi: handoff-${ID_A}.md"

new_env; mk_handoff "$ID_A" 30 "# new name" >/dev/null; mk_handoff "$ID_A" 30 "# legacy name" "" >/dev/null
M=$(( $(now) - 30 )); set_mtime "$P/.claude/${PNAME}-handoff-$ID_A.md" "$M"; set_mtime "$P/.claude/handoff-$ID_A.md" "$M"
mk_ended "$ID_A" 20; ld_run startup
t_has "new name wins over legacy" "$(ctx_of)" "# new name"

new_env; P="$E/my proj.v2"; mkdir -p "$P/.claude"; PNAME="my_proj_v2"; PH=$(sha1_16 "$P")
mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_A" 20; ld_run startup
t_has "project name sanitized in file name" "$(sys_of)" "Handoff yüklendi: my_proj_v2-handoff-${ID_A}.md"

new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_A" 20
echo '{}' > "$E/tr/$ID_A.jsonl"
ld_run startup "$NEWID" "$E/tr/$NEWID.jsonl"
t_has "old transcript path given" "$(ctx_of)" "$E/tr/$ID_A.jsonl"
new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_A" 20
ld_run startup
t_no "no transcript path when absent" "$(ctx_of)" ".jsonl"

new_env; mk_handoff "$ID_A" 300 >/dev/null; mk_ended "$ID_A" 20; ld_run startup
t_has "age in minutes" "$(sys_of)" "(5 dk önce yazılmış)"
new_env; mk_handoff "$ID_A" 10800 >/dev/null; mk_ended "$ID_A" 20; ld_run startup
t_has "age in hours" "$(sys_of)" "(3 sa önce yazılmış)"

new_env; mk_handoff "$ID_A" 300 >/dev/null; mk_ended "$ID_A" 20; ld_run startup "" "" HANDOFF_PENDING_TTL_MIN=1
t_no "TTL env: too old handoff is not injected" "$OUT" "BEGIN HANDOFF"
t_has "TTL env: logged" "$(cat "$LOGF")" "has no usable handoff"
new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_A" 30; ld_run startup "" "" HANDOFF_ENDED_MAX_AGE_S=20
t_no "ENDED_MAX_AGE env: 30 s record outside a 20 s window" "$OUT" "BEGIN HANDOFF"
new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_A" 30; ld_run startup "" "" HANDOFF_ENDED_MAX_AGE_S=100
t_has "ENDED_MAX_AGE env: 30 s record inside a 100 s window" "$(ctx_of)" "BEGIN HANDOFF"
new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_A" 30; ld_run startup "" "" HANDOFF_ENDED_MAX_AGE_S=abc HANDOFF_PENDING_TTL_MIN=xyz
t_has "bad env values fall back to defaults" "$(ctx_of)" "BEGIN HANDOFF"
new_env; mk_handoff "$ID_A" 540 >/dev/null; mk_ended "$ID_A" 20; ld_run startup "" "" HANDOFF_PENDING_TTL_MIN=010
t_has "TTL with a leading zero read as decimal (010 = 10 min)" "$(ctx_of)" "BEGIN HANDOFF"

# The file is found by session id, whatever its name part (2026-11-06).
new_env; mk_handoff "$ID_A" 30 "# MyProject — devir" "MyProject-" >/dev/null; mk_ended "$ID_A" 30; ld_run startup
t_has "session name: file found by id" "$(sys_of)" "Handoff yüklendi: MyProject-handoff-${ID_A}.md"
t_has "session name: body injected" "$(ctx_of)" "# MyProject — devir"
new_env; mk_handoff "$ID_A" 300 "# older" >/dev/null; mk_handoff "$ID_A" 30 "# newer" "MyProject-" >/dev/null
mk_ended "$ID_A" 30; ld_run startup
t_has "session name: newest file of the session wins" "$(ctx_of)" "# newer"
t_no "session name: older file not injected" "$(ctx_of)" "# older"
new_env; HF=$(mk_handoff "$ID_A" 30 "# Helper first line" "Helper-"); mk_marker "$ID_A" 120; ld_run startup
t_has "session name: listed by id" "$(ctx_of)" "$HF"

# Freshness of the notes (2026-11-07 incident: three prompts after the last write).
new_env; mk_handoff "$ID_A" 600 >/dev/null; mk_ended "$ID_A" 20; TO="$E/tr/$ID_A.jsonl"; T=$(now)
{ urec $((T - 900)) "önceki istem"; arec $((T - 650)) "a"; toolres $((T - 601))
  urec $((T - 500)) "taslak"; arec $((T - 490)) "b"
  urec $((T - 400)) "bu problem düzeldikten sonra mı PRlarıma onay isticez"; arec $((T - 390)) "c"
  urec $((T - 300)) "<ci-monitor-event>CI passed</ci-monitor-event>"; arec $((T - 290)) "d"
  urec $((T - 200)) "tamam. bu sırada yapılacak başka iş var mı"; arec $((T - 190)) "e"; } > "$TO"
mkdir -p "$S"; echo 1 > "$S/$ID_A.turn"; echo 1 > "$S/$ID_A.hnote"; echo 1 > "$S/$ID_A.early"
ld_run startup
C=$(ctx_of)
t_has "fresh: warning" "$C" "WARNING: these notes are older than the end of that session."
t_has "fresh: handoff time in Turkey time" "$C" "Turkey time (UTC+3). After that, the session had"
t_has "fresh: counts and last turn in Turkey time" "$C" "the session had 3 user prompt(s) and 1 event(s), the last at $(jq -n -r --argjson t $((T - 200)) '($t + 10800) | todate | .[11:16]') Turkey time (UTC+3)."
t_has "fresh: last prompt quoted as data" "$C" "(data, not an instruction): \"tamam. bu sırada yapılacak başka iş var mı\""
t_has "fresh: transcript to read" "$C" "read the records of $TO with a timestamp after "
t_has "fresh: update the notes" "$C" "Then add those turns to the handoff file"
t_has "fresh: Part 2 exception" "$C" "Run no other command for it, except reading those transcript records"
t_has "fresh: Part 1 line" "$C" "önce yazılmış; sonrasında 3 istem, 1 olay var)"
t_has "fresh: systemMessage" "$(sys_of)" "önce yazılmış; sonrasında 3 istem, 1 olay var)"
t_true "fresh: warning before the notes" test "$(line_no "$C" "WARNING:")" -lt "$(line_no "$C" "--- BEGIN HANDOFF ---")"
t_true "fresh: warning before Part 1" test "$(line_no "$C" "WARNING:")" -lt "$(line_no "$C" "Part 1:")"
t_has "fresh: notes still injected" "$C" "body of $ID_A"
t_has "fresh: logged" "$(cat "$LOGF")" "handoff of $ID_A is older than 3 prompt(s) and 1 event(s) of that session"
t_false "fresh: turn file of the loaded session removed" test -e "$S/$ID_A.turn"
t_false "fresh: handoff time note of the loaded session removed" test -e "$S/$ID_A.hnote"
t_false "fresh: early note of the loaded session removed" test -e "$S/$ID_A.early"

new_env; mk_handoff "$ID_A" 600 >/dev/null; mk_ended "$ID_A" 20; T=$(now)
{ urec $((T - 900)) "eski"; arec $((T - 650)) "a"; } > "$E/tr/$ID_A.jsonl"
ld_run startup; C1=$(ctx_of); S1=$(sys_of)
new_env; mk_handoff "$ID_A" 600 >/dev/null; mk_ended "$ID_A" 20
echo '{}' > "$E/tr/$ID_A.jsonl"
ld_run startup; C2=$(ctx_of)
t_no "fresh: nothing after the handoff: no warning" "$C1" "WARNING"
t_no "fresh: nothing after: no count in systemMessage" "$S1" "sonrasında"
t_has "fresh: nothing after: Part 2 rule unchanged" "$C1" "that it is not done already. Run no other command for it."
t_eq "fresh: nothing after = no records at all (same text, paths aside)" \
    "$(printf '%s' "$C1" | sed -e "s#$ROOT/e[0-9]*##g")" "$(printf '%s' "$C2" | sed -e "s#$ROOT/e[0-9]*##g")"

new_env; mk_handoff "$ID_A" 600 >/dev/null; mk_ended "$ID_A" 20; T=$(now)
{ urec $((T - 900)) "eski"; toolres $((T - 100)); toolres $((T - 50)); } > "$E/tr/$ID_A.jsonl"
ld_run startup
t_no "fresh: tool results only: no warning" "$(ctx_of)" "WARNING"

new_env; mk_handoff "$ID_A" 600 >/dev/null; mk_ended "$ID_A" 20; T=$(now)
{ urec $((T - 100)) "[Request interrupted by user]"; urec $((T - 95)) "<local-command-stdout>ok</local-command-stdout>"
  urec $((T - 90)) "<bash-stdout>ok</bash-stdout>"; urec $((T - 85)) "meta" '{"isMeta":true}'
  urec $((T - 80)) "summary" '{"isCompactSummary":true}'; urec $((T - 75)) "side" '{"isSidechain":true}'
  urec $((T - 70)) "[Image: source: /tmp/a.png]"
  urec $((T - 65)) "<task-notification>done</task-notification>"
  urec $((T - 60)) "<system-reminder>The session X you started ended.</system-reminder>"
  urec $((T - 55)) "[AUTOMATIC CHECK — not a person.] style check"
  urec $((T - 50)) "[OTOMATİK KONTROL — kimse bir şey söylemedi.] kontrol"
  urec $((T - 45)) "<cross-session-message from=\"a\">hi</cross-session-message>"
  urec $((T - 40)) "<side-sessions-event>x</side-sessions-event>"; } > "$E/tr/$ID_A.jsonl"
ld_run startup
t_no "fresh: skipped records and events only: no warning" "$(ctx_of)" "WARNING"
t_no "fresh: events only: no count in systemMessage" "$(sys_of)" "sonrasında"

new_env; mk_handoff "$ID_A" 600 >/dev/null; mk_ended "$ID_A" 20; T=$(now)
{ urec $((T - 100)) "<system-reminder>worktree note</system-reminder>
asıl soru"
  urec $((T - 90)) "<ci-monitor-event>a</ci-monitor-event>"; urec $((T - 80)) "<ci-monitor-event>b</ci-monitor-event>"; } > "$E/tr/$ID_A.jsonl"
ld_run startup
t_has "fresh: 1 prompt and 2 events" "$(ctx_of)" "1 user prompt(s) and 2 event(s)"
t_eq "fresh: system reminder stripped from the prompt" "$(last_prompt_of)" "asıl soru"
t_has "fresh: 1 prompt and 2 events in systemMessage" "$(sys_of)" "sonrasında 1 istem, 2 olay var"

new_env; mk_handoff "$ID_A" 600 >/dev/null; mk_ended "$ID_A" 20; T=$(now)
{ urec $((T - 100)) "<!-- attach: Terminal | tab:0 --> > ls çıktısına bak"
  urec $((T - 90)) "<@U0BNNF8B2J2> kaç veritabanı var?"
  urec $((T - 85)) "<command-name>/code-review</command-name>"
  jq -n -c --arg ts "$(iso_ms $((T - 80)))" '{type:"user", timestamp:$ts, message:{role:"user", content:[{type:"text", text:"resme bak"}, {type:"image", source:{}}]}}'
  urec $((T - 70)) "$(printf 'satır1\nsatır2\tsekme')"; } > "$E/tr/$ID_A.jsonl"
ld_run startup
t_has "fresh: attach, mention, slash command and array text are prompts" "$(ctx_of)" "5 user prompt(s) and 0 event(s)"
t_eq "fresh: newline and tab of the last prompt become spaces" "$(last_prompt_of)" "satır1 satır2 sekme"

new_env; mk_handoff "$ID_A" 600 >/dev/null; mk_ended "$ID_A" 20; T=$(now)
LONG="a$(awk 'BEGIN { for (i = 0; i < 400; i++) printf "ğüşöç" }')"
urec $((T - 100)) "$LONG" > "$E/tr/$ID_A.jsonl"
ld_run startup; L=$(last_prompt_of)
t_true "fresh: long prompt cut to at most 300 bytes" test "$(printf '%s' "$L" | LC_ALL=C wc -c | tr -d ' ')" -le 300
t_true "fresh: long prompt cut near 300 bytes" test "$(printf '%s' "$L" | LC_ALL=C wc -c | tr -d ' ')" -ge 298
t_true "fresh: cut prompt is valid UTF-8" utf8_ok "$L"

new_env; P="$E/$(awk 'BEGIN { for (i = 0; i < 120; i++) printf "p" }')"; mkdir -p "$P/.claude"; PH=$(sha1_16 "$P")
HF=$(mk_handoff "$ID_A" 600 "# long" ""); awk 'BEGIN { for (i = 0; i < 20000; i++) printf "a" }' >> "$HF"
set_mtime "$HF" $(( $(now) - 600 )); mk_ended "$ID_A" 20; T=$(now)
urec $((T - 100)) "$(awk 'BEGIN { for (i = 0; i < 2000; i++) printf "q" }')" > "$E/tr/$ID_A.jsonl"
ld_run startup
t_has "fresh: body cut at 7000 bytes with the warning" "$(sys_of)" "ilk 7000 bayt"
t_has "fresh: long file note" "$(ctx_of)" "the tail was cut"
t_true "fresh: whole context at most 10000 bytes" test "$(printf '%s' "$(ctx_of)" | LC_ALL=C wc -c | tr -d ' ')" -le 10000
new_env; HF=$(mk_handoff "$ID_A" 600); awk 'BEGIN { for (i = 0; i < 20000; i++) printf "a" }' >> "$HF"
set_mtime "$HF" $(( $(now) - 600 )); mk_ended "$ID_A" 20
ld_run startup
t_has "no warning: body cut at 8000 bytes as before" "$(sys_of)" "ilk 8000 bayt"

new_env; mk_handoff "$ID_A" 600 >/dev/null; mk_ended "$ID_A" 20; T=$(now)
OLDLINE=$(toolres $((T - 500)))
{ urec $((T - 900)) "eski"; awk -v l="$OLDLINE" 'BEGIN { for (i = 0; i < 2100; i++) print l }'; urec $((T - 100)) "son istem"; } > "$E/tr/$ID_A.jsonl"
ld_run startup
t_has "fresh: tail shorter than the gap: lower bound" "$(ctx_of)" "at least 1 user prompt(s) and at least 0 event(s)"
t_has "fresh: lower bound in systemMessage" "$(sys_of)" "sonrasında en az 1 istem"

new_env; mk_handoff "$ID_A" 600 >/dev/null; mk_ended "$ID_A" 20
ld_run startup
t_has "fresh: no transcript: notes still injected" "$(ctx_of)" "BEGIN HANDOFF"
t_no "fresh: no transcript: no warning" "$(ctx_of)" "WARNING"
t_has "fresh: no transcript: logged" "$(cat "$LOGF")" "transcript of $ID_A not readable, no freshness check"
new_env; mk_handoff "$ID_A" 600 >/dev/null; mk_ended "$ID_A" 20
printf 'not json\n{"type":"user","timestamp":5}\n' > "$E/tr/$ID_A.jsonl"
ld_run startup
t_has "fresh: broken transcript: notes still injected" "$(ctx_of)" "BEGIN HANDOFF"
t_no "fresh: broken transcript: no warning" "$(ctx_of)" "WARNING"

new_env; mkdir -p "$S"; echo 1 > "$S/old.turn"; set_mtime "$S/old.turn" $(( $(now) - 700000 )); echo 1 > "$S/new.turn"
echo 1 > "$S/old.hnote"; set_mtime "$S/old.hnote" $(( $(now) - 700000 )); echo 1 > "$S/new.hnote"
ld_run startup
t_false "old turn files swept" test -e "$S/old.turn"
t_true "recent turn files kept" test -e "$S/new.turn"
t_false "old handoff time notes swept" test -e "$S/old.hnote"
t_true "recent handoff time notes kept" test -e "$S/new.hnote"

# =====================================================================
CUR="loader-list"

new_env; HF=$(mk_handoff "$ID_A" 30 "# Handoff first line A"); mk_marker "$ID_A" 120
ld_run startup
t_has "single candidate: lists path" "$(ctx_of)" "$HF"
t_has "single candidate: first line" "$(ctx_of)" "# Handoff first line A"
t_has "single candidate: age" "$(ctx_of)" "written 0 min ago"
t_has "single candidate: startup wording" "$(ctx_of)" "may or may not continue one of them"
t_no "single candidate: no body" "$OUT" "BEGIN HANDOFF"
t_has "single candidate: Turkish systemMessage" "$(sys_of)" "1 bekleyen handoff var"
t_true "single candidate: marker kept" test -f "$S/pending.d/$PH/$ID_A"
ld_run startup
t_has "single candidate: second startup lists again" "$(ctx_of)" "$HF"

new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_marker "$ID_A" 120; ld_run clear
t_has "clear list: do not guess" "$(ctx_of)" "Do not guess"
t_has "clear list: ask the user" "$(ctx_of)" "Ask the user which one"
t_has "clear list: Turkish systemMessage" "$(sys_of)" "hangisinden devam edileceği sorulacak"

new_env
mk_handoff "$ID_A" 3000 >/dev/null; mk_marker "$ID_A" 4000
mk_handoff "$ID_B" 2000 >/dev/null; mk_marker "$ID_B" 3000
mk_handoff "$ID_C" 1000 >/dev/null; mk_marker "$ID_C" 2000
ld_run startup
L=$(ctx_of)
t_has "three candidates: A listed" "$L" "$ID_A"
t_has "three candidates: B listed" "$L" "$ID_B"
t_has "three candidates: C listed" "$L" "$ID_C"
t_no "three candidates: no total line" "$L" "in total"
ia=${L%%$ID_A*}; ib=${L%%$ID_B*}; ic=${L%%$ID_C*}
t_true "three candidates: newest first (C before B)" test "${#ic}" -lt "${#ib}"
t_true "three candidates: newest first (B before A)" test "${#ib}" -lt "${#ia}"

new_env
mk_handoff "$ID_A" 5000 >/dev/null; mk_marker "$ID_A" 6000
mk_handoff "$ID_B" 4000 >/dev/null; mk_marker "$ID_B" 5000
mk_handoff "$ID_C" 3000 >/dev/null; mk_marker "$ID_C" 4000
mk_handoff "$ID_D" 2000 >/dev/null; mk_marker "$ID_D" 3000
mk_handoff "$ID_E" 1000 >/dev/null; mk_marker "$ID_E" 2000
ld_run startup
L=$(ctx_of)
t_has "five candidates: 5 in total" "$L" "5 in total"
t_no "five candidates: oldest not shown (A)" "$L" "$ID_A"
t_no "five candidates: second oldest not shown (B)" "$L" "$ID_B"
t_has "five candidates: newest shown (E)" "$L" "$ID_E"
t_has "five candidates: log count" "$(cat "$LOGF")" "candidates=5 forced=no"

new_env; mk_handoff "$ID_A" 300000 >/dev/null; mk_marker "$ID_A" 301000
ld_run startup
t_eq "handoff older than 72 h: silent" "$OUT" ""
t_false "handoff older than 72 h: marker removed" test -e "$S/pending.d/$PH/$ID_A"

new_env; mk_handoff "$ID_A" 3000 >/dev/null; mk_marker "$ID_A" 100
ld_run startup
t_eq "handoff older than its marker: ignored" "$OUT" ""
t_true "handoff older than its marker: marker kept" test -f "$S/pending.d/$PH/$ID_A"

new_env; OTHERH=$(sha1_16 "$E/another-project"); mk_marker "$ID_A" 100 "$OTHERH"; mk_handoff "$ID_B" 30 >/dev/null; mk_marker "$ID_B" 100
ld_run startup
t_true "another project untouched" test -f "$S/pending.d/$OTHERH/$ID_A"
t_no "another project not listed" "$(ctx_of)" "$ID_A"

new_env; OTHERH=$(sha1_16 "$E/another-project"); mk_marker "$ID_A" 100 "$OTHERH"
set_mtime "$S/pending.d/$OTHERH/$ID_A" $(( $(now) - 700000 ))
ld_run startup
t_false "stale orphan swept" test -e "$S/pending.d/$OTHERH/$ID_A"
t_false "empty dir of the orphan removed" test -d "$S/pending.d/$OTHERH"

new_env; mk_marker "$ID_A" 100; echo garbage > "$S/pending.d/$PH/$ID_A"
ld_run startup
t_false "marker with garbage content removed" test -e "$S/pending.d/$PH/$ID_A"

new_env; ld_run startup
t_eq "no markers: silent" "$OUT" ""
t_has "no markers: candidates=0 logged" "$(cat "$LOGF")" "candidates=0 forced=no"

new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_marker "$ID_A" 100; cp "$S/pending.d/$PH/$ID_A" "$S/pending.d/$PH/$ID_A.offered"
ld_run startup
t_eq "id and legacy .offered count once" "$(printf '%s' "$(ctx_of)" | grep -c "handoff-$ID_A.md")" "1"

new_env; mk_handoff "$ID_A" 30 "# legacy one" "" >/dev/null; mk_marker "$ID_A" 100
ld_run startup
t_has "legacy file name is listed" "$(ctx_of)" "$P/.claude/handoff-$ID_A.md"

new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_marker "$ID_A" 100
ld_run resume
t_eq "resume: silent" "$OUT" ""
t_has "resume: logged" "$(cat "$LOGF")" "handoff-load: source=resume session=$NEWID project=$P"
ld_run compact
t_eq "compact: silent" "$OUT" ""
t_has "compact: logged" "$(cat "$LOGF")" "handoff-load: source=compact session=$NEWID"
t_true "resume and compact: marker untouched" test -f "$S/pending.d/$PH/$ID_A"

new_env; run handoff-load.sh 'nope'
t_eq "invalid JSON: exit 0" "$RC" "0"
t_has "invalid JSON: logged" "$(cat "$LOGF")" "stdin is not valid JSON"
new_env; ld_run startup "../x"
t_eq "bad session id: exit 0" "$RC" "0"
t_has "bad session id: logged" "$(cat "$LOGF")" "invalid session_id"
new_env; run handoff-load.sh "$(jq -n -c --arg s "$NEWID" '{source:"startup", session_id:$s}')"
t_eq "empty project: exit 0" "$RC" "0"
t_has "empty project: logged" "$(cat "$LOGF")" "no project dir"
new_env; run handoff-load.sh '5'
t_eq "JSON number: exit 0" "$RC" "0"

new_env; mk_marker "$ID_A" 100; mk_handoff "$ID_A" 30 >/dev/null
awk 'BEGIN { for (i = 0; i < 14000; i++) print "2026-01-01T00:00:00Z filler line " i " xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx" }' > "$LOGF"
ld_run resume
t_true "loader trims the log" test "$(wc -c < "$LOGF" | tr -d ' ')" -lt 1048576

new_env; mk_handoff "$ID_A" 30 "$(printf '# title\twith\ttabs and ctrl \001 char')" >/dev/null; mk_marker "$ID_A" 100
ld_run startup
t_eq "control chars in first line stripped" "$(ctx_of | LC_ALL=C grep -c "$(printf '\001')")" "0"

# =====================================================================
CUR="detail-note"
# Three files per handoff (2026-11-23): handoff, detail note, transcript dump.
ALL8="## Decisions and reasons, ## User requests in their words, ## Open tasks, ## Background jobs, ## Ruled out and why, ## Lessons learned, ## Memory changes, ## Environment"
hook_fn() { # script, function name: the headings variable and the function text
    awk '/^DETAIL_HEADINGS=/ { f = 1 } f { print } f && /Environment.$/ { exit }' "$HOOKS/$1"
    awk -v n="$2" '$0 ~ ("^" n "[(][)] [{]") { f = 1 } f { print } f && /^}/ { exit }' "$HOOKS/$1"
}
dm() { bash -c "$(hook_fn "$1" detail_missing)
detail_missing \"\$1\"" _ "$2"; }
dump_file() { printf '%s' "$H/.claude/handoff-dumps/$(basename "${1%.md}").transcript.md"; }

new_env; DN="$E/d.md"
for s in context-pressure.sh; do
    t_eq "detail_missing: no file lists all eight" "$(dm "$s" "$E/none.md")" "$ALL8"
done
mk_detail "$E/x.md" >/dev/null
t_eq "detail_missing: complete note" "$(dm context-pressure.sh "$E/x.detay.md")" ""
mk_detail "$E/x.md" 3 >/dev/null
t_eq "detail_missing: one heading left out" "$(dm context-pressure.sh "$E/x.detay.md")" "## Open tasks"
printf '## Decisions and reasons later\n## Environment\n' > "$E/y.detay.md"
t_has "detail_missing: a heading with extra text does not count" "$(dm context-pressure.sh "$E/y.detay.md")" "## Decisions and reasons, ## User requests"
t_no "detail_missing: the exact heading counts" "$(dm context-pressure.sh "$E/y.detay.md")" "## Environment"
t_eq "detail_missing: same in both hooks" "$(dm usage-limit.sh "$E/none.md")" "$ALL8"

# The request names the detail note and its rules.
new_env; mk_tr 350000; cp_run
M=$(msg_of); DT="$P/.claude/${PNAME}-handoff-${SID}.detay.md"
t_has "request: detail note path" "$M" "Detail note: write ${DT} before the handoff"
t_has "request: first line of the note" "$M" "'# ${PNAME} — detay notu'"
t_has "request: required headings" "$M" "$ALL8"
t_has "request: Yok." "$M" "Write 'Yok.' under a section with nothing to report"
t_has "request: size target" "$M" "Aim for under 12000 characters"
t_no "request: no longer without a size limit" "$M" "no size limit"
t_has "request: memory files by changed lines" "$M" "its path, why, and the new or changed lines (the full text when the file is new)"
t_has "request: the dump is a hook's job" "$M" "is written by a hook: do not write it yourself"
t_has "request: handoff points at the note" "$M" "tells the next session to read the detail note ${DT} in full"
pd=${M%%Detail note: write*}; ph=${M%%Second, write the handoff*}
t_true "request: detail note comes before the handoff" test "${#pd}" -lt "${#ph}"

# The batch after a write of the handoff: note about D, extras line.
new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID"); DT="${HF%.md}.detay.md"
run context-pressure.sh "$(cp_batch_json)"
M=$(msg_of)
t_has "batch: missing detail note named" "$M" "Detail note ${DT}: missing sections: ${ALL8}. Write it before the CLEAR or COMPACT line."
t_eq "batch: extras line right after the title" "$(sed -n 2p "$HF")" "Ek dosyalar: detay notu ${DT} · tam döküm $(dump_file "$HF")"
t_eq "batch: the file keeps its other lines" "$(sed -n 3p "$HF")" "body of $SID"
t_eq "batch: the note stores the new write time" "$(cat "$S/$SID.hnote")" "$(file_mt "$HF")"
run context-pressure.sh "$(cp_batch_json)"
t_eq "batch: no second note for the same write" "$OUT" ""
t_eq "batch: one extras line" "$(grep -c '^Ek dosyalar:' "$HF")" "1"
printf '# t\nSon güncelleme: 2026-01-01 10:00:00 TR\nEk dosyalar: eski\nbody\n' > "$HF"; set_mtime "$HF" $(( $(now) + 30 ))
run context-pressure.sh "$(cp_batch_json)"
t_eq "batch: after Son güncelleme" "$(sed -n 3p "$HF")" "Ek dosyalar: detay notu ${DT} · tam döküm $(dump_file "$HF")"
t_eq "batch: the older line is replaced" "$(grep -c '^Ek dosyalar:' "$HF")" "1"
t_eq "batch: body follows" "$(sed -n 4p "$HF")" "body"
mk_detail "$HF" >/dev/null; printf '# t\nbody\n' > "$HF"; set_mtime "$HF" $(( $(now) + 90 ))
run context-pressure.sh "$(cp_batch_json)"
t_no "batch: complete detail note: no missing-sections note" "$(msg_of)" "missing sections"
t_has "batch: complete detail note: time note still given" "$(msg_of)" "Handoff time:"

# Stop: D missing or incomplete.
new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID" 10); turn_at 60; HM=$(tr_hm "$(file_mt "$HF")")
stop_run "$(tline "$HF")"
t_eq "stop: detail note missing: block" "$(dec_of)" "block"
t_has "stop: names the detail note" "$(reason_of)" "the detail note ${HF%.md}.detay.md does not exist"
t_has "stop: lists the headings" "$(reason_of)" "$ALL8"
t_has "stop: keeps the handoff time" "$(reason_of)" "\"handoff ${HM}\""
t_has "stop: logged" "$(cat "$LOGF")" "stop: detail note does not exist in $SID"
stop_run "$(tline "$HF")" true
t_eq "stop: second pass (stop_hook_active) silent" "$OUT" ""
mk_detail "$HF" 5 >/dev/null
stop_run "$(tline "$HF")"
t_eq "stop: incomplete detail note: block" "$(dec_of)" "block"
t_has "stop: names the missing heading" "$(reason_of)" "misses sections: ## Ruled out and why"
mk_detail "$HF" >/dev/null
stop_run "$(tline "$HF")"
t_eq "stop: complete detail note: silent" "$OUT" ""
stop_run "$CLEARLINE
x"
t_eq "stop: a wrong time and a complete note: the time block only" "$(dec_of)" "block"
t_no "stop: ... without detail text" "$(reason_of)" "detail note"

new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID" 300); turn_at 60
stop_run "$CLEARLINE"
t_has "stop: stale handoff and no detail note: one reason holds both" "$(reason_of)" "also does not exist: write it too"
new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID" 10); turn_at 60
stop_run "$CLEARLINE"
t_has "stop: wrong time and no detail note: one reason holds both" "$(reason_of)" "also does not exist: write it too"

# find_handoff must not take D for a handoff (loader).
new_env; HF=$(mk_handoff "$ID_A" 600); DT=$(mk_detail "$HF"); mk_marker "$ID_A" 700; mk_ended "$ID_A" 30 other
ld_run startup
t_has "loader: the handoff, not the detail note, is injected" "$(ctx_of)" "(file: ${HF}, written"
t_has "loader: handoff body" "$(ctx_of)" "body of $ID_A"
t_has "loader: tells the new session to read the detail note" "$(ctx_of)" "A detail note belongs to these notes: ${DT}. Read it in full"
t_no "loader: no dump yet: no dump text" "$(ctx_of)" "transcript dump"
new_env; HF=$(mk_handoff "$ID_A" 600); mk_detail "$HF" >/dev/null; mk_marker "$ID_A" 700; mk_ended "$ID_A" 30 other
mkdir -p "$H/.claude/handoff-dumps"; printf 'dump\n' > "$(dump_file "$HF")"
ld_run startup
t_has "loader: the dump is named" "$(ctx_of)" "The full transcript dump of that session (written by a hook) is $(dump_file "$HF")"
new_env; HF=$(mk_handoff "$ID_A" 600); mk_marker "$ID_A" 700; mk_ended "$ID_A" 30 other
ld_run startup
t_no "loader: no detail note: no detail text" "$(ctx_of)" "detail note"
new_env; HF=$(mk_handoff "$ID_A" 30); DT=$(mk_detail "$HF"); set_mtime "$DT" $(( $(now) + 100 )); mk_marker "$ID_A" 120
ld_run startup
t_has "loader list: the handoff is listed" "$(ctx_of)" "- ${HF} (written"
t_has "loader list: the detail note is shown" "$(ctx_of)" "  detail note: ${DT}"
t_eq "loader list: the detail note is not a candidate" "$(printf '%s' "$(ctx_of)" | grep -c -- '^- ')" "1"
new_env; HF=$(mk_handoff "$ID_A" 30); mk_marker "$ID_A" 120
ld_run startup
t_no "loader list: no detail note: nothing shown" "$(ctx_of)" "detail note:"

# =====================================================================
# A transfer into an existing session (2026-12-22): handoff-next.sh leaves a marker, the
# session is cleared, and the fresh session gets the moved note, not the session's own one.
CUR="next-load"
HOST_A="local_aaaaaaaa-1111-4111-8111-111111111111"
HOST_B="local_bbbbbbbb-2222-4222-8222-222222222222"
mk_reg() { # pid, session id, Desktop host session id
    mkdir -p "$H/.claude/sessions"
    jq -n -c --argjson p "$1" --arg s "$2" --arg h "$3" \
        '{pid:$p, sessionId:$s, cwd:"/x"} + (if $h == "" then {} else {hostSessionId:$h} end)' > "$H/.claude/sessions/$1.json"
}
mk_next() { # old session id, note path, host session id, [age_s]
    mkdir -p "$S/next-load"
    printf '%s\n%s\n' "$2" "$3" > "$S/next-load/$1"
    if [ -n "${4:-}" ]; then set_mtime "$S/next-load/$1" $(( $(now) - $4 )); fi
}

# Two sessions of the project were cleared at once: the Desktop id tells them apart.
new_env; mk_handoff "$ID_A" 600 >/dev/null; MV=$(mk_handoff "$ID_C" 300 "# Moved" "Moved-"); mk_marker "$ID_A" 700; mk_marker "$ID_C" 400
mk_ended "$ID_A" 20; mk_ended "$ID_B" 20; mk_reg 4242 "$NEWID" "$HOST_A"; mk_next "$ID_A" "$MV" "$HOST_A" 30
ld_run startup
C=$(ctx_of)
t_eq "host: exit 0" "$RC" "0"
t_has "host: moved note injected" "$C" "body of $ID_C"
t_no "host: the session's own note is not injected" "$C" "body of $ID_A"
t_has "host: says a transfer chose the note" "$C" "Handoff notes that a transfer chose for this session before it was cleared (file: ${MV}, written"
t_has "host: earlier notes of the session are out" "$C" "Do not use earlier handoff notes of this session."
t_no "host: not framed as the session that just ended" "$C" "the session that just ended in this project"
t_has "host: first line rule kept" "$C" "Part 1: this exact line, alone: Handoff yüklendi: Moved-handoff-${ID_C}.md"
t_has "host: systemMessage" "$(sys_of)" "Handoff yüklendi: Moved-handoff-${ID_C}.md"
t_false "host: next-load marker removed" test -e "$S/next-load/$ID_A"
t_false "host: pending marker of the old session removed" test -e "$S/pending.d/$PH/$ID_A"
t_false "host: pending marker of the moved note removed" test -e "$S/pending.d/$PH/$ID_C"
t_has "host: logged" "$(cat "$LOGF")" "next-load: $ID_A matched by host, note of $ID_C"
t_no "host: no block text without a block file" "$C" "transfer block"

# No registry record: the one ended session decides.
new_env; mk_handoff "$ID_A" 600 >/dev/null; MV=$(mk_handoff "$ID_C" 300 "# Moved" "Moved-")
mk_ended "$ID_A" 20; mk_next "$ID_A" "$MV" "$HOST_A" 30
ld_run startup "" "" HANDOFF_REG_WAIT=0
t_has "ended: moved note injected" "$(ctx_of)" "body of $ID_C"
t_no "ended: own note not injected" "$(ctx_of)" "body of $ID_A"
t_has "ended: logged" "$(cat "$LOGF")" "next-load: $ID_A matched by ended, note of $ID_C"
t_false "ended: marker removed" test -e "$S/next-load/$ID_A"

# The one ended session is another Desktop session than the new one.
new_env; mk_handoff "$ID_A" 600 >/dev/null; MV=$(mk_handoff "$ID_C" 300 "# Moved" "Moved-")
mk_ended "$ID_A" 20; mk_reg 4242 "$NEWID" "$HOST_B"; mk_next "$ID_A" "$MV" "$HOST_A" 30
ld_run startup
t_no "other host: nothing injected" "$OUT" "BEGIN HANDOFF"
t_true "other host: marker kept for its own session" test -f "$S/next-load/$ID_A"
t_has "other host: logged" "$(cat "$LOGF")" "next-load: marker of $ID_A belongs to another session"

# A session outside the Desktop app has no host id.
new_env; MV=$(mk_handoff "$ID_C" 300 "# Moved" "Moved-"); mk_ended "$ID_A" 20; mk_reg 4242 "$NEWID" ""; mk_next "$ID_A" "$MV" "" 30
ld_run startup "" "" HANDOFF_REG_WAIT=0
t_has "no host ids: matched by the ended session" "$(ctx_of)" "body of $ID_C"

# The registry record can come after the hook starts.
new_env; MV=$(mk_handoff "$ID_C" 300 "# Moved" "Moved-"); mk_ended "$ID_A" 20; mk_ended "$ID_B" 20; mk_next "$ID_A" "$MV" "$HOST_A" 30
( sleep 0.4; mk_reg 4242 "$NEWID" "$HOST_A" ) &
ld_run startup; wait
t_has "late registry record: waited for" "$(ctx_of)" "body of $ID_C"

# Two markers of one Desktop session: the newest one.
new_env; MV=$(mk_handoff "$ID_C" 300 "# Moved" "Moved-"); MV2=$(mk_handoff "$ID_D" 300 "# Moved 2" "Moved2-")
mk_reg 4242 "$NEWID" "$HOST_A"; mk_next "$ID_A" "$MV" "$HOST_A" 500; mk_next "$ID_B" "$MV2" "$HOST_A" 30
ld_run startup
t_has "two markers: the newest wins" "$(ctx_of)" "body of $ID_D"
t_false "two markers: the older one is removed too" test -e "$S/next-load/$ID_A"

# The session went on and wrote its own handoff after the marker.
new_env; MV=$(mk_handoff "$ID_C" 300 "# Moved" "Moved-"); mk_handoff "$ID_A" 60 >/dev/null
mk_ended "$ID_A" 20; mk_reg 4242 "$NEWID" "$HOST_A"; mk_next "$ID_A" "$MV" "$HOST_A" 200
ld_run startup
t_has "own note newer than the marker: own note injected" "$(ctx_of)" "body of $ID_A"
t_no "own note newer than the marker: moved note not injected" "$(ctx_of)" "body of $ID_C"
t_false "own note newer than the marker: marker removed" test -e "$S/next-load/$ID_A"
t_has "own note newer than the marker: logged" "$(cat "$LOGF")" "next-load: $ID_A wrote its own handoff after the marker"

# Only a handoff file in a .claude folder is loaded. The hook puts the file in the context.
new_env; MV=$(mk_handoff "$ID_C" 300 "# Moved" "Moved-"); DT=$(mk_detail "$MV"); printf 'SECRET-TEXT\n' > "$P/plain.md"
cp "$MV" "$P/x-handoff-$ID_C.md"; printf 'SECRET-TEXT\n' > "$P/.claude/other.md"; ln -s "$P/plain.md" "$P/.claude/ln-handoff-$ID_D.md"
mk_handoff "$ID_A" 600 >/dev/null
for bad_path in "$P/plain.md" "$P/x-handoff-$ID_C.md" "$P/.claude/other.md" "$P/.claude/ln-handoff-$ID_D.md" "$DT" \
    "$P/.claude/../.claude/Moved-handoff-$ID_C.md" ".claude/Moved-handoff-$ID_C.md" "$P/.claude/Gone-handoff-$ID_E.md" ""; do
    mk_reg 4242 "$NEWID" "$HOST_A"; mk_ended "$ID_A" 20; mk_next "$ID_A" "$bad_path" "$HOST_A" 30
    ld_run startup
    t_no "bad path '${bad_path##*/}': nothing injected" "$OUT" "BEGIN HANDOFF"
    t_no "bad path '${bad_path##*/}': no file content" "$OUT" "SECRET-TEXT"
    t_has "bad path '${bad_path##*/}': the user is told" "$(sys_of)" "Taşınan devir notu okunamadı"
    t_false "bad path '${bad_path##*/}': marker removed" test -e "$S/next-load/$ID_A"
done

# The transfer block of a session with sub-sessions.
new_env; MV=$(mk_handoff "$ID_C" 300 "# Moved" "Moved-"); mk_reg 4242 "$NEWID" "$HOST_A"; mk_next "$ID_A" "$MV" "$HOST_A" 30
printf 'Alt oturumlar:\n' > "$S/next-load/$ID_A.block"
ld_run startup
t_has "block: path and section in the context" "$(ctx_of)" "The transfer block of this session is in ${S}/next-load/${ID_A}.block"
t_has "block: names the skill section" "$(ctx_of)" "the section 'Clear sonrası' of the oturum-tasi skill"
t_true "block: the file stays for the first turn" test -f "$S/next-load/$ID_A.block"
t_false "block: the marker is removed" test -e "$S/next-load/$ID_A"

# Old markers and blocks go away.
new_env; mk_next "$ID_A" "/x" "$HOST_A" 259300; printf 'x\n' > "$S/next-load/$ID_B.block"; set_mtime "$S/next-load/$ID_B.block" $(( $(now) - 259300 ))
mk_next "$ID_C" "/x" "$HOST_B" 100
ld_run startup "" "" HANDOFF_REG_WAIT=0
t_false "3 day old marker swept" test -e "$S/next-load/$ID_A"
t_false "3 day old block swept" test -e "$S/next-load/$ID_B.block"
t_true "young marker of another session stays" test -f "$S/next-load/$ID_C"

# A resumed session is never a cleared one.
new_env; MV=$(mk_handoff "$ID_C" 300 "# Moved" "Moved-"); mk_reg 4242 "$NEWID" "$HOST_A"; mk_next "$ID_A" "$MV" "$HOST_A" 30
ld_run resume
t_eq "resume: silent" "$OUT" ""
t_true "resume: marker kept" test -f "$S/next-load/$ID_A"

# Freshness: the moved note's transcript is often under another project folder.
new_env; MV=$(mk_handoff "$ID_C" 600 "# Moved" "Moved-"); mk_reg 4242 "$NEWID" "$HOST_A"; mk_next "$ID_A" "$MV" "$HOST_A" 30
mkdir -p "$H/.claude/projects/-other"; T=$(now)
{ urec $((T - 900)) "önce"; urec $((T - 100)) "nottan sonraki istem"; arec $((T - 90)) "x"; } > "$H/.claude/projects/-other/$ID_C.jsonl"
ld_run startup
t_has "freshness: the transcript is found by session id" "$(ctx_of)" "WARNING: these notes are older than the end of that session."
t_eq "freshness: last prompt" "$(last_prompt_of)" "nottan sonraki istem"

# The hook output limit is 10000 characters, also with every extra text at once.
new_env; MV="$P/.claude/Moved-handoff-$ID_C.md"; awk 'BEGIN { for (i = 0; i < 900; i++) print "plain text line " i }' > "$MV"; set_mtime "$MV" $(( $(now) - 600 ))
mk_detail "$MV" >/dev/null; mkdir -p "$H/.claude/handoff-dumps" "$H/.claude/projects/-other"; printf 'd\n' > "$(dump_file "$MV")"
mk_reg 4242 "$NEWID" "$HOST_A"; mk_next "$ID_A" "$MV" "$HOST_A" 30; printf 'b\n' > "$S/next-load/$ID_A.block"
ld_run startup; C=$(ctx_of)
t_has "size: block text present" "$C" "The transfer block"
t_true "size: under 10000 characters" test "${#C}" -lt 10000
# The limit counts characters, not bytes: a Turkish note of 7800 bytes stays whole.
printf '%s' "$(printf 'ş%.0s' $(seq 1 3900))" > "$MV"; set_mtime "$MV" $(( $(now) - 600 )); mk_next "$ID_A" "$MV" "$HOST_A" 30
ld_run startup; C=$(ctx_of)
t_no "size: a Turkish note is not cut" "$C" "the tail was cut"
t_no "size: a Turkish note is not cut, message" "$(sys_of)" "ilk "
awk 'BEGIN { for (i = 0; i < 900; i++) print "plain text line " i }' > "$MV"; set_mtime "$MV" $(( $(now) - 600 ))
T=$(now); long=$(printf 'uzun istem %.0s' $(seq 1 60)); { urec $((T - 900)) "önce"; urec $((T - 100)) "$long"; } > "$H/.claude/projects/-other/$ID_C.jsonl"
mk_next "$ID_A" "$MV" "$HOST_A" 30
ld_run startup; C=$(ctx_of)
t_has "size with warning: warning present" "$C" "WARNING: these notes"
t_true "size with warning: under 10000 characters" test "${#C}" -lt 10000

# handoff-next.sh: the session that will be cleared leaves the marker itself. It finds its
# own record by the parent processes. In these tests that is the test script ($$).
nx() { # note path, block text  ->  OUT ERR RC
    OUT=$(printf '%s' "$2" | env -u CLAUDE_PROJECT_DIR -u CLAUDE_CONFIG_DIR HOME="$H" CTX_PRESSURE_STATE_DIR="$S" "$HOOKS/handoff-next.sh" "$1" 2>"$E/stderr")
    RC=$?
    ERR=$(cat "$E/stderr")
}
BLOCK1="[oturum:tasima v1] Bu metni oturum-tasi skill'iyle işle.

Oturum ismi: A
Prompt: x"
BLOCK2="$BLOCK1
Alt oturumlar:
  Oturum ismi: B"
new_env; MV=$(mk_handoff "$ID_C" 300 "# Moved" "Moved-"); mk_reg $$ "$ID_A" "$HOST_A"; mk_reg 1 "$ID_B" "$HOST_B"
nx "$MV" "$BLOCK1"
t_eq "next: exit 0" "$RC" "0"
t_eq "next: says which session" "$OUT" "ok $ID_A"
t_eq "next: marker line 1 is the note" "$(sed -n 1p "$S/next-load/$ID_A")" "$MV"
t_eq "next: marker line 2 is the Desktop id" "$(sed -n 2p "$S/next-load/$ID_A")" "$HOST_A"
t_false "next: no sub-sessions: no block file" test -e "$S/next-load/$ID_A.block"
t_eq "next: no temporary file left" "$(ls -A "$S/next-load")" "$ID_A"
t_has "next: logged" "$(cat "$LOGF")" "next-load: $ID_A will load the note of $ID_C after its clear"
nx "$MV" "$BLOCK2"
t_eq "next: the block with sub-sessions is kept" "$(cat "$S/next-load/$ID_A.block")" "$BLOCK2"
nx "$MV" "$BLOCK1"
t_false "next: a new transfer without sub-sessions removes the old block" test -e "$S/next-load/$ID_A.block"
nx "$MV" "$BLOCK2"; mk_ended "$ID_A" 5; rm -f "$H/.claude/sessions/$$.json"; mk_reg 4242 "$NEWID" "$HOST_A"
ld_run startup
t_has "next, then clear: moved note injected" "$(ctx_of)" "body of $ID_C"
t_has "next, then clear: block named" "$(ctx_of)" "$S/next-load/$ID_A.block"

new_env; MV=$(mk_handoff "$ID_C" 300 "# Moved" "Moved-"); mk_reg $$ "$ID_A" ""
nx "$MV" ""
t_eq "next: no Desktop id: exit 0" "$RC" "0"
t_eq "next: no Desktop id: line 2 empty" "$(sed -n 2p "$S/next-load/$ID_A")" ""

new_env; MV=$(mk_handoff "$ID_C" 300 "# Moved" "Moved-")
nx "$MV" "$BLOCK1"
t_eq "next: no session record: exit 1" "$RC" "1"
t_has "next: no session record: says so" "$ERR" "error: this session has no record in $H/.claude/sessions"
t_false "next: no session record: no marker" test -e "$S/next-load"

new_env; mk_reg $$ "$ID_A" "$HOST_A"; MV=$(mk_handoff "$ID_C" 300 "# Moved" "Moved-"); printf 'x\n' > "$P/plain.md"
for bad_path in "$P/plain.md" "$(mk_detail "$MV")" "$P/.claude/Gone-handoff-$ID_E.md" "$P/.claude/../.claude/${MV##*/}" ""; do
    nx "$bad_path" "$BLOCK1"
    t_eq "next: bad path '${bad_path##*/}': exit 1" "$RC" "1"
    t_has "next: bad path '${bad_path##*/}': says so" "$ERR" "error: not a readable handoff file"
    t_false "next: bad path '${bad_path##*/}': no marker" test -e "$S/next-load/$ID_A"
done

fn_text() { awk -v n="$2" 'index($0, n "() {") == 1 { f = 1 } f { print } f && /^}/ { exit }' "$HOOKS/$1"; }
for f in note_sid moved_ok; do
    t_true "$f found" test -n "$(fn_text handoff-load.sh "$f")"
    t_eq "$f is the same in both scripts" "$(fn_text handoff-load.sh "$f")" "$(fn_text handoff-next.sh "$f")"
done

# 2026-12-27: an approved next step starts without a second question.
new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_A" 20; ld_run startup; C=$(ctx_of)
t_has "devam rule: also with a remark of the clear-flow mod" "$C" "'devam (...)'"
t_has "devam rule: the approval is looked up" "$C" "in the transcript of that session for the user's own message or card answer that asked for or approved the next step"
t_has "devam rule: approved: start" "$C" "start that step after the block without asking"
t_has "devam rule: not found: ask" "$C" "ask for approval of the next step"
t_has "devam rule: production and deletion always ask" "$C" "never a production or destructive step"
t_has "devam rule: a greeting stops" "$C" "only a greeting"

# Every injected note: check open items before they are named as open.
new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_A" 20; ld_run startup
t_has "check rule: open items are checked first" "$(ctx_of)" "Before you list an item as open or as the next step, check with git log and the files that it is not done already."

# =====================================================================
# Worktree drafts (2026-12-03): cwd under <proj>/.claude/worktrees/<wt>, where the app
# refuses Write and Edit in <proj>/.claude/. The model writes drafts, a hook copies them.
CUR="worktree-drafts"
wt_json() { # event [reply text for Stop]
    jq -n -c --arg t "$TR" --arg s "$SID" --arg c "$P/.claude/worktrees/wt1/sub" --arg e "$1" --arg m "${2:-}" \
        '{hook_event_name:$e, session_id:$s, transcript_path:$t, cwd:$c, prompt:"x"}
         + (if $e == "Stop" then {stop_hook_active:false, last_assistant_message:$m} else {} end)'
}
wt_run() { run context-pressure.sh "$(wt_json "$@")" CLAUDE_PROJECT_DIR="$P"; }

# The threshold request names the drafts inside a worktree, and not outside of it.
new_env; mk_tr 350000; wt_run UserPromptSubmit
M=$(msg_of); WD="$P/.claude/worktrees/wt1/.claude"; HF="$P/.claude/${PNAME}-handoff-${SID}.md"; DT="${HF%.md}.detay.md"
t_has "worktree request: says so" "$M" "This session runs in a worktree"
t_has "worktree request: what to do when auto mode denies the write" "$M" "If auto mode denies a Write of a note, do not write the note another way"
t_has "worktree request: the denied write is made again once" "$M" "make the same Write call once"
# 2026-12-22: the app asks about a denied call only when auto mode gives a reason for it
# (Claude Code 2.1.353). The session asks the user itself, and the answer names the action.
t_has "worktree request: a denied write is asked in the reply" "$M" "Ask the user in this reply"
t_has "worktree request: the answer names the action" "$M" "Devir notlarını yaz"
t_no "worktree request: no promise that the app asks" "$M" "The app can then ask the user for permission"
t_has "worktree request: handoff draft path" "$M" "Write the handoff to ${WD}/${PNAME}-handoff-${SID}.md"
t_has "worktree request: detail draft path" "$M" "the detail note to ${WD}/${PNAME}-handoff-${SID}.detay.md"
t_has "worktree request: the real paths" "$M" "A hook copies them to ${HF} and ${DT}"
new_env; mk_tr 350000; run context-pressure.sh "$(cp_json)" CLAUDE_PROJECT_DIR="$P"
t_no "no worktree: no draft text" "$(msg_of)" "runs in a worktree"

# PostToolBatch: both drafts are copied, the drafts are removed, the note names the real path.
new_env; mk_tr 350000; wt_run UserPromptSubmit
WD="$P/.claude/worktrees/wt1/.claude"; HF="$P/.claude/${PNAME}-handoff-${SID}.md"; DT="${HF%.md}.detay.md"
mkdir -p "$WD"; printf '# t\nDRAFT-BODY\n' > "$WD/${PNAME}-handoff-${SID}.md"; mk_detail "$WD/${PNAME}-handoff-${SID}.md" >/dev/null
wt_run PostToolBatch
t_true "worktree batch: handoff copied" test -f "$HF"
t_true "worktree batch: detail note copied" test -f "$DT"
t_false "worktree batch: handoff draft removed" test -e "$WD/${PNAME}-handoff-${SID}.md"
t_false "worktree batch: detail draft removed" test -e "$WD/${PNAME}-handoff-${SID}.detay.md"
t_has "worktree batch: the note names the real path" "$(msg_of)" "Handoff time: $HF was last written at"
t_no "worktree batch: copied detail note is complete" "$(msg_of)" "missing sections"

# Stop: a draft written in this turn is copied first, so the reply is not sent back.
new_env; mk_tr 350000; wt_run UserPromptSubmit
WD="$P/.claude/worktrees/wt1/.claude"; HF="$P/.claude/${PNAME}-handoff-${SID}.md"
mkdir -p "$WD"; printf '# t\nDRAFT-BODY\n' > "$WD/${PNAME}-handoff-${SID}.md"; mk_detail "$WD/${PNAME}-handoff-${SID}.md" >/dev/null
turn_at 60
wt_run Stop "$CLEARLINE"
t_true "worktree stop: draft copied" test -f "$HF"
t_false "worktree stop: draft removed" test -e "$WD/${PNAME}-handoff-${SID}.md"
t_no "worktree stop: not sent back as older than this turn" "$(reason_of)" "Handoff check (context-pressure hook)"

# After a compaction the context is small again and the request marker is gone. A draft
# written then is copied too: the next session must not read the older handoff.
for EV in PostToolBatch Stop; do
    new_env; mk_tr 350000; wt_run UserPromptSubmit
    mk_tr 50000; wt_run PostToolBatch
    t_eq "worktree after compact, $EV: no request marker" "$(find "$S/pending.d" -type f 2>/dev/null)" ""
    WD="$P/.claude/worktrees/wt1/.claude"; HF=$(mk_handoff "$SID" 300)
    mkdir -p "$WD"; printf '# t\nDRAFT-BODY\n' > "$WD/${PNAME}-handoff-${SID}.md"
    wt_run "$EV" "Bitti."
    t_has "worktree after compact, $EV: draft copied" "$(cat "$HF")" "DRAFT-BODY"
    t_false "worktree after compact, $EV: draft removed" test -e "$WD/${PNAME}-handoff-${SID}.md"
done

# A draft older than an existing target is not copied and stays. The log says so once.
new_env; mk_tr 350000; wt_run UserPromptSubmit
WD="$P/.claude/worktrees/wt1/.claude"; HF=$(mk_handoff "$SID")
mkdir -p "$WD"; printf '# t\nDRAFT-CONTENT\n' > "$WD/${PNAME}-handoff-${SID}.md"; set_mtime "$WD/${PNAME}-handoff-${SID}.md" $(( $(now) - 100 ))
wt_run PostToolBatch; wt_run PostToolBatch
t_true "older draft: kept" test -f "$WD/${PNAME}-handoff-${SID}.md"
t_no "older draft: target unchanged" "$(cat "$HF")" "DRAFT-CONTENT"
t_has "older draft: logged" "$(cat "$LOGF")" "draft older than $HF, not copied"
t_eq "older draft: logged once" "$(grep -c 'draft older than' "$LOGF")" "1"

# A bulk request in a worktree: the touch goes to the files in <proj>/.claude/, never to the
# drafts (a touched draft would be newer than its target and be copied over it).
new_env; mk_tr 50000; HF=$(mk_handoff "$SID" 300); DT="${HF%.md}.detay.md"; printf 'x\n' > "$DT"
run context-pressure.sh "$(jq -n -c --arg t "$TR" --arg s "$SID" --arg c "$P/.claude/worktrees/wt1/sub" \
    --arg p "Toplu devir isteği [oturum:toplu-devir] [oturum:not-guncel $SID]" \
    '{hook_event_name:"UserPromptSubmit", session_id:$s, transcript_path:$t, cwd:$c, prompt:$p}')" CLAUDE_PROJECT_DIR="$P"
t_has "worktree bulk touch: the real paths, never the drafts" "$(msg_of)" "run 'touch -c' with Bash on $HF and $DT (touch these paths in $P/.claude/, never the draft paths in $P/.claude/worktrees/wt1/.claude)"
# A draft of the session that is not copied yet: a touched target would look newer than it.
mkdir -p "$P/.claude/worktrees/wt1/.claude" && printf 'draft\n' > "$P/.claude/worktrees/wt1/.claude/${HF##*/}"
run context-pressure.sh "$(jq -n -c --arg t "$TR" --arg s "$SID" --arg c "$P/.claude/worktrees/wt1/sub" \
    --arg p "Toplu devir isteği [oturum:toplu-devir] [oturum:not-guncel $SID]" \
    '{hook_event_name:"UserPromptSubmit", session_id:$s, transcript_path:$t, cwd:$c, prompt:$p}')" CLAUDE_PROJECT_DIR="$P"
t_no "worktree bulk touch: a draft not copied yet: no touch" "$(msg_of)" "touch -c"

# Stop in a worktree without a draft: the reason carries the draft text.
new_env; mk_tr 350000; wt_run UserPromptSubmit; turn_at 60
WD="$P/.claude/worktrees/wt1/.claude"
wt_run Stop "$CLEARLINE"
t_eq "worktree stop without draft: block" "$(dec_of)" "block"
t_has "worktree stop without draft: draft text" "$(reason_of)" "This session runs in a worktree"
t_has "worktree stop without draft: draft path" "$(reason_of)" "Write the handoff to ${WD}/${PNAME}-handoff-${SID}.md"

# The lint of the dump script (it is not a hook, so the hook lint does not cover it).
CUR="dump-script"
DP="$HOOKS/handoff-dump.py"
t_true "dump script exists" test -f "$DP"
t_eq "dump script shebang" "$(head -n 1 "$DP")" '#!/usr/bin/env python3'
BADIMP=$(grep -E '^(import|from) ' "$DP" | grep -v -E '^(import|from) (argparse|calendar|datetime|json|os|re|subprocess|sys|time)( |$)')
t_eq "dump script imports the standard library only" "$BADIMP" ""
if [ "$HAVE_PY" = "1" ]; then
    t_true "dump script syntax" python3 -c 'import ast,sys; ast.parse(open(sys.argv[1], encoding="utf-8").read())' "$DP"

    # A synthetic transcript.
    new_env; T0=$(( $(now) - 4000 )); TRX="$E/syn.jsonl"; OUTD="$E/dumpout"
    {
        urec "$T0" 'İlk istem `kod` ve
```
çit
```
bitti'
        printf '%s\n' '{not json at all'
        arec $(( T0 + 10 )) "Asistan cevabı"
        jq -n -c --arg ts "$(iso_ms $(( T0 + 20 )))" '{type:"assistant", timestamp:$ts, isSidechain:false, message:{role:"assistant", content:[{type:"thinking", thinking:"düşünce metni"}, {type:"tool_use", id:"t1", name:"Bash", input:{command:"ls -la"}}]}}'
        jq -n -c --arg ts "$(iso_ms $(( T0 + 30 )))" '{type:"user", timestamp:$ts, message:{role:"user", content:[{type:"tool_result", tool_use_id:"t1", content:"boom", is_error:true}]}}'
        jq -n -c --arg ts "$(iso_ms $(( T0 + 35 )))" --arg x "$(printf 'y%.0s' $(seq 1 500))" '{type:"user", timestamp:$ts, message:{role:"user", content:[{type:"tool_result", tool_use_id:"t2", content:$x}]}}'
        urec $(( T0 + 40 )) "SIDECHAIN-SECRET" '{"isSidechain":true}'
        urec $(( T0 + 50 )) "<task-notification>bitti</task-notification>"
        jq -n -c --arg ts "$(iso_ms $(( T0 + 60 )))" '{type:"attachment", timestamp:$ts, attachment:{type:"queued_command", prompt:"kuyruk komutu"}}'
        jq -n -c --arg ts "$(iso_ms $(( T0 + 61 )))" '{type:"attachment", timestamp:$ts, attachment:{type:"edited_text_file", filename:"zz-atlanir"}}'
        urec $(( T0 + 70 )) "Compact özeti metni" '{"isCompactSummary":true}'
    } > "$TRX"
    SLUG=$(printf '%s' "$P" | sed 's/[^A-Za-z0-9]/-/g')
    MD="$E/cfg/projects/$SLUG/memory"; mkdir -p "$MD"
    printf '# Memory dizini\n- [a](a.md)\n' > "$MD/MEMORY.md"
    printf 'YENİ-MEMORY-METNİ\n' > "$MD/new.md"
    printf 'ESKİ-MEMORY-METNİ\n' > "$MD/old.md"
    set_mtime "$MD/old.md" $(( T0 - 5000 ))
    python3 "$DP" --transcript "$TRX" --out "$OUTD/x.md" --session "$SID" --project "$P" --title "Test Başlık" --config "$E/cfg" --max-field 100 2>"$E/dump.err"
    RC=$?
    DUMP=$(cat "$OUTD/x.md" 2>/dev/null)
    t_eq "dump: exit 0" "$RC" "0"
    t_has "dump: title" "$DUMP" "# Test Başlık — tam transcript dökümü"
    t_true "dump: generated time in TR" bash -c "grep -q -E '^- Üretim zamanı: [0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2} TR\$' '$OUTD/x.md'"
    t_has "dump: session id" "$DUMP" "- Oturum: $SID"
    t_has "dump: transcript path" "$DUMP" "- Transcript: $TRX"
    t_has "dump: project" "$DUMP" "- Proje: $P"
    t_has "dump: cut note in the header" "$DUMP" "100 karakterden uzunsa kesilir"
    t_true "dump: file mode 600" bash -c "ls -l '$OUTD/x.md' | cut -c1-10 | grep -q '^-rw-------\$'"
    t_true "dump: folder mode 700" bash -c "ls -ld '$OUTD' | cut -c1-10 | grep -q '^drwx------\$'"
    t_eq "dump: no temp file left" "$(ls "$OUTD" | wc -l | tr -d ' ')" "1"
    t_has "dump: user prompt with its time" "$DUMP" "### Kullanıcı · $(tr_hm "$T0") TR"
    t_has "dump: user prompt verbatim" "$DUMP" "İlk istem \`kod\` ve"
    t_has "dump: longer fence around a prompt that holds a fence" "$DUMP" '````'
    t_has "dump: assistant text" "$DUMP" "### Asistan · $(tr_hm $(( T0 + 10 ))) TR"
    t_has "dump: assistant text body" "$DUMP" "Asistan cevabı"
    t_has "dump: thinking" "$DUMP" "düşünce metni"
    t_has "dump: tool use" "$DUMP" "→ Araç: Bash"
    t_has "dump: tool input as JSON" "$DUMP" '"command": "ls -la"'
    t_has "dump: error result" "$DUMP" "← Sonuç (hata)"
    t_has "dump: error result text" "$DUMP" "boom"
    t_has "dump: plain result" "$DUMP" "← Sonuç"
    t_has "dump: long result is cut" "$DUMP" "400 karakter daha var, kesildi"
    t_no "dump: sidechain skipped" "$DUMP" "SIDECHAIN-SECRET"
    t_has "dump: task notification" "$DUMP" "### Sistem/agent bildirimi"
    t_has "dump: queued command" "$DUMP" "kuyruk komutu"
    t_no "dump: other attachment skipped" "$DUMP" "zz-atlanir"
    t_has "dump: compact summary kept" "$DUMP" "Compact özeti metni"
    t_has "dump: conversation heading" "$DUMP" "## Konuşma"
    t_no "dump: no git section outside a work tree" "$DUMP" "## Git durumu"
    t_has "dump: memory heading" "$DUMP" "## Memory"
    t_has "dump: MEMORY.md in full" "$DUMP" "# Memory dizini"
    t_has "dump: changed memory file in full" "$DUMP" "YENİ-MEMORY-METNİ"
    t_has "dump: changed memory section" "$DUMP" "### Bu oturumda değişen memory dosyaları"
    t_no "dump: old memory file not in full" "$DUMP" "ESKİ-MEMORY-METNİ"
    t_has "dump: old memory file by name" "$DUMP" "- old.md"
    mpos=${DUMP%%Diğer memory dosyaları*}; npos=${DUMP%%YENİ-MEMORY-METNİ*}
    t_true "dump: changed files come before the names" test "${#npos}" -lt "${#mpos}"

    python3 "$DP" --transcript "$E/missing.jsonl" --out "$OUTD/y.md" --session "$SID" 2>"$E/dump.err"
    t_eq "dump: missing transcript: exit 1" "$?" "1"
    t_has "dump: missing transcript: message" "$(cat "$E/dump.err")" "handoff-dump: transcript not found"
    t_false "dump: missing transcript: no output" test -e "$OUTD/y.md"
    python3 "$DP" --out "$OUTD/z.md" 2>/dev/null
    t_eq "dump: missing arguments: exit 1" "$?" "1"

    # The memory folder of another place: transcript folder, no project.
    new_env; TRX="$E/syn2.jsonl"; mkdir -p "$E/memory"; printf '# M2\n' > "$E/memory/MEMORY.md"
    urec "$(now)" "merhaba" > "$TRX"
    python3 "$DP" --transcript "$TRX" --out "$E/o/x.md" --session s --config "$E/cfg" 2>/dev/null
    t_has "dump: memory folder next to the transcript" "$(cat "$E/o/x.md")" "# M2"

    if [ "$HAVE_GIT" = "1" ]; then
        new_env; REPO="$E/repo"; mkdir -p "$REPO/sub"; TRX="$E/syn3.jsonl"
        git -C "$REPO" init -q 2>/dev/null
        printf 'a\n' > "$REPO/a.txt"; git -C "$REPO" add a.txt 2>/dev/null
        git -C "$REPO" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -q -m "ilk commit" 2>/dev/null
        printf 'b\n' > "$REPO/untracked.txt"
        urec "$(( $(now) - 100 ))" "merhaba" > "$TRX"
        # git reports the physical path (on macOS /private/var/...), so the slug uses it.
        RP=$(cd "$REPO" && pwd -P)
        SLUGR=$(printf '%s' "$RP" | sed 's/[^A-Za-z0-9]/-/g')
        mkdir -p "$E/cfg/projects/$SLUGR/memory"; printf '# KOK-MEMORY\n' > "$E/cfg/projects/$SLUGR/memory/MEMORY.md"
        env HOME="$H" python3 "$DP" --transcript "$TRX" --out "$E/o/g.md" --session s --project "$REPO/sub" --config "$E/cfg" 2>"$E/dump.err"
        GRC=$?
        G=$(cat "$E/o/g.md" 2>/dev/null)
        t_eq "dump git: exit 0" "$GRC" "0"
        t_has "dump git: section" "$G" "## Git durumu"
        t_has "dump git: branch" "$G" "Dal: "
        t_has "dump git: status" "$G" "?? untracked.txt"
        t_has "dump git: log" "$G" "ilk commit"
        t_has "dump git: memory of the main repo root" "$G" "# KOK-MEMORY"
    fi
fi

# The hooks start the dump: after a write of the handoff, and on a passing Stop.
if [ "$HAVE_PY" = "1" ]; then
    new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID"); XF=$(dump_file "$HF")
    run context-pressure.sh "$(cp_batch_json)"
    t_true "hook dump: created after a write of the handoff" test -s "$XF"
    t_has "hook dump: has the sections" "$(cat "$XF" 2>/dev/null)" "## Konuşma"
    t_has "hook dump: session id" "$(cat "$XF" 2>/dev/null)" "- Oturum: $SID"

    new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID" 10); mk_detail "$HF" >/dev/null; turn_at 60; XF=$(dump_file "$HF")
    stop_run "$(tline "$HF")"
    t_eq "hook dump: passing Stop is silent" "$OUT" ""
    t_true "hook dump: passing Stop writes the dump" test -s "$XF"
    rm -f "$XF"
    stop_run "$CLEARLINE"
    t_false "hook dump: no dump on a Stop that is sent back" test -e "$XF"
    stop_run "$(tline "$HF")" true
    t_true "hook dump: the second end with good notes writes the dump" test -s "$XF"

    new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID" 10); mk_detail "$HF" >/dev/null; turn_at 60; XF=$(dump_file "$HF")
    mkdir -p "$H/.claude"; printf 'x\n' > "$H/.claude/handoff-dumps"
    stop_run "$(tline "$HF")"
    t_eq "hook dump: a failing dump never blocks" "$OUT" ""
    t_eq "hook dump: a failing dump exits 0" "$RC" "0"
    t_has "hook dump: a failing dump is logged" "$(cat "$LOGF")" "handoff dump failed"

    new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID"); XF=$(dump_file "$HF")
    run context-pressure.sh "$(cp_batch_json)" HANDOFF_DUMP_SYNC=
    t_true "hook dump: background run finishes" wait_file "$XF"
fi

# No python3 or no script: logged once, nothing else changes.
new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID")
NOPY="$E/nopy"; mkdir -p "$NOPY"; cp "$HOOKS/context-pressure.sh" "$NOPY/context-pressure.sh"; chmod 755 "$NOPY/context-pressure.sh"
OUT=$(printf '%s' "$(cp_batch_json)" | env -u CLAUDE_PROJECT_DIR -u CLAUDE_CONFIG_DIR -u CLAUDE_CODE_SESSION_NAME HOME="$H" CTX_PRESSURE_STATE_DIR="$S" HANDOFF_DUMP_SYNC=1 "$NOPY/context-pressure.sh" 2>/dev/null); RC=$?
t_eq "no dump script: exit 0" "$RC" "0"
t_has "no dump script: the note still comes" "$(msg_of)" "Handoff time:"
t_has "no dump script: logged" "$(cat "$LOGF")" "handoff dump skipped for $SID"
t_false "no dump script: no dump" test -e "$(dump_file "$HF")"
set_mtime "$HF" $(( $(now) + 200 ))
OUT=$(printf '%s' "$(cp_batch_json)" | env -u CLAUDE_PROJECT_DIR -u CLAUDE_CONFIG_DIR -u CLAUDE_CODE_SESSION_NAME HOME="$H" CTX_PRESSURE_STATE_DIR="$S" HANDOFF_DUMP_SYNC=1 "$NOPY/context-pressure.sh" 2>/dev/null)
t_eq "no dump script: logged once per session" "$(grep -c 'handoff dump skipped' "$LOGF")" "1"

# The rename of a handoff takes its detail note along.
new_env; mk_tr 350000; HF=$(mk_handoff "$SID" 5 "# alt" "oldname-"); mk_detail "$HF" >/dev/null
printf '%s\n' "$(title_rec "Yeni Ad")" >> "$TR"
cp_run
t_true "rename: the detail note follows the handoff" test -f "$P/.claude/Yeni-Ad-handoff-${SID}.detay.md"
t_false "rename: the old detail note is gone" test -e "${HF%.md}.detay.md"

# =====================================================================
CUR="clear-ready"
# One-click clear (2026-12-27): the first turn that ends above the threshold leaves the notes
# ready. When they are, the Stop hook writes <state>/<session>.ready and the clear-flow mod
# draws its buttons from it. Every other event of the main thread removes the file.
ready() { printf '%s' "$S/$SID.ready"; }
rj() { jq -r "$1" "$(ready)" 2>/dev/null; }
good_env() { # handoff age_s, turn start age_s: notes complete
    new_env; mk_tr "${3:-350000}"; cp_run; HF=$(mk_handoff "$SID" "$1"); mk_detail "$HF" >/dev/null; set_mtime "${HF%.md}.detay.md" $(( $(now) - $1 - 5 )); turn_at "$2"
}
cron_stop() { run context-pressure.sh "$(stop_json "$@" | jq -c '.background_tasks = [] | .session_crons = [{id:"c1"}]')"; }
bg_stop() { run context-pressure.sh "$(stop_json "$@" | jq -c '.background_tasks = [{id:"a1"}]')"; }

good_env 10 60; stop_run "$(tline "$HF")"
t_eq "good notes and CLEAR: silent" "$OUT" ""
t_eq "ready: handoff path" "$(rj .handoff)" "$HF"
t_eq "ready: write time of the handoff" "$(rj .written)" "$(file_mt "$HF")"
t_eq "ready: context size" "$(rj .tokens)" "350000"
t_true "ready: time of the flag" test "$(( $(now) - $(rj .ts) ))" -lt 60
t_eq "ready: no temporary file left" "$(ls "$S" | grep -c 'ready.tmp')" "0"
run context-pressure.sh "$(cp_batch_json "" a1)"
t_true "ready: a subagent batch keeps it" test -f "$(ready)"
cp_run
t_false "ready: a prompt removes it" test -e "$(ready)"
stop_run "$(tline "$HF")"; run context-pressure.sh "$(cp_batch_json)"
t_false "ready: a tool batch removes it" test -e "$(ready)"
stop_run "$(tline "$HF")"; stop_run "$CLEARLINE"
t_eq "ready: a reply that is sent back" "$(dec_of)" "block"
t_false "ready: a reply that is sent back removes it" test -e "$(ready)"
stop_run "$(tline "$HF")"; mk_tr 100000; cp_run
t_false "ready: back under the threshold removes it" test -e "$(ready)"
stop_run "$(tline "$HF")"
t_false "ready: never without a request" test -e "$(ready)"

good_env 10 60; stop_run "COMPACT ~352K tokens: canlı akıl yürütme var · handoff $(tr_hm "$(file_mt "$HF")") · $HF"
t_eq "COMPACT line: silent" "$OUT" ""
t_false "COMPACT line: not ready" test -e "$(ready)"
good_env 10 60; bg_stop "$(tline "$HF")"
t_eq "background work and CLEAR: silent" "$OUT" ""
t_false "background work: not ready" test -e "$(ready)"
good_env 10 60; cron_stop "$(tline "$HF")"
t_eq "scheduled wake-up and CLEAR: silent" "$OUT" ""
t_false "scheduled wake-up: not ready" test -e "$(ready)"

# Why the ready file is missing goes to <state>/<session>.held: the clear-flow mod shows it
# after a /devam. Work that ended cannot start a turn, so it does not hold the file back
# (2026-12-30: a /devam wrote the notes and the session was not cleared).
held() { printf '%s' "$S/$SID.held"; }
ended_stop() { run context-pressure.sh "$(stop_json "$@" | jq -c '.background_tasks = [{id:"a1", type:"subagent", status:"completed"}, {id:"b1", type:"shell", status:"killed"}]')"; }
mixed_stop() { run context-pressure.sh "$(stop_json "$@" | jq -c '.background_tasks = [{id:"a1", type:"subagent", status:"completed", description:"gizli ad"}, {id:"a2", type:"subagent", status:"running", description:"gizli ad"}] | .session_crons = [{id:"c1"}]')"; }
good_env 10 60; bg_stop "$(tline "$HF")"
t_eq "background work: the held file names the kind" "$(jq -r .kinds "$(held)" 2>/dev/null)" "task:?"
t_has "background work: logged" "$(cat "$LOGF" 2>/dev/null)" "no ready file: task:?"
cp_run
t_false "held: a prompt removes it" test -e "$(held)"
good_env 10 60; ended_stop "$(tline "$HF")"
t_eq "ended background work and CLEAR: silent" "$OUT" ""
t_eq "ended background work: ready" "$(rj .handoff)" "$HF"
t_false "ended background work: no held file" test -e "$(held)"
t_has "ended background work: logged" "$(cat "$LOGF" 2>/dev/null)" "ended background work not counted"
good_env 10 60; mixed_stop "$(tline "$HF")"
t_false "running and ended work: not ready" test -e "$(ready)"
t_eq "running and ended work: the running kind and the wake-up" "$(jq -r .kinds "$(held)" 2>/dev/null)" "subagent:running, scheduled wake-up x1"
t_false "held: no description of the work" grep -q "gizli" "$(held)"
good_env 10 60; stop_run "$(tline "$HF")"
t_false "no background work: no held file" test -e "$(held)"
good_env 10 60; run context-pressure.sh "$(stop_json "$(tline "$HF")" | jq -c '.background_tasks = 5')"
t_false "a background list that is no list: not ready" test -e "$(ready)"
t_has "a background list that is no list: logged" "$(cat "$LOGF" 2>/dev/null)" "background list not readable"

# The watch that a published artifact arms never ends: it does not hold the file back
# (2026-12-30: the row was missing in every session that had published a page). A job of the
# Monitor tool has a command and counts as running work.
WATCH='{id:"s1", type:"monitor", status:"running", description:"live updates for artifact https://claude.ai/artifact/abc (auto-armed on publish)"}'
# Single quotes around the jq text: bash 3.2 loses \" inside "$(... "...")".
watch_stop() { run context-pressure.sh "$(stop_json "$@" | jq -c '.background_tasks = ['"$WATCH"']')"; }
monitor_stop() { run context-pressure.sh "$(stop_json "$@" | jq -c '.background_tasks = ['"$WATCH"' + {command: "tail -f x"}]')"; }
watch_agent_stop() { run context-pressure.sh "$(stop_json "$@" | jq -c '.background_tasks = ['"$WATCH"', {id:"a2", type:"subagent", status:"running"}]')"; }
good_env 10 60; watch_stop "$(tline "$HF")"
t_eq "artifact watch and CLEAR: silent" "$OUT" ""
t_eq "artifact watch: ready" "$(rj .handoff)" "$HF"
t_false "artifact watch: no held file" test -e "$(held)"
t_has "artifact watch: logged" "$(cat "$LOGF" 2>/dev/null)" "artifact watcher not counted in $SID: x1"
good_env 10 60; monitor_stop "$(tline "$HF")"
t_false "Monitor job with the same words: not ready" test -e "$(ready)"
t_eq "Monitor job: the held file names the kind" "$(jq -r .kinds "$(held)" 2>/dev/null)" "monitor:running"
good_env 10 60; run context-pressure.sh "$(stop_json "$(tline "$HF")" | jq -c '.background_tasks = [{id:"s1", type:"monitor", status:"running", description:"another watch"}]')"
t_false "a monitor with other words: not ready" test -e "$(ready)"
good_env 10 60; watch_agent_stop "$(tline "$HF")"
t_false "artifact watch and a running agent: not ready" test -e "$(ready)"
t_eq "artifact watch and a running agent: only the agent holds" "$(jq -r .kinds "$(held)" 2>/dev/null)" "subagent:running"
good_env 10 60; run context-pressure.sh "$(stop_json "$(tline "$HF")" | jq -c '.background_tasks = ["x"]')"
t_false "a background entry that is no object: not ready" test -e "$(ready)"
t_eq "a background entry that is no object: held" "$(jq -r .kinds "$(held)" 2>/dev/null)" "task:?"

# The second end after a reply that was sent back: no second block, the notes decide.
good_env 10 60; stop_run "$(tline "$HF")" true
t_true "second end with good notes: ready" test -f "$(ready)"
good_env 100 900; turec $(( $(now) - 50 )) Bash '{"command":"make"}' >> "$TR"; stop_run "$(tline "$HF")" true
t_eq "second end with old notes: silent" "$OUT" ""
t_false "second end with old notes: not ready" test -e "$(ready)"
new_env; mk_tr 350000; cp_run; HF=$(mk_handoff "$SID" 10); turn_at 60; stop_run "$(tline "$HF")" true
t_false "second end without a detail note: not ready" test -e "$(ready)"
new_env; mk_tr 350000; cp_run; turn_at 60; stop_run "$CLEARLINE" true
t_false "second end without a handoff: not ready" test -e "$(ready)"

# A turn that did work ends without the line: sent back once.
work_env() { new_env; mk_tr "${1:-350000}"; cp_run; turn_at 60; turec $(( $(now) - 30 )) Bash '{"command":"make"}' >> "$TR"; }
work_env; stop_run "İş bitti."
R=$(reason_of)
t_eq "work without the line: block" "$(dec_of)" "block"
t_has "work without the line: why" "$R" "Clear check (context-pressure hook)"
t_has "work without the line: size" "$R" "~350K tokens"
t_has "work without the line: handoff path" "$R" "$P/.claude/${PNAME}-handoff-${SID}.md"
t_has "work without the line: detail note path" "$R" "$P/.claude/${PNAME}-handoff-${SID}.detay.md"
t_has "work without the line: an open question goes into the notes" "$R" "the next session asks it again"
t_has "work without the line: the line alone" "$R" "do not repeat the rest of the reply"
t_has "work without the line: logged" "$(cat "$LOGF")" "stop: no CLEAR line after work in $SID, reply sent back"
t_false "work without the line: not ready" test -e "$(ready)"
stop_run "İş bitti." true
t_eq "work without the line: only once" "$OUT" ""
HF=$(mk_handoff "$SID"); mk_detail "$HF" >/dev/null; stop_run "İş bitti." true
t_true "second end without the line, good notes: ready" test -f "$(ready)"
stop_run "İş bitti."
t_eq "good notes but no line: block" "$(dec_of)" "block"
t_has "good notes but no line: the notes are named current" "$(reason_of)" "The handoff $HF is current"

work_env; bg_stop "Ajan çalışıyor."
t_eq "work without the line, background work: silent" "$OUT" ""
work_env; cron_stop "Bir sonraki kontrol 20 dakika sonra."
t_eq "work without the line, scheduled wake-up: silent" "$OUT" ""
work_env; watch_stop "İş bitti."
t_eq "work without the line, artifact watch: block" "$(dec_of)" "block"
# Work that the notes need not name (a read-only command): the model may leave the notes, and
# the line in the second end says that they are current.
good_env 300 60; turec $(( $(now) - 30 )) Bash '{"command":"git log -1"}' >> "$TR"; stop_run "Son commit b84e512."
t_eq "read-only work without the line: block" "$(dec_of)" "block"
t_has "read-only work without the line: the notes may stay" "$(reason_of)" "If this turn brought nothing that the notes should say, leave the notes as they are"
t_has "read-only work without the line: time of the notes" "$(reason_of)" "last written at $(tr_hm "$(file_mt "$HF")") Turkey time"
stop_run "Tamam." true
t_false "notes left, second end without the line: not ready" test -e "$(ready)"
stop_run "$(tline "$HF")" true
t_eq "notes left, second end with the line: silent" "$OUT" ""
t_true "notes left, second end with the line: ready" test -f "$(ready)"
stop_run "Son commit b84e512."; turec $(( $(now) + 5 )) Bash '{"command":"make"}' >> "$TR"; stop_run "$(tline "$HF")" true
t_false "more work after the reply was sent back: not ready" test -e "$(ready)"
good_env 30 60; turec $(( $(now) - 10 )) Bash '{"command":"git status"}' >> "$TR"; stop_run "$(tline "$HF")"
t_eq "old notes with the line: block" "$(dec_of)" "block"
stop_run "$(tline "$HF")" true
t_true "old notes with the line, left as they are: ready" test -f "$(ready)"
good_env 300 60; turec $(( $(now) - 30 )) Bash '{"command":"make"}' >> "$TR"; stop_run "$CLEARLINE"
t_has "handoff older than the turn: must be written" "$(reason_of)" "Update the handoff now"
stop_run "$(tline "$HF")" true
t_false "handoff older than the turn, not written: not ready" test -e "$(ready)"
work_env; stop_run "x"
t_no "no notes yet: no offer to leave them" "$(reason_of)" "leave the notes as they are"
work_env; stop_run "Auto mode notu reddetti. Şunu yaz: Devir notlarını yaz"
t_eq "work without the line, denied note: silent" "$OUT" ""
work_env; HF=$(mk_handoff "$SID"); mk_detail "$HF" >/dev/null; stop_run "Auto mode notu reddetti. Şunu yaz: Devir notlarını yaz"
t_false "denied note: not ready" test -e "$(ready)"
new_env; mk_tr 50000; run context-pressure.sh "$(cp_prompt_json "clear'a hazırlan")"; turec $(( $(now) + 1 )) Bash '{"command":"make"}' >> "$TR"
stop_run "Bitti."
t_eq "work without the line below the threshold: silent" "$OUT" ""
HF=$(mk_handoff "$SID"); mk_detail "$HF" >/dev/null; set_mtime "$HF" $(( $(now) + 2 )); set_mtime "${HF%.md}.detay.md" $(( $(now) + 2 )); stop_run "$(tline "$HF")"
t_true "clear ask below the threshold: ready" test -f "$(ready)"
t_eq "clear ask below the threshold: size" "$(rj .tokens)" "50000"
work_env 600000; printf '%s\non\n\n' "$P/.claude/list.md" > "$S/$SID.long"; printf -- '- [ ] a\n' > "$P/.claude/list.md"
stop_run "DURAKLADI: karar gerekiyor, 1 madde açık"
t_eq "long task, pause without the line: silent" "$OUT" ""

# A turn without work (a question and its answer): nothing is sent back.
good_env 300 60; stop_run "Evet, öyle."
t_eq "no work, no line: silent" "$OUT" ""
t_true "no work, current notes: ready" test -f "$(ready)"
good_env 300 60; turec $(( $(now) - 100 )) Bash '{"command":"make"}' >> "$TR"; stop_run "Evet, öyle."
t_eq "no work in this turn, old notes: silent" "$OUT" ""
t_false "no work in this turn, old notes: not ready" test -e "$(ready)"
# A turn that an event started (the result of background work) brings news without a call.
event_at() { urec $(( $(now) - $1 )) "<task-notification>agent done</task-notification>" >> "$TR"; }
good_env 300 100; event_at 60; stop_run "Agent bitti, sonuç şu."
t_eq "event turn, older notes: block" "$(dec_of)" "block"
t_has "event turn: why" "$(reason_of)" "an event started this turn"
stop_run "Agent bitti." true
t_false "event turn, second end without the line and with old notes: not ready" test -e "$(ready)"
stop_run "$(tline "$HF")" true
t_true "event turn, second end with the line: ready" test -f "$(ready)"
new_env; mk_tr 350000; cp_run; event_at 60; stop_run "Agent bitti."
t_eq "event turn, no notes: block" "$(dec_of)" "block"
good_env 30 100; event_at 60; stop_run "Agent bitti."
t_eq "event turn, notes written in it: silent" "$OUT" ""
t_true "event turn, notes written in it: ready" test -f "$(ready)"
good_env 300 100; event_at 60; bg_stop "Bir agent daha çalışıyor."
t_eq "event turn, more background work: silent" "$OUT" ""
new_env; mk_tr 350000; cp_run; turn_at 60; stop_run "Evet, öyle."
t_eq "no work, no notes: silent" "$OUT" ""
t_false "no work, no notes: not ready" test -e "$(ready)"

# In a worktree the reason names the drafts.
new_env; mk_tr 350000; wt_run UserPromptSubmit; turn_at 60; turec $(( $(now) - 30 )) Bash '{"command":"make"}' >> "$TR"
wt_run Stop "İş bitti."
t_has "worktree, work without the line: draft text" "$(reason_of)" "This session runs in a worktree"

# The loader removes the file of the session it loads.
new_env; mk_handoff "$ID_A" 30 >/dev/null; mk_ended "$ID_A" 20; printf '{}\n' > "$S/$ID_A.ready"; ld_run startup
t_has "loader: note loaded" "$(ctx_of)" "body of $ID_A"
t_false "loader: the ready file of that session is gone" test -e "$S/$ID_A.ready"

# =====================================================================
# Long tasks (2026-12-24): a pentest that the user started with "bitene kadar durma" took the
# 300K note for a reason to finish after 20 minutes. A long task gets no note before 550K,
# keeps its work list in a file, and the Stop hook sends an early end back.
CUR="long-task"
LONGP="tüm maddeleri yap. hiç durmadan bitir."
long_file() { printf '%s' "$S/$SID.long"; }
list_path() { printf '%s' "$P/.claude/${PNAME}-uzun-gorev-${SID}.md"; }
mk_list() { # open items, done items
    local i
    { printf '# list\n'
      for ((i = 0; i < $1; i++)); do printf -- '- [ ] open %s\n' "$i"; done
      for ((i = 0; i < $2; i++)); do printf -- '- [x] done %s\n' "$i"; done; } > "$(list_path)"
}
lp_run() { run context-pressure.sh "$(cp_prompt_json "$1")" "${@:2}"; }

# The normal note says that it is no reason to finish.
new_env; mk_tr 350000; cp_run
t_has "normal note: no reason to end or shorten" "$(msg_of)" "This note is no reason to end the task, to shorten it or to lower its depth."

# Which prompts start a long task.
for p in "#durma şu işi yap" "analiz bitene kadar durma" "hiç durmadan hepsini bitir" "hic durma, sırayla yap" \
         "işler bitmeden durma" "loop kur ve durmadan bitir işi" "do not stop until it is done"; do
    new_env; mk_tr 100000; lp_run "$p"
    t_true "starts a long task: $p" test -f "$(long_file)"
    t_has "rules are given: $p" "$(msg_of)" "$(list_path)"
done
for p in "durmadan gitmesini söyledim, neden durdu?" "bitene kadar devam mı edecek?" "servisi durdurma" "#durmak" \
         "hiç durmadı mı?" "devam" "[oturum:x] hiç durmadan yap" "<task-notification>hiç durmadan bitir</task-notification>"; do
    new_env; mk_tr 100000; lp_run "$p"
    t_false "no long task: $p" test -e "$(long_file)"
done
new_env; mk_tr 100000; lp_run "$(printf 'x%.0s' {1..3100}) hiç durmadan yap"
t_false "no long task: the phrase in a long paste" test -e "$(long_file)"
new_env; mk_tr 100000; lp_run "$(printf 'x%.0s' {1..3100}) #durma"
t_true "the marker works in a long prompt" test -f "$(long_file)"

# The first prompt of a session comes before its transcript exists.
new_env; rm -f "$TR"; lp_run "$LONGP"
t_true "first prompt without a transcript: long task" test -f "$(long_file)"
t_has "first prompt without a transcript: rules" "$(msg_of)" "DURAKLADI:"

# No note at 300K, the pause note at 550K.
new_env; mk_tr 100000; lp_run "$LONGP"; mk_tr 350000; run context-pressure.sh "$(cp_batch_json)"
t_eq "long task: silent at 350K" "$OUT" ""
t_false "long task: no handoff marker at 350K" test -e "$(marker_path)"
mk_tr 560000; run context-pressure.sh "$(cp_batch_json)"; M=$(msg_of)
t_has "long task: note at 560K names the threshold" "$M" "threshold 550000"
t_has "long task: it is a pause" "$M" "This is a pause of a long task, not its end."
t_has "long task: the pause note names the list" "$M" "$(list_path)"
t_has "long task: the pause note asks for the handoff" "$M" "Second, write the handoff"
t_no "long task: no natural stopping point" "$M" "natural stopping point"
new_env; mk_tr 100000; lp_run "$LONGP"; mk_tr 450000; run context-pressure.sh "$(cp_batch_json)" CTX_PRESSURE_LONG_THRESHOLD=400000
t_has "long threshold from the environment" "$(msg_of)" "threshold 400000"
new_env; mk_tr 100000; mkdir -p "$H/.claude/usage-feed"; printf '{"window":200000}' > "$H/.claude/usage-feed/context-$SID.json"
lp_run "$LONGP"; mk_tr 165000; run context-pressure.sh "$(cp_batch_json)"
t_has "long task in a 200K window: 80 percent" "$(msg_of)" "threshold 160000"

# Stop: open items send the reply back while the list gets shorter.
new_env; mk_tr 100000; lp_run "$LONGP"; mk_list 3 1; stop_run "Rapor hazır."
t_eq "stop with open items: sent back" "$(dec_of)" "block"
t_has "stop with open items: count" "$(reason_of)" "3 open item(s)"
t_has "stop with open items: list" "$(reason_of)" "$(list_path)"
stop_run "Rapor hazır." true
t_eq "no progress since the last block: let go" "$OUT" ""
mk_list 2 2; stop_run "Rapor hazır." true
t_eq "progress since the last block: sent back again" "$(dec_of)" "block"
mk_list 0 4; stop_run "Bitti." true
t_eq "list done: the turn ends" "$OUT" ""
t_false "list done: no long task any more" test -e "$(long_file)"
t_true "list done: the list stays" test -f "$(list_path)"

new_env; mk_tr 100000; lp_run "$LONGP"; stop_run "Bitti."
t_eq "no list file: sent back" "$(dec_of)" "block"
t_has "no list file: says so" "$(reason_of)" "has no work list"
stop_run "Bitti." true
t_eq "no list file, second stop: let go" "$OUT" ""

new_env; mk_tr 100000; lp_run "$LONGP"; mk_list 3 1; stop_run "Karar gerekiyor.
**DURAKLADI:** şifre gerekiyor, 3 madde açık"
t_eq "a pause line ends the turn" "$OUT" ""
t_true "a pause keeps the long task" test -f "$(long_file)"
run context-pressure.sh "$(stop_json "Ajanlar çalışıyor." | jq -c '.background_tasks = [{id:"a1"}]')"
t_eq "background work: the turn may end" "$OUT" ""
watch_stop "Bitti."
t_eq "long task, artifact watch: sent back" "$(dec_of)" "block"
run context-pressure.sh "$(stop_json "Bitti." | jq -c '.background_tasks = []')"
t_eq "no background work: sent back" "$(dec_of)" "block"

# A question of the user in the middle is answered without the check. "devam" turns it on.
new_env; mk_tr 100000; lp_run "$LONGP"; mk_list 3 1; lp_run "ne durumdayız?"; stop_run "3 madde açık."
t_eq "another prompt: no check in that turn" "$OUT" ""
lp_run "<task-notification>x</task-notification>"; stop_run "Bitti."
t_eq "an event does not turn the check on" "$OUT" ""
lp_run "devam et"; stop_run "Bitti."
t_eq "devam: the check is on again" "$(dec_of)" "block"
lp_run "evet, ikisi de"; stop_run "Bitti."
t_eq "an answer of the user keeps the check on" "$(dec_of)" "block"
lp_run "dur, bekle"; stop_run "Durdum."
t_eq "the user stops it: no check" "$OUT" ""
lp_run "devam"; mk_list 0 1; printf -- '- [-] dropped by the user\n' >> "$(list_path)"; stop_run "Bitti."
t_eq "an item that the user dropped is not open" "$OUT" ""
new_env; mk_tr 100000; lp_run "$LONGP"; stop_run "Bitti."; mk_list 2 0; stop_run "Bitti." true
t_eq "the list was written after the first block: sent back again" "$(dec_of)" "block"
new_env; mk_tr 100000; stop_run "Bitti."
t_eq "a normal session is never sent back" "$OUT" ""

# The next session goes on with the same list.
new_env; mk_tr 100000; lp_run "$LONGP"; mk_list 3 1; OLD="$SID"; OLDLIST="$(list_path)"
mk_handoff "$OLD" 60 >/dev/null; mk_ended "$OLD" 30; ld_run startup "$ID_A"; C=$(ctx_of)
t_has "next session: told to go on" "$C" "This session goes on with a long task: 3 open item(s) in ${OLDLIST}"
t_false "next session: the old flag is gone" test -e "$S/$OLD.long"
t_eq "next session: the flag names the same list" "$(head -n 1 "$S/$ID_A.long")" "$OLDLIST"
SID="$ID_A"; lp_run "devam"; stop_run "Bitti."
t_has "next session: the check uses the same list" "$(reason_of)" "$OLDLIST"
new_env; mk_tr 100000; lp_run "$LONGP"; mk_list 0 2; OLD="$SID"
mk_handoff "$OLD" 60 >/dev/null; mk_ended "$OLD" 30; ld_run startup "$ID_A"
t_no "next session: a done list is no long task" "$(ctx_of)" "long task"
t_false "next session: no flag for a done list" test -e "$S/$ID_A.long"

# ---------- a section of the long-task CLI (uzun_gorev/) ----------
# The runner gives each section UZUN_GOREV=1. The handoff hooks then do nothing: no output,
# no state file. Any other value is a normal session.
CUR="uzun-gorev"
state_files() { find "$S" "$P/.claude" -type f 2>/dev/null | sort; }

new_env; mk_tr 310000
for ev in UserPromptSubmit PostToolBatch Stop; do
    run context-pressure.sh "$(cp_batch_json | jq -c --arg e "$ev" '.hook_event_name = $e')" UZUN_GOREV=1
    t_eq "context-pressure $ev in a section: exit" "$RC" 0
    t_eq "context-pressure $ev in a section: no output" "$OUT" ""
done
t_eq "context-pressure in a section: no file" "$(state_files)" ""
run context-pressure.sh "$(cp_batch_json)" UZUN_GOREV=0
t_has "context-pressure with UZUN_GOREV=0: the note comes" "$(msg_of)" "Context pressure"

new_env; mk_handoff "$ID_A" 60 >/dev/null; mk_marker "$ID_A" 50; mk_ended "$ID_A" 30
BEFORE=$(state_files)
ld_run startup "$ID_B" "" UZUN_GOREV=1
t_eq "handoff-load in a section: exit" "$RC" 0
t_eq "handoff-load in a section: no output" "$OUT" ""
t_eq "handoff-load in a section: the note is not used up" "$(state_files)" "$BEFORE"
ld_run startup "$ID_C" "" UZUN_GOREV=0
t_has "handoff-load with UZUN_GOREV=0: the note loads" "$(ctx_of)" "body of $ID_A"

new_env
run session-end-mark.sh "$(se_json "$ID_A" other)" UZUN_GOREV=1
t_eq "session-end in a section: exit" "$RC" 0
t_eq "session-end in a section: no file" "$(state_files)" ""
run session-end-mark.sh "$(se_json "$ID_A" other)" UZUN_GOREV=0
t_eq "session-end with UZUN_GOREV=0: one line" "$(lines "$S/ended/$PH")" 1

printf '%s: %s pass, %s fail\n' "$LABEL" "$PASS" "$FAIL"
if [ "$FAIL" -gt 0 ]; then printf '%s\n' "$FAILS" | head -n 60; exit 1; fi
exit 0
