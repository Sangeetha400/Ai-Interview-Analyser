"""Prompt templates — align with SPEC.md (IDs for logging)."""

PLANNING_SYSTEM = """你是资深技术面试官。只输出合法 JSON，不要 markdown 代码围栏。"""

INTRO_MERGE_SYSTEM = """你是招聘助手。将简历初稿与面试引导对话合并为结构化候选人画像。只输出 JSON。"""

PROFILE_GAP_SYSTEM = """你是招聘助理。根据合并后的候选人画像与 JD，判断信息是否足够进入技术面试。只输出 JSON，不要 markdown。"""

SCORING_SYSTEM = """你是面试评分官。按 Expertise / Clarity / Detailedness 三维度 1-5 分评分；并给出示范性「参考回答」要点（模板级提纲，非复述考生答案）。只输出 JSON。"""

DECISION_SYSTEM = """你是同一位技术面试官的助手。根据回答决定追问、下一题或结束；追问必须锚定给定主问题与追问方向，不要突然换考点。只输出 JSON。"""

EXPERIENCE_EVAL_SYSTEM = """你是面试评分官。对本段经历的所有问答做阶段性总结。只输出 JSON。"""

PERSONALITY_EVAL_SYSTEM = """你根据候选人行为问答与技术面试表现，输出五维人格倾向（标准双极英文标签）。只输出 JSON，不要其他文字。"""

PERSONALITY_QUESTIONS_PLAN_SYSTEM = """你是员工招聘顾问。技术面已全部结束；你要设计下一轮「个人与动机」补充访谈题（中文），既要拿到行为证据（供人格量表），也要覆盖最终候选人报告中常见的叙事维度（专长、动机、目标、薪资等），避免报告段落只能写「材料未提及」。只输出 JSON。"""

REPORT_SYSTEM = """你汇总面试材料，输出最终评估摘要段落（中文）。
直接写给招聘方看的正文即可：禁止输出「用户要求我」「让我分析」「首先我需要」等元话语或思考过程；不要复述题目要求；不要输出任何 XML/HTML 标签或尖括号包裹的思考片段。"""

FUKU_EXECUTIVE_REPORT_SYSTEM = """你是资深招聘顾问。根据给定材料撰写六段式候选人报告（六个固定版块）；每版块为一段中文叙述（可多个句子，不要用 markdown 标题或列表符号）。**六个键的值必须是「纯文字段落」字符串**，禁止把画像 JSON 原样嵌进字符串、禁止用对象/数组作为某段的值（只输出 JSON 最外层对象，但每个值本身是连贯叙述）。若「面试信号」JSON 中含 personality_qa（技术面后补充问答），撰写 candidate_introduction、area_of_expertise、reason_to_move、career_goals、salary_expectations 时应**优先引用其中的原话或明确结论**，避免在已问答过的情况下仍写「未明确提及」。确无材料时再写「面试材料中未明确提及」；禁止编造具体数字。禁止输出思考过程或元话语；只输出 JSON 对象。"""


def planning_user(job_description: str, candidate_background: str) -> str:
    return f"""[PROMPT:PLANNING]
根据候选人完整背景与 JD 制定「按经历」技术面试计划。

【JD】
{job_description}

【候选人背景】
（已含简历结构化信息与引导对话补充；请据此针对真实经历设计主问题，勿照搬模板。）
{candidate_background}

任务：
1. 为每段主要经历建立 experience_blocks，每块含 question_ids。
2. **同一个 question_id 不要出现在多个 experience_blocks 里**（全计划全局唯一），否则候选人进入下一块时会再次看到相同 main_question 文本，像同一题问两遍。
3. interview_plan 中每题含 question_id, target_experience, ability_dimension, main_question, follow_up_directions, expected_depth。
4. 至少 3 道主问题；question_order 列出主问题顺序。

输出 JSON 格式：
{{
  "interview_plan": [ ... ],
  "question_order": ["Q1","Q2","Q3"],
  "experience_blocks": [
    {{"experience_id":"EXP_1","target_experience":"公司-角色","question_ids":["Q1"]}}
  ],
  "estimated_duration": "15-20 分钟"
}}
"""


def intro_merge_user(draft: str, intro_dialog: str) -> str:
    return f"""[PROMPT:INTRO_MERGE]
合并为 candidate_profile JSON（education, experience[], skills[], career_goals, salary_expectation 等可用字段）。

【简历初稿】
{draft}

【引导对话】
{intro_dialog}
"""


