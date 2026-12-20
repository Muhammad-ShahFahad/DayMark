"use strict";

const hero = document.querySelector("#profile-hero");
const editSection = document.querySelector("#profile-edit");
const profileForm = document.querySelector("#profile-form");
const requestedUsername = new URLSearchParams(location.search).get("u");

let myProfile = null;

function setBreadcrumb(text) {
    const crumb = document.querySelector(".breadcrumb [aria-current]");
    if (crumb) crumb.textContent = text;
    document.title = `${text} — Daymark`;
}

function renderHero(profile) {
    const isSelf = profile.relationship === "self";
    const wrapper = el("div", "profile-hero");
    const text = el("div", "profile-hero-text");
    text.append(el("h1", "", profile.full_name), el("span", "profile-handle", `@${profile.username}`));

    const where = [profile.program, profile.university].filter(Boolean).join(" · ");
    if (where) text.append(el("span", "person-meta", where));
    if (profile.bio) text.append(el("p", "profile-bio", profile.bio));

    const facts = el("p", "profile-facts");
    const friendsFact = el("span");
    friendsFact.append(el("strong", "", String(profile.friend_count)),
        ` friend${profile.friend_count === 1 ? "" : "s"}`);
    facts.append(friendsFact);
    if (!isSelf && profile.mutual_friend_count) {
        const mutual = el("span");
        mutual.append(el("strong", "", String(profile.mutual_friend_count)), " mutual");
        facts.append(mutual);
    }
    const label = relationshipLabel(profile.relationship);
    if (label && profile.relationship !== "request_received") {
        facts.append(el("span", `badge${profile.relationship === "friends" ? " success" : ""}`, label));
    }
    text.append(facts);

    if (!profile.full_view) {
        const locked = el("p", "profile-locked", "This profile is visible to friends only.");
        text.append(locked);
    }

    const actions = el("div", "profile-hero-actions");
    if (isSelf) {
        actions.append(button("Edit profile", () => toggleEdit(true), { className: "btn primary", icon: "edit" }));
    } else {
        actions.append(...relationshipButtons(profile, load));
        if (profile.relationship !== "blocked") {
            actions.append(button("Block", async (event) => {
                const target = event.currentTarget;
                const confirmed = await confirmDelete({
                    title: `Block ${profile.full_name}?`,
                    description: "They won’t be able to find you, see your profile or your shared materials, and you’ll stop being friends. You can unblock them later from Friends.",
                    confirmLabel: "Block",
                    eyebrow: "BLOCK STUDENT",
                });
                if (!confirmed) return;
                target.disabled = true;
                try {
                    await friendActions.block(profile.username);
                    setPageMessage(`${profile.full_name} was blocked.`);
                    await load();
                } catch (error) {
                    setPageMessage(error.message, true);
                    target.disabled = false;
                }
            }, { icon: "ban" }));
        }
        actions.append(button("Report", () => openReportDialog("user", profile.username, profile.full_name),
            { icon: "flag" }));
    }

    const picture = avatar(profile.full_name, "large", profile.avatar_url);
    wrapper.append(isSelf ? avatarEditor(profile, picture) : picture, text, actions);
    hero.replaceChildren(wrapper);
}

const MAX_PICTURE_BYTES = 5 * 1024 * 1024;

// The student's own picture with Upload/Change and Remove buttons.
function avatarEditor(profile, picture) {
    const editor = el("div", "avatar-editor");
    const input = el("input");
    input.type = "file";
    input.accept = "image/jpeg,image/png,image/webp";
    input.hidden = true;
    input.setAttribute("aria-label", "Choose a profile picture");

    const actions = el("div", "avatar-editor-actions");
    const choose = button(profile.avatar_url ? "Change photo" : "Upload photo",
        () => input.click(), { className: "icon-text-button", icon: "upload" });
    actions.append(choose);

    if (profile.avatar_url) {
        actions.append(button("Remove", async (event) => {
            const target = event.currentTarget;
            const confirmed = await confirmDelete({
                title: "Remove your profile photo?",
                description: "Your photo will be deleted and your initials will show instead. You can upload a new one anytime.",
                confirmLabel: "Remove photo",
                eyebrow: "REMOVE PHOTO",
            });
            if (!confirmed) return;
            target.disabled = true;
            try {
                await apiJson("/api/social/profile/avatar", { method: "DELETE" },
                    "Could not remove your photo.");
                setPageMessage("Profile photo removed.");
                await load();
                refreshSidebarAvatar();
            } catch (error) {
                setPageMessage(error.message, true);
                target.disabled = false;
            }
        }, { className: "icon-text-button subtle", icon: "trash" }));
    }

    input.addEventListener("change", async () => {
        const file = input.files[0];
        input.value = "";
        if (!file) return;
        if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
            setPageMessage("Choose a JPG, PNG, or WebP image.", true);
            return;
        }
        if (file.size > MAX_PICTURE_BYTES) {
            setPageMessage("Profile photos must be 5 MB or smaller.", true);
            return;
        }
        choose.disabled = true;
        setPageMessage("Uploading your photo…");
        try {
            const body = new FormData();
            body.append("file", file);
            const response = await apiRequest("/api/social/profile/avatar", { method: "PUT", body });
            if (!response.ok) throw new Error(await errorMessage(response, "Could not upload your photo."));
            setPageMessage("Profile photo updated.");
            await load();
            refreshSidebarAvatar();
        } catch (error) {
            setPageMessage(error.message, true);
            choose.disabled = false;
        }
    });

    editor.append(picture, actions, input);
    return editor;
}

