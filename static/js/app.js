/* ARIA — Production Offline AI Workspace Controller (v4.0) */

const state = {
  workspace: "web",
  model: "llama3.2:latest",
  explainMode: "normal",
  sessionId: "c_" + Date.now(),
  chats: [],
  installedModels: [],
  agentAddedModels: [],
  dismissedModels: [],
  discoveredModels: [],
  modelsMeta: [],
  presets: [],
  ollamaOnline: false,
  security: { enabled: false, unlocked: true, has_password: false, has_pin: false, totp_enabled: false, totp_required: true, recovery_codes_remaining: 0, auto_lock_minutes: 0 },
  personalizationItems: [],
  lastRecoveryCodes: [],
  recoveryMode: false,
  settings: {
    display_name: "",
    theme: "dark",
    font_size: "default",
    column_width: "standard",
    send_key: "enter",
    show_stats: true,
    ollama_url: "http://127.0.0.1:11434",
    num_ctx: 8192,
    temperature: 0.7,
    top_p: 0.9,
    repeat_penalty: 1.1,
    num_predict: 1024,
    seed: null,
    think: false,
    keep_alive: "15m",
    stream: true,
    json_format: false,
    active_profile_id: "general",
    agent_profiles: [],
    custom_system_prompt: "",
    default_explain_mode: "normal",
    max_turns: 20,
    context_guard_warn_pct: 80,
    max_file_chars: 16000,
    pin_attached_file: true,
    terminal_font_size: 13,
    terminal_auto_scroll: true,
    terminal_history_limit: 50,
    terminal_verbose_stats: true,
    terminal_default_save_format: "md",
    persist_chats: false,
    auto_detect_models: true,
    agent_added_models: [],
    dismissed_models: [],
    personalization_enabled: false,
    personalization_auto_learn: true,
  },
  busy: false,
  abortController: null,
  attachedFile: null,
  termCmdHistory: [],
  termHistIdx: -1,
};

// ── Escaping, Toast & Single-Pass Syntax Highlighter ──────
function escHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

let toastTimer = null;
function showToast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2000);
}

