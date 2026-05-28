const $ = (id) => document.getElementById(id);

const STORAGE_SESSION = "ai_interview_session_id";
const STORAGE_LOCALE = "ai_interview_locale";

let sessionId = null;
let selectedCandidateId = null;
let currentLocale = "zh";

let appConfig = {
  transcribe_auto_submit: false,
  tts_enabled: true,
  tts_auto_play_question: true,
  tts_backend: "browser",
  stt_backend: "sensevoice_http",
};
let ttsAudioEl = null;
/** 上次已自动朗读的题目全文，避免轮询重复播放 */
let lastAutoSpokenQuestionKey = "";
let lastWaitingForAnswer = false;
let mediaRecorder = null;
let recordStream = null;
let recordChunks = [];
let recordMime = "audio/webm";
let transcribing = false;

const MESSAGES = {
  zh: {
    heroTitle: "AI 面试助手",
    heroDesc: "上传简历、创建会话，按流程完成引导题与技术问答；结束后可查看结构化报告与人格量表。",
    stepCreate: "创建会话",
    stepStart: "开始面试",
    stepAnswer: "逐题作答",
    stepReport: "查看报告",
    setupTitle: "面试准备",
    candidateNameLabel: "候选人姓名",
    candidateEmailLabel: "候选人邮箱",
    candidateHint: "姓名+邮箱用于归档同一候选人的多次面试记录。",
    reuseSnapshotLabel: "优先复用该候选人的已有画像/简历解析（加快冷启动）",
    jdLabel: "职位描述 JD",
    jdPlaceholder: "可粘贴岗位描述；留空则使用服务端配置文件中的 JD。",
    jdHint: "选填。有内容时会覆盖默认配置。",
    resumeLabel: "简历 PDF",
    resumeDropLead: "拖放简历 PDF 到此处",
    resumeDropSub: "或点击选择文件（仅 PDF）",
    resumeAriaChoose: "选择简历 PDF 文件",
    resumeSelectedPrefix: "已选择",
    resumePdfOnly: "请上传 PDF 格式的文件",
    lblPersonality: "技术面结束后进行人格评估（含动机、专长、目标、薪资等与报告版块对齐的补充题）",
    lblLocale: "界面语言",
    btnCreate: "创建会话",
    interviewTitle: "进行面试",
    btnStart: "开始面试",
    btnPoll: "刷新状态",
    currentQuestion: "当前题目",
    questionEmpty: "等待开始面试后，题目将显示在这里。",
    followUpPrefix: "〔追问·仍属本题〕 ",
    btnTts: "朗读题目",
    yourAnswer: "你的回答",
    answerHint: "可打字或使用麦克风录音：按约 <strong>2 秒 + 每 5 秒</strong> 上传<strong>从本轮开头到当前的整段</strong> WebM（续簇不能单段解码）；服务端返回<strong>整段转写</strong>并刷新到本框（不会自动发送）。需 SenseVoice 等 STT（联调可 <code>STT_BACKEND=fake</code>）。",
    answerPlaceholder: "在此输入回答，完成后点击发送。",
    btnRecStart: "开始录音",
    btnRecStop: "停止并转写",
    btnSend: "发送回答",
    sessionState: "会话状态",
    coldStart: "<strong>冷启动</strong>若停在 <code>RESUME_PDF_PARSE</code>：正在解析 PDF 与简历结构化，大文件或模型较慢时可能需要约 30 秒～2 分钟；可再次点击「开始面试」重试。<br /><br /><strong>第三道引导题</strong>（理想工作）提交后会<strong>同步</strong>合并画像、缺口检查并生成技术面试计划，通常需 <strong>1～3 分钟</strong>，请耐心等待响应。",
    logTitle: "事件日志",
    reportTitle: "报告",
    reportHint: "面试流程结束后可生成报告；格式化页面含结构化分项与人格量表。",
    reportLink: "在新标签页打开格式化报告 →",
    candidatesTitle: "候选人库",
    candidateEntryTitle: "在独立页面管理候选人",
    candidateEntryDesc: "查看历史面试、评分变化，并生成学习/简历建议。",
    btnOpenCandidatePage: "打开候选人库",
    // Buttons / titles
    btnSendTitleWait: "提交当前回答",
    btnSendTitleWaitWithRec: "提交当前回答（将先自动停止录音）",
    btnSendTitleNotWait: "当前状态不可提交（若刚刷新过页面，请先点「刷新状态」）",
    recStartTitleMic: "点击后浏览器会请求麦克风权限；请允许访问麦克风。",
    recStartTitleRecording: "正在录音或正在转写，请稍候。",
    recStartTitleNoSession: "请先「创建会话」并「开始面试」。",
    recStartTitleWrongState: "当前不是「等待你作答」状态（例如冷启动未完成、或需先刷新）。请点「刷新状态」或按流程提交上一题后再试。",
    recStopTitle: "停止录音并上传转写",
    recStopTitleIdle: "请先点「开始录音」",
    // Status messages
    statusColdStart: "冷启动中：解析 PDF…",
    statusResumeStruct: "简历结构化中…（大文件或模型较慢时可能仍需 30s～1 分钟）",
    statusStillProcessing: "仍在处理，请稍候…",
    statusTakingLong: "耗时较长：可继续等待，或稍后点「刷新状态」查看是否已就绪",
    statusReady: "已就绪，请阅读当前题目并作答。",
    statusSubmitting: "提交中…",
    statusMerging: "合并画像与经历信息中…",
    statusGapCheck: "缺口检查中…",
    statusPlanning: "生成技术面试计划中…（常需 1～3 分钟）",
    statusPlanningStill: "仍在生成计划，请耐心等待…",
    statusPlanningLong: "耗时较长，服务器仍在处理，请勿关闭页面…",
    statusProcessing: "处理中…",
    statusGenerating: "生成中…",
    statusUploading: "上传录音中…",
    statusTranscribing: "转写中…",
    statusTranscribingLong: "仍在转写，长语音可能需要更久…",
    statusReportBuilding: "报告生成中…",
    statusReportReady: "报告已就绪，可打开上方格式化报告或查看下方 JSON。",
    statusUpdated: "已更新，请继续作答下一题。",
    // Misc
    errorReason: "原因：",
    logRestored: "已恢复会话 {id}（来自本页缓存），可点「刷新状态」同步最新进度。",
    errorNoSession: "无法发送：没有会话。请先「创建会话」并「开始面试」；若刚刷新过页面，会话会尝试自动恢复。",
    errorNoAnswer: "请先输入回答再发送（不能只打空格）。",
    logCreated: "created ",
    logStarted: "started",
    logAnswerSent: "answer sent",
    recHintRecording: "录音中，约 2s 起实时听写（不自动发送）…",
    errorCantRecord: "无法开始录音：",
  },
  en: {
    heroTitle: "AI Interview Assistant",
    heroDesc: "Upload a resume, create a session, and complete the guided questions and technical interview; view the structured report and personality scale when finished.",
    stepCreate: "Create Session",
    stepStart: "Start Interview",
    stepAnswer: "Answer Questions",
    stepReport: "View Report",
    setupTitle: "Interview Setup",
    candidateNameLabel: "Candidate Name",
    candidateEmailLabel: "Candidate Email",
    candidateHint: "Name + email are used to group multiple sessions for the same candidate.",
    reuseSnapshotLabel: "Reuse existing profile/resume snapshot for this candidate (faster cold start)",
    jdLabel: "Job Description (JD)",
    jdPlaceholder: "Paste the job description here; leave blank to use the server-side JD.",
    jdHint: "Optional. Filled content overrides the default config.",
    resumeLabel: "Resume PDF",
    resumeDropLead: "Drop your resume PDF here",
    resumeDropSub: "Or click to choose a file (PDF only)",
    resumeAriaChoose: "Choose resume PDF file",
    resumeSelectedPrefix: "Selected",
    resumePdfOnly: "Please upload a PDF file",
    lblPersonality: "Include personality assessment after the technical interview (supplemental questions on motivation, strengths, goals, salary, etc.)",
    lblLocale: "Interface Language",
    btnCreate: "Create Session",
    interviewTitle: "During the Interview",
    btnStart: "Start Interview",
    btnPoll: "Refresh Status",
    currentQuestion: "Current Question",
    questionEmpty: "Questions will appear here after the interview starts.",
    followUpPrefix: "[Follow-up · Same Question] ",
    btnTts: "Read Aloud",
    yourAnswer: "Your Answer",
    answerHint: "Type or use the microphone: every ~2s (initial) and ~5s thereafter, the full segment from the start of this round is uploaded as WebM. The server returns the full transcription and refreshes it here (not auto-submitted). Requires SenseVoice or similar STT (<code>STT_BACKEND=fake</code> to use a mock).",
    answerPlaceholder: "Type your answer here, then click Send.",
    btnRecStart: "Start Recording",
    btnRecStop: "Stop & Transcribe",
    btnSend: "Send Answer",
    sessionState: "Session Status",
    coldStart: "<strong>Cold start</strong> — if stuck at <code>RESUME_PDF_PARSE</code>: parsing PDF and structuring resume; large files or slow models may take ~30s–2 min. Click 'Start Interview' again to retry.<br /><br /><strong>After the 3rd intro question</strong> (ideal job), the profile merge, gap check, and technical interview planning run synchronously and typically take <strong>1–3 minutes</strong>; please wait patiently.",
    logTitle: "Event Log",
    reportTitle: "Report",
    reportHint: "A report is generated after the interview; the formatted page includes structured sections and the personality scale.",
    reportLink: "Open formatted report in new tab →",
    candidatesTitle: "Candidate Library",
    candidateEntryTitle: "Manage candidates on a dedicated page",
    candidateEntryDesc: "View interview history, score trends, and generate learning/resume advice.",
    btnOpenCandidatePage: "Open Candidate Library",
    // Buttons / titles
    btnSendTitleWait: "Submit current answer",
    btnSendTitleWaitWithRec: "Submit current answer (will stop recording first)",
    btnSendTitleNotWait: "Cannot submit in current state (if you just refreshed, click 'Refresh Status' first)",
    recStartTitleMic: "The browser will ask for microphone permission; please allow access.",
    recStartTitleRecording: "Recording or transcribing in progress, please wait.",
    recStartTitleNoSession: "First create a session and start the interview.",
    recStartTitleWrongState: "The current state is not 'waiting for answer' (cold start may not be complete, or you need to refresh). Click 'Refresh Status' or submit the previous answer first.",
    recStopTitle: "Stop recording and upload for transcription",
    recStopTitleIdle: "Click 'Start Recording' first",
    // Status messages
    statusColdStart: "Cold start: parsing PDF…",
    statusResumeStruct: "Structuring resume… (large files or slow models may still need ~30s–1 min)",
    statusStillProcessing: "Still processing, please wait…",
    statusTakingLong: "Taking longer than expected: you may continue waiting or click 'Refresh Status' to check progress",
    statusReady: "Ready. Please read the current question and answer.",
    statusSubmitting: "Submitting…",
    statusMerging: "Merging profile and experience information…",
    statusGapCheck: "Checking for profile gaps…",
    statusPlanning: "Generating technical interview plan… (usually 1–3 min)",
    statusPlanningStill: "Still generating the plan, please wait…",
    statusPlanningLong: "Taking a while — the server is still processing, please do not close this page…",
    statusProcessing: "Processing…",
    statusGenerating: "Generating…",
    statusUploading: "Uploading audio…",
    statusTranscribing: "Transcribing…",
    statusTranscribingLong: "Still transcribing, long audio may take longer…",
    statusReportBuilding: "Building report…",
    statusReportReady: "Report ready — open the formatted report above or view the JSON below.",
    statusUpdated: "Updated. Please continue to the next question.",
    // Misc
    errorReason: "Reason: ",
    logRestored: "Restored session {id} from page cache — click 'Refresh Status' to sync.",
    errorNoSession: "Cannot send: no session. Create and start an interview first; if you just refreshed, the session will attempt to restore automatically.",
    errorNoAnswer: "Please enter an answer before sending (spaces alone are not enough).",
    logCreated: "created ",
    logStarted: "started",
    logAnswerSent: "answer sent",
    recHintRecording: "Recording — live transcription starts after ~2s (not auto-submitted)…",
    errorCantRecord: "Cannot start recording: ",
  },
};

