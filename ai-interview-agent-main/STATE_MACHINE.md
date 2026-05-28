# AI Interview Agent 状态机与转移规则

> 本文档定义 `ai-interview-agent` 的状态机、事件、守卫条件、异常恢复与实现约束。  
> - **Phase 1**：文字面试（已完成 MVP）  
> - **Phase 2**：语音输入扩展（单段录制 → STT → 分析）  
> 目标：保证流程稳定、可恢复、可审计、可扩展。

---

## 1. 设计目标

- **可控**：每一步都在明确状态中执行，避免流程漂移。
- **可恢复**：LLM 超时、JSON 解析失败、用户超时可自动兜底。
- **可审计**：每次转移都有事件和理由日志。
- **可扩展**：后续接语音（STT/TTS）时，尽量不改核心状态机。

---

## 2. 状态定义

### 2.1 主状态（Phase 1）

| 状态 | 含义 | 输出 |
|---|---|---|
| `SESSION_INIT` | 初始化会话，上下文装载，参数校验 | 会话元信息 |
| `RESUME_PDF_PARSE` | 提取 PDF 简历文本并结构化候选人初稿 | `resume_raw_text` + `candidate_profile_draft` |
| `PROFILE_DRAFT_REVIEW` | 检查初稿完整度，决定是否补提取或直接进入引导 | 初稿完整度标记 |
| `PLANNING` | 基于 JD + 初稿画像生成面试计划（问题列表、考察维度、顺序） | `interview_plan` |
| `INTRO_COLLECT` | AI 引导收集背景信息（多轮） | 原始背景对话 |
| `INTRO_MERGE` | 将引导信息与简历初稿合并，补齐和修正画像 | `candidate_profile` |
| `EXPERIENCE_PREP` | 读取 `PLANNING` 已产出的当前经历问题块并初始化游标 | `current_experience_id` + `experience_question_queue` |
| `QUESTION_ASK` | 发出主问题或追问 | 当前题目 |
| `ANSWER_WAIT` | 等待候选人回复 | 回答文本 |
| `ANSWER_EVAL` | 对回答打分并做追问决策 | `score_item` + `decision` |
| `QUESTION_ADVANCE` | 决定追问、下一题或收尾 | 下一个动作 |
| `EXPERIENCE_EVAL` | 当前经历问完后做阶段性综合评估 | `experience_evaluation` |
| `EXPERIENCE_ADVANCE` | 决定进入下一段经历或进入收尾 | 下一个经历动作 |
| `WRAP_CHECK` | 判断是否补题或结束 | `continue` 标记 |
| `PERSONALITY_ASK` | 追加人格相关问题（多轮） | `personality_qa` |
| `PERSONALITY_EVAL` | 基于人格问答和全程回答输出 5 维度人格评估 | `personality_profile` |
| `REPORT_BUILD` | 汇总生成最终报告 | `report.json` |
| `SESSION_DONE` | 正常结束 | 完整报告 |
| `SESSION_ABORTED` | 异常终止/用户中断 | 部分报告 + 终止原因 |

### 2.2 终止状态

- 正常终止：`SESSION_DONE`
- 异常终止：`SESSION_ABORTED`

---

## 3. 事件定义（Event）

