"use strict";

const API_URL = window.APP_CONFIG.API_BASE_URL;
const token = sessionStorage.getItem("access_token");

const pageMessage = document.querySelector("#page-message");
const subjectForm = document.querySelector("#subject-form");
const quizCountInput = document.querySelector("#quiz-count");
const quizMarksFields = document.querySelector("#quiz-marks-fields");
const subjectsList = document.querySelector("#subjects-list");
const subjectCount = document.querySelector("#subject-count");

const deleteSubjectDialog = document.querySelector("#delete-subject-dialog");
const deleteSubjectDescription = document.querySelector(
    "#delete-subject-description",
);
const subjectDeleteCountdown = document.querySelector(
    "#subject-delete-countdown",
);
const confirmSubjectDeleteButton = document.querySelector(
    "#confirm-subject-delete",
);
const cancelSubjectDeleteButton = document.querySelector(
    "#cancel-subject-delete",
);

let subjectDeleteTimer = null;
let finishSubjectDeletePrompt = null;

function goToLogin() {
    sessionStorage.removeItem("access_token");
    window.location.replace("login.html");
}

async function apiRequest(path, options = {}) {
    const response = await fetch(`${API_URL}${path}`, {
        ...options,
        headers: {
            ...(options.body ? { "Content-Type": "application/json" } : {}),
            Authorization: `Bearer ${token}`,
            ...options.headers,
        },
    });

    if (response.status === 401) {
        goToLogin();
        throw new Error("Your login expired. Please log in again.");
    }

    return response;
}

async function getErrorMessage(response, fallback) {
    const result = await response.json().catch(() => ({}));
    return result.detail || fallback;
}

function addQuizMarkFields() {
    const quizCount = Number(quizCountInput.value);
    quizMarksFields.replaceChildren();

    if (!Number.isInteger(quizCount) || quizCount < 0 || quizCount > 50) {
        return;
    }

    for (let index = 1; index <= quizCount; index += 1) {
        const field = document.createElement("div");
        field.className = "field";

        const label = document.createElement("label");
        label.htmlFor = `quiz-max-${index}`;
        label.textContent = `Quiz ${index} total marks`;

        const input = document.createElement("input");
        input.id = `quiz-max-${index}`;
        input.name = "quiz_max_marks";
        input.type = "number";
        input.min = "0.01";
        input.step = "0.01";
        input.placeholder = "e.g. 10";
        input.required = true;

        field.append(label, input);
        quizMarksFields.append(field);
    }
}

function formatMarks(value) {
    return Number(value).toLocaleString(undefined, {
        maximumFractionDigits: 2,
    });
}

