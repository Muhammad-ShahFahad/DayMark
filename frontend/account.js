"use strict";

const pageMessage = document.querySelector("#page-message");
const deleteAccountButton = document.querySelector("#delete-account-button");

async function loadAccount() {
    if (!signedIn) {
        goToLogin();
        return;
    }

    try {
        const response = await apiRequest("/api/auth/me");
        if (!response.ok) {
            throw new Error("Could not load your account details.");
        }

        const user = await response.json();
        document.querySelector("#account-name").textContent = user.full_name;
        document.querySelector("#account-email").textContent = user.email;
        document.querySelector("#user-initial").textContent =
            user.full_name.trim().charAt(0).toUpperCase();
        document.querySelector("#menu-user-name").textContent = user.full_name;
        pageMessage.textContent = "";
    } catch (error) {
        pageMessage.textContent = error.message || "Could not load your account details.";
    }
}

deleteAccountButton.addEventListener("click", async () => {
    const confirmed = await confirmDelete({
        title: "Delete your account?",
        description: "Your profile, courses, deadlines, library materials, AI chats, friends, and shared materials will be permanently deleted. This cannot be undone.",
        confirmLabel: "Delete account",
        eyebrow: "DELETE ACCOUNT",
    });
    if (!confirmed) {
        pageMessage.textContent = "Account deletion cancelled. No changes were made.";
        return;
    }

    deleteAccountButton.disabled = true;
    pageMessage.textContent = "Deleting your account…";

    try {
        const response = await apiRequest("/api/auth/me", { method: "DELETE" });
        if (!response.ok) {
            throw new Error(
                await errorMessage(response, "Could not delete your account."),
            );
        }

        localStorage.removeItem(SIGNED_IN_KEY);
        window.location.replace("index.html");
    } catch (error) {
        deleteAccountButton.disabled = false;
        pageMessage.textContent = error.message || "Could not delete your account.";
    }
});

loadAccount();
