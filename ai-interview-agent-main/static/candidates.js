(() => {
  const $ = (id) => document.getElementById(id);
  const listEl = $("candidateList");
  const kpisEl = $("dashboardKpis");
  const profileEl = $("dashboardProfile");
  const reviewEl = $("dashboardReview");
  const timelineEl = $("dashboardTimeline");
  const coachEl = $("coachOutput");
  const searchEl = $("search");
  const contextLevelEl = $("contextLevel");
  const btnRefresh = $("btnRefresh");
  const btnRebuildLibraryProfile = $("btnRebuildLibraryProfile");
  const btnCoachResume = $("btnCoachResume");

  let selectedCandidateId = null;
  const chartInstances = {};

  async function api(path, opts) {
    const r = await fetch(path, opts);
    if (!r.ok) {
      const t = await r.text();
      throw new Error(r.status + " " + t);
    }
    return r.json();
  }

  function avgText(avgScores) {
    if (!avgScores) return "-";
    return "E " + (avgScores.expertise || 0) + " / C " + (avgScores.clarity || 0) + " / D " + (avgScores.detailedness || 0);
  }

  function avgFromTimeline(rows) {
    if (!Array.isArray(rows) || !rows.length) return { expertise: 0, clarity: 0, detailedness: 0 };
    const valid = rows.filter((r) => r && r.report_ready);
    if (!valid.length) return { expertise: 0, clarity: 0, detailedness: 0 };
    let se = 0, sc = 0, sd = 0;
    valid.forEach((r) => {
      const a = r.avg_scores || {};
      se += Number(a.expertise || 0);
      sc += Number(a.clarity || 0);
      sd += Number(a.detailedness || 0);
    });
    return {
      expertise: +(se / valid.length).toFixed(3),
      clarity: +(sc / valid.length).toFixed(3),
      detailedness: +(sd / valid.length).toFixed(3),
    };
  }

  function toLi(arr, mapFn) {
    if (!Array.isArray(arr) || !arr.length) return "<li>-</li>";
    return arr.map(mapFn).map((x) => "<li>" + x + "</li>").join("");
  }

  function clearCharts() {
    Object.keys(chartInstances).forEach((k) => {
      try {
        chartInstances[k].destroy();
      } catch (_) {}
      delete chartInstances[k];
    });
  }

  function renderChart(canvasId, config) {
    const canvas = $(canvasId);
    if (!canvas || typeof Chart === "undefined") return;
    if (chartInstances[canvasId]) {
      chartInstances[canvasId].destroy();
      delete chartInstances[canvasId];
    }
    chartInstances[canvasId] = new Chart(canvas.getContext("2d"), config);
  }

  function tokenize(text) {
    const s = String(text || "").toLowerCase();
    const latin = s.split(/[^a-z0-9_]+/).filter((x) => x.length >= 2);
    const zh = s.match(/[\u4e00-\u9fff]{2,}/g) || [];
    return Array.from(new Set([...latin, ...zh]));
  }

  function profileOverviewHtml(profile) {
    if (!profile || typeof profile !== "object" || !Object.keys(profile).length) {
      return '<div class="hint">暂无可复用画像（完成报告后会自动更新）。</div>';
    }
    const summary = String(profile.summary || "").trim();
    const preferredField = String(
      profile.target_direction || (((profile.career_goals || {}).preferred_field) || "")
    ).trim();
    const domains = Array.isArray(profile.core_technologies)
      ? profile.core_technologies.slice(0, 10)
      : (Array.isArray(((profile.skills || {}).technical_domains)) ? ((profile.skills || {}).technical_domains).slice(0, 10) : []);
    let experiencePoints = Array.isArray(profile.experience_points) ? profile.experience_points.slice(0, 8) : [];
    if (!experiencePoints.length && Array.isArray(profile.experience)) {
      experiencePoints = profile.experience.slice(0, 8).map((x) => ({
        experience_name: [x.company, x.title].filter(Boolean).join(" · ") || "经验",
        description: Array.isArray(x.highlights) ? String(x.highlights[0] || "") : "",
      }));
    }
    let html = "";
    if (summary) html += '<div class="hint">' + summary + "</div>";
    if (preferredField) html += '<div class="hint" style="margin-top:0.2rem">目标方向：' + preferredField + "</div>";
    if (domains.length) html += '<div class="hint" style="margin-top:0.2rem">核心技术：' + domains.join(" / ") + "</div>";
    if (experiencePoints.length) {
      html += '<div class="panel-title" style="margin-top:0.5rem">经验点展开</div>';
      html += '<ul class="mini-list">' + experiencePoints.map((x) => (
        "<li><strong>" + (x.experience_name || "经验") + "：</strong>" + (x.description || "-") + "</li>"
      )).join("") + "</ul>";
    }
    if (!html) html = '<div class="hint">' + JSON.stringify(profile).slice(0, 700) + "</div>";
    return html;
  }

  function renderKpis(data) {
    const kpis = [
      { label: "Sessions", value: String(data.sessionsCount || 0) },
      { label: "Last Update", value: String(data.profileUpdatedAt || "-") },
      { label: "Trend Avg", value: avgText(data.avgScores) },
      { label: "Board Todo", value: String(data.boardTodo || 0) + " / " + String(data.boardTotal || 0) },
    ];
    kpisEl.innerHTML = kpis.map((x) => (
      '<div class="kpi"><div class="label">' + x.label + '</div><div class="value">' + x.value + "</div></div>"
    )).join("");
  }

  function renderTrendChart(rows) {
    const valid = rows.filter((r) => r && r.report_ready);
    const labels = valid.map((r) => String(r.created_at || "").slice(5, 16) || "-");
    renderChart("chartTrend", {
      type: "line",
      data: {
        labels,
        datasets: [
          { label: "E", data: valid.map((r) => Number((r.avg_scores || {}).expertise || 0)), borderColor: "#2563eb", tension: 0.25 },
          { label: "C", data: valid.map((r) => Number((r.avg_scores || {}).clarity || 0)), borderColor: "#16a34a", tension: 0.25 },
          { label: "D", data: valid.map((r) => Number((r.avg_scores || {}).detailedness || 0)), borderColor: "#c2410c", tension: 0.25 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: "bottom" } },
        scales: { y: { beginAtZero: true, max: 5 } },
      },
    });
  }

  function renderIssueMixChart(review) {
    const c = (review && review.counts) || {};
    renderChart("chartIssues", {
      type: "doughnut",
      data: {
        labels: ["重复", "新增", "改正"],
        datasets: [{
          data: [Number(c.repeated || 0), Number(c.new || 0), Number(c.fixed || 0)],
          backgroundColor: ["#b45309", "#2563eb", "#16a34a"],
        }],
      },
      options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: "bottom" } } },
    });
  }

  function renderBoardStatusChart(board) {
    const stat = { todo: 0, in_progress: 0, done: 0, other: 0 };
    (board || []).forEach((x) => {
      const k = String((x && x.status) || "todo");
      if (k in stat) stat[k] += 1;
      else stat.other += 1;
    });
    renderChart("chartBoard", {
      type: "bar",
      data: {
        labels: ["todo", "in_progress", "done", "other"],
        datasets: [{
          label: "任务数",
          data: [stat.todo, stat.in_progress, stat.done, stat.other],
          backgroundColor: ["#9ca3af", "#2563eb", "#16a34a", "#6b7280"],
        }],
      },
      options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } } },
    });
  }

  function computeExperienceHeat(profile, weakPoints, strengthPoints) {
    let expRows = Array.isArray(profile.experience_points) ? profile.experience_points.slice(0, 8) : [];
    if (!expRows.length && Array.isArray(profile.experience)) {
      expRows = profile.experience.slice(0, 8).map((x) => ({
        experience_name: [x.company, x.title].filter(Boolean).join(" · ") || "经验",
        description: Array.isArray(x.highlights) ? String(x.highlights[0] || "") : "",
      }));
    }
    if (!expRows.length) return [{ name: "未归类", weak: 0, strength: 0 }];

    const exps = expRows.map((x) => ({
      name: String(x.experience_name || "经验"),
      tokens: tokenize((x.experience_name || "") + " " + (x.description || "")),
      weak: 0,
      strength: 0,
    }));
    const apply = (rows, key) => {
      (rows || []).forEach((r) => {
        const topic = String((r && r.topic) || "");
        const tt = tokenize(topic);
        let bestIdx = -1;
        let bestScore = 0;
        exps.forEach((e, idx) => {
          const score = tt.filter((t) => e.tokens.includes(t)).length;
          if (score > bestScore) {
            bestScore = score;
            bestIdx = idx;
          }
        });
        if (bestIdx >= 0) exps[bestIdx][key] += Number((r && r.count) || 1);
      });
    };
    apply(weakPoints, "weak");
    apply(strengthPoints, "strength");
    return exps;
  }

  function renderExperienceChart(profile, weakPoints, strengthPoints) {
    const rows = computeExperienceHeat(profile, weakPoints, strengthPoints);
    renderChart("chartExperience", {
      type: "bar",
      data: {
        labels: rows.map((x) => x.name.slice(0, 18)),
        datasets: [
          { label: "Weak", data: rows.map((x) => x.weak), backgroundColor: "#c2410c" },
          { label: "Strength", data: rows.map((x) => x.strength), backgroundColor: "#15803d" },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: "bottom" } },
      },
    });
  }

  function renderReview(review) {
    const repeated = review.repeated_issues || [];
    const newly = review.new_issues || [];
    const fixed = review.fixed_issues || [];
    reviewEl.innerHTML =
      '<div class="hint">' + (review.summary || "暂无") + "</div>" +
      '<div class="hint" style="margin-top:0.2rem">重复问题：' + (repeated.length ? repeated.slice(0, 3).join("；") : "-") + "</div>" +
      '<div class="hint" style="margin-top:0.12rem">新增问题：' + (newly.length ? newly.slice(0, 3).join("；") : "-") + "</div>" +
      '<div class="hint" style="margin-top:0.12rem">已改正：' + (fixed.length ? fixed.slice(0, 3).join("；") : "-") + "</div>";
  }

  function renderTimeline(rows) {
    timelineEl.innerHTML = rows.length
      ? '<ul class="mini-list">' + rows.slice().reverse().map((r) => (
          "<li><strong>" + (r.created_at || "-") + "</strong> · " + (r.state || "-") + " · " + avgText(r.avg_scores) + "</li>"
        )).join("") + "</ul>"
      : '<div class="hint">-</div>';
  }

  function renderDashboard(detail, history, analysisResp) {
    const rows = (history && history.timeline) || [];
    const analysis = (analysisResp && analysisResp.analysis) || {};
    const trend = analysis.trend_metrics || {};
    const profile = (detail && detail.candidate_library_profile) || (detail && detail.candidate_profile_snapshot) || {};
    const profileUpdatedAt = (detail && detail.library_profile_updated_at) || (detail && detail.profile_snapshot_updated_at) || "-";
    const avgScores = Number(trend.sessions_count || 0) > 0
      ? {
          expertise: trend.avg_expertise || 0,
          clarity: trend.avg_clarity || 0,
          detailedness: trend.avg_detailedness || 0,
        }
      : avgFromTimeline(rows);
    const board = analysis.learning_plan_board || [];
    const boardTodo = board.filter((x) => String((x && x.status) || "todo") !== "done").length;
    const review = analysis.latest_progress_review || {};

    renderKpis({
      sessionsCount: detail.sessions_count || rows.length,
      profileUpdatedAt,
      avgScores,
      boardTodo,
      boardTotal: analysis.learning_plan_size || board.length,
    });
    profileEl.innerHTML = profileOverviewHtml(profile);
    renderReview(review);
    renderTimeline(rows);

    renderTrendChart(rows);
    renderIssueMixChart(review);
    renderBoardStatusChart(board);
    renderExperienceChart(profile, analysis.top_weak_points || [], analysis.top_strength_points || []);
  }

  function resetDashboardEmpty(msg) {
    clearCharts();
    kpisEl.innerHTML = '<div class="kpi"><div class="label">Status</div><div class="value">-</div></div>';
    profileEl.innerHTML = '<div class="hint">' + (msg || "暂无数据") + "</div>";
    reviewEl.innerHTML = '<div class="hint">-</div>';
    timelineEl.innerHTML = '<div class="hint">-</div>';
  }

  async function loadCandidates() {
    const q = (searchEl.value || "").trim();
    const path = q ? "/api/candidates?q=" + encodeURIComponent(q) : "/api/candidates";
    const data = await api(path);
    const items = data.items || [];
    if (!items.length) {
      listEl.innerHTML = '<div class="hint">暂无候选人</div>';
      selectedCandidateId = null;
      resetDashboardEmpty("暂无候选人");
      return;
    }
    if (!selectedCandidateId || !items.some((x) => x.candidate_id === selectedCandidateId)) {
      selectedCandidateId = items[0].candidate_id;
    }
    listEl.innerHTML = items.map((x) => {
      const active = x.candidate_id === selectedCandidateId ? " active" : "";
      return (
        '<button class="candidate-row' + active + '" data-cid="' + x.candidate_id + '">' +
        '<div class="name">' + x.name + "</div>" +
        '<div class="meta">' + x.email_masked + " · sessions=" + x.sessions_count + " · last=" + (x.last_session_at || "-") + "</div>" +
        "</button>"
      );
    }).join("");
    await loadDetail();
  }

  async function loadDetail() {
    if (!selectedCandidateId) {
      resetDashboardEmpty("请选择候选人");
      return;
    }
    const [detail, history, analysisResp] = await Promise.all([
      api("/api/candidates/" + encodeURIComponent(selectedCandidateId)),
      api("/api/candidates/" + encodeURIComponent(selectedCandidateId) + "/history"),
      api("/api/candidates/" + encodeURIComponent(selectedCandidateId) + "/analysis"),
    ]);
    renderDashboard(detail, history, analysisResp);
  }

  async function coachResume() {
    if (!selectedCandidateId) {
      coachEl.innerHTML = '<div class="hint">请先选择候选人</div>';
      return;
    }
    const fd = new FormData();
    fd.append("locale", "zh");
    fd.append("task", "resume");
    fd.append("context_level", (contextLevelEl && contextLevelEl.value) || "lite");
    const data = await api("/api/candidates/" + encodeURIComponent(selectedCandidateId) + "/coach_resume", {
      method: "POST",
      body: fd,
    });
    const c = (data && data.coaching) || {};
    const reg = (data && data.advice_registry_result) || {};
    const newRows = reg.new || [];
    const reusedRows = reg.reused || [];
    coachEl.innerHTML =
      '<div class="hint" style="margin-bottom:0.5rem">建议状态：新增 ' + newRows.length + ' 条，复用 ' + reusedRows.length + " 条</div>" +
      '<div><div class="panel-title">简历改进</div><ul class="mini-list">' +
      toLi(c.resume_rewrite_suggestions, (x) => (x.section || "-") + ": " + (x.suggestion || "-")) +
      "</ul></div>";
  }

  async function rebuildLibraryProfileAllSessions() {
    if (!selectedCandidateId) {
      coachEl.innerHTML = '<div class="hint">请先选择候选人</div>';
      return;
    }
    coachEl.innerHTML = '<div class="hint">正在逐场回填画像，请稍候...</div>';
    const fd = new FormData();
    fd.append("all_sessions", "true");
    const data = await api("/api/candidates/" + encodeURIComponent(selectedCandidateId) + "/library_profile/rebuild", {
      method: "POST",
      body: fd,
    });
    const trace = Array.isArray(data.trace) ? data.trace : [];
    coachEl.innerHTML =
      '<div class="hint" style="margin-bottom:0.5rem">回填完成：成功 ' + (data.merged_ok || 0) + " / 跳过 " + (data.skipped || 0) + " / 失败 " + ((data.failed || []).length || 0) + "</div>" +
      '<div><div class="panel-title">逐场回填结果</div><ul class="mini-list">' +
      toLi(trace.slice(-12), (x) => (x.session_id || "-") + " · " + (x.status || "-") + (x.experience_points_count ? (" · exp=" + x.experience_points_count) : "")) +
      "</ul></div>";
    await loadDetail();
  }

  listEl.addEventListener("click", async (e) => {
    const target = e.target.closest(".candidate-row");
    if (!target) return;
    const cid = target.getAttribute("data-cid");
    if (!cid) return;
    selectedCandidateId = cid;
    try {
      await loadCandidates();
    } catch (err) {
      resetDashboardEmpty(String(err));
    }
  });

  searchEl.addEventListener("keydown", async (e) => {
    if (e.key !== "Enter") return;
    try {
      await loadCandidates();
    } catch (err) {
      resetDashboardEmpty(String(err));
    }
  });

  btnRefresh.addEventListener("click", async () => {
    try {
      await loadCandidates();
    } catch (err) {
      resetDashboardEmpty(String(err));
    }
  });

  btnCoachResume.addEventListener("click", async () => {
    try {
      await coachResume();
    } catch (err) {
      coachEl.innerHTML = '<div class="err">' + String(err) + "</div>";
    }
  });

  btnRebuildLibraryProfile.addEventListener("click", async () => {
    try {
      await rebuildLibraryProfileAllSessions();
    } catch (err) {
      coachEl.innerHTML = '<div class="err">' + String(err) + "</div>";
    }
  });

  loadCandidates().catch((err) => {
    resetDashboardEmpty(String(err));
  });
})();