function isPdfFile(file) {
  if (!file) return false;
  if (file.type === "application/pdf") return true;
  return /\.pdf$/i.test(file.name || "");
}

function refreshResumeFileCaption() {
  const input = $("resume");
  const nameEl = $("resumeFileName");
  const m = MESSAGES[currentLocale];
  if (!input || !nameEl || !m) return;
  const f = input.files && input.files[0];
  if (f) {
    nameEl.textContent = m.resumeSelectedPrefix + " · " + f.name;
    nameEl.classList.remove("is-error");
    nameEl.hidden = false;
  } else {
    nameEl.textContent = "";
    nameEl.hidden = true;
    nameEl.classList.remove("is-error");
  }
}

let resumePdfErrorTimer = null;
function showResumePdfError() {
  const nameEl = $("resumeFileName");
  const m = MESSAGES[currentLocale];
  if (!nameEl || !m) return;
  nameEl.textContent = m.resumePdfOnly;
  nameEl.classList.add("is-error");
  nameEl.hidden = false;
  if (resumePdfErrorTimer) clearTimeout(resumePdfErrorTimer);
  resumePdfErrorTimer = setTimeout(function () {
    resumePdfErrorTimer = null;
    refreshResumeFileCaption();
  }, 2800);
}

function assignResumePdf(file) {
  const input = $("resume");
  if (!input) return;
  if (!isPdfFile(file)) {
    showResumePdfError();
    return;
  }
  try {
    const dt = new DataTransfer();
    dt.items.add(file);
    input.files = dt.files;
  } catch (e) {
    showResumePdfError();
    return;
  }
  refreshResumeFileCaption();
}

