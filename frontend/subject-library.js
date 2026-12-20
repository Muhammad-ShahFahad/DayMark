"use strict";

const API_URL = window.APP_CONFIG.API_BASE_URL;
const token = sessionStorage.getItem("access_token");
const params = new URLSearchParams(window.location.search);
const subjectId = Number(params.get("subject_id"));
const pageMessage = document.querySelector("#page-message");
const activeList = document.querySelector("#active-documents");
const archiveList = document.querySelector("#archived-documents");
const uploadForm = document.querySelector("#upload-form");
const uploadButton = document.querySelector("#upload-button");
const editDialog = document.querySelector("#edit-document-dialog");
const editForm = document.querySelector("#edit-document-form");
const previewDialog = document.querySelector("#preview-dialog");
const previewBody = document.querySelector("#preview-content");
const previewTitle = document.querySelector("#preview-title");
let previewDocument = null;
let previewUrl = null;
let searchTimer = null;

const categories = {
    lecture_notes: "Lecture Notes",
    previous_exam_papers: "Previous Exam Papers",
    assignments: "Assignments",
    books_references: "Books and References",
    other_materials: "Other Materials",
};

function goToLogin() {
    sessionStorage.removeItem("access_token");
    window.location.replace("login.html");
}

async function apiRequest(path, options = {}) {
    const headers = { Authorization: `Bearer ${token}`, ...options.headers };
    if (options.body && !(options.body instanceof FormData)) {
        headers["Content-Type"] = "application/json";
    }
    const response = await fetch(`${API_URL}${path}`, { ...options, headers });
    if (response.status === 401) {
        goToLogin();
        throw new Error("Your login expired. Please log in again.");
    }
    return response;
}

async function errorMessage(response, fallback) {
    const result = await response.json().catch(() => ({}));
    return result.detail || fallback;
}

function formatDate(value) {
    return new Intl.DateTimeFormat(undefined, {
        month: "short",
        day: "numeric",
        year: "numeric",
    }).format(new Date(value));
}

