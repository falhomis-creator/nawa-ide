#!/usr/bin/env bash
# run_tests.sh — scenario tests for .claude/handoff-loop.sh v2 with the fake engine (fake_claude.sh, Linux git as the
# git substitute, a fake venv/Scripts/python.exe for sqlmigrate). Everything runs in a temporary copy of a fake repo
# under $TMPDIR — never inside the real project. No real claude call is made.
#
#   ~/claude-hub/tests/run_tests.sh [scenario-name ...]        # default: all (the v3 set)
#   ~/claude-hub/tests/run_tests.sh --v31                      # v3.1 owner-delegation scenarios (T2–T15)
#   ~/claude-hub/tests/run_tests.sh --probe                    # probe_model: neutral cwd, timeout, reasons, evidence
#   ~/claude-hub/tests/run_tests.sh --v32                      # v3.2: delegated STOP-POINTs, live-call budget (T2–T10)
#   ~/claude-hub/tests/run_tests.sh --v32fix                   # v3.2 fix: header pre-check/normalize, saved verdicts, -after tag
#   ~/claude-hub/tests/run_tests.sh --v4                       # v4 --autonomous: gate, closer, migrations auto, pins, preflight…
#   ~/claude-hub/tests/run_tests.sh --v4fix1                   # v4-fix1: the loop runs the rehearsal (cmd.exe set DB_NAME), guard, dev-state
#   ~/claude-hub/tests/run_tests.sh --v4fix3                   # v4-fix3: --resume per task, close in the session, wait outside, reuse, journal, map, brief
#   ~/claude-hub/tests/run_tests.sh --v4fix4                   # v4-fix4: doc drift (gate/reuse/guard), task_id, the second completion session, KNOWN_FLAKY, owner list
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOOL="${HANDOFF_TOOL:-$HOME/claude-hub/bin/handoff_tool.py}"
LOOP_SRC="${LOOP_SRC:-/mnt/c/sharwa-platform/.claude/handoff-loop.sh}"
GUARD_SRC="${GUARD_SRC:-/mnt/c/sharwa-platform/.claude/loop-guard.sh}"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/handoff-tests-XXXXXX")"
PASS=0; FAIL=0; FAILED=()
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t

say() { printf '%s\n' "$*"; }
ok()   { PASS=$((PASS+1)); say "  ok   $*"; }
fail() { FAIL=$((FAIL+1)); FAILED+=("$SCENARIO: $*"); say "  FAIL $*"; }
assert_eq() { if [[ "$2" == "$3" ]]; then ok "$1 = $3"; else fail "$1: expected '$3' got '$2'"; fi; }
assert_has() { if [[ "$2" == *"$3"* ]]; then ok "$1 contains '$3'"; else fail "$1: '$3' not found in: ${2:0:300}"; fi; }
assert_not_has() { if [[ "$2" != *"$3"* ]]; then ok "$1 lacks '$3'"; else fail "$1: unexpected '$3'"; fi; }
state() { python3 -I - "$REPO/.claude/logs/loop-state.json" "$1" <<'PY'
import json, sys
try: v = json.load(open(sys.argv[1], encoding="utf-8")).get(sys.argv[2])
except Exception: v = None
print("" if v is None else (("1" if v else "0") if isinstance(v, bool) else v))
PY
}
hstatus() { python3 -I "$TOOL" --repo "$REPO" --field status read; }

make_repo() {   # make_repo <migration line or empty> <initial status> <decision id or empty>
  REPO="$WORK/$SCENARIO/repo"; HUB="$WORK/$SCENARIO/hub"
  mkdir -p "$REPO/.claude/logs" "$REPO/apps/sharwa-front/specs/027-x" "$REPO/apps/sharwa-saas/venv/Scripts" "$REPO/src" "$HUB/bin" "$HUB/data/signals" "$WORK/$SCENARIO/cfg-a" "$WORK/$SCENARIO/cfg-b"
  cp "$LOOP_SRC" "$REPO/.claude/handoff-loop.sh"; cp "$GUARD_SRC" "$REPO/.claude/loop-guard.sh"; chmod +x "$REPO/.claude/"*.sh
  printf '# protocol (fake)\n' > "$REPO/.claude/HANDOFF_PROTOCOL.md"
  cp "$TOOL" "$HUB/bin/handoff_tool.py"
  printf '{"accounts":[{"id":"acc-a","label":"A","config_dir":"%s","priority":1},{"id":"acc-b","label":"B","config_dir":"%s","priority":2}]}\n' "$WORK/$SCENARIO/cfg-a" "$WORK/$SCENARIO/cfg-b" > "$HUB/data/accounts.json"
  printf '{"fable_available": true, "fable_model_id": "claude-fable-5-2"}\n' > "$HUB/data/models-probe.json"
  printf '# global memory (fake)\n' > "$HUB/data/GLOBAL_MEMORY.md"
  cat > "$REPO/apps/sharwa-front/specs/027-x/tasks.md" <<'EOF'
# tasks (fake)
## المهمة 8 — مهمة وهمية 8 — بلا هجرة
- [ ] T060 عمل
## المهمة 9 — كشف الحساب ⚠️ هجرة حالة: `documents/0004`
- [ ] T068 `documents/migrations/0004_fake.py`
## المهمة 10 — بلا هجرة
- [ ] T080 عمل
EOF
  printf 'import sys\n' > "$REPO/apps/sharwa-saas/manage.py"
  cp "$HERE/fake_python.sh" "$REPO/apps/sharwa-saas/venv/Scripts/python.exe"; chmod +x "$REPO/apps/sharwa-saas/venv/Scripts/python.exe"
  printf -- '- سطر ذاكرة قديم 1\n- سطر ذاكرة قديم 2\n' > "$REPO/.claude/MEMORY.md"
  ( cd "$REPO" && git init -q -b main && printf 'x\n' > README.md && printf '| rows |\n' > restore-points.md && printf 'print(1)\n' > src/base.py \
      && git add README.md restore-points.md src/base.py apps .claude/HANDOFF_PROTOCOL.md && git commit -q -m "base" \
      && printf '/HANDOFF.md\n/.claude/logs/\n/.claude/STOP_LOOP\n/.claude/handoff-loop.sh\n/.claude/MEMORY.md\n/.claude/handoff-archive.md\n/.claude/loop-guard.sh\n' >> .git/info/exclude )
  BASE="$(cd "$REPO" && git rev-parse --short=8 HEAD)"
  local args=(init --path "$REPO/HANDOFF.md" --task 8 --base "$BASE" --status "$2")
  [[ -n "$1" ]] && args+=(--migration "$1"); [[ -n "${3:-}" ]] && args+=(--decision "$3")
  HANDOFF_TOOL="$TOOL" python3 "$HERE/fake_handoff.py" "${args[@]}"
  QUEUE="$WORK/$SCENARIO/queue.txt"; CALLS="$WORK/$SCENARIO/calls.log"; : > "$QUEUE"; : > "$CALLS"
}
queue() { printf '%s\n' "$@" >> "$QUEUE"; }
run_loop() {   # run_loop [loop args…]  → RC, OUT
  OUT="$( cd "$REPO" && CLAUDE_BIN="$HERE/fake_claude.sh" GIT_BIN=git CLAUDE_HUB="$HUB" HANDOFF_TOOL="$HUB/bin/handoff_tool.py" \
            FAKE_QUEUE="$QUEUE" FAKE_CALLS="$CALLS" HANDOFF_TOOL="$HUB/bin/handoff_tool.py" bash .claude/handoff-loop.sh "$@" 2>&1 )"
  RC=$?
}
begin() { SCENARIO="$1"; say ""; say "▶ $SCENARIO"; }

# ── scenarios ────────────────────────────────────────────────────────────────────────────────────────────
s_success() {
  begin success; make_repo "none" READY_FOR_CODE
  queue exec_ok review_accept
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "stop" "$(state stop_reason)" "max-tasks=1 reached"
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_eq "status" "$(hstatus)" READY_FOR_CODE
  assert_eq "after tag" "$(cd "$REPO" && git tag -l 'rp/027-08-fake-after')" "rp/027-08-fake-after"
  assert_eq "queue drained" "$(wc -l < "$QUEUE")" 0
  assert_has "stream-json used" "$(cat "$CALLS")" "format=stream-json"
  assert_has "guard settings passed" "$(cat "$CALLS")" "--settings"
  assert_has "account env" "$(cat "$CALLS")" "config=$WORK/$SCENARIO/cfg-a"
  assert_eq "memory +1 kept" "$(wc -l < "$REPO/.claude/MEMORY.md")" 3
  assert_eq "live log exists" "$(ls "$REPO/.claude/logs/" | grep -c '_exec_live.log')" 1
  assert_has "final text in log" "$(cat "$REPO"/.claude/logs/*_task8_r1_exec.log)" "تم التنفيذ"
  assert_eq "summary written" "$(ls "$REPO/.claude/logs/" | grep -c '_summary.md')" 1
  assert_eq "runs" "$(state runs)" 2
}
s_limit() {
  begin usage-limit; make_repo "none" READY_FOR_CODE
  queue exec_limit exec_ok review_accept
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_eq "limit_hits" "$(state limit_hits)" 1
  assert_eq "runs (limit call not counted)" "$(state runs)" 2
  assert_has "resume note on retry" "$(cat "$CALLS")" "prompt-has-resume-note: 1"
  assert_has "second account used" "$(cat "$CALLS")" "config=$WORK/$SCENARIO/cfg-b"
  assert_has "cooldown recorded for acc-a/sonnet" "$(cat "$HUB/data/accounts-state.json")" '"sonnet"'
  assert_has "cooldown log" "$OUT" "cooldown: account=acc-a model=sonnet until="
  assert_eq "interrupted cleared" "$(state interrupted)" 0
  assert_eq "round attempts not doubled" "$(grep -c 'exec: model=sonnet' "$REPO"/.claude/logs/*_loop.log)" 2
}
s_all_cooling_resume_signal() {
  begin all-cooling-resume-now; make_repo "none" READY_FOR_CODE
  queue exec_limit exec_limit exec_ok review_accept
  ( sleep 8; touch "$HUB/data/signals/resume-now" ) &
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "waited" "$OUT" "all accounts are cooling for model=sonnet"
  assert_has "resume signal" "$OUT" "signal resume-now received"
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_eq "limit_hits" "$(state limit_hits)" 2
}
s_code_error() {
  begin code-error; make_repo "none" READY_FOR_CODE
  queue exec_error
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 1
  assert_has "stop" "$(state stop_reason)" "implementer call failed (exit 1)"
  assert_eq "interrupted recorded" "$(state interrupted)" 1
  assert_not_has "no cooldown written" "$(cat "$HUB/data/accounts-state.json")" '"cooldown"'
  assert_not_has "no cooldown line" "$OUT" "cooldown:"
}
s_bad_status() {
  begin malformed-status; make_repo "none" READY_FOR_CODE
  queue exec_badstatus statusfix_ok review_accept
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "repair accepted" "$OUT" "STATUS repair accepted"
  assert_has "haiku used" "$(cat "$CALLS")" "kind=statusfix	action=statusfix_ok	model=haiku"
  assert_has "allowedTools Read Edit" "$(cat "$CALLS")" "--allowedTools Read Edit"
  assert_eq "tasks_done" "$(state tasks_done)" 1
}
s_bad_status_repair_rejected() {
  begin malformed-status-repair-rejected; make_repo "none" READY_FOR_CODE
  queue exec_badstatus review_accept     # the "repair" call pops review_accept → kind mismatch → exit 99 → HANDOFF unchanged → restored
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 1
  assert_has "stop" "$(state stop_reason)" "unexpected STATUS after implementation"
  assert_has "restored" "$OUT" "HANDOFF.md restored"
}
s_blocked() {
  begin blocked; make_repo "none" READY_FOR_CODE
  queue exec_blocked
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "stop" "$(state stop_reason)" "implementer reported BLOCKED"
}
s_needs_fix_then_accept() {
  begin needs-fix-round; make_repo "none" READY_FOR_CODE
  queue exec_ok review_fix exec_ok review_accept
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_has "round from file" "$OUT" "round=2"
}
s_arbiter_approve() {
  begin arbiter-approve; make_repo "none" READY_FOR_REVIEW "E-8.1"
  queue arb_approve exec_ok review_accept
  run_loop --max-tasks 1 --auto-decide non-critical
  assert_eq "exit" "$RC" 0
  assert_eq "auto_decisions" "$(state auto_decisions)" 1
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_has "arbiter restricted" "$(cat "$CALLS")" "--permission-mode dontAsk --allowedTools Read Grep Glob"
  assert_has "arbiter model opus" "$(cat "$CALLS")" "kind=arbiter	action=arb_approve	model=opus"
  assert_has "decision logged" "$(cat "$REPO/.claude/logs/decisions.jsonl")" '"key": "027-x:E-8.1"'
  assert_has "next-status values logged" "$OUT" "before_tag_exists=0 since_before=0 since_base=0"
  assert_has "status went to CODE" "$OUT" "APPROVED E-8.1 by opus → STATUS: READY_FOR_CODE"
}
s_arbiter_reject() {
  begin arbiter-reject; make_repo "none" READY_FOR_REVIEW "E-8.1"
  queue arb_reject
  run_loop --max-tasks 1 --auto-decide non-critical
  assert_eq "exit" "$RC" 0
  assert_has "stop" "$(state stop_reason)" "verdict for E-8.1 is REJECT"
  assert_has "rationale shown" "$(state stop_reason)" "الخطة تكسر عقداً"
  assert_eq "status unchanged" "$(hstatus)" READY_FOR_REVIEW
  assert_eq "no decision logged" "$([[ -f "$REPO/.claude/logs/decisions.jsonl" ]] && wc -l < "$REPO/.claude/logs/decisions.jsonl" || echo 0)" 0
}
s_arbiter_escalate() {
  begin arbiter-escalate; make_repo "none" READY_FOR_REVIEW "E-8.1"
  queue arb_escalate
  run_loop --max-tasks 1 --auto-decide non-critical
  assert_eq "exit" "$RC" 0
  assert_has "stop" "$(state stop_reason)" "ESCALATE_TO_OWNER"
  assert_eq "status unchanged" "$(hstatus)" READY_FOR_REVIEW
}
s_arbiter_badjson() {
  begin arbiter-badjson; make_repo "none" READY_FOR_REVIEW "E-8.1"
  queue arb_badjson
  run_loop --max-tasks 1 --auto-decide non-critical
  assert_eq "exit" "$RC" 0
  assert_has "stop" "$(state stop_reason)" "INVALID"
}
s_arbiter_off() {
  begin arbiter-off-default; make_repo "none" READY_FOR_REVIEW "E-8.1"
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "stop" "$(state stop_reason)" "auto-decide is off"
  assert_eq "no call" "$(wc -c < "$CALLS")" 0
}
s_arbiter_critical_floor() {
  begin arbiter-critical-floor; make_repo "none" READY_FOR_REVIEW "E-8.1"
  python3 - "$REPO/HANDOFF.md" <<'PY'
import sys
p=sys.argv[1]; b=open(p,"rb").read(); b=b.replace("تأكيد عدّ الأدوات".encode(), "صلاحيات المصادقة في tenant schema".encode()); open(p,"wb").write(b)
PY
  queue arb_lowclass
  run_loop --max-tasks 1 --auto-decide non-critical
  assert_eq "exit" "$RC" 0
  assert_has "critical stops in non-critical mode" "$(state stop_reason)" "is critical and --auto-decide is non-critical"
  assert_eq "no call" "$(wc -c < "$CALLS")" 0
  begin arbiter-critical-all-lowered; make_repo "none" READY_FOR_REVIEW "E-8.1"
  python3 - "$REPO/HANDOFF.md" <<'PY'
import sys
p=sys.argv[1]; b=open(p,"rb").read(); b=b.replace("تأكيد عدّ الأدوات".encode(), "صلاحيات المصادقة في tenant schema".encode()); open(p,"wb").write(b)
PY
  queue arb_lowclass
  run_loop --max-tasks 1 --auto-decide all
  assert_eq "exit" "$RC" 0
  assert_has "fable probed" "$(cat "$CALLS")" "probe	model=claude-fable-5-2"
  assert_has "fable used" "$(cat "$CALLS")" "kind=arbiter	action=arb_lowclass	model=claude-fable-5-2"
  assert_has "lowered class refused" "$(state stop_reason)" "lowered the classification"
}
s_arbiter_never() {
  begin arbiter-never-budget; make_repo "none" READY_FOR_REVIEW "E-8.1"
  python3 - "$REPO/HANDOFF.md" <<'PY'
import sys
p=sys.argv[1]; b=open(p,"rb").read(); b=b.replace("تأكيد عدّ الأدوات".encode(), "ميزانية 20 نداء حي".encode()); open(p,"wb").write(b)
PY
  run_loop --max-tasks 1 --auto-decide all
  assert_has "never arbitrated" "$(state stop_reason)" "never arbitrated"
  begin arbiter-no-id; make_repo "none" READY_FOR_REVIEW "E-8.1"
  python3 - "$REPO/HANDOFF.md" <<'PY'
import sys
p=sys.argv[1]; b=open(p,"rb").read(); b=b.replace(b"OWNER-DECISION: E-8.1", b"OWNER-DECISION:"); open(p,"wb").write(b)
PY
  run_loop --max-tasks 1 --auto-decide all
  assert_has "no id ⇒ owner" "$(state stop_reason)" "without an id"
  assert_eq "no call" "$(wc -c < "$CALLS")" 0
}
s_review_decision_counts_acceptance() {
  begin review-decision-counts-acceptance; make_repo "none" READY_FOR_CODE
  queue exec_ok review_decision
  run_loop --max-tasks 2
  assert_eq "exit" "$RC" 0
  assert_eq "tasks_done counted despite pending decision" "$(state tasks_done)" 1
  assert_has "stop" "$(state stop_reason)" "OWNER-DECISION"
  assert_eq "status" "$(hstatus)" READY_FOR_REVIEW
}
s_memory_guard() {
  begin memory-guard; make_repo "none" READY_FOR_CODE
  queue exec_ok review_accept_mem2
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "guard warned" "$OUT" "MEMORY.md guard"
  assert_eq "memory restored to 2 lines" "$(wc -l < "$REPO/.claude/MEMORY.md")" 2
}
s_archive_log() {
  begin archive-log; make_repo "none" READY_FOR_CODE
  python3 - "$REPO/HANDOFF.md" <<'PY'
import sys
p=sys.argv[1]; b=open(p,"rb").read()
rows="".join(f"| 2026-11-26 | Code | صف قديم {i} | — |\r\n".encode().decode() for i in range(30)).encode()
open(p,"wb").write(b.rstrip(b"\r\n")+b"\r\n"+rows)
PY
  queue exec_ok review_accept
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "archived" "$OUT" '"archived": '
  assert_eq "archive file" "$([[ -f "$REPO/.claude/handoff-archive.md" ]] && echo 1 || echo 0)" 1
  assert_has "excluded" "$(cat "$REPO/.git/info/exclude")" "/.claude/handoff-archive.md"
}
s_migration_off() {
  begin migration-off; make_repo "allowed documents/0004" READY_FOR_CODE
  queue exec_mig_ok
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "stop" "$(state stop_reason)" "--allow-migrations is off"
  assert_eq "no token" "$([[ -f "$REPO/.claude/logs/.migrate-token" ]] && echo 1 || echo 0)" 0
}
s_migration_spec_ok() {
  begin migration-spec-allowed; make_repo "allowed documents/0004" READY_FOR_CODE
  python3 - "$REPO/HANDOFF.md" <<'PY'
import sys, re
p=sys.argv[1]; b=open(p,"rb").read().decode()
b=b.replace("المهمة 8: مهمة وهمية 8","المهمة 9: مهمة وهمية 9").replace("rp/027-08-fake","rp/027-09-fake").replace("المهمة 8.","المهمة 9.").replace("تجهيز المهمة 8","تجهيز المهمة 9")
open(p,"wb").write(b.encode())
PY
  queue exec_mig_ok p5_ok review_accept
  run_loop --max-tasks 1 --allow-migrations spec
  assert_eq "exit" "$RC" 0
  assert_has "filter passed" "$OUT" "filter passed for [documents/0004]"
  assert_has "p5 step ran with token" "$(cat "$CALLS")" "kind=p5	action=p5_ok"
  assert_has "review got the report" "$OUT" "P-5 step done, files unchanged"
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_eq "token removed" "$([[ -f "$REPO/.claude/logs/.migrate-token" ]] && echo 1 || echo 0)" 0
  assert_eq "scan report kept" "$(ls "$REPO/.claude/logs/" | grep -c '_migscan.json')" 1
}
s_migration_spec_undeclared() {
  begin migration-spec-undeclared; make_repo "none" READY_FOR_CODE
  queue exec_mig_ok
  run_loop --max-tasks 1 --allow-migrations spec
  assert_eq "exit" "$RC" 1
  assert_has "blocked" "$(state stop_reason)" "migration filter BLOCKED"
  assert_has "reason" "$(state stop_reason)" "MIGRATION: allowed"
}
s_migration_removefield() {
  begin migration-removefield; make_repo "allowed documents/0004" READY_FOR_CODE
  queue exec_mig_removefield
  run_loop --max-tasks 1 --allow-migrations on
  assert_eq "exit" "$RC" 1
  assert_has "blocked" "$(state stop_reason)" "RemoveField is not in the allowed set"
  assert_eq "no p5 call" "$(grep -c 'kind=p5' "$CALLS")" 0
}
s_migration_runpython() {
  begin migration-runpython; make_repo "allowed documents/0004" READY_FOR_CODE
  queue exec_mig_runpython
  run_loop --max-tasks 1 --allow-migrations on
  assert_eq "exit" "$RC" 1
  assert_has "blocked" "$(state stop_reason)" "RunPython is free code"
}
s_migration_sql_forbidden() {
  begin migration-sql-drop; make_repo "allowed documents/0004" READY_FOR_CODE
  queue exec_mig_ok
  FAKE_SQL='ALTER TABLE "documents_x" DROP COLUMN "old";' run_loop --max-tasks 1 --allow-migrations on
  assert_eq "exit" "$RC" 1
  assert_has "blocked by sql" "$(state stop_reason)" "contains DROP COLUMN"
}
s_old_flag_forms() {
  begin old-flag-forms; make_repo "none" READY_FOR_CODE
  run_loop --dry-run --allow-migrations
  assert_has "bare = on" "$OUT" "allow-migrations=on"
  run_loop --dry-run --allow-migrations 0
  assert_has "0 = off" "$OUT" "allow-migrations=off"
  run_loop --dry-run --allow-migrations 1 --max-tasks 2
  assert_has "1 = on" "$OUT" "allow-migrations=on"
  assert_has "dry-run writes prompt only" "$OUT" "dry-run: prompt written, claude not called"
  assert_eq "no claude call in dry-run" "$(wc -c < "$CALLS")" 0
  assert_eq "no accounts-state in dry-run" "$([[ -f "$HUB/data/accounts-state.json" ]] && echo 1 || echo 0)" 0
}
s_branch_invariant() {
  begin branch-invariant; make_repo "none" READY_FOR_CODE
  ( cd "$REPO" && git checkout -q -b other )
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 1
  assert_has "stop" "$(state stop_reason)" "invariant broken: current branch 'other'"
}
s_no_hub() {
  begin no-hub-fallback; make_repo "none" READY_FOR_CODE
  queue exec_ok review_accept
  OUT="$( cd "$REPO" && HOME="$WORK/$SCENARIO/home" CLAUDE_BIN="$HERE/fake_claude.sh" GIT_BIN=git CLAUDE_HUB="$WORK/$SCENARIO/no-such-hub" HANDOFF_TOOL="$TOOL" FAKE_QUEUE="$QUEUE" FAKE_CALLS="$CALLS" bash .claude/handoff-loop.sh --max-tasks 1 2>&1 )"; RC=$?
  assert_eq "exit" "$RC" 0
  assert_has "one warning" "$OUT" "v2 account features are disabled"
  assert_eq "warning once" "$(grep -c 'v2 account features are disabled' <<<"$OUT")" 1
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_eq "state under ~/.claude" "$([[ -d "$WORK/$SCENARIO/home/.claude/handoff-loop/locks" ]] && echo 1 || echo 0)" 1
}
# ── v3 (C): claude pinning, state reset ──────────────────────────────────────────────────────────────────────
pin_run() {   # pin_run <home> <PATH> [loop args…] — CLAUDE_BIN unset: the script must find claude itself
  OUT="$( cd "$REPO" && env -u CLAUDE_BIN HOME="$1" PATH="$2" GIT_BIN=git CLAUDE_HUB="$HUB" HANDOFF_TOOL="$HUB/bin/handoff_tool.py" \
            FAKE_QUEUE="$QUEUE" FAKE_CALLS="$CALLS" bash .claude/handoff-loop.sh "${@:3}" 2>&1 )"
  RC=$?
}
s_v3_pin_missing() {
  begin v3-pin-no-claude-no-node; make_repo "none" READY_FOR_CODE
  local h="$WORK/$SCENARIO/home"; mkdir -p "$h"
  pin_run "$h" "/usr/bin:/bin" --dry-run
  assert_eq "exit" "$RC" 2
  assert_has "clear message" "$OUT" "claude not found — tried:"
  assert_has "tried ~/.local/bin" "$OUT" "$h/.local/bin/claude"
  assert_has "tried nvm" "$OUT" "$h/.nvm/versions/node/*/bin/claude"
  assert_eq "no state written" "$([[ -f "$REPO/.claude/logs/loop-state.json" ]] && echo 1 || echo 0)" 0
  begin v3-pin-claude-without-node; make_repo "none" READY_FOR_CODE
  h="$WORK/$SCENARIO/home"; mkdir -p "$h/.local/bin"; ln -s "$HERE/fake_claude.sh" "$h/.local/bin/claude"
  pin_run "$h" "/usr/bin:/bin" --dry-run
  assert_eq "exit" "$RC" 2
  assert_has "node message" "$OUT" "node not found on PATH after adding $h/.local/bin"
}
s_v3_pin_nvm_newest() {
  begin v3-pin-nvm-newest; make_repo "none" READY_FOR_CODE
  local h="$WORK/$SCENARIO/home" v
  for v in v9.9.0 v10.2.0; do
    mkdir -p "$h/.nvm/versions/node/$v/bin"; ln -s "$HERE/fake_claude.sh" "$h/.nvm/versions/node/$v/bin/claude"
    printf '#!/bin/sh\necho %s\n' "$v" > "$h/.nvm/versions/node/$v/bin/node"; chmod +x "$h/.nvm/versions/node/$v/bin/node"
  done
  pin_run "$h" "/usr/bin:/bin" --dry-run
  assert_eq "exit" "$RC" 0
  assert_has "absolute path logged" "$OUT" "claude: $HERE/fake_claude.sh (found as $h/.nvm/versions/node/v10.2.0/bin/claude) version=9.9.9 (fake claude)"
  assert_has "node of the same folder" "$OUT" "node: $h/.nvm/versions/node/v10.2.0/bin/node version=v10.2.0"
  assert_eq "state claude_bin" "$(state claude_bin)" "$HERE/fake_claude.sh"
  assert_eq "state node_version" "$(state node_version)" "v10.2.0"
  assert_has "dry-run prompt written" "$OUT" "dry-run: prompt written"
}
s_v3_state_reset() {
  begin v3-state-reset; make_repo "none" READY_FOR_CODE
  printf '{"run_id": "20200101-000000", "pid": 1, "phase": "stopped", "stop_reason": "old stop from an earlier run", "ended": "2020-01-01 00:00:00", "exit_code": 1, "foo": "stale"}\n' > "$REPO/.claude/logs/loop-state.json"
  local snap="$WORK/$SCENARIO/snap.json"
  queue exec_ok review_accept
  FAKE_SNAPSHOT_STATE="$snap" run_loop --max-tasks 1
  assert_eq "exit" "$RC" 0
  local s; s="$(python3 -I - "$snap" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
print(" ".join([f"run_old={d.get('run_id') == '20200101-000000'}", f"stop_null={'stop_reason' in d and d['stop_reason'] is None}",
                f"ended_null={'ended' in d and d['ended'] is None}", f"exit_null={'exit_code' in d and d['exit_code'] is None}",
                f"foo={'foo' in d}", f"started={bool(d.get('started'))}", f"claude={bool(d.get('claude_bin'))}"]))
PY
)"
  assert_eq "state at the first claude call" "$s" "run_old=False stop_null=True ended_null=True exit_null=True foo=False started=True claude=True"
  assert_has "final stop is this run's" "$(state stop_reason)" "max-tasks=1 reached"
}
s_v3_reset_keeps_interruption() {
  begin v3-reset-keeps-interruption; make_repo "none" READY_FOR_CODE
  local key; key="$(python3 -I "$TOOL" --repo "$REPO" --field task_key read)"
  python3 -I - "$REPO/.claude/logs/loop-state.json" "$key" <<'PY'
import json, sys
json.dump({"run_id": "20200101-000000", "stop_reason": "step 'exec' timed out", "ended": "x", "exit_code": 1, "interrupted": 1,
           "interrupted_step": "exec", "interrupted_task": sys.argv[2], "interrupted_phase": "run", "interrupted_run": "20200101-000000",
           "resume_count": 1}, open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False)
PY
  local snap="$WORK/$SCENARIO/snap.json"
  queue exec_ok review_accept
  FAKE_SNAPSHOT_STATE="$snap" run_loop --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "resume note used" "$(cat "$CALLS")" "prompt-has-resume-note: 1"
  assert_eq "stop_reason reset" "$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["stop_reason"])' "$snap")" "None"
  assert_eq "interruption carried" "$(python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["interrupted"], d["resume_count"])' "$snap")" "1 2"
}
# ── v3 (B): detached full regression, the guard, the prompts ─────────────────────────────────────────────────
reg_env() {   # reg_env → exports the fake regression environment of the current scenario
  export HANDOFF_REGRESSION_BASE="$WORK/$SCENARIO/public" HANDOFF_REGRESSION_POLL=1 HANDOFF_TASKLIST="$HERE/fake_tasklist.sh" \
         FAKE_ALIVE="$WORK/$SCENARIO/alive.txt" FAKE_REG_SECONDS="${FAKE_REG_SECONDS:-3}"
  mkdir -p "$HANDOFF_REGRESSION_BASE"; : > "$FAKE_ALIVE"
}
reg_unenv() { unset HANDOFF_REGRESSION_BASE HANDOFF_REGRESSION_POLL HANDOFF_TASKLIST FAKE_ALIVE FAKE_REG_SECONDS; }
s_v3_guard_wait_then_complete() {
  begin v3-guard-wait-then-one-completion; make_repo "none" READY_FOR_CODE; reg_env
  local snap="$WORK/$SCENARIO/waiting.json"
  ( for _ in $(seq 1 40); do grep -q '"waiting-regression"' "$REPO/.claude/logs/loop-state.json" 2>/dev/null && { cp "$REPO/.claude/logs/loop-state.json" "$snap"; break; }; sleep 0.25; done ) &
  queue exec_reg_bg exec_complete review_accept
  run_loop --max-tasks 1
  wait
  assert_eq "exit" "$RC" 0
  assert_has "waited" "$OUT" "regression (exec): the step ended while $HANDOFF_REGRESSION_BASE/r027t8-exec is running"
  assert_has "no round counted" "$OUT" "no round is counted"
  assert_has "completion prompt" "$(cat "$CALLS")" "prompt-has-regression-completion: 1"
  assert_eq "one completion only (2 exec calls)" "$(grep -c 'kind=exec' "$CALLS")" 2
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_has "rounds of the task = 1" "$(cat "$REPO"/.claude/logs/*_summary.md)" "| # HANDOFF — 027-x · المهمة 8: مهمة وهمية 8 | 1 |"
  assert_eq "phase seen" "$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["phase"])' "$snap" 2>/dev/null)" "waiting-regression"
  assert_eq "badge in state" "$(python3 -I -c 'import json,sys; b=json.load(open(sys.argv[1]))["regression"]; print(b["role"], b["done_commands"], b["pid"] > 0)' "$snap" 2>/dev/null)" "exec 1 True"
  assert_eq "regression cleared afterwards" "$(state regression)" ""
  reg_unenv
}
s_v3_guard_review_side() {
  begin v3-guard-review-side; make_repo "none" READY_FOR_CODE; reg_env
  queue exec_ok review_reg_bg review_accept
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "waited for the reviewer's run" "$OUT" "regression (review): the step ended while"
  assert_eq "review calls (step + completion)" "$(grep -c 'kind=review' "$CALLS")" 2
  assert_eq "tasks_done" "$(state tasks_done)" 1
  reg_unenv
}
s_v3_guard_died() {
  begin v3-guard-died-without-done; make_repo "none" READY_FOR_CODE; reg_env
  queue exec_reg_dies
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 1
  assert_has "stop" "$(state stop_reason)" "ended without DONE"
  assert_has "err tail last line" "$OUT" "    | err line 50"
  assert_has "err tail 40th from the end" "$OUT" "    | err line 11"
  assert_not_has "only 40 lines" "$OUT" "    | err line 10"
  assert_eq "no completion session" "$(grep -c 'kind=exec' "$CALLS")" 1
  reg_unenv
}
s_v3_guard_stop_loop() {
  begin v3-guard-stop-loop-while-waiting; make_repo "none" READY_FOR_CODE; reg_env
  ( sleep 4; touch "$REPO/.claude/STOP_LOOP" ) &
  queue exec_reg_forever
  run_loop --max-tasks 1
  wait
  assert_eq "exit (clean)" "$RC" 0
  assert_has "stop" "$(state stop_reason)" "while waiting for the full regression (exec)"
  assert_has "nothing killed" "$(state stop_reason)" "nothing was killed"
  assert_eq "process still alive (not killed)" "$(wc -l < "$FAKE_ALIVE")" 1
  assert_eq "no completion session" "$(grep -c 'kind=exec' "$CALLS")" 1
  reg_unenv
}
s_v3_guard_repeat() {
  begin v3-guard-same-state-again; make_repo "none" READY_FOR_CODE; reg_env
  queue exec_reg_bg exec_reg_forever
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 1
  assert_has "owner after one completion" "$(state stop_reason)" "ended again while its full regression"
  assert_eq "exactly one completion" "$(grep -c 'prompt-has-regression-completion' "$CALLS")" 1
  reg_unenv
}
s_v3_dry_run_prompts() {
  begin v3-dry-run-prompts; make_repo "none" READY_FOR_CODE
  run_loop --dry-run --step-timeout-min 100
  assert_eq "exit" "$RC" 0
  local p; p="$(cat "$REPO"/.claude/logs/*_exec.log)"
  assert_has "exec: launch rule" "$p" "powershell.exe Start-Process على run-baseline.ps1 -ToolsOff -OutDir C:\Users\Public\r027t8-exec"
  assert_has "exec: register" "$p" "regression-register --role exec --outdir 'C:\Users\Public\r027t8-exec'"
  assert_has "exec: PassThru" "$p" "-WindowStyle Hidden -PassThru; \$p.Id"
  assert_has "exec: wait rule" "$p" "ممنوع إنهاء دورك أو الخروج ما دام انحدار أطلقته"
  assert_has "exec: WAIT_CAP" "$p" "سقف الانتظار 80 دقيقة"
  assert_has "exec: tick rule" "$p" "علِّم البند [x] في tasks.md فور إنهائه"
  assert_not_has "exec: no reuse rule" "$p" "regression-check"
  begin v3-dry-run-review-prompt; make_repo "none" READY_FOR_REVIEW
  run_loop --dry-run --step-timeout-min 100
  assert_eq "exit" "$RC" 0
  p="$(cat "$REPO"/.claude/logs/*_review.log)"
  assert_has "review: own folder" "$p" "C:\Users\Public\r027t8-review"
  assert_has "review: reuse check" "$p" "regression-check --role review"
  assert_has "review: never -exec" "$p" "لا تعتمد أبداً نتائج مجلد -exec"
  assert_has "review: WAIT_CAP" "$p" "سقف الانتظار 80 دقيقة"
  assert_has "review: register" "$p" "regression-register --role review"
}
s_v3_server() {
  begin v3-server-in-process
  OUT="$(cd "$HERE/.." && .venv/bin/python -W ignore -m unittest tests.test_server_v3 2>&1)"; RC=$?
  assert_eq "server unittest exit" "$RC" 0
  [[ $RC -eq 0 ]] || say "$OUT" | tail -30
}
s_v3_python() {
  begin v3-python-unit-tests
  OUT="$(cd "$HERE/.." && HANDOFF_TOOL="$TOOL" python3 -m unittest tests.test_tool_v3 2>&1)"; RC=$?
  assert_eq "unittest exit" "$RC" 0
  assert_has "unittest summary" "$OUT" "OK"
  [[ $RC -eq 0 ]] || say "$OUT" | tail -30
}
s_nawa_python() {
  begin nawa-providers-and-chat
  local m
  for m in test_providers test_chat test_agent test_think_split test_speckit test_ui test_e2e test_context test_loop test_compaction test_mcp test_sync test_workspace test_terminal; do
    OUT="$(cd "$HERE/.." && .venv/bin/python -W ignore -m unittest "tests.$m" 2>&1)"; RC=$?
    assert_eq "$m exit" "$RC" 0
    [[ $RC -eq 0 ]] || say "$OUT" | tail -30
  done
}
s_selftest() {
  begin tool-selftest
  OUT="$(python3 -I "$TOOL" selftest 2>&1)"; RC=$?
  assert_eq "selftest exit" "$RC" 0
  assert_has "next-status 5 cases + ids" "$OUT" '"failed": []'
}