| 事件 | 触发来源 | 说明 |
|---|---|---|
| `EV_SESSION_START` | API | 用户发起面试 |
| `EV_RESUME_PARSED` | 解析器/LLM | 简历文本提取并结构化成功 |
| `EV_RESUME_PARSE_FAILED` | 解析器 | PDF 无法提取或结构化失败 |
| `EV_PROFILE_DRAFT_READY` | 规则判断 | 初稿可用，可进入规划/引导 |
| `EV_PLAN_READY` | LLM | 规划结果可用 |
| `EV_PROFILE_COMPLETE` | 规则判断 | 背景信息满足最低字段 |
| `EV_EXPERIENCE_READY` | 规则判断 | 当前经历上下文加载完成 |
| `EV_ANSWER_RECEIVED` | 用户输入 | 收到候选人回答 |
| `EV_EVAL_READY` | LLM | 评分+决策结果可用 |
| `EV_EXPERIENCE_EVAL_READY` | LLM | 当前经历综合评估完成 |
| `EV_DECISION_FOLLOWUP` | 解析决策 | 决定追问 |
| `EV_DECISION_NEXT` | 解析决策 | 进入下一主问题 |
| `EV_DECISION_WRAP` | 解析决策 | 进入收尾判断 |
| `EV_EXPERIENCE_DONE` | 规则判断 | 当前经历的问题全部结束 |
| `EV_NEXT_EXPERIENCE` | 规则判断 | 进入下一段经历 |
| `EV_NO_MORE_EXPERIENCE` | 规则判断 | 所有经历已完成 |
| `EV_PERSONALITY_REQUIRED` | 配置/规则判断 | 需要执行人格评估 |
| `EV_PERSONALITY_SKIPPED` | 配置/规则判断 | 跳过人格评估 |
| `EV_PERSONALITY_ANSWERS_DONE` | 规则判断 | 人格问题采集完成 |
| `EV_PERSONALITY_EVAL_READY` | LLM | 人格评估结果可用 |
| `EV_TIMEOUT` | 定时器 | 等待超时 |
| `EV_RETRY_EXCEEDED` | 重试器 | 状态内重试耗尽 |
| `EV_USER_ABORT` | API | 用户主动结束 |
| `EV_REPORT_READY` | 系统 | 报告生成完成 |

---

## 4. 核心上下文模型（InterviewContext）

```json
{
  "session_id": "uuid",
  "job_description": "string",
  "resume_pdf_path": "string",
  "resume_raw_text": "string",
  "candidate_profile_draft": {},
  "candidate_profile": {},
  "profile_field_sources": {
    "education": "resume | intro | merged",
    "experience": "resume | intro | merged",
    "skills": "resume | intro | merged",
    "career_goals": "resume | intro | merged"
  },
  "profile_missing_fields": [],
  "profile_conflicts": [],
  "interview_plan": {
    "question_order": ["Q1", "Q2"],
    "questions": [],
    "experience_blocks": [
      {
        "experience_id": "EXP_1",
        "target_experience": "company-role-period",
        "question_ids": ["Q1", "Q2"]
      }
    ]
  },
  "current_experience_id": "EXP_1",
  "experience_index": 0,
  "experience_question_queue": ["Q1", "Q2"],
  "experience_evaluations": [],
  "personality_question_queue": [],
  "personality_answers": [],
  "personality_profile": {},
  "current_question_id": "Q1",
  "current_turn_index": 0,
  "follow_up_count_for_question": 0,
  "total_questions_asked": 0,
  "scores": [],
  "decision_log": [],
  "retry_counters": {
    "resume_parse": 0,
    "planning": 0,
    "eval": 0,
    "report": 0
  },
  "flags": {
    "user_abort": false,
    "max_questions_reached": false
  }
}
```

---

## 5. 守卫条件（Guards）

| 规则 | 默认值 | 说明 |
|---|---|---|
| `min_main_questions` | 3 | 主问题最少数量 |
| `max_total_questions` | 12 | 包含追问在内的总题数上限 |
| `max_followups_per_question` | 1 | 每道主问题最多追问数 |
| `max_questions_per_experience` | 4 | 单段经历可提问上限（主问+追问） |
| `personality_questions_count` | 6 | 人格+报告向补充访谈题量（行为题 + 动机/专长/目标/薪资等，可按需调小） |
| `answer_timeout_sec` | 120 | 等待候选人回答超时 |
| `llm_timeout_sec` | 45 | 单次 LLM 调用超时 |
| `max_retry_per_state` | 2 | 单状态自动重试上限 |
| `resume_parse_timeout_sec` | 60 | PDF 解析超时 |
| `max_profile_conflicts` | 5 | 可接受字段冲突上限（超出需澄清） |
| `personality_questions_count` | 6 | 人格评估问题数量 |
| `personality_dynamic_questions` | true | true：LLM 根据 JD + 画像生成人格题；false：使用 prompts 内静态列表 |
| `dynamic_follow_up_decision` | false | true：LLM 自主判断追问/下一题/收尾；false：严格按规划队列逐题问 |
| `llm_max_tokens_personality_plan` | 2048 | 人格问题规划的 max_tokens |
| `transcribe_auto_submit` | false | true：转写完成后自动提交；false：需用户确认 |
| `tts_enabled` | true | true：显示 🔊 TTS 按钮 |

---

## 6. 状态转移规则（主流程）

## 6.1 启动与简历初稿

