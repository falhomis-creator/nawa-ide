"""أدوات المشروع لوضع API في «المحادثة» (chat_module.py)، داخل جذر مشروع واحد.

مستويات الصلاحية (يختارها المالك): off بلا أدوات · read أدوات القراءة الأربع · ask و auto تضيفان
write_file و edit_file و run_command (ask: بموافقة قبل كل تنفيذ؛ auto: تلقائياً عدا ما يُصعَّد للموافقة).

read_file · list_dir · grep_search · git_readonly — كلها:
  - محصورة في الجذر عبر realpath + commonpath (لا ‎../‎ ولا روابط رمزية تخرج منه)،
  - تحجب الملفات الحساسة (‎.env*‎ عدا ‎.env.example‎، المفاتيح والشهادات، نسخ القواعد، و ‎*.sql‎ في الجذر)،
  - بسقوف للأسطر والنتائج والمخرجات حتى لا تُستنزف التوكنز،
  - وتُشغَّل العمليات الفرعية (rg و git) بلا صدفة، في مجموعة عمليات مستقلة تُقتل عند الإيقاف أو انقضاء المهلة.
"""
import codecs
import difflib
import fnmatch
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import threading
import time
from typing import Callable, Optional

NOISY_DIRS = {".git", "node_modules", "__pycache__", ".next", "venv", ".venv", "dist"}
READ_MAX_LINES = 250
LINE_MAX_CHARS = 400
MAX_FILE_BYTES = 20 * 1024 * 1024
GREP_FILE_MAX_BYTES = 5 * 1024 * 1024
OUT_MAX_CHARS = 30000
LIST_MAX_ENTRIES = 600
PROC_TIMEOUT = 30.0

# أسماء ملفات حساسة (تُطابَق على اسم الملف بأحرف صغيرة). ‎.env.example‎ مستثنى صراحة.
SENSITIVE_NAMES = ("*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*",
                   "secrets.json", "secret.json", "credentials*.json", ".npmrc", ".pypirc", ".netrc", ".pgpass", "*.kdbx",
                   "*.dump", "*backup*.sql", "*.sql.gz", "*.sqlite", "*.sqlite3", "*.sqlite-*", "*.sqlite3-*")
SENSITIVE_DIRS = {".ssh", ".aws", ".gnupg"}
ENV_ALLOWED = {".env.example"}

GIT_ALLOWED = ("status", "log", "diff", "show", "tag", "branch", "rev-parse", "ls-files")
GIT_DENY_PREFIX = ("-c", "-C", "--git-dir", "--work-tree", "--exec-path", "--namespace", "--output", "--exec", "--ext-diff",
                   "--textconv", "--upload-pack", "--receive-pack", "--config", "--paginate", "--open-files-in-pager",
                   "--no-index", "--output-directory", "--super-prefix", "--attr-source", "--list-cmds")
GIT_BRANCH_WRITE = {"-d", "-D", "-m", "-M", "-c", "-C", "-f", "-u", "-t", "--delete", "--move", "--copy", "--force", "--set-upstream-to",
                    "--unset-upstream", "--edit-description", "--track", "--no-track", "--create-reflog", "--recurse-submodules"}
GIT_TAG_WRITE = {"-d", "-a", "-s", "-u", "-f", "-m", "-F", "-e", "--delete", "--annotate", "--sign", "--local-user", "--force",
                 "--message", "--file", "--edit", "--cleanup", "--create-reflog", "--no-sign"}
GIT_LIST_FLAGS = {"-l", "--list", "--contains", "--no-contains", "--merged", "--no-merged", "--points-at", "-a", "--all", "-r",
                  "--remotes", "--show-current", "-v", "-vv", "--verbose", "-n", "--column", "--no-column", "--sort", "--format",
                  "--ignore-case", "-i", "--omit-empty"}
GIT_PATHSPEC_EXCLUDES = [":(exclude,glob)**/.env", ":(exclude,glob)**/.env.*", ":(exclude,glob)*.sql"] + \
    [":(exclude,glob)**/" + p for p in SENSITIVE_NAMES] + [":(exclude,glob)**/" + d + "/**" for d in SENSITIVE_DIRS]

TOOL_DEFS = [
    {"name": "read_file",
     "description": "اقرأ ملفاً نصياً من المشروع (قراءة فقط). يُرجع الأسطر مرقّمة وإجمالي أسطر الملف؛ "
                    f"أقصى {READ_MAX_LINES} سطراً في الاستدعاء الواحد، فاطلب نطاقاً آخر بـ start_line/end_line للتكملة.",
     "input_schema": {"type": "object", "properties": {
         "path": {"type": "string", "description": "مسار الملف نسبةً إلى جذر المشروع"},
         "start_line": {"type": "integer", "minimum": 1, "description": "أول سطر (افتراضياً 1)"},
         "end_line": {"type": "integer", "minimum": 1, "description": f"آخر سطر (افتراضياً start_line+{READ_MAX_LINES - 1})"}},
         "required": ["path"], "additionalProperties": False}},
    {"name": "list_dir",
     "description": "اعرض محتوى مجلد في المشروع شجرةً (مجلدات أولاً، مع أحجام الملفات). "
                    "تُتجاهل المجلدات الصاخبة (.git و node_modules و __pycache__ و .next و venv و .venv و dist).",
     "input_schema": {"type": "object", "properties": {
         "path": {"type": "string", "description": "المجلد نسبةً إلى الجذر (افتراضياً .)"},
         "max_depth": {"type": "integer", "minimum": 1, "maximum": 3, "description": "العمق (افتراضياً 2)"}},
         "additionalProperties": False}},
    {"name": "grep_search",
     "description": "ابحث بتعبير نمطي (صيغة ripgrep/Python) داخل ملفات المشروع. يُرجع «المسار:السطر: النص». "
                    "يحترم .gitignore ويتخطى الملفات المخفية والثنائية.",
     "input_schema": {"type": "object", "properties": {
         "pattern": {"type": "string", "description": "التعبير النمطي"},
         "path": {"type": "string", "description": "مجلد أو ملف البحث نسبةً إلى الجذر (افتراضياً .)"},
         "glob": {"type": "string", "description": "تصفية أسماء الملفات، مثل *.py أو apps/**/*.ts"},
         "max_results": {"type": "integer", "minimum": 1, "maximum": 200, "description": "أقصى عدد نتائج (افتراضياً 50)"}},
         "required": ["pattern"], "additionalProperties": False}},
    {"name": "git_readonly",
     "description": "شغّل أمر git للقراءة فقط في جذر المشروع. الأوامر المسموحة: " + ", ".join(GIT_ALLOWED) +
                    ". مرّر الوسائط مصفوفةً بلا كلمة git، مثل [\"log\", \"--oneline\", \"-n\", \"20\"] أو [\"diff\", \"HEAD~1\", \"--stat\"].",
     "input_schema": {"type": "object", "properties": {
         "args": {"type": "array", "items": {"type": "string"}, "description": "وسائط git بعد كلمة git"}},
         "required": ["args"], "additionalProperties": False}},
]