function createAssessmentRow(subject, assessment) {
    const row = document.createElement("div");
    row.className = "assessment-row";

    const name = document.createElement("span");
    name.className = "assessment-name";
    name.textContent = assessment.title;

    const maximum = document.createElement("span");
    maximum.className = "assessment-max";
    maximum.textContent = `Out of ${formatMarks(assessment.max_marks)}`;

    const scoreInput = document.createElement("input");
    scoreInput.className = "assessment-score-input";
    scoreInput.type = "number";
    scoreInput.min = "0";
    scoreInput.max = String(assessment.max_marks);
    scoreInput.step = "0.01";
    scoreInput.placeholder = "Enter earned marks";
    scoreInput.value =
        assessment.obtained_marks === null ? "" : assessment.obtained_marks;
    scoreInput.setAttribute(
        "aria-label",
        `${assessment.title} marks earned, out of ${assessment.max_marks}`,
    );

    const saveButton = document.createElement("button");
    saveButton.className = "save-score-button";
    saveButton.type = "button";
    saveButton.textContent = "Save marks";

    scoreInput.addEventListener("input", () => {
        saveButton.textContent =
            scoreInput.value === "" && assessment.obtained_marks !== null
                ? "Clear marks"
                : "Save marks";
    });

    saveButton.addEventListener("click", async () => {
        const clearingScore = scoreInput.value === "";
        const score = Number(scoreInput.value);

        if (clearingScore && assessment.obtained_marks === null) {
            pageMessage.textContent = `No marks recorded for ${assessment.title}.`;
            return;
        }

        if (!clearingScore && (score < 0 || score > assessment.max_marks)) {
            pageMessage.textContent =
                `Enter a score between 0 and ${formatMarks(assessment.max_marks)} for ${assessment.title}.`;
            scoreInput.focus();
            return;
        }

        saveButton.disabled = true;
        saveButton.textContent = "Saving…";

        try {
            const response = await apiRequest(
                `/api/subjects/${subject.id}/assessments/${assessment.id}`,
                {
                    method: "PATCH",
                    body: JSON.stringify({
                        obtained_marks: clearingScore ? null : score,
                    }),
                },
            );

            if (!response.ok) {
                throw new Error(
                    await getErrorMessage(response, "Could not save those marks."),
                );
            }

            pageMessage.textContent = clearingScore
                ? `Marks cleared for ${assessment.title}.`
                : `Marks saved for ${assessment.title}.`;
            await loadSubjects();
        } catch (error) {
            pageMessage.textContent = error.message;
        } finally {
            saveButton.disabled = false;
            saveButton.textContent =
                scoreInput.value === "" && assessment.obtained_marks !== null
                    ? "Clear marks"
                    : "Save marks";
        }
    });

    row.append(name, maximum, createDateInput(subject, assessment), scoreInput, saveButton);
    return row;
}

function formatLongDate(value) {
    const [year, month, day] = value.split("-").map(Number);
    return new Intl.DateTimeFormat(undefined, {
        weekday: "short",
        month: "short",
        day: "numeric",
        year: "numeric",
    }).format(new Date(year, month - 1, day));
}

// The date saves as soon as it is picked, so it shows on the calendar
// without a separate save step. Clearing the field removes the date.
function createDateInput(subject, assessment) {
    const dateInput = document.createElement("input");
    dateInput.className = "assessment-date-input";
    dateInput.type = "date";
    dateInput.value = assessment.scheduled_date || "";
    dateInput.title = "Date of this assessment (shown on your calendar)";
    dateInput.setAttribute("aria-label", `${assessment.title} date`);

    dateInput.addEventListener("change", async () => {
        const newDate = dateInput.value || null;
        if (newDate === (assessment.scheduled_date || null)) return;

        dateInput.disabled = true;
        try {
            const response = await apiRequest(
                `/api/subjects/${subject.id}/assessments/${assessment.id}`,
                {
                    method: "PATCH",
                    body: JSON.stringify({ scheduled_date: newDate }),
                },
            );

            if (!response.ok) {
                throw new Error(
                    await getErrorMessage(response, "Could not save that date."),
                );
            }

            assessment.scheduled_date = newDate;
            pageMessage.textContent = newDate
                ? `${subject.name} ${assessment.title} set for ${formatLongDate(newDate)}. It now shows on your calendar.`
                : `Date removed for ${subject.name} ${assessment.title}.`;
        } catch (error) {
            dateInput.value = assessment.scheduled_date || "";
            pageMessage.textContent = error.message;
        } finally {
            dateInput.disabled = false;
        }
    });

    return dateInput;
}

