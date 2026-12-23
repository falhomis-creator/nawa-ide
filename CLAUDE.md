# Project: Nawa IDE (built on ~/claude-hub)

## Vision
Evolve `~/claude-hub` (running on WSL2 Ubuntu, port 4321) into **Nawa IDE**: a lightweight, minimalist, AI-first IDE (inspired by Linear/Cursor aesthetics, full Arabic RTL + English support) supporting any AI account (multiple isolated Claude CLI profiles, Anthropic API, OpenAI-compatible APIs, DeepSeek, Gemini, GLM/Z.ai, OpenRouter, Ollama) and a unified agentic chat with full modern AI-editor capabilities.

## Current Codebase Map (`~/claude-hub`)
- `server.py` (~1,960 lines): HTTP server, handoff/runner endpoints, chat & archive routing.
- `chat_module.py` (~2,490 lines, cap 2,650): Chat engine, CLI/API execution, usage tracking, memory/context; delegates tool loops, modes, checkpoints and `@mentions` to `agent/`.
- `project_tools.py` (~930 lines): Workspace file/tool execution & permission guards.
- `archive_module.py` (~1,640 lines) & `archive_export.py`: Claude archive SQLite DB (`data/archive.db`).
- `bin/handoff_tool.py` (~5,750 lines): Autonomous handoff runner for external repos (e.g. sharwa-platform).
- `providers/` (Phase 1): account registry, OpenAI-compatible (Chat Completions) & Gemini adapters, `openai_responses.py` (spec 003: OpenAI Responses API adapter, picked per account by the `api` field), stdlib transport, router, routes, `think_split.py` (`<think>` splitter).
- `agent/` (Phase 2, spec 002): one tool-loop core with two drivers (`loop.py::run_rounds` + adapter driver, `anthropic_loop.py` Anthropic driver; spec 003), `executor.py`, `approvals.py`, `cli_gate.py`, `modes.py` (ask/plan/agent/debug), `checkpoints.py` (snapshot/diff/restore), `turn_context.py` (per-turn context hook), `speckit.py` + `speckit_run.py` (Spec-Kit discovery, parser, run/mark/verify), `repomap.py` (spec 003: stdlib repo map, `.gitignore` matcher, mtime cache, budgeted render), `mentions.py` (spec 003: `@file`/`@folder`/`@git`/`@archive`/`@spec`/`@map` resolved onto the turn-context hook), `compaction.py` (spec 003: context meter, non-destructive manual/auto compaction in table `conversation_compactions`, undo), `mcp_tools.py` (spec 003: bridge from `mcp_client/` to the engine — `mcp__server__tool` naming, read/mutating classification, approval gate, temp `--mcp-config` for Claude CLI), `routes.py` (`/api/agent/*`, `/api/speckit/*`, UI files). Dependency direction: `server.py → chat_module.py → agent/ → providers/`, `agent/ → project_tools.py` and `agent/ → mcp_client/`; never the reverse.
- `mcp_client/` (spec 003): stdlib MCP client, tools only — `protocol.py` (JSON-RPC session), `stdio.py` & `http.py` (Streamable HTTP + legacy SSE) transports, `store.py` (`data/mcp-servers.json` without secrets; env/header values in `data/secrets.json` under `mcp`), `registry.py` (sessions, tool cache), `desktop.py` (read-only discovery/preview/import of `claude_desktop_config.json`; imported servers start disabled), `routes.py` (`/api/mcp/*`, `/connectors-ui.js`). Knows nothing about chats or approvals; dependency: `agent/ → mcp_client/ → providers/store` only.
- `sync/` (spec 003): Claude mirror on top of `archive_module.Archive` — `claude_code.py` (incremental read-only scanner of local Claude Code session JSONL into `origin = code` conversations), `exports.py` (watched `data/imports/` folder: official export ZIPs imported once by content hash, then moved to `done/`; cloud memory included), `state.py` (`data/sync.json`, scan roots, per-source memory injection switches in table `memory_sources`, optional poller), `endpoint.py` (guarded `POST /api/sync/claude` for the browser extension: loopback client + local `Host` + extension-only `Origin` + sync token kept in `data/secrets.json` under `sync_token`, 8 MiB cap, upsert by natural id into `origin = sync`; an official export later corrects that copy), `routes.py` (`/api/sync/*`, `/sync-ui.js`). Dependency: `server.py → sync/ → archive_module` (plus `JsonStore` from `providers/store` for its JSON files); it never imports `chat_module` or `agent/` and opens no network connection. `/api/sync/claude` is the only `LocalGuard` exception in `server.py`.
- `extensions/nawa-claude-sync/` (spec 003): unpacked Chrome/Edge Manifest V3 extension (`manifest.json`, `popup.*`, `options.*`, `content.js`, `background.js`, `README.md`). Reads the open claude.ai page only on the owner's click and posts it to the local sync endpoint; no cookies, no polling, no host other than `127.0.0.1`/`localhost`. Its DOM selectors have not been tried on the live site yet.
- `static/`: `index.html` (design tokens + Handoff/projects page), `chat.js` (three-column chat shell), `agent.js` (mode picker, checkpoints), `speckit.js` (Progress card), `context.js` (`@` autocomplete, mention chips, context meter and compaction controls), `connectors.js` (`Used in this session → Connectors` and the MCP management/import modal), `sync.js` (memory by source with injection switches, the «مزامنة» button, export ZIP drag-and-drop, extension pairing with the sync token), `archive.js`, `providers.js`.
- `specs/`: Spec-Kit specs (`specs/README.md` is the index & roadmap). `002` and `003` are closed (each has a `SUMMARY.md`); next is `004-ide-workspace-shell`.
- `data/`: Runtime state (`accounts.json`, `accounts-state.json`, `secrets.json`, `cli-rate-limit.json`, `model-checks.json`, `archive.db`, `GLOBAL_MEMORY.md`, `checkpoints/`, `mcp-servers.json`, `sync.json`, `imports/` with `done/` and `failed/`).
- `tests/`: Comprehensive offline suite (`test_chat.py`, `test_providers.py`, `test_archive.py`, `test_agent.py`, `test_think_split.py`, `test_speckit.py`, `test_ui.py`, `test_e2e.py`, `test_context.py`, `test_loop.py` (golden recording `tests/golden/loops.json`), `test_compaction.py`, `test_mcp.py` (fake servers in `tests/fake_mcp_server.py`), `test_sync.py` (synthetic JSONL/ZIP fixtures, sync-endpoint refusal matrix, static check of the extension), `test_server_v3/v4*`, `test_tool_v3/v4*`, `run_tests.sh`; optional jsdom smoke `tests/ui/smoke.js`).

