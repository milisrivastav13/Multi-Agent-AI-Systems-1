
(() => {
    "use strict";

    const API = "http://127.0.0.1:8001";
    const token = sessionStorage.getItem("finsight_access_token");
    const $ = (id) => document.getElementById(id);
    let sessions = [];
    let activeSessionId = null;
    let editingSessionId = null;
    let activeDocuments = [];
let chatBusy = false;

    if (!token) {
        window.location.replace("login.html");
        return;
    }

    const headers = () => ({ Authorization: `Bearer ${token}` });

    async function api(path, options = {}) {
        const requestBase = path.includes("/chat")
            ? "http://127.0.0.1:8001"
            : API;

        const response = await fetch(`${requestBase}${path}`, {
            ...options,
            headers: { ...headers(), ...(options.headers || {}) }
        });
        if (response.status === 401) {
            sessionStorage.removeItem("finsight_access_token");
            sessionStorage.removeItem("finsight_user");
            window.location.replace("login.html");
            throw new Error("Your sign-in has expired. Please sign in again.");
        }
        if (response.status === 204) return null;
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || "Request failed.");
        return data;
    }

    function notice(message, type = "success") {
        const el = $("researchNotice");
        el.textContent = message;
        el.className = `research-notice${type === "error" ? " error" : ""}`;
        el.hidden = false;
    }

    function clearNotice() {
        $("researchNotice").hidden = true;
    }

    function escapeText(value) {
        return String(value ?? "").replace(/[&<>"']/g, char => ({
            "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
        })[char]);
    }

    function formatDate(value) {
        if (!value) return "Date unavailable";
        const date = new Date(value);
        return Number.isNaN(date.getTime()) ? "Date unavailable" :
            date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
    }

    async function loadSessions() {
        const params = new URLSearchParams({
            search: $("sessionSearch").value.trim(),
            sort: $("sessionSort").value
        });
        try {
            sessions = await api(`/research/sessions?${params}`);
            renderSessions();
            if (activeSessionId && !sessions.some(item => item.id === activeSessionId)) {
                activeSessionId = null;
                showNoSession();
            } else if (activeSessionId) {
                await openSession(activeSessionId, false);
            }
        } catch (error) {
            $("sessionList").textContent = error.message;
            notice(error.message, "error");
        }
    }

    function renderSessions() {
        $("sessionCount").textContent = `${sessions.length} session${sessions.length === 1 ? "" : "s"}`;
        const list = $("sessionList");
        list.replaceChildren();
        if (!sessions.length) {
            const empty = document.createElement("p");
            empty.className = "muted";
            empty.textContent = "No sessions found. Create your first research session.";
            list.appendChild(empty);
            return;
        }
        sessions.forEach(item => {
            const button = document.createElement("button");
            button.type = "button";
            button.className = `session-item${item.id === activeSessionId ? " selected" : ""}`;
            button.innerHTML = `<strong>${escapeText(item.name)}</strong>
                <small>${escapeText(item.description || "No description")}</small>
                <small class="session-meta"><span>${item.document_count} PDF${item.document_count === 1 ? "" : "s"}</span><span>${escapeText(formatDate(item.updated_at))}</span></small>`;
            button.addEventListener("click", () => openSession(item.id));
            list.appendChild(button);
        });
    }

    function showNoSession() {
        $("noSession").hidden = false;
        $("sessionDetail").hidden = true;
        renderSessions();
    }

    async function openSession(id, refreshList = true) {
        clearNotice();
        try {
            const item = await api(`/research/sessions/${id}`);
            activeSessionId = id;
            $("noSession").hidden = true;
            $("sessionDetail").hidden = false;
            $("activeSessionName").textContent = item.name;
            $("activeSessionDescription").textContent = item.description || "No description added.";
            renderSessions();
            await loadDocuments();
            await loadChatHistory();
        } catch (error) {
            notice(error.message, "error");
            if (refreshList) await loadSessions();
        }
    }

    async function loadDocuments() {
        if (!activeSessionId) return;
        const params = new URLSearchParams({
            search: $("documentSearch").value.trim(),
            sort: $("documentSort").value
        });
        try {
            const docs = await api(`/research/sessions/${activeSessionId}/documents?${params}`);
            activeDocuments = docs;
            renderDocuments(docs);
            populateChatDocuments(docs);
        } catch (error) {
            $("documentList").textContent = error.message;
            notice(error.message, "error");
        }
    }

    function renderDocuments(docs) {
        $("documentCount").textContent = `${docs.length} document${docs.length === 1 ? "" : "s"}`;
        const list = $("documentList");
        list.replaceChildren();
        if (!docs.length) {
            const empty = document.createElement("p");
            empty.className = "muted";
            empty.textContent = "No PDFs in this session yet. Upload a PDF to get started.";
            list.appendChild(empty);
            return;
        }
        docs.forEach(doc => {
            const row = document.createElement("article");
            row.className = "document-item";
            const info = document.createElement("div");
            info.className = "document-info";
            info.innerHTML = `<span class="document-icon">PDF</span><div><strong>${escapeText(doc.filename)}</strong><small>${(doc.size_bytes / (1024 * 1024)).toFixed(2)} MB ┬╖ ${escapeText(formatDate(doc.uploaded_at))}</small></div>`;
            const actions = document.createElement("div");
            actions.className = "document-actions";
            const download = document.createElement("button");
            download.type = "button";
            download.textContent = "Download";
            download.addEventListener("click", () => downloadDocument(doc));
            const remove = document.createElement("button");
            remove.type = "button";
            remove.textContent = "Delete";
            remove.addEventListener("click", () => deleteDocument(doc));
            actions.append(download, remove);
            row.append(info, actions);
            list.appendChild(row);
        });
    }

    async function downloadDocument(doc) {
        try {
            const response = await fetch(`${API}/research/documents/${doc.id}/download`, { headers: headers() });
            if (response.status === 401) {
                sessionStorage.removeItem("finsight_access_token");
                window.location.replace("login.html");
                return;
            }
            if (!response.ok) {
                const data = await response.json().catch(() => ({}));
                throw new Error(data.detail || "Download failed.");
            }
            const blob = await response.blob();
            const url = URL.createObjectURL(blob);
            const link = document.createElement("a");
            link.href = url;
            link.download = doc.filename;
            document.body.appendChild(link);
            link.click();
            link.remove();
            URL.revokeObjectURL(url);
        } catch (error) {
            notice(error.message, "error");
        }
    }

    async function deleteDocument(doc) {
        if (!window.confirm(`Delete "${doc.filename}" from this session?`)) return;
        try {
            await api(`/research/documents/${doc.id}`, { method: "DELETE" });
            notice("Document deleted.");
            await loadDocuments();
            await loadSessions();
        } catch (error) {
            notice(error.message, "error");
        }
    }

    function openDialog(item = null) {
        editingSessionId = item ? item.id : null;
        $("dialogEyebrow").textContent = item ? "EDIT WORKSPACE" : "NEW WORKSPACE";
        $("dialogTitle").textContent = item ? "Edit research session" : "Create research session";
        $("saveSessionButton").textContent = item ? "Save changes" : "Create session";
        $("sessionName").value = item?.name || "";
        $("sessionDescription").value = item?.description || "";
        $("sessionDialog").showModal();
        $("sessionName").focus();
    }

    function closeDialog() {
        $("sessionDialog").close();
        $("sessionForm").reset();
        editingSessionId = null;
    }

    $("sessionForm").addEventListener("submit", async event => {
        event.preventDefault();
        const name = $("sessionName").value.trim();
        if (!name) {
            $("sessionName").focus();
            return;
        }
        const payload = {
            name,
            description: $("sessionDescription").value.trim()
        };
        const button = $("saveSessionButton");
        button.disabled = true;
        try {
            if (editingSessionId) {
                const id = editingSessionId;
                await api(`/research/sessions/${id}`, {
                    method: "PATCH",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload)
                });
                notice("Research session updated.");
                closeDialog();
                await loadSessions();
                await openSession(id);
            } else {
                const created = await api("/research/sessions", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload)
                });
                notice("Research session created.");
                closeDialog();
                await loadSessions();
                await openSession(created.id);
            }
        } catch (error) {
            notice(error.message, "error");
        } finally {
            button.disabled = false;
        }
    });

    async function uploadPDF(file) {
        if (!activeSessionId || !file) return;
        if (!file.name.toLowerCase().endsWith(".pdf") || (file.type && file.type !== "application/pdf")) {
            notice("Please choose a valid PDF file.", "error");
            return;
        }
        if (file.size > 100 * 1024 * 1024) {
            notice("PDF must not exceed 100 MB.", "error");
            return;
        }
        const progressWrap = $("uploadProgressWrap");
        const progress = $("uploadProgress");
        progressWrap.hidden = false;
        progress.value = 0;
        $("uploadProgressPercent").textContent = "0%";
        $("uploadProgressText").textContent = `Uploading ${file.name}`;
        const formData = new FormData();
        formData.append("file", file);
        try {
            await new Promise((resolve, reject) => {
                const xhr = new XMLHttpRequest();
                xhr.open("POST", `${API}/research/sessions/${activeSessionId}/documents`);
                xhr.setRequestHeader("Authorization", `Bearer ${token}`);
                xhr.upload.addEventListener("progress", event => {
                    if (event.lengthComputable) {
                        const percent = Math.round((event.loaded / event.total) * 100);
                        progress.value = percent;
                        $("uploadProgressPercent").textContent = `${percent}%`;
                    }
                });
                xhr.addEventListener("load", () => {
                    let data = {};
                    try { data = JSON.parse(xhr.responseText); } catch (_) {}
                    if (xhr.status === 401) {
                        sessionStorage.removeItem("finsight_access_token");
                        window.location.replace("login.html");
                        reject(new Error("Your sign-in has expired."));
                    } else if (xhr.status >= 200 && xhr.status < 300) {
                        resolve(data);
                    } else {
                        reject(new Error(data.detail || "PDF upload failed."));
                    }
                });
                xhr.addEventListener("error", () => reject(new Error("Unable to connect to the server.")));
                xhr.send(formData);
            });
            notice("PDF uploaded to this research session.");
            await loadDocuments();
            await loadSessions();
        } catch (error) {
            notice(error.message, "error");
        } finally {
            setTimeout(() => { progressWrap.hidden = true; }, 900);
            $("researchFileInput").value = "";
        }
    }

    $("newSessionButton").addEventListener("click", () => openDialog());
    $("emptyNewSession").addEventListener("click", () => openDialog());
    $("renameSessionButton").addEventListener("click", async () => {
        const item = sessions.find(entry => entry.id === activeSessionId) ||
            await api(`/research/sessions/${activeSessionId}`).catch(() => null);
        if (item) openDialog(item);
    });
    $("deleteSessionButton").addEventListener("click", async () => {
        if (!activeSessionId) return;
        const item = sessions.find(entry => entry.id === activeSessionId);
        const name = item?.name || $("activeSessionName").textContent;
        if (!window.confirm(`Delete "${name}" and all PDFs stored in it? This cannot be undone.`)) return;
        try {
            await api(`/research/sessions/${activeSessionId}`, { method: "DELETE" });
            activeSessionId = null;
            showNoSession();
            notice("Research session and its stored PDFs deleted.");
            await loadSessions();
        } catch (error) {
            notice(error.message, "error");
        }
    });
    $("researchFileInput").addEventListener("change", event => uploadPDF(event.target.files[0]));
    $("sessionSearch").addEventListener("input", debounce(loadSessions, 250));
    $("sessionSort").addEventListener("change", loadSessions);
    $("documentSearch").addEventListener("input", debounce(loadDocuments, 250));
    $("documentSort").addEventListener("change", loadDocuments);
    $("closeDialog").addEventListener("click", closeDialog);
    $("cancelDialog").addEventListener("click", closeDialog);

    $("logoutButton").addEventListener("click", () => {
        sessionStorage.removeItem("finsight_access_token");
        sessionStorage.removeItem("finsight_user");
        window.location.replace("login.html");
    });

    const researchThemeToggle = $("themeToggle");
    const updateResearchThemeToggle = () => {
        const isDark = document.body.classList.contains("dark");
        const icon = researchThemeToggle?.querySelector(".theme-icon");
        if (icon) icon.textContent = isDark ? "\u2600" : "\u263e";
        researchThemeToggle?.setAttribute("aria-label", isDark ? "Switch to light mode" : "Switch to dark mode");
        researchThemeToggle?.setAttribute("title", isDark ? "Switch to light mode" : "Switch to dark mode");
    };
    if (localStorage.getItem("finsight-theme") === "dark") {
        document.body.classList.add("dark");
    }
    updateResearchThemeToggle();
    researchThemeToggle?.addEventListener("click", () => {
        document.body.classList.toggle("dark");
        const dark = document.body.classList.contains("dark");
        localStorage.setItem("finsight-theme", dark ? "dark" : "light");
        updateResearchThemeToggle();
    });

    // M3 TASK 3 - CONVERSATIONAL RESEARCH INTERFACE