function highlightCode(rawCode) {
  const s = escHtml(rawCode);
  const tokenRe = /(#[^\n]*|\/\/[^\n]*)|(&quot;[^&\n]*?&quot;|'[^'\n]*?')|\b(def|class|return|import|from|as|if|elif|else|for|while|try|except|finally|with|lambda|yield|async|await|const|let|var|function|export|true|false|null|None|True|False|SELECT|FROM|WHERE)\b|\b(\d+(?:\.\d+)?)\b/g;
  return s.replace(tokenRe, (m, cmt, str, kw, num) => {
    if (cmt) return `<span class="tok-cmt">${cmt}</span>`;
    if (str) return `<span class="tok-str">${str}</span>`;
    if (kw) return `<span class="tok-kw">${kw}</span>`;
    if (num) return `<span class="tok-num">${num}</span>`;
    return m;
  });
}

function formatInline(escaped) {
  let s = escaped;
  s = s.replace(/`([^`]+)`/g, '<code class="inline-code">$1</code>');
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/\*([^*]+)\*/g, "<em>$1</em>");
  return s;
}

function renderMarkdown(raw) {
  if (!raw) return "";
  const lines = String(raw).replace(/\r\n/g, "\n").split("\n");
  let html = "";
  let inCode = false;
  let codeLang = "";
  let codeLines = [];
  let inUl = false;
  let inOl = false;
  let tableRows = [];

  const closeLists = () => {
    if (inUl) { html += "</ul>"; inUl = false; }
    if (inOl) { html += "</ol>"; inOl = false; }
  };

  const flushTable = () => {
    if (!tableRows.length) return;
    const rows = tableRows.map((r) =>
      r.replace(/^\||\|$/g, "").split("|").map((c) => c.trim())
    );
    const isSep = rows.length > 1 && rows[1].every((c) => /^:?-{2,}:?$/.test(c));
    html += '<div class="md-table-wrap"><table class="md-table">';
    if (isSep) {
      html += "<thead><tr>" + rows[0].map((c) => `<th>${formatInline(escHtml(c))}</th>`).join("") + "</tr></thead><tbody>";
      for (let r = 2; r < rows.length; r++) {
        html += "<tr>" + rows[r].map((c) => `<td>${formatInline(escHtml(c))}</td>`).join("") + "</tr>";
      }
      html += "</tbody>";
    } else {
      html += "<tbody>" + rows.map((row) => "<tr>" + row.map((c) => `<td>${formatInline(escHtml(c))}</td>`).join("") + "</tr>").join("") + "</tbody>";
    }
    html += "</table></div>";
    tableRows = [];
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const fence = line.match(/^```([\w.+-]*)\s*$/);
    if (fence) {
      closeLists();
      flushTable();
      if (!inCode) {
        inCode = true;
        codeLang = fence[1] || "code";
        codeLines = [];
      } else {
        const cid = "cb_" + Math.random().toString(36).slice(2, 9);
        const joined = codeLines.join("\n");
        html += `<div class="code-block">
          <div class="code-header"><span>${escHtml(codeLang)}</span><button type="button" class="copy-code-btn" onclick="copyCodeBlock('${cid}', this)">Copy</button></div>
          <pre><code id="${cid}">${highlightCode(joined)}</code></pre>
        </div>`;
        inCode = false;
        codeLang = "";
        codeLines = [];
      }
      continue;
    }

    if (inCode) { codeLines.push(line); continue; }

    const trimmed = line.trim();
    if (trimmed.startsWith("|") && trimmed.includes("|")) {
      closeLists();
      tableRows.push(trimmed);
      continue;
    } else {
      flushTable();
    }

    if (!trimmed) { closeLists(); continue; }
    if (/^###\s+/.test(trimmed)) { closeLists(); html += `<h3>${formatInline(escHtml(trimmed.replace(/^###\s+/, "")))}</h3>`; continue; }
    if (/^##\s+/.test(trimmed)) { closeLists(); html += `<h2>${formatInline(escHtml(trimmed.replace(/^##\s+/, "")))}</h2>`; continue; }
    if (/^#\s+/.test(trimmed)) { closeLists(); html += `<h1>${formatInline(escHtml(trimmed.replace(/^#\s+/, "")))}</h1>`; continue; }
    if (/^>\s?/.test(trimmed)) { closeLists(); html += `<blockquote>${formatInline(escHtml(trimmed.replace(/^>\s?/, "")))}</blockquote>`; continue; }

    const ul = trimmed.match(/^[-*]\s+(.*)$/);
    if (ul) {
      if (inOl) { html += "</ol>"; inOl = false; }
      if (!inUl) { html += "<ul>"; inUl = true; }
      html += `<li>${formatInline(escHtml(ul[1]))}</li>`;
      continue;
    }

    const ol = trimmed.match(/^\d+\.\s+(.*)$/);
    if (ol) {
      if (inUl) { html += "</ul>"; inUl = false; }
      if (!inOl) { html += "<ol>"; inOl = true; }
      html += `<li>${formatInline(escHtml(ol[1]))}</li>`;
      continue;
    }

    closeLists();
    html += `<p>${formatInline(escHtml(trimmed))}</p>`;
  }

  closeLists();
  flushTable();
  if (inCode) {
    const cid = "cb_" + Math.random().toString(36).slice(2, 9);
    const joined = codeLines.join("\n");
    html += `<div class="code-block">
      <div class="code-header"><span>${escHtml(codeLang || "code")}</span><button type="button" class="copy-code-btn" onclick="copyCodeBlock('${cid}', this)">Copy</button></div>
      <pre><code id="${cid}">${highlightCode(joined)}</code></pre>
    </div>`;
  }
  return html;
}

function splitThinkingAndAnswer(rawText, explicitThinking = "") {
  let thinking = explicitThinking || "";
  let body = rawText || "";
  const openTag = "<think>";
  const closeTag = "</think>";
  const start = body.indexOf(openTag);
  if (start !== -1) {
    const end = body.indexOf(closeTag, start);
    if (end !== -1) {
      thinking += (thinking ? "\n" : "") + body.slice(start + openTag.length, end).trim();
      body = (body.slice(0, start) + body.slice(end + closeTag.length)).trim();
    } else {
      thinking += (thinking ? "\n" : "") + body.slice(start + openTag.length).trim();
      body = body.slice(0, start).trim();
    }
  }
  return { thinking: thinking.trim(), body };
}

window.copyCodeBlock = async function (cid, btn) {
  const el = document.getElementById(cid);
  if (!el) return;
  try {
    await navigator.clipboard.writeText(el.textContent || "");
    const prev = btn.textContent;
    btn.textContent = "Copied";
    showToast("Code copied");
    setTimeout(() => { btn.textContent = prev; }, 1400);
  } catch {}
};

window.copyText = async function (text, btn) {
  try {
    await navigator.clipboard.writeText(text);
    const prev = btn.textContent;
    btn.textContent = "Copied";
    showToast(`Copied: ${text}`);
    setTimeout(() => { btn.textContent = prev; }, 1400);
  } catch {}
};

// ── Popovers ──────────────────────────────────────────────
window.toggleHeaderMenu = function (id, event) {
  event.stopPropagation();
  const target = document.getElementById(id);
  const wasOpen = target.classList.contains("open");
  closeAllPopovers();
  if (!wasOpen) target.classList.add("open");
};

function closeAllPopovers() {
  document.querySelectorAll(".header-popover").forEach((p) => p.classList.remove("open"));
  document.getElementById("chatMenu")?.classList.remove("open");
}

// ── Auto-Saved / Ephemeral Chats + Explicit Save / Backup ──
async function loadChatsFromBackend(resetEphemeral = false) {
  try {
    const url = resetEphemeral ? "/chats?reset_ephemeral=1" : "/chats";
    const r = await fetch(url);
    if (!r.ok) { state.chats = []; return; }
    const d = await r.json();
    state.chats = d.chats || [];
  } catch { state.chats = []; }
}

function updatePrivacyStatusPills() {
  const pill = document.getElementById("sessionModePill");
  const foot = document.getElementById("composerFoot");
  const lockBtn = document.getElementById("lockNowBtn");
  const persisted = Boolean(state.settings.persist_chats);
  const locked = Boolean(state.security?.enabled);

  if (pill) {
    if (persisted && locked) pill.textContent = "Saved · Encrypted";
    else if (persisted) pill.textContent = "Saved Locally";
    else pill.textContent = "Ephemeral Session";
  }
  if (foot) {
    foot.textContent = persisted
      ? (locked ? "Offline local inference via Ollama · Saved & AES-256-GCM encrypted" : "Offline local inference via Ollama · Saved locally")
      : "Offline local inference via Ollama · Ephemeral session (not saved to disk)";
  }
  if (lockBtn) lockBtn.style.display = locked ? "inline-flex" : "none";
}

function getCurrentChat() {
  let chat = state.chats.find((c) => c.id === state.sessionId);
  if (!chat) {
    const now = Date.now();
    chat = {
      id: state.sessionId,
      title: "New chat",
      pinned: false,
      model: state.model,
      explain_mode: state.explainMode,
      created_at: now,
      updated_at: now,
      messages: [],
    };
    state.chats.unshift(chat);
  }
  return chat;
}

async function persistChat(chat) {
  chat.updated_at = Date.now();
  try {
    await fetch(`/chats/${encodeURIComponent(chat.id)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(chat),
    });
  } catch {}
}

function groupChats(chats) {
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startOfYesterday = startOfToday - 86400000;
  const startOf7Days = startOfToday - 7 * 86400000;
  const groups = { "Pinned": [], "Today": [], "Yesterday": [], "Previous 7 Days": [], "Older": [] };
  for (const c of chats) {
    if (c.pinned) { groups["Pinned"].push(c); continue; }
    const ts = Number(c.updated_at || c.created_at || Date.now());
    if (ts >= startOfToday) groups["Today"].push(c);
    else if (ts >= startOfYesterday) groups["Yesterday"].push(c);
    else if (ts >= startOf7Days) groups["Previous 7 Days"].push(c);
    else groups["Older"].push(c);
  }
  return groups;
}

window.renderHistorySidebar = function () {
  const list = document.getElementById("historyList");
  const q = (document.getElementById("chatSearch")?.value || "").toLowerCase().trim();
  const visible = state.chats
    .filter((c) => (c.messages && c.messages.length > 0) || c.id === state.sessionId)
    .filter((c) => !q || (c.title || "").toLowerCase().includes(q))
    .sort((a, b) => Number(b.updated_at || 0) - Number(a.updated_at || 0));

  const groups = groupChats(visible);
  let html = "";
  for (const [label, items] of Object.entries(groups)) {
    if (!items.length) continue;
    html += `<div class="hist-group-label">${label}</div>`;
    for (const c of items) {
      html += `
        <div class="hist-row ${c.id === state.sessionId ? "active" : ""}" onclick="switchChat('${c.id}')">
          ${c.pinned ? '<span class="hist-pin" title="Pinned">★</span>' : ""}
          <span class="hist-title">${escHtml(c.title || "New chat")}</span>
          <button type="button" class="hist-more" onclick="openChatMenu(event, '${c.id}')" aria-label="Chat options">&ctdot;</button>
        </div>
      `;
    }
  }
  list.innerHTML = html || '<div style="padding:0.75rem;font-size:0.78rem;color:var(--text-dim);">No chats found.</div>';
};

window.openChatMenu = function (event, chatId) {
  event.stopPropagation();
  closeAllPopovers();
  const chat = state.chats.find((c) => c.id === chatId);
  if (!chat) return;
  const menu = document.getElementById("chatMenu");
  const rect = event.currentTarget.getBoundingClientRect();
  menu.innerHTML = `
    <button type="button" onclick="renameChat('${chatId}')">Rename</button>
    <button type="button" onclick="togglePinChat('${chatId}')">${chat.pinned ? "Unpin" : "Pin"}</button>
    <button type="button" onclick="exportChatById('${chatId}', 'md')">Save as Markdown (.md)</button>
    <button type="button" onclick="exportChatById('${chatId}', 'json')">Save as JSON (.json)</button>
    <button type="button" class="danger" onclick="deleteChatById('${chatId}')">Delete</button>
  `;
  menu.style.top = `${Math.min(window.innerHeight - 195, rect.bottom + 4)}px`;
  menu.style.left = `${Math.min(window.innerWidth - 195, rect.left)}px`;
  menu.classList.add("open");
};

window.renameChat = async function (chatId) {
  closeAllPopovers();
  const chat = state.chats.find((c) => c.id === chatId);
  if (!chat) return;
  const nextTitle = prompt("Rename chat:", chat.title || "");
  if (!nextTitle || !nextTitle.trim()) return;
  chat.title = nextTitle.trim();
  await fetch(`/chats/${encodeURIComponent(chatId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title: chat.title }),
  });
  renderHistorySidebar();
};

window.togglePinChat = async function (chatId) {
  closeAllPopovers();
  const chat = state.chats.find((c) => c.id === chatId);
  if (!chat) return;
  chat.pinned = !chat.pinned;
  await fetch(`/chats/${encodeURIComponent(chatId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pinned: chat.pinned }),
  });
  renderHistorySidebar();
};

window.exportChatById = function (chatId, fmt) {
  closeAllPopovers();
  window.location = `/chats/${encodeURIComponent(chatId)}/export?format=${fmt}`;
};

window.saveCurrentChatAs = async function (fmt) {
  closeAllPopovers();
  const chat = getCurrentChat();
  if (!chat.messages.length) {
    showToast("Send a message before saving this chat");
    return;
  }
  await persistChat(chat);
  window.location = `/chats/${encodeURIComponent(chat.id)}/export?format=${fmt}`;
  showToast(`Saved chat (.${fmt})`);
};

window.saveAllChats = function (fmt) {
  window.location = `/chats/export?format=${fmt}`;
  showToast(`Saving all chats (.${fmt})`);
};

window.handleImportChats = async function (input) {
  const file = input.files && input.files[0];
  if (!file) return;
  try {
    const text = await file.text();
    const parsed = JSON.parse(text);
    const r = await fetch("/chats/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(parsed),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Import failed");
    await loadChatsFromBackend();
    renderHistorySidebar();
    showToast(`Restored ${d.imported} chat(s)`);
  } catch (err) {
    showToast("Import error: " + err.message);
  } finally {
    input.value = "";
  }
};

window.deleteChatById = async function (chatId) {
  closeAllPopovers();
  state.chats = state.chats.filter((c) => c.id !== chatId);
  await fetch(`/chats/${encodeURIComponent(chatId)}`, { method: "DELETE" });
  if (state.sessionId === chatId) newChat();
  else renderHistorySidebar();
};

window.switchChat = function (chatId) {
  if (state.busy) return;
  state.sessionId = chatId;
  const chat = getCurrentChat();
  document.getElementById("contextWarnBanner").style.display = "none";
  renderMessages(chat);
  renderHistorySidebar();
  refreshSessionFile();
  closeSidebar();
};

window.newChat = function () {
  if (state.busy) return;
  state.sessionId = "c_" + Date.now();
  state.attachedFile = null;
  document.getElementById("contextWarnBanner").style.display = "none";
  renderAttachedFileChip();
  const chat = getCurrentChat();
  renderMessages(chat);
  renderHistorySidebar();
  closeSidebar();
};

// ── Web Chat Rendering & Streaming ────────────────────────
function renderMessages(chat) {
  const container = document.getElementById("msgs");
  if (!chat.messages.length) {
    container.innerHTML = getWelcomeHtml();
    return;
  }
  container.innerHTML = "";
  for (const m of chat.messages) {
    const dom = appendMessageDom(m.role, m.content, m.thinking || "");
    if (m.role === "assistant" && m.meta && dom.metaEl) {
      renderMeta(dom.metaEl, m.meta);
    }
  }
  container.scrollTop = container.scrollHeight;
}

const WELCOME_NEUTRAL = [
  "How can I help you today?",
  "Ready when you are.",
  "What's on your mind?",
  "Where should we start?",
  "Ask anything — running offline.",
  "Good to see you. Ready to begin?",
];

const WELCOME_NAMED = [
  (n) => `How can I help today, ${n}?`,
  (n) => `Ready when you are, ${n}.`,
  (n) => `Good to see you, ${n}.`,
  (n) => `Where should we start, ${n}?`,
  (n) => `What are we building today, ${n}?`,
  (n) => `Ask anything offline, ${n}.`,
];

let _welcomeIdx = Math.floor(Math.random() * WELCOME_NEUTRAL.length);
let _lastGreeting = "";

function nextWelcomeSentence() {
  const name = (state.settings.display_name || "").trim();
  const pool = name ? WELCOME_NAMED : WELCOME_NEUTRAL;
  let candidate = "";
  for (let i = 0; i < pool.length; i++) {
    _welcomeIdx = (_welcomeIdx + 1) % pool.length;
    const item = pool[_welcomeIdx];
    candidate = typeof item === "function" ? item(name) : item;
    if (candidate !== _lastGreeting) break;
  }
  _lastGreeting = candidate;
  return candidate;
}

function getWelcomeHtml() {
  return `
  <div class="welcome-col">
    <h1>${escHtml(nextWelcomeSentence())}</h1>
  </div>`;
}

window.useStarter = function (text) {
  const inp = document.getElementById("inp");
  inp.value = text;
  autoGrow(inp);
  sendOrStop();
};

function appendMessageDom(role, content, thinking = "") {
  const welcome = document.querySelector(".welcome-col");
  if (welcome) welcome.remove();
  const container = document.getElementById("msgs");

  const row = document.createElement("div");
  row.className = "msg-row " + (role === "user" ? "user" : "ai");
  if (role === "user") {
    row.innerHTML = `<div class="msg-col"><div class="msg-user-bubble"></div></div>`;
    row.querySelector(".msg-user-bubble").textContent = content;
    container.appendChild(row);
    container.scrollTop = container.scrollHeight;
    return { row };
  }

  row.innerHTML = `<div class="msg-col"><div class="msg-ai-body"></div><div class="msg-meta"></div></div>`;
  const bodyEl = row.querySelector(".msg-ai-body");
  if (content || thinking) {
    renderAiContent(bodyEl, content, thinking);
  } else {
    bodyEl.innerHTML = '<div class="typing"><b></b><b></b><b></b></div>';
  }
  container.appendChild(row);
  container.scrollTop = container.scrollHeight;
  return { row, bodyEl, metaEl: row.querySelector(".msg-meta") };
}

function renderAiContent(bodyEl, rawText, explicitThinking = "") {
  const parsed = splitThinkingAndAnswer(rawText, explicitThinking);
  let html = "";
  if (parsed.thinking) {
    html += `<details class="think-details"><summary>Thought process</summary><div class="think-body">${escHtml(parsed.thinking)}</div></details>`;
  }
  html += renderMarkdown(parsed.body);
  bodyEl.innerHTML = html || '<div class="typing"><b></b><b></b><b></b></div>';
}

function renderMeta(metaEl, meta) {
  if (!metaEl || !meta) return;
  if (!state.settings.show_stats) { metaEl.textContent = ""; return; }
  const sec = meta.elapsed_ms ? `${(meta.elapsed_ms / 1000).toFixed(2)}s` : "";
  const tps = meta.tokens_per_sec ? `${meta.tokens_per_sec} tok/s` : "";
  const ctx = meta.prompt_eval_count && meta.num_ctx
    ? `ctx ${meta.prompt_eval_count}/${meta.num_ctx}`
    : (meta.num_ctx ? `ctx ${meta.num_ctx}` : "");
  const parts = [meta.model, tps, ctx, sec, meta.stopped ? "Stopped" : ""].filter(Boolean);
  metaEl.textContent = parts.join(" · ");
}

function setSendBusy(isBusy) {
  state.busy = isBusy;
  const btn = document.getElementById("sendBtn");
  const termStop = document.getElementById("termStopBtn");
  if (isBusy) {
    btn.title = "Stop generation";
    btn.innerHTML = '<svg width="13" height="13" fill="currentColor" viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>';
    if (termStop) termStop.style.display = "inline-block";
  } else {
    btn.title = "Send message";
    btn.innerHTML = '<svg width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.4" viewBox="0 0 24 24"><line x1="12" y1="19" x2="12" y2="5"/><polyline points="5 12 12 5 19 12"/></svg>';
    if (termStop) termStop.style.display = "none";
  }
}

window.stopActiveGeneration = function () {
  if (state.abortController) state.abortController.abort();
};

window.sendOrStop = async function () {
  if (state.busy) { stopActiveGeneration(); return; }
  const inp = document.getElementById("inp");
  const msg = inp.value.trim();
  if (!msg) return;
  inp.value = "";
  autoGrow(inp);

  const chat = getCurrentChat();
  if (!chat.messages.length) chat.title = msg.slice(0, 44) + (msg.length > 44 ? "…" : "");
  chat.model = state.model;
  chat.explain_mode = state.explainMode;
  chat.messages.push({ role: "user", content: msg });
  renderHistorySidebar();
  persistChat(chat);

  appendMessageDom("user", msg);
  const dom = appendMessageDom("assistant", "");

  const res = await executeStreamingChat(msg, (partialContent, partialThinking) => {
    renderAiContent(dom.bodyEl, partialContent, partialThinking);
    document.getElementById("msgs").scrollTop = document.getElementById("msgs").scrollHeight;
  });

  renderAiContent(dom.bodyEl, res.content, res.thinking);
  renderMeta(dom.metaEl, res.meta);

  const warnEl = document.getElementById("contextWarnBanner");
  if (res.meta?.context_warning) {
    warnEl.textContent = "Context Guard: " + res.meta.context_warning;
    warnEl.style.display = "block";
  } else {
    warnEl.style.display = "none";
  }

  if (!state.settings.pin_attached_file && state.attachedFile) {
    state.attachedFile = null;
    renderAttachedFileChip();
  }

  if (res.content.trim() || res.thinking.trim()) {
    chat.messages.push({ role: "assistant", content: res.content, thinking: res.thinking, meta: res.meta });
    persistChat(chat);
    renderHistorySidebar();
  }
};

async function executeStreamingChat(message, onChunk) {
  state.abortController = new AbortController();
  setSendBusy(true);
  const t0 = performance.now();
  let fullText = "";
  let fullThinking = "";
  let finalMeta = null;

  try {
    const resp = await fetch("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: state.abortController.signal,
      body: JSON.stringify({
        session_id: state.sessionId,
        message,
        model_name: state.model,
        explain_mode: state.explainMode,
        stream_events: true,
      }),
    });

    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";

      for (const line of lines) {
        if (!line.trim()) continue;
        let ev;
        try { ev = JSON.parse(line); } catch { continue; }
        if (ev.type === "thinking") {
          fullThinking += ev.content;
          onChunk(fullText, fullThinking);
        } else if (ev.type === "token") {
          fullText += ev.content;
          onChunk(fullText, fullThinking);
        } else if (ev.type === "meta") {
          finalMeta = ev;
        } else if (ev.type === "error") {
          fullText += `\n\nError: ${ev.error}`;
          onChunk(fullText, fullThinking);
        }
      }
    }
  } catch (err) {
    if (err.name === "AbortError") {
      finalMeta = { model: state.model, elapsed_ms: Math.round(performance.now() - t0), stopped: true };
      if (!fullText) fullText = "*Generation stopped.*";
    } else {
      fullText = `Connection error: ${err.message}`;
    }
  } finally {
    setSendBusy(false);
    state.abortController = null;
  }

  if (!finalMeta) finalMeta = { model: state.model, elapsed_ms: Math.round(performance.now() - t0) };
  return { content: fullText, thinking: fullThinking, meta: finalMeta };
}

// ── Topbar 4-Model Switcher, Discovery & Model Manager ─────
function formatModelSize(bytes) {
  if (!bytes) return "local";
  const gb = bytes / 1e9;
  return gb >= 1 ? `${gb.toFixed(1)} GB` : `${Math.round(bytes / 1e6)} MB`;
}

function updateModelDiscoveryBanner() {
  const banner = document.getElementById("modelDiscoveryBanner");
  if (!banner) return;
  const list = state.discoveredModels || [];
  if (!state.settings.auto_detect_models || !list.length) {
    banner.style.display = "none";
    return;
  }
  const first = list[0];
  document.getElementById("modelDiscoveryText").textContent =
    `New offline model detected: ${first.name} (${formatModelSize(first.size)}). Add it to your agent?`;
  document.getElementById("modelDiscoveryAddBtn").onclick = () => addDiscoveredModel(first.name);
  document.getElementById("modelDiscoveryDismissBtn").onclick = () => dismissDiscoveredModel(first.name);
  banner.style.display = "flex";
}

window.addDiscoveredModel = async function (name) {
  try {
    const r = await fetch("/models/agent/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    if (!r.ok) throw new Error("Failed adding model");
    await refreshModelsAndHealth();
    showToast(`Added ${name} to Agent`);
  } catch (err) {
    showToast(err.message);
  }
};

window.dismissDiscoveredModel = async function (name) {
  try {
    await fetch("/models/agent/dismiss", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    await refreshModelsAndHealth();
    showToast(`Dismissed ${name}`);
  } catch {}
};

window.restoreDiscoveredModel = async function (name) {
  try {
    await fetch("/models/agent/restore", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    await refreshModelsAndHealth();
    showToast(`Restored ${name} to discovery`);
  } catch {}
};

async function refreshModelsAndHealth(manual = false) {
  if (state.security?.enabled && !state.security?.unlocked) return;
  try {
    const [hRes, mRes] = await Promise.all([fetch("/health"), fetch("/models")]);
    if (mRes.status === 401) return;
    const health = await hRes.json();
    const modelsData = await mRes.json();

    state.ollamaOnline = Boolean(health.ollama_online);
    state.installedModels = modelsData.available_models || [];
    state.agentAddedModels = modelsData.agent_added_models || [];
    state.dismissedModels = modelsData.dismissed_models || [];
    state.discoveredModels = modelsData.discovered_models || [];
    state.modelsMeta = modelsData.models_meta || [];
    state.presets = modelsData.presets || [];

    const activePool = state.agentAddedModels.length ? state.agentAddedModels : state.installedModels;
    if (
      activePool.length > 0 &&
      !activePool.some((m) => m === state.model || m.split(":")[0] === state.model.split(":")[0])
    ) {
      state.model = modelsData.default_model || activePool[0];
    }

    document.getElementById("ollamaDot").className = "status-dot " + (state.ollamaOnline ? "online" : "offline");
    document.getElementById("ollamaStatusText").textContent = state.ollamaOnline
      ? `Ollama · ${state.installedModels.length} model(s)`
      : "Ollama offline";
    document.getElementById("activeModelLabel").textContent = state.model;
    updateTerminalHeader();
    renderModelPopover();
    renderModelManagerTab();
    updateModelDiscoveryBanner();
    if (manual) showToast("Refreshed Ollama models");
  } catch {
    document.getElementById("ollamaDot").className = "status-dot offline";
    document.getElementById("ollamaStatusText").textContent = "Server offline";
  }
}

window.selectModel = function (modelName) {
  state.model = modelName;
  document.getElementById("activeModelLabel").textContent = modelName;
  closeAllPopovers();
  updateTerminalHeader();
  renderModelPopover();
  renderModelManagerTab();
  showToast(`Model: ${modelName}`);
};

function renderModelPopover() {
  const pop = document.getElementById("modelPopover");
  if (!pop) return;
  let html = '<div class="mp-section">Agent Models</div>';
  const agentList = state.agentAddedModels.length ? state.agentAddedModels : state.installedModels;
  if (!agentList.length) {
    html += '<div class="mp-item"><span class="mp-sub">No Ollama models found. Pull a model below or run: ollama pull qwen3.5:4b</span></div>';
  }
  for (const m of agentList) {
    html += `
      <button type="button" class="mp-item ${state.model === m ? "selected" : ""}" onclick="selectModel('${escHtml(m)}')">
        <div class="mp-row"><span class="mp-name">${escHtml(m)}</span><span class="mp-badge installed">${state.model === m ? "Active" : "Agent"}</span></div>
      </button>`;
  }

  html += '<div class="mp-section">Recommended Presets</div>';
  for (const p of state.presets || []) {
    const target = p.matched_name || p.id;
    const isSel = state.model === target || state.model === p.id;
    if (p.installed) {
      html += `
        <button type="button" class="mp-item ${isSel ? "selected" : ""}" onclick="selectModel('${escHtml(target)}')">
          <div class="mp-row"><span class="mp-name">${escHtml(p.id)}</span><span class="mp-badge installed">Installed</span></div>
          <span class="mp-sub">${escHtml(p.label)}</span>
        </button>`;
    } else {
      html += `
        <div class="mp-item">
          <div class="mp-row"><span class="mp-name">${escHtml(p.id)}</span><span class="mp-badge">Not Installed</span></div>
          <span class="mp-sub">${escHtml(p.label)}</span>
          <div class="mp-pull-row">
            <span>${escHtml(p.pull_cmd)}</span>
            <button type="button" class="mp-copy" onclick="event.stopPropagation(); copyText('${escHtml(p.pull_cmd)}', this)">Copy</button>
          </div>
        </div>`;
    }
  }
  pop.innerHTML = html;
}

function renderModelManagerTab() {
  const agentBox = document.getElementById("mmAgentList");
  const discBox = document.getElementById("mmDiscoveredList");
  const presetsBox = document.getElementById("mmPresetsList");
  const instBox = document.getElementById("mmInstalledList");
  if (!presetsBox || !instBox) return;

  if (agentBox) {
    agentBox.innerHTML = state.agentAddedModels.length
      ? state.agentAddedModels.map((m) => `
        <div class="mm-card"><div class="mm-top">
          <div class="mp-name">${escHtml(m)} <span class="mp-badge installed">${state.model === m ? "Active" : "Added"}</span></div>
          <button type="button" class="sec-btn" onclick="selectModel('${escHtml(m)}')">Use</button>
        </div></div>`).join("")
      : '<div class="field-hint">No agent models added yet.</div>';
  }

  if (discBox) {
    const discCards = (state.discoveredModels || []).map((d) => `
      <div class="mm-card"><div class="mm-top">
        <div><div class="mp-name">${escHtml(d.name)} <span class="mp-badge">Discovered</span></div><div class="mp-sub">${formatModelSize(d.size)}</div></div>
        <div class="mm-actions">
          <button type="button" class="primary-btn" onclick="addDiscoveredModel('${escHtml(d.name)}')">Add to Agent</button>
          <button type="button" class="sec-btn" onclick="dismissDiscoveredModel('${escHtml(d.name)}')">Dismiss</button>
        </div>
      </div></div>`);
    const dismCards = (state.dismissedModels || []).map((name) => `
      <div class="mm-card"><div class="mm-top">
        <div><div class="mp-name">${escHtml(name)} <span class="mp-badge">Dismissed</span></div></div>
        <div class="mm-actions">
          <button type="button" class="sec-btn" onclick="addDiscoveredModel('${escHtml(name)}')">Add to Agent</button>
          <button type="button" class="sec-btn" onclick="restoreDiscoveredModel('${escHtml(name)}')">Undismiss</button>
        </div>
      </div></div>`);
    discBox.innerHTML = (discCards.length || dismCards.length)
      ? discCards.concat(dismCards).join("")
      : '<div class="field-hint">All installed models are already added to the agent.</div>';
  }

  presetsBox.innerHTML = (state.presets || []).map((p) => {
    const safeId = p.id.replace(/[^a-z0-9]/gi, "_");
    return `
      <div class="mm-card">
        <div class="mm-top">
          <div>
            <div class="mp-name">${escHtml(p.id)} <span class="mp-badge ${p.installed ? "installed" : ""}">${p.installed ? "Installed" : "Not Installed"}</span></div>
            <div class="mp-sub">${escHtml(p.label)} — ${escHtml(p.description)}</div>
          </div>
          <div class="mm-actions">
            ${p.installed
              ? `<button type="button" class="sec-btn" onclick="selectModel('${escHtml(p.matched_name || p.id)}')">Use</button>`
              : `<button type="button" class="sec-btn" onclick="pullOllamaModel('${escHtml(p.id)}', '${safeId}')">Pull Model</button>
                 <button type="button" class="sec-btn" onclick="copyText('${escHtml(p.pull_cmd)}', this)">Copy cmd</button>`}
          </div>
        </div>
        <div id="pullWrap_${safeId}" style="display:none;">
          <div class="pull-prog"><div class="pull-prog-bar" id="pullBar_${safeId}"></div></div>
          <div class="field-hint" id="pullTxt_${safeId}">Starting pull...</div>
        </div>
      </div>`;
  }).join("");

  if (!state.installedModels.length) {
    instBox.innerHTML = '<div class="field-hint">No installed Ollama models found.</div>';
    return;
  }
  instBox.innerHTML = state.installedModels.map((m) => {
    const meta = state.modelsMeta.find((x) => (x.name || x.model) === m) || {};
    const sizeGb = meta.size ? (meta.size / 1e9).toFixed(2) + " GB" : "";
    const det = meta.details || {};
    const sub = [det.parameter_size, det.quantization_level, det.family, sizeGb].filter(Boolean).join(" · ");
    return `
      <div class="mm-card">
        <div class="mm-top">
          <div>
            <div class="mp-name">${escHtml(m)}</div>
            <div class="mp-sub">${escHtml(sub || "Local GGUF model")}</div>
          </div>
          <div class="mm-actions">
            <button type="button" class="sec-btn" onclick="inspectOllamaModel('${escHtml(m)}')">Inspect</button>
            <button type="button" class="danger-btn" onclick="deleteOllamaModel('${escHtml(m)}')">Delete</button>
          </div>
        </div>
      </div>`;
  }).join("");
}

window.pullOllamaModel = async function (name, safeId) {
  const wrap = document.getElementById(`pullWrap_${safeId}`);
  const bar = document.getElementById(`pullBar_${safeId}`);
  const txt = document.getElementById(`pullTxt_${safeId}`);
  wrap.style.display = "block";
  txt.textContent = `Pulling ${name}...`;
  try {
    const resp = await fetch("/ollama/pull", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    const reader = resp.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const lines = buf.split("\n");
      buf = lines.pop() || "";
      for (const l of lines) {
        if (!l.trim()) continue;
        let ev;
        try { ev = JSON.parse(l); } catch { continue; }
        if (ev.error) throw new Error(ev.error);
        if (ev.total && ev.completed) {
          const pct = Math.min(100, Math.round((ev.completed / ev.total) * 100));
          bar.style.width = pct + "%";
          txt.textContent = `${ev.status || "downloading"} (${pct}%)`;
        } else if (ev.status) {
          txt.textContent = ev.status;
        }
      }
    }
    bar.style.width = "100%";
    txt.textContent = "Pull complete!";
    await refreshModelsAndHealth();
    showToast(`Installed ${name}`);
  } catch (err) {
    txt.textContent = "Error: " + err.message;
  }
};

window.inspectOllamaModel = async function (name) {
  const box = document.getElementById("mmInspectBox");
  const title = document.getElementById("mmInspectTitle");
  const pre = document.getElementById("mmInspectPre");
  box.style.display = "block";
  title.textContent = `Inspect: ${name}`;
  pre.textContent = "Loading /api/show...";
  try {
    const r = await fetch("/ollama/show", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    const d = await r.json();
    pre.textContent = JSON.stringify(d, null, 2);
  } catch (err) {
    pre.textContent = err.message;
  }
};

window.deleteOllamaModel = async function (name) {
  if (!confirm(`Delete local model "${name}" from Ollama disk storage?`)) return;
  try {
    const r = await fetch("/ollama/delete", {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    if (!r.ok) throw new Error((await r.json()).detail || "Delete failed");
    await refreshModelsAndHealth();
    showToast(`Deleted ${name}`);
  } catch (err) {
    showToast(err.message);
  }
};

// ── Dual Workspace & Terminal Console ─────────────────────
window.switchWorkspace = function (mode) {
  state.workspace = mode;
  document.getElementById("webView").classList.toggle("active", mode === "web");
  document.getElementById("terminalView").classList.toggle("active", mode === "terminal");
  document.getElementById("tabWeb").classList.toggle("active", mode === "web");
  document.getElementById("tabTerm").classList.toggle("active", mode === "terminal");
  if (mode === "terminal") {
    initTerminalWelcome();
    document.getElementById("termInput").focus();
  }
};

function updateTerminalHeader() {
  const el = document.getElementById("termMetaLine");
  if (el) el.textContent = `aria-cli  |  ${state.model}  |  ${state.explainMode}`;
}

function appendTermLine(cls, text) {
  const out = document.getElementById("termOutput");
  const div = document.createElement("div");
  div.className = "term-line " + cls;
  div.textContent = text;
  out.appendChild(div);
  if (state.settings.terminal_auto_scroll) out.scrollTop = out.scrollHeight;
  return div;
}

function initTerminalWelcome() {
  const out = document.getElementById("termOutput");
  if (out.childElementCount > 0) return;
  appendTermLine("sys", `ARIA Terminal  ·  ${state.model}  ·  ${state.explainMode}`);
  appendTermLine("ai", nextWelcomeSentence());
  appendTermLine("sys", "Type a prompt or /help for commands.");
}

window.onTerminalKey = async function (e) {
  const inp = document.getElementById("termInput");
  if (e.key === "ArrowUp") {
    e.preventDefault();
    if (state.termCmdHistory.length && state.termHistIdx < state.termCmdHistory.length - 1) {
      state.termHistIdx++;
      inp.value = state.termCmdHistory[state.termCmdHistory.length - 1 - state.termHistIdx];
    }
    return;
  }
  if (e.key === "ArrowDown") {
    e.preventDefault();
    if (state.termHistIdx > 0) {
      state.termHistIdx--;
      inp.value = state.termCmdHistory[state.termCmdHistory.length - 1 - state.termHistIdx];
    } else {
      state.termHistIdx = -1;
      inp.value = "";
    }
    return;
  }
  if (e.key !== "Enter") return;
  const raw = inp.value.trim();
  if (!raw || state.busy) return;
  inp.value = "";
  state.termCmdHistory.push(raw);
  if (state.termCmdHistory.length > state.settings.terminal_history_limit) state.termCmdHistory.shift();
  state.termHistIdx = -1;
  appendTermLine("user", `aria> ${raw}`);

  if (raw.startsWith("/")) {
    await handleTerminalSlashCommand(raw);
    return;
  }

  const chat = getCurrentChat();
  if (!chat.messages.length) chat.title = raw.slice(0, 44) + (raw.length > 44 ? "…" : "");
  chat.model = state.model;
  chat.explain_mode = state.explainMode;
  chat.messages.push({ role: "user", content: raw });
  persistChat(chat);
  renderHistorySidebar();

  const aiLine = appendTermLine("ai", "...");
  const res = await executeStreamingChat(raw, (content, thinking) => {
    const parsed = splitThinkingAndAnswer(content, thinking);
    aiLine.textContent = (parsed.thinking ? `[thought]\n${parsed.thinking}\n\n` : "") + (parsed.body || "...");
    if (state.settings.terminal_auto_scroll) {
      const out = document.getElementById("termOutput");
      out.scrollTop = out.scrollHeight;
    }
  });

  const parsed = splitThinkingAndAnswer(res.content, res.thinking);
  aiLine.textContent = parsed.body || res.content;
  if (state.settings.terminal_verbose_stats && res.meta) {
    const m = res.meta;
    const stats = [
      m.model,
      m.tokens_per_sec ? `${m.tokens_per_sec} tok/s` : "",
      m.prompt_eval_count ? `prompt=${m.prompt_eval_count}` : "",
      m.ttft_ms ? `ttft=${m.ttft_ms}ms` : "",
      m.elapsed_ms ? `total=${(m.elapsed_ms / 1000).toFixed(2)}s` : "",
    ].filter(Boolean).join(" | ");
    if (stats) appendTermLine("sys", `[${stats}]`);
  }

  if (res.content.trim()) {
    chat.messages.push({ role: "assistant", content: res.content, thinking: res.thinking, meta: res.meta });
    persistChat(chat);
    renderHistorySidebar();
  }
};

async function handleTerminalSlashCommand(raw) {
  const parts = raw.split(/\s+/);
  const cmd = parts[0].toLowerCase();
  const arg = parts.slice(1).join(" ").trim();

  if (cmd === "/help") {
    appendTermLine(
      "sys",
      "Commands:\n  /help         Show this menu\n  /model [name] List or switch installed Ollama model\n  /mode [name]  Switch Explain Mode (normal, simple, step_by_step, technical)\n  /status       Show Ollama, /api/ps memory & hardware status\n  /unload       Unload active model from GPU/RAM\n  /save [fmt]   Save current chat (default format from Settings)\n  /saveall      Save all chats to JSON backup\n  /lock         Lock workspace immediately (if App Lock enabled)\n  /clear        Clear terminal output"
    );
    return;
  }
  if (cmd === "/lock") {
    await lockWorkspaceNow();
    return;
  }
  if (cmd === "/clear") {
    document.getElementById("termOutput").innerHTML = "";
    initTerminalWelcome();
    return;
  }
  if (cmd === "/unload") {
    const r = await fetch("/ollama/unload", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: state.model }) });
    const d = await r.json();
    appendTermLine("sys", `Unloaded: ${(d.models || []).join(", ") || state.model}`);
    return;
  }
  if (cmd === "/save") {
    const fmt = arg === "json" || arg === "md" ? arg : state.settings.terminal_default_save_format;
    await saveCurrentChatAs(fmt);
    appendTermLine("sys", `Saved current chat as .${fmt}`);
    return;
  }
  if (cmd === "/saveall") {
    saveAllChats("json");
    appendTermLine("sys", "Saved all chats (.json).");
    return;
  }
  if (cmd === "/status") {
    const [hRes, psRes] = await Promise.all([fetch("/health"), fetch("/ollama/ps")]);
    const h = await hRes.json();
    const ps = await psRes.json();
    const loaded = (ps.models || []).map((m) => `${m.name} (ctx=${m.context_length || "?"})`).join(", ") || "none";
    const ram = h.hardware ? `${Math.round(h.hardware.ram_available_mb)} MB free` : "";
    appendTermLine("sys", `Ollama: ${h.ollama_online ? "Online" : "Offline"} (${h.ollama_url}) | Active: ${state.model} | Loaded: ${loaded} | Mode: ${state.explainMode} | RAM: ${ram}`);
    return;
  }
  if (cmd === "/model") {
    if (!arg) appendTermLine("sys", `Active: ${state.model}\nInstalled: ${state.installedModels.join(", ") || "none"}`);
    else if (state.installedModels.includes(arg)) { selectModel(arg); appendTermLine("sys", `Switched model to ${arg}`); }
    else appendTermLine("sys", `Model '${arg}' not installed. Available: ${state.installedModels.join(", ")}`);
    return;
  }
  if (cmd === "/mode") {
    const valid = ["normal", "simple", "step_by_step", "technical"];
    if (!arg) appendTermLine("sys", `Active mode: ${state.explainMode} (${valid.join(", ")})`);
    else if (valid.includes(arg)) { setExplainMode(arg, document.querySelector(`.mode-pill[data-mode="${arg}"]`)); appendTermLine("sys", `Explain mode set to ${arg}`); }
    else appendTermLine("sys", `Invalid mode '${arg}'.`);
    return;
  }
  appendTermLine("sys", `Unknown command '${cmd}'. Type /help.`);
}

// ── Explain Mode & Local File Context ─────────────────────
window.setExplainMode = function (modeId, btn) {
  state.explainMode = modeId;
  document.querySelectorAll(".mode-pill").forEach((b) => b.classList.remove("active"));
  if (btn) btn.classList.add("active");
  updateTerminalHeader();
};

async function refreshSessionFile() {
  try {
    const r = await fetch(`/files/${encodeURIComponent(state.sessionId)}`);
    const d = await r.json();
    state.attachedFile = d.file || null;
  } catch { state.attachedFile = null; }
  renderAttachedFileChip();
}

function renderAttachedFileChip() {
  const slot = document.getElementById("attachedFileSlot");
  if (!state.attachedFile) { slot.innerHTML = ""; return; }
  const f = state.attachedFile;
  slot.innerHTML = `<span class="file-chip">${escHtml(f.filename)} (${f.context_chars} chars) <button type="button" onclick="detachFile()" title="Remove">&times;</button></span>`;
}

async function uploadFile(file) {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("session_id", state.sessionId);
  document.getElementById("attachedFileSlot").innerHTML = '<span class="file-chip">Reading file...</span>';
  try {
    const r = await fetch("/files/upload", { method: "POST", body: fd });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Upload failed");
    state.attachedFile = d;
    renderAttachedFileChip();
    showToast(`Attached ${d.filename}`);
  } catch (err) {
    document.getElementById("attachedFileSlot").innerHTML = "";
    showToast(err.message);
  }
}

window.handleFileUpload = async function (input) {
  const file = input.files && input.files[0];
  if (file) await uploadFile(file);
  input.value = "";
};

window.detachFile = async function () {
  state.attachedFile = null;
  renderAttachedFileChip();
  try { await fetch(`/files/${encodeURIComponent(state.sessionId)}`, { method: "DELETE" }); } catch {}
};

// ── 6-Tab Settings Modal & Live Preference Application ────
function applyPreferencesToDom(s) {
  // Theme: dark | light | system
  let effective = s.theme;
  if (effective === "system") {
    effective = window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }
  document.documentElement.setAttribute("data-theme", effective);
  document.getElementById("themeOptDark")?.classList.toggle("active", s.theme === "dark");
  document.getElementById("themeOptLight")?.classList.toggle("active", s.theme === "light");
  document.getElementById("themeOptSystem")?.classList.toggle("active", s.theme === "system");

  // Font size & Column width & Terminal font size
  const fsMap = { compact: "13px", default: "14.5px", comfortable: "16px" };
  const cwMap = { standard: "760px", wide: "920px", full: "1120px" };
  document.documentElement.style.setProperty("--ui-font-size", fsMap[s.font_size] || "14.5px");
  document.documentElement.style.setProperty("--col-width", cwMap[s.column_width] || "760px");
  document.documentElement.style.setProperty("--term-font-size", `${s.terminal_font_size || 13}px`);

  const inp = document.getElementById("inp");
  if (inp) {
    inp.placeholder = s.send_key === "ctrl_enter"
      ? "Ask anything offline... (Ctrl+Enter to send, or drop .txt/.md/.pdf)"
      : "Ask anything offline... (Enter to send, Shift+Enter for new line)";
  }
}

async function loadSettings() {
  try {
    const r = await fetch("/settings");
    if (r.ok) {
      state.settings = { ...state.settings, ...(await r.json()) };
      applyPreferencesToDom(state.settings);
      state.explainMode = state.settings.default_explain_mode || "normal";
      setExplainMode(state.explainMode, document.querySelector(`.mode-pill[data-mode="${state.explainMode}"]`));
    }
  } catch {}
}

window.setSettingTheme = function (theme) {
  state.settings.theme = theme;
  applyPreferencesToDom(state.settings);
};

function populateAgentProfilesSelect() {
  const sel = document.getElementById("setProfileSelect");
  if (!sel) return;
  const profiles = state.settings.agent_profiles || [];
  sel.innerHTML = profiles.map((p) => `<option value="${escHtml(p.id)}">${escHtml(p.name)}</option>`).join("");
  sel.value = state.settings.active_profile_id || (profiles[0]?.id || "general");
}

window.onProfileSelected = function (profileId) {
  state.settings.active_profile_id = profileId;
  const p = (state.settings.agent_profiles || []).find((x) => x.id === profileId);
  if (p) document.getElementById("setCustomPrompt").value = p.prompt;
};

window.saveNewAgentProfile = function () {
  const nameEl = document.getElementById("newProfileName");
  const name = nameEl.value.trim();
  const prompt = document.getElementById("setCustomPrompt").value.trim();
  if (!name || !prompt) { showToast("Enter a profile name and prompt"); return; }
  const id = "prof_" + Date.now();
  state.settings.agent_profiles.push({ id, name, prompt });
  state.settings.active_profile_id = id;
  nameEl.value = "";
  populateAgentProfilesSelect();
  showToast(`Added profile: ${name}`);
};

window.deleteSelectedAgentProfile = function () {
  if ((state.settings.agent_profiles || []).length <= 1) { showToast("Keep at least 1 profile"); return; }
  const cur = document.getElementById("setProfileSelect").value;
  state.settings.agent_profiles = state.settings.agent_profiles.filter((p) => p.id !== cur);
  const first = state.settings.agent_profiles[0];
  state.settings.active_profile_id = first.id;
  populateAgentProfilesSelect();
  document.getElementById("setCustomPrompt").value = first.prompt;
};

window.openSettingsModal = function () {
  const s = state.settings;
  applyPreferencesToDom(s);
  document.getElementById("setDisplayName").value = s.display_name || "";
  document.getElementById("setFontSize").value = s.font_size || "default";
  document.getElementById("setColWidth").value = s.column_width || "standard";
  document.getElementById("setSendKey").value = s.send_key || "enter";
  document.getElementById("setShowStats").checked = s.show_stats !== false;

  document.getElementById("setOllamaUrl").value = s.ollama_url || "http://127.0.0.1:11434";
  document.getElementById("setNumCtx").value = String(s.num_ctx || 8192);
  document.getElementById("setKeepAlive").value = String(s.keep_alive ?? "15m");
  document.getElementById("setTemp").value = s.temperature ?? 0.7;
  document.getElementById("tempVal").textContent = String(s.temperature ?? 0.7);
  document.getElementById("setTopP").value = s.top_p ?? 0.9;
  document.getElementById("topPVal").textContent = String(s.top_p ?? 0.9);
  document.getElementById("setRepeatPen").value = s.repeat_penalty ?? 1.1;
  document.getElementById("repVal").textContent = String(s.repeat_penalty ?? 1.1);
  document.getElementById("setNumPredict").value = s.num_predict ?? 1024;
  document.getElementById("setSeed").value = s.seed ?? "";
  document.getElementById("setThink").checked = Boolean(s.think);
  document.getElementById("setStream").checked = s.stream !== false;
  document.getElementById("setJsonFormat").checked = Boolean(s.json_format);

  populateAgentProfilesSelect();
  document.getElementById("setDefaultMode").value = s.default_explain_mode || "normal";
  document.getElementById("setCustomPrompt").value = s.custom_system_prompt || "";
  document.getElementById("setMaxTurns").value = s.max_turns ?? 20;
  document.getElementById("setWarnPct").value = s.context_guard_warn_pct ?? 80;
  document.getElementById("setMaxFileChars").value = String(s.max_file_chars || 16000);
  document.getElementById("setPinFile").checked = s.pin_attached_file !== false;

  document.getElementById("setTermFontSize").value = String(s.terminal_font_size || 13);
  document.getElementById("setTermHistLimit").value = s.terminal_history_limit || 50;
  document.getElementById("setTermSaveFmt").value = s.terminal_default_save_format || "md";
  document.getElementById("setTermScroll").checked = s.terminal_auto_scroll !== false;
  document.getElementById("setTermVerbose").checked = s.terminal_verbose_stats !== false;

  document.getElementById("setAutoDetectModels").checked = s.auto_detect_models !== false;
  document.getElementById("setPersEnabled").checked = Boolean(s.personalization_enabled);
  document.getElementById("setPersAutoLearn").checked = s.personalization_auto_learn !== false;
  document.getElementById("setPersistChats").checked = Boolean(s.persist_chats);

  renderModelManagerTab();
  refreshRunningPs();
  loadPersonalizationItems();
  refreshSecurityUi();
  document.getElementById("settingsModal").classList.add("open");
};

window.closeSettingsModal = function () {
  document.getElementById("settingsModal").classList.remove("open");
};

window.switchSettingsTab = function (tab, btn) {
  document.querySelectorAll(".stab-btn").forEach((b) => b.classList.remove("active"));
  document.querySelectorAll(".stab-pane").forEach((p) => p.classList.remove("active"));
  if (btn) btn.classList.add("active");
  document.getElementById("stab-" + tab)?.classList.add("active");
};

window.checkOllamaVersionAndStatus = async function () {
  const url = document.getElementById("setOllamaUrl").value.trim();
  const out = document.getElementById("ollamaVersionOut");
  out.textContent = "Checking /api/version & /api/tags...";
  try {
    const r = await fetch("/ollama/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ollama_url: url }),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Invalid URL");
    out.textContent = d.online
      ? `Connected — Ollama v${d.version} · ${d.count} model(s): ${d.models.join(", ")}`
      : `Offline — ${d.error || "unreachable"}`;
  } catch (err) {
    out.textContent = err.message;
  }
};

window.refreshRunningPs = async function () {
  const out = document.getElementById("ollamaPsOut");
  if (!out) return;
  try {
    const r = await fetch("/ollama/ps");
    const d = await r.json();
    const list = d.models || [];
    if (!list.length) {
      out.textContent = "No models currently loaded in VRAM/RAM.";
      return;
    }
    out.textContent = list.map((m) => {
      const gb = m.size ? (m.size / 1e9).toFixed(2) + " GB" : "?";
      return `${m.name || m.model} (${gb}, ctx=${m.context_length || "?"})`;
    }).join(" · ");
  } catch {
    out.textContent = "Could not query /api/ps.";
  }
};

window.unloadRunningModels = async function () {
  try {
    const r = await fetch("/ollama/unload", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) });
    const d = await r.json();
    await refreshRunningPs();
    showToast(d.models?.length ? `Unloaded: ${d.models.join(", ")}` : "No loaded models to unload");
  } catch { showToast("Unload failed"); }
};

window.saveSettingsForm = async function () {
  const seedRaw = document.getElementById("setSeed").value.trim();
  const payload = {
    ...state.settings,
    display_name: document.getElementById("setDisplayName").value.trim(),
    font_size: document.getElementById("setFontSize").value,
    column_width: document.getElementById("setColWidth").value,
    send_key: document.getElementById("setSendKey").value,
    show_stats: document.getElementById("setShowStats").checked,

    ollama_url: document.getElementById("setOllamaUrl").value.trim() || "http://127.0.0.1:11434",
    num_ctx: parseInt(document.getElementById("setNumCtx").value, 10),
    keep_alive: document.getElementById("setKeepAlive").value,
    temperature: parseFloat(document.getElementById("setTemp").value),
    top_p: parseFloat(document.getElementById("setTopP").value),
    repeat_penalty: parseFloat(document.getElementById("setRepeatPen").value),
    num_predict: parseInt(document.getElementById("setNumPredict").value, 10) || 1024,
    seed: seedRaw ? parseInt(seedRaw, 10) : null,
    think: document.getElementById("setThink").checked,
    stream: document.getElementById("setStream").checked,
    json_format: document.getElementById("setJsonFormat").checked,

    active_profile_id: document.getElementById("setProfileSelect").value,
    default_explain_mode: document.getElementById("setDefaultMode").value,
    custom_system_prompt: document.getElementById("setCustomPrompt").value.trim(),
    max_turns: parseInt(document.getElementById("setMaxTurns").value, 10) || 20,
    context_guard_warn_pct: parseInt(document.getElementById("setWarnPct").value, 10) || 80,
    max_file_chars: parseInt(document.getElementById("setMaxFileChars").value, 10) || 16000,
    pin_attached_file: document.getElementById("setPinFile").checked,

    terminal_font_size: parseInt(document.getElementById("setTermFontSize").value, 10) || 13,
    terminal_history_limit: parseInt(document.getElementById("setTermHistLimit").value, 10) || 50,
    terminal_default_save_format: document.getElementById("setTermSaveFmt").value,
    terminal_auto_scroll: document.getElementById("setTermScroll").checked,
    terminal_verbose_stats: document.getElementById("setTermVerbose").checked,

    auto_detect_models: document.getElementById("setAutoDetectModels").checked,
    personalization_enabled: document.getElementById("setPersEnabled").checked,
    personalization_auto_learn: document.getElementById("setPersAutoLearn").checked,
    persist_chats: document.getElementById("setPersistChats").checked,
  };

  try {
    const wasPersisting = Boolean(state.settings.persist_chats);
    const r = await fetch("/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Failed saving settings");
    state.settings = d.settings;
    applyPreferencesToDom(state.settings);
    updatePrivacyStatusPills();
    if (!wasPersisting && state.settings.persist_chats) {
      for (const ch of state.chats) {
        if (ch.messages && ch.messages.length) await persistChat(ch);
      }
    }
    setExplainMode(state.settings.default_explain_mode, document.querySelector(`.mode-pill[data-mode="${state.settings.default_explain_mode}"]`));
    const curChat = getCurrentChat();
    if (!curChat.messages.length) renderMessages(curChat);
    closeSettingsModal();
    refreshModelsAndHealth();
    showToast("Preferences saved");
  } catch (err) {
    showToast(err.message);
  }
};

window.resetSettingsForm = async function () {
  const r = await fetch("/settings/reset", { method: "POST" });
  const d = await r.json();
  state.settings = d.settings;
  openSettingsModal();
  showToast("Reset to defaults");
};

window.exportSettingsProfile = function () {
  window.location = "/settings/export";
  showToast("Exported settings profile");
};

window.handleImportSettings = async function (input) {
  const file = input.files && input.files[0];
  if (!file) return;
  try {
    const parsed = JSON.parse(await file.text());
    const r = await fetch("/settings/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(parsed),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Invalid settings file");
    state.settings = d.settings;
    applyPreferencesToDom(state.settings);
    openSettingsModal();
    showToast("Imported settings profile");
  } catch (err) {
    showToast("Import error: " + err.message);
  } finally {
    input.value = "";
  }
};

window.clearAllHistoryDoubleConfirm = async function () {
  if (!confirm("Delete ALL saved local chats from this device?")) return;
  if (!confirm("Second confirmation: this cannot be undone unless you exported a JSON backup. Continue?")) return;
  await fetch("/chats", { method: "DELETE" });
  state.chats = [];
  newChat();
  closeSettingsModal();
  showToast("All chats cleared");
};

// ── Opt-In Local Personalization Memory ───────────────────
async function loadPersonalizationItems() {
  try {
    const r = await fetch("/personalization");
    if (!r.ok) return;
    const d = await r.json();
    state.personalizationItems = d.items || [];
    renderPersonalizationItems();
  } catch {}
}

function renderPersonalizationItems() {
  const box = document.getElementById("persItemsList");
  if (!box) return;
  if (!state.personalizationItems.length) {
    box.innerHTML = '<div class="field-hint">No personalization memories stored yet.</div>';
    return;
  }
  box.innerHTML = state.personalizationItems.map((it) => `
    <div class="mm-card"><div class="mm-top">
      <div>
        <div class="mp-name">${escHtml(it.content)}</div>
        <div class="mp-sub">${escHtml(it.category || "preference")} · ${escHtml(it.source || "manual")}</div>
      </div>
      <div class="mm-actions">
        <button type="button" class="sec-btn" onclick="editPersonalizationMemory('${escHtml(it.id)}')">Edit</button>
        <button type="button" class="danger-btn" onclick="deletePersonalizationMemory('${escHtml(it.id)}')">Delete</button>
      </div>
    </div></div>`).join("");
}

window.addPersonalizationMemory = async function () {
  const inp = document.getElementById("newPersInput");
  const cat = document.getElementById("newPersCat").value;
  const content = inp.value.trim();
  if (!content) { showToast("Enter a preference first"); return; }
  try {
    const r = await fetch("/personalization/items", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content, category: cat }),
    });
    if (!r.ok) throw new Error((await r.json()).detail || "Failed");
    inp.value = "";
    await loadPersonalizationItems();
    showToast("Preference added");
  } catch (err) { showToast(err.message); }
};

window.editPersonalizationMemory = async function (id) {
  const item = state.personalizationItems.find((x) => x.id === id);
  if (!item) return;
  const updated = prompt("Edit preference:", item.content);
  if (!updated || !updated.trim()) return;
  await fetch(`/personalization/items/${encodeURIComponent(id)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ content: updated.trim(), category: item.category || "preference" }),
  });
  await loadPersonalizationItems();
};

