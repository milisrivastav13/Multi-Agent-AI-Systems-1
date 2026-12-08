
// =============================================================================
// FinSight AI + Document Intelligence Agent + Red Flag Agent
// =============================================================================
// Existing features preserved:
// - JWT authentication and dashboard session protection
// - User greeting and profile
// - Logout and theme toggle
// - Dashboard date and year
// - FinSight PDF inspection (/documents/inspect)
// - Document Agent upload (PDF / DOCX / TXT)
// - Document listing and status polling
// - Document deletion
// - Red Flag Agent analysis and severity filtering
//
// Financial Analysis improvements:
// - Automatically starts extraction for indexed documents when result is pending.
// - Reuses saved extraction results when already completed.
// - Prevents duplicate extraction requests from this browser session.
// - Refresh Analysis checks saved results and triggers extraction when needed.
// =============================================================================

"use strict";

const API = "http://127.0.0.1:8000";

const DOC_AGENT_MAX_SIZE = 100 * 1024 * 1024;
const MAX_UPLOAD_SIZE = 100 * 1024 * 1024;

let isUploading = false;
let pollTimer = null;
let rfaCurrentFindings = [];
let comparisonDocuments = [];

// Prevent duplicate extraction requests for the same document in this browser.
const financialExtractionJobs = new Map();

// =============================================================================
// COMMON HELPERS
// =============================================================================

function byId(id) {
    return document.getElementById(id);
}

function getToken() {
    return sessionStorage.getItem("finsight_access_token");
}

function authHeaders() {
    const token = getToken();

    return token
        ? { Authorization: "Bearer " + token }
        : {};
}

function escapeText(value) {
    return String(value == null ? "" : value);
}

// =============================================================================
// DASHBOARD DATE AND YEAR
// =============================================================================

function updateDashboardDate() {
    const now = new Date();

    const dateElement = byId("currentDate");

    if (dateElement) {
        dateElement.textContent = now.toLocaleDateString("en-US", {
            weekday: "long",
            month: "long",
            day: "numeric",
            year: "numeric"
        }).toUpperCase();
    }

    const yearElement = byId("currentYear");

    if (yearElement) {
        yearElement.textContent = now.getFullYear();
    }
}

updateDashboardDate();

// =============================================================================
// AUTHENTICATION
// =============================================================================

async function protectDashboard() {
    const token = getToken();

    if (!token) {
        window.location.replace("login.html");
        return;
    }

    try {
        const response = await fetch(API + "/auth/me", {
            headers: authHeaders()
        });

        if (!response.ok) {
            sessionStorage.removeItem("finsight_access_token");
            sessionStorage.removeItem("finsight_user");

            window.location.replace("login.html");
            return;
        }

        const user = await response.json();

        const welcome = document.querySelector(".welcome-section h1");

        if (welcome) {
            const hour = new Date().getHours();

            const greeting =
                hour < 12
                    ? "Good morning"
                    : hour < 17
                        ? "Good afternoon"
                        : "Good evening";

            welcome.replaceChildren(
                document.createTextNode(
                    greeting + ", " + user.full_name + " "
                )
            );

            const sparkle = document.createElement("span");
            sparkle.textContent = "\u2746";

            welcome.appendChild(sparkle);
        }

        const profileName = document.querySelector(".profile strong");

        if (profileName) {
            profileName.textContent = user.full_name;
        }

        const avatar = document.querySelector(".profile-avatar");

        if (avatar) {
            avatar.textContent = user.full_name
                .split(" ")
                .map(part => part[0])
                .join("")
                .substring(0, 2)
                .toUpperCase();
        }

        await loadDocuments();

    } catch (error) {
        console.error("Authentication error:", error);

        alert(
            "Unable to connect to the backend. Please try again."
        );
    }
}

// =============================================================================
// LOGOUT
// =============================================================================

const logoutButton = byId("logoutButton");

if (logoutButton) {
    logoutButton.addEventListener("click", function () {
        sessionStorage.removeItem("finsight_access_token");
        sessionStorage.removeItem("finsight_user");

        window.location.replace("login.html");
    });
}

// =============================================================================
// THEME
// =============================================================================

const themeToggle = byId("themeToggle");

if (themeToggle) {
    if (localStorage.getItem("finsight-theme") === "dark") {
        document.body.classList.add("dark");
        themeToggle.textContent = "\u2600";
    }

    themeToggle.addEventListener("click", function () {
        document.body.classList.toggle("dark");

        const isDark = document.body.classList.contains("dark");

        themeToggle.textContent = isDark
            ? "\u2600"
            : "\u263e";

        localStorage.setItem(
            "finsight-theme",
            isDark ? "dark" : "light"
        );
    });
}

// =============================================================================
// RESULT PANEL
// =============================================================================

function getResultPanel() {
    let panel = byId("documentResult");

    const dropZone = byId("dropZone");

    if (!panel && dropZone) {
        panel = document.createElement("div");

        panel.id = "documentResult";

        panel.style.cssText =
            "margin-top:20px;padding:18px;" +
            "border:1px solid #dce8e2;" +
            "border-radius:12px;" +
            "background:#f8fcf9;" +
            "color:#263b31;" +
            "display:none;line-height:1.6;";

        dropZone.insertAdjacentElement("afterend", panel);
    }

    return panel;
}

function showStatus(message, type = "info") {
    const panel = getResultPanel();

    if (!panel) {
        console.log(message);
        return;
    }

    panel.style.display = "block";
    panel.replaceChildren();

    const colors = {
        info: "#2563eb",
        success: "#16865c",
        error: "#dc2626"
    };

    const heading = document.createElement("strong");

    heading.textContent = message;
    heading.style.color = colors[type] || colors.info;

    panel.appendChild(heading);
}

// =============================================================================
// FINSIGHT PDF INSPECTION
// =============================================================================

function showDocumentResult(data) {
    const panel = getResultPanel();

    if (!panel) return;

    panel.style.display = "block";
    panel.replaceChildren();

    const heading = document.createElement("h3");
    heading.textContent = "Document processed successfully";
    heading.style.color = "#16865c";

    const filename = document.createElement("p");
    filename.textContent =
        "File: " + (data.filename || "Uploaded PDF");

    const pages = document.createElement("p");
    pages.textContent = "Total Pages: " + data.pages;

    const characters = document.createElement("p");
    characters.textContent =
        "Extracted Characters: " + data.characters_extracted;

    const message = document.createElement("p");
    message.textContent =
        data.message || "Text extraction completed.";

    const previewHeading = document.createElement("h4");
    previewHeading.textContent = "Extracted Text Preview";

    const preview = document.createElement("pre");

    preview.textContent =
        data.text_preview ||
        "No readable text found in this PDF.";

    preview.style.cssText =
        "white-space:pre-wrap;overflow-wrap:anywhere;" +
        "max-height:350px;overflow-y:auto;padding:14px;" +
        "background:#ffffff;border:1px solid #dce8e2;" +
        "border-radius:8px;font-size:13px;color:#263b31;";

    panel.append(
        heading,
        filename,
        pages,
        characters,
        message,
        previewHeading,
        preview
    );

    panel.scrollIntoView({
        behavior: "smooth",
        block: "nearest"
    });
}

async function uploadPDF(file) {
    if (!file || isUploading) return;

    const token = getToken();

    if (!token) {
        alert("Your session has expired. Please sign in again.");
        window.location.replace("login.html");
        return;
    }

    isUploading = true;

    const uploadButton = byId("uploadButton");

    if (uploadButton) {
        uploadButton.disabled = true;
        uploadButton.textContent = "Processing...";
    }

    showStatus("Uploading and extracting your PDF. Please wait...");

    try {
        const formData = new FormData();
        formData.append("file", file);

        const response = await fetch(API + "/documents/inspect", {
            method: "POST",
            headers: authHeaders(),
            body: formData
        });

        const data = await response.json();

        if (response.status === 401) {
            sessionStorage.removeItem("finsight_access_token");
            sessionStorage.removeItem("finsight_user");

            window.location.replace("login.html");
            return;
        }

        if (!response.ok) {
            throw new Error(
                data.detail || "Document processing failed."
            );
        }

        showDocumentResult(data);

    } catch (error) {
        console.error("PDF inspection error:", error);

        showStatus(
            error.message || "Unable to process the document.",
            "error"
        );

    } finally {
        isUploading = false;

        if (uploadButton) {
            uploadButton.disabled = false;
            uploadButton.textContent = "\uff0b Upload document";
        }
    }
}

// =============================================================================
// DOCUMENT AGENT FILE VALIDATION
// =============================================================================

function validateDocAgentFile(file) {
    const allowed = ["pdf", "docx", "txt"];

    const extension = file.name
        .split(".")
        .pop()
        .toLowerCase();

    if (!allowed.includes(extension)) {
        return (
            "Unsupported file type: ." +
            extension +
            ". Please upload PDF, DOCX or TXT."
        );
    }

    if (file.size === 0) {
        return "File is empty. Please select a non-empty file.";
    }

    if (file.size > DOC_AGENT_MAX_SIZE) {
        const size = (file.size / (1024 * 1024)).toFixed(1);

        return (
            "File too large (" +
            size +
            " MB). Maximum allowed: 100 MB."
        );
    }

    return null;
}

// =============================================================================
// DOCUMENT AGENT UPLOAD
// =============================================================================

async function uploadDocumentAgent(file) {
    if (!file || isUploading) return;

    const validationError = validateDocAgentFile(file);

    if (validationError) {
        showStatus(validationError, "error");
        return;
    }

    isUploading = true;

    const uploadButton = byId("uploadButton");
    const fileInput = byId("fileInput");

    if (uploadButton) {
        uploadButton.disabled = true;
        uploadButton.textContent = "Uploading...";
    }

    showStatus("Uploading document...", "info");

    try {
        const formData = new FormData();
        formData.append("file", file);

        const response = await fetch(
            API + "/api/documents/upload",
            {
                method: "POST",
                headers: authHeaders(),
                body: formData
            }
        );

        const data = await response.json();

        if (!response.ok) {
            throw new Error(
                data.detail ||
                data.message ||
                "Upload failed."
            );
        }

        const doc = data.document || {};

        const filename = doc.filename || file.name;

        showStatus(
            '"' + filename + '" uploaded successfully.',
            "success"
        );

        await loadDocuments();

        if (doc.document_id) {
            pollDocumentStatus(
                doc.document_id,
                filename
            );
        }

    } catch (error) {
        console.error("Document Agent upload error:", error);

        showStatus(
            error.message || "Upload failed. Please try again.",
            "error"
        );

    } finally {
        isUploading = false;

        if (uploadButton) {
            uploadButton.disabled = false;
            uploadButton.textContent = "\uff0b Upload document";
        }

        if (fileInput) {
            fileInput.value = "";
        }
    }
}

// =============================================================================
// STATUS POLLING
// =============================================================================