WRITE_TOOLS = ("write_file", "edit_file", "run_command")
PERMISSIONS = ("off", "read", "ask", "auto")
ENVS = ("wsl", "windows")
ENV_LABELS = {"wsl": "WSL (Linux)", "windows": "Windows (This computer)"}
WRITE_MAX_BYTES = 2 * 1024 * 1024
EDIT_MAX_BYTES = 5 * 1024 * 1024
DIFF_MAX_CHARS = 20000
CMD_MAX_CHARS = 4000
CMD_TIMEOUT_DEFAULT = 60
CMD_TIMEOUT_MAX = 300
CMD_OUT_MAX = 30000
PID_MARK = "__HUBPID__"

WRITE_TOOL_DEFS = [
    {"name": "write_file",
     "description": "أنشئ ملفاً نصياً جديداً أو استبدل محتوى ملف قائم كاملاً داخل المشروع (UTF-8). "
                    "للتعديلات الجزئية في ملف قائم استعمل edit_file بدلاً منه. تُنشأ المجلدات الأب الناقصة.",
     "input_schema": {"type": "object", "properties": {
         "path": {"type": "string", "description": "مسار الملف نسبةً إلى جذر المشروع"},
         "content": {"type": "string", "description": "المحتوى الكامل الجديد للملف"}},
         "required": ["path", "content"], "additionalProperties": False}},
    {"name": "edit_file",
     "description": "استبدال نصي دقيق في ملف قائم: old_text يجب أن يظهر في الملف مرة واحدة بالضبط (حرفياً بمسافاته)، "
                    "وإلا يفشل الاستدعاء؛ فاقرأ الملف أولاً ووسّع old_text بأسطر مجاورة حتى يصبح فريداً.",
     "input_schema": {"type": "object", "properties": {
         "path": {"type": "string", "description": "مسار الملف نسبةً إلى جذر المشروع"},
         "old_text": {"type": "string", "description": "النص الحالي المراد استبداله (فريد في الملف)"},
         "new_text": {"type": "string", "description": "النص الجديد"}},
         "required": ["path", "old_text", "new_text"], "additionalProperties": False}},
    {"name": "run_command",
     "description": "شغّل أمراً في طرفية داخل مجلد المشروع (bash في WSL، أو PowerShell في بيئة Windows حسب اختيار المالك). "
                    "يُرجع المخرجات المدمجة (stdout+stderr) ورمز الخروج. بلا إدخال تفاعلي؛ لا تشغّل خوادم أو عمليات لا تنتهي "
                    "(تُقتل عند انتهاء الأمر أو المهلة). أوامر تخريبية معروفة مرفوضة، و git push يحتاج موافقة المالك.",
     "input_schema": {"type": "object", "properties": {
         "command": {"type": "string", "description": "الأمر كما يُكتب في الطرفية"},
         "timeout": {"type": "integer", "minimum": 1, "maximum": CMD_TIMEOUT_MAX,
                     "description": f"المهلة بالثواني (افتراضياً {CMD_TIMEOUT_DEFAULT}، أقصاها {CMD_TIMEOUT_MAX})"}},
         "required": ["command"], "additionalProperties": False}},
]

# ── تصنيف الأوامر: deny يُرفض دائماً · escalate يحتاج موافقة يدوية حتى في auto · ok حسب المستوى ──────────
# شبكة أمان لا صندوق رمل: أمر مكتوب بطريقة ملتوية (متغيرات، base64، سكربت يكتبه ثم يشغّله) قد يتجاوزها.
DANGER_RM_TARGETS = {"/", "/*", "~", "~/", "~/*", "$home", "${home}", "$home/", "$home/*", ".", "./", "./*", "*", "..", "../",
                     "/mnt", "/mnt/", "/mnt/c", "/mnt/c/", "/mnt/c/*", "/home", "/home/", "/etc", "/usr", "/var", "/bin", "/boot",
                     "/root", "/lib", "/opt", "c:", "c:\\", "c:/", "c:\\*", "$env:userprofile", "%userprofile%"}
DENY_REGEX = [
    (re.compile(r"--no-preserve-root", re.I), "rm --no-preserve-root"),
    (re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}"), "fork bomb"),
    (re.compile(r">\s*/dev/(sd|nvme|hd|vd|xvd|mmcblk)", re.I), "الكتابة على قرص خام"),
    (re.compile(r"\bdrop\s+(database|schema)\b", re.I), "DROP DATABASE"),
    (re.compile(r"\bdropdb\b", re.I), "dropdb"),
    (re.compile(r"\b(format-volume|clear-disk|initialize-disk|remove-partition|stop-computer|restart-computer|diskpart|bcdedit)\b", re.I),
     "أمر ويندوز تخريبي"),
    (re.compile(r"\bvssadmin\s+delete\b", re.I), "vssadmin delete"),
    (re.compile(r"(^|[\s;&|])format(\.com)?\s+[a-z]:", re.I), "format قرص"),
    (re.compile(r"\b(remove-item|ri|rm|rmdir|rd|del|erase)\b[^;&|\n]*\s['\"]?([a-z]:[\\/]?\*?|~|\$env:userprofile|\$home)['\"]?(\s|$|;)", re.I),
     "حذف جذر قرص أو مجلد المستخدم"),
]
DENY_CMDS = {"mkfs": "mkfs", "fdisk": "fdisk", "sfdisk": "sfdisk", "parted": "parted", "wipefs": "wipefs", "shutdown": "shutdown",
             "reboot": "reboot", "poweroff": "poweroff", "halt": "halt", "shred": "shred"}
ESCALATE_REGEX = [(re.compile(r"\bdrop\s+table\b|\btruncate\s+table\b", re.I), "حذف جدول قاعدة بيانات")]
CMD_PREFIXES = {"sudo", "env", "command", "nohup", "time", "exec", "nice", "xargs", "builtin", "doas"}


class ToolError(Exception):
    """خطأ يُعاد إلى النموذج نتيجةَ أداة (is_error) لا استثناءً في الخادم."""


def local_path(p: str) -> str:
    """مسار ويندوز (C:\\x) ⇒ مساره داخل WSL (/mnt/c/x) حين يعمل الخادم على لينكس."""
    p = str(p or "").strip().strip('"')
    m = re.match(r"^([A-Za-z]):[\\/]*(.*)$", p)
    if m and os.name != "nt":
        rest = m.group(2).replace("\\", "/")
        return "/mnt/" + m.group(1).lower() + ("/" + rest if rest else "")
    return p


