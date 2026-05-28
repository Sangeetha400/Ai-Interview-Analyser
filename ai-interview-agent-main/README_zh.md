# AI Interview Agent（中文）

> 一个“会面试、会复盘、会长期追踪候选人成长”的 AI 面试系统。  
> 从**单场评估**升级到**持续的人才画像运营**。

---

## 为什么做这个项目

传统 AI 面试工具大多停留在“出一份报告”。  
这个项目的核心目标是：**把每一场面试都变成可累积的数据资产**，并沉淀成候选人长期可演进的能力画像。

---

## 核心亮点

- **显式状态机面试流程**：引导 -> 技术题 -> 人格题 -> 报告，链路可控、可追踪、可回放。
- **候选人库（Candidate Library）**：按 `姓名 + 邮箱` 聚合历史会话，支持跨场复用与连续分析。
- **Dashboard 可视化**：趋势分、问题结构、学习看板、经验点强弱分布，一眼看清进步轨迹。
- **自动复盘机制**：每场结束自动对比“重复问题 / 新问题 / 已改正问题”。
- **画像逐场回填**：基于原始 Q/A 逐场更新独立画像，不依赖一次性总结。
- **分文件存储架构**：把单一 `candidate.json` 拆分为多文件，降低体积耦合，便于迁移与维护。

---

## 产品流程（简版）

1. 创建面试会话（可关联或新建候选人）  
2. 进行问答（文本为主，支持语音 STT/TTS）  
3. 生成结构化报告  
4. 自动写入候选人分析与学习看板  
5. 更新候选人独立画像并进入 Dashboard 长期追踪

---

## 页面预览

> 你已提供真实截图，下面按“面试流程 -> 报告 -> Dashboard”做展示。

### 1) Interview Page

[![Interview Page](assets/interview_page.png)](assets/interview_page.png)

### 2) Report Pages

| 报告首页 | 个人评估页 | 潜力与经验评估页 |
|---|---|---|
| [![Report Head](assets/report_page_head.png)](assets/report_page_head.png) | [![Report Personal Assessment](assets/report_page2_personal_assess.png)](assets/report_page2_personal_assess.png) | [![Report PerExp Evaluation](assets/report_page3_perexp_evaluation.png)](assets/report_page3_perexp_evaluation.png) |

### 3) Candidate Dashboard

[![Candidate Dashboard](assets/dashboard.png)](assets/dashboard.png)

> 小提示：这些链接都可点击查看原图，适合在 GitHub 首页直接浏览。

---

## 快速开始

```bash
git clone https://github.com/GoDiao/ai-interview-agent.git
cd ai-interview-agent
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
# source .venv/bin/activate

pip install -r requirements.txt
copy .env.example .env   # macOS/Linux: cp .env.example .env
python run.py
```

访问：`http://127.0.0.1:8765`

---

## 候选人画像回填 API

`POST /api/candidates/{candidate_id}/library_profile/rebuild`

- `session_id`：可选，指定某场会话回填
- `all_sessions=true`：按时间顺序逐场回填
- `clear_existing=true`：可选，先清空画像后重建

---

## 存储拆分与迁移

候选人目录：`data/candidates/{candidate_id}/`

- `candidate.meta.json`
- `profile.snapshot.json`
- `profile.library.json`
- `analysis.store.json`
- `learning.board.json`
- `advice.registry.json`
- `candidate.json`（兼容保留）

迁移脚本：

```bash
python scripts/migrate_candidate_split_storage.py
```

配置项（`.env`）：

- `CANDIDATE_SPLIT_STORAGE_ENABLED=true`
- `CANDIDATE_LEGACY_MIRROR_WRITE=false`

---

## 语音能力

- STT：`sensevoice_http` / `fake` / `local_whisper` / 讯飞
- TTS：`browser`（默认）/ `kokoro`

详见：`docs/SENSEVOICE.md` 与 `.env.example`

---

## 技术栈

- **Backend**：FastAPI、Pydantic、异步任务编排
- **Frontend**：原生 HTML/CSS/JS + Chart.js
- **Storage**：本地 JSON 文件（支持候选人拆分存储）
- **LLM**：OpenAI 兼容接口（MiniMax / OpenRouter 等）

---

## 项目文档

| 文件 | 说明 |
|---|---|
| [SPEC.md](SPEC.md) | 产品范围与 API |
| [STATE_MACHINE.md](STATE_MACHINE.md) | 状态机定义 |
| [RESEARCH.md](RESEARCH.md) | 技术方案记录 |
| [docs/SENSEVOICE.md](docs/SENSEVOICE.md) | SenseVoice 集成 |

---

## Roadmap

- [x] 面试主链路（文本）
- [x] 候选人库与 Dashboard
- [x] 自动复盘 + 学习看板增量维护
- [x] 独立画像逐场回填
- [x] 候选人存储拆分迁移
- [ ] 多岗位模板与评分权重策略
- [ ] 团队级多面试官协作视图

---

如果这个项目对你有启发，欢迎 Star、Issue、PR。
