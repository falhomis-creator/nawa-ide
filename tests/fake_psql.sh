#!/usr/bin/env bash
# fake psql for the v4 tests (HANDOFF_PSQL=<this file>). FAKE_PSQL_FAIL=1 ⇒ every query fails; FAKE_PSQL_FAIL_DB=<name> ⇒
# that database does not answer; FAKE_PSQL_CONN=<n> client connections (FAKE_PSQL_MAX=<n> max_connections, v4-fix3); FAKE_PSQL_ROWS=<file> the rehearsal snapshot rows
# ("schema.table<TAB>rows" per line; FAKE_PSQL_ROWS_AFTER=<file> is used once the file $FAKE_PSQL_MIGRATED exists).
set -u
db=""; sql=""
while [[ $# -gt 0 ]]; do case "$1" in -d) db="$2"; shift 2 ;; -c) sql="$2"; shift 2 ;; -h|-p|-U|-F|-v) shift 2 ;; *) shift ;; esac; done
[[ -n "${FAKE_PSQL_FAIL:-}" ]] && { echo "psql: error: connection to server failed" >&2; exit 2; }
[[ -n "${FAKE_PSQL_FAIL_DB:-}" && "$db" == "$FAKE_PSQL_FAIL_DB" ]] && { echo "psql: error: database \"$db\" does not exist" >&2; exit 2; }
case "$sql" in
  "SELECT 1") echo 1 ;;
  *pg_stat_activity*superuser_reserved_connections*) printf '%s\n%s\n3\n180006\n' "${FAKE_PSQL_CONN:-3}" "${FAKE_PSQL_MAX:-100}" ;;   # v4-fix3
  *pg_stat_activity*) printf '%s\n100\n180006\n' "${FAKE_PSQL_CONN:-3}" ;;
  *query_to_xml*)
    f="${FAKE_PSQL_ROWS:-}"; [[ -n "${FAKE_PSQL_MIGRATED:-}" && -e "${FAKE_PSQL_MIGRATED}" && -n "${FAKE_PSQL_ROWS_AFTER:-}" ]] && f="$FAKE_PSQL_ROWS_AFTER"
    if [[ -n "$f" && -f "$f" ]]; then cat "$f"; else printf 'public.django_migrations\t10\npublic.documents_printed\t3\npublic.products_product\t7\n'; fi ;;
  *information_schema.columns*) printf 'public.django_migrations\taaa\npublic.documents_printed\tbbb\npublic.products_product\tccc\n' ;;
  *) echo "fake psql: unsupported query: $sql" >&2; exit 3 ;;
esac
