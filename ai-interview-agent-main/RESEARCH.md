# AI Interview Agent — 技术选型调研（v1）

> 面向当前 `SPEC.md` 与 `STATE_MACHINE.md` 的实现调研。  
> **产品分阶段**以 `SPEC.md` §7 为准：**P1** 极简 MVP（不做 RAG）→ **P2** 语音 → **P3** 前端优化。下文中的「Phase 1/2」多指**技术子话题**（如存储演进），勿与产品 P1/P2 混为一谈。

---

## 1. 约束与目标

结合现有设计，技术选型需要满足：

- 流程由状态机驱动（多状态、多轮、可恢复）
- 先做文本面试，后续平滑接语音（STT/TTS）
- 输出可审计（事件流、评分依据、报告可追溯）
- 本地部署友好（单机可跑，依赖尽量少）
- 开源可维护（后续可演进为多人协作开发）

---

## 2. 前端框架选型

## 2.1 候选方案

### A) 纯 HTML + Vanilla JS

**优点**
- 上手最快，0 框架成本
- MVP 验证非常快

**缺点**
- 状态管理和复杂交互会快速失控
- 后续加语音、回放、可视化报告时改造成本高

### B) React + Vite

**优点**
- 开发快，热更新快，生态成熟
- 组件化后便于拆面试流程页/报告页

**缺点**
- SSR/路由/全栈能力不如 Next.js 一体化

### C) Next.js（App Router）

**优点**
- 适合后续产品化（登录、API Route、部署）
- 组件生态成熟，适配报告展示和管理后台
- 未来接 SaaS 形态更平滑

**缺点**
- 首版复杂度高于纯前端

## 2.2 结论

- **P1（产品）**：默认 `纯 HTML + Vanilla JS`，与 `SPEC.md` 极简 MVP 一致；若团队更熟 React，可用 `React + Vite + TypeScript`，仍属 P1 范围。
- **P3（产品）**：前端工程化升级时，优先考虑 `Next.js + Tailwind`（与 `SPEC.md` §7 P3 一致）

---

## 3. Agent 编排框架选型

这里的“Agent 框架”本质是：如何实现状态机 + 多步骤 LLM 调用 + 工具调用 + 可观测性。

## 3.1 候选方案

### A) 纯自研状态机编排（推荐起步）

**形式**
- Python `Enum + transition_table + dispatcher`
- 各状态调用独立 service（planning/scoring/personality/report）

**优点**
- 与现有 `STATE_MACHINE.md` 一一对应，控制力最高
- 行为可预测，最利于审计和面试场景稳定性
- 依赖少，调试简单

**缺点**
- 需要自己处理 trace、重试、持久化细节

### B) LangGraph

**优点**
- 天然适合有向图/状态机流程
- 可视化和中断恢复支持较好

**缺点**
- 增加框架学习和抽象成本
- 对“小而精”的 MVP 可能偏重

### C) CrewAI / AutoGen 类多智能体编排

**优点**
- 多角色协作建模方便

**缺点**
- 本项目当前不是多 Agent 协作核心场景
- 可控性与确定性不如单状态机编排

## 3.2 结论

- **Phase 1 推荐**：先用**自研状态机引擎**实现（严格对齐 `STATE_MACHINE.md`）
- **Phase 2 可选**：如果流程继续复杂化，再评估引入 `LangGraph`
- 暂不建议在 MVP 引入多 Agent 框架

---

## 4. 后端与 API 层

## 4.1 FastAPI（推荐）

**原因**
- 与现有方案一致，异步支持好
- Pydantic 做 schema 校验非常合适（尤其是 LLM JSON 输出）
- 便于定义清晰的面试会话 API

**建议的接口分层**

- `POST /sessions`：创建会话，传 JD + 简历 PDF
- `POST /sessions/{id}/start`：触发状态机运行
- `POST /sessions/{id}/answer`：提交候选人回答
- `GET /sessions/{id}`：拉取会话状态
- `GET /sessions/{id}/report`：拉取报告

---

## 5. LLM 接入与抽象

## 5.1 供应商策略

- 当前主模型：`MiniMax M2.7`（与现有配置一致）
- 建议做一层 `LLMProvider` 抽象，避免模型耦死

## 5.2 抽象接口建议

