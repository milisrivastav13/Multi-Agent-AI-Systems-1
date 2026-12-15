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

const API = "http://127.0.0.1:8001";

const DOC_AGENT_MAX_SIZE = 100 * 1024 * 1024;
const MAX_UPLOAD_SIZE = 100 * 1024 * 1024;

let isUploading = false;
let pollTimer = null;
let rfaCurrentFindings = [];
let rfaCurrentFilteredMentions = [];

// Last successful comparison, reused by the comprehensive report.
let latestComparisonContext = null;

function rfaRenderFilteredMentions() {
    const list = document.getElementById("rfaFlagList");
    if (!list) return;

    const oldPanel = document.getElementById("rfaFilteredPanel");

    if (!Array.isArray(rfaCurrentFilteredMentions) ||
        rfaCurrentFilteredMentions.length === 0) {
        if (oldPanel) oldPanel.remove();
        return;
    }

    const panel = document.createElement("section");
    panel.id = "rfaFilteredPanel";
    panel.className = "rfa-filtered-panel";

    const heading = document.createElement("details");
    heading.className = "rfa-filtered-details";
    heading.open = true;

    const summary = document.createElement("summary");
    summary.textContent =
        "Filtered Findings (" + rfaCurrentFilteredMentions.length + ") — View excluded mentions and reasons";

    heading.appendChild(summary);

    rfaCurrentFilteredMentions.forEach((finding, index) => {
        if (!finding || typeof finding !== "object") return;

        const item = document.createElement("details");
        item.className = "rfa-filtered-card";

        const itemTitle = document.createElement("summary");
        itemTitle.textContent =
            finding.title ||
            finding.original_category ||
            finding.category ||
            ("Filtered mention " + (index + 1));

        const body = document.createElement("div");
        body.className = "rfa-filtered-card-body";

        const addField = (label, value) => {
            if (value === undefined || value === null || String(value).trim() === "") return;

            const row = document.createElement("p");
            row.className = "rfa-filtered-field";

            const strong = document.createElement("strong");
            strong.textContent = label + ": ";

            const content = document.createElement("span");
            content.textContent = String(value);

            row.append(strong, content);
            body.appendChild(row);
        };

        addField(
            "Why filtered",
            finding.filter_reason ||
            finding.reason ||
            finding.filtering_reason ||
            finding.explanation ||
            "This mention was excluded from significant findings by the relevance filter."
        );

        addField(
            "Original category",
            finding.original_category || finding.category
        );

        addField(
            "Original severity",
            finding.original_severity || finding.severity
        );

        addField(
            "Page",
            finding.page_number || finding.page
        );

        addField(
            "Original extracted data",
            finding.evidence ||
            finding.original_text ||
            finding.matched_text ||
            finding.text ||
            finding.description ||
            finding.context
        );

        item.append(itemTitle, body);
        heading.appendChild(item);
    });

    panel.appendChild(heading);

    if (oldPanel) {
        oldPanel.replaceWith(panel);
    } else {
        list.insertAdjacentElement("afterend", panel);
    }
}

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
    const updateThemeToggle = () => {
        const isDark = document.body.classList.contains("dark");
        const icon = themeToggle.querySelector(".theme-icon");
        if (icon) icon.textContent = isDark ? "\u2600" : "\u263e";
        themeToggle.setAttribute("aria-label", isDark ? "Switch to light mode" : "Switch to dark mode");
        themeToggle.setAttribute("title", isDark ? "Switch to light mode" : "Switch to dark mode");
    };

    if (localStorage.getItem("finsight-theme") === "dark") {
        document.body.classList.add("dark");
    }
    updateThemeToggle();

    themeToggle.addEventListener("click", function () {
        document.body.classList.toggle("dark");
        const isDark = document.body.classList.contains("dark");
        localStorage.setItem("finsight-theme", isDark ? "dark" : "light");
        updateThemeToggle();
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

    rfaCurrentFilteredMentions = Array.isArray(data.filtered_mentions)
        ? data.filtered_mentions
        : [];

    rfaRenderFilteredMentions();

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

            rfaCurrentFilteredMentions = [];

            rfaRenderFilteredMentions();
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
    { key: "current_assets", label: "Current Assets" },
    { key: "liabilities", label: "Total Liabilities" },
    { key: "current_liabilities", label: "Current Liabilities" },
    { key: "shareholders_equity", label: "Shareholders' Equity" },
    { key: "total_debt", label: "Total Debt" },
    { key: "operating_income", label: "Operating Income" },
    { key: "depreciation_amortization", label: "Depreciation & Amortization" },
    { key: "ebitda", label: "EBITDA / EBITDA Proxy" }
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

    let found = 0;
    FINANCIAL_METRICS.forEach(metric => {
        const raw = result ? result[metric.key] : null;
        const entries = (Array.isArray(raw) ? raw : raw == null ? [] : [raw])
            .filter(item => item && typeof item === "object"
                ? item.value !== null && item.value !== undefined && item.value !== ""
                : item !== null && item !== undefined && item !== "");
        if (!entries.length) return; // Do not waste dashboard space on empty cards.
        found += 1;

        const card = financialElement("article", "financial-metric-card has-data");
        card.appendChild(financialElement("span", "metric-label", metric.label));
        const values = financialElement("div", "financial-metric-values");
        entries.slice(0, 3).forEach(item => {
            const row = financialElement("div", "financial-metric-value-row");
            row.appendChild(financialElement("strong", "metric-value", financialFormatMetric(item)));
            const period = financialGetMetricPeriod(item);
            if (period) row.appendChild(financialElement("small", "metric-period", period));
            values.appendChild(row);
        });
        card.appendChild(values);
        grid.appendChild(card);
    });

    const count = byId("financialCoverageCount");
    const note = byId("financialCoverageNote");
    if (count) count.textContent = found + " / " + FINANCIAL_METRICS.length;
    if (note) note.textContent = found
        ? "Showing " + found + " metrics with extracted values. Unverified fields are omitted, not estimated."
        : "No financial values passed the extraction checks. Review the source evidence and extraction notes below.";
    if (!found) grid.appendChild(financialElement("p", "financial-no-data", "No verified financial metrics are available for this document yet."));
}


function financialRenderCitations(result) {
    const container = byId("financialCitations");
    if (!container) return;

    container.replaceChildren();
    const citations = [];

    FINANCIAL_METRICS.forEach(metric => {
        const raw = result ? result[metric.key] : null;
        const entries = Array.isArray(raw) ? raw : [];
        entries.forEach(item => {
            if (!item || typeof item !== "object") return;
            const citation = item.citation || {};
            const evidence = citation.text || item.raw_text || "";
            if (!evidence && item.page_number == null) return;
            citations.push({
                label: metric.label,
                period: item.fiscal_period || "Period not identified",
                page: citation.page_number || item.page_number || null,
                evidence
            });
        });
    });

    if (!citations.length) {
        container.appendChild(
            financialElement(
                "p",
                "financial-citation-empty",
                "No page-level source citations were returned for this document."
            )
        );
        return;
    }

    citations.forEach(item => {
        const card = financialElement("article", "financial-citation-item");
        card.appendChild(
            financialElement("strong", "", item.label + " · " + item.period)
        );
        card.appendChild(
            financialElement(
                "small",
                "",
                item.page ? "Source page " + item.page : "Source page not identified"
            )
        );
        if (item.evidence) {
            card.appendChild(financialElement("p", "", item.evidence));
        }
        container.appendChild(card);
    });
}

async function financialDownload(format, requestedDocumentId) {
    const select = byId("financialDocSelect");
    const documentId = requestedDocumentId || (select ? select.value : "");

    if (!documentId) {
        financialSetStatus("Select a document before downloading its analysis.", "error");
        return;
    }

    const button = byId(
        format === "pdf" ? "financialDownloadPdfBtn" : "financialDownloadJsonBtn"
    );
    if (button) {
        button.disabled = true;
        button.textContent = "Preparing...";
    }

    try {
        const response = await fetch(
            API + "/api/documents/" +
            encodeURIComponent(documentId) +
            "/financials/download?format=" + encodeURIComponent(format),
            {
                method: "GET",
                headers: {
                    ...authHeaders(),
                    Accept: format === "pdf" ? "application/pdf" : "application/json"
                }
            }
        );

        if (!response.ok) {
            const payload = await response.json().catch(() => ({}));
            throw new Error(
                payload.detail || payload.message || "Download could not be prepared."
            );
        }

        const blob = await response.blob();
        const disposition = response.headers.get("Content-Disposition") || "";
        const match = disposition.match(/filename="?([^";]+)"?/i);
        const filename = match ? match[1] : "financial-analysis." + format;
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = filename;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        URL.revokeObjectURL(url);

        financialSetStatus("Your " + format.toUpperCase() + " report is ready.", "success");
    } catch (error) {
        financialSetStatus(error.message, "error");
    } finally {
        if (button) {
            button.disabled = false;
            button.textContent = format === "pdf" ? "Download PDF" : "Download JSON";
        }
    }
}


async function reportDownload(format, requestedDocumentId, button, comparisonContext = null) {
    if (!requestedDocumentId) {
        alert("Select a document before downloading the report.");
        return;
    }

    const originalText = button ? button.textContent : "";

    if (button) {
        button.disabled = true;
        button.textContent = "Preparing...";
    }

    try {
        const query = new URLSearchParams({ format: format });
        const comparisonIds = comparisonContext && Array.isArray(comparisonContext.documentIds)
            ? comparisonContext.documentIds.map(String)
            : [];

        // Attach a comparison only when it includes this report document.
        if (comparisonIds.length >= 2 && comparisonIds.includes(String(requestedDocumentId))) {
            comparisonIds.forEach(id => query.append("comparison_document_ids", id));
            query.set("comparison_mode", comparisonContext.comparisonMode === "year" ? "year" : "company");
        }

        const response = await fetch(
            API + "/api/documents/" +
            encodeURIComponent(requestedDocumentId) +
            "/report/download?" + query.toString(),
            {
                method: "GET",
                headers: {
                    ...authHeaders(),
                    Accept: format === "pdf"
                        ? "application/pdf"
                        : "application/json"
                }
            }
        );

        if (!response.ok) {
            const payload = await response.json().catch(() => ({}));

            throw new Error(
                payload.detail ||
                payload.message ||
                "Comprehensive report download failed."
            );
        }

        const blob = await response.blob();

        if (blob.type.includes("application/json")) {
            const text = await blob.text();
            let payload = {};

            try {
                payload = JSON.parse(text);
            } catch (_) {}

            throw new Error(
                payload.detail ||
                payload.message ||
                "The server returned an error instead of a report."
            );
        }

        const disposition =
            response.headers.get("Content-Disposition") || "";

        const match = disposition.match(/filename="?([^";]+)"?/i);

        const filename = match
            ? match[1]
            : "finsight-comprehensive-report." + format;

        const url = URL.createObjectURL(blob);
        const anchor = document.createElement("a");

        anchor.href = url;
        anchor.download = filename;

        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();

        setTimeout(() => URL.revokeObjectURL(url), 1500);

    } catch (error) {
        console.error("Comprehensive report download error:", error);
        alert(error.message || "Unable to download the comprehensive report.");

    } finally {
        if (button) {
            button.disabled = false;
            button.textContent = originalText || "Full Report PDF ↓";
        }
    }
}