function renderCourses(profile) {
    const section = document.querySelector("#profile-courses");
    section.hidden = !profile.full_view || profile.courses.length === 0;
    const list = document.querySelector("#profile-courses-list");
    list.replaceChildren(...profile.courses.map((course) =>
        el("span", "document-chip", course.code ? `${course.code} · ${course.name}` : course.name)));
}

function renderMaterials(profile) {
    const isSelf = profile.relationship === "self";
    const list = document.querySelector("#profile-materials-list");
    document.querySelector("#profile-materials-note").textContent = isSelf
        ? "Share a file from its course in My Library."
        : "";
    if (!profile.shared_documents.length) {
        const action = isSelf ? (() => {
            const link = el("a", "btn", "Go to My Library");
            link.href = "library.html";
            return link;
        })() : null;
        list.replaceChildren(uiEmptyState({
            title: isSelf ? "You haven’t shared anything yet" : "Nothing shared with you yet",
            text: isSelf
                ? "Open a file in My Library, choose Share, and pick friends or everyone."
                : "Materials this student shares with you will appear here.",
            icon: "share",
            action,
        }));
        return;
    }
    const grid = el("div", "shared-grid");
    profile.shared_documents.forEach((item) =>
        grid.append(sharedDocumentCard(item, { showOwner: false, onOwnerChange: load })));
    list.replaceChildren(grid);
}

async function renderFriends(profile) {
    const section = document.querySelector("#profile-friends");
    section.hidden = !profile.full_view || profile.relationship === "blocked";
    if (section.hidden) return;
    const friends = await apiJson(`/api/social/people/${encodeURIComponent(profile.username)}/friends`,
        {}, "Could not load friends.");
    const list = document.querySelector("#profile-friends-list");
    if (!friends.length) {
        list.replaceChildren(uiEmptyState({ title: "No friends to show", icon: "users" }));
        return;
    }
    const people = el("div", "people-list");
    friends.forEach((person) => people.append(
        personCard(person, load, { showActions: person.relationship !== "self" })));
    list.replaceChildren(people);
}

function fillForm(profile) {
    profileForm.username.value = profile.username;
    profileForm.profile_visibility.value = profile.profile_visibility;
    profileForm.university.value = profile.university || "";
    profileForm.program.value = profile.program || "";
    profileForm.bio.value = profile.bio || "";
}

function toggleEdit(open) {
    editSection.hidden = !open;
    if (open) {
        fillForm(myProfile);
        profileForm.username.focus();
        history.replaceState(null, "", "profile.html#edit");
    } else {
        history.replaceState(null, "", "profile.html");
    }
}

profileForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const submit = profileForm.querySelector('button[type="submit"]');
    submit.disabled = true;
    try {
        myProfile = await apiJson("/api/social/profile", {
            method: "PATCH",
            body: JSON.stringify({
                username: profileForm.username.value.trim().replace(/^@/, "").toLowerCase(),
                profile_visibility: profileForm.profile_visibility.value,
                university: profileForm.university.value,
                program: profileForm.program.value,
                bio: profileForm.bio.value,
            }),
        }, "Could not save your profile.");
        toggleEdit(false);
        setPageMessage("Profile saved.");
        await load();
    } catch (error) {
        setPageMessage(error.message, true);
    } finally {
        submit.disabled = false;
    }
});

document.querySelector("#profile-cancel").addEventListener("click", () => toggleEdit(false));

async function load() {
    try {
        myProfile = await apiJson("/api/social/profile", {}, "Could not load your profile.");
        const username = requestedUsername || myProfile.username;
        const profile = await apiJson(`/api/social/people/${encodeURIComponent(username)}`,
            {}, "This student could not be found.");
        setBreadcrumb(profile.relationship === "self" ? "My Profile" : profile.full_name);
        renderHero(profile);
        renderCourses(profile);
        renderMaterials(profile);
        await renderFriends(profile);
    } catch (error) {
        hero.replaceChildren(uiEmptyState({
            title: "Profile not available",
            text: error.message,
            icon: "user",
            action: (() => {
                const link = el("a", "btn", "Back to friends");
                link.href = "friends.html";
                return link;
            })(),
        }));
        document.querySelector("#profile-materials").hidden = true;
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
    const viewingSelf = !requestedUsername || requestedUsername === myProfile?.username;
    if (viewingSelf && location.hash === "#edit") toggleEdit(true);
})();
