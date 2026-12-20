"use strict";

const pastList = document.querySelector("#past-list");
const semesterCount = document.querySelector("#semester-count");

const VISIBILITY_OPTIONS = [
    ["", "Choose…"],
    ["private", "Only me (unshare)"],
    ["friends", "My friends"],
    ["public", "Everyone on Daymark"],
];

const VISIBILITY_DONE = {
    private: "made private",
    friends: "shared with your friends",
    public: "shared with everyone",
};

function formatMarks(value) {
    return Number(value).toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function formatDate(value) {
    return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" })
        .format(new Date(value));
}

// A select plus button that sets who can see all materials of a course or semester.
function sharingControl(label, path, describe, materialCount) {
    const form = el("form", "sharing-control");
    const select = el("select");
    select.setAttribute("aria-label", label);
    VISIBILITY_OPTIONS.forEach(([value, text]) => {
        const option = el("option", "", text);
        option.value = value;
        select.append(option);
    });
    const apply = el("button", "btn", "Apply");
    apply.type = "submit";
    if (!materialCount) {
        select.disabled = true;
        apply.disabled = true;
        form.title = "No materials to share yet";
    }
    form.append(el("span", "sharing-label", label), select, apply);
    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (!select.value) {
            setPageMessage("Choose who can see the materials first.", true);
            select.focus();
            return;
        }
        if (select.value === "private") {
            const confirmed = await confirmDelete({
                title: `Unshare all materials in ${describe}?`,
                description: "Nobody else will be able to see or download them, including students who saved them. They stay in your library, and you can share them again later.",
                confirmLabel: "Unshare all",
                eyebrow: "UNSHARE",
            });
            if (!confirmed) return;
        }
        apply.disabled = true;
        try {
            const result = await apiJson(path, {
                method: "PUT",
                body: JSON.stringify({ visibility: select.value }),
            }, "Could not update sharing.");
            setPageMessage(`${result.updated} material${result.updated === 1 ? "" : "s"} in ${describe} ${VISIBILITY_DONE[select.value]}.`);
            await load();
        } catch (error) {
            setPageMessage(error.message, true);
            apply.disabled = false;
        }
    });
    return form;
}

function courseRow(course) {
    const row = el("article", "past-course");

    const info = el("div", "past-course-info");
    const title = el("h3", "", course.name);
    const meta = el("p", "past-course-meta",
        [course.code, `${course.assessments.length} assessments`].filter(Boolean).join(" · "));
    info.append(title, meta);

    const score = el("div", "past-course-score");
    if (course.graded_max_marks > 0) {
        const percent = (course.earned_marks / course.graded_max_marks) * 100;
        score.append(
            el("strong", "", `${percent.toFixed(1)}%`),
            el("span", "", `${formatMarks(course.earned_marks)} / ${formatMarks(course.graded_max_marks)} marks`),
        );
    } else {
        score.append(el("strong", "", "—"), el("span", "", "No marks recorded"));
    }

    const materials = el("div", "past-course-materials");
    materials.append(
        el("strong", "", `${course.document_count} material${course.document_count === 1 ? "" : "s"}`),
        el("span", "", course.shared_document_count
            ? `${course.shared_document_count} shared`
            : "None shared"),
    );

    const links = el("div", "past-course-links");
    for (const [label, href] of [
        ["Open materials", `subject-library.html?subject_id=${encodeURIComponent(course.id)}`],
        ["Ask AI", `assistant.html?subject_id=${encodeURIComponent(course.id)}&new=1`],
    ]) {
        const link = el("a", "btn", label);
        link.href = href;
        link.setAttribute("aria-label", `${label}: ${course.name}`);
        links.append(link);
    }

    const sharing = sharingControl(
        `Share ${course.name} materials with`,
        `/api/subjects/${course.id}/sharing`,
        course.name,
        course.document_count,
    );
    sharing.querySelector(".sharing-label").textContent = "Share with";

    row.append(info, score, materials, links, sharing);
    return row;
}

function semesterSection(semester) {
    const section = el("section", "panel past-semester");
    section.setAttribute("aria-label", semester.name);

    const header = el("header", "past-semester-header");
    const titleBox = el("div");
    titleBox.append(
        el("h2", "", semester.name),
        el("p", "", `${semester.courses.length} course${semester.courses.length === 1 ? "" : "s"}` +
            (semester.completed_at ? ` · Completed ${formatDate(semester.completed_at)}` : "")),
    );

    const actions = el("div", "past-semester-actions");
    const totalMaterials = semester.courses.reduce((sum, course) => sum + course.document_count, 0);
    const shareAll = sharingControl(
        `Share all ${semester.name} materials with`,
        `/api/semesters/${semester.id}/sharing`,
        semester.name,
        totalMaterials,
    );
    shareAll.querySelector(".sharing-label").textContent = "Share all materials with";
    const reopen = button("Reopen semester", async (event) => {
        const target = event.currentTarget;
        target.disabled = true;
        try {
            await apiJson(`/api/semesters/${semester.id}`, {
                method: "PATCH",
                body: JSON.stringify({ is_completed: false }),
            }, "Could not reopen the semester.");
            setPageMessage(`${semester.name} reopened. Its courses are back in My Courses.`);
            await load();
        } catch (error) {
            setPageMessage(error.message, true);
            target.disabled = false;
        }
    }, { icon: "undo" });
    actions.append(shareAll, reopen);

    header.append(titleBox, actions);
    section.append(header);

    if (!semester.courses.length) {
        section.append(el("p", "field-help", "This semester has no courses."));
    }
    semester.courses.forEach((course) => section.append(courseRow(course)));
    return section;
}

async function load() {
    try {
        const semesters = await apiJson("/api/semesters/past", {}, "Could not load past semesters.");
        semesterCount.textContent = `${semesters.length} semester${semesters.length === 1 ? "" : "s"}`;
        if (!semesters.length) {
            const link = el("a", "btn primary", "Go to My Courses");
            link.href = "courses.html";
            pastList.replaceChildren(uiEmptyState({
                title: "No completed semesters yet",
                text: "When a semester ends, choose “Mark semester completed” in My Courses. Its courses and materials will be kept here.",
                icon: "archive",
                action: link,
            }));
            return;
        }
        pastList.replaceChildren(...semesters.map(semesterSection));
    } catch (error) {
        pastList.replaceChildren(uiEmptyState({ title: "Could not load past semesters", text: error.message }));
    }
}

(async function start() {
    try {
        await loadShellUser();
    } catch (error) {
        setPageMessage(error.message, true);
        return;
    }
    await load();
})();