window.deletePersonalizationMemory = async function (id) {
  await fetch(`/personalization/items/${encodeURIComponent(id)}`, { method: "DELETE" });
  await loadPersonalizationItems();
};

window.wipePersonalizationMemory = async function () {
  if (!confirm("Wipe all stored personalization preferences?")) return;
  await fetch("/personalization", { method: "DELETE" });
  state.personalizationItems = [];
  renderPersonalizationItems();
  showToast("Personalization memory wiped");
};

// ── Offline Security, Lock Screen, TOTP MFA & Recovery ────
async function refreshSecurityStatus() {
  try {
    const r = await fetch("/security/status");
    if (r.ok) state.security = await r.json();
  } catch {}
  updatePrivacyStatusPills();
}

function renderLockScreen(sec) {
  const lockEl = document.getElementById("lockScreen");
  const shellEl = document.getElementById("shell");
  if (!sec.enabled || sec.unlocked) {
    lockEl.style.display = "none";
    shellEl.style.display = "flex";
    return false;
  }
  shellEl.style.display = "none";
  lockEl.style.display = "flex";
  document.getElementById("lockTotpRow").style.display = (sec.totp_enabled && sec.totp_required) ? "block" : "none";
  document.getElementById("lockError").style.display = "none";
  document.getElementById("lockCredInput").value = "";
  document.getElementById("lockTotpInput").value = "";
  document.getElementById("lockRecoveryInput").value = "";
  setTimeout(() => document.getElementById("lockCredInput")?.focus(), 50);
  return true;
}