function financialBindExportButtons() {
    // Exports now live in the Reports workspace, beside each document.
}


function financialRenderRatios(result) {
    const grid = byId("financialRatioGrid");
    if (!grid) return;
    grid.replaceChildren();
    const ratios = result && result.ratios ? result.ratios : {};
    let found = 0;
    FINANCIAL_RATIOS.forEach(ratio => {
        const value = ratios[ratio.key];
        if (value === null || value === undefined || value === "" || !Number.isFinite(Number(value))) return;
        found += 1;
        const card = financialElement("div", "financial-ratio-card");
        card.appendChild(financialElement("span", "ratio-label", ratio.label));
        const displayValue = ratio.key === "profit_margin"
            ? financialFormatNumber(Number(value) * 100) + "%"
            : financialFormatNumber(value) + "x";
        card.appendChild(financialElement("strong", "ratio-value", displayValue));
        grid.appendChild(card);
    });
    if (!found) grid.appendChild(financialElement("p", "financial-no-data", "Ratios will appear when the required source values are available."));
}


function financialRenderTrend(result) {
    const container = byId("financialTrend");
    if (!container) return;
    container.replaceChildren();
    const trend = result ? result.revenue_trend : null;
    if (!trend || !Array.isArray(trend.periods) || !Array.isArray(trend.values)) {
        container.appendChild(financialElement("p", "financial-no-data", "A revenue chart will appear when at least two fiscal-year revenue values are verified."));
        return;
    }
    const rows = trend.periods.map((period, i) => ({ period: String(period), value: Number(trend.values[i]) }))
        .filter(row => Number.isFinite(row.value));
    if (rows.length < 2) {
        container.appendChild(financialElement("p", "financial-no-data", "A revenue chart will appear when at least two fiscal-year revenue values are verified."));
        return;
    }
    const width = 520, height = 190, pad = 34;
    const min = Math.min(...rows.map(r => r.value));
    const max = Math.max(...rows.map(r => r.value));
    const span = (max - min) || Math.max(1, Math.abs(max) * 0.08);
    const points = rows.map((r, i) => ({
        x: pad + (i * (width - 2 * pad) / Math.max(1, rows.length - 1)),
        y: height - pad - ((r.value - min) / span) * (height - 2 * pad),
        ...r
    }));
    const svgNS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Revenue by fiscal year");
    const line = document.createElementNS(svgNS, "polyline");
    line.setAttribute("points", points.map(p => `${p.x},${p.y}`).join(" "));
    line.setAttribute("fill", "none");
    line.setAttribute("stroke", "#168653");
    line.setAttribute("stroke-width", "3");
    line.setAttribute("stroke-linecap", "round");
    line.setAttribute("stroke-linejoin", "round");
    svg.appendChild(line);
    points.forEach(point => {
        const circle = document.createElementNS(svgNS, "circle");
        circle.setAttribute("cx", point.x); circle.setAttribute("cy", point.y);
        circle.setAttribute("r", "4.5"); circle.setAttribute("fill", "#168653");
        const title = document.createElementNS(svgNS, "title");
        title.textContent = `${point.period}: ${financialFormatNumber(point.value)}`;
        circle.appendChild(title); svg.appendChild(circle);
        const label = document.createElementNS(svgNS, "text");
        label.setAttribute("x", point.x); label.setAttribute("y", height - 8);
        label.setAttribute("text-anchor", "middle"); label.setAttribute("class", "financial-chart-label");
        label.textContent = point.period; svg.appendChild(label);
    });
    container.appendChild(svg);
    const summary = trend.percentage_change == null ? "" : `Overall change: ${financialFormatNumber(trend.percentage_change)}%`;
    if (summary) container.appendChild(financialElement("p", "financial-trend-summary", summary));
}

function financialRenderBalanceChart(result) {
    const container = byId("financialBalanceChart");
    if (!container) return;
    container.replaceChildren();
    const fields = [
        ["total_assets", "Assets"],
        ["liabilities", "Liabilities"],
        ["shareholders_equity", "Equity"]
    ];
    const metricLists = fields.map(([key]) => Array.isArray(result?.[key]) ? result[key] : []);
    const periods = metricLists.map(items => new Set(items.filter(Boolean).map(item => item.fiscal_period).filter(Boolean)));
    const commonPeriod = periods.length && periods.every(set => set.size)
        ? [...periods[0]].find(period => periods.every(set => set.has(period)))
        : null;
    const values = fields.map(([key, label], index) => {
        const entries = metricLists[index];
        const item = entries.find(x => x && Number.isFinite(Number(x.value)) && commonPeriod && x.fiscal_period === commonPeriod);
        return item ? { label, value: Number(item.value), unit: item.unit || "", period: commonPeriod } : null;
    }).filter(Boolean);
    if (values.length < 2) {
        container.appendChild(financialElement("p", "financial-no-data", "Balance-sheet comparison appears when assets, liabilities and equity share a verified fiscal period."));
        return;
    }
    container.appendChild(financialElement("p", "financial-trend-summary", "Comparable period: " + commonPeriod));
    const max = Math.max(...values.map(x => Math.abs(x.value))) || 1;
    values.forEach(item => {
        const row = financialElement("div", "financial-balance-row");
        const top = financialElement("div", "financial-balance-top");
        top.append(financialElement("span", "", item.label), financialElement("strong", "", financialFormatNumber(item.value) + (item.unit ? " " + item.unit : "")));
        const track = financialElement("div", "financial-balance-track");
        const bar = financialElement("span", "financial-balance-fill");
        bar.style.width = Math.max(2, Math.abs(item.value) / max * 100) + "%";
        track.appendChild(bar); row.append(top, track); container.appendChild(row);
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
        byId("financialDownloadJsonBtn")?.setAttribute("disabled", "disabled");
        byId("financialDownloadPdfBtn")?.setAttribute("disabled", "disabled");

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
        byId("financialDownloadJsonBtn")?.setAttribute("disabled", "disabled");
        byId("financialDownloadPdfBtn")?.setAttribute("disabled", "disabled");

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
    financialRenderBalanceChart(result);
    financialRenderErrors(result);
    financialRenderCitations(result);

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
            const jsonButton = byId("financialDownloadJsonBtn");
            const pdfButton = byId("financialDownloadPdfBtn");
            if (jsonButton) jsonButton.disabled = true;
            if (pdfButton) pdfButton.disabled = true;
            loadFinancialAnalysis(select.value);
        });

        select.dataset.financialBound = "true";
    }

    financialBindExportButtons();

    const jsonButton = byId("financialDownloadJsonBtn");
    const pdfButton = byId("financialDownloadPdfBtn");
    if (jsonButton) jsonButton.disabled = true;
    if (pdfButton) pdfButton.disabled = true;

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
        implemented: false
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




