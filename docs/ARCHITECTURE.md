# Architecture & Contracts (Super Interviewer V0.2)

## 1. Module Layout

```text
server.py                       # Zero-dependency ThreadingHTTPServer + dispatch_api()
core/
  db.py                         # SQLite domain question bank (dedup/star/blacklist/hits + 16 seeds)
  probes.py                     # Q1 static code-smell probe (8 rules) + Q4 read-only git fix archaeology
  scout.py                      # Q0 two-step domain inference + web scout + manual paste + node grafting
  providers.py                  # Official subscription CLI bridge (with enable_web_search) + BYOK/Ollama
  harness.py                    # Q2 4-tier ladder + Q3 buzzword trap + Q5 +1 backfill + Q6 persona + Q7 3-to-1 gate
  ingestor.py                   # Read-only repo scanner & safe secret filtering
  storage.py                    # Dual-workspace JSON store (private/ vs examples/)
web/
  index.html                    # Zero-build 3-column studio UI + sandboxes + +1 backfill tab + bank/scout modals
examples/
  demo_workspace.json           # 100% fictional open-source sample workspace
  seed_questions.json           # 16 curated deep-dive mother questions across 4 domains
scripts/
  ledger.py                     # CLI ledger compatible with SKILL.md
  scout_cli.py                  # CLI helper for interview-intel-scout skill
  privacy_check.py              # Release privacy gate scanner (zero personal/sensitive leaks)
.agents/skills/
  super-interviewer/SKILL.md    # Interactive Socratic drilling & +1 coaching skill
  interview-intel-scout/SKILL.md# Two-step domain intelligence & SQLite bank ingestion skill
tests/
  test_super_interviewer.py     # Unit, strict-schema & API smoke tests
```

## 2. HTTP API (`server.py`)

| Method & Path | Purpose |
| :--- | :--- |
| `GET /api/health` | Liveness probe (`version: 0.2.0`) |
| `GET /api/personas` | List 4 interviewer persona lenses (`architect`, `high_qps`, `ai_lead`, `cto_roi`) |
| `GET /api/workspaces` / `GET /api/workspace?id=...` | Dual workspace loading (`personal` / `demo`) |
| `GET /api/providers` / `POST /api/providers/config` / `POST /api/providers/ping` | Detect, configure, and live-probe official subscription CLIs |
| `POST /api/drill/turn` | Submit answer, `explicit_reveal`, `teach_backfill`, or `is_oral_final` with `persona` |
| `POST /api/scout/preview` | Step 1 read-only scan: domain inference + code smells + git fix history |
| `POST /api/scout/run` | Full Q0+Q1+Q4+Q5 pipeline: optional web scout → SQLite → graft nodes |
| `GET /api/bank/questions` | Query SQLite mother questions by domain/status |
| `POST /api/bank/paste` | Zero-scraping ingestion of user-pasted interview notes into SQLite |
| `POST /api/bank/status` | Toggle `active` / `starred` / `blacklisted` |
| `POST /api/bank/graft` | Turn a single SQLite mother question into a drill node |

## 3. Question Quality Pipeline (V0.2)

1. **Evidence Grounding (`core/probes.py` + `core/db.py`)**: Every generated node carries an `evidence_contract` pointing to either exact `file:line` code smells, a git fix commit, or a persisted SQLite mother question ID.
2. **Native Web Search (`core/providers.py`)**: Low-frequency scout runs pass `enable_web_search=True` (`codex --search exec` or `claude --tools WebSearch,WebFetch`), falling back gracefully to SQLite seeds and manual paste.
3. **Anti-Buzzword Interceptor (`core/harness.py`)**: 12 high-frequency vague terms trigger targeted drill-down follow-ups whenever missing boundary/failure cues.
4. **Generate-Critique-Select Gate (`select_sharpest_question`)**: Models draft 3 `candidate_questions`; deterministic Python scoring drops textbook openers, yes/no prompts, and multi-question walls.
5. **Pragmatic `+1 Tier` Stretch Coaching**: Nodes carry `tier_zone` (`grounded` / `stretch_plus_one` / `overreach`) and `backfill_pack` (`framing`, `metrics`, `incident_script`, `rollback_plan`). Clicking `🎓 +1级补课` teaches the missing 30% production cues before stress-testing.

## 4. Strict Schema Rule

Every structured output `object` schema (`PING_SCHEMA`, `TURN_RESPONSE_SCHEMA`, `GENERATED_NODES_SCHEMA`, `SCOUT_PROFILE_SCHEMA`, `SCOUT_INTEL_SCHEMA`, `GRAFT_NODES_SCHEMA`) declares `"additionalProperties": false` and lists all properties in `"required"` for full `codex exec --output-schema` compatibility.
