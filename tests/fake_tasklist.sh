#!/usr/bin/env bash
# fake tasklist.exe for the v3 tests (HANDOFF_TASKLIST=<this file>): answers `/FI "PID eq N" /FO CSV /NH` from the
# file $FAKE_ALIVE (one live PID per line). FAKE_TASKLIST_SLEEP=<s> delays the answer (timeout tests),
# FAKE_TASKLIST_FAIL=1 exits 1.
set -u
[[ -n "${FAKE_TASKLIST_SLEEP:-}" ]] && sleep "$FAKE_TASKLIST_SLEEP"
[[ -n "${FAKE_TASKLIST_FAIL:-}" ]] && { echo "ERROR: fake failure" >&2; exit 1; }
pid=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    /FI) [[ "${2:-}" =~ ^PID\ eq\ ([0-9]+)$ ]] && pid="${BASH_REMATCH[1]}"; shift 2 ;;
    *) shift ;;
  esac
done
if [[ -n "$pid" && -f "${FAKE_ALIVE:-/nonexistent}" ]] && grep -qx "$pid" "$FAKE_ALIVE"; then
  printf '"powershell.exe","%s","Console","1","51,200 K"\r\n' "$pid"
else
  printf 'INFO: No tasks are running which match the specified criteria.\r\n'
fi
exit 0
