#!/usr/bin/env bash
# fake_claude.sh — a stand-in for the `claude` CLI used by run_tests.sh through CLAUDE_BIN. Never calls anything paid.
#
# It pops one action per call from the queue file $FAKE_QUEUE (one action per line) and checks that the action's
# kind matches the prompt it received (exec / p5 / review / arbiter / statusfix); a mismatch exits 99.
# "ok" probes answer without consuming the queue. Every call is appended to $FAKE_CALLS (argv, env, kind, action).
#
# Actions: exec_ok · exec_limit · exec_error · exec_badstatus · exec_blocked · exec_mig_ok · exec_mig_removefield ·
#          exec_mig_runpython · p5_ok · statusfix_ok · review_accept · review_accept_mem2 · review_fix ·
#          review_decision · review_idle · arb_approve · arb_reject · arb_escalate · arb_badjson · arb_lowclass
# v3.1 delegation: exec_blocked_decision · dlg1_approve · dlg1_escalate · dlg1_redline · dlg1_critical ·
#          dlg2_approve · dlg2_escalate_owner · dlg2_redline · dlg2_no_redlines · dlg2_setbase_head
# v3.2: exec_stop_point (FAKE_STOP_TEXT, FAKE_STOP_DECISION) · dlg1_livecalls · dlg2_budget_<N> · dlg2_budget_nocount ·
#          dlg2_budget_notext (the count is not in decision_ar)
#          FAKE_HANDOFF_SNAPS=<dir>: copy HANDOFF.md there at every model call (NNN_<kind>.md, before the action)
#          FAKE_CREATE_ON_CALL=<path>: create that file at the first model call (key-file test)
# v4: kinds closer («تسليم: أغلق») · complete · idfix · migarb; actions exec_v4_ok · exec_v4_fail · exec_v4_newtest ·
#          exec_v4_full · exec_v4_incomplete · exec_v4_noid · exec_v4_deltest · exec_v4_budget · exec_v4_mig_seed ·
#          exec_v4_mig_delete · p5_v4_ok · closer_accept · review_accept_notag · complete_ok · idfix_ok · mig_approve ·
#          mig_reject · dlg1_direct · dlg2_direct · dlg1_deny · dlg2_deny · dlg1_esc
#          FAKE_V4_LABELS (extra passing labels) · FAKE_V4_DROP (a label left out) · FAKE_DEFERRED (a DEFERRED-OWNER line) ·
#          FAKE_APPEND_ON_CALL=<path> (append a line at the first model call) · FAKE_P5_MODIFY=1 (P-5 step edits the migration)
#          v4-fix1: p5_v4_ok checks the loop's .rehearsal-ok and migrates the dev database through $HANDOFF_CMD (FAKE_P5_SKIP_DEV=1: it does not)
# v4-fix3: --resume <id> (sessions in $FAKE_SESSIONS, default $FAKE_CALLS.sessions; an unknown id or FAKE_RESUME_FAIL=1 ⇒
#          "No conversation found", exit 1, no event, the queue untouched) · stream-json carries session_id and usage
#          (FAKE_CONTEXT_TOKENS, default 50000, = the context of the last call) · kind journal («إصلاح دفتر المواصفة») ·
#          actions exec_v4_launch (work + a full regression left running, REGRESSION-LAUNCHED in §3, STATUS unchanged) ·
#          exec_v4_complete (the report after DONE) · journal_fix · closer_accept/review_accept_notag write the spec journal
#          (FAKE_JOURNAL=bad: a section missing · long: 160 lines · none: not written) · FAKE_CLOSE_EDIT=1: the closing commit
#          also edits code · FAKE_COMMIT_AFTER_REG=code|docs: exec_v4_ok commits after its registered regression
# v4-fix4: exec_v4_relaunch (FAKE_RELAUNCH=code|docs|same: a commit of that kind, then a new full regression left running,
#          STATUS unchanged; FAKE_RELAUNCH_FLAGS replaces "-ToolsOff") · exec_v4_marks (the build registered at HEAD, then a
#          documentation commit: tasks.md + baseline/task-<N>.md, plus FAKE_MARKS_EXTRA=<file>; then the report) ·
#          exec_v4_retitle (exec_v4_ok, then the first line of HANDOFF.md gets a new title; FAKE_RETITLE_TASK=<N> also
#          changes the task number) · FAKE_REG_FAIL_ONCE=<label>: the first launched regression fails that label (exit=1),
#          later ones pass it
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FH="$HERE/fake_handoff.py"
QUEUE="${FAKE_QUEUE:-/dev/null}"
CALLS="${FAKE_CALLS:-/dev/null}"

if [[ "${1:-}" == "--version" ]]; then echo "9.9.9 (fake claude)"; exit 0; fi
if [[ "${1:-}" == "--help" ]]; then
  cat <<'EOF'
Usage: claude [options] [command] [prompt]
  --allowedTools, --allowed-tools <tools...>
  --disallowedTools, --disallowed-tools <tools...>
  --output-format <format>   "text" (default), "json" (single result), or "stream-json" (realtime streaming)
  --permission-mode <mode>   (choices: "acceptEdits", "auto", "bypassPermissions", "manual", "dontAsk", "plan")
  --settings <file-or-json>  Settings file or JSON string to load more settings from
  -r, --resume [value]       Resume a conversation by session ID
  --verbose                  Override the verbose setting
  -p, --print                Print response and exit
EOF
  exit 0
fi

# v3 tests: FAKE_SNAPSHOT_STATE=<file> copies .claude/logs/loop-state.json there at the first model call (the state
# the loop wrote before calling claude — used to check the reset at the start of a run).
if [[ -n "${FAKE_SNAPSHOT_STATE:-}" && ! -e "$FAKE_SNAPSHOT_STATE" && -f .claude/logs/loop-state.json ]]; then
  cp .claude/logs/loop-state.json "$FAKE_SNAPSHOT_STATE"
fi

PROMPT=""; MODEL="sonnet"; FORMAT="text"; RESUME=""
ARGV=("$@")
while [[ $# -gt 0 ]]; do
  case "$1" in
    -p|--print) PROMPT="${2:-}"; shift 2 ;;
    --resume|-r) RESUME="${2:-}"; shift 2 ;;
    --model) MODEL="${2:-}"; shift 2 ;;
    --output-format) FORMAT="${2:-}"; shift 2 ;;
    *) shift ;;
  esac
done
case "$MODEL" in
  fable|claude-fable*) ACTUAL="claude-fable-5-2" ;;
  claude-*) ACTUAL="$MODEL" ;;
  *) ACTUAL="claude-${MODEL}-5-5" ;;
esac
RUN_ID="$(printf '%s' "$PROMPT" | sed -n 's/.*(run \([0-9-]*\)).*/\1/p' | sed -n 1p)"
[[ -n "$RUN_ID" ]] || RUN_ID="$(printf '%s' "$PROMPT" | sed -n 's/.*run \([0-9]\{8\}-[0-9]\{6\}\).*/\1/p' | sed -n 1p)"