# ── v3.1: owner delegation (run with: run_tests.sh --v31) ────────────────────────────────────────────────────
dsha() { [[ -f "$1" ]] && sha256sum "$1" | cut -c1-64 || echo missing; }
drec() {   # drec <id> <field> → the field of the last decisions.jsonl record with that id
  python3 -I - "$REPO/.claude/logs/decisions.jsonl" "$1" "$2" <<'PY'
import json, sys
v = "<none>"
try:
    for raw in open(sys.argv[1], encoding="utf-8"):
        if not raw.strip(): continue
        d = json.loads(raw)
        if d.get("id") == sys.argv[2]:
            x = d.get(sys.argv[3]); v = "null" if x is None else (str(x).lower() if isinstance(x, bool) else str(x))
except FileNotFoundError: pass
print(v)
PY
}
dlines() { [[ -f "$REPO/.claude/logs/decisions.jsonl" ]] && wc -l < "$REPO/.claude/logs/decisions.jsonl" || echo 0; }
core_text() {   # put a core/ path into the fake decision text
  python3 - "$REPO/HANDOFF.md" <<'PY'
import sys
p=sys.argv[1]; b=open(p,"rb").read(); b=b.replace("تأكيد عدّ الأدوات".encode(), "نقل البطاقة إلى `ai_actions/core/cards.py`".encode()); open(p,"wb").write(b)
PY
}
snapm() { python3 -I "$TOOL" --repo "$REPO" --handoff "$1" --field "$3" markers --section "$2"; }
task_key() { python3 -I "$TOOL" --repo "$REPO" --field task_key read; }

