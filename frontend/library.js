"use strict";

const API_URL = window.APP_CONFIG.API_BASE_URL;
const token = sessionStorage.getItem("access_token");
const subjectGrid = document.querySelector("#library-subjects");
const pageMessage = document.querySelector("#page-message");
const uploadSection = document.querySelector("#quick-upload");
const uploadForm = document.querySelector("#quick-upload-form");
const uploadSubject = document.querySelector("#upload-subject");
const uploadFiles = document.querySelector("#upload-files");
const uploadDrop = document.querySelector("#upload-drop");
const uploadFileNames = document.querySelector("#upload-file-names");
const uploadButton = document.querySelector("#quick-upload-button");
const MAX_FILES = 8;
const ALLOWED_EXTENSIONS = [".pdf", ".docx", ".png", ".jpg", ".jpeg", ".txt"];

function goToLogin() {
    sessionStorage.removeItem("access_token");
    window.location.replace("login.html");
}

async function apiRequest(path, options = {}) {
    const response = await fetch(`${API_URL}${path}`, {
        ...options,
        headers: { Authorization: `Bearer ${token}`, ...options.headers },
    });
    if (response.status === 401) {
        goToLogin();
        throw new Error("Your login expired. Please log in again.");
    }
    return response;
}

function formatDate(value) {
    if (!value) return "No activity yet";
    return new Intl.DateTimeFormat(undefined, {
        month: "short",
        day: "numeric",
        year: "numeric",
    }).format(new Date(value));
}

function subjectLibraryUrl(subjectId) {
    return `subject-library.html?subject_id=${encodeURIComponent(subjectId)}`;
}

function showMessage(text, link = null) {
    pageMessage.replaceChildren(document.createTextNode(text));
    if (link) {
        const anchor = document.createElement("a");
        anchor.href = link.href;
        anchor.textContent = link.label;
        pageMessage.append(" ", anchor);
    }
}

function createCardLink(label, href, className = "") {
    const link = document.createElement("a");
    link.href = href;
    link.textContent = label;
    if (className) link.className = className;
    return link;
}

function createSubjectCard(subject) {
    const card = document.createElement("article");
    card.className = "library-card";

    const heading = document.createElement("div");
    heading.className = "library-card-heading";
    const titleGroup = document.createElement("div");
    const title = document.createElement("h2");
    const titleLink = createCardLink(subject.name, subjectLibraryUrl(subject.id));
    title.append(titleLink);
    titleGroup.append(title);
    if (subject.code) {
        const code = document.createElement("p");
        code.className = "library-card-code";
        code.textContent = subject.code;
        titleGroup.append(code);
    }
    heading.append(titleGroup);

    const stats = document.createElement("div");
    stats.className = "library-card-stats";
    for (const [label, value] of [
        ["Documents", subject.document_count],
        ["Notes", subject.note_count],
    ]) {
        const stat = document.createElement("div");
        stat.className = "library-card-stat";
        const count = document.createElement("strong");
        count.textContent = value;
        const name = document.createElement("span");
        name.textContent = label;
        stat.append(count, name);
        stats.append(stat);
    }

    const recent = document.createElement("p");
    recent.className = "library-card-recent";
    recent.textContent = subject.recent_material
        ? `Recently added: ${subject.recent_material}`
        : "No materials uploaded";

    const footer = document.createElement("div");
    footer.className = "library-card-footer";
    const activityLabel = document.createElement("span");
    activityLabel.textContent = "Last activity";
    const activityDate = document.createElement("time");
    activityDate.className = "library-card-date";
    if (subject.last_activity) {
        activityDate.dateTime = subject.last_activity;
    }
    activityDate.textContent = formatDate(subject.last_activity);
    footer.append(activityLabel, activityDate);

    const actions = document.createElement("div");
    actions.className = "library-card-actions";
    const uploadAction = document.createElement("button");
    uploadAction.type = "button";
    uploadAction.textContent = "Upload";
    uploadAction.setAttribute("aria-label", `Upload materials to ${subject.name}`);
    uploadAction.addEventListener("click", () => {
        uploadSubject.value = String(subject.id);
        uploadSection.scrollIntoView({ behavior: "smooth", block: "start" });
        uploadFiles.click();
    });
    actions.append(
        createCardLink("View materials", subjectLibraryUrl(subject.id), "primary"),
        uploadAction,
        createCardLink(
            "Ask AI",
            `assistant.html?subject_id=${encodeURIComponent(subject.id)}&new=1`,
        ),
    );

    card.append(heading, stats, recent, footer, actions);
    return card;
}