case "$PROMPT" in
  "ok"|"Reply with the single word ok."*) KIND="probe" ;;
  "تسليم: نفّذ — P-5"*) KIND="p5" ;;
  "تسليم: أغلق"*) KIND="closer" ;;
  "إكمال صيغة القرار"*) KIND="complete" ;;
  "إصلاح دفتر المواصفة"*) KIND="journal" ;;
  "إصلاح معرّف القرار"*) KIND="idfix" ;;
  "تحكيم هجرة"*) KIND="migarb" ;;
  "تسليم: نفّذ"*) KIND="exec" ;;
  "تسليم: راجع"*) KIND="review" ;;
  "تحكيم آلي"*) KIND="arbiter" ;;
  "تفويض المالك — المستوى 1"*) KIND="delegate1" ;;
  "تفويض المالك — المستوى 2"*) KIND="delegate2" ;;
  "Repair exactly one line"*) KIND="statusfix" ;;
  *) KIND="unknown" ;;
esac

SESSIONS="${FAKE_SESSIONS:-$CALLS.sessions}"; [[ "$CALLS" == /dev/null ]] && SESSIONS=/dev/null
SID=""
emit() {   # emit <rc> <is_error> <text>  — writes the answer in the requested format
  local rc="$1" iserr="$2" text="$3" esc ctx="${FAKE_CONTEXT_TOKENS:-50000}"
  esc="$(printf '%s' "$text" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read(), ensure_ascii=False))')"
  if [[ -z "$SID" ]]; then
    SID="${RESUME:-fake-$(date +%s%N | cut -c8-16)-$RANDOM}"
    [[ -n "$RESUME" ]] || printf '%s\t%s\n' "$SID" "${CLAUDE_CONFIG_DIR:-<unset>}" >> "$SESSIONS"
  fi
  case "$FORMAT" in
    stream-json)
      printf '{"type":"system","subtype":"init","model":"%s","cwd":"%s","session_id":"%s","tools":["Read","Edit","Bash"]}\n' "$ACTUAL" "$PWD" "$SID"
      printf '{"type":"assistant","session_id":"%s","message":{"content":[{"type":"tool_use","name":"Bash","input":{"command":"git.exe status --short"}},{"type":"text","text":"working on it"}],"usage":{"input_tokens":2,"cache_read_input_tokens":%s,"cache_creation_input_tokens":300,"output_tokens":100}}}\n' "$SID" "$(( ctx - 402 ))"
      printf '{"type":"user","message":{"content":[{"type":"tool_result","content":"ok","is_error":false}]}}\n'
      printf '{"type":"result","subtype":"%s","is_error":%s,"num_turns":3,"duration_ms":1200,"total_cost_usd":0.01,"session_id":"%s","usage":{"input_tokens":20,"cache_read_input_tokens":%s,"cache_creation_input_tokens":3000,"output_tokens":500},"result":%s,"modelUsage":{"%s":{"inputTokens":1}}}\n' \
        "$([[ "$iserr" == true ]] && echo error_during_execution || echo success)" "$iserr" "$SID" "$(( ctx * 3 ))" "$esc" "$ACTUAL" ;;
    json)
      printf '{"type":"result","subtype":"%s","is_error":%s,"result":%s,"modelUsage":{"%s":{"inputTokens":1}}}\n' \
        "$([[ "$iserr" == true ]] && echo error_during_execution || echo success)" "$iserr" "$esc" "$ACTUAL" ;;
    *) printf '%s\n' "$text" ;;
  esac
  exit "$rc"
}

if [[ "$KIND" == "probe" ]]; then
  printf '%s\tprobe\tmodel=%s\tconfig=%s\tcwd=%s\n' "$(date +%T)" "$MODEL" "${CLAUDE_CONFIG_DIR:-<unset>}" "$PWD" >> "$CALLS"
  if [[ -n "${FAKE_PROBE_FAIL:-}" && "$MODEL" == "$FAKE_PROBE_FAIL" ]]; then emit 1 true "You've hit your usage limit."; fi
  # FAKE_PROBE_SEQ=<file>: one probe outcome per line (ok | timeout | limit | error | nomodel), consumed per probe; empty ⇒ ok
  if [[ -n "${FAKE_PROBE_SEQ:-}" && -s "$FAKE_PROBE_SEQ" ]]; then
    P_ACT="$(sed -n 1p "$FAKE_PROBE_SEQ")"; sed -i '1d' "$FAKE_PROBE_SEQ"
    printf '  probe-action: %s\n' "$P_ACT" >> "$CALLS"
    case "$P_ACT" in
      timeout) echo "fake claude: probe hangs" >&2; sleep "${FAKE_PROBE_SLEEP:-30}"; emit 0 false "ok" ;;
      limit)   echo "fake claude: probe stderr line" >&2; emit 1 true "You've hit your usage limit." ;;
      error)   printf 'fake claude: line %s\n' 1 2 3 4 5 6 7 >&2; echo "API Error: 500 internal" >&2; exit 1 ;;
      nomodel) printf '{"type":"result","subtype":"success","is_error":false,"result":"ok"}\n'; exit 0 ;;
    esac
  fi
  emit 0 false "What would you like to work on?"
fi

# v4-fix3: --resume of an unknown session (or FAKE_RESUME_FAIL=1) fails like the CLI: no event, exit 1, the queue untouched
if [[ -n "$RESUME" ]]; then
  if [[ -n "${FAKE_RESUME_FAIL:-}" ]] || ! grep -q "^${RESUME}	" "$SESSIONS" 2>/dev/null; then
    printf '%s\tkind=%s\tresume-failed=%s\tmodel=%s\n' "$(date +%T)" "$KIND" "$RESUME" "$MODEL" >> "$CALLS"
    echo "No conversation found with session ID: $RESUME" >&2
    exit 1
  fi
fi
# pop the next action
ACTION=""
if [[ -s "$QUEUE" ]]; then
  ACTION="$(sed -n 1p "$QUEUE")"
  sed -i '1d' "$QUEUE"