window.toggleRecoveryMode = function () {
  state.recoveryMode = !state.recoveryMode;
  document.getElementById("lockNormalFields").style.display = state.recoveryMode ? "none" : "block";
  document.getElementById("lockRecoveryFields").style.display = state.recoveryMode ? "block" : "none";
  document.getElementById("lockRecoveryToggle").textContent = state.recoveryMode ? "Use Password / PIN" : "Use Recovery Code";
};

window.submitUnlock = async function () {
  const errEl = document.getElementById("lockError");
  errEl.style.display = "none";
  const body = state.recoveryMode
    ? { recovery_code: document.getElementById("lockRecoveryInput").value.trim() }
    : {
        credential: document.getElementById("lockCredInput").value,
        totp_code: document.getElementById("lockTotpInput").value.trim(),
      };
  try {
    const r = await fetch("/security/unlock", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const d = await r.json();
    if (!r.ok) {
      errEl.textContent = d.detail || "Invalid credentials.";
      errEl.style.display = "block";
      return;
    }
    state.security = d.security;
    state.recoveryMode = false;
    document.getElementById("lockNormalFields").style.display = "block";
    document.getElementById("lockRecoveryFields").style.display = "none";
    document.getElementById("lockRecoveryToggle").textContent = "Use Recovery Code";
    renderLockScreen(state.security);
    await bootUnlockedWorkspace();
  } catch (err) {
    errEl.textContent = "Unlock failed: " + err.message;
    errEl.style.display = "block";
  }
};

window.lockWorkspaceNow = async function () {
  closeSettingsModal();
  const r = await fetch("/security/lock", { method: "POST" });
  const d = await r.json();
  state.security = d.security;
  if (!state.settings.persist_chats) {
    state.chats = [];
    document.getElementById("msgs").innerHTML = "";
    renderHistorySidebar();
  }
  renderLockScreen(state.security);
};

function refreshSecurityUi() {
  const sec = state.security || {};
  const badge = document.getElementById("secStatusBadge");
  const disBtn = document.getElementById("secDisableBtn");
  const totpBadge = document.getElementById("totpStatusBadge");
  const totpDisBtn = document.getElementById("totpDisableBtn");
  const recCard = document.getElementById("recoveryCodesCard");
  const autoSel = document.getElementById("secAutoLock");

  if (badge) badge.textContent = sec.enabled ? "Enabled (AES-256-GCM)" : "Disabled";
  if (disBtn) disBtn.style.display = sec.enabled ? "inline-flex" : "none";
  if (totpBadge) totpBadge.textContent = sec.totp_enabled ? "Enabled" : "Off";
  if (totpDisBtn) totpDisBtn.style.display = sec.totp_enabled ? "inline-flex" : "none";
  if (recCard) recCard.style.display = sec.enabled ? "block" : "none";
  if (autoSel) autoSel.value = String(sec.auto_lock_minutes || 0);
}

window.setupSecurityCredentials = async function () {
  const password = document.getElementById("secSetupPassword").value;
  const pin = document.getElementById("secSetupPin").value.trim();
  const auto_lock_minutes = parseInt(document.getElementById("secAutoLock").value, 10) || 0;
  const msgEl = document.getElementById("secActionMsg");
  msgEl.textContent = "";
  try {
    const r = await fetch("/security/setup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: password || null, pin: pin || null, auto_lock_minutes }),
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Setup failed");
    state.security = d.security;
    document.getElementById("secSetupPassword").value = "";
    document.getElementById("secSetupPin").value = "";
    if (d.recovery_codes && d.recovery_codes.length) {
      state.lastRecoveryCodes = d.recovery_codes;
      renderRecoveryCodes(d.recovery_codes);
    }
    refreshSecurityUi();
    updatePrivacyStatusPills();
    msgEl.textContent = "App Lock updated & local protected storage encrypted.";
    showToast("Security updated");
  } catch (err) {
    msgEl.textContent = err.message;
  }
};

function renderRecoveryCodes(codes) {
  const grid = document.getElementById("recoveryCodesGrid");
  const card = document.getElementById("recoveryCodesCard");
  if (!grid || !card) return;
  card.style.display = "block";
  grid.innerHTML = codes.map((c) => `<div class="recovery-code-item">${escHtml(c)}</div>`).join("");
}

window.downloadRecoveryCodes = function () {
  if (!state.lastRecoveryCodes.length) { showToast("Regenerate codes first to view & download"); return; }
  const blob = new Blob(["ARIA Offline Recovery Codes (Single-Use)\n\n" + state.lastRecoveryCodes.join("\n") + "\n"], { type: "text/plain" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "aria_recovery_codes.txt";
  a.click();
  URL.revokeObjectURL(a.href);
};

window.regenerateRecoveryCodes = async function () {
  const r = await fetch("/security/recovery/regenerate", { method: "POST" });
  const d = await r.json();
  if (!r.ok) { showToast(d.detail || "Failed"); return; }
  state.lastRecoveryCodes = d.recovery_codes || [];
  renderRecoveryCodes(state.lastRecoveryCodes);
  showToast("Generated 8 new recovery codes");
};

window.beginTotpSetup = async function () {
  const r = await fetch("/security/totp/begin", { method: "POST" });
  const d = await r.json();
  if (!r.ok) { showToast(d.detail || "Enable Password/PIN first"); return; }
  document.getElementById("totpQrImg").src = d.qr_data_uri;
  document.getElementById("totpSecretText").textContent = d.secret;
  document.getElementById("totpQrWrap").style.display = "block";
};

window.verifyTotpSetup = async function () {
  const code = document.getElementById("totpVerifyInput").value.trim();
  const r = await fetch("/security/totp/verify", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code, required: true }),
  });
  const d = await r.json();
  if (!r.ok) { showToast(d.detail || "Invalid code"); return; }
  document.getElementById("totpQrWrap").style.display = "none";
  document.getElementById("totpVerifyInput").value = "";
  await refreshSecurityStatus();
  refreshSecurityUi();
  showToast("Offline TOTP MFA enabled");
};

window.disableTotpMfa = async function () {
  await fetch("/security/totp/disable", { method: "POST" });
  await refreshSecurityStatus();
  refreshSecurityUi();
  showToast("TOTP MFA disabled");
};

window.disableAppLock = async function () {
  if (!confirm("Disable App Lock and decrypt local storage?")) return;
  const r = await fetch("/security/disable", { method: "POST" });
  const d = await r.json();
  state.security = d.security;
  refreshSecurityUi();
  updatePrivacyStatusPills();
  showToast("App Lock disabled");
};

window.wipeAllLocalData = async function () {
  if (!confirm("Permanently erase ALL local chats, settings, personalization, and App Lock state?")) return;
  await fetch("/security/wipe-all", { method: "POST" });
  window.location.reload();
};

// ── Command Palette (Ctrl+K) ──────────────────────────────
function getPaletteCommands() {
  const cmds = [
    { label: "New Chat", hint: "Start fresh conversation", fn: () => newChat() },
    { label: "Switch to Web Chat", hint: "Editorial chat view", fn: () => switchWorkspace("web") },
    { label: "Switch to Terminal View", hint: "Monospace CLI console", fn: () => switchWorkspace("terminal") },
    { label: "Save This Chat (.md)", hint: "Download Markdown", fn: () => saveCurrentChatAs("md") },
    { label: "Save All Chats (.json)", hint: "Backup archive", fn: () => saveAllChats("json") },
    { label: "Toggle Dark / Light Theme", hint: "Switch appearance", fn: () => { setSettingTheme(state.settings.theme === "light" ? "dark" : "light"); } },
    { label: "Open Settings", hint: "Ctrl+,", fn: () => openSettingsModal() },
  ];
  if (state.security?.enabled) {
    cmds.push({ label: "Lock Workspace Now", hint: "Require unlock", fn: () => lockWorkspaceNow() });
  }
  return cmds;
}

window.openCommandPalette = function () {
  document.getElementById("cmdSearchInput").value = "";
  renderCommandPalette();
  document.getElementById("cmdPaletteModal").classList.add("open");
  setTimeout(() => document.getElementById("cmdSearchInput")?.focus(), 20);
};

window.closeCommandPalette = function () {
  document.getElementById("cmdPaletteModal").classList.remove("open");
};

window.renderCommandPalette = function () {
  const q = (document.getElementById("cmdSearchInput").value || "").toLowerCase().trim();
  const list = document.getElementById("cmdList");
  const filtered = getPaletteCommands().filter((c) => !q || c.label.toLowerCase().includes(q) || c.hint.toLowerCase().includes(q));
  list.innerHTML = filtered.map((c, idx) => `
    <button type="button" class="cmd-item" onclick="runPaletteCommand(${idx})">
      <span>${escHtml(c.label)}</span>
      <span class="kbd-hint">${escHtml(c.hint)}</span>
    </button>`).join("");
  window._cmdFiltered = filtered;
};

window.runPaletteCommand = function (idx) {
  const cmd = (window._cmdFiltered || [])[idx];
  closeCommandPalette();
  if (cmd) cmd.fn();
};

window.onCmdPaletteKey = function (e) {
  if (e.key === "Enter") { e.preventDefault(); runPaletteCommand(0); }
  else if (e.key === "Escape") closeCommandPalette();
};

// ── Responsive & Boot ─────────────────────────────────────
window.autoGrow = function (el) {
  el.style.height = "auto";
  el.style.height = Math.min(el.scrollHeight, 180) + "px";
};

window.onComposerKey = function (e) {
  if (state.settings.send_key === "ctrl_enter") {
    if (e.key === "Enter" && e.ctrlKey) { e.preventDefault(); sendOrStop(); }
  } else {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendOrStop(); }
  }
};

