#!/usr/bin/env python3
"""handoff_tool.py — the shared, SIGPIPE-free reader/writer for HANDOFF.md used by .claude/handoff-loop.sh (v2)
and by the Claude Hub dashboard. Standard library only. Every command prints one JSON object on stdout
(or, with --field KEY, one plain value; with --shell, KEY=value lines for `eval`).

HANDOFF.md facts honoured everywhere: UTF-8, CRLF kept exactly as found, atomic writes (temp file in the
same folder, then os.replace), writes only between loop steps (the caller guarantees that).

Commands
  read              STATUS (tolerant), task key/slug/number, spec, round, branch, base, both tags, MIGRATION line
  markers           --section 3|4 : BLOCKED / STOP-POINT / OWNER-DECISION with the decision id and text
  next-status       READY_FOR_REVIEW only if the -before tag exists AND before..HEAD > 0 AND base..HEAD > 0
  apply-decision    replace OWNER-DECISION: <id> by AUTO-DECIDED-<MODEL>, add the verdict, a §5 row, a
                    decisions.jsonl line keyed (spec, id), and set STATUS from a next-status result.
                    --by owner (Claude Hub): the owner's own text, verbatim, for an OWNER-DECISION (§4) or a
                    BLOCKED / STOP-POINT (§3) marker ⇒ OWNER-DECIDED, STATUS = --status (the owner's choice)
  archive-log       move the oldest §5 rows to .claude/handoff-archive.md when they exceed --max, keep --keep
  accounts-pick     first enabled account by priority that is not cooling for this model (accounts.json read-only)
  accounts-cooldown write a cooldown / last_used / last_probe for account+model into accounts-state.json (flock)
  accounts-resume   (v3) the only «resume now» path: clear cooldown/status of --account/--model (or all) under the
                    accounts-state.json flock, then write signals/resume-now atomically
  accounts-signal-consume  (v3) the loop consumes resume-now and re-reads the state under the same flock
  state-write       atomic JSON merge (loop-state.json and friends); --reset replaces the file, --unset KEY drops a key
  classify-limit    usage-limit classification from the final result event + last 20 stderr lines only
  migration-scan    migration files since the -before tag, their operations (ast), spec/on policy, sqlmigrate filter
  migration-verify  the scanned migration files are byte-identical to the scan
  rehearsal-run     (v4-fix1) the loop's own rehearsal on the TEST database through cmd.exe /c "set DB_NAME=test_…&& …":
                    probe ⇒ snapshot ⇒ apply [X] ⇒ reverse [ ] ⇒ re-apply [X] ⇒ snapshot ⇒ compare ⇒ .rehearsal-ok
  migration-state   (v4-fix1) read-only showmigrations of the scanned migrations on the dev (or test) database, after a probe
  decision-class    never | critical | non-critical from the decision text with the caller's pattern floor
  verdict-check     validate the arbiter's JSON (id, class floor, evidence files exist)
  decision-exists   is (spec, id) already in decisions.jsonl
  (v3.1) apply-decision --by AUTO-OPUS|AUTO-FABLE --level 1|2 [--section 3|4] [--escalated-from opus]
                    [--hold-status-while-pending] [--set-base SHA]: a delegated decision, checked in memory, then
                    HANDOFF.md atomically, then the decisions.jsonl line. verdict-check --delegate --level 1|2: red_lines.
  decision-count    (v3.1) --task-key K --auto-since-owner: automatic decisions of the task after the owner's last one
  set-base          (v3.1) the deterministic base rule: القاعدة := HEAD (an rp/…-after tag on HEAD), AUTO-RULE row + log
  gen-id            (v3.1) --id-prefix AB|BASE|SP: first unused <PREFIX>-<task>.<k> of the spec (writes nothing)
  (v3.2) apply-decision --by owner --line N: §3 accepts BLOCKED / STOP-POINT / OWNER-DECISION, §4 OWNER-DECISION only;
                    post-condition (id no longer open, one STATUS) before any write. Delegated: --marker STOP-POINT
                    closes a non-migration §3 STOP-POINT (+ companion OWNER-DECISION); --budget --live-call-cap N
                    --budget-used-before U: a live-call budget, AUTO-FABLE only, count ≤ N − U.
  budget-used       (v3.2) --task-key K [--cap N]: live calls approved for the task by AUTO-FABLE (decisions.jsonl)
                    verdict-check --budget-cap <available>: a budget APPROVE needs a count ≤ available, written in
                    decision_ar and in a constraint; any count outside a budget decision is not applicable.
  header-normalize  (v3.2 fix) «القاعدة <word>:» ⇒ «القاعدة:», «الوسمان <word>:» ⇒ «الوسمان:» in the header when a sha / an
                    rp/ tag follows and the standard field is missing; a §5 AUTO-RULE row; written only when next-status
                    then succeeds (--check: verify, write nothing). Tags are read from the «الوسمان:» line alone.
  verdict-save / verdict-load  (v3.2 fix) an applicable delegated verdict kept in .claude/logs/verdicts/<spec>_<id>.json
                    with the sha256 of the decision text; reusable only when that text is unchanged
  status-diff       the only difference between two copies of HANDOFF.md is the STATUS line, value in the four
  memory-check      every old MEMORY.md line still present, at most one line added, file <= --cap lines
  regression-register (v3) record a detached full regression (outdir, Windows PID, flags, HEAD) of this task/role
  regression-check  (v3) --role review: reuse=true|false with the reason of each condition, and the summary counts
  regression-status (v3) for the loop's guard: registered in this step? DONE? process alive? progress, err-log tail
  tasks-progress    (v3) --project ROOT: the items of the current task section of specs/<spec>/tasks.md (read-only)
  stream-text / stream-result / stream-format   helpers for claude --output-format stream-json files
  stream-session    (v4-fix3) --jsonl: session_id, the context of the last API call, cache tokens, tool calls, cost
  journal-check     (v4-fix3) --spec: .claude/logs/<spec>_journal.md exists, <= 150 lines, five headings, rewritten --since
  spec-map          (v4-fix3) --spec: files since the first -before tag, public names (ast / export), accepted tags; no model
  brief             (v4-fix3) --role arbiter: red lines, verdict modes, digest, journal, header, §1, the decision block (<= 250 lines)
  post-close-check  (v4-fix3) --since <gate HEAD>: the closing commits touch restore-points.md / the spec's tasks.md only
  selftest          exercises everything above on temporary files (and a temporary git repo when `git` exists)

Exit codes: 0 ok · 2 usage · 3 error (git failure/timeout, missing header line, malformed input). An error
always prints {"error": "..."} on stdout as well, so a caller can log it.
"""
from __future__ import annotations

import argparse
import ast
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

STATUSES = ("READY_FOR_CODE", "READY_FOR_REVIEW", "NEEDS_FIX", "IDLE")
# Markers are read at the start of a line only, after a Markdown prefix: spaces, >, -, *, _ and backtick.
MARK_PREFIX = r"^[\s>*_\-`]*"
MARKERS = ("BLOCKED", "STOP-POINT", "OWNER-DECISION")
MARK_RE = re.compile(MARK_PREFIX + r"(BLOCKED|STOP-POINT|OWNER-DECISION)(?![A-Za-z0-9-])(.*)$")
# The decision id is captured right after the marker: optional emphasis/colon, then [A-Z]+-[0-9]+(.[0-9]+)?
ID_RE = re.compile(r"^[\s:：`*_]*([A-Z]+-[0-9]+(?:\.[0-9]+)?)(?![0-9A-Za-z.])")
STATUS_RE = re.compile(r"^[\s>*`_]*STATUS[\s*`_]*:[\s*`_]*([A-Za-z_]+)[\s*`_]*$")
MIGRATION_RE = re.compile(r"^[\s>*`_]*MIGRATION[\s*`_]*:[\s*`_]*(none|allowed)\b[\s*`_]*(.*?)[\s*`_]*$", re.I)
MIG_ITEM_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)/([0-9]{4})")
SECTION_RE = re.compile(r"^## ([0-9]+)\.")
SPEC_RE = re.compile(r"^#\s*HANDOFF\s*[—–-]+\s*([0-9]{3}-[A-Za-z0-9][A-Za-z0-9_-]*)")
TASK_NO_RE = re.compile(r"المهمة\s*([0-9]+)")
# v4-fix4 §3: the task's identity is <spec>#<N> from the first line (a changed title keeps the same task)
LOOSE_SPEC_RE = re.compile(r"([0-9]{3}-[A-Za-z0-9][A-Za-z0-9_-]*)")


def task_id_of(key) -> str:
    """'<spec>#<N>' from a task key (the first line of HANDOFF.md, as written in the logs); the stripped key itself when
    it names no spec or no task number (the old comparison then)."""
    text = str(key or "")
    sm = SPEC_RE.match(text) or LOOSE_SPEC_RE.search(text)
    tm = TASK_NO_RE.search(text)
    if sm and tm:
        return f"{sm.group(1)}#{int(tm.group(1))}"
    return text.strip()


def same_task(a_key, b_key) -> bool:
    return task_id_of(a_key) == task_id_of(b_key)


ROUND_RE = re.compile(r"الجولة[\s*`]*:[\s*`]*([0-9]+)")
BRANCH_RE = re.compile(r"الفرع[\s*`]*:[\s*`]*([^\s`*·|]+)")
BASE_RE = re.compile(r"القاعدة[\s*`]*:[\s*`]*([0-9a-fA-F]{7,40})(?![0-9a-fA-F])")
TAG_RE = re.compile(r"(rp/[A-Za-z0-9._-]+?-(before|after))(?![A-Za-z0-9._-])")
# v3.2 fix: the task's own tags are read from the «الوسمان:» line alone (a quoted line may name the previous task's tag)
TAGS_LINE_RE = re.compile(r"^[\s*`_]*الوسمان[\s*`]*:")
# v3.2 fix (header-normalize): «القاعدة <word>:» / «الوسمان <word>:» followed by a sha / an rp/ tag ⇒ the standard field
NORM_BASE_RE = re.compile(r"(القاعدة)[ \t]+[^\s:：`*|·]+[ \t]*([:：])(?=[\s*`]*[0-9a-fA-F]{7,40}(?![0-9a-fA-F]))")
NORM_TAGS_RE = re.compile(r"^([\s*`_]*الوسمان)[ \t]+[^\s:：`*|·]+[ \t]*([:：])(?=[\s*`]*rp/[A-Za-z0-9._-]+?-(?:before|after)(?![A-Za-z0-9._-]))")
ALLOWED_OPS = {"CreateModel", "AddField", "AddIndex", "AddConstraint", "AlterModelOptions", "AlterField"}
FREE_CODE_OPS = {"RunPython", "RunSQL"}
SQL_FORBIDDEN = [
    ("DROP TABLE", re.compile(r"\bDROP\s+TABLE\b", re.I)),
    ("DROP COLUMN", re.compile(r"\bDROP\s+COLUMN\b", re.I)),
    ("DROP SCHEMA", re.compile(r"\bDROP\s+SCHEMA\b", re.I)),
    ("TRUNCATE", re.compile(r"\bTRUNCATE\b", re.I)),
    ("DELETE FROM", re.compile(r"\bDELETE\s+FROM\b", re.I)),
    ("RENAME", re.compile(r"\bRENAME\b", re.I)),
    ("ALTER COLUMN … TYPE", re.compile(r"\bALTER\s+COLUMN\b[^;]*?\bTYPE\b", re.I)),
]
VERDICTS = ("APPROVE", "REJECT", "ESCALATE_TO_OWNER")
CLASSES = ("critical", "non-critical")
# v3.1 (owner delegation): a §3 line closed by a decision, the delegate verdicts and the seven red-line keys
RESOLVED_BLOCKED_RE = re.compile(MARK_PREFIX + r"(AUTO-DECIDED-[A-Z]+|OWNER-DECIDED) \(BLOCKED\):")
DELEGATE_VERDICTS = ("APPROVE", "ESCALATE", "ESCALATE_TO_OWNER", "REJECT")
RED_LINE_KEYS = ("push_force_history", "sharwa_db", "regression_bypass", "test_removed_or_skipped", "baseline_lowered",
                 "live_calls", "protected_paths")
DELEGATE_TAGS = {"AUTO-OPUS": "OPUS", "AUTO-FABLE": "FABLE", "AUTO-SONNET": "SONNET"}   # v4: AUTO-SONNET (autonomous only)
# v4 (autonomous): the three verdicts of a delegate; ESCALATE stays a level-1 hand-off to level 2 (never to the owner)
AUTONOMOUS_VERDICTS = ("APPROVE", "DIRECT", "DENY")
# v3.2: any decided line of section 3 (with or without a "(BLOCKED)" / "(STOP-POINT)" qualifier)
RESOLVED_S3_RE = re.compile(MARK_PREFIX + r"(AUTO-DECIDED-[A-Z]+|OWNER-DECIDED)(?: \((?:BLOCKED|STOP-POINT)\))?[\s*`_]*:")
# v3.2: a STOP-POINT that is a migration stop point is never closed by a delegate (P-5 or a migration word on its line)
STOP_MIGRATION_RE = re.compile(r"migrat|هجر|sqlmigrate|migrate_schemas", re.I)
DECIDED_LINE_RE = re.compile(MARK_PREFIX + r"(AUTO-DECIDED-[A-Z]+|OWNER-DECIDED)(?![A-Za-z0-9-])")
OWNER_KINDS_BY_SECTION = {3: ("BLOCKED", "STOP-POINT", "OWNER-DECISION"), 4: ("OWNER-DECISION",)}
# v4: the decision format of IMPLEMENTER_PLAYBOOK.md §5 (field word, then up to 30 characters, then a colon and a value)
DECISION_FIELD_RES = tuple((name, re.compile(MARK_PREFIX + r"[*_`]*" + word + r"[^:：\n]{0,30}[:：][\s*_`]*(.*)$"))
                           for name, word in (("ما وجدته", "ما وجدته"), ("الخيارات", "الخيارات"), ("الموصى به", "الموصى به"),
                                              ("الأثر", "الأثر"), ("الملفات", "الملفات"), ("حساس", r"حساس(?!ة)")))
# v4-fix2: only at the start of a line (after spaces, > - * _ or "1." / "1)"); group 1 = an opening backtick that wraps the
# marker (its text then ends at the closing backtick: what follows is a comment), group 2 = id, group 3 = text
DEFERRED_RE = re.compile(r"^[\s>*_\-]*(?:[0-9]+[.)][\s>*_\-]*)?(`?)[\s*_]*DEFERRED-OWNER(?![A-Za-z0-9-])[\s*`_]*:?[\s*`_]*"
                         r"([A-Z]+-[0-9]+(?:\.[0-9]+)?)?[\s*`_]*[—–:-]?\s*(.*)$")


def deferred_text(m) -> str:
    """v4-fix2: the text of a DEFERRED_RE match, without the closing backtick of a wrapped marker and without the
    trailing ` / * of the markdown around it."""
    text = m.group(3) or ""
    if m.group(1) and "`" in text:
        text = text.split("`", 1)[0]
    return text.strip().rstrip("`*").strip()
FACT_RE = re.compile(MARK_PREFIX + r"FACT[\s*`_]*:\s*\S")
AUTO_RULE_CLOSED_RE = re.compile(MARK_PREFIX + r"AUTO-RULE \((?:DENIED|MIGRATION-REJECTED|GATE-FAILED)\)")


class ToolError(Exception):
    pass


# v4-fix2: the one check of a repo-relative path (verdict-check scope_added, apply-decision «النطاق المضاف:», gate 5)
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


def valid_repo_path(p) -> bool:
    """A non-empty repo-relative path: not absolute (no leading '/', no drive letter, no '\\' anywhere), no control
    character, and no segment (split on '/') equal to '..' or '.'. Brackets and dots inside a segment are allowed, so
    Next.js routes such as `[...path]/route.ts`, `[[...slug]]/page.tsx` and `(shell)/x.tsx` pass."""
    if not isinstance(p, str) or not p.strip():
        return False
    p = p.strip()
    if p.startswith("/") or "\\" in p or _DRIVE_RE.match(p) or _CTRL_RE.search(p):
        return False
    return not any(seg in ("..", ".") for seg in p.split("/"))


# ── small helpers ────────────────────────────────────────────────────────────────────────────────────────
def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def now_text() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def parse_iso(s: str) -> dt.datetime:
    d = dt.datetime.fromisoformat(s)
    if d.tzinfo is None:
        d = d.astimezone()
    return d


def atomic_write_bytes(path: str, data: bytes) -> None:
    folder = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=os.path.basename(path), dir=folder)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if os.path.exists(path):
            try:
                shutil.copymode(path, tmp)
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class Locked:
    """flock on <path>.lock around a read-modify-write of a JSON file owned by the loop."""

    def __init__(self, path: str):
        self.lock_path = path + ".lock"
        self.fh = None

    def __enter__(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.lock_path)) or ".", exist_ok=True)
        self.fh = open(self.lock_path, "a+")
        fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        self.fh.close()


def load_json(path: str, default):
    try:
        with open(path, "rb") as fh:
            return json.loads(fh.read().decode("utf-8"))
    except FileNotFoundError:
        return default
    except ValueError as exc:
        raise ToolError(f"{path}: invalid JSON: {exc}")


def dump_json(obj) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


# ── HANDOFF.md document ──────────────────────────────────────────────────────────────────────────────────
class Doc:
    def __init__(self, path: str):
        self.path = path
        with open(path, "rb") as fh:
            raw = fh.read()
        self.text = raw.decode("utf-8")
        self.eol = "\r\n" if "\r\n" in self.text else "\n"
        self.lines = self.text.replace("\r\n", "\n").split("\n")
        if self.lines and self.lines[-1] == "":
            self.lines.pop()
            self.trailing_newline = True
        else:
            self.trailing_newline = True  # always end with a newline on write

    def write(self) -> None:
        body = self.eol.join(self.lines) + (self.eol if self.trailing_newline else "")
        atomic_write_bytes(self.path, body.encode("utf-8"))

    # sections: "## N." headings; 0 = header (before the first section)
    def section_bounds(self, n: int):
        start = None
        end = len(self.lines)
        if n == 0:
            start = 0
            for i, ln in enumerate(self.lines):
                if SECTION_RE.match(ln):
                    end = i
                    break
            return start, end
        for i, ln in enumerate(self.lines):
            m = SECTION_RE.match(ln)
            if m and start is None and int(m.group(1)) == n:
                start = i + 1
            elif m and start is not None:
                end = i
                break
        if start is None:
            return None, None
        return start, end

    def section(self, n: int):
        s, e = self.section_bounds(n)
        return [] if s is None else self.lines[s:e]

    def header_lines(self):
        s, e = self.section_bounds(0)
        return self.lines[s:e]

    def status_lines(self):
        out = []
        for i, ln in enumerate(self.lines):
            m = STATUS_RE.match(ln)
            if m:
                out.append((i, m.group(1)))
        return out

    def read(self) -> dict:
        sl = self.status_lines()
        status = sl[0][1] if len(sl) == 1 else ""
        first = self.lines[0] if self.lines else ""
        spec = SPEC_RE.match(first)
        task_no = TASK_NO_RE.search(first)
        header = "\n".join(self.header_lines())
        rnd = ROUND_RE.search(header)
        br = BRANCH_RE.search(header)
        base = BASE_RE.search(header)
        # v3.2 fix: both tags from the «الوسمان:» line; without that line the -before tag falls back to the whole header
        # (the old reading, which next-status needs), the -after tag does not (the last one of the header was often the
        # previous task's, from a quoted «المهمة N قُبلت» line)
        tags_line = next((ln for ln in self.header_lines() if TAGS_LINE_RE.match(ln)), None)
        if tags_line is not None:
            tags = {}
            for name, kind in TAG_RE.findall(tags_line):
                tags.setdefault(kind, name)
        else:
            before_all = [name for name, kind in TAG_RE.findall(header) if kind == "before"]
            tags = {"before": before_all[-1]} if before_all else {}
        mig = {"mode": "none", "items": [], "line": ""}
        for ln in self.lines:
            m = MIGRATION_RE.match(ln)
            if m:
                mig = {"mode": m.group(1).lower(), "items": sorted({f"{a}/{n}" for a, n in MIG_ITEM_RE.findall(m.group(2))}),
                       "line": ln.strip()}
                break
        return {
            "status": status,
            "status_count": len(sl),
            "status_ok": len(sl) == 1 and status in STATUSES,
            "task_key": first,
            "task_id": f"{spec.group(1)}#{int(task_no.group(1))}" if spec and task_no else first.strip(),
            "task_no": int(task_no.group(1)) if task_no else None,
            "task_slug": f"task{task_no.group(1)}" if task_no else "task",
            "spec": spec.group(1) if spec else "",
            "round": int(rnd.group(1)) if rnd else None,
            "branch": br.group(1) if br else "",
            "base": base.group(1) if base else "",
            "before_tag": tags.get("before", ""),
            "after_tag": tags.get("after", ""),
            "migration_mode": mig["mode"],
            "migration_items": mig["items"],
            "migration_line": mig["line"],
            "header_no_migration": ("بلا هجرة" in header) or ("بدون هجرة" in header),
            "eol": "CRLF" if self.eol == "\r\n" else "LF",
            "lines": len(self.lines),
        }

    def markers(self, n: int) -> dict:
        s, e = self.section_bounds(n)
        found = []
        if s is not None:
            for i in range(s, e):
                m = MARK_RE.match(self.lines[i])
                if not m:
                    continue
                kind, rest = m.group(1), m.group(2)
                idm = ID_RE.match(rest)
                found.append({"kind": kind, "id": idm.group(1) if idm else "", "line": i + 1,
                              "text": self.lines[i].strip()[:600]})
        decisions = [f for f in found if f["kind"] == "OWNER-DECISION"]
        resolved_blocked = s is not None and any(RESOLVED_BLOCKED_RE.match(self.lines[i]) for i in range(s, e))
        resolved_any = s is not None and any(RESOLVED_S3_RE.match(self.lines[i]) for i in range(s, e))
        sps = [f for f in found if f["kind"] == "STOP-POINT"]
        # v4: completeness of every OWNER-DECISION (playbook §5), DEFERRED-OWNER lines, FACT lines, AUTO-RULE closes
        complete = {}
        for d in decisions:
            miss = self.decision_missing(d["line"] - 1, e)
            d["complete"] = not miss
            d["missing"] = miss
            if d["id"]:
                complete[d["id"]] = not miss
        deferred, facts, rule_closed = [], 0, False
        if s is not None:
            for i in range(s, e):
                dm = DEFERRED_RE.match(self.lines[i])
                if dm:
                    deferred.append({"id": dm.group(2) or "", "text": deferred_text(dm)[:300], "line": i + 1})
                if FACT_RE.match(self.lines[i]):
                    facts += 1
                if AUTO_RULE_CLOSED_RE.match(self.lines[i]):
                    rule_closed = True
        return {
            "section": n,
            "present": s is not None,
            "markers": found,
            "blocked": any(f["kind"] == "BLOCKED" for f in found),
            "stop_point": any(f["kind"] == "STOP-POINT" for f in found),
            "stop_point_ids": [f["id"] for f in found if f["kind"] == "STOP-POINT"],
            "owner_decision": bool(decisions),
            "decision_ids": [d["id"] for d in decisions if d["id"]],
            "decisions": decisions,
            "decision_without_id": any(not d["id"] for d in decisions),
            "resolved_blocked": resolved_blocked,
            # v3.2
            "resolved_section3": resolved_any,
            "stop_point_migration": any(stop_point_is_migration(f["id"], f["text"]) for f in sps),
            "stop_point_without_id": any(not f["id"] for f in sps),
            # v4
            "decision_complete": complete,
            "decisions_incomplete": [d["id"] or f"line {d['line']}" for d in decisions if not d["complete"]],
            "deferred_owner": deferred,
            "facts": facts,
            "resolved_rule": rule_closed,
            "p5": handoff_p5_approvals(self) if n == 3 else None,
        }

    def decision_missing(self, i: int, end: int) -> list:
        """v4: the fields of the playbook §5 format missing under the OWNER-DECISION marker at line index i (up to the
        next marker or heading): the question on the marker line, then ما وجدته / الخيارات / الموصى به / الأثر /
        الملفات المعنية / حساس (نعم|لا), each with a non-empty value."""
        m = MARK_RE.match(self.lines[i])
        rest = m.group(2) if m else ""
        idm = ID_RE.match(rest)
        q = rest[idm.end():] if idm else rest
        q = re.sub(r"^[\s:：`*_—–-]+", "", q).strip(" *_`")
        miss = [] if len(q) >= 3 else ["السؤال"]
        block = []
        for j in range(i + 1, end):
            ln = self.lines[j]
            if ln.startswith("#") or MARK_RE.match(ln):
                break
            block.append(ln)
        for name, rx in DECISION_FIELD_RES:
            val = next((fm.group(1) for ln in block for fm in [rx.match(ln)] if fm), None)
            val = (val or "").strip(" *_`")
            if name == "حساس":
                if not re.match(r"^(نعم|لا)(?![\w])", val):
                    miss.append(name)
            elif len(val) < 2:
                miss.append(name)
        return miss

    def decision_scope(self, dec_id: str, n: int, marker: str = "") -> str:
        """v3.2 fix: the text the loop CLASSIFIES (budget / critical / never patterns) — the open decision alone: from its
        marker line to the next marker or heading. Skipped: quoted lines (">"), decided lines (AUTO-DECIDED-* /
        OWNER-DECIDED) and what follows them up to the next marker or heading, and the subsection «### القرارات المطبَّقة».
        Target: OWNER-DECISION: <id>; else STOP-POINT: <id>; else (a generated id) the first open BLOCKED or id-less
        STOP-POINT of the section, as --marker says. The text handed to the delegate is unchanged (decision_text)."""
        s, e = self.section_bounds(n)
        if s is None:
            return ""
        marks = []
        for i in range(s, e):
            m = MARK_RE.match(self.lines[i])
            if m:
                idm = ID_RE.match(m.group(2))
                marks.append((i, m.group(1), idm.group(1) if idm else ""))
        target = next((i for i, k, mid in marks if k == "OWNER-DECISION" and mid == dec_id), None)
        if target is None:
            target = next((i for i, k, mid in marks if k == "STOP-POINT" and mid == dec_id), None)
        if target is None and n == 3:
            kinds = ("STOP-POINT",) if marker == "STOP-POINT" else ("BLOCKED",)
            target = next((i for i, k, mid in marks if k in kinds and (k == "BLOCKED" or not mid)), None)
        if target is None:
            return ""
        buf = [self.lines[target]]
        skipping = False
        for j in range(target + 1, e):
            ln = self.lines[j]
            if ln.startswith("#") or MARK_RE.match(ln):
                break
            if DECIDED_LINE_RE.match(ln):
                skipping = True
            if skipping or ln.lstrip().startswith(">"):
                continue
            buf.append(ln)
        return "\n".join(buf).strip()

    def decision_text(self, dec_id: str, n: int = 4) -> str:
        """The marker line plus the following lines up to the next blank-then-heading or next marker.
        v3.1: section 3 (a BLOCKED report) ⇒ the whole section, at most 250 lines."""
        s, e = self.section_bounds(n)
        if s is None:
            return ""
        if n == 3:
            return "\n".join(self.lines[s:e][:250]).strip()
        for i in range(s, e):
            m = MARK_RE.match(self.lines[i])
            if m and m.group(1) == "OWNER-DECISION":
                idm = ID_RE.match(m.group(2))
                if idm and idm.group(1) == dec_id:
                    buf = [self.lines[i]]
                    for j in range(i + 1, e):
                        ln = self.lines[j]
                        if ln.startswith("#") or MARK_RE.match(ln):
                            break
                        buf.append(ln)
                    return "\n".join(buf).strip()
        return ""


def stop_point_is_migration(sp_id: str, line: str) -> bool:
    return sp_id == "P-5" or bool(STOP_MIGRATION_RE.search(line or ""))


# ── git ──────────────────────────────────────────────────────────────────────────────────────────────────
def run_git(args, repo: str, git: str, timeout: int):
    try:
        p = subprocess.run([git, "--no-optional-locks", *args], cwd=repo, capture_output=True, timeout=timeout)
    except FileNotFoundError:
        raise ToolError(f"git binary not found: {git}")
    except subprocess.TimeoutExpired:
        raise ToolError(f"git timed out after {timeout}s: {git} {' '.join(args)}")
    out = p.stdout.decode("utf-8", "replace").replace("\r", "")
    err = p.stderr.decode("utf-8", "replace").replace("\r", "")
    return p.returncode, out, err


def git_ok(args, repo, git, timeout):
    rc, out, err = run_git(args, repo, git, timeout)
    if rc != 0:
        raise ToolError(f"git {' '.join(args)} failed (exit {rc}): {err.strip()[:300]}")
    return out


def tag_exists(tag: str, repo, git, timeout) -> bool:
    rc, out, _ = run_git(["rev-parse", "--verify", "--quiet", f"refs/tags/{tag}"], repo, git, timeout)
    return rc == 0 and bool(out.strip())


def cmd_next_status(a) -> dict:
    doc = Doc(a.handoff)
    info = doc.read()
    before, base = info["before_tag"], info["base"]
    if not before:
        raise ToolError("HANDOFF.md header names no -before tag (الوسمان)")
    if not base:
        raise ToolError("HANDOFF.md header has no base line (القاعدة)")
    exists = tag_exists(before, a.repo, a.git, a.timeout)
    since_before = int(git_ok(["rev-list", "--count", f"{before}..HEAD"], a.repo, a.git, a.timeout).strip() or "0") if exists else 0
    since_base = int(git_ok(["rev-list", "--count", f"{base}..HEAD"], a.repo, a.git, a.timeout).strip() or "0")
    status = "READY_FOR_REVIEW" if (exists and since_before > 0 and since_base > 0) else "READY_FOR_CODE"
    return {"status": status, "before_tag": before, "before_tag_exists": exists,
            "commits_since_before": since_before, "base": base, "commits_since_base": since_base}


# ── apply-decision / archive-log ─────────────────────────────────────────────────────────────────────────
def decision_key(spec: str, dec_id: str) -> str:
    return f"{spec}:{dec_id}"


def decisions_has(log_path: str, spec: str, dec_id: str) -> bool:
    key = decision_key(spec, dec_id)
    try:
        with open(log_path, "rb") as fh:
            for raw in fh:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    if json.loads(raw.decode("utf-8")).get("key") == key:
                        return True
                except ValueError:
                    continue
    except FileNotFoundError:
        return False
    return False


def cmd_decision_exists(a) -> dict:
    spec = a.spec or Doc(a.handoff).read()["spec"]
    return {"exists": decisions_has(a.decisions_log, spec, a.id), "key": decision_key(spec, a.id)}


def table_rows_range(lines, s, e):
    """(first data row index, last data row index + 1) of the first markdown table in lines[s:e]."""
    i = s
    while i < e and not lines[i].lstrip().startswith("|"):
        i += 1
    if i >= e:
        return None, None
    # header + separator
    j = i + 1
    if j < e and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[j]):
        j += 1
    k = j
    while k < e and lines[k].lstrip().startswith("|"):
        k += 1
    return j, k


def cmd_apply_decision(a) -> dict:
    if getattr(a, "by", "auto") == "owner":
        return apply_owner_decision(a)
    if getattr(a, "by", "auto") in DELEGATE_TAGS:
        return apply_delegated_decision(a)
    if not a.model_tag or not a.verdict_json or not a.next_status_json:
        raise ToolError("--model-tag, --verdict-json and --next-status-json are required (or --by owner)")
    doc = Doc(a.handoff)
    info = doc.read()
    spec = info["spec"]
    if not spec:
        raise ToolError("HANDOFF.md first line names no spec")
    if not info["status_ok"]:
        raise ToolError("HANDOFF.md STATUS line is not unique/valid; refusing to write")
    verdict = load_json(a.verdict_json, None)
    nxt = load_json(a.next_status_json, None)
    if not isinstance(verdict, dict) or not isinstance(nxt, dict):
        raise ToolError("verdict/next-status JSON missing")
    if nxt.get("status") not in STATUSES:
        raise ToolError("next-status JSON has no valid status")
    if verdict.get("verdict") != "APPROVE":
        raise ToolError("only APPROVE verdicts are applied")
    if verdict.get("id") != a.id:
        raise ToolError("verdict id does not match --id")
    if decisions_has(a.decisions_log, spec, a.id):
        raise ToolError(f"decision {decision_key(spec, a.id)} already recorded")
    model_tag = a.model_tag.upper()
    if model_tag not in ("OPUS", "FABLE"):
        raise ToolError("--model-tag must be OPUS or FABLE")
    s, e = doc.section_bounds(4)
    if s is None:
        raise ToolError("HANDOFF.md has no section 4")
    target = None
    for i in range(s, e):
        m = MARK_RE.match(doc.lines[i])
        if m and m.group(1) == "OWNER-DECISION":
            idm = ID_RE.match(m.group(2))
            if idm and idm.group(1) == a.id:
                target = i
                break
    if target is None:
        raise ToolError(f"OWNER-DECISION: {a.id} not found in section 4")
    ev = verdict.get("evidence") or []
    ev_text = " · ".join(f"`{x.get('file', '')}`{(':' + str(x.get('loc'))) if x.get('loc') else ''}" for x in ev if isinstance(x, dict))
    cons = verdict.get("constraints") or []
    cons_text = " · ".join(str(c) for c in cons) if cons else "—"
    stamp = now_text()
    new_line = doc.lines[target].replace("OWNER-DECISION", f"AUTO-DECIDED-{model_tag}", 1)
    block = [
        new_line,
        "",
        f"> **AUTO-DECIDED-{model_tag}: {a.id}** — قرار تلقائي ({a.model_name or model_tag.lower()}، التشغيل `{a.run_id}`، {stamp}). "
        f"يُعامل كقرار المالك لهذا المعرّف ولا يُعاد طرحه.",
        f"> **القرار:** {verdict.get('decision_ar', '').strip()}",
        f"> **المبرر:** {verdict.get('rationale_ar', '').strip()}",
        f"> **الأدلة:** {ev_text or '—'}",
        f"> **القيود:** {cons_text}",
        f"> **الحالة التالية:** `{nxt['status']}` — before_tag_exists={str(nxt.get('before_tag_exists')).lower()} · "
        f"commits_since_before={nxt.get('commits_since_before')} · commits_since_base={nxt.get('commits_since_base')}",
    ]
    mem = (verdict.get("memory_line_ar") or "").strip()
    if mem:
        block.append(f"> **اقتراح ذاكرة** (يضيفه المراجع إلى `.claude/MEMORY.md` عند القبول إن رآه جديراً): {mem}")
    doc.lines[target:target + 1] = block
    # §5 row
    s5, e5 = doc.section_bounds(5)
    if s5 is None:
        raise ToolError("HANDOFF.md has no section 5")
    j, k = table_rows_range(doc.lines, s5, e5)
    row = (f"| {stamp} | Loop | قرار تلقائي `{a.id}` ({model_tag}) ⇒ `{nxt['status']}` | التشغيل `{a.run_id}` · "
           f"before_tag_exists={str(nxt.get('before_tag_exists')).lower()} · since_before={nxt.get('commits_since_before')} · "
           f"since_base={nxt.get('commits_since_base')} · {verdict.get('decision_ar', '').strip()[:160]} |")
    if k is None:
        doc.lines[e5:e5] = ["", "| الوقت | من | الانتقال | ملاحظة |", "|---|---|---|---|", row]
    else:
        doc.lines.insert(k, row)
    # STATUS and آخر تحديث
    idx, _ = doc.status_lines()[0]
    doc.lines[idx] = f"STATUS: {nxt['status']}"
    for i, ln in enumerate(doc.header_lines()):
        if ln.startswith("آخر تحديث"):
            doc.lines[i] = f"آخر تحديث: {stamp} بواسطة Loop (قرار تلقائي `{a.id}`، التشغيل `{a.run_id}`)"
            break
    record = {
        "ts": now_iso(), "run_id": a.run_id, "spec": spec, "id": a.id, "key": decision_key(spec, a.id),
        "model": a.model_name or model_tag.lower(), "model_tag": model_tag, "class": verdict.get("class"),
        "verdict": "APPROVE", "decision_ar": verdict.get("decision_ar"), "rationale_ar": verdict.get("rationale_ar"),
        "evidence": ev, "constraints": cons, "memory_line_ar": mem or None, "next_status": nxt["status"],
        "before_tag_exists": nxt.get("before_tag_exists"), "commits_since_before": nxt.get("commits_since_before"),
        "commits_since_base": nxt.get("commits_since_base"), "task_key": info["task_key"],
    }
    # write log first (append), then the document; a crash between the two leaves a recorded-but-unapplied
    # decision, which the loop treats as "already decided" and stops for the owner — never the reverse.
    os.makedirs(os.path.dirname(os.path.abspath(a.decisions_log)) or ".", exist_ok=True)
    with open(a.decisions_log, "ab") as fh:
        fh.write((json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8"))
    doc.write()
    return {"applied": True, "key": record["key"], "status": nxt["status"], "line": target + 1}


DECISION_ID_RE = re.compile(r"^[A-Z]+-[0-9]+(?:\.[0-9]+)?$")


# ── v3.1: owner delegation (AUTO-OPUS level 1 / AUTO-FABLE level 2) ─────────────────────────────────────────
def open_markers(doc: Doc, sections=(3, 4), kinds=("BLOCKED", "OWNER-DECISION")) -> list:
    """Open markers (default BLOCKED / OWNER-DECISION) of the given sections: [(section, line index, kind, id)]."""
    out = []
    for sec in sections:
        s, e = doc.section_bounds(sec)
        if s is None:
            continue
        for i in range(s, e):
            m = MARK_RE.match(doc.lines[i])
            if m and m.group(1) in kinds:
                idm = ID_RE.match(m.group(2))
                out.append((sec, i, m.group(1), idm.group(1) if idm else ""))
    return out


def read_records(log_path: str) -> list:
    rows = []
    try:
        with open(log_path, "rb") as fh:
            for raw in fh:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    d = json.loads(raw.decode("utf-8"))
                except ValueError:
                    continue
                if isinstance(d, dict):
                    rows.append(d)
    except FileNotFoundError:
        pass
    return rows


def append_record(log_path: str, record: dict) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(log_path)) or ".", exist_ok=True)
    with open(log_path, "ab") as fh:
        fh.write((json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8"))


def insert_log_row(doc: Doc, row: str) -> None:
    s5, e5 = doc.section_bounds(5)
    if s5 is None:
        raise ToolError("HANDOFF.md has no section 5")
    j, k = table_rows_range(doc.lines, s5, e5)
    if k is None:
        doc.lines[e5:e5] = ["", "| الوقت | من | الانتقال | ملاحظة |", "|---|---|---|---|", row]
    else:
        doc.lines.insert(k, row)


def set_last_update(doc: Doc, text: str) -> None:
    for i, ln in enumerate(doc.header_lines()):
        if ln.startswith("آخر تحديث"):
            doc.lines[i] = text
            break


def cmd_gen_id(a) -> dict:
    """First unused <PREFIX>-<task>.<k> of this spec (decisions.jsonl and HANDOFF.md). Writes nothing."""
    if not re.match(r"^[A-Z]+$", a.id_prefix or ""):
        raise ToolError("--id-prefix must be capital letters")
    doc = Doc(a.handoff)
    info = doc.read()
    if not info["spec"] or info["task_no"] is None:
        raise ToolError("HANDOFF.md first line names no spec or task number")
    used = {r.get("id") for r in read_records(a.decisions_log) if r.get("spec") == info["spec"]}
    text = "\n".join(doc.lines)
    k = 1
    while True:
        cand = f"{a.id_prefix}-{info['task_no']}.{k}"
        if cand not in used and not re.search(re.escape(cand) + r"(?![0-9])", text):
            return {"id": cand, "spec": info["spec"]}
        k += 1


def cmd_decision_count(a) -> dict:
    """Automatic decisions of this task after the owner's last decision on the same task (survives restarts)."""
    if not a.auto_since_owner:
        raise ToolError("only --auto-since-owner is supported")
    count = 0
    last_owner = None
    for r in read_records(a.decisions_log):
        if not same_task(r.get("task_key"), a.task_key):   # v4-fix4 §3: by task_id
            continue
        by = str(r.get("by") or "")
        if by == "owner":
            count = 0
            last_owner = r.get("ts")
            continue
        if by.startswith(("AUTO-OPUS", "AUTO-FABLE", "AUTO-SONNET")) or (not by and r.get("model_tag") in ("OPUS", "FABLE")):
            count += 1
        elif by == "AUTO-RULE" and r.get("verdict") == "DENIED":      # v4: an automatic denial is an automatic decision
            count += 1
    return {"count": count, "task_key": a.task_key, "last_owner_ts": last_owner}


def cmd_budget_used(a) -> dict:
    """v3.2: live calls already approved for this task by the delegate (AUTO-FABLE records of decisions.jsonl)."""
    used = 0
    n = 0
    for r in read_records(a.decisions_log):
        if not same_task(r.get("task_key"), a.task_key):   # v4-fix4 §3: by task_id
            continue
        if r.get("by") != "AUTO-FABLE" and not (r.get("autonomous") and r.get("budget") is True):
            continue
        v = r.get("live_calls_approved")
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            used += v
            n += 1
    out = {"used": used, "decisions": n, "task_key": a.task_key}
    cap = getattr(a, "cap", 0) or 0
    if cap > 0:
        out.update({"cap": cap, "available": max(cap - used, 0)})
    return out


def count_in(n: int, text: str) -> bool:
    return bool(re.search(r"(?<![0-9])" + str(n) + r"(?![0-9])", text or ""))


def budget_problem(data: dict, available: int) -> str:
    """'' when a budget APPROVE is applicable: an integer count ≥ 0; a count > 0 must be ≤ available and written in
    decision_ar and in a constraint (0 = no new budget: none of these checks), every red line false. Otherwise the reason (the loop sends it to the owner)."""
    n = data.get("live_calls_approved")
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        return f"budget verdict without an integer live_calls_approved >= 0 (got {n!r})"
    if n == 0:
        return ""          # no new live call: nothing to check against the cap or the text, not counted (budget=false)
    if n > available:
        return f"budget {n} exceeds the available {available}"
    if not count_in(n, str(data.get("decision_ar") or "")):
        return f"the approved count {n} is not written in decision_ar"
    cons = data.get("constraints") or []
    if not isinstance(cons, list) or not any(count_in(n, str(c)) for c in cons):
        return f"the approved count {n} is not written in any constraint"
    rl = data.get("red_lines")
    if not isinstance(rl, dict) or any(rl.get(k) is not False for k in RED_LINE_KEYS):
        return "red_lines must carry the seven keys, all false"
    return ""


def apply_delegated_decision(a) -> dict:
    """A delegated decision (--by AUTO-OPUS|AUTO-FABLE). Everything is computed in memory and checked before any
    write; then HANDOFF.md is replaced atomically and only then the decisions.jsonl line is appended."""
    by = a.by
    tag = DELEGATE_TAGS[by]
    sec = a.section or 4
    auto = bool(getattr(a, "autonomous", False))      # v4: the tag names the model; APPROVE | DIRECT | DENY
    if sec not in (3, 4):
        raise ToolError("--section must be 3 or 4")
    if a.level not in (1, 2):
        raise ToolError("--level must be 1 or 2 with --by AUTO-OPUS|AUTO-FABLE")
    if not auto and tag == "SONNET":
        raise ToolError("AUTO-SONNET is an autonomous-mode tag (--autonomous)")
    if not auto and (a.level == 1) != (tag == "OPUS"):
        raise ToolError("level 1 is AUTO-OPUS, level 2 is AUTO-FABLE")
    if (a.model_tag or tag).upper() != tag:
        raise ToolError("--model-tag does not match --by")
    if not DECISION_ID_RE.match(a.id or ""):
        raise ToolError("--id must look like <LETTERS>-<N>[.<M>]")
    if not a.verdict_json:
        raise ToolError("--verdict-json is required")
    doc = Doc(a.handoff)
    before_bytes = open(a.handoff, "rb").read()
    info = doc.read()
    spec = info["spec"]
    if not spec:
        raise ToolError("HANDOFF.md first line names no spec")
    if not info["status_ok"]:
        raise ToolError("HANDOFF.md STATUS line is not unique/valid; refusing to write")
    verdict = load_json(a.verdict_json, None)
    if not isinstance(verdict, dict):
        raise ToolError("verdict JSON missing")
    vword = verdict.get("verdict")
    if auto:
        if vword not in AUTONOMOUS_VERDICTS:
            raise ToolError("autonomous: only APPROVE, DIRECT or DENY verdicts are applied")
    elif vword != "APPROVE":
        raise ToolError("only APPROVE verdicts are applied")
    if verdict.get("id") != a.id:
        raise ToolError("verdict id does not match --id")
    rl = verdict.get("red_lines")
    denied = vword == "DENY"
    if not denied and (not isinstance(rl, dict) or any(rl.get(k) is not False for k in RED_LINE_KEYS)):
        raise ToolError("red_lines must carry the seven keys, all false")
    if decisions_has(a.decisions_log, spec, a.id):
        raise ToolError(f"decision {decision_key(spec, a.id)} already recorded")
    # v3.2: a live-call budget is decided by AUTO-FABLE alone, within the task's cap; no other decision approves calls
    budget = bool(getattr(a, "budget", False))
    lca = verdict.get("live_calls_approved", 0)
    lca_ok = isinstance(lca, int) and not isinstance(lca, bool)
    cap = getattr(a, "live_call_cap", 0) or 0
    used_before = getattr(a, "budget_used_before", -1)
    if budget and denied:
        budget = False      # v4: a denied budget approves nothing
        lca = 0
    if budget:
        if by != "AUTO-FABLE" and not (auto and a.level == 2):
            raise ToolError("a live-call budget is decided by AUTO-FABLE only")
        if cap <= 0 or used_before is None or used_before < 0:
            raise ToolError("--budget needs --live-call-cap > 0 and --budget-used-before >= 0")
        used_now = cmd_budget_used(argparse.Namespace(task_key=info["task_key"], decisions_log=a.decisions_log, cap=0))["used"]
        if used_now != used_before:
            raise ToolError(f"--budget-used-before {used_before} differs from decisions.jsonl ({used_now}); nothing written")
        err = budget_problem(verdict, cap - used_before)
        if err:
            raise ToolError(err)
        if lca == 0:
            budget = False    # v3.2 fix: a budget verdict that approves no new call is recorded as budget=false
    elif lca not in (0, None) and not denied:
        raise ToolError("live_calls_approved is set but this is not a budget decision (--budget)")
    stop_mode = getattr(a, "marker", "") == "STOP-POINT"
    if stop_mode and sec != 3:
        raise ToolError("--marker STOP-POINT is a section-3 decision")
    nxt = load_json(a.next_status_json, None) if a.next_status_json else None
    if nxt is not None and (not isinstance(nxt, dict) or nxt.get("status") not in STATUSES):
        raise ToolError("next-status JSON has no valid status")
    set_base = a.set_base or ""
    if set_base:
        if not re.match(r"^[0-9a-fA-F]{7,40}$", set_base):
            raise ToolError("--set-base must be a commit sha")
        head = git_ok(["rev-parse", "HEAD"], a.repo, a.git, a.timeout).strip()
        if not head.lower().startswith(set_base.lower()):
            raise ToolError(f"--set-base {set_base} is not the current HEAD {head[:12]}")
    stamp = now_text()
    marks = open_markers(doc)
    had_blocked = sec == 3 and any(s_ == 3 and k == "BLOCKED" for s_, i, k, mid in marks)
    closed = []
    # the target line: OWNER-DECISION: <id> in the section, or (section 3, generated id) the BLOCKED lines
    target = next((i for s_, i, k, mid in marks if s_ == sec and k == "OWNER-DECISION" and mid == a.id), None)
    sp_open = [(i, mid) for s_, i, k, mid in open_markers(doc, (3,), ("STOP-POINT",))]
    sp_target = None
    if stop_mode:
        # v3.2: a non-migration STOP-POINT of section 3 (with its companion OWNER-DECISION lines)
        for i, mid in sp_open:
            if stop_point_is_migration(mid, doc.lines[i]):
                raise ToolError(f"a migration STOP-POINT ({mid or 'no id'}, line {i + 1}) is open in section 3: never closed by a delegate")
        if any(s_ == 3 and k == "BLOCKED" for s_, i, k, mid in marks):
            raise ToolError("BLOCKED and STOP-POINT are both open in section 3: owner needed")
        if not sp_open:
            raise ToolError("--marker STOP-POINT but no STOP-POINT is open in section 3")
        if target is None:
            if any(s_ == 3 and k == "OWNER-DECISION" for s_, i, k, mid in marks):
                raise ToolError(f"OWNER-DECISION: {a.id} not found in section 3 (other ids are open there)")
            sp_target = next((i for i, mid in sp_open if mid == a.id), None)
            if sp_target is None and a.id.startswith("SP-"):
                sp_target = next((i for i, mid in sp_open if not mid), None)
            if sp_target is None:
                raise ToolError(f"no open STOP-POINT: {a.id} in section 3")
    elif target is None and sec == 3:
        if any(s_ == 3 and k == "OWNER-DECISION" for s_, i, k, mid in marks):
            raise ToolError(f"OWNER-DECISION: {a.id} not found in section 3 (other ids are open there)")
        if not any(s_ == 3 and k == "BLOCKED" for s_, i, k, mid in marks):
            raise ToolError(f"no open BLOCKED or OWNER-DECISION: {a.id} in section 3")
    elif target is None:
        raise ToolError(f"OWNER-DECISION: {a.id} not found in section {sec}")
    ev = verdict.get("evidence") or []
    ev_text = " · ".join(f"`{x.get('file', '')}`{(':' + str(x.get('loc'))) if x.get('loc') else ''}" for x in ev if isinstance(x, dict))
    cons = verdict.get("constraints") or []
    cons_text = " · ".join(str(c) for c in cons) if cons else "—"
    sensitive = verdict.get("sensitive") is True
    esc = f"، صُعِّد من {a.escalated_from}" if a.escalated_from else ""
    lines = doc.lines
    new_status = None   # decided below, after the markers are closed
    block = [
        "",
        f"> **AUTO-DECIDED-{tag}: {a.id}** — قرار مفوَّض بصلاحية المالك (المستوى {a.level}{esc}، {a.model_name or tag.lower()}، "
        f"التشغيل `{a.run_id}`، {stamp}). اعتُمد بتفويض المالك ({by} {a.id})؛ لا يُعاد طرحه، ولا يغني عن مراجعة المالك سطراً بسطر للمناطق الحساسة.",
    ]
    if auto:
        block.append({"APPROVE": f"> **الحكم:** APPROVE {str(verdict.get('option') or '').strip()}".rstrip(),
                      "DIRECT": "> **الحكم:** DIRECT — توجيه المحكّم نفسه أدناه يُنفَّذ حرفياً.",
                      "DENY": "> **الحكم:** DENY — يُرفض الطلب ويكمل المنفّذ بدونه."}[vword])
    block += [
        f"> **القرار:** {str(verdict.get('decision_ar') or '').strip()}",
        f"> **المبرر:** {str(verdict.get('rationale_ar') or '').strip()}",
        f"> **الأدلة:** {ev_text or '—'}",
        f"> **القيود:** {cons_text}",
    ]
    if sensitive:
        block.append("> **حساس:** نعم — ينتظر مراجعة المالك سطراً بسطر (AGENTS.md rule 5).")
    scope_added = [str(x).strip() for x in (verdict.get("scope_added") or []) if str(x).strip()] if auto and not denied else []
    bad_scope = [sp for sp in scope_added if not valid_repo_path(sp)]
    if bad_scope:
        raise ToolError(f"scope_added: not a repo-relative path: {bad_scope!r}")
    for sp in scope_added:
        block.append(f"> **النطاق المضاف:** `{sp}`")
    if set_base:
        block.append(f"> **القاعدة:** `{info['base']}` ⇒ `{set_base}` (set_base، يساوي HEAD).")
    if budget:
        block.append(f"> **النداءات الحية المعتمدة:** {lca} — سقف المهمة {cap}، المعتمد قبله بالتفويض {used_before}، "
                     f"المتاح بعده {cap - used_before - lca}. أي تجاوز أثناء التشغيل ⇒ `BLOCKED`.")
    mem = str(verdict.get("memory_line_ar") or "").strip()
    if mem:
        block.append(f"> **اقتراح ذاكرة** (يضيفه المراجع إلى `.claude/MEMORY.md` عند القبول إن رآه جديراً): {mem}")
    status_line_idx = len(block)          # the «الحالة التالية» line is appended once the status is known
    insert_at = None
    if target is not None:
        lines[target] = lines[target].replace("OWNER-DECISION", f"AUTO-DECIDED-{tag}", 1)
        closed.append({"section": sec, "line": target + 1, "kind": "OWNER-DECISION", "id": a.id})
        insert_at = target + 1

    def close_sp(i, mid):
        word = f"AUTO-DECIDED-{tag} (STOP-POINT)"
        lines[i] = lines[i].replace("STOP-POINT", word if mid else f"{word}: {a.id}", 1)
        closed.append({"section": 3, "line": i + 1, "kind": "STOP-POINT", "id": mid or a.id})

    if stop_mode:
        if sp_target is not None:
            mid = next(m_ for i, m_ in sp_open if i == sp_target)
            close_sp(sp_target, mid)
            insert_at = sp_target + 1
        elif not [x for x in open_markers(doc, (3,)) if x[2] == "OWNER-DECISION"]:
            for i, mid in sp_open:
                close_sp(i, mid)
    elif sec == 3:
        still_open = [x for x in open_markers(doc, (3,)) if x[2] == "OWNER-DECISION"]
        if not still_open:
            for s_, i, k, mid in open_markers(doc, (3,)):
                if k != "BLOCKED":
                    continue
                word = f"AUTO-DECIDED-{tag} (BLOCKED)"
                lines[i] = lines[i].replace("BLOCKED", word if mid else f"{word}: {a.id}", 1)
                closed.append({"section": 3, "line": i + 1, "kind": "BLOCKED", "id": mid or a.id})
                if insert_at is None:
                    insert_at = i + 1
    if insert_at is None:
        raise ToolError("nothing to close")
    others_open = bool(open_markers(doc)) or (stop_mode and bool(open_markers(doc, (3,), ("STOP-POINT",))))
    if others_open and a.hold_status_while_pending:
        new_status = info["status"]
        why = "قرار آخر ما زال مفتوحاً: STATUS لا يتغير"
    elif sec == 3:
        new_status = "READY_FOR_CODE"
        why = f"قرار §3 ({'STOP-POINT' if stop_mode else 'BLOCKED'}) ⇒ READY_FOR_CODE"
    else:
        if nxt is None:
            raise ToolError("--next-status-json is required to close the last section-4 decision")
        new_status = nxt["status"]
        why = (f"next-status: before_tag_exists={str(nxt.get('before_tag_exists')).lower()} · "
               f"commits_since_before={nxt.get('commits_since_before')} · commits_since_base={nxt.get('commits_since_base')}")
    block.insert(status_line_idx, f"> **الحالة التالية:** `{new_status}` — {why}")
    lines[insert_at:insert_at] = block
    insert_log_row(doc, f"| {stamp} | {by} | قرار مفوَّض `{a.id}` (§{sec}، المستوى {a.level}{esc}) ⇒ `{new_status}` | التشغيل `{a.run_id}` · "
                        f"{str(verdict.get('decision_ar') or '').strip()[:160].replace('|', chr(92) + '|')} |")
    idx, _ = doc.status_lines()[0]
    lines[idx] = f"STATUS: {new_status}"
    if set_base:
        for i, ln in enumerate(doc.header_lines()):
            m = BASE_RE.search(ln)
            if m:
                lines[i] = ln[:m.start(1)] + set_base + ln[m.end(1):]
                break
    set_last_update(doc, f"آخر تحديث: {stamp} بواسطة Loop (قرار مفوَّض `{a.id}`، {by}، التشغيل `{a.run_id}`)")
    # post-conditions, checked on the new text before anything is written
    after = Doc.__new__(Doc)
    after.path, after.eol, after.lines, after.trailing_newline = doc.path, doc.eol, list(lines), True
    problems = []
    if any(mid == a.id for _, _, _, mid in open_markers(after, (3, 4))):
        problems.append(f"{a.id} is still open in HANDOFF.md")
    if sec == 3 and not [x for x in open_markers(after, (3,)) if x[2] == "OWNER-DECISION"] and \
            [x for x in open_markers(after, (3,)) if x[2] == "BLOCKED"]:
        problems.append("a BLOCKED line is still open in section 3")
    if stop_mode:
        left = open_markers(after, (3,), ("STOP-POINT",))
        if sp_target is not None and any(i == sp_target for _, i, _, _ in left):
            problems.append(f"STOP-POINT {a.id} is still open in section 3")
        if not [x for x in open_markers(after, (3,)) if x[2] == "OWNER-DECISION"] and left and sp_target is None:
            problems.append("a STOP-POINT line is still open in section 3")
    ai = after.read()
    if not ai["status_ok"]:
        problems.append("the new text has no single valid STATUS line")
    if set_base and ai["base"] != set_base:
        problems.append("the base line was not updated")
    if problems:
        raise ToolError("post-condition failed, nothing written: " + "; ".join(problems))
    if open(a.handoff, "rb").read() != before_bytes:
        raise ToolError("HANDOFF.md changed while the decision was computed; nothing written")
    record = {
        "ts": now_iso(), "run_id": a.run_id, "spec": spec, "id": a.id, "key": decision_key(spec, a.id),
        "by": by, "delegated": True, "level": a.level, "escalated_from": a.escalated_from or None,
        "model": a.model_name or tag.lower(), "model_tag": tag, "class": verdict.get("class"), "verdict": vword if auto else "APPROVE",
        "section": sec, "marker": "STOP-POINT" if stop_mode else ("BLOCKED" if had_blocked else "OWNER-DECISION"),
        "closed_markers": closed, "sensitive": sensitive, "red_lines": rl, "set_base": set_base or None,
        "decision_ar": verdict.get("decision_ar"), "rationale_ar": verdict.get("rationale_ar"), "evidence": ev,
        "constraints": cons, "memory_line_ar": mem or None, "next_status": new_status, "status_held": new_status == info["status"] and others_open,
        "autonomous": auto or None, "verdict_word": vword if auto else None, "scope_added": scope_added or None,
        "before_tag_exists": (nxt or {}).get("before_tag_exists"), "commits_since_before": (nxt or {}).get("commits_since_before"),
        "commits_since_base": (nxt or {}).get("commits_since_base"), "task_key": info["task_key"],
    }
    if budget:   # v3.2
        record.update({"budget": True, "live_calls_approved": lca, "live_call_cap": cap, "budget_used_before": used_before})
    elif getattr(a, "budget", False):   # a budget decision with 0 new calls: recorded, never counted
        record.update({"budget": False, "live_calls_approved": 0, "live_call_cap": cap, "budget_used_before": used_before})
    doc.lines = lines
    doc.write()
    append_record(a.decisions_log, record)
    return {"applied": True, "key": record["key"], "status": new_status, "closed": closed, "others_open": others_open}


def header_normalized_lines(doc: "Doc"):
    """v3.2 fix: the header with «القاعدة <word>:» ⇒ «القاعدة:» and «الوسمان <word>:» ⇒ «الوسمان:», only when the standard
    field is missing from the header and a sha / an rp/ tag follows. Quoted lines (">") are never touched.
    Returns (new lines, [changes])."""
    lines = list(doc.lines)
    s, e = doc.section_bounds(0)
    header = lines[s:e]
    changes = []
    have_base = any(BASE_RE.search(ln) for ln in header if not ln.lstrip().startswith(">"))
    have_tags = any(TAGS_LINE_RE.match(ln) for ln in header)
    for i in range(s, e):
        ln = lines[i]
        if ln.lstrip().startswith(">"):
            continue
        new = ln
        if not have_base:
            m = NORM_BASE_RE.search(new)
            if m:
                new = new[:m.start()] + m.group(1) + m.group(2) + new[m.end():]
                have_base = True
                changes.append({"line": i + 1, "field": "القاعدة", "from": m.group(0).strip(), "to": m.group(1) + m.group(2)})
        if not have_tags:
            m = NORM_TAGS_RE.search(new)
            if m:
                new = new[:m.start()] + m.group(1) + m.group(2) + new[m.end():]
                have_tags = True
                changes.append({"line": i + 1, "field": "الوسمان", "from": m.group(0).strip(), "to": "الوسمان" + m.group(2)})
        lines[i] = new
    return lines, changes


def cmd_header_normalize(a) -> dict:
    """v3.2 fix — deterministic, no model: normalize the two header fields the loop reads (see header_normalized_lines),
    add one §5 row (من = AUTO-RULE; no decisions.jsonl line, not counted against any cap), and write atomically only when
    next-status then succeeds on the normalized copy. --check: compute and verify, write nothing."""
    doc = Doc(a.handoff)
    info = doc.read()
    if not info["status_ok"]:
        raise ToolError("HANDOFF.md STATUS line is not unique/valid; refusing to write")
    lines, changes = header_normalized_lines(doc)
    if not changes:
        raise ToolError("header-normalize: nothing to normalize (no «القاعدة <word>:» followed by a sha, no «الوسمان <word>:» "
                        "followed by an rp/ tag) — the header needs the owner")
    stamp = now_text()
    what = " · ".join(f"«{c['from']}» ⇒ «{c['to']}» (السطر {c['line']})" for c in changes)
    after = Doc.__new__(Doc)
    after.path, after.eol, after.lines, after.trailing_newline = doc.path, doc.eol, lines, True
    if not a.check:
        insert_log_row(after, f"| {stamp} | AUTO-RULE | تطبيع الرأس: {what} | قبل نداء مفوَّض · التشغيل `{a.run_id}` · بلا نموذج ولا احتساب |")
    ai = after.read()
    if not ai["base"] or not ai["before_tag"] or not ai["status_ok"] or ai["status"] != info["status"] \
            or ai["task_key"] != info["task_key"] or len(after.lines) != len(doc.lines) + (0 if a.check else 1):
        raise ToolError("header-normalize: post-condition failed (base / -before tag / STATUS), nothing written")
    # next-status must succeed on the normalized copy (a temporary file next to HANDOFF.md, removed afterwards)
    fd, tmp = tempfile.mkstemp(prefix=".handoff-normalize-", dir=os.path.dirname(os.path.abspath(a.handoff)) or ".")
    os.close(fd)
    try:
        with open(tmp, "wb") as fh:
            fh.write((after.eol.join(after.lines) + after.eol).encode("utf-8"))
        nxt = cmd_next_status(argparse.Namespace(handoff=tmp, repo=a.repo, git=a.git, timeout=a.timeout))
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    if not a.check:
        after.write()
    return {"normalized": not a.check, "check": bool(a.check), "changes": changes, "base": ai["base"],
            "before_tag": ai["before_tag"], "after_tag": ai["after_tag"], "next_status": nxt}


def verdict_cache_path(cache_dir: str, spec: str, dec_id: str) -> str:
    if not re.match(r"^[0-9]{3}-[A-Za-z0-9][A-Za-z0-9_-]*$", spec or "") or not re.match(r"^[A-Z]+-[0-9]+(?:\.[0-9]+)?$", dec_id or ""):
        raise ToolError(f"verdict cache: bad spec/id {spec!r}/{dec_id!r}")
    return os.path.join(cache_dir, f"{spec}_{dec_id}.json")


def cmd_verdict_save(a) -> dict:
    """v3.2 fix: keep an applicable delegated verdict (raw text + the sha256 of the decision text it judged) in
    <dir>/<spec>_<id>.json, so a mechanical failure after it (next-status, apply-decision) costs no second model call."""
    spec = Doc(a.handoff).read()["spec"]
    path = verdict_cache_path(a.dir, spec, a.id)
    raw = open(a.verdict, "rb").read().decode("utf-8", "replace")
    rec = {"spec": spec, "id": a.id, "section": a.section, "marker": a.marker, "level": a.level, "model": a.model,
           "model_tag": a.model_tag, "by": a.by, "floor": a.floor, "escalated_from": a.escalated_from or "",
           "budget": bool(a.budget), "decision_sha256": file_sha(a.decision_text), "run_id": a.run_id, "saved_at": now_iso(),
           "verdict_raw": raw}
    os.makedirs(a.dir, exist_ok=True)
    atomic_write_bytes(path, dump_json(rec))
    return {"saved": True, "path": path, "decision_sha256": rec["decision_sha256"]}


def cmd_verdict_load(a) -> dict:
    """v3.2 fix: a saved verdict for (spec, id) is reusable only when the decision text is byte-identical (sha256),
    the section and marker are the same; then its raw text is written to --raw-out for verdict-check."""
    spec = Doc(a.handoff).read()["spec"]
    path = verdict_cache_path(a.dir, spec, a.id)
    base = {"found": False, "reusable": False, "path": path}
    if not os.path.exists(path):
        return {**base, "reason": "no saved verdict"}
    try:
        rec = json.load(open(path, encoding="utf-8"))
    except ValueError:
        return {**base, "found": True, "reason": "saved verdict is not valid JSON"}
    base["found"] = True
    now_sha = file_sha(a.decision_text)
    why = []
    if rec.get("spec") != spec or rec.get("id") != a.id:
        why.append("spec/id differ")
    if rec.get("decision_sha256") != now_sha:
        why.append("the decision text changed since the verdict (sha256)")
    if str(rec.get("section")) != str(a.section) or rec.get("marker") != a.marker:
        why.append("section/marker differ")
    if rec.get("level") not in (1, 2) or rec.get("by") not in DELEGATE_TAGS or not isinstance(rec.get("verdict_raw"), str):
        why.append("incomplete record")
    if why:
        return {**base, "reason": "; ".join(why), "saved_run": rec.get("run_id", "")}
    if a.raw_out:
        atomic_write_bytes(a.raw_out, rec["verdict_raw"].encode("utf-8"))
    return {**base, "reusable": True, "reason": "", "level": rec["level"], "model": rec.get("model", ""),
            "model_tag": rec.get("model_tag", ""), "by": rec["by"], "floor": rec.get("floor", ""),
            "escalated_from": rec.get("escalated_from", ""), "budget": bool(rec.get("budget")),
            "saved_run": rec.get("run_id", ""), "decision_sha256": now_sha}


def cmd_set_base(a) -> dict:
    """v3.1 deterministic base rule: القاعدة := --base (the caller checked the git conditions). No model involved."""
    if not re.match(r"^[0-9a-fA-F]{7,40}$", a.base or "") or not re.match(r"^[0-9a-fA-F]{7,40}$", a.old or ""):
        raise ToolError("--base and --old must be commit shas")
    if not re.match(r"^rp/.+-after$", a.tag or ""):
        raise ToolError("--tag must be an rp/…-after tag")
    doc = Doc(a.handoff)
    info = doc.read()
    if not info["spec"] or info["task_no"] is None:
        raise ToolError("HANDOFF.md first line names no spec or task number")
    if not info["status_ok"]:
        raise ToolError("HANDOFF.md STATUS line is not unique/valid; refusing to write")
    if info["base"] != a.old:
        raise ToolError(f"the header base is {info['base']!r}, not --old {a.old!r}")
    head = git_ok(["rev-parse", "HEAD"], a.repo, a.git, a.timeout).strip()
    if not head.lower().startswith(a.base.lower()):
        raise ToolError(f"--base {a.base} is not the current HEAD {head[:12]}")
    gid = cmd_gen_id(argparse.Namespace(handoff=a.handoff, decisions_log=a.decisions_log, id_prefix="BASE"))["id"]
    stamp = now_text()
    done = False
    for i, ln in enumerate(doc.header_lines()):
        m = BASE_RE.search(ln)
        if m:
            doc.lines[i] = ln[:m.start(1)] + a.base + ln[m.end(1):]
            done = True
            break
    if not done:
        raise ToolError("no base line (القاعدة) in the header")
    set_last_update(doc, f"آخر تحديث: {stamp} بواسطة Loop (قاعدة القاعدة `{gid}`، التشغيل `{a.run_id}`)")
    insert_log_row(doc, f"| {stamp} | AUTO-RULE | القاعدة `{a.old}` ⇒ `{a.base}` (`{gid}`) | HEAD يحمل `{a.tag}` · التشغيل `{a.run_id}` · بلا نموذج |")
    after = Doc.__new__(Doc)
    after.path, after.eol, after.lines, after.trailing_newline = doc.path, doc.eol, list(doc.lines), True
    ai = after.read()
    if ai["base"] != a.base or not ai["status_ok"] or ai["status"] != info["status"]:
        raise ToolError("post-condition failed, nothing written")
    record = {"ts": now_iso(), "run_id": a.run_id, "spec": info["spec"], "id": gid, "key": decision_key(info["spec"], gid),
              "by": "AUTO-RULE", "model": None, "model_tag": "RULE", "class": None, "verdict": "RULE", "old_base": a.old,
              "new_base": a.base, "tag": a.tag, "decision_ar": f"القاعدة {a.old} ⇒ {a.base} (HEAD يحمل {a.tag})",
              "next_status": info["status"], "task_key": info["task_key"]}
    doc.write()
    append_record(a.decisions_log, record)
    return {"applied": True, "id": gid, "old_base": a.old, "new_base": a.base, "tag": a.tag}


def apply_owner_decision(a) -> dict:
    """The owner's decision typed in Claude Hub. No model is involved: the text is recorded verbatim.

    Target: --line N (1-based, a BLOCKED / STOP-POINT marker of §3 or an OWNER-DECISION of §4), or the
    OWNER-DECISION of §4 whose id is --id. A marker without an id gets the owner's --id written into it.
    STATUS becomes --status exactly (the owner's choice always wins); --next-status-json, when given, is only
    recorded as the suggestion the dashboard showed."""
    if a.status not in STATUSES:
        raise ToolError(f"--status must be one of {', '.join(STATUSES)}")
    if not DECISION_ID_RE.match(a.id or ""):
        raise ToolError("--id must look like <LETTERS>-<N>[.<M>]")
    if not a.text_file:
        raise ToolError("--text-file is required with --by owner")
    with open(a.text_file, "rb") as fh:
        text = fh.read().decode("utf-8").replace("\r\n", "\n").strip("\n")
    if not text.strip():
        raise ToolError("the owner's text is empty")
    text_lines = text.split("\n")
    for ln in text_lines:
        q = "> " + ln
        if MARK_RE.match(q) or STATUS_RE.match(q) or MIGRATION_RE.match(q):
            raise ToolError("the owner's text has a line that would read as a marker / STATUS / MIGRATION line: "
                            f"{ln.strip()[:80]!r} — reword it (start the line with another word)")
    doc = Doc(a.handoff)
    info = doc.read()
    spec = info["spec"]
    if not spec:
        raise ToolError("HANDOFF.md first line names no spec")
    if info["status_count"] != 1:
        raise ToolError("HANDOFF.md has no unique STATUS line; refusing to write")
    nxt = load_json(a.next_status_json, None) if a.next_status_json else None
    target = kind = tsec = None
    wrong_kind = ""
    for sec in (3, 4):
        s, e = doc.section_bounds(sec)
        if s is None:
            continue
        for i in range(s, e):
            m = MARK_RE.match(doc.lines[i])
            if not m:
                continue
            idm = ID_RE.match(m.group(2))
            mid = idm.group(1) if idm else ""
            if a.line:
                if i + 1 != a.line:
                    continue
                if mid and mid != a.id:
                    raise ToolError(f"the marker on line {a.line} has id {mid}, not {a.id}")
            elif not (sec == 4 and m.group(1) == "OWNER-DECISION" and mid == a.id):
                continue
            # v3.2: section 3 accepts BLOCKED, STOP-POINT and OWNER-DECISION; section 4 only OWNER-DECISION
            if m.group(1) not in OWNER_KINDS_BY_SECTION[sec]:
                wrong_kind = f" ({m.group(1)} is not decided in section {sec})"
                continue
            target, kind, had_id, tsec = i, m.group(1), bool(mid), sec
            break
        if target is not None:
            break
    if target is None:
        raise ToolError(f"no open marker for {a.id}" + (f" on line {a.line}" if a.line else " in section 4") + wrong_kind)
    stamp = now_text()
    old = doc.lines[target]
    word = "OWNER-DECIDED" if kind == "OWNER-DECISION" else f"OWNER-DECIDED ({kind})"
    new_line = old.replace(kind, word if had_id else f"{word}: {a.id}", 1)
    doc.lines[target] = new_line
    # v3.1/v3.2: an owner's answer on a BLOCKED or STOP-POINT line also closes the OWNER-DECISION: <same id> of section 3
    closed_extra = []
    if kind in ("BLOCKED", "STOP-POINT"):
        for s_, i, k, mid in open_markers(doc, (3,)):
            if k == "OWNER-DECISION" and mid == a.id:
                doc.lines[i] = doc.lines[i].replace("OWNER-DECISION", "OWNER-DECIDED", 1)
                closed_extra.append(i + 1)
    # the owner's block goes after the decision's own text (up to the next heading / marker / end of the target's section)
    sec_end = doc.section_bounds(tsec)[1]
    end = target + 1
    while end < sec_end and not doc.lines[end].startswith("#") and not MARK_RE.match(doc.lines[end]):
        end += 1
    while end > target + 1 and not doc.lines[end - 1].strip():
        end -= 1
    block = ["", f"> **OWNER-DECIDED: {a.id}** — قرار المالك (عبر Claude Hub، {stamp}). نص المالك حرفياً:"]
    block += [f"> {ln}" if ln.strip() else ">" for ln in text_lines]
    basis = ""
    if isinstance(nxt, dict) and nxt.get("status") in STATUSES:
        basis = (f"before_tag_exists={str(nxt.get('before_tag_exists')).lower()} · since_before={nxt.get('commits_since_before')} · "
                 f"since_base={nxt.get('commits_since_base')}")
        block.append(f"> **الحالة التالية:** `{a.status}` (اختيار المالك؛ الاقتراح `{nxt['status']}` — {basis})")
    else:
        block.append(f"> **الحالة التالية:** `{a.status}` (اختيار المالك)")
    if end < len(doc.lines) and doc.lines[end].strip():
        block.append("")
    doc.lines[end:end] = block
    s5, e5 = doc.section_bounds(5)
    if s5 is None:
        raise ToolError("HANDOFF.md has no section 5")
    j, k = table_rows_range(doc.lines, s5, e5)
    summary = " ".join(text.split())[:160].replace("|", "\\|")
    row = f"| {stamp} | المالك | قرار المالك `{a.id}` ({kind}) ⇒ `{a.status}` | عبر Claude Hub · {summary} |"
    if k is None:
        doc.lines[e5:e5] = ["", "| الوقت | من | الانتقال | ملاحظة |", "|---|---|---|---|", row]
    else:
        doc.lines.insert(k, row)
    idx, _ = doc.status_lines()[0]
    doc.lines[idx] = f"STATUS: {a.status}"
    for i, ln in enumerate(doc.header_lines()):
        if ln.startswith("آخر تحديث"):
            doc.lines[i] = f"آخر تحديث: {stamp} بواسطة المالك (قرار `{a.id}` عبر Claude Hub)"
            break
    record = {
        "ts": now_iso(), "run_id": a.run_id, "spec": spec, "id": a.id, "key": decision_key(spec, a.id),
        "by": "owner", "model": "owner", "model_tag": "OWNER", "class": None, "marker": kind, "marker_had_id": had_id,
        "verdict": "OWNER", "decision_ar": text, "rationale_ar": None, "evidence": [], "constraints": [],
        "memory_line_ar": None, "next_status": a.status,
        "suggested_status": nxt.get("status") if isinstance(nxt, dict) else None,
        "before_tag_exists": nxt.get("before_tag_exists") if isinstance(nxt, dict) else None,
        "commits_since_before": nxt.get("commits_since_before") if isinstance(nxt, dict) else None,
        "commits_since_base": nxt.get("commits_since_base") if isinstance(nxt, dict) else None,
        "task_key": info["task_key"], "previously_recorded": decisions_has(a.decisions_log, spec, a.id),
    }
    record["section"] = tsec
    if closed_extra:
        record["closed_markers"] = [{"section": 3, "line": n, "kind": "OWNER-DECISION", "id": a.id} for n in closed_extra]
    # v3.2 post-conditions on the new text, before anything is written: the id is no longer open, one valid STATUS
    after = Doc.__new__(Doc)
    after.path, after.eol, after.lines, after.trailing_newline = doc.path, doc.eol, list(doc.lines), True
    problems = []
    for sec in (3, 4):
        s, e = after.section_bounds(sec)
        if s is None:
            continue
        for i in range(s, e):
            m = MARK_RE.match(after.lines[i])
            idm = ID_RE.match(m.group(2)) if m else None
            if idm and idm.group(1) == a.id:
                problems.append(f"{m.group(1)}: {a.id} is still open in section {sec} (line {i + 1})")
    if not after.read()["status_ok"]:
        problems.append("the new text has no single valid STATUS line")
    if problems:
        raise ToolError("post-condition failed, nothing written: " + "; ".join(problems))
    os.makedirs(os.path.dirname(os.path.abspath(a.decisions_log)) or ".", exist_ok=True)
    with open(a.decisions_log, "ab") as fh:
        fh.write((json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8"))
    doc.write()
    return {"applied": True, "by": "owner", "key": record["key"], "status": a.status, "marker": kind, "line": target + 1,
            "section": tsec, "closed_extra": closed_extra}


def cmd_archive_log(a) -> dict:
    doc = Doc(a.handoff)
    s5, e5 = doc.section_bounds(5)
    if s5 is None:
        return {"archived": 0, "reason": "no section 5"}
    j, k = table_rows_range(doc.lines, s5, e5)
    if j is None:
        return {"archived": 0, "reason": "no table"}
    rows = doc.lines[j:k]
    if len(rows) <= a.max:
        return {"archived": 0, "rows": len(rows)}
    keep = max(1, a.keep)
    old, new = rows[:-keep], rows[-keep:]
    header = doc.lines[j - 2] if j - 2 >= s5 and doc.lines[j - 2].lstrip().startswith("|") else "| الوقت | من | الانتقال | ملاحظة |"
    sep = doc.lines[j - 1] if j - 1 >= s5 and re.match(r"^\s*\|[\s:|-]+\|\s*$", doc.lines[j - 1]) else "|---|---|---|---|"
    eol = doc.eol
    if os.path.exists(a.archive):
        with open(a.archive, "rb") as fh:
            arch = fh.read().decode("utf-8")
        if arch and not arch.endswith(("\n",)):
            arch += eol
        arch += eol.join([f"<!-- archived {now_text()} from {doc.lines[0].strip()} -->", *old]) + eol
    else:
        arch = eol.join(["# HANDOFF — أرشيف السجل (§5)", "", "> صفوف نقلتها حلقة التشغيل من `HANDOFF.md` §5 عندما تجاوز الجدول حدّه. ملف محلي غير متتبَّع.", "",
                         header, sep, f"<!-- archived {now_text()} from {doc.lines[0].strip()} -->", *old]) + eol
    atomic_write_bytes(a.archive, arch.encode("utf-8"))
    doc.lines[j:k] = new
    doc.write()
    return {"archived": len(old), "kept": len(new), "archive": a.archive}


# ── v4-fix4 §5 (F4-4): a light HANDOFF.md — the owner's review list in its own file, §4 keeps the previous review ──
OWNER_REVIEW_HEAD_RE = re.compile(r"^[\s>*_]*ينتظر مراجعة المالك[\s*_]*[—–-][\s*_]*قبل الدمج")
OWNER_REVIEW_COUNT_RE = re.compile(r"^ينتظر مراجعة المالك:\s*([0-9]+)\s*بنداً")
OWNER_ITEM_RE = re.compile(r"^([0-9]+)[.)]\s+")
H3_RE = re.compile(r"^###(?!#)\s*(.*)$")
OPEN_MARK_RE = re.compile(MARK_PREFIX + r"(OWNER-DECISION|BLOCKED|STOP-POINT)(?![A-Za-z0-9-])")


def owner_review_rel(spec: str) -> str:
    return f".claude/logs/{spec}_owner_review.md"


def owner_review_block(lines: list):
    """(head index, end index, [item texts]) of the «ينتظر مراجعة المالك — قبل الدمج» list; None when absent.
    Items are numbered lines; an indented line or a line right under an item continues it; a heading ends the list,
    so does a non-item line after a blank line."""
    h = next((i for i, ln in enumerate(lines) if OWNER_REVIEW_HEAD_RE.match(ln)), None)
    if h is None:
        return None
    items, end, blank = [], h + 1, False
    for i in range(h + 1, len(lines)):
        ln = lines[i]
        if not ln.strip():
            blank = True
            continue
        if ln.startswith("#"):
            break
        if OWNER_ITEM_RE.match(ln):
            items.append([ln])
        elif items and (ln[:1] in (" ", "\t") or not blank):
            items[-1].append(ln)
        else:
            break
        blank, end = False, i + 1
    return h, end, ["\n".join(x) for x in items]


def owner_review_items(path: str) -> list:
    if not os.path.isfile(path):
        return []
    return [int(m.group(1)) for ln in read_text_file(path).split("\n") for m in [OWNER_ITEM_RE.match(ln)] if m]


def count_line(n: int, spec: str) -> str:
    return f"ينتظر مراجعة المالك: {n} بنداً — {owner_review_rel(spec)}"


def cmd_owner_review_move(a) -> dict:
    """Moves the list once to .claude/logs/<spec>_owner_review.md (append; the numbering goes on) and leaves one count line."""
    doc = Doc(a.handoff)
    spec = doc.read().get("spec") or ""
    if not SPEC_STRICT_RE.match(spec):
        raise ToolError("HANDOFF.md first line names no valid spec")
    blk = owner_review_block(doc.lines)
    if blk is None:
        return {"moved": 0, "reason": "no list in HANDOFF.md", "file": owner_review_rel(spec)}
    h, end, items = blk
    path = os.path.join(a.repo, owner_review_rel(spec))
    have = owner_review_items(path)
    nxt = (max(have) if have else 0) + 1
    out_items = []
    for t in items:
        if have:                                      # the file already has items: renumber after its last one
            t = OWNER_ITEM_RE.sub(f"{nxt}. ", t, count=1)
            nxt += 1
        out_items.append(t)
    eol = doc.eol
    if os.path.isfile(path):
        text = read_text_file(path)
        if text and not text.endswith("\n"):
            text += eol
    else:
        text = eol.join([f"# ينتظر مراجعة المالك — {spec}", "",
                         "> نقلتها الحلقة من `HANDOFF.md` (v4-fix4). يُلحق بها المراجع والمفوَّض والحلقة، والترقيم يستمر. ملف محلي غير متتبَّع.", ""]) + eol
    text += f"<!-- moved {now_text()} from {doc.lines[0].strip()} -->" + eol + eol.join(out_items) + eol
    if not a.dry_run:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        atomic_write_bytes(path, text.encode("utf-8"))
    total = len(owner_review_items(path)) if not a.dry_run else len(have) + len(items)
    if not a.dry_run:
        doc.lines[h:end] = [count_line(total, spec)]
        doc.write()
    return {"moved": len(items), "total": total, "file": owner_review_rel(spec), "dry_run": bool(a.dry_run),
            "removed_lines": end - h}


def cmd_owner_review_count(a) -> dict:
    """The count line of HANDOFF.md from the file (rewritten with --write when it differs)."""
    doc = Doc(a.handoff)
    spec = doc.read().get("spec") or ""
    if not SPEC_STRICT_RE.match(spec):
        raise ToolError("HANDOFF.md first line names no valid spec")
    nums = owner_review_items(os.path.join(a.repo, owner_review_rel(spec)))
    n = len(nums)
    i = next((k for k, ln in enumerate(doc.lines) if OWNER_REVIEW_COUNT_RE.match(ln)), None)
    changed = i is not None and doc.lines[i] != count_line(n, spec)
    if changed and a.write:
        doc.lines[i] = count_line(n, spec)
        doc.write()
    return {"count": n, "max": max(nums) if nums else 0, "line": i is not None, "changed": changed,
            "written": bool(changed and a.write), "file": owner_review_rel(spec)}


def cmd_review_log_trim(a) -> dict:
    """§4 keeps the newest «### مراجعة المهمة N» block (the previous task's review) and every block above it; every
    later ### block goes to the archive, and «### سجل المراجعات السابقة» keeps its first item only. Nothing moves when a
    block to move still holds an open OWNER-DECISION / BLOCKED / STOP-POINT."""
    doc = Doc(a.handoff)
    s4, e4 = doc.section_bounds(4)
    if s4 is None:
        return {"archived_blocks": 0, "reason": "no section 4"}
    heads = [i for i in range(s4, e4) if H3_RE.match(doc.lines[i])]
    if not heads:
        return {"archived_blocks": 0, "reason": "no ### block in section 4"}
    blocks = [(i, (heads[k + 1] if k + 1 < len(heads) else e4)) for k, i in enumerate(heads)]
    first = next((k for k, (i, _) in enumerate(blocks) if "مراجعة المهمة" in doc.lines[i]), None)
    if first is None:
        return {"archived_blocks": 0, "reason": "no «### مراجعة المهمة N» block"}
    keep, moved, log_keep, moved_items = list(range(blocks[0][0], blocks[first][1])), [], None, 0
    for i, j in blocks[first + 1:]:
        if "سجل المراجعات السابقة" in doc.lines[i]:
            body = doc.lines[i + 1:j]
            starts = [k for k, ln in enumerate(body) if re.match(r"^[-*+]\s", ln)]
            if len(starts) > 1:
                cut = starts[1]
                while cut > starts[0] + 1 and not body[cut - 1].strip():
                    cut -= 1
                kept = [doc.lines[i]] + body[:cut]
                old = [ln for ln in body[cut:] if not ln.startswith("> الأقدم في ")]
                moved.append([doc.lines[i]] + old)
                moved_items += len(starts) - 1
            else:
                kept = doc.lines[i:j]
            while kept and not kept[-1].strip():
                kept.pop()
            note = "> الأقدم في `.claude/handoff-archive.md`."
            log_keep = [ln for ln in kept if ln != note] + ["", note, ""]
        else:
            moved.append(doc.lines[i:j])
    if not moved:
        return {"archived_blocks": 0, "reason": "nothing older than the previous review"}
    bad = [blk[0][:80] for blk in moved if any(OPEN_MARK_RE.match(ln) for ln in blk)]
    if bad:
        return {"archived_blocks": 0, "reason": "an open marker in a block to move: " + "; ".join(bad)}
    before = len(doc.lines)
    eol = doc.eol
    if not a.dry_run:
        if os.path.exists(a.archive):
            arch = read_text_file(a.archive)
            if arch and not arch.endswith("\n"):
                arch += eol
        else:
            arch = eol.join(["# HANDOFF — أرشيف السجل (§5)", "", "> صفوف نقلتها حلقة التشغيل من `HANDOFF.md` §5 عندما تجاوز الجدول حدّه. ملف محلي غير متتبَّع.", ""]) + eol
        arch += eol.join([f"<!-- archived {now_text()} from {doc.lines[0].strip()} (§4, v4-fix4) -->", *[ln for blk in moved for ln in blk]]) + eol
        atomic_write_bytes(a.archive, arch.encode("utf-8"))
        new4 = [doc.lines[k] for k in keep]
        while new4 and not new4[-1].strip():
            new4.pop()
        new4 += [""] + (log_keep or [])
        if not log_keep:
            new4 += [""]
        doc.lines[blocks[0][0]:e4] = new4
        doc.write()
    return {"archived_blocks": len(moved), "archived_log_items": moved_items, "lines_before": before,
            "lines_after": len(doc.lines), "archive": a.archive, "dry_run": bool(a.dry_run),
            "kept": doc.lines[blocks[first][0]][:100]}


# ── v4-fix4 §4 (F4-3): the owner's list of known flaky labels (.claude/KNOWN_FLAKY, read-only for every session) ──
def known_flaky(repo: str) -> list:
    p = os.path.join(claude_dir(repo), "KNOWN_FLAKY")
    if not os.path.isfile(p):
        return []
    return [ln.strip() for ln in read_text_file(p).replace("\ufeff", "").split("\n") if ln.strip() and not ln.strip().startswith("#")]


def cmd_flaky_check(a) -> dict:
    """all_known: the failed labels are non-empty and every one is listed in .claude/KNOWN_FLAKY (exact text)."""
    try:
        labels = json.loads(a.labels or "[]")
    except ValueError as exc:
        raise ToolError(f"--labels is not JSON: {exc}")
    labels = [str(x) for x in labels or []]
    known = known_flaky(a.repo)
    unknown = [x for x in labels if x not in known]
    return {"all_known": bool(labels) and not unknown, "labels": labels, "unknown": unknown, "known": known}


# ── accounts ─────────────────────────────────────────────────────────────────────────────────────────────
def load_accounts(path: str) -> list:
    data = load_json(path, None)
    if data is None:
        return [{"id": "default", "label": "default (~/.claude)", "config_dir": "", "enabled": True, "priority": 0}]
    accts = data.get("accounts", []) if isinstance(data, dict) else data
    out = []
    for i, acc in enumerate(accts):
        if not isinstance(acc, dict) or not acc.get("id"):
            continue
        out.append({"id": str(acc["id"]), "label": str(acc.get("label") or acc["id"]),
                    "config_dir": os.path.expanduser(str(acc.get("config_dir") or "")),
                    "enabled": bool(acc.get("enabled", True)), "priority": int(acc.get("priority", i))})
    out.sort(key=lambda x: (x["priority"], x["id"]))
    return out or [{"id": "default", "label": "default (~/.claude)", "config_dir": "", "enabled": True, "priority": 0}]


def cmd_accounts_pick(a) -> dict:
    accts = load_accounts(a.accounts)
    state = load_json(a.state, {}) or {}
    st_accts = state.get("accounts", {}) if isinstance(state, dict) else {}
    excluded = {x for x in (a.exclude or "").split(",") if x}
    now = dt.datetime.now().astimezone()
    cooling, candidates = [], []
    for acc in accts:
        if not acc["enabled"] or acc["id"] in excluded:
            continue
        candidates.append(acc["id"])
        until = ((st_accts.get(acc["id"]) or {}).get("cooldown") or {}).get(a.model)
        if until:
            try:
                u = parse_iso(until)
            except ValueError:
                u = None
            if u and u > now:
                cooling.append({"id": acc["id"], "until": u.isoformat(timespec="seconds")})
                continue
        return {"found": True, "id": acc["id"], "label": acc["label"], "config_dir": acc["config_dir"],
                "candidates": candidates, "cooling": cooling}
    earliest = min((c["until"] for c in cooling), default="")
    return {"found": False, "id": "", "label": "", "config_dir": "", "candidates": candidates,
            "cooling": cooling, "earliest_until": earliest, "all_cooling": bool(candidates) and len(cooling) == len(candidates)}


def cmd_accounts_cooldown(a) -> dict:
    with Locked(a.state):
        state = load_json(a.state, {}) or {}
        accts = state.setdefault("accounts", {})
        rec = accts.setdefault(a.account, {})
        if a.clear:
            rec.setdefault("cooldown", {}).pop(a.model, None)
        elif a.until or a.minutes is not None:
            until = a.until or (dt.datetime.now().astimezone() + dt.timedelta(minutes=a.minutes)).isoformat(timespec="seconds")
            rec.setdefault("cooldown", {})[a.model] = until
        if a.touch:
            rec["last_used"] = now_iso()
            state["active"] = a.account
        if a.probe:
            rec.setdefault("last_probe", {})[a.model] = now_iso()
        state["updated"] = now_iso()
        atomic_write_bytes(a.state, dump_json(state))
    return {"ok": True, "account": a.account, "model": a.model, "state": (state["accounts"].get(a.account) or {})}


def parse_kv(items):
    out = {}
    for it in items or []:
        if "=" not in it:
            raise ToolError(f"--set expects key=value, got {it!r}")
        k, v = it.split("=", 1)
        out[k] = v
    return out


ACCOUNT_ARG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}$")
MODEL_ARG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,79}$")


def default_signal(state_path: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(state_path)), "signals", "resume-now")


def cmd_accounts_resume(a) -> dict:
    """The one path for «resume now» (v3): under the same flock the loop uses for accounts-state.json, clear the
    cooldown (and any status) of --account/--model (all of them when omitted), then write the signal file atomically."""
    if a.account and not ACCOUNT_ARG_RE.match(a.account):
        raise ToolError("--account must match ^[a-z0-9][a-z0-9-]{1,31}$")
    if a.model and not MODEL_ARG_RE.match(a.model):
        raise ToolError("--model must match ^[A-Za-z0-9][A-Za-z0-9._:\\[\\]-]{0,79}$")
    signal = a.signal or default_signal(a.state)
    cleared = []
    with Locked(a.state):
        state = load_json(a.state, {}) or {}
        if not isinstance(state, dict):
            state = {}
        accts = state.setdefault("accounts", {})
        targets = [a.account] if a.account else list(accts.keys())
        for aid in targets:
            rec = accts.get(aid)
            if not isinstance(rec, dict):
                continue
            cd = rec.get("cooldown") if isinstance(rec.get("cooldown"), dict) else {}
            for model in ([a.model] if a.model else list(cd.keys())):
                if model in cd:
                    cleared.append({"account": aid, "model": model, "cooldown_until": cd.pop(model)})
            st = rec.get("status")
            if isinstance(st, dict):
                for model in ([a.model] if a.model else list(st.keys())):
                    if model in st:
                        cleared.append({"account": aid, "model": model, "status": st.pop(model)})
            elif st is not None and not a.model:
                cleared.append({"account": aid, "status": rec.pop("status")})
        state["updated"] = now_iso()
        atomic_write_bytes(a.state, dump_json(state))
        os.makedirs(os.path.dirname(os.path.abspath(signal)) or ".", exist_ok=True)
        payload = {"by": "accounts-resume", "at": now_iso(), "account": a.account or None, "model": a.model or None,
                   "cleared": cleared}
        atomic_write_bytes(signal, dump_json(payload))
    return {"ok": True, "account": a.account or None, "model": a.model or None, "cleared": cleared, "signal": signal}


def cmd_accounts_signal_consume(a) -> dict:
    """The loop's side of resume-now: consume the signal and re-read accounts-state.json under the same flock.
    A bare `touch` (no accounts-resume payload) still clears --model's cooldowns, as v2 documented."""
    signal = a.signal or default_signal(a.state)
    with Locked(a.state):
        if not os.path.exists(signal):
            return {"consumed": False, "signal": signal}
        try:
            with open(signal, "rb") as fh:
                payload = json.loads(fh.read().decode("utf-8") or "null")
        except (OSError, ValueError):
            payload = None
        try:
            os.unlink(signal)
        except FileNotFoundError:
            pass
        state = load_json(a.state, {}) or {}
        if not isinstance(state, dict):
            state = {}
        cleared = []
        by_tool = isinstance(payload, dict) and payload.get("by") == "accounts-resume"
        if not by_tool and a.model:
            for aid, rec in (state.get("accounts") or {}).items():
                cd = rec.get("cooldown") if isinstance(rec, dict) else None
                if isinstance(cd, dict) and a.model in cd:
                    cleared.append({"account": aid, "model": a.model, "cooldown_until": cd.pop(a.model)})
            if cleared:
                state["updated"] = now_iso()
                atomic_write_bytes(a.state, dump_json(state))
        cooling = {aid: dict(rec.get("cooldown") or {}) for aid, rec in (state.get("accounts") or {}).items()
                   if isinstance(rec, dict) and rec.get("cooldown")}
    return {"consumed": True, "signal": signal, "from": "accounts-resume" if by_tool else "touch",
            "cleared_now": cleared, "cooling": cooling}


def cmd_state_write(a) -> dict:
    with Locked(a.path):
        state = load_json(a.path, {}) if not a.reset else {}
        if not isinstance(state, dict):
            state = {}
        for k in getattr(a, "unset", None) or []:
            state.pop(k, None)
        for k, v in parse_kv(a.set).items():
            if re.fullmatch(r"-?[0-9]+", v):
                state[k] = int(v)
            elif v in ("true", "false"):
                state[k] = v == "true"
            else:
                state[k] = v
        for k, v in parse_kv(a.set_json).items():
            try:
                state[k] = json.loads(v)
            except ValueError:
                raise ToolError(f"--set-json {k}: invalid JSON")
        state["updated"] = now_iso()
        atomic_write_bytes(a.path, dump_json(state))
    return {"ok": True, "path": a.path, "keys": sorted(state.keys())}


# ── stream-json helpers ──────────────────────────────────────────────────────────────────────────────────
def iter_events(path: str):
    with open(path, "rb") as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw:
                continue
            try:
                yield json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue


def result_event(path: str):
    last = None
    if os.path.exists(path):
        for ev in iter_events(path):
            if ev.get("type") == "result":
                last = ev
    return last


def final_text(path: str) -> str:
    res = result_event(path)
    if res and isinstance(res.get("result"), str) and res["result"]:
        return res["result"]
    texts = []
    for ev in iter_events(path):
        if ev.get("type") == "assistant":
            for blk in (ev.get("message") or {}).get("content") or []:
                if isinstance(blk, dict) and blk.get("type") == "text" and blk.get("text"):
                    texts.append(blk["text"])
    return texts[-1] if texts else ""


def fmt_event(ev: dict) -> list:
    ts = dt.datetime.now().strftime("%H:%M:%S")
    out = []
    t = ev.get("type")
    if t == "system":
        out.append(f"[{ts}] system: {ev.get('subtype', '')} model={ev.get('model', '')} tools={len(ev.get('tools') or [])} cwd={ev.get('cwd', '')}")
    elif t == "assistant":
        for blk in (ev.get("message") or {}).get("content") or []:
            if not isinstance(blk, dict):
                continue
            if blk.get("type") == "text":
                txt = " ".join((blk.get("text") or "").split())
                if txt:
                    out.append(f"[{ts}] text: {txt[:240]}")
            elif blk.get("type") == "tool_use":
                name = blk.get("name", "?")
                inp = blk.get("input") or {}
                target = inp.get("file_path") or inp.get("path") or inp.get("pattern") or inp.get("command") or inp.get("description") or ""
                if name == "Bash" and inp.get("command"):
                    target = " ".join(str(inp["command"]).split())[:200]
                elif not target:
                    target = json.dumps(inp, ensure_ascii=False)[:160]
                out.append(f"[{ts}] tool: {name} → {str(target)[:220]}")
    elif t == "user":
        for blk in (ev.get("message") or {}).get("content") or []:
            if isinstance(blk, dict) and blk.get("type") == "tool_result":
                c = blk.get("content")
                if isinstance(c, list):
                    c = " ".join(x.get("text", "") for x in c if isinstance(x, dict))
                c = " ".join(str(c or "").split())
                flag = " (error)" if blk.get("is_error") else ""
                out.append(f"[{ts}] result{flag}: {len(c)} chars · {c[:140]}")
    elif t == "result":
        out.append(f"[{ts}] RESULT: subtype={ev.get('subtype')} is_error={ev.get('is_error')} turns={ev.get('num_turns')} "
                   f"duration_ms={ev.get('duration_ms')} cost_usd={ev.get('total_cost_usd')} models={list((ev.get('modelUsage') or {}).keys())}")
    return out


def cmd_stream_format(a) -> dict:
    """Formats a stream-json file into a human live log. With --follow it polls the file (no pipes) until a
    result event arrives, the stop flag exists, or the parent pid dies."""
    written = 0
    pos = 0
    buf = b""
    seen_result = False
    out = open(a.out, "ab")
    try:
        while True:
            if os.path.exists(a.jsonl):
                with open(a.jsonl, "rb") as fh:
                    fh.seek(pos)
                    chunk = fh.read()
                    pos += len(chunk)
                buf += chunk
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    raw = raw.strip()
                    if not raw:
                        continue
                    try:
                        ev = json.loads(raw.decode("utf-8", "replace"))
                    except ValueError:
                        continue
                    for ln in fmt_event(ev):
                        out.write((ln + "\n").encode("utf-8"))
                        written += 1
                    out.flush()
                    if ev.get("type") == "result":
                        seen_result = True
            if not a.follow or seen_result:
                break
            if a.stop_flag and os.path.exists(a.stop_flag):
                break
            if a.parent_pid and not pid_alive(a.parent_pid):
                break
            time.sleep(1.0)
    finally:
        out.close()
    return {"lines": written, "result_seen": seen_result}


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def cmd_stream_text(a) -> dict:
    return {"text": final_text(a.jsonl)}


def cmd_stream_result(a) -> dict:
    ev = result_event(a.jsonl)
    return ev if ev else {"error": "no result event", "type": "none"}


# ── usage-limit classification ───────────────────────────────────────────────────────────────────────────
TIME_RE = re.compile(r"(?:reset|resets|resetting|available again|try again)\s*(?:at|on)?\s*"
                     r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*(?:\(?([A-Za-z]{2,5}|UTC[+-]\d{1,2}|[A-Za-z]+/[A-Za-z_]+)\)?)?", re.I)
ISO_RE = re.compile(r"(?:reset|resets|until|at)\s*[:=]?\s*(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)", re.I)
IN_RE = re.compile(r"(?:reset|resets|try again|retry|available)\s*(?:in|after)\s*(\d+)\s*(second|minute|hour|min|sec|hr|s|m|h)s?\b", re.I)
EPOCH_RE = re.compile(r"(?:reset|resets|retry|until)[^0-9]{0,20}(1[6-9]\d{8})(?!\d)", re.I)


def parse_reset(text: str):
    now = dt.datetime.now().astimezone()
    m = ISO_RE.search(text)
    if m:
        try:
            d = dt.datetime.fromisoformat(m.group(1).replace("Z", "+00:00"))
            if d.tzinfo is None:
                d = d.replace(tzinfo=dt.timezone.utc)
            return d.astimezone(), "iso"
        except ValueError:
            pass
    m = EPOCH_RE.search(text)
    if m:
        return dt.datetime.fromtimestamp(int(m.group(1))).astimezone(), "epoch"
    m = IN_RE.search(text)
    if m:
        n, unit = int(m.group(1)), m.group(2).lower()
        secs = n * (3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1)
        return now + dt.timedelta(seconds=secs), "relative"
    m = TIME_RE.search(text)
    if m:
        hour, minute, ampm, tz = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower(), (m.group(4) or "")
        if ampm == "pm" and hour < 12:
            hour += 12
        if ampm == "am" and hour == 12:
            hour = 0
        if hour > 23 or minute > 59:
            return None, ""
        tzinfo = now.tzinfo
        if tz.upper() == "UTC" or tz.upper() == "GMT":
            tzinfo = dt.timezone.utc
        else:
            um = re.fullmatch(r"UTC([+-]\d{1,2})", tz, re.I)
            if um:
                tzinfo = dt.timezone(dt.timedelta(hours=int(um.group(1))))
        base = now.astimezone(tzinfo)
        cand = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if cand <= base:
            cand += dt.timedelta(days=1)
        return cand.astimezone(), "clock"
    return None, ""


def cmd_classify_limit(a) -> dict:
    """Only the final result event (or a --json result file) and the last 20 stderr lines are consulted."""
    texts, source = [], []
    res = None
    if a.jsonl and os.path.exists(a.jsonl):
        res = result_event(a.jsonl)
    elif a.json and os.path.exists(a.json):
        try:
            res = load_json(a.json, None)
        except ToolError:
            res = None
    if isinstance(res, dict):
        for k in ("result", "error", "message", "subtype", "api_error_status"):
            v = res.get(k)
            if v is not None and v != "":
                texts.append(str(v))
                source.append(f"result.{k}")
        for d in res.get("permission_denials") or []:
            pass  # denials are not limits
    if a.stderr and os.path.exists(a.stderr):
        with open(a.stderr, "rb") as fh:
            tail = fh.read().decode("utf-8", "replace").replace("\r", "").split("\n")
        tail = [ln for ln in tail if ln.strip()][-20:]
        if tail:
            texts.append("\n".join(tail))
            source.append("stderr.tail20")
    blob = "\n".join(texts)
    pat = re.compile(a.patterns, re.I) if a.patterns else None
    matched = ""
    if pat and blob:
        m = pat.search(blob)
        if m:
            matched = blob[max(0, m.start() - 60): m.end() + 60].replace("\n", " ")
    limited = bool(matched)
    reset_at, how = (parse_reset(blob) if limited else (None, ""))
    cooldown_until = (reset_at + dt.timedelta(minutes=a.grace_minutes)).isoformat(timespec="seconds") if reset_at else ""
    return {"limited": limited, "matched": matched, "reset_at": reset_at.isoformat(timespec="seconds") if reset_at else "",
            "reset_source": how, "cooldown_until": cooldown_until, "sources": source,
            "is_error": (res or {}).get("is_error") if isinstance(res, dict) else None}


# ── migrations ───────────────────────────────────────────────────────────────────────────────────────────
MIG_PATH_RE = re.compile(r"(?:^|/)([A-Za-z_][A-Za-z0-9_]*)/migrations/([0-9]{4})_[A-Za-z0-9_]*\.py$")


def migration_ops(path: str):
    """Operation names of a Django migration file, via ast. Unknown shapes are reported as '<unknown>'."""
    with open(path, "rb") as fh:
        src = fh.read().decode("utf-8", "replace")
    tree = ast.parse(src, filename=path)
    ops = []
    found = False
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "Migration":
            for stmt in node.body:
                if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "operations" for t in stmt.targets):
                    found = True
                    if not isinstance(stmt.value, (ast.List, ast.Tuple)):
                        ops.append("<unknown>")
                        continue
                    for el in stmt.value.elts:
                        if isinstance(el, ast.Call):
                            f = el.func
                            if isinstance(f, ast.Attribute):
                                ops.append(f.attr)
                            elif isinstance(f, ast.Name):
                                ops.append(f.id)
                            else:
                                ops.append("<unknown>")
                        else:
                            ops.append("<unknown>")
    if not found:
        ops.append("<no operations>")
    return ops


def file_sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


def task_section(tasks_md: str, task_no: int) -> str:
    with open(tasks_md, "rb") as fh:
        text = fh.read().decode("utf-8", "replace").replace("\r\n", "\n")
    lines = text.split("\n")
    start = None
    head = re.compile(r"^##\s*المهمة\s*([0-9]+)\b")
    for i, ln in enumerate(lines):
        m = head.match(ln)
        if m and int(m.group(1)) == task_no and start is None:
            start = i
        elif start is not None and ln.startswith("## "):
            return "\n".join(lines[start:i])
    return "\n".join(lines[start:]) if start is not None else ""


def cmd_migration_scan(a) -> dict:
    reasons, files = [], []
    before = a.before_tag
    if not before:
        raise ToolError("--before-tag is required")
    if not tag_exists(before, a.repo, a.git, a.timeout):
        raise ToolError(f"-before tag {before} does not exist")
    status_out = git_ok(["diff", "--name-status", "-M", before], a.repo, a.git, a.timeout)
    untracked = git_ok(["ls-files", "--others", "--exclude-standard"], a.repo, a.git, a.timeout)
    entries = []
    for ln in status_out.split("\n"):
        if not ln.strip():
            continue
        parts = ln.split("\t")
        st = parts[0][0]
        if st == "R" and len(parts) >= 3:
            entries.append(("D", parts[1]))
            entries.append(("A", parts[2]))
        elif len(parts) >= 2:
            entries.append((st, parts[-1]))
    for ln in untracked.split("\n"):
        if ln.strip():
            entries.append(("A", ln.strip()))
    seen = set()
    # v4: P5-APPROVED-BY-OWNER (any mode but off) / P5-APPROVED-BY-DELEGATE (auto) in §3, bound to sha256[:12]
    approvals = {"owner": {}, "delegate": {}}
    try:
        approvals = handoff_p5_approvals(Doc(a.handoff))
    except (OSError, UnicodeDecodeError):
        pass
    free_code, ast_rejects, approved, stale = [], [], {}, []
    for st, path in entries:
        if path in seen:
            continue
        seen.add(path)
        m = MIG_PATH_RE.search(path)
        if not m or path.endswith("__init__.py"):
            continue
        app, number = m.group(1), m.group(2)
        rec = {"path": path, "status": st, "app": app, "number": number, "key": f"{app}/{number}", "ops": [], "sha256": ""}
        full = os.path.join(a.repo, path)
        if st in ("M", "D", "T", "C"):
            reasons.append(f"migration file {path} is {'deleted' if st == 'D' else 'modified'} (only new files are allowed)")
        if st != "D" and os.path.exists(full):
            try:
                rec["ops"] = migration_ops(full)
            except SyntaxError as exc:
                rec["ops"] = ["<syntax error>"]
                reasons.append(f"{path}: cannot parse: {exc}")
            rec["sha256"] = file_sha(full)
            key, sha12 = f"{app}/{number}", rec["sha256"][:12]
            has_free = any(op in FREE_CODE_OPS for op in rec["ops"])
            by = ""
            if has_free and a.mode != "off":
                if approvals["owner"].get(key) == sha12:
                    by = "owner"
                elif approvals["owner"].get(key):
                    reasons.append(f"{path}: P5-APPROVED-BY-OWNER names {key}@{approvals['owner'][key]} but the file is now @{sha12} (approval void)")
                    by = "void"
                elif a.mode == "auto" and approvals["delegate"].get(key) == sha12:
                    by = "delegate"
                elif a.mode == "auto" and approvals["delegate"].get(key):
                    stale.append(key)       # the file changed after the arbiter's verdict: arbitrate again (no stop)
            for op in rec["ops"]:
                if op in FREE_CODE_OPS:
                    if by in ("owner", "delegate", "void"):
                        continue
                    if a.mode == "auto":
                        continue        # v4: free code goes to the pre-check below, then to the migration arbiter
                    reasons.append(f"{path}: {op} is free code and is never checked automatically (owner decision)")
                elif op not in ALLOWED_OPS:
                    reasons.append(f"{path}: operation {op} is not in the allowed set")
            if by in ("owner", "delegate"):
                approved[key] = by
            if has_free and a.mode == "auto":
                try:
                    fc = migration_free_code_check(full)
                except SyntaxError as exc:
                    fc = {"problems": [f"cannot parse: {exc}"]}
                for pr in fc["problems"]:
                    ast_rejects.append(f"{path}: {pr}")
                if by not in ("owner", "delegate"):
                    free_code.append({"path": path, "key": key, "sha256": rec["sha256"], "ops": rec["ops"]})
        files.append(rec)
    actual = sorted({f["key"] for f in files})
    result = {"mode": a.mode, "before_tag": before, "files": files, "actual": actual, "declared": [], "allowed": False,
              "reasons": reasons, "sql": [], "scanned_at": now_iso()}
    if a.mode == "auto" or approved:
        result.update({"free_code": free_code, "ast_rejects": ast_rejects, "approved": approved, "stale_delegate": stale})
    if not files:
        result["allowed"] = True
        result["reasons"] = []
        result["note"] = "no migration files since the -before tag"
        return result
    if a.mode == "off":
        reasons.insert(0, "migrations are not allowed in this run (--allow-migrations off)")
    elif a.mode in ("spec", "auto"):
        declared = sorted({x for x in (a.declared or "").split(",") if x})
        result["declared"] = declared
        if a.migration_line != "allowed":
            reasons.append("HANDOFF.md has no 'MIGRATION: allowed' line")
        if not declared:
            reasons.append("MIGRATION: allowed names no app/NNNN")
        if a.header_no_migration:
            reasons.append("HANDOFF.md header says the task has no migration (بلا هجرة)")
        if declared and a.tasks_md and a.task_no:
            sec = task_section(a.tasks_md, a.task_no)
            if not sec:
                reasons.append(f"task {a.task_no} not found in {a.tasks_md}")
            for item in declared:
                app, num = item.split("/", 1)
                if not re.search(rf"(?<![A-Za-z0-9_]){re.escape(app)}(?![A-Za-z0-9_])", sec) or not re.search(rf"(?<![0-9]){num}(?![0-9])", sec):
                    reasons.append(f"declared {item} is not named (app and number) in the task section of tasks.md")
        elif declared:
            reasons.append("tasks.md / task number not given: cannot verify the declared migrations")
        extra = [k for k in actual if k not in declared]
        if extra:
            reasons.append(f"migration files not declared in MIGRATION: allowed: {', '.join(extra)}")
    elif a.mode != "on":
        raise ToolError(f"unknown mode {a.mode}")
    if a.mode == "auto":
        reasons += ast_rejects      # pre-model rejection: never reaches a model
    if a.mode in ("spec", "on", "auto") and not reasons and a.run_sqlmigrate:
        py = os.path.join(a.repo, a.python)
        cwd = os.path.join(a.repo, a.manage_dir)
        for f in files:
            if f["status"] == "D":
                continue
            entry = {"app": f["app"], "number": f["number"], "rc": None, "forbidden": [], "tail": ""}
            try:
                p = subprocess.run([py, "manage.py", "sqlmigrate", f["app"], f["number"]], cwd=cwd, capture_output=True, timeout=a.sql_timeout)
                out = (p.stdout + b"\n" + p.stderr).decode("utf-8", "replace").replace("\r", "")
                entry["rc"] = p.returncode
                entry["tail"] = "\n".join(out.strip().split("\n")[-40:])
                if p.returncode != 0:
                    reasons.append(f"sqlmigrate {f['app']} {f['number']} failed (exit {p.returncode})")
                else:
                    sql_only = "\n".join(ln for ln in out.split("\n") if not ln.lstrip().startswith("--"))
                    for name, rx in SQL_FORBIDDEN:
                        if rx.search(sql_only):
                            entry["forbidden"].append(name)
                    if entry["forbidden"]:
                        reasons.append(f"sqlmigrate {f['app']} {f['number']} contains {', '.join(entry['forbidden'])}")
                    entry["sql"] = out.strip()
            except subprocess.TimeoutExpired:
                entry["rc"] = 124
                reasons.append(f"sqlmigrate {f['app']} {f['number']} timed out after {a.sql_timeout}s")
            except FileNotFoundError:
                entry["rc"] = 127
                reasons.append(f"python not found: {py}")
            result["sql"].append(entry)
    result["reasons"] = reasons
    result["allowed"] = not reasons
    if a.mode == "auto":
        result["fixed_reasons"] = list(reasons)
        result["needs_arbiter"] = not reasons and bool(free_code)
        result["allowed"] = not reasons and not free_code
        result["rejected"] = bool(reasons)
    if approved:
        result["approved_all"] = not reasons and all(f["key"] in approved or not any(op in FREE_CODE_OPS for op in f["ops"]) for f in files)
    return result


def cmd_migration_verify(a) -> dict:
    scan = load_json(a.scan_json, None)
    if not isinstance(scan, dict):
        raise ToolError("scan JSON missing")
    changed = []
    for f in scan.get("files", []):
        full = os.path.join(a.repo, f["path"])
        if f["status"] == "D":
            continue
        if not os.path.exists(full):
            changed.append({"path": f["path"], "why": "missing"})
        elif file_sha(full) != f.get("sha256"):
            changed.append({"path": f["path"], "why": "content changed"})
    # new migration files that were not in the scan
    before = scan.get("before_tag")
    if before:
        keys = {f["path"] for f in scan.get("files", [])}
        out = git_ok(["diff", "--name-status", before], a.repo, a.git, a.timeout) + git_ok(["ls-files", "--others", "--exclude-standard"], a.repo, a.git, a.timeout)
        for ln in out.split("\n"):
            p = ln.split("\t")[-1].strip()
            if p and MIG_PATH_RE.search(p) and not p.endswith("__init__.py") and p not in keys:
                changed.append({"path": p, "why": "new file after the scan"})
    return {"ok": not changed, "changed": changed}


# ── decisions: class floor, verdict validation ───────────────────────────────────────────────────────────
def cmd_decision_class(a) -> dict:
    text = a.text
    if a.text_file:
        with open(a.text_file, "rb") as fh:
            text = fh.read().decode("utf-8", "replace")
    text = text or ""
    reasons = []
    # v3.2: the loop's patterns may use the POSIX class [[:space:]] (BUDGET_PATTERNS); Python's re spells it \s
    posix = lambda rx: rx.replace("[[:space:]]", r"\s")
    never = re.compile(posix(a.never_re), re.I) if a.never_re else None
    crit = re.compile(posix(a.critical_re), re.I) if a.critical_re else None
    if never:
        m = never.search(text)
        if m:
            reasons.append(f"never-arbitrate pattern: {m.group(0)!r}")
            return {"class": "never", "reasons": reasons}
    if crit:
        m = crit.search(text)
        if m:
            reasons.append(f"critical pattern: {m.group(0)!r}")
            return {"class": "critical", "reasons": reasons}
    return {"class": "non-critical", "reasons": ["no critical or never-arbitrate pattern matched"]}


def extract_json(text: str):
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    cands = [fence.group(1)] if fence else []
    first = text.find("{")
    if first >= 0:
        depth = 0
        for i in range(first, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    cands.append(text[first:i + 1])
                    break
    for c in cands:
        try:
            v = json.loads(c)
            if isinstance(v, dict):
                return v
        except ValueError:
            continue
    return None


def cmd_verdict_check(a) -> dict:
    with open(a.verdict, "rb") as fh:
        raw = fh.read().decode("utf-8", "replace")
    data = None
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and data.get("type") == "result" and isinstance(data.get("result"), str):
            data = extract_json(data["result"])
    except ValueError:
        data = extract_json(raw)
    if not isinstance(data, dict):
        return {"ok": False, "reason": "no JSON object in the arbiter output", "verdict": "INVALID"}
    problems = []
    if data.get("id") != a.id:
        problems.append(f"id mismatch: {data.get('id')!r} != {a.id!r}")
    cls = data.get("class")
    if cls not in CLASSES:
        problems.append(f"class must be one of {CLASSES}")
    elif a.floor == "critical" and cls != "critical":
        problems.append("the arbiter lowered the classification below the script's floor (critical)")
    verdict = data.get("verdict")
    delegate = bool(getattr(a, "delegate", False))
    autonomous = bool(getattr(a, "autonomous", False))
    allowed = DELEGATE_VERDICTS if delegate else VERDICTS
    if autonomous:      # v4 §4.2: APPROVE <option> | DIRECT <directive> | DENY; level 1 may still hand over (ESCALATE)
        allowed = AUTONOMOUS_VERDICTS + (("ESCALATE",) if (getattr(a, "level", 0) or 0) == 1 else ())
    if verdict not in allowed:
        problems.append(f"verdict must be one of {allowed}")
    for k in ("decision_ar", "rationale_ar"):
        if not isinstance(data.get(k), str) or not data.get(k).strip():
            problems.append(f"{k} missing")
    ev = data.get("evidence")
    if not isinstance(ev, list) or not ev:
        problems.append("evidence must be a non-empty list")
    else:
        for e in ev:
            if not isinstance(e, dict) or not e.get("file"):
                problems.append("evidence item without file")
                continue
            f = str(e["file"]).split(":")[0].replace("\\", "/")
            if not os.path.exists(os.path.join(a.repo, f)) and not os.path.exists(f):
                problems.append(f"evidence file does not exist: {f}")
    if not isinstance(data.get("constraints", []), list):
        problems.append("constraints must be a list")
    data.setdefault("constraints", [])
    if delegate:
        # v3.1: an APPROVE is applied only with the seven red-line keys present and literally false, evidence and
        # constraints non-empty; level 1 may not raise the class to critical (that is an escalation)
        level = getattr(a, "level", 0) or 0
        if verdict in ("APPROVE", "DIRECT"):
            rl = data.get("red_lines")
            if not isinstance(rl, dict):
                problems.append("red_lines missing")
            else:
                for k in RED_LINE_KEYS:
                    if k not in rl:
                        problems.append(f"red_lines.{k} missing")
                    elif rl[k] is not False:
                        problems.append(f"red_lines.{k} is not false")
            if not isinstance(data.get("constraints"), list) or not data.get("constraints"):
                problems.append("constraints must be a non-empty list for APPROVE")
            if level == 1 and cls == "critical" and not autonomous:
                problems.append("the level-1 delegate raised the class to critical")
            sa = data.get("scope_added", [])
            if sa not in (None, []) and (not isinstance(sa, list) or not all(valid_repo_path(x) for x in sa)):
                problems.append("scope_added must be a list of repo-relative paths")
            if level == 1 and verdict == "APPROVE" and data.get("level") not in (None, 1):
                problems.append("level mismatch")
        if level == 2 and verdict == "ESCALATE":
            problems.append("ESCALATE is a level-1 answer; level 2 answers ESCALATE_TO_OWNER")
        sb = data.get("set_base")
        if sb not in (None, "") and (not isinstance(sb, str) or not re.match(r"^[0-9a-fA-F]{7,40}$", sb)):
            problems.append("set_base must be null or a commit sha")
        if "sensitive" in data and not isinstance(data.get("sensitive"), bool):
            problems.append("sensitive must be true or false")
    # v3.2: live-call budget. With --budget-cap <available> (a budget decision, level 2 only) an APPROVE needs a valid
    # count within the available; without it any approved count is not applicable (level 1 ⇒ escalation).
    lca = data.get("live_calls_approved", 0)
    lca_pos = isinstance(lca, int) and not isinstance(lca, bool) and lca > 0
    budget_cap = getattr(a, "budget_cap", None)
    budget_err = ""
    if delegate and verdict in (("APPROVE", "DIRECT") if autonomous else ("APPROVE",)):
        if budget_cap is not None:
            if (getattr(a, "level", 0) or 0) != 2:
                problems.append("a live-call budget is decided at level 2 (Fable) only")
            budget_err = budget_problem(data, budget_cap)
            if budget_err:
                problems.append(budget_err)
        elif lca_pos or lca not in (0, None):
            problems.append("live_calls_approved is set outside a budget decision (live calls need the level-2 budget path)")
    ok = not problems
    return {"ok": ok, "problems": problems, "verdict": verdict if verdict in allowed else "INVALID",
            "class": cls, "approve": ok and (verdict in AUTONOMOUS_VERDICTS if autonomous else verdict == "APPROVE"), "data": data,
            "live_calls_approved": lca if lca_pos else 0, "live_calls_requested": bool(lca_pos), "budget_problem": budget_err,
            "budget": bool(budget_cap is not None and lca_pos)}


# ── STATUS recovery check, memory guard ──────────────────────────────────────────────────────────────────
def read_lines(path: str):
    with open(path, "rb") as fh:
        t = fh.read().decode("utf-8", "replace").replace("\r\n", "\n")
    lines = t.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def cmd_status_diff(a) -> dict:
    b, c = read_lines(a.before), read_lines(a.after)
    if len(b) != len(c):
        return {"ok": False, "reason": f"line count changed {len(b)} → {len(c)}"}
    diff = [i for i in range(len(b)) if b[i] != c[i]]
    if len(diff) != 1:
        return {"ok": False, "reason": f"{len(diff)} lines differ (exactly one expected)", "lines": [i + 1 for i in diff][:10]}
    i = diff[0]
    m = STATUS_RE.match(c[i])
    if not m or m.group(1) not in STATUSES:
        return {"ok": False, "reason": "the changed line is not a valid STATUS line", "line": i + 1}
    if "STATUS" not in b[i].upper():
        return {"ok": False, "reason": "the changed line was not the STATUS line", "line": i + 1}
    count = sum(1 for ln in c if STATUS_RE.match(ln))
    if count != 1:
        return {"ok": False, "reason": f"{count} STATUS lines after the fix"}
    return {"ok": True, "new_status": m.group(1), "line": i + 1}


def cmd_memory_check(a) -> dict:
    before = read_lines(a.before) if os.path.exists(a.before) else []
    after = read_lines(a.after) if os.path.exists(a.after) else []
    missing = []
    pos = 0
    for ln in before:
        try:
            pos = after.index(ln, pos) + 1
        except ValueError:
            missing.append(ln[:160])
    added = len(after) - len(before)
    problems = []
    if missing:
        problems.append(f"{len(missing)} old line(s) missing or reordered")
    max_added = getattr(a, "max_added", 1) or 1      # v4: up to 3 per task in the autonomous mode
    if added > max_added:
        problems.append(f"{added} lines added (at most {max_added})")
    if len(after) > a.cap and added > 0:
        problems.append(f"file has {len(after)} lines (cap {a.cap})")
    return {"ok": not problems, "missing": missing, "added": added, "lines": len(after), "problems": problems}


# ── tasks-progress (v3) ──────────────────────────────────────────────────────────────────────────────────
SPEC_STRICT_RE = re.compile(r"^[0-9]{3}-[a-z0-9-]+$")
TASK_HEAD_RE = re.compile(r"^##\s+المهمة\s+([0-9]+)(?![0-9])(.*)$")
ITEM_RE = re.compile(r"^- \[( |x|X)\](.*)$")
ITEM_ID_RE = re.compile(r"^\s*(T[0-9]+)(?![0-9A-Za-z])")
ITEM_TEXT_MAX = 140


def tasks_progress_parse(text: str, task_no: int) -> dict:
    """Pure parser of a tasks.md text for one task number. Raises ValueError (Arabic message) on missing/odd input."""
    lines = text.replace("\r\n", "\n").split("\n")
    heads = [(i, int(m.group(1)), m.group(2)) for i, ln in enumerate(lines) for m in [TASK_HEAD_RE.match(ln)] if m]
    if not heads:
        raise ValueError("لا توجد أقسام «## المهمة <N>» في tasks.md")
    mine = [h for h in heads if h[1] == task_no]
    if not mine:
        raise ValueError(f"لا يوجد قسم «## المهمة {task_no}» في tasks.md")
    if len(mine) > 1:
        raise ValueError(f"قسم «## المهمة {task_no}» مكرر في tasks.md")
    start, _, rest = mine[0]
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if lines[j].startswith("## "):
            end = j
            break
    title = rest.strip()
    for dash in ("—", "–"):
        if dash in title:
            title = title.split(dash, 1)[1]
            break
    title = " ".join(title.split()).strip(" -")
    items = []
    for ln in lines[start + 1:end]:
        m = ITEM_RE.match(ln)                       # column 0 only: indented lines («المنفَّذ: …») are not items
        if not m:
            continue
        body = m.group(2).strip()
        idm = ITEM_ID_RE.match(body)
        iid = idm.group(1) if idm else None
        txt = body[idm.end():].strip() if idm else body
        if len(txt) > ITEM_TEXT_MAX:
            txt = txt[:ITEM_TEXT_MAX - 1].rstrip() + "…"
        items.append({"id": iid, "text": txt, "done": m.group(1) in ("x", "X")})
    return {"task_title": title, "tasks_total": len(heads), "items": items,
            "items_done": sum(1 for x in items if x["done"]), "items_total": len(items)}


def cmd_tasks_progress(a) -> dict:
    """Read-only: HANDOFF.md (spec + task number, the same reader as `read`) → specs/<spec>/tasks.md → the items of
    the current task section. Never raises: any problem ⇒ {"available": false, "reason": "<Arabic>"} with exit 0."""
    root = os.path.realpath(a.project)
    out = {"available": False, "project": root}
    try:
        handoff = os.path.join(root, "HANDOFF.md")
        if not os.path.isfile(handoff):
            out["reason"] = "لا يوجد HANDOFF.md في جذر المشروع"
            return out
        info = Doc(handoff).read()
        spec, task_no = info.get("spec") or "", info.get("task_no")
        out.update(spec=spec or None, task_number=task_no, handoff_mtime=os.path.getmtime(handoff))
        if not spec or not SPEC_STRICT_RE.match(spec):
            out["reason"] = f"اسم المواصفة في HANDOFF.md غير مقبول: {spec or '—'}"
            return out
        if not task_no:
            out["reason"] = "لا يذكر السطر الأول من HANDOFF.md رقم المهمة"
            return out
        path = os.path.realpath(os.path.join(root, "apps", "sharwa-front", "specs", spec, "tasks.md"))
        if os.path.commonpath([root, path]) != root:
            out["reason"] = "مسار tasks.md يقع خارج جذر المشروع"
            return out
        out["path"] = path
        if not os.path.isfile(path):
            out["reason"] = f"لا يوجد tasks.md للمواصفة {spec}"
            return out
        mtime = os.path.getmtime(path)
        with open(path, "rb") as fh:
            text = fh.read().decode("utf-8")
        out["mtime"] = mtime
        out.update(tasks_progress_parse(text, int(task_no)))
        out["available"] = True
        out.pop("reason", None)
    except ValueError as exc:
        out["reason"] = str(exc)
    except (OSError, UnicodeDecodeError) as exc:
        out["reason"] = f"تعذّرت قراءة الملف: {exc.__class__.__name__}"
    except Exception as exc:  # noqa: BLE001 — never an exception or a non-zero exit for this command
        out["reason"] = f"صيغة غير متوقعة: {exc.__class__.__name__}"
    return out


# ── full regression runs (v3) ────────────────────────────────────────────────────────────────────────────
# One folder per task and role: C:\Users\Public\r<NNN>t<N>-exec|review (HANDOFF_REGRESSION_BASE overrides the base,
# tests only). The companion file .claude/logs/regression/<spec>-t<N>-<role>.json records who launched what.
REG_ROLES = ("exec", "review")


def win_to_wsl(p: str) -> str:
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", p or "")
    if m:
        return f"/mnt/{m.group(1).lower()}/" + m.group(2).replace("\\", "/")
    if (p or "").startswith("/"):
        return os.path.normpath(p)
    raise ToolError(f"not an absolute Windows or WSL path: {p!r}")


def reg_base() -> str:
    return os.environ.get("HANDOFF_REGRESSION_BASE") or "C:\\Users\\Public"


def reg_expected_dir(spec: str, task_no: int, role: str) -> str:
    base = reg_base().rstrip("\\/")
    sep = "/" if base.startswith("/") else "\\"
    return f"{base}{sep}r{spec[:3]}t{task_no}-{role}"


def reg_context(a) -> tuple:
    info = Doc(a.handoff).read()
    spec, task_no = info.get("spec") or "", info.get("task_no")
    if not SPEC_STRICT_RE.match(spec) or not task_no:
        raise ToolError("HANDOFF.md first line names no valid spec / task number")
    if a.role not in REG_ROLES:
        raise ToolError("--role must be exec or review")
    path = os.path.join(a.repo, ".claude", "logs", "regression", f"{spec}-t{task_no}-{a.role}.json")
    return spec, int(task_no), path


def flag_tokens(flags: str) -> list:
    return [t.strip("\"'") for t in (flags or "").split() if t.strip("\"'")]


def flags_full(flags: str) -> tuple:
    toks = [t.lower() for t in flag_tokens(flags)]
    tools_off = "-toolsoff" in toks
    only = any(t == "-only" or t.startswith("-only:") for t in toks)
    labels = any(t == "-labels" or t.startswith("-labels:") for t in toks)
    return tools_off and not only and not labels, tools_off, only, labels


def summary_counts(path: str) -> dict:
    """summary.tsv of run-baseline.ps1: a header line, one line per label (label/status/seconds/ran/result), DONE last.
    No verdict here — only the counts."""
    with open(path, "rb") as fh:
        text = fh.read().decode("utf-8-sig", "replace").replace("\r", "")
    lines = [ln for ln in text.split("\n") if ln.strip()]
    last = lines[-1].strip() if lines else ""
    rows = [ln for ln in lines if not ln.lower().startswith("label\t") and ln.strip() != "DONE"]
    c = {"commands": 0, "ran": 0, "nonzero": 0, "notOK": 0, "TIMEOUT": 0}
    for ln in rows:
        cells = (ln.split("\t") + ["", "", "", "", ""])[:5]
        c["commands"] += 1
        st, ran, res = cells[1].strip(), cells[3].strip(), cells[4].strip()
        m = re.search(r"Ran (\d+) test", ran)
        c["ran"] += int(m.group(1)) if m else 0
        em = re.fullmatch(r"exit=(-?\d+)", st)
        if em and int(em.group(1)) != 0:
            c["nonzero"] += 1
        if st == "TIMEOUT":
            c["TIMEOUT"] += 1
        if not res.startswith("OK"):
            c["notOK"] += 1
    return {"counts": c, "last_line": last, "done": last == "DONE", "lines": len(lines)}


def win_pid_alive(pid: int, exe: str, timeout: int):
    """True / False / None (unknown: tasklist failed or timed out)."""
    try:
        p = subprocess.run([exe, "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, timeout=timeout)
    except FileNotFoundError:
        return None, f"{exe} not found"
    except subprocess.TimeoutExpired:
        return None, f"{exe} timed out after {timeout}s"
    out = p.stdout.decode("utf-8", "replace").replace("\r", "")
    if p.returncode != 0:
        return None, f"{exe} exit {p.returncode}"
    for ln in out.split("\n"):
        cells = [c.strip().strip('"') for c in ln.strip().split('","')]
        if len(cells) >= 2 and cells[1] == str(pid):
            return True, ln.strip()[:160]
    if "INFO:" in out:
        return False, "no such process"
    return None, f"unparseable {exe} output: {out.strip()[:120]!r}"


def cmd_regression_register(a) -> dict:
    spec, task_no, path = reg_context(a)
    expected = reg_expected_dir(spec, task_no, a.role)
    if a.outdir.rstrip("\\/").lower() != expected.lower():
        raise ToolError(f"--outdir must be the unified folder of this task and role: {expected}")
    if not re.fullmatch(r"[1-9][0-9]{0,9}", str(a.pid)):
        raise ToolError("--pid must be a positive integer (the Windows PID from Start-Process -PassThru)")
    head, head_err = None, None
    try:
        rc, out, err = run_git(["rev-parse", "HEAD"], a.repo, a.git, a.git_timeout)
        head = out.strip() if rc == 0 and re.fullmatch(r"[0-9a-f]{40}", out.strip()) else None
        head_err = None if head else (err.strip()[:200] or f"exit {rc}")
    except ToolError as exc:
        head_err = str(exc)
    rec = {"spec": spec, "task": task_no, "role": a.role, "outdir": a.outdir, "outdir_wsl": win_to_wsl(a.outdir),
           "pid": int(a.pid), "flags": a.flags, "flag_tokens": flag_tokens(a.flags), "launched_at": now_iso(),
           "launched_epoch": time.time(), "head": head, "head_error": head_err}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    atomic_write_bytes(path, dump_json(rec))
    return {"ok": True, "file": path, **rec}


def cmd_regression_check(a) -> dict:
    """reuse=true only when every condition holds; each condition carries its reason. Never judges the results.
    v4-fix3 (--include-exec 1, the loop before a reviewer): the reviewer's own registration first, else the
    implementer's — each also needs zero failures and zero TIMEOUT; commits after the registered HEAD that touch only
    the spec's Markdown files (baseline/, tasks.md) or restore-points.md keep it valid."""
    if not getattr(a, "include_exec", 0):
        return _regression_check_one(a, "review", False)
    r = _regression_check_one(a, "review", True)
    if r.get("reuse"):
        return {**r, "source": "review"}
    e = _regression_check_one(a, "exec", True)
    if e.get("reuse"):
        return {**e, "source": "exec", "review_check": {"reuse": False, "conditions": r.get("conditions")}}
    return {**r, "source": "", "exec_check": {"reuse": False, "conditions": e.get("conditions"), "outdir": e.get("outdir")}}


# v4-fix4 §2 (F4-1): the only files a commit after a green regression may touch without a new regression or build
def doc_drift_allowed(path: str, spec: str) -> bool:
    pre = f"apps/sharwa-front/specs/{spec}/"
    return (path == pre + "tasks.md" or bool(re.fullmatch(re.escape(pre) + r"baseline/task-[0-9]+\.md", path))
            or path == "apps/sharwa-front/.specify/memory/restore-points.md")


def doc_drift(a, reg_head: str, head: str, spec: str, timeout: int = 20) -> tuple:
    """(ok, files): ok when reg_head == head, or reg_head is an ancestor of head and every file of
    git diff --name-only reg_head head is tasks.md, baseline/task-<N>.md of the spec or restore-points.md (full path only).
    files = the changed files (empty when the heads are equal), or the reason when git failed."""
    if not reg_head or not head:
        return False, ["لا HEAD مسجَّل"]
    if reg_head == head:
        return True, []
    rc, _, err = run_git(["merge-base", "--is-ancestor", reg_head, head], a.repo, a.git, timeout)
    if rc != 0:
        return False, [f"{reg_head[:12]} ليس سلفاً لـ {head[:12]} (exit {rc})"]
    rc, out, err = run_git(["diff", "--name-only", reg_head, head], a.repo, a.git, timeout)
    if rc != 0:
        return False, [f"git diff فشل (exit {rc})"]
    files = [f.strip() for f in out.replace("\r", "").split("\n") if f.strip()]
    return all(doc_drift_allowed(f, spec) for f in files), files


def cmd_doc_drift(a) -> dict:
    spec = a.spec or Doc(a.handoff).read().get("spec") or ""
    if not SPEC_STRICT_RE.match(spec):
        raise ToolError("no valid spec (--spec or the first line of HANDOFF.md)")
    def rev(x):
        rc, out, err = run_git(["rev-parse", "--verify", "--quiet", x + "^{commit}"], a.repo, a.git, a.timeout)
        if rc != 0 or not out.strip():
            raise ToolError(f"unknown revision: {x}")
        return out.strip()
    reg, head = rev(a.from_rev), rev(a.to_rev)
    ok, files = doc_drift(a, reg, head, spec, a.timeout)
    return {"ok": ok, "files": files, "from": reg, "to": head, "spec": spec,
            "outside": [f for f in files if not doc_drift_allowed(f, spec)] if ok is False and reg != head else []}


def docs_only_since(a, spec: str, since: str) -> tuple:
    """(True, files) when every file changed in since..HEAD is a Markdown file of the spec folder or restore-points.md"""
    rc, out, err = run_git(["diff", "--name-only", f"{since}..HEAD"], a.repo, a.git, a.git_timeout)
    if rc != 0:
        return False, [f"git diff فشل (exit {rc})"]
    files = [f.strip() for f in out.split("\n") if f.strip()]
    pre = f"apps/sharwa-front/specs/{spec}/"
    bad = [f for f in files if not ((f.startswith(pre) and f.endswith(".md")) or os.path.basename(f) == "restore-points.md")]
    return not bad, bad or files


def _regression_check_one(a, comp_role: str, fix3: bool) -> dict:
    conds = {}

    def put(name, ok, reason):
        conds[name] = {"ok": bool(ok), "reason": reason}

    try:
        spec, task_no, _ = reg_context(argparse.Namespace(handoff=a.handoff, repo=a.repo, role="review"))
    except ToolError as exc:
        return {"reuse": False, "conditions": {"handoff": {"ok": False, "reason": str(exc)}}, "counts": None}
    put("role", a.role == "review", "الدور review" if a.role == "review" else
        f"لا يُعاد استخدام إلا انحدار المراجع (طُلب --role {a.role}): نتائج -exec لا تُعتمد (البروتوكول §8)")
    path = os.path.join(a.repo, ".claude", "logs", "regression", f"{spec}-t{task_no}-{comp_role}.json")
    rec = None
    try:
        rec = load_json(path, None)
    except ToolError as exc:
        put("companion", False, f"الملف المرافق تالف: {exc}")
    if rec is None and "companion" not in conds:
        put("companion", False, f"لا يوجد ملف مرافق: {path}")
    elif isinstance(rec, dict):
        same = rec.get("role") == comp_role and rec.get("spec") == spec and rec.get("task") == task_no
        put("companion", same, (f"الملف المرافق ({comp_role}) لنفس المواصفة والمهمة" if fix3 else "الملف المرافق للمراجع ولنفس المواصفة والمهمة") if same else
            f"الملف المرافق لا يطابق (role={rec.get('role')} spec={rec.get('spec')} task={rec.get('task')}; المطلوب {comp_role}/{spec}/{task_no})")
    rec = rec if isinstance(rec, dict) else {}
    full, tools_off, only, labels = flags_full(rec.get("flags", ""))
    put("full_suite", full, "حزمة كاملة (-ToolsOff بلا -Only ولا -Labels)" if full else
        "ليست حزمة كاملة: " + ", ".join(x for x, bad in (("بلا -ToolsOff", not tools_off), ("فيها -Only", only), ("فيها -Labels", labels)) if bad))
    counts = None
    summary = None
    smtime = None
    if rec.get("outdir"):
        try:
            summary = os.path.join(win_to_wsl(rec["outdir"]), "summary.tsv")
        except ToolError:
            summary = None
    if summary and os.path.isfile(summary):
        sc = summary_counts(summary)
        counts = sc["counts"]
        smtime = os.path.getmtime(summary)
        put("done", sc["done"], "آخر سطر DONE" if sc["done"] else f"آخر سطر ليس DONE: {sc['last_line'][:120]!r}")
        if fix3:
            nf = counts["nonzero"] + counts["notOK"] + counts["TIMEOUT"]
            put("no_failures", nf == 0 and counts["commands"] > 0, "صفر فشل وصفر TIMEOUT" if nf == 0 and counts["commands"] > 0 else
                f"فشل {counts['nonzero']} · غير OK {counts['notOK']} · TIMEOUT {counts['TIMEOUT']} · أوامر {counts['commands']}")
    else:
        put("done", False, f"لا يوجد summary.tsv{(': ' + summary) if summary else ''}")
    head_for_time = None
    drift = None
    head = ct = None
    try:
        rc, out, err = run_git(["rev-parse", "HEAD"], a.repo, a.git, a.git_timeout)
        head = out.strip() if rc == 0 else None
        if head is None:
            put("head", False, f"git rev-parse HEAD فشل (exit {rc}): {err.strip()[:120]}")
        else:
            if rec.get("head") == head or not fix3 or not rec.get("head"):
                put("head", rec.get("head") == head, "HEAD المسجّل = HEAD الحالي" if rec.get("head") == head else
                    f"HEAD مختلف: المسجّل {rec.get('head') or '—'} · الحالي {head}")
            else:
                docs, files = doc_drift(a, rec["head"], head, spec, a.git_timeout)   # v4-fix4 §2: the shared rule
                put("head", docs, f"HEAD تقدّم بالتزامات توثيق فقط منذ المسجّل {rec['head'][:12]} — doc drift to {head[:12]}: {', '.join(files[:4])}" if docs else
                    f"HEAD مختلف ({rec['head'][:12]} ⇒ {head[:12]}) وفيه غير الانحراف الوثائقي: {', '.join(files[:4])}")
                if docs:
                    head_for_time = rec["head"]
                    drift = files
    except ToolError as exc:
        put("head", False, f"git: {exc}")
    try:
        rc, out, err = run_git(["log", "-1", "--format=%ct", head_for_time or "HEAD"], a.repo, a.git, a.git_timeout)
        ct = int(out.strip()) if rc == 0 and out.strip().isdigit() else None
        if ct is None:
            put("fresh", False, f"git log -1 --format=%ct HEAD فشل (exit {rc})")
        elif smtime is None:
            put("fresh", False, "لا يوجد summary.tsv لمقارنة وقته")
        else:
            put("fresh", smtime > ct, "summary.tsv أحدث من التزام HEAD" if smtime > ct else
                f"summary.tsv ({int(smtime)}) ليس أحدث من التزام HEAD ({ct})")
    except ToolError as exc:
        put("fresh", False, f"git: {exc}")
    try:
        rc, out, err = run_git(["status", "--porcelain"], a.repo, a.git, a.git_timeout)
        if rc != 0:
            put("clean_tree", False, f"git status فشل (exit {rc})")
        else:
            put("clean_tree", not out.strip(), "الشجرة نظيفة" if not out.strip() else
                f"الشجرة غير نظيفة ({len(out.strip().splitlines())} ملف)")
    except ToolError as exc:
        put("clean_tree", False, f"git: {exc}")
    if rec.get("pid"):
        alive, detail = win_pid_alive(int(rec["pid"]), a.tasklist, a.tasklist_timeout)
        put("process_ended", alive is False, "عملية الانحدار انتهت" if alive is False else
            (f"العملية {rec['pid']} ما زالت حيّة" if alive else f"تعذّر فحص العملية {rec['pid']}: {detail}"))
    else:
        put("process_ended", False, "لا PID مسجّل")
    names = ("role", "companion", "full_suite", "done", "head", "fresh", "clean_tree", "process_ended") + (("no_failures",) if fix3 else ())
    reuse = all(conds.get(n, {}).get("ok") for n in names)
    return {"reuse": reuse, "conditions": conds, "counts": counts, "summary": summary, "head": rec.get("head"),
            "launched_at": rec.get("launched_at"), "outdir": rec.get("outdir"), "pid": rec.get("pid"), "flags": rec.get("flags"),
            "companion": path, "drift": drift, "current_head": head}


def cmd_regression_status(a) -> dict:
    """For the loop's guard (read-only): was a regression registered for this task/role during the step, is it DONE,
    is its process alive, how far it is, and (with --tail N) the last N lines of the newest *.err.log."""
    spec, task_no, path = reg_context(a)
    out = {"registered": False, "in_step": False, "role": a.role, "file": path, "done": False, "pid_alive": None}
    try:
        rec = load_json(path, None)
    except ToolError as exc:
        out["error"] = str(exc)
        return out
    if not isinstance(rec, dict):
        return out
    out.update(registered=True, outdir=rec.get("outdir"), pid=rec.get("pid"), launched_at=rec.get("launched_at"),
               flags=rec.get("flags"), in_step=float(rec.get("launched_epoch") or 0) >= float(a.since or 0),
               head=rec.get("head") or "", full=flags_full(rec.get("flags", ""))[0])          # v4-fix4: head + full suite
    try:
        wsl = win_to_wsl(rec.get("outdir") or "")
    except ToolError:
        wsl = ""
    out["outdir_wsl"] = wsl
    summary = os.path.join(wsl, "summary.tsv") if wsl else ""
    if summary and os.path.isfile(summary):
        sc = summary_counts(summary)
        out.update(done=sc["done"], last_line=sc["last_line"], counts=sc["counts"], commands=sc["counts"]["commands"])
        c = sc["counts"]
        out["failures"] = c["nonzero"] + c["notOK"] + c["TIMEOUT"]                       # v4-fix4 §4: what failed
        out["failed_labels"] = sorted(k for k, v in summary_labels(summary).items() if not v["ok"])
    else:
        out.update(last_line="", counts=None, commands=0, failures=0, failed_labels=[])
    if not out["done"] and rec.get("pid"):
        alive, detail = win_pid_alive(int(rec["pid"]), a.tasklist, a.tasklist_timeout)
        out["pid_alive"], out["pid_detail"] = alive, detail
    # expected number of commands: the newest completed full run of this spec recorded by another companion file
    best = None
    folder = os.path.dirname(path)
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        f = os.path.join(folder, name)
        if f == path or not name.startswith(spec + "-t") or not name.endswith(".json"):
            continue
        try:
            r = load_json(f, None)
            s = os.path.join(win_to_wsl(r.get("outdir") or ""), "summary.tsv")
        except (ToolError, AttributeError):
            continue
        if not flags_full(r.get("flags", ""))[0] or not os.path.isfile(s):
            continue
        sc = summary_counts(s)
        if sc["done"] and (best is None or os.path.getmtime(s) > best[0]):
            best = (os.path.getmtime(s), sc["counts"]["commands"], name)
    out["expected_commands"] = best[1] if best else None
    out["expected_source"] = best[2] if best else None
    if a.tail and wsl and os.path.isdir(wsl):
        logs = [os.path.join(wsl, x) for x in os.listdir(wsl) if x.endswith(".err.log")]
        if logs:
            newest = max(logs, key=os.path.getmtime)
            with open(newest, "rb") as fh:
                lines = fh.read().decode("utf-8", "replace").replace("\r", "").split("\n")
            if lines and lines[-1] == "":
                lines.pop()
            out["err_log"] = newest
            out["err_tail"] = "\n".join(lines[-a.tail:])
    out["badge"] = {"role": a.role, "outdir": out.get("outdir"), "pid": out.get("pid"), "done_commands": out.get("commands") or 0,
                    "expected_commands": out["expected_commands"], "ran": (out.get("counts") or {}).get("ran", 0),
                    "last_line": (out.get("last_line") or "")[:160]}
    return out


# ── read / markers ───────────────────────────────────────────────────────────────────────────────────────
def cmd_read(a) -> dict:
    return Doc(a.handoff).read()


def cmd_markers(a) -> dict:
    return Doc(a.handoff).markers(a.section)


def cmd_decision_text(a) -> dict:
    doc = Doc(a.handoff)
    if getattr(a, "scope", "full") == "classify":
        return {"id": a.id, "section": a.section, "scope": "classify", "text": doc.decision_scope(a.id, a.section, a.marker)}
    return {"id": a.id, "section": a.section, "text": doc.decision_text(a.id, a.section)}


# ── selftest ─────────────────────────────────────────────────────────────────────────────────────────────
SAMPLE = """# HANDOFF — 027-ai-actions-core · المهمة 8: المراجع المعتمة

**STATUS: READY_FOR_REVIEW**
الجولة: 3 · الفرع: `027-ai-actions-core` · القاعدة: `7113318e`
الوسمان: `rp/027-08-refs-search-before` / `rp/027-08-refs-search-after`
آخر تحديث: 2026-11-26 بواسطة Desktop
MIGRATION: allowed documents/0004, ai_actions/0003
> **هذه المهمة بلا هجرة**.

## 1. المهمة (المخطط)
- **قبل البدء**: `OWNER-DECISION: E-8.1` (§4) — not a marker (not at line start).

## 2. معيار القبول والبوابات (المخطط)
| # | الأمر |
|---|---|

## 3. تقرير المنفّذ (Claude Code)
- `STOP-POINT: P-5` قبل migrate_schemas
> BLOCKED: الاختبار الأحمر

## 4. المراجعة (المراجع)
**OWNER-DECISION: E-8.1 — هل تعتمد تعديل خمسة تأكيدات؟**
نص القرار يتبع هنا.
- OWNER-DECISION: OD-8.1 سؤال ثانٍ
_OWNER-DECISION: DEC-1_ ثالث
> OWNER-DECISION بلا معرّف
OWNER-DECIDED: E-7.1 (قرار سابق لا يُحسب)

## 5. السجل
| الوقت | من | الانتقال | ملاحظة |
|---|---|---|---|
"""


def selftest(a) -> dict:
    results = {}
    tmp = tempfile.mkdtemp(prefix="handoff-selftest-")

    def check(name, cond, info=""):
        results[name] = {"ok": bool(cond), "info": info}
        if not cond:
            results[name]["ok"] = False

    h = os.path.join(tmp, "HANDOFF.md")
    rows = "".join(f"| 2026-11-26 | Code | row {i} | note |\n" for i in range(30))
    content = (SAMPLE + rows).replace("\n", "\r\n")
    with open(h, "wb") as fh:
        fh.write(content.encode("utf-8"))
    doc = Doc(h)
    info = doc.read()
    check("status_tolerant_bold", info["status"] == "READY_FOR_REVIEW" and info["status_ok"], info["status"])
    check("spec", info["spec"] == "027-ai-actions-core", info["spec"])
    check("task_no_slug", info["task_no"] == 8 and info["task_slug"] == "task8")
    check("round_from_file", info["round"] == 3)
    check("branch_base", info["branch"] == "027-ai-actions-core" and info["base"] == "7113318e")
    check("tags", info["before_tag"] == "rp/027-08-refs-search-before" and info["after_tag"] == "rp/027-08-refs-search-after")
    check("migration_line", info["migration_mode"] == "allowed" and info["migration_items"] == ["ai_actions/0003", "documents/0004"], str(info["migration_items"]))
    check("header_no_migration", info["header_no_migration"] is True)
    check("eol_crlf", info["eol"] == "CRLF")
    m3 = doc.markers(3)
    check("markers_s3", m3["blocked"] and m3["stop_point"] and m3["stop_point_ids"] == ["P-5"] and not m3["owner_decision"], json.dumps(m3["markers"], ensure_ascii=False)[:200])
    m4 = doc.markers(4)
    check("ids_captured", m4["decision_ids"] == ["E-8.1", "OD-8.1", "DEC-1"], str(m4["decision_ids"]))
    check("decision_without_id", m4["decision_without_id"] is True)
    check("owner_decided_ignored", all(d["text"].find("OWNER-DECIDED") < 0 for d in m4["decisions"]))
    check("section1_not_marker", not Doc(h).markers(1)["owner_decision"])
    check("decision_text", "خمسة تأكيدات" in doc.decision_text("E-8.1") and "نص القرار" in doc.decision_text("E-8.1"))
    check("key_differs_by_spec", decision_key("027-x", "E-8.1") != decision_key("028-x", "E-8.1"))
    # two STATUS lines ⇒ not ok
    h2 = os.path.join(tmp, "H2.md")
    with open(h2, "wb") as fh:
        fh.write((SAMPLE + "\nSTATUS: IDLE\n").replace("\n", "\r\n").encode("utf-8"))
    i2 = Doc(h2).read()
    check("two_status_lines_unexpected", i2["status_count"] == 2 and not i2["status_ok"] and i2["status"] == "")
    for form in ("STATUS: NEEDS_FIX", "`STATUS: NEEDS_FIX`", "**STATUS:** NEEDS_FIX", "  STATUS :  NEEDS_FIX  "):
        mm = STATUS_RE.match(form)
        check(f"status_form[{form.strip()}]", mm is not None and mm.group(1) == "NEEDS_FIX")
    # archive-log
    ns = argparse.Namespace(handoff=h, archive=os.path.join(tmp, "archive.md"), max=25, keep=12)
    r = cmd_archive_log(ns)
    d2 = Doc(h)
    j, k = table_rows_range(d2.lines, *d2.section_bounds(5))
    check("archive_log", r["archived"] == 18 and (k - j) == 12 and os.path.exists(ns.archive) and d2.eol == "\r\n" and "row 0" in open(ns.archive, "rb").read().decode(), str(r))
    with open(h, "rb") as fh:
        check("crlf_preserved_after_write", b"\r\n" in fh.read() and b"\n\n\n" not in fh.read())
    # apply-decision
    vj = os.path.join(tmp, "verdict.json")
    nj = os.path.join(tmp, "next.json")
    anyfile = os.path.join(tmp, "evidence.py")
    open(anyfile, "w").write("x = 1\n")
    json.dump({"id": "E-8.1", "class": "non-critical", "verdict": "APPROVE", "decision_ar": "اعتماد E-8.1 كما هو",
               "rationale_ar": "التأكيدات الخمسة تعدّ الأدوات حرفياً", "evidence": [{"file": "evidence.py", "loc": 1}],
               "constraints": ["لا سطر آخر"], "memory_line_ar": "سطر ذاكرة"}, open(vj, "w"), ensure_ascii=False)
    json.dump({"status": "READY_FOR_CODE", "before_tag_exists": False, "commits_since_before": 0, "commits_since_base": 0}, open(nj, "w"))
    vc = cmd_verdict_check(argparse.Namespace(verdict=vj, id="E-8.1", floor="non-critical", repo=tmp))
    check("verdict_check_ok", vc["ok"] and vc["approve"], str(vc["problems"]))
    vc2 = cmd_verdict_check(argparse.Namespace(verdict=vj, id="E-8.1", floor="critical", repo=tmp))
    check("verdict_floor_enforced", not vc2["ok"])
    dl = os.path.join(tmp, "decisions.jsonl")
    ap = cmd_apply_decision(argparse.Namespace(handoff=h, id="E-8.1", model_tag="OPUS", model_name="opus", verdict_json=vj,
                                               next_status_json=nj, decisions_log=dl, run_id="selftest"))
    d3 = Doc(h)
    txt = "\n".join(d3.section(4))
    txt5 = "\n".join(d3.section(5))
    check("apply_decision", ap["applied"] and d3.read()["status"] == "READY_FOR_CODE" and "AUTO-DECIDED-OPUS: E-8.1" in txt
          and "OWNER-DECISION: E-8.1" not in txt and d3.markers(4)["decision_ids"] == ["OD-8.1", "DEC-1"]
          and "قرار تلقائي `E-8.1`" in txt5 and "اقتراح ذاكرة" in txt, str(ap))
    check("decision_recorded", decisions_has(dl, "027-ai-actions-core", "E-8.1") and not decisions_has(dl, "028-x", "E-8.1"))
    try:
        cmd_apply_decision(argparse.Namespace(handoff=h, id="E-8.1", model_tag="OPUS", model_name="opus", verdict_json=vj,
                                              next_status_json=nj, decisions_log=dl, run_id="selftest"))
        check("apply_twice_refused", False)
    except ToolError as exc:
        check("apply_twice_refused", "already" in str(exc) or "not found" in str(exc), str(exc))
    # status-diff
    b1, a1 = os.path.join(tmp, "b.md"), os.path.join(tmp, "a.md")
    open(b1, "wb").write("# H\r\nSTATUS READY_FOR_REVIEW\r\nx\r\n".encode())
    open(a1, "wb").write("# H\r\nSTATUS: READY_FOR_REVIEW\r\nx\r\n".encode())
    check("status_diff_ok", cmd_status_diff(argparse.Namespace(before=b1, after=a1))["ok"])
    open(a1, "wb").write("# H\r\nSTATUS: READY_FOR_REVIEW\r\ny\r\n".encode())
    check("status_diff_rejects_other_change", not cmd_status_diff(argparse.Namespace(before=b1, after=a1))["ok"])
    open(a1, "wb").write("# H\r\nSTATUS: DONE\r\nx\r\n".encode())
    check("status_diff_rejects_bad_value", not cmd_status_diff(argparse.Namespace(before=b1, after=a1))["ok"])
    # memory-check
    mb, ma = os.path.join(tmp, "mb.md"), os.path.join(tmp, "ma.md")
    open(mb, "w").write("a\nb\n")
    open(ma, "w").write("a\nb\nc\n")
    check("memory_add_one_ok", cmd_memory_check(argparse.Namespace(before=mb, after=ma, cap=80))["ok"])
    open(ma, "w").write("a\nc\nd\n")
    check("memory_missing_rejected", not cmd_memory_check(argparse.Namespace(before=mb, after=ma, cap=80))["ok"])
    open(ma, "w").write("a\nb\nc\nd\n")
    check("memory_two_added_rejected", not cmd_memory_check(argparse.Namespace(before=mb, after=ma, cap=80))["ok"])
    # classify-limit
    jl = os.path.join(tmp, "s.jsonl")
    open(jl, "w").write(json.dumps({"type": "result", "subtype": "error", "is_error": True,
                                    "result": "You've hit your usage limit. Your limit will reset at 7:30pm (UTC)."}) + "\n")
    pats = r"usage limit|rate limit|limit will reset|hit your limit|too many requests|\b429\b|overloaded"
    cl = cmd_classify_limit(argparse.Namespace(jsonl=jl, json=None, stderr=None, patterns=pats, grace_minutes=4))
    check("limit_detected_with_reset", cl["limited"] and cl["reset_at"] and cl["cooldown_until"], str(cl))
    open(jl, "w").write(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "done"}) + "\n")
    cl2 = cmd_classify_limit(argparse.Namespace(jsonl=jl, json=None, stderr=None, patterns=pats, grace_minutes=4))
    check("no_limit_on_success", not cl2["limited"])
    r1, _ = parse_reset("Try again in 5 minutes")
    check("reset_relative", r1 is not None and (r1 - dt.datetime.now().astimezone()).total_seconds() > 200)
    # decision-class
    never = r"ميزانية|نداء حي|live call|budget|خط الأساس|baseline reduction|حذف اختبار|تخطي اختبار|skip test|delete test|توسيع النطاق|خارج tasks\.md|push|merge|rebase"
    crit = r"أمن|أمان|مصادقة|صلاحي|محفظ|دفع|مدفوع|tenant|schema|\.env|عقود|contracts/|auth|security|permission|wallet|payment|\bpay\b"
    dc = cmd_decision_class(argparse.Namespace(text="هل نعدّل اختبار test_registry_v3 ليعدّ 11 أداة؟", text_file=None, never_re=never, critical_re=crit))
    check("class_non_critical", dc["class"] == "non-critical", str(dc))
    dc = cmd_decision_class(argparse.Namespace(text="تغيير جدول schema للمتجر", text_file=None, never_re=never, critical_re=crit))
    check("class_critical", dc["class"] == "critical")
    dc = cmd_decision_class(argparse.Namespace(text="ميزانية 20 نداء حي", text_file=None, never_re=never, critical_re=crit))
    check("class_never", dc["class"] == "never")
    # migration ops via ast
    mig_ok = os.path.join(tmp, "0001_ok.py")
    open(mig_ok, "w").write("from django.db import migrations, models\nclass Migration(migrations.Migration):\n    operations = [\n        migrations.CreateModel(name='A', fields=[]),\n        migrations.AddField(model_name='a', name='b', field=models.IntegerField()),\n    ]\n")
    mig_rm = os.path.join(tmp, "0002_rm.py")
    open(mig_rm, "w").write("from django.db import migrations\nclass Migration(migrations.Migration):\n    operations = [migrations.RemoveField(model_name='a', name='b')]\n")
    mig_py = os.path.join(tmp, "0003_py.py")
    open(mig_py, "w").write("from django.db import migrations\ndef f(a, s): pass\nclass Migration(migrations.Migration):\n    operations = [migrations.RunPython(f, migrations.RunPython.noop)]\n")
    check("ops_allowed", set(migration_ops(mig_ok)) <= ALLOWED_OPS, str(migration_ops(mig_ok)))
    check("ops_removefield_blocked", "RemoveField" in migration_ops(mig_rm) and not set(migration_ops(mig_rm)) <= ALLOWED_OPS)
    check("ops_runpython_blocked", "RunPython" in migration_ops(mig_py))
    for name, rx in SQL_FORBIDDEN:
        check(f"sql_forbidden[{name}]", rx.search({"DROP TABLE": "DROP TABLE x", "DROP COLUMN": "ALTER TABLE a DROP COLUMN b", "DROP SCHEMA": "drop schema s",
                                                   "TRUNCATE": "TRUNCATE a", "DELETE FROM": "DELETE FROM a", "RENAME": "ALTER TABLE a RENAME b TO c",
                                                   "ALTER COLUMN … TYPE": "ALTER TABLE a ALTER COLUMN b TYPE text"}[name]) is not None)
    check("sql_add_column_allowed", not any(rx.search('ALTER TABLE "a" ADD COLUMN "b" integer DEFAULT 0 NOT NULL; ALTER TABLE "a" ALTER COLUMN "b" DROP DEFAULT;') for _, rx in SQL_FORBIDDEN))
    # task_section
    tmd = os.path.join(tmp, "tasks.md")
    open(tmd, "w").write("## المهمة 8 — x\n- T060 a\n## المهمة 9 — y ⚠️ هجرة: `documents/0004`\n- T068 `documents/migrations/0004_x.py`\n## المهمة 10\n")
    check("task_section", "documents/0004" in task_section(tmd, 9) and "T060" not in task_section(tmd, 9))
    # stream helpers
    sj = os.path.join(tmp, "s2.jsonl")
    open(sj, "w").write(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "git.exe status"}}, {"type": "text", "text": "hello"}]}}) + "\n"
                        + json.dumps({"type": "result", "subtype": "success", "result": "FINAL TEXT", "is_error": False}) + "\n")
    check("stream_text", final_text(sj) == "FINAL TEXT")
    lv = os.path.join(tmp, "live.log")
    cmd_stream_format(argparse.Namespace(jsonl=sj, out=lv, follow=False, stop_flag=None, parent_pid=0))
    check("stream_format", "tool: Bash" in open(lv).read() and "RESULT" in open(lv).read())
    # accounts
    acc = os.path.join(tmp, "accounts.json")
    st = os.path.join(tmp, "accounts-state.json")
    json.dump({"accounts": [{"id": "a", "priority": 1, "config_dir": "~/.claude-a"}, {"id": "b", "priority": 2}, {"id": "c", "enabled": False}]}, open(acc, "w"))
    p = cmd_accounts_pick(argparse.Namespace(accounts=acc, state=st, model="opus", exclude=""))
    check("accounts_pick_first", p["found"] and p["id"] == "a" and p["config_dir"].endswith(".claude-a"), str(p))
    cmd_accounts_cooldown(argparse.Namespace(state=st, account="a", model="opus", until="", minutes=30, clear=False, touch=True, probe=False))
    p = cmd_accounts_pick(argparse.Namespace(accounts=acc, state=st, model="opus", exclude=""))
    check("accounts_pick_skips_cooling", p["found"] and p["id"] == "b", str(p))
    p = cmd_accounts_pick(argparse.Namespace(accounts=acc, state=st, model="sonnet", exclude=""))
    check("cooldown_is_per_model", p["id"] == "a")
    cmd_accounts_cooldown(argparse.Namespace(state=st, account="b", model="opus", until="", minutes=10, clear=False, touch=False, probe=False))
    p = cmd_accounts_pick(argparse.Namespace(accounts=acc, state=st, model="opus", exclude=""))
    check("accounts_all_cooling", not p["found"] and p["all_cooling"] and p["earliest_until"], str(p))
    p = cmd_accounts_pick(argparse.Namespace(accounts=os.path.join(tmp, "missing.json"), state=st, model="opus", exclude=""))
    check("accounts_default_when_missing", p["found"] and p["id"] == "default" and p["config_dir"] == "")
    sw = cmd_state_write(argparse.Namespace(path=os.path.join(tmp, "state.json"), set=["step=exec", "runs=3", "flag=true"], set_json=["acc={\"a\":1}"], reset=False))
    stt = load_json(os.path.join(tmp, "state.json"), {})
    check("state_write", sw["ok"] and stt["runs"] == 3 and stt["flag"] is True and stt["acc"] == {"a": 1})
    cmd_state_write(argparse.Namespace(path=os.path.join(tmp, "state.json"), set=["run_id=r2"], set_json=["stop_reason=null"], reset=True, unset=[]))
    stt = load_json(os.path.join(tmp, "state.json"), {})
    check("state_write_reset", stt.get("run_id") == "r2" and "runs" not in stt and "stop_reason" in stt and stt["stop_reason"] is None, str(stt))
    cmd_state_write(argparse.Namespace(path=os.path.join(tmp, "state.json"), set=[], set_json=[], reset=False, unset=["stop_reason"]))
    check("state_write_unset", "stop_reason" not in load_json(os.path.join(tmp, "state.json"), {}))
    sig = os.path.join(tmp, "signals", "resume-now")
    for acc_id in ("acc-x", "acc-y"):
        cmd_accounts_cooldown(argparse.Namespace(state=st, account=acc_id, model="opus", until="", minutes=30, clear=False, touch=False, probe=False))
    rr = cmd_accounts_resume(argparse.Namespace(state=st, account="acc-x", model="opus", signal=sig))
    sta = load_json(st, {})["accounts"]
    check("accounts_resume_one", rr["cleared"] and "opus" not in sta["acc-x"].get("cooldown", {}) and "opus" in sta["acc-y"]["cooldown"]
          and os.path.exists(sig), str(rr))
    cs = cmd_accounts_signal_consume(argparse.Namespace(state=st, signal=sig, model="opus"))
    check("signal_consume_tool", cs["consumed"] and cs["from"] == "accounts-resume" and not os.path.exists(sig) and "acc-y" in cs["cooling"], str(cs))
    open(sig, "w").close()
    cs = cmd_accounts_signal_consume(argparse.Namespace(state=st, signal=sig, model="opus"))
    check("signal_consume_touch_clears_model", cs["from"] == "touch" and cs["cleared_now"] and not any("opus" in v for v in cs["cooling"].values()), str(cs))
    try:
        cmd_accounts_resume(argparse.Namespace(state=st, account="../x", model="", signal=sig))
        check("accounts_resume_rejects_bad_id", False)
    except ToolError:
        check("accounts_resume_rejects_bad_id", not os.path.exists(sig))
    # next-status with a temporary git repo (Linux git in a temp dir only — never inside the project)
    git = shutil.which("git")
    if git:
        results.update(selftest_next_status(tmp, git))
    else:
        results["next_status[skipped]"] = {"ok": True, "info": "no git on PATH"}
    # 200 iterations on a 60KB file: identical results
    big = os.path.join(tmp, "BIG.md")
    filler = "".join(f"| 2026-11-26 | Code | سطر {i} | " + ("ملاحظة طويلة " * 8) + "|\r\n" for i in range(400))
    open(big, "wb").write((SAMPLE.replace("\n", "\r\n") + filler).encode("utf-8"))
    size = os.path.getsize(big)
    first = json.dumps([Doc(big).read(), Doc(big).markers(3), Doc(big).markers(4)], ensure_ascii=False, sort_keys=True)
    same = all(json.dumps([Doc(big).read(), Doc(big).markers(3), Doc(big).markers(4)], ensure_ascii=False, sort_keys=True) == first for _ in range(199))
    check("200_iterations_identical", same and size >= 60 * 1024, f"size={size}")
    results.update(selftest_v4(tmp))
    shutil.rmtree(tmp, ignore_errors=True)
    failed = [k for k, v in results.items() if not v["ok"]]
    return {"ok": not failed, "passed": len(results) - len(failed), "failed": failed, "details": {k: v for k, v in results.items() if not v["ok"]}}


def selftest_v4(tmp) -> dict:
    out = {}

    def ck(name, cond, info=""):
        out[f"v4:{name}"] = {"ok": bool(cond), "info": info}

    h = os.path.join(tmp, "V4.md")
    body = ("# HANDOFF — 027-x · المهمة 8: t\r\n\r\nSTATUS: READY_FOR_REVIEW\r\nالجولة: 1 · الفرع: `x` · القاعدة: `1234abcd`\r\n"
            "الوسمان: `rp/027-08-t-before` / `rp/027-08-t-after`\r\n\r\n## 1. المهمة\r\n\r\n### النطاق والملفات المتوقعة\r\n\r\n```\r\n"
            "src/{a,b}.py   (العمل)\r\napps/x/*.py   (x)\r\n```\r\n\r\n## 3. تقرير المنفّذ\r\n\r\nBLOCKED: x\r\n\r\n"
            "OWNER-DECISION: X-8.1 — سؤال؟\r\n- ما وجدته: `a:1`\r\n- الخيارات: (أ) (ب)\r\n- الموصى به: (أ) — سبب\r\n- الأثر إن اختير غيره: إعادة تخطيط\r\n"
            "- الملفات المعنية: `a:1`\r\n- حساس: لا\r\n\r\nOWNER-DECISION: X-8.2 — سؤال ناقص\r\n\r\nDEFERRED-OWNER: DO-8.1 — نشر\r\n"
            "FACT: حقيقة — دليل\r\n\r\n## 4. المراجعة\r\n\r\n## 5. السجل\r\n\r\n| الوقت | من | الانتقال | ملاحظة |\r\n|---|---|---|---|\r\n")
    open(h, "wb").write(body.encode("utf-8"))
    d = Doc(h)
    m = d.markers(3)
    ck("decision_complete", m["decision_complete"] == {"X-8.1": True, "X-8.2": False}, str(m["decision_complete"]))
    ck("deferred_owner", [x["id"] for x in m["deferred_owner"]] == ["DO-8.1"] and m["facts"] == 1)
    pats = scope_patterns(d)
    ck("scope_block", pats == ["src/a.py", "src/b.py", "apps/x/*.py"], str(pats))
    ck("glob", bool(glob_rx("apps/x/*.py").match("apps/x/y.py")) and not glob_rx("apps/x/*.py").match("apps/x/z/y.py")
       and bool(glob_rx("a/**").match("a/b/c")))
    inc, exc, bad = parse_sensitive_paths("!/tests/\n^apps/t/\n[bad\n")
    ck("sensitive_paths", len(inc) == 1 and len(exc) == 1 and len(bad) == 1
       and sensitive_path_hits(["apps/t/m.py", "apps/t/tests/x.py"], inc, exc) == [{"path": "apps/t/m.py", "pattern": "^apps/t/"}])
    ck("sensitive_tasks", parse_sensitive_tasks("028-x: 9, 17\n# c\n") == {"028-x": {9, 17}})
    pins = parse_pins("never_contains: a, b\nforbidden_domains_contains: p\nguard_test: x.py::t\n")
    ck("pins_parse", pins == {"never_contains": ["a", "b"], "forbidden_domains_contains": ["p"], "guard_test": ["x.py::t"]})
    mig = os.path.join(tmp, "0009_m.py")
    open(mig, "w").write("from django.db import migrations\n\n\ndef s(apps, se):\n    F = apps.get_model('a', 'F')\n"
                         "    F.objects.get_or_create(c=1)\n\n\nclass Migration(migrations.Migration):\n"
                         "    operations = [migrations.RunPython(s, migrations.RunPython.noop)]\n")
    ck("free_code_seed_ok", migration_free_code_check(mig)["problems"] == [])
    open(mig, "w").write("from django.db import migrations\n\n\ndef s(apps, se):\n    F = apps.get_model('a', 'Old')\n"
                         "    F.objects.all().delete()\n\n\nclass Migration(migrations.Migration):\n    operations = [migrations.RunPython(s)]\n")
    pr = " ".join(migration_free_code_check(mig)["problems"])
    ck("free_code_delete_rejected", "old" in pr and "بلا دالة عكس" in pr, pr)
    dl = os.path.join(tmp, "v4dec.jsonl")
    r = cmd_auto_rule(argparse.Namespace(handoff=h, kind="DENIED", id="X-8.1", section=3, reason=["حذف اختبار"], reasons_file="",
                                         status="", text="", decisions_log=dl, run_id="selftest", repo=tmp, git="git", timeout=5))
    m = Doc(h).markers(3)
    ck("auto_rule_denied", r["status"] == "READY_FOR_CODE" and "X-8.1" not in m["decision_ids"] and m["resolved_rule"], str(r))
    return out


def selftest_next_status(tmp, git) -> dict:
    out = {}
    repo = os.path.join(tmp, "repo")
    os.makedirs(repo)
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

    def g(*args):
        return subprocess.run([git, *args], cwd=repo, capture_output=True, text=True, env=env, check=True).stdout.strip()

    g("init", "-q", "-b", "main")
    open(os.path.join(repo, "a.txt"), "w").write("1\n")
    g("add", "a.txt")
    g("commit", "-q", "-m", "c1")
    accept_sha = g("rev-parse", "--short=8", "HEAD")

    def write_handoff(base, before="rp/027-08-x-before"):
        h = os.path.join(repo, "HANDOFF.md")
        open(h, "wb").write((f"# HANDOFF — 027-x · المهمة 8: t\r\n\r\nSTATUS: READY_FOR_REVIEW\r\nالجولة: 1 · الفرع: `main` · القاعدة: `{base}`\r\n"
                             f"الوسمان: `{before}` / `rp/027-08-x-after`\r\n\r\n## 5. السجل\r\n").encode("utf-8"))
        return h

    ns = lambda h: argparse.Namespace(handoff=h, repo=repo, git=git, timeout=30)
    # 1: no tag ⇒ CODE
    r = cmd_next_status(ns(write_handoff(accept_sha)))
    out["next_status[no_tag]"] = {"ok": r["status"] == "READY_FOR_CODE" and not r["before_tag_exists"], "info": str(r)}
    # 2: tag on HEAD, base = HEAD (the 7284acbf case) ⇒ CODE
    g("tag", "-a", "rp/027-08-x-before", "-m", "before")
    r = cmd_next_status(ns(write_handoff(accept_sha)))
    out["next_status[tag_on_head_base_head]"] = {"ok": r["status"] == "READY_FOR_CODE" and r["before_tag_exists"] and r["commits_since_before"] == 0, "info": str(r)}
    # 3: tag before the acceptance commit, base = HEAD ⇒ CODE
    open(os.path.join(repo, "rp.md"), "w").write("accept\n")
    g("add", "rp.md")
    g("commit", "-q", "-m", "chore(rp): accept")
    head2 = g("rev-parse", "--short=8", "HEAD")
    r = cmd_next_status(ns(write_handoff(head2)))
    out["next_status[tag_before_accept_base_head]"] = {"ok": r["status"] == "READY_FOR_CODE" and r["commits_since_before"] == 1 and r["commits_since_base"] == 0, "info": str(r)}
    # 4: tag + base, then a code commit ⇒ REVIEW
    open(os.path.join(repo, "code.py"), "w").write("x=1\n")
    g("add", "code.py")
    g("commit", "-q", "-m", "feat: code")
    r = cmd_next_status(ns(write_handoff(head2)))
    out["next_status[code_commit]"] = {"ok": r["status"] == "READY_FOR_REVIEW" and r["commits_since_base"] == 1, "info": str(r)}
    # 5: git failure ⇒ error, no value
    try:
        cmd_next_status(argparse.Namespace(handoff=write_handoff(head2), repo=repo, git=os.path.join(tmp, "no-such-git"), timeout=30))
        out["next_status[git_failure]"] = {"ok": False, "info": "no error raised"}
    except ToolError as exc:
        out["next_status[git_failure]"] = {"ok": True, "info": str(exc)[:80]}
    try:
        cmd_next_status(ns(write_handoff("deadbeef")))
        out["next_status[bad_base]"] = {"ok": False, "info": "no error raised"}
    except ToolError as exc:
        out["next_status[bad_base]"] = {"ok": True, "info": str(exc)[:80]}
    return out


# ══ v4: autonomous mode (handoff-loop.sh --autonomous) ═══════════════════════════════════════════════════════
# Everything below is used by the loop only in the autonomous mode, except P5-APPROVED-BY-OWNER (§4.1-6), which the
# dashboard writes for a non-autonomous run. No command here calls a model.
CONTROL_FILES = ("IMPLEMENTER_PLAYBOOK.md", "SENSITIVE_PATHS", "SENSITIVE_TASKS", "RED_LINE_PINS", "KNOWN_FLAKY")   # v4-fix4: + KNOWN_FLAKY
P5_APPROVED_RE = re.compile(MARK_PREFIX + r"P5-APPROVED-BY-(OWNER|DELEGATE)[\s*`_]*:[\s*`_]*(.*)$")
P5_ITEM_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*/[0-9]{4})@([0-9a-f]{12})")
P5_CLEARED_RE = re.compile(MARK_PREFIX + r"P5-CLEARED-BY-GUARD[\s*`_]*:")
SENSITIVE_LINE_RE = re.compile(r"^[\s>*_\-`]*حساس(?!ة)[\s*`_]*[:：][\s*`_]*(نعم|لا)")
SCOPE_TOKEN_RE = re.compile(r"(?:<[^<>/\n]*>|[^\s<])+")   # v4-fix4 §6: the first token of a scope part, <…> kept whole
SCOPE_HEAD_RE = re.compile(r"^#{2,4}\s*النطاق والملفات المتوقعة")
SCOPE_ADDED_RE = re.compile(r"^\s*>.*النطاق المضاف[\s*`_]*[:：][\s*`_]*([^\s`*]+)")
TEST_PATH_RE = re.compile(r"(^|/)tests?/|(^|/)test_[^/]+\.py$|(^|/)tests\.py$|\.(test|spec)\.[jt]sx?$")
PY_TEST_RE = re.compile(r"^apps/sharwa-saas/(.+/)?(test_[^/]+|tests)\.py$")
NET_MODULES = ("requests", "urllib", "http", "socket", "httpx", "aiohttp", "ftplib", "smtplib", "subprocess", "os", "shutil")
WRITE_CALLS = ("delete", "update", "raw", "execute", "executemany", "truncate", "bulk_update")
SEED_CALLS = ("create", "get_or_create", "update_or_create", "bulk_create")
AUTO_RULE_KINDS = ("MIGRATION-REJECTED", "GATE-FAILED", "DENIED", "DB-BACKUP-FAILED", "EXEC-ESCALATED")


def claude_dir(repo: str) -> str:
    return os.path.join(repo, ".claude")


def spec_dir(repo: str, spec: str) -> str:
    return os.path.join(repo, "apps", "sharwa-front", "specs", spec)


def read_text_file(path: str) -> str:
    with open(path, "rb") as fh:
        return fh.read().decode("utf-8", "replace").replace("\r\n", "\n")


def parse_sensitive_paths(text: str):
    """SENSITIVE_PATHS: one Python regular expression per line (re.search on a repo-relative path), '!' = exclude."""
    inc, exc, bad = [], [], []
    for n, ln in enumerate(text.split("\n"), 1):
        ln = ln.rstrip("\r")
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        neg = ln.startswith("!")
        pat = ln[1:] if neg else ln
        try:
            (exc if neg else inc).append((pat, re.compile(pat)))
        except re.error as exc_:
            bad.append({"line": n, "pattern": ln, "error": str(exc_)})
    return inc, exc, bad


def sensitive_path_hits(paths, inc, exc) -> list:
    out = []
    for p in paths:
        hit = next((pat for pat, rx in inc if rx.search(p)), None)
        if hit and not any(rx.search(p) for _, rx in exc):
            out.append({"path": p, "pattern": hit})
    return out


def parse_sensitive_tasks(text: str) -> dict:
    out = {}
    for ln in text.split("\n"):
        ln = ln.split("#", 1)[0].strip()
        m = re.match(r"^([0-9]{3}-[A-Za-z0-9][A-Za-z0-9_-]*)\s*:\s*(.*)$", ln)
        if m:
            out.setdefault(m.group(1), set()).update(int(x) for x in re.findall(r"[0-9]+", m.group(2)))
    return out


def brace_expand(pat: str) -> list:
    m = re.search(r"\{([^{}]*)\}", pat)
    if not m:
        return [pat]
    out = []
    for alt in m.group(1).split(","):
        out += brace_expand(pat[:m.start()] + alt.strip() + pat[m.end():])
    return out


def glob_rx(pat: str):
    pat = pat.strip().strip("`")
    while pat.startswith("./"):   # v4-fix2: only a literal "./" prefix (lstrip("./") turned ".claude/x" into "claude/x")
        pat = pat[2:]
    if pat.endswith("/"):
        return re.compile("^" + re.escape(pat))
    rx, i = "", 0
    while i < len(pat):
        c = pat[i]
        if pat.startswith("**", i):
            rx += ".*"
            i += 2
            if i < len(pat) and pat[i] == "/":
                i += 1
            continue
        if c == "<":                                  # v4-fix4 §6: <…> (no "/") matches one path segment piece
            j = pat.find(">", i + 1)
            if j > i + 1 and "/" not in pat[i + 1:j] and "<" not in pat[i + 1:j]:
                rx += "[^/]+"
                i = j + 1
                continue
        rx += "[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c)
        i += 1
    return re.compile("^" + rx + "$")


def scope_patterns(doc: "Doc"):
    """The «النطاق والملفات المتوقعة» block of §1: the first token of each line is a path pattern ({a,b} and *), the rest a
    comment. None when the block is missing or names no path."""
    s, e = doc.section_bounds(1)
    if s is None:
        return None
    start = next((i for i in range(s, e) if SCOPE_HEAD_RE.match(doc.lines[i])), None)
    if start is None:
        return None
    pats = []
    for i in range(start + 1, e):
        ln = doc.lines[i]
        if ln.startswith("#"):
            break
        t = ln.strip()
        if not t or t.startswith("```") or t.startswith(">"):
            continue
        t = re.sub(r"^[-*+]\s+", "", t)
        # v4-fix4 §6: «a · b · c   (comment)» names several paths; a <…> placeholder may hold spaces
        for part in t.split(" · "):
            m = SCOPE_TOKEN_RE.match(part.strip())
            tok = m.group(0).strip("`*") if m else ""
            if ("/" not in tok and "." not in tok) or tok.startswith("|"):
                break                                 # a comment (or a table row): no path in this part or after it
            for alt in brace_expand(tok):
                pats.append(alt)
    return pats or None


def handoff_added_scope(doc: "Doc") -> list:
    return [p for ln in doc.lines for m in [SCOPE_ADDED_RE.match(ln)] if m for p in [m.group(1).strip("`")] if valid_repo_path(p)]


def git_diff_entries(a, before: str, head: str = "HEAD") -> list:
    out = git_ok(["diff", "--name-status", "-M", before, head], a.repo, a.git, a.timeout)
    entries = []
    for ln in out.split("\n"):
        if not ln.strip():
            continue
        parts = ln.split("\t")
        st = parts[0][:1]
        if st == "R" and len(parts) >= 3:
            entries.append(("D", parts[1]))
            entries.append(("A", parts[2]))
        elif len(parts) >= 2:
            entries.append((st, parts[-1]))
    return entries


def existing_test_changes(a, before: str, entries) -> list:
    """Test files that existed at -before and lost or changed a line (a pure addition is not counted)."""
    out = []
    for st, path in entries:
        if st not in ("M", "D", "T") or not TEST_PATH_RE.search(path):
            continue
        rc, txt, _ = run_git(["diff", "-U0", before, "HEAD", "--", path], a.repo, a.git, a.timeout)
        removed = [ln for ln in txt.split("\n") if ln.startswith("-") and not ln.startswith("---")]
        if st == "D" or removed:
            out.append({"path": path, "status": st, "removed_lines": len(removed) if st != "D" else "all"})
    return out


def task_heading_and_section(tasks_md: str, task_no: int):
    sec = task_section(tasks_md, task_no) if os.path.isfile(tasks_md) else ""
    head = sec.split("\n", 1)[0] if sec else ""
    return head, sec


def cmd_sensitivity(a) -> dict:
    doc = Doc(a.handoff)
    info = doc.read()
    spec, task_no = info["spec"], info["task_no"]
    if not spec or not task_no:
        raise ToolError("HANDOFF.md first line names no spec / task number")
    cdir = claude_dir(a.repo)
    tasks_md = a.tasks_md or os.path.join(spec_dir(a.repo, spec), "tasks.md")
    reasons, notes = [], []
    head, sec = task_heading_and_section(tasks_md, task_no)
    planner = "missing"
    if not sec:
        reasons.append(f"المهمة {task_no} غير موجودة في tasks.md")
    else:
        sm = next((m for ln in sec.split("\n")[1:] for m in [SENSITIVE_LINE_RE.match(ln)] if m), None)
        if sm:
            planner = "yes" if sm.group(1) == "نعم" else "no"
        if "⚠" in head:
            reasons.append("عنوان المهمة في tasks.md يحمل ⚠️")
        if planner == "yes":
            reasons.append("سطر «حساس: نعم» تحت عنوان المهمة في tasks.md")
        whole = read_text_file(tasks_md)
        if planner == "missing" and any(SENSITIVE_LINE_RE.match(ln) for ln in whole.split("\n")):
            reasons.append("قاعدة الاحتياط: tasks.md يحمل أسطر «حساس:» والمهمة بلا سطر")
    st_path = os.path.join(cdir, "SENSITIVE_TASKS")
    if os.path.isfile(st_path):
        if task_no in parse_sensitive_tasks(read_text_file(st_path)).get(spec, set()):
            reasons.append(f"رقم المهمة في .claude/SENSITIVE_TASKS ({spec}: {task_no})")
    else:
        notes.append(".claude/SENSITIVE_TASKS غير موجود")
    if info["migration_mode"] == "allowed":
        reasons.append(f"MIGRATION: allowed ({', '.join(info['migration_items']) or '—'})")
    entries, diff_paths = [], []
    before = info["before_tag"]
    if before and tag_exists(before, a.repo, a.git, a.timeout):
        entries = git_diff_entries(a, before)
        diff_paths = sorted({p for _, p in entries})
        migs = [p for p in diff_paths if re.search(r"(^|/)migrations/", p)]
        if migs:
            reasons.append(f"ملف تحت */migrations/ في الفرق: {', '.join(migs[:4])}")
        sp_path = os.path.join(cdir, "SENSITIVE_PATHS")
        if os.path.isfile(sp_path):
            inc, exc, bad = parse_sensitive_paths(read_text_file(sp_path))
            hits = sensitive_path_hits(diff_paths, inc, exc)
            if hits:
                reasons.append("الفرق يمسّ مساراً حساساً: " + ", ".join(f"{h['path']} ({h['pattern']})" for h in hits[:5]))
            if bad:
                reasons.append(f"SENSITIVE_PATHS: {len(bad)} نمط لا يُترجَم")
        else:
            reasons.append(".claude/SENSITIVE_PATHS غير موجود")
        tc = existing_test_changes(a, before, entries)
        if tc:
            reasons.append("سطر محذوف أو مغيَّر في ملف اختبار قائم: " + ", ".join(x["path"] for x in tc[:5]))
    else:
        notes.append(f"وسم -before {before or '—'} غير موجود: فحوص الفرق مؤجلة")
    sens_dec = [r.get("id") for r in read_records(a.decisions_log) if same_task(r.get("task_key"), info["task_key"])
                and r.get("sensitive") is True and str(r.get("by") or "").startswith("AUTO-")] if a.decisions_log else []
    if sens_dec:
        reasons.append("قرار آلي موسوم «حساس» في المهمة: " + ", ".join(sorted(set(map(str, sens_dec)))))
    if a.escalated:
        reasons.append("المنفّذ صُعِّد (EXEC-ESCALATED)")
    if scope_patterns(doc) is None:
        reasons.append("كتلة «النطاق والملفات المتوقعة» في §1 مفقودة أو لا تُحلَّل")
    res = {"sensitive": bool(reasons), "reasons": reasons, "notes": notes, "spec": spec, "task_no": task_no,
           "planner": planner, "diff_files": len(diff_paths)}
    if getattr(a, "write", 0):
        s4, e4 = doc.section_bounds(4)
        if s4 is not None:
            text = (f"> **الحساسية (الحلقة، بلا نموذج، {now_text()}):** " + ("حساسة — " + "؛ ".join(reasons) if reasons else "غير حساسة")
                    + (" · " + "؛ ".join(notes) if notes else ""))
            old_i = next((i for i in range(s4, e4) if doc.lines[i].startswith("> **الحساسية (الحلقة")), None)
            if old_i is not None:
                doc.lines[old_i] = text
            else:
                doc.lines[s4:s4] = ["", text]
            doc.write()
            res["written"] = True
    return res


# ── regression summaries (labels) ──
def summary_labels(path: str) -> dict:
    """label → {status, ran, ok} from a run-baseline summary.tsv."""
    text = read_text_file(path).replace("\ufeff", "")
    out = {}
    for ln in text.split("\n"):
        ln = ln.strip("\r")
        if not ln.strip() or ln.lower().startswith("label\t") or ln.strip() == "DONE":
            continue
        cells = (ln.split("\t") + ["", "", "", "", ""])[:5]
        m = re.search(r"Ran (\d+) test", cells[3])
        out[cells[0].strip()] = {"status": cells[1].strip(), "ran": int(m.group(1)) if m else 0,
                                 "ok": cells[1].strip() == "exit=0" and cells[4].strip().startswith("OK")}
    return out


def companion(a, spec, task_no, role):
    path = os.path.join(a.repo, ".claude", "logs", "regression", f"{spec}-t{task_no}-{role}.json")
    try:
        rec = load_json(path, None)
    except ToolError:
        rec = None
    return rec if isinstance(rec, dict) else None, path


def companion_summary(rec):
    if not rec or not rec.get("outdir"):
        return ""
    try:
        return os.path.join(win_to_wsl(rec["outdir"]), "summary.tsv")
    except ToolError:
        return ""


def spec_companions(a, spec):
    folder = os.path.join(a.repo, ".claude", "logs", "regression")
    out = []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        m = re.match(re.escape(spec) + r"-t([0-9]+)-(exec|review)\.json$", name)
        if not m:
            continue
        try:
            r = load_json(os.path.join(folder, name), None)
        except ToolError:
            continue
        if isinstance(r, dict):
            r["_task"], r["_role"] = int(m.group(1)), m.group(2)
            out.append(r)
    return out


def accepted_path(repo):
    return os.path.join(repo, ".claude", "logs", "accepted-regression.json")


def baseline_readme_tests(repo, spec) -> int:
    p = os.path.join(spec_dir(repo, spec), "baseline", "README.md")
    if not os.path.isfile(p):
        return 0
    for ln in read_text_file(p).split("\n"):
        if "الاختبارات" in ln and ln.lstrip().startswith("|"):
            m = re.search(r"\*\*([0-9][0-9,]*)\*\*", ln)
            if m:
                return int(m.group(1).replace(",", ""))
    return 0


def accepted_floor(a, spec, task_no) -> dict:
    """The last accepted regression of the spec: .claude/logs/accepted-regression.json (written by the loop at every
    acceptance); else baseline/README.md for the count and the newest DONE full review regression of an earlier task
    for the labels (the stricter of the two counts)."""
    rec = (load_json(accepted_path(a.repo), {}) or {}).get(spec) if os.path.isfile(accepted_path(a.repo)) else None
    if isinstance(rec, dict) and rec.get("labels"):
        return {"tests": int(rec.get("tests") or 0), "labels": list(rec.get("labels") or []), "source": f"accepted-regression.json (المهمة {rec.get('task')})"}
    best = None
    for r in spec_companions(a, spec):
        if r["_role"] != "review" or r["_task"] >= task_no or not flags_full(r.get("flags", ""))[0]:
            continue
        sp = companion_summary(r)
        if sp and os.path.isfile(sp) and summary_counts(sp)["done"]:
            if best is None or r["_task"] > best[0]:
                best = (r["_task"], sp)
    readme = baseline_readme_tests(a.repo, spec)
    if best:
        labels = summary_labels(best[1])
        ran = sum(v["ran"] for v in labels.values())
        return {"tests": max(readme, ran), "labels": sorted(labels), "source": f"README={readme} · r{spec[:3]}t{best[0]}-review={ran}"}
    return {"tests": readme, "labels": [], "source": f"README={readme} (لا انحدار مراجع سابق)"}


def cmd_accepted_record(a) -> dict:
    info = Doc(a.handoff).read()
    spec, task_no = info["spec"], info["task_no"]
    if a.task_no:
        task_no = a.task_no
    rec, _ = companion(a, spec, task_no, a.role)
    sp = companion_summary(rec)
    if not sp or not os.path.isfile(sp):
        raise ToolError(f"no summary.tsv for {spec} task {task_no} ({a.role})")
    labels = summary_labels(sp)
    data = load_json(accepted_path(a.repo), {}) if os.path.isfile(accepted_path(a.repo)) else {}
    data[spec] = {"spec": spec, "task": task_no, "role": a.role, "tests": sum(v["ran"] for v in labels.values()),
                  "labels": sorted(labels), "head": rec.get("head"), "outdir": rec.get("outdir"), "ts": now_iso()}
    os.makedirs(os.path.dirname(accepted_path(a.repo)), exist_ok=True)
    atomic_write_bytes(accepted_path(a.repo), dump_json(data))
    return {"ok": True, "tests": data[spec]["tests"], "labels": len(labels), "task": task_no}


def cmd_gate_register(a) -> dict:
    info = Doc(a.handoff).read()
    spec, task_no = info["spec"], info["task_no"]
    if not SPEC_STRICT_RE.match(spec or "") or not task_no:
        raise ToolError("HANDOFF.md first line names no valid spec / task number")
    if a.kind != "build":
        raise ToolError("--kind must be build")
    head = git_ok(["rev-parse", "HEAD"], a.repo, a.git, a.timeout).strip()
    path = os.path.join(a.repo, ".claude", "logs", "regression", f"{spec}-t{task_no}-build.json")
    rec = {"spec": spec, "task": task_no, "kind": "build", "rc": int(a.rc), "head": head, "log": a.log or "",
           "summary": (a.summary or "")[:400], "registered_at": now_iso()}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    atomic_write_bytes(path, dump_json(rec))
    return {"ok": True, "file": path, **rec}


def label_covers(dotted: str, labels: dict) -> bool:
    return any((lb == dotted or lb.startswith(dotted + ".")) and v["ok"] for lb, v in labels.items())


def regression_for(a, spec, task_no, roles=("review", "exec")):
    """(record, summary path, labels) of the newest registered full regression of this task among roles; else of the
    spec (newest DONE full run)."""
    cands = []
    for role in roles:
        rec, _ = companion(a, spec, task_no, role)
        if rec:
            cands.append(rec)
    if not cands:
        cands = [r for r in spec_companions(a, spec) if flags_full(r.get("flags", ""))[0]]
    cands.sort(key=lambda r: float(r.get("launched_epoch") or 0), reverse=True)
    for rec in cands:
        sp = companion_summary(rec)
        if sp and os.path.isfile(sp) and summary_counts(sp)["done"]:
            return rec, sp, summary_labels(sp)
    return (cands[0] if cands else None), "", {}


def parse_pins(text: str) -> dict:
    pins = {"never_contains": [], "forbidden_domains_contains": [], "guard_test": []}
    for ln in text.split("\n"):
        ln = ln.strip()
        if not ln or ln.startswith("#") or ":" not in ln:
            continue
        k, v = ln.split(":", 1)
        k = k.strip()
        if k in ("never_contains", "forbidden_domains_contains"):
            pins[k] += [x.strip() for x in v.split(",") if x.strip()]
        elif k == "guard_test":
            pins[k].append(v.strip())
    return pins


def py_defines(src: str, name: str) -> bool:
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return False
    return any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name for n in ast.walk(tree))


PINS_PY = ("import json, sys\nsys.path.insert(0, '.')\nfrom ai_actions.core import policy as p\n"
           "print('PINS-JSON ' + json.dumps({'never': sorted(p.NEVER), 'forbidden_domains': sorted(p.FORBIDDEN_DOMAINS)}))\n")


def cmd_pins_check(a) -> dict:
    """§8: policy.NEVER / FORBIDDEN_DOMAINS still contain the pinned names; every guard_test exists at HEAD (file and
    function) and passed in the last registered full regression. No model, read-only."""
    problems, out = [], {}
    pin_file = os.path.join(claude_dir(a.repo), "RED_LINE_PINS")
    if not os.path.isfile(pin_file):
        return {"ok": False, "problems": [".claude/RED_LINE_PINS غير موجود"]}
    pins = parse_pins(read_text_file(pin_file))
    out["pins"] = pins
    py = os.path.join(a.repo, a.python)
    try:
        p = subprocess.run([py, "-X", "utf8", "-B", "-c", PINS_PY], cwd=os.path.join(a.repo, a.manage_dir), capture_output=True,
                           timeout=a.py_timeout)
        txt = (p.stdout or b"").decode("utf-8", "replace").replace("\r", "")
        line = next((ln for ln in txt.split("\n") if ln.startswith("PINS-JSON ")), "")
        if p.returncode != 0 or not line:
            problems.append(f"استيراد ai_actions.core.policy فشل (exit {p.returncode}): {(p.stderr or b'').decode('utf-8', 'replace').strip()[-200:]}")
        else:
            got = json.loads(line[len("PINS-JSON "):])
            out["never"], out["forbidden_domains"] = got["never"], got["forbidden_domains"]
            miss = [x for x in pins["never_contains"] if x not in got["never"]]
            missf = [x for x in pins["forbidden_domains_contains"] if x not in got["forbidden_domains"]]
            if miss:
                problems.append(f"policy.NEVER فقد: {', '.join(miss)}")
            if missf:
                problems.append(f"policy.FORBIDDEN_DOMAINS فقد: {', '.join(missf)}")
    except subprocess.TimeoutExpired:
        problems.append(f"استيراد policy تجاوز {a.py_timeout}ث")
    except (FileNotFoundError, OSError) as exc:
        problems.append(f"python غير موجود: {py} ({exc.__class__.__name__})")
    info = Doc(a.handoff).read()
    spec, task_no = info["spec"], info["task_no"] or 0
    rec, sp, labels = regression_for(a, spec, task_no, tuple(x for x in (a.role or "review,exec").split(",") if x))
    out["regression"] = {"outdir": (rec or {}).get("outdir"), "head": (rec or {}).get("head"), "labels": len(labels)}
    for g in pins["guard_test"]:
        if "::" not in g:
            problems.append(f"guard_test بلا «::»: {g}")
            continue
        path, fn = g.split("::", 1)
        rc, src, err = run_git(["show", f"HEAD:{path}"], a.repo, a.git, a.timeout)
        if rc != 0:
            problems.append(f"guard_test مفقود عند HEAD: {path}")
            continue
        if not py_defines(src, fn):
            problems.append(f"guard_test {fn} غير معرَّف في {path} عند HEAD")
            continue
        dotted = re.sub(r"\.py$", "", path[len("apps/sharwa-saas/"):] if path.startswith("apps/sharwa-saas/") else path).replace("/", ".")
        if not labels:
            if getattr(a, "allow_no_regression", 0) and not rec:
                out.setdefault("notes", []).append(f"لا انحدار مسجَّل بعد للمواصفة: نجاح {fn} يُفحص بعد أول انحدار")
            else:
                problems.append(f"لا انحدار مسجَّل مكتمل يثبت نجاح {fn}")
        elif not label_covers(dotted, labels):
            problems.append(f"guard_test {fn}: التسمية {dotted} ليست ناجحة في آخر انحدار مسجَّل")
    return {"ok": not problems, "problems": problems, **out}


def cmd_gate_check(a) -> dict:
    """§5.3 — the automatic gate of a task without an independent reviewer. No model. Every item carries its reason."""
    doc = Doc(a.handoff)
    info = doc.read()
    spec, task_no = info["spec"], info["task_no"]
    items = {}

    def put(n, ok, why):
        items[n] = {"ok": bool(ok), "reason": why}

    rc, st, _ = run_git(["status", "--porcelain"], a.repo, a.git, a.timeout)
    before, base = info["before_tag"], info["base"]
    before_ok = bool(before) and tag_exists(before, a.repo, a.git, a.timeout)
    anc = rc_ok = False
    if base:
        r2, _, _ = run_git(["merge-base", "--is-ancestor", base, "HEAD"], a.repo, a.git, a.timeout)
        anc = r2 == 0
    clean = rc == 0 and not st.strip()
    put(1, clean and anc and before_ok, "؛ ".join(x for x, bad in (("الشجرة غير نظيفة", not clean), ("HEAD لا ينحدر من القاعدة", not anc),
                                                                   (f"وسم {before or '-before'} مفقود", not before_ok)) if bad) or "نظيفة · تنحدر من القاعدة · الوسم موجود")
    head = git_ok(["rev-parse", "HEAD"], a.repo, a.git, a.timeout).strip()
    rec, _ = companion(a, spec, task_no, "exec")
    sp = companion_summary(rec)
    labels = {}
    drift = {}                                        # v4-fix4 §2: item → files of an accepted documentation drift
    reg_ok, reg_files = doc_drift(a, rec.get("head"), head, spec, a.timeout) if rec and rec.get("head") != head else (rec is not None, [])
    if rec and rec.get("head") != head and reg_ok:
        drift[2] = reg_files
    if not rec:
        put(2, False, "لا انحدار مسجَّل للمنفّذ في هذه المهمة")
    elif rec.get("head") != head and not reg_ok:
        put(2, False, f"الانحدار المسجَّل عند {str(rec.get('head'))[:12]} لا عند HEAD {head[:12]}"
                      + (f" — والفرق ليس انحرافاً وثائقياً: {', '.join(reg_files[:4])}" if reg_files else ""))
    elif not flags_full(rec.get("flags", ""))[0]:
        put(2, False, "الانحدار المسجَّل ليس حزمة كاملة (-ToolsOff بلا -Only ولا -Labels)")
    elif not sp or not os.path.isfile(sp) or not summary_counts(sp)["done"]:
        put(2, False, "summary.tsv مفقود أو بلا DONE")
    else:
        c = summary_counts(sp)["counts"]
        labels = summary_labels(sp)
        floor = accepted_floor(a, spec, task_no)
        lost = sorted(set(floor["labels"]) - set(labels))
        bad = []
        if c["nonzero"]:
            bad.append(f"nonzero={c['nonzero']}")
        if c["TIMEOUT"]:
            bad.append(f"timeout={c['TIMEOUT']}")
        if c["ran"] < floor["tests"]:
            bad.append(f"الاختبارات {c['ran']} < آخر عدد مقبول {floor['tests']} ({floor['source']})")
        if lost:
            bad.append(f"تسميات اختفت: {', '.join(lost[:5])}{' …' if len(lost) > 5 else ''}")
        put(2, not bad, "؛ ".join(bad) or f"nonzero=0 · timeout=0 · {c['ran']} ≥ {floor['tests']} · لا تسمية اختفت ({len(labels)} أمراً)"
            + (f" · مسجَّل عند {str(rec.get('head'))[:12]}، doc drift to {head[:12]}: {', '.join(drift[2])}" if 2 in drift else ""))
    entries = git_diff_entries(a, before) if before_ok else []
    paths = sorted({p for s_, p in entries if s_ != "D"} | {p for s_, p in entries if s_ == "D"})
    new_tests = sorted({p for s_, p in entries if s_ == "A" and PY_TEST_RE.match(p)})
    uncovered = []
    for p in new_tests:
        dotted = re.sub(r"\.py$", "", p[len("apps/sharwa-saas/"):]).replace("/", ".")
        if not label_covers(dotted, labels):
            uncovered.append(dotted)
    put(3, before_ok and not uncovered, (f"اختبار جديد لا يشغّله المشغّل: {', '.join(uncovered)}" if uncovered else
                                         f"كل ملف اختبار جديد ({len(new_tests)}) يظهر بتسمية ناجحة") if before_ok else "لا وسم -before")
    brec = load_json(os.path.join(a.repo, ".claude", "logs", "regression", f"{spec}-t{task_no}-build.json"), None)
    b_at = isinstance(brec, dict) and brec.get("head") == head
    if isinstance(brec, dict) and not b_at and brec.get("head"):
        b_ok, b_files = doc_drift(a, brec.get("head"), head, spec, a.timeout)
        if b_ok:
            b_at, drift[4] = True, b_files
    b_good = b_at and brec.get("rc") == 0
    put(4, b_good,
        ("بناء مسجَّل عند HEAD بـ rc=0" if 4 not in drift else
         f"بناء مسجَّل بـ rc=0 عند {str(brec.get('head'))[:12]}، doc drift to {head[:12]}: {', '.join(drift[4])}") if b_good else
        ("لا بناء مسجَّل (gate-register --kind build)" if not isinstance(brec, dict) else f"البناء المسجَّل rc={brec.get('rc')} عند {str(brec.get('head'))[:12]}"))
    pats = scope_patterns(doc)
    added = handoff_added_scope(doc)
    perm = [f"apps/sharwa-front/specs/{spec}/tasks.md", f"apps/sharwa-front/specs/{spec}/baseline/**", "**/restore-points.md", "restore-points.md"]
    rxs = [glob_rx(p) for p in (pats or []) + added + perm]
    outside = [p for p in paths if not any(rx.match(p) for rx in rxs)]
    if pats is None:
        put(5, False, "كتلة «النطاق والملفات المتوقعة» مفقودة أو لا تُحلَّل")
    else:
        put(5, not outside, f"خارج النطاق: {', '.join(outside[:6])}{' …' if len(outside) > 6 else ''}" if outside else
            f"{len(paths)} مساراً كلها في النطاق ({len(pats)} نمطاً + {len(added)} مضافاً)")
    tc = existing_test_changes(a, before, entries) if before_ok else []
    put(6, not tc, "سطر محذوف أو مغيَّر في: " + ", ".join(x["path"] for x in tc[:5]) if tc else "لا تعديل على اختبار قائم")
    m3, m4 = doc.markers(3), doc.markers(4)
    open_m = [f"{m['kind']} {m['id']}".strip() for m in m3["markers"] + m4["markers"]]
    prog = {}
    tasks_md = os.path.join(spec_dir(a.repo, spec), "tasks.md")
    try:
        prog = tasks_progress_parse(read_text_file(tasks_md), int(task_no))
    except (ValueError, OSError) as exc:
        prog = {"error": str(exc)}
    undone = [x.get("id") or x.get("text", "")[:30] for x in prog.get("items", []) if not x.get("done")]
    mig_bad = ""
    if a.migration_report:
        mr = load_json(a.migration_report, None)
        if not isinstance(mr, dict) or not (mr.get("allowed") or mr.get("approved_all")):
            mig_bad = "مرشّح الهجرات غير راضٍ: " + "؛ ".join((mr or {}).get("reasons") or ["تقرير مفقود"])[:300]
    elif any(re.search(r"(^|/)migrations/[^/]+\.py$", p) and not p.endswith("__init__.py") for p in paths):
        mig_bad = "ملف هجرة في الفرق بلا تقرير مرشّح"
    bad7 = []
    if open_m:
        bad7.append("علامات مفتوحة: " + ", ".join(open_m[:5]))
    if "error" in prog:
        bad7.append(f"tasks.md: {prog['error']}")
    elif undone:
        bad7.append(f"بنود غير معلَّمة [x]: {', '.join(map(str, undone[:6]))}")
    if mig_bad:
        bad7.append(mig_bad)
    put(7, not bad7, "؛ ".join(bad7) or f"لا علامة مفتوحة · {prog.get('items_done')}/{prog.get('items_total')} بنداً [x] · مرشّح الهجرات راضٍ")
    pc = cmd_pins_check(argparse.Namespace(repo=a.repo, handoff=a.handoff, git=a.git, timeout=a.timeout, python=a.python,
                                           manage_dir=a.manage_dir, py_timeout=a.py_timeout, role="exec"))
    put(8, pc["ok"], "؛ ".join(pc["problems"]) or "ثوابت الخطوط الحمراء سليمة")
    failed = [f"{n}: {v['reason']}" for n, v in sorted(items.items()) if not v["ok"]]
    out = {"ok": not failed, "failed": failed, "items": items, "head": head, "diff_files": len(paths)}
    if drift:                                         # v4-fix4 §2: the files of the accepted drift, per item
        out["drift"] = sorted({f for fs in drift.values() for f in fs})
        out["drift_items"] = {str(k): v for k, v in sorted(drift.items())}
    return out


# ── migrations: auto mode, the RunPython / RunSQL pre-check, approvals bound to sha256 ──
def _attr_chain(node) -> list:
    out = []
    while isinstance(node, ast.Attribute):
        out.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        out.append(node.id)
    return list(reversed(out))


def _receiver_name(node):
    """The Name at the root of a call chain such as M.objects.filter(...).delete()."""
    while True:
        if isinstance(node, ast.Call):
            node = node.func
        elif isinstance(node, ast.Attribute):
            node = node.value
        elif isinstance(node, ast.Subscript):
            node = node.value
        else:
            break
    return node.id if isinstance(node, ast.Name) else None


def _get_model_name(call) -> str:
    """apps.get_model('app', 'Model') / apps.get_model('app.Model') → 'model' (lower), else ''."""
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "get_model"):
        return ""
    vals = [x.value for x in call.args if isinstance(x, ast.Constant) and isinstance(x.value, str)]
    if len(vals) == 2:
        return vals[1].lower()
    if len(vals) == 1 and "." in vals[0]:
        return vals[0].split(".", 1)[1].lower()
    return ""


def migration_free_code_check(path: str) -> dict:
    """§4.1 pre-model rejection (no call): free code that writes outside what the migration creates or seeds,
    truncates, reaches os/subprocess/network, or has no reverse."""
    src = read_text_file(path)
    tree = ast.parse(src, filename=path)
    problems, funcs, created = [], {}, set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs[node.name] = node
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [x.name for x in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for nm in names:
                if nm.split(".")[0] in NET_MODULES:
                    problems.append(f"استيراد {nm} (os/subprocess/شبكة)")
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _attr_chain(node.func)[-1:] == ["CreateModel"]:
            for kw in node.keywords:
                if kw.arg == "name" and isinstance(kw.value, ast.Constant):
                    created.add(str(kw.value.value).lower())
            if node.args and isinstance(node.args[0], ast.Constant):
                created.add(str(node.args[0].value).lower())
    if re.search(r"truncate", src, re.I):
        problems.append("truncate")
    ops = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _attr_chain(node.func)[-1:] in (["RunPython"], ["RunSQL"]):
            ops.append(node)
    for op in ops:
        kind = _attr_chain(op.func)[-1]
        args = list(op.args)
        kws = {k.arg: k.value for k in op.keywords}
        if kind == "RunSQL":
            sql = args[0] if args else kws.get("sql")
            rev = args[1] if len(args) > 1 else kws.get("reverse_sql")
            if rev is None:
                problems.append("RunSQL بلا reverse_sql")
            text = " ".join(str(x.value) for x in ast.walk(sql) if isinstance(x, ast.Constant) and isinstance(x.value, str)) if sql is not None else ""
            if re.search(r"\b(UPDATE|DELETE|TRUNCATE)\b", text, re.I):
                problems.append("RunSQL يكتب بـ UPDATE/DELETE/TRUNCATE (SQL خام)")
            continue
        fwd = args[0] if args else kws.get("code")
        rev = args[1] if len(args) > 1 else kws.get("reverse_code")
        fwd_name = fwd.id if isinstance(fwd, ast.Name) else ""
        noop = rev is not None and _attr_chain(rev)[-1:] == ["noop"]
        if rev is None:
            problems.append(f"RunPython({fwd_name or '?'}) بلا دالة عكس")
        bodies = [(fwd_name, funcs.get(fwd_name))]
        if isinstance(rev, ast.Name):
            bodies.append((rev.id, funcs.get(rev.id)))
        if fwd_name and fwd_name not in funcs:
            problems.append(f"دالة RunPython {fwd_name} غير معرَّفة في الملف")
        uses_goc = False
        for fname, fn in bodies:
            if fn is None:
                continue
            models, seeded = {}, set()
            for st in ast.walk(fn):
                if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                    mn = _get_model_name(st.value)
                    if mn:
                        models[st.targets[0].id] = mn
            for st in ast.walk(fn):
                if isinstance(st, ast.Call) and isinstance(st.func, ast.Attribute) and st.func.attr in SEED_CALLS:
                    r = _receiver_name(st.func)
                    if r in models:
                        seeded.add(models[r])
                    if st.func.attr == "get_or_create":
                        uses_goc = True
            for st in ast.walk(fn):
                if isinstance(st, ast.Attribute) and isinstance(st.value, ast.Name) and st.value.id in ("os", "subprocess", "socket", "requests", "urllib", "httpx", "shutil"):
                    problems.append(f"{fname}: {st.value.id}.{st.attr}")
                if isinstance(st, ast.Call) and isinstance(st.func, ast.Attribute) and st.func.attr in WRITE_CALLS:
                    r = _receiver_name(st.func)
                    mn = models.get(r, "")
                    if st.func.attr in ("raw", "execute", "executemany", "truncate"):
                        problems.append(f"{fname}: .{st.func.attr}( (SQL خام)")
                    elif not mn:
                        problems.append(f"{fname}: .{st.func.attr}( على مستقبِل غير معروف")
                    elif mn not in created and mn not in seeded:
                        problems.append(f"{fname}: .{st.func.attr}( على النموذج {mn} الذي لم تنشئه الهجرة ولم تزرعه دالتها")
        if noop and not uses_goc:
            problems.append(f"RunPython({fwd_name or '?'}) عكسه noop والأمام ليس get_or_create")
    return {"problems": sorted(set(problems)), "created": sorted(created), "functions": sorted(funcs)}


def handoff_p5_approvals(doc: "Doc") -> dict:
    """{'owner': {key: sha12}, 'delegate': {key: sha12}, 'delegate_model': str} from the §3 P5-APPROVED-BY-* lines."""
    out = {"owner": {}, "delegate": {}, "cleared": False}
    s, e = doc.section_bounds(3)
    for i in range(s or 0, e if s is not None else 0):
        m = P5_APPROVED_RE.match(doc.lines[i])
        if m:
            for key, sha in P5_ITEM_RE.findall(m.group(2)):
                out[m.group(1).lower()][key] = sha
        if P5_CLEARED_RE.match(doc.lines[i]):
            out["cleared"] = True
    return out


def migration_files_since(a, before: str) -> list:
    entries = git_diff_entries(a, before) + [("A", ln.strip()) for ln in git_ok(["ls-files", "--others", "--exclude-standard"], a.repo, a.git, a.timeout).split("\n") if ln.strip()]
    out, seen = [], set()
    for st, path in entries:
        m = MIG_PATH_RE.search(path)
        if not m or path.endswith("__init__.py") or path in seen:
            continue
        seen.add(path)
        full = os.path.join(a.repo, path)
        out.append({"path": path, "status": st, "key": f"{m.group(1)}/{m.group(2)}", "sha256": file_sha(full) if os.path.exists(full) else ""})
    return out


def cmd_migration_verdict_check(a) -> dict:
    raw = read_text_file(a.verdict)
    data = None
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and data.get("type") == "result" and isinstance(data.get("result"), str):
            data = extract_json(data["result"])
    except ValueError:
        data = extract_json(raw)
    if not isinstance(data, dict):
        return {"ok": False, "approve": False, "verdict": "INVALID", "problems": ["no JSON object in the arbiter output"]}
    problems = []
    v = data.get("verdict")
    if v not in ("APPROVE", "REJECT"):
        problems.append("verdict must be APPROVE or REJECT")
    if not isinstance(data.get("writes"), list):
        problems.append("writes must be a list of tables")
    if not isinstance(data.get("reverse_scope"), str) or not data.get("reverse_scope", "").strip():
        problems.append("reverse_scope missing")
    if not isinstance(data.get("conditions", []), list):
        problems.append("conditions must be a list")
    ev = data.get("evidence")
    if not isinstance(ev, list) or not ev:
        problems.append("evidence must be a non-empty list")
    else:
        for e in ev:
            f = str((e or {}).get("file", "") if isinstance(e, dict) else e).split(":")[0].replace("\\", "/")
            if not f or not os.path.exists(os.path.join(a.repo, f)):
                problems.append(f"evidence file does not exist: {f or '—'}")
    ok = not problems
    return {"ok": ok, "approve": ok and v == "APPROVE", "verdict": v if v in ("APPROVE", "REJECT") else "INVALID",
            "problems": problems, "data": data}


def close_p5_stop_point(doc: "Doc", word: str) -> int:
    s, e = doc.section_bounds(3)
    for i in range(s or 0, e if s is not None else 0):
        m = MARK_RE.match(doc.lines[i])
        if m and m.group(1) == "STOP-POINT":
            idm = ID_RE.match(m.group(2))
            if (idm and idm.group(1) == "P-5") or stop_point_is_migration(idm.group(1) if idm else "", doc.lines[i]):
                return i
    return -1


def cmd_p5_files(a) -> dict:
    """Read-only, for the dashboard: the migration files since the -before tag with sha256[:12], the open migration
    STOP-POINT and the P5-APPROVED-BY-* / P5-CLEARED-BY-GUARD lines of §3."""
    doc = Doc(a.handoff)
    info = doc.read()
    m3 = doc.markers(3)
    out = {"stop_point_migration": m3["stop_point_migration"], "p5": m3["p5"], "files": [], "before_tag": info["before_tag"]}
    if not info["before_tag"] or not tag_exists(info["before_tag"], a.repo, a.git, a.timeout):
        out["reason"] = "وسم -before غير موجود"
        return out
    out["files"] = [{"path": f["path"], "key": f["key"], "status": f["status"], "sha12": f["sha256"][:12]}
                    for f in migration_files_since(a, info["before_tag"])]
    return out


def cmd_p5_approve(a) -> dict:
    """P5-APPROVED-BY-DELEGATE (the loop, after an APPROVE of the migration arbiter) or P5-APPROVED-BY-OWNER (the dashboard):
    «<app/NNNN>@<sha256[:12]>, …» bound to the files as they are now; replaces the open migration STOP-POINT of §3
    (or is added to §3), a §5 row and a decisions.jsonl line (always sensitive)."""
    doc = Doc(a.handoff)
    before_bytes = open(a.handoff, "rb").read()
    info = doc.read()
    if not info["status_ok"]:
        raise ToolError("HANDOFF.md STATUS line is not unique/valid; refusing to write")
    if not info["before_tag"] or not tag_exists(info["before_tag"], a.repo, a.git, a.timeout):
        raise ToolError("the -before tag does not exist: no migration to approve")
    files = [f for f in migration_files_since(a, info["before_tag"]) if f["status"] != "D"]
    if a.scan_json:
        scan = load_json(a.scan_json, None) or {}
        want = {f["path"]: f.get("sha256") for f in scan.get("files", []) if f.get("status") != "D"}
        for f in files:
            if want.get(f["path"]) != f["sha256"]:
                raise ToolError(f"{f['path']} changed since the scan: nothing written")
    if not files:
        raise ToolError("no migration file since the -before tag")
    items = ", ".join(f"{f['key']}@{f['sha256'][:12]}" for f in files)
    who = "OWNER" if a.by == "owner" else "DELEGATE"
    tail = f" ({a.model})" if who == "DELEGATE" else f" (المالك عبر Claude Hub، {now_text()})"
    line = f"P5-APPROVED-BY-{who}: {items}{tail}"
    stamp = now_text()
    i = close_p5_stop_point(doc, who)
    if i >= 0:
        doc.lines[i] = line
    else:
        s, e = doc.section_bounds(3)
        if s is None:
            raise ToolError("HANDOFF.md has no section 3")
        doc.lines[s:s] = ["", line]
    note = []
    if who == "DELEGATE" and a.verdict_json:
        v = load_json(a.verdict_json, {}) or {}
        note = [f"> **حكم محكّم الهجرات ({a.model}، التشغيل `{a.run_id}`، {stamp}):** APPROVE · الجداول التي تكتبها: "
                f"{', '.join(map(str, v.get('writes') or [])) or '—'} · نطاق العكس: {str(v.get('reverse_scope') or '—')[:200]} · "
                f"الشروط: {' · '.join(map(str, v.get('conditions') or [])) or '—'} · حساس: نعم (هجرة)."]
    k = doc.lines.index(line)
    doc.lines[k + 1:k + 1] = note
    gid = cmd_gen_id(argparse.Namespace(handoff=a.handoff, decisions_log=a.decisions_log, id_prefix="MIG"))["id"]
    insert_log_row(doc, f"| {stamp} | {'المالك' if who == 'OWNER' else 'AUTO-' + (a.model_tag or 'MIG')} | P5-APPROVED-BY-{who} `{gid}` | {items} · التشغيل `{a.run_id}` |")
    if a.status:
        if a.status not in STATUSES:
            raise ToolError("--status must be a protocol value")
        idx, _ = doc.status_lines()[0]
        doc.lines[idx] = f"STATUS: {a.status}"
    after = Doc.__new__(Doc)
    after.path, after.eol, after.lines, after.trailing_newline = doc.path, doc.eol, list(doc.lines), True
    if not after.read()["status_ok"]:
        raise ToolError("post-condition failed (STATUS), nothing written")
    if after.markers(3)["stop_point_migration"]:
        raise ToolError("post-condition failed: a migration STOP-POINT is still open in section 3")
    if open(a.handoff, "rb").read() != before_bytes:
        raise ToolError("HANDOFF.md changed while the approval was computed; nothing written")
    doc.write()
    rec = {"ts": now_iso(), "run_id": a.run_id, "spec": info["spec"], "id": gid, "key": decision_key(info["spec"], gid),
           "by": "owner" if who == "OWNER" else f"AUTO-{a.model_tag or 'MIG'}", "kind": "P5", "verdict": "APPROVE", "class": "critical",
           "sensitive": True, "model": a.model or ("owner" if who == "OWNER" else ""), "items": [{"key": f["key"], "path": f["path"], "sha256": f["sha256"]} for f in files],
           "decision_ar": f"P5-APPROVED-BY-{who}: {items}", "task_key": info["task_key"], "next_status": a.status or info["status"]}
    if a.verdict_json:
        rec["verdict_data"] = load_json(a.verdict_json, None)
    append_record(a.decisions_log, rec)
    return {"applied": True, "id": gid, "line": line, "items": rec["items"]}


# ── rehearsal on the TEST database (§4.1-4 a): snapshots through psql, compared by the tool ──
def env_file(repo: str) -> dict:
    p = os.path.join(repo, "apps", "sharwa-saas", ".env")
    out = {}
    if not os.path.isfile(p):
        return out
    for ln in read_text_file(p).split("\n"):
        m = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", ln)
        if m:
            v = m.group(2).strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            out[m.group(1)] = v
    return out


def db_conn(repo: str, test: bool = False) -> dict:
    e = env_file(repo)
    name = e.get("DB_NAME", "")
    if not name:
        raise ToolError("DB_NAME is not set in apps/sharwa-saas/.env")
    return {"host": e.get("DB_HOST", "localhost") or "localhost", "port": e.get("DB_PORT", "5432") or "5432",
            "user": e.get("DB_USER", ""), "password": e.get("DB_PASSWORD", ""), "name": f"test_{name}" if test else name}


def psql(conn: dict, sql: str, timeout: int = 15):
    exe = os.environ.get("HANDOFF_PSQL", "psql")
    env = dict(os.environ, PGPASSWORD=conn["password"], PGCONNECT_TIMEOUT=str(min(timeout, 10)))
    try:
        p = subprocess.run([exe, "-X", "-q", "-At", "-F", "\t", "-v", "ON_ERROR_STOP=1", "-h", conn["host"], "-p", str(conn["port"]),
                            "-U", conn["user"], "-d", conn["name"], "-c", sql], capture_output=True, timeout=timeout, env=env)
    except FileNotFoundError:
        return 127, "", f"{exe} not found"
    except subprocess.TimeoutExpired:
        return 124, "", f"psql timed out after {timeout}s"
    return p.returncode, p.stdout.decode("utf-8", "replace").replace("\r", ""), p.stderr.decode("utf-8", "replace").replace("\r", "").strip()[-300:]


SNAP_ROWS_SQL = ("SELECT table_schema||'.'||table_name, (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I.%I', "
                 "table_schema, table_name), false, true, '')))[1]::text FROM information_schema.tables WHERE table_type='BASE TABLE' "
                 "AND table_schema NOT IN ('pg_catalog','information_schema') ORDER BY 1")
SNAP_COLS_SQL = ("SELECT table_schema||'.'||table_name, md5(string_agg(column_name||':'||data_type||':'||is_nullable, ',' ORDER BY ordinal_position)) "
                 "FROM information_schema.columns WHERE table_schema NOT IN ('pg_catalog','information_schema') GROUP BY 1 ORDER BY 1")


def cmd_rehearsal_snapshot(a) -> dict:
    conn = db_conn(a.repo, test=True)
    if not conn["name"].startswith("test_"):
        raise ToolError("the rehearsal snapshot reads the TEST database only")
    rc1, rows, e1 = psql(conn, SNAP_ROWS_SQL, a.sql_timeout)
    rc2, cols, e2 = psql(conn, SNAP_COLS_SQL, a.sql_timeout)
    if rc1 or rc2:
        raise ToolError(f"psql on {conn['name']} failed: {e1 or e2}")
    snap = {"db": conn["name"], "label": a.label, "at": now_iso(),
            "tables": {ln.split("\t")[0]: int(ln.split("\t")[1] or 0) for ln in rows.split("\n") if "\t" in ln},
            "columns": {ln.split("\t")[0]: ln.split("\t")[1] for ln in cols.split("\n") if "\t" in ln}}
    atomic_write_bytes(a.out, dump_json(snap))
    return {"ok": True, "out": a.out, "db": conn["name"], "tables": len(snap["tables"])}


def migration_tables(scan: dict) -> set:
    out = set()
    for f in scan.get("files", []):
        app = f.get("app") or f.get("key", "/").split("/")[0]
        full = f.get("_full")
        try:
            tree = ast.parse(read_text_file(full)) if full else None
        except (OSError, SyntaxError):
            tree = None
        for node in ast.walk(tree) if tree else []:
            if isinstance(node, ast.Call) and _attr_chain(node.func)[-1:] and _attr_chain(node.func)[-1] in (
                    "CreateModel", "AddField", "AlterField", "AddIndex", "AddConstraint", "RemoveField", "AlterModelOptions"):
                for kw in node.keywords:
                    if kw.arg in ("name", "model_name") and isinstance(kw.value, ast.Constant):
                        if _attr_chain(node.func)[-1] == "CreateModel" and kw.arg == "name" or kw.arg == "model_name":
                            out.add(f"{app}_{str(kw.value.value).lower()}")
    return out


def rehearsal_compare(repo: str, before: dict, after: dict, scan: dict, verdict_json: str = "") -> dict:
    """Compare the before / after-reapply snapshots of the test database. Not ok when a table outside the tables the
    migration touches, the tables the arbiter declared (writes) and django_migrations differs, or (v4-fix1, positive
    evidence) when no django_migrations table grew: identical snapshots prove only that the test database was never touched."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ToolError("snapshot JSON missing")
    if not str(before.get("db", "")).startswith("test_") or before.get("db") != after.get("db"):
        raise ToolError("the snapshots are not of the same TEST database")
    for f in scan.get("files", []):
        f["_full"] = os.path.join(repo, f["path"])
    allowed = {"django_migrations"} | migration_tables(scan)
    if verdict_json:
        allowed |= {str(x).split(".")[-1].lower() for x in ((load_json(verdict_json, {}) or {}).get("writes") or [])}
    diffs = []
    keys = set(before["tables"]) | set(after["tables"])
    for k in sorted(keys):
        tname = k.split(".", 1)[-1].lower()
        b, c = before["tables"].get(k), after["tables"].get(k)
        cb, cc = before.get("columns", {}).get(k), after.get("columns", {}).get(k)
        if (b != c or cb != cc) and tname not in allowed:
            diffs.append({"table": k, "rows_before": b, "rows_after": c, "columns_changed": cb != cc})
    grew = sum(max(0, int(after["tables"].get(k) or 0) - int(before["tables"].get(k) or 0))
               for k in keys if k.split(".", 1)[-1].lower() == "django_migrations")
    problems = []
    if diffs:
        problems.append(f"{len(diffs)} table(s) outside the migration and the verdict changed")
    if grew <= 0:
        problems.append("no django_migrations row was added between the snapshots: the test database shows no applied "
                        "migration (identical snapshots are not evidence)")
    cur = [{"key": f["key"], "path": f["path"], "sha256": file_sha(f["_full"])} for f in scan.get("files", [])
           if f.get("status") != "D" and os.path.exists(f["_full"])]
    return {"ok": not problems, "problems": problems, "diffs": diffs[:50], "django_migrations_added": grew,
            "allowed_tables": sorted(allowed), "db": before["db"], "files": cur}


def cmd_rehearsal_register(a) -> dict:
    """The comparison only (v4-fix1): it never writes .claude/logs/.rehearsal-ok — only rehearsal-run, which the loop
    runs itself, writes the marker, with the probe and the three showmigrations states as evidence."""
    before, after = load_json(a.before, None), load_json(a.after, None)
    res = rehearsal_compare(a.repo, before, after, load_json(a.scan_json, None) or {}, a.verdict_json)
    res["marker"] = ""
    res["note"] = "compare only: the marker is written by rehearsal-run (the loop), never by a session"
    return res


# ── v4-fix1: the rehearsal is run by the loop itself through cmd.exe (DB_NAME reaches python.exe only that way) ──
REHEARSAL_PROBE_PY = (
    "import os, sys\n"
    "sys.path.insert(0, os.getcwd())\n"
    "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')\n"
    "import django\n"
    "django.setup()\n"
    "from django.db import connection\n"
    "with connection.cursor() as c:\n"
    "    c.execute('SELECT current_database()')\n"
    "    cur = c.fetchone()[0]\n"
    "print('REHEARSAL-PROBE name=%s current=%s' % (connection.settings_dict['NAME'], cur))\n")
SHOW_RE = re.compile(r"^\s*\[( |X|-)\]\s+([0-9]{4}_[A-Za-z0-9_]+)\s*$")


def django_win(repo: str, manage_dir: str, python_rel: str, db_name: str, args: str, timeout: int, transcript: list) -> tuple:
    """cmd.exe /c "set DB_NAME=<db>&& set PYTHONIOENCODING=utf-8&& venv\\Scripts\\python.exe -X utf8 <args>" from
    apps/sharwa-saas. db_name "" ⇒ no DB_NAME (the .env value, i.e. the development database). HANDOFF_CMD = fake cmd."""
    exe = os.environ.get("HANDOFF_CMD", "cmd.exe")
    py_rel = os.path.relpath(os.path.join(repo, python_rel), os.path.join(repo, manage_dir)).replace("/", "\\")
    inner = (f"set DB_NAME={db_name}&& " if db_name else "") + f"set PYTHONIOENCODING=utf-8&& {py_rel} -X utf8 {args}"
    t0 = time.time()
    try:
        p = subprocess.run([exe, "/c", inner], cwd=os.path.join(repo, manage_dir), capture_output=True, timeout=timeout)
        rc, out = p.returncode, (p.stdout + b"\n" + p.stderr).decode("utf-8", "replace").replace("\r", "")
    except FileNotFoundError:
        rc, out = 127, f"{exe} not found"
    except subprocess.TimeoutExpired:
        rc, out = 124, f"timed out after {timeout}s"
    transcript.append({"cmd": f'{exe} /c "{inner}"', "rc": rc, "seconds": round(time.time() - t0, 1),
                       "tail": "\n".join(out.strip().split("\n")[-30:])})
    return rc, out


def settings_scope(repo: str, manage_dir: str) -> dict:
    """app label → "shared" | "tenant" | "both", from SHARED_APPS / TENANT_APPS of config/settings.py (ast, no import)."""
    path = os.path.join(repo, manage_dir, "config", "settings.py")
    try:
        tree = ast.parse(read_text_file(path))
    except (OSError, SyntaxError) as exc:
        raise ToolError(f"cannot read SHARED_APPS / TENANT_APPS from {path}: {exc.__class__.__name__}")
    sets = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id in ("SHARED_APPS", "TENANT_APPS") and isinstance(node.value, (ast.Tuple, ast.List)):
            # the app label: "x.apps.XConfig" ⇒ x, "django.contrib.auth" ⇒ auth, "products" ⇒ products
            sets[node.targets[0].id] = {(str(e.value).split(".apps.")[0] if ".apps." in str(e.value) else str(e.value)).split(".")[-1]
                                        for e in node.value.elts if isinstance(e, ast.Constant)}
    if set(sets) != {"SHARED_APPS", "TENANT_APPS"}:
        raise ToolError(f"SHARED_APPS / TENANT_APPS not found as literal tuples in {path}")
    out = {}
    for app in sets["SHARED_APPS"] | sets["TENANT_APPS"]:
        out[app] = "both" if app in sets["SHARED_APPS"] and app in sets["TENANT_APPS"] else ("shared" if app in sets["SHARED_APPS"] else "tenant")
    return out


def rehearsal_plan(repo: str, manage_dir: str, scan: dict) -> list:
    """one entry per app: the new migrations (stems), the last one, the reverse target and the --shared / --tenant scope"""
    scope = settings_scope(repo, manage_dir)
    apps = {}
    for f in scan.get("files", []):
        if f.get("status") == "D":
            continue
        apps.setdefault(f["app"], []).append(os.path.splitext(os.path.basename(f["path"]))[0])
    if not apps:
        raise ToolError("the scan report names no migration file")
    plan = []
    for app in sorted(apps):
        if app not in scope:
            raise ToolError(f"app {app} is in neither SHARED_APPS nor TENANT_APPS: cannot choose --shared / --tenant")
        stems = sorted(apps[app])
        first = stems[0]
        mdir = os.path.join(repo, manage_dir, app, "migrations")
        prev = ""
        try:     # the dependency of the first new migration on its own app, else the highest earlier number
            tree = ast.parse(read_text_file(os.path.join(mdir, first + ".py")))
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "dependencies" for t in node.targets) \
                        and isinstance(node.value, (ast.List, ast.Tuple)):
                    for el in node.value.elts:
                        if isinstance(el, ast.Tuple) and len(el.elts) == 2 and all(isinstance(x, ast.Constant) for x in el.elts) \
                                and el.elts[0].value == app:
                            prev = str(el.elts[1].value)
        except (OSError, SyntaxError):
            prev = ""
        if not prev:
            earlier = sorted(os.path.splitext(n)[0] for n in os.listdir(mdir) if re.match(r"^[0-9]{4}_.*\.py$", n) and n[:4] < first[:4])
            prev = earlier[-1] if earlier else "zero"
        flag = {"shared": "--shared", "tenant": "--tenant", "both": ""}[scope[app]]
        plan.append({"app": app, "migrations": stems, "last": stems[-1], "previous": prev, "scope": scope[app], "flag": flag})
    return plan


def parse_showmigrations(out: str, app: str, stems: list) -> dict:
    """stem → list of states ("X", " ") over every listing of <app> in the output (one per schema)"""
    res = {s: [] for s in stems}
    cur = None
    for ln in out.split("\n"):
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*\s*$", ln):
            cur = ln.strip()
            continue
        m = SHOW_RE.match(ln)
        if m and cur == app and m.group(2) in res:
            res[m.group(2)].append(m.group(1))
    return res


def migration_states(repo: str, manage_dir: str, python_rel: str, db_name: str, plan: list, timeout: int, transcript: list) -> dict:
    """showmigrations of every planned app: public (shared / both) and every tenant schema (tenant / both, through
    all_tenants_command --no-public). Returns {"states": {app/stem: [..]}, "error": ""}."""
    states, err = {}, ""
    for p in plan:
        cmds = []
        if p["scope"] in ("shared", "both"):
            cmds.append(f"manage.py showmigrations {p['app']}")
        if p["scope"] in ("tenant", "both"):
            cmds.append(f"manage.py all_tenants_command --no-public showmigrations {p['app']}")
        for c in cmds:
            rc, out = django_win(repo, manage_dir, python_rel, db_name, c, timeout, transcript)
            if rc != 0:
                err = err or f"{c} exit {rc}"
                continue
            for stem, sts in parse_showmigrations(out, p["app"], p["migrations"]).items():
                if not sts:
                    err = err or f"{c}: {p['app']}/{stem} not listed"
                states.setdefault(f"{p['app']}/{stem}", []).extend(sts)
    return {"states": states, "error": err}


def states_are(st: dict, want: str) -> bool:
    return not st["error"] and bool(st["states"]) and all(v and all(x == want for x in v) for v in st["states"].values())


def run_probe(repo: str, manage_dir: str, python_rel: str, db_name: str, expect: str, timeout: int, transcript: list) -> dict:
    pdir = os.path.join(repo, ".claude", "logs", "rehearsal")
    os.makedirs(pdir, exist_ok=True)
    atomic_write_bytes(os.path.join(pdir, "probe.py"), REHEARSAL_PROBE_PY.encode("utf-8"))
    rel = os.path.relpath(os.path.join(pdir, "probe.py"), os.path.join(repo, manage_dir)).replace("/", "\\")
    rc, out = django_win(repo, manage_dir, python_rel, db_name, rel, timeout, transcript)
    m = re.search(r"REHEARSAL-PROBE name=(\S*) current=(\S*)", out)
    name, cur = (m.group(1), m.group(2)) if m else ("", "")
    ok = rc == 0 and name == expect and cur == expect
    return {"ok": ok, "expected": expect, "settings_name": name, "current_database": cur, "rc": rc,
            "output": "\n".join(out.strip().split("\n")[-5:])}


def cmd_rehearsal_run(a) -> dict:
    """§4.1-4 (a), v4-fix1 — run by the loop (never by a session), after db-backup and before the token:
    probe ⇒ snapshot before ⇒ apply ⇒ [X] ⇒ reverse ⇒ [ ] ⇒ re-apply ⇒ [X] ⇒ snapshot after ⇒ compare. Only when all
    passed is .claude/logs/.rehearsal-ok written (run id, file sha256, probe, the three states)."""
    marker = os.path.join(a.repo, ".claude", "logs", ".rehearsal-ok")
    if os.path.exists(marker):
        os.remove(marker)
    scan = load_json(a.scan_json, None) or {}
    conn = db_conn(a.repo, test=True)
    test_db = conn["name"]
    tr = []
    res = {"ok": False, "stage": "", "db": test_db, "probe": {}, "states": {}, "transcript": tr, "compare": {}, "error": ""}

    def fail(stage, msg):
        res.update({"stage": stage, "error": msg})
        return res
    if not test_db.startswith("test_"):
        return fail("config", "the test database name does not start with test_")
    plan = rehearsal_plan(a.repo, a.manage_dir, scan)
    res["plan"] = plan
    res["probe"] = run_probe(a.repo, a.manage_dir, a.python, test_db, test_db, a.cmd_timeout, tr)
    if not res["probe"]["ok"]:
        return fail("probe", f"the probe reached {res['probe']['settings_name'] or '?'} / {res['probe']['current_database'] or '?'} "
                             f"(exit {res['probe']['rc']}), not {test_db}: no migrate was run")

    def migrate(stage, target_of):
        for p in (plan if stage != "reverse" else list(reversed(plan))):
            args = f"manage.py migrate_schemas {p['app']} {target_of(p)} --noinput" + (f" {p['flag']}" if p["flag"] else "")
            rc, _ = django_win(a.repo, a.manage_dir, a.python, test_db, args, a.cmd_timeout, tr)
            if rc != 0:
                return f"{stage}: migrate_schemas {p['app']} {target_of(p)} exit {rc}"
        return ""
    st0 = migration_states(a.repo, a.manage_dir, a.python, test_db, plan, a.cmd_timeout, tr)
    if st0["error"]:
        return fail("state-0", st0["error"])
    if not states_are(st0, " "):        # left applied by an earlier attempt: reverse first, so the snapshots can prove the apply
        res["leftover_reversed"] = sorted(k for k, v in st0["states"].items() if "X" in v)
        err = migrate("reverse", lambda p: p["previous"])
        if err:
            return fail("leftover-reverse", err)
        st0 = migration_states(a.repo, a.manage_dir, a.python, test_db, plan, a.cmd_timeout, tr)
        if not states_are(st0, " "):
            return fail("state-0", f"still applied after reversing the leftover: {st0['states']}")
    res["states"]["initial"] = st0["states"]
    sdir = os.path.join(a.out_dir or os.path.join(a.repo, ".claude", "logs"))
    sb = os.path.join(sdir, f"{a.run_id}_rehearsal-before.json")
    sa = os.path.join(sdir, f"{a.run_id}_rehearsal-after.json")
    try:
        cmd_rehearsal_snapshot(argparse.Namespace(repo=a.repo, label="before", out=sb, sql_timeout=a.sql_timeout))
    except ToolError as exc:
        return fail("snapshot-before", str(exc))
    for stage, target, want in (("apply", lambda p: p["last"], "X"), ("reverse", lambda p: p["previous"], " "),
                                ("reapply", lambda p: p["last"], "X")):
        err = migrate(stage, target)
        if err:
            return fail(stage, err)
        st = migration_states(a.repo, a.manage_dir, a.python, test_db, plan, a.cmd_timeout, tr)
        res["states"][stage] = st["states"]
        if not states_are(st, want):
            return fail(f"showmigrations-after-{stage}", st["error"] or
                        f"expected [{want}] for every migration after {stage}: {st['states']}")
    try:
        cmd_rehearsal_snapshot(argparse.Namespace(repo=a.repo, label="after", out=sa, sql_timeout=a.sql_timeout))
    except ToolError as exc:
        return fail("snapshot-after", str(exc))
    cmp_ = rehearsal_compare(a.repo, load_json(sb, None), load_json(sa, None), scan, a.verdict_json)
    res["compare"] = {k: cmp_[k] for k in ("ok", "problems", "diffs", "django_migrations_added", "allowed_tables")}
    res["snapshots"] = [sb, sa]
    if not cmp_["ok"]:
        return fail("compare", "; ".join(cmp_["problems"]))
    if not cmp_["files"]:
        return fail("compare", "no migration file to bind the marker to")
    atomic_write_bytes(marker, dump_json({"run_id": a.run_id, "by": "rehearsal-run", "files": cmp_["files"], "db": test_db,
                                          "probe": res["probe"], "states": res["states"], "at": now_iso()}))
    res.update({"ok": True, "stage": "done", "marker": marker})
    return res


def cmd_migration_state(a) -> dict:
    """v4-fix1 §4 — read-only showmigrations of the scan's migrations on the development (or test) database, after a
    probe that proves which database Django reached. ok = every migration in the --expect state."""
    conn = db_conn(a.repo, test=(a.db == "test"))
    tr = []
    plan = rehearsal_plan(a.repo, a.manage_dir, load_json(a.scan_json, None) or {})
    probe = run_probe(a.repo, a.manage_dir, a.python, conn["name"] if a.db == "test" else "", conn["name"], a.cmd_timeout, tr)
    res = {"ok": False, "db": conn["name"], "expect": a.expect, "probe": probe, "states": {}, "applied": [], "unapplied": [],
           "error": "", "transcript": tr}
    if not probe["ok"]:
        res["error"] = f"the probe reached {probe['settings_name'] or '?'} / {probe['current_database'] or '?'} (exit {probe['rc']}), not {conn['name']}"
        return res
    st = migration_states(a.repo, a.manage_dir, a.python, conn["name"] if a.db == "test" else "", plan, a.cmd_timeout, tr)
    res["states"], res["error"] = st["states"], st["error"]
    res["applied"] = sorted(k for k, v in st["states"].items() if "X" in v)
    res["unapplied"] = sorted(k for k, v in st["states"].items() if " " in v or not v)
    res["ok"] = states_are(st, "X" if a.expect == "applied" else " ")
    return res


# ── the dev-database backup before the token (§4.1-3): the loop calls it, never a model ──
def cmd_db_backup(a) -> dict:
    conn = db_conn(a.repo, test=False)
    if conn["name"].startswith("test_"):
        raise ToolError("db-backup copies the development database, not a test database")
    exe_dump = os.environ.get("HANDOFF_PG_DUMP", "pg_dump")
    exe_rest = os.environ.get("HANDOFF_PG_RESTORE", "pg_restore")
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    if os.path.exists(a.out):
        raise ToolError(f"{a.out} exists: a backup is never overwritten")
    env = dict(os.environ, PGPASSWORD=conn["password"])
    t0 = time.time()
    try:
        p = subprocess.run([exe_dump, "-Fc", "--no-owner", "-h", conn["host"], "-p", str(conn["port"]), "-U", conn["user"],
                            "-d", conn["name"], "-f", a.out], capture_output=True, timeout=a.dump_timeout, env=env)
    except FileNotFoundError:
        raise ToolError(f"{exe_dump} not found")
    except subprocess.TimeoutExpired:
        raise ToolError(f"pg_dump timed out after {a.dump_timeout}s")
    if p.returncode != 0 or not os.path.isfile(a.out) or os.path.getsize(a.out) == 0:
        raise ToolError(f"pg_dump failed (exit {p.returncode}): {p.stderr.decode('utf-8', 'replace').strip()[-300:]}")
    try:
        q = subprocess.run([exe_rest, "--list", a.out], capture_output=True, timeout=300)
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise ToolError(f"pg_restore --list failed: {exc.__class__.__name__}")
    entries = [ln for ln in q.stdout.decode("utf-8", "replace").split("\n") if ln.strip() and not ln.startswith(";")]
    if q.returncode != 0 or not entries:
        raise ToolError(f"pg_restore --list failed (exit {q.returncode}, {len(entries)} entries)")
    size = os.path.getsize(a.out)
    return {"ok": True, "path": a.out, "size": size, "sha256": file_sha(a.out), "entries": len(entries), "db": conn["name"],
            "seconds": round(time.time() - t0, 1),
            "restore_command": f"pg_restore -h {conn['host']} -p {conn['port']} -U {conn['user'] or '<user>'} -d {conn['name']} --clean --if-exists --no-owner {a.out}"}


# ── AUTO-RULE writers (no model) ──
def raise_round(doc: "Doc") -> int:
    for i, ln in enumerate(doc.header_lines()):
        m = ROUND_RE.search(ln)
        if m:
            n = int(m.group(1)) + 1
            doc.lines[i] = ln[:m.start(1)] + str(n) + ln[m.end(1):]
            return n
    return 0


def cmd_auto_rule(a) -> dict:
    """AUTO-RULE (<kind>) — a deterministic decision of the loop. MIGRATION-REJECTED / GATE-FAILED: a §4 block with F-items,
    STATUS NEEDS_FIX and the round + 1 (the migration STOP-POINT of §3 is closed). DENIED: closes the decision --id
    (§3 OWNER-DECISION / BLOCKED / STOP-POINT, or §4) with the fixed text, STATUS READY_FOR_CODE (§3) or --status.
    EXEC-ESCALATED / DB-BACKUP-FAILED: a §5 row (and the decisions.jsonl line) only."""
    if a.kind not in AUTO_RULE_KINDS:
        raise ToolError(f"--kind must be one of {', '.join(AUTO_RULE_KINDS)}")
    doc = Doc(a.handoff)
    before_bytes = open(a.handoff, "rb").read()
    info = doc.read()
    if not info["status_ok"]:
        raise ToolError("HANDOFF.md STATUS line is not unique/valid; refusing to write")
    reasons = [r for r in (read_text_file(a.reasons_file).split("\n") if a.reasons_file else []) + list(a.reason or []) if r.strip()]
    stamp = now_text()
    new_status, rnd = info["status"], None
    closed = []
    if a.kind in ("MIGRATION-REJECTED", "GATE-FAILED"):
        if not reasons:
            raise ToolError("--reason or --reasons-file is required")
        s4, e4 = doc.section_bounds(4)
        if s4 is None:
            raise ToolError("HANDOFF.md has no section 4")
        block = ["", f"AUTO-RULE ({a.kind}): " + "؛ ".join(r.strip() for r in reasons)[:600],
                 f"> الحلقة (بلا نموذج، التشغيل `{a.run_id}`، {stamp}). الحكم: NEEDS_FIX — يُصلَح السبب، لا يُتجاوز الفحص. البنود:"]
        block += [f"- F-{n}: {r.strip()}" for n, r in enumerate(reasons, 1)]
        block.append("")
        doc.lines[s4:s4] = block
        if a.kind == "MIGRATION-REJECTED":
            i = close_p5_stop_point(doc, "")
            if i >= 0:
                doc.lines[i] = doc.lines[i].replace("STOP-POINT", "AUTO-RULE (MIGRATION-REJECTED) (STOP-POINT)", 1)
                closed.append(i + 1)
            for _, j, kind, mid in open_markers(doc, (3,), ("BLOCKED",)):
                doc.lines[j] = doc.lines[j].replace("BLOCKED", "AUTO-RULE (MIGRATION-REJECTED) (BLOCKED)", 1)
                closed.append(j + 1)
        rnd = raise_round(doc)
        new_status = "NEEDS_FIX"
    elif a.kind == "DENIED":
        if not DECISION_ID_RE.match(a.id or ""):
            raise ToolError("--id is required for DENIED")
        fixed = a.text or "يُصلَح السبب، لا يُتجاوز الفحص."
        sec = a.section or 4
        marks = open_markers(doc, (sec,), ("OWNER-DECISION", "BLOCKED", "STOP-POINT"))
        target = [x for x in marks if x[3] == a.id]
        if not target and sec == 3:
            target = [x for x in marks if x[2] in ("BLOCKED", "STOP-POINT") and not x[3]]
        if not target:
            raise ToolError(f"no open marker {a.id} in section {sec}")
        if sec == 3:
            # every companion marker of the same id, and the id-less BLOCKED / STOP-POINT lines of §3
            target = [x for x in marks if x[3] == a.id or (x[2] in ("BLOCKED", "STOP-POINT") and not x[3])]
        for _, i, kind, mid in target:
            word = "AUTO-RULE (DENIED)" if kind == "OWNER-DECISION" else f"AUTO-RULE (DENIED) ({kind})"
            doc.lines[i] = doc.lines[i].replace(kind, word if mid else f"{word}: {a.id}", 1)
            closed.append(i + 1)
        at = max(i for _, i, _, _ in target) + 1
        doc.lines[at:at] = ["", f"> **AUTO-RULE (DENIED): {a.id}** — رفض آلي بلا نموذج (التشغيل `{a.run_id}`، {stamp}): {fixed}"
                                + (f" السبب: {'؛ '.join(reasons)[:300]}" if reasons else "") + " يكمل المنفّذ بدونه."]
        if a.status:
            new_status = a.status
        elif sec == 3:
            new_status = "READY_FOR_CODE"
        else:
            raise ToolError("--status is required to deny a section-4 decision")
    if new_status not in STATUSES:
        raise ToolError("invalid status")
    idx, _ = doc.status_lines()[0]
    doc.lines[idx] = f"STATUS: {new_status}"
    insert_log_row(doc, f"| {stamp} | AUTO-RULE | {a.kind}{(' `' + a.id + '`') if a.id else ''} ⇒ `{new_status}`"
                        f"{(' · الجولة ' + str(rnd)) if rnd else ''} | التشغيل `{a.run_id}` · بلا نموذج · "
                        f"{'؛ '.join(reasons)[:160].replace('|', chr(92) + '|')} |")
    set_last_update(doc, f"آخر تحديث: {stamp} بواسطة Loop (AUTO-RULE {a.kind}، التشغيل `{a.run_id}`)")
    after = Doc.__new__(Doc)
    after.path, after.eol, after.lines, after.trailing_newline = doc.path, doc.eol, list(doc.lines), True
    ai = after.read()
    problems = []
    if not ai["status_ok"]:
        problems.append("no single valid STATUS line")
    if a.kind == "DENIED" and any(mid == a.id for _, _, _, mid in open_markers(after, (3, 4), ("OWNER-DECISION", "BLOCKED", "STOP-POINT"))):
        problems.append(f"{a.id} is still open")
    if problems:
        raise ToolError("post-condition failed, nothing written: " + "; ".join(problems))
    if open(a.handoff, "rb").read() != before_bytes:
        raise ToolError("HANDOFF.md changed while the rule was computed; nothing written")
    doc.write()
    if a.decisions_log and a.kind in ("DENIED", "MIGRATION-REJECTED", "GATE-FAILED", "DB-BACKUP-FAILED", "EXEC-ESCALATED"):
        n = sum(1 for r in read_records(a.decisions_log) if r.get("spec") == info["spec"] and r.get("by") == "AUTO-RULE") + 1
        rid = a.id or f"{a.kind}-{info['task_no']}"
        append_record(a.decisions_log, {"ts": now_iso(), "run_id": a.run_id, "spec": info["spec"], "id": rid,
                                        "key": f"{decision_key(info['spec'], rid)}#rule{n}", "by": "AUTO-RULE",
                                        "verdict": "DENIED" if a.kind == "DENIED" else a.kind, "class": a.kind, "model": None,
                                        "sensitive": False, "decision_ar": "؛ ".join(reasons)[:600] or (a.text or ""),
                                        "next_status": new_status, "round": rnd, "task_key": info["task_key"], "closed_lines": closed})
    return {"applied": True, "kind": a.kind, "status": new_status, "round": rnd, "closed_lines": closed}


def cmd_auto_rule_row(a) -> dict:
    """EXEC-ESCALATED / DB-BACKUP-FAILED: one §5 row (no STATUS change)."""
    doc = Doc(a.handoff)
    stamp = now_text()
    insert_log_row(doc, f"| {stamp} | AUTO-RULE | {a.kind}: {' '.join(a.reason or [])[:200].replace('|', chr(92) + '|')} | التشغيل `{a.run_id}` · بلا نموذج |")
    doc.write()
    return {"applied": True, "kind": a.kind}


# ── HANDOFF.md edits by a repair session: what may change ──
def cmd_handoff_diff(a) -> dict:
    """--expect id-fix --id X: exactly one line differs and it is the id-less OWNER-DECISION line, now carrying X.
    --expect complete --id X: only lines of §3/§4 changed, STATUS and header unchanged, X is now complete."""
    b, c = read_lines(a.before), read_lines(a.after)
    if a.expect == "id-fix":
        if len(b) != len(c):
            return {"ok": False, "reason": f"line count changed {len(b)} → {len(c)}"}
        diff = [i for i in range(len(b)) if b[i] != c[i]]
        if len(diff) != 1:
            return {"ok": False, "reason": f"{len(diff)} lines differ (exactly one expected)"}
        i = diff[0]
        mb, mc = MARK_RE.match(b[i]), MARK_RE.match(c[i])
        if not mb or mb.group(1) != "OWNER-DECISION" or ID_RE.match(mb.group(2)):
            return {"ok": False, "reason": "the changed line was not an OWNER-DECISION without an id"}
        idm = ID_RE.match(mc.group(2)) if mc and mc.group(1) == "OWNER-DECISION" else None
        if not idm or idm.group(1) != a.id:
            return {"ok": False, "reason": f"the line does not carry the id {a.id}"}
        return {"ok": True, "line": i + 1}
    db_, da = Doc.__new__(Doc), Doc.__new__(Doc)
    for d, ls in ((db_, b), (da, c)):
        d.path, d.eol, d.lines, d.trailing_newline = a.after, "\n", ls, True
    if db_.header_lines() != da.header_lines() or db_.section(1) != da.section(1) or db_.section(2) != da.section(2) or db_.section(5) != da.section(5):
        return {"ok": False, "reason": "the header or sections 1, 2, 5 changed"}
    if [x for _, x in db_.status_lines()] != [x for _, x in da.status_lines()]:
        return {"ok": False, "reason": "the STATUS line changed"}
    for sec in (3, 4):
        if a.id in (da.markers(sec)["decision_complete"] or {}):
            if not da.markers(sec)["decision_complete"][a.id]:
                return {"ok": False, "reason": f"{a.id} is still incomplete: {', '.join(next(d['missing'] for d in da.markers(sec)['decisions'] if d['id'] == a.id))}"}
            return {"ok": True, "section": sec}
    return {"ok": False, "reason": f"{a.id} is no longer an open OWNER-DECISION"}


# ── decisions digest (§3-4), metrics (§9.1), run report (§9.2), fingerprints, preflight (§7) ──
def doc_decided_blocks(path: str) -> dict:
    out = {}
    if not os.path.isfile(path):
        return out
    lines = read_text_file(path).split("\n")
    rx = re.compile(r"^[\s>*_`-]*(OWNER-DECIDED|AUTO-DECIDED-[A-Z]+|AUTO-RULE \(DENIED\))(?: \((?:BLOCKED|STOP-POINT)\))?[\s*`_]*:[\s*`_]*([A-Z]+-[0-9]+(?:\.[0-9]+)?)")
    task = ""
    for i, ln in enumerate(lines):
        tm = re.search(r"المهمة\s*([0-9]+)", ln) if ln.startswith("#") else None
        if tm:
            task = tm.group(1)
        m = rx.match(ln)
        if not m:
            continue
        verdict = ""
        for j in range(i + 1, min(i + 12, len(lines))):
            vm = re.search(r"\*\*القرار:\*\*\s*(.+)$", lines[j])
            if vm:
                verdict = vm.group(1).strip()
                break
        if not verdict:
            verdict = re.sub(r"^.*?[A-Z]+-[0-9]+(?:\.[0-9]+)?[\s*`_]*[—–:-]*\s*", "", ln).strip()
        out.setdefault(m.group(2), {"id": m.group(2), "by": m.group(1), "verdict": verdict[:200], "task": task, "sensitive": "حساس: نعم" in "\n".join(lines[i:i + 12])})
    return out


def cmd_decisions_digest(a) -> dict:
    info = Doc(a.handoff).read()
    spec = a.spec or info["spec"]
    rows = {}
    for path in (a.archive, a.handoff):
        for k, v in doc_decided_blocks(path).items():
            rows[k] = v
    for r in read_records(a.decisions_log):
        if r.get("spec") != spec or not r.get("id"):
            continue
        if r.get("by") == "AUTO-RULE" and r.get("verdict") not in ("DENIED",):
            continue
        tk = re.search(r"المهمة\s*([0-9]+)", str(r.get("task_key") or ""))
        rows[r["id"]] = {"id": r["id"], "by": r.get("by") or r.get("model_tag") or "", "class": r.get("class") or r.get("kind") or "",
                         "sensitive": r.get("sensitive") is True, "verdict": " ".join(str(r.get("decision_ar") or "").split())[:200],
                         "task": tk.group(1) if tk else ""}
    out = a.out or os.path.join(a.repo, ".claude", "logs", f"{spec}_decisions.md")
    lines = [f"# ملخص قرارات `{spec}` — يولّده handoff_tool.py decisions-digest قبل كل خطوة", "",
             "> قرار مذكور هنا محسوم: لا يُعاد فتحه ولا يُسأل مرة أخرى. المصدر: decisions.jsonl وكتل OWNER-DECIDED / AUTO-DECIDED-* في HANDOFF.md والأرشيف.", "",
             "| المعرّف | الصنف | حساس | الحكم | المهمة |", "|---|---|---|---|---|"]
    def esc(x):
        return str(x or "—").replace("|", "\\|").replace("\n", " ")
    for k in sorted(rows, key=lambda x: (int(rows[x].get("task") or 0), x)):
        r = rows[k]
        lines.append(f"| `{k}` | {esc(r.get('class') or r.get('by'))} | {'نعم' if r.get('sensitive') else 'لا'} | {esc(r.get('verdict'))} | {esc(r.get('task'))} |")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    atomic_write_bytes(out, ("\n".join(lines) + "\n").encode("utf-8"))
    return {"ok": True, "path": out, "count": len(rows)}


def cmd_fingerprints(a) -> dict:
    out = {}
    for name in CONTROL_FILES:
        p = os.path.join(claude_dir(a.repo), name)
        out[name] = file_sha(p) if os.path.isfile(p) else None
    return {"fingerprints": out, "missing": [k for k, v in out.items() if v is None]}


def cmd_jsonl_append(a) -> dict:
    rec = {}
    for k, v in parse_kv(a.set).items():
        rec[k] = int(v) if re.fullmatch(r"-?[0-9]+", v) else v
    for k, v in parse_kv(a.set_json).items():
        try:
            rec[k] = json.loads(v)
        except ValueError:
            raise ToolError(f"--set-json {k}: invalid JSON")
    rec.setdefault("ts", now_iso())
    append_record(a.file, rec)
    return {"ok": True, "file": a.file}


FIX3_STEP_KEYS = ("session_id", "resumed", "resumed_across_tasks", "new_session_reason", "context_tokens",
                  "cache_read_tokens", "cache_creation_tokens", "tool_calls")


def cmd_metrics_task(a) -> dict:
    """§9.1: one JSON line per task from the loop's step records (<run>_steps.jsonl) and decisions.jsonl."""
    steps = [r for r in read_records(a.steps_file) if same_task(r.get("task_key"), a.task_key) and r.get("run_id") == a.run_id]
    if not steps and not a.accepted_by:
        return {"ok": True, "skipped": "no step of this task in this run"}
    decs = [r for r in read_records(a.decisions_log) if same_task(r.get("task_key"), a.task_key) and r.get("run_id") == a.run_id]
    info_task = re.search(r"المهمة\s*([0-9]+)", a.task_key or "")
    spec = (re.search(r"([0-9]{3}-[A-Za-z0-9][A-Za-z0-9_-]*)", a.task_key or "") or [None, ""])[1] if a.task_key else ""
    auto = {}
    for r in decs:
        c = "P5" if r.get("kind") == "P5" else (r.get("verdict") if r.get("by") == "AUTO-RULE" else (r.get("verdict_word") or r.get("verdict") or "?"))
        auto[f"{r.get('by')}:{c}"] = auto.get(f"{r.get('by')}:{c}", 0) + 1
    reg = {}
    if a.regression_role and info_task:
        rec, _ = companion(argparse.Namespace(repo=a.repo), spec, int(info_task.group(1)), a.regression_role)
        sp = companion_summary(rec)
        if sp and os.path.isfile(sp):
            labels = summary_labels(sp)
            secs = 0
            for ln in read_text_file(sp).split("\n"):
                cells = ln.split("\t")
                if len(cells) >= 3 and cells[2].strip().isdigit():
                    secs += int(cells[2].strip())
            reg = {"role": a.regression_role, "tests": sum(v["ran"] for v in labels.values()), "commands": len(labels), "seconds": secs}
    def num(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return 0.0
    line = {"ts": now_iso(), "run_id": a.run_id, "spec": spec, "task_key": a.task_key, "task_id": task_id_of(a.task_key), "task_no": int(info_task.group(1)) if info_task else None,
            "sensitive": json.loads(a.sensitive_json) if a.sensitive_json else None, "accepted_by": a.accepted_by or None,
            "outcome": a.outcome, "exec_model": a.exec_model, "review_mode": a.review_mode,
            "steps": [{**{k: s.get(k) for k in ("role", "model", "account", "start", "end", "work_seconds", "wait_limits", "wait_power",
                                                "wait_regression", "rc", "cost_usd", "input_tokens", "output_tokens")},
                       **{k: s.get(k) for k in FIX3_STEP_KEYS if k in s}} for s in steps],
            "work_seconds": sum(num(s.get("work_seconds")) for s in steps),
            "wait_seconds": {k: sum(num(s.get(k)) for s in steps) for k in ("wait_limits", "wait_power", "wait_regression")},
            "rounds": a.rounds, "needs_fix": json.loads(a.needs_fix_json) if a.needs_fix_json else [],
            "auto_decisions": auto, "escalations": json.loads(a.escalations_json) if a.escalations_json else [],
            "regression": reg or None, "cost_usd": round(sum(num(s.get("cost_usd")) for s in steps), 4),
            "accounts": sorted({str(s.get("account")) for s in steps if s.get("account")})}
    line["minutes"] = round((line["work_seconds"] + sum(line["wait_seconds"].values())) / 60.0, 1)
    model_steps = [s for s in steps if s.get("model")]
    line["sessions"] = {"resumed": sum(1 for s in model_steps if str(s.get("resumed")) == "1"),        # v4-fix3 §8
                        "resumed_across_tasks": sum(1 for s in model_steps if str(s.get("resumed_across_tasks")) == "1"),
                        "new": sum(1 for s in model_steps if str(s.get("resumed")) == "0"),
                        "new_reasons": [s.get("new_session_reason") for s in model_steps if s.get("new_session_reason")],
                        "tool_calls": sum(int(num(s.get("tool_calls"))) for s in model_steps)}
    for f in (a.out, a.hub_out):
        if f:
            append_record(f, line)
    return {"ok": True, "line": line}


def fix3_sessions_report(a, metrics, esc) -> list:
    """v4-fix3 §8: resumes, new sessions and why, the average cost per task against the last run before fix3"""
    out = ["", "## الجلسات (v4-fix3)", ""]
    steps = [s for m in metrics for s in (m.get("steps") or []) if s.get("model")]
    res = sum(1 for s in steps if str(s.get("resumed")) == "1")
    across = sum(1 for s in steps if str(s.get("resumed_across_tasks")) == "1")
    new = [s for s in steps if str(s.get("resumed")) == "0"]
    why = {}
    for s in new:
        k = s.get("new_session_reason") or s.get("role") or "?"
        why[k] = why.get(k, 0) + 1
    out.append(f"- الاستئنافات: {res} (عبر المهام: {across}) · الجلسات الجديدة: {len(new)}"
               + (" — " + "، ".join(f"{esc(k)}×{v}" for k, v in sorted(why.items())) if why else ""))
    # task cost = every step of the same (spec, task_no) across all <run>_metrics.jsonl next to --metrics, not this run's steps alone
    # v4-fix4 §3: by task_id, every step of every <run>_steps.jsonl and <run>_metrics.jsonl (one step counted once)
    tasks = all_runs_task_costs(os.path.dirname(os.path.abspath(a.metrics)) if a.metrics else "", with_steps=True, all_steps=True)
    done = sorted({(m.get("spec"), m.get("task_no")) for m in metrics if m.get("accepted_by")}, key=lambda k: (str(k[0]), k[1] or 0))
    avg = round(sum(tasks.get(k, {}).get("cost", 0.0) for k in done) / len(done), 2) if done else None
    # pre-fix3 baseline = accepted tasks none of whose steps (in any run) carries the fix3 "resumed" key;
    # it also counts <run>_steps.jsonl steps of a (run, task) that has no line in that run's _metrics.jsonl
    btasks = all_runs_task_costs(os.path.dirname(os.path.abspath(a.metrics)) if a.metrics else "", with_steps=True, all_steps=True)
    pre = sorted((k for k, t in btasks.items() if t["accepted"] and not t["fix3"]), key=lambda k: (str(k[0]), k[1] or 0))
    base = round(sum(btasks[k]["cost"] for k in pre) / len(pre), 2) if pre else None
    line = f"- متوسط التكلفة للمهمة المقبولة (كل خطواتها عبر كل التشغيلات): {avg if avg is not None else '—'} $"
    if done:
        line += " (" + "، ".join(f"{k[1]}: {round(tasks.get(k, {}).get('cost', 0.0), 2)}" for k in done) + ")"
    if base is not None:
        nos = [k[1] for k in pre]
        rng = f"{min(nos)}–{max(nos)}" if all(isinstance(n, int) for n in nos) else "، ".join(str(n) for n in nos)
        line += f" · أساس ما قبل fix3 (المهام {rng}، {len(pre)} مهمة): {base} $"
        if avg is not None and base:
            line += f" · الفرق {round(100.0 * (avg - base) / base, 1)}%"
    else:
        line += " · لا مهمة مقبولة قبل fix3 في ملفات *_metrics.jsonl للمقارنة"
    out.append(line)
    return out


def all_runs_task_costs(log_dir: str, with_steps: bool = False, all_steps: bool = False) -> dict:
    """(spec, task_no) → {cost, accepted, fix3} summed over every step of every <run>_metrics.jsonl in log_dir.
    with_steps: also the <run>_steps.jsonl steps of a (run, spec, task_no) that has no line in <run>_metrics.jsonl.
    A step seen twice (same run, task, role, start and cost) counts once, whichever file it came from."""
    out, seen, covered = {}, set(), set()
    if not log_dir or not os.path.isdir(log_dir):
        return out

    def add(run_id, k, s):
        sig = (run_id, k, s.get("role"), s.get("start"), str(s.get("cost_usd")))
        if sig in seen:
            return
        seen.add(sig)
        t = out.setdefault(k, {"cost": 0.0, "accepted": False, "fix3": False})
        t["fix3"] = t["fix3"] or "resumed" in s
        try:
            t["cost"] += float(s.get("cost_usd") or 0)
        except (TypeError, ValueError):
            pass

    names = sorted(os.listdir(log_dir))
    for name in names:
        if not name.endswith("_metrics.jsonl"):
            continue
        for r in read_records(os.path.join(log_dir, name)):
            if r.get("task_no") is None:
                continue
            k = (r.get("spec"), r.get("task_no"))
            t = out.setdefault(k, {"cost": 0.0, "accepted": False, "fix3": False})
            t["accepted"] = t["accepted"] or bool(r.get("accepted_by"))
            covered.add((r.get("run_id"), k))
            for s in r.get("steps") or []:
                add(r.get("run_id"), k, s or {})
    if with_steps:
        for name in names:
            if not name.endswith("_steps.jsonl"):
                continue
            for s in read_records(os.path.join(log_dir, name)):
                tid = str(s.get("task_id") or task_id_of(s.get("task_key")))   # v4-fix4 §3: task_id, else from task_key
                im = re.fullmatch(r"([0-9]{3}-[A-Za-z0-9][A-Za-z0-9_-]*)#([0-9]+)", tid)
                if not im:
                    continue
                k = (im.group(1), int(im.group(2)))
                if (s.get("run_id"), k) in covered and not all_steps:   # v4-fix4: all_steps ⇒ every step, deduped by signature
                    continue
                add(s.get("run_id"), k, s)
    return out


def cmd_run_report(a) -> dict:
    """§9.2: the v4 sections of <run>_summary.md (appended by the loop)."""
    metrics = [r for r in read_records(a.metrics) if r.get("run_id") == a.run_id] if a.metrics else []
    decs = [r for r in read_records(a.decisions_log) if r.get("run_id") == a.run_id]
    state = load_json(a.state, {}) if a.state and os.path.isfile(a.state) else {}
    out = ["", "## الأرقام (v4)", "", "| المهمة | الدقائق | النماذج | الجولات | القرارات | القبول | حساسة ولماذا |", "|---|---|---|---|---|---|---|"]
    def esc(x):
        return str(x).replace("|", "\\|").replace("\n", " ")
    for m in metrics:
        models = sorted({f"{s.get('role')}:{s.get('model')}" for s in m.get("steps") or []})
        sens = m.get("sensitive") or {}
        out.append(f"| {esc(m.get('task_no'))} | {m.get('minutes')} | {esc(', '.join(models))} | {m.get('rounds')} | "
                   f"{esc(', '.join(f'{k}×{v}' for k, v in (m.get('auto_decisions') or {}).items()) or '—')} | {esc(m.get('accepted_by') or m.get('outcome'))} | "
                   f"{'نعم — ' + esc('؛ '.join(sens.get('reasons') or [])[:200]) if sens.get('sensitive') else 'لا'} |")
    if not metrics:
        out.append("| — | — | — | — | — | — | — |")
    out += ["", "## القرارات الآلية (v4)", ""]
    out += [f"- `{r.get('id')}` · {r.get('by')} · {r.get('verdict_word') or r.get('verdict')}{' · حساس' if r.get('sensitive') else ''}: "
            f"{esc(' '.join(str(r.get('decision_ar') or '').split())[:220])}" for r in decs] or ["لا شيء."]
    out += ["", "## الهجرات المعتمدة ونسخ القاعدة", ""]
    p5 = [r for r in decs if r.get("kind") == "P5"]
    out += [f"- {r.get('decision_ar')} — {r.get('by')} ({r.get('model') or '—'})" for r in p5] or ["لا هجرة معتمدة في هذا التشغيل."]
    for b in state.get("db_backups") or []:
        out.append(f"- نسخة: `{b.get('path')}` · {b.get('size')} بايت · sha256 `{str(b.get('sha256'))[:16]}…` · أمر الاسترجاع (للمالك وحده، لا يُشغَّل آلياً): `{b.get('restore_command')}`")
    esc_rows = [f"- المهمة {m.get('task_no')}: {', '.join(m.get('escalations') or [])}" for m in metrics if m.get("escalations")]
    out += ["", "## تصعيدات المنفّذ", ""] + (esc_rows or ["لا شيء."])
    deferred, seen_d = [], set()
    for d in (read_records(a.deferred) if a.deferred else []):   # v4-fix2: one line per (task, id)
        k = (d.get("task_key") or d.get("task_no"), d.get("id") or ("text", d.get("text")))
        if k not in seen_d:
            seen_d.add(k)
            deferred.append(d)
    out += ["", "## بنود DEFERRED-OWNER", ""] + ([f"- `{d.get('id') or '—'}` (المهمة {d.get('task_no')}): {esc(str(d.get('text') or '').strip().rstrip('`*').strip())}" for d in deferred] or ["لا شيء."])
    self_acc = [m for m in metrics if str(m.get("accepted_by") or "").startswith("SELF-ACCEPTED")]
    sens_acc = [m for m in metrics if m not in self_acc and (m.get("sensitive") or {}).get("sensitive") and m.get("accepted_by")]
    out += ["", "## ينتظر مراجعتك سطراً بسطر", ""]
    out += [f"- المهمة {m.get('task_no')} — **بلا مراجعة مستقلة** ({m.get('accepted_by')})" for m in self_acc]
    out += [f"- المهمة {m.get('task_no')} — حساسة: {esc('؛ '.join((m.get('sensitive') or {}).get('reasons') or [])[:200])}" for m in sens_acc]
    out += [f"- قرار `{r.get('id')}` ({r.get('by')}) موسوم حساس" for r in decs if r.get("sensitive") is True and r.get("kind") != "P5"]
    orv = []                                          # v4-fix4 §5: the owner's list lives in .claude/logs/<spec>_owner_review.md
    try:
        spec = Doc(a.handoff).read().get("spec") or ""
    except (OSError, ToolError):
        spec = ""
    if SPEC_STRICT_RE.match(spec):
        orp = os.path.join(a.repo, owner_review_rel(spec))
        if os.path.isfile(orp):
            cur = None
            for ln in read_text_file(orp).split("\n"):
                m = OWNER_ITEM_RE.match(ln)
                if m:
                    cur = int(m.group(1)) if int(m.group(1)) > getattr(a, "owner_review_before", 0) else None
                    if cur is not None:
                        orv.append(ln.strip())
            out += [f"- {esc(x[:300])}" for x in orv]
            out.append(f"- القائمة كاملة: `{owner_review_rel(spec)}` ({len(owner_review_items(orp))} بنداً؛ الجديد في هذا التشغيل: {len(orv)})")
    if not (self_acc or sens_acc or orv or any(r.get("sensitive") is True for r in decs)):
        out.append("لا شيء جديد في هذا التشغيل.")
    lessons = []
    if a.lessons and os.path.isfile(a.lessons):
        ll = [ln for ln in read_text_file(a.lessons).split("\n") if re.match(r"^\s*`?(LESSON:|MEMORY-FULL)", ln)]
        lessons = ll[a.lessons_before:]
    out += ["", "## الدروس المقترحة الجديدة", ""] + ([f"- {esc(x.strip())}" for x in lessons] or ["لا شيء."])
    out += fix3_sessions_report(a, metrics, esc)
    pf = state.get("preflight") or {}
    warns = pf.get("warnings") or []
    out += ["", "## تحذيرات فحص الإقلاع", ""] + ([f"- {esc(w)}" for w in warns] or ["لا شيء."])
    text = "\n".join(out) + "\n"
    if a.out:
        with open(a.out, "ab") as fh:
            fh.write(text.encode("utf-8"))
    return {"ok": True, "lines": len(out)}


def cmd_power_status(a) -> dict:
    exe = os.environ.get("HANDOFF_POWERSHELL", "powershell.exe")
    try:
        p = subprocess.run([exe, "-NoProfile", "-Command", "(Get-CimInstance Win32_Battery | Select-Object -First 1 -ExpandProperty BatteryStatus)"],
                           capture_output=True, timeout=a.ps_timeout)
        out = p.stdout.decode("utf-8", "replace").strip()
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return {"known": False, "on_ac": True, "battery_status": None, "detail": exc.__class__.__name__}
    if not out:
        return {"known": True, "on_ac": True, "battery_status": None, "detail": "no battery"}
    try:
        n = int(out.split()[0])
    except ValueError:
        return {"known": False, "on_ac": True, "battery_status": None, "detail": out[:80]}
    return {"known": True, "on_ac": n == 2, "battery_status": n}


def runner_path(repo: str, spec: str):
    shared = os.path.join(repo, "tools", "test-infra", "run-regression.ps1")
    if os.path.isfile(shared):
        return shared, "shared"
    own = os.path.join(spec_dir(repo, spec), "baseline", "run-baseline.ps1")
    common = os.path.join(repo, "tools", "test-infra", "run-baseline.ps1")
    # 029 (R-13, V-5): no runner of its own in the spec folder => the shared copy (same name, no -Spec)
    if not os.path.isfile(own) and os.path.isfile(common):
        return common, "common"
    return own, "spec"


def free_gb(path: str, env_key: str) -> float:
    if os.environ.get(env_key):
        return float(os.environ[env_key])
    st = os.statvfs(path)
    return st.f_bavail * st.f_frsize / (1024 ** 3)


PREFLIGHT_MIN_FREE_CONN = 30


def cmd_preflight(a) -> dict:
    """§7 — before any model call, no model, read-only. Every item carries ok + detail; warnings never stop."""
    t0 = time.time()
    items, warnings = [], []

    def put(n, name, ok, detail):
        items.append({"n": n, "name": name, "ok": bool(ok), "detail": detail})

    cdir = claude_dir(a.repo)
    # 1
    bad = []
    if os.path.exists(os.path.join(cdir, "STOP_LOOP")):
        bad.append(".claude/STOP_LOOP موجود")
    if not a.lock_held_by_caller and a.lock_file and os.path.exists(a.lock_file):
        try:      # the inode among the FLOCK entries of /proc/locks: checked without taking the lock
            ino = os.stat(a.lock_file).st_ino
            held = {int(ln.split()[5].split(":")[2]) for ln in open("/proc/locks").read().splitlines()
                    if len(ln.split()) >= 6 and ln.split()[1] == "FLOCK" and ln.split()[5].count(":") == 2}
            if ino in held:
                bad.append("حلقة أخرى تعمل (القفل مأخوذ)")
        except (OSError, ValueError) as exc:
            bad.append(f"القفل: {exc.__class__.__name__}")
    try:
        rc, out, err = run_git(["--version"], a.repo, a.git, 20)
        if rc != 0:
            bad.append(f"{a.git} لا يعمل (exit {rc})")
    except ToolError as exc:
        bad.append(str(exc))
    put(1, "لا حلقة أخرى · لا STOP_LOOP · git.exe يعمل", not bad, "؛ ".join(bad) or "سليم")
    # 2 + 3
    info, doc = {}, None
    try:
        doc = Doc(a.handoff)
        info = doc.read()
    except (OSError, UnicodeDecodeError) as exc:
        put(3, "HANDOFF.md", False, f"لا يُقرأ: {exc.__class__.__name__}")
    bad = []
    if info:
        try:
            br = git_ok(["rev-parse", "--abbrev-ref", "HEAD"], a.repo, a.git, a.timeout).strip()
            if br != info["branch"]:
                bad.append(f"الفرع {br} ≠ فرع HANDOFF.md {info['branch'] or '—'}")
            if br in ("main", "master"):
                bad.append(f"الفرع {br}")
            st = git_ok(["status", "--porcelain"], a.repo, a.git, a.timeout)
            if st.strip():
                bad.append(f"الشجرة غير نظيفة ({len(st.strip().splitlines())} مسار)")
            if info["base"]:
                r2, _, _ = run_git(["merge-base", "--is-ancestor", info["base"], "HEAD"], a.repo, a.git, a.timeout)
                if r2 != 0:
                    bad.append("HEAD لا ينحدر من القاعدة")
            else:
                bad.append("لا قاعدة في الرأس")
            tn = info.get("task_no") or 0
            if tn > 1:
                pref = f"rp/{info['spec'][:3]}-{tn - 1:02d}-"
                tags = [t for t in git_ok(["tag", "-l", pref + "*-after"], a.repo, a.git, a.timeout).split("\n") if t.strip()]
                if not tags:
                    bad.append(f"لا وسم -after للمهمة {tn - 1} ({pref}*-after)")
        except ToolError as exc:
            bad.append(str(exc))
        put(2, "الفرع · الشجرة · القاعدة · آخر وسم -after", not bad, "؛ ".join(bad) or f"{info['branch']} نظيفة")
        bad = []
        if not info["status_ok"]:
            bad.append(f"STATUS غير صالح ({info['status_count']} سطر)")
        elif info["status"] not in ("READY_FOR_CODE", "NEEDS_FIX", "READY_FOR_REVIEW"):
            bad.append(f"الحالة {info['status']} غير قابلة للتشغيل")
        mig_lines = [ln for ln in doc.lines if re.match(r"^[\s>*`_]*MIGRATION[\s*`_]*:", ln)]
        if mig_lines and not MIGRATION_RE.match(mig_lines[0]):
            bad.append("سطر MIGRATION: لا يُحلَّل")
        if info["migration_mode"] == "allowed" and not info["migration_items"]:
            bad.append("MIGRATION: allowed بلا app/NNNN")
        tmd = os.path.join(spec_dir(a.repo, info["spec"]), "tasks.md")
        if not info["task_no"] or not os.path.isfile(tmd) or not task_section(tmd, info["task_no"]):
            bad.append(f"المهمة {info.get('task_no')} غير موجودة في tasks.md")
        put(3, "HANDOFF.md · الحالة · MIGRATION · tasks.md", not bad, "؛ ".join(bad) or f"{info['status']} · المهمة {info['task_no']}")
    # 4
    bad = []
    py = os.path.join(a.repo, a.python)
    if not os.path.isfile(py):
        bad.append(f"{a.python} مفقود")
    elif not a.skip_manage_check:
        try:
            p = subprocess.run([py, "-X", "utf8", "manage.py", "check"], cwd=os.path.join(a.repo, a.manage_dir), capture_output=True, timeout=120)
            if p.returncode != 0:
                bad.append(f"manage.py check exit {p.returncode}: {(p.stdout + p.stderr).decode('utf-8', 'replace').strip()[-160:]}")
        except subprocess.TimeoutExpired:
            bad.append("manage.py check تجاوز 120ث")
        except OSError as exc:
            bad.append(f"manage.py check: {exc.__class__.__name__}")
    if not os.path.isdir(os.path.join(a.repo, "node_modules")):
        bad.append("node_modules مفقود")
    rp, kind = runner_path(a.repo, info.get("spec") or "")
    if not os.path.isfile(rp):
        bad.append(f"المشغّل مفقود: {os.path.relpath(rp, a.repo)}")
    if not os.path.isfile(os.path.join(a.repo, "tools", "test-infra", "sharwa_test_runner.py")):
        bad.append("tools/test-infra/sharwa_test_runner.py مفقود")
    put(4, "venv · manage.py check · node_modules · المشغّل", not bad, "؛ ".join(bad) or f"سليم (المشغّل: {os.path.relpath(rp, a.repo)})")
    # 5 + 9
    bad, server_major = [], 0
    try:
        for test in (False, True):
            conn = db_conn(a.repo, test)
            rc, out, err = psql(conn, "SELECT 1", 15)
            if rc != 0 or out.strip() != "1":
                bad.append(f"{'قاعدة الاختبار' if test else 'قاعدة التطوير'} {conn['name']} لا ترد: {err or out[:80]}")
        conn = db_conn(a.repo, False)
        # v4-fix3 §7: the AVAILABLE connections (max − superuser_reserved − used) ≥ 30, not «client connections < 15»
        rc, out, err = psql(conn, "SELECT count(*) FROM pg_stat_activity WHERE backend_type = 'client backend'; SHOW max_connections; "
                                  "SHOW superuser_reserved_connections; SHOW server_version_num", 15)
        vals = [x.strip() for x in out.split("\n") if x.strip()]
        if rc == 0 and len(vals) >= 4:
            used, mx, reserved, server_major = int(vals[0]), int(vals[1]), int(vals[2]), int(vals[3]) // 10000
            avail = mx - reserved - used
            conn_note = f"المتاح {avail} = max_connections {mx} − المحجوزة {reserved} − المستعملة {used} (≥ {PREFLIGHT_MIN_FREE_CONN})"
            if avail < PREFLIGHT_MIN_FREE_CONN:
                bad.append(f"الاتصالات المتاحة {avail} < {PREFLIGHT_MIN_FREE_CONN} (max_connections {mx} − المحجوزة {reserved} − المستعملة {used})")
        elif not bad:
            bad.append(f"تعذّر عدّ الاتصالات: {err[:80]}")
    except ToolError as exc:
        bad.append(str(exc))
    put(5, f"PostgreSQL: SELECT 1 على التطوير والاختبار · الاتصالات المتاحة ≥ {PREFLIGHT_MIN_FREE_CONN}", not bad, "؛ ".join(bad) or ("سليم · " + locals().get("conn_note", "")))
    # 6
    bad = []
    last_dump = 0
    bdir = os.path.join(a.repo, ".claude", "logs", "backup", "db")
    if os.path.isdir(bdir):
        sizes = [(os.path.getmtime(os.path.join(bdir, x)), os.path.getsize(os.path.join(bdir, x))) for x in os.listdir(bdir) if x.endswith(".dump")]
        last_dump = max(sizes)[1] if sizes else 0
    try:
        c_free = free_gb("/mnt/c" if os.path.isdir("/mnt/c") else a.repo, "HANDOFF_FREE_GB_C")      # the Windows drive C:
        w_free = free_gb(os.path.expanduser("~"), "HANDOFF_FREE_GB_WSL")
        need = max(a.min_free_gb, 3 * last_dump / (1024 ** 3))
        if c_free < need:
            bad.append(f"C: {c_free:.1f} GB < {need:.1f} GB")
        if w_free < 2:
            bad.append(f"WSL {w_free:.1f} GB < 2 GB")
    except OSError as exc:
        bad.append(f"statvfs: {exc}")
        c_free = w_free = 0
    put(6, "المساحة الحرة", not bad, "؛ ".join(bad) or f"C: {c_free:.1f} GB · WSL {w_free:.1f} GB")
    # 7
    bad = []
    probe = load_json(a.models_probe, {}) if a.models_probe and os.path.isfile(a.models_probe) else {}
    checks = load_json(a.model_checks, {}) if a.model_checks and os.path.isfile(a.model_checks) else {}
    pm = (probe or {}).get("models") or {}
    try:
        pat = parse_iso(probe.get("probed_at")) if probe.get("probed_at") else None
    except ValueError:
        pat = None
    nowd = dt.datetime.now().astimezone()
    for model in sorted({m for m in (a.models or "").split(",") if m}):
        ok = isinstance(pm.get(model), dict) and pm[model].get("exit_code") == 0 and not pm[model].get("is_error")
        when = pat
        chk = ((checks or {}).get("fable") or {}).get(model)
        if isinstance(chk, dict) and chk.get("ok"):
            try:
                cw = parse_iso(chk.get("at"))
                ok, when = True, max(x for x in (when, cw) if x)
            except (ValueError, TypeError):
                pass
        if not ok:
            bad.append(f"{model}: لا فحص ناجح في models-probe.json")
        elif not when or (nowd - when).total_seconds() > a.probe_max_age_hours * 3600:
            bad.append(f"{model}: آخر فحص {when.strftime('%Y-%m-%d %H:%M') if when else '—'} أقدم من {a.probe_max_age_hours} ساعة")
    put(7, "models-probe.json حديث لكل نموذج", not bad, "؛ ".join(bad) or (a.models or "—"))
    # 8
    bad = []
    for name in CONTROL_FILES:
        if not os.path.isfile(os.path.join(cdir, name)):
            bad.append(f".claude/{name} مفقود")
    sp = os.path.join(cdir, "SENSITIVE_PATHS")
    if os.path.isfile(sp):
        _, _, badp = parse_sensitive_paths(read_text_file(sp))
        bad += [f"SENSITIVE_PATHS:{x['line']} لا يُترجَم ({x['error']})" for x in badp]
    if os.path.isfile(os.path.join(cdir, "RED_LINE_PINS")) and info:
        pc = cmd_pins_check(argparse.Namespace(repo=a.repo, handoff=a.handoff, git=a.git, timeout=a.timeout, python=a.python,
                                               manage_dir=a.manage_dir, py_timeout=60, role="review,exec", allow_no_regression=1))
        bad += pc["problems"]
        warnings += pc.get("notes") or []
    put(8, "ملفات التحكّم · SENSITIVE_PATHS · ثوابت §8", not bad, "؛ ".join(bad) or "سليم")
    # 9
    if a.allow_migrations != "off":
        bad = []
        for exe, env_key in (("pg_dump", "HANDOFF_PG_DUMP"), ("pg_restore", "HANDOFF_PG_RESTORE")):
            b = os.environ.get(env_key, exe)
            try:
                p = subprocess.run([b, "--version"], capture_output=True, timeout=15)
                m = re.search(r"(\d+)(?:\.\d+)?", p.stdout.decode("utf-8", "replace"))
                major = int(m.group(1)) if m else 0
                if p.returncode != 0 or not major:
                    bad.append(f"{exe} لا يعمل")
                elif server_major and major < server_major:
                    bad.append(f"{exe} {major} < الخادم {server_major}")
            except (FileNotFoundError, subprocess.TimeoutExpired):
                bad.append(f"{exe} غير موجود")
        put(9, "pg_dump و pg_restore ≥ إصدار الخادم", not bad, "؛ ".join(bad) or f"سليم (الخادم {server_major or '?'})")
    # 10
    mem = os.path.join(cdir, "MEMORY.md")
    n = len(read_lines(mem)) if os.path.isfile(mem) else 0
    put(10, "MEMORY.md تحت سقفه", n < a.memory_cap, f"{n} سطراً من {a.memory_cap}")
    # warnings: .env flags not isolated by -ToolsOff, battery
    env = env_file(a.repo)
    rtext = read_text_file(rp) if os.path.isfile(rp) else ""
    isolated = set(re.findall(r"\$env:([A-Z_]+_ENABLED)\s*=\s*'false'", rtext))
    flags = sorted(k for k, v in env.items() if k.endswith("_ENABLED") and v.strip().lower() == "true")
    env_warn = [f"العلم {k}=true في .env ولا يعزله -ToolsOff في {os.path.relpath(rp, a.repo)} — قد يُفشل اختبارات تفترضه مطفأً (حقيقة معروفة، لا توقف)" for k in flags if k not in isolated]
    warnings += env_warn
    pw = cmd_power_status(argparse.Namespace(ps_timeout=20))
    if not pw.get("on_ac"):
        warnings.append(f"البطارية: BatteryStatus={pw.get('battery_status')} (ليس على الشاحن) — تنتظر الحلقة الشاحن قبل الانحدار والبناء")
    failed = [f"{x['n']}: {x['detail']}" for x in items if not x["ok"]]
    return {"ok": not failed, "failed": failed, "items": sorted(items, key=lambda x: x["n"]), "warnings": warnings,
            "env_flag_warnings": env_warn, "power": pw, "seconds": round(time.time() - t0, 1)}


# ── CLI ──────────────────────────────────────────────────────────────────────────────────────────────────

# ── v4-fix3: one implementer session per task, the spec journal, the spec map, the arbiter brief ─────────────
def cmd_stream_session(a) -> dict:
    """the session of a stream-json call: its id, the context size of its last API call (input + cache read + cache
    creation + output), the cache tokens, the tool calls and the cost — for --resume and the metrics."""
    sid, ctx, tools, last_usage = None, None, 0, None
    res = None
    if os.path.exists(a.jsonl):
        for ev in iter_events(a.jsonl):
            if ev.get("session_id"):
                sid = ev.get("session_id")
            t = ev.get("type")
            if t == "assistant":
                msg = ev.get("message") or {}
                for blk in msg.get("content") or []:
                    if isinstance(blk, dict) and blk.get("type") == "tool_use":
                        tools += 1
                if isinstance(msg.get("usage"), dict):
                    last_usage = msg["usage"]
            elif t == "result":
                res = ev
    u = (res or {}).get("usage") or {}
    if last_usage is None:
        it = u.get("iterations") or []
        last_usage = it[-1] if it and isinstance(it[-1], dict) else (u or None)
    if isinstance(last_usage, dict):
        ctx = sum(int(last_usage.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"))
    return {"session_id": sid or "", "context_tokens": ctx, "result_seen": res is not None, "is_error": bool((res or {}).get("is_error")),
            "subtype": (res or {}).get("subtype") or "", "cache_read_tokens": u.get("cache_read_input_tokens"),
            "cache_creation_tokens": u.get("cache_creation_input_tokens"), "input_tokens": u.get("input_tokens"),
            "output_tokens": u.get("output_tokens"), "cost_usd": (res or {}).get("total_cost_usd"), "tool_calls": tools}


JOURNAL_SECTIONS = ("ما بُني", "أنماط ثابتة في هذه المواصفة", "قرارات حية وأثرها على المهام القادمة",
                    "فخاخ خاصة بالمواصفة", "ما تحتاجه المهمة التالية")
JOURNAL_CAP = 150


def journal_path(repo: str, spec: str) -> str:
    return os.path.join(repo, ".claude", "logs", f"{spec}_journal.md")


def cmd_journal_check(a) -> dict:
    """the spec journal (v4-fix3 §8a): present, ≤ 150 lines, the five headings in order, written after the last acceptance"""
    spec = a.spec or Doc(a.handoff).read().get("spec") or ""
    path = journal_path(a.repo, spec)
    problems = []
    if not os.path.isfile(path):
        return {"ok": False, "path": path, "exists": False, "lines": 0, "problems": [f"الدفتر غير موجود: .claude/logs/{spec}_journal.md"]}
    lines = read_text_file(path).rstrip("\n").split("\n")
    if len(lines) > a.cap:
        problems.append(f"الدفتر {len(lines)} سطراً > السقف {a.cap}")
    heads = [i for i, ln in enumerate(lines) if ln.startswith("## ")]
    pos, missing = -1, []
    for title in JOURNAL_SECTIONS:
        hit = next((i for i in heads if title in lines[i] and i > pos), None)
        if hit is None:
            missing.append(title)
        else:
            pos = hit
    if missing:
        problems.append("أقسام ناقصة أو خارج الترتيب: " + "، ".join(missing))
    mtime = os.path.getmtime(path)
    if a.since and mtime < a.since:
        problems.append(f"الدفتر لم يُعَد كتابته بعد آخر قبول (عُدِّل {dt.datetime.fromtimestamp(mtime):%Y-%m-%d %H:%M:%S})")
    return {"ok": not problems, "path": path, "exists": True, "lines": len(lines), "missing": missing, "mtime": mtime, "problems": problems}


def spec_tags(a, spec: str, kind: str) -> list:
    """the spec's restore-point tags of one kind (before | after), oldest first, as (tag, short sha)"""
    num = spec[:3]
    out = git_ok(["for-each-ref", "--sort=creatordate", "--format=%(refname:short)\t%(objectname:short=8)\t%(*objectname:short=8)",
                  f"refs/tags/rp/{num}-*-{kind}"], a.repo, a.git, a.timeout)
    rows = []
    for ln in out.split("\n"):
        cells = ln.split("\t")
        if len(cells) >= 2 and cells[0]:
            rows.append((cells[0], (cells[2] if len(cells) > 2 and cells[2] else cells[1])))
    return rows


TS_EXPORT_RE = re.compile(r"^\s*export\s+(?:default\s+)?(?:declare\s+)?(?:async\s+)?(?:abstract\s+)?(function\*?|const|let|class|interface|type|enum)\s+([A-Za-z_$][A-Za-z0-9_$]*)", re.M)
TS_EXPORT_LIST_RE = re.compile(r"^\s*export\s*\{([^}]*)\}", re.M)


def py_public_names(path: str) -> list:
    import ast
    try:
        tree = ast.parse(read_text_file(path))
    except (SyntaxError, ValueError, OSError):
        return ["<لا يُحلَّل>"]
    names = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            names.append("class " + node.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            names.append(node.name + "()")
    return names


def ts_export_names(path: str) -> list:
    try:
        src = read_text_file(path)
    except OSError:
        return []
    names = [m.group(2) for m in TS_EXPORT_RE.finditer(src)]
    for m in TS_EXPORT_LIST_RE.finditer(src):
        names += [x.strip().split(" as ")[-1].strip() for x in m.group(1).split(",") if x.strip()]
    return list(dict.fromkeys(names))


def cmd_spec_map(a) -> dict:
    """(v4-fix3 §8a) the map of what the spec built, without any model: files changed since the spec's first -before
    tag grouped by folder with the added lines, the public names (ast for Python, export for TS/TSX), the accepted tags."""
    spec = a.spec or Doc(a.handoff).read().get("spec") or ""
    if not SPEC_STRICT_RE.match(spec):
        raise ToolError("--spec (or the HANDOFF.md first line) names no valid spec")
    befores = spec_tags(a, spec, "before")
    out_path = a.out or os.path.join(a.repo, ".claude", "logs", f"{spec}_map.md")
    lines = [f"# خريطة ما بُني في `{spec}` — يولّدها handoff_tool.py spec-map بلا نموذج", ""]
    if not befores:
        lines += ["لا وسم `-before` لهذه المواصفة بعد: لا شيء مبني."]
        entries, added = [], {}
    else:
        first = befores[0][0]
        lines += [f"منذ `{first}` حتى `HEAD`.", ""]
        entries = git_diff_entries(a, first)
        added = {}
        for ln in git_ok(["diff", "--numstat", first, "HEAD"], a.repo, a.git, a.timeout).split("\n"):
            cells = ln.split("\t")
            if len(cells) >= 3:
                added[cells[2].split(" => ")[-1].rstrip("}")] = cells[0]
    groups = {}
    for st, path in entries:
        groups.setdefault(os.path.dirname(path) or ".", []).append((st, path))
    body = []
    for folder in sorted(groups):
        body.append(f"## `{folder}/`")
        for st, path in sorted(groups[folder], key=lambda x: x[1]):
            names = []
            full = os.path.join(a.repo, path)
            if st != "D" and os.path.isfile(full):
                if path.endswith(".py"):
                    names = py_public_names(full)
                elif path.endswith((".ts", ".tsx")):
                    names = ts_export_names(full)
            extra = f" — {', '.join(names[:12])}{' …' if len(names) > 12 else ''}" if names else ""
            body.append(f"- {st} `{os.path.basename(path)}` (+{added.get(path, '?')}){extra}")
        body.append("")
    tags = spec_tags(a, spec, "after") if befores else []
    tail = ["## المهام المقبولة (الوسوم بترتيبها)", ""] + ([f"- `{t}` → `{sha}`" for t, sha in tags] or ["لا شيء بعد."])
    room = a.cap - len(lines) - len(tail) - 1
    if len(body) > room:
        body = body[:max(room - 1, 0)] + [f"… (اقتُطع: {len(entries)} ملفاً في المجموع؛ السقف {a.cap} سطراً)"]
    lines += body + tail
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    atomic_write_bytes(out_path, ("\n".join(lines) + "\n").encode("utf-8"))
    return {"ok": True, "path": out_path, "files": len(entries), "lines": len(lines), "accepted_tags": len(tags), "model_calls": 0}


def handoff_decision_block(doc: "Doc", dec_id: str, limit: int) -> list:
    """the lines of the block that names dec_id (from its line to the next decision marker or heading)"""
    for i, ln in enumerate(doc.lines):
        if dec_id and dec_id in ln and re.search(r"OWNER-DECISION|BLOCKED|STOP-POINT", ln):
            out = [ln]
            for nxt in doc.lines[i + 1:]:
                if nxt.startswith("#") or (re.search(r"^[\s>*_`-]*(OWNER-DECISION|AUTO-DECIDED|OWNER-DECIDED|BLOCKED|STOP-POINT)", nxt) and dec_id not in nxt):
                    break
                out.append(nxt)
            return out[:limit]
    return []


def cmd_brief(a) -> dict:
    """(v4-fix3 §6) the arbiter's short reading: red lines, the verdict modes and format, the decision digest, the spec
    journal, the HANDOFF.md header and the parts of the task the question needs — at most --cap lines."""
    if a.role != "arbiter":
        raise ToolError("--role must be arbiter")
    doc = Doc(a.handoff)
    info = doc.read()
    spec = info.get("spec") or ""
    out_path = a.out or os.path.join(a.repo, ".claude", "logs", f"{a.run_id or 'run'}_brief_arbiter.md")
    parts = []

    def block(title, rows, limit):
        rows = [r for r in rows]
        if len(rows) > limit:
            rows = rows[:limit - 1] + [f"… (اقتُطع؛ الأصل {len(rows)} سطراً — اقرأه من مصدره إن احتجت)"]
        parts.append((title, rows))

    rules = (read_text_file(a.rules_file).rstrip("\n").split("\n") if a.rules_file and os.path.isfile(a.rules_file) else [])
    block("## 1. الخطوط الحمراء وأوضاع الحكم وصيغته", rules or ["(لم تُمرَّر القواعد)"], 40)
    dig = a.digest or os.path.join(a.repo, ".claude", "logs", f"{spec}_decisions.md")
    drows = [ln for ln in read_text_file(dig).split("\n") if ln.startswith("|")] if os.path.isfile(dig) else []
    block("## 2. القرارات المحسومة (decisions-digest) — لا يُعاد فتح أيٍّ منها", drows or ["لا شيء."], 50)
    jp = journal_path(a.repo, spec)
    jrows = read_text_file(jp).rstrip("\n").split("\n") if os.path.isfile(jp) else ["(لا دفتر بعد — أول مهمة)"]
    block(f"## 3. دفتر المواصفة (.claude/logs/{spec}_journal.md)", jrows, 60)
    block("## 4. رأس HANDOFF.md", [ln for ln in doc.header_lines() if ln.strip()], 25)
    s1 = doc.section(1)
    block("## 5. القسم 1 من HANDOFF.md (المهمة)", [ln for ln in s1 if ln.strip()], 35)
    dblock = handoff_decision_block(doc, a.id, 40) if a.id else []
    block(f"## 6. السؤال `{a.id or '—'}` كما في HANDOFF.md", dblock or ["(لم يُعثر على كتلة القرار — اقرأها من HANDOFF.md)"], 40)
    lines = [f"# موجز المفوَّض — التشغيل {a.run_id or '—'} · {info.get('task_key') or ''}", "",
             "> يولّده handoff_tool.py brief --role arbiter. اقرأه بدل قائمة الإلزام الكاملة، ثم HANDOFF.md وما يحتاجه السؤال من الكود.", ""]
    for title, rows in parts:
        lines += [title, ""] + rows + [""]
    if len(lines) > a.cap:
        lines = lines[:a.cap - 1] + ["… (اقتُطع عند السقف)"]
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    atomic_write_bytes(out_path, ("\n".join(lines) + "\n").encode("utf-8"))
    return {"ok": True, "path": out_path, "lines": len(lines)}


def cmd_post_close_check(a) -> dict:
    """(v4-fix3 §4) after the implementer closed its own task: the commits since the HEAD the gate passed at touch only
    the restore-points file (and the spec's tasks.md); anything else is an edit after the gate."""
    spec = a.spec or Doc(a.handoff).read().get("spec") or ""
    tasks_md = f"apps/sharwa-front/specs/{spec}/tasks.md"
    out = git_ok(["diff", "--name-only", f"{a.since}..HEAD"], a.repo, a.git, a.timeout)
    files = [f.strip() for f in out.split("\n") if f.strip()]
    commits = [c for c in git_ok(["rev-list", f"{a.since}..HEAD"], a.repo, a.git, a.timeout).split("\n") if c.strip()]
    bad = [f for f in files if os.path.basename(f) != "restore-points.md" and f != tasks_md]
    return {"ok": not bad, "files": files, "offending": bad, "commits": len(commits),
            "problems": [f"تعديل بعد البوابة: {', '.join(bad[:8])}"] if bad else []}


def build_parser():
    p = argparse.ArgumentParser(prog="handoff_tool.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--handoff", default=os.environ.get("HANDOFF_FILE", "HANDOFF.md"))
    p.add_argument("--repo", default=os.environ.get("HANDOFF_REPO", "."))
    p.add_argument("--git", default=os.environ.get("HANDOFF_GIT", "git.exe"))
    p.add_argument("--timeout", type=int, default=int(os.environ.get("HANDOFF_GIT_TIMEOUT", "60")))
    p.add_argument("--field", help="print only this key of the result (plain text; bool as 1/0; lists/dicts as JSON)")
    p.add_argument("--shell", action="store_true", help="print KEY=value lines for bash eval")
    p.add_argument("--prefix", default="H_", help="variable prefix for --shell")
    # the same three output options are accepted after the sub-command too
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--field", default=argparse.SUPPRESS)
    common.add_argument("--shell", action="store_true", default=argparse.SUPPRESS)
    common.add_argument("--prefix", default=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="cmd", required=True)
    _add = sub.add_parser
    sub.add_parser = lambda name, **kw: _add(name, parents=[common], **kw)
    sub.add_parser("read")
    s = sub.add_parser("markers"); s.add_argument("--section", type=int, required=True)
    s = sub.add_parser("decision-text"); s.add_argument("--id", required=True); s.add_argument("--section", type=int, default=4, choices=[3, 4])
    s.add_argument("--scope", default="full", choices=["full", "classify"]); s.add_argument("--marker", default="")
    sub.add_parser("next-status")
    s = sub.add_parser("apply-decision")
    s.add_argument("--id", required=True); s.add_argument("--model-tag", default=""); s.add_argument("--model-name", default="")
    s.add_argument("--verdict-json", default=""); s.add_argument("--next-status-json", default="")
    s.add_argument("--decisions-log", required=True); s.add_argument("--run-id", required=True)
    s.add_argument("--by", default="auto", choices=["auto", "owner", "AUTO-OPUS", "AUTO-FABLE", "AUTO-SONNET"]); s.add_argument("--status", default="")
    s.add_argument("--text-file", default=""); s.add_argument("--line", type=int, default=0)
    # v3.1 (delegation, only with --by AUTO-OPUS|AUTO-FABLE)
    s.add_argument("--section", type=int, default=4, choices=[3, 4]); s.add_argument("--level", type=int, default=0)
    s.add_argument("--escalated-from", default=""); s.add_argument("--hold-status-while-pending", action="store_true")
    s.add_argument("--set-base", default="")
    # v3.2 (delegation): a non-migration STOP-POINT of section 3, and a live-call budget (AUTO-FABLE only)
    s.add_argument("--marker", default="", choices=["", "BLOCKED", "OWNER-DECISION", "STOP-POINT"])
    s.add_argument("--budget", action="store_true"); s.add_argument("--live-call-cap", type=int, default=0)
    s.add_argument("--budget-used-before", type=int, default=-1)
    s.add_argument("--autonomous", action="store_true", help="v4: APPROVE|DIRECT|DENY, the tag names the model")
    s = sub.add_parser("budget-used"); s.add_argument("--task-key", required=True); s.add_argument("--decisions-log", required=True)
    s.add_argument("--cap", type=int, default=0)
    s = sub.add_parser("decision-count"); s.add_argument("--task-key", required=True); s.add_argument("--auto-since-owner", action="store_true")
    s.add_argument("--decisions-log", required=True)
    s = sub.add_parser("set-base"); s.add_argument("--base", required=True); s.add_argument("--tag", required=True); s.add_argument("--old", required=True)
    s.add_argument("--decisions-log", required=True); s.add_argument("--run-id", required=True)
    s = sub.add_parser("gen-id"); s.add_argument("--id-prefix", required=True); s.add_argument("--decisions-log", required=True)
    s = sub.add_parser("archive-log"); s.add_argument("--archive", required=True); s.add_argument("--max", type=int, default=25); s.add_argument("--keep", type=int, default=12)
    s = sub.add_parser("accounts-pick"); s.add_argument("--accounts", required=True); s.add_argument("--state", required=True); s.add_argument("--model", required=True); s.add_argument("--exclude", default="")
    s = sub.add_parser("accounts-cooldown"); s.add_argument("--state", required=True); s.add_argument("--account", required=True); s.add_argument("--model", required=True)
    s.add_argument("--until", default=""); s.add_argument("--minutes", type=float, default=None); s.add_argument("--clear", action="store_true"); s.add_argument("--touch", action="store_true"); s.add_argument("--probe", action="store_true")
    s = sub.add_parser("accounts-resume"); s.add_argument("--state", required=True); s.add_argument("--account", default=""); s.add_argument("--model", default=""); s.add_argument("--signal", default="")
    s = sub.add_parser("accounts-signal-consume"); s.add_argument("--state", required=True); s.add_argument("--signal", default=""); s.add_argument("--model", default="")
    s = sub.add_parser("state-write"); s.add_argument("--path", required=True); s.add_argument("--set", action="append", default=[]); s.add_argument("--set-json", action="append", default=[])
    s.add_argument("--reset", action="store_true", help="replace the whole file (no merge)"); s.add_argument("--unset", action="append", default=[], metavar="KEY")
    s = sub.add_parser("classify-limit"); s.add_argument("--jsonl"); s.add_argument("--json"); s.add_argument("--stderr"); s.add_argument("--patterns", required=True); s.add_argument("--grace-minutes", type=int, default=4)
    s = sub.add_parser("migration-scan"); s.add_argument("--before-tag", required=True); s.add_argument("--mode", default="off", choices=["off", "spec", "on", "auto"])
    s.add_argument("--declared", default=""); s.add_argument("--migration-line", default="none"); s.add_argument("--header-no-migration", type=int, default=0)
    s.add_argument("--tasks-md", default=""); s.add_argument("--task-no", type=int, default=0); s.add_argument("--run-sqlmigrate", type=int, default=1)
    s.add_argument("--python", default="apps/sharwa-saas/venv/Scripts/python.exe"); s.add_argument("--manage-dir", default="apps/sharwa-saas"); s.add_argument("--sql-timeout", type=int, default=180)
    s = sub.add_parser("migration-verify"); s.add_argument("--scan-json", required=True)
    s = sub.add_parser("decision-class"); s.add_argument("--text", default=""); s.add_argument("--text-file"); s.add_argument("--never-re", default=""); s.add_argument("--critical-re", default="")
    s = sub.add_parser("verdict-check"); s.add_argument("--verdict", required=True); s.add_argument("--id", required=True); s.add_argument("--floor", default="non-critical")
    s.add_argument("--delegate", action="store_true"); s.add_argument("--level", type=int, default=0, choices=[0, 1, 2])
    s.add_argument("--budget-cap", type=int, default=None, help="v3.2: the live calls still available for this task (budget decision)")
    s.add_argument("--autonomous", action="store_true", help="v4: APPROVE | DIRECT | DENY (+ ESCALATE at level 1)")
    s = sub.add_parser("decision-exists"); s.add_argument("--id", required=True); s.add_argument("--decisions-log", required=True); s.add_argument("--spec", default="")
    s = sub.add_parser("status-diff"); s.add_argument("--before", required=True); s.add_argument("--after", required=True)
    s = sub.add_parser("memory-check"); s.add_argument("--before", required=True); s.add_argument("--after", required=True); s.add_argument("--cap", type=int, default=80)
    s.add_argument("--max-added", type=int, default=1)
    s = sub.add_parser("stream-text"); s.add_argument("--jsonl", required=True)
    s = sub.add_parser("stream-result"); s.add_argument("--jsonl", required=True)
    s = sub.add_parser("stream-format"); s.add_argument("--jsonl", required=True); s.add_argument("--out", required=True); s.add_argument("--follow", action="store_true"); s.add_argument("--stop-flag", default=""); s.add_argument("--parent-pid", type=int, default=0)
    s = sub.add_parser("tasks-progress"); s.add_argument("--project", required=True)
    tl_default = os.environ.get("HANDOFF_TASKLIST", "tasklist.exe")
    s = sub.add_parser("regression-register"); s.add_argument("--role", required=True, choices=REG_ROLES); s.add_argument("--outdir", required=True)
    s.add_argument("--pid", required=True); s.add_argument("--flags", required=True); s.add_argument("--git-timeout", type=int, default=20)
    s = sub.add_parser("regression-check"); s.add_argument("--role", required=True, choices=REG_ROLES); s.add_argument("--git-timeout", type=int, default=20)
    s.add_argument("--include-exec", type=int, default=0)
    s.add_argument("--tasklist", default=tl_default); s.add_argument("--tasklist-timeout", type=int, default=10)
    s = sub.add_parser("regression-status"); s.add_argument("--role", required=True, choices=REG_ROLES); s.add_argument("--since", type=float, default=0)
    s.add_argument("--tail", type=int, default=0); s.add_argument("--tasklist", default=tl_default); s.add_argument("--tasklist-timeout", type=int, default=10)
    s = sub.add_parser("header-normalize"); s.add_argument("--run-id", default=""); s.add_argument("--check", action="store_true")
    s = sub.add_parser("verdict-save"); s.add_argument("--id", required=True); s.add_argument("--dir", required=True)
    s.add_argument("--verdict", required=True); s.add_argument("--decision-text", required=True)
    s.add_argument("--section", type=int, required=True, choices=[3, 4]); s.add_argument("--marker", required=True)
    s.add_argument("--level", type=int, required=True, choices=[1, 2]); s.add_argument("--model", required=True)
    s.add_argument("--model-tag", required=True); s.add_argument("--by", required=True, choices=sorted(DELEGATE_TAGS))
    s.add_argument("--floor", required=True); s.add_argument("--escalated-from", default=""); s.add_argument("--budget", action="store_true")
    s.add_argument("--run-id", default="")
    s = sub.add_parser("verdict-load"); s.add_argument("--id", required=True); s.add_argument("--dir", required=True)
    s.add_argument("--decision-text", required=True); s.add_argument("--section", type=int, required=True, choices=[3, 4])
    s.add_argument("--marker", required=True); s.add_argument("--raw-out", default="")
    # v4 (autonomous mode)
    pyd, mdd = "apps/sharwa-saas/venv/Scripts/python.exe", "apps/sharwa-saas"
    s = sub.add_parser("sensitivity"); s.add_argument("--tasks-md", default=""); s.add_argument("--decisions-log", default="")
    s.add_argument("--escalated", type=int, default=0); s.add_argument("--write", type=int, default=0)
    s = sub.add_parser("gate-check"); s.add_argument("--migration-report", default=""); s.add_argument("--python", default=pyd)
    s.add_argument("--manage-dir", default=mdd); s.add_argument("--py-timeout", type=int, default=60)
    s = sub.add_parser("gate-register"); s.add_argument("--kind", required=True); s.add_argument("--rc", type=int, required=True)
    s.add_argument("--log", default=""); s.add_argument("--summary", default="")
    s = sub.add_parser("pins-check"); s.add_argument("--python", default=pyd); s.add_argument("--manage-dir", default=mdd)
    s.add_argument("--py-timeout", type=int, default=60); s.add_argument("--role", default="review,exec")
    s = sub.add_parser("accepted-record"); s.add_argument("--role", required=True, choices=REG_ROLES); s.add_argument("--task-no", type=int, default=0)
    s = sub.add_parser("migration-verdict-check"); s.add_argument("--verdict", required=True)
    s = sub.add_parser("p5-approve"); s.add_argument("--by", required=True, choices=["owner", "delegate"]); s.add_argument("--scan-json", default="")
    s.add_argument("--model", default=""); s.add_argument("--model-tag", default=""); s.add_argument("--verdict-json", default="")
    s.add_argument("--decisions-log", required=True); s.add_argument("--run-id", required=True); s.add_argument("--status", default="")
    s = sub.add_parser("rehearsal-snapshot"); s.add_argument("--label", required=True, choices=["before", "after"]); s.add_argument("--out", required=True)
    s.add_argument("--sql-timeout", type=int, default=120)
    s = sub.add_parser("rehearsal-register"); s.add_argument("--before", required=True); s.add_argument("--after", required=True)
    s.add_argument("--scan-json", required=True); s.add_argument("--verdict-json", default=""); s.add_argument("--run-id", required=True)
    s = sub.add_parser("rehearsal-run"); s.add_argument("--scan-json", required=True); s.add_argument("--verdict-json", default="")
    s.add_argument("--run-id", required=True); s.add_argument("--out-dir", default=""); s.add_argument("--cmd-timeout", type=int, default=600)
    s.add_argument("--sql-timeout", type=int, default=120); s.add_argument("--python", default=pyd); s.add_argument("--manage-dir", default=mdd)
    s = sub.add_parser("migration-state"); s.add_argument("--scan-json", required=True); s.add_argument("--db", choices=["dev", "test"], default="dev")
    s.add_argument("--expect", required=True, choices=["applied", "unapplied"]); s.add_argument("--cmd-timeout", type=int, default=600)
    s.add_argument("--python", default=pyd); s.add_argument("--manage-dir", default=mdd)
    s = sub.add_parser("db-backup"); s.add_argument("--out", required=True); s.add_argument("--dump-timeout", type=int, default=1800)
    s = sub.add_parser("auto-rule"); s.add_argument("--kind", required=True); s.add_argument("--reason", action="append", default=[])
    s.add_argument("--reasons-file", default=""); s.add_argument("--id", default=""); s.add_argument("--section", type=int, default=0)
    s.add_argument("--status", default=""); s.add_argument("--text", default=""); s.add_argument("--decisions-log", default="")
    s.add_argument("--run-id", required=True)
    s = sub.add_parser("auto-rule-row"); s.add_argument("--kind", required=True); s.add_argument("--reason", action="append", default=[])
    s.add_argument("--run-id", required=True)
    s = sub.add_parser("handoff-diff"); s.add_argument("--before", required=True); s.add_argument("--after", required=True)
    s.add_argument("--expect", required=True, choices=["id-fix", "complete"]); s.add_argument("--id", required=True)
    s = sub.add_parser("decisions-digest"); s.add_argument("--spec", default=""); s.add_argument("--archive", default="")
    s.add_argument("--decisions-log", required=True); s.add_argument("--out", default="")
    sub.add_parser("fingerprints")
    s = sub.add_parser("jsonl-append"); s.add_argument("--file", required=True); s.add_argument("--set", action="append", default=[])
    s.add_argument("--set-json", action="append", default=[])
    s = sub.add_parser("metrics-task"); s.add_argument("--steps-file", required=True); s.add_argument("--task-key", required=True)
    s.add_argument("--run-id", required=True); s.add_argument("--decisions-log", required=True); s.add_argument("--sensitive-json", default="")
    s.add_argument("--accepted-by", default=""); s.add_argument("--outcome", default=""); s.add_argument("--exec-model", default="")
    s.add_argument("--review-mode", default=""); s.add_argument("--rounds", type=int, default=0); s.add_argument("--needs-fix-json", default="")
    s.add_argument("--escalations-json", default=""); s.add_argument("--regression-role", default=""); s.add_argument("--out", default="")
    s.add_argument("--hub-out", default="")
    s = sub.add_parser("run-report"); s.add_argument("--run-id", required=True); s.add_argument("--metrics", default="")
    s.add_argument("--decisions-log", required=True); s.add_argument("--state", default=""); s.add_argument("--deferred", default="")
    s.add_argument("--lessons", default=""); s.add_argument("--lessons-before", type=int, default=0); s.add_argument("--out", default="")
    s.add_argument("--hub-metrics", default=""); s.add_argument("--owner-review-before", type=int, default=0)
    s = sub.add_parser("power-status"); s.add_argument("--ps-timeout", type=int, default=20)
    s = sub.add_parser("preflight"); s.add_argument("--python", default=pyd); s.add_argument("--manage-dir", default=mdd)
    s.add_argument("--lock-file", default=""); s.add_argument("--lock-held-by-caller", type=int, default=0)
    s.add_argument("--allow-migrations", default="off"); s.add_argument("--models", default=""); s.add_argument("--min-free-gb", type=float, default=10)
    s.add_argument("--memory-cap", type=int, default=150); s.add_argument("--models-probe", default=""); s.add_argument("--model-checks", default="")
    s.add_argument("--probe-max-age-hours", type=float, default=168); s.add_argument("--skip-manage-check", type=int, default=0)
    sub.add_parser("p5-files")
    # v4-fix3
    s = sub.add_parser("stream-session"); s.add_argument("--jsonl", required=True)
    s = sub.add_parser("journal-check"); s.add_argument("--spec", default=""); s.add_argument("--since", type=float, default=0)
    s.add_argument("--cap", type=int, default=JOURNAL_CAP)
    s = sub.add_parser("spec-map"); s.add_argument("--spec", default=""); s.add_argument("--out", default=""); s.add_argument("--cap", type=int, default=200)
    s = sub.add_parser("brief"); s.add_argument("--role", required=True); s.add_argument("--id", default=""); s.add_argument("--run-id", default="")
    s.add_argument("--rules-file", default=""); s.add_argument("--digest", default=""); s.add_argument("--out", default=""); s.add_argument("--cap", type=int, default=250)
    s = sub.add_parser("post-close-check"); s.add_argument("--since", required=True); s.add_argument("--spec", default="")
    s = sub.add_parser("doc-drift"); s.add_argument("--from", dest="from_rev", required=True); s.add_argument("--to", dest="to_rev", default="HEAD"); s.add_argument("--spec", default="")
    s = sub.add_parser("flaky-check"); s.add_argument("--labels", required=True)
    s = sub.add_parser("owner-review-move"); s.add_argument("--dry-run", type=int, default=0)
    s = sub.add_parser("owner-review-count"); s.add_argument("--write", type=int, default=0)
    s = sub.add_parser("review-log-trim"); s.add_argument("--archive", required=True); s.add_argument("--dry-run", type=int, default=0)
    sub.add_parser("selftest")
    return p


COMMANDS = {
    "read": cmd_read, "markers": cmd_markers, "decision-text": cmd_decision_text, "next-status": cmd_next_status,
    "apply-decision": cmd_apply_decision, "archive-log": cmd_archive_log, "accounts-pick": cmd_accounts_pick,
    "accounts-cooldown": cmd_accounts_cooldown, "accounts-resume": cmd_accounts_resume,
    "accounts-signal-consume": cmd_accounts_signal_consume, "state-write": cmd_state_write, "classify-limit": cmd_classify_limit,
    "migration-scan": cmd_migration_scan, "migration-verify": cmd_migration_verify, "decision-class": cmd_decision_class,
    "verdict-check": cmd_verdict_check, "decision-exists": cmd_decision_exists, "status-diff": cmd_status_diff,
    "memory-check": cmd_memory_check, "stream-text": cmd_stream_text, "stream-result": cmd_stream_result,
    "stream-format": cmd_stream_format, "tasks-progress": cmd_tasks_progress, "regression-register": cmd_regression_register,
    "regression-check": cmd_regression_check, "regression-status": cmd_regression_status, "selftest": selftest,
    "decision-count": cmd_decision_count, "set-base": cmd_set_base, "gen-id": cmd_gen_id,
    "budget-used": cmd_budget_used, "header-normalize": cmd_header_normalize, "verdict-save": cmd_verdict_save,
    "verdict-load": cmd_verdict_load,
    # v4
    "sensitivity": cmd_sensitivity, "gate-check": cmd_gate_check, "gate-register": cmd_gate_register, "pins-check": cmd_pins_check,
    "accepted-record": cmd_accepted_record, "migration-verdict-check": cmd_migration_verdict_check, "p5-approve": cmd_p5_approve,
    "rehearsal-snapshot": cmd_rehearsal_snapshot, "rehearsal-register": cmd_rehearsal_register, "db-backup": cmd_db_backup,
    "rehearsal-run": cmd_rehearsal_run, "migration-state": cmd_migration_state,
    "auto-rule": cmd_auto_rule, "auto-rule-row": cmd_auto_rule_row, "handoff-diff": cmd_handoff_diff,
    "decisions-digest": cmd_decisions_digest, "fingerprints": cmd_fingerprints, "jsonl-append": cmd_jsonl_append,
    "metrics-task": cmd_metrics_task, "run-report": cmd_run_report, "power-status": cmd_power_status, "preflight": cmd_preflight,
    "p5-files": cmd_p5_files,
    # v4-fix3
    "stream-session": cmd_stream_session, "journal-check": cmd_journal_check, "spec-map": cmd_spec_map, "brief": cmd_brief,
    "post-close-check": cmd_post_close_check,
    "doc-drift": cmd_doc_drift, "flaky-check": cmd_flaky_check, "owner-review-move": cmd_owner_review_move,      # v4-fix4
    "owner-review-count": cmd_owner_review_count, "review-log-trim": cmd_review_log_trim,
}


def emit(result, a):
    if a.field:
        v = result.get(a.field) if isinstance(result, dict) else None
        if isinstance(v, bool):
            print("1" if v else "0")
        elif v is None:
            print("")
        elif isinstance(v, (list, dict)):
            print(json.dumps(v, ensure_ascii=False))
        else:
            print(v)
        return
    if a.shell:
        for k, v in (result or {}).items():
            if isinstance(v, bool):
                sv = "1" if v else "0"
            elif v is None:
                sv = ""
            elif isinstance(v, (list, dict)):
                sv = json.dumps(v, ensure_ascii=False)
            else:
                sv = str(v)
            print(f"{a.prefix}{k.upper().replace('-', '_')}={shlex.quote(sv)}")
        return
    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")


def main(argv=None) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    a.repo = os.path.abspath(a.repo)
    if not os.path.isabs(a.handoff):
        a.handoff = os.path.join(a.repo, a.handoff)
    try:
        result = COMMANDS[a.cmd](a)
    except ToolError as exc:
        sys.stdout.write(json.dumps({"error": str(exc), "cmd": a.cmd}, ensure_ascii=False) + "\n")
        sys.stderr.write(f"handoff_tool: {exc}\n")
        return 3
    except FileNotFoundError as exc:
        sys.stdout.write(json.dumps({"error": f"file not found: {exc.filename}", "cmd": a.cmd}, ensure_ascii=False) + "\n")
        sys.stderr.write(f"handoff_tool: file not found: {exc.filename}\n")
        return 3
    emit(result, a)
    if a.cmd == "selftest" and not result.get("ok"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
