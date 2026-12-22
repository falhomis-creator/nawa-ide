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
DELEGATE_TAGS = {"AUTO-OPUS": "OPUS", "AUTO-FABLE": "FABLE"}
# v3.2: any decided line of section 3 (with or without a "(BLOCKED)" / "(STOP-POINT)" qualifier)
RESOLVED_S3_RE = re.compile(MARK_PREFIX + r"(AUTO-DECIDED-[A-Z]+|OWNER-DECIDED)(?: \((?:BLOCKED|STOP-POINT)\))?[\s*`_]*:")
# v3.2: a STOP-POINT that is a migration stop point is never closed by a delegate (P-5 or a migration word on its line)
STOP_MIGRATION_RE = re.compile(r"migrat|هجر|sqlmigrate|migrate_schemas", re.I)
DECIDED_LINE_RE = re.compile(MARK_PREFIX + r"(AUTO-DECIDED-[A-Z]+|OWNER-DECIDED)(?![A-Za-z0-9-])")
OWNER_KINDS_BY_SECTION = {3: ("BLOCKED", "STOP-POINT", "OWNER-DECISION"), 4: ("OWNER-DECISION",)}


class ToolError(Exception):
    pass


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
        }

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
        if r.get("task_key") != a.task_key:
            continue
        by = str(r.get("by") or "")
        if by == "owner":
            count = 0
            last_owner = r.get("ts")
            continue
        if by.startswith(("AUTO-OPUS", "AUTO-FABLE")) or (not by and r.get("model_tag") in ("OPUS", "FABLE")):
            count += 1
    return {"count": count, "task_key": a.task_key, "last_owner_ts": last_owner}