## Hard Rules (Non-Negotiable)
1. **Zero Regressions:** Never break existing archive features, existing chat behavior, or `bin/handoff_tool.py` / v3-v4 server endpoints. Every change must pass `tests/run_tests.sh` (or targeted pytest/unittest suites) plus new tests for added code.
2. **Stop Growing Monoliths:** Do NOT dump new IDE/provider/agent features into `server.py` or `chat_module.py`. Extract clean modules under dedicated packages (`providers/`, `agent/`, `ide/`, `frontend/`) and wire them via thin adapters.
3. **Secrets & Safety:** Never log, hardcode, print, or commit `data/secrets.json`, `data/accounts.json`, API keys, or OAuth tokens. Keep `data/` strictly gitignored.
4. **Workspace Sandboxing:** All agent file/shell tools must enforce workspace root boundaries, explicit approval gates for destructive commands, and checkpointing before multi-file edits.
5. **Minimalist UI/UX:** Clean, calm, high-contrast workspace (Linear/Vercel/Cursor style), responsive RTL/LTR handling, zero visual clutter.
6. **Incremental Delivery:** Deliver small, verifiable slices. Inspect actual files before proposing edits; never assume internal schemas without reading them first.

## Visual Identity (official reference: Claude Desktop Warm Minimalist)
- **Tokens, not literals:** every color comes from the CSS variables in the `<style>` block of `static/index.html`; Tailwind's `slate` and status families are mapped to the same variables. No hex/rgba in `static/*.js` (enforced by `tests/test_ui.py`).
- **Warm Light is the default** (`data-theme="light"`), with an instant dark toggle saved in `localStorage` (`nawa.theme`): background `#FAF9F5`, cards/modals `#FFFFFF`, secondary surface/active item `#F0EEE7`, soft `1px` borders `#E6E4DD` (no heavy shadows), text `#1C1B18` / secondary `#6E6C65`, accent and active step `#D97757` (terracotta), activity/waiting badge `#EAB308`.
- **Three columns, RTL-native with logical CSS properties (LTR works by flipping `dir`):** collapsible ~260px sidebar (top switch «محادثة · الأرشيف · المشاريع» + quiet `</>` placeholder, projects with their conversations, account card at the bottom) · collapsible ~300px `Progress` card (radius `14px`: Spec-Kit timeline, then `Used in this session`: Connectors / Tools, Memory, Checkpoints) · main chat column (quiet top bar, bubble-less agent replies, collapsible long user messages, tool calls as one expandable line with a live timer).
- **Floating composer:** white card (radius `18px`) with `+`, input and send/stop; a quiet row below it holds the model picker, effort, and the single mode picker (`محادثة · Ask · Plan · Agent · Debug`) with the `Auto` switch.