function populateChatDocuments(sessionDocuments = []) {
    const select = document.getElementById("chatDocument");
    if (!select) return;

    const previousValue = select.value;
    select.innerHTML = "";

    const allOption = document.createElement("option");
    allOption.value = "";
    allOption.textContent = "All documents in this workspace";
    select.appendChild(allOption);

    const seen = new Set();

    for (const doc of sessionDocuments || []) {
        if (!doc || typeof doc !== "object") continue;

        const id = doc.indexed_document_id;
        if (!id || seen.has(String(id))) continue;

        seen.add(String(id));

        const option = document.createElement("option");
        option.value = String(id);
        option.textContent = String(doc.filename || "Research document");
        select.appendChild(option);
    }

    if (previousValue && seen.has(previousValue)) {
        select.value = previousValue;
    }

    if (seen.size === 0) {
        allOption.textContent = "No documents in this workspace";
    }
}

async function loadChatHistory() {
    const container = $("chatMessages");
    if (!container || !activeSessionId) return;

    container.innerHTML = "";

    try {
        const payload = await api(`/research/sessions/${activeSessionId}/chat`);
        const messages = payload?.messages || [];

        if (!messages.length) {
            const welcome = document.createElement("div");
            welcome.className = "chat-welcome";

            const heading = document.createElement("strong");
            heading.textContent = "Start your conversation";

            const description = document.createElement("p");
            description.textContent = "Ask a question about the PDFs in this research workspace.";

            const example = document.createElement("small");
            example.textContent = "Example: What are the major financial risks mentioned in this report?";

            welcome.append(heading, description, example);
            container.appendChild(welcome);
            return;
        }

        for (const item of messages) {
            const role = item.role === "user" ? "user" : "assistant";
            const message = addChatMessage(role, item.content || "");

            if (role === "assistant" && item.result) {
                addResearchSources(message, item.result);
            }
        }
    } catch (error) {
        console.error("Unable to restore research chat history:", error);
        addChatMessage(
            "assistant error",
            `Unable to load saved conversation: ${error.message}`
        );
    }
}