function initResumeDropzone() {
  const zone = $("resumeDropzone");
  const input = $("resume");
  if (!zone || !input) return;
  let dragDepth = 0;
  zone.addEventListener("dragenter", function (e) {
    e.preventDefault();
    e.stopPropagation();
    dragDepth++;
    zone.classList.add("is-dragover");
  });
  zone.addEventListener("dragleave", function (e) {
    e.preventDefault();
    e.stopPropagation();
    dragDepth--;
    if (dragDepth <= 0) {
      dragDepth = 0;
      zone.classList.remove("is-dragover");
    }
  });
  zone.addEventListener("dragover", function (e) {
    e.preventDefault();
    e.stopPropagation();
    try {
      e.dataTransfer.dropEffect = "copy";
    } catch (x) {}
  });
  zone.addEventListener("drop", function (e) {
    e.preventDefault();
    e.stopPropagation();
    dragDepth = 0;
    zone.classList.remove("is-dragover");
    const files = e.dataTransfer && e.dataTransfer.files;
    if (files && files.length) assignResumePdf(files[0]);
  });
  input.addEventListener("change", function () {
    const f = input.files && input.files[0];
    if (f && !isPdfFile(f)) {
      input.value = "";
      showResumePdfError();
      return;
    }
    refreshResumeFileCaption();
  });
}

function applyI18n(locale) {
  const m = MESSAGES[locale] || MESSAGES.zh;
  currentLocale = locale;
  document.documentElement.lang = locale === "en" ? "en" : "zh-CN";
  document.documentElement.dataset.locale = locale;
  // Hero
  $("hero-title") && ($("hero-title").textContent = m.heroTitle);
  const heroDesc = $("hero-desc");
  if (heroDesc) {
    heroDesc.innerHTML = m.heroDesc;
  }
  const steps = document.querySelectorAll(".steps li");
  if (steps[0]) steps[0].innerHTML = `<strong>1</strong> ${m.stepCreate}`;
  if (steps[1]) steps[1].innerHTML = `<strong>2</strong> ${m.stepStart}`;
  if (steps[2]) steps[2].innerHTML = `<strong>3</strong> ${m.stepAnswer}`;
  if (steps[3]) steps[3].innerHTML = `<strong>4</strong> ${m.stepReport}`;
  // Setup
  $("setup-title") && ($("setup-title").textContent = m.setupTitle);
  $("lbl-candidate-name") && ($("lbl-candidate-name").textContent = m.candidateNameLabel);
  $("lbl-candidate-email") && ($("lbl-candidate-email").textContent = m.candidateEmailLabel);
  $("candidate-hint") && ($("candidate-hint").textContent = m.candidateHint);
  $("lbl-reuse-snapshot") && ($("lbl-reuse-snapshot").textContent = m.reuseSnapshotLabel);
  $("lbl-jd") && ($("lbl-jd").textContent = m.jdLabel);
  const jdTa = $("jd");
  if (jdTa) jdTa.placeholder = m.jdPlaceholder;
  $("jd-hint") && ($("jd-hint").textContent = m.jdHint);
  $("lbl-resume") && ($("lbl-resume").textContent = m.resumeLabel);
  $("resumeDropLead") && ($("resumeDropLead").textContent = m.resumeDropLead);
  $("resumeDropSub") && ($("resumeDropSub").textContent = m.resumeDropSub);
  const resumeInput = $("resume");
  if (resumeInput) resumeInput.setAttribute("aria-label", m.resumeAriaChoose);
  refreshResumeFileCaption();
  $("lbl-personality") && ($("lbl-personality").textContent = m.lblPersonality);
  const localeAria = $("locale-aria-label");
  if (localeAria) localeAria.textContent = m.lblLocale;
  syncLocaleChrome(locale);
  $("btnCreate") && ($("btnCreate").textContent = m.btnCreate);
  // Interview section
  $("lbl-interview-title") && ($("lbl-interview-title").textContent = m.interviewTitle);
  $("btnStart") && ($("btnStart").textContent = m.btnStart);
  $("btnPoll") && ($("btnPoll").textContent = m.btnPoll);
  // Question section
  $("lbl-current-question") && ($("lbl-current-question").textContent = m.currentQuestion);
  const qEl = $("question");
  if (qEl && qEl.classList.contains("is-empty")) {
    qEl.textContent = m.questionEmpty;
  }
  $("btnTts") && ($("btnTts").textContent = m.btnTts);
  // Answer section
  $("lbl-your-answer") && ($("lbl-your-answer").textContent = m.yourAnswer);
  const ansHint = $("answer-hint");
  if (ansHint) ansHint.innerHTML = m.answerHint;
  const ansTa = $("answer");
  if (ansTa) ansTa.placeholder = m.answerPlaceholder;
  $("btnRecStart") && ($("btnRecStart").textContent = m.btnRecStart);
  $("btnRecStop") && ($("btnRecStop").textContent = m.btnRecStop);
  $("btnSend") && ($("btnSend").textContent = m.btnSend);
  // Session state
  $("lbl-session-state") && ($("lbl-session-state").textContent = m.sessionState);
  const notice = document.querySelector(".notice");
  if (notice) notice.innerHTML = m.coldStart;
  const logSummary = document.querySelector("details.log-details summary");
  if (logSummary) logSummary.textContent = m.logTitle;
  // Report section
  $("lbl-report-title") && ($("lbl-report-title").textContent = m.reportTitle);
  const repHint = $("report-hint");
  if (repHint) repHint.textContent = m.reportHint;
  $("reportPageLink") && ($("reportPageLink").textContent = m.reportLink);
  $("lbl-candidates-title") && ($("lbl-candidates-title").textContent = m.candidatesTitle);
  $("candidate-entry-title") && ($("candidate-entry-title").textContent = m.candidateEntryTitle);
  $("candidate-entry-desc") && ($("candidate-entry-desc").textContent = m.candidateEntryDesc);
  $("btnOpenCandidatePage") && ($("btnOpenCandidatePage").textContent = m.btnOpenCandidatePage);
  // syncVoiceChrome titles
  syncVoiceChrome(true);
  // Persist preference
  try { sessionStorage.setItem(STORAGE_LOCALE, locale); } catch (e) {}
}