function createSubjectCard(subject, { needsSemester = false } = {}) {
    const card = document.createElement("article");
    card.className = "subject-card";

    const heading = document.createElement("div");
    heading.className = "subject-card-heading";

    const titleGroup = document.createElement("div");
    titleGroup.className = "subject-card-title";

    const title = document.createElement("h3");
    title.textContent = subject.name;

    const detail = document.createElement("p");
    detail.textContent =
        `${subject.code ? `${subject.code} · ` : ""}${subject.expected_quiz_count} ${subject.expected_quiz_count === 1 ? "quiz" : "quizzes"} · ${subject.assessments.length} assessments`;

    titleGroup.append(title, detail);
    if (subject.description) {
        const description = document.createElement("p");
        description.textContent = subject.description;
        titleGroup.append(description);
    }

    const total = document.createElement("span");
    total.className = "subject-total";
    total.textContent = `${formatMarks(subject.total_max_marks)} total marks`;

    const removeButton = document.createElement("button");
    removeButton.className = "remove-subject-button";
    removeButton.type = "button";
    removeButton.textContent = "Remove course";
    removeButton.setAttribute("aria-label", `Remove course ${subject.name}`);
    removeButton.addEventListener("click", () => removeSubject(subject));

    heading.append(titleGroup, total, removeButton);

    const links = document.createElement("div");
    links.className = "subject-card-links";
    for (const [label, href] of [
        ["Materials", `subject-library.html?subject_id=${encodeURIComponent(subject.id)}`],
        ["Ask AI", `assistant.html?subject_id=${encodeURIComponent(subject.id)}&new=1`],
    ]) {
        const link = document.createElement("a");
        link.href = href;
        link.textContent = label;
        link.setAttribute("aria-label", `${label}: ${subject.name}`);
        links.append(link);
    }

    const assessmentList = document.createElement("div");
    assessmentList.className = "assessment-list";

    for (const assessment of subject.assessments) {
        assessmentList.append(createAssessmentRow(subject, assessment));
    }

    titleGroup.append(links);
    if (needsSemester) titleGroup.append(createSemesterPicker(subject));
    card.append(heading, assessmentList);
    return card;
}

function finishSubjectDeleteConfirmation(confirmed) {
    if (subjectDeleteTimer !== null) {
        window.clearInterval(subjectDeleteTimer);
        subjectDeleteTimer = null;
    }

    if (deleteSubjectDialog.open) {
        deleteSubjectDialog.close();
    }

    const finish = finishSubjectDeletePrompt;
    finishSubjectDeletePrompt = null;

    if (finish) {
        finish(confirmed);
    }
}

function askToRemoveSubject(subjectName) {
    return new Promise((resolve) => {
        finishSubjectDeletePrompt = resolve;
        deleteSubjectDescription.textContent =
            `“${subjectName}” and its assessment marks will be deleted.`;

        let secondsLeft = 10;
        subjectDeleteCountdown.textContent = secondsLeft;
        deleteSubjectDialog.showModal();

        subjectDeleteTimer = window.setInterval(() => {
            secondsLeft -= 1;
            subjectDeleteCountdown.textContent = secondsLeft;

            if (secondsLeft <= 0) {
                finishSubjectDeleteConfirmation(false);
            }
        }, 1000);
    });
}

confirmSubjectDeleteButton.addEventListener("click", () => {
    finishSubjectDeleteConfirmation(true);
});

cancelSubjectDeleteButton.addEventListener("click", () => {
    finishSubjectDeleteConfirmation(false);
});

deleteSubjectDialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    finishSubjectDeleteConfirmation(false);
});

deleteSubjectDialog.addEventListener("click", (event) => {
    if (event.target === deleteSubjectDialog) {
        finishSubjectDeleteConfirmation(false);
    }
});

async function removeSubject(subject) {
    const confirmed = await askToRemoveSubject(subject.name);

    if (!confirmed) {
        pageMessage.textContent = "Course removal cancelled. No changes were made.";
        return;
    }

    try {
        const response = await apiRequest(`/api/subjects/${subject.id}`, {
            method: "DELETE",
        });

        if (!response.ok) {
            throw new Error(
                await getErrorMessage(response, "Could not remove the course."),
            );
        }

        pageMessage.textContent = "Course and its marks removed.";
        await loadSubjects();
    } catch (error) {
        pageMessage.textContent = error.message;
    }
}

async function loadProfile() {
    const response = await apiRequest("/api/auth/me");

    if (!response.ok) {
        throw new Error("Could not load your profile.");
    }

    const user = await response.json();

    document.querySelector("#user-initial").textContent =
        user.full_name.trim().charAt(0).toUpperCase();
    document.querySelector("#menu-user-name").textContent = user.full_name;
}