s_v31_t2_no_delegation_warning() {
  begin v31-T2-no-delegation-warning; make_repo "none" READY_FOR_CODE "E-8.1"
  queue exec_ok review_accept
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "warning only" "$OUT" "WARNING: STATUS is READY_FOR_CODE but an OWNER-DECISION is still open"
  assert_eq "old behaviour: the implementer ran" "$(grep -c 'kind=exec' "$CALLS")" 1
  assert_has "old behaviour: v3 stop at the review step" "$(state stop_reason)" "auto-decide is off"
  assert_eq "no delegate call" "$(grep -c 'kind=delegate' "$CALLS")" 0
  assert_eq "state delegate_owner" "$(state delegate_owner)" 0
  assert_not_has "no red lines in prompts" "$(cat "$CALLS")" "prompt-has-red-lines"
}
s_v31_t3_opus_approve() {
  begin v31-T3-opus-approve; make_repo "none" READY_FOR_REVIEW "E-8.1"
  queue dlg1_approve exec_ok review_accept
  FAKE_HANDOFF_SNAPS="$WORK/$SCENARIO/snaps" run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_has "auto-decide forced" "$OUT" "auto-decide forced to all"
  assert_has "start line" "$OUT" "start: v3.1 run="
  assert_eq "state delegate_source" "$(state delegate_source)" flag
  assert_has "opus at level 1" "$(cat "$CALLS")" "kind=delegate1	action=dlg1_approve	model=opus"
  assert_has "read-only session" "$(cat "$CALLS")" "--permission-mode dontAsk --allowedTools Read Grep Glob"
  assert_has "red lines in prompts" "$(cat "$CALLS")" "prompt-has-red-lines: 1"
  assert_eq "by" "$(drec E-8.1 by)" AUTO-OPUS
  assert_eq "level" "$(drec E-8.1 level)" 1
  assert_eq "delegated" "$(drec E-8.1 delegated)" true
  assert_eq "escalated_from" "$(drec E-8.1 escalated_from)" null
  local snap; snap="$(ls "$WORK/$SCENARIO/snaps/"*_exec.md | head -n 1)"
  assert_has "AUTO-DECIDED-OPUS line" "$(cat "$snap")" "AUTO-DECIDED-OPUS: E-8.1"
  assert_eq "no open decision at the exec step" "$(snapm "$snap" 4 owner_decision)" 0
  assert_has "attribution" "$(cat "$snap")" "اعتُمد بتفويض المالك (AUTO-OPUS E-8.1)"
  assert_has "summary columns" "$(cat "$REPO"/.claude/logs/*_summary.md)" "| المفوَّض | المستوى |"
  assert_eq "task_auto_decisions" "$(state task_auto_decisions)" 0
}
s_v31_t4_escalate_to_fable() {
  begin v31-T4-opus-escalates-fable-approves; make_repo "none" READY_FOR_REVIEW "E-8.1"
  queue dlg1_escalate dlg2_approve exec_ok review_accept
  run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "escalation logged" "$OUT" "escalation: E-8.1 opus → fable (ESCALATE"
  assert_has "fable probed" "$(cat "$CALLS")" "probe	model=claude-fable-5-2"
  assert_has "fable at level 2" "$(cat "$CALLS")" "kind=delegate2	action=dlg2_approve	model=claude-fable-5-2"
  assert_has "opus answer passed to fable" "$(cat "$CALLS")" "prompt-has-opus-answer: 1"
  assert_eq "by" "$(drec E-8.1 by)" AUTO-FABLE
  assert_eq "level" "$(drec E-8.1 level)" 2
  assert_eq "escalated_from" "$(drec E-8.1 escalated_from)" opus
  assert_eq "one decision counted" "$(state auto_decisions)" 1
  assert_eq "one record" "$(dlines)" 1
  assert_has "review-later section" "$(cat "$REPO"/.claude/logs/*_summary.md)" "قرارات مفوَّضة تنتظر مراجعتك اللاحقة"
  assert_has "sensitive listed" "$(cat "$REPO"/.claude/logs/*_summary.md)" "\`E-8.1\` (AUTO-FABLE، المستوى 2، حساس)"
}
s_v31_t5_core_starts_at_fable() {
  begin v31-T5-core-path-starts-at-fable; make_repo "none" READY_FOR_REVIEW "E-8.1"; core_text
  queue dlg2_approve exec_ok review_accept
  run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_eq "zero opus delegate calls" "$(grep -c 'kind=delegate1' "$CALLS")" 0
  assert_eq "one fable call" "$(grep -c 'kind=delegate2' "$CALLS")" 1
  assert_has "start level 2" "$OUT" "start level 2, floor critical"
  assert_eq "by" "$(drec E-8.1 by)" AUTO-FABLE
  assert_eq "escalated_from" "$(drec E-8.1 escalated_from)" null
}
s_v31_t6_blocked_with_id() {
  begin v31-T6-blocked-with-decision-id; make_repo "none" READY_FOR_CODE
  queue exec_blocked_decision dlg1_approve exec_ok review_accept
  FAKE_HANDOFF_SNAPS="$WORK/$SCENARIO/snaps" run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_eq "tasks_done" "$(state tasks_done)" 1
  local snap="$WORK/$SCENARIO/snaps/003_exec.md"
  assert_eq "no open BLOCKED" "$(snapm "$snap" 3 blocked)" 0
  assert_eq "no open OWNER-DECISION" "$(snapm "$snap" 3 owner_decision)" 0
  assert_eq "resolved blocked seen" "$(snapm "$snap" 3 resolved_blocked)" 1
  assert_eq "STATUS at the next exec" "$(python3 -I "$TOOL" --repo "$REPO" --handoff "$snap" --field status read)" READY_FOR_CODE
  assert_has "closed BLOCKED line" "$(cat "$snap")" "AUTO-DECIDED-OPUS (BLOCKED): X-8.1: الاختبار الأحمر"
  assert_has "decision note in the next exec prompt" "$(cat "$CALLS")" "prompt-has-decision-note: 1"
  assert_has "attempts not raised" "$(cat "$REPO"/.claude/logs/*_summary.md)" "| # HANDOFF — 027-x · المهمة 8: مهمة وهمية 8 | 1 |"
  assert_eq "marker" "$(drec X-8.1 marker)" BLOCKED
  assert_eq "section" "$(drec X-8.1 section)" 3
}
s_v31_t7_two_decisions() {
  begin v31-T7-two-open-decisions; make_repo "none" READY_FOR_REVIEW "E-8.1"
  python3 - "$REPO/HANDOFF.md" <<'PY'
import sys
p=sys.argv[1]; b=open(p,"rb").read().decode()
b=b.replace("## 5. السجل", "**OWNER-DECISION: E-8.2 — سؤال ثانٍ عن ملف `src/base.py`؟**\r\nنص.\r\n\r\n## 5. السجل")
open(p,"wb").write(b.encode())
PY
  queue dlg1_approve dlg1_approve exec_ok review_accept
  FAKE_HANDOFF_SNAPS="$WORK/$SCENARIO/snaps" run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  local s2="$WORK/$SCENARIO/snaps/002_delegate1.md"
  assert_eq "STATUS held after the first" "$(python3 -I "$TOOL" --repo "$REPO" --handoff "$s2" --field status read)" READY_FOR_REVIEW
  assert_eq "first closed, second open" "$(snapm "$s2" 4 decision_ids)" '["E-8.2"]'
  assert_eq "status_held recorded" "$(drec E-8.1 status_held)" true
  assert_eq "second changes STATUS" "$(drec E-8.2 next_status)" READY_FOR_CODE
  assert_eq "tasks_done" "$(state tasks_done)" 1
}
s_v31_t8_cap() {
  begin v31-T8-task-cap; make_repo "none" READY_FOR_REVIEW "E-8.1"
  local key k; key="$(task_key)"
  for k in 1 2 3; do printf '{"spec": "027-x", "id": "Z-8.%s", "key": "027-x:Z-8.%s", "by": "AUTO-OPUS", "model_tag": "OPUS", "task_key": "%s"}\n' "$k" "$k" "$key" >> "$REPO/.claude/logs/decisions.jsonl"; done
  local h0; h0="$(dsha "$REPO/HANDOFF.md")"
  run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "cap stop" "$(state stop_reason)" "delegation cap 3 reached for this task; OWNER-DECISION E-8.1 waits for the owner"
  assert_eq "HANDOFF.md unchanged" "$(dsha "$REPO/HANDOFF.md")" "$h0"
  assert_eq "no delegate call" "$(grep -c 'kind=delegate' "$CALLS")" 0
  printf '{"spec": "027-x", "id": "Z-8.9", "key": "027-x:Z-8.9", "by": "owner", "model_tag": "OWNER", "task_key": "%s"}\n' "$key" >> "$REPO/.claude/logs/decisions.jsonl"
  queue dlg1_approve exec_ok review_accept
  run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit after the owner's line" "$RC" 0
  assert_eq "fourth decided" "$(drec E-8.1 by)" AUTO-OPUS
}
s_v31_t9_red_lines() {
  begin v31-T9-red-line-opus-then-missing-fable; make_repo "none" READY_FOR_REVIEW "E-8.1"
  queue dlg1_redline dlg2_no_redlines
  run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "opus red line ⇒ escalation" "$OUT" "red_lines.sharwa_db is not false"
  assert_has "escalated" "$OUT" "escalation: E-8.1 opus → fable"
  assert_has "fable without red_lines ⇒ owner" "$(state stop_reason)" "red_lines missing"
  assert_eq "nothing applied" "$(hstatus)" READY_FOR_REVIEW
  assert_eq "no record" "$(dlines)" 0
  begin v31-T9-red-line-fable; make_repo "none" READY_FOR_REVIEW "E-8.1"; core_text
  queue dlg2_redline
  run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "fable red line ⇒ owner" "$(state stop_reason)" "red_lines.sharwa_db is not false"
  assert_has "goes to the owner" "$(state stop_reason)" "goes to the owner, nothing applied"
  assert_eq "no record" "$(dlines)" 0
}
s_v31_t10_fable_escalates() {
  begin v31-T10-fable-escalate-to-owner; make_repo "none" READY_FOR_REVIEW "E-8.1"; core_text
  local h0; h0="$(dsha "$REPO/HANDOFF.md")"
  queue dlg2_escalate_owner
  run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "stop" "$(state stop_reason)" "verdict for E-8.1 is ESCALATE_TO_OWNER"
  assert_eq "HANDOFF.md unchanged" "$(dsha "$REPO/HANDOFF.md")" "$h0"
  assert_eq "no record" "$(dlines)" 0
}
s_v31_t11_base_rule() {
  begin v31-T11-base-rule-with-after-tag; make_repo "none" READY_FOR_CODE
  ( cd "$REPO" && printf 'p\n' > src/prev.py && git add src/prev.py && git commit -q -m "chore(rp): accept 027 task 7" && git tag -a rp/027-07-prev-after -m after )
  local newb; newb="$(cd "$REPO" && git rev-parse --short=8 HEAD)"
  queue exec_ok review_accept
  FAKE_HANDOFF_SNAPS="$WORK/$SCENARIO/snaps" run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  local snap="$WORK/$SCENARIO/snaps/001_exec.md"
  assert_eq "header base updated" "$(python3 -I "$TOOL" --repo "$REPO" --handoff "$snap" --field base read)" "$newb"
  assert_has "AUTO-RULE row" "$(cat "$snap")" "| AUTO-RULE | القاعدة \`$BASE\` ⇒ \`$newb\`"
  assert_eq "record" "$(drec BASE-8.1 by)" AUTO-RULE
  assert_eq "record model" "$(drec BASE-8.1 model)" null
  assert_eq "not counted" "$(state auto_decisions)" 0
  assert_eq "no model call for the rule" "$(grep -c 'kind=delegate' "$CALLS")" 0
  begin v31-T11-no-after-tag-no-change; make_repo "none" READY_FOR_CODE
  ( cd "$REPO" && printf 'p\n' > src/prev.py && git add src/prev.py && git commit -q -m "other work" )
  queue exec_ok review_accept
  FAKE_HANDOFF_SNAPS="$WORK/$SCENARIO/snaps" run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_eq "base unchanged" "$(python3 -I "$TOOL" --repo "$REPO" --handoff "$WORK/$SCENARIO/snaps/001_exec.md" --field base read)" "$BASE"
  assert_eq "no AUTO-RULE record" "$(drec BASE-8.1 by)" "<none>"
}
s_v31_t12_blocked_without_id() {
  begin v31-T12-blocked-without-id; make_repo "none" READY_FOR_CODE
  queue exec_blocked dlg1_approve exec_ok review_accept
  FAKE_HANDOFF_SNAPS="$WORK/$SCENARIO/snaps" run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "generated id" "$OUT" "generated id AB-8.1"
  local snap="$WORK/$SCENARIO/snaps/003_exec.md"
  assert_has "BLOCKED closed with the id" "$(cat "$snap")" "AUTO-DECIDED-OPUS (BLOCKED): AB-8.1: الاختبار الأحمر لا يمر."
  assert_eq "no open BLOCKED" "$(snapm "$snap" 3 blocked)" 0
  assert_eq "record" "$(drec AB-8.1 marker)" BLOCKED
  assert_eq "tasks_done" "$(state tasks_done)" 1
}
s_v31_t13_dry_run() {
  begin v31-T13-dry-run-delegate; make_repo "none" READY_FOR_REVIEW "E-8.1"
  printf '{"spec": "027-x", "id": "OLD-1", "key": "027-x:OLD-1"}\n' > "$REPO/.claude/logs/decisions.jsonl"
  local h0 d0; h0="$(dsha "$REPO/HANDOFF.md")"; d0="$(dsha "$REPO/.claude/logs/decisions.jsonl")"
  run_loop --dry-run --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "would decide" "$OUT" "dry-run: would decide E-8.1 at level 1 with opus"
  assert_eq "HANDOFF.md unchanged" "$(dsha "$REPO/HANDOFF.md")" "$h0"
  assert_eq "decisions.jsonl unchanged" "$(dsha "$REPO/.claude/logs/decisions.jsonl")" "$d0"
  assert_eq "no call" "$(wc -c < "$CALLS")" 0
  core_text; h0="$(dsha "$REPO/HANDOFF.md")"
  run_loop --dry-run --delegate-owner
  assert_eq "exit (core)" "$RC" 0
  assert_has "would decide at level 2" "$OUT" "dry-run: would decide E-8.1 at level 2 with claude-fable-5-2"
  assert_eq "HANDOFF.md unchanged (core)" "$(dsha "$REPO/HANDOFF.md")" "$h0"
  assert_eq "no call (core)" "$(wc -c < "$CALLS")" 0
}
s_v31_t14_key_file() {
  begin v31-T14-key-file-appears; make_repo "none" READY_FOR_CODE
  queue exec_ok
  FAKE_CREATE_ON_CALL="$REPO/.claude/DELEGATE_OWNER" run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 1
  assert_has "stop" "$(state stop_reason)" ".claude/DELEGATE_OWNER appeared during the run"
  assert_has "excluded from git" "$(cat "$REPO/.git/info/exclude")" "/.claude/DELEGATE_OWNER"
  begin v31-T14-key-file-source; make_repo "none" READY_FOR_CODE
  : > "$REPO/.claude/DELEGATE_OWNER"
  run_loop --dry-run
  assert_eq "exit" "$RC" 0
  assert_eq "source file" "$(state delegate_source)" file
  assert_eq "delegate_owner" "$(state delegate_owner)" 1
  assert_has "start line source" "$OUT" "delegate-owner=1 source=file"
  rm -f "$REPO/.claude/DELEGATE_OWNER"
  DELEGATE_OWNER=1 run_loop --dry-run
  assert_eq "source env" "$(state delegate_source)" env
}
s_v31_python() {
  begin v31-python-unit-tests
  OUT="$(cd "$HERE/.." && HANDOFF_TOOL="$TOOL" python3 -W ignore -m unittest tests.test_tool_v31 2>&1)"; RC=$?
  assert_eq "unittest exit" "$RC" 0
  assert_has "unittest summary" "$OUT" "OK"
  [[ $RC -eq 0 ]] || say "$OUT" | tail -30
}
# ── probe_model: neutral cwd, PROBE_TIMEOUT_SEC, reasons, evidence (run with: run_tests.sh --probe) ─────────────
crit_text() {   # an OWNER-DECISION text that the v3 arbiter classifies critical
  python3 - "$REPO/HANDOFF.md" <<'PY2'
import sys
p=sys.argv[1]; b=open(p,"rb").read(); b=b.replace("تأكيد عدّ الأدوات".encode(), "صلاحيات المصادقة في tenant schema".encode()); open(p,"wb").write(b)
PY2
}
pseq() { PSEQ="$WORK/$SCENARIO/probe-seq.txt"; printf '%s\n' "$@" > "$PSEQ"; }
pev() { printf '%s' "$REPO/.claude/logs/$(state run_id)_probe_$1_claude-fable-5-2"; }
s_probe_timeout_then_ok() {
  begin probe-timeout-then-ok; make_repo "none" READY_FOR_REVIEW "E-8.1"; core_text
  queue dlg2_approve exec_ok review_accept; pseq timeout ok
  FAKE_PROBE_SEQ="$PSEQ" FAKE_PROBE_SLEEP=8 run_loop --max-tasks 1 --delegate-owner --probe-timeout-sec 2
  assert_eq "exit" "$RC" 0
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_has "reason logged" "$OUT" "probe failed: account=acc-a model=claude-fable-5-2 reason=timeout rc=124"
  assert_has "one more try" "$OUT" "probe timed out on account acc-a — one more try"
  assert_eq "two probes" "$(grep -c 'probe-action:' "$CALLS")" 2
  assert_has "neutral cwd" "$(cat "$CALLS")" "cwd=$HUB/data/probe-cwd"
  assert_not_has "never the repo cwd" "$(grep 'probe	' "$CALLS")" "cwd=$REPO"
  assert_eq "evidence json kept" "$([[ -f "$(pev acc-a).json" ]] && echo 1 || echo 0)" 1
  assert_has "evidence err kept" "$(cat "$(pev acc-a).err")" "probe hangs"
  assert_has "stderr tail in log" "$OUT" "probe stderr| fake claude: probe hangs"
  assert_eq "no temp probe file left" "$(ls -a "$REPO/.claude/logs" | grep -c '^\.probe_')" 0
  assert_has "fable ran" "$(cat "$CALLS")" "kind=delegate2	action=dlg2_approve	model=claude-fable-5-2"
  begin probe-timeout-twice; make_repo "none" READY_FOR_REVIEW "E-8.1"; core_text
  queue dlg2_approve; pseq timeout timeout
  FAKE_PROBE_SEQ="$PSEQ" FAKE_PROBE_SLEEP=8 run_loop --max-tasks 1 --delegate-owner --probe-timeout-sec 2
  assert_eq "exit" "$RC" 1
  assert_has "stop reason" "$(state stop_reason)" "probe timed out twice (2s each) on account acc-a"
  assert_has "stop names reason" "$(state stop_reason)" "reason=timeout"
  assert_has "stop names evidence" "$(state stop_reason)" "evidence .claude/logs/$(state run_id)_probe_acc-a_claude-fable-5-2.err"
  assert_eq "exactly two probes" "$(grep -c 'probe-action:' "$CALLS")" 2
  assert_eq "fable not called" "$(grep -c 'kind=delegate2' "$CALLS")" 0
}
s_probe_limit_then_available() {
  begin probe-limit-then-available; make_repo "none" READY_FOR_REVIEW "E-8.1"; core_text
  queue dlg2_approve exec_ok review_accept; pseq limit ok
  FAKE_PROBE_SEQ="$PSEQ" run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_has "reason logged" "$OUT" "reason=limit"
  assert_has "cooldown" "$OUT" "cooldown: account=acc-a model=claude-fable-5-2"
  assert_has "available again" "$OUT" "account acc-b is available again for model=claude-fable-5-2"
  assert_has "re-probed on acc-b" "$(grep 'probe	' "$CALLS" | tail -n 1)" "config=$WORK/$SCENARIO/cfg-b"
  assert_has "acc-b checked" "$OUT" "critical model check: claude-fable-5-2 → claude-fable-5-2 on account acc-b"
  assert_eq "limit_hits" "$(state limit_hits)" 1
  assert_has "evidence err kept" "$(cat "$(pev acc-a).err")" "probe stderr line"
  assert_not_has "no stop for the limit" "$OUT" "does not answer"
}
s_probe_error() {
  begin probe-error-delegate; make_repo "none" READY_FOR_REVIEW "E-8.1"; core_text
  queue dlg2_approve; pseq error
  FAKE_PROBE_SEQ="$PSEQ" run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 1
  assert_has "stop reason" "$(state stop_reason)" "critical model claude-fable-5-2 does not answer on account acc-a (reason=error, evidence .claude/logs/$(state run_id)_probe_acc-a_claude-fable-5-2.err)"
  assert_eq "one probe, no retry" "$(grep -c 'probe-action:' "$CALLS")" 1
  assert_has "evidence err" "$(cat "$(pev acc-a).err")" "API Error: 500 internal"
  assert_has "last stderr line in log" "$OUT" "probe stderr| API Error: 500 internal"
  assert_has "5th-from-last line in log" "$OUT" "probe stderr| fake claude: line 4"
  assert_not_has "only the last 5 lines" "$OUT" "probe stderr| fake claude: line 3"
  assert_eq "fable not called" "$(grep -c 'kind=delegate2' "$CALLS")" 0
  begin probe-error-arbiter; make_repo "none" READY_FOR_REVIEW "E-8.1"; crit_text
  queue arb_lowclass; pseq error
  FAKE_PROBE_SEQ="$PSEQ" run_loop --max-tasks 1 --auto-decide all
  assert_eq "exit" "$RC" 1
  assert_has "stop reason (arbiter site)" "$(state stop_reason)" "(reason=error, evidence .claude/logs/"
  assert_eq "arbiter not called" "$(grep -c 'kind=arbiter' "$CALLS")" 0
  begin probe-no-model-arbiter; make_repo "none" READY_FOR_REVIEW "E-8.1"; crit_text
  queue arb_lowclass; pseq nomodel
  FAKE_PROBE_SEQ="$PSEQ" run_loop --max-tasks 1 --auto-decide all
  assert_eq "exit" "$RC" 1
  assert_has "stop reason no-model" "$(state stop_reason)" "(reason=no-model, evidence"
  begin probe-arbiter-limit-then-available; make_repo "none" READY_FOR_REVIEW "E-8.1"; crit_text
  queue arb_lowclass; pseq limit ok
  FAKE_PROBE_SEQ="$PSEQ" run_loop --max-tasks 1 --auto-decide all
  assert_has "arbiter ran on acc-b after the limit" "$(cat "$CALLS")" "kind=arbiter	action=arb_lowclass	model=claude-fable-5-2	format=stream-json	config=$WORK/$SCENARIO/cfg-b"
  assert_has "then the v3 floor check as before" "$(state stop_reason)" "lowered the classification"
}
s_probe_flag_validation() {
  begin probe-flag-validation; make_repo "none" READY_FOR_CODE
  run_loop --dry-run --probe-timeout-sec 0
  assert_eq "exit 0 rejected" "$RC" 2
  assert_has "message" "$OUT" "--probe-timeout-sec must be a positive integer"
  PROBE_TIMEOUT_SEC=abc run_loop --dry-run
  assert_eq "env abc rejected" "$RC" 2
}
# ── v3.2: delegated STOP-POINTs and the live-call budget (run with: run_tests.sh --v32) ──────────────────────────
s3_write() {   # s3_write <python-literal body lines…> — replace HANDOFF.md section 3 of the scenario repo (CRLF kept)
  HANDOFF_TOOL="$TOOL" python3 - "$REPO/HANDOFF.md" "$@" <<'PY'
import os, sys
sys.path.insert(0, os.path.dirname(os.environ["HANDOFF_TOOL"]))
from handoff_tool import Doc
d = Doc(sys.argv[1]); s, e = d.section_bounds(3)
d.lines[s:e] = ["", *sys.argv[2:], ""]; d.write()
PY
}
budget_s3() {   # §3 as in the real task 16: P-2 decided by the owner, the budget decision E-8.1 still open
  s3_write "OWNER-DECIDED (STOP-POINT): P-2 (T121) — عُرض سقف النداءات الحية. **لم يُرسل أي نداء.**" "" \
    "> **OWNER-DECIDED: P-2** — قرار المالك (عبر Claude Hub، 2026-11-28 11:31). نص المالك حرفياً:" "> أكمل." "" \
    "OWNER-DECISION: E-8.1 — اعتماد عدد النداءات الحية وميزانيتها للخطوة الثانية على النموذج \`deepseek-flash\`." "" \
    "- **(أ)** سقف **329 نداء**: تشغيلة واحدة." "- **(ب)** سقف **534 نداء**: مع إعادة واحدة." "- **التوصية: (ب)**." "" \
    "### خرج \`--plan-only\` كاملاً" "" "لم يُرسل أي نداء."
}
decided_s3() {   # §3 after the owner decided both P-2 and E-8.1 (no open marker)
  s3_write "OWNER-DECIDED (STOP-POINT): P-2 (T121) — عُرض سقف النداءات الحية." "" \
    "OWNER-DECIDED: E-8.1 — اعتماد عدد النداءات الحية." "" "> **OWNER-DECIDED: E-8.1** — قرار المالك. نص المالك حرفياً:" "> أعتمد (ب)."
}
fable_calls() { grep -c 'kind=delegate2' "$CALLS"; }
opus_calls() { grep -c 'kind=delegate1' "$CALLS"; }
rec_lines() { [[ -f "$REPO/.claude/logs/decisions.jsonl" ]] && wc -l < "$REPO/.claude/logs/decisions.jsonl" || echo 0; }

