#!/usr/bin/env bash
# Install the runner of the long-task CLI (uzun_gorev/) as a system service. Linux only.
#
# Usage:
#   install_uzun_gorev.sh               Install or update. Asks before it uses sudo.
#   install_uzun_gorev.sh --no-service  Only the package and the links. No sudo.
#   install_uzun_gorev.sh --check       Read-only. Exit 0 when the runner is not installed or
#                                       is the version of this repo, 1 when something differs.
#
# Files:
#   ~/.local/share/uzun-gorev/<version>/   the package, and handoff-dump.py next to it
#   ~/.local/share/uzun-gorev/current      link to the version in use
#   ~/.local/share/uzun-gorev/uzun-gorev.service   the filled service file
#   ~/.local/bin/uzun-gorev                link to the command
#   /etc/systemd/system/uzun-gorev.service
#
# The version is a hash of the files, so "git pull" never changes the code of a running
# section. The runner sees the new "current" link between two sections, ends, and systemd
# starts the new version. An update needs no sudo while the service file stays the same.
# The last 3 versions stay, because a running section still uses its own.

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PACKAGE="${REPO_DIR}/uzun_gorev"
BASE="${HOME}/.local/share/uzun-gorev"
CURRENT="${BASE}/current"
COMMAND="${HOME}/.local/bin/uzun-gorev"
COMMAND_TARGET="${CURRENT}/uzun_gorev/uzun-gorev"
SERVICE_FILE="/etc/systemd/system/uzun-gorev.service"
KEEP_VERSIONS=3

MODE="install"
SERVICE=1
for arg in "$@"; do
  case "${arg}" in
    --check) MODE="check" ;;
    --no-service) SERVICE=0 ;;
    *) echo "usage: install_uzun_gorev.sh [--check] [--no-service]" >&2; exit 2 ;;
  esac
done

fail() {
  echo "HATA: $*" >&2
  exit 1
}

# The version that the files of a folder have. Empty when the command cannot run.
version_of() {
  PYTHONDONTWRITEBYTECODE=1 python3 "$1/uzun-gorev" surum 2>/dev/null || true
}

# Point a link to another target in one step: a reader sees the old or the new target.
switch_link() {
  python3 -c 'import os, sys
temp = sys.argv[2] + ".new"
if os.path.lexists(temp):
    os.remove(temp)
os.symlink(sys.argv[1], temp)
os.replace(temp, sys.argv[2])' "$1" "$2"
}

render_service() {
  local text user
  user="$(id -un)"
  text="$(cat "${PACKAGE}/uzun-gorev.service.in")"
  # No quotes in the replacement: bash 3.2 would write them into the text.
  text="${text//@USER@/${user}}"
  text="${text//@HOME@/${HOME}}"
  printf '%s\n' "${text}"
}

WANTED="$(version_of "${PACKAGE}")"
[[ -n "${WANTED}" ]] || fail "sürüm hesaplanamadı: ${PACKAGE}/uzun-gorev"

if [[ "${MODE}" == "check" ]]; then
  echo "Uzun görev yürütücüsü: ${BASE}"
  if [[ ! -L "${CURRENT}" ]]; then
    echo "  kurulu değil (isteğe bağlı, yalnız Linux: ./install.sh --uzun-gorev)"
    exit 0
  fi
  result=0
  installed="$(readlink "${CURRENT}")"
  if [[ "${installed}" == "${WANTED}" && "$(version_of "${CURRENT}/uzun_gorev")" == "${WANTED}" ]]; then
    echo "  ok        sürüm ${WANTED}"
  else
    echo "  farklı    kurulu sürüm ${installed}, repo sürümü ${WANTED} (./install.sh --uzun-gorev günceller)"
    result=1
  fi
  if [[ "$(readlink "${COMMAND}" 2>/dev/null || true)" == "${COMMAND_TARGET}" ]]; then
    echo "  ok        ${COMMAND}"
  else
    echo "  eksik     ${COMMAND} bağı (./install.sh --uzun-gorev yazar)"
    result=1
  fi
  if [[ "${SERVICE}" -eq 1 ]]; then
    if ! render_service | cmp -s - "${SERVICE_FILE}"; then
      echo "  farklı    ${SERVICE_FILE} yok veya repo'dakinden farklı (./install.sh --uzun-gorev yazar)"
      result=1
    elif ! systemctl is-active --quiet uzun-gorev; then
      echo "  durdu     service çalışmıyor (sudo systemctl start uzun-gorev)"
      result=1
    else
      echo "  ok        service çalışıyor"
    fi
  fi
  exit "${result}"