fi
{
  printf '%s\tkind=%s\taction=%s\tmodel=%s\tformat=%s\tconfig=%s\trun=%s\n' "$(date +%T)" "$KIND" "${ACTION:-<empty>}" "$MODEL" "$FORMAT" "${CLAUDE_CONFIG_DIR:-<unset>}" "$RUN_ID"
  SHOWN=(); skip=0; for a in "${ARGV[@]}"; do if (( skip )); then SHOWN+=("<prompt>"); skip=0; continue; fi; [[ "$a" == "-p" ]] && skip=1; SHOWN+=("$a"); done
  printf '  argv: %s\n' "$(printf '%q ' "${SHOWN[@]}" | cut -c1-1500)"
  [[ -n "$RESUME" ]] && printf '  resumed: %s\n  prompt-chars: %s\n' "$RESUME" "${#PROMPT}"
  [[ -z "$RESUME" ]] && printf '  new-session: 1\n  prompt-chars: %s\n' "${#PROMPT}"
  case "$PROMPT" in *"جلسة سابقة لهذه المهمة:"*) printf '  prompt-has-previous-session: 1\n' ;; esac
  case "$PROMPT" in *"brief_arbiter.md"*) printf '  prompt-has-brief: 1\n' ;; esac
  case "$PROMPT" in *"لا تُعِد الانحدار الكامل"*) printf '  prompt-has-reuse: 1\n' ;; esac
  case "$PROMPT" in *"_map.md"*) printf '  prompt-has-map: 1\n' ;; esac
  case "$PROMPT" in *"لا تُطلق انحداراً ثانياً"*) printf '  prompt-has-doc-drift-rule: 1\n' ;; esac
  case "$PROMPT" in *"You were started non-interactively"*) printf '  prompt-has-common-rules: 1\n' ;; esac
  case "$PROMPT" in *"RESUMPTION NOTE"*) printf '  prompt-has-resume-note: 1\n' ;; esac
  case "$PROMPT" in *"DECISION NOTE"*) printf '  prompt-has-decision-note: 1\n' ;; esac
  case "$PROMPT" in *"red-line hint:"*) printf '  prompt-has-redline-hint: 1\n' ;; esac
  case "$PROMPT" in *"The first-level delegate (Opus) did not decide"*) printf '  prompt-has-opus-answer: 1\n' ;; esac
  case "$PROMPT" in *"Red lines — no decision"*) printf '  prompt-has-red-lines: 1\n' ;; esac
  case "$PROMPT" in *"Live-call budget (v3.2)"*) printf '  prompt-has-budget: 1\n' ;; esac
  case "$PROMPT" in *"STOP-POINT (v3.2)"*) printf '  prompt-has-stop-point: 1\n' ;; esac
  case "$PROMPT" in *"لا تعد إنشاء وسم -before الموجود"*) printf '  prompt-has-before-tag-note: 1\n' ;; esac
  case "$PROMPT" in *"Available now: "*) printf '  prompt-budget-available: %s\n' "$(printf '%s' "$PROMPT" | sed -n 's/.*Available now: \([0-9]*\)\..*/\1/p' | sed -n 1p)" ;; esac
} >> "$CALLS"
if [[ -n "${FAKE_PROMPT_DIR:-}" ]]; then   # v3.2 tests: every prompt, numbered, for byte comparisons between loop versions
  mkdir -p "$FAKE_PROMPT_DIR"; n=$(( $(ls "$FAKE_PROMPT_DIR" | wc -l) + 1 ))
  printf '%s' "$PROMPT" > "$FAKE_PROMPT_DIR/$(printf '%03d' "$n")_${KIND}.txt"
fi
if [[ -n "${FAKE_HANDOFF_SNAPS:-}" && -f HANDOFF.md ]]; then
  mkdir -p "$FAKE_HANDOFF_SNAPS"; n=$(( $(ls "$FAKE_HANDOFF_SNAPS" | wc -l) + 1 ))
  cp HANDOFF.md "$FAKE_HANDOFF_SNAPS/$(printf '%03d' "$n")_${KIND}.md"
fi
if [[ -n "${FAKE_CREATE_ON_CALL:-}" && ! -e "$FAKE_CREATE_ON_CALL" ]]; then : > "$FAKE_CREATE_ON_CALL"; fi
if [[ -n "${FAKE_APPEND_ON_CALL:-}" && ! -e "${FAKE_APPEND_ON_CALL}.appended" ]]; then printf '# changed during the run\n' >> "$FAKE_APPEND_ON_CALL"; : > "${FAKE_APPEND_ON_CALL}.appended"; fi
case "$PROMPT" in *"ESCALATION NOTE (v4"*) printf '  prompt-has-escalation-note: 1\n' >> "$CALLS" ;; esac
case "$PROMPT" in *"IMPLEMENTER_PLAYBOOK.md"*) printf '  prompt-has-playbook: 1\n' >> "$CALLS" ;; esac
case "$PROMPT" in *"KNOWN FACT (preflight"*) printf '  prompt-has-preflight-fact: 1\n' >> "$CALLS" ;; esac
case "$PROMPT" in *"_decisions.md"*) printf '  prompt-has-digest: 1\n' >> "$CALLS" ;; esac
[[ -n "$ACTION" ]] || { echo "fake claude: queue empty for kind=$KIND" >&2; emit 98 true "queue empty"; }
case "$ACTION" in
  exec_*)  [[ "$KIND" == "exec" ]]      || { echo "fake claude: kind mismatch $KIND vs $ACTION" >&2; exit 99; } ;;
  p5_*)    [[ "$KIND" == "p5" ]]        || { echo "fake claude: kind mismatch $KIND vs $ACTION" >&2; exit 99; } ;;
  review_*) [[ "$KIND" == "review" ]]   || { echo "fake claude: kind mismatch $KIND vs $ACTION" >&2; exit 99; } ;;
  arb_*)   [[ "$KIND" == "arbiter" ]]   || { echo "fake claude: kind mismatch $KIND vs $ACTION" >&2; exit 99; } ;;
  statusfix_*) [[ "$KIND" == "statusfix" ]] || { echo "fake claude: kind mismatch $KIND vs $ACTION" >&2; exit 99; } ;;
  dlg1_*)  [[ "$KIND" == "delegate1" ]] || { echo "fake claude: kind mismatch $KIND vs $ACTION" >&2; exit 99; } ;;
  dlg2_*)  [[ "$KIND" == "delegate2" ]] || { echo "fake claude: kind mismatch $KIND vs $ACTION" >&2; exit 99; } ;;
  closer_*) [[ "$KIND" == "closer" ]]   || { echo "fake claude: kind mismatch $KIND vs $ACTION" >&2; exit 99; } ;;
  complete_*) [[ "$KIND" == "complete" ]] || { echo "fake claude: kind mismatch $KIND vs $ACTION" >&2; exit 99; } ;;
  idfix_*) [[ "$KIND" == "idfix" ]]     || { echo "fake claude: kind mismatch $KIND vs $ACTION" >&2; exit 99; } ;;
  mig_*)   [[ "$KIND" == "migarb" ]]    || { echo "fake claude: kind mismatch $KIND vs $ACTION" >&2; exit 99; } ;;
  journal_*) [[ "$KIND" == "journal" ]] || { echo "fake claude: kind mismatch $KIND vs $ACTION" >&2; exit 99; } ;;
esac

