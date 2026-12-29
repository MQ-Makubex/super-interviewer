# AGENTS.md — Super Interviewer Engineering Harness

This file is the single source of truth for any AI coding agent (Codex, Antigravity, Claude Code, Cursor, OpenCode, etc.) working in this repository.

## 1. Engineering Principles

1. **Goal First**: Solve the user's real technical-interview internalization problem (turning real repository evidence into spoken mastery), not building bloated SaaS features.
2. **Execute End-to-End**: Implement, run tests, check privacy gates, and verify UI changes in a real browser before claiming completion.
3. **Evidence-Based Verification**: Never present static checks or mock tests as real CLI/live-network verification. Report exact command outputs and remaining unverified items honestly.
4. **Diagnose Before Patching**: Reproduce the root cause first (read logs, check stderr tails, inspect actual DOM). Do not guess-patch blindly.
5. **Stop-Loss After Two Attempts**: If two consecutive valid attempts fail to improve the same issue, pause and reassess the architecture or tool choice.
6. **Honest Delivery**: Keep summaries concise and transparent; clearly distinguish shipped behavior from offline mocks or roadmap ideas.

## 2. Hard Architecture Invariants & Red Lines

1. **Zero External Install Dependencies**:
   - Backend must stay **Python 3.7+ standard library only** (`python3 server.py`).
   - Frontend must stay **single-file zero-build** (`web/index.html`) with no blocked external CDNs.
2. **Official Subscription CLI Bridge Only**:
   - `core/providers.py` may only invoke official vendor CLIs (`agy -p`, `codex exec --ignore-user-config`, `claude -p` WITHOUT `--bare`, `cursor-agent -p --mode ask`, `gemini -p`) or standard OpenAI-compatible HTTP APIs.
   - Never scrape cookies, harvest browser sessions, or reverse-engineer private auth endpoints.
3. **Strict JSON Schema Compatibility**:
   - Every `object` node in structured output schemas (such as `TURN_RESPONSE_SCHEMA` and `GENERATED_NODES_SCHEMA`) MUST declare `"additionalProperties": false` and list **all** properties in `"required"`. This is required by `codex exec --output-schema`.
4. **Physical Privacy Isolation**:
   - Never commit `private/`, `state/`, `.env*`, API keys, personal file paths, real phone numbers, emails, ID cards, or private employer/project names.
   - `examples/demo_workspace.json` must remain 100% fictional (`FlashMall` / `VisionEdge`).
   - Run `python3 scripts/privacy_check.py` before every commit.
5. **Do Not Break Existing Tests or Reset User Sandbox State**:
   - `web/index.html` must track `state.renderedSandboxNodeId` so sending a chat message or receiving an API error never resets sliders/toggles in the active sandbox.
   - All `tests/` must pass on both Python 3.7 and 3.9+.
6. **Pragmatic `+1 Tier` Stretch Coaching (Not Rigid Policing)**:
   - The `honesty_ok` gate blocks unanchored, `+2 tier` fabrications that will collapse under follow-up, **not** reasonable `+1 tier` framing. When evaluating or designing stretch-framing features (see `Q5` in `docs/ROADMAP.md`), explicitly tag `+1 tier` backfill mode and coach the candidate through missing production cues (metrics, incidents, rollback plans) until the capability is genuinely learned.

## 3. 30-Second Handoff SOP (For Any New Agent / Account)

1. Enable local commit hooks (first time after cloning):
   ```bash
   git config core.hooksPath .githooks
   ```
2. Verify baseline health:
   ```bash
   python3 -m unittest discover -s tests -v && python3 scripts/privacy_check.py
   ```
3. Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for module contracts, APIs, and sandbox schemas.
4. Read [docs/ROADMAP.md](docs/ROADMAP.md) to pick the next vertical slice (e.g. V0.2 Question Quality Engine `Q1`–`Q7`).
5. When modifying UI (`web/index.html`), launch `python3 server.py --port 8788` and verify visually across desktop and narrow viewports.
