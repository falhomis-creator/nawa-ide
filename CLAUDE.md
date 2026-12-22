# Project: Nawa IDE (built on ~/claude-hub)

## Vision
Evolve `~/claude-hub` (running on WSL2 Ubuntu, port 4321) into **Nawa IDE**: a lightweight, minimalist, AI-first IDE (inspired by Linear/Cursor aesthetics, full Arabic RTL + English support) supporting any AI account (multiple isolated Claude CLI profiles, Anthropic API, OpenAI-compatible APIs, DeepSeek, Gemini, GLM/Z.ai, OpenRouter, Ollama) and a unified agentic chat with full modern AI-editor capabilities.

## Current Codebase Map (`~/claude-hub`)
- `server.py` (~1,950 lines): HTTP server, handoff/runner endpoints, chat & archive routing.
- `chat_module.py` (~2,600 lines): Chat engine, CLI/API execution, usage tracking, memory/context.
- `project_tools.py` (~930 lines): Workspace file/tool execution & permission guards.
- `archive_module.py` (~1,610 lines) & `archive_export.py`: Claude archive SQLite DB (`data/archive.db`).
- `bin/handoff_tool.py` (~5,750 lines): Autonomous handoff runner for external repos (e.g. sharwa-platform).
- `static/`: `index.html`, `chat.js`, `archive.js`.
- `data/`: Runtime state (`accounts.json`, `accounts-state.json`, `secrets.json`, `cli-rate-limit.json`, `model-checks.json`, `archive.db`, `GLOBAL_MEMORY.md`).
- `tests/`: Comprehensive suite (`test_chat.py`, `test_archive.py`, `test_server_v3/v4*`, `test_tool_v3/v4*`, `run_tests.sh`).

## Hard Rules (Non-Negotiable)
1. **Zero Regressions:** Never break existing archive features, existing chat behavior, or `bin/handoff_tool.py` / v3-v4 server endpoints. Every change must pass `tests/run_tests.sh` (or targeted pytest/unittest suites) plus new tests for added code.
2. **Stop Growing Monoliths:** Do NOT dump new IDE/provider/agent features into `server.py` or `chat_module.py`. Extract clean modules under dedicated packages (`providers/`, `agent/`, `ide/`, `frontend/`) and wire them via thin adapters.
3. **Secrets & Safety:** Never log, hardcode, print, or commit `data/secrets.json`, `data/accounts.json`, API keys, or OAuth tokens. Keep `data/` strictly gitignored.
4. **Workspace Sandboxing:** All agent file/shell tools must enforce workspace root boundaries, explicit approval gates for destructive commands, and checkpointing before multi-file edits.
5. **Minimalist UI/UX:** Clean, calm, high-contrast workspace (Linear/Vercel/Cursor style), responsive RTL/LTR handling, zero visual clutter.
6. **Incremental Delivery:** Deliver small, verifiable slices. Inspect actual files before proposing edits; never assume internal schemas without reading them first.

## Roadmap Phases
- **Phase 1 (Unified Providers & Accounts):** Extract `providers/` abstraction supporting any provider/model (API + isolated CLI accounts), unified streaming/tool-calling interface, rate-limit fallback, and account management UI.
- **Phase 2 (Unified Agent Engine):** Extract `agent/` with Ask/Plan/Agent/Debug modes, universal Tool Calling + MCP Client for all models, `@file`/`@folder`/`@git`/`@terminal`/`@archive` mentions, Checkpoints (snapshot/restore), Diff apply/review, and auto-compaction.
- **Phase 3 (IDE Workspace Shell):** Modern Vite+React frontend integrating Monaco Editor (tabs + Diff Editor + Ctrl+K inline edit), File Tree + ripgrep search, Git panel, and real PTY terminal (`xterm.js` over WebSocket).
- **Phase 4 (Scale & Desktop):** `tree-sitter` Repo Map, LAN/WireGuard secure remote access, and lightweight `.exe` wrapper (PyWebView or Tauri).
