# Roadmap — Super Interviewer

## V0.1 Baseline (Shipped)

- Zero-dependency Python 3.7+ stdlib server (`server.py`) and zero-build 3-column studio (`web/index.html`).
- Official subscription CLI bridge (`agy-cli`, `claude-cli`, `codex-cli`, `cursor-cli`, `gemini-cli`) + Ollama/API + built-in offline `mock` + live `⚡ 验活` probe.
- Dual-role Socratic Harness (`Prober` + `Shadow Judge`), 3-turn stuck escape hatch, `Before/After` diff card, `Lv.4` 60s oral final gate, browser `MediaRecorder` playback.
- Data-driven `calc` & `fault_lab` interactive sandboxes linked directly to the chat prompt (`🎯 拿当前场景考我 1 题`).
- Read-only local repo scanner (secret/private skip rules) + 48h JD sprint generator.
- Dual workspace privacy isolation (`private/` gitignored, `examples/demo_workspace.json` 100% fictional) + `scripts/privacy_check.py`.

---

## V0.2 High-Priority Focus: Question Generation Quality & +1 Stretch Coaching (`Q0`–`Q7` — Shipped!)

The value of Super Interviewer is bounded directly by the **sharpness of its generated questions** and its ability to turn a candidate's **`+1 tier` stretch goal into real interview-ready mastery**:

- [x] **`Q0` Domain Rubric & Live Interview Intelligence Retrieval** (`core/scout.py` + `core/db.py` + `interview-intel-scout` Skill + `examples/seed_questions.json`)
- [x] **`Q1` Static Vulnerability & Smell Probe** (`core/probes.py` — 8 interview-worthy rules with exact `file:line`)
- [x] **`Q2` Pre-Compiled 4-Tier Probe Tree** (`escalation_ladder` L1–L4 across personal & demo workspaces + scout output)
- [x] **`Q3` Anti-Buzzword Interceptor** (`BUZZWORD_TRAPS` — 12 patterns in `core/harness.py`)
- [x] **`Q4` Git Troubleshooting Archaeology** (`core/probes.py::scan_git_fixes`, read-only & redacted)
- [x] **`Q5` `+1 Tier` Stretch Framing & Backfill Teaching Coach** (`tier_zone` + `backfill_pack` + `teach_backfill` mode + Right-panel `📐 +1级补课图`)
- [x] **`Q6` Interviewer Persona Lenses** (`architect`, `high_qps`, `ai_lead`, `cto_roi`)
- [x] **`Q7` Generate-Critique-Select Quality Gate + Manual Paste Flywheel** (`select_sharpest_question` + `/api/bank/paste`)

## V0.3 Optimal Cold-Start & Deliberate-Practice Loop (Shipped!)

- [x] **`Claim–Evidence–Gap` Cold-Start Audit** (`core/onboarding.py` + `POST /api/onboarding/coldstart`) emitting 5–8 Attack Zones (`grounded` / `stretch_plus_one` / `defensibility_risk`) into isolated `private/` workspaces (zero pollution of `examples/demo_workspace.json`).
- [x] **Multi-Workspace Private Isolation** (`core/storage.py` auto-discovers `private/ws_*.json` + `ensure_writable_private_workspace_id`).
- [x] **JIT Deep Source Code Context Reader** (`core/code_reader.py` — read-only 36-line method window extraction around `file:line` or symbol anchors with secret blocking & PII redaction).
- [x] **Diagnostic Fast-Track Placement** (`Lv.0 -> Lv.4` exemption when a candidate nails the first blind shot with `>=82` score and all 4 rubric flags green, plus topbar `⚡ 闪电摸底` jumper).
- [x] **Surgical Your-Voice Answer Forging** (`flaw_diagnosis` + `your_voice_oral_script` + persisted `live_code_evidence` auto-revealed after turn 1, replacing passive upfront AI essays).
- [x] **Core/Branch Question Tiering & Closed-Book Lock** (`is_core` mother questions vs collapsed branch follow-up ammo + pre-answer lock).

## V0.4 Minimalist Full-Lifecycle Suite (Shipped!)

- [x] **Year-Round Brag Milestone Harvester** (`core/lifecycle.py` + `/api/brag/git_preview`, `/api/brag/capture`) freezing Git diffs + 30s story into Attack Zones & Obsidian notes.
- [x] **Post-Interview 3-Minute Debrief** (`core/lifecycle.py` + `/api/debrief/ingest`) pinning `🔥 回马枪` remedy nodes to the top of the skill tree & starring questions in SQLite.
- [x] **30-Minute Blind Mock Exam** (`core/exam.py` + `/api/exam/start|turn|finish`) with distraction-free focus mode, cross-zone jumping, interruptions & `Strong Hire / Hire / Weak Hire / No Hire` verdict sheet.
- [x] **Simple Spoken Engineering English Mode** (`🇨🇳 中文 / 🌍 EN` toggle wired across drill, mock exam, brag & debrief).
- [x] **1-Page Pre-Interview Emergency Cheat Sheet** (`core/exam.py::build_cheatsheet` + `/api/workspace/cheatsheet`) with instant zero-LLM Obsidian Markdown export.

## V0.5 Candidate Ideas (Open for Contributors)

- [ ] Community-contributed domain seed packs (Frontend Performance, Go/Rust Cloud Infra, Data Engineering)
- [ ] Optional local Whisper transcription for offline browsers lacking `webkitSpeechRecognition`
- [ ] FSRS adaptive spaced-repetition interval tuning based on answer score & streak
