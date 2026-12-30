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

## V1.0 整站品质升级（模块化前端 · 统一设计系统 · 生产级并发安全）

- **统一苹果 / Linear 视觉语言（Mac & 手机双端一致）**：Porcelain-Stone `#F6F7F9` + Pure White + Obsidian `#0F172A` + Emerald `#059669`，彻底去除杂色与冗余图标，单行 `56px` 毛玻璃顶栏 + 手机端原生 Bottom Sheet / 4-Tab 毛玻璃底栏。
- **前端解耦模块化**：将 2,625 行单文件拆分为 `web/index.html`（语义骨架）+ `web/styles.css`（统一设计令牌）+ `web/app.js`（模块化控制器）+ `web/mobile_offline.js`（离线引擎）。
- **高频体验打磨**：`⌘K` / `Ctrl+K` 全局模糊搜索（离线瞬搜 206 题）· **今日推荐**最高 ROI 战区 · 思考骨架屏 + 计时 + **可中断取消**（`AbortController`）· 口语版**一键复制 + 离线 TTS 朗读** · 轻量富文本渲染 · 草稿自动保存 + 自适应高度输入框 · 离线直连 API 版 **30m 盲盒模考**。
- **生产级可靠性**：`save_workspace` 按文件加锁 + `tmp + fsync + os.replace` 原子写 + 滚动 `.json.bak` 备份；SQLite 开启 `WAL` 并发模式与初始化缓存；服务端支持 `HEAD`、2MB 请求体护栏与 `GET /api/workspace/backup` 一键备份下载。

## V0.5 双端体验：手机专属 PWA 离线口袋 + Mac 关机直连 API + 一键同步

同一份零依赖后端，桌面端保留三栏高密度工作台，手机端自动切为微信式拇指底栏 App 壳（`/m` 或屏幕宽度 `≤ 860px`）：
- **离线口袋（`web/mobile_offline.js` + `web/sw.js`）**：在家连一次 Mac 自动缓存全量题库与 30 秒口语稿；Mac 关机在外也能刷题、开沙盘、查考前急救卡、暂存面后复盘和战功。
- **外出直连 API（BYOK · 仅存手机 `localStorage`）**：支持直接填 Google Gemini API Key（Google AI Pro / Ultra 会员每月赠送开发者额度）或 DeepSeek / OpenRouter 等 OpenAI 兼容接口，Mac 不开机也能实时练 AI 对话。
- **回家一键幂等同步（`POST /api/sync/merge`）**：离线战绩、笔记、复盘、战功排队暂存，重连 Mac 后一键合并进 `private/`（按 `op_id` 严格去重，绝不污染 `examples/demo_workspace.json`）。
- **内置零依赖本机 HTTPS（V0.5.1）**：一行启动双栈 HTTP+HTTPS，手机打开 `http://<主机名>.local:8788/setup` 花 20 秒下载并信任一次本机私有 Root CA（私钥仅存 `private/certs/`，已 Git 隔离），之后用 `https://<主机名>.local:8443/m` 打开并「添加到主屏幕」即可永久解锁 **Mac 彻底关机断网秒开（Service Worker）+ 60s 网页真麦克风录音**，不依赖 Tailscale 或任何第三方云：

```bash
python3 server.py --lan --https --port 8788 --https-port 8443
```

## V0.4 全周期极简升级（日常蓄水 → 实战盲测 → 面后补洞 → 外企英文 → 考前急救）

不加废页面、不引任何外部依赖，顶栏保持极简一排：
- **🎖️ 项目战功随手记（`core/lifecycle.py`）**：平时修完大坑或发完版本，抓真实 Git diff + 30 秒口述，冻成带代码行号的未来面试战区卡并一键导出 Obsidian Markdown。
- **🩹 真机面后 3m 复盘口（`core/lifecycle.py`）**：真机卡壳立刻倒进来，自动匹配本地源码、锻造 30 秒补救人话版、标星入 SQLite 并置顶明天 **`🔥 回马枪`**。
- **🥊 30 分钟盲盒全真模考（`core/exam.py`）**：收起左右侧栏与一切提示键，跨模块盲考并中途打断追问，交卷出具 **`Strong Hire / Hire / Weak Hire / No Hire`** 黑白录用判决单。
- **🌍 Simple English 外企技术口语档（`🇨🇳 中文 / 🌍 EN`）**：一键切换；容忍塑料英语，按主动语态短句高频词基于你原话锻造 30 秒英文口语稿。
- **📄 考前 15 分钟一页纸死穴急救卡（`core/exam.py`）**：零模型等待、毫秒级实时汇总 `🔴 穿帮雷区` + `🔥 回马枪错题` + `🗣️ 王牌金句与硬数字`，支持一键复制/下载 Obsidian `.md`。

## V0.3 既有底座：证据缺口审计 · 闪电摸底免修 · 实时深读源码锻造答案

不再给新用户预先生成 200 道废题和 AI 公文参考答案：
- **Claim–Evidence–Gap 冷启动建库（`core/onboarding.py`）**：15 秒对撞「简历主张 vs 本地源码方法体/坏味道/Git修复历史 vs 目标 JD」，输出 5–8 个攻防战区（`🟢 实绩验真` / `🟡 +1级缺口补课` / `🔴 穿帮雷区`），自动创建独立 `private/` 实战库（`personal_workspace.json` 或 `private/ws_<slug>.json`），**零污染开源示例库**；也支持挂载历史 Markdown 面经笔记。
- **闪电摸底免修（`⚡ 闪电摸底`）**：先盲答第一枪——如果一击答透（`≥82` 分且四盏硬信号灯全亮、不触发黑话拦截），直接 **`Lv.0 → Lv.4 可上场` 免修跳过**！
- **JIT 实时深读源码（`core/code_reader.py`）**：过招时只读提取真实 `file:line` 或符号周边 36 行方法体（硬跳过 `.env`/私钥并自动脱敏），告别只看函数名瞎出题。
- **手术刀式原话锻造（`core/harness.py`）**：闭卷答 1 轮后自动解锁并弹出 **`🩸 原话破绽诊断` + `🗣️ 基于你原话锻造的 30 秒人话版` + `🔬 实时源码片段`**。

## V0.2 既有底座：七合一出题质量与 `+1 级` 补课引擎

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