/** 右上角语言滑块：data-locale + aria-pressed */
function syncLocaleChrome(locale) {
  const track = $("localeTrack");
  const zh = $("localeBtnZh");
  const en = $("localeBtnEn");
  if (track) track.dataset.locale = locale === "en" ? "en" : "zh";
  if (zh) zh.setAttribute("aria-pressed", locale === "zh" ? "true" : "false");
  if (en) en.setAttribute("aria-pressed", locale === "en" ? "true" : "false");
}

function syncVoiceChrome(fromI18n) {
  const ttsBtn = $("btnTts");
  if (ttsBtn) {
    ttsBtn.style.display = appConfig.tts_enabled !== false ? "inline-flex" : "none";
  }
  const m = MESSAGES[currentLocale];
  const rec = !!mediaRecorder || transcribing;
  const canRec = sessionId && lastWaitingForAnswer && !rec;
  const btnStart = $("btnRecStart");
  const btnStop = $("btnRecStop");
  if (btnStart) {
    btnStart.disabled = !canRec;
    if (canRec) {
      btnStart.title = m.recStartTitleMic;
    } else if (rec) {
      btnStart.title = m.recStartTitleRecording;
    } else if (!sessionId) {
      btnStart.title = m.recStartTitleNoSession;
    } else if (!lastWaitingForAnswer) {
      btnStart.title = m.recStartTitleWrongState;
    } else {
      btnStart.title = "";
    }
  }
  if (btnStop) {
    btnStop.disabled = !mediaRecorder;
    btnStop.title = mediaRecorder ? m.recStopTitle : m.recStopTitleIdle;
  }
  if (fromI18n) return;
  // Update send button title when not called from i18n
  if (!fromI18n) {
    const m2 = MESSAGES[currentLocale];
    $("btnSend").title = lastWaitingForAnswer
      ? (mediaRecorder ? m2.btnSendTitleWaitWithRec : m2.btnSendTitleWait)
      : m2.btnSendTitleNotWait;
  }
}

/** 实时听写：start(250) 全程累积小块；定时上传「从开头到当前」的完整 WebM（续簇不能单独解码，否则会 422）。串行请求，用最新整段转写替换输入框内本轮内容。 */
const LIVE_FIRST_SLICE_MS = 2000;
const LIVE_SLICE_MS = 5000;
let recordingLiveSlices = false;
let liveRecFirstTimer = null;
let liveRecIntervalTimer = null;
/** @type {Blob[]} */
let liveCumulativeChunks = [];
/** 已成功转写到的分块数量（避免无新数据时重复请求） */
let liveLastTranscribedChunkCount = -1;
let liveAnswerBase = "";
let liveStreamedText = "";
let liveRecordSessionId = 0;
let liveTranscribeNextJob = null;
let liveTranscribeRunning = false;

/** 在等待请求期间按时间切换提示文案，返回 { stop } 在请求结束时调用。 */
function startStagedStatus(statusEl, steps) {
  if (!statusEl) {
    return { stop: () => {} };
  }
  const ids = [];
  steps.forEach(function (row) {
    const delay = row[0];
    const text = row[1];
    ids.push(
      setTimeout(function () {
        statusEl.textContent = text;
      }, delay)
    );
  });
  return {
    stop: function () {
      ids.forEach(function (id) {
        clearTimeout(id);
      });
    },
  };
}

function setSubmitStatusMode(el, mode) {
  if (!el) return;
  el.classList.remove("status-busy", "status-report");
  if (mode === "busy") el.classList.add("status-busy");
  if (mode === "report") el.classList.add("status-report");
}

function log(msg, isErr) {
  const el = $("log");
  const line = document.createElement("div");
  line.textContent = new Date().toISOString() + " " + msg;
  if (isErr) line.className = "err";
  el.appendChild(line);
  el.scrollTop = el.scrollHeight;
}

async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) {
    const t = await r.text();
    throw new Error(r.status + " " + t);
  }
  return r.json();
}

