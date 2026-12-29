# Roadmap — Super Interviewer

## V0.1 Baseline (Shipped)

- Zero-dependency Python 3.7+ stdlib server (`server.py`) and zero-build 3-column studio (`web/index.html`).
- Official subscription CLI bridge (`agy-cli`, `claude-cli`, `codex-cli`, `cursor-cli`, `gemini-cli`) + Ollama/API + built-in offline `mock` + live `⚡ 验活` probe.
- Dual-role Socratic Harness (`Prober` + `Shadow Judge`), 3-turn stuck escape hatch, `Before/After` diff card, `Lv.4` 60s oral final gate, browser `MediaRecorder` playback.
- Data-driven `calc` & `fault_lab` interactive sandboxes linked directly to the chat prompt (`🎯 拿当前场景考我 1 题`).
- Read-only local repo scanner (secret/private skip rules) + 48h JD sprint generator.
- Dual workspace privacy isolation (`private/` gitignored, `examples/demo_workspace.json` 100% fictional) + `scripts/privacy_check.py`.

---

## V0.2 High-Priority Focus: Question Generation Quality Engine (`Q1`–`Q7`)

The value of Super Interviewer is bounded directly by the **sharpness of its generated questions**. Each slice below is independently grabbable by any model or contributor:

- [ ] **`Q1` Static Vulnerability & Smell Probe (`core/probes.py`)**  
  Scan repo files with lightweight regex/AST rules for real interview-worthy smells: `@Transactional` containing remote RPC/MQ calls, floating-point money calculations, empty `catch` blocks, read-modify-write status updates without `WHERE` guards, unbounded thread pools, missing request idempotency keys, FP16 AMP risks. Feed exact file/line evidence into the question generator.
- [ ] **`Q2` Pre-Compiled 4-Tier Probe Tree**  
  Instead of generating every follow-up ad hoc, pre-generate a structured 4-level escalation tree per node during ingestion: `L1 Boundary & Choice` → `L2 Invariant & Math` → `L3 Concurrency / Fault Injection` → `L4 10x Scale & Trade-off`.
- [ ] **`Q3` Anti-Buzzword Interceptor**  
  Detect generic buzzwords in candidate answers ("distributed lock", "idempotency", "double-delete", "high accuracy", "microservices") and force a concrete next-layer follow-up (e.g., lock expiry, clock skew, fencing token, failure mode, baseline metric).
- [ ] **`Q4` Git Troubleshooting Archaeology (`git log` Read-Only)**  
  Inspect commit messages containing `fix`, `hotfix`, `revert`, `timeout`, `overflow`, `race`, or `OOM` (read-only, redacted) to synthesize authentic postmortem debugging questions grounded in bugs the candidate actually fought.
- [ ] **`Q5` Resume Claim vs. Code Evidence Cross-Examiner**  
  Allow optional pasting of resume bullet points alongside a local repo; highlight claims lacking direct evidence in code (high-risk bluff zones) and prioritize probing those gaps.
- [ ] **`Q6` Interviewer Persona Lenses**  
  Switchable strict personas with distinct rubrics: `Enterprise Architect (stability & compliance)`, `High-Concurrency Tech Lead (locks & SLOs)`, `Applied AI / Cost Lead (VRAM, latency, licensing, offline vs prod honesty)`, and `CTO / Product ROI Final Round`.
- [ ] **`Q7` Generate-Critique-Select Quality Gate + Real Question Flywheel**  
  Internal 3-candidate question drafting followed by a deterministic/judge filter that drops yes/no questions, generic textbook trivia, and multi-question walls of text—keeping only **one razor-sharp concrete scenario**. Add a lightweight post-interview form to import real questions missed in live interviews as golden few-shot examples.