function pollDocumentStatus(documentId, filename) {
    if (pollTimer) {
        clearTimeout(pollTimer);
        pollTimer = null;
    }

    let attempts = 0;

    const maxAttempts = 60;

    async function checkOnce() {
        attempts++;

        try {
            const response = await fetch(
                API + "/api/documents/" +
                encodeURIComponent(documentId),
                {
                    headers: authHeaders()
                }
            );

            if (!response.ok) {
                throw new Error("Unable to retrieve document status.");
            }

            const data = await response.json();

            const doc = data.document || data;

            if (!doc) return;

            const status = doc.status;

            await loadDocuments();

            if (status === "indexed") {
                pollTimer = null;

                showStatus(
                    '"' + filename + '" indexed successfully.',
                    "success"
                );

                return;
            }

            if (status === "failed") {
                pollTimer = null;

                showStatus(
                    '"' + filename + '" processing failed. See server logs.',
                    "error"
                );

                return;
            }

            if (
                status === "uploaded" ||
                status === "processing"
            ) {
                if (attempts < maxAttempts) {
                    pollTimer = setTimeout(checkOnce, 2000);
                } else {
                    pollTimer = null;

                    showStatus(
                        '"' + filename +
                        '" is still processing. Refresh later to check.',
                        "info"
                    );
                }
            }

        } catch (error) {
            console.error("Polling error:", error);

            if (attempts < maxAttempts) {
                pollTimer = setTimeout(checkOnce, 2000);
            } else {
                pollTimer = null;
            }
        }
    }

    pollTimer = setTimeout(checkOnce, 2000);
}

// =============================================================================
// FILE INPUT AND DRAG/DROP
// =============================================================================

const fileInput = byId("fileInput");
const browseButton = byId("browseButton");
const uploadButton = byId("uploadButton");
const dropZone = byId("dropZone");

if (browseButton && fileInput) {
    browseButton.addEventListener("click", function (event) {
        event.preventDefault();
        fileInput.click();
    });
}

if (uploadButton && fileInput) {
    uploadButton.addEventListener("click", function () {
        if (!isUploading) {
            fileInput.click();
        }
    });
}

if (fileInput) {
    fileInput.addEventListener("change", function () {
        const file = fileInput.files[0];

        if (file) {
            uploadDocumentAgent(file);
        }
    });
}

if (dropZone) {
    dropZone.addEventListener("dragover", function (event) {
        event.preventDefault();
        dropZone.style.borderColor = "#16865c";
    });

    dropZone.addEventListener("dragleave", function () {
        dropZone.style.borderColor = "";
    });

    dropZone.addEventListener("drop", function (event) {
        event.preventDefault();

        dropZone.style.borderColor = "";

        const file = event.dataTransfer.files[0];

        if (!file) return;

        if (fileInput) {
            const dataTransfer = new DataTransfer();

            dataTransfer.items.add(file);
            fileInput.files = dataTransfer.files;
        }

        uploadDocumentAgent(file);
    });
}

// =============================================================================
// RECENT DOCUMENTS TABLE
// =============================================================================

function getRecentTableBody() {
    const panel = document.querySelector(".recent-panel");

    return panel
        ? panel.querySelector("tbody")
        : null;
}

function ensureActionColumn() {
    const panel = document.querySelector(".recent-panel");

    if (!panel) return;

    const headerRow = panel.querySelector("thead tr");

    if (!headerRow || headerRow.querySelector("th.action-col")) {
        return;
    }

    const header = document.createElement("th");

    header.textContent = "ACTION";
    header.className = "action-col";

    headerRow.appendChild(header);
}

function statusDisplay(status) {
    const statuses = {
        uploaded: {
            cls: "status-badge status-uploaded",
            label: "Uploaded"
        },
        processing: {
            cls: "status-badge status-processing",
            label: "Processing"
        },
        indexed: {
            cls: "status-badge status-indexed",
            label: "Indexed"
        },
        failed: {
            cls: "status-badge status-failed",
            label: "Failed"
        }
    };

    return statuses[status] || {
        cls: "status-badge status-uploaded",
        label: status || "Unknown"
    };
}

function formatDate(value) {
    if (!value) return "\u2014";

    const date = new Date(
        String(value).replace(" ", "T")
    );

    if (Number.isNaN(date.getTime())) {
        return String(value);
    }

    return date.toLocaleDateString("en-US", {
        month: "short",
        day: "numeric",
        year: "numeric"
    });
}

function updateDocumentCount(count) {
    const countElement = byId("statDocCount");
    const subElement = byId("statDocSub");

    if (countElement) {
        countElement.textContent = count;
    }

    if (subElement) {
        subElement.textContent =
            count === 0
                ? "No documents yet"
                : count + (
                    count === 1
                        ? " document in the system"
                        : " documents in the system"
                );
    }
}

// =============================================================================
// LOAD DOCUMENTS
// =============================================================================

async function loadDocuments() {
    const tbody = getRecentTableBody();

    if (!tbody) {
        await loadDocumentDropdown();
        await loadFinancialDocumentDropdown([]);
        loadComparisonDocumentDropdowns([]);
        return;
    }

    ensureActionColumn();

    tbody.replaceChildren();

    const loadingRow = document.createElement("tr");
    const loadingCell = document.createElement("td");

    loadingCell.colSpan = 5;
    loadingCell.textContent = "Loading documents...";
    loadingCell.style.textAlign = "center";
    loadingCell.style.padding = "20px";

    loadingRow.appendChild(loadingCell);
    tbody.appendChild(loadingRow);

    try {
        const response = await fetch(
            API + "/api/documents/",
            {
                headers: authHeaders()
            }
        );

        if (!response.ok) {
            throw new Error(
                "Server returned " + response.status
            );
        }

        const payload = await response.json();

        const documents = Array.isArray(payload.documents)
            ? payload.documents
            : [];

        updateDocumentCount(
            typeof payload.count === "number"
                ? payload.count
                : documents.length
        );

        tbody.replaceChildren();

        if (documents.length === 0) {
            const row = document.createElement("tr");
            const cell = document.createElement("td");

            cell.colSpan = 5;
            cell.textContent = "No documents uploaded yet.";
            cell.style.textAlign = "center";
            cell.style.padding = "30px";

            row.appendChild(cell);
            tbody.appendChild(row);
        }

        documents.forEach(doc => {
            const row = document.createElement("tr");

            const documentCell = document.createElement("td");

            const fileBadge = document.createElement("span");

            fileBadge.className = "pdf-icon";
            fileBadge.textContent = escapeText(doc.file_type);

            documentCell.append(
                fileBadge,
                document.createTextNode(
                    " " + escapeText(doc.filename)
                )
            );

            const typeCell = document.createElement("td");
            typeCell.textContent = escapeText(doc.file_type);

            const dateCell = document.createElement("td");
            dateCell.textContent = formatDate(doc.upload_date);

            const statusCell = document.createElement("td");

            const status = statusDisplay(doc.status);

            const statusBadge = document.createElement("span");

            statusBadge.className = status.cls;
            statusBadge.textContent = status.label;

            statusCell.appendChild(statusBadge);

            const actionCell = document.createElement("td");

            const deleteButton = document.createElement("button");

            deleteButton.type = "button";
            deleteButton.className = "delete-btn";
            deleteButton.textContent = "Delete";

            deleteButton.dataset.docId = doc.document_id;
            deleteButton.dataset.docFilename = doc.filename || "this document";

            deleteButton.addEventListener(
                "click",
                handleDeleteDocument
            );

            actionCell.appendChild(deleteButton);

            row.append(
                documentCell,
                typeCell,
                dateCell,
                statusCell,
                actionCell
            );

            tbody.appendChild(row);
        });

        await loadDocumentDropdown(documents);
        await loadFinancialDocumentDropdown(documents);
        loadComparisonDocumentDropdowns(documents);

    } catch (error) {
        console.error("Failed to load documents:", error);

        tbody.replaceChildren();

        const row = document.createElement("tr");
        const cell = document.createElement("td");

        cell.colSpan = 5;
        cell.textContent =
            "Unable to load documents. Is the backend running?";

        cell.style.textAlign = "center";
        cell.style.color = "#dc2626";
        cell.style.padding = "20px";

        row.appendChild(cell);
        tbody.appendChild(row);

        updateDocumentCount(0);

        await loadDocumentDropdown([]);
        await loadFinancialDocumentDropdown([]);
        loadComparisonDocumentDropdowns([], "Unable to load uploaded documents.");
    }
}

// =============================================================================
// DELETE DOCUMENT
// =============================================================================

async function handleDeleteDocument(event) {
    const button = event.currentTarget;

    const documentId = button.dataset.docId;
    const filename = button.dataset.docFilename;

    if (!confirm(
        'Delete "' + filename + '"? This cannot be undone.'
    )) {
        return;
    }

    button.disabled = true;
    button.textContent = "Deleting...";

    try {
        const response = await fetch(
            API + "/api/documents/" +
            encodeURIComponent(documentId),
            {
                method: "DELETE",
                headers: authHeaders()
            }
        );

        if (!response.ok) {
            const data = await response.json().catch(() => ({}));

            throw new Error(
                data.detail ||
                data.message ||
                "Document deletion failed."
            );
        }

        showStatus(
            '"' + filename + '" deleted successfully.',
            "success"
        );

        await loadDocuments();

    } catch (error) {
        console.error("Delete error:", error);

        button.disabled = false;
        button.textContent = "Delete";

        showStatus(
            error.message || "Deletion failed.",
            "error"
        );
    }
}

// =============================================================================
// RED FLAG AGENT - STATUS
// =============================================================================

function rfaSetStatus(message, type = "info") {
    const status = byId("rfaStatus");

    if (!status) return;

    status.textContent = message || "";

    status.className = "rfa-status rfa-" + type;

    status.style.display = message
        ? "inline-block"
        : "none";
}

// =============================================================================
// RED FLAG AGENT - DOCUMENT DROPDOWN
// =============================================================================

async function loadDocumentDropdown(existingDocuments) {
    const select = byId("rfaDocSelect");

    if (!select) return;

    try {
        let documents = existingDocuments;

        if (!Array.isArray(documents)) {
            const response = await fetch(
                API + "/api/documents/",
                {
                    headers: authHeaders()
                }
            );

            if (!response.ok) {
                throw new Error(
                    "Unable to retrieve uploaded documents."
                );
            }

            const payload = await response.json();

            documents = Array.isArray(payload.documents)
                ? payload.documents
                : [];
        }

        const previousValue = select.value;

        select.replaceChildren();

        const placeholder = document.createElement("option");

        placeholder.value = "";

        placeholder.textContent = documents.length
            ? "-- Select an uploaded document --"
            : "No uploaded documents found";

        select.appendChild(placeholder);

        documents.forEach(doc => {
            if (!doc.document_id) return;

            const option = document.createElement("option");

            option.value = doc.document_id;

            option.textContent =
                (doc.filename || "Untitled document") +
                " · " +
                (doc.status || "unknown");

            select.appendChild(option);
        });

        select.disabled = documents.length === 0;

        if (
            previousValue &&
            documents.some(
                doc => doc.document_id === previousValue
            )
        ) {
            select.value = previousValue;
        }

    } catch (error) {
        console.error("Red Flag dropdown error:", error);

        select.replaceChildren();

        const option = document.createElement("option");

        option.value = "";
        option.textContent = "Unable to load documents";

        select.appendChild(option);

        select.disabled = true;

        rfaSetStatus(error.message, "error");
    }
}

// =============================================================================
// RED FLAG AGENT - SUMMARY CARDS
// =============================================================================

function rfaCreateCountCard(label, count) {
    const card = document.createElement("article");

    card.className = "stat-card";

    const heading = document.createElement("div");

    heading.className = "stat-heading";
    heading.textContent = label;

    const value = document.createElement("h2");

    value.textContent = String(count);

    card.append(heading, value);

    return card;
}