async function loadSubjects() {
    const response = await apiRequest("/api/subjects");

    if (!response.ok) {
        throw new Error(
            await getErrorMessage(response, "Could not load your courses."),
        );
    }

    const subjects = await response.json();
    await loadSemesterOptions();
    subjectsList.replaceChildren();

    subjectCount.textContent =
        `${subjects.length} ${subjects.length === 1 ? "course" : "courses"}`;

    if (subjects.length === 0) {
        subjectsList.append(uiEmptyState({
            title: "No current courses",
            text: "Use the form above to set up a course. Finished semesters are in Past Semesters.",
            icon: "courses",
            className: "subjects-empty",
        }));
        return;
    }

    // One group per semester, newest semester first; courses created before
    // semesters existed go last until the student assigns them one.
    const groups = new Map();
    for (const semester of currentSemesters) groups.set(semester.id, { semester, courses: [] });
    const unassigned = [];
    for (const subject of subjects) {
        if (subject.semester_id && groups.has(subject.semester_id)) {
            groups.get(subject.semester_id).courses.push(subject);
        } else {
            unassigned.push(subject);
        }
    }

    for (const { semester, courses } of groups.values()) {
        if (courses.length) subjectsList.append(createSemesterGroup(semester, courses));
    }
    if (unassigned.length) subjectsList.append(createSemesterGroup(null, unassigned));
}

let currentSemesters = [];

async function loadSemesterOptions() {
    const response = await apiRequest("/api/semesters");
    if (!response.ok) return;
    currentSemesters = (await response.json()).filter((semester) => !semester.is_completed);
    const options = document.querySelector("#semester-options");
    options.replaceChildren(...currentSemesters.map((semester) => {
        const option = document.createElement("option");
        option.value = semester.name;
        return option;
    }));
    const semesterInput = document.querySelector("#subject-semester");
    if (!semesterInput.value && currentSemesters.length) {
        semesterInput.value = currentSemesters[0].name;
    }
}

function createSemesterGroup(semester, courses) {
    const group = document.createElement("section");
    group.className = "semester-group";

    const header = document.createElement("header");
    header.className = "semester-header";
    const titleBox = document.createElement("div");
    const title = document.createElement("h3");
    title.textContent = semester ? semester.name : "No semester yet";
    const detail = document.createElement("p");
    detail.textContent = semester
        ? `${courses.length} ${courses.length === 1 ? "course" : "courses"}`
        : "Set a semester on each course below so it can be completed later.";
    titleBox.append(title, detail);
    header.append(titleBox);

    if (semester) {
        const complete = document.createElement("button");
        complete.type = "button";
        complete.className = "btn";
        complete.append(uiIcon("check"), "Mark semester completed");
        complete.addEventListener("click", () => completeSemester(semester));
        header.append(complete);
    }

    group.append(header);
    for (const subject of courses) {
        group.append(createSubjectCard(subject, { needsSemester: !semester }));
    }
    return group;
}

function confirmCompletion(semester) {
    return new Promise((resolve) => {
        const dialog = document.createElement("dialog");
        dialog.className = "delete-dialog";
        dialog.setAttribute("aria-labelledby", "complete-semester-title");
        dialog.innerHTML = `
            <div class="delete-dialog-content">
                <p class="eyebrow">COMPLETE SEMESTER</p>
                <h2 id="complete-semester-title"></h2>
                <p class="delete-dialog-description">Its courses, marks, and materials move to Past Semesters. Nothing is deleted, and you can reopen the semester at any time.</p>
                <div class="delete-dialog-actions">
                    <button class="cancel-button" type="button" value="cancel">Cancel</button>
                    <button class="btn primary" type="button" value="confirm">Mark completed</button>
                </div>
            </div>`;
        dialog.querySelector("h2").textContent = `Finish ${semester.name}?`;
        const finish = (confirmed) => {
            dialog.close();
            dialog.remove();
            resolve(confirmed);
        };
        dialog.querySelector('[value="cancel"]').addEventListener("click", () => finish(false));
        dialog.querySelector('[value="confirm"]').addEventListener("click", () => finish(true));
        dialog.addEventListener("cancel", (event) => {
            event.preventDefault();
            finish(false);
        });
        document.body.append(dialog);
        dialog.showModal();
    });
}

