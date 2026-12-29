# Super Interviewer（超级面试官）

> **Local-First, Open-Source Socratic Technical Interview Agent.**  
> 不做面试作弊外挂，不做干瘪八股题库，不把你的代码上传给陌生商业 SaaS。  
> **直接复用你本机已登录的官方订阅 CLI（Claude Code / Codex / Gemini CLI）或本地 Ollama，零第三方依赖一行命令启动。**

---

## 为什么做这个？

市面上的 AI 面试产品大多走歪了两条路：
1. **场上隐形提词外挂**：面试官追问三层就露馅，还会毁掉职业信用。
2. **干巴纯文本八股陪聊**：只吃一页 PDF 简历就瞎编故事，大模型当“老好人”动不动夸你答得不错，练完依然不知道真机上场会挂在哪。

**Super Interviewer** 反过来打穿 3 件事：
- **本地代码库只读取证**：自动扫描本地 Git 仓库（硬规则跳过 `.env`、私钥与 `private/`），把追问钉死在你真实写过的类名和工程边界上。
- **双角色苏格拉底状态机（Harness）**：前台 `Prober` 一次只追问 1 句（连卡 3 轮强制点透防搞心态）；后台 `Shadow Judge` 按 4 盏硬信号灯（`核心原理 / 源码证据 / 并发兜底 / 诚实边界`）冷酷判卷。
- **看得见的练功效果**：内置 **4 套参数化动态交互沙盘**（拆单尾差守恒、并发竞态时序、GPU 显存与 FP16 溢出、两级漏斗与投票阈值）+ **60 秒浏览器真麦克风录音回放** + **Before 初答踩坑 vs After 通关骨架蜕变卡**。

---

## V0.2 核心升级：七合一出题质量与 `+1 级` 补课引擎

- **SQLite 行业母题库（`core/db.py`）**：内置 4 大赛道 16 道深水区种子母题（`examples/seed_questions.json`），支持去重、`⭐ 必考`、`🗑️ 拉黑水题`、`🎯 嫁接成关`，以及合规的 **「📋 粘贴外部面经一键入库」**（零逆向爬虫）。
- **两步行业情报侦察（`core/scout.py` + `interview-intel-scout` Skill）**：先扫简历 + 本地源码 8 类坏味道（`core/probes.py`）+ Git 排障 commit 历史推断行业 → 再调用官方订阅 CLI 原生联网（`codex --search exec` / `claude --tools WebSearch,WebFetch`）搜近半年深水区真题落库并嫁接成关。
- **高锐度追问引擎（`core/harness.py`）**：`Q2` 预编译 L1–L4 四阶追问树 + `Q3` 12 类架构黑话拦截 + `Q6` 4 种面试官人格透镜 + `Q7` Generate-Critique-Select 3 选 1 出题质检门。
- **`🟡 +1 级适度包装` 补课模式**：拒绝死板道德警察——允许在角色/阶段/量级上跨一级合理包装，并提供 **`📐 +1级补课图`**（推荐口径、3 个生产监控指标与合理数值、踩坑剧本、灰度回滚预案），先教学填实这 30% 再压力测谎。

## 架构总览

```text
Browser Studio (web/index.html · 零构建单页)
  ├── 4 套动态交互沙盘 + 60s 真麦克风录音回放 + Before/After 蜕变卡
  └── HTTP JSON (127.0.0.1:8765 · 纯 Python 标准库)
        ├── core/harness.py    Prober + Shadow Judge 确定性状态机 + Lv.4 门禁
        ├── core/ingestor.py   本地 Git 仓库只读取证器 + 48h JD 突击生成
        ├── core/storage.py    双工作区物理隔离 (private/ vs examples/)
        └── core/providers.py  官方正道订阅 CLI 桥接器
              ├── agy -p        (复用 Antigravity Google 官方登录态)
              ├── codex exec    (复用 ChatGPT Plus/Pro 官方登录态 + --ignore-user-config)
              ├── claude -p     (复用 Claude Pro/Max 官方登录态，不传 --bare)
              ├── cursor-agent  (复用 Cursor 只读 ask 模式)
              ├── gemini -p     (复用 Google AI 官方登录态)
              └── OpenAI-compat (本地免费 Ollama / DeepSeek / 任意兼容 Key)
```

> **合规声明**：本项目**仅调用各厂商官方提供的本地 CLI 命令**，绝不抓包 Cookie、绝不逆向私有接口、绝不存储用户账号密码。

---

## 一行命令快速启动（零 pip / npm 依赖）

```bash
python3 server.py
```

浏览器打开 **`http://127.0.0.1:8765`** 即可开练。

- **没有登录任何订阅 CLI？** 顶栏下拉框默认支持切换 **离线演示引擎（Zero-Cost Mock）** 或连接本地免费 **Ollama**（`http://127.0.0.1:11434/v1`）。
- **已安装 Claude Code / Codex / Gemini CLI？** 启动时自动探测并亮绿点，直接选通道即可开练。

---

## 开源隐私物理隔离机制

准备跳槽时，个人真实简历和代码分析绝对不能误推到公开 GitHub：
- **`examples/demo_workspace.json`**：100% 虚构通用示例（`FlashMall` 电商 + `VisionEdge` 质检）。
- **`private/`（已写入 `.gitignore`）**：存放你自己的 `personal_workspace.json`、`PERSONAL_REFERENCE.md` 和 `provider_config.json`。
- **发版前必跑隐私门禁**：

```bash
python3 scripts/privacy_check.py
```

---

## 同时支持 Agent Skill 模式

如果你已经在用 Claude Code / Antigravity / Cursor 等 Agent 工具，可直接软链本仓库下的 `.agents/skills/super-interviewer`：

```bash
ln -sfn "$(pwd)/.agents/skills/super-interviewer" ~/.agents/skills/super-interviewer
```

在对话框直接说 **`开练`**、**`抽查`**、**`直接点透`** 或 **`突击 JD`** 即可读写同一个进度账本。

---

## Agent Harness（方便其他模型 / 账号直接接手）

本仓库内置标准化 Agent Harness，新模型或新账号克隆后 30 秒即可接手开发：

- [AGENTS.md](AGENTS.md) — 根级工程铁律、架构不变量与 30 秒接手 SOP（同时附入口文件 [CLAUDE.md](CLAUDE.md) / [GEMINI.md](GEMINI.md)）
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — API 契约、订阅 CLI 参数规范、双角色状态机与沙盘 Schema
- [docs/ROADMAP.md](docs/ROADMAP.md) — V0.2 出题质量引擎 7 个可独立认领的任务切片（`Q1`–`Q7`）
- [.githooks/pre-commit](.githooks/pre-commit) — 提交前自动拦截隐私泄露与单测失败（克隆后启用：`git config core.hooksPath .githooks`）
- [docs/ci.yml.example](docs/ci.yml.example) — GitHub Actions CI 模板（移至 `.github/workflows/ci.yml` 即可自动跑隐私门禁与多版本 Python 单测）

## 测试

```bash
python3 -m unittest discover -s tests -v
python3 scripts/privacy_check.py
```

## License

Apache-2.0