$("btnCreate").onclick = async () => {
  try {
    const fd = new FormData();
    const candidateName = $("candidateName").value.trim();
    const candidateEmail = $("candidateEmail").value.trim();
    if ((candidateName && !candidateEmail) || (candidateEmail && !candidateName)) {
      throw new Error("candidate_name and candidate_email must be provided together");
    }
    if (candidateName) fd.append("candidate_name", candidateName);
    if (candidateEmail) fd.append("candidate_email", candidateEmail);
    fd.append("reuse_candidate_snapshot", $("reuseSnapshot").checked ? "true" : "false");
    const jd = $("jd").value.trim();
    if (jd) fd.append("job_description", jd);
    const f = $("resume").files[0];
    if (f) fd.append("resume", f);
    fd.append("personality_enabled", $("personality").checked ? "true" : "false");
    fd.append("locale", currentLocale);
    applyI18n(currentLocale);
    const data = await api("/api/sessions", { method: "POST", body: fd });
    sessionId = data.session_id;
    selectedCandidateId = data.candidate_id || null;
    try {
      sessionStorage.setItem(STORAGE_SESSION, sessionId);
    } catch (e) {}
    $("sid").textContent = sessionId;
    $("btnStart").disabled = false;
    $("btnPoll").disabled = false;
    $("report").textContent = "";
    const rp = $("reportPageLink");
    if (rp) rp.href = "#";
    log(MESSAGES[currentLocale].logCreated + sessionId);
  } catch (e) {
    log(String(e), true);
  }
};

async function loadCandidates(autoSelectFirst) {
  const listEl = $("candidateList");
  const detailEl = $("candidateDetail");
  const searchEl = $("candidateSearch");
  if (!listEl || !detailEl || !searchEl) return;
  const q = searchEl.value.trim();
  const path = q ? "/api/candidates?q=" + encodeURIComponent(q) : "/api/candidates";
  const data = await api(path);
  const items = data.items || [];
  const m = MESSAGES[currentLocale];
  if (!items.length) {
    listEl.textContent = m.candidateListEmpty;
    detailEl.textContent = m.candidateDetailEmpty;
    selectedCandidateId = null;
    return;
  }
  listEl.innerHTML = items
    .map(function (x) {
      const active = selectedCandidateId && selectedCandidateId === x.candidate_id;
      return (
        '<button type="button" class="ghost candidate-row ' +
        (active ? "active" : "") +
        '" data-cid="' +
        x.candidate_id +
        '">' +
        '<div class="name">' + x.name + "</div>" +
        '<div class="meta">' +
        x.email_masked +
        " · sessions=" + x.sessions_count +
        " · last=" + (x.last_session_at || "-") +
        "</div>" +
        "</button>"
      );
    })
    .join("");
  if (!selectedCandidateId && autoSelectFirst) {
    selectedCandidateId = items[0].candidate_id;
  }
}

function avgText(avgScores) {
  if (!avgScores) return "-";
  const e = avgScores.expertise || 0;
  const c = avgScores.clarity || 0;
  const d = avgScores.detailedness || 0;
  return "E " + e + " / C " + c + " / D " + d;
}

function renderCandidateDetailView(detail, history) {
  const m = MESSAGES[currentLocale];
  const rows = (history && history.timeline) || [];
  const historyHtml = rows.length
    ? '<ul class="mini-list">' +
      rows
        .slice()
        .reverse()
        .map(function (r) {
          return (
            "<li><strong>" +
            (r.created_at || "-") +
            "</strong> · " +
            (r.state || "-") +
            " · " +
            avgText(r.avg_scores) +
            "</li>"
          );
        })
        .join("") +
      "</ul>"
    : '<div class="hint">-</div>';
  return (
    '<div class="kv-title">' +
    m.candidateCoreInfoTitle +
    "</div>" +
    '<div class="hint">' +
    (detail.name || "-") +
    " · " +
    (detail.email_masked || "-") +
    " · sessions=" +
    (detail.sessions_count || 0) +
    "</div>" +
    '<div class="kv-title" style="margin-top:0.65rem">' +
    m.candidateHistoryTitle +
    "</div>" +
    historyHtml
  );
}

async function loadCandidateDetail(candidateId) {
  const detailEl = $("candidateDetail");
  if (!detailEl) return;
  if (!candidateId) {
    detailEl.textContent = MESSAGES[currentLocale].candidateDetailEmpty;
    return;
  }
  const [detail, history] = await Promise.all([
    api("/api/candidates/" + encodeURIComponent(candidateId)),
    api("/api/candidates/" + encodeURIComponent(candidateId) + "/history"),
  ]);
  detailEl.innerHTML = renderCandidateDetailView(detail, history);
}

async function refreshCandidatePanel() {
  const detailEl = $("candidateDetail");
  await loadCandidates(true);
  if (selectedCandidateId && detailEl) {
    await loadCandidateDetail(selectedCandidateId);
  } else if (detailEl) {
    detailEl.textContent = MESSAGES[currentLocale].candidateDetailEmpty;
  }
}

function renderView(data, opts) {
  opts = opts || {};
  const v = data.view || data;
  const m = MESSAGES[currentLocale];
  const shell = document.getElementById("appShell");
  if (shell) {
    shell.dataset.state = v.state || "";
  }
  $("state").textContent = v.state || "—";
  const errEl = $("lastError");
  if (errEl) {
    errEl.textContent = v.aborted && v.last_error ? m.errorReason + v.last_error : "";
  }
  let q = v.current_question_text || "";
  const isFollow = Boolean(v.technical_is_follow_up);
  if (isFollow && String(q).trim()) {
    q = m.followUpPrefix + q;
  }
  const qEl = $("question");
  const empty = !String(q).trim();
  qEl.textContent = empty ? m.questionEmpty : q;
  qEl.classList.toggle("is-empty", empty);
  qEl.classList.toggle("is-followup", isFollow && !empty);
  const wait = v.waiting_for_answer;
  lastWaitingForAnswer = !!wait;
  $("btnSend").disabled = !wait || transcribing;
  $("btnSend").title = wait
    ? mediaRecorder
      ? m.btnSendTitleWaitWithRec
      : m.btnSendTitleWait
    : m.btnSendTitleNotWait;
  syncVoiceChrome();
  if (empty) {
    lastAutoSpokenQuestionKey = "";
  } else if (
    appConfig.tts_enabled !== false &&
    appConfig.tts_auto_play_question !== false &&
    q !== lastAutoSpokenQuestionKey
  ) {
    lastAutoSpokenQuestionKey = q;
    void speakQuestionTts(q, { disableButton: false });
  }
  if (v.done && !opts.deferReport) {
    loadReport();
  }
  return v;
}