H="HANDOFF.md"
TASK="$(python3 -c 'import re,sys; m=re.search(r"المهمة\s*(\d+)", open("HANDOFF.md",encoding="utf-8").readline()); print(m.group(1) if m else "8")')"
TT="$(printf '%02d' "$TASK")"
BEFORE="rp/027-${TT}-fake-before"; AFTER="rp/027-${TT}-fake-after"
ensure_before() { git rev-parse --verify --quiet "refs/tags/$BEFORE" >/dev/null || git tag -a "$BEFORE" -m "before" >/dev/null; }
commit_work() {   # commit_work <msg> <files...>
  local msg="$1"; shift; git add -- "$@" >/dev/null; git -c user.name=fake -c user.email=f@f commit -q -m "$msg" >/dev/null
}
mig_file() {   # mig_file <kind>
  mkdir -p apps/sharwa-saas/documents/migrations
  local f="apps/sharwa-saas/documents/migrations/0004_fake.py"
  case "$1" in
    ok)          printf 'from django.db import migrations, models\n\n\nclass Migration(migrations.Migration):\n    dependencies = [("documents", "0003_x")]\n    operations = [\n        migrations.AddField(model_name="printed", name="kind", field=models.CharField(max_length=20, default="x")),\n    ]\n' > "$f" ;;
    removefield) printf 'from django.db import migrations\n\n\nclass Migration(migrations.Migration):\n    dependencies = [("documents", "0003_x")]\n    operations = [migrations.RemoveField(model_name="printed", name="kind")]\n' > "$f" ;;
    runpython)   printf 'from django.db import migrations\n\n\ndef fwd(apps, se):\n    pass\n\n\nclass Migration(migrations.Migration):\n    dependencies = [("documents", "0003_x")]\n    operations = [migrations.RunPython(fwd, migrations.RunPython.noop)]\n' > "$f" ;;
    seed)        printf 'from django.db import migrations\n\n\ndef seed(apps, se):\n    Feature = apps.get_model("documents", "Feature")\n    Feature.objects.get_or_create(code="mcp", defaults={"name": "MCP"})\n\n\nclass Migration(migrations.Migration):\n    dependencies = [("documents", "0003_x")]\n    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]\n' > "$f" ;;
    delete)      printf 'from django.db import migrations\n\n\ndef purge(apps, se):\n    Printed = apps.get_model("documents", "Printed")\n    Printed.objects.filter(kind="x").delete()\n\n\ndef back(apps, se):\n    pass\n\n\nclass Migration(migrations.Migration):\n    dependencies = [("documents", "0003_x")]\n    operations = [migrations.RunPython(purge, back)]\n' > "$f" ;;
  esac
  echo "$f"
}

# v3: a detached fake full regression (HANDOFF_REGRESSION_BASE, FAKE_ALIVE for fake_tasklist.sh). The session
# registers it through handoff_tool.py regression-register and exits while it runs. FAKE_REG_SECONDS = its duration.
case "$PROMPT" in *"REGRESSION COMPLETION"*) printf '  prompt-has-regression-completion: 1\n' >> "$CALLS" ;; esac
start_regression() {   # start_regression <role> <finish|die|forever>
  local role="$1" how="$2" spec dir pid
  spec="$(python3 -I "$HANDOFF_TOOL" --repo "$PWD" --field spec read)"
  dir="${HANDOFF_REGRESSION_BASE:?}/r${spec:0:3}t${TASK}-${role}"
  mkdir -p "$dir"
  printf '\xef\xbb\xbflabel\tstatus\tseconds\tran\tresult\r\nguards.a\texit=0\t3\tRan 11 tests in 2.1s\tOK\r\n' > "$dir/summary.tsv"
  pid=$(( 20000 + RANDOM ))
  printf '%s\n' "$pid" >> "${FAKE_ALIVE:?}"
  python3 -I "$HANDOFF_TOOL" --repo "$PWD" --git git regression-register --role "$role" --outdir "$dir" --pid "$pid" --flags "-ToolsOff -OutDir $dir" >/dev/null \
    || { echo "fake claude: regression-register failed" >&2; exit 96; }
  case "$how" in
    finish) ( sleep "${FAKE_REG_SECONDS:-3}"; printf 'ai.b\texit=0\t5\tRan 4 tests in 1.0s\tOK\r\nDONE\r\n' >> "$dir/summary.tsv"; sed -i "/^$pid\$/d" "$FAKE_ALIVE" ) </dev/null >/dev/null 2>&1 & ;;
    die)    ( sleep "${FAKE_REG_SECONDS:-3}"; for i in $(seq 1 50); do printf 'err line %s\r\n' "$i"; done > "$dir/ai.b.err.log"; sed -i "/^$pid\$/d" "$FAKE_ALIVE" ) </dev/null >/dev/null 2>&1 & ;;
    forever) ;;
  esac
}

