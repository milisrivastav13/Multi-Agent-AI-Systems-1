/* FinSight AI floating assistant. Offline answers are local; online mode uses the optional server endpoint. */
(() => {
  "use strict";
  if (window.__finsightAssistantLoaded) return;
  window.__finsightAssistantLoaded = true;

  const icon = (name) => {
    const paths = {
      bot: '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 4v4M9 13h.01M15 13h.01M9 17h6M2 13h2M20 13h2"/>',
      close: '<path d="m18 6-12 12M6 6l12 12"/>',
      send: '<path d="m22 2-7 20-4-9-9-4 20-7ZM22 2 11 13"/>'
    };
    return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name]}</svg>`;
  };

  const offlineKnowledge = [
    { keys: ["hello", "hi", "hey", "good morning", "good evening"], answer: "Hello! Welcome to FinSight AI. I can help you understand the platform, its six agents, document workflow, research, comparisons and reports. What would you like to explore?" },
    { keys: ["what is finsight", "about finsight", "project", "platform"], answer: "FinSight AI is a multi-agent financial research and business insights platform. It helps users work with financial documents through extraction, risk analysis, research, conversational Q&A, financial comparison and report generation." },
    { keys: ["agent", "six agents", "how many agents"], answer: "FinSight AI includes six specialised agents:\n1. Financial Extraction Agent – extracts structured financial information from documents.\n2. Red Flag Agent – identifies potential risks and unusual indicators.\n3. Research Agent – retrieves relevant information from indexed documents.\n4. Conversational AI Agent – answers questions using available document context.\n5. Financial Comparison Agent – compares companies or financial periods.\n6. Report Agent – prepares comprehensive financial reports." },
    { keys: ["extract", "extraction"], answer: "The Financial Extraction Agent processes supported financial documents and produces structured financial information. Upload and process a document in the workspace to review the available extracted fields." },
    { keys: ["red flag", "risk", "anomal"], answer: "The Red Flag Agent reviews processed financial information for potential risk indicators. Its findings should be treated as items for further review, not as a final audit or investment conclusion." },
    { keys: ["research", "citation", "source", "page number"], answer: "The Research Agent retrieves relevant passages from indexed documents. Where available, review the source document and page references alongside the answer to verify the evidence." },
    { keys: ["compare", "comparison", "year", "company"], answer: "The Financial Comparison Agent supports comparison workflows across companies or financial periods. Make sure the reporting basis, currency, units and financial year are consistent before interpreting results." },
    { keys: ["report", "pdf", "executive summary"], answer: "The Report Agent can assemble a comprehensive financial report. Review its Executive Summary, Key Financials, Red Flags, Company Comparison and Outlook sections, and verify the underlying evidence." },
    { keys: ["login", "register", "account", "password"], answer: "Use the Sign in page if you already have an account, or Create an account to register. Keep your password and authentication details private." },
    { keys: ["offline", "online", "mode"], answer: "Offline mode uses built-in FinSight guidance and does not require an internet connection. Online mode sends your message to the configured server-side AI service. If that service is unavailable, the assistant falls back to offline guidance." },
    { keys: ["help", "what can you do", "capabilities"], answer: "I can explain FinSight AI, its six agents, document processing, research citations, comparison workflows, report generation and basic navigation. For document-specific financial answers, use the relevant workspace agent so the answer can be grounded in your uploaded material." }
  ];

  const offlineReply = (message) => {
    const q = message.toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, " ");
    let best = null, score = 0;
    for (const item of offlineKnowledge) {
      const current = item.keys.reduce((n, key) => n + (q.includes(key) ? Math.max(1, key.split(" ").length) : 0), 0);
      if (current > score) { score = current; best = item; }
    }
    if (best) return best.answer;
    return "I can help with general FinSight AI guidance, including its six agents, document extraction, risk analysis, research citations, financial comparisons and report generation. For a specific company's figures or document-based conclusion, please use the relevant agent with the source document loaded.";
  };

  const panel = document.createElement("section");
  panel.id = "fs-chat-panel";
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-label", "FinSight AI Assistant");
  panel.setAttribute("aria-modal", "false");
  panel.innerHTML = `
    <header class="fs-chat-header">
      <div class="fs-chat-brand">${icon("bot")}</div>
      <div class="fs-chat-heading"><strong>FinSight Assistant</strong><small><span class="fs-chat-live-dot"></span><span id="fs-chat-status">Ready to help</span></small></div>
      <button class="fs-chat-icon-btn" id="fs-chat-clear" type="button" title="Clear conversation" aria-label="Clear conversation">↻</button>
      <button class="fs-chat-icon-btn" id="fs-chat-close" type="button" title="Close chat" aria-label="Close chat">${icon("close")}</button>
    </header>
    <div class="fs-chat-modebar"><span class="fs-chat-mode-label">Assistant mode</span><div class="fs-chat-mode"><button type="button" data-mode="offline" aria-pressed="true">Offline</button><button type="button" data-mode="online" aria-pressed="false">Online</button></div></div>
    <div id="fs-chat-messages" aria-live="polite"><div class="fs-chat-welcome"><strong>Hello! Welcome to FinSight AI 👋</strong>I'm your FinSight assistant. Ask me about the platform, its agents, document workflows, research or reports.</div></div>
    <div class="fs-chat-quick"><button type="button">What is FinSight AI?</button><button type="button">Explain the six agents</button><button type="button">How do I generate a report?</button></div>
    <form class="fs-chat-compose" id="fs-chat-form"><div class="fs-chat-inputwrap"><textarea id="fs-chat-input" rows="1" maxlength="1500" placeholder="Ask me anything about FinSight..." aria-label="Type your message"></textarea><button id="fs-chat-send" type="submit" aria-label="Send message">${icon("send")}</button></div><div class="fs-chat-footnote">FinSight guidance assistant · Verify important financial information with source documents.</div></form>`;
  document.body.appendChild(panel);

  const launcher = document.createElement("button");
  launcher.id = "fs-chat-launcher";
  launcher.type = "button";
  launcher.setAttribute("aria-label", "Open FinSight Assistant");
  launcher.setAttribute("aria-expanded", "false");
  launcher.innerHTML = `${icon("bot")}<span class="fs-launcher-dot"></span>`;
  document.body.appendChild(launcher);

  const messages = panel.querySelector("#fs-chat-messages");
  const input = panel.querySelector("#fs-chat-input");
  const status = panel.querySelector("#fs-chat-status");
  const send = panel.querySelector("#fs-chat-send");
  let mode = "offline", busy = false;
  const history = [];

  // Render a small, safe Markdown subset using DOM nodes (never inject model HTML).
  const appendInline = (parent, value) => {
    const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g;
    let cursor = 0;
    for (const match of value.matchAll(pattern)) {
      if (match.index > cursor) parent.appendChild(document.createTextNode(value.slice(cursor, match.index)));
      const token = match[0];
      const el = document.createElement(token.startsWith("**") ? "strong" : token.startsWith("`") ? "code" : "em");
      el.textContent = token.slice(token.startsWith("**") ? 2 : 1, token.startsWith("**") ? -2 : -1);
      parent.appendChild(el);
      cursor = match.index + token.length;
    }
    if (cursor < value.length) parent.appendChild(document.createTextNode(value.slice(cursor)));
  };

  const renderAssistantText = (container, value) => {
    const lines = String(value).replace(/\r/g, "").split("\n");
    let list = null;
    const closeList = () => { list = null; };
    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line) { closeList(); continue; }
      const heading = line.match(/^(#{1,3})\s+(.+)$/);
      const ordered = line.match(/^\d+[.)]\s+(.+)$/);
      const unordered = line.match(/^[-•]\s+(.+)$/);
      if (heading) {
        closeList();
        const el = document.createElement(heading[1].length === 1 ? "h4" : "h5");
        appendInline(el, heading[2]); container.appendChild(el);
      } else if (ordered || unordered) {
        const type = ordered ? "ol" : "ul";
        if (!list || list.tagName.toLowerCase() !== type) {
          list = document.createElement(type); container.appendChild(list);
        }
        const item = document.createElement("li");
        appendInline(item, (ordered || unordered)[1]); list.appendChild(item);
      } else {
        closeList();
        const paragraph = document.createElement("p");
        appendInline(paragraph, line); container.appendChild(paragraph);
      }
    }
  };

  const addMessage = (role, text) => {
    const node = document.createElement("div");
    node.className = `fs-chat-message ${role === "user" ? "fs-user" : "fs-assistant"}`;
    if (role === "assistant") renderAssistantText(node, text);
    else node.textContent = text;
    messages.appendChild(node);
    messages.scrollTop = messages.scrollHeight;
  };
  const typing = (show) => {
    const old = messages.querySelector(".fs-chat-typing");
    if (old) old.remove();
    if (show) {
      const node = document.createElement("div");
      node.className = "fs-chat-message fs-assistant fs-chat-typing";
      node.innerHTML = "<i></i><i></i><i></i>";
      messages.appendChild(node);
      messages.scrollTop = messages.scrollHeight;
    }
  };
  const onlineReply = async (question) => {
    const response = await fetch("/api/assistant/chat", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: question, history: history.slice(-6) }),
      signal: AbortSignal.timeout(18000)
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || "Online assistant is unavailable.");
    if (!data.reply) throw new Error("The online assistant returned an empty response.");
    return data.reply;
  };
  const submit = async (text) => {
    const question = (text || "").trim();
    if (!question || busy) return;
    busy = true; send.disabled = true;
    addMessage("user", question);
    history.push({ role: "user", content: question });
    input.value = "";
    typing(true);
    try {
      let answer;
      if (mode === "online") {
        try { answer = await onlineReply(question); status.textContent = "Online AI connected"; }
        catch (_) { answer = `${offlineReply(question)}\n\n(Online service is unavailable right now; this response is from offline guidance.)`; status.textContent = "Offline fallback active"; }
      } else { await new Promise(resolve => setTimeout(resolve, 280)); answer = offlineReply(question); }
      typing(false);
      addMessage("assistant", answer);
      history.push({ role: "assistant", content: answer });
    } finally { typing(false); busy = false; send.disabled = false; input.focus(); }
  };

  launcher.addEventListener("click", () => {
    const open = !panel.classList.contains("fs-open");
    panel.classList.toggle("fs-open", open);
    launcher.setAttribute("aria-expanded", String(open));
    launcher.setAttribute("aria-label", open ? "Close FinSight Assistant" : "Open FinSight Assistant");
    if (open) input.focus();
  });
  panel.querySelector("#fs-chat-close").addEventListener("click", () => {
    panel.classList.remove("fs-open"); launcher.setAttribute("aria-expanded", "false");
  });
  panel.querySelector("#fs-chat-clear").addEventListener("click", () => {
    history.length = 0;
    messages.innerHTML = '<div class="fs-chat-welcome"><strong>Conversation cleared</strong>How can I help you with FinSight AI?</div>';
  });
  panel.querySelectorAll("[data-mode]").forEach(button => button.addEventListener("click", () => {
    mode = button.dataset.mode;
    panel.querySelectorAll("[data-mode]").forEach(b => b.setAttribute("aria-pressed", String(b === button)));
    status.textContent = mode === "online" ? "Online mode · server AI required" : "Offline guidance ready";
  }));
  panel.querySelectorAll(".fs-chat-quick button").forEach(button => button.addEventListener("click", () => submit(button.textContent)));
  panel.querySelector("#fs-chat-form").addEventListener("submit", event => { event.preventDefault(); submit(input.value); });
  input.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); submit(input.value); }
  });
})();
