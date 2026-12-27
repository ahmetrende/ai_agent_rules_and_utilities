#!/usr/bin/env bash
# Install the login sync (scripts/login_sync.py) as a launchd service of the user. macOS only.
#
# Usage:
#   install_login_sync.sh           Install or update, then start the service.
#   install_login_sync.sh plan      Show what the service would do. Writes no session record.
#   install_login_sync.sh status    Show the login on screen, the pairs and the last log lines.
#   install_login_sync.sh off       Stop the service and remove it. The records stay as they are.
#   install_login_sync.sh restore   Bring the first versions of the records back. Needs "off" first.
#   install_login_sync.sh --check   Read-only. Exit 0 when it is not installed or in sync.
#
# Files:
#   ~/.claude/login-sync/login_sync.py    a copy, so "git pull" never changes a running service
#   ~/.claude/login-sync/config.json      the account and the two logins; never in the repo
#   ~/.claude/login-sync/{state.json,sync.log,backup/,removed/}
#   ~/Library/LaunchAgents/local.claude-login-sync.plist

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SOURCE="${REPO_DIR}/scripts/login_sync.py"
BASE="${CLAUDE_CONFIG_DIR:-${HOME}/.claude}/login-sync"
SCRIPT="${BASE}/login_sync.py"
LABEL="local.claude-login-sync"
PLIST="${HOME}/Library/LaunchAgents/${LABEL}.plist"
PYTHON="/usr/bin/python3"
DOMAIN="gui/$(id -u)"

fail() {
  echo "HATA: $*" >&2
  exit 1
}

render_plist() {
  cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>${LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>${PYTHON}</string>
    <string>${SCRIPT}</string>
    <string>run</string>
    <string>--home</string>
    <string>${BASE}</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>60</integer>
  <key>ProcessType</key><string>Background</string>
  <key>StandardErrorPath</key><string>${BASE}/error.log</string>
</dict>
</plist>
EOF
}

running() { launchctl print "${DOMAIN}/${LABEL}" > /dev/null 2>&1; }

stop_service() {
  if running; then
    launchctl bootout "${DOMAIN}/${LABEL}" 2>/dev/null || true
    local i
    for i in 1 2 3 4 5 6 7 8 9 10; do
      running || return 0
      sleep 0.5
    done
    fail "the service does not stop"
  fi
}

MODE="${1:-install}"
if [[ $# -gt 1 ]]; then MODE="usage"; fi

if [[ "${MODE}" == "--check" ]]; then
  if [[ ! -e "${PLIST}" ]]; then
    echo "Login sync: not installed (optional: ./install.sh --login-sync)"
    exit 0
  fi
  result=0
  cmp -s "${SOURCE}" "${SCRIPT}" || { echo "Login sync: differs   login_sync.py (run ./install.sh --login-sync)"; result=1; }
  render_plist | cmp -s - "${PLIST}" || { echo "Login sync: differs   ${PLIST} (run ./install.sh --login-sync)"; result=1; }
  running || { echo "Login sync: the service does not run (run ./install.sh --login-sync)"; result=1; }
  if [[ "${result}" -eq 0 ]]; then echo "Login sync: in sync, the service runs"; fi
  exit "${result}"
fi

[[ "$(uname -s)" == "Darwin" ]] || fail "login sync works only on macOS"

case "${MODE}" in
  install)
    mkdir -p "${BASE}" "$(dirname "${PLIST}")"
    chmod 700 "${BASE}"
    "${PYTHON}" "${SOURCE}" init --home "${BASE}"
    stop_service
    cp "${SOURCE}" "${SCRIPT}.new"
    mv "${SCRIPT}.new" "${SCRIPT}"
    render_plist > "${PLIST}"
    launchctl bootstrap "${DOMAIN}" "${PLIST}"
    echo "Login sync runs. State: ./install.sh --login-sync status"
    ;;
  plan)
    if [[ -f "${BASE}/config.json" ]]; then
      "${PYTHON}" "${SOURCE}" plan --home "${BASE}"
    else
      temp="$(mktemp -d "${TMPDIR:-/tmp}/login-sync.XXXXXX")"
      trap 'rm -rf "${temp}"' EXIT
      "${PYTHON}" "${SOURCE}" init --home "${temp}" > /dev/null
      "${PYTHON}" "${SOURCE}" plan --home "${temp}"
    fi
    ;;
  status)
    [[ -f "${BASE}/config.json" ]] || fail "login sync is not installed"
    "${PYTHON}" "${SOURCE}" status --home "${BASE}"
    ;;
  off)
    stop_service
    rm -f "${PLIST}"
    echo "Login sync is off. The records stay as they are. First versions: ./install.sh --login-sync restore"
    ;;
  restore)
    if running; then fail "stop the service first: ./install.sh --login-sync off"; fi
    "${PYTHON}" "${SOURCE}" restore --home "${BASE}"
    ;;
  *)
    echo "usage: install_login_sync.sh [plan | status | off | restore | --check]" >&2
    exit 2
    ;;
esac