function formatFileSize(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function renderDocument(item, archived) {
    const card = document.createElement("article");
    card.className = "document-card";

    const heading = document.createElement("div");
    heading.className = "document-card-heading";
    const title = document.createElement("h3");
    const titleButton = document.createElement("button");
    titleButton.type = "button";
    titleButton.className = "document-title-button";
    titleButton.textContent = item.title;
    titleButton.setAttribute("aria-label", `Preview ${item.title}`);
    titleButton.addEventListener("click", () => previewFile(item));
    title.append(titleButton);
    const status = document.createElement("span");
    status.className = `processing-badge ${item.processing_status}`;
    status.textContent =
        item.processing_status === "ready"
            ? "Ready"
            : item.processing_status === "queued"
                ? "Processing"
                : "Text unavailable";
    heading.append(title, status);

    const meta = document.createElement("p");
    meta.className = "document-meta";
    meta.textContent =
        `${item.file_type.toUpperCase()} · ${formatFileSize(item.file_size)} · Uploaded ${formatDate(item.uploaded_at)}`;

    const badges = document.createElement("div");
    badges.className = "document-badges";
    const category = document.createElement("span");
    category.className = "document-badge";
    category.textContent = categories[item.category] || categories.other_materials;
    badges.append(category);
    if (item.visibility && item.visibility !== "private") {
        const shared = document.createElement("span");
        shared.className = "document-badge shared";
        shared.textContent = item.visibility === "public" ? "Shared with everyone" : "Shared with friends";
        badges.append(shared);
    }
    if (item.folder) {
        const folder = document.createElement("span");
        folder.className = "document-badge";
        folder.textContent = item.folder;
        badges.append(folder);
    }

    card.append(heading, meta);
    if (item.description) {
        const description = document.createElement("p");
        description.className = "document-description";
        description.textContent = item.description;
        card.append(description);
    }
    card.append(badges);

    const actions = document.createElement("div");
    actions.className = "document-actions";
    actions.append(
        createActionButton("Preview", () => previewFile(item)),
        createActionButton("Download", () => downloadFile(item)),
        createActionButton(item.visibility && item.visibility !== "private" ? "Sharing" : "Share", () => {
            openEditDialog(item);
            document.querySelector("#edit-document-visibility").focus();
        }),
        ...(item.visibility && item.visibility !== "private"
            ? [createActionButton("Unshare", () => unshareFile(item))]
            : []),
        createActionButton("Edit", () => openEditDialog(item)),
        createActionButton(archived ? "Restore" : "Archive", () =>
            toggleArchive(item, !archived),
        ),
        createActionButton("Delete", () => deleteFile(item), "delete-document"),
    );
    card.append(actions);
    return card;
}

function createActionButton(label, action, className = "") {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    if (className) button.className = className;
    button.addEventListener("click", action);
    return button;
}

function currentDocumentQuery(archived) {
    const searchInput = document.querySelector(
        archived ? "#archive-search" : "#active-search",
    );
    const sortInput = document.querySelector(
        archived ? "#archive-sort" : "#active-sort",
    );
    const categoryInput = document.querySelector(
        archived ? "#archive-category" : "#active-category",
    );
    const [sortBy, sortOrder] = sortInput.value.split("-");
    const query = new URLSearchParams({
        archived: archived ? "archived" : "active",
        sort_by: sortBy,
        sort_order: sortOrder,
    });
    if (searchInput.value.trim()) query.set("search", searchInput.value.trim());
    if (categoryInput.value) query.set("category", categoryInput.value);
    return query;
}

async function loadDocuments(archived) {
    const container = archived ? archiveList : activeList;
    const query = currentDocumentQuery(archived);
    const response = await apiRequest(
        `/api/library/${subjectId}/documents?${query.toString()}`,
    );
    const result = await response.json().catch(() => []);
    if (!response.ok) {
        throw new Error(result.detail || "Could not load subject materials.");
    }
    container.replaceChildren();
    if (result.length === 0) {
        const filtered = query.has("search") || query.has("category");
        container.append(uiEmptyState({
            title: filtered ? "No matches" : archived ? "No archived materials" : "No materials yet",
            text: filtered
                ? "No materials match your search or category."
                : archived
                    ? "Materials you archive will be listed here."
                    : "Upload notes or references to begin.",
            className: "documents-empty",
        }));
        return result;
    }
    result.forEach((item) => {
        container.append(renderDocument(item, archived));
    });
    return result;
}

async function loadSubject() {
    const response = await apiRequest(`/api/library/${subjectId}`);
    const subject = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(subject.detail || "Could not load this subject library.");
    }
    document.title = `${subject.name} Library — Daymark`;
    document.querySelector("#breadcrumb-subject").textContent = subject.name;
    document.querySelector("#subject-name").textContent = subject.name;
    document.querySelector("#subject-description").textContent =
        [subject.code, subject.semester_name, subject.description].filter(Boolean).join(" · ") ||
        "Your notes and resources for this subject.";
    if (subject.semester_completed) {
        // Past courses are reached from Past Semesters, so lead back there.
        const back = document.querySelector(".library-back-link");
        if (back) {
            back.href = "past-semesters.html";
            back.textContent = "Past Semesters";
        }
        const crumb = document.querySelector(".breadcrumb a");
        if (crumb) {
            crumb.href = "past-semesters.html";
            crumb.textContent = "Past Semesters";
        }
    }
    document.querySelector("#recent-material").textContent =
        subject.recent_material || "No materials yet";
    document.querySelector("#document-count").textContent = subject.document_count;
    document.querySelector("#note-count").textContent = subject.note_count;

    const progressLabel = document.querySelector("#assessment-progress-label");
    const progressBar = document.querySelector("#assessment-progress");
    const progressTrack = progressBar.parentElement;
    const progress = subject.assessment_progress;
    progressLabel.textContent = progress === null ? "—" : `${Math.round(progress)}%`;
    progressBar.style.width = progress === null ? "0%" : `${progress}%`;
    if (progress !== null) {
        progressTrack.setAttribute("aria-valuenow", String(Math.round(progress)));
    } else {
        progressTrack.removeAttribute("aria-valuenow");
    }

    const assistantLink = document.querySelector("#open-subject-assistant");
    assistantLink.href =
        `assistant.html?subject_id=${encodeURIComponent(subjectId)}&new=1`;
    await Promise.all([loadDocuments(false), loadDocuments(true)]);
    pageMessage.textContent = "";
}

function openEditDialog(item) {
    document.querySelector("#edit-document-id").value = item.id;
    document.querySelector("#edit-document-title").value = item.title;
    document.querySelector("#edit-document-description").value =
        item.description || "";
    document.querySelector("#edit-document-category").value = item.category;
    document.querySelector("#edit-document-folder").value = item.folder || "";
    document.querySelector("#edit-document-visibility").value = item.visibility || "private";
    editDialog.showModal();
}

editForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const documentId = document.querySelector("#edit-document-id").value;
    const payload = {
        title: document.querySelector("#edit-document-title").value.trim(),
        description:
            document.querySelector("#edit-document-description").value.trim() || null,
        category: document.querySelector("#edit-document-category").value,
        folder: document.querySelector("#edit-document-folder").value.trim() || null,
        visibility: document.querySelector("#edit-document-visibility").value,
    };
    try {
        const response = await apiRequest(
            `/api/library/${subjectId}/documents/${documentId}`,
            { method: "PATCH", body: JSON.stringify(payload) },
        );
        if (!response.ok) {
            throw new Error(await errorMessage(response, "Could not update material."));
        }
        editDialog.close();
        await refreshLibrary();
        pageMessage.textContent = {
            private: "Material updated. Only you can see it.",
            friends: "Material updated and shared with your friends.",
            public: "Material updated and shared with everyone on Daymark.",
        }[payload.visibility];
    } catch (error) {
        pageMessage.textContent = error.message || "Could not update material.";
    }
});

document.querySelector("#cancel-document-edit").addEventListener("click", () => {
    editDialog.close();
});

async function toggleArchive(document, isArchived) {
    try {
        const response = await apiRequest(
            `/api/library/${subjectId}/documents/${document.id}`,
            {
                method: "PATCH",
                body: JSON.stringify({ is_archived: isArchived }),
            },
        );
        if (!response.ok) {
            throw new Error(await errorMessage(response, "Could not update archive."));
        }
        await refreshLibrary();
        pageMessage.textContent = isArchived
            ? "Material archived."
            : "Material restored to current materials.";
    } catch (error) {
        pageMessage.textContent = error.message || "Could not update archive.";
    }
}

async function unshareFile(document) {
    const confirmed = await confirmDelete({
        title: `Stop sharing “${document.title}”?`,
        description: "Nobody else will be able to see or download it, including students who saved it. It stays in your library, and you can share it again later.",
        confirmLabel: "Unshare",
        eyebrow: "UNSHARE",
    });
    if (!confirmed) return;
    try {
        const response = await apiRequest(
            `/api/library/${subjectId}/documents/${document.id}`,
            { method: "PATCH", body: JSON.stringify({ visibility: "private" }) },
        );
        if (!response.ok) {
            throw new Error(await errorMessage(response, "Could not unshare material."));
        }
        await refreshLibrary();
        pageMessage.textContent = `“${document.title}” is no longer shared. Only you can see it.`;
    } catch (error) {
        pageMessage.textContent = error.message || "Could not unshare material.";
    }
}

async function deleteFile(document) {
    const shared = document.visibility && document.visibility !== "private";
    const confirmed = await confirmDelete({
        title: `Delete “${document.title}”?`,
        description: shared
            ? "The file and its extracted text will be permanently deleted. It is shared, so the students you shared it with will lose access too."
            : "The file and its extracted text will be permanently deleted. This cannot be undone.",
        confirmLabel: "Delete material",
    });
    if (!confirmed) {
        pageMessage.textContent = `Delete cancelled. “${document.title}” was kept.`;
        return;
    }
    try {
        const response = await apiRequest(
            `/api/library/${subjectId}/documents/${document.id}`,
            { method: "DELETE" },
        );
        if (!response.ok) {
            throw new Error(await errorMessage(response, "Could not delete material."));
        }
        await refreshLibrary();
        pageMessage.textContent = "Material deleted.";
    } catch (error) {
        pageMessage.textContent = error.message || "Could not delete material.";
    }
}

async function fetchDocumentBlob(document, download = false) {
    const path =
        `/api/library/${subjectId}/documents/${document.id}/file` +
        (download ? "?download=true" : "");
    const response = await apiRequest(path);
    if (!response.ok) {
        throw new Error(await errorMessage(response, "Could not retrieve this file."));
    }
    return response.blob();
}

function triggerDownload(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function downloadFile(document) {
    try {
        triggerDownload(await fetchDocumentBlob(document, true), document.original_filename);
    } catch (error) {
        pageMessage.textContent = error.message || "Could not download this file.";
    }
}

async function previewFile(item) {
    previewDocument = item;
    previewTitle.textContent = item.title;
    previewBody.replaceChildren();
    previewDialog.showModal();
    try {
        if (item.file_type === "pdf" || ["png", "jpg", "jpeg"].includes(item.file_type)) {
            const blob = await fetchDocumentBlob(item);
            previewUrl = URL.createObjectURL(blob);
            if (item.file_type === "pdf") {
                const frame = document.createElement("iframe");
                frame.title = `${item.title} PDF preview`;
                frame.src = previewUrl;
                previewBody.append(frame);
            } else {
                const image = document.createElement("img");
                image.src = previewUrl;
                image.alt = item.title;
                previewBody.append(image);
            }
            return;
        }

        const response = await apiRequest(
            `/api/library/${subjectId}/documents/${item.id}/text`,
        );
        const result = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(result.detail || "Could not preview this file.");
        }
        const text = document.createElement("pre");
        text.textContent = result.text || "No text could be extracted from this document.";
        previewBody.append(text);
    } catch (error) {
        const message = document.createElement("p");
        message.className = "documents-empty";
        message.textContent = error.message || "Could not preview this file.";
        previewBody.append(message);
    }
}