function rfaRenderCounts(summary) {
    const container = byId("rfaCounts");

    if (!container) return;

    container.replaceChildren();

    const counts = [
        ["Total Findings", summary.total || 0],
        ["Critical", summary.critical || 0],
        ["High", summary.high || 0],
        ["Medium", summary.medium || 0],
        ["Low", summary.low || 0]
    ];

    counts.forEach(([label, count]) => {
        container.appendChild(
            rfaCreateCountCard(label, count)
        );
    });
}

// =============================================================================
// RED FLAG AGENT - FILTERED FINDINGS
// =============================================================================

function rfaRenderFilteredFindings() {
    const list = byId("rfaFlagList");
    const filter = byId("rfaSeverityFilter");

    if (!list) return;

    list.replaceChildren();

    const selected = filter
        ? filter.value
        : "all";

    const findings = rfaCurrentFindings.filter(finding => {
        const severity = String(
            finding.severity || "low"
        ).toLowerCase();

        return (
            selected === "all" ||
            severity === selected
        );
    });

    if (findings.length === 0) {
        const empty = document.createElement("div");

        empty.className = "rfa-empty";

        empty.textContent = rfaCurrentFindings.length
            ? "No findings match this severity filter."
            : "No matching red-flag patterns were detected.";

        list.appendChild(empty);

        return;
    }

    findings.forEach(finding => {
        let severity = String(
            finding.severity || "low"
        ).toLowerCase();

        if (
            !["critical", "high", "medium", "low"].includes(severity)
        ) {
            severity = "low";
        }

        const card = document.createElement("article");

        card.className = "rfa-flag-card sev-" + severity;

        const titleRow = document.createElement("div");

        titleRow.className = "rfa-flag-title";

        const title = document.createElement("span");

        title.textContent =
            finding.title || "Risk signal detected";

        const badge = document.createElement("span");

        badge.className = "rfa-sev-badge";
        badge.textContent = severity.toUpperCase();

        titleRow.append(title, badge);

        const category = document.createElement("div");

        category.className = "rfa-category";

        category.textContent = String(
            finding.category || "Financial risk"
        ).replace(/_/g, " ");

        const description = document.createElement("p");

        description.className = "rfa-flag-desc";

        description.textContent =
            finding.explanation ||
            "Potential risk signal identified.";

        card.append(
            titleRow,
            category,
            description
        );

        if (finding.evidence) {
            const evidence = document.createElement("div");

            evidence.className = "rfa-flag-evidence";

            evidence.textContent =
                "Evidence: " + finding.evidence;

            card.appendChild(evidence);
        }

        const meta = document.createElement("div");

        meta.className = "rfa-flag-meta";

        meta.textContent =
            "Source document page: " +
            (finding.page_number ?? "Not specified");

        card.appendChild(meta);

        if (finding.recommended_follow_up) {
            const followup = document.createElement("div");

            followup.className = "rfa-followup";

            const heading = document.createElement("strong");

            heading.textContent = "Recommended follow-up";

            const followupText = document.createElement("span");

            followupText.textContent =
                finding.recommended_follow_up;

            followup.append(heading, followupText);

            card.appendChild(followup);
        }

        list.appendChild(card);
    });
}

// =============================================================================
// RED FLAG AGENT - DISPLAY RESULTS
// =============================================================================

function rfaRenderResults(data) {
    const results = byId("rfaResults");
    const summaryBar = byId("rfaSummaryBar");

    if (!results || !summaryBar) {
        console.error(
            "Red Flag result elements are missing in index.html."
        );

        rfaSetStatus(
            "Red Flag results section is missing from the dashboard.",
            "error"
        );

        return;
    }

    rfaCurrentFindings = Array.isArray(data.findings)
        ? data.findings
        : [];

    const calculatedCounts = {
        total: rfaCurrentFindings.length,
        critical: 0,
        high: 0,
        medium: 0,
        low: 0
    };

    rfaCurrentFindings.forEach(finding => {
        const severity = String(
            finding.severity || "low"
        ).trim().toLowerCase();

        if (
            Object.prototype.hasOwnProperty.call(
                calculatedCounts,
                severity
            ) &&
            severity !== "total"
        ) {
            calculatedCounts[severity]++;
        }
    });

    const summary = data.summary || {};

    const hasBackendCounts = [
        "critical",
        "high",
        "medium",
        "low"
    ].some(key => Number(summary[key]) > 0);

    const counts = {
        total: Number(
            summary.total_findings ??
            summary.total ??
            calculatedCounts.total
        ),

        critical: hasBackendCounts
            ? Number(summary.critical || 0)
            : calculatedCounts.critical,

        high: hasBackendCounts
            ? Number(summary.high || 0)
            : calculatedCounts.high,

        medium: hasBackendCounts
            ? Number(summary.medium || 0)
            : calculatedCounts.medium,

        low: hasBackendCounts
            ? Number(summary.low || 0)
            : calculatedCounts.low
    };

    results.style.display = "block";

    if (counts.critical > 0) {
        summaryBar.className =
            "rfa-summary-bar rfa-danger";

        summaryBar.textContent =
            counts.critical +
            " critical finding(s) detected. Immediate review recommended.";

    } else if (counts.high > 0) {
        summaryBar.className =
            "rfa-summary-bar rfa-danger";

        summaryBar.textContent =
            counts.high +
            " high-risk finding(s) detected. Review the evidence carefully.";

    } else if (counts.medium > 0) {
        summaryBar.className =
            "rfa-summary-bar rfa-warn";

        summaryBar.textContent =
            counts.medium +
            " medium-risk finding(s) detected. Further review recommended.";

    } else if (counts.low > 0) {
        summaryBar.className =
            "rfa-summary-bar rfa-ok";

        summaryBar.textContent =
            counts.low +
            " low-risk finding(s) detected. Review the observations.";

    } else {
        summaryBar.className =
            "rfa-summary-bar rfa-ok";

        summaryBar.textContent =
            "No potential red flags detected in this analysis.";
    }

    rfaRenderCounts(counts);

    const filter = byId("rfaSeverityFilter");

    if (filter) {
        filter.value = "all";
    }

    rfaRenderFilteredFindings();

    results.scrollIntoView({
        behavior: "smooth",
        block: "nearest"
    });
}

// =============================================================================
// RED FLAG AGENT - RETRIEVE ANALYSIS
// =============================================================================

async function runRedFlagAnalysis() {
    const select = byId("rfaDocSelect");
    const button = byId("rfaRunBtn");
    const results = byId("rfaResults");

    if (!select || !select.value) {
        rfaSetStatus(
            "Please select an uploaded document first.",
            "error"
        );
        return;
    }

    const documentId = select.value;

    const maxAttempts = 60;
    const pollInterval = 2000;

    if (button) {
        button.disabled = true;
        button.textContent = "Analyzing...";
    }

    if (results) {
        results.style.display = "none";
    }

    try {
        for (let attempt = 1; attempt <= maxAttempts; attempt++) {
            rfaSetStatus(
                attempt === 1
                    ? "Document indexed. Waiting for Red Flag Agent analysis..."
                    : "Red Flag Agent is analyzing your document. Please wait...",
                "info"
            );

            const response = await fetch(
                API + "/api/documents/" +
                encodeURIComponent(documentId) +
                "/red-flags",
                {
                    method: "GET",
                    headers: {
                        ...authHeaders(),
                        Accept: "application/json"
                    }
                }
            );

            const data = await response.json();

            if (!response.ok) {
                throw new Error(
                    data.detail ||
                    data.message ||
                    "Unable to retrieve Red Flag analysis."
                );
            }

            const currentStatus = String(
                data.status || "pending"
            ).toLowerCase();

            if (currentStatus === "completed") {
                rfaRenderResults(data);

                rfaSetStatus(
                    "Analysis completed successfully. Risk findings are ready to view.",
                    "success"
                );

                return;
            }

            if (currentStatus === "failed") {
                throw new Error(
                    data.error ||
                    data.message ||
                    "Red Flag analysis failed."
                );
            }

            if (
                currentStatus !== "pending" &&
                currentStatus !== "running"
            ) {
                throw new Error(
                    "Unexpected analysis status: " + currentStatus
                );
            }

            if (attempt < maxAttempts) {
                await new Promise(resolve =>
                    setTimeout(resolve, pollInterval)
                );
            }
        }

        rfaSetStatus(
            "Analysis is taking longer than expected. Please try again shortly.",
            "info"
        );

    } catch (error) {
        console.error("Red Flag analysis error:", error);

        rfaSetStatus(
            error.message || "Unable to retrieve analysis.",
            "error"
        );

    } finally {
        if (button) {
            button.disabled = false;
            button.textContent = "\u2691 View Risk Analysis";
        }
    }
}

// =============================================================================
// RED FLAG AGENT - EVENT LISTENERS
// =============================================================================

const rfaRunButton = byId("rfaRunBtn");
const rfaFilter = byId("rfaSeverityFilter");
const rfaDocumentSelect = byId("rfaDocSelect");

if (rfaRunButton) {
    rfaRunButton.addEventListener(
        "click",
        runRedFlagAnalysis
    );
}

if (rfaFilter) {
    rfaFilter.addEventListener(
        "change",
        rfaRenderFilteredFindings
    );
}

if (rfaDocumentSelect) {
    rfaDocumentSelect.addEventListener(
        "change",
        function () {
            const results = byId("rfaResults");

            if (results) {
                results.style.display = "none";
            }

            rfaCurrentFindings = [];

            rfaSetStatus("", "info");
        }
    );
}

// =============================================================================
// INITIALIZE RED FLAG AGENT
// =============================================================================

async function initializeRedFlagAnalysis() {
    if (!byId("rfaPanel")) {
        console.error(
            "Red Flag panel not found in index.html."
        );

        return;
    }

    await loadDocumentDropdown();
}

// =============================================================================
// FINANCIAL ANALYSIS DASHBOARD
// =============================================================================

const FINANCIAL_METRICS = [
    { key: "revenue", label: "Revenue" },
    { key: "expenses", label: "Expenses" },
    { key: "net_profit", label: "Net Profit" },
    { key: "total_assets", label: "Total Assets" },
    { key: "liabilities", label: "Liabilities" },
    { key: "ebitda", label: "EBITDA" }
];

const FINANCIAL_RATIOS = [
    { key: "profit_margin", label: "Profit Margin" },
    { key: "current_ratio", label: "Current Ratio" },
    { key: "debt_to_equity", label: "Debt-to-Equity" }
];

function financialElement(tag, className, text) {
    const element = document.createElement(tag);

    if (className) {
        element.className = className;
    }

    if (text !== undefined && text !== null) {
        element.textContent = String(text);
    }

    return element;
}

function financialSetStatus(message, type = "info") {
    const status = byId("financialStatus");

    if (!status) return;

    status.textContent = message;
    status.dataset.type = type;
}

function financialFormatNumber(value) {
    const number = Number(value);

    if (!Number.isFinite(number)) {
        return String(value);
    }

    return new Intl.NumberFormat("en-IN", {
        maximumFractionDigits: 2
    }).format(number);
}

function financialFormatMetric(item) {
    if (item === null || item === undefined) {
        return "Not available";
    }

    if (typeof item !== "object") {
        return financialFormatNumber(item);
    }

    const value = item.value;

    if (value === null || value === undefined || value === "") {
        return "Not available";
    }

    const formatted = financialFormatNumber(value);
    const unit = item.unit ? " " + String(item.unit) : "";

    return formatted + unit;
}