function syncVoiceChrome() {
  const ttsBtn = $("btnTts");
  if (ttsBtn) {
    ttsBtn.style.display = appConfig.tts_enabled !== false ? "inline-flex" : "none";
  }
  const m = MESSAGES[currentLocale];
  const rec = !!mediaRecorder || transcribing;
  const canRec = sessionId && lastWaitingForAnswer && !rec;
  const btnStart = $("btnRecStart");
  const btnStop = $("btnRecStop");
  if (btnStart) {
    btnStart.disabled = !canRec;
    if (canRec) {
      btnStart.title = m.recStartTitleMic;
    } else if (rec) {
      btnStart.title = m.recStartTitleRecording;
    } else if (!sessionId) {
      btnStart.title = m.recStartTitleNoSession;
    } else if (!lastWaitingForAnswer) {
      btnStart.title = m.recStartTitleWrongState;
    } else {
      btnStart.title = "";
    }
  }
  if (btnStop) {
    btnStop.disabled = !mediaRecorder;
    btnStop.title = mediaRecorder ? m.recStopTitle : m.recStopTitleIdle;
  }
}

function clearLiveSliceTimers() {
  if (liveRecFirstTimer) {
    clearTimeout(liveRecFirstTimer);
    liveRecFirstTimer = null;
  }
  if (liveRecIntervalTimer) {
    clearInterval(liveRecIntervalTimer);
    liveRecIntervalTimer = null;
  }
}

function resetLiveTranscribeSessionState() {
  clearLiveSliceTimers();
  liveCumulativeChunks = [];
  liveLastTranscribedChunkCount = -1;
  liveTranscribeNextJob = null;
  liveAnswerBase = "";
  liveStreamedText = "";
}

function applyLiveTranscriptToAnswer(text) {
  const ta = $("answer");
  if (!ta) return;
  liveStreamedText = String(text || "").trim();
  ta.value =
    liveAnswerBase + (liveAnswerBase && liveStreamedText ? "\n" : "") + liveStreamedText;
}

function enqueueLiveCumulativeTranscribe(blob, chunkCount, recordSessionId) {
  if (!sessionId || !blob || !blob.size) return;
  liveTranscribeNextJob = { blob: blob, chunkCount: chunkCount, recordSessionId: recordSessionId };
  if (!liveTranscribeRunning) {
    void runLiveTranscribeLoop();
  }
}

async function runLiveTranscribeLoop() {
  liveTranscribeRunning = true;
  transcribing = true;
  syncVoiceChrome();
  try {
    while (liveTranscribeNextJob) {
      const job = liveTranscribeNextJob;
      liveTranscribeNextJob = null;
      await runOneLiveTranscribe(job.blob, job.chunkCount, job.recordSessionId);
    }
  } finally {
    liveTranscribeRunning = false;
    transcribing = false;
    if ($("recHint") && !mediaRecorder) $("recHint").textContent = "";
    $("btnSend").disabled = !lastWaitingForAnswer;
    syncVoiceChrome();
    const statusEl = $("submitStatus");
    if (statusEl) {
      statusEl.textContent = "";
      setSubmitStatusMode(statusEl, null);
    }
  }
}

async function runOneLiveTranscribe(blob, chunkCount, recordSessionId) {
  if (!sessionId) return;
  try {
    const fd = new FormData();
    fd.append("audio", blob, "answer.webm");
    fd.append("locale", currentLocale);
    const r = await fetch("/api/sessions/" + encodeURIComponent(sessionId) + "/transcribe", {
      method: "POST",
      body: fd,
    });
    const t = await r.text();
    if (!r.ok) throw new Error(r.status + " " + t);
    if (recordSessionId !== liveRecordSessionId) return;
    const j = JSON.parse(t);
    const tx = (j.text || "").trim();
    liveLastTranscribedChunkCount = chunkCount;
    applyLiveTranscriptToAnswer(tx);
    log("live transcribe cumulative chunks=" + chunkCount + " chars=" + tx.length);
  } catch (e) {
    log(String(e), true);
  }
}

function flushLiveAudioSegment() {
  if (!recordingLiveSlices || !mediaRecorder || mediaRecorder.state !== "recording") return;
  if (liveCumulativeChunks.length === 0) return;
  if (liveCumulativeChunks.length === liveLastTranscribedChunkCount) return;
  const n = liveCumulativeChunks.length;
  const blob = new Blob(liveCumulativeChunks, { type: recordMime });
  if (!blob.size) return;
  enqueueLiveCumulativeTranscribe(blob, n, liveRecordSessionId);
}

function scheduleLiveSliceTimers() {
  clearLiveSliceTimers();
  liveRecFirstTimer = setTimeout(function () {
    liveRecFirstTimer = null;
    flushLiveAudioSegment();
    liveRecIntervalTimer = setInterval(flushLiveAudioSegment, LIVE_SLICE_MS);
  }, LIVE_FIRST_SLICE_MS);
}

