#!/usr/bin/env bash
# fake pg_restore (HANDOFF_PG_RESTORE): --version and --list only.
set -u
[[ "${1:-}" == "--version" ]] && { echo "pg_restore (PostgreSQL) ${FAKE_PG_MAJOR:-18}.6"; exit 0; }
printf 'pg_restore %s\n' "$*" >> "${FAKE_PG_LOG:-/dev/null}"
[[ "${1:-}" == "--list" && -s "${2:-}" ]] || { echo "pg_restore: only --list is emulated" >&2; exit 1; }
printf ';\n; Archive created by fake\n;\n1; 1259 16385 TABLE public documents_printed sharwa\n2; 1259 16390 TABLE public products_product sharwa\n'