- `plan_interview(profile, jd) -> interview_plan`
- `decide_followup(question, answer, context) -> decision`
- `score_answer(question, answer, rubric) -> score_item`
- `evaluate_experience(experience_trace) -> experience_eval`
- `evaluate_personality(personality_trace, full_trace) -> personality_profile`
- `build_report(session_data) -> report_json`

这样后续换模型只改 provider，不改状态机主干。

---

## 6. 存储与可观测性

## 6.1 Phase 1 存储

- 会话状态：本地 JSON（按 `session_id`）
- 事件日志：`session_events.jsonl`
- 输出报告：`report.json`

## 6.2 Phase 2 存储升级

- 元数据：PostgreSQL
- 长文本与附件：对象存储（本地 S3 兼容或云存储）

## 6.3 可观测性

- 每次状态转移记录：`from_state/event/to_state/reason/retry_count`
- 对 LLM 请求记录 prompt 模板 ID（不要直接记录敏感原文）
- 保留可回放能力（审计与调试核心）

---

## 7. PDF 简历解析技术选型

## 7.1 候选方案

- `PyMuPDF`：速度快，工程稳定，适合首选文本抽取
- `pdfplumber`：对结构化文本提取友好，可做补充
- OCR（如 Tesseract/PaddleOCR）：用于扫描版简历兜底

## 7.2 建议流程（与状态机对齐）

1. 优先文本抽取（PyMuPDF）
2. 提取质量检测（文本长度、字段命中率）
3. 低质量则走 OCR 兜底
4. 统一交给 LLM 结构化成 `candidate_profile_draft`

---

## 8. 语音扩展（对应 SPEC P2；原「Phase 3 预研」表述已对齐）

- 录音：浏览器 `MediaRecorder`
- STT：
  - 云端：Whisper API 类服务（开发快）
  - 本地：Faster-Whisper（隐私更好，成本可控）
- **P2 第一步**：语音 UI 子状态仅前端；转写后经同一 `/answer` 文本路径进状态机（见 `STATE_MACHINE.md` §11.0）

建议先做「文本主链路稳定」，再接语音输入，避免调试面过大。

---

## 9. 推荐落地组合（最终建议）

## 9.1 P1 推荐组合（现在就能开工）

- 前端：`纯 HTML + Vanilla JS`（默认）；可选 `React + Vite + TypeScript`
- 后端：`FastAPI + Pydantic`
- 编排：**自研状态机引擎**（严格按 `STATE_MACHINE.md`）
- LLM：`MiniMax M2.7`（通过 provider 抽象接入）
- 存储：本地 JSON + JSONL 日志
- 简历解析：PyMuPDF 主路径 + OCR 兜底

## 9.2 P2 语音（与 SPEC §7 P2 对齐）

- 浏览器 `MediaRecorder` + STT：**本地 Faster-Whisper**、**Groq/MiniMax 等 HTTP 类**，或 **讯飞语音听写流式 WebAPI**（服务端 WebSocket + HMAC 鉴权，见 [讯飞文档](https://www.xfyun.cn/doc/asr/voicedictation/API.html) 与 SPEC 讯飞小节）；流式听写单路约 60s 上限时，用 **服务端 VAD 切分 + 多段串行** 或 **文件转写 HTTP** 覆盖长回答（见 SPEC「长回答应对策略」）
- 转写文本后走与 P1 相同的 **`/answer` 状态机**；服务端不新增录音类 `State`；可先只做「语音 → 文本框」再优化自动发送与 TTS

## 9.3 P3 与后续架构升级

- 前端：`Next.js + Tailwind`（对应 SPEC P3）
- 存储：PostgreSQL + 对象存储（会话与附件）
- 编排（可选）：引入 LangGraph（仅当流程复杂度显著上升时）

---

## 10. 风险与规避

- **风险：LLM 输出不稳定**
  - 规避：严格 schema 校验 + repair prompt + 重试上限
- **风险：状态机与前端交互不同步**
  - 规避：前端只消费后端状态，不在前端重建业务状态
- **风险：PDF 质量参差**
  - 规避：多策略提取 + 质量评分 + 用户补录
- **风险：人格评估主观性偏高**
  - 规避：要求“每个维度必须给证据片段 + 置信度”

---

## 11. 下一步可执行任务

1. 先落 `state_machine.py` 骨架（状态/事件/转移表）
2. 定义 Pydantic schema（plan/score/personality/report）
3. 打通最小 API（创建会话 -> 提交回答 -> 出报告）
4. 做 5 份样例回放测试（正常/超时/JSON 脏输出/中断/补题）

