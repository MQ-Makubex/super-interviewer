# Roadmap — Super Interviewer

## V0.1 Baseline (Shipped)

- Zero-dependency Python 3.7+ stdlib server (`server.py`) and zero-build 3-column studio (`web/index.html`).
- Official subscription CLI bridge (`agy-cli`, `claude-cli`, `codex-cli`, `cursor-cli`, `gemini-cli`) + Ollama/API + built-in offline `mock` + live `⚡ 验活` probe.
- Dual-role Socratic Harness (`Prober` + `Shadow Judge`), 3-turn stuck escape hatch, `Before/After` diff card, `Lv.4` 60s oral final gate, browser `MediaRecorder` playback.
- Data-driven `calc` & `fault_lab` interactive sandboxes linked directly to the chat prompt (`🎯 拿当前场景考我 1 题`).
- Read-only local repo scanner (secret/private skip rules) + 48h JD sprint generator.
- Dual workspace privacy isolation (`private/` gitignored, `examples/demo_workspace.json` 100% fictional) + `scripts/privacy_check.py`.

---

## V0.2 High-Priority Focus: Question Generation Quality & +1 Stretch Coaching (`Q0`–`Q7`)

The value of Super Interviewer is bounded directly by the **sharpness of its generated questions** and its ability to turn a candidate's **`+1 tier` stretch goal into real interview-ready mastery**. Each slice below is independently grabbable by any model or contributor:

- [ ] **`Q0` Domain Rubric & Live Interview Intelligence Retrieval**  
  Do NOT build or scrape generic static trivia/rote-memorization banks. Instead, run targeted web retrieval for the target role/domain's **recent deep-dive interview questions, real-world production postmortems, and architecture rubrics**, then **graft those external hard-core traps directly onto the candidate's own local codebase** so prep breaks out of the "only knows my own repo" blind spot.
- [ ] **`Q1` Static Vulnerability & Smell Probe (`core/probes.py`)**  
  Scan repo files with lightweight regex/AST rules for real interview-worthy smells: `@Transactional` containing remote RPC/MQ calls, floating-point money calculations, empty `catch` blocks, read-modify-write status updates without `WHERE` guards, unbounded thread pools, missing request idempotency keys, FP16 AMP risks. Feed exact file/line evidence into the question generator.
- [ ] **`Q2` Pre-Compiled 4-Tier Probe Tree**  
  Instead of generating every follow-up ad hoc, pre-generate a structured 4-level escalation tree per node during ingestion: `L1 Boundary & Choice` → `L2 Invariant & Math` → `L3 Concurrency / Fault Injection` → `L4 10x Scale & Trade-off`.
- [ ] **`Q3` Anti-Buzzword Interceptor**  
  Detect generic buzzwords in candidate answers ("distributed lock", "idempotency", "double-delete", "high accuracy", "microservices") and force a concrete next-layer follow-up (e.g., lock expiry, clock skew, fencing token, failure mode, baseline metric).
- [ ] **`Q4` Git Troubleshooting Archaeology (`git log` Read-Only)**  
  Inspect commit messages containing `fix`, `hotfix`, `revert`, `timeout`, `overflow`, `race`, or `OOM` (read-only, redacted) to synthesize authentic postmortem debugging questions grounded in bugs the candidate actually fought.
- [ ] **`Q5` `+1 Tier` Stretch Framing & Backfill Teaching Coach**  
  Replace rigid zero-packaging policing with a pragmatic **3-tier coaching protocol**:
  - `🟢 Grounded Core`: 100% backed by existing repo code — drill speed, clarity, and deep edge cases.
  - `🟡 +1 Tier Stretch Zone` (allowed & actively coached): step up by **one reasonable tier** across role (*module dev → end-to-end owner*), stage (*offline/small-traffic → full production loop*), or scale (*normal load → 5–10x concurrency*). Run a 3-step teaching loop: **(1) Gap Blueprint** (pinpoint the exact 3 production cues interviewers probe: monitoring metrics, realistic incidents, rollback runbooks) → **(2) Sandbox Backfill & Metric Calibration** (teach the missing capability on top of the candidate's real code with sane order-of-magnitude numbers) → **(3) 3-Layer Anti-Bluff Stress Test** until the stretched 30% becomes genuine internalized competence.
  - `🔴 +2 Tier Unanchored Fabrication Circuit Breaker`: only halt when a claim jumps too far with zero foundation, and immediately propose a safer `+1 tier` alternative framing.
- [ ] **`Q6` Interviewer Persona Lenses**  
  Switchable strict personas with distinct rubrics: `Enterprise Architect (stability & compliance)`, `High-Concurrency Tech Lead (locks & SLOs)`, `Applied AI / Cost Lead (VRAM, latency, licensing, offline vs prod honesty)`, and `CTO / Product ROI Final Round`.
- [ ] **`Q7` Generate-Critique-Select Quality Gate + Real Question Flywheel**  
  Internal 3-candidate question drafting followed by a deterministic/judge filter that drops yes/no questions, generic textbook trivia, and multi-question walls of text—keeping only **one razor-sharp concrete scenario**. Add a lightweight post-interview form to import real questions missed in live interviews as golden few-shot examples.