function financialGetMetricPeriod(item) {
    if (!item || typeof item !== "object") {
        return "";
    }

    const parts = [];

    if (item.fiscal_period) {
        parts.push(String(item.fiscal_period));
    }

    if (item.page_number !== null && item.page_number !== undefined) {
        parts.push("Page " + String(item.page_number));
    }

    return parts.join(" • ");
}

function financialRenderMetricGrid(result) {
    const grid = byId("financialMetricGrid");

    if (!grid) return;

    grid.replaceChildren();

    FINANCIAL_METRICS.forEach(metric => {
        const raw = result ? result[metric.key] : null;

        const entries = Array.isArray(raw)
            ? raw
            : raw === null || raw === undefined
                ? []
                : [raw];

        const card = financialElement("div", "financial-metric-card");

        const label = financialElement(
            "span",
            "metric-label",
            metric.label
        );

        const value = financialElement(
            "strong",
            "metric-value",
            entries.length
                ? financialFormatMetric(entries[0])
                : "Not available"
        );

        card.append(label, value);

        if (entries.length > 0) {
            const period = financialGetMetricPeriod(entries[0]);

            if (period) {
                card.appendChild(
                    financialElement("small", "metric-period", period)
                );
            }

            if (entries.length > 1) {
                card.appendChild(
                    financialElement(
                        "small",
                        "metric-period",
                        "+" + (entries.length - 1) +
                        " additional extracted value(s)"
                    )
                );
            }
        }

        grid.appendChild(card);
    });
}

function financialRenderRatios(result) {
    const grid = byId("financialRatioGrid");

    if (!grid) return;

    grid.replaceChildren();

    const ratios = result && result.ratios
        ? result.ratios
        : {};

    FINANCIAL_RATIOS.forEach(ratio => {
        const value = ratios[ratio.key];

        const card = financialElement("div", "financial-ratio-card");

        card.appendChild(
            financialElement("span", "ratio-label", ratio.label)
        );

        const displayValue =
            value === null || value === undefined || value === ""
                ? "Not available"
                : financialFormatNumber(value);

        card.appendChild(
            financialElement("strong", "ratio-value", displayValue)
        );

        grid.appendChild(card);
    });
}

function financialRenderTrend(result) {
    const container = byId("financialTrend");

    if (!container) return;

    container.replaceChildren();

    const trend = result ? result.revenue_trend : null;

    if (
        !trend ||
        !Array.isArray(trend.periods) ||
        !Array.isArray(trend.values) ||
        trend.periods.length === 0 ||
        trend.values.length === 0
    ) {
        container.appendChild(
            financialElement(
                "p",
                "financial-no-data",
                "Revenue trend data is not available in this extraction."
            )
        );
        return;
    }

    const rows = [];
    const count = Math.min(
        trend.periods.length,
        trend.values.length
    );

    for (let index = 0; index < count; index++) {
        const numericValue = Number(trend.values[index]);

        if (!Number.isFinite(numericValue)) continue;

        rows.push({
            period: String(trend.periods[index]),
            value: numericValue
        });
    }

    if (rows.length === 0) {
        container.appendChild(
            financialElement(
                "p",
                "financial-no-data",
                "No usable numeric revenue trend values were returned."
            )
        );
        return;
    }

    const direction = trend.direction
        ? String(trend.direction)
        : "Not specified";

    let summary = "Trend direction: " + direction;

    if (
        trend.percentage_change !== null &&
        trend.percentage_change !== undefined
    ) {
        summary += " • Change: " +
            financialFormatNumber(trend.percentage_change);
    }

    container.appendChild(
        financialElement("p", "financial-trend-summary", summary)
    );

    const maxValue = Math.max(
        1,
        ...rows.map(row => Math.abs(row.value))
    );

    rows.forEach(row => {
        const line = financialElement("div", "financial-trend-row");

        const period = financialElement(
            "span",
            "financial-trend-period",
            row.period
        );

        const track = financialElement("div", "financial-trend-track");
        const bar = financialElement("div", "financial-trend-bar");

        bar.style.width =
            Math.max(2, Math.abs(row.value) / maxValue * 100) + "%";

        track.appendChild(bar);

        const value = financialElement(
            "span",
            "financial-trend-value",
            financialFormatNumber(row.value)
        );

        line.append(period, track, value);
        container.appendChild(line);
    });
}

function financialRenderErrors(result) {
    const wrapper = byId("financialErrorsWrap");
    const list = byId("financialErrors");

    if (!wrapper || !list) return;

    list.replaceChildren();

    const errors = result && Array.isArray(result.extraction_errors)
        ? result.extraction_errors
        : [];

    if (errors.length === 0) {
        wrapper.style.display = "none";
        return;
    }

    errors.forEach(error => {
        list.appendChild(
            financialElement("li", "", error)
        );
    });

    wrapper.style.display = "block";
}

// =============================================================================
// FINANCIAL ANALYSIS - DISPLAY RESULTS
// =============================================================================

function financialRenderResult(payload) {
    const resultContainer = byId("financialResults");

    if (!resultContainer) return;

    const result = payload && payload.result
        ? payload.result
        : {};

    if (payload.status === "failed") {
        resultContainer.style.display = "none";

        financialSetStatus(
            "Financial extraction failed: " +
            String(
                payload.error ||
                result.error ||
                "No error details provided."
            ),
            "error"
        );

        return;
    }

    if (payload.status !== "completed") {
        resultContainer.style.display = "none";

        financialSetStatus(
            "Financial extraction is pending. Preparing analysis...",
            "info"
        );

        return;
    }

    const hasMetrics = FINANCIAL_METRICS.some(metric => {
        const value = result[metric.key];

        return Array.isArray(value)
            ? value.length > 0
            : value !== null && value !== undefined;
    });

    const ratios = result.ratios || {};

    const hasRatios = FINANCIAL_RATIOS.some(
        ratio =>
            ratios[ratio.key] !== null &&
            ratios[ratio.key] !== undefined
    );

    const trend = result.revenue_trend;

    const hasTrend = Boolean(
        trend &&
        Array.isArray(trend.periods) &&
        trend.periods.length > 0 &&
        Array.isArray(trend.values) &&
        trend.values.length > 0
    );

    const companyName = byId("financialCompanyName");

    if (companyName) {
        companyName.textContent =
            result.company_name ||
            payload.filename ||
            "Not available";
    }

    const extractedAt = byId("financialExtractedAt");

    if (extractedAt) {
        extractedAt.textContent = payload.extracted_at
            ? "Extracted: " +
              new Date(payload.extracted_at).toLocaleString()
            : "";
    }

    financialRenderMetricGrid(result);
    financialRenderRatios(result);
    financialRenderTrend(result);
    financialRenderErrors(result);

    resultContainer.style.display = "block";

    if (!hasMetrics && !hasRatios && !hasTrend) {
        financialSetStatus(
            "Extraction completed, but no financial metrics or trend data were detected.",
            "info"
        );
    } else {
        financialSetStatus(
            "Financial extraction completed. Values below are taken from the saved extraction result.",
            "success"
        );
    }
}

// =============================================================================
// FINANCIAL ANALYSIS - GET SAVED RESULT
// =============================================================================

async function financialGetSavedResult(documentId) {
    const response = await fetch(
        API + "/api/documents/" +
        encodeURIComponent(documentId) +
        "/financials",
        {
            method: "GET",
            headers: {
                ...authHeaders(),
                Accept: "application/json"
            }
        }
    );

    const payload = await response.json().catch(() => ({}));

    if (!response.ok) {
        throw new Error(
            payload.detail ||
            payload.message ||
            "Financial analysis request failed (" +
            response.status +
            ")."
        );
    }

    return payload;
}

// =============================================================================
// FINANCIAL ANALYSIS - AUTOMATIC EXTRACTION
// =============================================================================

async function financialStartExtraction(documentId) {
    // If an extraction request for this document is already running
    // in this browser, reuse the same promise instead of sending another.
    if (financialExtractionJobs.has(documentId)) {
        return financialExtractionJobs.get(documentId);
    }

    const extractionPromise = (async function () {
        financialSetStatus(
            "Financial data not generated yet. Starting Financial Extraction Agent automatically. Please wait...",
            "info"
        );

        const resultContainer = byId("financialResults");

        if (resultContainer) {
            resultContainer.style.display = "none";
        }

        const refreshButton = byId("financialRefreshBtn");

        if (refreshButton) {
            refreshButton.disabled = true;
            refreshButton.textContent = "Extracting...";
        }

        try {
            const response = await fetch(
                API + "/api/documents/" +
                encodeURIComponent(documentId) +
                "/financials/run",
                {
                    method: "POST",
                    headers: {
                        ...authHeaders(),
                        Accept: "application/json"
                    }
                }
            );

            const payload = await response.json().catch(() => ({}));

            if (!response.ok) {
                // A 409 usually means the document is not indexed yet.
                if (response.status === 409) {
                    financialSetStatus(
                        "Your document is still being indexed. Financial extraction will be available once indexing is complete. Please refresh shortly.",
                        "info"
                    );

                    return null;
                }

                throw new Error(
                    payload.detail ||
                    payload.message ||
                    "Unable to start financial extraction."
                );
            }

            if (payload.status === "completed") {
                financialRenderResult(payload);
                return payload;
            }

            // If the endpoint returns a non-completed response,
            // check the persisted result again.
            const savedPayload = await financialGetSavedResult(documentId);

            financialRenderResult(savedPayload);

            return savedPayload;

        } catch (error) {
            console.error(
                "Automatic financial extraction error:",
                error
            );

            financialSetStatus(
                error.message ||
                "Financial extraction could not be started. Please try again.",
                "error"
            );

            return null;

        } finally {
            if (refreshButton) {
                refreshButton.disabled = false;
                refreshButton.textContent = "↻ Refresh Analysis";
            }
        }
    })();

    financialExtractionJobs.set(documentId, extractionPromise);

    try {
        return await extractionPromise;
    } finally {
        financialExtractionJobs.delete(documentId);
    }
}

// =============================================================================
// FINANCIAL ANALYSIS - LOAD / REFRESH
// =============================================================================

async function loadFinancialAnalysis(documentId) {
    const resultContainer = byId("financialResults");
    const refreshButton = byId("financialRefreshBtn");

    if (!documentId) {
        if (resultContainer) {
            resultContainer.style.display = "none";
        }

        financialSetStatus(
            "Select a document to view its financial analysis."
        );

        return;
    }

    // If extraction for this document is already running,
    // do not send another GET/POST request.
    if (financialExtractionJobs.has(documentId)) {
        financialSetStatus(
            "Financial Extraction Agent is already processing this document. Please wait...",
            "info"
        );

        await financialExtractionJobs.get(documentId);
        return;
    }

    if (refreshButton) {
        refreshButton.disabled = true;
        refreshButton.textContent = "Loading...";
    }

    if (resultContainer) {
        resultContainer.style.display = "none";
    }

    financialSetStatus(
        "Checking saved financial analysis...",
        "info"
    );

    try {
        const payload = await financialGetSavedResult(documentId);

        const currentStatus = String(
            payload.status || "pending"
        ).toLowerCase();

        if (currentStatus === "completed") {
            // Existing result is reused. No new extraction is needed.
            financialRenderResult(payload);
            return;
        }

        if (currentStatus === "failed") {
            financialRenderResult(payload);

            financialSetStatus(
                "Previous extraction failed. Use Refresh Analysis to retry.",
                "error"
            );

            return;
        }

        // Only trigger extraction if the selected document is indexed.
        const select = byId("financialDocSelect");

        const selectedOption = select && select.selectedOptions
            ? select.selectedOptions[0]
            : null;

        const documentStatus = selectedOption
            ? String(selectedOption.dataset.status || "").toLowerCase()
            : "";

        if (documentStatus !== "indexed") {
            financialSetStatus(
                "Your document is still being indexed. Financial extraction will start automatically once indexing is complete.",
                "info"
            );

            return;
        }

        // Extraction is pending and document is indexed.
        // Automatically start the backend extraction endpoint.
        await financialStartExtraction(documentId);

    } catch (error) {
        console.error(
            "Financial analysis loading failed:",
            error
        );

        if (resultContainer) {
            resultContainer.style.display = "none";
        }

        financialSetStatus(
            error.message ||
            "Unable to load financial analysis.",
            "error"
        );

    } finally {
        if (refreshButton) {
            refreshButton.disabled = false;
            refreshButton.textContent = "↻ Refresh Analysis";
        }
    }
}