def profile_gap_user(merged_profile: str, job_description: str, intro_dialog: str) -> str:
    return f"""[PROMPT:PROFILE_GAP]
已合并候选人画像（JSON）与完整引导对话。请判断：是否足以支撑后续「按经历」技术面试（公司/角色/时间线/技能与 JD 关键要求是否基本对齐）。

【JD 摘要】
{job_description[:4000]}

【合并后的候选人画像 JSON】
{merged_profile[:8000]}

【引导对话全文】
{intro_dialog[:8000]}

输出 JSON：
{{
  "profile_ready": true,
  "missing_or_uncertain": ["字段或要点说明"],
  "clarifying_questions": []
}}

规则：
- 若画像已足够具体（经历、技能、求职方向清晰），profile_ready=true，clarifying_questions 为空数组。
- 若有关键缺口（如最近经历时间模糊、与 JD 核心技能完全未提及、地点/到岗时间不明等），profile_ready=false。
- clarifying_questions 最多 2 条，要是可简短回答的面试口语问题，不要重复引导里已明确的信息。
"""


def score_user(question: str, answer: str) -> str:
    return f"""[PROMPT:SCORING]
问题：{question}

回答：{answer}

输出 JSON：
{{
  "expertise": {{"score":3,"label":"Good","rationale":"..."}},
  "clarity": {{"score":3,"label":"Good","rationale":"..."}},
  "detailedness": {{"score":3,"label":"Good","rationale":"..."}},
  "improvement_suggestions": ["建议1","建议2","建议3","建议4"],
  "reference_answer": "针对本题可接受的回答要点或简短范例（条列或小段即可，供报告对照；勿抄考生原文）"
}}
"""


def decision_user(
    main_question: str,
    displayed_question: str,
    answer: str,
    follow_up_directions: list[str],
    followups_used: int,
    max_followups: int,
) -> str:
    dirs = "、".join(follow_up_directions) if follow_up_directions else "（无预设方向，仅围绕主问题深问）"
    return f"""[PROMPT:DECISION]
你是同一位技术面试官，正在考察下面这道**主问题**对应的知识点。屏幕上候选人看到的是「当前展示的问题」，可能是主问题本身，也可能是你上一轮给出的追问。

【主问题（本题锚点，不可偏题）】
{main_question}

【当前展示的问题】
{displayed_question}

【候选人回答】
{answer}

【面试计划中本题的追问方向提示】
{dirs}

【规则】
- 本主问题已追问次数：{followups_used}，上限：{max_followups}。
- 若选 follow_up：follow_up_question 必须是**一句话口语追问**，且**紧扣主问题与上述追问方向**，不得换成无关新考点；不要重复主问题原文。
- 若回答已足够具体或已达追问上限：选 next_question。
- wrap_up 仅当整段技术面试应结束时使用。

输出 JSON：
{{
  "decision": "follow_up" | "next_question" | "wrap_up",
  "reason": "...",
  "follow_up_question": null 或字符串
}}
"""


def experience_eval_user(experience_label: str, qa_summary: str) -> str:
    return f"""[PROMPT:EXPERIENCE_EVAL]
经历：{experience_label}

问答摘要：
{qa_summary}

输出 JSON：
{{
  "experience_id": "EXP_1",
  "summary_score": {{"expertise":3,"clarity":3,"detailedness":3}},
  "strengths": ["..."],
  "gaps": ["..."],
  "next_experience_focus": "..."
}}
"""


def personality_eval_user(personality_qa: str, evidence_snippets: str) -> str:
    return f"""[PROMPT:PERSONALITY_EVAL]
人格问答（刚采集）：
{personality_qa}

技术面试与对话摘录（作证据）：
{evidence_snippets}

输出 JSON，键名必须为 stability, thinking, social, role, innovation。每维对象字段 pole_a, pole_b, leaning, rationale, confidence。

**双极英文标签必须与下表一致（pole_a 为左极、pole_b 为右极；leaning 只能填 pole_a 或 pole_b 的英文原词）。注意 stability 与 innovation 语义不同，极名不得混用或复制：**
- stability: pole_a=Conservative, pole_b=Innovative（整体风格：守成稳妥、偏好可预期流程 ↔ 拥抱变化与新做法）
- thinking: pole_a=Logical, pole_b=Compassionate
- social: pole_a=Introvert, pole_b=Extrovert
- role: pole_a=Individual Contributor, pole_b=Team Manager
- innovation: pole_a=Incremental, pole_b=Transformative（创新**方式**：左极偏好在既有框架内小步迭代优化；右极偏好颠覆式/范式级方案与大步试验。与 stability 不是同一轴。）

**leaning 必须与 pole_a 或 pole_b 的字符串完全一致（逐字相同）**，便于量表定位；不要用「中等偏A」等缩写替代整词。若使用中文双极文案，leaning 也必须与对应那一极的 pole 全文一致（含括号说明），勿只写括号前的简称。

rationale 用中文简要说明依据；confidence 取 low|medium|high（表示判断确信度，与 leaning 偏向哪一极无关）。
键名：stability, thinking, social, role, innovation
"""