async function renderComparisonView() {
    const container = dashboardGetViewContainer();

    const { panel, content } = dashboardCreatePanel(
        "Financial Comparison Studio",
        "Explore company benchmarks and year-wise financial performance using uploaded reports."
    );

    container.appendChild(panel);

    let comparisonMode = "company";
    const selectedDocuments = new Set();
    let loadedDocuments = [];

    const hero = dashboardElement("section", "comparison-hero");
    const heroIcon = dashboardElement("div", "comparison-hero-icon");
    heroIcon.setAttribute("aria-hidden", "true");
    heroIcon.innerHTML = `
        <svg viewBox="0 0 48 48" role="img" aria-label="Financial technology">
            <path d="M9 13h10l5 6h10" fill="none" stroke="currentColor"
                stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
            <path d="M9 35h10l5-6h10" fill="none" stroke="currentColor"
                stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
            <path d="M24 19v10M34 19v10" fill="none" stroke="#45D6B0"
                stroke-width="2.4" stroke-linecap="round"/>
            <circle cx="9" cy="13" r="3" fill="#45D6B0"/>
            <circle cx="9" cy="35" r="3" fill="#45D6B0"/>
            <circle cx="34" cy="19" r="3" fill="#45D6B0"/>
            <circle cx="34" cy="29" r="3" fill="#45D6B0"/>
            <path d="M17 24h14" stroke="currentColor" stroke-width="2.4"
                stroke-linecap="round"/>
            <circle cx="24" cy="24" r="4" fill="#45D6B0"/>
        </svg>
    `;
    const heroText = dashboardElement("div", "comparison-hero-text");

    heroText.append(
        dashboardElement("h2", "", "Turn financial reports into meaningful insights"),
        dashboardElement(
            "p",
            "",
            "Choose how you want to compare your financial documents."
        )
    );

    hero.append(heroIcon, heroText);

    const modeHeading = dashboardElement(
        "h3",
        "comparison-section-heading",
        "Choose comparison type"
    );

    const modeGrid = dashboardElement("div", "comparison-mode-grid");

    function createModeCard(mode, icon, title, description, tag) {
        const card = dashboardElement(
            "button",
            "comparison-mode-card"
        );

        card.type = "button";
        card.dataset.mode = mode;

        const iconBox = dashboardElement(
            "span",
            "comparison-mode-icon",
            icon
        );

        const tagBox = dashboardElement(
            "span",
            "comparison-mode-tag",
            tag
        );

        const titleNode = dashboardElement("strong", "", title);
        const descriptionNode = dashboardElement("span", "", description);
        const arrow = dashboardElement("span", "comparison-mode-arrow", "→");

        card.append(iconBox, tagBox, titleNode, descriptionNode, arrow);

        card.addEventListener("click", () => {
            comparisonMode = mode;
            latestComparisonContext = null;
            selectedDocuments.clear();
            updateModeUI();
            updateSelectionUI();
            dashboardRenderEmpty(
                resultArea,
                "Choose your documents and start the comparison."
            );
        });

        return card;
    }

    const companyModeCard = createModeCard(
        "company",
        "▦",
        "Company Benchmarking",
        "Compare different companies using their financial reports, revenue, profitability and assets.",
        "CROSS-COMPANY"
    );

    const yearModeCard = createModeCard(
        "year",
        "◷",
        "Year-wise Analysis",
        "Compare annual reports of the same company across different financial years.",
        "YEAR-ON-YEAR"
    );

    modeGrid.append(companyModeCard, yearModeCard);

    const modeHint = dashboardElement(
        "div",
        "comparison-mode-hint"
    );

    const modeHintIcon = dashboardElement("span", "", "ⓘ");
    const modeHintText = dashboardElement(
        "span",
        "",
        "Select reports from different companies for benchmarking."
    );

    modeHint.append(modeHintIcon, modeHintText);

    const selectionSection = dashboardElement(
        "section",
        "comparison-selection-section"
    );

    const selectionHeader = dashboardElement(
        "div",
        "comparison-selection-header"
    );

    const selectionTitle = dashboardElement(
        "h3",
        "comparison-section-heading",
        "Select financial reports"
    );

    const selectionCount = dashboardElement(
        "span",
        "comparison-selection-count",
        "0 selected"
    );

    selectionHeader.append(selectionTitle, selectionCount);

    const selectionDescription = dashboardElement(
        "p",
        "comparison-selection-description",
        "Choose at least two reports. Each card shows the available document and extraction information."
    );

    const cardsGrid = dashboardElement(
        "div",
        "comparison-document-grid"
    );

    const controls = dashboardElement(
        "div",
        "comparison-controls"
    );

    const runButton = dashboardCreateActionButton(
        "Run financial comparison",
        async () => {
            const ids = Array.from(selectedDocuments);

            if (ids.length < 2) {
                dashboardRenderEmpty(
                    resultArea,
                    "Select at least two financial reports."
                );
                return;
            }

            runButton.disabled = true;
            runButton.textContent = "Analysing reports...";

            dashboardRenderEmpty(
                resultArea,
                "Cross-referencing extracted financial information..."
            );

            try {
                const response = await fetch(
                    API + "/api/documents/compare",
                    {
                        method: "POST",
                        headers: {
                            ...authHeaders(),
                            "Content-Type": "application/json"
                        },
                        body: JSON.stringify({
                            document_ids: ids,
                            comparison_mode: comparisonMode
                        })
                    }
                );

                const payload = await response.json().catch(() => ({}));

                if (!response.ok) {
                    throw new Error(
                        typeof payload.detail === "string"
                            ? payload.detail
                            : "Comparison failed (" + response.status + ")."
                    );
                }

                latestComparisonContext = {
                    documentIds: ids.slice(),
                    comparisonMode: comparisonMode
                };
                renderComparisonResults(resultArea, payload, ids);

            } catch (error) {
                console.error("Comparison Agent:", error);

                dashboardRenderEmpty(
                    resultArea,
                    error.message || "Unable to complete the comparison."
                );

            } finally {
                runButton.disabled = selectedDocuments.size < 2;
                runButton.textContent = "Run financial comparison";
            }
        }
    );

    runButton.disabled = true;
    controls.appendChild(runButton);

    selectionSection.append(
        selectionHeader,
        selectionDescription,
        cardsGrid,
        controls
    );

    const resultArea = dashboardElement(
        "div",
        "comparison-results"
    );

    const integrityNote = dashboardElement(
        "div",
        "comparison-integrity-note"
    );

    integrityNote.append(
        dashboardElement("span", "", "✓"),
        dashboardElement(
            "span",
            "",
            "Evidence-first comparison · Missing values remain unavailable · Currency conversions are never guessed."
        )
    );

    content.append(
        hero,
        modeHeading,
        modeGrid,
        modeHint,
        selectionSection,
        integrityNote,
        resultArea
    );

    function updateModeUI() {
        companyModeCard.classList.toggle(
            "is-active",
            comparisonMode === "company"
        );

        yearModeCard.classList.toggle(
            "is-active",
            comparisonMode === "year"
        );

        modeHintText.textContent = comparisonMode === "company"
            ? "Select reports belonging to different companies. The agent will compare their available financial metrics."
            : "Select reports belonging to the same company and covering at least two distinct financial years.";

        selectionDescription.textContent = comparisonMode === "company"
            ? "Choose reports from different companies for side-by-side benchmarking."
            : "Choose multiple annual reports from the same company. The reporting years will be verified from extracted data.";
    }

    function updateSelectionUI() {
        const count = selectedDocuments.size;

        selectionCount.textContent =
            count + (count === 1 ? " report selected" : " reports selected");

        runButton.disabled = count < 2;

        cardsGrid.querySelectorAll(".comparison-document-card").forEach(card => {
            const isSelected = selectedDocuments.has(card.dataset.documentId);

            card.classList.toggle("is-selected", isSelected);
            card.setAttribute("aria-pressed", String(isSelected));

            const indicator = card.querySelector(
                ".comparison-selection-indicator"
            );

            if (indicator) {
                indicator.textContent = isSelected ? "✓ Selected" : "+ Select";
            }
        });
    }

    function createDocumentCard(doc) {
        const id = doc.document_id || doc.id;

        if (!id) return null;

        const filename = doc.filename || "Untitled financial report";
        const rawCompany = doc.company_name || doc.company;
        const company = rawCompany && String(rawCompany).trim()
            ? String(rawCompany).trim()
            : "";

        const status = String(
            doc.extraction_status ||
            doc.financial_extraction_status ||
            doc.extraction_status_label ||
            doc.status ||
            "Status not provided"
        );

        const statusClass = status.toLowerCase().replace(
            /[^a-z0-9_-]/g,
            "-"
        );

        const card = dashboardElement(
            "button",
            "comparison-document-card"
        );

        card.type = "button";
        card.dataset.documentId = String(id);
        card.setAttribute("aria-pressed", "false");

        const top = dashboardElement("div", "comparison-card-top");

        const fileIcon = dashboardElement(
            "span",
            "comparison-file-icon",
            "PDF"
        );

        const indicator = dashboardElement(
            "span",
            "comparison-selection-indicator",
            "+ Select"
        );

        top.append(fileIcon, indicator);

        const companyNode = company
            ? dashboardElement("span", "comparison-card-company", company)
            : null;

        const filenameNode = dashboardElement(
            "span",
            "comparison-card-filename",
            filename
        );

        const statusRow = dashboardElement(
            "div",
            "comparison-card-status-row"
        );

        const statusLabel = dashboardElement(
            "span",
            "comparison-card-status-label",
            "Extraction"
        );

        const statusBadge = dashboardElement(
            "span",
            "comparison-card-status comparison-status-" + statusClass,
            status
        );

        statusRow.append(statusLabel, statusBadge);

        const period = doc.fiscal_period || doc.financial_year ||
            doc.reporting_period || doc.year;

        const periodNode = dashboardElement(
            "span",
            "comparison-card-period",
            period
                ? "Reporting period: " + period
                : "Reporting period will be verified from extracted data"
        );

        card.append(top, filenameNode, periodNode, statusRow);
        if (companyNode) {
            card.insertBefore(companyNode, filenameNode);
        }

        card.addEventListener("click", () => {
            const key = String(id);

            if (selectedDocuments.has(key)) {
                selectedDocuments.delete(key);
            } else {
                selectedDocuments.add(key);
            }

            updateSelectionUI();
        });

        return card;
    }

    updateModeUI();

    try {
        dashboardRenderEmpty(
            resultArea,
            "Loading your uploaded financial reports..."
        );

        const docs = await dashboardFetchDocuments();

        loadedDocuments = Array.isArray(docs) ? docs : [];

        // Remove duplicate document records, including records with different IDs.
        const seenDocumentIds = new Set();
        const seenDocumentMetadata = new Set();

        loadedDocuments = loadedDocuments.filter(doc => {
            if (!doc || typeof doc !== "object") return false;

            const id = String(doc.document_id || doc.id || "").trim();
            const filename = String(doc.filename || "")
                .trim().toLowerCase().replace(/\s+/g, " ");
            const company = String(doc.company_name || doc.company || "")
                .trim().toLowerCase().replace(/\s+/g, " ");
            const period = String(
                doc.fiscal_period || doc.financial_year ||
                doc.reporting_period || doc.year || ""
            ).trim().toLowerCase();

            const metadataKey = [filename, company, period].join("|");

            if (id && seenDocumentIds.has(id)) return false;
            if (filename && seenDocumentMetadata.has(metadataKey)) return false;

            if (id) seenDocumentIds.add(id);
            if (filename) seenDocumentMetadata.add(metadataKey);

            return true;
        });
        cardsGrid.replaceChildren();

        if (!loadedDocuments.length) {
            cardsGrid.appendChild(
                dashboardElement(
                    "div",
                    "comparison-no-documents",
                    "No uploaded reports found. Upload financial statements to get started."
                )
            );

            dashboardRenderEmpty(
                resultArea,
                "Your comparison workspace is ready. Upload reports to begin."
            );

            return;
        }

        loadedDocuments.forEach(doc => {
            const card = createDocumentCard(doc);
            if (card) cardsGrid.appendChild(card);
        });

        if (!cardsGrid.children.length) {
            dashboardRenderEmpty(
                resultArea,
                "The document service did not return valid document IDs."
            );
            return;
        }

        dashboardRenderEmpty(
            resultArea,
            "Select a comparison type and at least two reports to begin."
        );

        updateSelectionUI();

    } catch (error) {
        console.error("Comparison documents loading:", error);

        dashboardRenderEmpty(
            resultArea,
            error.message || "Unable to load financial reports."
        );
    }
}