def is_sensitive(rel: str) -> bool:
    """rel: مسار نسبي إلى الجذر بفواصل /."""
    parts = [x for x in rel.replace("\\", "/").split("/") if x not in ("", ".")]
    if not parts:
        return False
    if any(d.lower() in SENSITIVE_DIRS for d in parts[:-1]):
        return True
    name = parts[-1].lower()
    if name in ENV_ALLOWED:
        return False
    if name == ".env" or name.startswith(".env."):
        return True
    if len(parts) == 1 and name.endswith(".sql"):          # ملفات ‎.sql‎ في الجذر (نسخ قواعد غالباً)
        return True
    return any(fnmatch.fnmatchcase(name, p) for p in SENSITIVE_NAMES) or name in SENSITIVE_DIRS


def _clip_line(s: str) -> str:
    s = s.rstrip("\r\n")
    return s if len(s) <= LINE_MAX_CHARS else s[:LINE_MAX_CHARS] + " …[سطر مقصوص]"


def _clip_out(s: str, limit: int = OUT_MAX_CHARS) -> str:
    return s if len(s) <= limit else s[:limit] + f"\n…[قُصّ المخرج: {len(s):,} محرفاً، عُرض أول {limit:,}]"


def _segments(command: str) -> list:
    """مقاطع الأمر (بين ; و & و | وأسطر و $( و `) ⇒ قوائم كلمات، بعد تخطي sudo/env وتعيينات VAR=x."""
    out = []
    for seg in re.split(r"[;&|\n]+|\$\(|`|\(|\)", command):
        try:
            toks = shlex.split(seg, posix=True)
        except ValueError:
            toks = seg.split()
        while toks and (toks[0].lower() in CMD_PREFIXES or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0])):
            toks = toks[1:]
        if toks:
            out.append(toks)
    return out


def _cmd_name(tok: str) -> str:
    n = re.split(r"[\\/]", tok)[-1].lower()
    return n[:-4] if n.endswith(".exe") else n


def _git_sub(toks: list) -> tuple:
    """git [خيارات عامة] <أمر> وسائط ⇒ (الأمر، الوسائط)."""
    i = 1
    while i < len(toks) and toks[i].startswith("-"):
        i += 2 if toks[i] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1
    return (toks[i].lower(), toks[i + 1:]) if i < len(toks) else ("", [])


def _short_flags(args: list) -> str:
    return "".join(a[1:] for a in args if a.startswith("-") and not a.startswith("--"))


def classify_command(command: str) -> tuple:
    """⇒ ("deny" | "escalate" | "ok", السبب)."""
    low = command.lower()
    for rx, why in DENY_REGEX:
        if rx.search(command):
            return "deny", why
    escalate = None
    for toks in _segments(command):
        name, args = _cmd_name(toks[0]), toks[1:]
        if name in DENY_CMDS or name.startswith("mkfs"):
            return "deny", DENY_CMDS.get(name, "mkfs")
        if name == "init" and args[:1] in (["0"], ["6"]):
            return "deny", "init " + args[0]
        if name == "systemctl" and any(a in ("poweroff", "reboot", "halt", "kexec") for a in args):
            return "deny", "systemctl " + next(a for a in args if a in ("poweroff", "reboot", "halt", "kexec"))
        if name == "dd" and any(a.lower().startswith("if=") or a.lower().startswith("of=") for a in args):
            return "deny", "dd if="
        if name in ("rm", "rmdir", "remove-item", "ri", "rd", "del", "erase"):
            fl = _short_flags(args).lower()
            recursive = "r" in fl or any(a.lower() in ("--recursive", "-recurse", "/s") for a in args)
            targets = [a.lower().rstrip() for a in args if not a.startswith("-") and not a.startswith("/s") and a != "/q"]
            if recursive and any(t in DANGER_RM_TARGETS or re.fullmatch(r"[a-z]:[\\/]?\*?", t) for t in targets):
                return "deny", "حذف تكراري لجذر النظام أو المنزل أو المشروع"
        if name in ("chmod", "chown") and ("r" in _short_flags(args).lower() or "--recursive" in args) and \
                any(a in ("/", "~", "/*") for a in args):
            return "deny", name + " -R /"
        if name == "git":
            sub, rest = _git_sub(toks)
            fl = _short_flags(rest)
            if sub == "push":
                if "f" in fl or "d" in fl or any(a in ("--force", "--force-with-lease", "--mirror", "--delete", "--prune") or
                                                  a.startswith("--force") or a.startswith("+") or a.startswith(":") for a in rest):
                    return "deny", "git push --force"
                escalate = escalate or "git push"
            if sub == "reset" and "--hard" in rest:
                return "deny", "git reset --hard"
            if sub == "clean" and ("f" in fl or "--force" in rest):
                return "deny", "git clean -f"
            if sub == "filter-branch":
                return "deny", "git filter-branch"
        for a in toks:                       # ذكر ملف حساس (‎.env‎، مفاتيح، نسخ قواعد…) ⇒ موافقة يدوية
            w = a.replace("\\", "/").strip("'\"<>")
            w = re.sub(r"^[A-Za-z0-9_.-]*=", "", w) if "=" in w and not w.startswith("/") else w
            w = re.sub(r"^(\./)+", "", w)
            if w and (is_sensitive(w) or is_sensitive(w.split("/")[-1]) and not w.split("/")[-1].endswith(".sql")):
                escalate = escalate or f"يذكر ملفاً حساساً ({w.split('/')[-1]})"
    if escalate is None and re.search(r"\bgit(\.exe)?\b.*\bpush\b", low):
        escalate = "git push"
    for rx, why in ESCALATE_REGEX:
        if escalate is None and rx.search(command):
            escalate = why
    return ("escalate", escalate) if escalate else ("ok", "")


def _cmd_env() -> dict:
    """بيئة run_command: بلا مفاتيح وأسرار الخادم، وبلا مُحاور تفاعلي."""
    env = {k: v for k, v in os.environ.items()
           if not re.search(r"API_KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|^ANTHROPIC|^CLAUDE", k, re.I)}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_PAGER="cat", PAGER="cat", TERM="dumb", NO_COLOR="1")
    env["WSLENV"] = ":".join(x for x in (os.environ.get("WSLENV", ""), "GIT_TERMINAL_PROMPT", "NO_COLOR") if x)
    return env