async function uploadTranscribe(blob) {
  if (!sessionId || !blob || !blob.size) return;
  transcribing = true;
  syncVoiceChrome();
  const m = MESSAGES[currentLocale];
  const statusEl = $("submitStatus");
  setSubmitStatusMode(statusEl, "busy");
  const staged = startStagedStatus(statusEl, [
    [0, m.statusUploading],
    [600, m.statusTranscribing],
    [4000, m.statusTranscribingLong],
  ]);
  try {
    const fd = new FormData();
    fd.append("audio", blob, "answer.webm");
    fd.append("locale", currentLocale);
    const r = await fetch("/api/sessions/" + encodeURIComponent(sessionId) + "/transcribe", {
      method: "POST",
      body: fd,
    });
    const t = await r.text();
    staged.stop();
    if (!r.ok) throw new Error(r.status + " " + t);
    const j = JSON.parse(t);
    const tx = (j.text || "").trim();
    const prev = $("answer").value.trim();
    $("answer").value = prev ? prev + "\n" + tx : tx;
    log("transcribed chars=" + tx.length);
    if (appConfig.transcribe_auto_submit && tx) {
      $("btnSend").click();
    }
  } catch (e) {
    staged.stop();
    log(String(e), true);
  } finally {
    transcribing = false;
    if ($("recHint")) $("recHint").textContent = "";
    $("btnSend").disabled = !lastWaitingForAnswer;
    syncVoiceChrome();
    if (statusEl && !appConfig.transcribe_auto_submit) {
      statusEl.textContent = "";
      setSubmitStatusMode(statusEl, null);
    }
  }
}

function stopBrowserTts() {
  try {
    window.speechSynthesis.cancel();
  } catch (e) {}
}

function stopAllTts() {
  stopBrowserTts();
  if (ttsAudioEl) {
    try {
      ttsAudioEl.pause();
      const u = ttsAudioEl.src;
      ttsAudioEl.removeAttribute("src");
      ttsAudioEl.load();
      if (u && u.indexOf("blob:") === 0) URL.revokeObjectURL(u);
    } catch (e) {}
    ttsAudioEl = null;
  }
}

async function speakWithKokoro(text) {
  const fd = new FormData();
  fd.append("text", text);
  fd.append("locale", currentLocale);
  const r = await fetch("/api/tts", { method: "POST", body: fd });
  if (!r.ok) {
    const t = await r.text();
    throw new Error(r.status + " " + t);
  }
  const blob = await r.blob();
  const url = URL.createObjectURL(blob);
  const audio = new Audio(url);
  ttsAudioEl = audio;
  audio.onended = function () {
    if (ttsAudioEl === audio) ttsAudioEl = null;
    URL.revokeObjectURL(url);
  };
  audio.onerror = function () {
    if (ttsAudioEl === audio) ttsAudioEl = null;
    URL.revokeObjectURL(url);
  };
  await audio.play();
}

/**
 * @param {string} text
 * @param {{ disableButton?: boolean }} opts
 */
async function speakQuestionTts(text, opts) {
  opts = opts || {};
  const disableBtn = opts.disableButton === true;
  if (appConfig.tts_enabled === false) return;
  const t = (text || "").trim();
  if (!t) return;
  stopAllTts();
  const useKokoro = (appConfig.tts_backend || "").toLowerCase() === "kokoro";
  if (useKokoro) {
    const btn = $("btnTts");
    if (disableBtn && btn) btn.disabled = true;
    try {
      await speakWithKokoro(t);
    } catch (e) {
      log(String(e), true);
      try {
        const u = new SpeechSynthesisUtterance(t);
        u.lang = currentLocale === "en" ? "en-US" : "zh-CN";
        window.speechSynthesis.speak(u);
      } catch (e2) {
        log(String(e2), true);
      }
    } finally {
      if (disableBtn && btn) btn.disabled = false;
    }
    return;
  }
  try {
    const u = new SpeechSynthesisUtterance(t);
    u.lang = currentLocale === "en" ? "en-US" : "zh-CN";
    window.speechSynthesis.speak(u);
  } catch (e) {
    log(String(e), true);
  }
}

$("btnTts").onclick = async function () {
  const qEl = $("question");
  if (!qEl || qEl.classList.contains("is-empty")) return;
  const q = qEl.textContent.trim();
  if (!q) return;
  await speakQuestionTts(q, { disableButton: true });
};

$("btnRecStart").onclick = async function () {
  if (!sessionId || !lastWaitingForAnswer || mediaRecorder) return;
  recordChunks = [];
  resetLiveTranscribeSessionState();
  try {
    recordStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    recordMime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
      ? "audio/webm;codecs=opus"
      : "audio/webm";
    mediaRecorder = new MediaRecorder(recordStream, { mimeType: recordMime });
    recordingLiveSlices = true;
    liveRecordSessionId++;
    liveAnswerBase = $("answer") ? $("answer").value : "";
    mediaRecorder.ondataavailable = function (e) {
      if (e.data && e.data.size) liveCumulativeChunks.push(e.data);
    };
    mediaRecorder.onstop = async function () {
      recordingLiveSlices = false;
      clearLiveSliceTimers();
      try {
        if (recordStream) {
          recordStream.getTracks().forEach(function (t) {
            t.stop();
          });
        }
      } catch (x) {}
      recordStream = null;
      mediaRecorder = null;
      syncVoiceChrome();
      if (
        liveCumulativeChunks.length > liveLastTranscribedChunkCount &&
        liveCumulativeChunks.length > 0
      ) {
        const n = liveCumulativeChunks.length;
        const finalBlob = new Blob(liveCumulativeChunks, { type: recordMime });
        if (finalBlob.size) {
          enqueueLiveCumulativeTranscribe(finalBlob, n, liveRecordSessionId);
        }
      }
      liveCumulativeChunks.length = 0;
      recordChunks = [];
    };
    mediaRecorder.start(250);
    scheduleLiveSliceTimers();
    if ($("recHint")) $("recHint").textContent = MESSAGES[currentLocale].recHintRecording;
    syncVoiceChrome();
  } catch (e) {
    log(MESSAGES[currentLocale].errorCantRecord + String(e), true);
    recordingLiveSlices = false;
    clearLiveSliceTimers();
    mediaRecorder = null;
    recordChunks = [];
    syncVoiceChrome();
  }
};

function stopLiveRecordingIfActive() {
  if (!mediaRecorder || mediaRecorder.state === "inactive") return;
  clearLiveSliceTimers();
  mediaRecorder.stop();
}

$("btnRecStop").onclick = function () {
  stopLiveRecordingIfActive();
};