// =============================================================================
// FINANCIAL ANALYSIS - DOCUMENT DROPDOWN
// =============================================================================

async function loadFinancialDocumentDropdown(existingDocuments) {
    const select = byId("financialDocSelect");

    if (!select) return;

    const documents = Array.isArray(existingDocuments)
        ? existingDocuments
        : [];

    const previousValue = select.value;

    select.replaceChildren();

    const placeholder = document.createElement("option");

    placeholder.value = "";

    placeholder.textContent = documents.length
        ? "Choose a document..."
        : "No documents available";

    select.appendChild(placeholder);

    documents.forEach(doc => {
        if (!doc || !doc.document_id) return;

        const option = document.createElement("option");

        option.value = String(doc.document_id);

        option.textContent = String(
            doc.filename || "Untitled document"
        );

        // Store the backend document status so that extraction
        // only starts after indexing is complete.
        option.dataset.status = String(doc.status || "").toLowerCase();

        select.appendChild(option);
    });

    select.disabled = documents.length === 0;

    if (!select.dataset.financialBound) {
        select.addEventListener("change", function () {
            loadFinancialAnalysis(select.value);
        });

        select.dataset.financialBound = "true";
    }

    const refreshButton = byId("financialRefreshBtn");

    if (
        refreshButton &&
        !refreshButton.dataset.financialBound
    ) {
        refreshButton.addEventListener("click", function () {
            loadFinancialAnalysis(select.value);
        });

        refreshButton.dataset.financialBound = "true";
    }

    const canRestore = previousValue &&
        Array.from(select.options).some(
            option => option.value === previousValue
        );

    if (canRestore) {
        select.value = previousValue;

        // Refresh the previously selected document's analysis.
        await loadFinancialAnalysis(previousValue);

    } else {
        select.value = "";

        const results = byId("financialResults");

        if (results) {
            results.style.display = "none";
        }

        financialSetStatus(
            documents.length
                ? "Select a document to view its financial analysis."
                : "Upload a document to view financial analysis."
        );
    }
}

// =============================================================================
// FINANCIAL COMPARISON
// =============================================================================

function loadComparisonDocumentDropdowns(documents, errorMessage) {
    const selects = [byId("comparisonDocA"), byId("comparisonDocB")].filter(Boolean);
    if (!selects.length) return;

    comparisonDocuments = Array.isArray(documents)
        ? documents.filter(doc => doc && doc.document_id)
        : [];

    selects.forEach(select => {
        const previousValue = select.value;
        select.replaceChildren();

        const placeholder = document.createElement("option");
        placeholder.value = "";
        placeholder.textContent = errorMessage
            ? "Unable to load documents"
            : comparisonDocuments.length
                ? "Choose a document..."
                : "No uploaded documents found";
        select.appendChild(placeholder);

        comparisonDocuments.forEach(doc => {
            const option = document.createElement("option");
            option.value = String(doc.document_id);
            option.textContent =
                String(doc.filename || "Untitled document") +
                " · " + String(doc.status || "unknown") +
                " · " + String(doc.document_id).slice(0, 8);
            select.appendChild(option);
        });

        select.disabled = Boolean(errorMessage) || comparisonDocuments.length === 0;
        if (previousValue && comparisonDocuments.some(
            doc => String(doc.document_id) === previousValue
        )) {
            select.value = previousValue;
        }

        if (!select.dataset.comparisonBound) {
            select.addEventListener("change", clearComparisonOutput);
            select.dataset.comparisonBound = "true";
        }
    });

    const button = byId("comparisonRunBtn");
    if (button && !button.dataset.comparisonBound) {
        button.addEventListener("click", runFinancialComparison);
        button.dataset.comparisonBound = "true";
    }

    if (errorMessage) setComparisonError(errorMessage);
}

function clearComparisonOutput() {
    const error = byId("comparisonError");
    const results = byId("comparisonResults");
    const status = byId("comparisonStatus");

    if (error) {
        error.hidden = true;
        error.textContent = "";
    }
    if (results) {
        results.hidden = true;
        results.replaceChildren();
    }
    if (status) {
        status.hidden = false;
        status.dataset.type = "";
        status.textContent =
            "Select two different documents to compare their saved financial data.";
    }
}

function setComparisonError(message) {
    const error = byId("comparisonError");
    if (!error) return;

    error.textContent = message;
    error.hidden = false;
}

function comparisonDisplayValue(value, fallback = "Not provided") {
    return value === null || value === undefined || value === ""
        ? fallback
        : String(value);
}

function comparisonAddLine(container, label, value, fallback) {
    const line = document.createElement("p");
    const title = document.createElement("strong");
    title.textContent = label + ": ";
    line.append(title, document.createTextNode(
        comparisonDisplayValue(value, fallback)
    ));
    container.appendChild(line);
}

function comparisonAddWarnings(container, warnings, heading) {
    if (!Array.isArray(warnings) || warnings.length === 0) return;

    const section = document.createElement("div");
    section.className = "comparison-warning";
    const title = document.createElement("strong");
    title.textContent = heading;
    const list = document.createElement("ul");

    warnings.forEach(warning => {
        const item = document.createElement("li");
        item.textContent = String(warning);
        list.appendChild(item);
    });

    section.append(title, list);
    container.appendChild(section);
}

function comparisonRenderValue(value) {
    const article = document.createElement("article");
    article.className = "comparison-value";
    const company = document.createElement("h5");
    const doc = comparisonDocuments.find(
        item => String(item.document_id) === String(value.document_id)
    );
    company.textContent =
        comparisonDisplayValue(value.company_name, "Company not provided") +
        " · " +
        (doc ? String(doc.filename || "Untitled document") :
            "Document " + comparisonDisplayValue(value.document_id));
    article.appendChild(company);

    comparisonAddLine(article, "Fiscal period", value.fiscal_period);

    let metricValue = comparisonDisplayValue(value.value);
    const unitParts = Array.from(new Set(
        [value.currency, value.unit].filter(Boolean).map(String)
    ));
    if (unitParts.length) metricValue += " " + unitParts.join(" ");
    comparisonAddLine(article, "Reported value", metricValue);

    if (value.normalized_value !== null && value.normalized_value !== undefined) {
        let normalized = String(value.normalized_value);
        if (value.normalized_unit) normalized += " " + value.normalized_unit;
        comparisonAddLine(article, "Normalized value", normalized);
    }
    comparisonAddLine(article, "Source page", value.page_number, "Not provided");

    if (value.available === false) {
        comparisonAddLine(article, "Availability", "Unavailable");
    }

    if (value.raw_text || value.details) {
        const evidence = document.createElement("details");
        evidence.className = "comparison-evidence";
        const summary = document.createElement("summary");
        summary.textContent = "Source provenance";
        evidence.appendChild(summary);

        if (value.raw_text) {
            const rawText = document.createElement("p");
            rawText.textContent = String(value.raw_text);
            evidence.appendChild(rawText);
        }
        if (value.details) {
            const details = document.createElement("pre");
            details.textContent = typeof value.details === "string"
                ? value.details
                : JSON.stringify(value.details, null, 2);
            evidence.appendChild(details);
        }
        article.appendChild(evidence);
    }

    return article;
}

function comparisonRenderDifference(difference) {
    const item = document.createElement("article");
    item.className = "comparison-difference";
    comparisonAddLine(item, "Fiscal period", difference.fiscal_period);
    comparisonAddLine(
        item,
        "Compared documents",
        [difference.company_a, difference.company_b]
            .filter(Boolean)
            .join(" vs "),
        "Not provided"
    );
    let absolute = comparisonDisplayValue(difference.absolute_difference);
    if (difference.comparison_unit) absolute += " " + difference.comparison_unit;
    comparisonAddLine(item, "Absolute difference", absolute);

    const percentage = difference.percentage_difference;
    comparisonAddLine(
        item,
        "Percentage difference",
        percentage === null || percentage === undefined
            ? percentage
            : String(percentage) + "%",
        "Not provided"
    );
    comparisonAddLine(item, "Comparison basis", difference.comparison_basis);
    if (difference.warning) {
        comparisonAddLine(item, "Warning", difference.warning);
    }
    return item;
}

function renderFinancialComparison(result) {
    const container = byId("comparisonResults");
    if (!container) return;

    container.replaceChildren();

    const summary = document.createElement("div");
    summary.className = "comparison-summary";
    const heading = document.createElement("h4");
    heading.textContent = "Comparison overview";
    summary.appendChild(heading);

    const companies = Array.isArray(result.companies) ? result.companies : [];
    comparisonAddLine(
        summary,
        "Companies",
        companies.join(" · "),
        "Not provided by the API"
    );

    const returnedIds = Array.isArray(result.document_ids) ? result.document_ids : [];
    const documentNames = returnedIds.map(id => {
        const doc = comparisonDocuments.find(
            item => String(item.document_id) === String(id)
        );
        return doc
            ? String(doc.filename || "Untitled document")
            : "Document " + String(id);
    });
    comparisonAddLine(
        summary,
        "Documents",
        documentNames.join(" · "),
        "Not provided by the API"
    );
    container.appendChild(summary);

    comparisonAddWarnings(container, result.warnings, "Comparison warnings");

    const comparisons = Array.isArray(result.comparisons)
        ? result.comparisons
        : [];
    if (comparisons.length === 0) {
        const empty = document.createElement("p");
        empty.className = "comparison-empty";
        empty.textContent = "The API returned no metric comparisons.";
        container.appendChild(empty);
    }

    comparisons.forEach(comparison => {
        const card = document.createElement("section");
        card.className = "comparison-metric-card";

        const titleRow = document.createElement("div");
        titleRow.className = "comparison-metric-heading";
        const title = document.createElement("h4");
        title.textContent = comparisonDisplayValue(
            comparison.metric_name,
            "Unnamed metric"
        );
        titleRow.appendChild(title);
        if (comparison.unavailable === true) {
            const badge = document.createElement("span");
            badge.className = "comparison-unavailable";
            badge.textContent = "Unavailable";
            titleRow.appendChild(badge);
        }
        card.appendChild(titleRow);

        comparisonAddWarnings(card, comparison.warnings, "Metric warnings");

        const values = Array.isArray(comparison.values) ? comparison.values : [];
        if (values.length) {
            const valuesHeading = document.createElement("h5");
            valuesHeading.className = "comparison-subheading";
            valuesHeading.textContent = "Values by document";
            card.appendChild(valuesHeading);
            const valuesGrid = document.createElement("div");
            valuesGrid.className = "comparison-values";
            values.forEach(value => valuesGrid.appendChild(
                comparisonRenderValue(value)
            ));
            card.appendChild(valuesGrid);
        }

        const differences = Array.isArray(comparison.differences)
            ? comparison.differences
            : [];
        const differencesHeading = document.createElement("h5");
        differencesHeading.className = "comparison-subheading";
        differencesHeading.textContent = "Differences";
        card.appendChild(differencesHeading);

        if (differences.length) {
            differences.forEach(difference => card.appendChild(
                comparisonRenderDifference(difference)
            ));
        } else {
            const noDifference = document.createElement("p");
            noDifference.className = "comparison-empty";
            noDifference.textContent = comparison.unavailable === true
                ? "No values are available for comparison."
                : "The API returned no comparable differences for this metric.";
            card.appendChild(noDifference);
        }

        container.appendChild(card);
    });

    container.hidden = false;
}