def cmd_budget_used(a) -> dict:
    """v3.2: live calls already approved for this task by the delegate (AUTO-FABLE records of decisions.jsonl)."""
    used = 0
    n = 0
    for r in read_records(a.decisions_log):
        if r.get("task_key") != a.task_key or r.get("by") != "AUTO-FABLE":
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
    if sec not in (3, 4):
        raise ToolError("--section must be 3 or 4")
    if a.level not in (1, 2):
        raise ToolError("--level must be 1 or 2 with --by AUTO-OPUS|AUTO-FABLE")
    if (a.level == 1) != (tag == "OPUS"):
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
    if verdict.get("verdict") != "APPROVE":
        raise ToolError("only APPROVE verdicts are applied")
    if verdict.get("id") != a.id:
        raise ToolError("verdict id does not match --id")
    rl = verdict.get("red_lines")
    if not isinstance(rl, dict) or any(rl.get(k) is not False for k in RED_LINE_KEYS):
        raise ToolError("red_lines must carry the seven keys, all false")
    if decisions_has(a.decisions_log, spec, a.id):
        raise ToolError(f"decision {decision_key(spec, a.id)} already recorded")
    # v3.2: a live-call budget is decided by AUTO-FABLE alone, within the task's cap; no other decision approves calls
    budget = bool(getattr(a, "budget", False))
    lca = verdict.get("live_calls_approved", 0)
    lca_ok = isinstance(lca, int) and not isinstance(lca, bool)
    cap = getattr(a, "live_call_cap", 0) or 0
    used_before = getattr(a, "budget_used_before", -1)
    if budget:
        if by != "AUTO-FABLE":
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
    elif lca not in (0, None):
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
        f"> **القرار:** {str(verdict.get('decision_ar') or '').strip()}",
        f"> **المبرر:** {str(verdict.get('rationale_ar') or '').strip()}",
        f"> **الأدلة:** {ev_text or '—'}",
        f"> **القيود:** {cons_text}",
    ]
    if sensitive:
        block.append("> **حساس:** نعم — ينتظر مراجعة المالك سطراً بسطر (AGENTS.md rule 5).")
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
        "model": a.model_name or tag.lower(), "model_tag": tag, "class": verdict.get("class"), "verdict": "APPROVE",
        "section": sec, "marker": "STOP-POINT" if stop_mode else ("BLOCKED" if had_blocked else "OWNER-DECISION"),
        "closed_markers": closed, "sensitive": sensitive, "red_lines": rl, "set_base": set_base or None,
        "decision_ar": verdict.get("decision_ar"), "rationale_ar": verdict.get("rationale_ar"), "evidence": ev,
        "constraints": cons, "memory_line_ar": mem or None, "next_status": new_status, "status_held": new_status == info["status"] and others_open,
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
            for op in rec["ops"]:
                if op in FREE_CODE_OPS:
                    reasons.append(f"{path}: {op} is free code and is never checked automatically (owner decision)")
                elif op not in ALLOWED_OPS:
                    reasons.append(f"{path}: operation {op} is not in the allowed set")
        files.append(rec)
    actual = sorted({f["key"] for f in files})
    result = {"mode": a.mode, "before_tag": before, "files": files, "actual": actual, "declared": [], "allowed": False,
              "reasons": reasons, "sql": [], "scanned_at": now_iso()}
    if not files:
        result["allowed"] = True
        result["reasons"] = []
        result["note"] = "no migration files since the -before tag"
        return result
    if a.mode == "off":
        reasons.insert(0, "migrations are not allowed in this run (--allow-migrations off)")
    elif a.mode == "spec":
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
    if a.mode in ("spec", "on") and not reasons and a.run_sqlmigrate:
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
    allowed = DELEGATE_VERDICTS if delegate else VERDICTS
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
        if verdict == "APPROVE":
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
            if level == 1 and cls == "critical":
                problems.append("the level-1 delegate raised the class to critical")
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
    if delegate and verdict == "APPROVE":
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
            "class": cls, "approve": ok and verdict == "APPROVE", "data": data,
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
    if added > 1:
        problems.append(f"{added} lines added (at most 1)")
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
    """reuse=true only when every condition holds; each condition carries its reason. Never judges the results."""
    conds = {}

    def put(name, ok, reason):
        conds[name] = {"ok": bool(ok), "reason": reason}

    try:
        spec, task_no, _ = reg_context(argparse.Namespace(handoff=a.handoff, repo=a.repo, role="review"))
    except ToolError as exc:
        return {"reuse": False, "conditions": {"handoff": {"ok": False, "reason": str(exc)}}, "counts": None}
    put("role", a.role == "review", "الدور review" if a.role == "review" else
        f"لا يُعاد استخدام إلا انحدار المراجع (طُلب --role {a.role}): نتائج -exec لا تُعتمد (البروتوكول §8)")
    path = os.path.join(a.repo, ".claude", "logs", "regression", f"{spec}-t{task_no}-review.json")
    rec = None
    try:
        rec = load_json(path, None)
    except ToolError as exc:
        put("companion", False, f"الملف المرافق تالف: {exc}")
    if rec is None and "companion" not in conds:
        put("companion", False, f"لا يوجد ملف مرافق: {path}")
    elif isinstance(rec, dict):
        same = rec.get("role") == "review" and rec.get("spec") == spec and rec.get("task") == task_no
        put("companion", same, "الملف المرافق للمراجع ولنفس المواصفة والمهمة" if same else
            f"الملف المرافق لا يطابق (role={rec.get('role')} spec={rec.get('spec')} task={rec.get('task')}; المطلوب review/{spec}/{task_no})")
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
    else:
        put("done", False, f"لا يوجد summary.tsv{(': ' + summary) if summary else ''}")
    head = ct = None
    try:
        rc, out, err = run_git(["rev-parse", "HEAD"], a.repo, a.git, a.git_timeout)
        head = out.strip() if rc == 0 else None
        if head is None:
            put("head", False, f"git rev-parse HEAD فشل (exit {rc}): {err.strip()[:120]}")
        else:
            put("head", rec.get("head") == head, "HEAD المسجّل = HEAD الحالي" if rec.get("head") == head else
                f"HEAD مختلف: المسجّل {rec.get('head') or '—'} · الحالي {head}")
    except ToolError as exc:
        put("head", False, f"git: {exc}")
    try:
        rc, out, err = run_git(["log", "-1", "--format=%ct", "HEAD"], a.repo, a.git, a.git_timeout)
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
    names = ("role", "companion", "full_suite", "done", "head", "fresh", "clean_tree", "process_ended")
    reuse = all(conds.get(n, {}).get("ok") for n in names)
    return {"reuse": reuse, "conditions": conds, "counts": counts, "summary": summary, "head": rec.get("head"),
            "launched_at": rec.get("launched_at"), "outdir": rec.get("outdir"), "pid": rec.get("pid"), "flags": rec.get("flags"),
            "companion": path}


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
               flags=rec.get("flags"), in_step=float(rec.get("launched_epoch") or 0) >= float(a.since or 0))
    try:
        wsl = win_to_wsl(rec.get("outdir") or "")
    except ToolError:
        wsl = ""
    out["outdir_wsl"] = wsl
    summary = os.path.join(wsl, "summary.tsv") if wsl else ""
    if summary and os.path.isfile(summary):
        sc = summary_counts(summary)
        out.update(done=sc["done"], last_line=sc["last_line"], counts=sc["counts"], commands=sc["counts"]["commands"])
    else:
        out.update(last_line="", counts=None, commands=0)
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
    shutil.rmtree(tmp, ignore_errors=True)
    failed = [k for k, v in results.items() if not v["ok"]]
    return {"ok": not failed, "passed": len(results) - len(failed), "failed": failed, "details": {k: v for k, v in results.items() if not v["ok"]}}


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