function selectedFilesLabel(files) {
    if (!files.length) return "or drag them here";
    if (files.length === 1) return files[0].name;
    return `${files.length} files selected`;
}

function updateSelectedFiles() {
    uploadFileNames.textContent = selectedFilesLabel(uploadFiles.files);
    uploadDrop.classList.toggle("has-files", uploadFiles.files.length > 0);
}

function validateFiles(files) {
    if (!files.length) return "Choose at least one file to upload.";
    if (files.length > MAX_FILES) return `Upload up to ${MAX_FILES} files at a time.`;
    const unsupported = Array.from(files).find((file) => {
        const name = file.name.toLowerCase();
        return !ALLOWED_EXTENSIONS.some((extension) => name.endsWith(extension));
    });
    if (unsupported) return `${unsupported.name} is not a supported file type.`;
    return "";
}

uploadFiles.addEventListener("change", updateSelectedFiles);

["dragenter", "dragover"].forEach((type) => {
    uploadDrop.addEventListener(type, (event) => {
        event.preventDefault();
        uploadDrop.classList.add("dragging");
    });
});
["dragleave", "drop"].forEach((type) => {
    uploadDrop.addEventListener(type, () => uploadDrop.classList.remove("dragging"));
});
uploadDrop.addEventListener("drop", (event) => {
    event.preventDefault();
    if (event.dataTransfer && event.dataTransfer.files.length) {
        uploadFiles.files = event.dataTransfer.files;
        updateSelectedFiles();
    }
});

uploadForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const subjectId = uploadSubject.value;
    const problem = validateFiles(uploadFiles.files);
    if (problem) {
        showMessage(problem);
        return;
    }
    const payload = new FormData();
    Array.from(uploadFiles.files).forEach((file) => payload.append("files", file));
    payload.append("category", document.querySelector("#upload-category").value);
    const folder = document.querySelector("#upload-folder").value.trim();
    if (folder) payload.append("folder", folder);

    uploadButton.disabled = true;
    uploadButton.textContent = "Uploading…";
    showMessage("");
    try {
        const response = await apiRequest(
            `/api/library/${encodeURIComponent(subjectId)}/documents`,
            { method: "POST", body: payload },
        );
        const result = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(result.detail || "Could not upload materials.");
        }
        uploadForm.reset();
        uploadSubject.value = subjectId;
        updateSelectedFiles();
        await loadLibrary();
        const subjectName = uploadSubject.selectedOptions[0]?.textContent || "the course";
        showMessage(
            `${result.length} file${result.length === 1 ? "" : "s"} uploaded to ${subjectName}.`,
            { href: subjectLibraryUrl(subjectId), label: "View materials" },
        );
    } catch (error) {
        showMessage(error.message || "Could not upload materials.");
    } finally {
        uploadButton.disabled = false;
        uploadButton.textContent = "Upload";
    }
});

function renderUploadSubjects(subjects) {
    const previous = uploadSubject.value;
    uploadSubject.replaceChildren();
    subjects.forEach((subject) => {
        const option = document.createElement("option");
        option.value = String(subject.id);
        option.textContent = subject.code ? `${subject.name} (${subject.code})` : subject.name;
        uploadSubject.append(option);
    });
    if (subjects.some((subject) => String(subject.id) === previous)) {
        uploadSubject.value = previous;
    }
    uploadSection.hidden = subjects.length === 0;
}

async function loadLibrary() {
    const response = await apiRequest("/api/library");
    const result = await response.json().catch(() => []);
    if (!response.ok) {
        throw new Error(result.detail || "Could not load your library.");
    }
    renderUploadSubjects(result);
    subjectGrid.replaceChildren();
    if (result.length === 0) {
        subjectGrid.append(uiEmptyState({
            title: "Your library is empty",
            text: "Create a course to start your library.",
            icon: "library",
            action: createCardLink("Go to My Courses", "courses.html", "btn"),
            className: "library-empty",
        }));
    } else {
        result.forEach((subject) => subjectGrid.append(createSubjectCard(subject)));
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

async function startLibrary() {
    if (!token) {
        goToLogin();
        return;
    }
    loadProfile().catch(() => {});
    try {
        await loadLibrary();
        showMessage("");
    } catch (error) {
        subjectGrid.replaceChildren();
        showMessage(error.message || "Could not load your library.");
    }
}

startLibrary();