document.querySelector("#preview-download").addEventListener("click", () => {
    if (previewDocument) downloadFile(previewDocument);
});

document.querySelector("#preview-open").addEventListener("click", async () => {
    if (!previewDocument) return;
    // Open the tab during the click so pop-up blockers allow it, then load the file.
    const tab = window.open("", "_blank");
    if (!tab) {
        pageMessage.textContent = "Allow pop-ups for this site to open files in a new tab.";
        return;
    }
    tab.opener = null;
    try {
        const blob = await fetchDocumentBlob(previewDocument);
        const url = URL.createObjectURL(blob);
        tab.location.href = url;
        window.setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (error) {
        tab.close();
        pageMessage.textContent = error.message || "Could not open this file.";
    }
});

function closePreview() {
    previewDialog.close();
    previewBody.replaceChildren();
    if (previewUrl) {
        URL.revokeObjectURL(previewUrl);
        previewUrl = null;
    }
    previewDocument = null;
}

document.querySelector("#close-preview").addEventListener("click", closePreview);
previewDialog.addEventListener("close", () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null;
    previewDocument = null;
});

async function refreshLibrary() {
    try {
        const [summaryResponse] = await Promise.all([
            apiRequest(`/api/library/${subjectId}`),
            loadDocuments(false),
            loadDocuments(true),
        ]);
        if (!summaryResponse.ok) {
            throw new Error(await errorMessage(summaryResponse, "Could not refresh library."));
        }
        const summary = await summaryResponse.json();
        document.querySelector("#document-count").textContent = summary.document_count;
        document.querySelector("#note-count").textContent = summary.note_count;
        document.querySelector("#recent-material").textContent =
            summary.recent_material || "No materials yet";
    } catch (error) {
        pageMessage.textContent = error.message || "Could not refresh library.";
    }
}

uploadForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const files = document.querySelector("#document-files").files;
    if (!files.length) {
        pageMessage.textContent = "Choose at least one file to upload.";
        return;
    }
    const payload = new FormData(uploadForm);
    uploadButton.disabled = true;
    uploadButton.textContent = "Uploading…";
    pageMessage.textContent = "";
    try {
        const response = await apiRequest(
            `/api/library/${subjectId}/documents`,
            { method: "POST", body: payload },
        );
        const result = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(result.detail || "Could not upload materials.");
        }
        uploadForm.reset();
        await refreshLibrary();
        pageMessage.textContent = `${result.length} material${result.length === 1 ? "" : "s"} uploaded.`;
    } catch (error) {
        pageMessage.textContent = error.message || "Could not upload materials.";
    } finally {
        uploadButton.disabled = false;
        uploadButton.textContent = "Upload materials";
    }
});

for (const archived of [false, true]) {
    const search = document.querySelector(
        archived ? "#archive-search" : "#active-search",
    );
    const sort = document.querySelector(
        archived ? "#archive-sort" : "#active-sort",
    );
    search.addEventListener("input", () => {
        window.clearTimeout(searchTimer);
        searchTimer = window.setTimeout(() => {
            loadDocuments(archived).catch((error) => {
                pageMessage.textContent = error.message;
            });
        }, 200);
    });
    const category = document.querySelector(
        archived ? "#archive-category" : "#active-category",
    );
    for (const control of [sort, category]) {
        control.addEventListener("change", () => {
            loadDocuments(archived).catch((error) => {
                pageMessage.textContent = error.message;
            });
        });
    }
}

async function loadProfile() {
    const response = await apiRequest("/api/auth/me");
    if (!response.ok) return;
    const user = await response.json().catch(() => null);
    if (!user || !user.full_name) return;
    document.querySelector("#user-initial").textContent =
        user.full_name.trim().charAt(0).toUpperCase();
    document.querySelector("#menu-user-name").textContent = user.full_name;
}

async function startSubjectLibrary() {
    if (!token) {
        goToLogin();
        return;
    }
    if (!Number.isInteger(subjectId) || subjectId <= 0) {
        pageMessage.textContent = "Choose a valid subject from My Library.";
        return;
    }
    loadProfile().catch(() => {});
    try {
        await loadSubject();
    } catch (error) {
        activeList.replaceChildren();
        archiveList.replaceChildren();
        pageMessage.textContent = error.message || "Could not load this subject library.";
    }
}

startSubjectLibrary();
