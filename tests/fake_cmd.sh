#!/usr/bin/env bash
# fake cmd.exe for the v4-fix1 tests (HANDOFF_CMD=<this file>): `/c "set K=V&& set K2=V2&& <command>"` — every leading
# `set K=V` part is exported (as cmd.exe does for the child), the rest is run with backslashes turned into slashes.
# A bash prefix `DB_NAME=x cmd` is NOT emulated on purpose: on Windows it never reaches python.exe. FAKE_CMD_LOG = log.
set -u
[[ "${1:-}" == "/c" ]] || { echo "fake cmd: expected /c" >&2; exit 2; }
line="${2:-}"
[[ -n "${FAKE_CMD_LOG:-}" ]] && printf '%s\n' "$line" >> "$FAKE_CMD_LOG"
rest="$line"
while [[ "$rest" == set\ *"&&"* ]]; do
  part="${rest%%&&*}"; rest="${rest#*&&}"; rest="${rest# }"
  kv="${part#set }"; export "${kv%%=*}=${kv#*=}"
done
cmdline="${rest//\\//}"
read -ra argv <<< "$cmdline"
exec "${argv[@]}"