def _sha(text: Optional[str]) -> Optional[str]:
    return None if text is None else hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def make_diff(rel: str, old: Optional[str], new: str) -> tuple:
    """⇒ (unified diff مقصوص، أسطر مضافة، أسطر محذوفة)."""
    a = (old or "").replace("\r\n", "\n").splitlines(keepends=True)
    b = new.replace("\r\n", "\n").splitlines(keepends=True)
    lines = list(difflib.unified_diff(a, b, "/dev/null" if old is None else "a/" + rel, "b/" + rel, n=3))
    plus = sum(1 for x in lines if x.startswith("+") and not x.startswith("+++"))
    minus = sum(1 for x in lines if x.startswith("-") and not x.startswith("---"))
    text = "".join(x if x.endswith("\n") else x + "\n\\ No newline at end of file\n" for x in lines)
    if len(text) > DIFF_MAX_CHARS:
        text = text[:DIFF_MAX_CHARS] + f"\n…[قُصّت المعاينة: {len(text):,} محرفاً]\n"
    return text, plus, minus


class ProjectTools:
    def __init__(self, root: str, cancel: Optional[Callable[[], bool]] = None, env: str = "wsl",
                 cmd_timeout: int = CMD_TIMEOUT_DEFAULT):
        real = os.path.realpath(local_path(root))
        if not os.path.isdir(real):
            raise ToolError(f"مجلد المشروع غير موجود: {root}")
        self.root = real
        self.cancel = cancel or (lambda: False)
        self._git = None
        self.env = env if env in ENVS else "wsl"
        self.cmd_timeout = max(1, min(CMD_TIMEOUT_MAX, int(cmd_timeout or CMD_TIMEOUT_DEFAULT)))
        self._win_root: Optional[str] = None

    def win_root(self) -> Optional[str]:
        """مسار الجذر بصيغة ويندوز (wslpath -w) أو None إن لم يكن على قرص ويندوز."""
        if self._win_root is None and self.root.startswith("/mnt/"):
            try:
                r = subprocess.run(["wslpath", "-w", self.root], capture_output=True, timeout=10, stdin=subprocess.DEVNULL)
                if r.returncode == 0 and r.stdout.strip():
                    self._win_root = r.stdout.decode().strip()
            except (OSError, subprocess.SubprocessError):
                pass
        return self._win_root

    def git_cmd(self) -> tuple:
        """(git, مسار الجذر كما يفهمه). على قرص ويندوز من WSL: git.exe أسرع بكثير (ثوانٍ بدل دقيقة لـ status)."""
        if self._git is None:
            exe, root = shutil.which("git"), self.root
            win = shutil.which("git.exe") if self.root.startswith("/mnt/") else None
            if win:
                try:
                    r = subprocess.run(["wslpath", "-w", self.root], capture_output=True, timeout=10, stdin=subprocess.DEVNULL)
                    if r.returncode == 0 and r.stdout.strip():
                        exe, root = win, r.stdout.decode().strip()
                except (OSError, subprocess.SubprocessError):
                    pass
            if not exe:
                raise ToolError("git غير مثبت")
            self._git = (exe, root)
        return self._git

    # ── المسارات ──────────────────────────────────────────────────────────────────────────────────────
    def resolve(self, path, kind: str = "any") -> tuple:
        p = str(path if path not in (None, "") else ".")
        if "\x00" in p:
            raise ToolError("مسار غير صالح")
        p = local_path(p)
        cand = p if os.path.isabs(p) else os.path.join(self.root, p)
        real = os.path.realpath(cand)
        try:
            inside = os.path.commonpath([real, self.root]) == self.root
        except ValueError:
            inside = False
        if not inside:
            raise ToolError(f"المسار خارج جذر المشروع: {path}")
        rel = os.path.relpath(real, self.root).replace(os.sep, "/")
        # الاسم المطلوب والهدف الحقيقي كلاهما يُفحص (رابط رمزي باسم بريء إلى ‎.env‎ يُحجب)
        req_rel = os.path.relpath(os.path.normpath(cand), self.root).replace(os.sep, "/")
        if is_sensitive(rel) or is_sensitive(req_rel):
            raise ToolError(f"ملف محجوب (أسرار/مفاتيح/نسخ قواعد): {path}")
        if kind == "file" and not os.path.isfile(real):
            raise ToolError(f"ليس ملفاً أو غير موجود: {path}")
        if kind == "dir" and not os.path.isdir(real):
            raise ToolError(f"ليس مجلداً أو غير موجود: {path}")
        return real, ("." if rel == "." else rel)

    # ── الأدوات ───────────────────────────────────────────────────────────────────────────────────────
    def read_file(self, path, start_line=1, end_line=None) -> str:
        real, rel = self.resolve(path, "file")
        if os.path.getsize(real) > MAX_FILE_BYTES:
            raise ToolError(f"الملف أكبر من {MAX_FILE_BYTES // 1024 // 1024}MB: {rel}")
        with open(real, "rb") as fh:
            if b"\x00" in fh.read(8192):
                raise ToolError(f"ملف ثنائي لا يُقرأ نصاً: {rel}")
        try:
            start = max(1, int(start_line or 1))
            end = int(end_line) if end_line not in (None, "") else start + READ_MAX_LINES - 1
        except (TypeError, ValueError):
            raise ToolError("start_line و end_line أرقام")
        end = max(start, min(end, start + READ_MAX_LINES - 1))
        out, total = [], 0
        with open(real, encoding="utf-8", errors="replace") as fh:
            for total, line in enumerate(fh, 1):
                if start <= total <= end:
                    out.append(f"{total:>6}\t{_clip_line(line)}")
        if total and start > total:
            raise ToolError(f"start_line={start} بعد نهاية الملف ({total} سطراً)")
        shown_end = min(end, total)
        head = f"{rel} — الأسطر {start}-{shown_end} من {total}"
        if shown_end < total:
            head += f" (للتكملة: start_line={shown_end + 1})"
        return head + "\n" + "\n".join(out)

    def list_dir(self, path=".", max_depth=2) -> str:
        real, rel = self.resolve(path, "dir")
        try:
            depth = max(1, min(3, int(max_depth or 2)))
        except (TypeError, ValueError):
            depth = 2
        lines, count = [f"{rel}/"], [0]

        def walk(d: str, level: int, indent: str) -> None:
            try:
                entries = sorted(os.scandir(d), key=lambda x: (not x.is_dir(follow_symlinks=False), x.name.lower()))
            except OSError as e:
                lines.append(indent + f"[تعذّرت القراءة: {e.strerror}]")
                return
            for x in entries:
                if count[0] >= LIST_MAX_ENTRIES:
                    lines.append(indent + f"…[توقف العرض عند {LIST_MAX_ENTRIES} عنصراً]")
                    count[0] += 1
                    return
                if self.cancel():
                    return
                xrel = os.path.relpath(x.path, self.root).replace(os.sep, "/")
                count[0] += 1
                if x.is_dir(follow_symlinks=False):
                    if x.name in NOISY_DIRS:
                        lines.append(f"{indent}{x.name}/ (مُتجاهَل)")
                    elif x.name.lower() in SENSITIVE_DIRS:
                        lines.append(f"{indent}{x.name}/ 🔒")
                    else:
                        lines.append(f"{indent}{x.name}/")
                        if level < depth:
                            walk(x.path, level + 1, indent + "  ")
                elif x.is_symlink():
                    lines.append(f"{indent}{x.name} → (رابط رمزي)")
                else:
                    if is_sensitive(xrel):
                        lines.append(f"{indent}{x.name} 🔒")
                        continue
                    try:
                        size = x.stat(follow_symlinks=False).st_size
                    except OSError:
                        size = 0
                    lines.append(f"{indent}{x.name}  ({_size(size)})")
        walk(real, 1, "  ")
        return _clip_out("\n".join(lines))

    def grep_search(self, pattern, path=".", glob=None, max_results=50) -> str:
        pattern = str(pattern or "")
        if not pattern:
            raise ToolError("pattern فارغ")
        real, rel = self.resolve(path)
        try:
            limit = max(1, min(200, int(max_results or 50)))
        except (TypeError, ValueError):
            limit = 50
        glob = str(glob).strip() if glob else None
        hits: list = []
        rg = shutil.which("rg")
        if rg:
            argv = [rg, "--no-config", "--line-number", "--no-heading", "--with-filename", "--color=never", "--no-follow",
                    "--max-columns", str(LINE_MAX_CHARS), "--max-columns-preview", "--max-filesize", "5M"]
            for d in NOISY_DIRS:
                argv += ["-g", f"!{d}/"]
            if glob:
                argv += ["-g", glob]
            argv += ["-e", pattern, "--", real]
            for line in self._proc_lines(argv, stop_after=lambda: len(hits) >= limit * 3):
                parts = line.split(":", 2)
                if len(parts) < 3:
                    continue
                frel = os.path.relpath(parts[0], self.root).replace(os.sep, "/")
                if is_sensitive(frel):
                    continue
                hits.append(f"{frel}:{parts[1]}: {_clip_line(parts[2]).strip()}")
                if len(hits) >= limit:
                    break
        else:
            hits = self._py_grep(real, pattern, glob, limit)
        if not hits:
            return f"لا نتائج لـ «{pattern}» في {rel}"
        more = " (بلغ السقف؛ ضيّق البحث بـ path أو glob)" if len(hits) >= limit else ""
        return f"{len(hits)} نتيجة لـ «{pattern}» في {rel}{more}:\n" + _clip_out("\n".join(hits[:limit]))

    def _py_grep(self, real: str, pattern: str, glob: Optional[str], limit: int) -> list:
        try:
            rx = re.compile(pattern)
        except re.error as e:
            raise ToolError(f"تعبير نمطي غير صالح: {e}")
        files = [real] if os.path.isfile(real) else []
        if not files:
            for d, dirs, names in os.walk(real):
                dirs[:] = sorted(x for x in dirs if x not in NOISY_DIRS and not x.startswith(".") and x.lower() not in SENSITIVE_DIRS)
                files += [os.path.join(d, n) for n in sorted(names) if not n.startswith(".")]
        hits = []
        for f in files:
            if self.cancel():
                break
            frel = os.path.relpath(f, self.root).replace(os.sep, "/")
            if is_sensitive(frel) or os.path.islink(f):
                continue
            if glob and not (fnmatch.fnmatch(frel, glob) or fnmatch.fnmatch(os.path.basename(f), glob)):
                continue
            try:
                if os.path.getsize(f) > GREP_FILE_MAX_BYTES:
                    continue
                with open(f, "rb") as fh:
                    if b"\x00" in fh.read(8192):
                        continue
                with open(f, encoding="utf-8", errors="replace") as fh:
                    for n, line in enumerate(fh, 1):
                        if rx.search(line):
                            hits.append(f"{frel}:{n}: {_clip_line(line).strip()}")
                            if len(hits) >= limit:
                                return hits
            except OSError:
                continue
        return hits

    def git_readonly(self, args) -> str:
        if isinstance(args, str):
            try:
                args = shlex.split(args)
            except ValueError as e:
                raise ToolError(f"وسائط غير صالحة: {e}")
        if not isinstance(args, list) or not args or not all(isinstance(a, str) for a in args):
            raise ToolError("args: مصفوفة نصوص غير فارغة، مثل [\"status\"]")
        args = list(args)
        if args[0] == "git":
            args = args[1:]
        if not args:
            raise ToolError("لا أمر git")
        sub, rest = args[0], args[1:]
        if sub not in GIT_ALLOWED:
            raise ToolError(f"أمر git غير مسموح: {sub} (المسموح: {', '.join(GIT_ALLOWED)})")
        for a in rest:
            if "\x00" in a or "\n" in a:
                raise ToolError("وسيط غير صالح")
            low = a.split("=", 1)[0]
            if any(low == d or (d.startswith("--") and low.startswith(d)) for d in GIT_DENY_PREFIX):
                raise ToolError(f"خيار git غير مسموح: {a}")
        if sub in ("branch", "tag"):
            write = GIT_BRANCH_WRITE if sub == "branch" else GIT_TAG_WRITE
            for a in rest:
                if a.split("=", 1)[0] in write or (re.match(r"^-[A-Za-z]{2,}$", a) and any(f"-{c}" in write for c in a[1:])):
                    raise ToolError(f"git {sub} للعرض فقط؛ الخيار مرفوض: {a}")
            listing = any(a.split("=", 1)[0] in ("-l", "--list", "--contains", "--no-contains", "--merged", "--no-merged", "--points-at")
                          for a in rest)
            positional = [a for a in rest if not a.startswith("-")]
            if positional and not listing:
                raise ToolError(f"git {sub} بوسيط موضعي يُنشئ {('فرعاً' if sub == 'branch' else 'وسماً')}؛ للعرض استعمل --list")
        for a in rest:      # ‎<rev>:<path>‎ ومسارات صريحة إلى ملفات حساسة
            if a.startswith("-"):
                continue
            target = a.split(":", 1)[1] if ":" in a and not a.startswith(":(") else a
            target = re.sub(r"^(\./)+", "", target)
            if target and is_sensitive(target):
                raise ToolError(f"ملف محجوب: {a}")
        argv_tail = rest
        if sub in ("diff", "show", "log"):
            if sub == "log" and not any(re.match(r"^(-n|--max-count|-\d+)", a) for a in rest):
                argv_tail = ["-n", "30"] + argv_tail
            argv_tail = ["--no-ext-diff", "--no-textconv"] + argv_tail
            if "--" in argv_tail:
                k = argv_tail.index("--")
                head, paths = argv_tail[:k], argv_tail[k + 1:]
            else:
                head = [a for a in argv_tail if a.startswith("-") or not os.path.exists(os.path.join(self.root, a))]
                paths = [a for a in argv_tail if a not in head]
                # وسيط قيمة لخيار (مثل ‎-n 20‎) يبقى قبل ‎--‎ لأنه ليس مساراً موجوداً
            argv_tail = head + ["--"] + (paths or ["."]) + GIT_PATHSPEC_EXCLUDES
        git, groot = self.git_cmd()
        if sub in ("show", "diff"):
            # كائن blob بمعرّفه يتجاوز مرشّحات المسارات (‎git show <sha>‎ لملف ‎.env‎): يُرفض؛ اقرأ الملفات بـ read_file
            revs = [a for a in (argv_tail[:argv_tail.index("--")] if "--" in argv_tail else argv_tail) if not a.startswith("-")]
            for a in revs:
                if self._object_type(git, groot, a) == "blob":
                    raise ToolError(f"عرض كائن blob مباشرة غير مسموح ({a})؛ استعمل read_file أو git show <commit> -- <path>")
        argv = [git, "--no-pager", "-c", "core.pager=cat", "-c", "color.ui=false", "-c", "core.fsmonitor=false",
                "-c", "diff.external=", "-C", groot, sub] + argv_tail
        out = "\n".join(self._proc_lines(argv, git=True))
        return _clip_out(out) if out.strip() else "(لا مخرجات)"

    @staticmethod
    def _object_type(git: str, groot: str, rev: str) -> Optional[str]:
        try:
            r = subprocess.run([git, "-C", groot, "cat-file", "-t", rev], capture_output=True, timeout=15,
                               stdin=subprocess.DEVNULL, shell=False, env=_git_env())
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else None

    # ── تشغيل عملية فرعية آمن: بلا صدفة، بمهلة، ويُقتل عند الإيقاف ─────────────────────────────────────
    def _proc_lines(self, argv: list, stop_after: Optional[Callable[[], bool]] = None, git: bool = False):
        env = _git_env()
        proc = subprocess.Popen(argv, cwd=self.root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True, close_fds=True, shell=False)
        state = {"killed": None}
        t0 = time.time()

        def watchdog():
            while proc.poll() is None:
                why = "cancel" if self.cancel() else ("timeout" if time.time() - t0 > PROC_TIMEOUT else None)
                if why:
                    state["killed"] = why
                    _killpg(proc)
                    return
                time.sleep(0.05)
        threading.Thread(target=watchdog, daemon=True).start()
        err: list = []
        threading.Thread(target=lambda: err.append(proc.stderr.read()), daemon=True).start()
        size = 0
        try:
            for raw in proc.stdout:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                size += len(line)
                yield line
                if size > OUT_MAX_CHARS * 2 or (stop_after and stop_after()):
                    break
        finally:
            if proc.poll() is None:
                _killpg(proc)
            proc.wait()
            proc.stdout.close()
        if state["killed"] == "cancel":
            raise ToolError("أُوقف التنفيذ")
        if state["killed"] == "timeout":
            raise ToolError(f"انقضت المهلة ({int(PROC_TIMEOUT)}ث)")
        rc = proc.returncode
        if git and rc not in (0, None) and rc > 0:
            time.sleep(0.05)
            msg = (err[0] if err else b"").decode("utf-8", "replace").strip()
            raise ToolError("git: " + (msg[-1500:] or f"انتهى بالرمز {rc}"))
        if not git and rc not in (0, 1, None) and rc > 1:          # rg: 1 = لا نتائج
            msg = (err[0] if err else b"").decode("utf-8", "replace").strip()
            raise ToolError("rg: " + (msg[-800:] or f"انتهى بالرمز {rc}"))

    # ── أدوات الكتابة والتنفيذ (مستويا ask و auto) ─────────────────────────────────────────────────────
    def resolve_write(self, path) -> tuple:
        """مسار كتابة داخل الجذر ⇒ (المسار الحقيقي، النسبي). يفحص أقرب أب موجود (للملفات الجديدة)، ويرفض
        الروابط الرمزية والملفات الحساسة وأي شيء داخل ‎.git/‎."""
        p = str(path or "").strip()
        if not p or "\x00" in p:
            raise ToolError("مسار غير صالح")
        p = local_path(p)
        cand = os.path.normpath(p if os.path.isabs(p) else os.path.join(self.root, p))
        if os.path.islink(cand):
            raise ToolError(f"الكتابة عبر رابط رمزي مرفوضة: {path}")
        anc = cand
        while not os.path.lexists(anc):
            parent = os.path.dirname(anc)
            if parent == anc:
                break
            anc = parent
        real_anc = os.path.realpath(anc)
        rest = os.path.relpath(cand, anc)
        real = real_anc if rest == "." else os.path.normpath(os.path.join(real_anc, rest))
        try:
            inside = os.path.commonpath([real, self.root]) == self.root and \
                os.path.commonpath([os.path.realpath(cand) if os.path.lexists(cand) else real, self.root]) == self.root
        except ValueError:
            inside = False
        if not inside or real == self.root:
            raise ToolError(f"المسار خارج جذر المشروع: {path}")
        rel = os.path.relpath(real, self.root).replace(os.sep, "/")
        req_rel = os.path.relpath(cand, self.root).replace(os.sep, "/")
        for r in (rel, req_rel):
            if any(x.lower() == ".git" for x in r.split("/")):
                raise ToolError(f"الكتابة داخل ‎.git/‎ ممنوعة: {path}")
            if r.startswith("../") or r == "..":
                raise ToolError(f"المسار خارج جذر المشروع: {path}")
            if is_sensitive(r):
                raise ToolError(f"ملف محجوب (أسرار/مفاتيح/نسخ قواعد): {path}")
        if os.path.isdir(real):
            raise ToolError(f"المسار مجلد لا ملف: {path}")
        return real, rel

    @staticmethod
    def _read_text(real: str, rel: str, cap: int) -> str:
        if os.path.getsize(real) > cap:
            raise ToolError(f"الملف أكبر من {cap // 1024 // 1024}MB: {rel}")
        with open(real, "rb") as fh:
            data = fh.read()
        if b"\x00" in data[:8192]:
            raise ToolError(f"ملف ثنائي لا يُعدَّل نصاً: {rel}")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise ToolError(f"الملف ليس UTF-8؛ لا يُعدَّل آلياً: {rel}")

    def prepare(self, name: str, inp: dict) -> dict:
        """فحص ومعاينة أداة كتابة/تنفيذ بلا أي أثر ⇒ خطة تُعرض للموافقة ثم تُمرَّر إلى apply."""
        inp = inp if isinstance(inp, dict) else {}
        if name in ("write_file", "edit_file"):
            real, rel = self.resolve_write(inp.get("path"))
            old = self._read_text(real, rel, EDIT_MAX_BYTES) if os.path.isfile(real) else None
            if name == "write_file":
                content = inp.get("content")
                if not isinstance(content, str):
                    raise ToolError("content نص مطلوب")
                if old is not None and "\r\n" in old and "\r" not in content:
                    content = content.replace("\n", "\r\n")          # يبقى نمط نهايات الأسطر في ملفات ويندوز
                new = content
            else:
                if old is None:
                    raise ToolError(f"الملف غير موجود: {rel} (لإنشاء ملف استعمل write_file)")
                ot, nt = inp.get("old_text"), inp.get("new_text")
                if not isinstance(ot, str) or not ot or not isinstance(nt, str):
                    raise ToolError("old_text (غير فارغ) و new_text نصّان مطلوبان")
                if ot == nt:
                    raise ToolError("old_text و new_text متطابقان؛ لا تغيير")
                n = old.count(ot)
                if n == 0 and "\r\n" in old:
                    ot2 = ot.replace("\r\n", "\n").replace("\n", "\r\n")
                    if old.count(ot2):
                        ot, nt, n = ot2, nt.replace("\r\n", "\n").replace("\n", "\r\n"), old.count(ot2)
                if n == 0:
                    raise ToolError(f"لم يُعثر على old_text في {rel}؛ اقرأ الملف وانسخ النص حرفياً (بمسافاته وأسطره)")
                if n > 1:
                    raise ToolError(f"old_text يتكرر {n} مرات في {rel}؛ وسّعه بأسطر مجاورة حتى يصبح فريداً")
                new = old.replace(ot, nt, 1)
            if len(new.encode("utf-8", "surrogatepass")) > WRITE_MAX_BYTES:
                raise ToolError(f"المحتوى أكبر من {WRITE_MAX_BYTES // 1024 // 1024}MB")
            diff, plus, minus = make_diff(rel, old, new)
            return {"name": name, "real": real, "rel": rel, "new": new, "old_sha": _sha(old), "created": old is None,
                    "diff": diff, "target": rel, "info": ("ملف جديد · " if old is None else "") + f"+{plus} −{minus}",
                    "escalate": None}
        if name == "run_command":
            cmd = inp.get("command")
            if not isinstance(cmd, str) or not cmd.strip():
                raise ToolError("command نص مطلوب")
            if len(cmd) > CMD_MAX_CHARS or "\x00" in cmd:
                raise ToolError(f"الأمر أطول من {CMD_MAX_CHARS} محرف")
            try:
                timeout = int(inp.get("timeout") or self.cmd_timeout)
            except (TypeError, ValueError):
                raise ToolError("timeout رقم بالثواني")
            timeout = max(1, min(CMD_TIMEOUT_MAX, timeout))
            kind, why = classify_command(cmd)
            if kind == "deny":
                raise ToolError(f"أمر محظور ({why}) — مرفوض في كل المستويات. اختر طريقة أخرى أو اطلب من المالك تنفيذه بنفسه.")
            if self.env == "windows" and not self.win_root():
                raise ToolError("بيئة Windows تتطلب مجلد مشروع على قرص ويندوز (/mnt/<drive>/…)")
            return {"name": name, "command": cmd, "timeout": timeout, "env": self.env, "env_label": ENV_LABELS[self.env],
                    "cwd": self.win_root() if self.env == "windows" else self.root, "target": cmd[:200],
                    "escalate": why if kind == "escalate" else None, "info": ""}
        raise ToolError(f"أداة غير معروفة: {name}")

    def apply(self, plan: dict) -> tuple:
        """تنفيذ خطة prepare ⇒ (النص، خطأ؟، info)."""
        if plan["name"] == "run_command":
            return self.run_command(plan["command"], plan["timeout"])
        real, rel = self.resolve_write(plan["rel"])          # تُعاد الفحوص: قد يتغير القرص أثناء انتظار الموافقة
        cur = self._read_text(real, rel, EDIT_MAX_BYTES) if os.path.isfile(real) else None
        if _sha(cur) != plan["old_sha"]:
            raise ToolError(f"تغيّر {rel} منذ المعاينة؛ أعد قراءته ثم عدّله من جديد")
        os.makedirs(os.path.dirname(real), exist_ok=True)
        tmp = os.path.join(os.path.dirname(real), f".{os.path.basename(real)}.hub-{os.getpid()}-{threading.get_ident()}.tmp")
        try:
            with open(tmp, "wb") as fh:
                fh.write(plan["new"].encode("utf-8", "surrogatepass"))
            if cur is not None:
                try:
                    shutil.copymode(real, tmp)
                except OSError:
                    pass
            os.replace(tmp, real)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        verb = "أُنشئ" if plan["created"] else "عُدِّل"
        return f"{verb} {rel} ({plan['info']}).", False, plan["info"]

    def command_argv(self, command: str) -> list:
        if self.env == "windows":
            ps = shutil.which("powershell.exe")
            if not ps:
                raise ToolError("powershell.exe غير متاح من WSL")
            script = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; $OutputEncoding=[System.Text.Encoding]::UTF8; "
                      f"Write-Output ('{PID_MARK}' + $PID)\n{command}\n"
                      "$__hubok = $?; if (-not $__hubok) { if ($LASTEXITCODE) { exit $LASTEXITCODE } else { exit 1 } } "
                      "elseif ($LASTEXITCODE) { exit $LASTEXITCODE }")
            return [ps, "-NoProfile", "-NonInteractive", "-Command", script]
        return ["bash", "-lc", command]

    def run_command(self, command: str, timeout: int, on_output: Optional[Callable[[str], None]] = None) -> tuple:
        """on_output(نص): يُنادى بالمخرج أثناء التنفيذ (بث)؛ النتيجة المعادة لا تتغير به."""
        argv = self.command_argv(command)
        t0 = time.time()
        proc = subprocess.Popen(argv, cwd=self.root, env=_cmd_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, start_new_session=True, close_fds=True, shell=False)
        buf = {"head": b"", "tail": b"", "total": 0, "pid": None}
        half = CMD_OUT_MAX // 2
        decoder = codecs.getincrementaldecoder("utf-8")("replace") if on_output else None

        def reader():
            for chunk in iter(lambda: proc.stdout.read1(65536) if hasattr(proc.stdout, "read1") else proc.stdout.read(4096), b""):
                if decoder is not None:
                    try:
                        text = re.sub(r"__HUBPID__\d+\r?\n?", "", decoder.decode(chunk))
                        if text:
                            on_output(text)
                    except Exception:       # noqa: BLE001 — مستمع البث لا يُفشل الأمر
                        pass
                buf["total"] += len(chunk)
                if len(buf["head"]) < half * 2:
                    buf["head"] += chunk
                else:
                    buf["tail"] = (buf["tail"] + chunk)[-half * 2:]
                if buf["pid"] is None and self.env == "windows":
                    m = re.search(rb"__HUBPID__(\d+)", buf["head"])
                    if m:
                        buf["pid"] = int(m.group(1))
        th = threading.Thread(target=reader, daemon=True)
        th.start()
        killed = None
        while proc.poll() is None:
            if self.cancel():
                killed = "cancel"
            elif time.time() - t0 > timeout:
                killed = "timeout"
            if killed:
                self._kill_cmd(proc, buf["pid"])
                break
            time.sleep(0.05)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            _killpg(proc)
        if killed is None:
            _killpg(proc)                      # لا عمليات خلفية تبقى بعد انتهاء الأمر
        th.join(timeout=3)
        try:
            proc.stdout.close()
        except OSError:
            pass
        if killed == "cancel":
            raise ToolError("أُوقف التنفيذ (قُتلت مجموعة العمليات)")
        out = (buf["head"] + (b"" if not buf["tail"] else b"\n...\n" + buf["tail"])).decode("utf-8", "replace")
        out = re.sub(r"__HUBPID__\d+\r?\n?", "", out).replace("\r\n", "\n").replace("\r", "\n")
        if len(out) > CMD_OUT_MAX:
            out = out[:half] + f"\n…[قُصّ المخرج: {buf['total']:,} بايت]…\n" + out[-half:]
        dur = round(time.time() - t0, 1)
        rc = proc.returncode
        where = self.win_root() if self.env == "windows" else self.root
        head = f"$ {command}\n[{ENV_LABELS[self.env]} · {where}]\n"
        if killed == "timeout":
            return head + (out.rstrip() or "(لا مخرجات)") + f"\n[انقضت المهلة ({timeout}ث) فقُتل الأمر]", True, f"مهلة {timeout}ث"
        return head + (out.rstrip() or "(لا مخرجات)") + f"\n[رمز الخروج {rc} · {dur}ث]", rc != 0, f"خروج {rc} · {dur}ث"

    def _kill_cmd(self, proc, win_pid: Optional[int]) -> None:
        if self.env == "windows" and win_pid:
            tk = shutil.which("taskkill.exe")
            if tk:
                try:
                    subprocess.run([tk, "/T", "/F", "/PID", str(win_pid)], capture_output=True, timeout=10, stdin=subprocess.DEVNULL)
                except (OSError, subprocess.SubprocessError):
                    pass
        _killpg(proc)

    # ── التنفيذ من النموذج ─────────────────────────────────────────────────────────────────────────────
    def run(self, name: str, inp: dict) -> tuple:
        """⇒ (نص النتيجة, خطأ؟, ملخص للعرض {name, target, ok, info})."""
        inp = inp if isinstance(inp, dict) else {}
        target = {"read_file": inp.get("path"), "list_dir": inp.get("path") or ".",
                  "grep_search": inp.get("pattern"), "write_file": inp.get("path"), "edit_file": inp.get("path"),
                  "run_command": str(inp.get("command") or "")[:200], "git_readonly": " ".join(map(str, inp.get("args") or []))
                  if isinstance(inp.get("args"), list) else str(inp.get("args") or "")}.get(name, "")
        summary = {"name": name, "target": str(target or "")[:200], "ok": True, "info": ""}
        try:
            if name == "read_file":
                out = self.read_file(inp.get("path"), inp.get("start_line", 1), inp.get("end_line"))
                m = re.match(r".* — الأسطر (\d+)-(\d+) من (\d+)", out)
                summary["info"] = f"{m.group(1)}-{m.group(2)}/{m.group(3)}" if m else ""
            elif name == "list_dir":
                out = self.list_dir(inp.get("path") or ".", inp.get("max_depth", 2))
                summary["info"] = f"{out.count(chr(10))} عنصراً"
            elif name == "grep_search":
                out = self.grep_search(inp.get("pattern"), inp.get("path") or ".", inp.get("glob"), inp.get("max_results", 50))
                m = re.match(r"^(\d+) نتيجة", out)
                summary["info"] = f"{m.group(1) if m else 0} نتيجة"
                if inp.get("path") not in (None, "", "."):
                    summary["target"] += f" في {inp.get('path')}"
            elif name == "git_readonly":
                out = self.git_readonly(inp.get("args"))
                summary["info"] = f"{out.count(chr(10)) + 1} سطراً"
            elif name in WRITE_TOOLS:              # بلا موافقة (الاختبارات و auto بلا تصعيد)
                plan = self.prepare(name, inp)
                summary.update(plan_summary(plan))
                out, err, info = self.apply(plan)
                summary.update(ok=not err, info=info)
                return out, err, summary
            else:
                raise ToolError(f"أداة غير معروفة: {name}")
            return out, False, summary
        except ToolError as e:
            summary.update(ok=False, info=str(e)[:200])
            return str(e), True, summary
        except OSError as e:
            summary.update(ok=False, info=e.strerror or str(e))
            return f"خطأ في القراءة: {e.strerror or e}", True, summary