1. `SESSION_INIT --EV_SESSION_START--> RESUME_PDF_PARSE`  
   条件：输入合法（JD 存在，简历文件可访问）。

2. `RESUME_PDF_PARSE --EV_RESUME_PARSED--> PROFILE_DRAFT_REVIEW`  
   条件：成功提取文本并结构化初稿。

3. `RESUME_PDF_PARSE --EV_RESUME_PARSE_FAILED--> RESUME_PDF_PARSE`  
   动作：切换提取策略重试（OCR/版面修复/简化提取）。

4. `RESUME_PDF_PARSE --EV_RETRY_EXCEEDED--> SESSION_ABORTED`  
   条件：简历解析重试超过上限。

5. `PROFILE_DRAFT_REVIEW --EV_PROFILE_DRAFT_READY--> PLANNING`  
   条件：初稿最小字段可用（education 或 experience 至少一项存在）。

## 6.2 规划与引导采集

6. `PLANNING --EV_PLAN_READY--> INTRO_COLLECT`  
   条件：产出合规（问题数 >= `min_main_questions`），且已包含 `experience_blocks`（每段经历对应问题集）。

7. `PLANNING --EV_RETRY_EXCEEDED--> SESSION_ABORTED`  
   条件：规划重试超过上限。

## 6.3 背景采集与画像增量合并

8. `INTRO_COLLECT --EV_PROFILE_COMPLETE--> INTRO_MERGE`  
   条件：引导阶段采集到新增信息或修正信息。

9. `INTRO_COLLECT --EV_TIMEOUT--> SESSION_ABORTED`  
   条件：连续超时并提醒后仍无输入。

10. `INTRO_MERGE --(合并成功)--> EXPERIENCE_PREP`

11. `INTRO_MERGE --(关键字段缺失或冲突过多)--> INTRO_COLLECT`  
    动作：追加定向澄清问题（1-2 轮）。

## 6.4 按经历的多轮问答主循环

12. `EXPERIENCE_PREP --EV_EXPERIENCE_READY--> QUESTION_ASK`  
   条件：当前经历对应的问题队列已加载（来自 `PLANNING` 的 experience block）。

13. `QUESTION_ASK --> ANSWER_WAIT`  
   动作：输出当前问题（主问题或追问）。

14. `ANSWER_WAIT --EV_ANSWER_RECEIVED--> ANSWER_EVAL`

15. `ANSWER_WAIT --EV_TIMEOUT--> SESSION_ABORTED`  
    条件：超时且提醒后无响应。

16. `ANSWER_EVAL --EV_EVAL_READY--> QUESTION_ADVANCE`  
    条件：评分 JSON + 决策 JSON 校验通过。

17. `ANSWER_EVAL --(JSON 校验失败)--> ANSWER_EVAL`  
    动作：结构化修复重试。

18. `ANSWER_EVAL --EV_RETRY_EXCEEDED--> SESSION_ABORTED`

19. `QUESTION_ADVANCE --EV_DECISION_FOLLOWUP--> QUESTION_ASK`  
    条件：`follow_up_count_for_question < max_followups_per_question`。

20. `QUESTION_ADVANCE --EV_DECISION_NEXT--> QUESTION_ASK`  
    动作：切换到当前经历中的下一主问题。

21. `QUESTION_ADVANCE --EV_EXPERIENCE_DONE--> EXPERIENCE_EVAL`  
    条件：当前经历的问题全部完成。

22. `QUESTION_ADVANCE --EV_DECISION_WRAP--> WRAP_CHECK`  
    条件：全局题量上限触发或提前结束策略触发。

23. `EXPERIENCE_EVAL --EV_EXPERIENCE_EVAL_READY--> EXPERIENCE_ADVANCE`  
    动作：对该段经历输出阶段性评估（基于 `SPEC.md` 第 3 节评分体系）。

24. `EXPERIENCE_ADVANCE --EV_NEXT_EXPERIENCE--> EXPERIENCE_PREP`  
    条件：仍有未完成经历块。

25. `EXPERIENCE_ADVANCE --EV_NO_MORE_EXPERIENCE--> WRAP_CHECK`  
    条件：所有经历块均完成。

## 6.5 收尾

26. `WRAP_CHECK --(continue=true 且未达上限)--> QUESTION_ASK`  
    动作：追加补题（最多 1-2 题）。