window.toggleSidebar = function () {
  const sb = document.getElementById("sidebar");
  const bd = document.getElementById("sbBackdrop");
  const open = sb.classList.toggle("open");
  bd.classList.toggle("open", open);
};

window.closeSidebar = function () {
  document.getElementById("sidebar").classList.remove("open");
  document.getElementById("sbBackdrop").classList.remove("open");
};

async function bootUnlockedWorkspace() {
  await loadSettings();
  await loadChatsFromBackend(!state.settings.persist_chats);
  state.sessionId = "c_" + Date.now();
  renderMessages(getCurrentChat());
  renderHistorySidebar();
  updatePrivacyStatusPills();
  refreshModelsAndHealth();
  const viewParam = new URLSearchParams(window.location.search).get("view");
  if (viewParam === "terminal") switchWorkspace("terminal");
}

document.addEventListener("DOMContentLoaded", async () => {
  await refreshSecurityStatus();
  const isLocked = renderLockScreen(state.security);
  if (!isLocked) {
    await bootUnlockedWorkspace();
  }

  setInterval(() => {
    refreshSecurityStatus().then(() => {
      if (state.security?.enabled && !state.security?.unlocked) {
        renderLockScreen(state.security);
      } else {
        refreshModelsAndHealth();
      }
    });
  }, 15000);

  window.addEventListener("focus", () => {
    if (!state.security?.enabled || state.security?.unlocked) {
      refreshModelsAndHealth();
    }
  });

  window.matchMedia("(prefers-color-scheme: light)").addEventListener("change", () => {
    if (state.settings.theme === "system") applyPreferencesToDom(state.settings);
  });

  document.addEventListener("click", () => closeAllPopovers());

  document.addEventListener("keydown", (e) => {
    if (state.security?.enabled && !state.security?.unlocked) return;
    if (e.ctrlKey && e.key.toLowerCase() === "k") {
      e.preventDefault();
      openCommandPalette();
      return;
    }
    if (e.ctrlKey && e.key === ",") {
      e.preventDefault();
      openSettingsModal();
      return;
    }
    if (e.key === "Escape") {
      closeAllPopovers();
      closeSettingsModal();
      closeCommandPalette();
      closeSidebar();
    }
  });

  const composer = document.getElementById("composerContainer");
  if (composer) {
    composer.addEventListener("dragover", (e) => { e.preventDefault(); composer.classList.add("drag-over"); });
    composer.addEventListener("dragleave", () => composer.classList.remove("drag-over"));
    composer.addEventListener("drop", async (e) => {
      e.preventDefault();
      composer.classList.remove("drag-over");
      const file = e.dataTransfer?.files?.[0];
      if (file) await uploadFile(file);
    });
  }
});