fi

[[ "$(uname -s)" == "Linux" ]] || fail "yürütücü yalnız systemd olan bir Linux server'a kurulur."
[[ "$(id -u)" -ne 0 ]] || fail "script'i kendi kullanıcınla çalıştır. Root ile çalıştırma."
case "${HOME}" in *[[:space:]%@\&]*) fail "ev klasörünün yolunda boşluk, %, @ veya & var: ${HOME}" ;; esac
if [[ -e "${COMMAND}" && ! -L "${COMMAND}" ]]; then
  fail "bu dosya başka bir programa ait olabilir, üzerine yazılmadı: ${COMMAND}"
fi

# ---------------------------------------------------------------- package

mkdir -p "${BASE}" "$(dirname "${COMMAND}")"
changed=0
if [[ "$(version_of "${BASE}/${WANTED}/uzun_gorev")" != "${WANTED}" ]]; then
  changed=1
  staging="$(mktemp -d "${BASE}/.staging.XXXXXX")"
  trap 'rm -rf "${staging}"' EXIT
  mkdir "${staging}/uzun_gorev"
  (cd "${PACKAGE}" && tar -cf - --exclude tests --exclude __pycache__ .) | tar -xf - -C "${staging}/uzun_gorev"
  cp -p "${REPO_DIR}/hooks/handoff-dump.py" "${staging}/handoff-dump.py"
  [[ "$(version_of "${staging}/uzun_gorev")" == "${WANTED}" ]] || fail "kopyalanan paketin sürümü tutmuyor."
  chmod 755 "${staging}"
  rm -rf "${BASE:?}/${WANTED}"  # a damaged copy of the same version
  mv "${staging}" "${BASE}/${WANTED}"
fi
touch "${BASE}/${WANTED}"  # the newest folder, also when an old version comes back
if [[ "$(readlink "${CURRENT}" 2>/dev/null || true)" != "${WANTED}" ]]; then
  changed=1
  switch_link "${WANTED}" "${CURRENT}"
fi
if [[ "$(readlink "${COMMAND}" 2>/dev/null || true)" != "${COMMAND_TARGET}" ]]; then
  changed=1
  switch_link "${COMMAND_TARGET}" "${COMMAND}"
fi
render_service > "${BASE}/uzun-gorev.service"
if [[ "${changed}" -eq 1 ]]; then
  echo "uzun-gorev ${WANTED} kuruldu. Çalışan yürütücü bu sürüme bölüm bitince geçer."
else
  echo "uzun-gorev ${WANTED} değişmedi."
fi

# Remove the versions beyond the newest KEEP_VERSIONS.
kept=0
while IFS= read -r name; do
  [[ "${name}" =~ ^[0-9a-f]{12}$ ]] || continue
  kept=$((kept + 1))
  if [[ "${kept}" -gt "${KEEP_VERSIONS}" && "${name}" != "${WANTED}" ]]; then
    rm -rf "${BASE:?}/${name}"
  fi
done < <(ls -1t "${BASE}")

# ---------------------------------------------------------------- service

if [[ "${SERVICE}" -eq 0 ]]; then
  exit 0
fi
[[ -d /run/systemd/system ]] || fail "bu server'da systemd çalışmıyor."
if cmp -s "${BASE}/uzun-gorev.service" "${SERVICE_FILE}" && systemctl is-active --quiet uzun-gorev \
    && systemctl is-enabled --quiet uzun-gorev; then
  echo "Service değişmedi."
  exit 0
fi
steps=(
  "sudo install -m 644 ${BASE}/uzun-gorev.service ${SERVICE_FILE}"
  "sudo systemctl daemon-reload"
  "sudo systemctl enable --now uzun-gorev"
)
echo "Service kurulumu sudo ister. Komutlar:"
printf '  %s\n' "${steps[@]}"
if [[ ! -t 0 ]]; then
  echo "Terminal yok, bu yüzden service kurulmadı. Komutları sen çalıştır."
  exit 0
fi
read -r -p "Şimdi çalışsın mı? [e/H] " reply
if [[ "${reply}" != [eE]* ]]; then
  echo "Service kurulmadı."
  exit 0
fi
sudo install -m 644 "${BASE}/uzun-gorev.service" "${SERVICE_FILE}"
sudo systemctl daemon-reload
sudo systemctl enable --now uzun-gorev
systemctl is-active --quiet uzun-gorev || fail "service başlamadı. Log: journalctl -u uzun-gorev -n 50"
echo "Service çalışıyor. Service dosyası değiştiyse yeni ayar bir sonraki başlatmada geçerli olur."