27. `WRAP_CHECK --EV_PERSONALITY_REQUIRED--> PERSONALITY_ASK`  
    条件：技术面（含补题）已结束，且开启人格评估。

28. `WRAP_CHECK --EV_PERSONALITY_SKIPPED--> REPORT_BUILD`  
    条件：技术面结束且关闭人格评估。

29. `PERSONALITY_ASK --EV_PERSONALITY_ANSWERS_DONE--> PERSONALITY_EVAL`

30. `PERSONALITY_EVAL --EV_PERSONALITY_EVAL_READY--> REPORT_BUILD`

31. `REPORT_BUILD --EV_REPORT_READY--> SESSION_DONE`

32. `REPORT_BUILD --EV_RETRY_EXCEEDED--> SESSION_ABORTED`

33. `ANY_STATE --EV_USER_ABORT--> SESSION_ABORTED`

---

## 7. 决策规则（QUESTION_ADVANCE + EXPERIENCE_EVAL）

`ANSWER_EVAL` 输出统一决策：

```json
{
  "decision": "follow_up | next_question | wrap_up",
  "reason": "string",
  "follow_up_question": "string | null"
}
```

决策优先级建议：

1. 若回答明显跑题、空洞、无实例 -> `follow_up`
2. 若当前题追问已达上限 -> 强制 `next_question`
3. 若当前经历问题已完成 -> 触发 `EV_EXPERIENCE_DONE` 进入 `EXPERIENCE_EVAL`
4. 若总题数达到上限 -> 强制 `wrap_up`

### 7.1 经历级评估（每段经历结束后）

- 在 `EXPERIENCE_EVAL` 状态对该经历的所有回答做一次综合评估。
- 评估标准沿用 `SPEC.md` 第 3 节：`Expertise / Clarity / Detailedness`（1-5 分）。
- 输出建议结构：

```json
{
  "experience_id": "EXP_1",
  "summary_score": {
    "expertise": 3,
    "clarity": 2,
    "detailedness": 3
  },
  "strengths": ["..."],
  "gaps": ["..."],
  "next_experience_focus": "..."
}
```

### 7.2 人格评估执行规则（PERSONALITY_ASK / PERSONALITY_EVAL）

- `PERSONALITY_ASK` 固定在技术面完全结束后执行（含补题结束后），采集 3-4 个针对行为风格的问题。
- `PERSONALITY_EVAL` 结合人格问题回答 + 全程回答证据，输出 `SPEC.md` 第 6 节 5 维度滑动条结果。
- 人格评估不替代技术评分，只作为补充信号。
- `WRAP_CHECK` 执行优先级：先判断是否补题；仅当不再补题时，才进入人格评估或直接出报告。

---

## 8. 异常恢复策略（必须实现）

### 8.1 LLM 调用失败

- 第 1 次失败：同参数重试
- 第 2 次失败：使用简化 prompt（减少上下文）
- 仍失败：抛 `EV_RETRY_EXCEEDED` -> `SESSION_ABORTED`

### 8.2 非法 JSON 输出

- 使用 `repair prompt` 要求仅返回 JSON
- 使用 schema 校验（Pydantic）
- 连续失败达到上限则终止

### 8.3 用户超时或离开

- 超时提醒 1 次（友好提示）
- 再次超时：`SESSION_ABORTED`
- 生成部分报告（已问题目 + 已评分内容）

### 8.4 上下文过长

- 对历史轮次做摘要压缩（保留每题：问题、回答摘要、评分、决策）
- 禁止丢弃评分结果与决策日志

### 8.5 PDF 简历提取失败

- 先走文本层提取（可选库：PyMuPDF / pdfplumber）
- 若文本稀疏或乱码，切 OCR 路径（可选：PaddleOCR / Tesseract）
- 提取后做字段校验（教育、经历、技能至少命中 1 项）
- 连续失败达到上限则终止，提示用户上传可读版简历

---

## 9. 日志与审计

每次转移记录一条：

```json
{
  "ts": "2026-03-28T12:34:56Z",
  "session_id": "uuid",
  "from_state": "ANSWER_EVAL",
  "event": "EV_EVAL_READY",
  "to_state": "QUESTION_ADVANCE",
  "reason": "schema validation passed",
  "meta": {
    "question_id": "Q2",
    "retry_count": 1
  }
}
```