async function runFinancialComparison() {
    const firstSelect = byId("comparisonDocA");
    const secondSelect = byId("comparisonDocB");
    const button = byId("comparisonRunBtn");
    const loading = byId("comparisonLoading");
    const status = byId("comparisonStatus");
    const results = byId("comparisonResults");
    const error = byId("comparisonError");

    if (!firstSelect || !secondSelect || !button) return;

    const firstId = firstSelect.value;
    const secondId = secondSelect.value;
    if (!firstId || !secondId) {
        setComparisonError("Select both documents before comparing.");
        return;
    }
    if (firstId === secondId) {
        setComparisonError("Select two different documents to compare.");
        return;
    }

    if (error) {
        error.hidden = true;
        error.textContent = "";
    }
    if (results) {
        results.hidden = true;
        results.replaceChildren();
    }
    if (status) status.hidden = true;
    if (loading) loading.hidden = false;
    button.disabled = true;
    firstSelect.disabled = true;
    secondSelect.disabled = true;

    try {
        const response = await fetch(API + "/api/documents/compare", {
            method: "POST",
            headers: {
                ...authHeaders(),
                "Content-Type": "application/json"
            },
            body: JSON.stringify({ document_ids: [firstId, secondId] })
        });
        const payload = await response.json().catch(() => ({}));

        if (response.status === 401) {
            sessionStorage.removeItem("finsight_access_token");
            sessionStorage.removeItem("finsight_user");
            window.location.replace("login.html");
            throw new Error("Your sign-in has expired. Please sign in again.");
        }
        if (!response.ok) {
            const detail = typeof payload.detail === "string"
                ? payload.detail
                : payload.detail
                    ? JSON.stringify(payload.detail)
                    : "Comparison request failed (" + response.status + ").";
            throw new Error(detail);
        }
        if (!payload || !Array.isArray(payload.comparisons)) {
            throw new Error("The Comparison API returned an unexpected response.");
        }

        renderFinancialComparison(payload);
        if (status) {
            status.hidden = false;
            status.dataset.type = "success";
            status.textContent = "Comparison completed.";
        }
    } catch (requestError) {
        setComparisonError(
            requestError.message || "Unable to complete the comparison."
        );
    } finally {
        if (loading) loading.hidden = true;
        button.disabled = false;
        firstSelect.disabled = comparisonDocuments.length === 0;
        secondSelect.disabled = comparisonDocuments.length === 0;
    }
}

// =============================================================================
// APPLICATION INITIALIZATION
// =============================================================================

console.log(
    "FinSight AI + Document Intelligence Agent + Red Flag Agent initialized."
);

protectDashboard();


// =============================================================================
// DYNAMIC DASHBOARD + SIDEBAR NAVIGATION
// Add this block AFTER the existing protectDashboard() call.
// =============================================================================

let dashboardDocuments = [];

const dashboardAgentDefinitions = [
    {
        name: "Document Agent",
        description: "Text extraction, chunking and document indexing",
        icon: "📄",
        implemented: true,
        endpoint: null
    },
    {
        name: "Financial Extraction Agent",
        description: "Financial metrics, ratios and revenue trends",
        icon: "📊",
        implemented: true,
        endpoint: "financials"
    },
    {
        name: "Red Flag Agent",
        description: "Rule-based financial risk detection",
        icon: "🚩",
        implemented: true,
        endpoint: "red-flags"
    },
    {
        name: "Comparison Agent",
        description: "Cross-document financial comparison",
        icon: "⚖️",
        implemented: true,
        available: true
    },
    {
        name: "Research Agent",
        description: "Additional automated research workflows",
        icon: "🔎",
        implemented: false
    },
    {
        name: "Report Agent",
        description: "Automated consolidated report generation",
        icon: "📑",
        implemented: false
    }
];

function dashboardElement(tag, className, text) {
    const element = document.createElement(tag);

    if (className) element.className = className;
    if (text !== undefined && text !== null) {
        element.textContent = String(text);
    }

    return element;
}

function dashboardStatusClass(status) {
    const value = String(status || "pending").toLowerCase();

    if (value === "available") return "available";
    if (["completed", "indexed"].includes(value)) return "completed";
    if (["processing", "running", "uploaded"].includes(value)) return "processing";
    if (value === "failed") return "failed";
    if (value === "planned") return "planned";

    return "pending";
}

function dashboardStatusLabel(status) {
    const value = String(status || "pending").toLowerCase();

    const labels = {
        completed: "Completed",
        available: "Available",
        indexed: "Indexed",
        processing: "Processing",
        running: "Running",
        uploaded: "Uploaded",
        failed: "Failed",
        pending: "Pending",
        planned: "Planned"
    };

    return labels[value] || value;
}

async function dashboardFetchDocuments() {
    const response = await fetch(API + "/api/documents/", {
        headers: authHeaders()
    });

    if (!response.ok) {
        throw new Error("Unable to load documents (" + response.status + ").");
    }

    const payload = await response.json();

    dashboardDocuments = Array.isArray(payload.documents)
        ? payload.documents
        : [];

    return dashboardDocuments;
}

function dashboardCreateStatusBadge(status) {
    return dashboardElement(
        "span",
        "dashboard-status " + dashboardStatusClass(status),
        dashboardStatusLabel(status)
    );
}

function dashboardCreatePanel(title, description) {
    const panel = dashboardElement("section", "panel dashboard-view-panel");

    const heading = dashboardElement("div", "panel-heading");
    const content = document.createElement("div");

    heading.appendChild(
        dashboardElement("div", "", title)
    );

    const headingTitle = heading.firstChild;
    headingTitle.className = "dashboard-panel-title";

    heading.appendChild(
        dashboardElement("span", "dashboard-panel-description", description || "")
    );

    panel.append(heading, content);

    return { panel, content };
}

function dashboardCreateTable(headers, rows) {
    const wrapper = dashboardElement("div", "table-wrap");
    const table = document.createElement("table");
    const thead = document.createElement("thead");
    const headerRow = document.createElement("tr");

    headers.forEach(label => {
        headerRow.appendChild(dashboardElement("th", "", label));
    });

    thead.appendChild(headerRow);

    const tbody = document.createElement("tbody");

    if (!rows.length) {
        const row = document.createElement("tr");
        const cell = dashboardElement("td", "dashboard-empty", "No records available.");
        cell.colSpan = headers.length;
        row.appendChild(cell);
        tbody.appendChild(row);
    } else {
        rows.forEach(cells => {
            const row = document.createElement("tr");

            cells.forEach(cellContent => {
                const cell = document.createElement("td");

                if (cellContent instanceof Node) {
                    cell.appendChild(cellContent);
                } else {
                    cell.textContent = String(cellContent ?? "—");
                }

                row.appendChild(cell);
            });

            tbody.appendChild(row);
        });
    }

    table.append(thead, tbody);
    wrapper.appendChild(table);

    return wrapper;
}

function dashboardCreateActionButton(label, callback) {
    const button = dashboardElement("button", "dashboard-action-button", label);
    button.type = "button";
    button.addEventListener("click", callback);
    return button;
}

function dashboardShowView(viewName) {
    const dynamicView = byId("dynamicWorkspaceView");

    const overviewSelectors = [
        ".stats-grid",
        ".content-grid",
        ".recent-panel",
        "#rfaPanel",
        "#financialPanel"
    ];

    overviewSelectors.forEach(selector => {
        document.querySelectorAll(selector).forEach(element => {
            element.style.display = viewName === "Overview" ? "" : "none";
        });
    });

    if (dynamicView) {
        dynamicView.style.display = viewName === "Overview" ? "none" : "block";
        dynamicView.replaceChildren();
    }

    const breadcrumb = document.querySelector(".breadcrumb");

    if (breadcrumb) {
        breadcrumb.replaceChildren(
            document.createTextNode("Workspace / ")
        );

        const current = dashboardElement("strong", "", viewName);
        breadcrumb.appendChild(current);
    }

    document.querySelectorAll(".nav-link").forEach(link => {
        const label = link.querySelector("span")?.textContent.trim() || link.textContent.trim();

        link.classList.toggle(
            "active",
            label === viewName
        );
    });

    if (viewName === "Overview") {
        refreshDynamicOverview();
        return;
    }

    if (viewName === "Documents") {
        renderDocumentsView();
    } else if (viewName === "AI Agents") {
        renderAgentsView();
    } else if (viewName === "Reports") {
        renderReportsView();
    } else if (viewName === "Settings") {
        renderSettingsView();
    } else if (viewName === "Help & Support") {
        renderHelpView();
    }
}

function dashboardGetViewContainer() {
    let container = byId("dynamicWorkspaceView");

    if (!container) {
        container = dashboardElement("div", "dynamic-workspace-view");
        container.id = "dynamicWorkspaceView";

        const welcome = document.querySelector(".welcome-section");

        if (welcome) {
            welcome.insertAdjacentElement("afterend", container);
        } else {
            document.querySelector(".main-content")?.appendChild(container);
        }
    }

    container.style.display = "block";
    container.replaceChildren();

    return container;
}

function dashboardRenderEmpty(container, message) {
    container.appendChild(
        dashboardElement("div", "dashboard-empty-state", message)
    );
}

async function refreshDynamicOverview() {
    try {
        const documents = await dashboardFetchDocuments();

        const total = documents.length;
        const indexed = documents.filter(doc => doc.status === "indexed").length;
        const processing = documents.filter(
            doc => ["uploaded", "processing"].includes(String(doc.status).toLowerCase())
        ).length;
        const failed = documents.filter(doc => doc.status === "failed").length;

        const statsGrid = document.querySelector(".stats-grid");

        if (statsGrid) {
            statsGrid.replaceChildren();

            const stats = [
                ["Total Documents", total, "Documents uploaded"],
                ["Indexed Documents", indexed, "Successfully indexed"],
                ["Processing", processing, "Currently being processed"],
                ["Failed", failed, "Documents requiring attention"]
            ];

            stats.forEach(([label, value, description]) => {
                const card = dashboardElement("article", "stat-card");

                card.append(
                    dashboardElement("div", "stat-heading", label),
                    dashboardElement("h2", "", value),
                    dashboardElement("p", "dashboard-stat-description", description)
                );

                statsGrid.appendChild(card);
            });
        }

        await renderDynamicAgentSummary(documents);

    } catch (error) {
        console.error("Dynamic overview error:", error);
    }
}

async function getAgentDocumentStatus(documentId, endpoint) {
    try {
        const response = await fetch(
            API + "/api/documents/" +
            encodeURIComponent(documentId) +
            "/" + endpoint,
            { headers: authHeaders() }
        );

        if (!response.ok) return "pending";

        const payload = await response.json();

        return String(payload.status || "pending").toLowerCase();

    } catch (error) {
        console.error("Agent status error:", error);
        return "pending";
    }
}

