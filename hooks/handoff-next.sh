#!/usr/bin/env bash
# Choose the notes that this session loads after its next /clear (2026-12-22).
#
# usage: handoff-next.sh <path of the moved handoff> < transfer block
#
# Not a hook. The oturum-tasi skill runs it with Bash inside a session that is about to
# be cleared, because a transfer brought notes for it from another session. It writes
#   <state>/next-load/<session id>         line 1: the path, line 2: hostSessionId
#   <state>/next-load/<session id>.block   the block, only when it has sub-sessions
# handoff-load.sh (SessionStart) reads both after the clear.
#
# TARGET: Linux and macOS, one file. Bash 3.2 compatible.
#
# The session id comes from Claude Code's registry <config>/sessions/<pid>.json: the
# nearest parent process that has a record is this session. The Desktop id
# (hostSessionId) is empty outside the Desktop app.
# Prints "ok <session id>". On a problem: "error: ..." on stderr, exit 1, no marker.

umask 077

CFG="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
LOG="$CFG/hooks/context-pressure.log"
STATE_DIR="${CTX_PRESSURE_STATE_DIR:-$CFG/hooks/state}"
MAX_PARENTS=20

log() {
    printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" >> "$LOG" 2>/dev/null
}

fail() {
    printf 'error: %s\n' "$*" >&2
    exit 1
}

# note_sid and moved_ok: same text in handoff-load.sh.
note_sid() { # path
    local re='^(.*-)?handoff-([A-Za-z0-9_-]{1,128})\.md$' b="${1##*/}"
    [[ $b =~ $re ]] && printf '%s' "${BASH_REMATCH[2]}"
}

moved_ok() { # path
    case "$1" in /*) ;; *) return 1 ;; esac
    case "$1" in */../*|*/./*) return 1 ;; esac
    case "${1%/*}" in */.claude) ;; *) return 1 ;; esac
    [ -n "$(note_sid "$1")" ] && [ -f "$1" ] && [ ! -L "$1" ] && [ -r "$1" ]
}

# Registry record of the nearest parent process that has one.
own_record() {
    local pid="$PPID" i=0
    while [ "$i" -lt "$MAX_PARENTS" ]; do
        case "$pid" in ''|0|1|*[!0-9]*) return 1 ;; esac
        if [ -f "$CFG/sessions/$pid.json" ]; then
            printf '%s' "$CFG/sessions/$pid.json"
            return 0
        fi
        pid=$(ps -o ppid= -p "$pid" 2>/dev/null | tr -d ' ')
        i=$(( i + 1 ))
    done
    return 1
}

note="${1:-}"
moved_ok "$note" || fail "not a readable handoff file in a .claude folder: ${note:-(empty path)}"

rec=$(own_record) || fail "this session has no record in $CFG/sessions"
sid=$(jq -r '.sessionId // "" | strings' "$rec" 2>/dev/null)
host=$(jq -r '.hostSessionId // "" | strings' "$rec" 2>/dev/null)
re_sid='^[A-Za-z0-9_-]{1,128}$'
[[ $sid =~ $re_sid ]] || fail "no session id in $rec"
[[ $host =~ $re_sid ]] || host=""

block=""
[ -t 0 ] || block=$(cat)

dir="$STATE_DIR/next-load"
mkdir -p "$dir" 2>/dev/null
case "$block" in
    *"Alt oturumlar:"*)
        printf '%s\n' "$block" > "$dir/$sid.block" || fail "could not write $dir/$sid.block" ;;
    *)
        rm -f "$dir/$sid.block" ;;
esac
# The marker comes last and in one step: a clear never sees half of it.
if ! { printf '%s\n%s\n' "$note" "$host" > "$dir/.$sid.$$" && mv -f "$dir/.$sid.$$" "$dir/$sid"; }; then
    rm -f "$dir/.$sid.$$" "$dir/$sid.block"
    fail "could not write $dir/$sid"
fi
log "next-load: $sid will load the note of $(note_sid "$note") after its clear"
printf 'ok %s\n' "$sid"