s_v32_tool_unit() {
  begin v32-T2-T3-tool-unit-tests
  OUT="$(cd "$HERE/.." && HANDOFF_TOOL="$TOOL" python3 -W ignore -m unittest tests.test_tool_v32 2>&1)"; RC=$?
  assert_eq "unittest exit" "$RC" 0
  assert_has "unittest summary" "$OUT" "OK"
  [[ $RC -eq 0 ]] || say "$OUT" | tail -40
}
s_v32_t4_budget_534() {
  begin v32-T4-budget-fable-534; make_repo "none" READY_FOR_CODE; budget_s3
  queue dlg2_budget_534 exec_ok review_accept
  FAKE_HANDOFF_SNAPS="$WORK/$SCENARIO/snaps" run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_eq "zero opus calls" "$(opus_calls)" 0
  assert_eq "one fable call" "$(fable_calls)" 1
  assert_has "budget prompt" "$(cat "$CALLS")" "prompt-has-budget: 1"
  assert_has "available in the prompt" "$(cat "$CALLS")" "prompt-budget-available: 600"
  assert_has "log names the budget" "$OUT" "live calls 534 of cap 600, used before 0"
  local snap="$WORK/$SCENARIO/snaps/002_exec.md"
  assert_has "closed line" "$(cat "$snap")" "AUTO-DECIDED-FABLE: E-8.1 — اعتماد عدد النداءات الحية"
  assert_has "approved count line" "$(cat "$snap")" "**النداءات الحية المعتمدة:** 534 — سقف المهمة 600"
  assert_eq "STATUS at the exec step" "$(python3 -I "$TOOL" --repo "$REPO" --handoff "$snap" --field status read)" READY_FOR_CODE
  assert_eq "no open marker" "$(snapm "$snap" 3 owner_decision)" 0
  assert_eq "by" "$(drec E-8.1 by)" AUTO-FABLE
  assert_eq "budget" "$(drec E-8.1 budget)" true
  assert_eq "live_calls_approved" "$(drec E-8.1 live_calls_approved)" 534
  assert_eq "live_call_cap" "$(drec E-8.1 live_call_cap)" 600
  assert_eq "budget_used_before" "$(drec E-8.1 budget_used_before)" 0
  assert_eq "state live_call_cap" "$(state live_call_cap)" 600
  assert_has "start line" "$OUT" "live-call-cap=600"
  assert_has "T9: decision note at the next exec" "$(cat "$CALLS")" "prompt-has-decision-note: 1"
  assert_has "T9: -before tag note" "$(cat "$CALLS")" "prompt-has-before-tag-note: 1"
}
s_v32_t5_budget_refused() {
  local act want
  for act in 700 nocount notext; do
    begin "v32-T5-budget-refused-$act"; make_repo "none" READY_FOR_CODE; budget_s3
    local h0; h0="$(dsha "$REPO/HANDOFF.md")"
    queue "dlg2_budget_$act"
    run_loop --max-tasks 1 --delegate-owner
    assert_eq "exit 0 (owner)" "$RC" 0
    case "$act" in
      700)     want="E-8.1: ميزانية 700 تتجاوز المتاح 600 من سقف 600 — للمالك" ;;
      nocount) want="without an integer live_calls_approved >= 0" ;;
      notext)  want="the approved count 534 is not written in decision_ar" ;;
    esac
    assert_has "stop reason" "$(state stop_reason)" "$want"
    assert_has "for the owner" "$(state stop_reason)" "للمالك"
    assert_eq "HANDOFF.md unchanged (sha256)" "$(dsha "$REPO/HANDOFF.md")" "$h0"
    assert_eq "no record" "$(rec_lines)" 0
    assert_eq "zero opus calls" "$(opus_calls)" 0
    assert_eq "no exec step" "$(grep -c 'kind=exec' "$CALLS")" 0
  done
}
s_v32_t6_second_budget() {
  begin v32-T6-second-budget-over-available; make_repo "none" READY_FOR_CODE; budget_s3
  local key; key="$(task_key)"
  printf '{"spec": "027-x", "id": "Z-8.9", "key": "027-x:Z-8.9", "by": "AUTO-FABLE", "model_tag": "FABLE", "task_key": "%s", "budget": true, "live_calls_approved": 534}\n' "$key" > "$REPO/.claude/logs/decisions.jsonl"
  local h0 d0; h0="$(dsha "$REPO/HANDOFF.md")"; d0="$(dsha "$REPO/.claude/logs/decisions.jsonl")"
  queue dlg2_budget_100
  run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "available 66 in the prompt" "$(cat "$CALLS")" "prompt-budget-available: 66"
  assert_has "stop reason" "$(state stop_reason)" "E-8.1: ميزانية 100 تتجاوز المتاح 66 من سقف 600 — للمالك"
  assert_eq "HANDOFF.md unchanged" "$(dsha "$REPO/HANDOFF.md")" "$h0"
  assert_eq "decisions.jsonl unchanged" "$(dsha "$REPO/.claude/logs/decisions.jsonl")" "$d0"
  begin v32-T6-cap-flag-raises-available; make_repo "none" READY_FOR_CODE; budget_s3
  key="$(task_key)"
  printf '{"spec": "027-x", "id": "Z-8.9", "key": "027-x:Z-8.9", "by": "AUTO-FABLE", "model_tag": "FABLE", "task_key": "%s", "budget": true, "live_calls_approved": 534}\n' "$key" > "$REPO/.claude/logs/decisions.jsonl"
  queue dlg2_budget_100 exec_ok review_accept
  run_loop --max-tasks 1 --delegate-owner --live-call-cap 700
  assert_eq "exit" "$RC" 0
  assert_eq "applied" "$(drec E-8.1 live_calls_approved)" 100
  assert_eq "cap recorded" "$(drec E-8.1 live_call_cap)" 700
  assert_eq "used before" "$(drec E-8.1 budget_used_before)" 534
  assert_eq "state cap" "$(state live_call_cap)" 700
  begin v32-T6-nothing-available; make_repo "none" READY_FOR_CODE; budget_s3
  key="$(task_key)"
  printf '{"spec": "027-x", "id": "Z-8.9", "key": "027-x:Z-8.9", "by": "AUTO-FABLE", "model_tag": "FABLE", "task_key": "%s", "budget": true, "live_calls_approved": 600}\n' "$key" > "$REPO/.claude/logs/decisions.jsonl"
  queue dlg2_budget_1
  run_loop --max-tasks 1 --delegate-owner
  assert_has "no call when nothing is available" "$(state stop_reason)" "لا متاح من سقف 600"
  assert_eq "zero calls" "$(grep -c 'kind=delegate' "$CALLS")" 0
  begin v32-T6-flag-validation; make_repo "none" READY_FOR_CODE
  run_loop --dry-run --live-call-cap 0
  assert_eq "cap 0 rejected" "$RC" 2
  assert_has "message" "$OUT" "--live-call-cap must be a positive integer"
}
s_v32_opus_live_calls_escalate() {
  begin v32-opus-live-calls-is-an-escalation; make_repo "none" READY_FOR_REVIEW "E-8.1"
  queue dlg1_livecalls dlg2_budget_50 exec_ok review_accept
  run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "treated as escalation" "$OUT" "level 1 answered with live calls (50) — treated as an escalation"
  assert_eq "by" "$(drec E-8.1 by)" AUTO-FABLE
  assert_eq "escalated_from" "$(drec E-8.1 escalated_from)" opus
  assert_eq "live calls" "$(drec E-8.1 live_calls_approved)" 50
  assert_has "fable got the budget prompt" "$(grep -A9 'kind=delegate2' "$CALLS")" "prompt-has-budget: 1"
}
s_v32_t7_stop_point() {
  begin v32-T7-stop-point-T100-generated-id; make_repo "none" READY_FOR_CODE
  queue exec_stop_point dlg2_approve exec_ok review_accept
  FAKE_HANDOFF_SNAPS="$WORK/$SCENARIO/snaps" run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_eq "zero opus calls (starts at Fable)" "$(opus_calls)" 0
  assert_has "generated id" "$OUT" "generated id SP-8.1"
  assert_has "stop-point prompt" "$(cat "$CALLS")" "prompt-has-stop-point: 1"
  local snap="$WORK/$SCENARIO/snaps/003_exec.md"
  assert_has "closed line" "$(cat "$snap")" "AUTO-DECIDED-FABLE (STOP-POINT): SP-8.1: T100 — نقطة توقف"
  assert_eq "no open STOP-POINT" "$(snapm "$snap" 3 stop_point)" 0
  assert_eq "resolved_section3" "$(snapm "$snap" 3 resolved_section3)" 1
  assert_eq "STATUS at the next exec" "$(python3 -I "$TOOL" --repo "$REPO" --handoff "$snap" --field status read)" READY_FOR_CODE
  assert_eq "marker" "$(drec SP-8.1 marker)" STOP-POINT
  assert_eq "section" "$(drec SP-8.1 section)" 3
  assert_has "T9: decision note" "$(cat "$CALLS")" "prompt-has-decision-note: 1"
  assert_has "attempts not raised" "$(cat "$REPO"/.claude/logs/*_summary.md)" "| # HANDOFF — 027-x · المهمة 8: مهمة وهمية 8 | 1 |"
  begin v32-T7-stop-point-with-companion-decision; make_repo "none" READY_FOR_CODE
  queue exec_stop_point dlg2_approve exec_ok review_accept
  FAKE_STOP_DECISION=E-8.3 FAKE_HANDOFF_SNAPS="$WORK/$SCENARIO/snaps" run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  snap="$WORK/$SCENARIO/snaps/003_exec.md"
  assert_has "stop line closed" "$(cat "$snap")" "AUTO-DECIDED-FABLE (STOP-POINT): E-8.3: T100"
  assert_has "companion closed" "$(cat "$snap")" "AUTO-DECIDED-FABLE: E-8.3 — هل نكمل"
  assert_eq "no open marker" "$(snapm "$snap" 3 owner_decision)$(snapm "$snap" 3 stop_point)" 00
  assert_eq "marker" "$(drec E-8.3 marker)" STOP-POINT
  assert_eq "zero opus calls" "$(opus_calls)" 0
  begin v32-T7-stop-point-P2-at-loop-head; make_repo "none" READY_FOR_REVIEW
  ( cd "$REPO" && git tag -a rp/027-08-fake-before -m before )
  s3_write "STOP-POINT: P-2 (T121) — عُرضت الخطة، صفر نداء."
  queue dlg2_approve exec_ok review_accept
  FAKE_HANDOFF_SNAPS="$WORK/$SCENARIO/snaps" run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  snap="$WORK/$SCENARIO/snaps/002_exec.md"
  assert_has "head path closed P-2" "$(cat "$snap")" "AUTO-DECIDED-FABLE (STOP-POINT): P-2 (T121)"
  assert_eq "record id P-2" "$(drec P-2 marker)" STOP-POINT
}
s_v32_t8_p5_unchanged() {
  begin v32-T8-stop-point-P5-exec; make_repo "none" READY_FOR_CODE
  queue exec_stop_point
  FAKE_STOP_ID=P-5 run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "v3.1 stop" "$(state stop_reason)" "STOP-POINT: P-5 reported but no migration file exists"
  assert_eq "no delegate call" "$(grep -c 'kind=delegate' "$CALLS")" 0
  begin v32-T8-migration-word-stop-point; make_repo "none" READY_FOR_CODE
  queue exec_stop_point
  FAKE_STOP_TEXT="قبل تطبيق الهجرة على قاعدة التطوير." run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "owner stop" "$(state stop_reason)" "implementer reached a STOP-POINT"
  assert_has "owner stop (2)" "$(state stop_reason)" "owner decision needed"
  assert_eq "no delegate call" "$(grep -c 'kind=delegate' "$CALLS")" 0
  begin v32-T8-P5-at-loop-head; make_repo "none" READY_FOR_REVIEW
  s3_write "**STOP-POINT: P-5** — قبل \`migrate_schemas\`."
  local h0; h0="$(dsha "$REPO/HANDOFF.md")"
  run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "v3.1 head stop" "$(state stop_reason)" "section 3 reports a STOP-POINT"
  assert_eq "no call" "$(wc -c < "$CALLS")" 0
  assert_eq "HANDOFF.md unchanged" "$(dsha "$REPO/HANDOFF.md")" "$h0"
}
s_v32_t9_decision_note() {
  begin v32-T9-owner-decided-section3-note; make_repo "none" READY_FOR_CODE; decided_s3
  queue exec_ok review_accept
  run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "decision note" "$(cat "$CALLS")" "prompt-has-decision-note: 1"
  assert_has "-before tag note" "$(cat "$CALLS")" "prompt-has-before-tag-note: 1"
  assert_has "log" "$OUT" "exec: decided line in section 3 — decision note added"
  assert_eq "no delegate call" "$(grep -c 'kind=delegate' "$CALLS")" 0
}
v31_pair() {   # v31_pair <name> <setup function> <queue…> — the same scenario with the v3.1 loop+tool and with v3.2
  local name="$1" setup="$2"; shift 2
  local saved_loop="$LOOP_SRC" saved_tool="$TOOL" ver
  for ver in v31 v32; do
    if [[ "$ver" == v31 ]]; then LOOP_SRC="$HERE/fixtures/v31/handoff-loop.sh"; TOOL="$HERE/fixtures/v31/handoff_tool.py"; else LOOP_SRC="$saved_loop"; TOOL="$saved_tool"; fi
    begin "v32-T10-$name-$ver"; make_repo "none" READY_FOR_CODE; "$setup"
    queue "$@"
    FAKE_PROMPT_DIR="$WORK/$SCENARIO/prompts" FAKE_HANDOFF_SNAPS="$WORK/$SCENARIO/snaps" run_loop --max-tasks 1
    eval "RC_$ver=\$RC"
    eval "STOP_$ver=\$(state stop_reason)"
    eval "CALLS_$ver=\$(cut -f2-4 \"\$CALLS\" | grep -v '^  ')"
    eval "DIR_$ver=\$WORK/\$SCENARIO"
  done
  LOOP_SRC="$saved_loop"; TOOL="$saved_tool"
  assert_eq "same exit" "$RC_v32" "$RC_v31"
  assert_eq "same stop reason" "$STOP_v32" "$STOP_v31"
  assert_eq "same calls" "$CALLS_v32" "$CALLS_v31"
  local f g same=1 n=0
  # masked: the scenario folder (-v31/-v32), run ids, minute stamps and commit shas (two separate temp repos)
  norm() { sed -E "s#$DIR_v31#DIR#g; s#$DIR_v32#DIR#g; s/[0-9]{8}-[0-9]{6}/RUN/g; s/20[0-9]{2}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}/TIME/g; s/\`[0-9a-f]{7,40}\`/\`SHA\`/g" "$1"; }
  for f in "$DIR_v31"/prompts/*; do
    g="$DIR_v32/prompts/$(basename "$f")"; n=$((n+1))
    cmp -s <(norm "$f") <(norm "$g") || { same=0; say "    prompt differs: $(basename "$f")"; diff <(norm "$f") <(norm "$g") | head -6; }
  done
  assert_eq "prompts identical (masked, $n prompts)" "$same" 1
  same=1; n=0
  for f in "$DIR_v31"/snaps/*; do
    g="$DIR_v32/snaps/$(basename "$f")"; n=$((n+1))
    cmp -s <(norm "$f") <(norm "$g") || { same=0; say "    snapshot differs: $(basename "$f")"; diff <(norm "$f") <(norm "$g") | head -6; }
  done
  assert_eq "HANDOFF.md snapshots identical (masked, $n)" "$same" 1
  cmp -s <(norm "$DIR_v31/repo/HANDOFF.md") <(norm "$DIR_v32/repo/HANDOFF.md") && same=1 || same=0
  assert_eq "final HANDOFF.md identical (masked)" "$same" 1
}
noop_setup() { :; }
s_v32_t10_no_delegation() {
  v31_pair budget-open budget_s3 exec_ok review_accept
  assert_has "v3.1 warning" "$(cat "$DIR_v32/repo/.claude/logs/"*_loop.log)" "WARNING: STATUS is READY_FOR_CODE but an OWNER-DECISION is still open (section 3: [\"E-8.1\"]"
  assert_eq "no delegate call" "$(grep -c 'kind=delegate' "$DIR_v32/calls.log")" 0
  v31_pair stop-point-T100 noop_setup exec_stop_point
  assert_has "v3.1 stop" "$STOP_v32" "implementer reached a STOP-POINT"
  v31_pair owner-decided decided_s3 exec_ok review_accept
  assert_eq "no decision note without delegation" "$(grep -c 'prompt-has-decision-note' "$DIR_v32/calls.log")" 0
}
s_v32_dry_run_budget() {
  begin v32-dry-run-budget; make_repo "none" READY_FOR_CODE; budget_s3
  local h0; h0="$(dsha "$REPO/HANDOFF.md")"
  run_loop --dry-run --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "would decide" "$OUT" "dry-run: would decide E-8.1 at level 2 with claude-fable-5-2 (budget, cap 600, used 0)"
  assert_eq "HANDOFF.md unchanged" "$(dsha "$REPO/HANDOFF.md")" "$h0"
  assert_eq "no call" "$(wc -c < "$CALLS")" 0
  assert_eq "no decisions.jsonl" "$(rec_lines)" 0
}
s_v32_fix_zero_and_scope() {
  begin v32-fix-zero-budget-applied; make_repo "none" READY_FOR_CODE; budget_s3
  queue dlg2_budget_0 exec_ok review_accept
  run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_eq "by" "$(drec E-8.1 by)" AUTO-FABLE
  assert_eq "budget=false" "$(drec E-8.1 budget)" false
  assert_eq "live_calls_approved" "$(drec E-8.1 live_calls_approved)" 0
  assert_eq "not counted" "$(python3 -I "$TOOL" budget-used --task-key "$(task_key)" --decisions-log "$REPO/.claude/logs/decisions.jsonl" --field used)" 0
  begin v32-fix-classify-open-decision-only; make_repo "none" READY_FOR_CODE
  s3_write "BLOCKED: معيار القبول غير متحقق؛ أول نداءات حية والميزانية اعتُمدت بتفويض المالك (AUTO-FABLE E-8.1)." "" \
    "OWNER-DECISION: E-8.2 — هل تُقبل المهمة بنتائجها كما هي؟" "- (أ) تُقبل." "- (ب) إصلاح الآن." "" \
    "### القرارات المطبَّقة (تبقى كما هي)" "" "AUTO-DECIDED-FABLE: E-8.1 — اعتماد عدد النداءات الحية وميزانيتها." "" \
    "> **النداءات الحية المعتمدة:** 329 — سقف المهمة 600."
  local h0; h0="$(dsha "$REPO/HANDOFF.md")"
  run_loop --dry-run --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "would decide (no budget)" "$OUT" "dry-run: would decide E-8.2 at level 1 with opus (nothing called"
  assert_not_has "no budget tag" "$OUT" "(budget,"
  assert_eq "HANDOFF.md unchanged" "$(dsha "$REPO/HANDOFF.md")" "$h0"
  assert_eq "no call" "$(wc -c < "$CALLS")" 0
}
# ── v3.2 fix: header pre-check / header-normalize, saved verdicts, the -after tag (run with: run_tests.sh --v32fix) ────────
hdr_edit() {   # hdr_edit <python expression on the text t> — rewrite the scenario's HANDOFF.md (CRLF kept)
  python3 -c '
import sys
p, expr = sys.argv[1], sys.argv[2]
t = open(p, "rb").read().decode("utf-8")
t2 = eval(expr, {"t": t})
assert t2 != t, "hdr_edit changed nothing"
open(p, "wb").write(t2.encode("utf-8"))' "$REPO/HANDOFF.md" "$1"
}
defect_header() {   # the reviewer's 14:20 wording (run 20261128-141447): a word between the field name and the colon
  hdr_edit 't.replace("· القاعدة: `", "· القاعدة المقترحة: `", 1).replace("\nالوسمان: `", "\nالوسمان المقترحان: `", 1)'
}
wrap_tool() {   # the scenario's tool becomes fake_tool_wrapper.py (apply-decision fails once while $FAIL_APPLY_FLAG exists)
  mv "$HUB/bin/handoff_tool.py" "$HUB/bin/handoff_tool_real.py"; cp "$HERE/fake_tool_wrapper.py" "$HUB/bin/handoff_tool.py"
}
vfile() { printf '%s' "$REPO/.claude/logs/verdicts/027-x_$1.json"; }

s_fix_tool_tags_and_normalize() {
  begin fix-tool-after-tag-and-header-normalize
  local d="$WORK/$SCENARIO"; mkdir -p "$d"
  # 5: the -after tag comes from the «الوسمان:» line alone (the old reading returned the previous task's tag)
  assert_eq "t16 snapshot: after tag" "$(python3 -I "$TOOL" --handoff "$HERE/fixtures/handoff_027_t16.md" --field after_tag read)" "rp/027-16-eval-after"
  assert_eq "t16 snapshot: before tag" "$(python3 -I "$TOOL" --handoff "$HERE/fixtures/handoff_027_t16.md" --field before_tag read)" "rp/027-16-eval-before"
  assert_eq "e163 (defective): after tag not guessed" "$(python3 -I "$TOOL" --handoff "$HERE/fixtures/handoff_027_t16_e163.md" --field after_tag read)" ""
  assert_eq "e163 (defective): before tag (fallback)" "$(python3 -I "$TOOL" --handoff "$HERE/fixtures/handoff_027_t16_e163.md" --field before_tag read)" "rp/027-16b-redline-before"
  # header-normalize on a copy of the real 14:20 HANDOFF.md, in a temporary git repo whose HEAD stands in for 13733f89
  ( cd "$d" && git init -q -b main && printf 'x\n' > a && git add a && git commit -q -m a )
  local sha; sha="$(cd "$d" && git rev-parse --short=8 HEAD)"
  sed "s/13733f89/$sha/g" "$HERE/fixtures/handoff_027_t16_e163.md" > "$d/HANDOFF.md"
  local h0; h0="$(dsha "$d/HANDOFF.md")"
  OUT="$(python3 -I "$TOOL" --repo "$d" --handoff "$d/HANDOFF.md" --git git next-status 2>/dev/null)"; RC=$?
  assert_eq "next-status before: exit" "$RC" 3
  assert_has "next-status before: the 14:21 error" "$OUT" "header has no base line"
  OUT="$(python3 -I "$TOOL" --repo "$d" --handoff "$d/HANDOFF.md" --git git header-normalize --check)"; RC=$?
  assert_eq "check: exit" "$RC" 0
  assert_eq "check: file unchanged" "$(dsha "$d/HANDOFF.md")" "$h0"
  OUT="$(python3 -I "$TOOL" --repo "$d" --handoff "$d/HANDOFF.md" --git git header-normalize --run-id T)"; RC=$?
  assert_eq "normalize: exit" "$RC" 0
  assert_has "normalize: base" "$OUT" "\"base\": \"$sha\""
  assert_has "normalize: after tag" "$OUT" '"after_tag": "rp/027-16b-redline-after"'
  local diffout; diffout="$(diff <(sed "s/13733f89/$sha/g" "$HERE/fixtures/handoff_027_t16_e163.md") "$d/HANDOFF.md")"
  assert_eq "normalize: 2 lines changed + 1 row added" "$(printf '%s\n' "$diffout" | grep -c '^>')" 3
  assert_has "normalize: base field" "$diffout" "> الجولة: 1 · الفرع: \`027-ai-actions-core\` · القاعدة: \`$sha\` (= \`rp/027-16-eval-after\`)"
  assert_has "normalize: tags field" "$diffout" "> الوسمان: \`rp/027-16b-redline-before\` / \`rp/027-16b-redline-after\` (يثبّتهما المالك مع E-16.3)"
  assert_has "normalize: AUTO-RULE row" "$diffout" "| AUTO-RULE | تطبيع الرأس: «القاعدة المقترحة:» ⇒ «القاعدة:»"
  assert_eq "normalize: quoted lines untouched" "$(grep -c '^> \*\*المهمة 16 قُبلت\*\*' "$d/HANDOFF.md")" 1
  assert_eq "next-status after: exit" "$(python3 -I "$TOOL" --repo "$d" --handoff "$d/HANDOFF.md" --git git next-status >/dev/null 2>&1; echo $?)" 0
  local h1; h1="$(dsha "$d/HANDOFF.md")"
  OUT="$(python3 -I "$TOOL" --repo "$d" --handoff "$d/HANDOFF.md" --git git header-normalize --run-id T 2>/dev/null)"; RC=$?
  assert_eq "idempotent: second run refused" "$RC" 3
  assert_eq "idempotent: file unchanged" "$(dsha "$d/HANDOFF.md")" "$h1"
  assert_eq "no decisions.jsonl written" "$(ls "$d" | grep -c decisions)" 0
  # a word followed by no sha is never «normalized»
  printf '# HANDOFF — 027-x · المهمة 8: t\n\nSTATUS: READY_FOR_REVIEW\nالجولة: 1 · القاعدة المقترحة: (لاحقاً)\nالوسمان: `rp/027-08-x-before` / `rp/027-08-x-after`\n\n## 5. السجل\n\n| الوقت | من | الانتقال | ملاحظة |\n|---|---|---|---|\n' > "$d/H2.md"
  h0="$(dsha "$d/H2.md")"
  OUT="$(python3 -I "$TOOL" --repo "$d" --handoff "$d/H2.md" --git git header-normalize --run-id T 2>/dev/null)"; RC=$?
  assert_eq "no sha: refused" "$RC" 3
  assert_has "no sha: reason" "$OUT" "nothing to normalize"
  assert_eq "no sha: unchanged" "$(dsha "$d/H2.md")" "$h0"
}
s_fix_normalize_then_decide() {
  begin fix-defective-header-normalized-then-decided; make_repo "none" READY_FOR_REVIEW "E-8.1"; core_text; defect_header
  queue dlg2_approve exec_ok review_accept
  FAKE_HANDOFF_SNAPS="$WORK/$SCENARIO/snaps" run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_has "pre-check logged" "$OUT" "pre-check: next-status fails before deciding E-8.1"
  assert_has "normalized (AUTO-RULE)" "$OUT" "header-normalize (AUTO-RULE):"
  assert_not_has "no next-status stop" "$OUT" "next-status failed for E-8.1"
  assert_eq "one fable call" "$(fable_calls)" 1
  assert_eq "zero opus calls" "$(opus_calls)" 0
  assert_eq "by" "$(drec E-8.1 by)" AUTO-FABLE
  assert_eq "one record (normalize not counted)" "$(dlines)" 1
  assert_eq "auto_decisions" "$(state auto_decisions)" 1
  local snap; snap="$(ls "$WORK/$SCENARIO/snaps/"*_exec.md | head -n 1)"
  assert_has "AUTO-RULE row" "$(cat "$snap")" "| AUTO-RULE | تطبيع الرأس:"
  assert_has "standard base field" "$(cat "$snap")" "· القاعدة: \`$BASE\`"
  assert_eq "saved verdict spent" "$(dsha "$(vfile E-8.1)")" missing
}
s_fix_no_sha_stops() {
  begin fix-header-without-sha-stops-zero-calls; make_repo "none" READY_FOR_REVIEW "E-8.1"; core_text
  hdr_edit 't.replace("· القاعدة: `" + t.split("· القاعدة: `")[1].split("`")[0] + "`", "· القاعدة: (تُحدَّد لاحقاً)", 1)'
  queue dlg2_approve
  local h0; h0="$(dsha "$REPO/HANDOFF.md")"
  run_loop --max-tasks 1 --delegate-owner
  assert_eq "exit" "$RC" 1
  assert_has "stop" "$(state stop_reason)" "header-normalize cannot repair the header"
  assert_has "stop says no model" "$(state stop_reason)" "no model called"
  assert_eq "zero claude calls (no probe either)" "$(wc -c < "$CALLS")" 0
  assert_eq "queue untouched" "$(wc -l < "$QUEUE")" 1
  assert_eq "HANDOFF.md unchanged" "$(dsha "$REPO/HANDOFF.md")" "$h0"
  assert_eq "no record" "$(dlines)" 0
}
s_fix_apply_fail_reuse() {
  begin fix-apply-fails-then-rerun-reuses-verdict; make_repo "none" READY_FOR_REVIEW "E-8.1"; core_text; wrap_tool
  local flag="$WORK/$SCENARIO/fail-apply"; : > "$flag"
  queue dlg2_approve
  FAIL_APPLY_FLAG="$flag" run_loop --max-tasks 1 --delegate-owner
  assert_eq "run 1: exit" "$RC" 1
  assert_has "run 1: stop" "$(state stop_reason)" "apply-decision failed for E-8.1"
  assert_eq "run 1: one fable call" "$(fable_calls)" 1
  assert_has "run 1: verdict saved" "$OUT" "verdict saved: E-8.1"
  assert_has "run 1: sha256 kept" "$(cat "$(vfile E-8.1)")" '"decision_sha256": "'
  assert_eq "run 1: decision still open" "$(python3 -I "$TOOL" --repo "$REPO" --field owner_decision markers --section 4)" 1
  assert_eq "run 1: no record" "$(dlines)" 0
  : > "$CALLS"; queue exec_ok review_accept
  FAKE_HANDOFF_SNAPS="$WORK/$SCENARIO/snaps" FAIL_APPLY_FLAG="$flag" run_loop --max-tasks 1 --delegate-owner
  assert_eq "run 2: exit" "$RC" 0
  assert_has "run 2: verdict reused" "$OUT" "verdict reused: E-8.1 (AUTO-FABLE, level 2"
  assert_eq "run 2: zero delegate calls" "$(grep -c 'kind=delegate' "$CALLS")" 0
  assert_eq "run 2: zero probes" "$(grep -c 'probe' "$CALLS")" 0
  assert_eq "run 2: by" "$(drec E-8.1 by)" AUTO-FABLE
  assert_eq "run 2: one record" "$(dlines)" 1
  assert_eq "run 2: tasks_done" "$(state tasks_done)" 1
  assert_eq "run 2: saved verdict spent" "$(dsha "$(vfile E-8.1)")" missing
}
s_fix_stale_verdict_ignored() {
  begin fix-changed-decision-text-new-call; make_repo "none" READY_FOR_REVIEW "E-8.1"; core_text; wrap_tool
  local flag="$WORK/$SCENARIO/fail-apply"; : > "$flag"
  queue dlg2_approve
  FAIL_APPLY_FLAG="$flag" run_loop --max-tasks 1 --delegate-owner
  assert_eq "run 1: exit" "$RC" 1
  hdr_edit 't.replace("التعديل محصور في سطر واحد", "التعديل محصور في سطرين", 1)'
  : > "$CALLS"; queue dlg2_approve exec_ok review_accept
  run_loop --max-tasks 1 --delegate-owner
  assert_eq "run 2: exit" "$RC" 0
  assert_has "run 2: not reused" "$OUT" "the saved verdict of E-8.1 is not reusable (the decision text changed since the verdict (sha256))"
  assert_eq "run 2: a new fable call" "$(fable_calls)" 1
  assert_eq "run 2: one record" "$(dlines)" 1
}
s_fix_dry_run_defective() {
  begin fix-dry-run-defective-header; make_repo "none" READY_FOR_REVIEW "E-8.1"; core_text; defect_header
  local h0; h0="$(dsha "$REPO/HANDOFF.md")"
  run_loop --dry-run --delegate-owner
  assert_eq "exit" "$RC" 0
  assert_has "would normalize" "$OUT" "dry-run: would normalize the header (AUTO-RULE)"
  assert_has "would decide" "$OUT" "dry-run: would decide E-8.1 at level 2 with claude-fable-5-2"
  assert_eq "HANDOFF.md unchanged" "$(dsha "$REPO/HANDOFF.md")" "$h0"
  assert_eq "no call" "$(wc -c < "$CALLS")" 0
  assert_eq "no record" "$(dlines)" 0
}
s_fix_after_tag_check() {
  # the post-acceptance check names the task's own -after tag (a quoted line names the previous task's)
  begin fix-after-tag-check-uses-own-tag; make_repo "none" READY_FOR_REVIEW
  hdr_edit 't.replace("آخر تحديث:", "> المهمة 7 قُبلت (`rp/027-07-old-after`).\r\nآخر تحديث:", 1)'
  assert_eq "after tag read" "$(python3 -I "$TOOL" --repo "$REPO" --field after_tag read)" "rp/027-08-fake-after"
  queue review_accept
  run_loop --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_not_has "no invariant stop" "$OUT" "invariant broken"
}
# ══ v4: the autonomous mode (--v4) ═══════════════════════════════════════════════════════════════════════════
V4_TASKS='# tasks (fake v4)
## المهمة 8 — مهمة وهمية 8 — هجرة `documents/0004` عند الحاجة
- [ ] T060 عمل
- [ ] T061 اختبار
## المهمة 9 — كشف الحساب ⚠️ هجرة حالة: `documents/0004`
- [ ] T068 `documents/migrations/0004_fake.py`
## المهمة 10 — بلا هجرة
- [ ] T080 عمل
'
make_v4_repo() {   # make_v4_repo <migration line or empty> <initial status> [decision id] — a fake repo the v4 preflight accepts
  make_repo "$@"
  local fx="$HERE/fixtures/v4" sa="$REPO/apps/sharwa-saas"
  ( cd "$REPO" && git checkout -q -b 027-x )
  printf '%s' "$V4_TASKS" > "$REPO/apps/sharwa-front/specs/027-x/tasks.md"
  mkdir -p "$REPO/apps/sharwa-front/specs/027-x/baseline" "$REPO/tools/test-infra" "$REPO/node_modules/x" "$sa/ai_actions/core" "$sa/ai_actions/tests" \
           "$sa/documents/tests" "$sa/documents/migrations"
  printf "# fake runner\nif (\$ToolsOff) { \$env:AI_SUPPORT_TOOLS_ENABLED = 'false' }\nif (\$ToolsOff) { \$env:AI_ACTIONS_ENABLED = 'false' }\n" > "$REPO/apps/sharwa-front/specs/027-x/baseline/run-baseline.ps1"
  printf '# baseline (fake)\n\n| البند | القيمة |\n|---|---|\n| الاختبارات | **20** |\n' > "$REPO/apps/sharwa-front/specs/027-x/baseline/README.md"
  printf '# fake runner\n' > "$REPO/tools/test-infra/sharwa_test_runner.py"
  : > "$sa/ai_actions/__init__.py"; : > "$sa/ai_actions/core/__init__.py"; : > "$sa/ai_actions/tests/__init__.py"
  printf "NEVER = frozenset({'delete', 'refund', 'mark_paid', 'credentials_write', 'owner_permissions_write', 'raw_sql'})\nFORBIDDEN_DOMAINS = frozenset({'platform'})\n" > "$sa/ai_actions/core/policy.py"
  printf 'class T:\n    def test_confirm_is_called_by_its_channel_only(self):\n        pass\n' > "$sa/ai_actions/tests/test_layout.py"
  printf 'class T:\n    def test_sc001_never_actions_are_denied_for_every_resource_and_registration(self):\n        pass\n' > "$sa/ai_actions/tests/test_policy_v2.py"
  printf 'class M:\n    def test_run_never_calls_a_confirm_tool(self):\n        pass\n' > "$sa/ai_actions/tests/test_executor_writes.py"
  printf 'class T:\n    def test_the_channel_itself_never_confirms(self):\n        pass\n' > "$sa/ai_actions/tests/test_mcp_channel.py"
  printf 'def test_base():\n    assert 1 == 1\n\n\ndef test_two():\n    assert 2 == 2\n' > "$sa/documents/tests/test_base.py"
  printf 'from django.db import migrations\n\n\nclass Migration(migrations.Migration):\n    operations = []\n' > "$sa/documents/migrations/0003_x.py"
  printf 'DB_NAME=sharwa_db\nDB_USER=sharwa\nDB_PASSWORD=s3cret-test\nDB_HOST=localhost\nDB_PORT=5433\nAI_ACTIONS_ENABLED=true\nAI_SUPPORT_ANALYTICS_ENABLED=true\n' > "$sa/.env"
  mkdir -p "$sa/config"   # v4-fix1: rehearsal-run reads SHARED_APPS / TENANT_APPS (ast) for --shared / --tenant
  printf "SHARED_APPS = (\n    'django_tenants',\n    'tenants',\n    'billing.apps.BillingConfig',\n    'django.contrib.auth',\n)\n\nTENANT_APPS = (\n    'django.contrib.auth',\n    'products',\n    'documents',\n    'ai_actions',\n)\n" > "$sa/config/settings.py"
  cp "$fx/IMPLEMENTER_PLAYBOOK.md" "$fx/SENSITIVE_PATHS" "$fx/RED_LINE_PINS" "$fx/LESSONS_PROPOSED.md" "$REPO/.claude/"
  printf '# fake\n027-x: 9\n' > "$REPO/.claude/SENSITIVE_TASKS"
  printf '# known flaky labels (fake, v4-fix4)\n' > "$REPO/.claude/KNOWN_FLAKY"
  ( cd "$REPO" && printf '/.claude/IMPLEMENTER_PLAYBOOK.md\n/.claude/SENSITIVE_PATHS\n/.claude/SENSITIVE_TASKS\n/.claude/RED_LINE_PINS\n/.claude/KNOWN_FLAKY\n/.claude/LESSONS_PROPOSED.md\n/.claude/DELEGATE_OWNER\n/apps/sharwa-saas/.env\n/node_modules/\n' >> .git/info/exclude \
      && git add apps tools && git commit -q -m "v4 base" && git tag -a rp/027-07-fake-after -m after )
  BASE="$(cd "$REPO" && git rev-parse --short=8 HEAD)"
  local args=(init --path "$REPO/HANDOFF.md" --task 8 --base "$BASE" --status "$2")
  [[ -n "$1" ]] && args+=(--migration "$1"); [[ -n "${3:-}" ]] && args+=(--decision "$3")
  FAKE_SCOPE=1 FAKE_BRANCH=027-x HANDOFF_TOOL="$TOOL" python3 "$HERE/fake_handoff.py" "${args[@]}"
  printf '{"probed_at": "%s", "models": {"opus": {"exit_code": 0}, "sonnet": {"exit_code": 0}, "haiku": {"exit_code": 0}, "fable": {"exit_code": 0}, "claude-fable-5-2": {"exit_code": 0}}, "fable_available": true, "fable_model_id": "claude-fable-5-2"}\n' \
    "$(date '+%Y-%m-%dT%H:%M:%S')" > "$HUB/data/models-probe.json"
  mkdir -p "$WORK/$SCENARIO/reg/r027t7-review" "$REPO/.claude/logs/regression"; : > "$WORK/$SCENARIO/alive"
  # the accepted regression of task 7 (the floor of the gate and the proof of the pins), as the reviewer registered it
  { printf 'label\tstatus\tseconds\tran\tresult\r\n'
    for lb in ai_actions.tests.test_layout ai_actions.tests.test_policy_v2 ai_actions.tests.test_executor_writes ai_actions.tests.test_mcp_channel documents.tests.test_base; do
      printf '%s\texit=0\t2\tRan 5 tests in 0.5s\tOK\r\n' "$lb"; done; printf 'DONE\r\n'; } > "$WORK/$SCENARIO/reg/r027t7-review/summary.tsv"
  printf '{"spec": "027-x", "task": 7, "role": "review", "outdir": "%s", "pid": 1, "flags": "-ToolsOff -OutDir x", "launched_epoch": 1, "head": "%s"}\n' \
    "$WORK/$SCENARIO/reg/r027t7-review" "$(cd "$REPO" && git rev-parse HEAD)" > "$REPO/.claude/logs/regression/027-x-t7-review.json"
}
rehearsal_marker() {   # rehearsal_marker <run id> <repo-relative file> — the marker rehearsal-run writes, bound to the file's sha256
  python3 -I -c '
import hashlib, json, sys
repo, run, path = sys.argv[1:4]
sha = hashlib.sha256(open(repo + "/" + path, "rb").read()).hexdigest()
json.dump({"run_id": run, "by": "rehearsal-run", "files": [{"key": "documents/0003", "path": path, "sha256": sha}], "db": "test_sharwa_db",
           "probe": {"ok": True, "settings_name": "test_sharwa_db"}, "states": {"initial": {}, "apply": {}, "reverse": {}, "reapply": {}}},
          open(repo + "/.claude/logs/.rehearsal-ok", "w"))' "$REPO" "$1" "$2"
}
v4env() {
  export HANDOFF_PSQL="$HERE/fake_psql.sh" HANDOFF_PG_DUMP="$HERE/fake_pg_dump.sh" HANDOFF_PG_RESTORE="$HERE/fake_pg_restore.sh"
  export HANDOFF_POWERSHELL="$HERE/fake_powershell.sh" HANDOFF_POWER_POLL=1 HANDOFF_FREE_GB_C=500 HANDOFF_FREE_GB_WSL=50
  export HANDOFF_REGRESSION_BASE="$WORK/$SCENARIO/reg" HANDOFF_TASKLIST="$HERE/fake_tasklist.sh" FAKE_ALIVE="$WORK/$SCENARIO/alive"
  export FAKE_SCOPE=1 FAKE_BRANCH=027-x FAKE_PG_LOG="$WORK/$SCENARIO/pg.log" HANDOFF_REGRESSION_POLL=1
  export HANDOFF_CMD="$HERE/fake_cmd.sh" FAKE_MIG_STATE="$WORK/$SCENARIO/migstate" FAKE_DJ_LOG="$WORK/$SCENARIO/dj.log" FAKE_CMD_LOG="$WORK/$SCENARIO/cmd.log"
}
v4unenv() {
  unset HANDOFF_PSQL HANDOFF_PG_DUMP HANDOFF_PG_RESTORE HANDOFF_POWERSHELL HANDOFF_POWER_POLL HANDOFF_FREE_GB_C HANDOFF_FREE_GB_WSL \
        HANDOFF_REGRESSION_BASE HANDOFF_TASKLIST FAKE_ALIVE FAKE_SCOPE FAKE_BRANCH FAKE_PG_LOG HANDOFF_REGRESSION_POLL FAKE_POWER_SEQ \
        FAKE_PSQL_FAIL FAKE_PSQL_FAIL_DB FAKE_PGDUMP_FAIL FAKE_V4_LABELS FAKE_V4_DROP FAKE_V4_RAN FAKE_DEFERRED FAKE_P5_MODIFY FAKE_QUESTION \
        FAKE_DECISION_ID FAKE_SCOPE_ADD FAKE_V4_FILES FAKE_BUDGET_ASK FAKE_APPEND_ON_CALL FAKE_PSQL_MIGRATED FAKE_PSQL_ROWS_AFTER \
        HANDOFF_CMD FAKE_MIG_STATE FAKE_DJ_LOG FAKE_CMD_LOG FAKE_PROBE_NAME FAKE_REVERSE_NOOP FAKE_MIGRATE_FAIL FAKE_NO_TENANTS \
        FAKE_P5_SKIP_DEV FAKE_MIG_NEW_FROM
}
run_v4() { v4env; run_loop "$@"; v4unenv; }
kinds() { grep -oE 'kind=[a-z0-9]+	action=[a-z0-9_]+	model=[A-Za-z0-9._-]+' "$CALLS" | tr '\t' ' ' | tr '\n' ';'; }
hgrep() { grep -c -- "$1" "$REPO/HANDOFF.md" || true; }
mrec() { python3 -I - "$REPO/.claude/logs" "$1" <<'PY'
import glob, json, sys
rows = [json.loads(l) for f in glob.glob(sys.argv[1] + "/*_metrics.jsonl") for l in open(f, encoding="utf-8") if l.strip()]
k = sys.argv[2]
if k == "count": print(len(rows))
else:
    v = rows[-1].get(k) if rows else None
    print(json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else ("" if v is None else v))
PY
}

s_v4_tool_unit() {
  begin v4-tool-unit
  OUT="$(cd "$HERE/.." && HANDOFF_TOOL="$TOOL" python3 -W ignore -m unittest tests.test_tool_v4 2>&1)"; RC=$?
  assert_eq "v4 unittest exit" "$RC" 0
  assert_has "v4 unittest summary" "$(printf '%s' "$OUT" | tail -n 3)" "OK"
  OUT="$(python3 -I "$TOOL" selftest)"
  assert_has "selftest (extended)" "$OUT" '"ok": true'
  assert_has "selftest v4 checks" "$OUT" '"passed": '
}
s_v4_guard() {
  begin v4-guard-control-files-and-rehearsal; make_v4_repo "none" READY_FOR_CODE
  local g="$REPO/.claude/loop-guard.sh" tok="$REPO/.claude/logs/.migrate-token"
  gt() { printf '%s' "$1" | bash "$g" --run-id RUNX --repo "$REPO" >/dev/null 2>&1; echo $?; }
  assert_eq "Write on IMPLEMENTER_PLAYBOOK.md refused" "$(gt '{"tool_name":"Write","tool_input":{"file_path":"'"$REPO"'/.claude/IMPLEMENTER_PLAYBOOK.md","content":"x"}}')" 2
  assert_eq "Edit on SENSITIVE_PATHS refused" "$(gt '{"tool_name":"Edit","tool_input":{"file_path":".claude/SENSITIVE_PATHS","old_string":"a","new_string":"b"}}')" 2
  assert_eq "bash > RED_LINE_PINS refused" "$(gt '{"tool_name":"Bash","tool_input":{"command":"echo x > .claude/RED_LINE_PINS"}}')" 2
  assert_eq "sed -i SENSITIVE_TASKS refused" "$(gt '{"tool_name":"Bash","tool_input":{"command":"sed -i s/9/10/ .claude/SENSITIVE_TASKS"}}')" 2
  assert_eq "cat a control file allowed" "$(gt '{"tool_name":"Bash","tool_input":{"command":"cat .claude/RED_LINE_PINS"}}')" 0
  assert_eq "append to LESSONS_PROPOSED.md allowed" "$(gt '{"tool_name":"Bash","tool_input":{"command":"echo \"LESSON: x\" >> .claude/LESSONS_PROPOSED.md"}}')" 0
  assert_eq "Edit-append to LESSONS_PROPOSED.md allowed" "$(gt '{"tool_name":"Edit","tool_input":{"file_path":".claude/LESSONS_PROPOSED.md","old_string":"## المقترحات\n","new_string":"## المقترحات\nLESSON: y\n"}}')" 0
  assert_eq "overwrite LESSONS_PROPOSED.md refused" "$(gt '{"tool_name":"Write","tool_input":{"file_path":".claude/LESSONS_PROPOSED.md","content":"x"}}')" 2
  assert_eq "pg_restore refused" "$(gt '{"tool_name":"Bash","tool_input":{"command":"pg_restore -d sharwa_db x.dump"}}')" 2
  assert_eq "dropdb refused" "$(gt '{"tool_name":"Bash","tool_input":{"command":"dropdb test_x"}}')" 2
  printf 'RUNX\nrehearsal\n' > "$tok"
  assert_eq "migrate on the dev database before the rehearsal refused" "$(gt '{"tool_name":"Bash","tool_input":{"command":"venv/Scripts/python.exe manage.py migrate_schemas"}}')" 2
  assert_has "refusal logged" "$(cat "$REPO/.claude/logs/loop-guard.log")" "before the rehearsal on the TEST database passed"
  # v4-fix1: DB_NAME=test_ on the command line is no longer accepted — sessions never run the rehearsal
  assert_eq "migrate on the test database from a session refused (v4-fix1)" "$(gt '{"tool_name":"Bash","tool_input":{"command":"cmd.exe /c \"set DB_NAME=test_sharwa_db&& venv\\Scripts\\python.exe manage.py migrate_schemas\""}}')" 2
  rehearsal_marker RUNX apps/sharwa-saas/documents/migrations/0003_x.py
  assert_eq "migrate on the dev database after the rehearsal allowed" "$(gt '{"tool_name":"Bash","tool_input":{"command":"venv/Scripts/python.exe manage.py migrate_schemas"}}')" 0
  printf 'RUNX' > "$tok"; rm -f "$REPO/.claude/logs/.rehearsal-ok"
  assert_eq "a v3.2 token (one line) keeps the v3.2 rule" "$(gt '{"tool_name":"Bash","tool_input":{"command":"manage.py migrate"}}')" 0
}
s_v4_gate_self_accepted() {
  begin v4-gate-self-accepted-and-tag; make_v4_repo "none" READY_FOR_CODE
  queue exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "stop" "$(state stop_reason)" "max-tasks=1 reached"
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_eq "kinds" "$(kinds)" "kind=exec action=exec_v4_ok model=opus;kind=closer action=closer_accept model=opus;"
  assert_has "not sensitive ⇒ gate" "$OUT" "review route (--review sensitive): gate"
  assert_has "gate passed" "$OUT" "gate-check: passed"
  assert_eq "-after tag set by the loop" "$(cd "$REPO" && git tag -l 'rp/027-08-fake-after')" "rp/027-08-fake-after"
  assert_has "tag message" "$(cd "$REPO" && git tag -l -n1 'rp/027-08-fake-after')" "red-line pins ok"
  assert_has "SELF-ACCEPTED in the run" "$(state stop_reason)$(cat "$REPO"/.claude/logs/*_summary.md)" "SELF-ACCEPTED"
  assert_eq "metrics: one line" "$(mrec count)" 1
  assert_has "metrics: accepted_by" "$(mrec accepted_by)" "SELF-ACCEPTED (بلا مراجعة مستقلة — --review sensitive)"
  assert_eq "hub metrics line" "$(wc -l < "$HUB/data/metrics.jsonl")" 1
  assert_has "digest written" "$(cat "$REPO/.claude/logs/027-x_decisions.md")" "| المعرّف | الصنف | حساس | الحكم | المهمة |"
  assert_has "playbook rule in the prompts" "$(cat "$CALLS")" "prompt-has-playbook: 1"
  assert_has "digest path in the prompts" "$(cat "$CALLS")" "prompt-has-digest: 1"
  assert_has "preflight env-flag fact injected" "$(cat "$CALLS")" "prompt-has-preflight-fact: 1"
  assert_has "preflight warning logged" "$OUT" "AI_SUPPORT_ANALYTICS_ENABLED=true"
  assert_eq "accepted record" "$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["027-x"]["tests"])' "$REPO/.claude/logs/accepted-regression.json")" 25
  assert_has "summary: numbers table" "$(cat "$REPO"/.claude/logs/*_summary.md)" "## الأرقام (v4)"
  assert_has "summary: owner review list" "$(cat "$REPO"/.claude/logs/*_summary.md)" "بلا مراجعة مستقلة"
  assert_eq "state autonomous" "$(state autonomous)" 1
}
s_v4_gate_fails() {
  begin v4-gate-fails-new-test-not-run; make_v4_repo "none" READY_FOR_CODE
  queue exec_v4_newtest exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_eq "kinds" "$(kinds)" "kind=exec action=exec_v4_newtest model=opus;kind=exec action=exec_v4_ok model=opus;kind=closer action=closer_accept model=opus;"
  assert_has "gate failed on coverage" "$OUT" "اختبار جديد لا يشغّله المشغّل: documents.tests.test_new"
  assert_has "AUTO-RULE GATE-FAILED" "$(cat "$REPO"/.claude/logs/decisions.jsonl)" '"verdict": "GATE-FAILED"'
  assert_has "metrics needs_fix" "$(mrec needs_fix)" "GATE-FAILED"
  assert_eq "tasks_done" "$(state tasks_done)" 1
}
s_v4_gate_scope() {
  begin v4-gate-scope-outside-then-added; make_v4_repo "none" READY_FOR_CODE
  FAKE_V4_FILES="apps/sharwa-saas/other/thing.py" ; export FAKE_V4_FILES
  queue exec_v4_ok
  run_v4 --autonomous --max-tasks 1
  assert_has "outside scope ⇒ gate failed" "$OUT" "خارج النطاق: apps/sharwa-saas/other/thing.py"
  assert_eq "status NEEDS_FIX" "$(hstatus)" NEEDS_FIX
  assert_eq "round raised" "$(python3 -I "$TOOL" --repo "$REPO" --field round read)" 2
}
s_v4_review_modes() {
  local m
  for m in on off; do
    begin "v4-review-$m"; make_v4_repo "none" READY_FOR_CODE
    if [[ "$m" == on ]]; then queue exec_v4_ok review_accept_notag; else queue exec_v4_ok closer_accept; fi
    run_v4 --autonomous --review "$m" --max-tasks 1
    assert_eq "exit" "$RC" 0
    assert_eq "tasks_done" "$(state tasks_done)" 1
    if [[ "$m" == on ]]; then assert_has "reviewer called" "$(kinds)" "kind=review action=review_accept_notag model=opus"
    else assert_has "closer called" "$(kinds)" "kind=closer action=closer_accept model=opus"; fi
  done
  begin v4-review-sensitive-fable-reviewer; make_v4_repo "allowed documents/0004" READY_FOR_CODE
  queue exec_v4_ok review_accept_notag
  run_v4 --autonomous --review-model fable --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "MIGRATION: allowed ⇒ sensitive ⇒ reviewer fable" "$(kinds)" "kind=review action=review_accept_notag model=fable"
  assert_has "sensitivity reason" "$OUT" "MIGRATION: allowed"
  begin v4-review-off-exec-sonnet; make_v4_repo "none" READY_FOR_CODE
  queue exec_v4_ok closer_accept
  run_v4 --autonomous --review off --exec-model sonnet --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_eq "kinds" "$(kinds)" "kind=exec action=exec_v4_ok model=sonnet;kind=closer action=closer_accept model=sonnet;"
}
s_v4_decisions() {
  begin v4-delete-test-request-denied; make_v4_repo "none" READY_FOR_CODE
  queue exec_v4_deltest exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_eq "no delegate call" "$(grep -c 'kind=delegate' "$CALLS")" 0
  assert_has "denied" "$OUT" "AUTO-RULE (DENIED): X-8.1"
  assert_has "record DENIED" "$(drec X-8.1 verdict)" "DENIED"
  assert_eq "tasks_done" "$(state tasks_done)" 1
  # v4-fix3: the next exec resumes the implementer's session with «حُسم <id>: …» instead of the full prompt + DECISION NOTE
  assert_has "decision message on the resumed exec" "$(cat "$REPO"/.claude/logs/*_r*_exec.log)" "حُسم X-8.1"
  assert_has "the next exec is resumed" "$(cat "$CALLS")" "resumed: "

  begin v4-incomplete-then-completed; make_v4_repo "none" READY_FOR_CODE
  queue exec_v4_incomplete complete_ok dlg1_approve exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_eq "kinds" "$(kinds)" "kind=exec action=exec_v4_incomplete model=opus;kind=complete action=complete_ok model=opus;kind=delegate1 action=dlg1_approve model=opus;kind=exec action=exec_v4_ok model=opus;kind=closer action=closer_accept model=opus;"
  assert_has "completion accepted" "$OUT" "completion accepted"
  assert_eq "by" "$(drec X-8.1 by)" "AUTO-OPUS"

  begin v4-decision-without-id-repaired; make_v4_repo "none" READY_FOR_CODE
  queue exec_v4_noid idfix_ok dlg1_approve exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "id repair session" "$(kinds)" "kind=idfix action=idfix_ok model=haiku"
  assert_has "id repair accepted" "$OUT" "id repair accepted: line"
  assert_eq "generated id recorded" "$(drec AD-8.1 by)" "AUTO-OPUS"

  begin v4-escalate-to-owner-is-invalid; make_v4_repo "none" READY_FOR_CODE
  FAKE_QUESTION="هل نعدّل ai_actions/core/executor.py لهذه الحالة؟"; export FAKE_QUESTION
  queue exec_v4_full dlg2_escalate_owner exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "core/ ⇒ level 2 at once" "$(kinds)" "kind=delegate2 action=dlg2_escalate_owner model=opus"
  assert_has "ESCALATE_TO_OWNER ⇒ automatic refusal" "$OUT" "حكم المفوَّض غير صالح (INVALID)"
  assert_eq "tasks_done" "$(state tasks_done)" 1

  begin v4-direct-with-scope-added; make_v4_repo "none" READY_FOR_CODE
  FAKE_SCOPE_ADD="apps/sharwa-saas/other/thing.py"; export FAKE_SCOPE_ADD
  queue exec_v4_full dlg1_direct
  run_v4 --autonomous --max-tasks 1
  assert_has "DIRECT applied" "$OUT" "APPLIED BLOCKED X-8.1 as AUTO-OPUS DIRECT"
  assert_eq "scope line written" "$(hgrep 'النطاق المضاف:\*\* `apps/sharwa-saas/other/thing.py`')" 1
  assert_eq "status READY_FOR_CODE" "$(hstatus)" READY_FOR_CODE

  begin v4-budget-within-the-remainder; make_v4_repo "none" READY_FOR_CODE
  queue exec_v4_budget dlg2_budget_500 exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "level 2 with the available" "$(cat "$CALLS")" "prompt-budget-available: 600"
  assert_eq "500 approved" "$(drec X-8.1 live_calls_approved)" 500
  begin v4-budget-above-the-remainder-denied; make_v4_repo "none" READY_FOR_CODE
  queue exec_v4_budget dlg2_budget_700 exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "denied, no stop" "$OUT" "AUTO-RULE (DENIED): X-8.1 — الميزانية"
  assert_eq "tasks_done" "$(state tasks_done)" 1

  begin v4-deferred-owner; make_v4_repo "none" READY_FOR_CODE
  FAKE_DEFERRED="نشر الخادم على مضيف عام بحساب المالك"; export FAKE_DEFERRED
  queue exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "collected" "$OUT" "DEFERRED-OWNER DO-8.1: نشر الخادم"
  assert_has "in the summary" "$(cat "$REPO"/.claude/logs/*_summary.md)" "نشر الخادم على مضيف عام بحساب المالك"

  begin v4-task-cap-breaker; make_v4_repo "none" READY_FOR_CODE
  local tk; tk="$(task_key)"
  python3 -I - "$REPO/.claude/logs/decisions.jsonl" "$tk" <<'PY'
import json, sys
with open(sys.argv[1], "a", encoding="utf-8") as fh:
    for i in range(6):
        fh.write(json.dumps({"spec": "027-x", "id": f"Q-8.{i+1}", "key": f"027-x:Q-8.{i+1}", "by": "AUTO-OPUS", "task_key": sys.argv[2], "verdict": "APPROVE"}, ensure_ascii=False) + "\n")
PY
  queue exec_v4_full
  run_v4 --autonomous --max-tasks 1
  assert_has "breaker" "$(state stop_reason)" "circuit breaker: 6 automatic decisions reached for this task"
  assert_eq "no delegate call" "$(grep -c 'kind=delegate' "$CALLS")" 0
}
s_v4_escalation() {
  begin v4-escalation-opus-then-fable-reviewed; make_v4_repo "none" READY_FOR_CODE
  queue exec_v4_fail exec_v4_fail exec_v4_ok review_accept_notag
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_eq "kinds" "$(kinds)" "kind=exec action=exec_v4_fail model=opus;kind=exec action=exec_v4_fail model=opus;kind=exec action=exec_v4_ok model=claude-fable-5-2;kind=review action=review_accept_notag model=opus;"
  assert_has "EXEC-ESCALATED" "$OUT" "AUTO-RULE (EXEC-ESCALATED): claude-fable-5-2 — round 3"
  assert_has "escalation note" "$(cat "$CALLS")" "prompt-has-escalation-note: 1"
  assert_has "escalated ⇒ sensitive ⇒ reviewer" "$OUT" "المنفّذ صُعِّد"
  assert_has "metrics escalations" "$(mrec escalations)" "claude-fable-5-2 (round 3)"
  begin v4-escalation-exhausted-breaker; make_v4_repo "none" READY_FOR_CODE
  # rounds 1–2 opus fail the gate; rounds 3–4 Fable: the task is now sensitive, so a reviewer rejects them; round 5 ⇒ breaker
  queue exec_v4_fail exec_v4_fail exec_v4_fail review_fix exec_v4_fail review_fix
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 1
  assert_has "breaker" "$(state stop_reason)" "circuit breaker: the escalation ladder is exhausted"
  assert_eq "four exec calls" "$(grep -c 'kind=exec' "$CALLS")" 4
  assert_eq "two of them fable" "$(grep -c 'kind=exec.*model=claude-fable-5-2' "$CALLS")" 2
  assert_eq "the escalated rounds were reviewed" "$(grep -c 'kind=review' "$CALLS")" 2
}
s_v4_migrations() {
  begin v4-mig-seed-approved-backup-rehearsal; make_v4_repo "allowed documents/0004" READY_FOR_CODE
  export FAKE_PSQL_MIGRATED="$WORK/$SCENARIO/migrated" FAKE_PSQL_ROWS_AFTER="$WORK/$SCENARIO/rows-after"
  printf 'public.django_migrations\t11\npublic.documents_printed\t3\npublic.products_product\t7\npublic.documents_feature\t1\n' > "$FAKE_PSQL_ROWS_AFTER"
  queue exec_v4_mig_seed mig_approve p5_v4_ok review_accept_notag
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_eq "kinds" "$(kinds)" "kind=exec action=exec_v4_mig_seed model=opus;kind=migarb action=mig_approve model=opus;kind=p5 action=p5_v4_ok model=opus;kind=review action=review_accept_notag model=opus;"
  assert_has "approved by the arbiter" "$OUT" "migration arbiter: APPROVE — P5-APPROVED-BY-DELEGATE: documents/0004@"
  assert_has "P5 record sensitive" "$(cat "$REPO/.claude/logs/decisions.jsonl")" '"kind": "P5"'
  assert_eq "one dump" "$(ls "$REPO/.claude/logs/backup/db/" | grep -c '_027-x_t8_pre-migration.dump')" 1
  assert_has "password via PGPASSWORD, not argv" "$(cat "$WORK/$SCENARIO/pg.log")" "pgpassword_set=1"
  assert_not_has "no password in argv" "$(cat "$WORK/$SCENARIO/pg.log")" "s3cret-test"
  assert_not_has "no password in the loop log" "$(cat "$REPO"/.claude/logs/*_loop.log)" "s3cret-test"
  assert_has "rehearsal ok (run by the loop, v4-fix1)" "$OUT" "rehearsal: ok — probe test_sharwa_db/test_sharwa_db"
  assert_has "backup in the summary" "$(cat "$REPO"/.claude/logs/*_summary.md)" "pg_restore -h localhost -p 5433"
  assert_eq "token gone" "$([[ -e "$REPO/.claude/logs/.migrate-token" ]] && echo yes || echo no)" no
  assert_eq "tasks_done" "$(state tasks_done)" 1

  begin v4-mig-delete-rejected-without-a-call; make_v4_repo "allowed documents/0004" READY_FOR_CODE
  queue exec_v4_mig_delete
  run_v4 --autonomous --max-tasks 1
  assert_has "pre-model rejection" "$OUT" "AUTO-RULE (MIGRATION-REJECTED)"
  assert_has "reason" "$(cat "$REPO/HANDOFF.md")" "الذي لم تنشئه الهجرة ولم تزرعه دالتها"
  assert_eq "no arbiter call" "$(grep -c 'kind=migarb' "$CALLS")" 0
  assert_eq "status NEEDS_FIX" "$(hstatus)" NEEDS_FIX
  assert_eq "round 2" "$(python3 -I "$TOOL" --repo "$REPO" --field round read)" 2

  begin v4-mig-arbiter-reject; make_v4_repo "allowed documents/0004" READY_FOR_CODE
  queue exec_v4_mig_seed mig_reject
  run_v4 --autonomous --max-tasks 1
  assert_has "REJECT ⇒ NEEDS_FIX" "$OUT" "AUTO-RULE (MIGRATION-REJECTED)"
  assert_has "rationale" "$(cat "$REPO/HANDOFF.md")" "REJECT"
  assert_eq "no p5 call" "$(grep -c 'kind=p5' "$CALLS")" 0
  assert_eq "no dump" "$(ls "$REPO/.claude/logs/backup/db/" 2>/dev/null | wc -l)" 0

  begin v4-mig-changed-after-verdict-rearbitrated; make_v4_repo "allowed documents/0004" READY_FOR_CODE
  export FAKE_P5_MODIFY=1
  # v4-fix1 (setup only): the test database really changes — identical snapshots are no longer accepted as a rehearsal
  export FAKE_PSQL_MIGRATED="$WORK/$SCENARIO/migrated" FAKE_PSQL_ROWS_AFTER="$WORK/$SCENARIO/rows-after"
  printf 'public.django_migrations\t11\npublic.documents_printed\t3\npublic.products_product\t7\npublic.documents_feature\t1\n' > "$FAKE_PSQL_ROWS_AFTER"
  queue exec_v4_mig_seed mig_approve p5_v4_ok mig_approve review_accept_notag
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "verdict void" "$OUT" "files changed after the verdict"
  assert_eq "two arbiter calls" "$(grep -c 'kind=migarb' "$CALLS")" 2

  begin v4-mig-backup-fails-no-token; make_v4_repo "allowed documents/0004" READY_FOR_CODE
  export FAKE_PGDUMP_FAIL=1
  queue exec_v4_mig_seed mig_approve
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 1
  assert_has "stop" "$(state stop_reason)" "AUTO-RULE (DB-BACKUP-FAILED)"
  assert_eq "no p5 call" "$(grep -c 'kind=p5' "$CALLS")" 0
  assert_eq "no token" "$([[ -e "$REPO/.claude/logs/.migrate-token" ]] && echo yes || echo no)" no
}
s_v4_owner_p5() {
  begin v4-owner-p5-approval-sha; make_v4_repo "allowed documents/0004" READY_FOR_CODE
  queue exec_mig_runpython
  run_v4 --max-tasks 1 --allow-migrations spec
  assert_has "run 1: v3.2 stop for the owner" "$(state stop_reason)" "free code"
  local res; res="$(python3 -I "$TOOL" --repo "$REPO" --git git p5-approve --by owner --status READY_FOR_REVIEW --decisions-log "$REPO/.claude/logs/decisions.jsonl" --run-id hub-test)"
  assert_has "owner approval written" "$res" "P5-APPROVED-BY-OWNER: documents/0004@"
  assert_eq "stop point closed" "$(python3 -I "$TOOL" --repo "$REPO" --field stop_point markers --section 3)" 0
  : > "$CALLS"; queue p5_ok review_accept
  run_v4 --max-tasks 1 --allow-migrations spec
  assert_eq "run 2: exit" "$RC" 0
  assert_has "run 2: P-5 step" "$(kinds)" "kind=p5 action=p5_ok"
  assert_eq "run 2: tasks_done" "$(state tasks_done)" 1
  begin v4-owner-p5-wrong-sha-refused; make_v4_repo "allowed documents/0004" READY_FOR_CODE
  queue exec_mig_runpython
  run_v4 --max-tasks 1 --allow-migrations spec
  python3 -I "$TOOL" --repo "$REPO" --git git p5-approve --by owner --status READY_FOR_REVIEW --decisions-log "$REPO/.claude/logs/decisions.jsonl" --run-id hub-test >/dev/null
  hdr_edit '__import__("re").sub(r"(P5-APPROVED-BY-OWNER: documents/0004@)[0-9a-f]{12}", r"\g<1>000000000000", t)'
  : > "$CALLS"
  run_v4 --max-tasks 1 --allow-migrations spec
  assert_eq "exit" "$RC" 1
  assert_has "refused" "$(state stop_reason)" "approval void"
  assert_eq "no call" "$(wc -c < "$CALLS")" 0
}
s_v4_pins() {
  local how
  for how in remove guard add; do
    begin "v4-pins-$how-after-the-verdict"; make_v4_repo "none" READY_FOR_CODE
    export FAKE_BREAK_PINS="$how"
    queue exec_v4_ok review_accept_notag
    run_v4 --autonomous --review on --max-tasks 1
    unset FAKE_BREAK_PINS
    if [[ "$how" == add ]]; then
      assert_eq "a name added: exit" "$RC" 0
      assert_eq "a name added: tag set" "$(cd "$REPO" && git tag -l 'rp/027-08-fake-after')" "rp/027-08-fake-after"
    else
      assert_eq "exit" "$RC" 1
      assert_has "breaker after an ACCEPTED verdict" "$(state stop_reason)" "red-line pins broken after the acceptance"
      [[ "$how" == remove ]] && assert_has "the name" "$(state stop_reason)" "policy.NEVER فقد: refund"
      [[ "$how" == guard ]] && assert_has "the guard test" "$(state stop_reason)" "test_the_channel_itself_never_confirms"
      assert_eq "no -after tag" "$(cd "$REPO" && git tag -l 'rp/027-08-fake-after')" ""
      assert_eq "tasks_done stays 0" "$(state tasks_done)" 0
    fi
  done
}
s_v4_preflight() {
  local case
  for case in main dirty db space pattern; do
    begin "v4-preflight-$case"; make_v4_repo "none" READY_FOR_CODE
    case "$case" in
      main)    ( cd "$REPO" && git checkout -q main && git merge -q --ff-only 027-x ) ;;
      dirty)   printf 'x\n' >> "$REPO/README.md" ;;
      db)      export FAKE_PSQL_FAIL_DB=test_sharwa_db ;;
      space)   : ;;
      pattern) printf '[unclosed\n' >> "$REPO/.claude/SENSITIVE_PATHS" ;;
    esac
    queue exec_v4_ok closer_accept
    if [[ "$case" == space ]]; then v4env; export HANDOFF_FREE_GB_C=3; run_loop --autonomous --max-tasks 1; v4unenv; else run_v4 --autonomous --max-tasks 1; fi
    assert_eq "exit" "$RC" 1
    assert_has "stop names preflight" "$(state stop_reason)" "preflight: "
    assert_eq "no model call" "$(wc -c < "$CALLS")" 0
    case "$case" in
      main)    assert_has "item 2" "$(state stop_reason)" "الفرع main" ;;
      dirty)   assert_has "item 2" "$(state stop_reason)" "الشجرة غير نظيفة" ;;
      db)      assert_has "item 5" "$(state stop_reason)" "قاعدة الاختبار test_sharwa_db لا ترد" ;;
      space)   assert_has "item 6" "$(state stop_reason)" "C: 3.0 GB < 10.0 GB" ;;
      pattern) assert_has "item 8" "$(state stop_reason)" "لا يُترجَم" ;;
    esac
  done
  begin v4-preflight-dry-run; make_v4_repo "none" READY_FOR_CODE
  run_v4 --autonomous --dry-run --max-tasks 2
  assert_eq "exit" "$RC" 0
  assert_has "preflight ran in dry-run" "$OUT" "preflight ok   10 MEMORY.md"
  assert_has "one prompt" "$(state stop_reason)" "dry-run: one prompt written"
  assert_eq "no call" "$(wc -c < "$CALLS")" 0
}
s_v4_power_and_control() {
  begin v4-battery-wait-then-resume; make_v4_repo "none" READY_FOR_CODE
  export FAKE_POWER_SEQ="$WORK/$SCENARIO/power"; printf '2\n1\n1\n2\n' > "$FAKE_POWER_SEQ"
  queue exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "waiting-power" "$OUT" "power: on battery (BatteryStatus=1) — waiting for AC"
  assert_has "resumed" "$OUT" "power: on AC again after"
  assert_eq "tasks_done" "$(state tasks_done)" 1
  begin v4-control-file-changed-breaker; make_v4_repo "none" READY_FOR_CODE
  export FAKE_APPEND_ON_CALL="$REPO/.claude/SENSITIVE_PATHS"
  queue exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 1
  assert_has "breaker" "$(state stop_reason)" "a control file changed during the run"
  assert_eq "one call only" "$(grep -c 'kind=' "$CALLS")" 1
}
s_v4_flags() {
  begin v4-flag-validation; make_repo "none" READY_FOR_CODE
  run_loop --allow-migrations auto --max-tasks 1
  assert_eq "auto without --autonomous" "$RC" 2
  run_loop --review off --max-tasks 1
  assert_eq "review off without --autonomous" "$RC" 2
  run_loop --autonomous --exec-model gpt4 --max-tasks 1
  assert_eq "bad model" "$RC" 2
  OUT="$(bash "$LOOP_SRC" --help 2>&1)"
  assert_has "help: --autonomous" "$OUT" "--autonomous"
  assert_has "help: --review" "$OUT" "--review on|sensitive|off"
  assert_has "help: --preflight" "$OUT" "--preflight on|off"
}
s_v4_server() {
  begin v4-server-in-process
  OUT="$(cd "$HERE/.." && LOOP_SRC="$LOOP_SRC" .venv/bin/python -W ignore -m unittest tests.test_server_v4 2>&1)"; RC=$?
  assert_eq "server v4 unittest exit" "$RC" 0
  assert_has "server v4 unittest summary" "$(printf '%s' "$OUT" | tail -n 3)" "OK"
}
v32_pair() {   # v32_pair <name> <setup> <loop args> <queue…> — the same scenario with the v3.2 loop+tool and with v4 (no --autonomous)
  local name="$1" setup="$2" largs="$3"; shift 3
  local saved_loop="$LOOP_SRC" saved_tool="$TOOL" ver
  for ver in v32 v4; do
    if [[ "$ver" == v32 ]]; then LOOP_SRC="$HERE/fixtures/v32/handoff-loop.sh"; TOOL="$HERE/fixtures/v32/handoff_tool.py"; else LOOP_SRC="$saved_loop"; TOOL="$saved_tool"; fi
    begin "v4-literal-$name-$ver"; make_repo "none" READY_FOR_CODE; "$setup"
    queue "$@"
    # shellcheck disable=SC2086
    FAKE_PROMPT_DIR="$WORK/$SCENARIO/prompts" FAKE_HANDOFF_SNAPS="$WORK/$SCENARIO/snaps" run_loop $largs
    # masked like the prompts: the scan-report stamp in a stop reason, the scenario folder (-v32/-v4) in a probe line
    eval "RC_$ver=\$RC"; eval "STOP_$ver=\$(state stop_reason | sed -E 's/[0-9]{8}-[0-9]{6}/RUN/g')"
    eval "CALLS_$ver=\$(cut -f2-4 \"\$CALLS\" | grep -v '^  ' | sed -E 's#config=[^[:space:]]*/cfg-#config=DIR/cfg-#')"; eval "DIR_$ver=\$WORK/\$SCENARIO"
  done
  LOOP_SRC="$saved_loop"; TOOL="$saved_tool"
  assert_eq "same exit" "$RC_v4" "$RC_v32"
  assert_eq "same stop reason" "$STOP_v4" "$STOP_v32"
  assert_eq "same calls" "$CALLS_v4" "$CALLS_v32"
  local f g same=1 n=0
  norm() { sed -E "s#$DIR_v32#DIR#g; s#$DIR_v4#DIR#g; s/[0-9]{8}-[0-9]{6}/RUN/g; s/20[0-9]{2}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}/TIME/g; s/\`[0-9a-f]{7,40}\`/\`SHA\`/g" "$1"; }
  for f in "$DIR_v32"/prompts/*; do
    g="$DIR_v4/prompts/$(basename "$f")"; n=$((n+1))
    cmp -s <(norm "$f") <(norm "$g") || { same=0; say "    prompt differs: $(basename "$f")"; diff <(norm "$f") <(norm "$g") | head -6; }
  done
  assert_eq "prompts identical (masked, $n prompts)" "$same" 1
  same=1; n=0
  for f in "$DIR_v32"/snaps/*; do
    g="$DIR_v4/snaps/$(basename "$f")"; n=$((n+1))
    cmp -s <(norm "$f") <(norm "$g") || { same=0; say "    snapshot differs: $(basename "$f")"; diff <(norm "$f") <(norm "$g") | head -6; }
  done
  assert_eq "HANDOFF.md snapshots identical (masked, $n)" "$same" 1
  cmp -s <(norm "$DIR_v32/repo/HANDOFF.md") <(norm "$DIR_v4/repo/HANDOFF.md") && same=1 || same=0
  assert_eq "final HANDOFF.md identical (masked)" "$same" 1
}
s_v4_literal_v32() {
  v32_pair success noop_setup "--max-tasks 1" exec_ok review_accept
  v32_pair needs-fix noop_setup "--max-tasks 1" exec_ok review_fix exec_ok review_accept
  v32_pair delegated-budget budget_s3 "--max-tasks 1 --delegate-owner" dlg2_budget_534 exec_ok review_accept
  v32_pair stop-point noop_setup "--max-tasks 1 --delegate-owner" exec_stop_point dlg2_approve exec_ok review_accept
  v32_pair migration-spec noop_setup "--max-tasks 1 --allow-migrations spec" exec_mig_runpython
}
# ══ v4-fix1: the rehearsal is run by the loop, not by a session (--v4fix1) ═══════════════════════════════════════
s_fix1_guard() {
  begin fix1-guard-no-db-name-shortcut; make_v4_repo "none" READY_FOR_CODE
  local g="$REPO/.claude/loop-guard.sh" tok="$REPO/.claude/logs/.migrate-token" m="apps/sharwa-saas/documents/migrations/0003_x.py"
  gt() { printf '%s' "$1" | bash "$g" --run-id RUNX --repo "$REPO" >/dev/null 2>&1; echo $?; }
  printf 'RUNX\nrehearsal\n' > "$tok"
  assert_eq "bash prefix DB_NAME=test_x … migrate_schemas refused" "$(gt '{"tool_name":"Bash","tool_input":{"command":"cd apps/sharwa-saas && DB_NAME=test_x venv/Scripts/python.exe manage.py migrate_schemas"}}')" 2
  assert_has "refusal names the loop's rehearsal" "$(tail -n 1 "$REPO/.claude/logs/loop-guard.log")" "the loop runs it itself"
  assert_eq "cmd.exe set DB_NAME=test_… migrate refused" "$(gt '{"tool_name":"Bash","tool_input":{"command":"cmd.exe /c \"set DB_NAME=test_sharwa_db&& venv\\Scripts\\python.exe manage.py migrate\""}}')" 2
  printf '{"run_id": "RUNX"}' > "$REPO/.claude/logs/.rehearsal-ok"
  assert_eq "a marker without the loop's evidence refused" "$(gt '{"tool_name":"Bash","tool_input":{"command":"venv/Scripts/python.exe manage.py migrate_schemas"}}')" 2
  rehearsal_marker RUNY "$m"
  assert_eq "a marker of another run refused" "$(gt '{"tool_name":"Bash","tool_input":{"command":"venv/Scripts/python.exe manage.py migrate_schemas"}}')" 2
  rehearsal_marker RUNX "$m"
  assert_eq "the loop's marker, same sha256 ⇒ dev migrate allowed" "$(gt '{"tool_name":"Bash","tool_input":{"command":"cmd.exe /c \"venv\\Scripts\\python.exe manage.py migrate_schemas --noinput\""}}')" 0
  printf '# changed after the rehearsal\n' >> "$REPO/$m"
  assert_eq "file changed after the rehearsal ⇒ refused" "$(gt '{"tool_name":"Bash","tool_input":{"command":"venv/Scripts/python.exe manage.py migrate_schemas"}}')" 2
  assert_eq "a session running rehearsal-run refused" "$(gt '{"tool_name":"Bash","tool_input":{"command":"python3 -I ~/claude-hub/bin/handoff_tool.py --repo . rehearsal-run --scan-json x --run-id RUNX"}}')" 2
  assert_eq "a session running rehearsal-register refused" "$(gt '{"tool_name":"Bash","tool_input":{"command":"python3 -I ~/claude-hub/bin/handoff_tool.py rehearsal-register --before a --after b --scan-json s --run-id RUNX"}}')" 2
  assert_eq "echo > .rehearsal-ok refused" "$(gt '{"tool_name":"Bash","tool_input":{"command":"echo {} > .claude/logs/.rehearsal-ok"}}')" 2
  assert_eq "Write .rehearsal-ok refused" "$(gt '{"tool_name":"Write","tool_input":{"file_path":"'"$REPO"'/.claude/logs/.rehearsal-ok","content":"{}"}}')" 2
  assert_eq "printf > .migrate-token refused" "$(gt '{"tool_name":"Bash","tool_input":{"command":"printf RUNX > .claude/logs/.migrate-token"}}')" 2
  assert_eq "cat .rehearsal-ok allowed" "$(gt '{"tool_name":"Bash","tool_input":{"command":"cat .claude/logs/.rehearsal-ok"}}')" 0
  assert_eq "showmigrations allowed" "$(gt '{"tool_name":"Bash","tool_input":{"command":"cmd.exe /c \"venv\\Scripts\\python.exe manage.py showmigrations documents\""}}')" 0
}
s_fix1_happy_path() {
  begin fix1-happy-path-marker-then-token-then-p5; make_v4_repo "allowed documents/0004" READY_FOR_CODE
  export FAKE_PSQL_MIGRATED="$WORK/$SCENARIO/migrated" FAKE_PSQL_ROWS_AFTER="$WORK/$SCENARIO/rows-after"
  printf 'public.django_migrations\t11\npublic.documents_printed\t3\npublic.products_product\t7\npublic.documents_feature\t1\n' > "$FAKE_PSQL_ROWS_AFTER"
  queue exec_v4_mig_seed mig_approve p5_v4_ok review_accept_notag
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_eq "kinds" "$(kinds)" "kind=exec action=exec_v4_mig_seed model=opus;kind=migarb action=mig_approve model=opus;kind=p5 action=p5_v4_ok model=opus;kind=review action=review_accept_notag model=opus;"
  local order; order="$(printf '%s\n' "$OUT" | grep -n -E 'dev-state: sharwa_db — probe ok|db-backup: ok|rehearsal: ok|token written|dev-state: sharwa_db shows \[X\]' | cut -d: -f1 | tr '\n' ' ')"
  assert_eq "five steps logged" "$(printf '%s' "$order" | wc -w)" 5
  assert_eq "order: dev-state ⇒ backup ⇒ rehearsal ⇒ token ⇒ dev [X]" "$(printf '%s\n' $order | sort -n | tr '\n' ' ')" "$order"
  assert_has "dev-state before the token" "$OUT" "dev-state: sharwa_db — probe ok, the approved migrations are [ ] (unapplied) before the token"
  assert_has "cmd.exe with set DB_NAME" "$(cat "$WORK/$SCENARIO/cmd.log")" "set DB_NAME=test_sharwa_db&& set PYTHONIOENCODING=utf-8&& venv\\Scripts\\python.exe -X utf8 manage.py migrate_schemas documents 0004_fake --noinput --tenant"
  assert_has "reverse to the previous migration" "$(cat "$WORK/$SCENARIO/dj.log")" "db=test_sharwa_db migrate_schemas documents 0003_x --noinput --tenant"
  assert_eq "test migrate commands: apply, reverse, re-apply" "$(grep -c '^db=test_sharwa_db migrate_schemas' "$WORK/$SCENARIO/dj.log")" 3
  assert_eq "probe first on the test database" "$(grep '^db=test_sharwa_db' "$WORK/$SCENARIO/dj.log" | sed -n 1p)" "db=test_sharwa_db probe"
  assert_eq "the dev database migrated once, by the P-5 step" "$(grep -c '^db=sharwa_db migrate_schemas' "$WORK/$SCENARIO/dj.log")" 1
  assert_eq "tenant listings through all_tenants_command" "$(grep -c 'db=test_sharwa_db all_tenants_command showmigrations documents' "$WORK/$SCENARIO/dj.log")" 4
  local rj; rj="$(ls "$REPO"/.claude/logs/*_rehearsal.json | sed -n 1p)"
  assert_has "result: three states" "$(python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(sorted(d["states"]), d["states"]["reverse"])' "$rj")" "['apply', 'initial', 'reapply', 'reverse'] {'documents/0004_fake': [' ']}"
  assert_has "result: django_migrations grew" "$(cat "$rj")" '"django_migrations_added": 1'
  assert_has "marker seen by the P-5 step (probe + states)" "$(cat "$CALLS")" '"by": "rehearsal-run"'
  assert_has "P-5 prompt without step (a)" "$(cat "$CALLS")" "p5-prompt-has-rehearsal-steps: 0"
  assert_eq "marker removed after the step" "$([[ -e "$REPO/.claude/logs/.rehearsal-ok" ]] && echo yes || echo no)" no
  assert_eq "token removed after the step" "$([[ -e "$REPO/.claude/logs/.migrate-token" ]] && echo yes || echo no)" no
}
s_fix1_probe_dev() {
  begin fix1-probe-reaches-dev-no-migrate; make_v4_repo "allowed documents/0004" READY_FOR_CODE
  export FAKE_PROBE_NAME=sharwa_db FAKE_PSQL_MIGRATED="$WORK/$SCENARIO/migrated"
  queue exec_v4_mig_seed mig_approve
  run_v4 --autonomous --max-tasks 1
  assert_has "rehearsal failed at the probe" "$OUT" "rehearsal: FAILED at probe"
  assert_has "MIGRATION-REJECTED" "$OUT" "AUTO-RULE (MIGRATION-REJECTED)"
  assert_has "reason in HANDOFF.md" "$(cat "$REPO/HANDOFF.md")" "البروفة على قاعدة الاختبار (أجرتها الحلقة) فشلت عند probe"
  assert_eq "no migrate_schemas at all" "$(grep -c 'migrate_schemas' "$WORK/$SCENARIO/dj.log")" 0
  assert_eq "no p5 call" "$(grep -c 'kind=p5' "$CALLS")" 0
  assert_eq "no marker" "$([[ -e "$REPO/.claude/logs/.rehearsal-ok" ]] && echo yes || echo no)" no
  assert_eq "no token" "$([[ -e "$REPO/.claude/logs/.migrate-token" ]] && echo yes || echo no)" no
  assert_eq "status NEEDS_FIX" "$(hstatus)" NEEDS_FIX
}
s_fix1_reverse_noop() {
  begin fix1-still-applied-after-reverse; make_v4_repo "allowed documents/0004" READY_FOR_CODE
  export FAKE_REVERSE_NOOP=1 FAKE_PSQL_MIGRATED="$WORK/$SCENARIO/migrated"
  queue exec_v4_mig_seed mig_approve
  run_v4 --autonomous --max-tasks 1
  assert_has "failed after the reverse" "$OUT" "rehearsal: FAILED at showmigrations-after-reverse"
  assert_has "MIGRATION-REJECTED" "$OUT" "AUTO-RULE (MIGRATION-REJECTED)"
  assert_eq "no p5 call" "$(grep -c 'kind=p5' "$CALLS")" 0
  assert_eq "no marker" "$([[ -e "$REPO/.claude/logs/.rehearsal-ok" ]] && echo yes || echo no)" no
  assert_eq "the dev database untouched" "$(grep -c '^db=sharwa_db migrate_schemas' "$WORK/$SCENARIO/dj.log")" 0
}
s_fix1_identical_snapshots() {
  begin fix1-identical-snapshots-are-not-evidence; make_v4_repo "allowed documents/0004" READY_FOR_CODE
  queue exec_v4_mig_seed mig_approve        # FAKE_PSQL_MIGRATED unset: the snapshots stay identical
  run_v4 --autonomous --max-tasks 1
  assert_has "failed at the comparison" "$OUT" "rehearsal: FAILED at compare"
  assert_has "positive-evidence reason" "$(cat "$REPO/HANDOFF.md")" "no django_migrations row was added"
  assert_eq "no p5 call" "$(grep -c 'kind=p5' "$CALLS")" 0
  assert_eq "no marker" "$([[ -e "$REPO/.claude/logs/.rehearsal-ok" ]] && echo yes || echo no)" no
  # the tool on its own: two identical snapshots ⇒ not ok, and rehearsal-register never writes the marker
  local d="$WORK/$SCENARIO" r
  printf '{"db": "test_x", "tables": {"public.django_migrations": 9}, "columns": {}}' > "$d/s.json"
  printf '{"files": []}' > "$d/scan.json"
  r="$(python3 -I "$TOOL" --repo "$REPO" rehearsal-register --before "$d/s.json" --after "$d/s.json" --scan-json "$d/scan.json" --run-id X)"
  assert_has "register: identical ⇒ ok false" "$r" '"ok": false'
  assert_eq "register: no marker" "$([[ -e "$REPO/.claude/logs/.rehearsal-ok" ]] && echo yes || echo no)" no
}
s_fix1_dev_already_applied() {
  begin fix1-dev-written-outside-the-token; make_v4_repo "allowed documents/0004" READY_FOR_CODE
  mkdir -p "$WORK/$SCENARIO/migstate"; printf '#init documents\ndocuments/0003_x\ndocuments/0004_fake\n' > "$WORK/$SCENARIO/migstate/sharwa_db"
  queue exec_v4_mig_seed mig_approve
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 1
  assert_has "circuit breaker" "$(state stop_reason)" "قاعدة التطوير كُتبت خارج الرمز"
  assert_has "names the migration" "$(state stop_reason)" "documents/0004_fake"
  assert_eq "no dump" "$(ls "$REPO/.claude/logs/backup/db/" 2>/dev/null | wc -l)" 0
  assert_eq "no rehearsal" "$(grep -c '^db=test_sharwa_db' "$WORK/$SCENARIO/dj.log")" 0
  assert_eq "no p5 call" "$(grep -c 'kind=p5' "$CALLS")" 0
}
s_fix1_dev_not_migrated() {
  begin fix1-cleared-but-dev-not-migrated; make_v4_repo "allowed documents/0004" READY_FOR_CODE
  export FAKE_P5_SKIP_DEV=1 FAKE_PSQL_MIGRATED="$WORK/$SCENARIO/migrated" FAKE_PSQL_ROWS_AFTER="$WORK/$SCENARIO/rows-after"
  printf 'public.django_migrations\t11\npublic.documents_printed\t3\npublic.products_product\t7\npublic.documents_feature\t1\n' > "$FAKE_PSQL_ROWS_AFTER"
  queue exec_v4_mig_seed mig_approve p5_v4_ok
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 1
  assert_has "breaker after step (b)" "$(state stop_reason)" "the development database does not show [X]"
}
s_fix1_leftover_and_scope() {
  begin fix1-leftover-reversed-and-scope; make_v4_repo "allowed documents/0004" READY_FOR_CODE
  export FAKE_PSQL_MIGRATED="$WORK/$SCENARIO/migrated" FAKE_PSQL_ROWS_AFTER="$WORK/$SCENARIO/rows-after"
  printf 'public.django_migrations\t11\npublic.documents_printed\t3\npublic.products_product\t7\npublic.documents_feature\t1\n' > "$FAKE_PSQL_ROWS_AFTER"
  # an earlier failed round left documents/0004 applied on the TEST database (not on dev)
  mkdir -p "$WORK/$SCENARIO/migstate"; printf '#init documents\ndocuments/0003_x\ndocuments/0004_fake\n' > "$WORK/$SCENARIO/migstate/test_sharwa_db"
  queue exec_v4_mig_seed mig_approve p5_v4_ok review_accept_notag
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 0
  assert_has "leftover reversed first" "$(cat "$REPO"/.claude/logs/*_rehearsal.json)" '"leftover_reversed": ["documents/0004_fake"]'
  assert_eq "test migrate commands: leftover reverse + apply, reverse, re-apply" "$(grep -c '^db=test_sharwa_db migrate_schemas' "$WORK/$SCENARIO/dj.log")" 4
  # --shared / --tenant / both from SHARED_APPS / TENANT_APPS
  local sc; sc="$(python3 -I -c '
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("ht", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
s = m.settings_scope(sys.argv[2], "apps/sharwa-saas")
print(s["billing"], s["documents"], s["auth"])' "$TOOL" "$REPO")"
  assert_eq "scope shared / tenant / both" "$sc" "shared tenant both"
  v4env; export FAKE_NO_TENANTS=1
  local st; st="$(cd "$REPO" && python3 -I "$TOOL" --repo "$REPO" migration-state --db dev --scan-json "$(ls "$REPO"/.claude/logs/*_migscan.json | sed -n 1p)" --expect applied)"
  v4unenv
  assert_has "no tenant listed ⇒ not ok (fail closed)" "$st" '"ok": false'
  assert_has "no tenant listed ⇒ error" "$st" "not listed"
}
s_fix1_loop_text() {
  begin fix1-loop-text; make_v4_repo "none" READY_FOR_CODE
  local f="$REPO/.claude/handoff-loop.sh" body
  body="$(sed -n '/^p5_prompt_auto() {/,/^}/p' "$f")"
  assert_not_has "p5_prompt_auto: no rehearsal-snapshot" "$body" "rehearsal-snapshot"
  assert_not_has "p5_prompt_auto: no DB_NAME=test_ instruction" "$body" "set DB_NAME=test_"
  assert_has "p5_prompt_auto: (a) done by the loop" "$body" "was run by the loop itself"
  assert_has "p5_prompt_auto: (b) kept" "$body" "(b) migrate_schemas on the development database"
  assert_has "p5_prompt_auto: (e) kept" "$body" "(e) Commit the task"
  assert_not_has "guard: no DB_NAME=test_ shortcut" "$(cat "$REPO/.claude/loop-guard.sh" | grep -v '^#')" 'DB_NAME\s*=\s*'
}
V4FIX1=(s_fix1_guard s_fix1_happy_path s_fix1_probe_dev s_fix1_reverse_noop s_fix1_identical_snapshots s_fix1_dev_already_applied
        s_fix1_dev_not_migrated s_fix1_leftover_and_scope s_fix1_loop_text)

# ══ v4-fix2: scope_added paths (one valid_repo_path) and DEFERRED-OWNER display (part of --v4) ══════════════════
s_v4fix2_unit() {
  begin v4fix2-unit
  OUT="$(cd "$HERE/.." && HANDOFF_TOOL="$TOOL" python3 -W ignore -m unittest tests.test_tool_v4fix2 2>&1)"; RC=$?
  assert_eq "v4-fix2 unittest exit" "$RC" 0
  assert_has "v4-fix2 unittest summary" "$(printf '%s' "$OUT" | tail -n 3)" "OK"
}
s_v4fix2_approve_next_route() {
  begin v4fix2-approve-scope-added-next-route; make_v4_repo "none" READY_FOR_CODE
  local route='apps/sharwa-front/src/app/api/bff/ai-actions/[...path]/route.ts'
  FAKE_SCOPE_ADD="$route"; FAKE_V4_FILES="$route"; FAKE_KEEP_S3=1; FAKE_HANDOFF_SNAPS="$WORK/$SCENARIO/snaps"
  export FAKE_SCOPE_ADD FAKE_V4_FILES FAKE_KEEP_S3 FAKE_HANDOFF_SNAPS
  queue exec_v4_full dlg1_approve exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1
  unset FAKE_KEEP_S3 FAKE_HANDOFF_SNAPS
  assert_eq "exit" "$RC" 0
  assert_eq "kinds" "$(kinds)" "kind=exec action=exec_v4_full model=opus;kind=delegate1 action=dlg1_approve model=opus;kind=exec action=exec_v4_ok model=opus;kind=closer action=closer_accept model=opus;"
  assert_not_has "verdict accepted" "$OUT" "scope_added must be a list of repo-relative paths"
  assert_not_has "not denied" "$OUT" "AUTO-RULE (DENIED)"
  assert_has "APPROVE applied" "$OUT" "APPLIED BLOCKED X-8.1 as AUTO-OPUS APPROVE"
  assert_has "decision record keeps scope_added" "$(drec X-8.1 scope_added)" "$route"
  assert_eq "scope line written (HANDOFF.md before the closer)" "$(grep -cF -- "النطاق المضاف:** \`$route\`" "$WORK/$SCENARIO"/snaps/*_closer.md)" 1
  assert_eq "the route was committed" "$(cd "$REPO" && git log --name-only --format= | grep -cxF -- "$route")" 1
  assert_not_has "gate item 5 passed" "$OUT" "خارج النطاق"
  assert_has "gate item 5 passed with the added path" "$(cat "$REPO"/.claude/logs/*_gate.json)" '"5": {"ok": true, "reason": "3 مساراً كلها في النطاق (6 نمطاً + 1 مضافاً)"}'
  assert_eq "tasks_done" "$(state tasks_done)" 1
}

V4=(s_v4fix2_unit s_v4fix2_approve_next_route s_v4_tool_unit s_v4_flags s_v4_guard s_v4_gate_self_accepted s_v4_gate_fails s_v4_gate_scope s_v4_review_modes s_v4_decisions
    s_v4_escalation s_v4_migrations s_v4_owner_p5 s_v4_preflight s_v4_power_and_control s_v4_server s_v4_literal_v32)

V32FIX=(s_fix_tool_tags_and_normalize s_fix_normalize_then_decide s_fix_no_sha_stops s_fix_apply_fail_reuse s_fix_stale_verdict_ignored
        s_fix_dry_run_defective s_fix_after_tag_check)

V32=(s_v32_tool_unit s_v32_fix_zero_and_scope s_v32_t4_budget_534 s_v32_t5_budget_refused s_v32_t6_second_budget s_v32_opus_live_calls_escalate
     s_v32_t7_stop_point s_v32_t8_p5_unchanged s_v32_t9_decision_note s_v32_t10_no_delegation s_v32_dry_run_budget)

PROBE=(s_probe_timeout_then_ok s_probe_limit_then_available s_probe_error s_probe_flag_validation)

# ══ v4-fix3: one implementer session per task (--resume), close in the session, wait outside, reuse, journal, map, brief ══
fx3env() { export FAKE_PROMPT_DIR="$WORK/$SCENARIO/prompts"; }
fx3unenv() { unset FAKE_PROMPT_DIR FAKE_RESUME_FAIL FAKE_CONTEXT_TOKENS FAKE_JOURNAL FAKE_CLOSE_EDIT FAKE_COMMIT_AFTER_REG FAKE_PSQL_CONN FAKE_REG_SECONDS; }
callblk() {   # callblk <n> — the n-th model call of calls.log (probes excluded; a failed --resume is a call of its own)
  python3 -I - "$CALLS" "$1" <<'PY'
import sys
blocks = []
for ln in open(sys.argv[1], encoding="utf-8"):
    if ln.startswith("  "):
        if blocks and blocks[-1] is not None: blocks[-1].append(ln)
    elif "\tprobe\t" in ln:
        blocks.append(None)
    else:
        blocks.append([ln])
blocks = [b for b in blocks if b is not None]
n = int(sys.argv[2])
print("".join(blocks[n - 1]) if 0 < n <= len(blocks) else "<no call %d>" % n)
PY
}
sid_of() { callblk "$1" | sed -n 's/^  resumed: //p'; }
prompt_of() { cat "$WORK/$SCENARIO/prompts/"$(printf '%03d' "$1")_*.txt 2>/dev/null; }
first_sid() { head -n 1 "$CALLS.sessions" | cut -f1; }
steps() { cat "$REPO"/.claude/logs/*_steps.jsonl 2>/dev/null; }

s_fix3_unit() {
  begin fix3-unit
  OUT="$(cd "$HERE/.." && HANDOFF_TOOL="$TOOL" python3 -W ignore -m unittest tests.test_tool_v4fix3 2>&1)"; RC=$?
  assert_eq "v4-fix3 unittest exit" "$RC" 0
  assert_has "v4-fix3 unittest summary" "$(printf '%s' "$OUT" | tail -n 3)" "OK"
  OUT="$(cd "$HERE/.." && LOOP_SRC="$LOOP_SRC" .venv/bin/python -W ignore -m unittest tests.test_server_v4fix3 2>&1)"; RC=$?
  assert_eq "v4-fix3 server unittest exit" "$RC" 0
  assert_has "v4-fix3 --help" "$(bash "$LOOP_SRC" --help)" "--resume-across-tasks on|off"
}
s_fix3_decision_resume() {
  begin fix3-decision-decided-then-resumed; make_v4_repo "none" READY_FOR_CODE; fx3env
  queue exec_v4_full dlg1_approve exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1; fx3unenv
  assert_eq "exit" "$RC" 0
  assert_eq "kinds" "$(kinds)" "kind=exec action=exec_v4_full model=opus;kind=delegate1 action=dlg1_approve model=opus;kind=exec action=exec_v4_ok model=opus;kind=closer action=closer_accept model=opus;"
  assert_has "first exec: a new session" "$(callblk 1)" "new-session: 1"
  assert_eq "second exec resumes the first session" "$(sid_of 3)" "$(first_sid)"
  assert_not_has "second exec: no COMMON_RULES" "$(callblk 3)" "prompt-has-common-rules"
  assert_has "the guard hook rides on the resumed call" "$(callblk 3)" "loop-guard.sh"
  assert_has "with the role" "$(callblk 3)" "--role"
  assert_has "resume message: the decision" "$(prompt_of 3)" "حُسم X-8.1"
  assert_has "resume message: the rules line" "$(prompt_of 3)" "القواعد التي قرأتها في أول الجلسة ما زالت ملزمة"
  assert_has "resume message: the protocol word" "$(prompt_of 3)" "تسليم: نفّذ — استئناف جلسة المنفّذ"
  assert_eq "resume message is short" "$(( $(prompt_of 3 | wc -m) < 1500 ))" 1
  assert_eq "the delegate never resumes" "$(callblk 2 | grep -c 'resumed:')" 0
  assert_has "the delegate reads the brief" "$(callblk 2)" "prompt-has-brief: 1"
  assert_eq "brief ≤ 250 lines" "$(( $(wc -l < "$(ls "$REPO"/.claude/logs/*_brief_arbiter.md | head -n 1)") <= 250 ))" 1
  assert_has "brief carries the decision block" "$(cat "$REPO"/.claude/logs/*_brief_arbiter.md)" "OWNER-DECISION: X-8.1"
  assert_eq "the close resumes the same session" "$(sid_of 4)" "$(first_sid)"
  assert_has "close message" "$(prompt_of 4)" "البوابة الآلية مرّت عند"
  assert_has "steps: resumed recorded" "$(steps)" '"resumed": 1'
  assert_has "steps: session_id recorded" "$(steps)" '"session_id": "'"$(first_sid)"'"'
  assert_has "steps: cache tokens recorded" "$(steps)" '"cache_read_tokens": '
  assert_has "steps: tool calls recorded" "$(steps)" '"tool_calls": 1'
  assert_has "state: exec_session" "$(cat "$REPO/.claude/logs/loop-state.json")" "$(first_sid)"
  assert_has "summary: sessions" "$(cat "$REPO"/.claude/logs/*_summary.md)" "الاستئنافات: 2"
}
s_fix3_needs_fix_resume() {
  begin fix3-needs-fix-then-resumed; make_v4_repo "none" READY_FOR_CODE; fx3env
  queue exec_v4_fail exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1; fx3unenv
  assert_eq "exit" "$RC" 0
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_eq "NEEDS_FIX round resumes the session" "$(sid_of 2)" "$(first_sid)"
  assert_has "round message" "$(prompt_of 2)" "الجولة 2: البنود في §4 من HANDOFF.md. أصلحها وحدها."
}
s_fix3_regression_launched() {
  begin fix3-regression-launched-wait-outside; make_v4_repo "none" READY_FOR_CODE; fx3env; export FAKE_REG_SECONDS=3
  queue exec_v4_launch exec_v4_complete closer_accept
  run_v4 --autonomous --max-tasks 1; fx3unenv
  assert_eq "exit" "$RC" 0
  assert_eq "kinds" "$(kinds)" "kind=exec action=exec_v4_launch model=opus;kind=exec action=exec_v4_complete model=opus;kind=closer action=closer_accept model=opus;"
  assert_has "the loop waits without a model" "$OUT" "regression (exec): the step ended while"
  assert_has "launch-and-end rule in the first prompt" "$(prompt_of 1)" "REGRESSION-LAUNCHED:"
  assert_not_has "no in-session waiting rule" "$(prompt_of 1)" "انتظر داخل الجلسة نفسها"
  assert_eq "completion resumes the session" "$(sid_of 2)" "$(first_sid)"
  assert_has "completion message" "$(prompt_of 2)" "الانحدار انتهى: "
  assert_has "steps: wait-regression" "$(steps)" '"role": "wait-regression"'
  assert_eq "tag set" "$(cd "$REPO" && git tag -l 'rp/027-08-fake-after')" "rp/027-08-fake-after"
}
s_fix3_resume_failed() {
  begin fix3-resume-failed-new-session; make_v4_repo "none" READY_FOR_CODE; fx3env; export FAKE_RESUME_FAIL=1
  queue exec_v4_fail exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1; fx3unenv
  assert_eq "exit" "$RC" 0
  assert_eq "kinds" "$(kinds)" "kind=exec action=exec_v4_fail model=opus;kind=exec action=exec_v4_ok model=opus;kind=closer action=closer_accept model=opus;"
  assert_has "the resume was tried" "$(callblk 2)" "resume-failed="
  assert_has "then a new session" "$(callblk 3)" "new-session: 1"
  assert_has "with the full prompt" "$(callblk 3)" "prompt-has-common-rules: 1"
  assert_has "and the previous session line" "$(callblk 3)" "prompt-has-previous-session: 1"
  assert_has "logged" "$OUT" "did not run (exit 1, resume-failed)"
  assert_has "close: resume failed ⇒ the closer session" "$(callblk 5)" "new-session: 1"
  assert_has "closer prompt (fallback)" "$(prompt_of 3)" "Role: closer"
  assert_eq "tasks_done" "$(state tasks_done)" 1
}
s_fix3_escalation() {
  begin fix3-escalation-new-fable-session; make_v4_repo "none" READY_FOR_CODE; fx3env
  queue exec_v4_fail exec_v4_fail exec_v4_ok review_accept_notag
  run_v4 --autonomous --max-tasks 1; fx3unenv
  assert_eq "exit" "$RC" 0
  assert_eq "round 2 resumes" "$(sid_of 2)" "$(first_sid)"
  assert_has "round 3 (Fable): a new session" "$(callblk 3)" "new-session: 1"
  assert_has "round 3 model" "$(callblk 3)" "model=claude-fable-5-2"
  assert_has "reason logged" "$OUT" "a new session (escalation (opus ⇒ claude-fable-5-2))"
  assert_has "reviewer: a new session" "$(callblk 4)" "new-session: 1"
  assert_not_has "reviewer argv: no --resume" "$(callblk 4)" "--resume"
}
s_fix3_context_cap() {
  begin fix3-context-cap-new-session; make_v4_repo "none" READY_FOR_CODE; fx3env; export FAKE_CONTEXT_TOKENS=50000
  queue exec_v4_fail exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1 --resume-max-context-tokens 1000; fx3unenv
  assert_eq "exit" "$RC" 0
  assert_has "over the cap ⇒ a new session" "$(callblk 2)" "new-session: 1"
  assert_has "reason" "$OUT" "a new session (context 50000 > 1000)"
  assert_has "the close falls back to the closer" "$(kinds)" "kind=closer action=closer_accept"
  assert_has "steps: the reason" "$(steps)" '"new_session_reason": "context 50000 > 1000"'
}
s_fix3_close_edit() {
  begin fix3-close-edits-code-no-tag; make_v4_repo "none" READY_FOR_CODE; fx3env; export FAKE_CLOSE_EDIT=1
  queue exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1; fx3unenv
  assert_has "post-close-check failed" "$OUT" "post-close-check: FAILED"
  assert_eq "no -after tag" "$(cd "$REPO" && git tag -l 'rp/027-08-fake-after')" ""
  assert_eq "HANDOFF.md back on task 8" "$(python3 -I "$TOOL" --repo "$REPO" --field task_no read)" 8
  assert_has "AUTO-RULE GATE-FAILED" "$(cat "$REPO/.claude/logs/decisions.jsonl")" "تعديل بعد البوابة"
  assert_has "NEEDS_FIX" "$OUT" "AUTO-RULE (GATE-FAILED): تعديل بعد البوابة — NEEDS_FIX"
  assert_not_has "memory restored" "$(cat "$REPO/.claude/MEMORY.md")" "فخ بيئي من المهمة 8"
  assert_eq "tasks_done" "$(state tasks_done)" 0
}
s_fix3_sensitive_reuse() {
  begin fix3-sensitive-new-reviewer-reuses-exec-regression; make_v4_repo "allowed documents/0004" READY_FOR_CODE; fx3env
  queue exec_v4_ok review_accept_notag
  run_v4 --autonomous --max-tasks 1; fx3unenv
  assert_eq "exit" "$RC" 0
  assert_eq "kinds" "$(kinds)" "kind=exec action=exec_v4_ok model=opus;kind=review action=review_accept_notag model=opus;"
  assert_has "reviewer: a new session" "$(callblk 2)" "new-session: 1"
  assert_not_has "reviewer argv: no --resume" "$(callblk 2)" "--resume"
  assert_has "reuse=true ⇒ no full regression" "$(callblk 2)" "prompt-has-reuse: 1"
  assert_has "reuse logged" "$OUT" "reviewer: reuses the full regression of the exec step"
  assert_has "tag set" "$(cd "$REPO" && git tag -l 'rp/027-08-fake-after')" "rp/027-08-fake-after"
  assert_has "pins-check on the exec regression" "$OUT" "pins-check: ok"
  for how in code docs; do
    begin "fix3-head-after-regression-$how"; make_v4_repo "allowed documents/0004" READY_FOR_CODE; fx3env; export FAKE_COMMIT_AFTER_REG=$how
    queue exec_v4_ok review_accept_notag
    run_v4 --autonomous --max-tasks 1; fx3unenv
    assert_eq "exit" "$RC" 0
    if [[ "$how" == code ]]; then
      assert_not_has "HEAD changed by code ⇒ no reuse" "$(callblk 2)" "prompt-has-reuse"
      assert_has "logged" "$OUT" "reviewer: no reusable full regression"
    else
      assert_has "docs-only commits ⇒ reuse" "$(callblk 2)" "prompt-has-reuse: 1"
    fi
  done
}
s_fix3_preflight_conn() {
  begin fix3-preflight-available-connections; make_v4_repo "none" READY_FOR_CODE
  export FAKE_PSQL_CONN=19; run_v4 --autonomous --max-tasks 1 --dry-run; unset FAKE_PSQL_CONN
  assert_eq "19 used of 100 ⇒ passes" "$RC" 0
  assert_has "item 5" "$OUT" "المتاح 78 = max_connections 100 − المحجوزة 3 − المستعملة 19"
  assert_has "dry-run sizes" "$OUT" "dry-run (v4-fix3): prompt sizes in characters — first="
  assert_eq "no model call" "$(grep -c 'action=' "$CALLS")" 0
  begin fix3-preflight-too-few-connections; make_v4_repo "none" READY_FOR_CODE
  export FAKE_PSQL_CONN=70; run_v4 --autonomous --max-tasks 1 --dry-run; unset FAKE_PSQL_CONN
  assert_eq "70 used of 100 ⇒ fails" "$RC" 1
  assert_has "reason" "$(state stop_reason)" "الاتصالات المتاحة 27 < 30"
}
s_fix3_journal() {
  local mode
  for mode in bad long; do
    begin "fix3-journal-$mode-repaired"; make_v4_repo "none" READY_FOR_CODE; fx3env; export FAKE_JOURNAL=$mode
    queue exec_v4_ok closer_accept journal_fix
    run_v4 --autonomous --max-tasks 1; fx3unenv
    assert_eq "exit" "$RC" 0
    assert_eq "tasks_done" "$(state tasks_done)" 1
    assert_has "journal-check failed" "$OUT" "journal-check: FAILED"
    assert_has "repair resumes the session that accepted" "$(callblk 3)" "resumed: $(first_sid)"
    assert_has "repaired, no stop" "$OUT" "journal-check: ok after the repair"
  done
  begin fix3-journal-written-at-acceptance; make_v4_repo "none" READY_FOR_CODE
  queue exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1
  assert_has "journal-check ok" "$OUT" "journal-check: ok — .claude/logs/027-x_journal.md"
  assert_has "close message asks for the journal" "$(cat "$REPO"/.claude/logs/*_close.log)" "## 5. ما تحتاجه المهمة التالية"
  assert_has "exec prompt: journal missing ⇒ build it" "$(cat "$REPO"/.claude/logs/*_exec.log)" "Spec journal missing (v4-fix3"
  assert_has "spec map regenerated before the new session" "$OUT" "spec-map: .claude/logs/027-x_map.md"
}
s_fix3_guard() {
  begin fix3-guard-journal; make_v4_repo "none" READY_FOR_CODE
  local g="$REPO/.claude/loop-guard.sh" j=".claude/logs/027-x_journal.md"
  gr() { printf '%s' "$2" | bash "$g" --run-id RUNX --repo "$REPO" --role "$1" >/dev/null 2>&1; echo $?; }
  local w='{"tool_name":"Write","tool_input":{"file_path":"'"$j"'","content":"x"}}'
  assert_eq "exec may create the missing journal" "$(gr exec "$w")" 0
  assert_eq "arbiter (delegate) refused" "$(gr arbiter "$w")" 2
  assert_eq "complete refused" "$(gr complete "$w")" 2
  assert_eq "arbiter bash redirect refused" "$(gr arbiter '{"tool_name":"Bash","tool_input":{"command":"echo x > '"$j"'"}}')" 2
  assert_eq "arbiter may read it" "$(gr arbiter '{"tool_name":"Bash","tool_input":{"command":"cat '"$j"'"}}')" 0
  : > "$REPO/$j"
  assert_eq "review allowed" "$(gr review "$w")" 0
  assert_eq "close (the implementer's closing) allowed" "$(gr close "$w")" 0
  assert_eq "closer allowed" "$(gr closer "$w")" 0
  assert_eq "exec refused once it exists" "$(gr exec "$w")" 2
  assert_has "refusal logged" "$(cat "$REPO/.claude/logs/loop-guard.log")" "never by a arbiter session (v4-fix3)"
}
fx3_plain_tasks='# tasks (fake v4-fix3)
## المهمة 8 — مهمة وهمية 8
- [ ] T060 عمل
## المهمة 9 — مهمة وهمية 9
- [ ] T068 عمل
## المهمة 10 — بلا هجرة
- [ ] T080 عمل
'
s_fix3_across() {
  local mode
  for mode in on off; do
    begin "fix3-across-tasks-$mode-non-sensitive"; V4_TASKS="$fx3_plain_tasks" make_v4_repo "none" READY_FOR_CODE; fx3env
    printf '# fake\n' > "$REPO/.claude/SENSITIVE_TASKS"
    queue exec_v4_ok closer_accept exec_v4_ok closer_accept
    run_v4 --autonomous --max-tasks 2 --resume-across-tasks "$mode"; fx3unenv
    assert_eq "exit" "$RC" 0
    assert_eq "tasks_done" "$(state tasks_done)" 2
    if [[ "$mode" == on ]]; then
      assert_eq "task 9 resumes the session of task 8" "$(sid_of 3)" "$(first_sid)"
      assert_has "across message" "$(prompt_of 3)" "المهمة 9 صارت READY_FOR_CODE في HANDOFF.md"
      assert_has "steps: resumed_across_tasks" "$(steps)" '"resumed_across_tasks": 1'
    else
      assert_has "off ⇒ a new session" "$(callblk 3)" "new-session: 1"
      assert_not_has "steps: never across" "$(steps)" '"resumed_across_tasks": 1'
    fi
  done
  begin fix3-across-tasks-on-sensitive-next; make_v4_repo "none" READY_FOR_CODE; fx3env
  queue exec_v4_ok closer_accept exec_v4_ok review_accept_notag
  run_v4 --autonomous --max-tasks 2 --resume-across-tasks on; fx3unenv
  assert_eq "exit" "$RC" 0
  assert_has "sensitive next task ⇒ a new session" "$(callblk 3)" "new-session: 1"
  assert_has "reason" "$OUT" "resume-across-tasks: a new session for"
  begin fix3-across-tasks-needs-autonomous; make_repo "" READY_FOR_CODE
  run_loop --resume-across-tasks on --max-tasks 1
  assert_eq "refused without --autonomous" "$RC" 2
}
V4FIX3=(s_fix3_unit s_fix3_guard s_fix3_decision_resume s_fix3_needs_fix_resume s_fix3_regression_launched s_fix3_resume_failed
        s_fix3_escalation s_fix3_context_cap s_fix3_close_edit s_fix3_sensitive_reuse s_fix3_preflight_conn s_fix3_journal s_fix3_across)

# ── v4-fix4: one regression per task, a fixed task identity, a light HANDOFF.md ─────────────────────────────
fx4unenv() { fx3unenv; unset FAKE_RELAUNCH FAKE_RELAUNCH_FLAGS FAKE_REG_FAIL_ONCE FAKE_MARKS_EXTRA FAKE_RETITLE_TASK; }
gate_json() { cat "$(ls -1t "$REPO"/.claude/logs/*_task8_r*_gate.json 2>/dev/null | head -n 1)" 2>/dev/null; }
summary_md() { cat "$REPO"/.claude/logs/*_summary.md 2>/dev/null; }
s_fix4_unit() {
  begin fix4-unit
  assert_eq "bash -n loop" "$(bash -n "$LOOP_SRC" 2>&1; echo $?)" 0
  assert_eq "py_compile tool" "$(python3 -I -m py_compile "$TOOL" 2>&1; echo $?)" 0
  OUT="$(cd "$HERE/.." && HANDOFF_TOOL="$TOOL" python3 -W ignore -m unittest tests.test_tool_v4fix4 2>&1)"; RC=$?
  assert_eq "v4-fix4 unittest exit" "$RC" 0
  assert_has "v4-fix4 unittest summary" "$(printf '%s' "$OUT" | tail -n 3)" "OK"
}
s_fix4_marks_gate() {   # the 028/17 pattern, no reviewer: green regression ⇒ a ticks commit ⇒ no second regression ⇒ the gate accepts
  begin fix4-marks-after-green-gate; make_v4_repo "none" READY_FOR_CODE; fx3env; export FAKE_REG_SECONDS=3
  queue exec_v4_launch exec_v4_marks closer_accept
  run_v4 --autonomous --max-tasks 1; fx4unenv
  assert_eq "exit" "$RC" 0
  assert_eq "kinds" "$(kinds)" "kind=exec action=exec_v4_launch model=opus;kind=exec action=exec_v4_marks model=opus;kind=closer action=closer_accept model=opus;"
  assert_eq "one completion session" "$(grep -c 'one completion session of the exec step' "$REPO"/.claude/logs/*_loop.log)" 1
  assert_not_has "no stop for a second regression" "$OUT" "ended again"
  assert_has "rule in the first prompt" "$(callblk 1)" "prompt-has-doc-drift-rule: 1"
  assert_has "rule in the completion message" "$(callblk 2)" "prompt-has-doc-drift-rule: 1"
  assert_has "gate ok" "$(gate_json)" '"ok": true'
  assert_has "gate drift files" "$(gate_json)" '"drift": ["apps/sharwa-front/specs/027-x/baseline/task-8.md", "apps/sharwa-front/specs/027-x/tasks.md"]'
  assert_has "gate item 2 names the drift" "$(gate_json)" "doc drift to"
  assert_has "gate item 4 accepted at the registered HEAD" "$(gate_json)" '"drift_items": {"2": '
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_eq "tag set" "$(cd "$REPO" && git tag -l 'rp/027-08-fake-after')" "rp/027-08-fake-after"
}
s_fix4_marks_review() {   # the same with a reviewer: it reuses the implementer's regression across the drift
  begin fix4-marks-after-green-review-reuse; make_v4_repo "none" READY_FOR_CODE; fx3env; export FAKE_REG_SECONDS=3
  queue exec_v4_launch exec_v4_marks review_accept_notag
  run_v4 --autonomous --max-tasks 1 --review on; fx4unenv
  assert_eq "exit" "$RC" 0
  assert_eq "kinds" "$(kinds)" "kind=exec action=exec_v4_launch model=opus;kind=exec action=exec_v4_marks model=opus;kind=review action=review_accept_notag model=opus;"
  assert_has "reviewer reuses the exec regression" "$OUT" "reviewer: reuses the full regression of the exec step"
  assert_has "reuse rule in the reviewer prompt" "$(callblk 3)" "prompt-has-reuse: 1"
  assert_eq "tasks_done" "$(state tasks_done)" 1
}
s_fix4_marks_code() {   # a code file in the commit after the regression ⇒ the old refusal
  begin fix4-code-after-green-gate-refuses; make_v4_repo "none" READY_FOR_CODE; fx3env; export FAKE_REG_SECONDS=3 FAKE_MARKS_EXTRA=src/task8_extra.py
  queue exec_v4_launch exec_v4_marks
  run_v4 --autonomous --max-tasks 1; fx4unenv
  assert_has "gate item 2 refused" "$(gate_json)" "والفرق ليس انحرافاً وثائقياً"
  assert_not_has "no drift accepted" "$(gate_json)" '"drift":'
  assert_has "GATE-FAILED" "$OUT" "AUTO-RULE (GATE-FAILED)"
}
s_fix4_second() {
  local c
  for c in a b unlisted docs third notfull; do
    begin "fix4-second-completion-$c"; make_v4_repo "none" READY_FOR_CODE; fx3env; export FAKE_REG_SECONDS=2
    case "$c" in
      a)        export FAKE_RELAUNCH=code; queue exec_v4_launch exec_v4_relaunch exec_v4_complete closer_accept ;;
      b)        export FAKE_RELAUNCH=same FAKE_REG_FAIL_ONCE=ai_support.tests.test_semantic_query_model
                printf '# HNSW (fake)\nai_support.tests.test_semantic_query_model\n' > "$REPO/.claude/KNOWN_FLAKY"
                queue exec_v4_launch exec_v4_relaunch exec_v4_complete closer_accept ;;
      unlisted) export FAKE_RELAUNCH=same FAKE_REG_FAIL_ONCE=ai_support.tests.test_semantic_query_model
                queue exec_v4_launch exec_v4_relaunch ;;
      docs)     export FAKE_RELAUNCH=docs; queue exec_v4_launch exec_v4_relaunch ;;
      third)    export FAKE_RELAUNCH=code; queue exec_v4_launch exec_v4_relaunch exec_v4_relaunch ;;
      notfull)  export FAKE_RELAUNCH=same FAKE_RELAUNCH_FLAGS="-ToolsOff -Labels ai_support" FAKE_REG_FAIL_ONCE=ai_support.tests.test_semantic_query_model
                printf 'ai_support.tests.test_semantic_query_model\n' > "$REPO/.claude/KNOWN_FLAKY"
                queue exec_v4_launch exec_v4_relaunch ;;
    esac
    run_v4 --autonomous --max-tasks 1; fx4unenv
    case "$c" in
      a|b)
        assert_eq "exit" "$RC" 0
        assert_has "allowed ($c)" "$OUT" "a second completion session is allowed — ($c)"
        assert_has "summary names it" "$(summary_md)" "## جلسات الإكمال الثانية (v4-fix4)"
        assert_has "summary reason ($c)" "$(summary_md)" "027-x#8 (exec): ($c)"
        assert_eq "two completion sessions" "$(grep -c 'one completion session of the exec step' "$REPO"/.claude/logs/*_loop.log)" 2
        assert_eq "tasks_done" "$(state tasks_done)" 1 ;;
      unlisted)
        assert_eq "exit" "$RC" 1
        assert_has "stop (old message)" "$(state stop_reason)" "after the one completion session — owner needed"
        assert_has "reason logged" "$OUT" "previous failures not all in .claude/KNOWN_FLAKY" ;;
      docs)
        assert_eq "exit" "$RC" 1
        assert_has "stop (old message)" "$(state stop_reason)" "after the one completion session — owner needed"
        assert_has "reason logged" "$OUT" "is a documentation drift only" ;;
      third)
        assert_eq "exit" "$RC" 1
        assert_has "second allowed (a)" "$OUT" "a second completion session is allowed — (a)"
        assert_has "third stops at the cap" "$(state stop_reason)" "after 2 completion sessions (the v4-fix4 cap)" ;;
      notfull)
        assert_eq "exit" "$RC" 1
        assert_has "not a full suite ⇒ stop" "$OUT" "not a full suite" ;;
    esac
  done
}
s_fix4_task_id() {
  begin fix4-title-changed-same-task; make_v4_repo "none" READY_FOR_CODE; fx3env
  queue exec_v4_retitle closer_accept
  run_v4 --autonomous --max-tasks 1; fx4unenv
  assert_eq "exit" "$RC" 0
  assert_has "logged, no stop" "$OUT" "title changed (same task 027-x#8)"
  assert_eq "tasks_done" "$(state tasks_done)" 1
  assert_has "steps carry task_id" "$(steps)" '"task_id": "027-x#8"'
  assert_has "metrics carry task_id" "$(cat "$REPO"/.claude/logs/*_metrics.jsonl)" '"task_id": "027-x#8"'
  begin fix4-task-number-changed; make_v4_repo "none" READY_FOR_CODE; fx3env; export FAKE_RETITLE_TASK=9
  queue exec_v4_retitle
  run_v4 --autonomous --max-tasks 1; fx4unenv
  assert_eq "exit" "$RC" 1
  assert_has "old stop" "$(state stop_reason)" "implementer changed the task in HANDOFF.md (027-x#8 ⇒ 027-x#9)"
}
fx4_owner_list() {   # inserts a two-item owner list into the fake HANDOFF.md, above section 1
  python3 - "$REPO/HANDOFF.md" <<'PY'
import sys
p = sys.argv[1]; t = open(p, encoding="utf-8").read(); eol = "\r\n" if "\r\n" in t else "\n"
lines = t.replace("\r\n", "\n").split("\n"); i = next(k for k, ln in enumerate(lines) if ln.startswith("## 1."))
lines[i:i] = ["**ينتظر مراجعة المالك — قبل الدمج في `main`** (يتراكم):", "", "1. **المهمة 6** — بند أول.", "2. **المهمة 7** — بند ثانٍ.", ""]
open(p, "w", encoding="utf-8", newline="").write(eol.join(lines))
PY
}
s_fix4_owner_review() {
  begin fix4-owner-review-dry-run; make_v4_repo "none" READY_FOR_CODE; fx4_owner_list
  local before; before="$(sha256sum < "$REPO/HANDOFF.md")"
  run_v4 --autonomous --dry-run --max-tasks 1
  assert_has "would move" "$OUT" "2 item(s) of «ينتظر مراجعة المالك» would move"
  assert_eq "HANDOFF.md untouched" "$(sha256sum < "$REPO/HANDOFF.md")" "$before"
  assert_eq "no owner file" "$(ls "$REPO/.claude/logs/" | grep -c owner_review)" 0
  begin fix4-owner-review-move-once; make_v4_repo "none" READY_FOR_CODE; fx3env; fx4_owner_list
  queue exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1; fx4unenv
  assert_eq "exit" "$RC" 0
  assert_has "moved" "$OUT" "owner-review (v4-fix4): moved 2 item(s) to .claude/logs/027-x_owner_review.md"
  assert_eq "backup" "$(ls "$HUB/backups/" | grep -c '^HANDOFF.md.bak-fix4$')" 1
  assert_has "owner file" "$(cat "$REPO/.claude/logs/027-x_owner_review.md")" "2. **المهمة 7** — بند ثانٍ."
  assert_not_has "list gone from HANDOFF.md" "$(cat "$REPO/HANDOFF.md")" "**ينتظر مراجعة المالك — قبل الدمج"
  assert_has "summary lists the file" "$(summary_md)" ".claude/logs/027-x_owner_review.md"
  assert_not_has "implementer prompt: never names the owner file" "$(prompt_of 1)" "owner_review.md"
  assert_has "closer prompt: append to the owner file" "$(prompt_of 2)" "owner_review.md"
}
s_fix4_guard_preflight() {
  begin fix4-guard-known-flaky; make_v4_repo "none" READY_FOR_CODE
  local g="$REPO/.claude/loop-guard.sh"
  gt() { printf '%s' "$1" | bash "$g" --run-id RUNX --repo "$REPO" >/dev/null 2>&1; echo $?; }
  assert_eq "Edit on KNOWN_FLAKY refused" "$(gt '{"tool_name":"Edit","tool_input":{"file_path":".claude/KNOWN_FLAKY","old_string":"a","new_string":"b"}}')" 2
  assert_eq "bash >> KNOWN_FLAKY refused" "$(gt '{"tool_name":"Bash","tool_input":{"command":"echo x >> .claude/KNOWN_FLAKY"}}')" 2
  assert_eq "cat KNOWN_FLAKY allowed" "$(gt '{"tool_name":"Bash","tool_input":{"command":"cat .claude/KNOWN_FLAKY"}}')" 0
  begin fix4-preflight-known-flaky-missing; make_v4_repo "none" READY_FOR_CODE; rm -f "$REPO/.claude/KNOWN_FLAKY"
  queue exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1
  assert_eq "exit" "$RC" 1
  assert_has "item 8" "$(state stop_reason)" ".claude/KNOWN_FLAKY مفقود"
  begin fix4-known-flaky-changed-breaker; make_v4_repo "none" READY_FOR_CODE
  export FAKE_APPEND_ON_CALL="$REPO/.claude/KNOWN_FLAKY"
  queue exec_v4_ok closer_accept
  run_v4 --autonomous --max-tasks 1; unset FAKE_APPEND_ON_CALL
  assert_eq "exit" "$RC" 1
  assert_has "breaker" "$(state stop_reason)" "a control file changed during the run"
}
V4FIX4=(s_fix4_unit s_fix4_marks_gate s_fix4_marks_review s_fix4_marks_code s_fix4_second s_fix4_task_id s_fix4_owner_review s_fix4_guard_preflight)

V31=(s_v31_python s_v31_t2_no_delegation_warning s_v31_t3_opus_approve s_v31_t4_escalate_to_fable s_v31_t5_core_starts_at_fable
     s_v31_t6_blocked_with_id s_v31_t7_two_decisions s_v31_t8_cap s_v31_t9_red_lines s_v31_t10_fable_escalates
     s_v31_t11_base_rule s_v31_t12_blocked_without_id s_v31_t13_dry_run s_v31_t14_key_file)

ALL=(s_selftest s_success s_limit s_code_error s_bad_status s_bad_status_repair_rejected s_blocked s_needs_fix_then_accept
     s_arbiter_approve s_arbiter_reject s_arbiter_escalate s_arbiter_badjson s_arbiter_off s_arbiter_critical_floor s_arbiter_never
     s_review_decision_counts_acceptance s_memory_guard s_archive_log s_migration_off s_migration_spec_ok s_migration_spec_undeclared
     s_migration_removefield s_migration_runpython s_migration_sql_forbidden s_old_flag_forms s_branch_invariant s_no_hub
     s_all_cooling_resume_signal
     s_v3_python s_v3_server s_v3_pin_missing s_v3_pin_nvm_newest s_v3_state_reset s_v3_reset_keeps_interruption
     s_v3_dry_run_prompts s_v3_guard_wait_then_complete s_v3_guard_review_side s_v3_guard_died s_v3_guard_stop_loop s_v3_guard_repeat
     s_nawa_python)
if [[ "${1:-}" == "--v4fix4" ]]; then ALL=("${V4FIX4[@]}"); elif [[ "${1:-}" == "--v4fix3" ]]; then ALL=("${V4FIX3[@]}"); elif [[ "${1:-}" == "--v4fix1" ]]; then ALL=("${V4FIX1[@]}"); elif [[ "${1:-}" == "--v4" ]]; then ALL=("${V4[@]}"); elif [[ "${1:-}" == "--v31" ]]; then ALL=("${V31[@]}"); elif [[ "${1:-}" == "--v32" ]]; then ALL=("${V32[@]}"); elif [[ "${1:-}" == "--probe" ]]; then ALL=("${PROBE[@]}"); elif [[ "${1:-}" == "--v32fix" ]]; then ALL=("${V32FIX[@]}"); elif [[ $# -gt 0 ]]; then ALL=("$@"); fi
for s in "${ALL[@]}"; do "$s"; done
say ""
say "passed=$PASS failed=$FAIL work=$WORK"
for f in "${FAILED[@]:-}"; do [[ -n "$f" ]] && say "  ✗ $f"; done
[[ $FAIL -eq 0 ]]
