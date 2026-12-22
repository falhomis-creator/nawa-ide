#!/usr/bin/env python3
"""claude وهمي لاختبارات المحادثة (tests/test_chat.py): يحاكي ‎-p --output-format stream-json‎ و ‎--output-format json‎.
يسجّل كل استدعاء (argv + stdin + ملف السياق المُلحق) سطراً في $FAKE_CLAUDE_LOG، ولا يتصل بأي شيء.
متغيرات: FAKE_CLAUDE_SLOW=ثوانٍ بين الدفعات (لاختبار الإيقاف) · FAKE_CLAUDE_TOOL=1 (أداة ونتيجتها) · FAKE_CLAUDE_LIMIT=1 (خطأ حد 429) ·
         FAKE_MEMORY_JSON=ردّ الاستخراج · FAKE_CLAUDE_SESSIONS=ملف الجلسات المعروفة (لـ --resume)."""
import json
import os
import sys
import time

argv = sys.argv[1:]


def opt(name):
    return argv[argv.index(name) + 1] if name in argv else None


def out(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if "--version" in argv:
    print("9.9.9 (Fake Claude)")
    sys.exit(0)

EXEC = "--permission-prompt-tool" in argv
if EXEC and os.environ.get("FAKE_CLAUDE_BADFLAG"):     # نسخة لا تعرف العلم: فشل فوري على stderr
    sys.stderr.write("error: unknown option '--permission-prompt-tool'\n")
    sys.exit(1)
if os.environ.get("FAKE_CLAUDE_HANG"):                  # لا يُخرج شيئاً (اختبار مهلة الإقلاع)
    time.sleep(60)
    sys.exit(0)
# التنفيذي: stdin يبقى مفتوحاً لردود الموافقة ⇒ السطر الأول فقط (لا read حتى EOF وإلا تعلّق)
stdin = sys.stdin.readline() if EXEC else sys.stdin.read()
ctx_file = opt("--append-system-prompt-file")
log = os.environ.get("FAKE_CLAUDE_LOG")
if log:
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"argv": argv, "stdin": stdin, "ctx": open(ctx_file, encoding="utf-8").read() if ctx_file else None,
                             "env_api_key": "ANTHROPIC_API_KEY" in os.environ, "cwd": os.getcwd()}, ensure_ascii=False) + "\n")

if opt("--output-format") == "json":          # استخراج الذاكرة
    res = os.environ.get("FAKE_MEMORY_JSON") or json.dumps({
        "changes": ["قرار: PostgreSQL للمحافظ"], "global_changed": False, "global_memory": "",
        "project_changed": True, "project_memory": "# ذاكرة المشروع\n- قرار: استعمال PostgreSQL للمحافظ."}, ensure_ascii=False)
    out({"type": "result", "subtype": "success", "is_error": False, "result": res})
    sys.exit(0)

sessions_file = os.environ.get("FAKE_CLAUDE_SESSIONS")
known = set(open(sessions_file).read().split()) if sessions_file and os.path.exists(sessions_file) else set()
sid = opt("--session-id") or opt("--resume")
if opt("--resume") and sid not in known:
    out({"type": "result", "subtype": "error_during_execution", "is_error": True,
         "result": f"No conversation found with session ID: {sid}", "session_id": sid})
    sys.exit(1)
if sessions_file:
    with open(sessions_file, "a") as fh:
        fh.write(sid + "\n")

msg = json.loads(stdin.splitlines()[0])["message"]
text = next((b["text"] for b in msg["content"] if b["type"] == "text"), "")
images = sum(1 for b in msg["content"] if b["type"] == "image")
model = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"}.get(opt("--model"), opt("--model"))
slow = float(os.environ.get("FAKE_CLAUDE_SLOW") or 0)

out({"type": "system", "subtype": "init", "session_id": sid, "tools": []})
if os.environ.get("FAKE_CLAUDE_LIMIT"):        # حد الاشتراك: نتيجة خطأ 429 بلا رد
    out({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429, "session_id": sid,
         "result": "You've hit your Fable limit · resets Dec 12, 3am (Asia/Riyadh)."})
    sys.exit(1)
