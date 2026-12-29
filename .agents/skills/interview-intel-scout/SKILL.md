---
name: interview-intel-scout
description: Two-step domain intelligence scout that scans a candidate's resume and local repository (code smells + git fix history), infers the target domain, retrieves deep interview traps and postmortems (without scraping private APIs), persists mother questions into SQLite, and grafts +1-tier stretch drill nodes. Use when the user asks to "侦察行业面经", "导入简历和源码建关", "刷新题库", or "粘贴面经入库".
---

# Interview Intel Scout（行业面经侦察与题库入库）

禁止逆向破解平台私有接口。遵循「先摸底牌 → 再搜行业深水区 → SQLite 去重沉淀 → 嫁接真实代码建关」。

## 1. 标准三步流程

1. **摸底牌与代码坏味道探针**（只读，自动跳过 `.env`、私钥与 `private/`）：
   ```bash
   python3 scripts/scout_cli.py preview --repo /path/to/repo --resume "简历要点"
   ```
2. **全网检索细分行业深水区面经（不搜通用八股）**：
   - 在宿主对话环境中，直接用宿主联网搜索（`search_web`）按上一步输出的 3 条 `search_queries` 搜索近半年真实面经与故障复盘；
   - 在独立 Web 端运行时，自动走 `codex --search exec` 或 `claude --tools WebSearch,WebFetch`。
   - 若用户直接丢了外部面经原文，执行合规粘贴入库：
     ```bash
     python3 scripts/scout_cli.py paste --domain "行业名" --text "面经原文"
     ```
3. **落入 SQLite 并嫁接生成带 `+1 级` 补课包的关卡**：
   ```bash
   python3 scripts/scout_cli.py stats
   ```
   - `grounded`（🟢 实绩）：代码里 100% 真有，直练脱稿深度。
   - `stretch_plus_one`（🟡 +1 级包装）：允许角色/阶段/量级跨一级，必须生成 `backfill_pack`（3 个监控指标与合理数值、踩坑剧本、灰度回滚）供教学填实。
   - `overreach`（🔴 超纲）：跨两级无依据造假时熔断并改给安全的 `+1 级` 口径。
