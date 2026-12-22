#!/usr/bin/env bash
# handoff-loop.sh v3.2 (v3 + two-level owner delegation: Opus then Fable; v3.2: delegated STOP-POINTs and live-call budget) — drives the HANDOFF protocol (.claude/HANDOFF_PROTOCOL.md) unattended from the WSL terminal.
#
#   READY_FOR_CODE / NEEDS_FIX  ->  claude -p "تسليم: نفّذ …"  --model "$EXEC_MODEL"    (implementer)
#   READY_FOR_REVIEW            ->  claude -p "تسليم: راجع …"  --model "$REVIEW_MODEL"  (independent reviewer)
#   OWNER-DECISION: <id>        ->  optional read-only arbiter session (--auto-decide), applied by handoff_tool.py
#
# Running this script is the owner's standing consent ("تسليم: نفّذ") for at most --max-tasks tasks of the active spec.
# It stops on: BLOCKED, STOP-POINT, an OWNER-DECISION it may not arbitrate, IDLE, any unexpected state, more than
# --max-rounds rounds of one task, a failed claude call, a step timeout, a broken invariant (branch, clean tree,
# -after tag), or the soft-stop file .claude/STOP_LOOP (checked before every step and while waiting for an account).
#
# Usage (from anywhere inside WSL):
#   .claude/handoff-loop.sh [--max-tasks N] [--max-rounds N] [--exec-model M] [--review-model M]
#                           [--allow-migrations off|spec|on] [--permission-mode MODE] [--dry-run]
#                           [--step-timeout-min N] [--max-wait-hours N] [--probe-timeout-sec N]
#                           [--auto-decide off|non-critical|all] [--non-critical-model M] [--critical-model M]
#                           [--max-auto-decisions N] [--max-auto-decisions-task N] [--delegate-owner] [--live-call-cap N]
#   touch .claude/STOP_LOOP        # soft stop: the current step finishes, the next one does not start
#   touch ~/claude-hub/data/signals/resume-now   # end an account cooldown wait early (the dashboard uses
#                                                # handoff_tool.py accounts-resume: cooldowns cleared under the flock)
# v3: claude is pinned first (absolute path, its folder first on PATH, node required); loop-state.json is replaced at
#   the start of every run; a step that ends while its detached full regression (C:\Users\Public\r<NNN>t<N>-exec|
#   review) still runs ⇒ phase waiting-regression, then one completion session of the same role.
# v3.1 owner delegation — on with --delegate-owner, DELEGATE_OWNER=1, or the file .claude/DELEGATE_OWNER (a standing
#   switch the owner creates once and deletes to stop; no expiry, no re-confirmation). It forces --auto-decide all,
#   raises the per-task cap to 3 (run cap = max-tasks × task cap) unless given, and decides open BLOCKED (§3) and
#   OWNER-DECISION (§3/§4) markers: Opus first (level 1), Fable on escalation or for core/auth/payment/tenant/contract
#   texts (level 2). Red lines, the migration token, STOP-POINT and the read-only session stay as they are. Without
#   it the behaviour is v3's. The key file changing during a run stops the loop (exit 1).
# v3.2 (delegation only): a non-migration STOP-POINT of §3 is decided too, starting at Fable (P-5 and any STOP-POINT whose
#   line names a migration keep the v3.1 behaviour: stop or the migration filter). A live-call budget (BUDGET_PATTERNS) is
#   decided by Fable alone (never Opus), within --live-call-cap (default 600) calls per task summed over its AUTO-FABLE
#   decisions; more goes to the owner. After any decided line in §3 the next implementer prompt carries the decision note.
#
# Defaults are the v1 behaviour: --allow-migrations off, --auto-decide off, 180 min per step, 6 h max wait.
# --allow-migrations accepts the old forms too: bare (= on), 0 (= off), 1 (= on).
# Environment overrides: EXEC_MODEL, REVIEW_MODEL, MAX_TASKS, MAX_ROUNDS, PERMISSION_MODE, CLAUDE_BIN, GIT_BIN,
#   DELEGATE_OWNER=1 (v3.1), HANDOFF_TOOL, CLAUDE_HUB (default ~/claude-hub; when it is missing the v2 account features are disabled and the
#   loop keeps its state under ~/.claude/handoff-loop).
# Files written: .claude/logs/<run>_*.{log,jsonl,err,live.log}, .claude/logs/loop-state.json (atomic, every
#   transition), .claude/logs/<run>_summary.md, .claude/logs/decisions.jsonl, .claude/handoff-archive.md,
#   .claude/logs/regression/<spec>-t<N>-<role>.json (written by the sessions through handoff_tool.py regression-register).
set -Eeuo pipefail

# ── classification patterns (the only place they live) ─────────────────────────────────────────────────────
# Usage-limit detection: applied ONLY to the final result event and the last 20 stderr lines of a non-zero exit.
LIMIT_PATTERNS='usage limit|rate[ _-]?limit|limit (will )?reset|hit your limit|reached your (usage|limit)|out of (extra )?usage|too many requests|\b429\b|overloaded|quota exceeded|capacity|try again (later|in)'
# Critical floor for OWNER-DECISION texts (the arbiter may raise, never lower; ambiguity ⇒ critical).
CRITICAL_PATTERNS='أمن|أمان|مصادقة|صلاحي|محفظ|دفع|مدفوع|سداد|tenant|schema|مخطط المتجر|\.env|عقود|contracts/|api-client|schema\.json|types\.ts|auth|security|permission|wallet|payment|refund|\bpay\b|sharwa pay'
# Never arbitrated in any mode (owner only). BLOCKED / STOP-POINT / migrations are handled before this check.
NEVER_ARBITRATE_PATTERNS='هجر|migrat|P-5|sqlmigrate|ميزانية|نداء حي|نداءات حية|live call|budget|خفض خط الأساس|lower(ing)? the baseline|حذف اختبار|إزالة اختبار|تخطي اختبار|تعطيل اختبار|skip(ping)? (a |the )?test|delet(e|ing) (a |the )?test|remov(e|ing) (a |the )?test|توسيع النطاق|خارج tasks\.md|outside tasks\.md|out of scope|git push|merge|rebase|force|حذف وسم|tag -d|\.env|C:\\sharwa-backups|support-onboarding|cache_data|\*\.sql'
# v3.1 delegation only: the START level (a match ⇒ Fable directly, no wasted Opus call). It never stops anything.
DELEGATE_CRITICAL_PATTERNS='(^|[^A-Za-z_])core/|النواة|استثناء معماري|architect|مصادقة|\bauth|محفظ|wallet|دفع|payment|refund|sharwa pay|django-tenants|schema_context|مخطط المتجر|packages/api-client|contracts/|schema\.json|types\.ts'
# v3.2 delegation only: a live-call budget decision ⇒ level 2 (Fable) directly, zero Opus calls, within the task cap.
# (A migration STOP-POINT — P-5 or migrat|هجر|sqlmigrate|migrate_schemas on its line — is recognised by handoff_tool markers.)
BUDGET_PATTERNS='ميزاني|نداء(ات)?[[:space:]]+(ال)?حي|النداءات الحية|نداءات حية|live[ -]?calls?|budget|--confirm-calls|plan-only'

# ── defaults (v1 + v2) ───────────────────────────────────────────────────────────────────────────────────
EXEC_MODEL="${EXEC_MODEL:-sonnet}"
REVIEW_MODEL="${REVIEW_MODEL:-opus}"
MAX_TASKS="${MAX_TASKS:-3}"
MAX_ROUNDS="${MAX_ROUNDS:-3}"
PERMISSION_MODE="${PERMISSION_MODE:-auto}"     # claude -p denies every prompting tool call unless a mode allows it
CLAUDE_BIN="${CLAUDE_BIN:-claude}"
GIT_BIN="${GIT_BIN:-git.exe}"                  # git.exe only in this tree (protocol §5); overridable for the fake engine
ALLOW_MIGRATIONS="off"                         # off | spec | on
DRY_RUN=0
STEP_TIMEOUT_MIN=180
MAX_WAIT_HOURS=6
AUTO_DECIDE="off"                              # off | non-critical | all
NON_CRITICAL_MODEL="opus"
CRITICAL_MODEL=""                              # default: the successful Fable id from models-probe.json
MAX_AUTO_DECISIONS=5
MAX_AUTO_DECISIONS_TASK=2
PROBE_TIMEOUT_SEC="${PROBE_TIMEOUT_SEC:-180}"  # one "ok" model probe (a cold Fable start took 51 s; 60 s was too tight)
FIX_MODEL="${FIX_MODEL:-haiku}"                # the one-shot STATUS-line repair
DELEGATE_FLAG=0; DELEGATE=0; DELEGATE_SOURCE=""  # v3.1 owner delegation (flag | env DELEGATE_OWNER=1 | file)
MAX_AUTO_DECISIONS_SET=0; MAX_AUTO_DECISIONS_TASK_SET=0
LIVE_CALL_CAP_TASK=600                          # v3.2: live calls a delegate may approve per task (sum), more ⇒ owner
HUB="${CLAUDE_HUB:-$HOME/claude-hub}"

usage() { sed -n '2,43p' "$0" | sed 's/^# \{0,1\}//'; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --max-tasks)        MAX_TASKS="${2:?--max-tasks needs a number}"; shift 2 ;;
    --max-rounds)       MAX_ROUNDS="${2:?--max-rounds needs a number}"; shift 2 ;;
    --exec-model)       EXEC_MODEL="${2:?--exec-model needs a model}"; shift 2 ;;
    --review-model)     REVIEW_MODEL="${2:?--review-model needs a model}"; shift 2 ;;
    --permission-mode)  PERMISSION_MODE="${2:?--permission-mode needs a mode}"; shift 2 ;;
    --allow-migrations)
      case "${2:-}" in
        off|0)   ALLOW_MIGRATIONS="off";  shift 2 ;;
        on|1)    ALLOW_MIGRATIONS="on";   shift 2 ;;
        spec)    ALLOW_MIGRATIONS="spec"; shift 2 ;;
        *)       ALLOW_MIGRATIONS="on";   shift ;;          # old bare form = on
      esac ;;
    --step-timeout-min) STEP_TIMEOUT_MIN="${2:?--step-timeout-min needs minutes}"; shift 2 ;;
    --max-wait-hours)   MAX_WAIT_HOURS="${2:?--max-wait-hours needs hours}"; shift 2 ;;
    --probe-timeout-sec) PROBE_TIMEOUT_SEC="${2:?--probe-timeout-sec needs seconds}"; shift 2 ;;
    --auto-decide)      AUTO_DECIDE="${2:?--auto-decide needs off|non-critical|all}"; shift 2 ;;
    --non-critical-model) NON_CRITICAL_MODEL="${2:?--non-critical-model needs a model}"; shift 2 ;;
    --critical-model)   CRITICAL_MODEL="${2:?--critical-model needs a model}"; shift 2 ;;
    --max-auto-decisions) MAX_AUTO_DECISIONS="${2:?--max-auto-decisions needs a number}"; MAX_AUTO_DECISIONS_SET=1; shift 2 ;;
    --max-auto-decisions-task) MAX_AUTO_DECISIONS_TASK="${2:?--max-auto-decisions-task needs a number}"; MAX_AUTO_DECISIONS_TASK_SET=1; shift 2 ;;
    --delegate-owner)   DELEGATE_FLAG=1; shift ;;
    --live-call-cap)    LIVE_CALL_CAP_TASK="${2:?--live-call-cap needs a number}"; shift 2 ;;
    --dry-run)          DRY_RUN=1; shift ;;
    -h|--help)          usage; exit 0 ;;
    *) echo "handoff-loop: unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done
for v in MAX_TASKS MAX_ROUNDS STEP_TIMEOUT_MIN MAX_WAIT_HOURS MAX_AUTO_DECISIONS MAX_AUTO_DECISIONS_TASK; do
  [[ "${!v}" =~ ^[0-9]+$ ]] || { echo "handoff-loop: --${v,,} must be a non-negative integer" >&2; exit 2; }
done
[[ "$MAX_TASKS" =~ ^[1-9][0-9]*$ ]]  || { echo "handoff-loop: --max-tasks must be a positive integer" >&2; exit 2; }
[[ "$MAX_ROUNDS" =~ ^[1-9][0-9]*$ ]] || { echo "handoff-loop: --max-rounds must be a positive integer" >&2; exit 2; }
[[ "$STEP_TIMEOUT_MIN" =~ ^[1-9][0-9]*$ ]] || { echo "handoff-loop: --step-timeout-min must be positive" >&2; exit 2; }
[[ "$PROBE_TIMEOUT_SEC" =~ ^[1-9][0-9]*$ ]] || { echo "handoff-loop: --probe-timeout-sec must be a positive integer" >&2; exit 2; }
[[ "$LIVE_CALL_CAP_TASK" =~ ^[1-9][0-9]*$ ]] || { echo "handoff-loop: --live-call-cap must be a positive integer" >&2; exit 2; }
case "$AUTO_DECIDE" in off|non-critical|all) ;; *) echo "handoff-loop: --auto-decide must be off|non-critical|all" >&2; exit 2 ;; esac

# ── v3: pin claude before anything else (absolute path, its folder first on PATH, node present) ─────────────
# A non-interactive shell (the dashboard, wsl.exe from a .bat) does not load nvm: resolve the binary once, here.
CLAUDE_FOUND=""; CLAUDE_VERSION=""; NODE_BIN=""; NODE_VERSION=""
pin_claude() {
  local -a tried=()
  local found="" abs cand newest=""
  if [[ "$CLAUDE_BIN" == /* ]]; then
    tried+=("$CLAUDE_BIN"); [[ -e "$CLAUDE_BIN" ]] && found="$CLAUDE_BIN"
  else
    tried+=("PATH:$CLAUDE_BIN")
    cand="$(command -v -- "$CLAUDE_BIN" 2>/dev/null || true)"
    [[ "$cand" == /* ]] && found="$cand"
    if [[ -z "$found" ]]; then
      tried+=("$HOME/.local/bin/claude")
      if [[ -e "$HOME/.local/bin/claude" ]]; then
        found="$HOME/.local/bin/claude"
      else
        newest="$(ls -1d "$HOME"/.nvm/versions/node/*/bin/claude 2>/dev/null | sort -V | tail -n 1 || true)"
        tried+=("$HOME/.nvm/versions/node/*/bin/claude${newest:+ (newest: $newest)}")
        [[ -n "$newest" && -e "$newest" ]] && found="$newest"
      fi
    fi
  fi
  if [[ -z "$found" ]]; then
    echo "handoff-loop: claude not found — tried: ${tried[*]}" >&2
    exit 2
  fi
  abs="$(readlink -f -- "$found" 2>/dev/null || true)"
  if [[ -z "$abs" || ! -f "$abs" || ! -x "$abs" ]]; then
    echo "handoff-loop: claude at $found (→ ${abs:-?}) is not an executable file — tried: ${tried[*]}" >&2
    exit 2
  fi
  CLAUDE_FOUND="$found"; CLAUDE_BIN="$abs"
  PATH="$(dirname -- "$found"):$PATH"; export PATH
  NODE_BIN="$(command -v node 2>/dev/null || true)"
  if [[ -z "$NODE_BIN" ]]; then
    echo "handoff-loop: node not found on PATH after adding $(dirname -- "$found") (claude=$CLAUDE_BIN; tried: ${tried[*]})" >&2
    exit 2
  fi
  CLAUDE_VERSION="$(timeout 20 "$CLAUDE_BIN" --version 2>/dev/null | tr -d '\r' | head -n 1 || true)"
  NODE_VERSION="$(timeout 20 "$NODE_BIN" --version 2>/dev/null | tr -d '\r' | head -n 1 || true)"
}
pin_claude

# ── paths ────────────────────────────────────────────────────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$SCRIPT_DIR/.." && pwd)"
HANDOFF="$REPO/HANDOFF.md"
PROTOCOL="$REPO/.claude/HANDOFF_PROTOCOL.md"
LOG_DIR="$REPO/.claude/logs"
STOP_FILE="$REPO/.claude/STOP_LOOP"
EXCLUDE="$REPO/.git/info/exclude"
GUARD="$REPO/.claude/loop-guard.sh"
MEMORY="$REPO/.claude/MEMORY.md"
ARCHIVE="$REPO/.claude/handoff-archive.md"
STATE_FILE="$LOG_DIR/loop-state.json"
DECISIONS_LOG="$LOG_DIR/decisions.jsonl"
VERDICT_DIR="$LOG_DIR/verdicts"     # v3.2 fix: an applicable delegated verdict kept until it is applied
TOKEN_FILE="$LOG_DIR/.migrate-token"
RUN_ID="$(date +%Y%m%d-%H%M%S)"
LOOP_LOG="$LOG_DIR/${RUN_ID}_loop.log"
SUMMARY="$LOG_DIR/${RUN_ID}_summary.md"
REPO_SLUG="$(printf '%s' "$REPO" | tr -c 'A-Za-z0-9_.-' '_')"

HUB_OK=0
if [[ -d "$HUB" ]]; then HUB_OK=1; DATA_DIR="$HUB/data"; else DATA_DIR="$HOME/.claude/handoff-loop"; fi
GLOBAL_MEMORY="$HUB/data/GLOBAL_MEMORY.md"      # Claude Hub global memory; project memory is .claude/MEMORY.md
LOCK_DIR="$DATA_DIR/locks"
ACCOUNTS_FILE="$DATA_DIR/accounts.json"         # owned by the dashboard: read-only here
ACCOUNTS_STATE="$DATA_DIR/accounts-state.json"  # owned by this script, written through handoff_tool (flock + atomic)
SIGNALS_DIR="$DATA_DIR/signals"
MODELS_PROBE="$DATA_DIR/models-probe.json"
TOOL="${HANDOFF_TOOL:-}"
for cand in "$TOOL" "$HUB/bin/handoff_tool.py" "$HOME/.claude/bin/handoff_tool.py" "$SCRIPT_DIR/handoff_tool.py"; do
  [[ -n "$cand" && -f "$cand" ]] && { TOOL="$cand"; break; }
done

[[ -f "$HANDOFF" ]]  || { echo "handoff-loop: $HANDOFF not found" >&2; exit 2; }
[[ -f "$PROTOCOL" ]] || { echo "handoff-loop: $PROTOCOL not found" >&2; exit 2; }
[[ -n "$TOOL" && -f "$TOOL" ]] || { echo "handoff-loop: handoff_tool.py not found (looked in \$HANDOFF_TOOL, $HUB/bin, ~/.claude/bin, $SCRIPT_DIR)" >&2; exit 2; }
command -v python3 >/dev/null || { echo "handoff-loop: python3 is required" >&2; exit 2; }
mkdir -p "$LOG_DIR" "$LOCK_DIR" "$SIGNALS_DIR"
cd "$REPO"

# v3.1: owner delegation is read ONCE here (flag, then env, then the key file); no time limit of any kind.
DELEGATE_FILE="$REPO/.claude/DELEGATE_OWNER"
if [[ -e "$DELEGATE_FILE" ]]; then DELEGATE_FILE_AT_START=1; else DELEGATE_FILE_AT_START=0; fi
if (( DELEGATE_FLAG )); then DELEGATE=1; DELEGATE_SOURCE="flag"
elif [[ "${DELEGATE_OWNER:-}" == "1" ]]; then DELEGATE=1; DELEGATE_SOURCE="env"
elif (( DELEGATE_FILE_AT_START )); then DELEGATE=1; DELEGATE_SOURCE="file"
fi
DELEGATE_FORCED_AUTO=""
if (( DELEGATE )); then
  [[ "$AUTO_DECIDE" != "all" ]] && DELEGATE_FORCED_AUTO="$AUTO_DECIDE"
  AUTO_DECIDE="all"
  (( MAX_AUTO_DECISIONS_TASK_SET )) || MAX_AUTO_DECISIONS_TASK=3
  (( MAX_AUTO_DECISIONS_SET )) || MAX_AUTO_DECISIONS=$(( MAX_TASKS * MAX_AUTO_DECISIONS_TASK ))
fi

# Keep the loop's local files out of git (the tree must stay clean for the implementer's precondition, protocol §9 step 3).
ensure_excluded() {
  local line="$1" existing
  [[ -f "$EXCLUDE" ]] || return 0
  existing="$(tr -d '\r' < "$EXCLUDE")"
  case $'\n'"$existing"$'\n' in *$'\n'"$line"$'\n'*) return 0 ;; esac
  if [[ -s "$EXCLUDE" && "$(tail -c 1 "$EXCLUDE" | od -An -c | tr -d ' ')" != '\n' ]]; then printf '\r\n' >> "$EXCLUDE"; fi
  printf '%s\r\n' "$line" >> "$EXCLUDE"
}
ensure_excluded "/.claude/logs/"
ensure_excluded "/.claude/STOP_LOOP"
ensure_excluded "/.claude/handoff-loop.sh"
ensure_excluded "/.claude/MEMORY.md"
ensure_excluded "/.claude/handoff-archive.md"
ensure_excluded "/.claude/loop-guard.sh"
ensure_excluded "/.claude/DELEGATE_OWNER"

