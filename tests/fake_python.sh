#!/usr/bin/env bash
# fake venv/Scripts/python.exe for the test repo: emulates `manage.py sqlmigrate <app> <NNNN>`, `manage.py check` (v4)
# and `-c <code>` (v4 pins-check: real python3 on the fake repo's apps/sharwa-saas). FAKE_SQL (env) overrides the SQL
# printed; FAKE_SQL_FAIL=1 makes sqlmigrate fail; FAKE_CHECK_FAIL=1 makes manage.py check fail.
set -u
[[ "${1:-}" == "-X" ]] && shift 2
[[ "${1:-}" == "-B" ]] && shift
if [[ "${1:-}" == "-c" ]]; then exec python3 -B -c "$2"; fi
if [[ "${1:-}" == "manage.py" && "${2:-}" == "check" ]]; then
  [[ -n "${FAKE_CHECK_FAIL:-}" ]] && { echo "SystemCheckError: fake" >&2; exit 1; }
  echo "System check identified no issues (0 silenced)."; exit 0
fi
if [[ "${1:-}" == "manage.py" && "${2:-}" == "sqlmigrate" ]]; then
  app="${3:-}"; num="${4:-}"
  [[ -n "${FAKE_SQL_FAIL:-}" ]] && { echo "CommandError: fake failure" >&2; exit 1; }
  f="$(ls "$app/migrations/${num}_"*.py 2>/dev/null | sed -n 1p)"
  [[ -n "$f" ]] || { echo "CommandError: migration $app $num not found" >&2; exit 1; }
  echo "BEGIN;"
  echo "--"
  echo "-- Add field kind to printed"
  echo "--"
  if [[ -n "${FAKE_SQL:-}" ]]; then echo "$FAKE_SQL"; else echo 'ALTER TABLE "documents_printed" ADD COLUMN "kind" varchar(20) DEFAULT '"'"'x'"'"' NOT NULL; ALTER TABLE "documents_printed" ALTER COLUMN "kind" DROP DEFAULT;'; fi
  echo "COMMIT;"
  exit 0
fi
# v4-fix1: the loop's rehearsal through cmd.exe (fake_cmd.sh). The database is $DB_NAME (exported by `set` in cmd.exe)
# or the .env value. Applied migrations per database live in $FAKE_MIG_STATE/<db> (lazily: every file numbered below
# FAKE_MIG_NEW_FROM, default 0004). FAKE_PROBE_NAME = the name the probe reports · FAKE_REVERSE_NOOP=1 = a reverse
# changes nothing · FAKE_MIGRATE_FAIL=1 = migrate_schemas fails · FAKE_NO_TENANTS=1 = all_tenants_command finds no
# tenant · applying on a test_ database touches $FAKE_PSQL_MIGRATED (the fake psql then returns the "after" rows).
db="${DB_NAME:-$(sed -n 's/^DB_NAME=//p' .env 2>/dev/null | head -n 1)}"
djlog() { [[ -n "${FAKE_DJ_LOG:-}" ]] && printf 'db=%s %s\n' "$db" "$*" >> "$FAKE_DJ_LOG"; return 0; }
if [[ "${1:-}" == *probe.py ]]; then
  djlog probe; n="${FAKE_PROBE_NAME:-$db}"; echo "REHEARSAL-PROBE name=$n current=$n"; exit 0
fi
stfile="${FAKE_MIG_STATE:?FAKE_MIG_STATE not set}/$db"
mkdir -p "$FAKE_MIG_STATE"; touch "$stfile"
stems() { ls "$1/migrations/" 2>/dev/null | grep -E '^[0-9]{4}_.*\.py$' | sed 's/\.py$//' | sort; }
init_app() {
  grep -qx "#init $1" "$stfile" && return 0
  echo "#init $1" >> "$stfile"
  for s in $(stems "$1"); do [[ "${s:0:4}" < "${FAKE_MIG_NEW_FROM:-0004}" ]] && echo "$1/$s" >> "$stfile"; done; return 0
}
listing() {
  init_app "$1"; echo "$1"
  for s in $(stems "$1"); do if grep -qx "$1/$s" "$stfile"; then echo " [X] $s"; else echo " [ ] $s"; fi; done
}
if [[ "${1:-}" == "manage.py" && "${2:-}" == "showmigrations" ]]; then djlog "showmigrations ${3:-}"; listing "${3:?}"; exit 0; fi
if [[ "${1:-}" == "manage.py" && "${2:-}" == "all_tenants_command" ]]; then
  shift 2; [[ "${1:-}" == "--no-public" ]] && shift
  [[ "${1:-}" == "showmigrations" ]] || { echo "fake python: all_tenants_command $*" >&2; exit 2; }
  djlog "all_tenants_command showmigrations ${2:-}"
  echo "['manage.py', 'showmigrations', '${2:-}']"
  [[ -n "${FAKE_NO_TENANTS:-}" ]] && exit 0
  echo "Applying command to: shop1"; listing "${2:?}"; exit 0
fi
if [[ "${1:-}" == "manage.py" && "${2:-}" == "migrate_schemas" ]]; then
  shift 2; pos=(); for x in "$@"; do [[ "$x" == -* ]] || pos+=("$x"); done
  djlog "migrate_schemas $*"
  [[ -n "${FAKE_MIGRATE_FAIL:-}" ]] && { echo "CommandError: fake migrate failure" >&2; exit 1; }
  apps=("${pos[0]:-documents}"); target="${pos[1]:-}"
  for app in "${apps[@]}"; do
    init_app "$app"
    cur="0000"; for s in $(stems "$app"); do grep -qx "$app/$s" "$stfile" && cur="${s:0:4}"; done
    if [[ -z "$target" ]]; then tn="9999"; elif [[ "$target" == "zero" ]]; then tn="0000"; else tn="${target:0:4}"; fi
    if [[ "$tn" < "$cur" ]]; then
      [[ -n "${FAKE_REVERSE_NOOP:-}" ]] && { echo "  No migrations to apply."; continue; }
    fi
    grep -v -x -E "$app/[0-9]{4}_.*" "$stfile" > "$stfile.tmp" || true
    for s in $(stems "$app"); do [[ ! "${s:0:4}" > "$tn" ]] && echo "$app/$s" >> "$stfile.tmp"; done
    mv "$stfile.tmp" "$stfile"
    if [[ "$tn" > "$cur" && "$db" == test_* && -n "${FAKE_PSQL_MIGRATED:-}" ]]; then : > "$FAKE_PSQL_MIGRATED"; fi
    echo "  Applying/unapplying $app to $tn... OK"
  done
  exit 0
fi
echo "fake python: unsupported: $*" >&2; exit 2