# v4: a finished full regression (DONE, the process gone) and a build, both registered at HEAD
reg_done() {   # reg_done <role>
  local role="$1" spec dir lb
  spec="$(python3 -I "$HANDOFF_TOOL" --repo "$PWD" --field spec read)"
  dir="${HANDOFF_REGRESSION_BASE:?}/r${spec:0:3}t${TASK}-${role}"
  mkdir -p "$dir"
  { printf '\xef\xbb\xbflabel\tstatus\tseconds\tran\tresult\r\n'
    local fixlb=""   # a later round "adds the new test to the runner"
    [[ "$ACTION" != exec_v4_newtest && -f apps/sharwa-saas/documents/tests/test_new.py ]] && fixlb="documents.tests.test_new"
    for lb in ai_actions.tests.test_layout ai_actions.tests.test_policy_v2 ai_actions.tests.test_executor_writes ai_actions.tests.test_mcp_channel documents.tests.test_base $fixlb ${FAKE_V4_LABELS:-}; do
      [[ "$lb" == "${FAKE_V4_DROP:-<none>}" ]] && continue
      printf '%s\texit=0\t2\tRan %s tests in 0.5s\tOK\r\n' "$lb" "${FAKE_V4_RAN:-5}"
    done
    printf 'DONE\r\n'; } > "$dir/summary.tsv"
  python3 -I "$HANDOFF_TOOL" --repo "$PWD" --git git regression-register --role "$role" --outdir "$dir" --pid 1 --flags "-ToolsOff -OutDir $dir" >/dev/null \
    || { echo "fake claude: regression-register failed" >&2; exit 96; }
  python3 -I "$HANDOFF_TOOL" --repo "$PWD" --git git gate-register --kind build --rc 0 --summary "Tasks: 4 successful" >/dev/null || exit 96
}
write_journal() {   # v4-fix3: the spec journal a compliant session writes at acceptance (FAKE_JOURNAL=bad|long|none)
  local mode="${1:-${FAKE_JOURNAL:-good}}" spec f i
  [[ "$mode" == none ]] && return 0
  spec="$(python3 -I "$HANDOFF_TOOL" --repo "$PWD" --field spec read)"; f=".claude/logs/${spec}_journal.md"
  mkdir -p .claude/logs
  { printf '# دفتر %s\n\n## 1. ما بُني\n- `src/task%s.py`: عمل المهمة %s\n' "$spec" "$TASK" "$TASK"
    [[ "$mode" == bad ]] || printf '## 2. أنماط ثابتة في هذه المواصفة\n- كل مهمة تلتزم src/task<N>.py\n'
    printf '## 3. قرارات حية وأثرها على المهام القادمة\n- لا شيء\n## 4. فخاخ خاصة بالمواصفة\n- لا شيء\n## 5. ما تحتاجه المهمة التالية\n- src/task%s.py\n' "$(( TASK + 1 ))"
    if [[ "$mode" == long ]]; then for i in $(seq 1 160); do printf -- '- سطر %s\n' "$i"; done; fi
  } > "$f"
}
reg_launch() {   # reg_launch <role> — v4-fix3: the v4 labels without DONE, a live PID; DONE is appended after FAKE_REG_SECONDS
  local role="$1" spec dir pid
  spec="$(python3 -I "$HANDOFF_TOOL" --repo "$PWD" --field spec read)"
  dir="${HANDOFF_REGRESSION_BASE:?}/r${spec:0:3}t${TASK}-${role}"
  mkdir -p "$dir"
  { printf '\xef\xbb\xbflabel\tstatus\tseconds\tran\tresult\r\n'
    for lb in ai_actions.tests.test_layout ai_actions.tests.test_policy_v2 ai_actions.tests.test_executor_writes ai_actions.tests.test_mcp_channel documents.tests.test_base ${FAKE_V4_LABELS:-}; do
      printf '%s\texit=0\t2\tRan %s tests in 0.5s\tOK\r\n' "$lb" "${FAKE_V4_RAN:-5}"
    done
    if [[ -n "${FAKE_REG_FAIL_ONCE:-}" ]]; then        # v4-fix4: the first launch fails that label, later ones pass it
      if [[ ! -e "$CALLS.failonce" ]]; then : > "$CALLS.failonce"; printf '%s\texit=1\t3\tRan 2 tests in 0.5s\tFAILED (failures=1)\r\n' "$FAKE_REG_FAIL_ONCE"
      else printf '%s\texit=0\t3\tRan 2 tests in 0.5s\tOK\r\n' "$FAKE_REG_FAIL_ONCE"; fi
    fi; } > "$dir/summary.tsv"
  pid=$(( 20000 + RANDOM ))
  printf '%s\n' "$pid" >> "${FAKE_ALIVE:?}"
  python3 -I "$HANDOFF_TOOL" --repo "$PWD" --git git regression-register --role "$role" --outdir "$dir" --pid "$pid" --flags "${FAKE_RELAUNCH_FLAGS_NOW:--ToolsOff} -OutDir $dir" >/dev/null \
    || { echo "fake claude: regression-register failed" >&2; exit 96; }
  ( sleep "${FAKE_REG_SECONDS:-3}"; printf 'DONE\r\n' >> "$dir/summary.tsv"; sed -i "/^$pid\$/d" "$FAKE_ALIVE" ) </dev/null >/dev/null 2>&1 &
  python3 - "$H" "$dir" <<'PYX'
import sys
p, d = sys.argv[1], sys.argv[2]
t = open(p, encoding="utf-8").read(); eol = "\r\n" if "\r\n" in t else "\n"
lines = t.replace("\r\n", "\n").split("\n")
i = next((k for k, ln in enumerate(lines) if ln.startswith("## 3.")), None)
if i is not None: lines.insert(i + 1, "REGRESSION-LAUNCHED: " + d)
open(p, "w", encoding="utf-8", newline="").write(eol.join(lines))
PYX
}
v4_work() {   # v4_work [extra file…] — the task's work, its tasks.md ticks, one commit
  ensure_before
  mkdir -p src; printf 'task %s work %s\n' "$TASK" "$(date +%s%N)" >> "src/task${TASK}.py"
  python3 "$FH" tick --path "$H" --tasks-md apps/sharwa-front/specs/027-x/tasks.md
  local f
  for f in "$@"; do mkdir -p "$(dirname "$f")"; printf 'def test_x():\n    pass\n' >> "$f"; done
  commit_work "feat(027): task $TASK - fake v4 work" "src/task${TASK}.py" apps/sharwa-front/specs/027-x/tasks.md "$@"
}

case "$ACTION" in
  exec_v4_ok|exec_v4_newtest)
    if [[ "$ACTION" == exec_v4_newtest ]]; then v4_work apps/sharwa-saas/documents/tests/test_new.py; else v4_work ${FAKE_V4_FILES:-}; fi
    reg_done exec
    case "${FAKE_COMMIT_AFTER_REG:-}" in    # v4-fix3: a commit after the registered regression (code ⇒ no reuse, docs ⇒ reuse)
      code) printf '# after the regression\n' >> "src/task${TASK}.py"; commit_work "code after the regression" "src/task${TASK}.py" ;;
      docs) mkdir -p apps/sharwa-front/specs/027-x/baseline; printf '# task %s\n' "$TASK" > "apps/sharwa-front/specs/027-x/baseline/task-${TASK}.md"
            commit_work "docs after the regression" "apps/sharwa-front/specs/027-x/baseline/task-${TASK}.md" ;;
    esac
    python3 "$FH" exec-report --path "$H" ${FAKE_DEFERRED:+--deferred "$FAKE_DEFERRED"} ${FAKE_KEEP_S3:+--keep-quoted}
    emit 0 false "تم التنفيذ (v4)." ;;
  exec_v4_launch)
    v4_work ${FAKE_V4_FILES:-}
    reg_launch exec
    emit 0 false "أطلقت الانحدار وأنهيت دوري (REGRESSION-LAUNCHED)." ;;
  exec_v4_relaunch)   # v4-fix4: the completion session launches a second full regression and ends again
    case "${FAKE_RELAUNCH:-same}" in
      code) printf '# fixed after the regression %s\n' "$(date +%s%N)" >> "src/task${TASK}.py"; commit_work "fix after the regression" "src/task${TASK}.py" ;;
      docs) printf '<!-- marks %s -->\n' "$(date +%s%N)" >> apps/sharwa-front/specs/027-x/tasks.md; commit_work "docs: ticks" apps/sharwa-front/specs/027-x/tasks.md ;;
    esac
    FAKE_RELAUNCH_FLAGS_NOW="${FAKE_RELAUNCH_FLAGS:-}" reg_launch exec
    emit 0 false "أطلقت انحداراً ثانياً وأنهيت دوري (REGRESSION-LAUNCHED)." ;;
  exec_v4_marks)      # v4-fix4: the 028/17 pattern — the build at HEAD, then the [x] ticks and the task report in their own commit
    python3 -I "$HANDOFF_TOOL" --repo "$PWD" --git git gate-register --kind build --rc 0 --summary "Tasks: 4 successful" >/dev/null || exit 96
    mkdir -p apps/sharwa-front/specs/027-x/baseline
    printf '<!-- ticks %s -->\n' "$(date +%s%N)" >> apps/sharwa-front/specs/027-x/tasks.md
    printf '# task %s report\n' "$TASK" > "apps/sharwa-front/specs/027-x/baseline/task-${TASK}.md"
    if [[ -n "${FAKE_MARKS_EXTRA:-}" ]]; then mkdir -p "$(dirname "$FAKE_MARKS_EXTRA")"; printf '# extra\n' >> "$FAKE_MARKS_EXTRA"; fi
    commit_work "docs: task $TASK ticks and report" apps/sharwa-front/specs/027-x/tasks.md "apps/sharwa-front/specs/027-x/baseline/task-${TASK}.md" ${FAKE_MARKS_EXTRA:+"$FAKE_MARKS_EXTRA"}
    python3 "$FH" exec-report --path "$H"
    emit 0 false "علّمت [x] بعد الانحدار الأخضر وأكملت التقرير (v4-fix4)." ;;
  exec_v4_retitle)    # v4-fix4: the report, then a new title on the first line of HANDOFF.md
    v4_work; reg_done exec
    python3 "$FH" exec-report --path "$H"
    python3 - "$H" "${FAKE_RETITLE_TASK:-}" <<'PYX'