def plan_summary(plan: dict) -> dict:
    """ما يُحفظ للعرض من خطة أداة كتابة/تنفيذ (meta.tool_calls)."""
    out = {"target": plan.get("target", ""), "info": plan.get("info", "")}
    if plan.get("diff") is not None:
        out["diff"] = plan["diff"]
    if plan["name"] == "run_command":
        out.update(command=plan["command"], env=plan["env"], cwd=plan["cwd"])
    return out


def tool_defs(level: str = "read") -> list:
    return TOOL_DEFS + (WRITE_TOOL_DEFS if level in ("ask", "auto") else [])


def tool_defs_cached(level: str = "read") -> list:
    """تعريفات الأدوات حسب المستوى مع نقطة كاش على آخرها (الأدوات تسبق system في ترتيب العرض)."""
    defs = json.loads(json.dumps(tool_defs(level)))
    defs[-1]["cache_control"] = {"type": "ephemeral"}
    return defs


def _git_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_PAGER="cat", PAGER="cat", LC_ALL="C.UTF-8")
    # git.exe من WSL لا يرى متغيرات البيئة إلا ما يُمرَّر عبر WSLENV
    env["WSLENV"] = ":".join(x for x in (os.environ.get("WSLENV", ""), "GIT_TERMINAL_PROMPT", "GIT_OPTIONAL_LOCKS", "GIT_PAGER") if x)
    return env


def _killpg(proc) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return str(n)