out({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "resetsAt": 1796754600, "rateLimitType": "five_hour",
     "unifiedWindows": {"five_hour": {"utilization": 0.1, "resetsAt": 1796754600, "status": "allowed"},
                        "seven_day": {"utilization": 0.74, "resetsAt": 1797033600, "status": "allowed"}}}, "session_id": sid})


def ev(e):
    out({"type": "stream_event", "event": e, "session_id": sid})


ev({"type": "message_start", "message": {"model": model, "content": []}})
ev({"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}})
ev({"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "أفكر في السؤال"}})
ev({"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "sig-cli"}})
ev({"type": "content_block_stop", "index": 0})
idx = 1
if os.environ.get("FAKE_CLAUDE_CHILD"):                 # حفيد في جلسة مستقلة كما يفعل Bash في Claude Code
    import subprocess
    child = subprocess.Popen(["sleep", "300"], start_new_session=True)
    with open(os.environ["FAKE_CLAUDE_CHILD"], "w") as fh:
        fh.write(str(child.pid))
perms = json.loads(os.environ.get("FAKE_CLAUDE_PERM") or "[]") if EXEC else []
decisions = []
for k, req in enumerate(perms):                         # أداة ⇒ طلب إذن can_use_tool ⇒ رد على stdin ⇒ نتيجة الأداة
    tid = f"tp{k}"
    ev({"type": "content_block_start", "index": idx, "content_block": {"type": "tool_use", "id": tid, "name": req["name"], "input": {}}})
    ev({"type": "content_block_delta", "index": idx, "delta": {"type": "input_json_delta", "partial_json": json.dumps(req["input"])}})
    ev({"type": "content_block_stop", "index": idx})
    ev({"type": "message_delta", "delta": {"stop_reason": "tool_use"}})
    out({"type": "control_request", "request_id": f"r{k}", "request": {"subtype": "can_use_tool", "tool_name": req["name"],
         "input": req["input"], "tool_use_id": tid}})
    line = sys.stdin.readline()
    resp = json.loads(line)["response"] if line else {"subtype": "error", "request_id": f"r{k}", "error": "stdin closed"}
    assert resp.get("request_id") == f"r{k}", resp
    r = resp.get("response") or {}
    decisions.append(r)
    ok = r.get("behavior") == "allow"
    out({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid,
         "content": "تم" if ok else r.get("message", "denied"), "is_error": not ok}]}})
    ev({"type": "message_start", "message": {"model": model, "content": []}})
    idx = 0
if EXEC and os.environ.get("FAKE_CLAUDE_DECISIONS"):
    with open(os.environ["FAKE_CLAUDE_DECISIONS"], "w", encoding="utf-8") as fh:
        json.dump(decisions, fh, ensure_ascii=False)
if os.environ.get("FAKE_CLAUDE_TOOL"):
    ev({"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "tu1", "name": "Read", "input": {}}})
    ev({"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '{"file_path": "/x.md"}'}})
    ev({"type": "content_block_stop", "index": 1})
    ev({"type": "message_delta", "delta": {"stop_reason": "tool_use"}})
    out({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tu1", "content": "محتوى الملف"}]}})
    ev({"type": "message_start", "message": {"model": model, "content": []}})
    idx = 0
ev({"type": "content_block_start", "index": idx, "content_block": {"type": "text", "text": ""}})
parts = [f"رد على: {text}", f" (صور: {images})", "\n\n```py\nprint(1)\n```"]
for i in range(200 if slow else 1):
    for p in parts if i == 0 else [" ."]:
        ev({"type": "content_block_delta", "index": idx, "delta": {"type": "text_delta", "text": p}})
    if slow:
        time.sleep(slow)
ev({"type": "content_block_stop", "index": idx})
ev({"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 7}})
ev({"type": "message_stop"})
out({"type": "result", "subtype": "success", "is_error": False, "stop_reason": "end_turn", "session_id": sid,
     "total_cost_usd": 0.001, "usage": {"input_tokens": 10, "output_tokens": 7, "cache_read_input_tokens": 3}})
if EXEC:            # كما في claude الحقيقي: لا يخرج حتى يُغلق المضيف stdin بعد النتيجة
    sys.stdin.read()