建议输出两份日志：

- `session_events.jsonl`：状态转移事件流
- `report.json`：最终报告（含评分与建议）

---

## 10. 实现建议（FastAPI）

- 用 `Enum` 定义状态和事件，避免字符串硬编码。
- 用 `transition_table[(state, event)] = next_state` 管理转移。
- 每个状态只做一件事（获取输入、调用 LLM、校验、落盘）。
- 将“业务逻辑”和“状态机引擎”解耦：
  - 状态机层：负责合法转移
  - 业务层：负责 prompt、评分、报告构建

---

## 11. Phase 2 语音扩展（已实现）

> 目标：不改变核心状态机，通过扩展输入层支持语音输入。

### 11.0 实现总结

| 功能 | 实现方式 |
|------|----------|
| 实时听写 | 录音开始 2s 后每 5s 上传累积完整 webm 块，输入框实时显示转写结果 |
| 停止后补发 | 停止录音时若有未转写分块，立即补发最终段 |
| TTS 朗读 | `window.speechSynthesis`（浏览器原生），`zh-CN`，🔊 按钮触发 |
| STT 提供者 | `STT_BACKEND` 路由：`sensevoice_http`（默认）/ `xfyun` / `local_whisper` |
| SenseVoice | `SenseVoice/` 目录纳入主仓库，`uvicorn SenseVoice.api:app` 启动 |
| 架构原则 | 客户端音频子状态不进服务端 State；转写结果以文本走 `POST /answer` |

### 11.1 分层原则

**语音相关子状态与事件仅存在于前端（浏览器 UI 状态机）**；**服务端会话 `State` 枚举不新增** `AUDIO_*` / `STT_*` 等值。服务端在候选人作答阶段始终保持与 P1 相同的「等待本题答案」语义（具体状态名以当前实现为准，如技术面下的等待用户输入）。

**推荐闭环：**

1. 服务端已下发当前题，处于「等待答案」。
2. 前端在本地经历：`AUDIO_READY` → 录音 → 上传 → 等 STT（见下表）。
3. `POST /api/audio/upload` 仅返回转写结果（如 `text` / 可选 `confidence`），**不推进**服务端状态机。
4. 前端将转写填入文本框由用户确认，或校验后直接 **`POST /api/sessions/.../answer`（与 P1 相同）**，服务端收到**文本**后按原转移进入评分等后续状态。

若未来需要多端同步、断线续录或审计音频轨迹，再考虑把部分字段写入 `session.json` 或引入独立附件存储；**不作为 P2 第一步必选项**。

### 11.1 客户端语音子状态（不进服务端 State 枚举）

下列状态名用于前端实现与文档对齐，**不**加入后端 `State` / `session.json` 的持久化状态字段（除非后续单独开「P2.x 持久化」需求）。

| 状态 | 含义 | 输出 |
|---|---|---|
| `AUDIO_READY` | 录音就绪，等待候选人开始 | UI 显示 🎤 按钮 |
| `AUDIO_RECORDING` | 正在录音（MediaRecorder 运行中）| 实时录音 blob |
| `AUDIO_UPLOADING` | 音频文件上传到后端 | 上传进度 % |
| `STT_TRANSCRIBE` | 等待后端 STT 返回（HTTP 在途）| 转写文本 + 置信度 |
| `TTS_SPEAKING` | TTS 播报题目（可选 Phase 2.2）| 播放状态 |

### 11.2 前端音频状态模型（可选）

P2 第一步可在**组件 state / 内存**中维护；可选同步到 `sessionStorage` 防刷新丢失。**不**要求扩展服务端 `InterviewContext` 字段。

```json
{
  "audio_mode": "text | voice",
  "current_audio_blob": "Blob | null",
  "current_transcript": "string | null",
  "audio_upload_progress": 0-100,
  "stt_model": "faster-whisper-medium | whisper-large",
  "vad_enabled": false
}
```

### 11.3 输入层抽象

用于描述「候选人最终提交的答案」在**产品语义**上的来源；**HTTP 层**仍只对服务端暴露 `POST /answer` 的纯文本 body（与 P1 一致）。`kind=audio` 表示该文本由 STT 得到，可在前端埋点或未来扩展审计字段时使用。

