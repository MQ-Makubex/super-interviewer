# Architecture & Contracts (Super Interviewer V0.1)

## 1. Module Layout

```text
server.py                     # Zero-dependency ThreadingHTTPServer + pure dispatch_api()
core/
  providers.py                # Official subscription CLI bridge + BYOK/Ollama + ping probe
  harness.py                  # Prober + Shadow Judge state machine + deterministic rubric gating
  ingestor.py                 # Read-only repo evidence scanner + 48h JD sprint generator
  storage.py                  # Dual-workspace JSON store (private/ vs examples/)
web/
  index.html                  # Zero-build 3-column studio UI + calc/fault_lab sandboxes + 60s mic recorder
examples/
  demo_workspace.json         # 100% fictional open-source sample workspace
scripts/
  ledger.py                   # CLI ledger compatible with .agents/skills/super-interviewer/SKILL.md
  privacy_check.py            # Release privacy gate scanner (zero personal/sensitive leaks)
tests/
  test_super_interviewer.py   # Automated unit & API dispatch smoke tests
```

## 2. HTTP API (`server.py`)

| Method & Path | Purpose | Key Payload / Response |
| :--- | :--- | :--- |
| `GET /api/health` | Liveness probe | `{"ok": true, "version": "0.1.0"}` |
| `GET /api/workspaces` | List available workspaces | `personal` (if `private/personal_workspace.json` exists) + `demo` |
| `GET /api/workspace?id=...` | Load workspace JSON | Nodes, blind spots, honesty rules, session count |
| `GET /api/providers` | Detect local official CLIs | `default_provider`, `providers[]` with `available`, `install_cmd`, `hint` |
| `POST /api/providers/config` | Save Ollama/API settings | Stored only in gitignored `private/provider_config.json` |
| `POST /api/providers/ping` | Live structured-JSON probe | `{"provider_id": "..."}` → `{"ok": bool, "message": "..."}` |
| `POST /api/drill/turn` | Submit answer / reveal / oral final | Runs `core.harness.run_drill_turn` and persists updated node |
| `POST /api/ingest/repo` | Read-only local repo scan | Skips `.env*`, `*secret*`, `*token*`, keys, `.git`, `private/` |
| `POST /api/ingest/jd` | 48h JD sprint generator | Creates `JD*` nodes mapped onto candidate's existing nodes |

## 3. Provider Bridge (`core/providers.py`)

`_build_cli_env()` prepends `~/.local/bin`, `~/.n/bin`, `/opt/homebrew/bin`, `/usr/local/bin` to `PATH` and removes `CLAUDECODE` to avoid nested-session interference. All non-stdin CLI invocations pass `stdin=subprocess.DEVNULL`.

| ID | Official Binary | Command Shape | Notes |
| :--- | :--- | :--- | :--- |
| `agy-cli` | `agy` | `agy -p <prompt> --output-format json` | Antigravity Google login |
| `claude-cli` | `claude` | `claude -p <prompt> --system-prompt <sys> --tools "" --no-session-persistence --output-format json --json-schema <schema>` | Deliberately omits `--bare` to preserve subscription auth |
| `codex-cli` | `codex` | `codex exec --ignore-user-config --skip-git-repo-check --ephemeral --output-schema <file> -o <out> -` | Prompt via stdin; avoids stale custom model overrides in `config.toml` |
| `cursor-cli` | `cursor-agent` | `cursor-agent -p --mode ask --output-format json <prompt>` | Read-only ask mode |
| `gemini-cli` | `gemini` | `gemini -p <prompt>` | Google AI CLI login |
| `openai-compat` | HTTP | `{base_url}/chat/completions` | Supports local Ollama or any compatible key |
| `mock` | built-in | Deterministic evaluator | Zero cost, works offline |

## 4. Dual-Role Harness (`core/harness.py`)

- **Prober**: Emits strictly **one concrete follow-up question** per turn (`ack` + `next_question`).
- **Shadow Judge**: Evaluates 4 booleans independently: `principle_ok`, `evidence_ok`, `fallback_ok`, `honesty_ok`.
- **Deterministic Level Gating (`compute_next_level`)**:
  - `0..1` core checks passed → max `Lv.1`
  - `2` core checks passed → max `Lv.2`
  - `3` core checks passed + `honesty_ok=True` → `Lv.3` (unlocks 60s oral final)
  - `honesty_ok=False` blocks advancement past `Lv.2`
  - `Lv.3` + `is_oral_final=True` + all 4 checks `True` → `Lv.4` (Interview Ready, schedules `+3d` review)
- **Escape Hatch**: Explicit button click, short reveal keywords, or `stuck_turns >= 3` sets `force_reveal=True`.
- **Before Snapshot**: First substantive non-reveal answer is frozen into `before_answer` / `before_score`.

## 5. Sandbox Spec Schema (`node.sandbox_spec`)

Two data-driven engines render inside the right-hand panel of `web/index.html`:

1. **`calc`**: Interactive math/metrics simulators (`split_penny`, `perf_etl`, `gpu_precision`, `pipeline_speed`, `funnel_vote`, `label_audit`).
   ```json
   { "kind": "calc", "calc_mode": "split_penny", "title": "..." }
   ```
2. **`fault_lab`**: Universal 4-step call chain + clickable fault/attack injections + guarded vs naive toggle (default for ingested repos and JD sprints).
   ```json
   {
     "kind": "fault_lab",
     "title": "...",
     "chain": ["Entry", "Service", "Storage", "Fallback"],
     "faults": [
       { "label": "...", "prompt": "...", "naive": "...", "guarded": "..." }
     ]
   }
   ```