## Roadmap Phases
- **Phase 1 (Unified Providers & Accounts):** Extract `providers/` abstraction supporting any provider/model (API + isolated CLI accounts), unified streaming/tool-calling interface, rate-limit fallback, and account management UI.
- **Phase 2 (Unified Agent Engine):** Extract `agent/` with Ask/Plan/Agent/Debug modes, universal Tool Calling + MCP Client for all models, `@file`/`@folder`/`@git`/`@terminal`/`@archive` mentions, Checkpoints (snapshot/restore), Diff apply/review, and auto-compaction.
- **Phase 3 (IDE Workspace Shell):** Modern Vite+React frontend integrating Monaco Editor (tabs + Diff Editor + Ctrl+K inline edit), File Tree + ripgrep search, Git panel, and real PTY terminal (`xterm.js` over WebSocket).
- **Phase 4 (Scale & Desktop):** `tree-sitter` Repo Map, LAN/WireGuard secure remote access, and lightweight `.exe` wrapper (PyWebView or Tauri).

## Spec-Kit Execution Protocol (Lite)
All feature work is driven by a spec. Index & roadmap: `specs/README.md`.

**Layout:** `specs/NNN-<slug>/` holds `spec.md` (what & why: acceptance criteria, guards `G-xx`, open decisions `OD-NNN.x`), `plan.md` (how: modules, storage, REST/SSE contract, test strategy) and `tasks.md` (numbered atomic tasks). A closed spec gets a short `SUMMARY.md`. The feature branch carries the spec's name (`NNN-<slug>`).

**`tasks.md` format (must stay parseable by `bin/handoff_tool.py::tasks_progress_parse` and by Nawa's own Spec-Kit parser):**
- Task heading: `## المهمة N — <title>` (em dash; `N` is an integer).
- Items: `- [ ] T001 <text>` at column 0, one line each; done items become `- [x]`. Indented lines and plain bullets are notes, not items.
- Every task states its target files, acceptance criteria and the exact offline verification command.

**One task at a time:**
1. Read the task section plus the parts of `spec.md` / `plan.md` it references. Inspect the real code before editing.
2. Implement only that task. New logic goes into its package (`agent/`, `providers/`, ...); `chat_module.py` and `server.py` get thin adapters only.
3. Verification gate, 100% offline: the task's targeted `unittest` suites, then the full gate `bash tests/run_tests.sh` (independent scenario chunks may run in parallel: `bash tests/run_tests.sh <scenario ...>`). No live API calls, no real shell commands in tests, never touch the live hub on port 4321.
4. Mark the finished items `- [x]` in `tasks.md` (never mark an item whose check did not pass).
5. One clean, logical commit per task on the feature branch (`feat(agent): ... (002 T1)`); an optional lightweight tag `NNN-t<N>` may mark the checkpoint.
6. Report briefly in Arabic: what changed, exact test counts, commit hash, what is next. Then stop for the owner unless told to continue.

**Rules of thumb:** open decisions are settled by the owner before the task that depends on them; a task that grows beyond its acceptance criteria is split, not stretched; anything deferred is written into the spec's backlog, not left in a chat message.
