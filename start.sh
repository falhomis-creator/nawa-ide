#!/usr/bin/env bash
# Claude Hub — يشغّل الخادم على 127.0.0.1:4321 (وينشئ البيئة الافتراضية ‎.venv عند أول تشغيل).
#   ~/claude-hub/start.sh            تشغيل في الواجهة (Ctrl+C للإيقاف)
#   CLAUDE_HUB_PORT=4400 ./start.sh  منفذ آخر
set -euo pipefail

HUB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HUB_DIR"
HOST=127.0.0.1
PORT="${CLAUDE_HUB_PORT:-4321}"
export CLAUDE_HUB_PORT="$PORT"
export PATH="$HOME/.local/bin:$PATH"

# كل المخرجات، ومنها أخطاء التجهيز، تُسجَّل في data/hub.log (التشغيل من ملف ‎.bat مخفي بلا نافذة).
mkdir -p data
if [[ -t 1 ]]; then exec > >(tee -a data/hub.log) 2>&1; else exec >> data/hub.log 2>&1; fi
echo "== $(date '+%Y-%m-%d %H:%M:%S') start.sh =="

# الحلقة تحتاج claude على PATH؛ الصدفة غير التفاعلية (wsl.exe من ملف ‎.bat) لا تحمّل nvm.
if ! command -v claude >/dev/null 2>&1 && [[ -s "${NVM_DIR:-$HOME/.nvm}/nvm.sh" ]]; then
  set +eu
  # shellcheck disable=SC1090
  . "${NVM_DIR:-$HOME/.nvm}/nvm.sh" >/dev/null 2>&1
  set -eu
fi

# البيئة الافتراضية المحلية: venv القياسي إن توفّر ensurepip، وإلا uv.
if [[ ! -x .venv/bin/python ]]; then
  echo "claude-hub: creating .venv ..."
  if python3 -c 'import ensurepip' >/dev/null 2>&1; then
    python3 -m venv .venv
  elif command -v uv >/dev/null 2>&1; then
    uv venv -q .venv
  else
    echo "claude-hub: need python3-venv (sudo apt install python3-venv) or uv" >&2
    exit 1
  fi
fi
if ! .venv/bin/python -c 'import fastapi, uvicorn, anthropic' >/dev/null 2>&1; then
  echo "claude-hub: installing requirements (fastapi, uvicorn, anthropic) ..."
  core_req="$(mktemp)"                       # الأساسيات وحدها: websockets اختيارية وتُثبَّت في الخطوة التالية
  grep -v '^websockets' requirements.txt > "$core_req"
  if .venv/bin/python -m pip --version >/dev/null 2>&1; then
    .venv/bin/python -m pip install -q --disable-pip-version-check -r "$core_req"
  else
    uv pip install -q --python .venv/bin/python -r "$core_req"
  fi
  rm -f "$core_req"
fi
# websockets: نقل الطرفية الأساسي (مواصفة 004). خطوة غير قاتلة: غيابها أو غياب الشبكة لا يمنع التشغيل، والطرفية تعمل بنقل SSE.
if ! .venv/bin/python -c 'import websockets' >/dev/null 2>&1; then
  echo "claude-hub: installing websockets (terminal transport) ..."
  ws_req="$(grep -m1 '^websockets' requirements.txt || echo websockets)"
  if .venv/bin/python -m pip --version >/dev/null 2>&1; then
    .venv/bin/python -m pip install -q --disable-pip-version-check "$ws_req" \
      || echo "claude-hub: websockets not installed; the terminal will use its SSE fallback" >&2
  elif command -v uv >/dev/null 2>&1; then
    uv pip install -q --python .venv/bin/python "$ws_req" \
      || echo "claude-hub: websockets not installed; the terminal will use its SSE fallback" >&2
  else
    echo "claude-hub: websockets not installed (no pip or uv); the terminal will use its SSE fallback" >&2
  fi
fi

if curl -fs -o /dev/null --max-time 2 "http://$HOST:$PORT/api/health"; then
  echo "claude-hub: already running on http://localhost:$PORT"
  exit 0
fi

# نسخة محلية من سكربت Tailwind CDN (مرة واحدة، في الخلفية) حتى تعمل الواجهة بلا إنترنت.
mkdir -p data/vendor
if [[ ! -s data/vendor/tailwind.js ]]; then
  ( curl -fsSL --max-time 40 https://cdn.tailwindcss.com -o data/vendor/tailwind.js.part \
      && mv data/vendor/tailwind.js.part data/vendor/tailwind.js ) >/dev/null 2>&1 &
fi

# واجهة مساحة الكود (مواصفة 004): تُبنى مرة واحدة في الخلفية إن غاب البناء ووُجد npm. خطوة غير قاتلة:
# بلا بناء تعرض ‎/ide/‎ صفحة إرشاد فيها أمر البناء، وباقي اللوحة يعمل كما هو.
if [[ ! -s web/dist/index.html ]] && [[ -f bin/build_ide.sh ]] && command -v npm >/dev/null 2>&1; then
  echo "claude-hub: building the IDE shell in the background (log: data/ide-build.log)"
  ( bash bin/build_ide.sh > data/ide-build.log 2>&1 || true ) &
fi

# الخادم لا يحمل سياق أي جلسة Claude Code (والحلقة تُفرَّغ منها مرة أخرى عند الإطلاق).
unset CLAUDECODE CLAUDE_CODE_SESSION_ID CLAUDE_EFFORT

echo "claude-hub: http://localhost:$PORT"
exec .venv/bin/python -m uvicorn server:app --host "$HOST" --port "$PORT" --log-level info --no-access-log