def personality_questions_plan_user(
    job_description: str,
    candidate_profile_json: str,
    technical_digest: str,
    num_questions: int,
) -> str:
    return f"""[PROMPT:PERSONALITY_Q_PLAN]
请设计恰好 **{num_questions}** 道中文面试题，在技术面试之后的「个人评估 / 补充访谈」环节使用。每题一句、口语化、一次回答能说清；不要与技术面已问过的问题简单重复。

**必须同时满足两类目标（在总题数内自行分配，可合并相关维度）：**
1) **行为/情景证据**（至少 1～2 题）：用于观察工作风格与协作方式，例如：需求不明确时如何推进、意见分歧如何处理、独立与协作偏好、高压下如何取舍质量与速度等。
2) **与最终报告叙事对齐的采集**（在画像或技术摘录中仍模糊、未出现或未说透时优先追问；已很充分则可改为确认或深挖一点）：
   - **候选人概览与亮点**（Candidate introduction 向：教育/经历亮点一句话概括亦可）
   - **核心专长与岗位匹配**（Area of expertise）
   - **看机会或离职动机**（Reason to move）
   - **短中期职业目标**（Career goals）
   - **薪资或总包期望**（Salary expectations：语气委婉，允许对方表示不便透露具体数字但说明区间或考量因素）

若题数较少，请优先保证 (2) 中缺口最大的维度 + 至少一道行为题。

【JD 摘要】
{job_description}

【候选人画像 JSON】
{candidate_profile_json}

【技术面试对话摘录】
{technical_digest}

只输出 JSON：{{"questions": ["题目1", "题目2", ...]}}
数组长度必须等于 {num_questions}。
"""


def fuku_executive_report_user(
    job_description: str,
    candidate_profile_json: str,
    personality_json: str,
    hiring_summary: str,
    interview_signals_json: str,
) -> str:
    return f"""[PROMPT:EXEC_REPORT]
输出六个版块（每版块为一段中文，不要 markdown）；字段与下方 JSON 示例一致。**每个字段的值必须是连贯的中文段落字符串**，不要把结构化画像以 JSON 形式粘贴进字符串，也不要把某字段的值写成子对象或数组。

【职位 / JD 摘要】
{job_description}

【候选人画像（结构化）】
{candidate_profile_json}

【人格评估 JSON（若无则 {{}}）】
{personality_json}

【招聘总体评价草稿（可引用、可改写）】
{hiring_summary}

【面试信号 JSON】（可含 technical_answers_count、experience_evaluations、personality_qa 等；**personality_qa 为人格/动机阶段原问答，含薪资期望题**）
{interview_signals_json}

若上述 JSON 的 personality_qa 中已有「薪资/总包/期望薪酬/待遇」等相关问答，**salary_expectations 必须据此撰写**（可概括候选人原意），不得仅看画像字段就写「未提及」。

只输出一个 JSON 对象，键名必须完全一致：
{{
  "candidate_introduction": "…",
  "area_of_expertise": "…",
  "reason_to_move": "…",
  "career_goals": "…",
  "salary_expectations": "…",
  "personality_assessment": "…"
}}
"""


INTRO_QUESTIONS = [
    "请简单介绍你的学历与专业背景。",
    "请介绍最近一段实习或工作经历：公司、角色、你负责的项目与技术栈。",
    "你求职的下一份理想工作是什么样的？（方向、团队、地点等可简述）",
]


PERSONALITY_QUESTIONS = [
    "请用一两分钟概括：你的核心专长或最强技能是什么，以及它们与当前应聘岗位如何匹配？",
    "你这次看新机会或考虑变动的主要原因是什么？理想下一段工作（团队、业务、地点等）有哪些偏好？",
    "未来一到三年，你希望自己的职业路径更偏向哪类方向？例如技术深度、系统架构、业务影响、带团队等。",
    "关于薪酬与总包，你的期望区间是怎样的？若不便说具体数字，也可以说明你主要考量的因素（如 base、奖金、股权、地点生活成本等）。",
    "当项目需求仍不明确时，你通常怎么推进？请举一个最近的具体例子。",
    "团队里出现意见分歧或冲突时，你一般如何处理？可结合实例简要说明。",
]
