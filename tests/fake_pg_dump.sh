#!/usr/bin/env bash
# fake pg_dump (HANDOFF_PG_DUMP): --version, or -f <out> writes a small file. FAKE_PGDUMP_FAIL=1 ⇒ exit 1.
# Every call is logged to $FAKE_PG_LOG (without PGPASSWORD). The password must arrive in PGPASSWORD, never in argv.
set -u
[[ "${1:-}" == "--version" ]] && { echo "pg_dump (PostgreSQL) ${FAKE_PG_MAJOR:-18}.6"; exit 0; }
printf 'pg_dump %s pgpassword_set=%s\n' "$*" "$([[ -n "${PGPASSWORD:-}" ]] && echo 1 || echo 0)" >> "${FAKE_PG_LOG:-/dev/null}"
[[ -n "${FAKE_PGDUMP_FAIL:-}" ]] && { echo "pg_dump: error: connection failed" >&2; exit 1; }
out=""; while [[ $# -gt 0 ]]; do case "$1" in -f) out="$2"; shift 2 ;; *) shift ;; esac; done
printf 'PGDMP fake dump %s\n' "$(date +%s%N)" > "$out"