function renderComparisonResults(target, payload, documentIds = []) {
    target.replaceChildren();

    const mode = payload.comparison_mode || "company";
    const modeLabel = mode === "year"
        ? "Year-wise Analysis"
        : "Company Benchmarking";

    const header = dashboardElement(
        "section",
        "comparison-results-hero"
    );

    header.append(
        dashboardElement("span", "comparison-results-kicker", "ANALYSIS COMPLETE"),
        dashboardElement("h2", "", modeLabel),
        dashboardElement(
            "p",
            "",
            mode === "year"
                ? "Financial performance across the selected reporting periods."
                : "Side-by-side financial performance across the selected companies."
        )
    );

    const companies = Array.isArray(payload.companies)
        ? payload.companies
        : [];

    const summary = dashboardElement(
        "div",
        "comparison-summary-grid"
    );

    const rawMetricList = Array.isArray(payload.comparisons)
        ? payload.comparisons
        : [];

    const seenMetricNames = new Set();

    const metricList = rawMetricList
        .filter(metric => {
            const name = String(metric?.metric_name || "")
                .trim().toLowerCase();

            if (!name || seenMetricNames.has(name)) return false;
            seenMetricNames.add(name);
            return true;
        })
        .map(metric => {
            const seenValues = new Set();

            const values = Array.isArray(metric.values)
                ? metric.values.filter(value => {
                    if (!value || typeof value !== "object") return false;

                    const numericValue = Number(value.value);
                    const isAvailable =
                        value.available === true &&
                        value.value !== null &&
                        value.value !== undefined &&
                        Number.isFinite(numericValue);

                    if (!isAvailable) return false;

                    // Ignore document ID and page number so overlapping
                    // reports do not repeat the same company/year fact.
                    const key = JSON.stringify([
                        String(value.company_name || "").trim().toLowerCase(),
                        String(value.fiscal_period || "").trim().toLowerCase(),
                        numericValue,
                        String(value.unit || "").trim().toLowerCase()
                    ]);

                    if (seenValues.has(key)) return false;
                    seenValues.add(key);
                    return true;
                })
                : [];

            return { ...metric, values };
        })
        .filter(metric => metric.values.length > 0);


    const totalAvailable = metricList.reduce((total, metric) => {
        return total + (metric.values || []).filter(
            value => value.available && value.value !== null &&
                value.value !== undefined
        ).length;
    }, 0);

    const totalMissing = metricList.reduce((total, metric) => {
        return total + (metric.values || []).filter(
            value => !value.available || value.value === null ||
                value.value === undefined
        ).length;
    }, 0);

    function summaryCard(icon, label, value, accent) {
        const card = dashboardElement(
            "div",
            "comparison-summary-card " + accent
        );

        card.append(
            dashboardElement("span", "comparison-summary-icon", icon),
            dashboardElement("span", "comparison-summary-label", label),
            dashboardElement("strong", "comparison-summary-value", String(value))
        );

        return card;
    }

    summary.append(
        summaryCard("▦", "Reports analysed", payload.document_ids?.length || 0, "accent-teal"),
        summaryCard("◈", "Available data points", totalAvailable, "accent-green"),
        summaryCard("▤", "Financial metrics", metricList.length, "accent-green")
    );


    const downloadButton = dashboardCreateActionButton(
        "Download comparison PDF",
        async () => {
            if (!Array.isArray(documentIds) || documentIds.length < 2) {
                alert("Please run the comparison again before downloading its PDF.");
                return;
            }

            downloadButton.disabled = true;
            downloadButton.textContent = "Generating PDF...";

            try {
                const response = await fetch(API + "/api/documents/compare/pdf", {
                    method: "POST",
                    headers: {
                        ...authHeaders(),
                        "Content-Type": "application/json",
                        "Accept": "application/pdf"
                    },
                    body: JSON.stringify({
                        document_ids: documentIds,
                        comparison_mode: mode
                    })
                });

                const blob = await response.blob();

                if (!response.ok) {
                    let message = "PDF generation failed (" + response.status + ").";
                    try {
                        const errorData = JSON.parse(await blob.text());
                        if (typeof errorData.detail === "string") {
                            message = errorData.detail;
                        }
                    } catch (_) {}
                    throw new Error(message);
                }

                const objectUrl = URL.createObjectURL(
                    new Blob([blob], { type: "application/pdf" })
                );
                const link = document.createElement("a");
                link.href = objectUrl;
                link.download = mode === "year"
                    ? "finsight-year-wise-analysis.pdf"
                    : "finsight-company-benchmarking.pdf";

                document.body.appendChild(link);
                link.click();
                link.remove();
                window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
            } catch (error) {
                console.error("[Comparison Agent] PDF download failed:", error);
                alert(error.message || "Unable to download the comparison PDF.");
            } finally {
                downloadButton.disabled = false;
                downloadButton.textContent = "Download comparison PDF";
            }
        }
    );

    header.appendChild(downloadButton);

    target.append(header, summary);

    const companySection = dashboardElement(
        "section",
        "comparison-participants"
    );

    companySection.appendChild(
        dashboardElement(
            "h3",
            "comparison-section-heading",
            mode === "year" ? "Reporting periods and entities" : "Compared companies"
        )
    );

    const companyChips = dashboardElement(
        "div",
        "comparison-participant-list"
    );

    [...new Map(
        companies
            .filter(name => name && String(name).trim())
            .map(name => [String(name).trim().toLowerCase(), String(name).trim()])
    ).values()].forEach(name => {
            const chip = dashboardElement(
                "span",
                "comparison-participant-chip",
                String(name).trim()
            );
            companyChips.appendChild(chip);
        });

    if (companyChips.childElementCount) {
        companySection.appendChild(companyChips);
        target.appendChild(companySection);
    }

    const chartSection = dashboardElement(
        "section",
        "comparison-chart-section"
    );

    chartSection.appendChild(
        dashboardElement(
            "h3",
            "comparison-section-heading",
            "Financial metric overview"
        )
    );

    const chartGrid = dashboardElement(
        "div",
        "comparison-chart-grid"
    );

    const chartMetrics = metricList.filter(metric =>
        (metric.values || []).some(value =>
            value.available &&
            typeof value.value === "number" &&
            Number.isFinite(value.value)
        )
    );

    chartMetrics.forEach(metric => {
        const available = (metric.values || []).filter(value =>
            value.available &&
            typeof value.value === "number" &&
            Number.isFinite(value.value)
        );

        const card = dashboardElement(
            "article",
            "comparison-chart-card"
        );

        card.appendChild(
            dashboardElement(
                "h4",
                "comparison-chart-title",
                metric.metric_name || "Financial metric"
            )
        );

        const currencies = new Set(
            available.map(value =>
                value.normalized_unit || value.currency || value.unit || "unknown"
            )
        );

        const canCompareBars = currencies.size === 1 &&
            !currencies.has("unknown") &&
            available.length >= 2;

        if (!canCompareBars) {
            card.appendChild(
                dashboardElement(
                    "p",
                    "comparison-chart-note",
                    "Values are shown individually. A shared comparison scale is unavailable because the units or currencies do not match, or fewer than two values are available."
                )
            );
        }

        const maxValue = Math.max(
            1,
            ...available.map(value =>
                Math.abs(
                    canCompareBars && value.normalized_value !== null &&
                    value.normalized_value !== undefined
                        ? value.normalized_value
                        : value.value
                )
            )
        );

        const bars = dashboardElement(
            "div",
            "comparison-chart-bars"
        );

        available.forEach((value, index) => {
            const row = dashboardElement(
                "div",
                "comparison-bar-row"
            );

            const name = value.company_name ||
                value.fiscal_period ||
                "Selected report";

            const label = dashboardElement(
                "div",
                "comparison-bar-label",
                name
            );

            const track = dashboardElement(
                "div",
                "comparison-bar-track"
            );

            const bar = dashboardElement(
                "div",
                "comparison-bar-fill bar-color-" + (index % 6)
            );

            const plottedValue =
                canCompareBars && value.normalized_value !== null &&
                value.normalized_value !== undefined
                    ? value.normalized_value
                    : value.value;

            const width = Math.max(
                2,
                Math.min(100, Math.abs(plottedValue) / maxValue * 100)
            );

            bar.style.width = width + "%";
            track.appendChild(bar);

            const unit = value.unit || value.normalized_unit || "";

            const formatted = Number(value.value).toLocaleString(
                undefined,
                { maximumFractionDigits: 2 }
            );

            const amount = dashboardElement(
                "span",
                "comparison-bar-value",
                formatted + (unit ? " " + unit : "")
            );

            row.append(label, track, amount);
            bars.appendChild(row);
        });

        card.appendChild(bars);
        chartGrid.appendChild(card);
    });

    if (!chartMetrics.length) {
        chartGrid.appendChild(
            dashboardElement(
                "div",
                "comparison-no-documents",
                "No numeric financial metrics were available for visualisation. Review the data availability details below."
            )
        );
    }

    chartSection.appendChild(chartGrid);

    const analysisGrid = dashboardElement(
        "div",
        "comparison-analysis-grid"
    );
    analysisGrid.appendChild(chartSection);

    const detailsSection = dashboardElement(
        "section",
        "comparison-metric-section"
    );

    detailsSection.appendChild(
        dashboardElement(
            "h3",
            "comparison-section-heading",
            "Detailed financial comparison"
        )
    );

    metricList.forEach(metric => {
        const card = dashboardElement(
            "article",
            "comparison-metric-card"
        );

        const metricHeader = dashboardElement(
            "div",
            "comparison-metric-card-header"
        );

        metricHeader.append(
            dashboardElement(
                "h4",
                "",
                metric.metric_name || "Financial metric"
            ),
            dashboardElement(
                "span",
                metric.unavailable
                    ? "comparison-metric-state state-missing"
                    : "comparison-metric-state state-available",
                metric.unavailable ? "Data unavailable" : "Data found"
            )
        );

        card.appendChild(metricHeader);

        const values = Array.isArray(metric.values) ? metric.values : [];

        const table = dashboardElement(
            "div",
            "comparison-value-list"
        );

        values.forEach(value => {
            const row = dashboardElement(
                "div",
                "comparison-value-row"
            );

            const identity = dashboardElement(
                "div",
                "comparison-value-identity"
            );

            const identityName = dashboardElement(
                "strong",
                "",
                value.company_name || value.fiscal_period || "Selected report"
            );

            const period = value.fiscal_period
                ? value.fiscal_period
                : "Reporting period not verified";

            const periodNode = dashboardElement(
                "span",
                "",
                period
            );

            identity.append(identityName, periodNode);

            const dataCell = dashboardElement(
                "div",
                "comparison-value-data"
            );

            if (
                value.available &&
                value.value !== null &&
                value.value !== undefined &&
                Number.isFinite(Number(value.value))
            ) {
                const unit = value.unit || "";

                dataCell.appendChild(
                    dashboardElement(
                        "strong",
                        "comparison-number",
                        Number(value.value).toLocaleString(
                            undefined,
                            { maximumFractionDigits: 3 }
                        ) + (unit ? " " + unit : "")
                    )
                );

                if (value.page_number) {
                    dataCell.appendChild(
                        dashboardElement(
                            "span",
                            "comparison-source-page",
                            "Source: page " + value.page_number
                        )
                    );
                }

            } else {
                dataCell.append(
                    dashboardElement(
                        "span",
                        "comparison-missing-value",
                        "Not found in extracted financial data"
                    ),
                    dashboardElement(
                        "span",
                        "comparison-missing-explanation",
                        "This figure was not available in the extracted report. It has not been treated as zero."
                    )
                );
            }

            row.append(identity, dataCell);
            table.appendChild(row);
        });

        card.appendChild(table);

        const differences = mode === "year"
            ? []
            : (Array.isArray(metric.differences)
                ? metric.differences.filter(difference =>
                    difference &&
                    difference.warning == null &&
                    difference.absolute_difference !== null &&
                    difference.absolute_difference !== undefined &&
                    Number.isFinite(Number(difference.absolute_difference))
                )
                : []);

        if (differences.length) {
            const differenceSection = dashboardElement(
                "div",
                "comparison-difference-section"
            );

            differenceSection.appendChild(
                dashboardElement("h5", "", "Calculated differences")
            );

            differences.forEach(difference => {
                const differenceRow = dashboardElement(
                    "div",
                    "comparison-difference-row"
                );

                if (difference.warning) {
                    differenceRow.appendChild(
                        dashboardElement(
                            "p",
                            "comparison-warning-text",
                            difference.warning
                        )
                    );
                } else {
                    const absolute = difference.absolute_difference;
                    const percentage = difference.percentage_difference;

                    differenceRow.appendChild(
                        dashboardElement(
                            "span",
                            "",
                            "Difference: " +
                                (absolute === null || absolute === undefined
                                    ? "Not calculated"
                                    : Number(absolute).toLocaleString(
                                        undefined,
                                        { maximumFractionDigits: 3 }
                                    ) + (difference.comparison_unit ? " " + difference.comparison_unit : ""))
                        )
                    );

                    if (percentage !== null && percentage !== undefined) {
                        differenceRow.appendChild(
                            dashboardElement(
                                "strong",
                                "",
                                Number(percentage).toFixed(2) + "%"
                            )
                        );
                    }
                }

                differenceSection.appendChild(differenceRow);
            });

            card.appendChild(differenceSection);
        }

        if (Array.isArray(metric.warnings) && metric.warnings.length) {
            const notes = dashboardElement(
                "details",
                "comparison-explanation"
            );

            notes.appendChild(
                dashboardElement("summary", "", "Data notes and limitations")
            );

            const list = dashboardElement("ul", "");

            metric.warnings.forEach(warning => {
                list.appendChild(
                    dashboardElement("li", "", warning)
                );
            });

            notes.appendChild(list);
            card.appendChild(notes);
        }

        detailsSection.appendChild(card);
    });

    analysisGrid.appendChild(detailsSection);
    target.appendChild(analysisGrid);

    const globalWarnings = Array.isArray(payload.warnings)
        ? payload.warnings
        : [];

    if (globalWarnings.length) {
        const warningPanel = dashboardElement(
            "section",
            "comparison-global-warnings"
        );

        warningPanel.append(
            dashboardElement("h3", "", "Review notes"),
            dashboardElement(
                "p",
                "",
                "The following extraction or comparison limitations should be considered when interpreting these results."
            )
        );

        const warningList = dashboardElement("ul", "");

        globalWarnings.forEach(warning => {
            warningList.appendChild(
                dashboardElement("li", "", warning)
            );
        });

        warningPanel.appendChild(warningList);
        target.appendChild(warningPanel);
    }

    const footer = dashboardElement(
        "p",
        "comparison-results-footer",
        "Comparison results are based on saved extraction outputs. Missing values, unmatched periods, and unsupported currency conversions are not silently estimated."
    );

    target.appendChild(footer);
}