async function loadReport() {
  if (!sessionId) return;
  const link = $("reportPageLink");
  try {
    const rep = await api("/api/sessions/" + sessionId + "/report");
    $("report").textContent = JSON.stringify(rep, null, 2);
    if (link) {
      link.href = "/static/report.html?session_id=" + encodeURIComponent(sessionId);
    }
  } catch (e) {
    $("report").textContent = String(e);
    if (link) link.href = "#";
  }
}

const btnLoadCandidates = $("btnLoadCandidates");
if (btnLoadCandidates) {
  btnLoadCandidates.onclick = async function () {
    try {
      await refreshCandidatePanel();
    } catch (e) {
      log(String(e), true);
    }
  };
}

$("btnStart").onclick = async () => {
  if (!sessionId) return;
  const m = MESSAGES[currentLocale];
  const statusEl = $("submitStatus");
  setSubmitStatusMode(statusEl, "busy");
  const staged = startStagedStatus(statusEl, [
    [0, m.statusColdStart],
    [3500, m.statusResumeStruct],
    [14000, m.statusStillProcessing],
    [28000, m.statusTakingLong],
  ]);
  $("btnStart").disabled = true;
  try {
    const data = await api("/api/sessions/" + sessionId + "/start", { method: "POST" });
    staged.stop();
    renderView(data);
    if (statusEl) {
      statusEl.textContent = m.statusReady;
      setSubmitStatusMode(statusEl, "report");
      setTimeout(function () {
        statusEl.textContent = "";
        setSubmitStatusMode(statusEl, null);
      }, 2800);
    }
    log(m.logStarted);
  } catch (e) {
    staged.stop();
    log(String(e), true);
    if (statusEl) {
      statusEl.textContent = "";
      setSubmitStatusMode(statusEl, null);
    }
  } finally {
    $("btnStart").disabled = false;
  }
};

$("btnPoll").onclick = async () => {
  if (!sessionId) return;
  try {
    const data = await api("/api/sessions/" + sessionId);
    renderView(data);
  } catch (e) {
    log(String(e), true);
  }
};

$("btnSend").onclick = async () => {
  if (!sessionId) {
    log(MESSAGES[currentLocale].errorNoSession, true);
    return;
  }
  stopLiveRecordingIfActive();
  const text = $("answer").value.trim();
  if (!text) {
    log(MESSAGES[currentLocale].errorNoAnswer, true);
    syncVoiceChrome();
    return;
  }
  const fd = new FormData();
  fd.append("text", text);
  const statusEl = $("submitStatus");
  const qText = ($("question") && $("question").textContent) || "";
  const m = MESSAGES[currentLocale];
  const lastIntro = qText.includes("理想工作") || qText.toLowerCase().includes("ideal job");

  setSubmitStatusMode(statusEl, "busy");
  const stagedSteps = lastIntro
    ? [
        [0, m.statusSubmitting],
        [450, m.statusMerging],
        [2000, m.statusGapCheck],
        [4500, m.statusPlanning],
        [12000, m.statusPlanningStill],
        [25000, m.statusPlanningLong],
      ]
    : [
        [0, m.statusSubmitting],
        [500, m.statusProcessing],
        [1800, m.statusGenerating],
        [6500, m.statusStillProcessing],
      ];
  const staged = startStagedStatus(statusEl, stagedSteps);

  $("btnSend").disabled = true;
  try {
    const data = await api("/api/sessions/" + sessionId + "/answer", { method: "POST", body: fd });
    staged.stop();
    $("answer").value = "";
    const v = renderView(data, { deferReport: true });

    if (v.done) {
      setSubmitStatusMode(statusEl, "report");
      if (statusEl) statusEl.textContent = m.statusReportBuilding;
      await loadReport();
      if (statusEl) {
        statusEl.textContent = m.statusReportReady;
        setTimeout(function () {
          statusEl.textContent = "";
          setSubmitStatusMode(statusEl, null);
        }, 5500);
      }
    } else {
      if (statusEl) {
        statusEl.textContent = m.statusUpdated;
        setSubmitStatusMode(statusEl, "report");
        setTimeout(function () {
          statusEl.textContent = "";
          setSubmitStatusMode(statusEl, null);
        }, 2200);
      }
    }
    log(m.logAnswerSent);
  } catch (e) {
    staged.stop();
    log(String(e), true);
    $("btnSend").disabled = false;
    syncVoiceChrome();
    if (statusEl) {
      statusEl.textContent = "";
      setSubmitStatusMode(statusEl, null);
    }
  }
};

async function restoreSession() {
  try {
    const id = sessionStorage.getItem(STORAGE_SESSION);
    if (!id) return;
    sessionId = id;
    $("sid").textContent = sessionId;
    $("btnStart").disabled = false;
    $("btnPoll").disabled = false;
    const data = await api("/api/sessions/" + sessionId);
    renderView(data);
    const ctx = (data && data.context) || {};
    if (ctx.candidate_id) selectedCandidateId = ctx.candidate_id;
    const m = MESSAGES[currentLocale];
    log(m.logRestored.replace("{id}", sessionId));
  } catch (e) {
    try {
      sessionStorage.removeItem(STORAGE_SESSION);
    } catch (x) {}
    sessionId = null;
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  try {
    appConfig = await api("/api/config");
  } catch (e) {
    /* offline or old server */
  }
  // Restore locale preference
  let savedLocale = null;
  try { savedLocale = sessionStorage.getItem(STORAGE_LOCALE); } catch (e) {}
  if (savedLocale && MESSAGES[savedLocale]) {
    applyI18n(savedLocale);
  } else {
    syncLocaleChrome(currentLocale);
  }
  document.querySelectorAll(".locale-opt").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const loc = this.getAttribute("data-locale");
      if (loc && MESSAGES[loc]) applyI18n(loc);
    });
  });
  initResumeDropzone();
  const cList = $("candidateList");
  if (cList) {
    cList.addEventListener("click", async function (e) {
      const target = e.target;
      if (!target || !target.getAttribute) return;
      const cid = target.getAttribute("data-cid");
      if (!cid) return;
      selectedCandidateId = cid;
      try {
        await refreshCandidatePanel();
      } catch (err) {
        log(String(err), true);
      }
    });
  }
  syncVoiceChrome();
  await restoreSession();
});