async function clearCurrentConversation() {
    if (!activeSessionId) {
        notice("Please select a research workspace first.", "error");
        return;
    }

    if (chatBusy) {
        notice("Please wait until the current response is complete.", "error");
        return;
    }

    const confirmed = window.confirm(
        "Clear all messages in this workspace conversation?\n\n" +
        "This permanently deletes the saved chat history. " +
        "Your PDFs, documents and research workspace will remain safe."
    );

    if (!confirmed) return;

    const button = $("clearConversationButton");
    button.disabled = true;
    button.textContent = "Clearing...";

    try {
        const result = await api(
            `/research/sessions/${activeSessionId}/chat`,
            { method: "DELETE" }
        );

        const container = $("chatMessages");
        container.innerHTML = "";

        const welcome = document.createElement("div");
        welcome.className = "chat-welcome";

        const heading = document.createElement("strong");
        heading.textContent = "Start your conversation";

        const description = document.createElement("p");
        description.textContent =
            "Your previous conversation has been cleared. Ask a new question about your documents.";

        const example = document.createElement("small");
        example.textContent =
            "Example: What are the major financial risks mentioned in this report?";

        welcome.append(heading, description, example);
        container.appendChild(welcome);

        $("researchChatInput").value = "";

        notice(
            `Conversation cleared successfully. ${result.deleted_count} messages deleted.`
        );

    } catch (error) {
        notice(`Unable to clear conversation: ${error.message}`, "error");

    } finally {
        button.disabled = false;
        button.innerHTML =
            '<i data-lucide="trash-2" aria-hidden="true"></i><span>Clear Conversation</span>';

        if (window.lucide) {
            window.lucide.createIcons();
        }
    }
}