function dashboardShowView(viewName) {
    const dynamicView = byId("dynamicWorkspaceView");

    const overviewSelectors = [
        ".stats-grid",
        ".content-grid",
        ".recent-panel",
        "#rfaPanel",
        "#financialPanel",
        "#raPanel"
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
            label === viewName || (viewName === "Research Agent" && label === "Research")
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
    } else if (viewName === "Research Agent") {
        const researchPanel = byId("raPanel");
        if (researchPanel) researchPanel.style.display = "block";
    } else if (viewName === "Comparison Agent") {
        renderComparisonView();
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
    // Replace the previous state so loading/error messages never stack.
    container.replaceChildren(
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

        if (agent.implemented && latestDocument) {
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
                agent.implemented ? status : "planned"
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

    const plannedAgents = [
        {
            name: "Comparison Agent",
            description: "Cross-document financial comparison.",
            icon: "⚖️"
        },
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
            "Six specialized agents supporting end-to-end financial intelligence."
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

    const ecosystemSection = dashboardElement("section", "agent-ecosystem-section");

const ecosystemHeading = dashboardElement("div", "agent-ecosystem-heading");
const ecosystemHeadingText = dashboardElement("div", "agent-ecosystem-heading-text");

ecosystemHeadingText.append(
    dashboardElement("span", "agent-ecosystem-eyebrow", "FINANCIAL INTELLIGENCE SUITE"),
    dashboardElement("h2", "", "Specialized AI Agents"),
    dashboardElement(
        "p",
        "",
        "Purpose-built agents for financial extraction, risk analysis, comparison, research, conversation and reporting."
    )
);

const ecosystemCount = dashboardElement("span", "agent-ecosystem-count", "06 AGENTS");
ecosystemHeading.append(ecosystemHeadingText, ecosystemCount);
ecosystemSection.appendChild(ecosystemHeading);

const ecosystemGrid = dashboardElement("div", "agent-ecosystem-grid");

const ecosystemAgents = [
    {
        name: "Financial Extraction Agent",
        icon: "▤",
        category: "FINANCIAL DATA",
        description: "Extracts key financial metrics such as revenue, expenses, assets, liabilities and other reported figures."
    },
    {
        name: "Red Flag Agent",
        icon: "⚑",
        category: "RISK ANALYSIS",
        description: "Identifies financial warning indicators, potential risks and unusual patterns in company reports."
    },
    {
        name: "Financial Comparison Agent",
        icon: "⇄",
        category: "COMPARATIVE ANALYSIS",
        description: "Compares financial performance and key metrics across reports and financial periods.",
        action: () => dashboardShowView("Comparison Agent")
    },
    {
        name: "Research Agent",
        icon: "⌕",
        category: "EVIDENCE-BASED RESEARCH",
        description: "Supports document-grounded research with traceable evidence and source references.",
        action: () => {
            window.location.href = "/#raPanel";
        }
    },
    {
        name: "Conversational AI Agent",
        icon: "✧",
        category: "INTERACTIVE ASSISTANCE",
        description: "Enables natural-language interaction to ask questions and explore financial information."
    },
    {
        name: "Report Agent",
        icon: "▧",
        category: "REPORT GENERATION",
        description: "Supports the preparation of structured financial reports and consolidated analysis."
    }
];

ecosystemAgents.forEach((agent, index) => {
    const card = dashboardElement("article", "agent-ecosystem-card");

    const top = dashboardElement("div", "agent-ecosystem-card-top");
    const icon = dashboardElement("span", "agent-ecosystem-icon", agent.icon);
    const number = dashboardElement(
        "span",
        "agent-ecosystem-number",
        String(index + 1).padStart(2, "0")
    );

    top.append(icon, number);

    const category = dashboardElement(
        "span",
        "agent-ecosystem-category",
        agent.category
    );

    const name = dashboardElement("h3", "", agent.name);
    const description = dashboardElement("p", "", agent.description);

    const footer = dashboardElement("div", "agent-ecosystem-card-footer");
    const status = dashboardElement(
        "span",
        "agent-ecosystem-status",
        "Implemented"
    );

    footer.appendChild(status);

    if (agent.action) {
        const actionLabel = dashboardElement(
            "span",
            "agent-ecosystem-action",
            "Open agent →"
        );

        footer.appendChild(actionLabel);
        card.classList.add("is-navigable");
        card.setAttribute("role", "link");
        card.setAttribute("tabindex", "0");
        card.setAttribute("aria-label", "Open " + agent.name);

        card.addEventListener("click", agent.action);

        card.addEventListener("keydown", event => {
            if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                agent.action();
            }
        });
    }

    card.append(top, category, name, description, footer);
    ecosystemGrid.appendChild(card);
});

ecosystemSection.appendChild(ecosystemGrid);
content.appendChild(ecosystemSection);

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
        "Download financial extraction results and comprehensive financial reports."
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

            const openButton = dashboardCreateActionButton(
                "View analysis",
                () => {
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
                }
            );

            const reportActions = dashboardElement(
                "div",
                "report-action-group"
            );

            reportActions.appendChild(openButton);

            if (String(financialStatus).toLowerCase() === "completed") {
                reportActions.appendChild(
                    dashboardCreateActionButton("JSON ↓", () => {
                        financialDownload("json", doc.document_id);
                    })
                );

                reportActions.appendChild(
                    dashboardCreateActionButton("PDF ↓", () => {
                        financialDownload("pdf", doc.document_id);
                    })
                );
            }

            // Comprehensive Report PDF is available when both
            // Financial Analysis and Red Flag Analysis are completed.
            if (
                String(financialStatus).toLowerCase() === "completed" &&
                String(redFlagStatus).toLowerCase() === "completed"
            ) {
                const fullReportButton = dashboardCreateActionButton(
                    "Full Report PDF ↓",
                    () => {}
                );

                fullReportButton.addEventListener("click", event => {
                    reportDownload(
                        "pdf",
                        doc.document_id,
                        event.currentTarget,
                        latestComparisonContext
                    );
                });

                reportActions.appendChild(fullReportButton);
            }

            rows.push([
                doc.filename || "Untitled",
                dashboardCreateStatusBadge(doc.status),
                dashboardCreateStatusBadge(financialStatus),
                dashboardCreateStatusBadge(redFlagStatus),
                reportActions
            ]);
        }

        content.appendChild(
            dashboardCreateTable(
                [
                    "Document",
                    "Indexing",
                    "Financial Analysis",
                    "Red Flag Analysis",
                    "Action"
                ],
                rows
            )
        );

        if (!documents.length) {
            dashboardRenderEmpty(
                content,
                "Upload a document to generate analysis."
            );
        }

        content.appendChild(
            dashboardElement(
                "p",
                "dashboard-view-note",
                "PDF downloads financial extraction results. Full Report PDF downloads the comprehensive report with financial analysis, evidence and red-flag findings."
            )
        );

    } catch (error) {
        console.error("Reports view error:", error);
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
            "Comparison, Research and Report agents are not marked as implemented unless their actual execution is available."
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

    // Add Teja's separate Conversational Research workspace.
    const researchLink = Array.from(links).find(link => {
        const label = link.querySelector("span")?.textContent.trim()
            || link.textContent.trim();
        return label === "Research";
    });

    if (
        researchLink &&
        !document.querySelector('.nav-link[data-conversational-research="1"]')
    ) {
        const conversationalLink = document.createElement("a");
        conversationalLink.className = "nav-link";
        conversationalLink.href = "/research.html";
        conversationalLink.dataset.conversationalResearch = "1";
        conversationalLink.innerHTML =
            '<span class="nav-icon">⌕</span><span>Conversational Research</span>';

        researchLink.insertAdjacentElement("afterend", conversationalLink);
    }

    const documentsLink = Array.from(document.querySelectorAll(".nav-link")).find(link => {
        const label = link.querySelector("span")?.textContent.trim() || link.textContent.trim();
        return label === "Documents";
    });
    if (documentsLink && !document.querySelector('.nav-link[data-comparison-agent="1"]')) {
        const comparisonLink = document.createElement("a");
        comparisonLink.className = "nav-link";
        comparisonLink.href = "/?view=Comparison%20Agent";
        comparisonLink.dataset.comparisonAgent = "1";
        comparisonLink.innerHTML = '<span class="nav-icon">⇄</span><span>Comparison Agent</span>';
        documentsLink.insertAdjacentElement("afterend", comparisonLink);
    }

    links.forEach(link => {
        const label = link.querySelector("span:last-child")?.textContent.trim()
            || link.textContent.trim();

        // Aniket's existing Research Agent panel.
        if (label === "Research") {
            link.setAttribute("href", "#");
            link.addEventListener("click", event => {
                event.preventDefault();
                dashboardShowView("Research Agent");
            });
            return;
        }

        // Teja's standalone workspace: allow normal page navigation.
        if (label === "Conversational Research") {
            link.setAttribute("href", "/research.html");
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

    document.querySelector('[data-comparison-agent="1"]')?.addEventListener("click", event => {
        event.preventDefault();
        dashboardShowView("Comparison Agent");
    });

    document.querySelector(".upgrade-card")?.remove();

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

// =============================================================================
// INTEGRATED ANIKET RESEARCH AGENT
// =============================================================================

(function initializeIntegratedResearchAgent() {
    const panel = document.getElementById("raPanel");
    if (!panel || panel.dataset.initialized === "1") return;

    panel.dataset.initialized = "1";

    const input = document.getElementById("raQueryInput");
    const docSelect = document.getElementById("raDocSelect");
    const runBtn = document.getElementById("raRunBtn");
    const uploadInput = document.getElementById("raUploadInput");
    const uploadBtn = document.getElementById("raUploadBtn");
    const refreshDocsBtn = document.getElementById("raRefreshDocsBtn");
    const clearBtn = document.getElementById("raClearBtn");
    const status = document.getElementById("raStatus");
    const results = document.getElementById("raResults");
    const answerBox = document.getElementById("raFinalAnswer");
    const subQList = document.getElementById("raSubQList");
    const chunkList = document.getElementById("raChunkList");

    const apiBase = typeof API !== "undefined"
        ? API
        : window.location.origin;

    function setStatus(message, type) {
        status.textContent = message;
        status.style.display = "inline-block";
        status.dataset.type = type || "info";
    }

    function updateResearchQuality(checks) {
        const isIdle = checks.idle === true;
        const states = isIdle
            ? {
                execution: "Not run",
                retrieval: "Not run",
                numbering: "Not run",
                synthesis: "Not run",
                filtering: "Not run",
                citations: "Not run"
            }
            : {
                execution: checks.executed ? "Working" : "Ready",
                retrieval: checks.retrieved > 0 ? "Working" : "Needs review",
                numbering: checks.sources > 0 ? "Working" : "Needs review",
                synthesis: checks.synthesized ? "Working" : "Needs review",
                filtering: checks.filtered ? "Working" : "Needs review",
                citations: checks.citations && checks.pages > 0 ? "Working" : (checks.citations ? "Partial" : "Needs review")
            };
        Object.entries(states).forEach(([key, value]) => {
            const badge = panel.querySelector('[data-quality-key="' + key + '"]');
            if (!badge) return;
            badge.textContent = value;
            badge.classList.remove("is-working", "is-improving", "is-warning", "is-idle");
            if (value === "Not run") { badge.classList.add("is-idle"); } else { badge.classList.add(value === "Working" ? "is-working" : (value === "Ready" ? "is-improving" : "is-warning")); }
        });
        const note = panel.querySelector(".ra-quality-note");
        if (note) {
            note.textContent = isIdle ? "No research query has been run. Run a query to evaluate evidence retrieval, source numbering and citations." : "Latest run: " + checks.retrieved + " evidence chunks · " + checks.sources + " source(s) · " + checks.pages + " page-tagged excerpt(s). Verify each citation against the original report.";
        }
    }

    function getSelectedResearchDocuments() {
        return Array.from(docSelect.selectedOptions)
            .filter(option => option.value)
            .map(option => ({
                id: option.value,
                filename: option.dataset.filename || option.textContent,
                company: option.dataset.company || ""
            }));
    }

    docSelect.addEventListener("change", () => {
        const allOption = Array.from(docSelect.options).find(option => !option.value);
        const selectedSpecific = getSelectedResearchDocuments().length > 0;
        if (allOption) allOption.selected = !selectedSpecific;
        if (selectedSpecific) {
            Array.from(docSelect.options).filter(option => option.value).forEach(option => {
                if (!option.selected) return;
                if (option.disabled) option.selected = false;
            });
        }
    });

    function addTextElement(parent, tag, className, value) {
        const element = document.createElement(tag);
        element.className = className;
        element.textContent = value || "";
        parent.appendChild(element);
        return element;
    }

    async function loadResearchDocuments(options = {}) {
        const preserveSelection = options.preserveSelection !== false;
        const previousValues = preserveSelection
            ? Array.from(docSelect.selectedOptions).map(option => option.value).filter(Boolean)
            : [];
        const headers = typeof authHeaders === "function" ? authHeaders() : {};

        try {
            const response = await fetch(apiBase + "/api/documents/", { headers });
            const payload = await response.json().catch(() => ({}));
            if (!response.ok) {
                throw new Error(payload.detail || "Could not load uploaded documents.");
            }

            const documents = Array.isArray(payload.documents)
                ? payload.documents
                : (Array.isArray(payload) ? payload : []);

            docSelect.replaceChildren();
            const allOption = document.createElement("option");
            allOption.value = "";
            allOption.textContent = "All indexed documents (default)";
            allOption.dataset.allDocuments = "true";
            docSelect.appendChild(allOption);

            const seen = new Set();
            documents.forEach(doc => {
                if (!doc) return;
                const documentId = doc.document_id || doc.indexed_document_id || doc.id;
                if (!documentId || seen.has(String(documentId))) return;
                seen.add(String(documentId));

                const option = document.createElement("option");
                option.value = String(documentId);
                option.dataset.status = String(doc.status || "").toLowerCase();
                option.dataset.filename = String(doc.filename || doc.original_filename || documentId);
                option.dataset.company = String(doc.company_name || doc.company || "");
                const company = option.dataset.company.trim();
                const filename = option.dataset.filename;
                const fileType = String(doc.file_type || "").trim().toUpperCase();
                const state = String(doc.status || "").trim();
                option.textContent = [company, filename, fileType, state]
                    .filter(Boolean).join(" · ");
                option.disabled = Boolean(state) && !["indexed", "completed", "success", "ready"].includes(state.toLowerCase());
                docSelect.appendChild(option);
            });

            previousValues.forEach(value => {
                const option = Array.from(docSelect.options).find(item => item.value === value);
                if (option && !option.disabled) option.selected = true;
            });
            docSelect.options[0].selected = previousValues.length === 0;
            docSelect.disabled = seen.size === 0;
            return documents;
        } catch (error) {
            console.error("[Research Agent] Document loading error:", error);
            setStatus(error.message || "Document list could not be loaded.", "error");
            return [];
        }
    }

    async function uploadResearchDocument() {
        const file = uploadInput && uploadInput.files ? uploadInput.files[0] : null;
        if (!file) {
            setStatus("Choose a PDF, DOCX or TXT report first.", "error");
            return;
        }

        const extension = file.name.split(".").pop().toLowerCase();
        if (!["pdf", "docx", "txt"].includes(extension)) {
            setStatus("Unsupported file. Please choose PDF, DOCX or TXT.", "error");
            return;
        }
        if (file.size > 100 * 1024 * 1024) {
            setStatus("The selected file exceeds the 100 MB upload limit.", "error");
            return;
        }

        uploadBtn.disabled = true;
        uploadBtn.textContent = "Uploading...";
        setStatus("Uploading " + file.name + "...", "info");

        try {
            const formData = new FormData();
            formData.append("file", file);
            const headers = typeof authHeaders === "function" ? authHeaders() : {};
            // Do not set Content-Type manually; the browser supplies the multipart boundary.
            const response = await fetch(apiBase + "/api/documents/upload", {
                method: "POST",
                headers,
                body: formData
            });
            const payload = await response.json().catch(() => ({}));
            if (!response.ok) {
                throw new Error(payload.detail || payload.message || "Document upload failed.");
            }

            const uploaded = payload.document || {};
            await loadResearchDocuments({ preserveSelection: false });
            const uploadedId = uploaded.document_id || uploaded.indexed_document_id;
            if (uploadedId && Array.from(docSelect.options).some(o => o.value === String(uploadedId))) {
                docSelect.value = String(uploadedId);
            }
            uploadInput.value = "";
            setStatus(
                (uploaded.filename || file.name) +
                " uploaded. Indexing is running; refresh the document list if it is not ready yet.",
                "success"
            );
        } catch (error) {
            console.error("[Research Agent] Upload error:", error);
            setStatus(error.message || "Document upload failed.", "error");
        } finally {
            uploadBtn.disabled = false;
            uploadBtn.textContent = "Upload & Index";
        }
    }

    function collectResearchChunks(data) {
    if (!data || typeof data !== "object") {
        return [];
    }

    const subResults = Array.isArray(data.sub_results)
        ? data.sub_results
        : [];

    const chunks = [];

    subResults.forEach(result => {
        if (result && Array.isArray(result.chunks)) {
            result.chunks.forEach(chunk => {
                if (chunk && typeof chunk === "object") {
                    chunks.push(chunk);
                }
            });
        }
    });

    return chunks;
}
function getResearchChunkText(chunk) {
        return String(chunk?.text || chunk?.content || chunk?.raw_text || "").trim();
    }

    function researchMetricTerms(query) {
        const q = String(query || "").toLowerCase();
        if (/revenue|sales|turnover/.test(q)) return { label: "total revenue", terms: [/total revenues?/i, /total net sales/i, /net sales/i, /revenue/i, /turnover/i] };
        if (/net income|net profit|profit after tax|pat/.test(q)) return { label: "net income", terms: [/consolidated net income/i, /net income/i, /net earnings/i, /profit after tax/i, /net profit/i] };
        if (/operating income|operating profit|ebit/.test(q)) return { label: "operating income", terms: [/operating income/i, /operating profit/i, /ebit/i] };
        if (/gross profit|gross margin/.test(q)) return { label: "gross profit", terms: [/gross profit/i, /gross margin/i] };
        if (/total assets|assets/.test(q)) return { label: "total assets", terms: [/total assets/i, /total asset/i] };
        if (/cash flow|operating cash/.test(q)) return { label: "operating cash flow", terms: [/net cash provided by operating activities/i, /operating cash flow/i, /cash from operations/i] };
        if (/debt|borrowings|liabilit/.test(q)) return { label: "debt and liabilities", terms: [/total debt/i, /long.term debt/i, /total liabilities/i, /borrowings/i] };
        return null;
    }

    function scoreResearchChunk(chunk, query) {
        const text = getResearchChunkText(chunk);
        if (!text) return 0;
        const qTokens = String(query || "").toLowerCase().match(/[a-z0-9]{3,}/g) || [];
        const stop = new Set(["what", "when", "where", "which", "who", "does", "did", "was", "were", "the", "and", "for", "from", "with", "about", "show", "tell", "give", "please", "company", "report", "year", "this", "that", "their", "there", "have", "has"]);
        const body = text.toLowerCase();
        let score = 0;
        for (const token of new Set(qTokens)) {
            if (!stop.has(token) && body.includes(token)) score += token.length > 6 ? 2 : 1;
        }
        const metric = researchMetricTerms(query);
        if (metric) {
            metric.terms.forEach(rx => { if (rx.test(text)) score += 10; });
            if (/\$|\b(?:million|billion|crore|lakh)s?\b/i.test(text)) score += 2;
        }
        if (/consolidated|total/i.test(text)) score += 1;
        if (/segment|geographic|business unit/i.test(text) && /total|consolidated/i.test(query)) score -= 3;
        if (/table of contents|independent auditor|accounting policies/i.test(text) && metric) score -= 4;
        return Math.max(0, score);
    }

    function researchChunkMeta(chunk) {
        const raw = chunk?.raw_metadata || {};
        const docId = String(chunk?.document_id || raw.document_id || "");
        const filename = String(chunk?.filename || chunk?.document_name || raw.original_filename || raw.filename || docId || "Source document");
        const pageValue = chunk?.page_number || raw.page_number || raw.page || raw.page_no || "";
        const page = pageValue === null || pageValue === undefined ? "" : String(pageValue);
        return { docId, filename, page, sourceKey: docId || filename.toLowerCase() };
    }

    function rankResearchEvidence(query, chunks) {
        const unique = new Map();
        (chunks || []).forEach(chunk => {
            const text = getResearchChunkText(chunk);
            if (!text) return;
            const meta = researchChunkMeta(chunk);
            const key = [meta.sourceKey, meta.page, text.toLowerCase().replace(/\s+/g, " ").slice(0, 280)].join("|");
            if (!unique.has(key)) unique.set(key, { chunk, text, ...meta, relevanceScore: scoreResearchChunk(chunk, query) });
        });
        const all = Array.from(unique.values());
        const relevant = all.filter(item => item.relevanceScore > 0)
            .sort((a, b) => b.relevanceScore - a.relevanceScore);
        // If lexical matching is inconclusive, preserve retrieved evidence rather than inventing a no-result.
        return { all, relevant, usedFallback: relevant.length === 0 };
    }

    function buildResearchSourceIndex(chunks) {
        const index = new Map();
        (chunks || []).forEach(chunk => {
            const meta = researchChunkMeta(chunk);
            if (!meta.sourceKey || index.has(meta.sourceKey)) return;
            index.set(meta.sourceKey, "S" + (index.size + 1));
        });
        return index;
    }

    function citationToken(source, page) {
        return "[" + source + (page ? ", p. " + page : "") + "]";
    }

    function synthesizeResearchAnswer(query, chunks, sourceIndex) {
        const ranked = rankResearchEvidence(query, chunks);
        const candidates = ranked.relevant.length ? ranked.relevant : ranked.all;

        if (!candidates.length) {
            return {
                text: "I could not verify an answer because the selected report(s) returned no readable evidence. Check indexing and try again.",
                citations: [],
                synthesized: false
            };
        }

        const metric = researchMetricTerms(query);
        let selected = null;
        let answerText = "";
        let citations = [];

        if (metric) {
            const matches = [];

            for (const item of candidates) {
                const lines = item.text.split(/\n+/)
                    .map(line => line.replace(/\s+/g, " ").trim())
                    .filter(Boolean);

                for (const line of lines) {
                    if (!metric.terms.some(rx => rx.test(line))) continue;
                    if (!/\d[\d,.]*/.test(line)) continue;

                    // Avoid treating segment/geographic breakdowns as company totals.
                    if (/segment revenue|geographic revenue|business unit revenue/i.test(line)) continue;

                    const normalized = line.toLowerCase();
                    if (matches.some(entry =>
                        entry.normalized === normalized &&
                        entry.item.sourceKey === item.sourceKey &&
                        entry.item.page === item.page
                    )) continue;

                    matches.push({ item, line, normalized });
                }
            }

            if (matches.length) {
                const chosen = matches.slice(0, 4);
                selected = chosen[0].item;

                const isRevenue = /revenue|sales|turnover/i.test(query);
                const lines = chosen.map(entry => {
                    const source = sourceIndex?.get(entry.item.sourceKey) || "S1";
                    const citation = {
                        source,
                        page: entry.item.page,
                        sourceKey: entry.item.sourceKey
                    };
                    citations.push(citation);

                    let basis = "";
                    if (isRevenue && /standalone/i.test(entry.line)) basis = "Standalone";
                    else if (isRevenue && /consolidated/i.test(entry.line)) basis = "Consolidated";

                    const label = basis ? basis + ": " : "";
                    return "- " + label + "“" + entry.line.slice(0, 320) + "” " +
                        citationToken(source, entry.item.page);
                });

                answerText = isRevenue
                    ? "The report's revenue figures found in the retrieved evidence are:\n" + lines.join("\n")
                    : "The report lists " + metric.label + " in the retrieved evidence:\n" + lines.join("\n");
            }
        }

        if (!selected) {
            selected = candidates[0];
            const sentences = selected.text.match(/[^.!?]+[.!?](?=\s|$)/g) || [selected.text];
            const bestSentence =
                sentences.map(x => x.trim()).find(x =>
                    x.length > 35 && scoreResearchChunk({ text: x }, query) > 0
                ) ||
                sentences.map(x => x.trim()).find(x => x.length > 35) ||
                selected.text;

            answerText = "The most relevant passage states: “" +
                bestSentence.slice(0, 420) +
                (bestSentence.length > 420 ? "…" : "") + "”.";

            const source = sourceIndex?.get(selected.sourceKey) || "S1";
            citations = [{
                source,
                page: selected.page,
                sourceKey: selected.sourceKey
            }];
            answerText += " " + citationToken(source, selected.page);
        }

        return {
            text: answerText,
            citations,
            synthesized: true,
            selected
        };
    }
    function renderCitationLinks(container, text) {
        const value = String(text || "");
        const pattern = /\[{1,2}((?:S\d+)|[^\]\r\n]+?),\s*p(?:age)?\.?\s*(\d+)\]\]?/gi;
        let cursor = 0;
        let match;

        while ((match = pattern.exec(value))) {
            if (match.index > cursor) {
                container.appendChild(document.createTextNode(value.slice(cursor, match.index)));
            }

            const rawSource = match[1].trim();
            const page = match[2];
            const isSourceToken = /^S\d+$/i.test(rawSource);
            const sourceToken = rawSource.toUpperCase();

            const link = document.createElement("a");
            link.href = "#";
            link.className = "ra-inline-source-link";
            link.textContent = "[" + (isSourceToken ? sourceToken : "S1") + ", p." + page + "]";
            link.title = "Open matching evidence on page " + page;

            link.addEventListener("click", function (event) {
                event.preventDefault();

                let target = isSourceToken
                    ? document.getElementById("ra-source-" + sourceToken + "-page-" + page)
                    : null;

                if (!target) {
                    const cards = document.querySelectorAll(".ra-evidence-card");
                    const wantedSource = rawSource.toLowerCase();

                    for (const card of cards) {
                        const filename = card.querySelector("summary strong");
                        const pageLabel = card.querySelector("summary small");
                        const sourceLabel = card.querySelector(".ra-citation-number");

                        const filenameText = filename ? filename.textContent.trim().toLowerCase() : "";
                        const pageText = pageLabel ? pageLabel.textContent.trim().toLowerCase() : "";
                        const sourceText = sourceLabel ? sourceLabel.textContent.trim().toLowerCase() : "";

                        const sourceMatches = isSourceToken
                            ? sourceText === wantedSource
                            : filenameText === wantedSource || filenameText.includes(wantedSource);

                        if (sourceMatches && pageText === "page " + page) {
                            target = card;
                            break;
                        }
                    }
                }

                if (!target) return;

                const evidenceSection = target.closest(".ra-evidence-details");
                if (evidenceSection) evidenceSection.open = true;
                if (target.matches("details")) target.open = true;

                requestAnimationFrame(function () {
                    target.scrollIntoView({ behavior: "smooth", block: "center" });
                });
            });

            container.appendChild(link);
            cursor = pattern.lastIndex;
        }

        if (cursor < value.length) {
            container.appendChild(document.createTextNode(value.slice(cursor)));
        }
    }
    function renderResearchAnswer(data) {
        answerBox.replaceChildren();
        const responses = Array.isArray(data.multi_document_answers) ? data.multi_document_answers : null;
        addTextElement(answerBox, "span", "ra-final-answer-label", responses ? "MULTI-DOCUMENT RESEARCH ANSWER" : "RESEARCH ANSWER");

        if (responses) {
            responses.forEach((item, index) => {
                const section = document.createElement("section");
                section.className = "ra-multi-answer-section";
                const title = item.company ? item.company + " — " + item.filename : item.filename;
                addTextElement(section, "h4", "ra-answer-source-title", "[Report " + (index + 1) + "] " + title);
                const answer = document.createElement("p");
                answer.className = "ra-final-answer-text";
                renderCitationLinks(answer, item.answer || "No answer could be verified from this report.");
                section.appendChild(answer);
                answerBox.appendChild(section);
            });
        } else if (data.final_answer) {
            const answer = document.createElement("p");
            answer.className = "ra-final-answer-text";
            renderCitationLinks(answer, data.final_answer);
            answerBox.appendChild(answer);
        } else {
            answerBox.style.display = "none";
            return;
        }
        answerBox.style.display = "block";
    }

    function renderResearchEvidence(data) {
        subQList.replaceChildren();
        chunkList.replaceChildren();
        const questions = Array.isArray(data.sub_questions) ? data.sub_questions : [];
        const subResults = Array.isArray(data.sub_results) ? data.sub_results : [];
        const heading = document.getElementById("raSubQHeading");
        if (heading) heading.textContent = questions.length === 1 ? "Sub-question" : "Sub-questions";

        questions.forEach((question, index) => {
            const item = document.createElement("div");
            item.className = "ra-subq-item";
            addTextElement(item, "span", "ra-subq-num", (index + 1) + ".");
            const questionText = String(question && question.text ? question.text : (question || "")).trim();
            addTextElement(item, "span", "ra-subq-text", questionText ? questionText.charAt(0).toUpperCase() + questionText.slice(1) : "");
            subQList.appendChild(item);
        });

        const chunks = subResults.flatMap(result => Array.isArray(result?.chunks) ? result.chunks : []);
        const sourceIndex = buildResearchSourceIndex(chunks);
        const ranked = rankResearchEvidence(input.value.trim(), chunks);
        const selected = ranked.relevant.length ? ranked.relevant : ranked.all;
        const chosen = selected.slice(0, 12);
        // Keep at least one visible evidence card for every cited document.
        sourceIndex.forEach((source, sourceKey) => {
            const hasSource = chosen.some(item => item.sourceKey === sourceKey);
            if (!hasSource) {
                const first = selected.find(item => item.sourceKey === sourceKey);
                if (first) chosen.push(first);
            }
        });

        if (!chosen.length) {
            addTextElement(chunkList, "p", "ra-chunk-empty", "No source excerpts were returned. Confirm the report is indexed and retry.");
        } else {
            const details = document.createElement("details");
            details.className = "ra-evidence-details";
            details.open = false;
            const summary = document.createElement("summary");
            summary.textContent = "Retrieved source cards (" + chosen.length + ")";
            details.appendChild(summary);
            const list = document.createElement("div");
            list.className = "ra-evidence-list";
            const seenPageAnchors = new Set();

            chosen.forEach((excerpt, index) => {
                const card = document.createElement("details");
                card.className = "ra-chunk-card ra-citation-card ra-evidence-card";
                const source = sourceIndex.get(excerpt.sourceKey) || "S" + (index + 1);
                const pageAnchor = excerpt.page ? "ra-source-" + source + "-page-" + String(excerpt.page).replace(/[^a-zA-Z0-9_-]/g, "-") : "";
                const cardId = pageAnchor && !seenPageAnchors.has(pageAnchor) ? pageAnchor : "ra-source-card-" + (index + 1);
                card.id = cardId;
                seenPageAnchors.add(pageAnchor);
                const cardSummary = document.createElement("summary");
                cardSummary.className = "ra-evidence-card-summary";
                const sourceLabel = document.createElement("span");
                sourceLabel.className = "ra-citation-number";
                sourceLabel.textContent = "[" + source + "]";
                const sourceTitle = document.createElement("strong");
                sourceTitle.textContent = excerpt.filename;
                const pageTitle = document.createElement("small");
                pageTitle.textContent = excerpt.page ? "Page " + excerpt.page : "Page unavailable";
                cardSummary.append(sourceLabel, sourceTitle, pageTitle);
                card.appendChild(cardSummary);
                if (excerpt.docId) addTextElement(card, "small", "ra-citation-id", "Document ID: " + excerpt.docId);
                addTextElement(card, "p", "ra-chunk-body", excerpt.text.length > 900 ? excerpt.text.slice(0, 900).trimEnd() + "…" : excerpt.text);
                list.appendChild(card);
            });
            details.appendChild(list);
            chunkList.appendChild(details);
        }
        results.style.display = "block";
        updateResearchQuality({
            executed: true,
            retrieved: chunks.length,
            relevant: ranked.relevant.length,
            sources: sourceIndex.size,
            pages: chosen.filter(item => Boolean(item.page)).length,
            synthesized: Boolean(data.synthesis_success),
            filtered: ranked.relevant.length > 0,
            citations: chosen.length > 0
        });
    }

    function clearResearchAnswer() {
        input.value = "";
        answerBox.replaceChildren();
        answerBox.style.display = "none";
        subQList.replaceChildren();
        chunkList.replaceChildren();
        results.style.display = "none";
        status.textContent = "";
        status.style.display = "none";
        updateResearchQuality({ idle: true, executed: false, retrieved: 0, relevant: 0, sources: 0, pages: 0, synthesized: false, filtered: false, citations: false });
        input.focus();
    }

    async function runResearchQuery() {
        const query = input.value.trim();
        if (!query) {
            setStatus("Please enter your question first.", "error");
            input.focus();
            return;
        }

        const selectedDocs = getSelectedResearchDocuments();
        const headers = typeof authHeaders === "function" ? authHeaders() : {};
        runBtn.disabled = true;
        runBtn.textContent = "Researching reports...";
        results.style.display = "none";
        answerBox.style.display = "none";
        setStatus(selectedDocs.length ? "Searching " + selectedDocs.length + " selected report(s)..." : "Searching all indexed reports...", "info");

        try {
            const requestOne = async documentId => {
                const body = { query, top_k: 8 };
                if (documentId) body.document_id = documentId;
                const response = await fetch(apiBase + "/api/research/query", {
                    method: "POST",
                    headers: Object.assign({ "Content-Type": "application/json" }, headers),
                    body: JSON.stringify(body)
                });
                const data = await response.json().catch(() => ({}));
                if (!response.ok) throw new Error(data.detail || data.message || "Research query failed.");
                return data;
            };

            let merged;
            if (!selectedDocs.length) {
                merged = await requestOne(null);
                const chunks = collectResearchChunks(merged);
                const sourceIndex = buildResearchSourceIndex(chunks);
                const backendAnswer = typeof merged.final_answer === "string"
                    ? merged.final_answer.trim()
                    : "";
                const grounded = chunks.length
                    ? synthesizeResearchAnswer(query, chunks, sourceIndex)
                    : null;

                if (grounded && grounded.synthesized) {
                    merged.final_answer = grounded.text;
                    merged.synthesis_success = true;
                } else {
                    merged.final_answer = backendAnswer ||
                        "I could not verify an answer from the retrieved evidence.";
                    merged.synthesis_success = false;
                }
                merged.multi_document_answers = null;
            } else {
                const responses = await Promise.all(selectedDocs.map(async doc => ({ doc, data: await requestOne(doc.id) })));
                const combinedSubResults = [];
                const combinedQuestions = [];
                const allChunks = [];
                responses.forEach(({ data }, index) => {
                    (data.sub_results || []).forEach(result => combinedSubResults.push(result));
                    if (index === 0) (data.sub_questions || []).forEach(q => combinedQuestions.push(q));
                    allChunks.push(...collectResearchChunks(data));
                });
                const sourceIndex = buildResearchSourceIndex(allChunks);
                const multiAnswers = responses.map(({ doc, data }) => {
                    const docChunks = collectResearchChunks(data);
                    const backendAnswer = data && typeof data.final_answer === "string"
                        ? data.final_answer.trim()
                        : "";
                    const fallback = backendAnswer
                        ? null
                        : (docChunks.length
                            ? synthesizeResearchAnswer(query, docChunks, sourceIndex)
                            : null);

                    return {
                        filename: doc.filename,
                        company: doc.company,
                        answer: backendAnswer || (fallback && fallback.synthesized
                            ? fallback.text
                            : "I could not verify an answer from this report."),
                        synthesis_success: Boolean(backendAnswer || (fallback && fallback.synthesized))
                    };
                });
                merged = {
                    multi_document_answers: multiAnswers,
                    sub_questions: combinedQuestions,
                    sub_results: combinedSubResults,
                    chunk_count: allChunks.length,
                    synthesis_success: multiAnswers.some(item => item.synthesis_success)
                };
            }

            renderResearchAnswer(merged);
            renderResearchEvidence(merged);
            setStatus("Research completed. Answers and traceable source citations are ready.", "success");
        } catch (error) {
            console.error("[Research Agent] Query error:", error);
            setStatus(error.message || "Research query failed.", "error");
            updateResearchQuality({ idle: true, executed: false, retrieved: 0, relevant: 0, sources: 0, pages: 0, synthesized: false, filtered: false, citations: false });
        } finally {
            runBtn.disabled = false;
            runBtn.textContent = "Run Research Agent";
        }
    }

    runBtn.addEventListener("click", runResearchQuery);
    if (uploadBtn) uploadBtn.addEventListener("click", uploadResearchDocument);
    if (refreshDocsBtn) refreshDocsBtn.addEventListener("click", async () => {
        await loadResearchDocuments();
        setStatus("Document list refreshed.", "success");
    });
    if (clearBtn) clearBtn.addEventListener("click", clearResearchAnswer);

    input.addEventListener("keydown", event => {
        if (event.key === "Enter") {
            event.preventDefault();
            runResearchQuery();
        }
    });

    // Support direct dashboard URL with #raPanel.
    if (window.location.hash === "#raPanel") {
        panel.style.display = "block";
    }

    loadResearchDocuments();
})();