# One loop at a time — the lock lives outside /mnt/c (flock on DrvFs is not reliable).
exec 9>"$LOCK_DIR/handoff-loop.${REPO_SLUG}.lock"
if command -v flock >/dev/null && ! flock -n 9; then echo "handoff-loop: another loop is running (lock $LOCK_DIR/handoff-loop.${REPO_SLUG}.lock)" >&2; exit 2; fi

# ── logging, state, stop ─────────────────────────────────────────────────────────────────────────────────
log()  { printf '%s  %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOOP_LOG"; }
warn() { log "WARNING: $*"; }

# v3: the first write of every run REPLACES loop-state.json (no merge): a new run_id/pid/start and an explicit
# null stop_reason/ended/exit_code, so a stale stop of an earlier run is never shown as this run's. Only the
# previous run's interruption record is carried (read here, before the reset) so a real run can resume it.
INTERRUPTED=0; INTERRUPTED_STEP=""; INTERRUPTED_TASK=""; INTERRUPTED_PHASE=""; INTERRUPTED_RUN=""; resume_count=0
if [[ -f "$STATE_FILE" && $DRY_RUN -eq 0 ]]; then
  prev_state="$(python3 -I - "$STATE_FILE" <<'PY'
import json, shlex, sys
try: d = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception: d = {}
if not isinstance(d, dict): d = {}
if str(d.get("interrupted")) in ("1", "True", "true"):
    for k, var in (("interrupted_step", "INTERRUPTED_STEP"), ("interrupted_task", "INTERRUPTED_TASK"), ("interrupted_phase", "INTERRUPTED_PHASE"),
                   ("interrupted_run", "INTERRUPTED_RUN"), ("resume_count", "resume_count")):
        v = d.get(k); print(f"{var}={shlex.quote('' if v is None else str(v))}")
    print("INTERRUPTED=1")
PY
)" || prev_state=""
  eval "$prev_state"
  [[ "$resume_count" =~ ^[0-9]+$ ]] || resume_count=0
fi
python3 -I "$TOOL" state-write --path "$STATE_FILE" --reset \
   --set "run_id=$RUN_ID" --set "pid=$$" --set "started=$(date '+%Y-%m-%d %H:%M:%S')" --set "phase=init" --set "step=init" \
   --set-json "stop_reason=null" --set-json "ended=null" --set-json "exit_code=null" \
   --set "claude_bin=$CLAUDE_BIN" --set "claude_found=$CLAUDE_FOUND" --set "claude_version=$CLAUDE_VERSION" \
   --set "node_bin=$NODE_BIN" --set "node_version=$NODE_VERSION" --set "dry_run=$DRY_RUN" \
   --set "interrupted=$INTERRUPTED" --set "interrupted_step=$INTERRUPTED_STEP" --set "interrupted_task=$INTERRUPTED_TASK" \
   --set "interrupted_phase=$INTERRUPTED_PHASE" --set "interrupted_run=$INTERRUPTED_RUN" --set "resume_count=$resume_count" \
   --set "delegate_owner=$DELEGATE" --set "delegate_source=$DELEGATE_SOURCE" --set "live_call_cap=$LIVE_CALL_CAP_TASK" >/dev/null \
  || { echo "handoff-loop: could not reset $STATE_FILE" >&2; exit 2; }
log "claude: $CLAUDE_BIN (found as $CLAUDE_FOUND) version=${CLAUDE_VERSION:-?} · node: $NODE_BIN version=${NODE_VERSION:-?}"
(( INTERRUPTED )) && log "previous run $INTERRUPTED_RUN left an interrupted '$INTERRUPTED_STEP' step (phase $INTERRUPTED_PHASE, resumes so far: $resume_count)"

# claude feature detection (once)
CLAUDE_HELP="$("$CLAUDE_BIN" --help 2>&1 || true)"
has_help() { [[ "$CLAUDE_HELP" == *"$1"* ]]; }
SUPPORTS_STREAM=0;   has_help "stream-json"   && SUPPORTS_STREAM=1
SUPPORTS_SETTINGS=0; has_help "--settings"    && SUPPORTS_SETTINGS=1
SUPPORTS_ALLOWED=0;  has_help "--allowedTools" && SUPPORTS_ALLOWED=1
SUPPORTS_DISALLOWED=0; has_help "--disallowedTools" && SUPPORTS_DISALLOWED=1
SUPPORTS_DONTASK=0;  has_help "dontAsk"       && SUPPORTS_DONTASK=1
SUPPORTS_MAXTURNS=0; has_help "--max-turns"   && SUPPORTS_MAXTURNS=1     # probe only: used when the CLI lists it
SUPPORTS_TOOLS=0;    has_help "--tools <"     && SUPPORTS_TOOLS=1        # probe only: --tools "" = no built-in tool

# every git.exe / python call goes through timeout
g()  { timeout 60 "$GIT_BIN" "$@"; }
ht() { timeout 60 python3 -I "$TOOL" --repo "$REPO" --handoff "$HANDOFF" --git "$GIT_BIN" "$@"; }

# counters and run state
declare -A attempts=()        # exec attempts per task (limit retries excluded) → --max-rounds
declare -A backoff=()         # minutes per account:model when no reset time could be parsed
declare -A probed_ok=()       # account:model → 1 after a successful "ok" probe this run
declare -A auto_per_task=()
tasks_done=0; runs=0; limit_hits=0; auto_decisions=0; wait_seconds=0     # resume_count: read before the state reset
accepted_list=""; accounts_used=""; EXCLUDED_ACCOUNTS=""
ACTIVE_ACCOUNT=""; ACTIVE_CONFIG_DIR=""; CUR_MODEL=""; CUR_STEP="init"; CUR_PHASE="init"; COOLDOWN_UNTIL=""
LAST_RC=0; LAST_JSONL=""; LAST_ERR=""; LAST_TEXT=""; LAST_LOG=""; FMT_PID=""
H_STATUS=""; H_STATUS_OK=0; H_STATUS_COUNT=0; H_TASK_KEY=""; H_TASK_NO=""; H_TASK_SLUG="task"; H_SPEC=""; H_ROUND=""
H_BRANCH=""; H_BASE=""; H_BEFORE_TAG=""; H_AFTER_TAG=""; H_MIGRATION_MODE="none"; H_MIGRATION_ITEMS="[]"; H_HEADER_NO_MIGRATION=0
H_MIGRATION_LINE=""; H_EOL=""; H_LINES=0
DECISION_LEVEL=""; TASK_AUTO_DECISIONS=0; DVC=""   # v3.1 delegation

write_state() {   # write_state [extra --set k=v ...]
  ht state-write --path "$STATE_FILE" \
     --set "run_id=$RUN_ID" --set "pid=$$" --set "task=$H_TASK_KEY" --set "task_slug=$H_TASK_SLUG" --set "spec=$H_SPEC" \
     --set "status=$H_STATUS" --set "step=$CUR_STEP" --set "phase=$CUR_PHASE" --set "account=$ACTIVE_ACCOUNT" \
     --set "model=$CUR_MODEL" --set "tasks_done=$tasks_done" --set "runs=$runs" --set "limit_hits=$limit_hits" \
     --set "auto_decisions=$auto_decisions" --set "wait_seconds=$wait_seconds" --set "cooldown_until=$COOLDOWN_UNTIL" \
     --set "interrupted=$INTERRUPTED" --set "interrupted_step=$INTERRUPTED_STEP" --set "interrupted_task=$INTERRUPTED_TASK" \
     --set "interrupted_phase=$INTERRUPTED_PHASE" --set "interrupted_run=$INTERRUPTED_RUN" --set "resume_count=$resume_count" \
     --set "allow_migrations=$ALLOW_MIGRATIONS" --set "auto_decide=$AUTO_DECIDE" --set "dry_run=$DRY_RUN" \
     --set "exec_model=$EXEC_MODEL" --set "review_model=$REVIEW_MODEL" --set "stream_json=$SUPPORTS_STREAM" \
     --set "delegate_owner=$DELEGATE" --set "delegate_source=$DELEGATE_SOURCE" --set "decision_level=$DECISION_LEVEL" \
     --set "task_auto_decisions=$TASK_AUTO_DECISIONS" --set "live_call_cap=$LIVE_CALL_CAP_TASK" "$@" >/dev/null \
     || warn "could not write $STATE_FILE"
}

write_summary() {
  local reason="$1" decisions=""
  if [[ -f "$DECISIONS_LOG" ]]; then
    decisions="$(python3 -I - "$DECISIONS_LOG" "$RUN_ID" "$DELEGATE" <<'PY'
import json, sys
rows = []; review = []
for raw in open(sys.argv[1], "rb"):
    try: d = json.loads(raw.decode("utf-8"))
    except ValueError: continue
    if d.get("run_id") == sys.argv[2]:
        if sys.argv[3] == "1":
            rows.append(f"| `{d.get('id')}` | {d.get('class')} | {d.get('model')} | {d.get('by') or '—'} | {d.get('level') or '—'} | `{d.get('next_status')}` | {str(d.get('decision_ar') or '')[:120]} |")
            if d.get("sensitive") is True or d.get("by") == "AUTO-FABLE":
                review.append(f"- `{d.get('id')}` ({d.get('by')}، المستوى {d.get('level')}{'، حساس' if d.get('sensitive') is True else ''}): {str(d.get('decision_ar') or '')[:200]}")
        else:
            rows.append(f"| `{d.get('id')}` | {d.get('class')} | {d.get('model')} | `{d.get('next_status')}` | {str(d.get('decision_ar') or '')[:120]} |")
print("\n".join(rows))
if review:
    print("\x1e" + "\n".join(review))
PY
)" || decisions=""
  fi
  {
    printf '# ملخص التشغيل `%s`\n\n' "$RUN_ID"
    printf -- '- **سبب التوقف:** %s\n' "$reason"
    printf -- '- **المهام المقبولة:** %s / %s%s\n' "$tasks_done" "$MAX_TASKS" "${accepted_list:+ — $accepted_list}"
    printf -- '- **نداءات claude:** %s · **ضربات حد الاستخدام:** %s · **زمن الانتظار:** %s ث\n' "$runs" "$limit_hits" "$wait_seconds"
    printf -- '- **الحسابات المستعملة:** %s\n' "${accounts_used:-—}"
    printf -- '- **الإعدادات:** allow-migrations=%s · auto-decide=%s · exec=%s · review=%s · stream-json=%s\n' "$ALLOW_MIGRATIONS" "$AUTO_DECIDE" "$EXEC_MODEL" "$REVIEW_MODEL" "$SUPPORTS_STREAM"
    if (( DELEGATE )); then printf -- '- **تفويض المالك:** مفعَّل (المصدر: %s) · سقف المهمة %s · سقف التشغيل %s\n' "$DELEGATE_SOURCE" "$MAX_AUTO_DECISIONS_TASK" "$MAX_AUTO_DECISIONS"; fi
    printf '\n## الجولات\n\n| المهمة | محاولات التنفيذ في هذا التشغيل |\n|---|---|\n'
    for k in "${!attempts[@]}"; do printf '| %s | %s |\n' "$k" "${attempts[$k]}"; done
    printf '\n## القرارات التلقائية\n\n'
    if (( DELEGATE )); then
      local drows="${decisions%%$'\x1e'*}" dreview=""
      [[ "$decisions" == *$'\x1e'* ]] && dreview="${decisions#*$'\x1e'}"
      drows="${drows%$'\n'}"
      if [[ -n "$drows" ]]; then printf '| المعرّف | التصنيف | النموذج | المفوَّض | المستوى | الحالة التالية | القرار |\n|---|---|---|---|---|---|---|\n%s\n' "$drows"; else printf 'لا شيء.\n'; fi
      printf '\n## قرارات مفوَّضة تنتظر مراجعتك اللاحقة\n\n%s\n' "${dreview:-لا شيء.}"
    elif [[ -n "$decisions" ]]; then printf '| المعرّف | التصنيف | النموذج | الحالة التالية | القرار |\n|---|---|---|---|---|\n%s\n' "$decisions"; else printf 'لا شيء.\n'; fi
    printf '\n## الملفات\n\n- السجل: `%s`\n- الحالة: `%s`\n' "${LOOP_LOG#"$REPO"/}" "${STATE_FILE#"$REPO"/}"
  } > "$SUMMARY" 2>/dev/null || warn "could not write $SUMMARY"
}

cleanup() {
  [[ -n "$FMT_PID" ]] && kill "$FMT_PID" 2>/dev/null || true
  rm -f "$TOKEN_FILE" 2>/dev/null || true
}
trap cleanup EXIT
trap 'log "internal error at line $LINENO (exit $?)"; CUR_PHASE=error; write_state --set "stop_reason=internal error at line $LINENO"; write_summary "internal error at line $LINENO"' ERR

stop() {   # stop "<reason>" [exit code]
  local code="${2:-0}"
  trap - ERR
  log "STOP: $1"
  log "summary: tasks_accepted=$tasks_done runs=$runs limit_hits=$limit_hits auto_decisions=$auto_decisions wait_seconds=$wait_seconds"
  CUR_PHASE="stopped"
  write_state --set "stop_reason=$1" --set "exit_code=$code" --set "ended=$(date '+%Y-%m-%d %H:%M:%S')"
  write_summary "$1"
  log "summary file: ${SUMMARY#"$REPO"/}"
  exit "$code"
}

# ── HANDOFF.md readers (all through handoff_tool: no grep -q / head under pipefail) ──────────────────────
refresh() {
  local out
  out="$(ht --shell read)" || stop "handoff_tool read failed: $out" 1
  eval "$out"
}
read_markers() {   # read_markers <section> <prefix>   → <prefix>BLOCKED / STOP_POINT / OWNER_DECISION / DECISION_IDS / DECISION_WITHOUT_ID / STOP_POINT_IDS
  local out
  out="$(ht --shell --prefix "$2" markers --section "$1")" || stop "handoff_tool markers failed: $out" 1
  eval "$out"
}
json_field() {   # json_field <file> <key>  (prints the value; empty when missing)
  python3 -I - "$1" "$2" <<'PY'
import json, sys
try:
    v = json.load(open(sys.argv[1], encoding="utf-8")).get(sys.argv[2])
except Exception:
    v = None
if isinstance(v, bool): print("1" if v else "0")
elif v is None: print("")
elif isinstance(v, (list, dict)): print(json.dumps(v, ensure_ascii=False))
else: print(v)
PY
}
current_branch() { g rev-parse --abbrev-ref HEAD 2>/dev/null | tr -d '\r\n' || true; }
tree_clean() { local s; s="$(g --no-optional-locks status --porcelain 2>/dev/null)" || return 2; [[ -z "$s" ]]; }
tag_exists() { g rev-parse --verify --quiet "refs/tags/$1" >/dev/null 2>&1; }
check_branch_invariant() {
  local br; br="$(current_branch)"
  [[ -n "$br" ]] || stop "cannot read the current branch with $GIT_BIN" 1
  [[ -n "$H_BRANCH" ]] || stop "HANDOFF.md header names no branch (الفرع)" 1
  [[ "$br" == "$H_BRANCH" ]] || stop "invariant broken: current branch '$br' ≠ HANDOFF.md branch '$H_BRANCH'" 1
}

# ── prompts ──────────────────────────────────────────────────────────────────────────────────────────────
COMMON_RULES="You were started non-interactively by .claude/handoff-loop.sh (run $RUN_ID). Nobody can answer a question during this run.
Read .claude/HANDOFF_PROTOCOL.md, HANDOFF.md and CLAUDE.md first and follow them exactly: git.exe only (never Linux git), the Windows toolchain through cmd.exe /c and venv/Scripts/python.exe, the anti-hang limits, explicit-path commits, Arabic for everything written for the owner.
Local memory: before you start, also read these two files when they exist (a missing file is normal, not an error): project memory .claude/MEMORY.md and the owner's global memory $GLOBAL_MEMORY. They carry lessons and environment constraints from earlier tasks; on any conflict HANDOFF.md, the protocol and CLAUDE.md win. Both files are local and untracked: never git add or commit them, and never edit the global memory.
Decisions: a line AUTO-DECIDED-OPUS: <id> or AUTO-DECIDED-FABLE: <id> in HANDOFF.md section 4 is the owner's decision for that id — apply it, never re-open it, never ask it again. Every new OWNER-DECISION you write must carry an id of the form <LETTERS>-<N> or <LETTERS>-<N>.<M> (for example E-8.2, OD-9.1) that was never used before in this spec; a decision line without such an id stops the loop for the owner.
Never: git push, merge, rebase, branch switch or creation, --force, tag deletion, editing .env, touching C:\\sharwa-backups, support-onboarding/, cache_data/ or *.sql dumps, stopping processes you did not start, using ports 3000/8000, live model calls without an owner-approved budget, running .claude/handoff-loop.sh, or creating/deleting .claude/STOP_LOOP.
A PreToolUse guard refuses the forbidden git commands and any migrate/migrate_schemas without the loop's token; a refusal is final, do not look for another way around it.
Do exactly one step of the protocol, then stop."

# ── v3.1: red lines and delegated-decision rules (only when the owner delegated) ─────────────────────────────
RED_LINES='Red lines — no decision, automatic or delegated, can authorise them; an AUTO-DECIDED line that seems to is void for that part (write BLOCKED: RED-LINE and stop): (1) git push in any form, --force, merge, rebase, reset --hard, branch switch or creation, tag deletion or move; (2) touching the development/production database sharwa_db outside the loop'"'"'s own migration token: no migrate/migrate_schemas, no manual SQL, no reverse migration there, no approval of migration SQL (P-5); (3) bypassing the regression: skipping, shortening or not re-running the full regression, deleting, skipping or disabling a test, lowering a baseline count, accepting a failure or a TIMEOUT; (4) live model calls beyond the count approved for this task, or any live call before a count is approved; .env, C:\sharwa-backups, support-onboarding/, cache_data/, *.sql dumps, the owner'"'"'s processes and ports 3000/8000.'
ATTRIBUTION_RULE='Never attribute your decision to the owner personally: any text you direct the implementer to write says «اعتُمد بتفويض المالك (AUTO-OPUS|AUTO-FABLE <id>)», never «اعتمده المالك». Your decision never replaces the owner'"'"'s line-by-line review of sensitive areas (AGENTS.md rule 5) and never waives any gate of the task.'
DELEGATE_EXEC_RULE=""; DELEGATE_REVIEW_RULE=""; DELEGATE_STATUSFIX_RULE=""
if (( DELEGATE )); then
  DELEGATE_STATUSFIX_RULE="