async function completeSemester(semester) {
    if (!(await confirmCompletion(semester))) return;
    try {
        const response = await apiRequest(`/api/semesters/${semester.id}`, {
            method: "PATCH",
            body: JSON.stringify({ is_completed: true }),
        });
        if (!response.ok) {
            throw new Error(await getErrorMessage(response, "Could not complete the semester."));
        }
        pageMessage.innerHTML = "";
        pageMessage.append(
            `${semester.name} completed. Its courses and materials are now in `,
            Object.assign(document.createElement("a"), {
                href: "past-semesters.html",
                textContent: "Past Semesters",
            }),
            ".",
        );
        document.querySelector("#subject-semester").value = "";
        await loadSubjects();
    } catch (error) {
        pageMessage.textContent = error.message;
    }
}

function createSemesterPicker(subject) {
    const form = document.createElement("form");
    form.className = "semester-picker";
    const input = document.createElement("input");
    input.type = "text";
    input.maxLength = 60;
    input.required = true;
    input.placeholder = "e.g. Fall 2026";
    input.setAttribute("list", "semester-options");
    input.setAttribute("aria-label", `Semester for ${subject.name}`);
    const save = document.createElement("button");
    save.type = "submit";
    save.className = "save-score-button";
    save.textContent = "Set semester";
    form.append(input, save);
    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        save.disabled = true;
        try {
            const response = await apiRequest(`/api/subjects/${subject.id}`, {
                method: "PATCH",
                body: JSON.stringify({ semester: input.value.trim() }),
            });
            if (!response.ok) {
                throw new Error(await getErrorMessage(response, "Could not set the semester."));
            }
            pageMessage.textContent = `${subject.name} added to ${input.value.trim()}.`;
            await loadSubjects();
        } catch (error) {
            pageMessage.textContent = error.message;
            save.disabled = false;
        }
    });
    return form;
}

quizCountInput.addEventListener("input", addQuizMarkFields);

subjectForm.addEventListener("submit", async (event) => {
    event.preventDefault();

    const formData = new FormData(subjectForm);
    const quizInputs = [
        ...quizMarksFields.querySelectorAll('input[name="quiz_max_marks"]'),
    ];

    const subjectData = {
        name: formData.get("name").trim(),
        code: formData.get("code").trim() || null,
        description: formData.get("description").trim() || null,
        quizzes: quizInputs.map((input) => ({
            max_marks: Number(input.value),
        })),
        midterm_max_marks: Number(formData.get("midterm_max_marks")),
        final_max_marks: Number(formData.get("final_max_marks")),
        semester: formData.get("semester").trim(),
    };

    const submitButton = subjectForm.querySelector('button[type="submit"]');
    submitButton.disabled = true;
    submitButton.textContent = "Creating course…";

    try {
        const response = await apiRequest("/api/subjects", {
            method: "POST",
            body: JSON.stringify(subjectData),
        });

        if (!response.ok) {
            throw new Error(
                await getErrorMessage(response, "Could not create the course."),
            );
        }

        const semesterName = subjectData.semester;
        subjectForm.reset();
        document.querySelector("#subject-semester").value = semesterName;
        quizMarksFields.replaceChildren();
        pageMessage.textContent =
            "Course created. Add quiz and exam dates below to see them on your calendar, and enter marks as you receive them.";
        await loadSubjects();
    } catch (error) {
        pageMessage.textContent = error.message;
    } finally {
        submitButton.disabled = false;
        submitButton.innerHTML =
            "Create course";
    }
});

async function startCoursesPage() {
    if (!token) {
        goToLogin();
        return;
    }

    try {
        pageMessage.textContent = "Loading your courses…";
        await loadProfile();
        await loadSubjects();
        pageMessage.textContent = "";
    } catch (error) {
        subjectsList.replaceChildren();
        pageMessage.textContent = error.message;
    }
}

startCoursesPage();