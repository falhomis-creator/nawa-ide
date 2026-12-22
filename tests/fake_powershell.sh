#!/usr/bin/env bash
# fake powershell.exe for power-status (HANDOFF_POWERSHELL): prints the next line of $FAKE_POWER_SEQ (BatteryStatus,
# 2 = AC; the last line sticks; an empty line = no battery). Missing file ⇒ 2.
set -u
f="${FAKE_POWER_SEQ:-}"
if [[ -z "$f" || ! -f "$f" ]]; then echo 2; exit 0; fi
v="$(sed -n 1p "$f")"; n="$(wc -l < "$f")"; (( n > 1 )) && sed -i '1d' "$f"
printf '%s\n' "$v"
