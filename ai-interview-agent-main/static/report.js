(function () {
  const main = document.getElementById("main");
  const meta = document.getElementById("meta");
  const params = new URLSearchParams(location.search);
  const sessionId = params.get("session_id");

  function esc(s) {
    if (s == null) return "";
    const d = document.createElement("div");
    d.textContent = String(s);
    return d.innerHTML;
  }

  /** 从 start 起截取与首个 [ 或 { 配平的 JSON 子串（忽略字符串内的括号）。 */
  function extractBalancedJson(s, start) {
    if (start < 0 || start >= s.length) return null;
    const o = s[start];
    if (o !== "[" && o !== "{") return null;
    const stack = [];
    let inString = false;
    let escaped = false;
    for (let i = start; i < s.length; i++) {
      const c = s[i];
      if (inString) {
        if (escaped) {
          escaped = false;
        } else if (c === "\\") {
          escaped = true;
        } else if (c === '"') {
          inString = false;
        }
        continue;
      }
      if (c === '"') {
        inString = true;
        continue;
      }
      if (c === "[") stack.push("]");
      else if (c === "{") stack.push("}");
      else if (c === "]" || c === "}") {
        if (stack.length === 0) return null;
        const want = stack[stack.length - 1];
        if (c !== want) return null;
        stack.pop();
        if (stack.length === 0) return s.slice(start, i + 1);
      }
    }
    return null;
  }

  function tryOneJson(x) {
    try {
      return JSON.parse(x);
    } catch (e) {
      return null;
    }
  }

  /** 将常见弯引号替换为直引号，提高 LLM 脏 JSON 的 parse 成功率。 */
  function normalizeJsonishQuotes(s) {
    return String(s)
      .replace(/\u201c|\u201d/g, '"')
      .replace(/\u2018|\u2019/g, "'");
  }

  /**
   * 尝试解析整段或从首个 { / [ 起的 JSON 片段（兼容「姓名 + JSON」、] 后有尾巴等脏数据）。
   */
  function tryParseJsonFragment(s) {
    const t0 = String(s).trim();
    if (!t0) return null;
    const candidates = [t0, normalizeJsonishQuotes(t0)];
    for (let ci = 0; ci < candidates.length; ci++) {
      const t = candidates[ci];
      let p = tryOneJson(t);
      if (p !== null) return p;
      const iObj = t.indexOf("{");
      const iArr = t.indexOf("[");
      let start = -1;
      if (iObj >= 0 && iArr >= 0) start = Math.min(iObj, iArr);
      else if (iObj >= 0) start = iObj;
      else if (iArr >= 0) start = iArr;
      if (start < 0) continue;
      const frag = extractBalancedJson(t, start);
      if (frag) {
        p = tryOneJson(frag);
        if (p !== null) return p;
        p = tryOneJson(normalizeJsonishQuotes(frag));
        if (p !== null) return p;
      }
      p = tryOneJson(t.slice(start));
      if (p !== null) return p;
    }
    return null;
  }

  /**
   * 解析六段式字段：返回 { parsed, prefix }；prefix 为 JSON 前的叙述（如姓名）。
   */
  function parseFukuFieldJson(raw) {
    const t0 = String(raw || "").trim();
    if (!t0) return null;
    const tryBlocks = [t0, normalizeJsonishQuotes(t0)];
    for (let bi = 0; bi < tryBlocks.length; bi++) {
      const t = tryBlocks[bi];
      let p = tryOneJson(t);
      if (p !== null) return { parsed: p, prefix: "" };
      const iObj = t.indexOf("{");
      const iArr = t.indexOf("[");
      let start = -1;
      if (iObj >= 0 && iArr >= 0) start = Math.min(iObj, iArr);
      else if (iObj >= 0) start = iObj;
      else if (iArr >= 0) start = iArr;
      if (start < 0) continue;
      const frag = extractBalancedJson(t, start);
      if (frag) {
        p = tryOneJson(frag);
        if (p === null) p = tryOneJson(normalizeJsonishQuotes(frag));
        if (p !== null) {
          return { parsed: p, prefix: t.slice(0, start).trim() };
        }
      }
    }
    return null;
  }

  function humanizeKey(k) {
    return String(k).replace(/_/g, " ").replace(/\s+/g, " ").trim();
  }

  /**
   * 将 JSON 对象/数组渲染为 dl/ul，用于六段式里残留的嵌套结构。
   */
  function renderStructuredValue(v, depth) {
    if (depth > 14) return '<span class="fuku-prim">' + esc(String(v)) + "</span>";
    if (v === null || v === undefined) {
      return '<span class="fuku-null">' + esc("—") + "</span>";
    }
    const t = typeof v;
    if (t === "string") {
      const trimmed = v.trim();
      if (
        (trimmed.charAt(0) === "{" && trimmed.slice(-1) === "}") ||
        (trimmed.charAt(0) === "[" && trimmed.slice(-1) === "]")
      ) {
        const inner = tryParseJsonFragment(trimmed);
        if (inner !== null && inner !== v) return renderStructuredValue(inner, depth + 1);
      }
      return '<span class="fuku-str">' + esc(v) + "</span>";
    }
    if (t === "number" || t === "boolean") {
      return '<span class="fuku-prim">' + esc(String(v)) + "</span>";
    }
    if (Array.isArray(v)) {
      if (v.length === 0) return '<span class="fuku-null">' + esc("—") + "</span>";
      const allObj = v.every(function (x) {
        return x !== null && typeof x === "object" && !Array.isArray(x);
      });
      if (allObj) {
        const blocks = [];
        for (let i = 0; i < v.length; i++) {
          blocks.push(
            '<div class="fuku-sub-block"><span class="fuku-idx" aria-hidden="true">' +
              (i + 1) +
              "</span>" +
              renderStructuredValue(v[i], depth + 1) +
              "</div>"
          );
        }
        return '<div class="fuku-obj-list">' + blocks.join("") + "</div>";
      }
      const lis = [];
      for (let j = 0; j < v.length; j++) {
        lis.push("<li>" + renderStructuredValue(v[j], depth + 1) + "</li>");
      }
      return '<ul class="fuku-ul">' + lis.join("") + "</ul>";
    }
    if (t === "object") {
      const keys = Object.keys(v);
      if (keys.length === 0) return '<span class="fuku-null">' + esc("—") + "</span>";
      const rows = [];
      for (let k = 0; k < keys.length; k++) {
        const key = keys[k];
        const val = v[key];
        rows.push(
          "<dt>" + esc(humanizeKey(key)) + "</dt><dd>" + renderStructuredValue(val, depth + 1) + "</dd>"
        );
      }
      return '<dl class="fuku-dl">' + rows.join("") + "</dl>";
    }
    return esc(String(v));
  }

  /** 六段式正文：优先结构化展示 JSON；姓名等前缀单独成段；否则保留换行。 */
  function renderFukuSectionContent(text) {
    const raw = String(text || "").trim();
    if (!raw) {
      return (
        '<div class="report-body report-body--plain fuku-text">' +
        esc("—") +
        "</div>"
      );
    }
    const got = parseFukuFieldJson(raw);
    if (got === null) {
      return '<div class="report-body report-body--plain fuku-text">' + esc(raw) + "</div>";
    }
    const parsed = got.parsed;
    const prefix = got.prefix;
    let inner = "";
    if (typeof parsed === "object" && parsed !== null) {
      inner =
        '<div class="report-body report-body--structured fuku-struct">' +
        renderStructuredValue(parsed, 0) +
        "</div>";
    } else {
      inner =
        '<div class="report-body report-body--plain fuku-text">' +
        esc(String(parsed)) +
        "</div>";
    }
    if (prefix) {
      return (
        '<div class="fuku-field-wrap">' +
        '<p class="report-body report-body--plain fuku-text fuku-prefix">' +
        esc(prefix) +
        "</p>" +
        inner +
        "</div>"
      );
    }
    return inner;
  }

  function attrEsc(s) {
    if (s == null) return "";
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/"/g, "&quot;")
      .replace(/</g, "&lt;");
  }

  function compactText(raw, maxChars) {
    const s = String(raw || "")
      .replace(/\s+/g, " ")
      .trim();
    if (!s) return "—";
    if (s.length <= maxChars) return s;
    return s.slice(0, maxChars).replace(/[,:;，。；、\s]+$/, "") + " ...";
  }

  let fukuBlockSeq = 0;
  function renderCollapsedFuku(text, rStrings) {
    const full = renderFukuSectionContent(text);
    const preview = compactText(text, 240);
    const blockId = "fuku-block-" + (++fukuBlockSeq);
    return (
      '<div class="fuku-collapsed">' +
      '<div class="fuku-preview">' +
      esc(preview) +
      "</div>" +
      '<button type="button" class="fuku-toggle" data-target="' +
      blockId +
      '" data-open="0">' +
      esc(rStrings.expand) +
      "</button>" +
      '<div id="' +
      blockId +
      '" class="fuku-full" hidden>' +
      full +
      "</div>" +
      "</div>"
    );
  }

  function hasStructuredPersonality(p) {
    if (!p || typeof p !== "object") return false;
    const keys = ["stability", "thinking", "social", "role", "innovation"];
    for (let i = 0; i < keys.length; i++) {
      const d = p[keys[i]];
      if (d && typeof d === "object" && d.pole_a && d.pole_b) return true;
    }
    return false;
  }

  function primaryCnLabel(s) {
    const t = String(s).trim();
    const i = t.indexOf("（");
    return (i >= 0 ? t.slice(0, i) : t).trim();
  }

  /**
   * 将 leaning 映射到量表 0–100（左极≈12，右极≈88）。
   * 兼容：完整 pole 文案、括号前简称、LLM 输出的 pole_a/pole_b、中文「中等偏A/B」等。
   * 注意：confidence 表示判断确信度，与条的位置无关；条在中间通常表示 leaning 未能解析到左右极。
   */
  function personalityLeanPercent(la, lb, lean) {
    const a = String(la).trim();
    const b = String(lb).trim();
    const l = String(lean || "").trim();
    if (!l) return 50;

    const ll = l.toLowerCase().replace(/\s+/g, " ");
    if (ll === "pole_a" || ll === "left" || ll === "a-pole") return 12;
    if (ll === "pole_b" || ll === "right" || ll === "b-pole") return 88;

    const al = a.toLowerCase();
    const bl = b.toLowerCase();
    if (l === a || ll === al) return 12;
    if (l === b || ll === bl) return 88;

    const pa = primaryCnLabel(a).toLowerCase();
    const pb = primaryCnLabel(b).toLowerCase();
    const lcn = primaryCnLabel(l).toLowerCase();
    if (lcn && (lcn === pa || pa === lcn || (pa.length >= 2 && (lcn.startsWith(pa) || pa.startsWith(lcn)))))
      return 12;
    if (lcn && (lcn === pb || pb === lcn || (pb.length >= 2 && (lcn.startsWith(pb) || pb.startsWith(lcn)))))
      return 88;

    if (l.length >= 2 && a.includes(l)) return 12;
    if (l.length >= 2 && b.includes(l)) return 88;

    if (/偏\s*[AaＡ]|偏左|倾向\s*A|更接近\s*A/i.test(l) || /中等偏\s*[AaＡ]|略偏\s*[AaＡ]/i.test(l)) {
      if (/中等/.test(l)) return 34;
      if (/略/.test(l)) return 26;
      return 18;
    }
    if (/偏\s*[BbＢ]|偏右|倾向\s*B|更接近\s*B/i.test(l) || /中等偏\s*[BbＢ]|略偏\s*[BbＢ]/i.test(l)) {
      if (/中等/.test(l)) return 66;
      if (/略/.test(l)) return 74;
      return 82;
    }

    return 50;
  }

  /** 模型对「倾向」判断的确信程度；与滑块在条上的位置无关。 */
  function confidenceLabel(c, m) {
    const x = String(c || "").trim().toLowerCase();
    if (x === "high") return m.confHigh;
    if (x === "medium") return m.confMedium;
    if (x === "low") return m.confLow;
    return esc(String(c || "—"));
  }

  /** 与后端 JSON 键一致；用于区分「同名英文极」的不同维度（如 stability vs innovation）。 */
  const PERS_DIM_META = {
    stability: { title: "稳定性", sub: "Stability", hint: "守成稳妥 ↔ 拥抱变化与新做法", enTitle: "Stability", enHint: "Prefers stable, predictable processes ↔ embraces change and new approaches" },
    thinking: { title: "思维方式", sub: "Thinking", hint: "逻辑分析 ↔ 共情与人本", enTitle: "Thinking", enHint: "Logical analysis ↔ empathy and people orientation" },
    social: { title: "社交能量", sub: "Social", hint: "内向独处 ↔ 外向互动", enTitle: "Social", enHint: "Prefers solitary/deep work ↔ outgoing, interactive" },
    role: { title: "角色取向", sub: "Role", hint: "个人贡献 ↔ 团队管理", enTitle: "Role", enHint: "Individual contribution ↔ team management" },
    innovation: { title: "创新方式", sub: "Innovation style", hint: "渐进迭代 ↔ 颠覆式/范式级创新", enTitle: "Innovation Style", enHint: "Incremental, within existing frameworks ↔ disruptive, paradigm-level" },
  };

  function renderPersonalityBars(p, locale, rStrings) {
    const keys = ["stability", "thinking", "social", "role", "innovation"];
    const isZh = locale !== "en";
    const parts = [
      '<div class="pers-bars">',
      '<section class="pers-legend-region" aria-labelledby="pers-legend-title">',
      '<h4 id="pers-legend-title" class="pers-legend-heading">' + esc(rStrings.persLegendTitle) + "</h4>",
      '<p class="pers-legend">' + rStrings.persLegend + "</p>",
      "</section>",
    ];
    keys.forEach(function (key) {
      const d = p[key];
      if (!d || typeof d !== "object" || !d.pole_a || !d.pole_b) return;
      const meta = PERS_DIM_META[key] || { title: key, sub: "", hint: "" };
      const la = String(d.pole_a).trim();
      const lb = String(d.pole_b).trim();
      const lean = String(d.leaning || "").trim();
      const pct = personalityLeanPercent(la, lb, lean);
      const activeA = pct < 50 ? " pers-active" : "";
      const activeB = pct > 50 ? " pers-active" : "";
      const dimTitle = isZh ? meta.title : (meta.enTitle || meta.title);
      const dimHint = isZh ? meta.hint : (meta.enHint || meta.hint);
      const tipText =
        rStrings.persLeanPos +
        pct +
        rStrings.persLeanPct +
        la +
        rStrings.persLeanRight +
        lb +
        rStrings.persLeanCur +
        (lean || rStrings.persLeanUnlabeled) +
        ")";
      parts.push('<div class="pers-row">');
      parts.push('<div class="pers-dim-title" title="' + attrEsc(dimHint) + '">');
      parts.push(
        '<span class="pers-dim-cn">' +
          esc(dimTitle) +
          '</span> <span class="pers-dim-en">(' +
          esc(meta.sub) +
          ")</span>"
      );
      parts.push("</div>");
      parts.push('<div class="pers-labels-row">');
      parts.push('<span class="pers-pole pers-pole-left' + activeA + '">' + esc(la) + "</span>");
      parts.push('<span class="pers-pole pers-pole-right' + activeB + '">' + esc(lb) + "</span>");
      parts.push("</div>");
      parts.push('<div class="pers-bar-block" role="group" aria-label="Personality Dimension Scale">');
      parts.push('<div class="pers-track">');
      parts.push('<div class="pers-fill" style="width:' + pct + '%"></div>');
      parts.push(
        '<div class="pers-thumb" style="left:' + pct + '%" title="' + attrEsc(tipText) + '"></div>'
      );
      parts.push("</div></div>");
      parts.push('<details class="pers-more"><summary>' + rStrings.persMoreInfo + "</summary>");
      parts.push('<div class="pers-rationale">' + esc(d.rationale || "—") + "</div>");
      parts.push(
        '<div class="pers-conf">' +
          rStrings.persConfidence +
          "<strong>" +
          confidenceLabel(d.confidence, rStrings) +
          "</strong></div>"
      );
      parts.push("</details></div>");
    });
    parts.push("</div>");
    return parts.join("");
  }

  document.getElementById("btnPrint").onclick = () => window.print();

  if (!sessionId) {
    main.innerHTML = '<p class="err">缺少参数：请在地址后加 <code>?session_id=你的会话ID</code></p>';
    return;
  }

  meta.textContent = "会话 ID: " + sessionId;

  const R = {
    zh: {
      title: "AI 面试报告",
      returnLink: "← 返回面试",
      printBtn: "打印 / PDF",
      errNoSession: "缺少参数：请在地址后加 ?session_id=你的会话ID",
      metaSession: "会话 ID: ",
      candidateOverview: "候选人概要",
      overallSummary: "总体评价（面试官摘要）",
      noSummary: "（无摘要）",
      perQuestionEval: "逐题评估",
      questionLabel: "题目 ",
      expertise: "专业度 Expertise",
      clarity: "清晰度 Clarity",
      detailedness: "细节度 Detailedness",
      improvementSuggestions: "改进建议",
      referenceAnswer: "参考回答（模板要点）",
      referenceHint: "由模型生成的示范性要点，非考生原话，仅供对照。",
      experienceSummary: "经历阶段小结",
      expBlockLabel: "经历块",
      strengths: "亮点",
      gaps: "不足",
      nextFocus: "后续关注点：",
      rawJson: "原始 JSON（开发者）",
      cantLoadReport: "无法加载报告：",
      persLegend: "每条量表上方有<strong>维度名称</strong>（避免不同轴却共用了相似的英文单词）。滑块位置表示<strong>更偏向左侧还是右侧</strong>标签；展开 More info 里的<strong>把握度</strong>表示模型对该倾向的确信程度，<strong>不是</strong>把滑块拉到中间或两端。",
      persNotFilled: "—",
      persLeanPos: "倾向位置约 ",
      persLeanPct: "%（左 0%≈",
      persLeanRight: "，右 100%≈",
      persLeanCur: "；当前：",
      persLeanUnlabeled: "未标注）",
      persMoreInfo: "More info",
      persConfidence: "把握度（确信程度，与滑块位置无关）：",
      confHigh: "高",
      confMedium: "中",
      confLow: "低",
      persScaleMissing:
        "五维量表数据缺失（人格评估未完成或模型未返回结构化结果）。以下为报告中的文字摘要。",
      persWrittenSummary: "文字摘要",
      persLegendTitle: "量表说明",
      expand: "展开全文",
      collapse: "收起",
    },
    en: {
      title: "AI Interview Report",
      returnLink: "← Back to Interview",
      printBtn: "Print / PDF",
      errNoSession: "Missing parameter: add ?session_id=your_session_id to the URL",
      metaSession: "Session ID: ",
      candidateOverview: "Candidate Overview",
      overallSummary: "Overall Evaluation (Interviewer Summary)",
      noSummary: "(No summary available)",
      perQuestionEval: "Per-Question Evaluation",
      questionLabel: "Question ",
      expertise: "Expertise",
      clarity: "Clarity",
      detailedness: "Detailedness",
      improvementSuggestions: "Areas for Improvement",
      referenceAnswer: "Model / reference answer",
      referenceHint: "Illustrative outline generated by the model — not the candidate's words; for comparison only.",
      experienceSummary: "Experience Block Summary",
      expBlockLabel: "Experience Block",
      strengths: "Strengths",
      gaps: "Gaps",
      nextFocus: "Follow-up Focus: ",
      rawJson: "Raw JSON (Developer)",
      cantLoadReport: "Cannot load report: ",
      persLegend: "<strong>Dimension name</strong> is above each bar (prevents confusion between axes that share similar English terms). The slider position indicates <strong>which pole the candidate leans toward</strong>; the <strong>confidence</strong> in 'More info' reflects the model's certainty in its judgment, <strong>not</strong> the bar position itself.",
      persNotFilled: "—",
      persLeanPos: "Lean position approx. ",
      persLeanPct: "% (left 0%≈",
      persLeanRight: ", right 100%≈",
      persLeanCur: "; current: ",
      persLeanUnlabeled: "not labeled)",
      persMoreInfo: "More info",
      persConfidence: "Confidence (certainty in the judgment, unrelated to bar position): ",
      confHigh: "High",
      confMedium: "Medium",
      confLow: "Low",
      persScaleMissing:
        "The five-dimension scale is unavailable (personality step incomplete or the model returned no structured profile). Narrative from the report section follows.",
      persWrittenSummary: "Written summary",
      persLegendTitle: "How to read this scale",
      expand: "Expand",
      collapse: "Collapse",
    },
  };

  fetch("/api/sessions/" + encodeURIComponent(sessionId) + "/report")
    .then(function (r) {
      if (!r.ok) return r.text().then((t) => Promise.reject(t || r.status));
      return r.json();
    })
    .then(function (rep) {
      const locale = rep.locale || "zh";
      const rStrings = R[locale] || R.zh;
      const parts = [];

      // Set page language
      document.documentElement.lang = locale === "en" ? "en" : "zh-CN";
      document.title = rStrings.title;
      document.querySelector("h1").textContent = rStrings.title;
      document.querySelector("header a").textContent = rStrings.returnLink;
      document.getElementById("btnPrint").textContent = rStrings.printBtn;
      meta.textContent = rStrings.metaSession + sessionId;

      const fuku = rep.fuku_report_sections || {};
      const fukuBlocks = [
        { key: "candidate_introduction", title: "Candidate Introduction" },
        { key: "area_of_expertise", title: "Area of Expertise" },
        { key: "reason_to_move", title: "Reason to Move" },
        { key: "career_goals", title: "Career Goals" },
        { key: "salary_expectations", title: "Salary Expectations" },
        { key: "personality_assessment", title: "Personality Assessment" },
      ];
      const hasFuku = fukuBlocks.some(function (b) {
        return fuku[b.key] && String(fuku[b.key]).trim();
      });
      if (hasFuku) {
        parts.push('<section class="candidate-report" style="margin-bottom:2rem">');
        parts.push(
          '<h2 class="sec" style="border-left-color:#1a535c">' + rStrings.candidateOverview + "</h2>"
        );
        fukuBlocks.forEach(function (b) {
          const rawFuku = fuku[b.key] ? String(fuku[b.key]).trim() : "";
          const text = rawFuku || rStrings.persNotFilled;
          parts.push('<div class="card" style="margin-bottom:1rem">');
          parts.push('<h3 style="margin:0 0 0.5rem;font-size:0.85rem;text-transform:uppercase;letter-spacing:0.06em;color:#1a535c">' + esc(b.title) + "</h3>");
          if (b.key === "personality_assessment") {
            if (hasStructuredPersonality(rep.personality)) {
              parts.push(renderPersonalityBars(rep.personality, locale, rStrings));
              if (rawFuku) {
                parts.push(
                  '<div class="pers-narrative-wrap" style="margin-top:1rem;padding-top:0.85rem;border-top:1px solid var(--line)">' +
                    '<div style="font-size:0.7rem;font-weight:600;letter-spacing:0.05em;color:var(--muted);margin-bottom:0.45rem">' +
                    esc(rStrings.persWrittenSummary) +
                    "</div>" +
                    renderCollapsedFuku(rawFuku, rStrings) +
                    "</div>"
                );
              }
            } else {
              parts.push('<p class="pers-missing-note">' + esc(rStrings.persScaleMissing) + "</p>");
              parts.push(renderCollapsedFuku(text, rStrings));
            }
          } else {
            parts.push(renderCollapsedFuku(text, rStrings));
          }
          parts.push("</div>");
        });
        parts.push("</section>");
      }

      if (!hasFuku && hasStructuredPersonality(rep.personality)) {
        parts.push('<section class="candidate-report" style="margin-bottom:2rem">');
        parts.push(
          '<h2 class="sec" style="border-left-color:#1a535c">Personality Assessment</h2>'
        );
        parts.push('<div class="card" style="margin-bottom:1rem">');
        parts.push(
          '<h3 style="margin:0 0 0.5rem;font-size:0.85rem;text-transform:uppercase;letter-spacing:0.06em;color:#1a535c">Personality Assessment</h3>'
        );
        parts.push(renderPersonalityBars(rep.personality, locale, rStrings));
        parts.push("</div></section>");
      }

      parts.push('<div class="summary"><h2>' + rStrings.overallSummary + "</h2>");
      parts.push("<div>" + esc(rep.overall_summary || rStrings.noSummary) + "</div></div>");

      const scores = rep.per_answer_scores || [];
      if (scores.length) {
        parts.push('<h2 class="sec">' + rStrings.perQuestionEval + "</h2>");
        scores.forEach(function (row, i) {
          const ex = row.expertise || {};
          const cl = row.clarity || {};
          const de = row.detailedness || {};
          const tips = row.improvement_suggestions || [];
          parts.push('<article class="card">');
          parts.push("<h3>" + rStrings.questionLabel + (i + 1) + (row.question_id ? " · " + esc(row.question_id) : "") + "</h3>");
          parts.push("<p style=\"margin:0 0 1rem;font-size:0.88rem;color:var(--muted);\">" + esc(row.question_text) + "</p>");
          parts.push('<div class="metrics">');
          parts.push(
            '<div class="metric"><div class="name">' + rStrings.expertise + '</div><div class="score">' +
              esc(ex.score) +
              '</div><div class="label">' +
              esc(ex.label) +
              '</div><div class="why">' +
              esc(ex.rationale) +
              "</div></div>"
          );
          parts.push(
            '<div class="metric"><div class="name">' + rStrings.clarity + '</div><div class="score">' +
              esc(cl.score) +
              '</div><div class="label">' +
              esc(cl.label) +
              '</div><div class="why">' +
              esc(cl.rationale) +
              "</div></div>"
          );
          parts.push(
            '<div class="metric"><div class="name">' + rStrings.detailedness + '</div><div class="score">' +
              esc(de.score) +
              '</div><div class="label">' +
              esc(de.label) +
              '</div><div class="why">' +
              esc(de.rationale) +
              "</div></div>"
          );
          parts.push("</div>");
          if (tips.length) {
            parts.push('<div class="tips"><strong>' + rStrings.improvementSuggestions + '</strong><ul>');
            tips.forEach(function (t) {
              parts.push("<li>" + esc(t) + "</li>");
            });
            parts.push("</ul></div>");
          }
          if (row.reference_answer && String(row.reference_answer).trim()) {
            parts.push(
              '<div class="ref-answer" style="margin:1rem 0 0;padding:0.75rem 0.9rem;background:#f5f2ec;border-radius:8px;border-left:3px solid #c45c26">'
            );
            parts.push(
              '<div style="font-size:0.72rem;font-weight:700;letter-spacing:0.04em;color:#57534e">' +
                esc(rStrings.referenceAnswer) +
                "</div>"
            );
            parts.push(
              '<p style="margin:0.45rem 0 0;font-size:0.9rem;line-height:1.55;white-space:pre-wrap;color:#1c1917">' +
                esc(row.reference_answer) +
                "</p>"
            );
            parts.push(
              '<p style="margin:0.45rem 0 0;font-size:0.75rem;color:#78716c">' + esc(rStrings.referenceHint) + "</p>"
            );
            parts.push("</div>");
          }
          parts.push("</article>");
        });
      }

      const exps = rep.experience_evaluations || [];
      if (exps.length) {
        parts.push('<h2 class="sec">' + rStrings.experienceSummary + "</h2>");
        exps.forEach(function (e) {
          parts.push('<div class="card exp-block">');
          parts.push("<h3 style=\"margin:0 0 0.5rem\">" + esc(e.experience_id || rStrings.expBlockLabel) + "</h3>");
          if (e.strengths && e.strengths.length) {
            parts.push("<div><strong>" + rStrings.strengths + "</strong><ul>");
            e.strengths.forEach(function (s) {
              parts.push("<li>" + esc(s) + "</li>");
            });
            parts.push("</ul></div>");
          }
          if (e.gaps && e.gaps.length) {
            parts.push("<div style=\"margin-top:0.65rem\"><strong>" + rStrings.gaps + "</strong><ul>");
            e.gaps.forEach(function (g) {
              parts.push("<li>" + esc(g) + "</li>");
            });
            parts.push("</ul></div>");
          }
          if (e.next_experience_focus) {
            parts.push(
              "<p style=\"margin:0.75rem 0 0;font-size:0.88rem;color:var(--muted)\">" +
                rStrings.nextFocus +
                esc(e.next_experience_focus) +
                "</p>"
            );
          }
          parts.push("</div>");
        });
      }

      parts.push("<details class=\"raw\"><summary>" + rStrings.rawJson + "</summary><pre>");
      parts.push(esc(JSON.stringify(rep, null, 2)));
      parts.push("</pre></details>");

      main.innerHTML = parts.join("");
      main.addEventListener("click", function (ev) {
        const target = ev.target;
        if (!target || !target.classList || !target.classList.contains("fuku-toggle")) return;
        const id = target.getAttribute("data-target");
        if (!id) return;
        const box = document.getElementById(id);
        if (!box) return;
        const open = target.getAttribute("data-open") === "1";
        if (open) {
          box.hidden = true;
          target.setAttribute("data-open", "0");
          target.textContent = rStrings.expand;
        } else {
          box.hidden = false;
          target.setAttribute("data-open", "1");
          target.textContent = rStrings.collapse;
        }
      });
    })
    .catch(function (e) {
      main.innerHTML = '<p class="err">' + R.zh.cantLoadReport + esc(String(e)) + "</p>";
    });
})();