```python
class AnswerInput(TypedDict):
    """答案输入统一抽象（非服务端会话字段必选项）"""
    kind: Literal["text", "audio"]
    text: str  # 实际 POST /answer 时发送的正文
    source: Literal["direct", "stt"]
    confidence: float  # STT 置信度（纯打字提交时为 1.0；亦可省略由前端默认）
```

### 11.4 音频增强的状态转移

#### 11.4.1 服务端路径（与 P1 相同）

服务端只认**文本作答**；收到 `POST .../answer` 的 body 文本后，从「等待答案」按原规则进入评分 / 下一题等。**不因录音或 STT 增加新状态或新事件枚举**（无需 `EV_TEXT_RECEIVED` 改名，沿用现有 answer 接口即可）。

```
（示意）等待本题答案 --提交文本（/answer）--> 后续业务状态（评分 / 下一题 / …）
```

#### 11.4.2 客户端路径（语音 → 再提交文本）

以下转移全部发生在**浏览器**；完成后由前端调用与 P1 相同的 **`/answer`**，服务端行为与纯打字一致。

```
文本路径（客户端）：
  用户在文本框输入 --点击发送--> POST /answer（文本）

语音路径（客户端）：
  （服务端已在「等待答案」）本地：AUDIO_READY
  AUDIO_READY --开始录音--> AUDIO_RECORDING
  AUDIO_RECORDING --停止录音--> AUDIO_UPLOADING
  AUDIO_UPLOADING --上传成功--> STT_TRANSCRIBE（等待 HTTP 响应）
  AUDIO_UPLOADING --上传失败--> AUDIO_READY（重试，最多 3 次）
  STT_TRANSCRIBE --转写成功--> 填入文本框或直接进入发送确认 --> POST /answer（文本）
  STT_TRANSCRIBE --转写失败--> AUDIO_READY 或切回纯打字（不调用 /answer）
```

#### 11.4.3 客户端事件（非服务端 Event 枚举）

| 事件（前端） | 触发来源 | 说明 |
|---|---|---|
| `EV_START_RECORDING` | UI 录音按钮 | 候选人开始录音 |
| `EV_STOP_RECORDING` | UI 停止按钮 | 候选人停止录音 |
| `EV_UPLOAD_SUCCESS` | `/api/audio/upload` 2xx | 音频上传成功 |
| `EV_UPLOAD_FAILED` | 网络 / 4xx5xx | 音频上传失败 |
| `EV_TRANSCRIPT_READY` | 响应体含有效 `text` | 转写完成 |
| `EV_TRANSCRIPT_FAILED` | STT 错误 / 空文本 | 转写失败 |
| `EV_FALLBACK_TO_TEXT` | 候选人/系统 | 切换到文字输入，本地回到「仅文本」UI |

#### 11.4.4 录音异常处理（客户端）

```
AUDIO_RECORDING --超时(>60s)--> AUDIO_READY
  动作：提示「录音过长」，停止录音并允许重新录制

AUDIO_RECORDING --用户取消--> 本地回到 AUDIO_READY 或纯文本 UI
  动作：丢弃当前 blob，服务端仍为「等待答案」

STT 多次失败（如 3 次重试）
  动作：提示切换文字输入或重录；服务端仍为「等待答案」，直至收到 /answer
```

### 11.5 音频输入层架构

```
前端（HTML/JS）
  ├── MediaRecorder API
  │     - mimeType: 'audio/webm;codecs=opus'
  │     - ondataavailable: 收集 audio chunks
  │     - onstop: 组装 Blob → POST /api/audio/upload
  ├── 前端 UI 状态（不进服务端 State）
  │     - AUDIO_READY / AUDIO_RECORDING / AUDIO_UPLOADING / STT_TRANSCRIBE
  └── UI 反馈
        - 🎤 开始按钮 / ⏹ 停止按钮
        - 录音时长实时显示
        - 上传进度条

后端（FastAPI）
  ├── POST /api/audio/upload
  │     - 接收 multipart/form-data（`audio` 必填；`session_id` 推荐，见 SPEC）
  │     - 保存临时 .webm 文件
  │     - 调用 audio_to_text()
  │     - 返回 { text, confidence }
  └── audio_to_text()
        - Faster-Whisper 本地推理；或讯飞等云端 STT
        - **长音频**：见 SPEC「长回答应对策略」— VAD 自适应切分后多段串行转写再拼接，或整段 HTTP 文件转写
        - 可选：VAD 预处理（silero-vad）
        - 返回转写文本 + 置信度
```

