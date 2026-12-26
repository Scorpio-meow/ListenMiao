const $ = (id) => document.getElementById(id);
const MODEL_STATE_LABELS = {
  waiting: "等待準備",
  downloading: "下載中",
  converting: "轉換中",
  prepared: "待載入",
  loading: "載入中",
  ready: "已就緒",
  failed: "無法使用",
};
const STAGE_LABELS = {
  preparing: "準備模型",
  loading: "載入模型",
  transcribing: "辨識中",
  punctuating: "加標點",
  diarizing: "分辨說話者",
};
const STATUS_LABELS = { queued: "排隊中", running: "處理中", succeeded: "完成", failed: "失敗", cancelled: "已取消" };
const RENDER_LABELS = { queued: "排隊中", running: "燒錄中", cancelling: "取消中", succeeded: "完成", failed: "失敗", cancelled: "已取消" };
const CANDIDATE_STATUS = { ok: "可用", rejected: "錯誤率太高", failed: "無法執行" };
const EXPORT_FORMATS = ["srt", "vtt", "ass", "txt", "md", "docx", "json"];
const STORAGE_KEYS = {
  model: "breeze-asr:model",
  view: "breeze-asr:view",
  speakers: "breeze-asr:speakers",
  punctuation: "breeze-asr:punctuation",
  hotwords: "breeze-asr:hotwords",
  job: "breeze-asr:job",
  login: "breeze-asr:login",
};
const USER_HEADER = "X-ListenMiao-User";
const LOGIN_MODES = {
  token: {
    secret: "權杖",
    note: "管理員請輸入服務 .env 裡 ASR_ACCESS_TOKEN 的值，其他人請輸入管理員給的權杖。這個瀏覽器會記住登入 30 天。",
  },
  password: {
    secret: "密碼",
    note: "還沒設定密碼的人請先用權杖登入，再到工具列的帳號設定。這個瀏覽器會記住登入 30 天。",
  },
};
const OWNER_ONLY_CONTROLS = ["undo-btn", "redo-btn", "replace-field", "replace-one", "replace-all", "apply-glossary"];
const NEW_SPEAKER = "__new__";
const REMEMBER_LABEL = "記住聲音";
const REMEMBER_ANYWAY_LABEL = "仍要記住";
const LEADING_MARKS = /[\s，。？！、；：,.?!;:]/;
const SPEAKER_COLORS = 8;
const CONFIRM_MS = 5000;
const CONFIG_REFRESH_MS = 4000;
const JOB_POLL_MS = 1000;
const RENDER_POLL_MS = 1000;
const RECORD_SLICE_MS = 1000;
const HOTWORDS_COUNT_DELAY_MS = 400;
const HISTORY_LIMIT = 100;
const DURATION_TOLERANCE_SECONDS = 2;
const FILE_REJECTED_STATUSES = new Set([413, 422]);
const SPLIT_MARGIN_SECONDS = 0.05;
const WAVEFORM_MAX_SECONDS = 1800;
const STALE_RELEASE_DAYS = 90;
const DAY_MS = 86_400_000;
const CAT_QUERY = "喵";
const CAT_LINES = [
  [["囡仔人有耳無喙", "nan-Hant"], "。貓也是，只聽，不插嘴。"],
  [["聽候", "nan-Hant"], " ", ["thìng-hāu", "nan-Latn"], "，台語的等候。字裡本來就有聽。"],
  ["天快亮的時候，台語叫", ["貓霧仔光", "nan-Hant"], " ", ["bâ-bū-á-kng", "nan-Latn"], "。"],
  ["貓聽得到 85 kHz，我只收到 8 kHz，聽人說話夠用。"],
];
const RESTART_POLL_MS = 2000;
const LOGOUT_RETRY_MS = 5000;
const LOGIN_RECHECK_MS = 300;
const UPLOAD_ASK_MS = 300;
const SERVICE_FRESH_MS = 1000;
const SERVICE_PROOF_TIMEOUT_MS = 8000;
const UNREACHABLE = "無法連線到服務";
const UNVERIFIED = "無法確認這是原本的服務";
const RELOAD_HELP = "請確認 ListenMiao 已啟動，再重新整理這一頁";
const UPDATE_HELP = "請看啟動服務的視窗；用系統匣啟動時，看跳出的訊息視窗與 logs 資料夾的 update.log";
const RESTART_TIMEOUT_MS = 15 * 60_000;
const WAVEFORM_MAX_BYTES = 512 * 1024 * 1024;
const WAVEFORM_SAMPLE_RATE = 8000;
const WAVEFORM_BUCKETS = 4000;
const RULER_MIN_GAP_PX = 72;
const SEEK_STEP_SECONDS = 5;
const SEEK_PAGE_SECONDS = 30;
const TOUCH_SLOP_PX = 8;
const RULER_STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600];
const state = {
  config: null,
  performance: null,
  audio: null,
  batch: null,
  previewUrl: null,
  job: null,
  result: null,
  revision: 0,
  pollTimer: null,
  segments: [],
  speakers: [],
  speakerLooks: new Map(),
  activeIndex: -1,
  selected: -1,
  caret: null,
  history: { past: [], future: [] },
  saving: false,
  pendingSave: null,
  find: { matches: [], current: -1 },
  blobs: new Map(),
  jobs: [],
  people: [],
  account: null,
  accountBusy: false,
  afterAccount: new Set(),
  afterToken: null,
  glossary: { hotwords: "", replacements: [] },
  burnFile: null,
  renders: new Map(),
  recording: null,
  uploading: false,
  uploadsElsewhere: false,
  updating: false,
  unreachable: null,
  loggingOut: false,
  leaving: false,
  rechecking: false,
  openTicket: 0,
  peaks: null,
  waveToken: 0,
  frame: 0,
};
const trust = { service: null, at: 0, lost: false, exposed: false, refused: false, checking: null };
const nameSaves = new WeakMap();
const logoutChannel = new BroadcastChannel("listenmiao:logout");
const uploadChannel = new BroadcastChannel("listenmiao:uploads");
function storageGet(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}
function storageSet(key, value) {
  try {
    localStorage.setItem(key, value);
    return true;
  } catch {
    return false;
  }
}
function storageRemove(key) {
  try {
    localStorage.removeItem(key);
  } catch {
    return;
  }
}
const CLIENT_ERROR_LIMIT = 20;
const reportedErrors = new Set();
function reportClientError(kind, message, source) {
  if (state.loggingOut || (!state.config && trust.lost)) return;
  const key = `${kind}|${message}|${source}`;
  if (reportedErrors.has(key) || reportedErrors.size >= CLIENT_ERROR_LIMIT) return;
  reportedErrors.add(key);
  send("/api/client-errors", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind, message: String(message), source: String(source) }),
    keepalive: true,
  }).catch(() => { });
}
function bindErrorReports() {
  window.addEventListener("error", (event) => {
    reportClientError("error", event.message, event.error?.stack ?? `${event.filename}:${event.lineno}:${event.colno}`);
  });
  window.addEventListener("unhandledrejection", (event) => {
    const reason = event.reason;
    reportClientError("unhandledrejection", reason instanceof Error ? reason.message : String(reason), reason?.stack ?? "");
  });
}
function announce(message) {
  const node = $("announcer");
  node.textContent = "";
  requestAnimationFrame(() => {
    node.textContent = message;
  });
}
function clock(seconds) {
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const mm = String(m).padStart(2, "0");
  const ss = String(s).padStart(2, "0");
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}
function timecode(seconds) {
  const centis = Math.max(0, Math.round(seconds * 100));
  const h = Math.floor(centis / 360000);
  const m = Math.floor((centis % 360000) / 6000);
  const s = Math.floor((centis % 6000) / 100);
  const c = centis % 100;
  return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}.${String(c).padStart(2, "0")}`;
}
function parseTimecode(text) {
  const parts = text.trim().split(/[:：]/);
  if (parts.length > 3 || parts.some((part) => !/^\d+(\.\d+)?$/.test(part))) return NaN;
  if (parts.slice(1).some((part) => Number(part) >= 60)) return NaN;
  return parts.reduce((total, part) => total * 60 + Number(part), 0);
}
function duration(seconds) {
  const total = Math.round(seconds);
  if (total < 60) return `${total} 秒`;
  const m = Math.floor(total / 60);
  const s = total % 60;
  if (m < 60) return s ? `${m} 分 ${s} 秒` : `${m} 分`;
  const h = Math.floor(m / 60);
  return m % 60 ? `${h} 小時 ${m % 60} 分` : `${h} 小時`;
}
function bytes(n) {
  if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB`;
  if (n < 1024 ** 3) return `${(n / 1024 ** 2).toFixed(1)} MB`;
  return `${(n / 1024 ** 3).toFixed(1)} GB`;
}
function shortDateTime(unixSeconds) {
  return new Date(unixSeconds * 1000).toLocaleString("zh-TW", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
function uploadLimit(mb) {
  return mb >= 1024 && mb % 1024 === 0 ? `${mb / 1024} GB` : `${mb} MB`;
}
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}
function userHeader() {
  return state.config ? { [USER_HEADER]: state.config.user.id } : {};
}
function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
async function askForProof({ key, nonce, proof }) {
  let answer;
  try {
    const res = await fetch("/api/service-proof", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key, nonce }),
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      signal: AbortSignal.timeout(SERVICE_PROOF_TIMEOUT_MS),
    });
    if (res.status === 429 || res.status >= 500) return "unreachable";
    answer = await res.text();
  } catch (err) {
    return err.name === "TimeoutError" ? "slow" : "unreachable";
  }
  try {
    const reply = JSON.parse(answer);
    if (reply.proof !== proof) return "refused";
    trust.service = { key, ...reply.next };
    return "proven";
  } catch {
    return "refused";
  }
}
function checkService() {
  if (trust.refused) return Promise.resolve("refused");
  trust.checking ??= askForProof(trust.service).then((outcome) => {
    trust.checking = null;
    trust.at = outcome === "proven" ? Date.now() : 0;
    trust.exposed = outcome !== "proven";
    if (outcome === "refused") refuseService();
    return outcome;
  });
  return trust.checking;
}
function serviceFresh() {
  const age = Date.now() - trust.at;
  return !trust.refused && age >= 0 && age < SERVICE_FRESH_MS;
}
async function ensureService() {
  if (!trust.refused && (!trust.service || serviceFresh())) return;
  const outcome = await checkService();
  if (outcome === "refused") throw new Error(`${UNVERIFIED}，${RELOAD_HELP}`);
  if (outcome !== "proven") throw new Error(UNREACHABLE);
}
function refuseService() {
  trust.refused = true;
  if (state.loggingOut) return;
  $("service-alert").hidden = false;
  $("service-alert-text").textContent =
    `${UNVERIFIED}，所以停止連線，也沒有送出登入資訊。${RELOAD_HELP}。${unsavedWork() ? "重新整理後，還沒儲存的內容會消失，需要的話請先複製下來。" : ""}`;
  setEta(null);
  setStatus(UNVERIFIED, "已停止連線", "error");
}
async function send(url, init) {
  await ensureService();
  try {
    return await fetch(url, { cache: "no-store", ...init });
  } catch (cause) {
    trust.at = 0;
    trust.lost = true;
    throw new Error(UNREACHABLE, { cause });
  }
}
function bindService() {
  for (const id of ["service-reload", "hold-reload"]) $(id).addEventListener("click", () => location.reload());
  const guardDownload = async (event) => {
    const link = event.target.closest?.('a[href^="/api/"]');
    if (!link || event.button > 1 || !trust.service || serviceFresh()) return;
    event.preventDefault();
    try {
      await ensureService();
    } catch (err) {
      setStatus(err.message, "", "error");
      if (link.id === "burn-download") $("burn-status").textContent = err.message;
      else announce(err.message);
      return;
    }
    if (link.id === "burn-download") renderBurn();
    link.click();
  };
  document.addEventListener("click", guardDownload);
  document.addEventListener("auxclick", guardDownload);
}
async function api(url, options = {}) {
  const init = { method: options.method ?? "GET", headers: userHeader() };
  if (options.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(options.body);
  }
  let res = await send(url, init);
  if (res.status === 401 && (await stillLoggedIn())) res = await send(url, init);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const error = new Error(typeof data.detail === "string" ? data.detail : `HTTP ${res.status}`);
    error.status = res.status;
    error.confirmable = data.confirmable === true;
    throw error;
  }
  return data;
}
function twoStepButton(button, confirmLabel, onConfirm) {
  const label = button.textContent;
  let timer = 0;
  const disarm = () => {
    button.textContent = label;
    button.setAttribute("aria-pressed", "false");
  };
  button.setAttribute("aria-pressed", "false");
  button.addEventListener("click", () => {
    clearTimeout(timer);
    if (button.getAttribute("aria-pressed") !== "true") {
      button.textContent = confirmLabel;
      button.setAttribute("aria-pressed", "true");
      timer = setTimeout(disarm, CONFIRM_MS);
      return;
    }
    disarm();
    onConfirm();
  });
}
function setStatus(line, detail, tone) {
  const node = $("status-line");
  node.textContent = line;
  if (tone) node.dataset.tone = tone;
  else delete node.dataset.tone;
  $("status-detail").textContent = detail ?? "";
}
function setEta(ratio) {
  $("eta-wrap").hidden = ratio === null;
  if (ratio !== null) $("eta").style.transform = `scaleX(${Math.min(1, Math.max(0, ratio))})`;
}
function loginOpen() {
  return $("login-dialog").open || document.body.classList.contains("token-held");
}
function newTokenShown() {
  return !$("new-token").hidden;
}
function unsavedName() {
  return [...document.querySelectorAll(".speaker-name")].some((input) => input.value !== input.dataset.saved);
}
function uploadingVideo() {
  return [...state.renders.values()].some((render) => render.status === "queued" && !render.id);
}
function uploading() {
  return state.uploading || uploadingVideo();
}
function unsavedWork() {
  return (
    !!state.recording ||
    uploading() ||
    unsentRecording() ||
    unsavedEdits() ||
    unsavedName() ||
    state.accountBusy ||
    newTokenShown() ||
    $("glossary-dialog").open
  );
}
function screenLocked() {
  return document.body.classList.contains("locked");
}
function lockScreen() {
  const editor = changedEditor();
  if (editor) editor.dataset.unsaved = "";
  document.body.classList.add("locked");
  audioEl().pause();
  if (document.pictureInPictureElement) document.exitPictureInPicture().catch(() => { });
}
function unlockScreen() {
  document.body.classList.remove("locked");
}
function holdScreen(title, message, canReload, canShow = false) {
  const dialog = $("hold-dialog");
  lockScreen();
  $("hold-title").textContent = title;
  $("hold-reload-row").hidden = !canReload;
  $("hold-show").hidden = !canShow;
  if (!dialog.open) dialog.showModal();
  if ($("hold-note").textContent !== message) $("hold-note").textContent = message;
}
function releaseHold() {
  $("hold-note").textContent = "";
  $("hold-dialog").close();
}
function holdForToken(reason, next) {
  if (!newTokenShown()) return false;
  releaseHold();
  state.afterToken = next;
  document.body.classList.add("token-held");
  $("new-token-hold").textContent = `${reason}請先複製這組新的權杖，再關閉這個視窗。`;
  $("new-token-hold").hidden = false;
  if (!$("account-dialog").open) $("account-dialog").showModal();
  if (!$("new-token").contains(document.activeElement)) $("new-token-value").focus();
  return true;
}
function requireLogin() {
  const dialog = $("login-dialog");
  if (dialog.open || state.loggingOut) return;
  if (state.rechecking) hideNewToken();
  if (state.accountBusy) {
    state.afterAccount.add(screenLocked() ? recheckLogin : stillLoggedIn);
    return;
  }
  if (holdForToken("登入已經失效，要重新登入。", requireLogin)) {
    lockScreen();
    return;
  }
  if (state.config && !unsavedWork()) {
    location.reload();
    return;
  }
  state.leaving = false;
  releaseHold();
  lockScreen();
  setStatus("需要登入", "", "error");
  dialog.showModal();
  focusLogin();
}
function checkLogin() {
  state.loginCheck ??= sleep(LOGIN_RECHECK_MS)
    .then(() => send("/api/config", { headers: userHeader(), signal: AbortSignal.timeout(SERVICE_PROOF_TIMEOUT_MS) }))
    .then((res) => res.status, () => 0)
    .finally(() => {
      state.loginCheck = null;
    });
  return state.loginCheck;
}
async function stillLoggedIn() {
  const status = await checkLogin();
  if (status === 401) requireLogin();
  return status === 200;
}
async function recheckLogin() {
  if (state.rechecking || state.leaving || state.loggingOut || loginOpen()) return;
  state.rechecking = true;
  let res = null;
  let again = true;
  while (!res) {
    try {
      await ensureService();
      if (!unsavedWork()) {
        location.reload();
        return;
      }
      const answer = await send("/api/config", { headers: userHeader() });
      if (answer.ok || (answer.status === 401 && !again)) {
        res = answer;
      } else {
        if (answer.status !== 401) throw new Error(`HTTP ${answer.status}`);
        again = false;
        await sleep(LOGIN_RECHECK_MS);
      }
    } catch {
      if (state.leaving || state.loggingOut || loginOpen()) break;
      if (!trust.refused) {
        holdScreen("等待服務", `${UNREACHABLE}，會自動再試。畫面上的內容先藏起來，連上後會恢復。`, false);
        await sleep(CONFIG_REFRESH_MS);
      }
    }
    if (state.leaving || state.loggingOut || loginOpen()) break;
    if (trust.refused) {
      const lost = unsavedWork() ? "重新整理後，還沒儲存的內容會消失。" : "";
      holdScreen(UNVERIFIED, `已停止連線，也沒有送出登入資訊。${RELOAD_HELP}。${lost}`, true);
      break;
    }
  }
  state.rechecking = false;
  if (!res || state.leaving || state.loggingOut || loginOpen()) return;
  releaseHold();
  if (res.ok) {
    unlockScreen();
    return;
  }
  hideNewToken();
  requireLogin();
}
function bindLeaving() {
  logoutChannel.addEventListener("message", ({ data }) => {
    if (data?.pending) joinLogout(data.pending);
    else if (state.loggingOut) location.reload();
    else requireLogin();
  });
  uploadChannel.addEventListener("message", ({ data }) => {
    if (data === "uploading") state.uploadsElsewhere = true;
    else if (uploading()) uploadChannel.postMessage("uploading");
  });
  window.addEventListener("pagehide", (event) => {
    if (!event.persisted || !state.config?.login || state.loggingOut) return;
    if (document.body.classList.contains("token-held")) hideNewToken();
    lockScreen();
  });
  window.addEventListener("pageshow", (event) => {
    if (!event.persisted || !state.config?.login) return;
    if (document.body.classList.contains("token-held")) $("account-dialog").close();
    else recheckLogin();
  });
  $("hold-show").addEventListener("click", () => {
    state.leaving = false;
    releaseHold();
    unlockScreen();
  });
  const hold = $("hold-dialog");
  hold.addEventListener("cancel", (event) => event.preventDefault());
  hold.addEventListener("close", () => {
    if (!hold.open && $("hold-note").textContent) hold.showModal();
  });
}
function loginMode() {
  return $("login-by-password").checked ? "password" : "token";
}
function showLoginMode(mode) {
  const byPassword = mode === "password";
  $(byPassword ? "login-by-password" : "login-by-token").checked = true;
  $("login-note").textContent = LOGIN_MODES[mode].note;
  $("login-secret-label").textContent = LOGIN_MODES[mode].secret;
  $("login-name-label").hidden = !byPassword;
  $("login-name").hidden = !byPassword;
  $("login-status").textContent = "";
}
function focusLogin() {
  const name = $("login-name");
  (name.hidden || name.value ? $("login-secret") : name).focus();
}
function loginRequest() {
  const secret = $("login-secret");
  const name = $("login-name").value.trim();
  if (loginMode() === "token") {
    const token = secret.value.trim();
    return token ? { body: { token } } : { missing: "請輸入權杖", input: secret };
  }
  if (!name) return { missing: "請輸入帳號", input: $("login-name") };
  return secret.value ? { body: { name, password: secret.value } } : { missing: "請輸入密碼", input: secret };
}
async function responseError(res) {
  const data = await res.json().catch(() => ({}));
  return typeof data.detail === "string" ? data.detail : `HTTP ${res.status}`;
}
async function unlockAfterLogin() {
  if (state.config) {
    const res = await send("/api/config", { headers: userHeader() });
    if (res.status === 401) {
      if (unsavedWork()) {
        return `這一頁是「${state.config.user.name}」的，還有沒儲存或沒送出的內容，請用這個帳號登入；要放棄這些內容，請重新整理這一頁`;
      }
      state.loggingOut = true;
      location.reload();
      return null;
    }
    if (!res.ok) return responseError(res);
  }
  $("login-secret").value = "";
  unlockScreen();
  $("login-dialog").close();
  setStatus("就緒", "");
  announce("已登入");
  refreshConfig();
  return null;
}
function bindLogin() {
  const dialog = $("login-dialog");
  const status = $("login-status");
  const submit = $("login-submit");
  showLoginMode(storageGet(STORAGE_KEYS.login) === "password" ? "password" : "token");
  for (const input of document.querySelectorAll('input[name="login-mode"]')) {
    input.addEventListener("change", () => {
      $("login-secret").value = "";
      showLoginMode(input.value);
    });
  }
  dialog.addEventListener("cancel", (event) => event.preventDefault());
  dialog.addEventListener("close", () => {
    if (screenLocked()) {
      dialog.showModal();
      focusLogin();
    }
  });
  $("login-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const request = loginRequest();
    if (request.missing) {
      status.textContent = request.missing;
      request.input.focus();
      return;
    }
    if (!trust.service) {
      status.textContent = `${UNVERIFIED}，所以沒有送出。${RELOAD_HELP}`;
      return;
    }
    submit.disabled = true;
    submit.textContent = "登入中…";
    status.textContent = "";
    let problem;
    try {
      const res = await send("/api/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(request.body),
      });
      if (res.ok) {
        trust.lost = false;
        storageSet(STORAGE_KEYS.login, loginMode());
      }
      problem = res.ok ? await unlockAfterLogin() : await responseError(res);
    } catch (err) {
      problem = err.message;
    }
    submit.disabled = false;
    submit.textContent = "登入";
    if (!problem) return;
    status.textContent = problem;
    $("login-secret").select();
  });
}
function showUnreachable() {
  const busy = state.updating || state.uploading || state.recording || (state.job && !state.job.done);
  if (state.unreachable || busy) return;
  const node = $("status-line");
  state.unreachable = [node.textContent, $("status-detail").textContent, node.dataset.tone];
  setStatus(UNREACHABLE, !state.config && trust.lost ? "連上後要重新整理這一頁" : "會自動再試", "error");
}
function clearUnreachable() {
  const before = state.unreachable;
  state.unreachable = null;
  if ($("status-line").textContent !== UNREACHABLE) return;
  if (!before || before[0] === UNREACHABLE) setStatus("就緒", "");
  else setStatus(...before);
}
async function refreshConfig() {
  if (state.loggingOut || state.leaving || trust.refused || loginOpen()) return;
  const unproven = !state.config && !trust.service && trust.lost;
  let config;
  try {
    const res = await send("/api/config", { headers: userHeader(), credentials: unproven ? "omit" : "same-origin" });
    if (state.loggingOut || state.leaving) return;
    if (unproven && (res.ok || res.status === 401)) {
      refuseService();
      return;
    }
    if (res.status === 401) {
      if (state.config) await stillLoggedIn();
      else {
        trust.service ??= (await res.json()).service;
        requireLogin();
      }
      return;
    }
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    config = await res.json();
  } catch (err) {
    if (trust.refused || state.loggingOut) return;
    if (!state.config || err.message === UNREACHABLE) showUnreachable();
    return;
  }
  if (state.loggingOut || state.leaving) return;
  clearUnreachable();
  const first = !state.config;
  state.config = config;
  trust.service = config.service;
  trust.at = Date.now();
  trust.exposed = false;
  if (first) {
    renderModels(config);
    renderStaticInfo(config);
    renderSpeakersOption(config.speakers);
    renderPunctuationOption(config.punctuation);
    loadGlossary();
    restoreLastJob();
  } else {
    updateModelStates(config);
  }
  renderAccount(config);
  renderHardware(config.hardware);
  refreshPerformance();
  renderNotice(config);
  renderWatch(config.watch);
  refreshJobs();
}
function selectedModelId() {
  return $("model-select").value || null;
}
function modelById(id) {
  return state.config?.models.find((m) => m.id === id) || null;
}
function renderModels(config) {
  const select = $("model-select");
  select.replaceChildren(...config.models.map((model) => new Option(model.name, model.id)));
  const remembered = storageGet(STORAGE_KEYS.model);
  select.value = config.models.some((m) => m.id === remembered) ? remembered : config.default_model;
  select.addEventListener("change", () => {
    storageSet(STORAGE_KEYS.model, select.value);
    updateModelStatus();
    updateHotwordsOption();
  });
  updateModelStates(config);
}
function updateModelStates(config) {
  const select = $("model-select");
  for (const model of config.models) {
    const option = [...select.options].find((o) => o.value === model.id);
    if (!option) continue;
    const label = MODEL_STATE_LABELS[model.state] || model.state;
    option.textContent = model.state === "ready" ? model.name : `${model.name}（${label}）`;
    option.title = model.backend === "remote" ? `${model.description}\n${model.id}（轉呼叫既有服務）` : `${model.description}\n${model.id}`;
  }
  updateModelStatus();
}
function updateModelStatus() {
  const model = modelById(selectedModelId());
  const node = $("model-status");
  if (!model) {
    node.textContent = "";
    return;
  }
  $("model-select").title = `${model.tagline}\n${model.description}`;
  node.textContent = model.error
    ? `${model.name}：${model.error}`
    : `${model.name} ${MODEL_STATE_LABELS[model.state] || model.state}`;
  node.dataset.tone = model.error ? "error" : model.state === "ready" ? "" : "busy";
}
function renderStaticInfo(config) {
  $("open-btn").title =
    `mp3、wav、m4a、flac、ogg、webm、mp4，可一次選多個檔案\n上限 ${uploadLimit(config.max_upload_mb)}、${duration(config.max_audio_seconds)}`;
  renderVersion(config.version);
}
function renderAccount(config) {
  const { name, admin } = config.user;
  $("account-btn").hidden = !config.login;
  $("account-label").textContent = name;
  $("account-name").textContent = name;
  $("account-username").value = name;
  $("users-section").hidden = !admin;
  $("update-section").hidden = !admin;
  $("voices-shared").hidden = admin && !config.sharing;
  if (config.sharing && (state.job?.mine || !state.people.length)) loadPeople();
  else renderSharing();
}
function renderSessions(count) {
  $("logout-note").textContent =
    count > 1 ? `這個瀏覽器已登入，另外還有 ${count - 1} 個瀏覽器也登入中。` : "這個瀏覽器已登入。";
  $("logout-others").hidden = count < 2;
  renderAccountLocks();
}
function uploadFirst() {
  return `上傳完成後才能${state.config.user.admin ? "" : "更改密碼、換新權杖或"}登出其他瀏覽器`;
}
function renderAccountLocks() {
  const busy = uploading();
  for (const id of ["account-password-save", "account-token-renew", "logout-others"]) $(id).disabled = busy;
  const affected = !$("account-form").hidden || !$("logout-others").hidden;
  $("account-upload-note").textContent = busy && affected ? `還有檔案在上傳，${uploadFirst()}。` : "";
}
async function ensureNoUploads() {
  if (uploading()) throw new Error(`還有檔案在上傳，${uploadFirst()}`);
  state.uploadsElsewhere = false;
  uploadChannel.postMessage("ask");
  await sleep(UPLOAD_ASK_MS);
  if (state.uploadsElsewhere) throw new Error(`另一個分頁還有檔案在上傳，${uploadFirst()}`);
}
async function loadSessions() {
  if (!state.config?.login) return;
  try {
    renderSessions((await api("/api/sessions")).count);
  } catch (err) {
    $("logout-note").textContent = `無法查詢登入中的瀏覽器：${err.message}`;
  }
}
function finishAccount() {
  const waiting = [...state.afterAccount];
  state.accountBusy = false;
  state.afterAccount.clear();
  for (const next of waiting) next();
}
function accountLocked() {
  return state.accountBusy || $("logout-btn").disabled;
}
async function logoutOthers() {
  if (accountLocked()) return;
  state.accountBusy = true;
  const button = $("logout-others");
  button.disabled = true;
  try {
    await ensureNoUploads();
    renderSessions((await api("/api/sessions", { method: "DELETE" })).count);
    announce("已登出其他瀏覽器");
  } catch (err) {
    $("logout-note").textContent = `其他瀏覽器還沒登出：${err.message}`;
  } finally {
    renderAccountLocks();
    finishAccount();
  }
}
async function endSession() {
  try {
    const response = await send("/api/session", { method: "DELETE" });
    return response.ok ? null : `服務沒有完成登出（HTTP ${response.status}）`;
  } catch {
    return trust.refused ? UNVERIFIED : UNREACHABLE;
  }
}
function pendingMessage(failure, kept) {
  const place = kept ? "藏起來" : "清掉";
  if (trust.refused) {
    const lost = kept ? "重新整理後，還沒儲存的內容會消失，需要的話請先按「顯示內容」複製下來。" : "";
    return `${UNVERIFIED}，所以沒有送出登出，這個瀏覽器還在登入狀態。畫面上的內容已經${place}。${RELOAD_HELP}，然後再登出一次。${lost}`;
  }
  const after = kept ? "還沒儲存的內容會留著，登出後重新登入就能繼續" : "登出後會回到登入畫面";
  return `${failure}，這個瀏覽器還在登入狀態。畫面上的內容已經${place}，請讓這個頁面開著，會自動再試，${after}。`;
}
function clearScreen() {
  state.loggingOut = true;
  state.job = null;
  state.renders.clear();
  clearAudio();
  const note = el("p", "");
  note.setAttribute("role", "alert");
  const reload = el("button", "tb-btn", "重新整理");
  reload.type = "button";
  reload.addEventListener("click", () => location.reload());
  const box = el("div", "logout-pending");
  box.append(note, reload);
  document.body.replaceChildren(box);
  unlockScreen();
  return (message) => {
    reload.hidden = !trust.refused;
    if (note.textContent !== message) note.textContent = message;
  };
}
async function keepLoggingOut(failure) {
  const kept = unsavedWork();
  state.leaving = true;
  const show = kept ? (message) => holdScreen("還沒登出", message, trust.refused, trust.refused) : clearScreen();
  while (failure) {
    show(pendingMessage(failure, kept));
    if (trust.refused) return;
    await sleep(LOGOUT_RETRY_MS);
    if (!state.leaving) return;
    failure = await endSession();
    if (!state.leaving) return;
  }
  logoutChannel.postMessage("logout");
  if (kept) requireLogin();
  else location.reload();
}
function joinLogout(failure) {
  if (state.leaving || state.loggingOut || !state.config?.login || loginOpen()) return;
  if (state.accountBusy) {
    state.afterAccount.add(() => joinLogout(failure));
    return;
  }
  if (trust.refused && unsavedWork()) return;
  if (holdForToken("另一個分頁正在登出。", () => keepLoggingOut(failure))) {
    lockScreen();
    return;
  }
  keepLoggingOut(failure);
}
async function logout() {
  if (state.accountBusy) {
    state.afterAccount.add(logout);
    return;
  }
  const button = $("logout-btn");
  button.disabled = true;
  const failure = await endSession();
  button.disabled = false;
  if (state.leaving || state.loggingOut) return;
  if (failure && trust.refused && unsavedWork()) {
    $("logout-note").textContent =
      `${UNVERIFIED}，所以沒有送出登出，這個瀏覽器還在登入狀態。請先複製還沒儲存的內容；${RELOAD_HELP}，然後再登出一次。`;
    return;
  }
  if (failure) {
    logoutChannel.postMessage({ pending: failure });
    if (holdForToken("還沒登出。", () => keepLoggingOut(failure))) lockScreen();
    else keepLoggingOut(failure);
    return;
  }
  logoutChannel.postMessage("logout");
  if (holdForToken("已經登出。", () => location.reload())) lockScreen();
  else location.reload();
}
function accountStatus(message, tone) {
  const node = $("account-status");
  node.textContent = message;
  if (tone) node.dataset.tone = tone;
  else delete node.dataset.tone;
}
function hideNewToken(owner) {
  if (owner && $("new-token").dataset.owner !== owner) return;
  $("new-token").hidden = true;
  $("new-token-value").value = "";
  $("new-token-after").replaceChildren();
  $("new-token-hold").hidden = true;
}
function sharedReminder(count, name) {
  if (!count) return "";
  return `${name ? `「${name}」` : "你"}還有 ${count} 個工作公開或分享中，「工作」清單會標示「分享中」；懷疑外洩時請檢查分享給誰。`;
}
function agentNote() {
  if (state.account?.has_agent_token === false) return "";
  return "代理專用權杖也失效了，AI 代理還要用的話，請重新產生並換掉它的設定。";
}
function revokedNotes() {
  return ["原本的權杖不能再用，其他瀏覽器要重新登入。", agentNote()];
}
function showNewToken(note, token, owner, after = []) {
  $("new-token").dataset.owner = owner;
  $("new-token-note").textContent = `${note}，只顯示這一次：`;
  $("new-token-value").value = token;
  $("new-token-after").replaceChildren(...after.filter(Boolean).map((text) => el("li", "", text)));
  $("new-token").hidden = false;
  $("new-token-value").focus();
  $("new-token-value").select();
}
async function accountAction(work) {
  if (accountLocked()) return;
  state.accountBusy = true;
  accountStatus("處理中…");
  let message;
  let tone;
  try {
    message = await work();
  } catch (err) {
    message = err.message;
    tone = "error";
  }
  accountStatus(message ?? "", tone);
  finishAccount();
  if ($("account-dialog").open) return;
  const outcome = message ?? "新的權杖在「帳號」裡，只顯示這一次";
  setStatus(outcome, "", tone);
  announce(outcome);
}
async function loadAccount() {
  const admin = state.config.user.admin;
  $("account-form").hidden = admin;
  renderAccountLocks();
  if (admin) return;
  try {
    const account = await api("/api/account");
    state.account = account;
    $("account-password-save").textContent = account.has_password ? "更改密碼" : "設定密碼";
    $("account-agent-revoke").hidden = !account.has_agent_token;
  } catch (err) {
    accountStatus(`無法讀取帳號：${err.message}`, "error");
  }
}
async function openAccount() {
  if (!state.accountBusy) accountStatus("");
  $("account-dialog").showModal();
  loadSessions();
  loadAccount();
  if (!state.config.user.admin) return;
  await loadPeople();
  renderUsers();
}
function currentCredential() {
  const input = $("account-current");
  if (input.value) return input.value;
  input.focus();
  throw new Error("請先輸入目前的密碼或權杖");
}
async function savePassword() {
  const current = currentCredential();
  const input = $("account-password");
  if (!input.value) {
    input.focus();
    throw new Error("請輸入新密碼");
  }
  await ensureNoUploads();
  const saved = await api("/api/account/password", { method: "PUT", body: { current, password: input.value } });
  const reminder = sharedReminder(saved.shared_jobs);
  const revoked = revokedNotes();
  const agent = state.account?.has_password === false ? "" : agentNote();
  $("account-current").value = "";
  input.value = "";
  loadAccount();
  loadSessions();
  if (agent) hideNewToken("agent");
  if (!saved.token) return `密碼已儲存，其他瀏覽器要重新登入。${agent}${reminder}`;
  showNewToken("密碼已更改，權杖也一起換新。新的權杖", saved.token, "personal", [...revoked, reminder]);
}
async function renewToken() {
  const current = currentCredential();
  await ensureNoUploads();
  const renewed = await api("/api/account/token", { method: "POST", body: { current } });
  const password = renewed.password_removed
    ? "密碼也清掉了，要用密碼登入請重新設定。"
    : state.account?.has_password
      ? "密碼沒有變。"
      : "";
  const after = [...revokedNotes(), password, sharedReminder(renewed.shared_jobs)];
  $("account-current").value = "";
  showNewToken("新的權杖", renewed.token, "personal", after);
  loadAccount();
  loadSessions();
}
async function renewAgentToken() {
  const { token } = await api("/api/account/agent-token", { method: "POST", body: { current: currentCredential() } });
  $("account-current").value = "";
  showNewToken("新的代理專用權杖", token, "agent");
  loadAccount();
}
async function revokeAgentToken() {
  await api("/api/account/agent-token", { method: "DELETE" });
  hideNewToken("agent");
  loadAccount();
  return "已停用代理專用權杖";
}
function userItem(user) {
  const item = el("li", "voice-item");
  const facts = [
    `${shortDateTime(user.created_at)} 新增`,
    user.has_password ? "已設密碼" : "只用權杖",
    ...(user.has_agent_token ? ["有代理專用權杖"] : []),
  ];
  const reset = el("button", "link-btn", "重設");
  reset.type = "button";
  reset.title = "產生新的權杖；原本的權杖、密碼與代理專用權杖都會失效，所有瀏覽器都要重新登入";
  reset.setAttribute("aria-label", `重設 ${user.name} 的權杖與密碼`);
  twoStepButton(reset, "確定重設", () => accountAction(() => resetUser(user)));
  const remove = el("button", "link-btn danger", "刪除");
  remove.type = "button";
  remove.title = "工作、逐字稿、燒錄的影片與詞彙表會一起刪除，無法復原";
  remove.setAttribute("aria-label", `刪除 ${user.name}`);
  twoStepButton(remove, "確定連同工作刪除", () => accountAction(() => removeUser(user)));
  const actions = el("span", "user-actions");
  actions.append(reset, remove);
  item.append(el("span", "voice-name", user.name), el("span", "voice-meta", facts.join("　")), actions);
  return item;
}
function renderUsers() {
  $("user-list").replaceChildren(...state.people.map(userItem));
}
async function addUser() {
  const input = $("user-name");
  const name = input.value.trim();
  if (!name) {
    input.focus();
    throw new Error("請輸入帳號");
  }
  const { user, token } = await api("/api/users", { method: "POST", body: { name } });
  input.value = "";
  state.people = [...state.people, user];
  renderUsers();
  refreshConfig();
  showNewToken(`已新增「${user.name}」，請把這個權杖交給對方`, token, user.id);
}
async function resetUser(target) {
  const reset = await api(`/api/users/${encodeURIComponent(target.id)}/reset`, { method: "POST" });
  const { user, token } = reset;
  state.people = state.people.map((known) => (known.id === user.id ? user : known));
  renderUsers();
  const after = [sharedReminder(reset.shared_jobs, user.name)];
  showNewToken(`已重設「${user.name}」，請把這個權杖交給對方`, token, user.id, after);
}
async function removeUser(target) {
  state.people = (await api(`/api/users/${encodeURIComponent(target.id)}`, { method: "DELETE" })).users;
  hideNewToken(target.id);
  renderUsers();
  refreshConfig();
  return `已刪除「${target.name}」`;
}
function bindAccount() {
  $("account-btn").addEventListener("click", openAccount);
  $("logout-btn").addEventListener("click", logout);
  twoStepButton($("logout-others"), "確定登出其他", logoutOthers);
  $("account-form").addEventListener("submit", (event) => {
    event.preventDefault();
    accountAction(savePassword);
  });
  twoStepButton($("account-token-renew"), "確定換新權杖", () => accountAction(renewToken));
  $("account-agent-renew").addEventListener("click", () => accountAction(renewAgentToken));
  twoStepButton($("account-agent-revoke"), "確定停用", () => accountAction(revokeAgentToken));
  $("user-form").addEventListener("submit", (event) => {
    event.preventDefault();
    accountAction(addUser);
  });
  $("new-token-copy").addEventListener("click", async () => {
    try {
      await copyText($("new-token-value").value, $("account-dialog"));
      accountStatus("已複製權杖");
    } catch {
      $("new-token-value").select();
      accountStatus("無法複製，請手動選取權杖後複製", "error");
    }
  });
  $("account-dialog").addEventListener("close", () => {
    hideNewToken();
    for (const id of ["account-current", "account-password", "user-name"]) $(id).value = "";
    const next = state.afterToken;
    state.afterToken = null;
    document.body.classList.remove("token-held");
    next?.();
  });
}
async function loadPeople() {
  try {
    state.people = (await api("/api/users")).users;
  } catch (err) {
    if ($("account-dialog").open) accountStatus(`無法讀取使用者：${err.message}`, "error");
    return;
  }
  const sharing = state.job?.sharing;
  if (sharing) sharing.users = sharing.users.filter((user) => state.people.some((known) => known.id === user.id));
  renderSharing();
}
function sharingSummary({ public: open, users }) {
  if (open) return "所有使用者看得到";
  if (users.length) return `另外 ${users.length} 人看得到`;
  return state.config.user.admin ? "只有你看得到" : "只有你和管理員看得到";
}
function shareRow(user) {
  const row = el("li", "");
  const label = el("label", "share-row");
  const check = el("input", "");
  check.type = "checkbox";
  check.value = user.id;
  check.addEventListener("change", saveSharing);
  label.append(check, el("span", "", user.name));
  row.append(label);
  return row;
}
function renderSharing() {
  const sharing = state.config?.sharing && state.job?.mine ? state.job.sharing : null;
  $("sharing-panel").hidden = !sharing;
  if (!sharing || state.job.sharingSaves) return;
  const list = $("sharing-people");
  const others = state.people.filter((user) => user.id !== state.config.user.id);
  const key = JSON.stringify(others.map((user) => [user.id, user.name]));
  if (list.dataset.key !== key) {
    list.dataset.key = key;
    list.replaceChildren(...others.map(shareRow));
  }
  const chosen = new Set(sharing.users.map((user) => user.id));
  $("sharing-public").checked = sharing.public;
  for (const check of list.querySelectorAll("input")) {
    check.checked = chosen.has(check.value);
    check.disabled = sharing.public;
  }
  $("sharing-summary").textContent = sharingSummary(sharing);
}
let sharingQueue = Promise.resolve();
function saveSharing({ target }) {
  const { job } = state;
  const { checked, value } = target;
  const forEveryone = target === $("sharing-public");
  const path = `/api/jobs/${encodeURIComponent(job.id)}`;
  job.sharingSaves += 1;
  sharingQueue = sharingQueue.then(async () => {
    try {
      const saved = (await api(path)).sharing;
      const users = saved.users.map((user) => user.id).filter((id) => forEveryone || id !== value);
      if (!forEveryone && checked) users.push(value);
      const body = { public: forEveryone ? checked : saved.public, users };
      const { sharing } = await api(`${path}/sharing`, { method: "PUT", body });
      if (state.job?.id === job.id) state.job.sharing = sharing;
      refreshJobs();
      setStatus("分享設定已儲存", sharingSummary(sharing));
      announce("分享設定已儲存");
    } catch (err) {
      setStatus(`分享設定沒有儲存：${err.message}`, "", "error");
      announce(`分享設定沒有儲存：${err.message}`);
      loadPeople();
    } finally {
      job.sharingSaves -= 1;
      renderSharing();
    }
  });
}
function bindSharing() {
  $("sharing-public").addEventListener("change", saveSharing);
}
function renderVersion(version) {
  const days = version.released ? Math.floor((Date.now() - Date.parse(version.released)) / DAY_MS) : null;
  const stale = days !== null && days >= STALE_RELEASE_DAYS;
  const button = $("version-btn");
  button.textContent = stale ? `v${version.current}・已發布 ${days} 天` : `v${version.current}`;
  button.hidden = false;
  $("about-version").textContent = `v${version.current}`;
  $("about-released").textContent = !version.released
    ? ""
    : stale
      ? `${version.released} 發布，已經 ${days} 天，可以檢查有沒有新版。`
      : `${version.released} 發布。`;
}
async function checkUpdate() {
  const button = $("update-check");
  const result = $("update-result");
  const apply = $("update-apply");
  button.disabled = true;
  apply.hidden = true;
  result.textContent = "查詢中…";
  try {
    const found = await api("/api/update");
    const notes = $("update-notes");
    notes.hidden = !found.url.startsWith("https://github.com/");
    if (!notes.hidden) notes.href = found.url;
    if (!found.newer) {
      result.textContent = `已是最新版（GitHub 上最新是 v${found.latest}）。`;
      return;
    }
    result.textContent = found.how
      ? `有新版 v${found.latest}（${found.published} 發布）。${found.how}。`
      : `有新版 v${found.latest}（${found.published} 發布）。更新時服務會先關閉，下載並套用新版後自動重新啟動，期間無法使用；你改過的檔案會保留。`;
    apply.hidden = Boolean(found.how);
  } catch (err) {
    result.textContent = `無法檢查更新：${err.message}`;
  } finally {
    button.disabled = false;
  }
}
async function waitForRestart(before) {
  const deadline = Date.now() + RESTART_TIMEOUT_MS;
  let down = false;
  while (Date.now() < deadline) {
    await sleep(RESTART_POLL_MS);
    if (trust.service) {
      const outcome = await checkService();
      if (outcome === "refused") return null;
      if (outcome === "unreachable") down = true;
      if (outcome !== "proven") continue;
    }
    let config;
    try {
      const res = await send("/api/config");
      if (!res.ok) continue;
      config = await res.json();
    } catch {
      down = true;
      continue;
    }
    if (down || config.version.current !== before) return config.version.current;
  }
  return null;
}
async function reloadAfterUpdate() {
  if (state.accountBusy) {
    state.afterAccount.add(reloadAfterUpdate);
    return;
  }
  if (holdForToken("更新完成，這個頁面要重新載入。", reloadAfterUpdate)) return;
  try {
    await ensureService();
  } catch (err) {
    setStatus("更新完成，還沒重新載入", err.message, "error");
    return;
  }
  location.reload();
}
async function applyUpdate() {
  const button = $("update-apply");
  const result = $("update-result");
  const before = state.config.version.current;
  button.disabled = true;
  state.updating = true;
  try {
    await api("/api/update", { method: "POST" });
  } catch (err) {
    state.updating = false;
    result.textContent = `無法更新：${err.message}`;
    button.disabled = false;
    return;
  }
  result.textContent = "服務已關閉，正在下載並套用新版，完成後這個頁面會自動重新載入…";
  setStatus("更新中", "服務重新啟動前無法使用", "busy");
  const restarted = await waitForRestart(before);
  state.updating = false;
  if (restarted !== null && restarted !== before) {
    reloadAfterUpdate();
    return;
  }
  if (trust.refused) {
    result.textContent = `${UNVERIFIED}，沒有自動重新載入。${RELOAD_HELP}。`;
    return;
  }
  result.textContent =
    restarted === null
      ? `服務超過 ${RESTART_TIMEOUT_MS / 60_000} 分鐘還沒重新啟動，可能還在下載套件，或啟動失敗。${UPDATE_HELP}。啟動後重新整理這個頁面。`
      : `更新沒有完成，服務已用原本的 v${before} 重新啟動。要知道原因，${UPDATE_HELP}。`;
  setStatus("更新沒有完成", `要知道原因，${UPDATE_HELP}`, "error");
  button.disabled = false;
}
function renderSpeakersOption(info) {
  $("speakers-group").hidden = !info;
  $("voices-btn").hidden = !info;
  if (!info) return;
  const select = $("speakers-select");
  for (let n = 2; n <= info.max_speakers; n += 1) select.append(new Option(`${n} 人`, String(n)));
  const remembered = storageGet(STORAGE_KEYS.speakers);
  if ([...select.options].some((option) => option.value === remembered)) select.value = remembered;
  select.addEventListener("change", () => storageSet(STORAGE_KEYS.speakers, select.value));
  loadVoices();
}
function renderPunctuationOption(info) {
  $("punct-group").hidden = !info;
  if (!info) return;
  const check = $("punct-check");
  check.checked = storageGet(STORAGE_KEYS.punctuation) === "on";
  check.addEventListener("change", () => storageSet(STORAGE_KEYS.punctuation, check.checked ? "on" : "off"));
}
function selectedSpeakers() {
  return $("speakers-group").hidden ? "off" : $("speakers-select").value;
}
function selectedPunctuation() {
  return !$("punct-group").hidden && $("punct-check").checked ? "on" : "off";
}
function updateHotwordsOption() {
  const check = $("hotwords-check");
  const group = $("hotwords-group");
  const model = modelById(selectedModelId());
  const hotwords = state.glossary.hotwords;
  let reason = "";
  if (!hotwords) reason = "先在「詞彙」設定熱詞";
  else if (model && !model.hotwords) reason = `${model.name} 轉呼叫外部服務，不支援熱詞`;
  check.disabled = !!reason;
  check.checked = !reason && storageGet(STORAGE_KEYS.hotwords) !== "off";
  group.classList.toggle("is-disabled", !!reason);
  group.title = reason || `辨識時參考：${hotwords}`;
}
function selectedHotwords() {
  return $("hotwords-check").checked && !$("hotwords-check").disabled ? state.glossary.hotwords : "";
}
function renderNotice(config) {
  const hardware = config.hardware;
  const speakers = config.speakers;
  const punctuation = config.punctuation;
  let text = "";
  let tone = "";
  let title = "";
  if (hardware.state === "tuning") {
    const count = hardware.total ? `（${hardware.done}／${hardware.total}）` : "";
    text = `自動調校：${hardware.step ?? ""}${count}`;
    title = "正在為這台電腦挑選最快的設定，約 2–10 分鐘，記憶體少的電腦更久；第一次還要下載模型";
    tone = "busy";
  } else if (hardware.state === "failed") {
    text = hardware.error;
    title = `設定檔：${hardware.path}`;
    tone = "error";
  } else if (speakers?.state === "downloading") {
    text = "下載說話者模型";
    tone = "busy";
  } else if (speakers?.state === "failed") {
    text = `說話者模型：${speakers.error}`;
    tone = "error";
  } else if (punctuation?.state === "downloading") {
    text = "下載標點模型";
    tone = "busy";
  } else if (punctuation?.state === "failed") {
    text = `標點模型：${punctuation.error}`;
    tone = "error";
  } else if (config.watch?.error) {
    text = `監看資料夾：${config.watch.error}`;
    tone = "error";
  }
  const node = $("notice");
  node.textContent = text;
  node.title = title;
  node.dataset.tone = tone;
  node.hidden = !text;
}
function renderWatch(watch) {
  const node = $("watch-summary");
  node.textContent = watch ? `監看中${watch.active ? `（${watch.active} 個處理中）` : ""}` : "";
  node.title = watch
    ? `${watch.directory}\n格式：${watch.formats.join("、")}\n說話者：${watch.speakers}，標點：${watch.punctuation ? "開" : "關"}`
    : "";
}
function hardwareLabel(hardware) {
  switch (hardware.state) {
    case "ready":
      return hardware.summary;
    case "tuning":
      return "自動調校中";
    case "failed":
      return "硬體設定失敗";
    case "not_needed":
      return "外部服務";
    default:
      return "啟動中";
  }
}
function renderHardware(hardware) {
  $("runtime").textContent = hardwareLabel(hardware);
  $("hardware-btn").hidden = !state.config.user.admin || !(hardware.state === "ready" || hardware.state === "failed");
  $("retune-btn").disabled = hardware.state === "tuning";
  $("hardware-live").hidden = hardware.state !== "ready";
  if (hardware.state !== "ready") {
    $("hardware-summary").textContent = hardware.state === "failed" ? "設定失敗" : "";
    $("hardware-facts").replaceChildren();
    $("hardware-tuning").hidden = true;
    $("hardware-manual").hidden = true;
    return;
  }
  $("hardware-summary").textContent = hardware.summary;
  renderHardwareFacts(hardware);
  const tuning = hardware.tuning;
  $("hardware-tuning").hidden = !tuning;
  $("hardware-manual").hidden = !!tuning;
  if (tuning) renderTuning(tuning, hardware.settings);
}
function renderProps(list, pairs) {
  list.replaceChildren(
    ...pairs.map(([term, value, title]) => {
      const row = el("div", "");
      const dd = el("dd", "", value);
      if (title) dd.title = title;
      row.append(el("dt", "", term), dd);
      return row;
    }),
  );
}
function renderHardwareFacts(hardware) {
  const facts = [
    ["設定", hardware.summary],
    ["常駐模型", `${hardware.settings.max_loaded_models} 個`],
  ];
  const info = hardware.tuning?.hardware;
  if (info) {
    facts.push(["處理器", `${info.cpu}（${info.usable_threads} 執行緒）`]);
    facts.push(["記憶體", `${info.memory_total_gb} GB`]);
    facts.push(["調校時間", new Date(hardware.tuning.generated_at).toLocaleString("zh-TW")]);
  }
  facts.push(["設定檔", hardware.path]);
  renderProps($("hardware-facts"), facts);
}
async function refreshPerformance() {
  if (!$("hardware-dialog").open || loginOpen()) return;
  try {
    state.performance = await api("/api/performance");
  } catch {
    return;
  }
  renderPerformance();
}
function modelSummary(model) {
  const label = MODEL_STATE_LABELS[model.state] || model.state;
  const speed = model.seconds_per_audio_second;
  return speed === null ? `${model.name}：${label}` : `${model.name}：${label}，每秒音訊約 ${speed.toFixed(2)} 秒`;
}
function performanceRow(run) {
  const row = el("tr", "");
  const name = el("td", "");
  name.append(
    el("span", "", modelById(run.model)?.name ?? run.model),
    el("span", "bench-reason", `${run.settings ?? "外部服務"}${run.on_battery ? "・電池供電" : ""}`),
  );
  row.append(
    name,
    el("td", "", shortDateTime(run.finished_at)),
    el("td", "num", clock(run.audio_seconds)),
    el("td", "num", clock(run.processing_seconds)),
    el("td", "num", (run.processing_seconds / Math.max(run.audio_seconds, 0.001)).toFixed(2)),
    el("td", "num", run.process_memory_bytes === null ? "—" : bytes(run.process_memory_bytes)),
    el("td", "num", bytes(run.available_memory_bytes)),
  );
  return row;
}
function renderPerformance() {
  const { memory, runs } = state.performance;
  renderProps($("performance-facts"), [
    ["行程用量", memory.inference_bytes === null ? "—" : bytes(memory.inference_bytes), "推論行程目前使用的記憶體"],
    ["系統可用", `${bytes(memory.available_bytes)}／${bytes(memory.total_bytes)}`, "系統目前還能使用的記憶體／全部記憶體"],
    ...state.config.models.map((model) => ["模型", modelSummary(model)]),
  ]);
  const rows = $("performance-rows");
  const key = JSON.stringify(runs);
  if (rows.dataset.key !== key) {
    rows.dataset.key = key;
    rows.replaceChildren(...runs.map(performanceRow));
  }
  $("performance-table").hidden = !runs.length;
  $("performance-empty").hidden = !!runs.length;
}
function benchRow(item, settings) {
  const chosen =
    item.engine === settings.engine &&
    item.device === settings.device &&
    item.weight_format === settings.weight_format &&
    item.torch_dtype === settings.torch_dtype;
  const row = el("tr", chosen ? "is-chosen" : "");
  const name = el("td", "");
  name.append(el("span", "", item.label));
  if (chosen) name.append(el("span", "chosen-badge", "使用中"));
  if (!chosen && item.transcribe_seconds !== undefined) {
    const use = el("button", "link-btn", "改用");
    use.type = "button";
    twoStepButton(use, "確定改用", () => useCandidate(item, use));
    name.append(use);
  }
  if (item.reason) name.append(el("span", "bench-reason", item.reason));
  row.append(
    name,
    el("td", "", CANDIDATE_STATUS[item.status] ?? item.status),
    el("td", "num", item.rtf !== undefined ? item.rtf.toFixed(2) : "—"),
    el("td", "num", item.cer !== undefined ? `${(item.cer * 100).toFixed(1)}%` : "—"),
    el("td", "num", item.memory_bytes ? `${(item.memory_bytes / 1024 ** 3).toFixed(1)} GB` : "—"),
  );
  return row;
}
async function useCandidate(item, button) {
  button.disabled = true;
  try {
    await api("/api/hardware/settings", { method: "POST", body: { label: item.label } });
    announce(`改用 ${item.label}，重新載入模型中`);
    refreshConfig();
  } catch (err) {
    $("retune-hint").textContent = `無法改用：${err.message}`;
    announce(`無法改用：${err.message}`);
    button.disabled = false;
  }
}
function renderTuning(tuning, settings) {
  const rows = $("bench-rows");
  const key = JSON.stringify([tuning.candidates, settings]);
  if (rows.dataset.key !== key) {
    rows.dataset.key = key;
    rows.replaceChildren(...tuning.candidates.map((item) => benchRow(item, settings)));
  }
  $("hardware-reasons").replaceChildren(...tuning.reasons.map((text) => el("li", "", text)));
  $("hardware-skipped").replaceChildren(
    ...tuning.skipped.map((item) => {
      const li = el("li", "");
      li.append(el("strong", "", item.label), `：${item.reason}`);
      return li;
    }),
  );
}
function bindRetune() {
  const button = $("retune-btn");
  const hint = $("retune-hint");
  const original = hint.textContent;
  twoStepButton(button, "確定重新調校", async () => {
    button.disabled = true;
    hint.textContent = "重新啟動推論行程…";
    try {
      await api("/api/hardware/retune", { method: "POST" });
      hint.textContent = original;
      announce("開始重新調校");
      refreshConfig();
    } catch (err) {
      hint.textContent = `無法重新調校：${err.message}`;
      button.disabled = false;
    }
  });
}
function bindDialogs() {
  $("voices-btn").addEventListener("click", () => {
    loadVoices();
    $("voices-dialog").showModal();
  });
  $("hardware-btn").addEventListener("click", () => {
    $("hardware-dialog").showModal();
    refreshPerformance();
  });
  $("version-btn").addEventListener("click", () => $("about-dialog").showModal());
  $("update-check").addEventListener("click", checkUpdate);
  $("update-apply").addEventListener("click", applyUpdate);
  for (const dialog of document.querySelectorAll("dialog:not(#login-dialog, #hold-dialog)")) {
    let pressed = null;
    dialog.addEventListener("pointerdown", (event) => {
      pressed = event.target;
    });
    dialog.addEventListener("click", (event) => {
      const holdsToken = dialog.id === "account-dialog" && !$("new-token").hidden;
      if (event.target === dialog && pressed === dialog && !holdsToken) dialog.close();
    });
  }
}
async function refreshJobs() {
  try {
    const data = await api("/api/jobs");
    state.jobs = data.jobs;
  } catch {
    return;
  }
  renderJobs();
}
function jobStatusText(job) {
  if (job.status === "running") return STAGE_LABELS[job.stage] || "處理中";
  if (job.status === "succeeded") return `${job.segments} 段`;
  return STATUS_LABELS[job.status] ?? job.status;
}
function jobItem(job) {
  const item = el("li", "");
  const button = el("button", "job-item");
  button.type = "button";
  if (state.job?.id === job.id) button.setAttribute("aria-current", "true");
  const when = shortDateTime(job.created_at);
  const status = el("span", "job-status", jobStatusText(job));
  if (job.status === "failed") status.dataset.tone = "error";
  else if (job.status === "queued" || job.status === "running") status.dataset.tone = "busy";
  const meta = el("span", "job-meta", [clock(job.audio_seconds), when, ...(job.mine ? [] : [job.owner.name])].join("　"));
  if (job.shared) meta.append("　", el("span", "job-shared", "分享中"));
  button.append(el("span", "job-name", job.filename), meta, status);
  button.title = job.filename;
  button.addEventListener("click", () => openJob(job.id));
  item.append(button);
  return item;
}
function renderJobs() {
  const list = $("job-list");
  $("jobs-empty").hidden = state.jobs.length > 0;
  const key = JSON.stringify([state.jobs, state.job?.id ?? null]);
  if (list.dataset.key === key) return;
  list.dataset.key = key;
  list.replaceChildren(...state.jobs.map(jobItem));
}
function unsentRecording() {
  return !!state.audio?.recorded && ![...state.blobs.values()].some((known) => known.blob === state.audio.blob);
}
async function openJob(id, quiet = false) {
  if (state.job?.id === id && state.job.mine) return;
  if (state.uploading) return setStatus("上傳中，請等上傳完成再切換工作", "", "error");
  if (state.recording) return setStatus("請先停止錄音", "", "error");
  if (unsentRecording()) return setStatus("錄音還沒送出", "請先按「辨識」送出，或按「關閉」放棄這段錄音", "error");
  if (!(await editsSaved())) return;
  const ticket = ++state.openTicket;
  let job;
  try {
    job = await api(`/api/jobs/${encodeURIComponent(id)}`);
  } catch (err) {
    if (ticket !== state.openTicket) return;
    if (err.status === 404 && storageGet(STORAGE_KEYS.job) === id) storageRemove(STORAGE_KEYS.job);
    if (!quiet) setStatus(err.message, "", "error");
    return;
  }
  if (ticket !== state.openTicket) return;
  const known = state.blobs.get(id);
  if (known) {
    if (state.audio?.blob !== known.blob) setAudio(known.blob, known.name);
  } else {
    clearAudio();
  }
  startJob(job, known?.blob ?? null, true);
}
function restoreLastJob() {
  const id = storageGet(STORAGE_KEYS.job);
  if (id && !state.job) openJob(id, true);
}
function audioEl() {
  return $("media");
}
function hasVideo() {
  return audioEl().videoWidth > 0;
}
function timelineDuration() {
  const audio = audioEl();
  if (state.audio && Number.isFinite(audio.duration) && audio.duration > 0) return audio.duration;
  if (state.audio?.seconds) return state.audio.seconds;
  if (previewHoldsJobAudio()) return state.job.audioSeconds ?? 0;
  return 0;
}
function previewHoldsJobAudio() {
  return !!state.job && !!state.audio && state.audio.blob === state.job.blob;
}
function setAudio(blob, name, seconds) {
  const limit = state.config ? state.config.max_upload_mb * 1024 * 1024 : null;
  if (limit !== null && blob.size > limit) {
    setStatus(`檔案 ${bytes(blob.size)} 超過上限 ${uploadLimit(state.config.max_upload_mb)}`, "", "error");
    return;
  }
  if (state.uploading) return setStatus("上傳中，請等上傳完成再換音訊", "", "error");
  if (state.previewUrl) URL.revokeObjectURL(state.previewUrl);
  state.batch = null;
  state.audio = { blob, name, seconds };
  state.previewUrl = URL.createObjectURL(blob);
  audioEl().src = state.previewUrl;
  $("selected-name").textContent = name;
  $("selected-size").textContent = bytes(blob.size);
  $("clear-audio").hidden = false;
  if (!state.job || state.job.done) setStatus("已載入音訊", name);
  state.peaks = null;
  setActive(-1);
  loadPeaks(blob);
  refreshTimeline();
  updateSubmit();
  updateRelink();
}
function setFiles(files) {
  if (!files.length) return;
  if (unsentRecording()) return setStatus("錄音還沒送出", "請先按「辨識」送出，或按「關閉」放棄這段錄音", "error");
  if (files.length === 1) {
    setAudio(files[0], files[0].name);
    return;
  }
  const limit = state.config ? state.config.max_upload_mb * 1024 * 1024 : null;
  const large = files.find((file) => limit !== null && file.size > limit);
  if (large) {
    setStatus(`${large.name} 超過上限 ${uploadLimit(state.config.max_upload_mb)}`, "", "error");
    return;
  }
  if (state.uploading) return setStatus("上傳中，請等上傳完成再換檔案", "", "error");
  clearAudio();
  state.batch = files;
  $("selected-name").textContent = `${files.length} 個檔案`;
  $("selected-name").title = files.map((file) => file.name).join("\n");
  $("selected-size").textContent = bytes(files.reduce((total, file) => total + file.size, 0));
  $("clear-audio").hidden = false;
  setStatus(`已選擇 ${files.length} 個檔案`, "按「辨識」全部送出排隊");
  updateSubmit();
}
function updateSubmit() {
  renderAccountLocks();
  const busy = !!state.job && !state.job.done && !!state.audio && state.job.blob === state.audio.blob;
  $("submit-btn").disabled = !!state.recording || state.uploading || busy;
  $("submit-btn").textContent = state.batch ? `辨識 ${state.batch.length} 個` : "辨識";
}
function clearAudio() {
  if (state.uploading) return setStatus("上傳中，請等上傳完成再關閉音訊", "", "error");
  const audio = audioEl();
  audio.pause();
  audio.removeAttribute("src");
  audio.load();
  if (state.previewUrl) URL.revokeObjectURL(state.previewUrl);
  state.audio = null;
  state.batch = null;
  state.previewUrl = null;
  state.peaks = null;
  state.waveToken += 1;
  updateSubmit();
  $("file-input").value = "";
  $("selected-name").textContent = "未載入音訊";
  $("selected-name").removeAttribute("title");
  $("selected-size").textContent = "";
  $("clear-audio").hidden = true;
  $("wave-note").textContent = "";
  $("preview-panel").hidden = true;
  setActive(-1);
  refreshTimeline();
  updateRelink();
}
function updateRelink() {
  const unlinked = !!state.result && !previewHoldsJobAudio();
  $("relink-btn").hidden = !unlinked;
  if (unlinked && !state.audio) $("selected-name").textContent = "這份字幕沒有對應的音訊";
  renderCuePanel();
}
async function linkSource(file) {
  const job = state.job;
  if (!job) return;
  if (unsentRecording()) return setStatus("錄音還沒送出", "請先按「辨識」送出，或按「關閉」放棄這段錄音", "error");
  setAudio(file, file.name);
  const ok = await waitForMetadata(audioEl());
  if (state.job !== job || state.audio?.blob !== file) return;
  if (!ok) {
    setStatus("瀏覽器無法播放這個檔案", "", "error");
    return;
  }
  const length = audioEl().duration;
  if (Number.isFinite(length) && job.audioSeconds && Math.abs(length - job.audioSeconds) > DURATION_TOLERANCE_SECONDS) {
    setStatus(`長度 ${clock(length)} 和這份字幕的 ${clock(job.audioSeconds)} 不符`, "請選擇原始檔", "error");
    return;
  }
  job.blob = file;
  state.blobs.set(job.id, { blob: file, name: file.name });
  setStatus("已對應原始檔", file.name);
  announce("已對應原始檔");
  refreshTimeline();
  syncPlayback(false);
  updateRelink();
  updateSubmit();
}
function bindUpload() {
  const input = $("file-input");
  input.addEventListener("change", () => {
    const files = [...(input.files ?? [])];
    input.value = "";
    setFiles(files);
  });
  $("relink-input").addEventListener("change", (event) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) linkSource(file);
  });
  const carriesFiles = (event) => [...(event.dataTransfer?.types ?? [])].includes("Files");
  let depth = 0;
  const reset = () => {
    depth = 0;
    document.body.classList.remove("is-dragover");
  };
  document.addEventListener("dragenter", (event) => {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    depth += 1;
    document.body.classList.add("is-dragover");
  });
  document.addEventListener("dragover", (event) => {
    if (carriesFiles(event)) event.preventDefault();
  });
  document.addEventListener("dragleave", (event) => {
    if (!carriesFiles(event)) return;
    depth -= 1;
    if (depth <= 0) reset();
  });
  document.addEventListener("drop", (event) => {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    reset();
    if (state.recording) return setStatus("請先停止錄音", "", "error");
    setFiles([...event.dataTransfer.files]);
  });
  $("clear-audio").addEventListener("click", clearAudio);
}
function waitForMetadata(audio) {
  if (Number.isFinite(audio.duration)) return Promise.resolve(true);
  return new Promise((resolve) => {
    const done = (ok) => {
      audio.removeEventListener("loadedmetadata", onLoad);
      audio.removeEventListener("error", onError);
      resolve(ok);
    };
    const onLoad = () => done(true);
    const onError = () => done(false);
    audio.addEventListener("loadedmetadata", onLoad);
    audio.addEventListener("error", onError);
  });
}
async function loadPeaks(blob) {
  const token = ++state.waveToken;
  const note = $("wave-note");
  note.textContent = "讀取波形…";
  drawWaveform();
  const ok = await waitForMetadata(audioEl());
  if (token !== state.waveToken) return;
  if (!ok) {
    note.textContent = "無法讀取音訊";
    return;
  }
  if (blob.size > WAVEFORM_MAX_BYTES) {
    note.textContent = `檔案超過 ${bytes(WAVEFORM_MAX_BYTES)}，送出辨識後顯示波形`;
    return;
  }
  const reported = audioEl().duration;
  const length = Number.isFinite(reported) ? reported : state.audio.seconds;
  if (length > WAVEFORM_MAX_SECONDS) {
    note.textContent = `超過 ${duration(WAVEFORM_MAX_SECONDS)}，送出辨識後顯示波形`;
    return;
  }
  try {
    const data = await blob.arrayBuffer();
    const context = new OfflineAudioContext(1, 1, WAVEFORM_SAMPLE_RATE);
    const buffer = await context.decodeAudioData(data);
    if (token !== state.waveToken) return;
    state.audio.seconds = buffer.duration;
    state.peaks = computePeaks(buffer);
    note.textContent = "";
  } catch {
    if (token !== state.waveToken) return;
    state.peaks = null;
    note.textContent = "瀏覽器無法解碼，送出辨識後顯示波形";
  }
  refreshTimeline();
}
function applyServerPeaks(job, blob) {
  if (state.peaks || state.audio?.blob !== blob || !job.waveform?.length) return;
  state.waveToken += 1;
  state.peaks = Float32Array.from(job.waveform);
  state.audio.seconds = job.audio_seconds;
  $("wave-note").textContent = "";
  refreshTimeline();
}
function computePeaks(buffer) {
  const peaks = new Float32Array(WAVEFORM_BUCKETS);
  const length = buffer.length;
  const channels = [];
  for (let c = 0; c < buffer.numberOfChannels; c += 1) channels.push(buffer.getChannelData(c));
  let max = 0;
  for (let b = 0; b < WAVEFORM_BUCKETS; b += 1) {
    const from = Math.floor((b / WAVEFORM_BUCKETS) * length);
    const to = Math.max(from + 1, Math.floor(((b + 1) / WAVEFORM_BUCKETS) * length));
    let peak = 0;
    for (const data of channels) {
      for (let i = from; i < to && i < length; i += 1) {
        const v = Math.abs(data[i]);
        if (v > peak) peak = v;
      }
    }
    peaks[b] = peak;
    if (peak > max) max = peak;
  }
  if (max > 0) for (let b = 0; b < WAVEFORM_BUCKETS; b += 1) peaks[b] /= max;
  return peaks;
}
function drawWaveform() {
  const canvas = $("waveform");
  const rect = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio;
  canvas.width = Math.max(1, Math.round(rect.width * ratio));
  canvas.height = Math.max(1, Math.round(rect.height * ratio));
  const g = canvas.getContext("2d");
  g.clearRect(0, 0, canvas.width, canvas.height);
  const peaks = state.peaks;
  if (!peaks) return;
  g.fillStyle = getComputedStyle(canvas).color;
  const w = canvas.width;
  const h = canvas.height;
  const mid = h / 2;
  const step = Math.max(1, Math.round(ratio));
  for (let x = 0; x < w; x += step) {
    const from = Math.floor((x / w) * peaks.length);
    const to = Math.max(from + 1, Math.floor(((x + step) / w) * peaks.length));
    let peak = 0;
    for (let i = from; i < to && i < peaks.length; i += 1) peak = Math.max(peak, peaks[i]);
    const bar = Math.max(step, peak * h * 0.92);
    g.fillRect(x, mid - bar / 2, step, bar);
  }
}
function renderRuler() {
  const ruler = $("ruler");
  ruler.replaceChildren();
  const total = timelineDuration();
  if (!(total > 0)) return;
  const width = ruler.getBoundingClientRect().width;
  const stepSeconds = RULER_STEPS.find((s) => (s / total) * width >= RULER_MIN_GAP_PX) ?? RULER_STEPS.at(-1);
  for (let t = 0; t <= total; t += stepSeconds) {
    const tick = el("span", "tick", clock(t));
    tick.style.left = `${(t / total) * 100}%`;
    ruler.append(tick);
  }
}
function setSpeakers(speakers) {
  state.speakers = speakers;
  state.speakerLooks = new Map(
    speakers.map(({ id, name }, index) => [id, { name, color: String((index % SPEAKER_COLORS) + 1) }]),
  );
}
function speakerName(id) {
  return state.speakerLooks.get(id)?.name ?? null;
}
function speakerColor(id) {
  return state.speakerLooks.get(id)?.color ?? null;
}
function renderLanes() {
  const lanes = $("timeline-lanes");
  lanes.replaceChildren();
  const total = timelineDuration();
  if (!state.result || !previewHoldsJobAudio() || !state.segments.length || !(total > 0)) return;
  const labelled = state.speakers.length > 0;
  const bodies = new Map();
  for (const group of labelled ? state.speakers : [{ id: null, name: "字幕" }]) {
    const lane = el("div", "track lane");
    if (labelled) {
      lane.dataset.speakerColor = speakerColor(group.id);
      lane.dataset.laneSpeaker = group.id;
    }
    const body = el("div", "track-body");
    bodies.set(group.id, body);
    lane.append(el("span", "track-head lane-name", group.name), body);
    lanes.append(lane);
  }
  state.segments.forEach((segment, index) => {
    const body = bodies.get(labelled ? segment.speaker : null);
    if (!body) return;
    const block = el("span", "lane-block");
    block.dataset.index = String(index);
    block.style.left = `${(segment.start / total) * 100}%`;
    block.style.width = `${(Math.max(segment.end - segment.start, 0) / total) * 100}%`;
    if (index === state.activeIndex) block.classList.add("is-active");
    if (index === state.selected) block.classList.add("is-selected");
    body.append(block);
  });
}
function refreshTimeline() {
  renderRuler();
  renderLanes();
  drawWaveform();
  updateTransport();
}
function setAttr(node, name, value) {
  if (node.getAttribute(name) !== value) node.setAttribute(name, value);
}
function updatePlayhead() {
  const total = timelineDuration();
  const head = $("playhead");
  head.hidden = !state.audio || !(total > 0);
  if (!head.hidden) head.style.setProperty("--at", String(Math.min(1, audioEl().currentTime / total)));
  const tracks = $("tracks");
  const now = head.hidden ? 0 : Math.min(audioEl().currentTime, total);
  setAttr(tracks, "tabindex", head.hidden ? "-1" : "0");
  setAttr(tracks, "aria-disabled", String(head.hidden));
  setAttr(tracks, "aria-valuemax", String(Math.floor(head.hidden ? 0 : total)));
  setAttr(tracks, "aria-valuenow", String(Math.floor(now)));
  setAttr(tracks, "aria-valuetext", head.hidden ? "未載入音訊" : `${clock(now)} / ${clock(total)}`);
}
function updateTransport() {
  const audio = audioEl();
  const toggle = $("player-toggle");
  const playing = !audio.paused;
  toggle.disabled = !state.audio;
  toggle.setAttribute("aria-pressed", String(playing));
  toggle.setAttribute("aria-label", playing ? "暫停" : "播放");
  $("player-time").textContent = timecode(state.audio ? audio.currentTime : 0);
  const total = timelineDuration();
  $("player-total").textContent = total > 0 ? timecode(total) : "";
  updatePlayhead();
}
function segmentIndexAt(t) {
  return state.segments.findIndex((s) => t >= s.start && t < s.end);
}
function updateVideoCue() {
  const segment = previewHoldsJobAudio() ? state.segments[state.activeIndex] : null;
  const name = segment?.speaker ? speakerName(segment.speaker) : null;
  $("video-cue").textContent = segment ? `${name ? `${name}：` : ""}${segment.text}` : "";
}
function setActive(index, follow) {
  if (index === state.activeIndex) return;
  for (const node of document.querySelectorAll(".is-active[data-index]")) {
    node.classList.remove("is-active");
    node.removeAttribute("aria-current");
  }
  state.activeIndex = index;
  updateVideoCue();
  if (index < 0) return;
  const row = $("segments").querySelector(`tr[data-index="${index}"]`);
  row?.classList.add("is-active");
  row?.setAttribute("aria-current", "true");
  $("timeline-lanes").querySelector(`.lane-block[data-index="${index}"]`)?.classList.add("is-active");
  if (follow && row) row.scrollIntoView({ block: "nearest" });
}
function syncPlayback(follow) {
  updateTransport();
  if (previewHoldsJobAudio() && state.segments.length) setActive(segmentIndexAt(audioEl().currentTime), follow);
}
function playbackLoop() {
  syncPlayback(true);
  if (!audioEl().paused) state.frame = requestAnimationFrame(playbackLoop);
}
function seek(seconds) {
  const audio = audioEl();
  if (!state.audio) return;
  audio.currentTime = Math.max(0, Math.min(seconds, timelineDuration()));
  syncPlayback(false);
}
function playMedia() {
  if (!state.audio || screenLocked()) return;
  audioEl().play().catch(() => { });
}
function togglePlay() {
  const audio = audioEl();
  if (audio.paused) playMedia();
  else audio.pause();
}
function bindMediaKeys() {
  if (!("mediaSession" in navigator)) return;
  navigator.mediaSession.setActionHandler("play", playMedia);
  navigator.mediaSession.setActionHandler("pause", () => audioEl().pause());
}
function bindPlayback() {
  const audio = audioEl();
  bindMediaKeys();
  audio.addEventListener("play", () => {
    if (screenLocked()) {
      audio.pause();
      return;
    }
    cancelAnimationFrame(state.frame);
    state.frame = requestAnimationFrame(playbackLoop);
  });
  audio.addEventListener("pause", () => {
    cancelAnimationFrame(state.frame);
    syncPlayback(false);
  });
  audio.addEventListener("seeked", () => syncPlayback(false));
  audio.addEventListener("loadedmetadata", () => {
    $("preview-panel").hidden = !hasVideo();
    refreshTimeline();
    renderCuePanel();
  });
  audio.addEventListener("error", () => {
    if (state.audio) setStatus("瀏覽器無法播放這個格式", "仍可送出辨識", "error");
  });
  audio.addEventListener("emptied", () => {
    if (state.loggingOut) return;
    $("preview-panel").hidden = true;
    updateTransport();
  });
  $("player-toggle").addEventListener("click", togglePlay);
  const tracks = $("tracks");
  const body = () => $("ruler").getBoundingClientRect();
  const seekToX = (clientX) => {
    const rect = body();
    if (rect.width > 0) seek(((clientX - rect.left) / rect.width) * timelineDuration());
  };
  let touch = null;
  tracks.addEventListener("pointerdown", (event) => {
    if (!state.audio || event.button !== 0 || !event.target.closest(".track-body")) return;
    if (event.pointerType === "touch") {
      touch = { id: event.pointerId, x: event.clientX, scrubbing: false };
      return;
    }
    event.preventDefault();
    tracks.setPointerCapture(event.pointerId);
    tracks.classList.add("is-scrubbing");
    seekToX(event.clientX);
  });
  tracks.addEventListener("pointermove", (event) => {
    if (touch?.id === event.pointerId) {
      if (!touch.scrubbing && Math.abs(event.clientX - touch.x) < TOUCH_SLOP_PX) return;
      touch.scrubbing = true;
      tracks.classList.add("is-scrubbing");
      seekToX(event.clientX);
    } else if (tracks.hasPointerCapture(event.pointerId)) {
      seekToX(event.clientX);
    }
  });
  const release = (event) => {
    if (tracks.hasPointerCapture(event.pointerId)) tracks.releasePointerCapture(event.pointerId);
    tracks.classList.remove("is-scrubbing");
    touch = null;
  };
  tracks.addEventListener("pointerup", (event) => {
    if (touch?.id === event.pointerId && !touch.scrubbing) seekToX(event.clientX);
    release(event);
  });
  tracks.addEventListener("pointercancel", release);
  const steps = {
    ArrowLeft: -SEEK_STEP_SECONDS,
    ArrowDown: -SEEK_STEP_SECONDS,
    ArrowRight: SEEK_STEP_SECONDS,
    ArrowUp: SEEK_STEP_SECONDS,
    PageDown: -SEEK_PAGE_SECONDS,
    PageUp: SEEK_PAGE_SECONDS,
  };
  tracks.addEventListener("keydown", (event) => {
    if (!state.audio || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.key in steps) seek(audio.currentTime + steps[event.key]);
    else if (event.key === "Home") seek(0);
    else if (event.key === "End") seek(timelineDuration());
    else return;
    event.preventDefault();
  });
  document.addEventListener("keydown", (event) => {
    if (event.code !== "Space" || event.repeat || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.target.closest("input, select, textarea, button, a, [contenteditable], dialog")) return;
    if (!state.audio || screenLocked()) return;
    event.preventDefault();
    togglePlay();
  });
  new ResizeObserver(() => {
    if (state.loggingOut) return;
    renderRuler();
    drawWaveform();
  }).observe(tracks);
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", drawWaveform);
}
function recordingSupported() {
  return window.isSecureContext && !!navigator.mediaDevices?.getUserMedia && "MediaRecorder" in window;
}
function showRecordingUnsupported() {
  if (window.isSecureContext) {
    setStatus("這個瀏覽器不支援錄音", "請改用上傳檔案", "error");
    announce("這個瀏覽器不支援錄音，請改用上傳檔案");
    return;
  }
  const detail = `請改用 HTTPS 網址開啟，或在電腦的 chrome://flags 搜尋 insecure origins，加入 ${location.origin}`;
  setStatus("瀏覽器只允許 HTTPS 或 localhost 錄音", detail, "error");
  announce(`瀏覽器只允許 HTTPS 或 localhost 錄音，${detail}`);
}
function bindRecorder() {
  $("record-btn").addEventListener("click", () => {
    if (!recordingSupported()) showRecordingUnsupported();
    else if (state.recording) stopRecording();
    else startRecording();
  });
  window.addEventListener("beforeunload", (event) => {
    if (!state.loggingOut && (state.recording || unsentRecording() || unsavedEdits() || newTokenShown())) event.preventDefault();
  });
}
function recordingName(type) {
  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  const ext = type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm";
  return `錄音-${stamp}.${ext}`;
}
async function startRecording() {
  if (state.uploading) return setStatus("上傳中，請等上傳完成再錄音", "", "error");
  if (unsentRecording()) return setStatus("錄音還沒送出", "請先按「辨識」送出，或按「關閉」放棄這段錄音", "error");
  let stream;
  $("record-btn").disabled = true;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (err) {
    setStatus(err?.name === "NotAllowedError" ? "沒有麥克風權限" : "無法開啟麥克風", "", "error");
    return;
  } finally {
    $("record-btn").disabled = false;
  }
  const preferred = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"].find((t) =>
    MediaRecorder.isTypeSupported(t),
  );
  const recorder = new MediaRecorder(stream, preferred ? { mimeType: preferred } : undefined);
  const chunks = [];
  const audioContext = new AudioContext();
  audioContext.resume().catch(() => { });
  const analyser = audioContext.createAnalyser();
  analyser.fftSize = 1024;
  audioContext.createMediaStreamSource(stream).connect(analyser);
  const samples = new Float32Array(analyser.fftSize);
  const startedAt = performance.now();
  const elapsed = () => (performance.now() - startedAt) / 1000;
  const maxSeconds = state.config?.max_audio_seconds ?? Infinity;
  const rec = { recorder, stream, audioContext, frame: 0 };
  state.recording = rec;
  const tick = () => {
    analyser.getFloatTimeDomainData(samples);
    let peak = 0;
    for (const v of samples) peak = Math.max(peak, Math.abs(v));
    $("level-fill").style.transform = `scaleX(${Math.min(1, peak * 1.5)})`;
    $("record-timer").textContent = clock(elapsed());
    rec.frame = requestAnimationFrame(tick);
  };
  recorder.addEventListener("dataavailable", (event) => {
    if (event.data.size) chunks.push(event.data);
    if (state.recording === rec && elapsed() + RECORD_SLICE_MS / 1000 >= maxSeconds) stopRecording();
  });
  recorder.addEventListener("stop", () => {
    const type = recorder.mimeType || preferred || "audio/webm";
    const blob = new Blob(chunks, { type });
    if (blob.size) {
      setAudio(blob, recordingName(type), elapsed());
      if (state.audio?.blob === blob) state.audio.recorded = true;
    }
    announce("錄音完成");
  });
  recorder.start(RECORD_SLICE_MS);
  tick();
  $("record-btn").setAttribute("aria-pressed", "true");
  $("record-label").textContent = "停止";
  $("rec-meter").hidden = false;
  updateSubmit();
  $("open-btn").classList.add("is-disabled");
  $("file-input").disabled = true;
  setStatus("錄音中", "");
}
function stopRecording() {
  const rec = state.recording;
  if (!rec) return;
  state.recording = null;
  cancelAnimationFrame(rec.frame);
  if (rec.recorder.state !== "inactive") rec.recorder.stop();
  rec.stream.getTracks().forEach((track) => track.stop());
  rec.audioContext.close();
  $("level-fill").style.transform = "scaleX(0)";
  $("record-btn").setAttribute("aria-pressed", "false");
  $("record-label").textContent = "錄音";
  $("rec-meter").hidden = true;
  updateSubmit();
  $("open-btn").classList.remove("is-disabled");
  $("file-input").disabled = false;
}
async function upload(...request) {
  try {
    return await sendFile(...request);
  } catch (err) {
    if (err.status !== 401 || !(await stillLoggedIn())) throw err;
    return sendFile(...request);
  }
}
async function sendFile(url, fields, file, name, onProgress) {
  await ensureService();
  return new Promise((resolve, reject) => {
    const body = new FormData();
    for (const [key, value] of Object.entries(fields)) body.append(key, value);
    body.append("file", file, name);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    for (const [name, value] of Object.entries(userHeader())) xhr.setRequestHeader(name, value);
    xhr.responseType = "json";
    xhr.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable) onProgress(event.loaded / event.total);
    });
    xhr.addEventListener("load", () => {
      const data = xhr.response || {};
      if (xhr.status >= 200 && xhr.status < 300) return resolve(data);
      const error = new Error(typeof data.detail === "string" ? data.detail : `上傳失敗（HTTP ${xhr.status}）`);
      error.status = xhr.status;
      reject(error);
    });
    xhr.addEventListener("error", () => {
      trust.at = 0;
      reportClientError("upload", "網路連線中斷", url);
      reject(new Error("網路連線中斷"));
    });
    xhr.send(body);
  });
}
function bindForm() {
  const form = $("transcribe-form");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const model = selectedModelId();
    if (!model) return setStatus("沒有可用的模型", "", "error");
    if (state.recording) return setStatus("請先停止錄音", "", "error");
    if (!(await editsSaved()) || state.uploading) return;
    const items = state.batch ? state.batch.map((file) => ({ blob: file, name: file.name })) : state.audio ? [state.audio] : [];
    if (!items.length) return setStatus("請先開啟音訊", "", "error");
    const fields = {
      model,
      speakers: selectedSpeakers(),
      punctuation: selectedPunctuation(),
      hotwords: selectedHotwords(),
    };
    const batch = items.length > 1;
    state.uploading = true;
    updateSubmit();
    if (fields.hotwords) {
      let problem = null;
      try {
        const count = await api("/api/hotwords/count", { method: "POST", body: { model, text: fields.hotwords } });
        if (count.tokens > count.limit) {
          const name = modelById(model)?.name ?? model;
          problem = [`熱詞太長：${count.tokens} 個 token，${name} 最多 ${count.limit} 個`, "請到「詞彙」刪減，或取消勾選熱詞"];
        }
      } catch (err) {
        problem = [err.message, ""];
      }
      if (problem) {
        state.uploading = false;
        updateSubmit();
        return setStatus(problem[0], problem[1], "error");
      }
    }
    setEta(0);
    let first = null;
    let skipped = 0;
    const failures = [];
    const remaining = [];
    for (const [i, item] of items.entries()) {
      const label = batch ? `上傳 ${i + 1}／${items.length}：${item.name}` : "上傳中";
      setStatus(label, "");
      try {
        const job = await upload("/api/jobs", fields, item.blob, item.name, (ratio) => {
          if (ratio < 1) {
            setStatus(label, `${Math.round(ratio * 100)}%`);
            setEta(ratio);
          } else {
            setStatus("解析音訊", batch ? item.name : "");
            setEta(null);
          }
        });
        state.blobs.set(job.id, item);
        if (!first) first = { job, item };
      } catch (err) {
        failures.push(batch ? `${item.name}：${err.message}` : err.message);
        remaining.push(item);
        if (!FILE_REJECTED_STATUSES.has(err.status)) {
          skipped = items.length - i - 1;
          remaining.push(...items.slice(i + 1));
          break;
        }
      }
    }
    state.uploading = false;
    updateSubmit();
    if (failures.length) {
      const sent = items.length - remaining.length;
      if (sent) setFiles(remaining.map((item) => item.blob));
      const failure = [...failures, ...(skipped ? [`後面 ${skipped} 個檔案沒有送出`] : [])].join("；");
      setStatus(failure, sent ? `已送出 ${sent} 個，沒送出的仍選著，可在「工作」查看已送出的` : "", "error");
      setEta(null);
      refreshJobs();
      return;
    }
    if (batch) {
      setAudio(first.item.blob, first.item.name);
      announce(`已送出 ${items.length} 個檔案`);
    }
    startJob(first.job, first.item.blob, false);
    applyServerPeaks(first.job, first.item.blob);
    refreshJobs();
  });
}
function startJob(job, blob, opened) {
  clearTimeout(state.pollTimer);
  state.job = {
    id: job.id,
    blob,
    modelName: modelById(job.model)?.name || job.model,
    filename: job.filename,
    audioSeconds: job.audio_seconds,
    status: job.status,
    done: false,
    mine: job.mine,
    sharing: job.sharing,
    sharingSaves: 0,
  };
  storageSet(STORAGE_KEYS.job, job.id);
  clearResult();
  renderAccess();
  if (state.config.sharing && job.mine) loadPeople();
  setGridEmpty(job.status === "queued" || job.status === "running" ? "辨識中…" : "");
  renderJob(job, opened);
  renderJobs();
  if (!opened) announce("已送出");
  if (job.status === "queued" || job.status === "running") state.pollTimer = setTimeout(pollJob, JOB_POLL_MS);
}
async function pollJob() {
  const current = state.job;
  if (!current || trust.refused) return;
  if (loginOpen() || state.leaving) {
    state.pollTimer = setTimeout(pollJob, JOB_POLL_MS);
    return;
  }
  let res = null;
  let job = null;
  try {
    res = await send(`/api/jobs/${encodeURIComponent(current.id)}`, { headers: userHeader() });
    if (res.ok) job = await res.json();
  } catch {
    job = null;
  }
  if (state.job !== current || trust.refused) return;
  if (state.uploading || state.leaving) {
    state.pollTimer = setTimeout(pollJob, JOB_POLL_MS);
    return;
  }
  if (res?.status === 404) {
    showJobError("找不到這個工作，可能已過期或伺服器已重新啟動");
    return;
  }
  if (res?.status === 401) {
    await stillLoggedIn();
    if (state.job === current) state.pollTimer = setTimeout(pollJob, JOB_POLL_MS);
    return;
  }
  if (!job) {
    setStatus("連線中斷", "稍後重試", "error");
    state.pollTimer = setTimeout(pollJob, JOB_POLL_MS * 3);
    return;
  }
  renderJob(job, false);
  if (job.status === "queued" || job.status === "running") {
    state.pollTimer = setTimeout(pollJob, JOB_POLL_MS);
  } else {
    refreshJobs();
  }
}
function renderMeta(job) {
  const meta = [
    ["檔案", job.filename],
    ["模型", state.job.modelName],
    ["長度", timecode(job.audio_seconds)],
  ];
  if (job.result) {
    const ratio = job.result.processing_seconds / Math.max(job.result.audio_seconds, 0.001);
    meta.push(["處理", `${duration(job.result.processing_seconds)}（音長的 ${ratio.toFixed(2)} 倍）`]);
    meta.push(["段數", String(job.result.segments.length)]);
    if (job.result.speakers?.length) meta.push(["說話者", String(job.result.speakers.length)]);
  }
  const punctuationError = job.result?.punctuation_error;
  meta.push(["標點", job.punctuation ? (punctuationError ? "失敗" : "開") : "關", punctuationError ?? ""]);
  if (job.hotwords !== null) meta.push(["熱詞", job.hotwords ? `${job.hotwords.length} 字` : "無", job.hotwords]);
  if (!job.mine) meta.push(["送出者", job.owner.name]);
  renderProps($("result-meta"), meta);
  $("meta-empty").hidden = true;
}
function renderJob(job, opened) {
  state.job.audioSeconds = job.audio_seconds;
  state.job.status = job.status;
  if (!state.job.sharingSaves) state.job.sharing = job.sharing;
  renderSharing();
  renderMeta(job);
  const active = job.status === "queued" || job.status === "running";
  $("cancel-btn").hidden = !active || !(job.mine || state.config.user.admin);
  setEta(null);
  switch (job.status) {
    case "queued":
      setStatus("排隊中", job.jobs_ahead > 0 ? `前面 ${job.jobs_ahead} 筆` : "即將開始", "busy");
      break;
    case "running": {
      if (!job.stage && state.config?.hardware?.state === "tuning") {
        setStatus("等待自動調校", "", "busy");
        break;
      }
      const line = STAGE_LABELS[job.stage] || "處理中";
      const elapsed = job.stage_elapsed_seconds ?? 0;
      let detail = "";
      if (job.stage === "preparing") {
        detail = "第一次使用需下載模型";
      } else if (job.stage === "transcribing") {
        if (job.progress !== null && job.progress !== undefined) {
          detail = `${Math.round(job.progress * 100)}%  ${clock(elapsed)}`;
          setEta(job.progress);
        } else if (job.estimated_seconds) {
          detail =
            elapsed > job.estimated_seconds
              ? `${clock(elapsed)}，已超過預估的 ${clock(job.estimated_seconds)}`
              : `${clock(elapsed)} / 約 ${clock(job.estimated_seconds)}`;
          setEta(Math.min(elapsed / job.estimated_seconds, 0.97));
        } else {
          detail = clock(elapsed);
        }
        if (job.speakers_progress !== undefined) detail += `  說話者 ${Math.round(job.speakers_progress * 100)}%`;
      } else if (job.stage === "diarizing" && job.speakers_progress !== undefined) {
        detail = `${Math.round(job.speakers_progress * 100)}%`;
        setEta(job.speakers_progress);
      }
      setStatus(line, detail, "busy");
      break;
    }
    case "succeeded":
      state.job.done = true;
      updateSubmit();
      setStatus(opened ? "已開啟" : "完成", `${job.filename}，${job.result.segments.length} 段`);
      renderTranscript(job);
      announce(opened ? `已開啟 ${job.filename}` : `辨識完成，共 ${job.result.segments.length} 段`);
      break;
    case "failed":
      showJobError(job.error || "辨識失敗");
      break;
    case "cancelled":
      showJobError("已取消");
      break;
  }
}
function showJobError(message) {
  clearTimeout(state.pollTimer);
  if (state.job) state.job.done = true;
  updateSubmit();
  $("cancel-btn").hidden = true;
  setEta(null);
  setStatus(message, "", "error");
  setGridEmpty(message);
}
function bindCancel() {
  twoStepButton($("cancel-btn"), "確定取消", async () => {
    if (!state.job) return;
    try {
      await api(`/api/jobs/${encodeURIComponent(state.job.id)}`, { method: "DELETE" });
      showJobError("已取消");
      refreshJobs();
    } catch (err) {
      $("status-detail").textContent = err.message;
      announce(err.message);
    }
  });
}
function setGridEmpty(message) {
  const node = $("grid-empty");
  node.textContent = message;
  node.hidden = !message;
}
function clearResult() {
  state.result = null;
  state.revision = 0;
  state.segments = [];
  setSpeakers([]);
  state.activeIndex = -1;
  state.selected = -1;
  state.caret = null;
  state.history = { past: [], future: [] };
  state.find = { matches: [], current: -1 };
  $("segments").replaceChildren();
  $("fulltext").textContent = "";
  $("segment-count").textContent = "";
  $("copy-btn").disabled = true;
  $("find-btn").disabled = true;
  closeFind();
  $("speaker-list").replaceChildren();
  $("speaker-list").dataset.key = "";
  $("speakers-empty").hidden = false;
  $("speakers-error").hidden = true;
  for (const fmt of EXPORT_FORMATS) {
    const link = $(`dl-${fmt}`);
    link.removeAttribute("href");
    link.setAttribute("aria-disabled", "true");
  }
  $("burn-btn").disabled = true;
  updateHistoryButtons();
  updateVideoCue();
  renderLanes();
  updateRelink();
}
function fullText(result) {
  if (!result.segments.length) return result.text;
  if (!state.speakers.length) return result.segments.map((s) => s.text).join("\n");
  const blocks = [];
  let previous;
  for (const segment of result.segments) {
    if (blocks.length && segment.speaker === previous) blocks.at(-1).push(segment.text);
    else blocks.push([`${speakerName(segment.speaker) ?? ""}：${segment.text}`]);
    previous = segment.speaker;
  }
  return blocks.map((lines) => lines.join("\n")).join("\n\n");
}
function finished() {
  return !!state.result && !!state.job?.done && state.job.status === "succeeded";
}
function editable() {
  return finished() && state.job.mine;
}
function renderAccess() {
  const { mine } = state.job;
  for (const id of OWNER_ONLY_CONTROLS) $(id).hidden = !mine;
  $("find-btn").textContent = mine ? "尋找取代" : "尋找";
  $("cue-empty").textContent = mine ? "點選一段字幕" : "只有送出這個工作的人能修改字幕";
}
function segmentRow(index) {
  const row = el("tr", "");
  row.dataset.index = String(index);
  const start = el("button", "cue-time");
  start.type = "button";
  const startCell = el("td", "c-time");
  startCell.append(start);
  const textCell = el("td", "cue-text");
  textCell.append(cueEditor(index));
  row.append(el("td", "c-num", String(index + 1)), startCell, el("td", "c-time cue-end"), el("td", "c-spk"), textCell);
  row.addEventListener("click", (event) => {
    selectSegment(index);
    if (!event.target.closest("[contenteditable]") && previewHoldsJobAudio()) playSegment(index);
  });
  row.addEventListener("focusin", () => selectSegment(index));
  return row;
}
function fillRow(row, segment) {
  const start = row.querySelector(".cue-time");
  start.textContent = timecode(segment.start);
  start.setAttribute("aria-label", `第 ${Number(row.dataset.index) + 1} 段，從 ${clock(segment.start)} 開始`);
  row.querySelector(".cue-end").textContent = timecode(segment.end);
  const speakerCell = row.querySelector(".c-spk");
  if (segment.speaker) {
    row.dataset.speakerColor = speakerColor(segment.speaker);
    const tag = speakerCell.firstElementChild ?? speakerCell.appendChild(el("span", "cue-speaker"));
    tag.textContent = speakerName(segment.speaker);
    tag.dataset.speakerTag = segment.speaker;
  } else {
    delete row.dataset.speakerColor;
    speakerCell.replaceChildren();
  }
  const editor = row.querySelector(".cue-edit");
  if (document.activeElement !== editor && !("unsaved" in editor.dataset) && editor.textContent !== segment.text) editor.textContent = segment.text;
}
function renderRows() {
  const rows = $("segments");
  const existing = rows.children;
  let refocus = null;
  if (existing.length !== state.segments.length) {
    const focused = document.activeElement;
    const focusRow = focused?.closest?.("tr[data-index]")?.dataset.index;
    const focusClass = focused?.classList?.contains("cue-edit") ? ".cue-edit" : focused?.classList?.contains("cue-time") ? ".cue-time" : null;
    rows.replaceChildren(...state.segments.map((_, index) => segmentRow(index)));
    if (focusRow !== undefined && focusClass) refocus = `tr[data-index="${focusRow}"] ${focusClass}`;
  }
  state.segments.forEach((segment, index) => fillRow(existing[index], segment));
  if (refocus) rows.querySelector(refocus)?.focus();
  for (const row of rows.querySelectorAll(".is-active, .is-selected")) row.classList.remove("is-active", "is-selected");
  rows.querySelector(`tr[data-index="${state.activeIndex}"]`)?.classList.add("is-active");
  rows.querySelector(`tr[data-index="${state.selected}"]`)?.classList.add("is-selected");
}
function renderTranscript(job) {
  const { result } = job;
  state.result = result;
  state.revision = result.revision;
  state.segments = result.segments;
  setSpeakers(result.speakers ?? []);
  if (state.selected >= state.segments.length) state.selected = state.segments.length - 1;
  if (state.activeIndex >= state.segments.length) state.activeIndex = -1;
  renderSpeakers(result);
  renderRows();
  $("sub-grid").classList.toggle("no-speakers", !state.speakers.length);
  const text = fullText(result);
  $("fulltext").textContent = text || "（沒有辨識到語音）";
  $("segment-count").textContent = `${result.segments.length} 段`;
  $("copy-btn").disabled = !text;
  $("find-btn").disabled = !result.segments.length;
  if (result.segments.length) $("grid-empty").hidden = true;
  else setGridEmpty("沒有辨識到語音");
  for (const fmt of EXPORT_FORMATS) {
    const link = $(`dl-${fmt}`);
    link.href = `/api/jobs/${encodeURIComponent(job.id)}/export/${fmt}`;
    link.removeAttribute("aria-disabled");
  }
  $("burn-btn").disabled = !result.segments.length;
  renderMeta(job);
  applyView(storageGet(STORAGE_KEYS.view) === "full" ? "full" : "segments");
  if (!$("find-bar").hidden) updateMatches();
  renderLanes();
  updateVideoCue();
  updateRelink();
  syncPlayback(false);
}
function playSegment(index) {
  seek(state.segments[index].start);
  playMedia();
}
function selectSegment(index, scroll) {
  if (index === state.selected && !scroll) return;
  state.selected = index;
  for (const node of document.querySelectorAll(".is-selected[data-index]")) node.classList.remove("is-selected");
  const row = $("segments").querySelector(`tr[data-index="${index}"]`);
  row?.classList.add("is-selected");
  $("timeline-lanes").querySelector(`.lane-block[data-index="${index}"]`)?.classList.add("is-selected");
  if (scroll && row) row.scrollIntoView({ block: "nearest" });
  renderCuePanel();
}
function cueEditor(index) {
  const node = el("span", "cue-edit");
  if (!state.job.mine) return node;
  node.contentEditable = "plaintext-only";
  node.spellcheck = false;
  node.setAttribute("role", "textbox");
  node.setAttribute("aria-label", `第 ${index + 1} 段文字`);
  node.addEventListener("keydown", async (event) => {
    if (event.isComposing) return;
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      rememberCaret();
      node.blur();
      await settle();
      splitCue();
    } else if (event.key === "Enter") {
      event.preventDefault();
      node.blur();
    } else if (event.key === "Escape") {
      node.textContent = state.segments[index].text;
      node.blur();
    }
  });
  node.addEventListener("blur", () => saveSegmentText(index, node));
  return node;
}
function rememberCaret() {
  const selection = getSelection();
  const editor = selection?.anchorNode && (selection.anchorNode.nodeType === Node.TEXT_NODE ? selection.anchorNode.parentElement : selection.anchorNode)?.closest?.(".cue-edit");
  if (!editor) return;
  const index = Number(editor.closest("tr[data-index]").dataset.index);
  const offset =
    selection.anchorNode.nodeType === Node.TEXT_NODE
      ? selection.anchorOffset
      : selection.anchorOffset === 0
        ? 0
        : editor.textContent.length;
  state.caret = { index, offset, text: editor.textContent };
}
function settle() {
  return state.pendingSave ?? Promise.resolve();
}
function changedEditor() {
  const focused = document.activeElement;
  if (!focused?.classList.contains("cue-edit")) return null;
  const index = Number(focused.closest("tr[data-index]").dataset.index);
  return focused.textContent !== state.segments[index]?.text ? focused : null;
}
function unsavedEdits() {
  return !!changedEditor() || state.saving || !!$("segments").querySelector(".cue-edit[data-unsaved]");
}
async function editsSaved() {
  await settle();
  const editor = $("segments").querySelector(".cue-edit[data-unsaved]");
  if (!editor) return true;
  const number = Number(editor.closest("tr[data-index]").dataset.index) + 1;
  setStatus(`第 ${number} 段的修改還沒儲存`, "請先點那一段改好，或在那一段按 Esc 放棄修改", "error");
  return false;
}
function saveSegmentText(index, node) {
  const saved = state.segments[index]?.text;
  if (saved === undefined || !editable()) return Promise.resolve();
  const typed = () => node.textContent.replace(/\s+/g, " ").trim();
  const text = typed();
  if (!text || text === saved) {
    node.textContent = saved;
    delete node.dataset.unsaved;
    return Promise.resolve();
  }
  node.dataset.unsaved = "";
  const limit = state.config.max_text_length;
  if (text.length > limit) {
    setStatus(`第 ${index + 1} 段沒有儲存：最多 ${limit} 個字`, `目前 ${text.length} 個字，請縮短後再離開`, "error");
    return Promise.resolve();
  }
  const jobId = state.job.id;
  const saving = settle()
    .then(() => {
      if (state.job?.id !== jobId || !node.isConnected || state.segments[index]?.text !== saved) {
        setStatus(`第 ${index + 1} 段的修改沒有儲存：字幕剛才有變動`, "請確認那一段的內容後再改一次", "error");
        return false;
      }
      const draft = currentDraft();
      draft.segments[index].text = text;
      return commit(draft, `已更新第 ${index + 1} 段`);
    })
    .then((ok) => {
      if (!ok || typed() !== text) return;
      delete node.dataset.unsaved;
      if (node.isConnected && document.activeElement !== node) node.textContent = state.segments[index].text;
    })
    .finally(() => {
      if (state.pendingSave === saving) state.pendingSave = null;
    });
  state.pendingSave = saving;
  return saving;
}
function currentDraft() {
  return {
    segments: state.segments.map((s) => ({ start: s.start, end: s.end, text: s.text, speaker: s.speaker })),
    speakers: state.result.speakers
      ? state.speakers.map((s) => ({ id: s.id, name: s.name, voice_id: s.voice_id, similarity: s.similarity }))
      : null,
  };
}
async function reloadResult() {
  const job = await api(`/api/jobs/${encodeURIComponent(state.job.id)}`);
  if (state.job?.id === job.id && job.result) renderTranscript(job);
}
async function saveDraft(draft, message) {
  if (state.saving) {
    setStatus("上一個修改還在儲存，請稍候", "", "error");
    return false;
  }
  const { id: jobId, filename } = state.job;
  state.saving = true;
  try {
    const job = await api(`/api/jobs/${encodeURIComponent(jobId)}/transcript`, {
      method: "PUT",
      body: { revision: state.revision, segments: draft.segments, speakers: draft.speakers },
    });
    if (state.job?.id !== jobId) return false;
    renderTranscript(job);
    if (message) {
      setStatus(message, "");
      announce(message);
    }
    return true;
  } catch (err) {
    if (state.job?.id !== jobId) {
      setStatus(`「${filename}」的修改沒有儲存：${err.message}`, "", "error");
      announce(`「${filename}」的修改沒有儲存：${err.message}`);
      return false;
    }
    if (err.status === 409) {
      state.history = { past: [], future: [] };
      updateHistoryButtons();
      await reloadResult().catch(() => { });
    }
    setStatus(`無法儲存：${err.message}`, "", "error");
    announce(`無法儲存：${err.message}`);
    return false;
  } finally {
    state.saving = false;
  }
}
function remember(before) {
  state.history.past.push(before);
  if (state.history.past.length > HISTORY_LIMIT) state.history.past.shift();
  state.history.future = [];
  updateHistoryButtons();
}
async function commit(draft, message) {
  const before = currentDraft();
  if (!(await saveDraft(draft, message))) return false;
  remember(before);
  return true;
}
function withCurrentVoices(draft) {
  if (!draft.speakers) return draft;
  const current = new Map(state.speakers.map((s) => [s.id, s]));
  const speakers = draft.speakers.map((s) => {
    const now = current.get(s.id);
    return now ? { ...s, voice_id: now.voice_id, similarity: now.similarity } : s;
  });
  return { ...draft, speakers };
}
async function undo() {
  if (!(await editsSaved())) return;
  const history = state.history;
  if (!history.past.length || !editable()) return;
  const before = currentDraft();
  const draft = history.past.pop();
  if (await saveDraft(withCurrentVoices(draft), "已復原")) history.future.push(before);
  else history.past.push(draft);
  updateHistoryButtons();
}
async function redo() {
  if (!(await editsSaved())) return;
  const history = state.history;
  if (!history.future.length || !editable()) return;
  const before = currentDraft();
  const draft = history.future.pop();
  if (await saveDraft(withCurrentVoices(draft), "已重做")) history.past.push(before);
  else history.future.push(draft);
  updateHistoryButtons();
}
function updateHistoryButtons() {
  $("undo-btn").disabled = !state.history.past.length;
  $("redo-btn").disabled = !state.history.future.length;
}
function renderCuePanel() {
  const segment = state.segments[state.selected];
  const shown = editable() && !!segment;
  $("cue-form").hidden = !shown;
  $("cue-empty").hidden = shown;
  $("cue-number").textContent = shown ? `#${state.selected + 1}` : "";
  if (!shown) return;
  if (document.activeElement !== $("cue-start")) $("cue-start").value = timecode(segment.start);
  if (document.activeElement !== $("cue-end")) $("cue-end").value = timecode(segment.end);
  const withSpeakers = !!state.result.speakers;
  const select = $("cue-speaker");
  select.hidden = !withSpeakers;
  $("cue-speaker-add").hidden = withSpeakers;
  if (withSpeakers) {
    select.replaceChildren(...state.speakers.map((s) => new Option(s.name, s.id)), new Option("新增說話者", NEW_SPEAKER));
    select.value = segment.speaker;
  }
  const linked = previewHoldsJobAudio();
  $("cue-start-now").disabled = !linked;
  $("cue-end-now").disabled = !linked;
  $("cue-merge").disabled = state.selected >= state.segments.length - 1;
}
async function setCueTime(which, seconds) {
  await settle();
  const index = state.selected;
  const segment = state.segments[index];
  if (!segment) return;
  const value = Math.round(seconds * 100) / 100;
  const start = which === "start" ? value : segment.start;
  const end = which === "end" ? value : segment.end;
  if (!Number.isFinite(value) || start < 0 || end > state.job.audioSeconds + 0.01 || end <= start) {
    setStatus("時間不正確：結束必須晚於開始，而且不能超過音訊長度", "", "error");
    renderCuePanel();
    return;
  }
  if (start === segment.start && end === segment.end) return;
  const draft = currentDraft();
  const moved = { ...draft.segments[index], start, end };
  draft.segments[index] = moved;
  draft.segments.sort((a, b) => a.start - b.start);
  if (await commit(draft, `已調整第 ${index + 1} 段的時間`)) selectSegment(draft.segments.indexOf(moved), true);
  else renderCuePanel();
}
function newSpeaker(draft) {
  const taken = [...draft.speakers.map((s) => s.id), ...state.result.voiceprint_speakers];
  const next = Math.max(0, ...taken.map((id) => Number(id.slice(1)))) + 1;
  const speaker = { id: `S${next}`, name: `說話者 ${next}`, voice_id: null, similarity: null };
  draft.speakers.push(speaker);
  return speaker;
}
async function setCueSpeaker(value) {
  await settle();
  const index = state.selected;
  if (!state.segments[index]) return;
  const draft = currentDraft();
  const speaker = value === NEW_SPEAKER ? newSpeaker(draft) : draft.speakers.find((s) => s.id === value);
  draft.segments[index].speaker = speaker.id;
  if (!(await commit(draft, `第 ${index + 1} 段改為「${speaker.name}」`))) renderCuePanel();
}
async function labelSpeakers() {
  await settle();
  const draft = currentDraft();
  if (draft.speakers) return;
  draft.speakers = [];
  const speaker = newSpeaker(draft);
  for (const segment of draft.segments) segment.speaker = speaker.id;
  await commit(draft, `已加上說話者，每段先標成「${speaker.name}」`);
}
async function splitCue() {
  if (!(await editsSaved())) return;
  const index = state.selected;
  const segment = state.segments[index];
  if (!segment) return;
  const text = segment.text;
  const now = previewHoldsJobAudio() ? audioEl().currentTime : null;
  const inside = now !== null && now > segment.start + SPLIT_MARGIN_SECONDS && now < segment.end - SPLIT_MARGIN_SECONDS;
  const span = segment.end - segment.start;
  let offset = state.caret?.index === index && state.caret.text === text ? state.caret.offset : null;
  if (offset === null) {
    const at = inside ? now : segment.start + span / 2;
    offset = Math.round((text.length * (at - segment.start)) / span);
  }
  while (offset < text.length && LEADING_MARKS.test(text[offset])) offset += 1;
  const head = text.slice(0, offset).trim();
  const tail = text.slice(offset).trim();
  if (!head || !tail) {
    setStatus("分割點兩邊都要有文字", "把文字游標放在要分開的位置，再按「分割」或 Ctrl+Enter", "error");
    return;
  }
  const time = Math.round((inside ? now : segment.start + (span * offset) / text.length) * 100) / 100;
  if (time <= segment.start || time >= segment.end) {
    setStatus("這一段太短，無法分割", "", "error");
    return;
  }
  const draft = currentDraft();
  const original = draft.segments[index];
  draft.segments.splice(index, 1, { ...original, end: time, text: head }, { ...original, start: time, text: tail });
  if (await commit(draft, `已把第 ${index + 1} 段分成兩段`)) {
    state.caret = null;
    selectSegment(index + 1, true);
  }
}
async function mergeCue() {
  if (!(await editsSaved())) return;
  const index = state.selected;
  const a = state.segments[index];
  const b = state.segments[index + 1];
  if (!a || !b) return;
  const joiner = /[A-Za-z0-9]$/.test(a.text) && /^[A-Za-z0-9]/.test(b.text) ? " " : "";
  const text = a.text + joiner + b.text;
  if (text.length > state.config.max_text_length) {
    setStatus(`合併後超過 ${state.config.max_text_length} 個字`, "", "error");
    return;
  }
  const draft = currentDraft();
  draft.segments.splice(index, 2, { ...draft.segments[index], end: Math.max(a.end, b.end), text });
  if (await commit(draft, `已合併第 ${index + 1}、${index + 2} 段`)) selectSegment(index, true);
}
async function deleteCue() {
  if (!(await editsSaved())) return;
  const index = state.selected;
  if (!state.segments[index]) return;
  const draft = currentDraft();
  draft.segments.splice(index, 1);
  if (await commit(draft, `已刪除第 ${index + 1} 段，可按「復原」還原`)) {
    selectSegment(Math.min(index, draft.segments.length - 1), true);
  }
}
async function mergeSpeaker(from, into) {
  await settle();
  const fromName = speakerName(from);
  const intoName = speakerName(into);
  const draft = currentDraft();
  for (const segment of draft.segments) if (segment.speaker === from) segment.speaker = into;
  draft.speakers = draft.speakers.filter((s) => s.id !== from);
  await commit(draft, `已把「${fromName}」併入「${intoName}」`);
}
function bindCueEditor() {
  document.addEventListener("selectionchange", () => {
    const anchor = getSelection()?.anchorNode;
    const node = anchor?.nodeType === Node.TEXT_NODE ? anchor.parentElement : anchor;
    if (node?.closest?.(".cue-edit")) rememberCaret();
  });
  for (const which of ["start", "end"]) {
    const input = $(`cue-${which}`);
    const apply = () => {
      const seconds = parseTimecode(input.value);
      if (Number.isNaN(seconds)) {
        setStatus("時間格式是 時:分:秒.百分秒，例如 0:01:23.45", "", "error");
        renderCuePanel();
        return;
      }
      setCueTime(which, seconds);
    };
    input.addEventListener("change", apply);
    input.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        input.value = timecode(state.segments[state.selected][which]);
        input.blur();
      }
    });
    $(`cue-${which}-now`).addEventListener("click", () => setCueTime(which, audioEl().currentTime));
  }
  $("cue-speaker").addEventListener("change", (event) => setCueSpeaker(event.target.value));
  $("cue-speaker-add").addEventListener("click", labelSpeakers);
  $("cue-split").addEventListener("click", splitCue);
  $("cue-merge").addEventListener("click", mergeCue);
  $("cue-delete").addEventListener("click", deleteCue);
  $("undo-btn").addEventListener("click", undo);
  $("redo-btn").addEventListener("click", redo);
  document.addEventListener("keydown", (event) => {
    if (!(event.ctrlKey || event.metaKey) || event.altKey || screenLocked()) return;
    const key = event.key.toLowerCase();
    if (key === "f" && finished() && state.segments.length && !document.querySelector("dialog[open]")) {
      event.preventDefault();
      openFind();
      return;
    }
    if (event.target.closest("input, textarea, [contenteditable], dialog")) return;
    if (key === "z" && !event.shiftKey) {
      event.preventDefault();
      undo();
    } else if (key === "y" || (key === "z" && event.shiftKey)) {
      event.preventDefault();
      redo();
    }
  });
}
function renderSpeakers(result) {
  const notice = $("speakers-error");
  const message = result.speakers_error && !result.speakers ? `${result.speakers_error}（字幕不受影響）` : "";
  notice.textContent = message;
  notice.hidden = !message;
  $("speakers-empty").hidden = !!state.speakers.length || !!message;
  const list = $("speaker-list");
  const key = JSON.stringify(state.speakers.map((s) => s.id));
  if (list.dataset.key !== key) {
    list.dataset.key = key;
    list.replaceChildren(...state.speakers.map(speakerItem));
  }
  const voiced = new Set(result.voiceprint_speakers);
  const items = [...list.children];
  state.speakers.forEach((speaker, index) => updateSpeakerItem(items[index], speaker, voiced.has(speaker.id)));
}
let filledMerge = null;
function emptyMerge(merge) {
  merge.replaceChildren(new Option("併入…", ""));
}
function fillMerge(merge, speakerId) {
  if (merge.options.length > 1) return;
  if (filledMerge && filledMerge !== merge) emptyMerge(filledMerge);
  filledMerge = merge;
  merge.append(...state.speakers.filter((s) => s.id !== speakerId).map((s) => new Option(s.name, s.id)));
}
function mergeSelect(speakerId) {
  const merge = el("select", "speaker-merge");
  merge.hidden = state.speakers.length < 2;
  emptyMerge(merge);
  for (const type of ["pointerdown", "focus", "keydown"]) {
    merge.addEventListener(type, () => fillMerge(merge, speakerId));
  }
  merge.addEventListener("change", () => {
    const into = merge.value;
    merge.value = "";
    if (into) mergeSpeaker(speakerId, into);
  });
  return merge;
}
function speakerItem(speaker) {
  const item = el("li", "speaker-item");
  item.dataset.speakerId = speaker.id;
  item.dataset.speakerColor = speakerColor(speaker.id);
  const swatch = el("span", "swatch");
  swatch.setAttribute("aria-hidden", "true");
  const input = el("input", "speaker-name");
  input.type = "text";
  if (state.config.speakers) input.maxLength = state.config.speakers.max_name_length;
  input.autocomplete = "off";
  input.spellcheck = false;
  input.enterKeyHint = "done";
  input.readOnly = !state.job.mine;
  if (state.job.mine) input.title = "點一下改名";
  input.setAttribute("aria-label", `第 ${speaker.id.slice(1)} 位說話者的名字`);
  const status = el("span", "speaker-status");
  input.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    if (event.key === "Enter") {
      event.preventDefault();
      input.blur();
    } else if (event.key === "Escape") {
      input.value = input.dataset.saved;
      input.blur();
    }
  });
  input.addEventListener("change", () => saveSpeakerName(speaker.id, input, status));
  const remember = el("button", "link-btn speaker-remember", REMEMBER_LABEL);
  remember.type = "button";
  remember.title = "存進語者庫，之後自動認出";
  remember.addEventListener("click", () => rememberVoice(speaker.id, input, status, remember));
  const line = el("span", "speaker-line");
  line.append(el("span", "speaker-meta"), el("span", "speaker-badge"));
  if (state.job.mine) line.append(mergeSelect(speaker.id));
  line.append(remember);
  item.append(swatch, input, line, status);
  return item;
}
function updateSpeakerItem(item, speaker, voiced) {
  const input = item.querySelector(".speaker-name");
  input.dataset.saved = speaker.name;
  if (document.activeElement !== input) input.value = speaker.name;
  item.querySelector(".speaker-meta").textContent = clock(speaker.seconds);
  const badge = item.querySelector(".speaker-badge");
  if (speaker.voice_id && speaker.similarity !== null) {
    badge.textContent = "已認出";
    badge.title = `相似度 ${speaker.similarity.toFixed(2)}`;
  } else {
    badge.textContent = speaker.voice_id ? "已記住" : "";
    badge.removeAttribute("title");
  }
  item.querySelector(".speaker-remember").hidden = !state.job.mine || !voiced;
  const merge = item.querySelector(".speaker-merge");
  if (!merge) return;
  merge.setAttribute("aria-label", `把 ${speaker.name} 併入其他說話者`);
  if (merge.options.length < 2) return;
  emptyMerge(merge);
  fillMerge(merge, speaker.id);
}
function applySpeakerUpdate(job, before) {
  if (state.job?.id !== job.id || !job.result) return;
  const jumped = job.result.revision > state.revision + 1;
  renderTranscript(job);
  if (jumped) {
    state.history = { past: [], future: [] };
    updateHistoryButtons();
  } else if (before) {
    remember(before);
  }
}
function setSpeakerStatus(status, message, tone) {
  status.textContent = message;
  if (tone) status.dataset.tone = tone;
  else delete status.dataset.tone;
  if (tone === "error") announce(message);
}
function saveSpeakerName(speakerId, input, status) {
  const name = input.value.trim();
  if (!name || name === input.dataset.saved) {
    input.value = input.dataset.saved;
    return Promise.resolve(true);
  }
  setSpeakerStatus(status, "儲存中…");
  const jobId = state.job.id;
  let before = null;
  const saving = settle()
    .then(() => {
      if (state.job?.id === jobId) before = currentDraft();
      return api(`/api/jobs/${encodeURIComponent(jobId)}/speakers/${encodeURIComponent(speakerId)}`, {
        method: "PATCH",
        body: { name },
      });
    })
    .then((job) => {
      applySpeakerUpdate(job, before);
      setSpeakerStatus(status, "");
      announce(`已改名為 ${name}`);
      return true;
    })
    .catch((err) => {
      setSpeakerStatus(status, `無法改名：${err.message}`, "error");
      return false;
    })
    .finally(() => {
      nameSaves.delete(input);
      if (state.pendingSave === saving) state.pendingSave = null;
    });
  nameSaves.set(input, saving);
  state.pendingSave = saving;
  return saving;
}
async function rememberVoice(speakerId, input, status, button) {
  if (nameSaves.has(input) && !(await nameSaves.get(input))) return;
  if (input.value.trim() !== input.dataset.saved && !(await saveSpeakerName(speakerId, input, status))) return;
  const body = { job_id: state.job.id, speaker_id: speakerId };
  if (button.dataset.confirmFor === input.dataset.saved) body.confirm = true;
  delete button.dataset.confirmFor;
  button.textContent = REMEMBER_LABEL;
  button.disabled = true;
  setSpeakerStatus(status, "記住中…");
  const saving = settle()
    .then(() => api("/api/voices", { method: "POST", body }))
    .then((data) => {
      applySpeakerUpdate(data.job);
      const message =
        data.voice.samples > 1 ? `已記住「${data.voice.name}」（第 ${data.voice.samples} 次）` : `已記住「${data.voice.name}」`;
      setSpeakerStatus(status, message);
      announce(message);
      loadVoices();
    })
    .catch((err) => {
      setSpeakerStatus(status, err.message, "error");
      if (err.confirmable) {
        button.dataset.confirmFor = input.dataset.saved;
        button.textContent = REMEMBER_ANYWAY_LABEL;
        return;
      }
      input.focus();
      input.select();
    })
    .finally(() => {
      button.disabled = false;
      if (button.dataset.confirmFor !== undefined) button.focus();
      if (state.pendingSave === saving) state.pendingSave = null;
    });
  state.pendingSave = saving;
  await saving;
}
async function loadVoices() {
  try {
    const data = await api("/api/voices");
    renderVoices(data.voices);
  } catch (err) {
    $("voices-status").textContent = `無法讀取語者庫：${err.message}`;
  }
}
function renderVoices(voices) {
  $("voices-summary").textContent = voices.length ? String(voices.length) : "";
  $("voices-empty").hidden = voices.length > 0;
  $("voice-list").replaceChildren(...voices.map(voiceItem));
}
function voiceItem(voice) {
  const item = el("li", "voice-item");
  const updated = new Date(voice.updated_at * 1000).toLocaleString("zh-TW");
  const by = voice.owner.id === state.config.user.id ? "" : `　${voice.owner.name}`;
  const meta = voice.outdated ? "舊版聲紋，不會用來認人；請重新按一次「記住聲音」" : `${voice.samples} 次　${updated}${by}`;
  item.append(el("span", "voice-name", voice.name), el("span", voice.outdated ? "voice-meta is-outdated" : "voice-meta", meta));
  if (!voice.removable) return item;
  const remove = el("button", "link-btn danger", "刪除");
  remove.type = "button";
  remove.setAttribute("aria-label", `刪除 ${voice.name} 的聲紋`);
  twoStepButton(remove, "確定刪除", () => forgetVoice(voice));
  item.append(remove);
  return item;
}
async function forgetVoice(voice) {
  const status = $("voices-status");
  try {
    const data = await api(`/api/voices/${encodeURIComponent(voice.id)}`, { method: "DELETE" });
    renderVoices(data.voices);
    status.textContent = `已刪除「${voice.name}」`;
    announce(status.textContent);
    const affected = new Set(state.speakers.filter((s) => s.voice_id === voice.id).map((s) => s.id));
    if (state.job && affected.size) {
      applySpeakerUpdate(await api(`/api/jobs/${encodeURIComponent(state.job.id)}`));
      for (const item of $("speaker-list").children) {
        if (affected.has(item.dataset.speakerId)) setSpeakerStatus(item.querySelector(".speaker-status"), "");
      }
    }
  } catch (err) {
    status.textContent = `無法刪除：${err.message}`;
  }
}
function openFind() {
  $("find-bar").hidden = false;
  $("find-btn").setAttribute("aria-expanded", "true");
  $("find-input").focus();
  $("find-input").select();
  updateMatches();
}
function closeFind() {
  $("find-bar").hidden = true;
  $("find-btn").setAttribute("aria-expanded", "false");
  state.find = { matches: [], current: -1 };
  for (const row of $("segments").querySelectorAll(".is-match")) row.classList.remove("is-match");
}
function findPattern() {
  const query = $("find-input").value;
  return query ? new RegExp(escapeRegExp(query), "gi") : null;
}
function noMatchText() {
  return $("find-input").value.trim() === CAT_QUERY ? "沒有符合，貓沒出聲" : "沒有符合";
}
function updateMatches() {
  const pattern = findPattern();
  const matches = pattern ? state.segments.flatMap((s, i) => (s.text.match(pattern) ? [i] : [])) : [];
  state.find.matches = matches;
  if (state.find.current >= matches.length || state.find.current < 0) state.find.current = matches.length ? 0 : -1;
  const set = new Set(matches);
  for (const row of $("segments").children) row.classList.toggle("is-match", set.has(Number(row.dataset.index)));
  const count = $("find-count");
  count.textContent = !pattern ? "" : matches.length ? `${state.find.current + 1}／${matches.length}` : noMatchText();
  for (const id of ["find-prev", "find-next", "replace-one", "replace-all"]) $(id).disabled = !matches.length;
}
function stepMatch(delta) {
  const { matches } = state.find;
  if (!matches.length) return;
  state.find.current = (state.find.current + delta + matches.length) % matches.length;
  selectSegment(matches[state.find.current], true);
  updateMatches();
}
async function replaceIn(indices, message) {
  await settle();
  const pattern = findPattern();
  if (!pattern || !indices.length) return false;
  const replacement = $("replace-input").value;
  const draft = currentDraft();
  let changed = 0;
  for (const index of indices) {
    const text = draft.segments[index].text.replace(pattern, () => replacement).replace(/\s+/g, " ").trim();
    if (text !== draft.segments[index].text) changed += 1;
    draft.segments[index].text = text;
  }
  draft.segments = draft.segments.filter((s) => s.text);
  if (!changed) return true;
  if (!(await commit(draft, message(changed)))) return false;
  updateMatches();
  return true;
}
async function applyGlossary() {
  await settle();
  let glossary;
  try {
    glossary = await api("/api/glossary");
  } catch (err) {
    setStatus(`無法讀取詞彙表：${err.message}`, "", "error");
    return;
  }
  state.glossary = glossary;
  if (!glossary.replacements.length) {
    setStatus("詞彙表沒有取代規則", "在工具列的「詞彙」新增", "error");
    return;
  }
  const table = new Map();
  for (const rule of glossary.replacements) if (!table.has(rule.find)) table.set(rule.find, rule.replace);
  const pattern = new RegExp([...table.keys()].map(escapeRegExp).join("|"), "gu");
  const draft = currentDraft();
  let changed = 0;
  for (const segment of draft.segments) {
    const text = segment.text.replace(pattern, (found) => table.get(found));
    if (text !== segment.text) changed += 1;
    segment.text = text.replace(/\s+/g, " ").trim();
  }
  draft.segments = draft.segments.filter((s) => s.text);
  if (!changed) {
    setStatus("套用詞彙表：沒有需要改的地方", "");
    return;
  }
  if (await commit(draft, `套用詞彙表：改了 ${changed} 段`)) updateMatches();
}
function bindFind() {
  $("find-btn").addEventListener("click", () => ($("find-bar").hidden ? openFind() : closeFind()));
  $("find-close").addEventListener("click", () => {
    closeFind();
    $("find-btn").focus();
  });
  $("find-input").addEventListener("input", () => {
    state.find.current = 0;
    updateMatches();
    if (state.find.matches.length) selectSegment(state.find.matches[0], true);
  });
  for (const input of [$("find-input"), $("replace-input")]) {
    input.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        closeFind();
        $("find-btn").focus();
      } else if (event.key === "Enter" && input.id === "find-input") {
        event.preventDefault();
        stepMatch(event.shiftKey ? -1 : 1);
      }
    });
  }
  $("find-prev").addEventListener("click", () => stepMatch(-1));
  $("find-next").addEventListener("click", () => stepMatch(1));
  $("replace-one").addEventListener("click", async () => {
    const index = state.find.matches[state.find.current];
    if (index === undefined) return;
    const count = state.segments.length;
    if (!(await replaceIn([index], () => `已取代第 ${index + 1} 段`))) return;
    if (state.segments.length === count && state.find.matches[state.find.current] === index) stepMatch(1);
  });
  $("replace-all").addEventListener("click", () => replaceIn(state.find.matches, (n) => `已取代 ${n} 段`));
  $("apply-glossary").addEventListener("click", applyGlossary);
}
async function loadGlossary() {
  try {
    state.glossary = await api("/api/glossary");
  } catch (err) {
    return err.message;
  }
  renderGlossarySummary();
  updateHotwordsOption();
  return null;
}
function renderGlossarySummary() {
  const rules = state.glossary.replacements.length;
  $("glossary-summary").textContent = rules ? String(rules) : "";
  $("glossary-btn").title = `${state.glossary.hotwords ? "已設定熱詞" : "沒有熱詞"}，取代規則 ${rules} 條`;
}
function ruleRow(rule) {
  const row = el("tr", "");
  const find = el("input", "tb-input");
  find.value = rule.find;
  find.maxLength = 100;
  find.setAttribute("aria-label", "原文");
  const replace = el("input", "tb-input");
  replace.value = rule.replace;
  replace.maxLength = 100;
  replace.setAttribute("aria-label", "改成");
  const remove = el("button", "link-btn danger", "刪除");
  remove.type = "button";
  remove.addEventListener("click", () => {
    const next = row.nextElementSibling ?? row.previousElementSibling;
    row.remove();
    (next?.querySelector("input") ?? $("rule-add")).focus();
  });
  const cells = [find, replace, remove].map((node) => {
    const cell = el("td", "");
    cell.append(node);
    return cell;
  });
  row.append(...cells);
  return row;
}
let hotwordsTimer = 0;
function countHotwords() {
  clearTimeout(hotwordsTimer);
  const node = $("hotwords-count");
  const text = $("hotwords-input").value.trim();
  const model = modelById(selectedModelId());
  if (!text) {
    node.textContent = "";
    return;
  }
  if (model && !model.hotwords) {
    node.textContent = `${model.name} 不支援熱詞`;
    node.dataset.tone = "error";
    return;
  }
  hotwordsTimer = setTimeout(async () => {
    try {
      const data = await api("/api/hotwords/count", { method: "POST", body: { model: selectedModelId(), text } });
      const over = data.tokens > data.limit;
      node.textContent = `${data.tokens}／${data.limit} token（${model?.name ?? ""}）${over ? "，太長了，請刪減" : ""}`;
      if (over) node.dataset.tone = "error";
      else delete node.dataset.tone;
    } catch (err) {
      node.textContent = err.message;
      node.dataset.tone = "error";
    }
  }, HOTWORDS_COUNT_DELAY_MS);
}
async function openGlossary() {
  const problem = await loadGlossary();
  if (loginOpen()) return;
  const status = $("glossary-status");
  $("hotwords-input").value = state.glossary.hotwords;
  if (state.config) $("hotwords-input").maxLength = state.config.max_hotwords_length;
  $("rule-rows").replaceChildren(...state.glossary.replacements.map(ruleRow));
  status.textContent = problem ? `無法讀取詞彙表：${problem}` : "";
  if (problem) status.dataset.tone = "error";
  else delete status.dataset.tone;
  $("glossary-save").disabled = !!problem;
  $("glossary-dialog").showModal();
  countHotwords();
}
async function saveGlossary() {
  const replacements = [...$("rule-rows").children]
    .map((row) => {
      const [find, replace] = row.querySelectorAll("input");
      return { find: find.value.trim(), replace: replace.value.trim() };
    })
    .filter((rule) => rule.find);
  const status = $("glossary-status");
  try {
    state.glossary = await api("/api/glossary", {
      method: "PUT",
      body: { hotwords: $("hotwords-input").value, replacements },
    });
    $("rule-rows").replaceChildren(...state.glossary.replacements.map(ruleRow));
    status.textContent = "已儲存";
    delete status.dataset.tone;
    announce("詞彙已儲存");
    renderGlossarySummary();
    updateHotwordsOption();
  } catch (err) {
    status.textContent = `無法儲存：${err.message}`;
    status.dataset.tone = "error";
    announce(status.textContent);
  }
}
function bindGlossary() {
  $("glossary-btn").addEventListener("click", openGlossary);
  $("hotwords-input").addEventListener("input", countHotwords);
  $("rule-add").addEventListener("click", () => {
    const row = ruleRow({ find: "", replace: "" });
    $("rule-rows").append(row);
    row.querySelector("input").focus();
  });
  $("glossary-save").addEventListener("click", saveGlossary);
  $("hotwords-check").addEventListener("change", (event) =>
    storageSet(STORAGE_KEYS.hotwords, event.target.checked ? "on" : "off"),
  );
}
function renderBurn() {
  renderAccountLocks();
  const render = state.renders.get(state.job?.id);
  const running = !!render && !["succeeded", "failed", "cancelled"].includes(render.status);
  $("burn-progress").hidden = !render;
  $("burn-cancel").hidden = !running || !render.id;
  $("burn-start").disabled = running || !state.burnFile || !finished();
  const download = $("burn-download");
  download.hidden = render?.status !== "succeeded";
  if (render?.status === "succeeded") {
    download.href = `/api/renders/${encodeURIComponent(render.id)}/file`;
    download.setAttribute("download", render.filename);
  }
  if (!render) return;
  $("burn-fill").style.transform = `scaleX(${render.progress ?? 0})`;
  const status = $("burn-status");
  const label = RENDER_LABELS[render.status] ?? render.status;
  status.textContent = render.error ?? (render.status === "running" ? `${label} ${Math.round(render.progress * 100)}%` : label);
  if (render.status === "failed") status.dataset.tone = "error";
  else delete status.dataset.tone;
}
async function pollRender(jobId, renderId) {
  let render;
  try {
    render = await api(`/api/renders/${encodeURIComponent(renderId)}`);
  } catch (err) {
    if (state.renders.get(jobId)?.id !== renderId) return;
    if (trust.refused) {
      if (state.job?.id === jobId) $("burn-status").textContent = err.message;
      return;
    }
    if (err.status !== 404) {
      if (!err.status && state.job?.id === jobId) $("burn-status").textContent = `${err.message}，會自動再試`;
      setTimeout(pollRender, RENDER_POLL_MS * 3, jobId, renderId);
      return;
    }
    render = { ...state.renders.get(jobId), status: "failed", error: err.message };
  }
  if (state.renders.get(jobId)?.id !== renderId) return;
  state.renders.set(jobId, render);
  if (state.job?.id === jobId) renderBurn();
  if (["succeeded", "failed", "cancelled"].includes(render.status)) {
    announce(`燒錄字幕${RENDER_LABELS[render.status]}`);
    return;
  }
  setTimeout(pollRender, RENDER_POLL_MS, jobId, renderId);
}
function chooseBurnFile(file, name) {
  state.burnFile = { blob: file, name, jobId: state.job.id };
  $("burn-name").textContent = name;
  renderBurn();
}
async function startBurn() {
  const source = state.burnFile;
  if (!source || !finished()) return;
  await settle();
  const jobId = state.job.id;
  const placeholder = { id: "", job_id: jobId, status: "queued", progress: 0, error: null };
  state.renders.set(jobId, placeholder);
  renderBurn();
  $("burn-status").textContent = "上傳影片…";
  let render;
  try {
    render = await upload(`/api/jobs/${encodeURIComponent(jobId)}/renders`, {}, source.blob, source.name, (ratio) => {
      if (state.renders.get(jobId) !== placeholder || state.job?.id !== jobId) return;
      $("burn-status").textContent = ratio < 1 ? `上傳影片 ${Math.round(ratio * 100)}%` : "檢查影片…";
    });
  } catch (err) {
    if (state.renders.get(jobId) !== placeholder) return;
    state.renders.set(jobId, { id: "", job_id: jobId, status: "failed", progress: 0, error: err.message });
    renderBurn();
    announce(err.message);
    return;
  }
  if (state.renders.get(jobId) !== placeholder) return;
  state.renders.set(jobId, render);
  renderBurn();
  setTimeout(pollRender, RENDER_POLL_MS, jobId, render.id);
}
function openBurn() {
  const jobId = state.job?.id;
  const current = previewHoldsJobAudio() && hasVideo();
  $("burn-current").hidden = !current;
  if (!state.renders.has(jobId) || state.burnFile?.jobId !== jobId) {
    state.burnFile = null;
    $("burn-name").textContent = current ? "" : "請選擇這份字幕的原始影片";
  }
  renderBurn();
  $("burn-dialog").showModal();
}
function bindBurn() {
  $("burn-btn").addEventListener("click", openBurn);
  $("burn-current").addEventListener("click", () => chooseBurnFile(state.audio.blob, state.audio.name));
  $("burn-input").addEventListener("change", (event) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) chooseBurnFile(file, file.name);
  });
  $("burn-start").addEventListener("click", startBurn);
  $("burn-cancel").addEventListener("click", async () => {
    const jobId = state.job?.id;
    const render = state.renders.get(jobId);
    if (!render?.id) return;
    try {
      state.renders.set(jobId, await api(`/api/renders/${encodeURIComponent(render.id)}`, { method: "DELETE" }));
      renderBurn();
    } catch (err) {
      $("burn-status").textContent = err.message;
    }
  });
}
function applyView(view) {
  $(view === "full" ? "view-full" : "view-segments").checked = true;
  $("sub-grid").hidden = view === "full";
  $("fulltext").hidden = view !== "full" || !state.result;
}
async function copyText(text, holder = document.body) {
  if (navigator.clipboard && window.isSecureContext) {
    const copied = await navigator.clipboard.writeText(text).then(
      () => true,
      () => false,
    );
    if (copied) return;
  }
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.opacity = "0";
  area.style.pointerEvents = "none";
  holder.append(area);
  area.select();
  const ok = document.execCommand("copy");
  area.remove();
  if (!ok) throw new Error("copy failed");
}
function bindResultTools() {
  for (const input of document.querySelectorAll('input[name="view"]')) {
    input.addEventListener("change", () => {
      applyView(input.value);
      storageSet(STORAGE_KEYS.view, input.value);
    });
  }
  const label = $("copy-label");
  let resetTimer = 0;
  $("copy-btn").addEventListener("click", async () => {
    try {
      await copyText($("fulltext").textContent);
      label.textContent = "已複製";
      announce("已複製全文");
    } catch {
      label.textContent = "複製失敗";
    }
    clearTimeout(resetTimer);
    resetTimer = setTimeout(() => {
      label.textContent = "複製全文";
    }, 2000);
  });
}
function bindCat() {
  let next = 0;
  $("about-cat").addEventListener("click", () => {
    const parts = CAT_LINES[next].map((part) => {
      if (typeof part === "string") return part;
      const span = el("span", "", part[0]);
      span.lang = part[1];
      return span;
    });
    $("about-cat-line").replaceChildren(...parts);
    next = (next + 1) % CAT_LINES.length;
  });
}
function greetConsole() {
  console.info(
    "%c有人叫你在這裡貼上程式碼嗎？不要貼。%c\n它會用你的身分讀取、修改或分享逐字稿。\n\n%c /\\_/\\\n( o.o )\n > ^ <",
    "font: 700 16px/1.6 system-ui, sans-serif",
    "font: 13px/1.6 system-ui, sans-serif",
    "font: 700 13px/1.35 ui-monospace, monospace",
  );
}
bindErrorReports();
bindLogin();
bindService();
bindLeaving();
bindUpload();
bindRecorder();
bindForm();
bindCancel();
bindResultTools();
bindPlayback();
bindRetune();
bindDialogs();
bindAccount();
bindSharing();
bindCueEditor();
bindFind();
bindGlossary();
bindBurn();
refreshTimeline();
refreshConfig();
setInterval(() => {
  if (loginOpen() && trust.service && trust.exposed) checkService();
  else if (document.visibilityState === "visible" || trust.exposed) refreshConfig();
}, CONFIG_REFRESH_MS);
bindCat();
greetConsole();