$RED_LINES"
  COMMON_RULES+="
$RED_LINES
Delegation (the owner's standing authorisation for this run): a line AUTO-DECIDED-OPUS (BLOCKED): <id>, AUTO-DECIDED-FABLE (BLOCKED): <id> or AUTO-DECIDED-FABLE (STOP-POINT): <id> in section 3, and every AUTO-DECIDED-* block, is a decision delegated with the owner's authority: apply it and never re-open it. A live-call count approved in an AUTO-DECIDED-FABLE block (النداءات الحية المعتمدة) is an owner-approved budget by delegation: never exceed it; reaching it ⇒ stop with BLOCKED. Never write «اعتمده المالك» for an automatic decision: write «اعتُمد بتفويض المالك (AUTO-OPUS|AUTO-FABLE <id>)».
Never create or delete .claude/DELEGATE_OWNER."
  DELEGATE_EXEC_RULE="
Delegation: every BLOCKED you write must be accompanied in section 3 by exactly one line OWNER-DECISION: <new id> — <the question>, with a new id never used in this spec, and under it the options (أ/ب/ج), your recommendation and the exact files and lines concerned, so that it can be decided without the owner."
  DELEGATE_REVIEW_RULE="
Delegation: a delegated decision (AUTO-DECIDED-*) never waives the full regression, the comparison of the counts with the baseline, or the list of what waits for the owner's line-by-line review; name every delegated decision marked حساس (sensitive) in that list.
Live calls: when the task ran live model calls, verify that the actual count printed in the report (and in the counting tool's output) is ≤ the count approved for this task (OWNER-DECIDED, or the النداءات الحية المعتمدة line of an AUTO-DECIDED-FABLE block); more, or a live call without an approved count, is a red-line finding (NEEDS_FIX, never ACCEPTED).
Header (whenever you prepare a task, even a draft that waits for a decision): write the two fields the loop reads in the standard form, literally «القاعدة: \`<sha>\`» and «الوسمان: \`<before>\` / \`<after>\`». Never put a word between the field name and the colon (not «القاعدة المقترحة:», not «الوسمان المقترحان:»); say «مقترحة» in the title or in a quoted line instead."
fi

MIGRATION_EXEC_RULE="Migrations (every mode): P-5 always applies to you. If the task has a migration, paste the complete sqlmigrate output of every migration into HANDOFF.md section 3, then STOP before migrate_schemas with a section-3 line that starts with STOP-POINT: P-5, set STATUS: READY_FOR_REVIEW and end your turn. Never run migrate_schemas or migrate yourself in this step: the loop's migration filter decides, and when it passes it starts a second, separately authorised step. Any other migration need (a model change the task did not plan) ⇒ BLOCKED."

TICK_RULE="علِّم البند [x] في tasks.md فور إنهائه وتمرير اختباراته الخاصة به، بنداً بنداً أثناء التنفيذ لا دفعة واحدة في النهاية، بتعديل حرف العلامة وحده دون أي تغيير آخر في السطر أو الملف. لا تعلّم بنداً لم تمرّ اختباراته. عند BLOCKED لا تُلغِ علامات البنود المنجزة. التأشير جزء من التزام المهمة كالمعتاد."

# ── v3 (B): the full regression is launched detached and survives the end of the session ─────────────────────
# One folder per task and role: C:\Users\Public\r<NNN>t<N>-exec|review (HANDOFF_REGRESSION_BASE overrides the base —
# tests only; the same variable reaches handoff_tool.py). WAIT_CAP = step timeout − 20 min.
REG_BASE_WIN="${HANDOFF_REGRESSION_BASE:-C:\\Users\\Public}"
REG_POLL="${HANDOFF_REGRESSION_POLL:-60}"
WAIT_CAP=$(( STEP_TIMEOUT_MIN > 21 ? STEP_TIMEOUT_MIN - 20 : 1 ))
declare -A reg_completed=()      # task|role → 1 after its one completion session
win_path() {   # win_path <WSL path> → C:\... (as-is when not under /mnt/<drive>/)
  if [[ "$1" =~ ^/mnt/([a-z])/(.*)$ ]]; then local d="${BASH_REMATCH[1]}" r="${BASH_REMATCH[2]}"; printf '%s:\\%s' "${d^^}" "${r//\//\\}"; else printf '%s' "$1"; fi
}
wsl_path() {   # wsl_path <C:\...> → /mnt/c/...
  if [[ "$1" =~ ^([A-Za-z]):[\\/](.*)$ ]]; then local d="${BASH_REMATCH[1]}" r="${BASH_REMATCH[2]}"; printf '/mnt/%s/%s' "${d,,}" "${r//\\//}"; else printf '%s' "$1"; fi
}
reg_dir() {    # reg_dir <exec|review> → the unified Windows folder of the current task
  local base="${REG_BASE_WIN%\\}" sep='\'
  [[ "$base" == /* ]] && { base="${base%/}"; sep='/'; }
  printf '%s%sr%st%s-%s' "$base" "$sep" "${H_SPEC:0:3}" "${H_TASK_NO:-0}" "$1"
}
regression_rules() {   # regression_rules <exec|review>
  local role="$1" dir ps1 repo_win
  dir="$(reg_dir "$role")"; repo_win="$(win_path "$REPO")"
  ps1="$repo_win\\apps\\sharwa-front\\specs\\$H_SPEC\\baseline\\run-baseline.ps1"
  [[ "$repo_win" == /* ]] && ps1="$REPO/apps/sharwa-front/specs/$H_SPEC/baseline/run-baseline.ps1"
  cat <<EOF
FULL REGRESSION (v3) — your role's unified folder: $dir (WSL: $(wsl_path "$dir")). The summary is $(wsl_path "$dir")/summary.tsv (a header line, one line per label: label/status/seconds/ran/result, then DONE).
- «الانحدار الكامل يُطلق منفصلاً بحيث ينجو من انتهاء الجلسة: powershell.exe Start-Process على run-baseline.ps1 -ToolsOff -OutDir $dir، مع -PassThru لأخذ الـ PID. ثم مباشرة handoff_tool.py regression-register بالقيم نفسها.»
  1) powershell.exe -NoProfile -Command "\$p = Start-Process -FilePath powershell.exe -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','$ps1','-ToolsOff','-OutDir','$dir' -WindowStyle Hidden -PassThru; \$p.Id"
  2) python3 -I $TOOL --repo $REPO --git $GIT_BIN regression-register --role $role --outdir '$dir' --pid <PID> --flags "-ToolsOff -OutDir $dir"
- «ممنوع إنهاء دورك أو الخروج ما دام انحدار أطلقته في هذه الجلسة لم يكتمل. انتظر داخل الجلسة نفسها: اقرأ summary.tsv دورياً بأمر منفصل كل مرة (sleep لا يتجاوز 150ث في الأمر الواحد، ولا tail -f)، حتى يظهر سطر DONE. بعدها اكتب تقريرك أو حكمك في HANDOFF.md ثم اخرج.»
- «سقف الانتظار $WAIT_CAP دقيقة. إن تجاوزه فاكتب BLOCKED: الانحدار لم يكتمل خلال المهلة، مع مسار المجلد وآخر سطر في summary.tsv، ثم اخرج. لا توقف الانحدار ولا تقتله.»
EOF
}
review_reuse_rule() {
  cat <<EOF
- «قبل إطلاق الحزمة الكاملة شغّل handoff_tool.py regression-check --role review. إن أرجع reuse=true فاعتمد نتائج ذلك المجلد مباشرة دون إعادة تشغيل، واذكر في §4 أنها أُعيد استخدامها مع HEAD ووقت الإطلاق والأعداد، ثم احكم عليها كالمعتاد (العدّ مقابل خط الأساس، صفر TIMEOUT). وإلا فأطلق الحزمة وفق ب3. لا تعتمد أبداً نتائج مجلد -exec أو أي مجلد لم تطلقه أنت أو مراجع سابق (البروتوكول §8).»
  The command: python3 -I $TOOL --repo $REPO --git $GIT_BIN regression-check --role review   (ب3 = the launch and wait rules above)
EOF
}

REGRESSION_DEFER_RULE="«إن كانت المهمة تتضمن هجرة (ملف جديد أو معدّل تحت */migrations/ منذ وسم -before، أو ستنتهي بـ STOP-POINT: P-5) فممنوع إطلاق الانحدار الكامل في هذه الخطوة. شغّل اختبارات المهمة بـ -Labels والحراس بـ -Only guards فقط، واكتب في §3 سطراً: REGRESSION-DEFERRED: P-5. الانحدار الكامل يُطلق مرة واحدة في خطوة P-5 بعد migrate_schemas. لا تنطبق هذه القاعدة إن كان في §3 سطر يبدأ بـ P5-CLEARED-BY-GUARD: أو P5-APPROVED-BY-OWNER: (الهجرة طُبّقت، كما في جولة NEEDS_FIX بعد P-5): عندها يُطلق الانحدار الكامل كالمعتاد وفق regression_rules.»"

exec_prompt() {
  cat <<EOF
تسليم: نفّذ

$COMMON_RULES
Role: implementer (protocol §2). Launching this loop is the owner's Checkpoint 3 "Yes" for the task currently in HANDOFF.md only.
Follow the implementer's procedure of protocol §9. If STATUS is NEEDS_FIX, work through the F-items of section 4 only.
Memory is read-only for you: do not edit .claude/MEMORY.md (only the reviewer appends to it when a task is accepted).
$TICK_RULE
$(regression_rules exec)
$REGRESSION_DEFER_RULE
$MIGRATION_EXEC_RULE
If anything else needs the owner (a stop point, a test edit not authorised in section 1, a scope question), start section 3 with BLOCKED: or STOP-POINT:, set STATUS: READY_FOR_REVIEW and stop.
Finish by setting STATUS: READY_FOR_REVIEW (one STATUS line in the whole file, plain "STATUS: READY_FOR_REVIEW"). Never set an -after tag and never start the next task.${DELEGATE_EXEC_RULE}
EOF
}

p5_prompt() {   # $1 = comma list of app/NNNN checked by the filter, $2 = path of the filter report
  cat <<EOF
تسليم: نفّذ — P-5 cleared by the loop's migration guard

$COMMON_RULES
Role: implementer (protocol §2), second step of the same task in run $RUN_ID. HANDOFF.md section 3 ends at STOP-POINT: P-5.
OWNER AUTHORISATION (--allow-migrations $ALLOW_MIGRATIONS, run $RUN_ID): the loop's automated migration filter checked exactly these migrations: $1. Its report is at $2 (read it). For these migrations ONLY the owner waives the manual P-5 approval:
1. Run migrate_schemas on the development database (the loop placed its token for this step; the guard allows the command now).
2. Test the reverse migration on a TEST database or schema only (never reverse on sharwa_db), then re-apply.
3. Run the full gate of the task (protocol §6) and paste the outputs verbatim into section 3.
4. Replace the line STOP-POINT: P-5 in section 3 by P5-CLEARED-BY-GUARD: <the same list of migrations> (run $RUN_ID), record the authorisation in section 3 and as a line in section 5.
5. Commit the task with explicit paths as protocol §7 says, write baseline/task-<N>.md, set STATUS: READY_FOR_REVIEW and stop.
Do not create, edit or delete any migration file in this step: the filter's verdict is bound to the files it read, and the loop re-checks them afterwards. Any error ⇒ leave the tree as it is, start section 3 with BLOCKED:, set STATUS: READY_FOR_REVIEW and stop.
$(regression_rules exec)
EOF
}

review_prompt() {   # $1 = optional path of a migration filter report for this task
  local migreview
  if [[ -n "${1:-}" ]]; then
    migreview="This task has migrations and the loop's filter passed them (report: $1). Run sqlmigrate for each migration and makemigrations --check --dry-run --noinput yourself, compare your output with the filter report, and verify the reverse test ran on a test database only. Any difference between your sqlmigrate output and the report is a finding."
  else
    migreview="Migrations need the owner's own approval (P-5); you cannot give it. A report that stops at STOP-POINT: P-5 goes to the owner, not to a verdict."
  fi
  cat <<EOF
تسليم: راجع

$COMMON_RULES
Role: planner/reviewer (protocol §2 and §8). The owner delegated this role to you for this loop; CLAUDE.md describes the implementer, but its environment rules still bind you. Do not edit production code or tests.
Review independently as protocol §8 says: read the whole diff since the -before tag yourself, re-run the gate yourself and compare test counts with the spec's baseline. Never accept pasted output.
- Rejected: write section 4 with F-1… (file:line, required change, the gate that proves it), set STATUS: NEEDS_FIX and raise the round number (الجولة) by one.
- Accepted: do protocol §7 step 5 (complete the restore-point row, commit that single file, set the annotated -after tag), then prepare the next open task of tasks.md in HANDOFF.md sections 1–2 as STATUS: READY_FOR_CODE, or set STATUS: IDLE when none is left.
  Before marking the next task READY_FOR_CODE, search the existing tests for assertions its plan must break and for planned owner stop points.
  MIGRATION line (mandatory when you prepare a task): directly under the STATUS line write either "MIGRATION: none" or "MIGRATION: allowed <app>/<NNNN>, <app>/<NNNN>" naming exactly the migrations the task's section of tasks.md names (app label and four-digit number). A missing line means none. Never name a migration tasks.md does not.
  Memory: only when you accept and close the task, and only for an environment trap or a permanent architectural constraint that later tasks must remember and that is not already recorded, append exactly one line to .claude/MEMORY.md (create it if missing). The file's ceiling is 80 lines: at the ceiling add nothing. Never delete, reorder or rewrite existing lines, and never commit the file. If there is nothing of that kind, do not touch the file. The loop restores the file when more than one line was added or an old line disappeared.
- Anything only the owner may decide (a test edit outside an approved exception, a scope or design question, a live-call budget, migration SQL approval): do not decide it. Write it in section 4 on a line starting with OWNER-DECISION: <id> (markdown emphasis allowed; id pattern as above), leave STATUS: READY_FOR_REVIEW and stop.
  Never write OWNER-DECIDED yourself: only the planner renames a question once the owner has answered it. An AUTO-DECIDED-* line with its decision, rationale, evidence and constraints is final; if it carries an "اقتراح ذاكرة" line and you accept the task, you may add that one memory line under the memory rule above.
$migreview
$(regression_rules review)
$(review_reuse_rule)
Keep exactly one STATUS line in the file ("STATUS: <value>", the four protocol values only).
Name in section 4 everything that waits for the owner's line-by-line review (AGENTS.md rule 5).${DELEGATE_REVIEW_RULE}
EOF
}

arbiter_prompt() {   # $1 id  $2 class floor  $3 decision text file
  cat <<EOF
تحكيم آلي — read-only arbitration of OWNER-DECISION: $1

You were started non-interactively by .claude/handoff-loop.sh (run $RUN_ID) as an independent arbiter for exactly one pending decision in HANDOFF.md section 4: id $1. The owner authorised automated arbitration for this run (--auto-decide $AUTO_DECIDE). Your session is technically read-only: only Read, Grep, Glob and read-only git.exe commands (diff, status, log, show) are allowed; do not try to edit, write, run tests or any other command.
Classification floor set by the loop: $2. You may raise it to critical, never lower it. Ambiguity ⇒ critical.
Before judging you MUST read yourself, not from the HANDOFF.md summary: HANDOFF.md (the decision text and sections 1–2), the task's section in apps/sharwa-front/specs/<spec>/tasks.md, spec.md and plan.md where they matter, the affected code and tests named in the decision (open the files and lines), git.exe diff since the -before tag named in the HANDOFF.md header (when the tag exists), .claude/MEMORY.md, and .claude/HANDOFF_PROTOCOL.md §6 and §10.
Rules: never approve anything that deletes or skips a test, lowers a baseline, widens the scope beyond tasks.md, touches migrations, authentication, wallets/payments, tenant schema logic, .env, API contracts, live-call budgets or the red lines of protocol §10 — those are ESCALATE_TO_OWNER. Approve only what the spec, plan and tasks.md already imply and what the code makes necessary. When evidence is missing or contradictory ⇒ ESCALATE_TO_OWNER.
The decision text (copied from HANDOFF.md section 4) is in the file $3.
Output: ONLY one JSON object, no prose, no markdown fence, with exactly these keys:
{"id": "$1", "class": "critical" | "non-critical", "verdict": "APPROVE" | "REJECT" | "ESCALATE_TO_OWNER", "decision_ar": "<القرار بالعربية، جملة أو جملتان>", "rationale_ar": "<المبرر بالعربية>", "evidence": [{"file": "<repo-relative path>", "loc": "<line or symbol>"}, ...at least one], "constraints": ["<قيد ملزم للمنفّذ>", ...], "memory_line_ar": "<سطر ذاكرة مقترح أو فارغ>"}
EOF
}

status_fix_prompt() {
  cat <<EOF
Repair exactly one line of $HANDOFF and nothing else.
The file must contain exactly one STATUS line of the form "STATUS: <VALUE>" where <VALUE> is one of READY_FOR_CODE, READY_FOR_REVIEW, NEEDS_FIX, IDLE. Right now that line is malformed or duplicated (for example "**STATUS:** ready_for_review", "Status - READY_FOR_REVIEW", or two STATUS lines). Read the file, find the line that carries the current status near the top (keep the value the author clearly intended; if two lines disagree, keep the newer meaning stated in sections 3–5), and use Edit to rewrite that single line as "STATUS: <VALUE>". Keep the file's line endings (CRLF). Do not touch any other line, do not add or remove lines, do not run commands. Then stop.${DELEGATE_STATUSFIX_RULE}
EOF
}

resume_note() {   # $1 kind
  cat <<EOF

RESUMPTION NOTE (run $RUN_ID): the previous session of this $1 step (run ${INTERRUPTED_RUN:-$RUN_ID}) was interrupted before it could finish — a usage limit, a timeout or a crash. You are a NEW session: no memory of it survives. The uncommitted changes in the working tree since the -before tag named in HANDOFF.md, and any commits after it, are the work of THIS task done so far. For this one step the "clean tree" precondition of protocol §9 step 3 is waived by the owner. First inspect git.exe status -s, git.exe diff (and git.exe log <before-tag>..HEAD), HANDOFF.md section 3 and baseline/task-<N>.md if it exists; then continue the step from where it stopped: do not delete, revert, stash or redo finished work, and do not duplicate commits, tags, log lines or report sections. Finish the step normally.
EOF
}

# ── v3.1: the owner's delegates (read-only sessions, one decision each) ─────────────────────────────────────────
DELEGATE_L1_RULE="You are the owner's first-level delegate. Decide yourself (APPROVE) only when ALL hold: the decision is routine or narrow; it changes no production file under any */core/ package, no authentication, wallet/payment/refund, django-tenants schema logic or API contract (packages/api-client, contracts/); it needs no architectural exception (a guard test such as test_layout, an FR/AD rule of the spec); spec.md, plan.md and tasks.md already imply it and the code makes it necessary; exactly one option is defensible. Typical: updating a count or list assertion of an existing test at named file:lines that the task's planned change makes inevitable; a limit or tool-schema value outside core/; a file placement. Otherwise answer ESCALATE: the loop hands the decision to the second-level delegate (Fable). That is normal, not a failure."
DELEGATE_L2_RULE="You are the owner's second-level delegate and hold the owner's full authority for this one decision: you may approve an exception (including edits under */core/, an architectural exception, or the minimal scope extension the task cannot finish without), choose or reshape an option, direct a different code change, or correct the task base. Your decision is final and is applied immediately. Make it executable: decision_ar states what is decided; constraints lists binding directives for the implementer (the exact files and lines that may change, the tests to add, the gate that proves it). Answer ESCALATE_TO_OWNER only when the decision cannot be taken without crossing a red line, or the evidence is still missing or contradictory after you read the code yourself."
delegate_prompt() {   # $1 id  $2 level  $3 class floor  $4 decision text file  $5 section  $6 marker  $7 hint  $8 level-1 answer file or ""  [$9 budget: "<available>|<cap>|<used>" or ""]
  local id="$1" level="$2" floor="$3" textf="$4" sec="$5" marker="$6" hint="$7" opusf="$8" budget="${9:-}" role answers what hint_line="" opus_line="" budget_line="" lca_json="0"
  [[ -n "$hint" ]] && hint_line=$'\n'"$hint"
  [[ -n "$opusf" ]] && opus_line=$'\n'"The first-level delegate (Opus) did not decide this one; its answer and the loop's reason are in the file $opusf. Read it, then decide yourself."
  if [[ "$level" == "1" ]]; then role="$DELEGATE_L1_RULE"; answers='"APPROVE" | "ESCALATE"'; else role="$DELEGATE_L2_RULE"; answers='"APPROVE" | "ESCALATE_TO_OWNER"'; fi
  if [[ "$sec" == "3" ]]; then what="the whole of HANDOFF.md section 3 — the implementer's report with its $marker line, up to 250 lines"; else what="the OWNER-DECISION block of HANDOFF.md section 4"; fi
  if [[ "$marker" == "STOP-POINT" ]]; then
    budget_line+=$'\n'"STOP-POINT (v3.2): the implementer stopped at a planned owner stop point (not a migration). Decide what the owner would decide there — continue as planned, continue with constraints, or ESCALATE_TO_OWNER — from the plan in sections 1–2 and the report in section 3."
  fi
  if [[ -n "$budget" ]]; then
    local avail cap used; IFS='|' read -r avail cap used <<<"$budget"; lca_json="<N>"
    budget_line+=$'\n'"Live-call budget (v3.2): the owner delegated the live-call budget to you alone (the level-2 delegate; Opus never decides it), within a cap of $cap live calls per task summed over every delegated budget decision of the task. Already approved for this task by delegation: $used. Available now: $avail. This delegation is the owner's own decision and supersedes any earlier sentence in HANDOFF.md that reserves the budget to the owner personally; it does not lift any other red line.
- Read the options and their counts in the decision text and the plan; choose the smallest count that meets the task's acceptance criterion. Put it in live_calls_approved (a positive integer, at most $avail).
- Write that number explicitly, in digits, in decision_ar, and in one constraints entry as \`--confirm-calls <N>\` (or the counting tool the plan names).
- Also put in constraints: any overrun during the run ⇒ BLOCKED; a change of the model or of MAX_STEPS ⇒ a new --plan-only and a stop before any live call.
- If the decision also approves calibration lists or any status text naming the owner, the text must read «اعتُمدت بتفويض المالك (AUTO-FABLE $id)», never «اعتمدها المالك».
- A count above $avail cannot be approved by you: answer ESCALATE_TO_OWNER. The red line live_calls means a live call without an approved count or above the available: within the available it stays false."
  fi
  cat <<EOF
تفويض المالك — المستوى $level — read-only delegated decision of $marker DECISION-ID: $id

You were started non-interactively by .claude/handoff-loop.sh (run $RUN_ID) as the owner's delegate for exactly one pending decision in HANDOFF.md section $sec: id $id (marker $marker). The owner switched delegation on for this run (source: $DELEGATE_SOURCE). Your session is technically read-only: only Read, Grep, Glob and read-only git.exe commands (diff, status, log, show, rev-parse, tag -l) are allowed; do not try to edit, write, run tests or any other command.
$role
You decide; you never edit. $ATTRIBUTION_RULE
$RED_LINES
Classification floor set by the loop: $floor. You may raise it to critical, never lower it. Ambiguity ⇒ critical.${hint_line}${budget_line}
Before deciding you MUST read yourself, not from the HANDOFF.md summary: HANDOFF.md (the decision text and sections 1–2), the task's section in apps/sharwa-front/specs/<spec>/tasks.md, spec.md and plan.md where they matter, the affected code and tests named in the decision (open the files and lines), git.exe diff since the -before tag named in the HANDOFF.md header (when the tag exists), .claude/MEMORY.md, and .claude/HANDOFF_PROTOCOL.md §6 and §10.
The decision text ($what) is in the file $textf.${opus_line}
set_base: only when the decision is that the task base (القاعدة in the HANDOFF.md header) must become the current HEAD, put the sha of the current HEAD (git.exe rev-parse HEAD) there; the loop rejects any other value. Otherwise null.
sensitive: true when the decision touches */core/, authentication, payments, tenant schema logic or the API contract; otherwise false.
red_lines: answer each key honestly — true when the decision would need that red line crossed. An APPROVE is applied only when all seven are false.
live_calls_approved: the number of live model calls this decision approves; 0 unless this is a live-call budget decision handed to you as one.
Output: ONLY one JSON object, no prose, no markdown fence, with exactly these keys:
{"id": "$id", "level": $level, "class": "critical" | "non-critical", "verdict": $answers, "decision_ar": "<القرار بالعربية>", "rationale_ar": "<المبرر بالعربية>", "evidence": [{"file": "<repo-relative path>", "loc": "<line or symbol>"}, ...at least one], "constraints": ["<توجيه ملزم للمنفّذ>", ...at least one for APPROVE], "set_base": null, "sensitive": false, "memory_line_ar": "", "live_calls_approved": $lca_json, "red_lines": {"push_force_history": false, "sharwa_db": false, "regression_bypass": false, "test_removed_or_skipped": false, "baseline_lowered": false, "live_calls": false, "protected_paths": false}}
EOF
}

decision_note() {
  cat <<EOF

DECISION NOTE (run $RUN_ID): section 3 of HANDOFF.md carries a decided line (AUTO-DECIDED-* or OWNER-DECIDED, for a BLOCKED, a STOP-POINT or an OWNER-DECISION). The uncommitted changes in the working tree and the commits after the -before tag named in HANDOFF.md are the work of THIS task done so far. For this one step the owner waives the "clean tree" and "HEAD = base" preconditions of protocol §9; do not create a new -before tag when it already exists. Apply the constraints of every AUTO-DECIDED-* / OWNER-DECIDED block literally, then continue from where the work stopped: do not redo, revert, stash or delete finished work. When you rewrite your report keep those decision blocks of section 3 exactly as they are. A new obstacle ⇒ a new BLOCKED: line with a new OWNER-DECISION id.
لا تعد إنشاء وسم -before الموجود؛ HEAD بعد الوسم هو عمل هذه المهمة.
EOF
}

# ── accounts (C) ─────────────────────────────────────────────────────────────────────────────────────────
pick_account() {   # pick_account <model> → sets ACTIVE_ACCOUNT/ACTIVE_CONFIG_DIR; returns 1 when all are cooling, 2 when none exists
  local out found
  out="$(ht --shell --prefix A_ accounts-pick --accounts "$ACCOUNTS_FILE" --state "$ACCOUNTS_STATE" --model "$1" --exclude "$EXCLUDED_ACCOUNTS")" \
    || stop "accounts-pick failed: $out" 1
  local A_FOUND=0 A_ID="" A_LABEL="" A_CONFIG_DIR="" A_CANDIDATES="[]" A_COOLING="[]" A_EARLIEST_UNTIL="" A_ALL_COOLING=0
  eval "$out"
  if [[ "$A_FOUND" == "1" ]]; then
    ACTIVE_ACCOUNT="$A_ID"; ACTIVE_CONFIG_DIR="$A_CONFIG_DIR"
    case ",$accounts_used," in *",$A_ID,"*) ;; *) accounts_used="${accounts_used:+$accounts_used,}$A_ID" ;; esac
    return 0
  fi
  COOLDOWN_UNTIL="$A_EARLIEST_UNTIL"
  [[ "$A_CANDIDATES" == "[]" ]] && return 2
  return 1
}

PROBE_PROMPT="Reply with the single word ok. Do not use any tool."
PROBE_CWD="$DATA_DIR/probe-cwd"     # empty, on the Linux fs, not a git repo, no CLAUDE.md: the probe reads no project
PROBE_REASON=""; PROBE_EVIDENCE=""; PROBE_ACTUAL=""
probe_model() {   # probe_model <config_dir> <model> [account] → 0 ok (PROBE_ACTUAL set) | 3 limit | 1 otherwise
  # PROBE_REASON: "" (ok) | timeout (rc 124/137) | limit | error | no-model. On failure the output is kept as evidence.
  local cfg="$1" model="$2" acct="${3:-${ACTIVE_ACCOUNT:-default}}" out rc actual t0 tail5 line
  local pf="$LOG_DIR/.probe_$$.json"
  local -a pargs=(-p "$PROBE_PROMPT" --model "$model" --output-format json)
  (( SUPPORTS_MAXTURNS )) && pargs+=(--max-turns 1)
  (( SUPPORTS_TOOLS )) && pargs+=(--tools "")
  PROBE_REASON=""; PROBE_EVIDENCE=""; PROBE_ACTUAL=""
  if [[ ! -d "$PROBE_CWD" ]]; then mkdir -p "$PROBE_CWD" || { PROBE_REASON="error"; log "probe: cannot create $PROBE_CWD"; return 1; }; fi
  t0=$(date +%s)
  if [[ -n "$cfg" ]]; then
    if ( cd "$PROBE_CWD" && exec timeout "$PROBE_TIMEOUT_SEC" env -u CLAUDECODE -u CLAUDE_CODE_SESSION_ID CLAUDE_CONFIG_DIR="$cfg" "$CLAUDE_BIN" "${pargs[@]}" ) > "$pf" 2>"$pf.err"; then rc=0; else rc=$?; fi
  else
    if ( cd "$PROBE_CWD" && exec timeout "$PROBE_TIMEOUT_SEC" env -u CLAUDECODE -u CLAUDE_CODE_SESSION_ID -u CLAUDE_CONFIG_DIR "$CLAUDE_BIN" "${pargs[@]}" ) > "$pf" 2>"$pf.err"; then rc=0; else rc=$?; fi
  fi
  actual="$(python3 -I - "$pf" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    ks = list((d.get("modelUsage") or {}).keys())
    print(ks[0] if ks else "")
except Exception:
    print("")
PY
)"
  PROBE_ACTUAL="$actual"
  if (( rc == 124 || rc == 137 )); then
    PROBE_REASON="timeout"
  elif (( rc != 0 )); then
    out="$(ht classify-limit --json "$pf" --stderr "$pf.err" --patterns "$LIMIT_PATTERNS" --field limited)" || out=0
    if [[ "$out" == "1" ]]; then PROBE_REASON="limit"; else PROBE_REASON="error"; fi
  elif [[ -z "$actual" ]]; then
    PROBE_REASON="no-model"
  fi
  if [[ -z "$PROBE_REASON" ]]; then rm -f "$pf" "$pf.err"; return 0; fi
  # failure: keep the evidence (never delete it) and say why in the loop log
  local safe; safe="$(printf '%s_%s' "$acct" "$model" | tr -c 'A-Za-z0-9_.-' '_')"
  PROBE_EVIDENCE="$LOG_DIR/${RUN_ID}_probe_${safe}"
  mv -f "$pf" "$PROBE_EVIDENCE.json" 2>/dev/null || : > "$PROBE_EVIDENCE.json"
  mv -f "$pf.err" "$PROBE_EVIDENCE.err" 2>/dev/null || : > "$PROBE_EVIDENCE.err"
  PROBE_EVIDENCE="${PROBE_EVIDENCE#"$REPO"/}"
  log "probe failed: account=$acct model=$model reason=$PROBE_REASON rc=$rc after $(( $(date +%s) - t0 ))s (timeout ${PROBE_TIMEOUT_SEC}s) cwd=$PROBE_CWD evidence=$PROBE_EVIDENCE.{json,err}"
  tail5="$(tail -n 5 "$REPO/$PROBE_EVIDENCE.err" 2>/dev/null | cut -c1-300)"
  if [[ -n "$tail5" ]]; then
    while IFS= read -r line; do log "probe stderr| $line"; done <<<"$tail5"
  else
    log "probe stderr| (empty)"
  fi
  [[ "$PROBE_REASON" == "limit" ]] && return 3
  return 1
}

critical_probe() {   # critical_probe <model> <id> — the critical model answers on the active account and really is Fable
  # timeout ⇒ one more try · limit ⇒ cooldown, wait for an account, probe again (no stop) · anything else ⇒ stop.
  local model="$1" id="$2" timeouts=0 until
  while :; do
    if probe_model "$ACTIVE_CONFIG_DIR" "$model" "$ACTIVE_ACCOUNT"; then break; fi
    case "$PROBE_REASON" in
      timeout)
        if (( timeouts == 0 )); then
          timeouts=1; log "critical model check: $model probe timed out on account $ACTIVE_ACCOUNT — one more try"; continue
        fi
        stop "critical model $model probe timed out twice (${PROBE_TIMEOUT_SEC}s each) on account $ACTIVE_ACCOUNT — owner needed for $id (reason=timeout, evidence $PROBE_EVIDENCE.err)" 1 ;;
      limit)
        limit_hits=$(( limit_hits + 1 ))
        log "critical model check: $model hit a usage limit on account $ACTIVE_ACCOUNT — cooldown, then wait for an account"
        until="$(ht classify-limit --json "$REPO/$PROBE_EVIDENCE.json" --stderr "$REPO/$PROBE_EVIDENCE.err" --patterns "$LIMIT_PATTERNS" --field cooldown_until 2>/dev/null)" || until=""
        cooldown_account "$ACTIVE_ACCOUNT" "$model" "$until"
        COOLDOWN_UNTIL="$until"
        wait_for_account "$model"
        timeouts=0 ;;
      *)
        stop "critical model $model does not answer on account $ACTIVE_ACCOUNT (reason=$PROBE_REASON, evidence $PROBE_EVIDENCE.err) — owner needed for $id" 1 ;;
    esac
  done
  case "$PROBE_ACTUAL" in *fable*) ;; *) stop "critical model $model resolved to '$PROBE_ACTUAL' (not Fable) on account $ACTIVE_ACCOUNT — no silent substitute; owner needed for $id" 1 ;; esac
  probed_ok[$ACTIVE_ACCOUNT:$model]=1
  log "critical model check: $model → $PROBE_ACTUAL on account $ACTIVE_ACCOUNT"
}

cooldown_account() {   # cooldown_account <account> <model> <cooldown_until or empty>
  local acct="$1" model="$2" until="$3" key="$1:$2" mins
  if [[ -n "$until" ]]; then
    ht accounts-cooldown --state "$ACCOUNTS_STATE" --account "$acct" --model "$model" --until "$until" >/dev/null || warn "accounts-cooldown failed"
    log "cooldown: account=$acct model=$model until=$until (reset time + 4 min)"
  else
    mins="${backoff[$key]:-15}"
    ht accounts-cooldown --state "$ACCOUNTS_STATE" --account "$acct" --model "$model" --minutes "$mins" >/dev/null || warn "accounts-cooldown failed"
    log "cooldown: account=$acct model=$model for $mins min (no reset time found; doubling up to 60)"
    (( mins * 2 > 60 )) && backoff[$key]=60 || backoff[$key]=$(( mins * 2 ))
  fi
}

wait_for_account() {   # wait_for_account <model> — returns 0 when an account is free again; stops the loop otherwise
  local model="$1" started now waited last_probe rc acct cfg
  started=$(date +%s); last_probe=$started        # first "ok" probe 10 min after the limit, then every 10 min per account
  log "all accounts are cooling for model=$model (earliest until ${COOLDOWN_UNTIL:-unknown}); waiting — touch $STOP_FILE to stop, or $SIGNALS_DIR/resume-now to retry now"
  CUR_PHASE="waiting"; write_state
  while :; do
    [[ -e "$STOP_FILE" ]] && stop "soft stop requested (.claude/STOP_LOOP) while waiting for an account"
    if [[ -e "$SIGNALS_DIR/resume-now" ]]; then
      # v3: consumed and re-read under the accounts-state.json flock (the dashboard's accounts-resume already
      # cleared the cooldowns; a bare `touch` clears this model's). Nothing stale is ever written back here.
      local sig
      sig="$(ht accounts-signal-consume --state "$ACCOUNTS_STATE" --signal "$SIGNALS_DIR/resume-now" --model "$model")" || sig='{"error": "consume failed"}'
      log "signal resume-now received: $(printf '%s' "$sig" | cut -c1-300)"
      COOLDOWN_UNTIL=""; write_state
    fi
    if pick_account "$model"; then
      now=$(date +%s); wait_seconds=$(( wait_seconds + now - started )); CUR_PHASE="run"; write_state
      log "account $ACTIVE_ACCOUNT is available again for model=$model"
      return 0
    fi
    now=$(date +%s); waited=$(( now - started ))
    if (( waited >= MAX_WAIT_HOURS * 3600 )); then
      wait_seconds=$(( wait_seconds + waited ))
      stop "waited ${MAX_WAIT_HOURS}h for an account for model=$model without success (--max-wait-hours); the cooling accounts leave this run — nothing left" 1
    fi
    # every 10 min: one "ok" probe per cooling account with the model that failed
    if (( now - last_probe >= 600 )); then
      last_probe=$now
      while IFS=$'\t' read -r acct cfg; do
        [[ -n "$acct" ]] || continue
        if probe_model "$cfg" "$model" "$acct"; then rc=0; else rc=$?; fi
        ht accounts-cooldown --state "$ACCOUNTS_STATE" --account "$acct" --model "$model" --probe >/dev/null || true
        if (( rc == 0 )); then
          ht accounts-cooldown --state "$ACCOUNTS_STATE" --account "$acct" --model "$model" --clear >/dev/null || true
          log "probe ok: account=$acct model=$model is usable again"
        else
          log "probe: account=$acct model=$model still unavailable (rc=$rc)"
        fi
      done < <(python3 -I - "$ACCOUNTS_FILE" "$ACCOUNTS_STATE" "$model" "$EXCLUDED_ACCOUNTS" <<'PY'
import json, os, sys, datetime
acc_path, st_path, model, excluded = sys.argv[1:5]
ex = set(x for x in excluded.split(",") if x)
try: accs = json.load(open(acc_path, encoding="utf-8"))
except Exception: accs = {"accounts": [{"id": "default", "config_dir": ""}]}
accs = accs.get("accounts", accs) if isinstance(accs, dict) else accs
try: st = json.load(open(st_path, encoding="utf-8")).get("accounts", {})
except Exception: st = {}
now = datetime.datetime.now().astimezone()
for a in accs:
    if not isinstance(a, dict) or not a.get("id") or a["id"] in ex or not a.get("enabled", True): continue
    until = ((st.get(a["id"]) or {}).get("cooldown") or {}).get(model)
    if not until: continue
    try:
        u = datetime.datetime.fromisoformat(until)
        if u.tzinfo is None: u = u.astimezone()
    except ValueError: continue
    if u > now:
        if (u - now).total_seconds() > float(os.environ.get("MAX_WAIT_SECONDS", "21600")):
            continue
        print(f"{a['id']}\t{os.path.expanduser(a.get('config_dir') or '')}")
PY
)
      # accounts whose cooldown ends after the cap leave this run
      EXCLUDED_ACCOUNTS="$(MAX_WAIT_SECONDS=$(( MAX_WAIT_HOURS * 3600 )) python3 -I - "$ACCOUNTS_FILE" "$ACCOUNTS_STATE" "$model" "$EXCLUDED_ACCOUNTS" <<'PY'
import json, os, sys, datetime
acc_path, st_path, model, excluded = sys.argv[1:5]
ex = [x for x in excluded.split(",") if x]
try: accs = json.load(open(acc_path, encoding="utf-8"))
except Exception: accs = {"accounts": []}
accs = accs.get("accounts", accs) if isinstance(accs, dict) else accs
try: st = json.load(open(st_path, encoding="utf-8")).get("accounts", {})
except Exception: st = {}
now = datetime.datetime.now().astimezone(); cap = float(os.environ.get("MAX_WAIT_SECONDS", "21600"))
for a in accs:
    if not isinstance(a, dict) or not a.get("id") or a["id"] in ex: continue
    until = ((st.get(a["id"]) or {}).get("cooldown") or {}).get(model)
    if not until: continue
    try:
        u = datetime.datetime.fromisoformat(until)
        if u.tzinfo is None: u = u.astimezone()
    except ValueError: continue
    if (u - now).total_seconds() > cap: ex.append(a["id"])
print(",".join(ex))
PY
)" || true
      [[ -n "$EXCLUDED_ACCOUNTS" ]] && log "accounts excluded from this run (cooldown beyond --max-wait-hours): $EXCLUDED_ACCOUNTS"
      pick_account "$model" && { wait_seconds=$(( wait_seconds + $(date +%s) - started )); CUR_PHASE="run"; write_state; return 0; }
      if pick_account "$model"; then rc=0; else rc=$?; fi
      (( rc == 2 )) && stop "no account left for model=$model in this run" 1
    fi
    sleep 30
  done
}

# ── running claude (B) ───────────────────────────────────────────────────────────────────────────────────
settings_json() {   # hook settings for --settings
  python3 -I - "$GUARD" "$RUN_ID" "$REPO" <<'PY'
import json, sys
guard, run_id, repo = sys.argv[1:4]
cmd = f"bash {json.dumps(guard)} --run-id {json.dumps(run_id)} --repo {json.dumps(repo)}"
print(json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": cmd, "timeout": 30}]}]}}))
PY
}

run_claude() {   # run_claude <kind> <model> <prompt> [extra claude args…]  → LAST_RC / LAST_LOG / LAST_JSONL / LAST_ERR / LAST_TEXT
  local kind="$1" model="$2" prompt="$3"; shift 3
  local stamp base logf jsonl errf live rc txt settings
  stamp="$(date +%Y%m%d-%H%M%S)"
  base="$LOG_DIR/${stamp}_${H_TASK_SLUG}_r${H_ROUND:-0}_${kind}"
  logf="$base.log"; jsonl="$base.jsonl"; errf="$base.err"; live="${base}_live.log"; txt="$base.txt"
  CUR_MODEL="$model"; CUR_STEP="$kind"
  LAST_LOG="$logf"; LAST_JSONL=""; LAST_ERR="$errf"; LAST_TEXT="$txt"
  if [[ $DRY_RUN -eq 1 ]]; then
    printf '%s\n' "$prompt" > "$logf"
    log "$kind: model=$model permission-mode=$PERMISSION_MODE log=${logf#"$REPO"/} (dry-run: prompt written, claude not called, no account file touched)"
    LAST_RC=0; return 0
  fi
  if pick_account "$model"; then rc=0; else rc=$?; fi
  if (( rc == 2 )); then stop "no enabled account for model=$model" 1; fi
  if (( rc == 1 )); then LAST_RC=75; return 75; fi
  ht accounts-cooldown --state "$ACCOUNTS_STATE" --account "$ACTIVE_ACCOUNT" --model "$model" --touch >/dev/null || true
  write_state
  log "$kind: model=$model account=$ACTIVE_ACCOUNT permission-mode=$PERMISSION_MODE stream-json=$SUPPORTS_STREAM timeout=${STEP_TIMEOUT_MIN}m log=${logf#"$REPO"/}"
  {
    printf '=== %s | %s | model=%s | account=%s | permission-mode=%s | allow-migrations=%s | auto-decide=%s ===\n' \
      "$(date '+%Y-%m-%d %H:%M:%S')" "$kind" "$model" "$ACTIVE_ACCOUNT" "$PERMISSION_MODE" "$ALLOW_MIGRATIONS" "$AUTO_DECIDE"
    printf '%s\n=== output ===\n' "$prompt"
  } > "$logf"
  local -a cmd=("$CLAUDE_BIN" -p "$prompt" --model "$model")
  local -a envargs=(env -u CLAUDECODE -u CLAUDE_CODE_SESSION_ID -u CLAUDE_EFFORT)
  if [[ -n "$ACTIVE_CONFIG_DIR" ]]; then envargs+=("CLAUDE_CONFIG_DIR=$ACTIVE_CONFIG_DIR"); else envargs+=(-u CLAUDE_CONFIG_DIR); fi
  if [[ "$kind" == "arbiter" ]]; then
    if (( SUPPORTS_DONTASK )); then cmd+=(--permission-mode dontAsk); else cmd+=(--permission-mode "$PERMISSION_MODE"); fi
    if (( SUPPORTS_ALLOWED )); then
      cmd+=(--allowedTools "Read" "Grep" "Glob" "Bash(git.exe diff *)" "Bash(git.exe diff)" "Bash(git.exe status *)" "Bash(git.exe status)" \
                           "Bash(git.exe --no-optional-locks status *)" "Bash(git.exe log *)" "Bash(git.exe show *)" "Bash(git.exe rev-parse *)" "Bash(git.exe tag -l *)")
    else
      warn "this claude version has no --allowedTools: the arbiter session cannot be restricted technically (hook still active)"
    fi
    (( SUPPORTS_DISALLOWED )) && cmd+=(--disallowedTools "Edit" "Write" "MultiEdit" "NotebookEdit" "Bash(git.exe add *)" "Bash(git.exe commit *)" "Bash(git.exe tag -a *)" "Bash(cmd.exe *)" "Bash(python*)" "Bash(venv*)" "Bash(powershell*)")
  elif [[ "$kind" == "statusfix" ]]; then
    if (( SUPPORTS_DONTASK )); then cmd+=(--permission-mode dontAsk); else cmd+=(--permission-mode acceptEdits); fi
    (( SUPPORTS_ALLOWED )) && cmd+=(--allowedTools "Read" "Edit")
    (( SUPPORTS_DISALLOWED )) && cmd+=(--disallowedTools "Bash" "Write" "MultiEdit" "NotebookEdit" "Grep" "Glob" "WebFetch" "WebSearch" "Agent")
  else
    cmd+=(--permission-mode "$PERMISSION_MODE")
    (( SUPPORTS_DISALLOWED )) && cmd+=(--disallowedTools "Bash(git push *)" "Bash(git.exe push *)" "Bash(git reset --hard *)" "Bash(git.exe reset --hard *)" \
                         "Bash(git.exe tag -d *)" "Bash(git.exe checkout *)" "Bash(git.exe switch *)" "Bash(git.exe merge *)" \
                         "Bash(git.exe rebase *)" "Bash(rm -rf *)")
  fi
  if (( SUPPORTS_SETTINGS )) && [[ -f "$GUARD" ]]; then
    settings="$(settings_json)"; cmd+=(--settings "$settings")
  else
    warn "PreToolUse guard NOT installed: $([[ -f "$GUARD" ]] && echo 'this claude version has no --settings' || echo "$GUARD is missing") — only --disallowedTools protects this step"
  fi
  cmd+=("$@")
  set +e
  if (( SUPPORTS_STREAM )); then
    cmd+=(--output-format stream-json --verbose)
    LAST_JSONL="$jsonl"
    : > "$jsonl"; : > "$live"
    python3 -I "$TOOL" stream-format --jsonl "$jsonl" --out "$live" --follow --parent-pid $$ >/dev/null 2>&1 &
    FMT_PID=$!
    timeout --kill-after=60 "${STEP_TIMEOUT_MIN}m" "${envargs[@]}" "${cmd[@]}" > "$jsonl" 2> "$errf"
    rc=$?
    kill "$FMT_PID" 2>/dev/null; wait "$FMT_PID" 2>/dev/null; FMT_PID=""
    python3 -I "$TOOL" stream-format --jsonl "$jsonl" --out "$live.final" >/dev/null 2>&1 && mv -f "$live.final" "$live" 2>/dev/null
    python3 -I "$TOOL" stream-text --jsonl "$jsonl" --field text > "$txt" 2>/dev/null || : > "$txt"
    cat "$txt" >> "$logf"
  else
    cmd+=(--output-format text)
    timeout --kill-after=60 "${STEP_TIMEOUT_MIN}m" "${envargs[@]}" "${cmd[@]}" > "$txt" 2> "$errf"
    rc=$?
    cat "$txt" >> "$logf"
  fi
  set -e
  if [[ -s "$errf" ]]; then { printf '\n=== stderr (tail) ===\n'; tail -n 20 "$errf"; } >> "$logf"; fi
  printf '\n=== exit=%s %s ===\n' "$rc" "$(date '+%Y-%m-%d %H:%M:%S')" >> "$logf"
  LAST_RC=$rc
  if (( rc == 124 || rc == 137 )); then
    warn "step '$kind' hit the --step-timeout-min=$STEP_TIMEOUT_MIN limit (exit $rc). Windows child processes (node/python/powershell) may still be running — nothing was killed by the loop; check them yourself:"
    timeout 20 tasklist.exe /FI "IMAGENAME eq node.exe" 2>/dev/null | tr -d '\r' | tee -a "$LOOP_LOG" >/dev/null || true
    timeout 20 tasklist.exe /FI "IMAGENAME eq python.exe" 2>/dev/null | tr -d '\r' | tee -a "$LOOP_LOG" >/dev/null || true
  fi
  return "$rc"
}

mark_interrupted() {   # mark_interrupted <kind>
  INTERRUPTED=1; INTERRUPTED_STEP="$1"; INTERRUPTED_TASK="$H_TASK_KEY"; INTERRUPTED_PHASE="$CUR_PHASE"; INTERRUPTED_RUN="$RUN_ID"
  write_state
}
clear_interrupted() { INTERRUPTED=0; INTERRUPTED_STEP=""; INTERRUPTED_TASK=""; INTERRUPTED_PHASE=""; INTERRUPTED_RUN=""; }

# run_step: one protocol step with account rotation, usage-limit cooldowns and bounded resumption.
# Returns claude's exit code (0 on success); stops the loop itself on timeout / exhausted resumption.
run_step() {   # run_step <kind> <model> <prompt> [extra args…]
  local kind="$1" model="$2" prompt="$3"; shift 3
  local rc limited until
  if (( INTERRUPTED )) && [[ "$INTERRUPTED_STEP" == "$kind" && "$INTERRUPTED_TASK" == "$H_TASK_KEY" ]]; then
    [[ "$INTERRUPTED_PHASE" == "migrate" ]] && stop "the interrupted step was applying migrations (P-5 phase) — the owner must inspect the database and the tree before anything continues" 1
    (( resume_count >= 2 )) && stop "the $kind step of this task was already resumed twice — owner review needed" 1
    resume_count=$(( resume_count + 1 ))
    prompt="$prompt$(resume_note "$kind")"
    log "$kind: resuming an interrupted step (resume $resume_count/2, interrupted in run ${INTERRUPTED_RUN:-?})"
  fi
  while :; do
    if run_claude "$kind" "$model" "$prompt" "$@"; then rc=0; else rc=$?; fi
    if (( rc == 75 )); then wait_for_account "$model"; continue; fi
    if (( rc == 124 || rc == 137 )); then mark_interrupted "$kind"; stop "step '$kind' timed out after ${STEP_TIMEOUT_MIN} min — the next run may resume it once (see the resumption note)" 1; fi
    runs=$(( runs + 1 ))
    if (( rc != 0 )); then
      limited="$(ht classify-limit ${LAST_JSONL:+--jsonl "$LAST_JSONL"} --stderr "$LAST_ERR" --patterns "$LIMIT_PATTERNS" --field limited 2>/dev/null)" || limited=0
      if [[ "$limited" == "1" ]]; then
        runs=$(( runs - 1 )); limit_hits=$(( limit_hits + 1 ))
        until="$(ht classify-limit ${LAST_JSONL:+--jsonl "$LAST_JSONL"} --stderr "$LAST_ERR" --patterns "$LIMIT_PATTERNS" --field cooldown_until 2>/dev/null)" || until=""
        log "usage limit on account=$ACTIVE_ACCOUNT model=$model (exit $rc): $(ht classify-limit ${LAST_JSONL:+--jsonl "$LAST_JSONL"} --stderr "$LAST_ERR" --patterns "$LIMIT_PATTERNS" --field matched 2>/dev/null | cut -c1-200)"
        cooldown_account "$ACTIVE_ACCOUNT" "$model" "$until"
        COOLDOWN_UNTIL="$until"
        mark_interrupted "$kind"
        [[ "$CUR_PHASE" == "migrate" ]] && stop "usage limit hit while applying migrations (P-5 phase) — owner inspection needed before anything continues" 1
        (( resume_count >= 2 )) && stop "the $kind step was interrupted by usage limits and already resumed twice — owner review needed" 1
        resume_count=$(( resume_count + 1 ))
        case "$prompt" in *"RESUMPTION NOTE"*) ;; *) prompt="$prompt$(resume_note "$kind")" ;; esac
        log "$kind: will resume on the next available account (resume $resume_count/2)"
        continue
      fi
      mark_interrupted "$kind"
    else
      clear_interrupted; resume_count=0
    fi
    write_state
    return "$rc"
  done
}

# ── v3 (B5): a step ended while the full regression it launched is still running ────────────────────────────
# Registered during this step + no DONE + process alive ⇒ no next step and no round: phase waiting-regression, one check
# every $REG_POLL s until DONE, the process dies, STOP_LOOP, or the step timeout; then ONE completion session of the same
# role on the available account. Death without DONE ⇒ owner (exit 1, last 40 lines of the newest *.err.log). The same
# state again after the completion session ⇒ owner. Nothing is ever killed here.
regression_status() {   # regression_status <role> <since> [tail] → R_* variables
  local out
  R_REGISTERED=0; R_IN_STEP=0; R_DONE=0; R_PID_ALIVE=""; R_OUTDIR=""; R_OUTDIR_WSL=""; R_PID=""; R_COMMANDS=0
  R_EXPECTED_COMMANDS=""; R_LAST_LINE=""; R_ERR_LOG=""; R_ERR_TAIL=""; R_BADGE="null"; R_COUNTS=""
  out="$(ht --shell --prefix R_ regression-status --role "$1" --since "$2" --tail "${3:-0}")" || { warn "regression-status failed: $out"; return 1; }
  eval "$out"
  return 0
}
regression_died() {   # after regression_status … 40
  local role="$1"
  log "regression ($role): process $R_PID ended without DONE in $R_OUTDIR — last 40 lines of ${R_ERR_LOG:-<no *.err.log>}:"
  [[ -n "$R_ERR_TAIL" ]] && printf '%s\n' "$R_ERR_TAIL" | sed 's/^/    | /' | tee -a "$LOOP_LOG"
  write_state --set "regression_err_log=$R_ERR_LOG" --set "regression_err_tail=$R_ERR_TAIL"
  stop "the full regression ($role) in $R_OUTDIR ended without DONE (PID $R_PID, last line: ${R_LAST_LINE:-—}) — owner needed; the last 40 lines of ${R_ERR_LOG##*/} are in the loop log" 1
}
regression_guard() {   # regression_guard <role> <step start epoch> <model>
  local role="$1" since="$2" model="$3" key started now t0 prompt
  [[ $DRY_RUN -eq 1 ]] && return 0
  regression_status "$role" "$since" || return 0
  [[ "$R_REGISTERED" == "1" && "$R_IN_STEP" == "1" ]] || return 0
  if [[ "$R_DONE" == "1" ]]; then log "regression ($role): $R_OUTDIR has DONE ($R_COMMANDS commands)"; return 0; fi
  if [[ "$R_PID_ALIVE" == "0" ]]; then regression_status "$role" "$since" 40 || true; [[ "$R_DONE" == "1" ]] && return 0; regression_died "$role"; fi
  key="$H_TASK_KEY|$role"
  [[ -n "${reg_completed[$key]:-}" ]] && stop "the $role step ended again while its full regression ($R_OUTDIR, PID $R_PID) is running, after the one completion session — owner needed (nothing was killed)" 1
  CUR_PHASE="waiting-regression"; write_state --set-json "regression=$R_BADGE"
  log "regression ($role): the step ended while $R_OUTDIR is running (PID $R_PID, $R_COMMANDS/${R_EXPECTED_COMMANDS:-?} commands) — waiting (check every ${REG_POLL}s, cap ${STEP_TIMEOUT_MIN} min; touch $STOP_FILE to stop); no round is counted"
  started=$(date +%s)
  while :; do
    t0=$(date +%s)
    while (( $(date +%s) - t0 < REG_POLL )); do
      [[ -e "$STOP_FILE" ]] && stop "soft stop requested (.claude/STOP_LOOP) while waiting for the full regression ($role) in $R_OUTDIR — it keeps running, nothing was killed"
      sleep 1
    done
    if regression_status "$role" "$since"; then
      write_state --set-json "regression=$R_BADGE"
      [[ "$R_DONE" == "1" ]] && break
      if [[ "$R_PID_ALIVE" == "0" ]]; then regression_status "$role" "$since" 40 || true; [[ "$R_DONE" == "1" ]] && break; regression_died "$role"; fi
    fi
    now=$(date +%s)
    (( now - started >= STEP_TIMEOUT_MIN * 60 )) && stop "the full regression ($role) in $R_OUTDIR did not finish within ${STEP_TIMEOUT_MIN} min (last line: ${R_LAST_LINE:-—}) — owner needed; nothing was killed" 1
  done
  wait_seconds=$(( wait_seconds + $(date +%s) - started ))
  log "regression ($role): DONE in $R_OUTDIR ($R_COMMANDS commands) — one completion session of the $role step"
  reg_completed[$key]=1
  CUR_PHASE="run"; write_state --set-json "regression=null"
  if [[ "$role" == "exec" ]]; then prompt="$(exec_prompt)"; else prompt="$(review_prompt "$LAST_MIG_REPORT")"; fi
  prompt="$prompt$(resume_note "$role")

REGRESSION COMPLETION (run $RUN_ID): الانحدار في $R_OUTDIR انتهى. اقرأ summary.tsv واعتمده دون إعادة تشغيل، ثم أكمل تقريرك أو حكمك في HANDOFF.md."
  (( runs >= max_runs )) && stop "safety ceiling of $max_runs claude calls reached before the regression completion session" 1
  t0=$(date +%s)
  run_step "$role" "$model" "$prompt" || stop "$role completion session failed (exit $?)" 1
  regression_guard "$role" "$t0" "$model"
}

# ── STATUS repair (A.7) — once per step, only after a clean exit with no markers ─────────────────────────
try_status_fix() {   # $1 = kind of the step that just ran; returns 0 when the file now has a valid single STATUS line
  (( LAST_RC == 0 )) || return 1
  read_markers 3 S3_; read_markers 4 S4_
  if [[ "${S3_BLOCKED:-0}" == "1" || "${S3_STOP_POINT:-0}" == "1" || "${S3_OWNER_DECISION:-0}" == "1" || "${S4_BLOCKED:-0}" == "1" || "${S4_STOP_POINT:-0}" == "1" || "${S4_OWNER_DECISION:-0}" == "1" ]]; then
    return 1
  fi
  local backup="$LOG_DIR/.handoff.before-statusfix" res
  cp -p "$HANDOFF" "$backup"
  log "STATUS line malformed after the $1 step (count=$H_STATUS_COUNT value='${H_STATUS:-<none>}'): one repair attempt with $FIX_MODEL (Read + Edit only)"
  CUR_PHASE="statusfix"
  run_claude statusfix "$FIX_MODEL" "$(status_fix_prompt)" || true
  runs=$(( runs + 1 ))
  res="$(ht status-diff --before "$backup" --after "$HANDOFF")" || res='{"ok": false}'
  if [[ "$(printf '%s' "$res" | python3 -I -c 'import json,sys; print(1 if json.load(sys.stdin).get("ok") else 0)')" == "1" ]]; then
    log "STATUS repair accepted: $res"
    refresh
    [[ "$H_STATUS_OK" == "1" ]] && return 0
  fi
  cp -p "$backup" "$HANDOFF"
  log "STATUS repair rejected ($res) — HANDOFF.md restored from the copy taken before the repair"
  return 1
}

# ── migrations after an implementer step (E) ─────────────────────────────────────────────────────────────
TASKS_MD=""
post_exec_migrations() {   # uses H_* of the refreshed HANDOFF; S3_* markers must be read already
  local scan="$LOG_DIR/$(date +%Y%m%d-%H%M%S)_${H_TASK_SLUG}_migscan.json" items allowed nfiles reasons verify
  TASKS_MD="$REPO/apps/sharwa-front/specs/$H_SPEC/tasks.md"
  items="$(printf '%s' "$H_MIGRATION_ITEMS" | python3 -I -c 'import json,sys; print(",".join(json.load(sys.stdin)))')"
  [[ -n "$H_BEFORE_TAG" ]] || stop "HANDOFF.md names no -before tag: cannot inspect migration files" 1
  if ! tag_exists "$H_BEFORE_TAG"; then
    if [[ "${S3_STOP_POINT:-0}" == "1" ]]; then stop "STOP-POINT reported but the -before tag $H_BEFORE_TAG does not exist — owner review" 1; fi
    log "migrations: -before tag $H_BEFORE_TAG does not exist yet (nothing to scan)"
    return 0
  fi
  ht migration-scan --before-tag "$H_BEFORE_TAG" --mode "$ALLOW_MIGRATIONS" --declared "$items" --migration-line "$H_MIGRATION_MODE" \
     --header-no-migration "$H_HEADER_NO_MIGRATION" --tasks-md "$TASKS_MD" --task-no "${H_TASK_NO:-0}" --run-sqlmigrate 1 > "$scan" \
     || stop "migration-scan failed: $(cat "$scan")" 1
  nfiles="$(json_field "$scan" files | python3 -I -c 'import json,sys; print(len(json.load(sys.stdin)))')"
  allowed="$(json_field "$scan" allowed)"
  reasons="$(json_field "$scan" reasons)"
  log "migrations: files=$nfiles mode=$ALLOW_MIGRATIONS allowed=$allowed stop_point=${S3_STOP_POINT:-0} report=${scan#"$REPO"/}"
  write_state --set "migration_report=${scan#"$REPO"/}" --set "migration_allowed=$allowed"
  if (( nfiles == 0 )); then
    case "${S3_STOP_POINT_IDS:-[]}" in
      *P-5*) stop "STOP-POINT: P-5 reported but no migration file exists since $H_BEFORE_TAG — owner review (filter report: ${scan#"$REPO"/})" ;;
      *) rm -f "$scan"; return 0 ;;        # a non-migration stop point: the caller stops for the owner
    esac
  fi
  case "$ALLOW_MIGRATIONS" in
    off) stop "migration files are present (files=$nfiles, stop_point=${S3_STOP_POINT:-0}) and --allow-migrations is off — the owner reviews before any automated review (filter report: ${scan#"$REPO"/})" ;;
  esac
  if [[ "$allowed" != "1" ]]; then
    stop "migration filter BLOCKED the task for the owner (mode $ALLOW_MIGRATIONS): $reasons — report ${scan#"$REPO"/}" 1
  fi
  if [[ "${S3_STOP_POINT:-0}" != "1" ]]; then
    stop "migration files exist (passed the filter) but the implementer did not stop at P-5 (no STOP-POINT in §3) — owner review of what was applied" 1
  fi
  case "$(printf '%s' "${S3_STOP_POINT_IDS:-[]}")" in *P-5*) ;; *) stop "STOP-POINT in §3 is not P-5 (${S3_STOP_POINT_IDS:-}) — owner decision needed" ;; esac
  # second, authorised implementer step
  local actual; actual="$(json_field "$scan" actual | python3 -I -c 'import json,sys; print(", ".join(json.load(sys.stdin)))')"
  log "migrations: filter passed for [$actual] — token written, second implementer step (P-5 cleared by guard)"
  printf '%s' "$RUN_ID" > "$TOKEN_FILE"
  CUR_PHASE="migrate"; write_state --set "migration_token=1"
  (( runs >= max_runs )) && { rm -f "$TOKEN_FILE"; stop "safety ceiling of $max_runs claude calls reached before the P-5 step" 1; }
  local rc=0 p5_t0; p5_t0=$(date +%s)
  if run_step exec "$EXEC_MODEL" "$(p5_prompt "$actual" "${scan#"$REPO"/}")"; then rc=0; else rc=$?; fi
  (( rc == 0 )) && regression_guard exec "$p5_t0" "$EXEC_MODEL"
  rm -f "$TOKEN_FILE"
  CUR_PHASE="run"; write_state --set "migration_token=0"
  (( rc == 0 )) || stop "P-5 implementer step failed (exit $rc) — owner inspection of the database and tree needed" 1
  verify="$(ht migration-verify --scan-json "$scan")" || stop "migration-verify failed: $verify" 1
  [[ "$(printf '%s' "$verify" | python3 -I -c 'import json,sys; print(1 if json.load(sys.stdin).get("ok") else 0)')" == "1" ]] \
    || stop "migration files changed after the filter ran: $verify — owner review" 1
  refresh
  [[ "$H_STATUS_OK" == "1" ]] || try_status_fix exec || stop "unexpected STATUS after the P-5 step (count=$H_STATUS_COUNT value='${H_STATUS:-<none>}')" 1
  [[ "$H_STATUS" == "READY_FOR_REVIEW" ]] || stop "unexpected status after the P-5 step: $H_STATUS" 1
  read_markers 3 S3_
  [[ "${S3_BLOCKED:-0}" == "1" ]] && stop "P-5 step reported BLOCKED — owner decision needed"
  [[ "${S3_STOP_POINT:-0}" == "1" ]] && stop "STOP-POINT still present after the P-5 step — owner review"
  LAST_MIG_REPORT="${scan#"$REPO"/}"
  log "migrations: P-5 step done, files unchanged since the filter"
  return 0
}
LAST_MIG_REPORT=""

# ── arbitration (F) ──────────────────────────────────────────────────────────────────────────────────────
git_snapshot() { printf '%s|%s|%s' "$(g rev-parse HEAD 2>/dev/null | tr -d '\r')" "$(g tag -l 2>/dev/null | tr -d '\r' | sha1sum | cut -c1-16)" "$(g --no-optional-locks status --porcelain 2>/dev/null | tr -d '\r' | sha1sum | cut -c1-16)"; }

arbitrate_pending() {   # processes OWNER-DECISION ids of §4 one by one; returns 0 when at least one was applied, stops otherwise
  if (( DELEGATE )); then        # v3.1: the delegated path covers the three call sites after a review
    if resolve_pending_delegated; then return 0; fi
    return 1
  fi
  read_markers 4 D4_
  [[ "${D4_OWNER_DECISION:-0}" == "1" ]] || return 1
  [[ "$AUTO_DECIDE" == "off" ]] && stop "OWNER-DECISION pending in section 4 (ids: ${D4_DECISION_IDS:-none}) — auto-decide is off"
  [[ "${D4_DECISION_WITHOUT_ID:-0}" == "1" ]] && stop "an OWNER-DECISION without an id of the form <LETTERS>-<N>[.<M>] is pending — never arbitrated, owner needed"
  local ids id cls floor model tag textf verdict vc approve snap_before snap_after nxt nxt_json applied=0 per
  ids="$(printf '%s' "${D4_DECISION_IDS:-[]}" | python3 -I -c 'import json,sys; print(" ".join(json.load(sys.stdin)))')"
  for id in $ids; do
    (( auto_decisions >= MAX_AUTO_DECISIONS )) && stop "--max-auto-decisions=$MAX_AUTO_DECISIONS reached; OWNER-DECISION: $id waits for the owner"
    per="${auto_per_task[$H_TASK_KEY]:-0}"
    (( per >= MAX_AUTO_DECISIONS_TASK )) && stop "--max-auto-decisions-task=$MAX_AUTO_DECISIONS_TASK reached for this task; OWNER-DECISION: $id waits for the owner"
    if [[ "$(ht decision-exists --id "$id" --decisions-log "$DECISIONS_LOG" --field exists)" == "1" ]]; then
      stop "decision ($H_SPEC, $id) was already arbitrated in an earlier run but is open again — owner needed"
    fi
    textf="$LOG_DIR/.decision_${id}.txt"
    ht decision-text --id "$id" --field text > "$textf" || stop "cannot read the text of OWNER-DECISION: $id" 1
    [[ -s "$textf" ]] || stop "OWNER-DECISION: $id has no text" 1
    cls="$(ht decision-class --text-file "$textf" --never-re "$NEVER_ARBITRATE_PATTERNS" --critical-re "$CRITICAL_PATTERNS" --field class)"
    log "arbitration: id=$id floor-class=$cls ($(ht decision-class --text-file "$textf" --never-re "$NEVER_ARBITRATE_PATTERNS" --critical-re "$CRITICAL_PATTERNS" --field reasons | cut -c1-160))"
    case "$cls" in
      never)    stop "OWNER-DECISION: $id touches a topic that is never arbitrated automatically — owner needed" ;;
      critical)
        [[ "$AUTO_DECIDE" == "all" ]] || stop "OWNER-DECISION: $id is critical and --auto-decide is non-critical — owner needed"
        [[ -n "$CRITICAL_MODEL" ]] || stop "OWNER-DECISION: $id is critical but no --critical-model is available (Fable probe failed or missing) — owner needed"
        model="$CRITICAL_MODEL"; tag="FABLE"; floor="critical" ;;
      *)        model="$NON_CRITICAL_MODEL"; tag="OPUS"; floor="non-critical" ;;
    esac
    header_precheck "$id"
    [[ $DRY_RUN -eq 1 ]] && { log "dry-run: would arbitrate $id with $model (class $cls)"; stop "dry-run: arbitration prompt would follow"; }
    # critical model must really answer on the active account (once per account per run), and must really be Fable
    if [[ "$cls" == "critical" ]]; then
      pick_account "$model" || wait_for_account "$model"
      [[ -n "${probed_ok[$ACTIVE_ACCOUNT:$model]:-}" ]] || critical_probe "$model" "$id"
    fi
    snap_before="$(git_snapshot)"
    CUR_PHASE="arbitrate"; write_state --set "decision_id=$id" --set "decision_class=$cls"
    run_step arbiter "$model" "$(arbiter_prompt "$id" "$floor" "$textf")" || stop "arbiter call failed for $id (exit $?) — owner needed" 1
    snap_after="$(git_snapshot)"
    [[ "$snap_before" == "$snap_after" ]] || stop "the arbiter session changed HEAD, the tags or the working tree ($snap_before → $snap_after) — owner review" 1
    [[ "$model" == "$CRITICAL_MODEL" && -n "$LAST_JSONL" ]] && {
      local actual_model; actual_model="$(ht stream-result --jsonl "$LAST_JSONL" --field modelUsage | python3 -I -c 'import json,sys; d=json.load(sys.stdin) or {}; print(",".join(d.keys()))' 2>/dev/null || true)"
      case "$actual_model" in *fable*|"") ;; *) stop "the critical arbiter ran on '$actual_model', not Fable — verdict discarded, owner needed for $id" 1 ;; esac
    }
    vc="$(ht verdict-check --verdict "$LAST_TEXT" --id "$id" --floor "$floor")" || stop "verdict-check failed for $id" 1
    verdict="$(printf '%s' "$vc" | python3 -I -c 'import json,sys; print(json.load(sys.stdin).get("verdict",""))')"
    approve="$(printf '%s' "$vc" | python3 -I -c 'import json,sys; print(1 if json.load(sys.stdin).get("approve") else 0)')"
    log "arbitration: id=$id model=$model verdict=${verdict:-INVALID} ok=$approve"
    if [[ "$approve" != "1" ]]; then
      local why; why="$(printf '%s' "$vc" | python3 -I -c 'import json,sys; d=json.load(sys.stdin); x=d.get("data") or {}; print(" | ".join(d.get("problems") or []) or (x.get("rationale_ar") or x.get("decision_ar") or d.get("reason") or ""))' | cut -c1-600)"
      stop "arbiter verdict for $id is ${verdict:-INVALID} — goes to the owner (no automatic re-planning): $why"
    fi
    printf '%s' "$vc" | python3 -I -c 'import json,sys; json.dump(json.load(sys.stdin)["data"], open(sys.argv[1],"w",encoding="utf-8"), ensure_ascii=False)' "$LOG_DIR/.verdict_${id}.json"
    nxt_json="$LOG_DIR/.next_${id}.json"
    ht next-status > "$nxt_json" || stop "next-status failed for $id: $(cat "$nxt_json") — nothing applied, owner needed" 1
    nxt="$(json_field "$nxt_json" status)"
    [[ -n "$nxt" ]] || stop "next-status returned no status for $id — nothing applied" 1
    ht apply-decision --id "$id" --model-tag "$tag" --model-name "$model" --verdict-json "$LOG_DIR/.verdict_${id}.json" \
       --next-status-json "$nxt_json" --decisions-log "$DECISIONS_LOG" --run-id "$RUN_ID" >/dev/null \
       || stop "apply-decision failed for $id — owner needed" 1
    auto_decisions=$(( auto_decisions + 1 )); auto_per_task[$H_TASK_KEY]=$(( per + 1 )); applied=1
    log "arbitration: APPROVED $id by $model → STATUS: $nxt (before_tag_exists=$(json_field "$nxt_json" before_tag_exists) since_before=$(json_field "$nxt_json" commits_since_before) since_base=$(json_field "$nxt_json" commits_since_base))"
    rm -f "$textf" "$LOG_DIR/.verdict_${id}.json" "$nxt_json"
    CUR_PHASE="run"; write_state --set "decision_id=" --set "decision_class="
    refresh
    [[ "$H_STATUS_OK" == "1" ]] || stop "HANDOFF.md STATUS invalid after apply-decision" 1
  done
  (( applied )) && return 0
  return 1
}

# ── v3.1 owner delegation: two levels (Opus → Fable), every branch only when DELEGATE=1 ─────────────────────
jfield() {   # jfield <json text> <dotted key> → plain value (bool 1/0, list/dict as JSON, empty when missing)
  printf '%s' "$1" | python3 -I -c '
import json, sys
try: x = json.load(sys.stdin)
except Exception: x = None
for k in sys.argv[1].split("."):
    x = x.get(k) if isinstance(x, dict) else None
if isinstance(x, bool): print("1" if x else "0")
elif x is None: print("")
elif isinstance(x, (list, dict)): print(json.dumps(x, ensure_ascii=False))
else: print(x)' "$2"
}
vc_why() {   # the reason a verdict-check JSON was not an applicable APPROVE
  printf '%s' "$1" | python3 -I -c 'import json,sys
d=json.load(sys.stdin); x=d.get("data") or {}
print(" | ".join(d.get("problems") or []) or (x.get("rationale_ar") or x.get("decision_ar") or d.get("reason") or ""))' | tr '\n' ' ' | cut -c1-600
}

ensure_fable() {   # ensure_fable <id> — the level-2 model exists, answers on the active account and really is Fable
  local id="$1"
  [[ -n "$CRITICAL_MODEL" ]] || stop "level-2 delegate (Fable) needed for $id but no Fable model is available (models-probe.json / --critical-model) — owner needed"
  pick_account "$CRITICAL_MODEL" || wait_for_account "$CRITICAL_MODEL"
  [[ -n "${probed_ok[$ACTIVE_ACCOUNT:$CRITICAL_MODEL]:-}" ]] || critical_probe "$CRITICAL_MODEL" "$id"
}

delegate_call() {   # delegate_call <level> <model> <floor> <id> <prompt> [<budget available>] → DVC (the verdict-check JSON)
  local level="$1" model="$2" floor="$3" id="$4" prompt="$5" bcap="${6:-}" snap_before snap_after actual_model
  local -a bargs=(); [[ -n "$bcap" ]] && bargs=(--budget-cap "$bcap")
  (( runs >= max_runs )) && stop "safety ceiling of $max_runs claude calls reached before the delegated decision $id (level $level)" 1
  snap_before="$(git_snapshot)"
  DECISION_LEVEL="$level"; CUR_PHASE="delegate"; write_state --set "decision_id=$id"
  log "delegation: $id level $level → $model (floor $floor)"
  run_step arbiter "$model" "$prompt" || stop "delegate call (level $level, $model) failed for $id (exit $?) — owner needed" 1
  snap_after="$(git_snapshot)"
  [[ "$snap_before" == "$snap_after" ]] || stop "the delegate session changed HEAD, the tags or the working tree ($snap_before → $snap_after) — owner review" 1
  if [[ "$level" == "2" && -n "$LAST_JSONL" ]]; then
    actual_model="$(ht stream-result --jsonl "$LAST_JSONL" --field modelUsage | python3 -I -c 'import json,sys; d=json.load(sys.stdin) or {}; print(",".join(d.keys()))' 2>/dev/null || true)"
    case "$actual_model" in *fable*|"") ;; *) stop "the level-2 delegate ran on '$actual_model', not Fable — verdict discarded, owner needed for $id" 1 ;; esac
  fi
  DVC="$(ht verdict-check --verdict "$LAST_TEXT" --id "$id" --floor "$floor" --delegate --level "$level" "${bargs[@]}")" || stop "verdict-check failed for $id" 1
}

check_set_base() {   # check_set_base → 0 when the verdict's set_base is null or the current HEAD; SB = the value
  SB="$(jfield "$DVC" data.set_base)"
  [[ -z "$SB" ]] && return 0
  local head sbfull
  head="$(g rev-parse HEAD 2>/dev/null | tr -d '\r\n' || true)"
  sbfull="$(g rev-parse --verify --quiet "${SB}^{commit}" 2>/dev/null | tr -d '\r\n' || true)"
  [[ -n "$head" && "$head" == "$sbfull" ]]
}

budget_state() {   # budget_state → B_USED, B_AVAIL for the current task (AUTO-FABLE records of decisions.jsonl)
  B_USED="$(ht budget-used --task-key "$H_TASK_KEY" --decisions-log "$DECISIONS_LOG" --field used)" || stop "budget-used failed: $B_USED" 1
  [[ "$B_USED" =~ ^[0-9]+$ ]] || stop "budget-used returned '$B_USED'" 1
  B_AVAIL=$(( LIVE_CALL_CAP_TASK - B_USED )); (( B_AVAIL < 0 )) && B_AVAIL=0
  return 0
}

header_precheck() {   # header_precheck <id> — v3.2 fix: next-status must succeed before any delegated call; one
  # deterministic repair (header-normalize, AUTO-RULE, no model, not counted), else stop with zero model calls
  local id="$1" pre="$LOG_DIR/.precheck_${1}.json" res
  if ht next-status > "$pre" 2>/dev/null; then rm -f "$pre"; return 0; fi
  log "pre-check: next-status fails before deciding $id: $(cat "$pre" 2>/dev/null) — header-normalize (AUTO-RULE, no model call)"
  if (( DRY_RUN )); then
    res="$(ht header-normalize --check --run-id "$RUN_ID" 2>/dev/null)" || { rm -f "$pre"; stop "pre-check: next-status fails for $id and header-normalize cannot repair the header: $res — no model called, owner needed" 1; }
    log "dry-run: would normalize the header (AUTO-RULE): $(printf '%s' "$res" | cut -c1-400)"
    rm -f "$pre"; return 0
  fi
  res="$(ht header-normalize --run-id "$RUN_ID" 2>/dev/null)" || { rm -f "$pre"; stop "pre-check: next-status fails for $id and header-normalize cannot repair the header: $res — no model called, owner needed" 1; }
  log "header-normalize (AUTO-RULE): $(printf '%s' "$res" | cut -c1-400) — not counted as a decision"
  refresh
  ht next-status > "$pre" 2>/dev/null || { local e; e="$(cat "$pre" 2>/dev/null)"; rm -f "$pre"; stop "pre-check: next-status still fails for $id after header-normalize: $e — no model called, owner needed" 1; }
  rm -f "$pre"
  [[ "$H_STATUS_OK" == "1" ]] || stop "HANDOFF.md STATUS invalid after header-normalize" 1
  return 0
}

delegate_one() {   # delegate_one <section 3|4> <id> <marker BLOCKED|OWNER-DECISION|STOP-POINT> — applies one decision or stops
  local sec="$1" id="$2" marker="$3" textf clsf never_cls crit_cls reasons level floor hint="" opusf="" approve verdict why
  local model tag by esc="" vf nxt_json="" res budget=0 bdesc="" bn
  SB=""; B_USED=0; B_AVAIL=0
  (( auto_decisions >= MAX_AUTO_DECISIONS )) && stop "--max-auto-decisions=$MAX_AUTO_DECISIONS reached; $marker $id waits for the owner"
  TASK_AUTO_DECISIONS="$(ht decision-count --task-key "$H_TASK_KEY" --auto-since-owner --decisions-log "$DECISIONS_LOG" --field count)" \
    || stop "decision-count failed: $TASK_AUTO_DECISIONS" 1
  [[ "$TASK_AUTO_DECISIONS" =~ ^[0-9]+$ ]] || stop "decision-count returned '$TASK_AUTO_DECISIONS'" 1
  (( TASK_AUTO_DECISIONS >= MAX_AUTO_DECISIONS_TASK )) && stop "delegation cap $MAX_AUTO_DECISIONS_TASK reached for this task; $marker $id waits for the owner"
  if [[ "$(ht decision-exists --id "$id" --decisions-log "$DECISIONS_LOG" --field exists)" == "1" ]]; then
    stop "decision ($H_SPEC, $id) was already decided in an earlier run but is open again — owner needed"
  fi
  textf="$LOG_DIR/.decision_${id}.txt"
  ht decision-text --section "$sec" --id "$id" --field text > "$textf" || stop "cannot read the text of $marker $id (section $sec)" 1
  [[ -s "$textf" ]] || stop "$marker $id has no text (section $sec)" 1
  # v3.2 fix: the patterns classify the open decision alone (its marker line up to the next marker / heading, without
  # quoted or decided blocks); the delegate still gets the whole text ($textf)
  clsf="$LOG_DIR/.decision_${id}.classify.txt"
  ht decision-text --section "$sec" --id "$id" --scope classify --marker "$marker" --field text > "$clsf" || stop "cannot read the classification text of $marker $id (section $sec)" 1
  [[ -s "$clsf" ]] || stop "$marker $id: no open decision text to classify (section $sec)" 1
  never_cls="$(ht decision-class --text-file "$clsf" --never-re "$NEVER_ARBITRATE_PATTERNS" --field class)"
  crit_cls="$(ht decision-class --text-file "$clsf" --critical-re "$DELEGATE_CRITICAL_PATTERNS" --field class)"
  reasons="$(ht decision-class --text-file "$clsf" --critical-re "$DELEGATE_CRITICAL_PATTERNS" --field reasons | cut -c1-160)"
  level=1; floor="non-critical"
  if [[ "$crit_cls" == "critical" ]]; then level=2; floor="critical"; fi
  # v3.2: a non-migration STOP-POINT starts at Fable; a live-call budget is Fable's alone (zero Opus calls)
  [[ "$marker" == "STOP-POINT" ]] && level=2
  if [[ "$(ht decision-class --text-file "$clsf" --critical-re "$BUDGET_PATTERNS" --field class)" == "critical" ]]; then
    budget=1; level=2; floor="critical"
    reasons="$reasons; budget: $(ht decision-class --text-file "$clsf" --critical-re "$BUDGET_PATTERNS" --field reasons | cut -c1-120)"
  fi
  if [[ "$never_cls" == "never" ]]; then
    level=2
    hint="red-line hint: the loop's never-arbitrate patterns matched this text ($(ht decision-class --text-file "$clsf" --never-re "$NEVER_ARBITRATE_PATTERNS" --field reasons | cut -c1-160)). A match is not a verdict: decide whether the decision really needs a red line crossed (then ESCALATE_TO_OWNER and set that red_lines key true) or only mentions the topic."
    reasons="$reasons; $(printf '%s' "$hint" | cut -c1-200)"
  fi
  if (( budget )); then
    budget_state; bdesc=" (budget, cap $LIVE_CALL_CAP_TASK, used $B_USED)"
  fi
  log "delegation: $marker $id (section $sec) start level $level, floor $floor — $reasons"
  header_precheck "$id"
  local vl reuse=0 rawf="$LOG_DIR/.reused_${id}.txt"
  vl="$(ht verdict-load --id "$id" --dir "$VERDICT_DIR" --decision-text "$textf" --section "$sec" --marker "$marker" 2>/dev/null)" || vl='{}'
  if [[ "$(jfield "$vl" reusable)" == "1" ]]; then
    reuse=1
  elif [[ "$(jfield "$vl" found)" == "1" ]]; then
    log "verdict cache: the saved verdict of $id is not reusable ($(jfield "$vl" reason)) — ignored"
  fi
  if (( DRY_RUN && reuse )); then
    log "dry-run: would reuse the saved verdict of $id ($(jfield "$vl" by), level $(jfield "$vl" level), run $(jfield "$vl" saved_run)) — no model call"
    rm -f "$textf" "$clsf"
    stop "dry-run: would reuse the saved verdict of $id ($(jfield "$vl" by), level $(jfield "$vl" level)) — nothing called, nothing written"
  fi
  if (( DRY_RUN )); then
    if [[ "$level" == "1" ]]; then model="$NON_CRITICAL_MODEL"; else model="${CRITICAL_MODEL:-<no Fable id>}"; fi
    log "dry-run: would decide $id at level $level with $model$bdesc"
    rm -f "$textf" "$clsf"
    stop "dry-run: would decide $id at level $level with $model$bdesc (nothing called, nothing written)"
  fi
  if (( budget && B_AVAIL <= 0 )); then
    stop "$id: لا متاح من سقف $LIVE_CALL_CAP_TASK نداء لهذه المهمة (المعتمد بالتفويض $B_USED) — للمالك"
  fi
  local level0="$level" floor0="$floor"
  if (( reuse )); then
    # v3.2 fix: the verdict of an earlier run, same decision text (sha256): re-checked here exactly as a fresh answer
    vl="$(ht verdict-load --id "$id" --dir "$VERDICT_DIR" --decision-text "$textf" --section "$sec" --marker "$marker" --raw-out "$rawf")" || vl='{}'
    level="$(jfield "$vl" level)"; model="$(jfield "$vl" model)"; tag="$(jfield "$vl" model_tag)"; by="$(jfield "$vl" by)"
    esc="$(jfield "$vl" escalated_from)"; floor="$(jfield "$vl" floor)"
    local -a rargs=(); (( budget )) && rargs=(--budget-cap "$B_AVAIL")
    DVC="$(ht verdict-check --verdict "$rawf" --id "$id" --floor "$floor" --delegate --level "$level" "${rargs[@]}")" || DVC='{}'
    why=""
    [[ "$(jfield "$vl" reusable)" == "1" && -s "$rawf" ]] || why="cannot read the saved verdict"
    [[ -z "$why" && "$(jfield "$DVC" approve)" != "1" ]] && why="verdict-check: $(vc_why "$DVC")"
    [[ -z "$why" && "$(jfield "$DVC" live_calls_requested)" == "1" && "$level" != "2" ]] && why="live calls outside level 2"
    [[ -z "$why" ]] && (( budget )) && [[ -n "$(jfield "$DVC" budget_problem)" ]] && why="budget: $(jfield "$DVC" budget_problem)"
    [[ -z "$why" ]] && ! check_set_base && why="set_base '$SB' is not the current HEAD"
    if [[ -n "$why" ]]; then
      log "verdict cache: the saved verdict of $id is no longer applicable ($why) — discarded, deciding anew"
      rm -f "$VERDICT_DIR/${H_SPEC}_${id}.json" "$rawf"; reuse=0
      level="$level0"; floor="$floor0"; model=""; tag=""; by=""; esc=""; SB=""
    else
      log "verdict reused: $id ($by, level $level, $model, saved in run $(jfield "$vl" saved_run); decision text sha256 unchanged) — no model call"
    fi
  fi
  if (( ! reuse )) && [[ "$level" == "1" ]]; then
    delegate_call 1 "$NON_CRITICAL_MODEL" non-critical "$id" "$(delegate_prompt "$id" 1 non-critical "$textf" "$sec" "$marker" "$hint" "")"
    approve="$(jfield "$DVC" approve)"; verdict="$(jfield "$DVC" verdict)"
    if [[ "$(jfield "$DVC" live_calls_requested)" == "1" ]]; then
      # v3.2: Opus never approves live calls — whatever its verdict, this goes to Fable as a budget decision
      approve=0; budget=1; floor="critical"; budget_state
      log "delegation: $id level 1 answered with live calls ($(jfield "$DVC" data.live_calls_approved)) — treated as an escalation (budget, cap $LIVE_CALL_CAP_TASK, used $B_USED)"
      (( B_AVAIL <= 0 )) && stop "$id: لا متاح من سقف $LIVE_CALL_CAP_TASK نداء لهذه المهمة (المعتمد بالتفويض $B_USED) — للمالك"
    fi
    if [[ "$approve" == "1" ]] && ! check_set_base; then approve=0; DVC="$(printf '%s' "$DVC" | python3 -I -c 'import json,sys; d=json.load(sys.stdin); d["problems"]=(d.get("problems") or [])+["set_base is not the current HEAD"]; print(json.dumps(d, ensure_ascii=False))')"; fi
    log "delegation: $id level 1 ($NON_CRITICAL_MODEL) verdict=${verdict:-INVALID} ok=$approve"
    if [[ "$approve" == "1" ]]; then
      model="$NON_CRITICAL_MODEL"; tag="OPUS"; by="AUTO-OPUS"
    else
      why="$(vc_why "$DVC")"
      [[ "$verdict" == "ESCALATE" && -z "$why" ]] && why="ESCALATE"
      log "escalation: $id opus → fable (${verdict:-INVALID}: ${why:-no reason})"
      opusf="$LOG_DIR/.opus_${id}.txt"
      { printf 'Level-1 verdict: %s\nLoop reason: %s\n\nLevel-1 answer (raw):\n' "${verdict:-INVALID}" "${why:-—}"; cat "$LAST_TEXT" 2>/dev/null || true; } > "$opusf"
      level=2
    fi
  fi
  if (( ! reuse )) && [[ "$level" == "2" ]]; then
    ensure_fable "$id"
    if (( budget )); then
      delegate_call 2 "$CRITICAL_MODEL" "$floor" "$id" "$(delegate_prompt "$id" 2 "$floor" "$textf" "$sec" "$marker" "$hint" "$opusf" "$B_AVAIL|$LIVE_CALL_CAP_TASK|$B_USED")" "$B_AVAIL"
    else
      delegate_call 2 "$CRITICAL_MODEL" "$floor" "$id" "$(delegate_prompt "$id" 2 "$floor" "$textf" "$sec" "$marker" "$hint" "$opusf")"
    fi
    approve="$(jfield "$DVC" approve)"; verdict="$(jfield "$DVC" verdict)"
    if (( budget )) && [[ "$verdict" == "APPROVE" && -n "$(jfield "$DVC" budget_problem)" ]]; then
      local bp; bp="$(jfield "$DVC" budget_problem)"; bn="$(jfield "$DVC" data.live_calls_approved)"
      if [[ "$bp" == *"exceeds the available"* ]]; then
        stop "$id: ميزانية $bn تتجاوز المتاح $B_AVAIL من سقف $LIVE_CALL_CAP_TASK — للمالك (nothing applied)"
      fi
      stop "$id: حكم ميزانية بلا عدد معتمد صالح ($bp) — المتاح $B_AVAIL من سقف $LIVE_CALL_CAP_TASK — للمالك (nothing applied)"
    fi
    if [[ "$approve" == "1" ]] && ! check_set_base; then
      stop "level-2 delegate (Fable) verdict for $id names set_base '$SB', which is not the current HEAD — nothing applied, owner needed"
    fi
    log "delegation: $id level 2 ($CRITICAL_MODEL) verdict=${verdict:-INVALID} ok=$approve"
    if [[ "$approve" != "1" ]]; then
      stop "level-2 delegate (Fable) verdict for $id is ${verdict:-INVALID} — goes to the owner, nothing applied: $(vc_why "$DVC")"
    fi
    model="$CRITICAL_MODEL"; tag="FABLE"; by="AUTO-FABLE"; [[ -n "$opusf" ]] && esc="opus"
  fi
  if (( ! reuse )); then
    # v3.2 fix: keep the applicable verdict until it is applied — a mechanical failure below costs no second call
    local -a sargs=(); (( budget )) && sargs=(--budget)
    res="$(ht verdict-save --id "$id" --dir "$VERDICT_DIR" --verdict "$LAST_TEXT" --decision-text "$textf" --section "$sec" --marker "$marker" \
             --level "$level" --model "$model" --model-tag "$tag" --by "$by" --floor "$floor" --escalated-from "$esc" --run-id "$RUN_ID" "${sargs[@]}")" \
      && log "verdict saved: $id → $(jfield "$res" path)" || warn "verdict-save failed for $id: $res (the decision goes on)"
  fi
  vf="$LOG_DIR/.verdict_${id}.json"
  printf '%s' "$DVC" | python3 -I -c 'import json,sys; json.dump(json.load(sys.stdin)["data"], open(sys.argv[1],"w",encoding="utf-8"), ensure_ascii=False)' "$vf"
  local -a extra=()
  if [[ "$sec" == "4" ]]; then
    nxt_json="$LOG_DIR/.next_${id}.json"
    ht next-status > "$nxt_json" || stop "next-status failed for $id: $(cat "$nxt_json") — nothing applied, owner needed" 1
    extra+=(--next-status-json "$nxt_json")
  fi
  [[ -n "$esc" ]] && extra+=(--escalated-from "$esc")
  [[ -n "$SB" ]] && extra+=(--set-base "$SB")
  [[ "$marker" == "STOP-POINT" ]] && extra+=(--marker STOP-POINT)
  (( budget )) && extra+=(--budget --live-call-cap "$LIVE_CALL_CAP_TASK" --budget-used-before "$B_USED")
  res="$(ht apply-decision --id "$id" --section "$sec" --by "$by" --level "$level" --model-tag "$tag" --model-name "$model" \
           --verdict-json "$vf" --decisions-log "$DECISIONS_LOG" --run-id "$RUN_ID" --hold-status-while-pending "${extra[@]}")" \
    || stop "apply-decision failed for $id: $res — nothing applied, owner needed" 1
  auto_decisions=$(( auto_decisions + 1 )); TASK_AUTO_DECISIONS=$(( TASK_AUTO_DECISIONS + 1 ))
  log "delegation: APPLIED $marker $id as $by (level $level${esc:+, escalated from $esc}, sensitive=$(jfield "$DVC" data.sensitive)$( (( budget )) && printf ', live calls %s of cap %s, used before %s' "$(jfield "$DVC" data.live_calls_approved)" "$LIVE_CALL_CAP_TASK" "$B_USED")) — $(printf '%s' "$res" | cut -c1-300)"
  rm -f "$textf" "$clsf" "$vf" "$rawf" ${nxt_json:+"$nxt_json"} ${opusf:+"$opusf"}
  rm -f "$VERDICT_DIR/${H_SPEC}_${id}.json"      # applied: the saved verdict is spent
  # the loop re-reads the markers and checks the same post-conditions as the tool
  refresh
  [[ "$H_STATUS_OK" == "1" ]] || stop "HANDOFF.md STATUS invalid after the delegated decision $id" 1
  read_markers 3 V3_; read_markers 4 V4_
  case "${V3_DECISION_IDS:-[]}${V4_DECISION_IDS:-[]}" in *"\"$id\""*) stop "$id is still open after apply-decision — owner review" 1 ;; esac
  if [[ "$sec" == "3" && "${V3_DECISION_IDS:-[]}" == "[]" && "${V3_BLOCKED:-0}" == "1" ]]; then
    stop "a BLOCKED line is still open in section 3 after the delegated decision $id — owner review" 1
  fi
  case "${V3_STOP_POINT_IDS:-[]}" in *"\"$id\""*) [[ "$marker" == "STOP-POINT" ]] && stop "STOP-POINT $id is still open after apply-decision — owner review" 1 ;; esac
  CUR_PHASE="run"; DECISION_LEVEL=""; write_state --set "decision_id="
}

resolve_pending_delegated() {   # every open BLOCKED / non-migration STOP-POINT (§3) and OWNER-DECISION (§3, then §4), one by one; 0 when ≥ 1 applied
  read_markers 3 Q3_; read_markers 4 Q4_
  if [[ "${Q3_DECISION_WITHOUT_ID:-0}" == "1" || "${Q4_DECISION_WITHOUT_ID:-0}" == "1" ]]; then
    stop "an OWNER-DECISION without an id of the form <LETTERS>-<N>[.<M>] is pending — never decided automatically, owner needed"
  fi
  local ids3 ids4 id m3 it sec mk gen
  local -a items=()
  ids3="$(printf '%s' "${Q3_DECISION_IDS:-[]}" | python3 -I -c 'import json,sys; print(" ".join(json.load(sys.stdin)))')"
  ids4="$(printf '%s' "${Q4_DECISION_IDS:-[]}" | python3 -I -c 'import json,sys; print(" ".join(json.load(sys.stdin)))')"
  m3="OWNER-DECISION"; [[ "${Q3_BLOCKED:-0}" == "1" ]] && m3="BLOCKED"
  # v3.2: an open non-migration STOP-POINT (and no BLOCKED) ⇒ the §3 decisions close it; a migration one keeps v3.1
  local sp3=0; [[ "${Q3_STOP_POINT:-0}" == "1" && "${Q3_STOP_POINT_MIGRATION:-0}" != "1" && "${Q3_BLOCKED:-0}" != "1" ]] && sp3=1
  (( sp3 )) && m3="STOP-POINT"
  for id in $ids3; do items+=("3|$id|$m3"); done
  if [[ "${Q3_BLOCKED:-0}" == "1" && -z "$ids3" ]]; then
    gen="$(ht gen-id --id-prefix AB --decisions-log "$DECISIONS_LOG" --field id)" || stop "gen-id failed: $gen" 1
    [[ "$gen" =~ ^AB-[0-9]+\.[0-9]+$ ]] || stop "gen-id returned '$gen'" 1
    log "delegation: BLOCKED in section 3 has no OWNER-DECISION id — generated id $gen (nothing written yet)"
    items+=("3|$gen|BLOCKED")
  elif (( sp3 )) && [[ -z "$ids3" ]]; then
    # one STOP-POINT per pass: its own id (P-2) when it has one, else a generated SP-<task>.<k>; the main loop re-reads
    id="$(printf '%s' "${Q3_STOP_POINT_IDS:-[]}" | python3 -I -c 'import json,sys; print(next((x for x in json.load(sys.stdin) if x), ""))')"
    if [[ -z "$id" ]]; then
      gen="$(ht gen-id --id-prefix SP --decisions-log "$DECISIONS_LOG" --field id)" || stop "gen-id failed: $gen" 1
      [[ "$gen" =~ ^SP-[0-9]+\.[0-9]+$ ]] || stop "gen-id returned '$gen'" 1
      log "delegation: STOP-POINT in section 3 has no id of the form <LETTERS>-<N>[.<M>] — generated id $gen (nothing written yet)"
      id="$gen"
    fi
    items+=("3|$id|STOP-POINT")
  fi
  for id in $ids4; do items+=("4|$id|OWNER-DECISION"); done
  (( ${#items[@]} > 0 )) || return 1
  for it in "${items[@]}"; do
    IFS='|' read -r sec id mk <<<"$it"
    delegate_one "$sec" "$id" "$mk"
  done
  return 0
}

rule_base_check() {   # ط: the deterministic base rule (no model call, no credit); returns 0 always unless it stops
  [[ "$H_STATUS" == "READY_FOR_CODE" && "${H_ROUND:-}" == "1" && -n "$H_BASE" && -n "$H_BEFORE_TAG" ]] || return 0
  tag_exists "$H_BEFORE_TAG" && return 0
  tree_clean || return 0
  local head basefull short tag res
  head="$(g rev-parse HEAD 2>/dev/null | tr -d '\r\n' || true)"
  basefull="$(g rev-parse --verify --quiet "${H_BASE}^{commit}" 2>/dev/null | tr -d '\r\n' || true)"
  [[ -n "$head" && -n "$basefull" && "$head" != "$basefull" ]] || return 0
  g merge-base --is-ancestor "$basefull" "$head" >/dev/null 2>&1 || return 0
  tag="$(g tag --points-at HEAD 2>/dev/null | tr -d '\r' | grep -E '^rp/.+-after$' | head -n 1 || true)"
  [[ -n "$tag" ]] || return 0
  short="$(g rev-parse --short=8 HEAD 2>/dev/null | tr -d '\r\n' || true)"
  [[ -n "$short" ]] || return 0
  if (( DRY_RUN )); then
    log "dry-run: would set base $H_BASE → $short (HEAD carries $tag; AUTO-RULE, no model call)"
    stop "dry-run: would set base $H_BASE → $short"
  fi
  res="$(ht set-base --base "$short" --tag "$tag" --old "$H_BASE" --decisions-log "$DECISIONS_LOG" --run-id "$RUN_ID")" || stop "set-base failed: $res" 1
  log "base rule (AUTO-RULE): القاعدة $H_BASE → $short (HEAD carries $tag) — not counted as a decision: $res"
  refresh
  [[ "$H_BASE" == "$short" && "$H_STATUS_OK" == "1" ]] || stop "the base rule left an unexpected header (base=$H_BASE status_ok=$H_STATUS_OK)" 1
  return 0
}

# ── memory guard (D) ─────────────────────────────────────────────────────────────────────────────────────
MEMORY_SNAP="$LOG_DIR/.memory.before-review"
snapshot_memory() { if [[ -f "$MEMORY" ]]; then cp -p "$MEMORY" "$MEMORY_SNAP"; else : > "$MEMORY_SNAP"; fi; }
check_memory() {
  local res ok
  res="$(ht memory-check --before "$MEMORY_SNAP" --after "$MEMORY" --cap 80)" || { warn "memory-check failed: $res"; return 0; }
  ok="$(printf '%s' "$res" | python3 -I -c 'import json,sys; print(1 if json.load(sys.stdin).get("ok") else 0)')"
  if [[ "$ok" != "1" ]]; then
    if [[ -s "$MEMORY_SNAP" ]]; then cp -p "$MEMORY_SNAP" "$MEMORY"; else rm -f "$MEMORY"; fi
    warn "MEMORY.md guard: the reviewer's change violated the rule ($res) — .claude/MEMORY.md restored from the pre-review copy"
  else
    log "memory: ok ($(printf '%s' "$res" | python3 -I -c 'import json,sys; d=json.load(sys.stdin); print("added=%s lines=%s" % (d.get("added"), d.get("lines")))'))"
  fi
}

# ── startup ──────────────────────────────────────────────────────────────────────────────────────────────
if (( ! HUB_OK )); then
  warn "~/claude-hub not found: v2 account features are disabled (single default account, no models-probe); state lives under $DATA_DIR"
fi
if [[ -z "$CRITICAL_MODEL" && -f "$MODELS_PROBE" ]]; then
  CRITICAL_MODEL="$(json_field "$MODELS_PROBE" fable_model_id)"
  [[ -n "$CRITICAL_MODEL" ]] && log "critical model from models-probe.json: $CRITICAL_MODEL"
fi
if [[ "$AUTO_DECIDE" == "all" && -z "$CRITICAL_MODEL" ]]; then
  warn "--auto-decide all without an available Fable id (models-probe.json): critical decisions will stop for the owner"
fi
(( SUPPORTS_STREAM )) || warn "this claude version has no stream-json: falling back to --output-format text (no live log)"
(( SUPPORTS_SETTINGS )) || warn "this claude version has no --settings: the PreToolUse guard cannot be installed"
[[ -f "$GUARD" ]] || warn "$GUARD is missing: the PreToolUse guard cannot be installed"
[[ -f "$ACCOUNTS_FILE" ]] || log "accounts: $ACCOUNTS_FILE not found — using the default account (~/.claude)"
max_runs=$(( MAX_TASKS * (2 * MAX_ROUNDS + 3) + MAX_AUTO_DECISIONS ))     # hard ceiling on claude calls for this run
if (( DELEGATE )); then
  # v3.1: two delegate calls and one re-execution per decision
  max_runs=$(( MAX_TASKS * (2 * MAX_ROUNDS + 3) + 3 * MAX_AUTO_DECISIONS ))
  log "delegation: ON (source: $DELEGATE_SOURCE) — auto-decide forced to all${DELEGATE_FORCED_AUTO:+ (was $DELEGATE_FORCED_AUTO)}; task cap $MAX_AUTO_DECISIONS_TASK$( (( MAX_AUTO_DECISIONS_TASK_SET )) && echo ' (given)'), run cap $MAX_AUTO_DECISIONS$( (( MAX_AUTO_DECISIONS_SET )) && echo ' (given)'); no time limit"
  [[ -n "$CRITICAL_MODEL" ]] || warn "delegation without an available Fable id (models-probe.json): every level-2 decision will stop for the owner"
fi

# a previous interrupted step (same task) was read before the state reset: the first call of that kind resumes once or twice

log "start: v3.1 run=$RUN_ID loop=v3.2 delegate-owner=$DELEGATE${DELEGATE_SOURCE:+ source=$DELEGATE_SOURCE} live-call-cap=$LIVE_CALL_CAP_TASK max-tasks=$MAX_TASKS max-rounds=$MAX_ROUNDS exec-model=$EXEC_MODEL review-model=$REVIEW_MODEL" \
    "permission-mode=$PERMISSION_MODE allow-migrations=$ALLOW_MIGRATIONS auto-decide=$AUTO_DECIDE non-critical-model=$NON_CRITICAL_MODEL critical-model=${CRITICAL_MODEL:-<none>}" \
    "step-timeout=${STEP_TIMEOUT_MIN}m max-wait=${MAX_WAIT_HOURS}h stream-json=$SUPPORTS_STREAM settings=$SUPPORTS_SETTINGS hub=$HUB_OK dry-run=$DRY_RUN tool=$TOOL"
CUR_PHASE="run"

# ── main loop ────────────────────────────────────────────────────────────────────────────────────────────
while :; do
  [[ -e "$STOP_FILE" ]] && stop "soft stop requested (.claude/STOP_LOOP) — delete it before the next run"
  (( runs >= max_runs )) && stop "safety ceiling of $max_runs claude calls reached" 1

  refresh
  log "state: ${H_STATUS:-<none>} (lines=$H_STATUS_COUNT) | $H_TASK_KEY | round=${H_ROUND:-?} | branch=$H_BRANCH base=$H_BASE | migration=$H_MIGRATION_MODE"
  [[ "$H_STATUS_OK" == "1" ]] || stop "unexpected STATUS line (count=$H_STATUS_COUNT value='${H_STATUS:-<none>}') — fix HANDOFF.md by hand" 1
  check_branch_invariant
  write_state
  # v3.1: the delegation key file is read once at the start; a change during the run goes to the owner
  if [[ -e "$DELEGATE_FILE" ]]; then df_now=1; else df_now=0; fi
  if [[ "$df_now" != "$DELEGATE_FILE_AT_START" ]]; then
    stop "the delegation key file .claude/DELEGATE_OWNER $( (( df_now )) && echo appeared || echo disappeared) during the run — owner review (it is read once at the start)" 1
  fi
  if (( DELEGATE )); then
    case "$H_STATUS" in
      READY_FOR_CODE|NEEDS_FIX|READY_FOR_REVIEW)
        read_markers 3 P3_; read_markers 4 P4_
        if [[ "$H_STATUS" == "READY_FOR_REVIEW" && "${P3_STOP_POINT:-0}" == "1" ]]; then
          if [[ "${P3_STOP_POINT_MIGRATION:-0}" == "1" || "${P3_BLOCKED:-0}" == "1" ]]; then
            stop "section 3 reports a STOP-POINT (${P3_STOP_POINT_IDS:-}) — owner decision needed (the owner moves the state)"
          fi
          log "delegation: STOP-POINT in section 3 (${P3_STOP_POINT_IDS:-}) is not a migration stop point — delegated decision"
          read_markers 3 S3_; post_exec_migrations      # migration files since -before ⇒ the v3.1 stops, as after an exec step
          resolve_pending_delegated || stop "STOP-POINT in section 3 but nothing to decide" 1
          continue
        fi
        if [[ "${P3_BLOCKED:-0}" == "1" || "${P3_OWNER_DECISION:-0}" == "1" || "${P4_OWNER_DECISION:-0}" == "1" ]]; then
          resolve_pending_delegated || stop "open markers in sections 3/4 but nothing to decide" 1
          continue
        fi
        ;;
    esac
    rule_base_check
  elif [[ "$H_STATUS" == "READY_FOR_CODE" || "$H_STATUS" == "NEEDS_FIX" ]]; then
    read_markers 3 P3_; read_markers 4 P4_
    if [[ "${P3_OWNER_DECISION:-0}" == "1" || "${P4_OWNER_DECISION:-0}" == "1" ]]; then
      warn "STATUS is $H_STATUS but an OWNER-DECISION is still open (section 3: ${P3_DECISION_IDS:-[]}, section 4: ${P4_DECISION_IDS:-[]}) — the step goes on as in v3"
    fi
  fi

  case "$H_STATUS" in
    READY_FOR_CODE|NEEDS_FIX)
      (( tasks_done >= MAX_TASKS )) && stop "max-tasks=$MAX_TASKS reached; the next task is $H_STATUS and waits"
      task_key="$H_TASK_KEY"; before_tag="$H_BEFORE_TAG"
      attempts[$task_key]=$(( ${attempts[$task_key]:-0} + 1 ))
      [[ "${H_ROUND:-}" =~ ^[0-9]+$ ]] && (( H_ROUND > MAX_ROUNDS )) && stop "max-rounds=$MAX_ROUNDS exceeded for: $task_key (HANDOFF.md says الجولة: $H_ROUND)" 1
      (( ${attempts[$task_key]} > MAX_ROUNDS )) && stop "max-rounds=$MAX_ROUNDS exceeded for: $task_key ($((${attempts[$task_key]} - 1)) implementer rounds in this run)" 1
      CUR_PHASE="run"
      step_t0=$(date +%s)
      exec_p="$(exec_prompt)"
      if (( DELEGATE )); then
        read_markers 3 N3_
        if [[ "${N3_RESOLVED_SECTION3:-0}" == "1" || "${N3_RESOLVED_BLOCKED:-0}" == "1" ]]; then exec_p+="$(decision_note)"; log "exec: decided line in section 3 — decision note added"; fi
      fi
      run_step exec "$EXEC_MODEL" "$exec_p" || stop "implementer call failed (exit $?)" 1
      [[ $DRY_RUN -eq 1 ]] && stop "dry-run: one prompt written"
      regression_guard exec "$step_t0" "$EXEC_MODEL"
      refresh
      [[ "$H_TASK_KEY" == "$task_key" ]] || stop "implementer changed the task in HANDOFF.md" 1
      [[ "$H_STATUS_OK" == "1" ]] || try_status_fix exec || stop "unexpected STATUS after implementation (count=$H_STATUS_COUNT value='${H_STATUS:-<none>}')" 1
      [[ "$H_STATUS" == "READY_FOR_REVIEW" ]] || stop "unexpected status after implementation: $H_STATUS" 1
      read_markers 3 S3_
      if [[ "${S3_BLOCKED:-0}" == "1" ]]; then
        if (( DELEGATE )) && [[ "${S3_STOP_POINT:-0}" != "1" ]]; then
          attempts[$task_key]=$(( ${attempts[$task_key]} - 1 ))      # a blocked attempt is not a round
          log "implementer reported BLOCKED — delegated decision (attempt not counted as a round)"
          resolve_pending_delegated || stop "implementer reported BLOCKED but nothing could be decided" 1
          continue
        fi
        stop "implementer reported BLOCKED — owner decision needed"
      fi
      # diagnostic only (fast-baseline §7c): a full exec regression launched in a step that stops at P-5 is wasted work
      if [[ "${S3_STOP_POINT_IDS:-}" == *P-5* ]] && regression_status exec "$step_t0" && [[ "$R_REGISTERED" == "1" && "$R_IN_STEP" == "1" ]]; then
        warn "the exec step stopped at STOP-POINT: P-5 but launched a full regression ($R_OUTDIR, PID ${R_PID:-?}) — REGRESSION-DEFERRED: P-5 was not followed (diagnostic, the loop goes on)"
      fi
      post_exec_migrations
      if [[ "${S3_STOP_POINT:-0}" == "1" ]]; then
        if (( DELEGATE )) && [[ "${S3_STOP_POINT_MIGRATION:-0}" != "1" ]]; then
          attempts[$task_key]=$(( ${attempts[$task_key]} - 1 ))      # a step that ends at a decided stop point is not a round
          log "implementer reached a STOP-POINT (${S3_STOP_POINT_IDS:-}) — not a migration stop point: delegated decision (attempt not counted as a round)"
          resolve_pending_delegated || stop "implementer reached a STOP-POINT but nothing could be decided" 1
          continue
        fi
        stop "implementer reached a STOP-POINT (${S3_STOP_POINT_IDS:-}) — owner decision needed"
      fi
      ;;
    READY_FOR_REVIEW)
      read_markers 3 S3_; read_markers 4 S4_
      [[ "${S3_BLOCKED:-0}" == "1" ]] && stop "section 3 reports BLOCKED — owner decision needed"
      [[ "${S3_STOP_POINT:-0}" == "1" ]] && stop "section 3 reports a STOP-POINT (${S3_STOP_POINT_IDS:-}) — owner decision needed (the owner moves the state)"
      if [[ "${S4_OWNER_DECISION:-0}" == "1" ]]; then
        arbitrate_pending || stop "OWNER-DECISION pending in section 4"
        continue        # the decision changed STATUS; re-read
      fi
      task_key="$H_TASK_KEY"; prev_after_tag="$H_AFTER_TAG"
      snapshot_memory
      CUR_PHASE="run"
      step_t0=$(date +%s)
      run_step review "$REVIEW_MODEL" "$(review_prompt "$LAST_MIG_REPORT")" || stop "reviewer call failed (exit $?)" 1
      [[ $DRY_RUN -eq 1 ]] && stop "dry-run: one prompt written"
      regression_guard review "$step_t0" "$REVIEW_MODEL"
      check_memory
      refresh
      [[ "$H_STATUS_OK" == "1" ]] || try_status_fix review || stop "unexpected STATUS after review (count=$H_STATUS_COUNT value='${H_STATUS:-<none>}')" 1
      new_key="$H_TASK_KEY"
      if [[ "$new_key" != "$task_key" ]]; then
        # the task changed hands: the previous task was accepted whatever the new STATUS is (a pending decision may keep it READY_FOR_REVIEW)
        tasks_done=$(( tasks_done + 1 )); accepted_list="${accepted_list:+$accepted_list; }$task_key"; LAST_MIG_REPORT=""; TASK_AUTO_DECISIONS=0
        log "review: ACCEPTED ($tasks_done/$MAX_TASKS) — next: $new_key (STATUS $H_STATUS)"
        tree_clean || stop "invariant broken after acceptance: the working tree is not clean" 1
        [[ -n "$prev_after_tag" ]] && { tag_exists "$prev_after_tag" || stop "invariant broken after acceptance: the -after tag $prev_after_tag does not exist" 1; }
        arch="$(ht archive-log --archive "$ARCHIVE" --max 25 --keep 12)" && log "archive-log: $arch" || warn "archive-log failed: $arch"
        case "$H_STATUS" in
          READY_FOR_CODE) ;;
          READY_FOR_REVIEW)
            read_markers 4 S4_
            [[ "${S4_OWNER_DECISION:-0}" == "1" ]] || stop "accepted task's successor is READY_FOR_REVIEW without an OWNER-DECISION — unexpected" 1
            arbitrate_pending || stop "reviewer needs an OWNER-DECISION for the next task (section 4)" ;;
          IDLE) stop "review accepted the last task — STATUS: IDLE" ;;
          NEEDS_FIX) stop "NEEDS_FIX on a different task than reviewed" 1 ;;
          *) stop "unexpected status after review: ${H_STATUS:-<none>}" 1 ;;
        esac
      else
        case "$H_STATUS" in
          NEEDS_FIX) log "review: NEEDS_FIX (round ${H_ROUND:-?})" ;;
          IDLE) tasks_done=$(( tasks_done + 1 )); accepted_list="${accepted_list:+$accepted_list; }$task_key"; stop "review accepted the last task — STATUS: IDLE" ;;
          READY_FOR_REVIEW)
            read_markers 4 S4_
            [[ "${S4_OWNER_DECISION:-0}" == "1" ]] || stop "unexpected status after review: READY_FOR_REVIEW without a decision or a verdict" 1
            arbitrate_pending || stop "reviewer needs an OWNER-DECISION (section 4)" ;;
          READY_FOR_CODE) stop "accepted task left as READY_FOR_CODE without a new task" 1 ;;
          *) stop "unexpected status after review: ${H_STATUS:-<none>}" 1 ;;
        esac
      fi
      ;;
    IDLE) stop "STATUS: IDLE — no active task" ;;
    *)    stop "unexpected status: ${H_STATUS:-<none>}" 1 ;;
  esac
done