async function renderDynamicAgentSummary(documents) {
    const list = document.querySelector(".agent-list");

    if (!list) return;

    // Prevent overlapping async renders from creating duplicate rows.
    renderDynamicAgentSummary.requestId =
        (renderDynamicAgentSummary.requestId || 0) + 1;

    const currentRequestId = renderDynamicAgentSummary.requestId;
    const latestDocument = documents[0];
    const fragment = document.createDocumentFragment();

    for (const agent of dashboardAgentDefinitions) {
        let status = "planned";

        if (agent.available) {
            status = "available";
        } else if (agent.implemented && latestDocument) {
            if (agent.name === "Document Agent") {
                status = latestDocument.status || "pending";
            } else {
                status = await getAgentDocumentStatus(
                    latestDocument.document_id,
                    agent.endpoint
                );
            }
        } else if (agent.implemented) {
            status = "pending";
        }

        const row = dashboardElement("div", "agent-row");

        const symbol = dashboardElement("div", "agent-symbol", agent.icon);
        const details = document.createElement("div");

        details.append(
            dashboardElement("strong", "", agent.name),
            dashboardElement("small", "", agent.description)
        );

        row.append(
            symbol,
            details,
            dashboardCreateStatusBadge(
                agent.available ? "available" : agent.implemented ? status : "planned"
            )
        );

        fragment.appendChild(row);
    }

    // Only the latest request is allowed to update the dashboard.
    if (currentRequestId !== renderDynamicAgentSummary.requestId) {
        return;
    }

    if (list.isConnected) {
        list.replaceChildren(fragment);
    }
}

async function renderDocumentsView() {
    const container = dashboardGetViewContainer();

    const { panel, content } = dashboardCreatePanel(
        "Documents",
        "Your uploaded documents and their actual processing status."
    );

    content.appendChild(
        dashboardCreateActionButton("↻ Refresh", renderDocumentsView)
    );

    container.appendChild(panel);

    try {
        const documents = await dashboardFetchDocuments();

        const rows = documents.map(doc => [
            doc.filename || "Untitled",
            doc.file_type || "—",
            formatDate(doc.upload_date),
            dashboardCreateStatusBadge(doc.status),
            dashboardCreateActionButton("Delete", async () => {
                if (!confirm('Delete "' + (doc.filename || "this document") + '"?')) return;

                try {
                    const response = await fetch(
                        API + "/api/documents/" + encodeURIComponent(doc.document_id),
                        {
                            method: "DELETE",
                            headers: authHeaders()
                        }
                    );

                    if (!response.ok) throw new Error("Delete failed.");

                    await renderDocumentsView();
                    await loadDocuments();

                } catch (error) {
                    alert(error.message);
                }
            })
        ]);

        content.appendChild(
            dashboardCreateTable(
                ["Filename", "Type", "Uploaded", "Indexing Status", "Action"],
                rows
            )
        );

        content.appendChild(
            dashboardElement(
                "p",
                "dashboard-view-note",
                "Total documents: " + documents.length
            )
        );

    } catch (error) {
        dashboardRenderEmpty(content, error.message);
    }
}

async function renderAgentsView() {
    const container = dashboardGetViewContainer();

    const { panel, content } = dashboardCreatePanel(
        "Agent Command Center",
        "Monitor your financial document intelligence pipeline."
    );

    container.appendChild(panel);

    const documents = await dashboardFetchDocuments();

    if (!Array.isArray(documents) || documents.length === 0) {
        dashboardRenderEmpty(
            content,
            "No documents found. Upload a financial document to activate your agents."
        );
        return;
    }

    const agents = [
        {
            name: "Document Agent",
            description: "Extracts document text, creates chunks and indexes content.",
            icon: "📄",
            step: "01",
            endpoint: null
        },
        {
            name: "Financial Extraction Agent",
            description: "Extracts revenue, expenses, assets, liabilities and financial ratios.",
            icon: "📊",
            step: "02",
            endpoint: "financials"
        },
        {
            name: "Red Flag Agent",
            description: "Scans financial information for risk signals and warning indicators.",
            icon: "🚩",
            step: "03",
            endpoint: "red-flags"
        }
    ];

    const availableAgents = [
        {
            name: "Comparison Agent",
            description: "Compare saved financial data across two uploaded documents.",
            icon: "⚖️"
        }
    ];

    const plannedAgents = [
        {
            name: "Research Agent",
            description: "Additional automated market research.",
            icon: "🔎"
        },
        {
            name: "Report Agent",
            description: "Consolidated financial report generation.",
            icon: "📑"
        }
    ];

    const header = dashboardElement("div", "agent-command-header");
    const headerTop = dashboardElement("div", "agent-command-header-top");

    const headerCopy = document.createElement("div");
    headerCopy.append(
        dashboardElement("span", "agent-eyebrow", "FINSIGHT AI  /  ORCHESTRATION"),
        dashboardElement("h2", "agent-command-title", "Multi-Agent Intelligence"),
        dashboardElement(
            "p",
            "agent-command-subtitle",
            "One document. Three specialized agents. One connected workflow."
        )
    );

    const liveIndicator = dashboardElement(
        "span",
        "agent-live-indicator",
        "● WORKFLOW MONITOR"
    );

    headerTop.append(headerCopy, liveIndicator);

    const controls = dashboardElement("div", "agent-command-controls");
    const selectorGroup = dashboardElement("div", "agent-selector-group");
    const selectorLabel = dashboardElement("label", "", "ANALYZING DOCUMENT");

    const documentSelect = document.createElement("select");
    documentSelect.className = "agent-document-select";

    documents.forEach(doc => {
        const option = document.createElement("option");
        option.value = doc.document_id;
        option.textContent = doc.filename || doc.document_id;
        documentSelect.appendChild(option);
    });

    selectorGroup.append(selectorLabel, documentSelect);

    const refreshButton = document.createElement("button");
    refreshButton.type = "button";
    refreshButton.className = "agent-refresh-button";
    refreshButton.innerHTML = "↻ <span>Refresh workflow</span>";

    controls.append(selectorGroup, refreshButton);
    header.append(headerTop, controls);
    content.appendChild(header);

    const overview = dashboardElement("div", "agent-overview-grid");

    function createMetric(label, value, icon, extraClass = "") {
        const card = dashboardElement(
            "div",
            "agent-metric-card " + extraClass
        );

        card.append(
            dashboardElement("span", "agent-metric-icon", icon),
            dashboardElement("span", "agent-metric-label", label),
            dashboardElement("strong", "agent-metric-value", value)
        );

        return card;
    }

    const progressCard = dashboardElement("div", "agent-progress-card");
    const progressTop = dashboardElement("div", "agent-progress-top");

    const progressTitle = dashboardElement("strong", "", "Workflow progress");
    const progressCount = dashboardElement("span", "agent-progress-count", "0 / 3");

    progressTop.append(progressTitle, progressCount);

    const progressTrack = dashboardElement("div", "agent-progress-track");
    const progressFill = dashboardElement("div", "agent-progress-fill");
    progressTrack.appendChild(progressFill);

    const progressCaption = dashboardElement(
        "p",
        "agent-progress-caption",
        "Waiting for workflow status..."
    );

    progressCard.append(progressTop, progressTrack, progressCaption);

    overview.append(
        progressCard,
        createMetric("AGENTS COMPLETED", "0 / 3", "✓", "metric-completed"),
        createMetric("RISK FINDINGS", "—", "⚑", "metric-risk"),
        createMetric("DOCUMENT", "Selected", "▤", "metric-document")
    );

    content.appendChild(overview);

    const workflowHeading = dashboardElement("div", "agent-section-heading");
    workflowHeading.append(
        dashboardElement("div", "", "EXECUTION PIPELINE"),
        dashboardElement("span", "", "Sequential agent workflow")
    );

    content.appendChild(workflowHeading);

    const workflowStatus = dashboardElement("div", "agent-overall-status");
    const overallStatusText = dashboardElement(
        "strong",
        "agent-overall-label",
        "Waiting for workflow"
    );
    const overallStatusDescription = dashboardElement(
        "p",
        "",
        "Select a document to inspect its processing stages."
    );

    workflowStatus.append(overallStatusText, overallStatusDescription);
    content.appendChild(workflowStatus);

    const flowContainer = dashboardElement("div", "agent-flow-container");
    content.appendChild(flowContainer);

    const riskPanel = dashboardElement("div", "agent-risk-panel");
    content.appendChild(riskPanel);

    const errorPanel = dashboardElement("div", "agent-error-panel");
    content.appendChild(errorPanel);

    const availableSection = dashboardElement("div", "agent-planned-section");
    availableSection.append(
        dashboardElement("div", "agent-section-heading", "AVAILABLE CAPABILITIES"),
        dashboardElement(
            "p",
            "agent-planned-description",
            "Run cross-document comparisons from the Financial Comparison card on Overview."
        )
    );

    const availableGrid = dashboardElement("div", "agent-planned-grid");
    availableAgents.forEach(agent => {
        const card = dashboardElement("div", "agent-planned-card");
        card.append(
            dashboardElement("span", "agent-planned-icon", agent.icon),
            dashboardElement("strong", "", agent.name),
            dashboardElement("p", "", agent.description),
            dashboardCreateStatusBadge("available")
        );
        availableGrid.appendChild(card);
    });
    availableSection.appendChild(availableGrid);
    content.appendChild(availableSection);

    const plannedSection = dashboardElement("div", "agent-planned-section");
    plannedSection.append(
        dashboardElement("div", "agent-section-heading", "UPCOMING CAPABILITIES"),
        dashboardElement(
            "p",
            "agent-planned-description",
            "These agents are planned for future development and are not part of the active workflow."
        )
    );

    const plannedGrid = dashboardElement("div", "agent-planned-grid");

    plannedAgents.forEach(agent => {
        const card = dashboardElement("div", "agent-planned-card");
        card.append(
            dashboardElement("span", "agent-planned-icon", agent.icon),
            dashboardElement("strong", "", agent.name),
            dashboardElement("p", "", agent.description),
            dashboardCreateStatusBadge("planned")
        );
        plannedGrid.appendChild(card);
    });

    plannedSection.appendChild(plannedGrid);
    content.appendChild(plannedSection);

    function normalizeStatus(value) {
        const status = String(value || "pending").toLowerCase();

        if (["completed", "indexed", "success", "successful"].includes(status)) {
            return "completed";
        }

        if (["processing", "running", "uploaded", "in_progress"].includes(status)) {
            return "running";
        }

        if (["failed", "error"].includes(status)) {
            return "failed";
        }

        if (status === "skipped") return "skipped";

        return "pending";
    }

    async function fetchResult(documentId, endpoint) {
        try {
            const response = await fetch(
                API + "/api/documents/" +
                encodeURIComponent(documentId) +
                "/" + endpoint,
                { headers: authHeaders() }
            );

            const payload = await response.json().catch(() => ({}));

            if (!response.ok) {
                return {
                    status: response.status === 404 ? "pending" : "failed",
                    payload,
                    error: response.status === 404
                        ? null
                        : payload.detail || "Unable to retrieve agent result."
                };
            }

            return {
                status: normalizeStatus(payload.status),
                payload,
                error: payload.error || null
            };

        } catch (error) {
            return {
                status: "failed",
                payload: null,
                error: error.message
            };
        }
    }

    let refreshRequest = 0;

    async function refreshWorkflow() {
        const requestId = ++refreshRequest;

        const selectedDocument = documents.find(
            doc => String(doc.document_id) === String(documentSelect.value)
        );

        if (!selectedDocument) return;

        refreshButton.disabled = true;
        refreshButton.innerHTML = "↻ <span>Refreshing...</span>";

        flowContainer.replaceChildren();
        riskPanel.replaceChildren();
        errorPanel.replaceChildren();

        const results = [];

        for (const agent of agents) {
            let result;

            if (!agent.endpoint) {
                result = {
                    status: normalizeStatus(selectedDocument.status),
                    payload: selectedDocument,
                    error: null
                };
            } else {
                result = await fetchResult(
                    selectedDocument.document_id,
                    agent.endpoint
                );
            }

            results.push({ ...agent, ...result });
        }

        if (requestId !== refreshRequest) return;

        let completed = 0;
        let running = 0;
        let failed = 0;
        let totalFindings = null;
        let critical = 0;
        let high = 0;
        let medium = 0;
        let low = 0;

        results.forEach(result => {
            if (result.status === "completed") completed++;
            if (result.status === "running") running++;
            if (result.status === "failed") failed++;

            if (result.endpoint === "red-flags" && result.payload?.summary) {
                const summary = result.payload.summary;
                totalFindings = summary.total_findings ?? null;
                critical = summary.critical ?? 0;
                high = summary.high ?? 0;
                medium = summary.medium ?? 0;
                low = summary.low ?? 0;
            }
        });

        const progress = Math.round((completed / agents.length) * 100);

        progressCount.textContent = completed + " / " + agents.length;
        progressFill.style.width = progress + "%";
        progressCaption.textContent =
            completed + " agents completed · " +
            running + " running · " +
            failed + " failed";

        overview.children[1].querySelector(".agent-metric-value").textContent =
            completed + " / " + agents.length;

        overview.children[2].querySelector(".agent-metric-value").textContent =
            totalFindings === null ? "—" : String(totalFindings);

        overview.children[3].querySelector(".agent-metric-value").textContent =
            selectedDocument.filename || "Selected";

        let overallLabel = "Workflow pending";
        let overallDescription = "The workflow has not started yet.";

        if (failed > 0) {
            overallLabel = "Workflow needs attention";
            overallDescription = failed + " agent(s) reported an error.";
        } else if (completed === agents.length) {
            overallLabel = "Workflow completed";
            overallDescription = "All implemented agents completed successfully.";
        } else if (running > 0 || completed > 0) {
            overallLabel = "Workflow in progress";
            overallDescription = "The agents are processing the selected document.";
        }

        overallStatusText.textContent = overallLabel;
        overallStatusDescription.textContent =
            overallDescription + "  |  " + selectedDocument.filename;

        results.forEach((result, index) => {
            const card = dashboardElement(
                "article",
                "agent-flow-card status-" + result.status
            );

            const cardTop = dashboardElement("div", "agent-flow-card-top");
            const number = dashboardElement("span", "agent-step-number", result.step);
            const icon = dashboardElement("span", "agent-flow-icon", result.icon);
            const badge = dashboardCreateStatusBadge(result.status);

            cardTop.append(number, icon, badge);

            const name = dashboardElement("h3", "", result.name);
            const description = dashboardElement("p", "", result.description);

            const detail = dashboardElement(
                "div",
                "agent-flow-detail",
                result.status === "completed"
                    ? "Execution finished successfully"
                    : result.status === "running"
                        ? "Agent is currently processing"
                        : result.status === "failed"
                            ? "Execution encountered an error"
                            : result.status === "skipped"
                                ? "This stage was skipped"
                                : "Waiting for execution"
            );

            card.append(cardTop, name, description, detail);

            if (result.status === "failed" && result.error) {
                card.appendChild(
                    dashboardElement("p", "agent-inline-error", result.error)
                );
            }

            flowContainer.appendChild(card);

            if (index < results.length - 1) {
                flowContainer.appendChild(
                    dashboardElement("div", "agent-flow-connector", "↓")
                );
            }
        });

        const redFlagResult = results.find(
            result => result.endpoint === "red-flags"
        );

        if (redFlagResult?.payload?.summary) {
            const riskHeading = dashboardElement("div", "agent-risk-heading");
            riskHeading.append(
                dashboardElement("h3", "", "Risk Analysis Overview"),
                dashboardElement("span", "", "RED FLAG AGENT")
            );

            const riskMetrics = dashboardElement("div", "agent-risk-metrics");

            [
                ["Total findings", totalFindings ?? 0, "risk-total"],
                ["Critical", critical, "risk-critical"],
                ["High", high, "risk-high"],
                ["Medium", medium, "risk-medium"],
                ["Low", low, "risk-low"]
            ].forEach(([label, value, className]) => {
                const metric = dashboardElement(
                    "div",
                    "agent-risk-metric " + className
                );
                metric.append(
                    dashboardElement("span", "", label),
                    dashboardElement("strong", "", String(value))
                );
                riskMetrics.appendChild(metric);
            });

            riskPanel.append(riskHeading, riskMetrics);
        }

        const errors = results.filter(result => result.error);

        if (errors.length > 0) {
            errorPanel.appendChild(
                dashboardElement("h3", "", "Execution issues")
            );

            errors.forEach(result => {
                errorPanel.appendChild(
                    dashboardElement(
                        "p",
                        "",
                        result.name + ": " + result.error
                    )
                );
            });
        }

        refreshButton.disabled = false;
        refreshButton.innerHTML = "↻ <span>Refresh workflow</span>";
    }

    documentSelect.addEventListener("change", refreshWorkflow);
    refreshButton.addEventListener("click", refreshWorkflow);

    await refreshWorkflow();
}