const clearConversationButton = $("clearConversationButton");

if (clearConversationButton) {
    clearConversationButton.addEventListener(
        "click",
        clearCurrentConversation
    );
}
function renderChatMarkdown(container, rawText) {
    const text = String(rawText || "")
        .replace(/\\([*_`#])/g, "$1")
        .replace(/\\n/g, "\n")
        .replace(/\r\n/g, "\n");

    function appendInline(parent, value) {
        const pattern = /(\*\*[^*]+?\*\*|__[^_]+?__|\*[^*]+?\*|`[^`]+?`)/g;
        let lastIndex = 0;
        let match;

        while ((match = pattern.exec(value)) !== null) {
            if (match.index > lastIndex) {
                parent.appendChild(
                    document.createTextNode(value.slice(lastIndex, match.index))
                );
            }

            const token = match[0];
            let element;

            if (token.startsWith("**") || token.startsWith("__")) {
                element = document.createElement("strong");
                element.textContent = token.slice(2, -2);
            } else if (token.startsWith("`")) {
                element = document.createElement("code");
                element.textContent = token.slice(1, -1);
            } else {
                element = document.createElement("em");
                element.textContent = token.slice(1, -1);
            }

            parent.appendChild(element);
            lastIndex = pattern.lastIndex;
        }

        if (lastIndex < value.length) {
            parent.appendChild(
                document.createTextNode(value.slice(lastIndex))
            );
        }
    }

    const lines = text.split("\n");
    let paragraph = [];
    let activeList = null;

    function flushParagraph() {
        if (!paragraph.length) return;

        const p = document.createElement("p");
        appendInline(p, paragraph.join(" ").trim());
        container.appendChild(p);
        paragraph = [];
    }

    function closeList() {
        activeList = null;
    }

    for (const originalLine of lines) {
        const line = originalLine.trim();

        if (!line) {
            flushParagraph();
            closeList();
            continue;
        }

        const heading = line.match(/^(#{1,4})\s+(.+)$/);

        if (heading) {
            flushParagraph();
            closeList();

            const h = document.createElement(
                `h${Math.min(heading[1].length + 1, 4)}`
            );
            appendInline(h, heading[2]);
            container.appendChild(h);
            continue;
        }

        const bullet = line.match(/^(?:[-*•]|\d+[.)])\s+(.+)$/);

        if (bullet) {
            flushParagraph();

            if (!activeList) {
                activeList = document.createElement(
                    /^\d+[.)]/.test(line) ? "ol" : "ul"
                );
                container.appendChild(activeList);
            }

            const li = document.createElement("li");
            appendInline(li, bullet[1]);
            activeList.appendChild(li);
            continue;
        }

        closeList();
        paragraph.push(line);
    }

    flushParagraph();
}

function addChatMessage(role, text) {
    const message = document.createElement("article");
    message.className = `chat-message ${role}`;

    const label = document.createElement("strong");
    label.className = "chat-message-label";
    label.textContent = role === "user" ? "You" : "Conversational Agent";

    const content = document.createElement("div");
    content.className = "chat-message-content";

    if (role === "assistant") {
        renderChatMarkdown(content, text);
    } else {
        content.textContent = text;
    }

    message.append(label, content);
    $("chatMessages").appendChild(message);
    $("chatMessages").scrollTop = $("chatMessages").scrollHeight;

    return message;
}

function addResearchSources(message, result) {
    const chunks = (result.sub_results || [])
        .flatMap(item => item.chunks || []);

    if (!chunks.length) return;

    const sources = document.createElement("details");
    sources.className = "chat-sources";

    const summary = document.createElement("summary");
    summary.textContent = `Sources and retrieved excerpts (${chunks.length})`;

    const sourceList = document.createElement("div");
    sourceList.className = "chat-source-list";

    chunks.forEach((chunk, index) => {
        const source = document.createElement("article");
        source.className = "chat-source";

        const metadata = chunk.raw_metadata || {};
        const filename = metadata.original_filename ||
            metadata.filename ||
            chunk.document_id ||
            "Indexed document";

        const page = chunk.page_number ||
            metadata.page_number ||
            metadata.page ||
            null;

        const title = document.createElement("strong");
        title.textContent = page
            ? `${index + 1}. ${filename} — Page ${page}`
            : `${index + 1}. ${filename}`;

        const excerpt = document.createElement("p");
        excerpt.textContent = chunk.text || "No excerpt available.";

        source.append(title, excerpt);
        sourceList.appendChild(source);
    });

    sources.append(summary, sourceList);
    message.appendChild(sources);
}

$("researchChatForm").addEventListener("submit", async event => {
    event.preventDefault();

    if (chatBusy) return;

    if (!activeSessionId) {
        addChatMessage("assistant error", "Please open a research workspace before starting a conversation.");
        return;
    }

    const question = $("researchChatInput").value.trim();

    if (!question) {
        $("researchChatInput").focus();
        return;
    }

    chatBusy = true;

    const sendButton = $("researchChatSend");
    sendButton.disabled = true;
    sendButton.textContent = "Thinking...";

    addChatMessage("user", question);

    const loading = addChatMessage(
        "assistant loading",
        "Understanding context, retrieving evidence, and preparing an answer..."
    );

    $("researchChatInput").value = "";

    try {
        const payload = {
            query: question,
            top_k: 5
        };

        const documentId = $("chatDocument").value;

        // This value is the indexed ChromaDB document ID returned by the API.
        if (documentId) {
            payload.document_id = documentId;
        }

        const result = await api(`/research/sessions/${activeSessionId}/chat`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify(payload)
        });

        loading.remove();

        const chunks = (result.sub_results || [])
            .flatMap(item => item.chunks || []);

        const subAnswers = (result.sub_results || [])
            .map(item => item.answer)
            .filter(answer => answer && answer.trim());

        let responseText = "";

        if (result.final_answer && result.final_answer.trim()) {
            responseText = result.final_answer;
        } else if (subAnswers.length) {
            responseText = subAnswers.join("\n\n");
        } else if (chunks.length) {
            responseText =
                "Research excerpts were retrieved, but a synthesized final answer is not available. Review the source excerpts below.";
        } else {
            responseText =
                "No relevant indexed document content was retrieved. Try rephrasing your question or check whether your PDF has been indexed.";
        }

        const assistantMessage = addChatMessage(
            "assistant",
            responseText
        );

        addResearchSources(assistantMessage, result);

    } catch (error) {
        loading.remove();

        addChatMessage(
            "assistant error",
            `Conversational Agent request failed: ${error.message}`
        );

    } finally {
        chatBusy = false;
        sendButton.disabled = false;
        sendButton.textContent = "Ask Conversational Agent";
        $("researchChatInput").focus();
    }
});
    function debounce(fn, delay) {
        let timer;
        return (...args) => {
            clearTimeout(timer);
            timer = setTimeout(() => fn(...args), delay);
        };
    }

    api("/auth/me").then(user => {
        $("profileName").textContent = user.full_name;
        const avatar = document.querySelector(".profile-avatar");
        if (avatar) avatar.textContent = user.full_name.split(" ").map(part => part[0]).join("").slice(0, 2).toUpperCase();
    }).catch(error => notice(error.message, "error"));

    showNoSession();
    loadSessions();
})();