### 11.6 VAD 预处理（可选）

使用 Silero-VAD 检测语音边界：
- 去除开头/结尾静音片段
- 只送有语音的片段到 STT，降低幻觉错误
- 提升转写准确率 ~10-15%

### 11.7 文字输入保留（Fallback）

- 任意语音异常阶段，候选人都可切换为文字输入
- **服务端会话状态不变**（仍为等待本题答案），仅前端 UI 切回文本框
- `EV_FALLBACK_TO_TEXT`：本地结束录音相关 UI，不额外调用服务端

### 11.8 Phase 2 核心原则

> **服务端状态机与评分逻辑与 P1 一致；语音只扩展前端输入与 `POST /api/audio/upload` 工具接口。**

- 服务端 `State` / 转移表**不**为录音、上传、STT 增加新状态
- 客户端在「服务端已处于等待答案」的前提下，插入 `AUDIO_READY → … → STT_TRANSCRIBE` 子流
- 转写结果最终以**文本**走 `POST .../answer`；STT 失败则回退文字或重录，**不卡死**服务端流程

---

## 12. 最小验收清单（MVP）

- 能完整跑通：`SESSION_INIT -> SESSION_DONE`
- 能从 PDF 简历生成 `candidate_profile_draft`
- 引导过程中新增信息能合并进最终画像（含来源标记）
- 每段经历问答结束后都能生成一次经历级 evaluate
- 开启人格评估时，能完整跑通：`WRAP_CHECK -> PERSONALITY_ASK -> PERSONALITY_EVAL -> REPORT_BUILD`
- 任意状态收到 `EV_USER_ABORT` 都能安全退出
- LLM 随机返回脏 JSON 时能修复或安全中止
- 超时场景能生成部分报告，不丢已评分内容
- 事件日志可回放（按时间还原会话流程）

---

## 13. 画像合并规则（简历初稿 + 引导增量）

### 13.1 字段级合并策略

- **单值字段**（如 `education.highest_degree`, `career_goals`）：
  - 引导信息更近实时，默认优先于简历旧信息。
- **列表字段**（如 `skills`, `projects`）：
  - 去重合并，保留来源标签（`resume` / `intro`）。
- **时间线字段**（如 `experience[]`）：
  - 以公司 + 角色 + 时间段做主键归并；冲突进入 `profile_conflicts`。

### 13.2 冲突处理

- 低风险冲突（措辞不同但语义一致）：自动合并。
- 中高风险冲突（公司/时间/职位明显不一致）：进入澄清队列，在 `INTRO_COLLECT` 追加 1 条确认问题。
- 冲突数量超过 `max_profile_conflicts`：暂停进入题目环节，优先完成澄清。

### 13.3 建议新增字段（最终画像）

```json
{
  "candidate_profile": {
    "education": {},
    "experience": [],
    "skills": [],
    "career_goals": ""
  },
  "profile_meta": {
    "draft_from_resume": true,
    "last_merged_at": "ISO8601",
    "new_fields_from_intro": ["salary_expectation", "preferred_team_type"],
    "conflict_count": 1
  }
}
```

---

## 附：状态图（文本版）

```text
SESSION_INIT
  -> RESUME_PDF_PARSE
  -> PROFILE_DRAFT_REVIEW
  -> PLANNING
  -> INTRO_COLLECT
  -> INTRO_MERGE
  -> EXPERIENCE_PREP
      -> QUESTION_ASK
      -> ANSWER_WAIT
      -> ANSWER_EVAL
      -> QUESTION_ADVANCE
          -> QUESTION_ASK (follow-up / next-in-experience)
          -> EXPERIENCE_EVAL (当前经历完成)
              -> EXPERIENCE_ADVANCE
                  -> EXPERIENCE_PREP (next experience)
                  -> WRAP_CHECK (no more experience)
                      -> QUESTION_ASK (补题，优先)
                      -> PERSONALITY_ASK (技术题全部结束后，optional)
                          -> PERSONALITY_EVAL
                              -> REPORT_BUILD
                      -> REPORT_BUILD (skip personality)
                          -> SESSION_DONE

ANY_STATE --user_abort / fatal_error--> SESSION_ABORTED
```