async function renderReportsView() {
    const container = dashboardGetViewContainer();

    const { panel, content } = dashboardCreatePanel(
        "Reports & Analysis",
        "Analysis availability for each uploaded document."
    );

    container.appendChild(panel);

    try {
        const documents = await dashboardFetchDocuments();

        const rows = [];

        for (const doc of documents) {
            const financialStatus = await getAgentDocumentStatus(
                doc.document_id,
                "financials"
            );

            const redFlagStatus = await getAgentDocumentStatus(
                doc.document_id,
                "red-flags"
            );

            const openButton = dashboardCreateActionButton("View analysis", () => {
                dashboardShowView("Overview");

                setTimeout(() => {
                    const financialSelect = byId("financialDocSelect");
                    const redFlagSelect = byId("rfaDocSelect");

                    if (financialSelect) {
                        financialSelect.value = doc.document_id;
                        loadFinancialAnalysis(doc.document_id);
                    }

                    if (redFlagSelect) {
                        redFlagSelect.value = doc.document_id;
                    }

                    byId("financialPanel")?.scrollIntoView({
                        behavior: "smooth",
                        block: "start"
                    });
                }, 300);
            });

            rows.push([
                doc.filename || "Untitled",
                dashboardCreateStatusBadge(doc.status),
                dashboardCreateStatusBadge(financialStatus),
                dashboardCreateStatusBadge(redFlagStatus),
                openButton
            ]);
        }

        content.appendChild(
            dashboardCreateTable(
                ["Document", "Indexing", "Financial Analysis", "Red Flag Analysis", "Action"],
                rows
            )
        );

        if (!documents.length) {
            dashboardRenderEmpty(content, "Upload a document to generate analysis.");
        }

    } catch (error) {
        dashboardRenderEmpty(content, error.message);
    }
}

function renderSettingsView() {
    const container = dashboardGetViewContainer();

    const { panel, content } = dashboardCreatePanel(
        "Settings",
        "Basic dashboard preferences."
    );

    container.appendChild(panel);

    const themeRow = dashboardElement("div", "dashboard-setting-row");
    const themeDetails = document.createElement("div");

    themeDetails.append(
        dashboardElement("strong", "", "Appearance"),
        dashboardElement("p", "", "Switch between light and dark theme.")
    );

    const themeButton = dashboardCreateActionButton(
        document.body.classList.contains("dark") ? "Switch to Light" : "Switch to Dark",
        () => {
            byId("themeToggle")?.click();
            renderSettingsView();
        }
    );

    themeRow.append(themeDetails, themeButton);
    content.appendChild(themeRow);

    const accountRow = dashboardElement("div", "dashboard-setting-row");
    const accountDetails = document.createElement("div");

    accountDetails.append(
        dashboardElement("strong", "", "Session"),
        dashboardElement("p", "", "Your dashboard uses authenticated access.")
    );

    const logout = dashboardCreateActionButton("Log out", () => {
        byId("logoutButton")?.click();
    });

    accountRow.append(accountDetails, logout);
    content.appendChild(accountRow);
}

function renderHelpView() {
    const container = dashboardGetViewContainer();

    const { panel, content } = dashboardCreatePanel(
        "Help & Support",
        "How to use the FinSight AI workspace."
    );

    container.appendChild(panel);

    const helpItems = [
        [
            "1. Upload a document",
            "Use the Overview upload panel to upload a PDF, DOCX or TXT document within the configured size limit."
        ],
        [
            "2. Document processing",
            "The Document Agent extracts text, creates chunks and indexes the uploaded document."
        ],
        [
            "3. Financial Extraction",
            "After indexing, the Financial Extraction Agent attempts to identify financial metrics, ratios and revenue trends."
        ],
        [
            "4. Red Flag Analysis",
            "The Red Flag Agent checks extracted document text for configured financial and audit risk patterns."
        ],
        [
            "5. View analysis",
            "Use Reports to check the saved analysis status for each document. Use Overview to inspect the detailed results."
        ],
        [
            "Important limitation",
            "The Comparison Agent is available from the Financial Comparison card. Research and Report agents are planned capabilities."
        ]
    ];

    helpItems.forEach(([title, description]) => {
        const item = dashboardElement("div", "dashboard-help-item");

        item.append(
            dashboardElement("strong", "", title),
            dashboardElement("p", "", description)
        );

        content.appendChild(item);
    });
}

// =============================================================================
// SIDEBAR EVENT BINDINGS
// =============================================================================

function initializeDashboardNavigation() {
    const links = document.querySelectorAll(".nav-link");

    links.forEach(link => {
        const label = link.querySelector("span")?.textContent.trim() || link.textContent.trim();

        if (label === "Research") {
            // Preserve the existing research.html navigation.
            return;
        }

        const supportedViews = [
            "Overview",
            "Documents",
            "AI Agents",
            "Reports",
            "Settings",
            "Help & Support"
        ];

        if (!supportedViews.includes(label)) return;

        link.addEventListener("click", event => {
            event.preventDefault();
            dashboardShowView(label);
        });
    });

    // Remove the promotional panel and its non-functional CTA.
    document.querySelector(".upgrade-card")?.remove();

    // Remove fake dashboard profile labels if present.
    const profileRole = document.querySelector(".profile small");

    if (profileRole && /research analyst|user/i.test(profileRole.textContent)) {
        profileRole.textContent = "Authenticated user";
    }

    refreshDynamicOverview();
}

initializeDashboardNavigation();


// Refresh dynamic dashboard data whenever the existing document loader runs.
const originalLoadDocuments = loadDocuments;

loadDocuments = async function (...args) {
    const result = await originalLoadDocuments.apply(this, args);

    if (typeof refreshDynamicOverview === "function") {
        await refreshDynamicOverview();
    }

    return result;
};