# ── CLI ──────────────────────────────────────────────────────────────────────────────────────────────────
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
    s.add_argument("--by", default="auto", choices=["auto", "owner", "AUTO-OPUS", "AUTO-FABLE"]); s.add_argument("--status", default="")
    s.add_argument("--text-file", default=""); s.add_argument("--line", type=int, default=0)
    # v3.1 (delegation, only with --by AUTO-OPUS|AUTO-FABLE)
    s.add_argument("--section", type=int, default=4, choices=[3, 4]); s.add_argument("--level", type=int, default=0)
    s.add_argument("--escalated-from", default=""); s.add_argument("--hold-status-while-pending", action="store_true")
    s.add_argument("--set-base", default="")
    # v3.2 (delegation): a non-migration STOP-POINT of section 3, and a live-call budget (AUTO-FABLE only)
    s.add_argument("--marker", default="", choices=["", "BLOCKED", "OWNER-DECISION", "STOP-POINT"])
    s.add_argument("--budget", action="store_true"); s.add_argument("--live-call-cap", type=int, default=0)
    s.add_argument("--budget-used-before", type=int, default=-1)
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
    s = sub.add_parser("migration-scan"); s.add_argument("--before-tag", required=True); s.add_argument("--mode", default="off", choices=["off", "spec", "on"])
    s.add_argument("--declared", default=""); s.add_argument("--migration-line", default="none"); s.add_argument("--header-no-migration", type=int, default=0)
    s.add_argument("--tasks-md", default=""); s.add_argument("--task-no", type=int, default=0); s.add_argument("--run-sqlmigrate", type=int, default=1)
    s.add_argument("--python", default="apps/sharwa-saas/venv/Scripts/python.exe"); s.add_argument("--manage-dir", default="apps/sharwa-saas"); s.add_argument("--sql-timeout", type=int, default=180)
    s = sub.add_parser("migration-verify"); s.add_argument("--scan-json", required=True)
    s = sub.add_parser("decision-class"); s.add_argument("--text", default=""); s.add_argument("--text-file"); s.add_argument("--never-re", default=""); s.add_argument("--critical-re", default="")
    s = sub.add_parser("verdict-check"); s.add_argument("--verdict", required=True); s.add_argument("--id", required=True); s.add_argument("--floor", default="non-critical")
    s.add_argument("--delegate", action="store_true"); s.add_argument("--level", type=int, default=0, choices=[0, 1, 2])
    s.add_argument("--budget-cap", type=int, default=None, help="v3.2: the live calls still available for this task (budget decision)")
    s = sub.add_parser("decision-exists"); s.add_argument("--id", required=True); s.add_argument("--decisions-log", required=True); s.add_argument("--spec", default="")
    s = sub.add_parser("status-diff"); s.add_argument("--before", required=True); s.add_argument("--after", required=True)
    s = sub.add_parser("memory-check"); s.add_argument("--before", required=True); s.add_argument("--after", required=True); s.add_argument("--cap", type=int, default=80)
    s = sub.add_parser("stream-text"); s.add_argument("--jsonl", required=True)
    s = sub.add_parser("stream-result"); s.add_argument("--jsonl", required=True)
    s = sub.add_parser("stream-format"); s.add_argument("--jsonl", required=True); s.add_argument("--out", required=True); s.add_argument("--follow", action="store_true"); s.add_argument("--stop-flag", default=""); s.add_argument("--parent-pid", type=int, default=0)
    s = sub.add_parser("tasks-progress"); s.add_argument("--project", required=True)
    tl_default = os.environ.get("HANDOFF_TASKLIST", "tasklist.exe")
    s = sub.add_parser("regression-register"); s.add_argument("--role", required=True, choices=REG_ROLES); s.add_argument("--outdir", required=True)
    s.add_argument("--pid", required=True); s.add_argument("--flags", required=True); s.add_argument("--git-timeout", type=int, default=20)
    s = sub.add_parser("regression-check"); s.add_argument("--role", required=True, choices=REG_ROLES); s.add_argument("--git-timeout", type=int, default=20)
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