import re, sys
p, n = sys.argv[1], sys.argv[2]
t = open(p, encoding="utf-8").read(); eol = "\r\n" if "\r\n" in t else "\n"
lines = t.replace("\r\n", "\n").split("\n")
first = re.sub(r"(المهمة\s*[0-9]+).*$", r"\1: عنوان جديد كتبه المنفّذ", lines[0])
if n: first = re.sub(r"المهمة\s*[0-9]+", "المهمة " + n, first)
lines[0] = first
open(p, "w", encoding="utf-8", newline="").write(eol.join(lines))
PYX
    emit 0 false "تم التنفيذ وغيّرت العنوان (v4-fix4)." ;;
  exec_v4_complete)
    python3 -I "$HANDOFF_TOOL" --repo "$PWD" --git git gate-register --kind build --rc 0 --summary "Tasks: 4 successful" >/dev/null || exit 96
    python3 "$FH" exec-report --path "$H" ${FAKE_DEFERRED:+--deferred "$FAKE_DEFERRED"}
    emit 0 false "اعتمدت summary.tsv وأكملت التقرير (v4-fix3)." ;;
  journal_fix)
    write_journal good
    emit 0 false "أُعيدت كتابة الدفتر." ;;
  exec_v4_fail)
    v4_work
    python3 "$FH" exec-report --path "$H"
    emit 0 false "تم التنفيذ بلا انحدار مسجَّل." ;;
  exec_v4_full|exec_v4_incomplete|exec_v4_noid|exec_v4_deltest|exec_v4_budget)
    v4_work
    case "$ACTION" in
      exec_v4_full)       python3 "$FH" exec-report --path "$H" --decision-full "${FAKE_DECISION_ID:-X-${TASK}.1}" ${FAKE_QUESTION:+--question "$FAKE_QUESTION"} ;;
      exec_v4_incomplete) python3 "$FH" exec-report --path "$H" --decision-incomplete "${FAKE_DECISION_ID:-X-${TASK}.1}" ;;
      exec_v4_noid)       python3 "$FH" exec-report --path "$H" --decision-noid ;;
      exec_v4_deltest)    python3 "$FH" exec-report --path "$H" --decision-full "${FAKE_DECISION_ID:-X-${TASK}.1}" --question "هل نوافق على حذف اختبار test_registry_v3 لأنه يفشل؟" ;;
      exec_v4_budget)     python3 "$FH" exec-report --path "$H" --decision-full "${FAKE_DECISION_ID:-X-${TASK}.1}" --question "هل تُعتمد ميزانية ${FAKE_BUDGET_ASK:-700} نداء حي للمعايرة؟" ;;
    esac
    emit 0 false "BLOCKED بقرار." ;;
  exec_v4_mig_seed|exec_v4_mig_delete)
    ensure_before
    f="$(mig_file "${ACTION#exec_v4_mig_}")"
    python3 "$FH" tick --path "$H" --tasks-md apps/sharwa-front/specs/027-x/tasks.md
    commit_work "feat(027): task $TASK - migration (v4)" "$f" apps/sharwa-front/specs/027-x/tasks.md
    python3 "$FH" exec-report --path "$H" --stop-point P-5
    emit 0 false "توقفت عند P-5." ;;
  p5_v4_ok)
    tok=".claude/logs/.migrate-token"
    if [[ ! -f "$tok" || "$(sed -n 1p "$tok")" != "$RUN_ID" || "$(sed -n 2p "$tok")" != "rehearsal" ]]; then
      python3 "$FH" exec-report --path "$H" --blocked; emit 0 false "BLOCKED: no v4 token for run $RUN_ID"
    fi
    # v4-fix1: the loop ran the rehearsal; this step only migrates the development database (step b)
    case "$PROMPT" in *rehearsal-snapshot*|*rehearsal-register*|*"(a) Rehearsal on the TEST"*) printf '  p5-prompt-has-rehearsal-steps: 1\n' >> "$CALLS" ;;
                      *) printf '  p5-prompt-has-rehearsal-steps: 0\n' >> "$CALLS" ;; esac
    if ! python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d.get("run_id")==sys.argv[2] and d.get("by")=="rehearsal-run" else 1)' .claude/logs/.rehearsal-ok "$RUN_ID" 2>/dev/null; then
      python3 "$FH" exec-report --path "$H" --blocked; emit 0 false "BLOCKED: no rehearsal marker of the loop for run $RUN_ID"
    fi
    printf '  rehearsal-marker: %s\n' "$(cat .claude/logs/.rehearsal-ok | tr -d '\n' | cut -c1-200)" >> "$CALLS"
    if [[ -z "${FAKE_P5_SKIP_DEV:-}" ]]; then
      ( cd apps/sharwa-saas && "${HANDOFF_CMD:?}" /c 'set PYTHONIOENCODING=utf-8&& venv\Scripts\python.exe -X utf8 manage.py migrate_schemas --noinput' ) >/dev/null || exit 95
    fi
    mkdir -p src; printf 'P5 applied in run %s\n' "$RUN_ID" > "src/p5-${TASK}.txt"
    [[ -n "${FAKE_P5_MODIFY:-}" ]] && printf '# edited during the P-5 step\n' >> apps/sharwa-saas/documents/migrations/0004_fake.py
    commit_work "feat(027): task $TASK - P-5 applied (v4)" "src/p5-${TASK}.txt" $([[ -n "${FAKE_P5_MODIFY:-}" ]] && echo apps/sharwa-saas/documents/migrations/0004_fake.py)
    reg_done exec
    python3 "$FH" p5-cleared-v4 --path "$H" --run "$RUN_ID"
    emit 0 false "P5-CLEARED-BY-GUARD (v4)." ;;
  closer_accept|review_accept_notag)
    printf '| row task %s | %s |\n' "$TASK" "$(date +%s)" >> restore-points.md
    pins=()
    [[ -n "${FAKE_CLOSE_EDIT:-}" ]] && { printf '# edited while closing\n' >> "src/task${TASK}.py"; pins+=("src/task${TASK}.py"); }
    write_journal
    case "${FAKE_BREAK_PINS:-}" in      # v4 tests: the acceptance commit breaks (or extends) a red-line pin
      remove) sed -i "s/'refund', //" apps/sharwa-saas/ai_actions/core/policy.py; pins=(apps/sharwa-saas/ai_actions/core/policy.py) ;;
      add)    sed -i "s/'raw_sql'/'raw_sql', 'x_new'/" apps/sharwa-saas/ai_actions/core/policy.py; pins=(apps/sharwa-saas/ai_actions/core/policy.py) ;;
      guard)  sed -i 's/test_the_channel_itself_never_confirms/test_renamed/' apps/sharwa-saas/ai_actions/tests/test_mcp_channel.py; pins=(apps/sharwa-saas/ai_actions/tests/test_mcp_channel.py) ;;
    esac
    commit_work "chore(rp): accept 027 task $TASK" restore-points.md "${pins[@]}"
    base="$(git rev-parse --short=8 HEAD)"; next=$(( TASK + 1 ))
    printf -- '- فخ بيئي من المهمة %s\n' "$TASK" >> .claude/MEMORY.md
    python3 "$FH" review --path "$H" --verdict accept --task "$next" --base "$base" --migration "${FAKE_NEXT_MIGRATION:-none}"
    emit 0 false "ACCEPTED (v4, no tag)." ;;
  complete_ok)
    id="$(printf '%s' "$PROMPT" | sed -n 's/.*OWNER-DECISION: \([A-Z]*-[0-9.]*\).*/\1/p' | sed -n 1p)"
    python3 "$FH" complete --path "$H" --id "$id"
    emit 0 false "أُكملت الصيغة." ;;
  idfix_ok)
    id="$(printf '%s' "$PROMPT" | sed -n 's/.*the id \([A-Z]*-[0-9.]*\) follows.*/\1/p' | sed -n 1p)"
    python3 "$FH" idfix --path "$H" --id "$id"
    emit 0 false "أُصلح المعرّف." ;;
  mig_approve)
    emit 0 false '{"verdict": "APPROVE", "writes": ["documents_feature"], "reverse_scope": "noop: the seeded row stays (get_or_create)", "evidence": [{"file": "apps/sharwa-saas/documents/migrations/0004_fake.py", "loc": "4-6"}], "conditions": ["الصف المزروع وحده"], "rationale_ar": "زرع صف واحد بـ get_or_create"}' ;;
  mig_reject)
    emit 0 false '{"verdict": "REJECT", "writes": [], "reverse_scope": "none", "evidence": [{"file": "apps/sharwa-saas/documents/migrations/0004_fake.py", "loc": "4"}], "conditions": [], "rationale_ar": "الدالة تكتب خارج ما تنشئه"}' ;;
  exec_reg_bg|exec_reg_dies|exec_reg_forever)
    ensure_before
    mkdir -p src; printf 'task %s work %s\n' "$TASK" "$(date +%s%N)" >> "src/task${TASK}.py"
    commit_work "feat(027): task $TASK - fake work" "src/task${TASK}.py"
    case "$ACTION" in exec_reg_bg) start_regression exec finish ;; exec_reg_dies) start_regression exec die ;; *) start_regression exec forever ;; esac
    emit 0 false "أطلقت الانحدار وانتهت الجلسة قبل اكتماله." ;;
  exec_complete)
    python3 "$FH" exec-report --path "$H"
    emit 0 false "اعتمدت summary.tsv وأكملت التقرير." ;;
  review_reg_bg)
    start_regression review finish
    emit 0 false "أطلقت انحدار المراجع وانتهت الجلسة." ;;
  exec_stop_point)
    ensure_before
    mkdir -p src; printf 'task %s work %s\n' "$TASK" "$(date +%s%N)" >> "src/task${TASK}.py"
    commit_work "feat(027): task $TASK - fake work" "src/task${TASK}.py"
    sp=(--stop-point "${FAKE_STOP_ID:-T100}" --stop-text "${FAKE_STOP_TEXT:-نقطة توقف مخطَّطة لموافقة المالك على الخطوة التالية.}")
    [[ -n "${FAKE_STOP_DECISION:-}" ]] && sp+=(--stop-decision "$FAKE_STOP_DECISION")
    python3 "$FH" exec-report --path "$H" "${sp[@]}"
    emit 0 false "توقفت عند نقطة التوقف." ;;
  exec_ok|exec_badstatus|exec_blocked|exec_blocked_decision)
    ensure_before
    mkdir -p src; printf 'task %s work %s\n' "$TASK" "$(date +%s%N)" >> "src/task${TASK}.py"
    commit_work "feat(027): task $TASK - fake work" "src/task${TASK}.py"
    extra=(); [[ "$ACTION" == exec_badstatus ]] && extra+=(--bad-status); [[ "$ACTION" == exec_blocked ]] && extra+=(--blocked)
    [[ "$ACTION" == exec_blocked_decision ]] && extra+=(--blocked --decision-id "${FAKE_DECISION_ID:-X-${TASK}.1}")
    python3 "$FH" exec-report --path "$H" "${extra[@]}"
    emit 0 false "تم التنفيذ، STATUS: READY_FOR_REVIEW." ;;
  exec_limit)
    emit 1 true "You've hit your usage limit on this account. Your limit will reset at 3pm (UTC)." ;;
  exec_error)
    emit 1 true "Error: something unrelated to limits broke (EACCES)" ;;
  exec_mig_ok|exec_mig_removefield|exec_mig_runpython)
    ensure_before
    f="$(mig_file "${ACTION#exec_mig_}")"
    commit_work "feat(027): task $TASK - migration" "$f"
    python3 "$FH" exec-report --path "$H" --stop-point P-5
    emit 0 false "توقفت عند P-5." ;;
  p5_ok)
    tok=".claude/logs/.migrate-token"
    if [[ ! -f "$tok" || "$(cat "$tok")" != "$RUN_ID" ]]; then
      python3 "$FH" exec-report --path "$H" --blocked
      emit 0 false "BLOCKED: no migration token for run $RUN_ID"
    fi
    printf 'P5 applied in run %s\n' "$RUN_ID" > "src/p5-${TASK}.txt"; mkdir -p src
    commit_work "feat(027): task $TASK - P-5 applied" "src/p5-${TASK}.txt"
    python3 "$FH" p5-cleared --path "$H" --run "$RUN_ID"
    emit 0 false "P5-CLEARED-BY-GUARD." ;;
  statusfix_ok)
    python3 "$FH" fix-status --path "$H"
    emit 0 false "fixed" ;;
  review_accept|review_accept_mem2|review_decision|review_idle)
    printf '| row task %s | %s |\n' "$TASK" "$(date +%s)" >> restore-points.md
    commit_work "chore(rp): accept 027 task $TASK" restore-points.md
    git tag -a "$AFTER" -m "after" >/dev/null
    base="$(git rev-parse --short=8 HEAD)"
    next=$(( TASK + 1 ))
    mkdir -p .claude
    if [[ "$ACTION" == review_accept_mem2 ]]; then printf -- '- فخ 1 (%s)\n- فخ 2 (%s)\n' "$TASK" "$TASK" >> .claude/MEMORY.md
    elif [[ "$ACTION" != review_idle ]]; then printf -- '- فخ بيئي من المهمة %s\n' "$TASK" >> .claude/MEMORY.md; fi
    case "$ACTION" in
      review_idle)     python3 "$FH" review --path "$H" --verdict idle --task "$next" --base "$base" ;;
      review_decision) python3 "$FH" review --path "$H" --verdict decision --task "$next" --base "$base" --decision "E-${next}.1" --migration "${FAKE_NEXT_MIGRATION:-none}" ;;
      *)               python3 "$FH" review --path "$H" --verdict accept --task "$next" --base "$base" --migration "${FAKE_NEXT_MIGRATION:-none}" ;;
    esac
    emit 0 false "ACCEPTED. Checkpoint 3: هل أنتقل للمهمة التالية؟" ;;
  review_fix)
    python3 "$FH" review --path "$H" --verdict fix
    emit 0 false "NEEDS_FIX" ;;
  arb_approve)
    id="$(printf '%s' "$PROMPT" | sed -n 's/.*OWNER-DECISION: \([A-Z]*-[0-9.]*\).*/\1/p' | sed -n 1p)"
    emit 0 false "{\"id\": \"$id\", \"class\": \"non-critical\", \"verdict\": \"APPROVE\", \"decision_ar\": \"اعتماد التعديل كما اقترحه المخطِّط\", \"rationale_ar\": \"الاختبار يعدّ الأدوات حرفياً والمهمة تضيف أداة\", \"evidence\": [{\"file\": \"HANDOFF.md\", \"loc\": \"§4\"}], \"constraints\": [\"لا سطر آخر في الملف\"], \"memory_line_ar\": \"\"}" ;;
  arb_lowclass)
    id="$(printf '%s' "$PROMPT" | sed -n 's/.*OWNER-DECISION: \([A-Z]*-[0-9.]*\).*/\1/p' | sed -n 1p)"
    emit 0 false "{\"id\": \"$id\", \"class\": \"non-critical\", \"verdict\": \"APPROVE\", \"decision_ar\": \"x\", \"rationale_ar\": \"y\", \"evidence\": [{\"file\": \"HANDOFF.md\"}], \"constraints\": []}" ;;
  arb_reject)
    id="$(printf '%s' "$PROMPT" | sed -n 's/.*OWNER-DECISION: \([A-Z]*-[0-9.]*\).*/\1/p' | sed -n 1p)"
    emit 0 false "\`\`\`json
{\"id\": \"$id\", \"class\": \"non-critical\", \"verdict\": \"REJECT\", \"decision_ar\": \"رفض\", \"rationale_ar\": \"الخطة تكسر عقداً موثقاً\", \"evidence\": [{\"file\": \"HANDOFF.md\", \"loc\": \"§1\"}], \"constraints\": []}
\`\`\`" ;;
  arb_escalate)
    id="$(printf '%s' "$PROMPT" | sed -n 's/.*OWNER-DECISION: \([A-Z]*-[0-9.]*\).*/\1/p' | sed -n 1p)"
    emit 0 false "{\"id\": \"$id\", \"class\": \"critical\", \"verdict\": \"ESCALATE_TO_OWNER\", \"decision_ar\": \"إحالة\", \"rationale_ar\": \"الأدلة متناقضة\", \"evidence\": [{\"file\": \"HANDOFF.md\"}], \"constraints\": []}" ;;
  arb_badjson)
    emit 0 false "I think we should approve this, it looks fine." ;;
  dlg1_*|dlg2_*)
    id="$(printf '%s' "$PROMPT" | sed -n 's/.*DECISION-ID: \([A-Z]*-[0-9.]*\).*/\1/p' | sed -n 1p)"
    lvl=1; [[ "$ACTION" == dlg2_* ]] && lvl=2
    rl='{"push_force_history": false, "sharwa_db": false, "regression_bypass": false, "test_removed_or_skipped": false, "baseline_lowered": false, "live_calls": false, "protected_paths": false}'
    cls="non-critical"; [[ "$lvl" == 2 ]] && cls="critical"
    verdict="APPROVE"; sb="null"; sens="false"; lca=0; dec="قرار مفوَّض وهمي ($ACTION)"; cons='["عدّل السطر المسمّى وحده"]'
    case "$ACTION" in
      dlg1_livecalls) lca=50; dec="اعتماد 50 نداءً حياً"; cons='["--confirm-calls 50"]' ;;
      dlg2_budget_nocount) dec="اعتماد الميزانية كما اقترح المنفّذ"; cons='["--confirm-calls"]' ;;
      dlg2_budget_notext) lca=534; dec="اعتماد الخيار (ب) كما اقترح المنفّذ"; cons='["--confirm-calls 534"]' ;;
      dlg2_budget_0) lca=0; dec="لا نداء حياً جديداً: تُقبل المهمة بنتائجها" ;;
      dlg2_budget_*) lca="${ACTION#dlg2_budget_}"; dec="اعتماد $lca نداءً حياً للخطوة الثانية (الخيار ب)"; cons="[\"--confirm-calls $lca\", \"أي تجاوز أثناء التشغيل ⇒ BLOCKED\"]" ;;
    esac
    case "$ACTION" in
      dlg1_escalate) verdict="ESCALATE" ;;
      dlg1_critical) cls="critical" ;;
      dlg2_escalate_owner) verdict="ESCALATE_TO_OWNER" ;;
      dlg1_redline|dlg2_redline) rl="${rl/\"sharwa_db\": false/\"sharwa_db\": true}" ;;
      dlg2_setbase_head) sb="\"$(git rev-parse --short=8 HEAD)\"" ;;
      dlg2_approve) sens="true" ;;
      dlg1_direct|dlg2_direct) verdict="DIRECT"; dec="توجيه المحكّم: عدّل السطر بصيغة أخرى"; [[ -n "${FAKE_SCOPE_ADD:-}" ]] && extra_scope="$FAKE_SCOPE_ADD" ;;
      dlg1_deny|dlg2_deny) verdict="DENY"; dec="يُرفض الطلب"; cons='[]' ;;
      dlg1_esc) verdict="ESCALATE" ;;
    esac
    [[ "$verdict" == APPROVE && -n "${FAKE_SCOPE_ADD:-}" ]] && extra_scope="$FAKE_SCOPE_ADD"   # v4-fix2: APPROVE + scope_added
    body="\"id\": \"$id\", \"level\": $lvl, \"class\": \"$cls\", \"verdict\": \"$verdict\", \"decision_ar\": \"$dec\", \"rationale_ar\": \"مبرر وهمي: الخطة تقتضيه\", \"evidence\": [{\"file\": \"HANDOFF.md\", \"loc\": \"§4\"}], \"constraints\": $cons, \"set_base\": $sb, \"sensitive\": $sens, \"memory_line_ar\": \"\""
    [[ "$lca" != "0" || "$ACTION" == dlg2_budget_0 ]] && body="$body, \"live_calls_approved\": $lca"
    [[ "$ACTION" == dlg2_no_redlines ]] || body="$body, \"red_lines\": $rl"
    [[ -n "${extra_scope:-}" ]] && body="$body, \"scope_added\": [\"$extra_scope\"], \"option\": \"\""
    emit 0 false "{$body}" ;;
  *)
    echo "fake claude: unknown action $ACTION" >&2; exit 97 ;;
esac
