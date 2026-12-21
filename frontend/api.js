"use strict";

// API access for every signed-in page. Load it after config.js and before
// shell.js and the page's own script, which use these names:
//   API_URL, signedIn, goToLogin(), logOut(), apiRequest(), errorMessage(), apiJson()
//
// The login token is an HttpOnly cookie that the API sets; no script can read
// it. "signed_in" only remembers that a login happened, so a visitor who never
// logged in goes straight to the login page instead of waiting for a 401.

const API_URL = window.APP_CONFIG.API_BASE_URL;
const SIGNED_IN_KEY = "signed_in";
const signedIn = localStorage.getItem(SIGNED_IN_KEY) === "1";

// Older versions kept the token itself in sessionStorage; drop any leftover.
sessionStorage.removeItem("access_token");

function goToLogin() {
    localStorage.removeItem(SIGNED_IN_KEY);
    window.location.replace("login.html");
}

// Only the API can clear the HttpOnly cookie, so ask it to before leaving.
async function logOut() {
    try {
        await fetch(`${API_URL}/api/auth/logout`, { method: "POST", credentials: "include" });
    } finally {
        goToLogin();
    }
}

// fetch() against the API with the login cookie. A string body is sent as
// JSON; FormData is left alone so the browser can set the multipart boundary.
// A 401 means the login expired, so it goes back to the login page.
async function apiRequest(path, options = {}) {
    const headers = {};
    if (typeof options.body === "string") headers["Content-Type"] = "application/json";
    const response = await fetch(`${API_URL}${path}`, {
        ...options,
        credentials: "include",
        headers: { ...headers, ...options.headers },
    });
    if (response.status === 401) {
        goToLogin();
        throw new Error("Your login expired. Please log in again.");
    }
    return response;
}

// The server's explanation of a failed response, or the fallback text.
// Validation errors (422) arrive as a list; the first one is shown.
async function errorMessage(response, fallback) {
    const result = await response.json().catch(() => ({}));
    if (Array.isArray(result.detail)) return result.detail[0]?.msg || fallback;
    return result.detail || fallback;
}

// Calls the API and returns parsed JSON (or null for 204); throws a readable error.
async function apiJson(path, options = {}, fallback = "Something went wrong.") {
    const response = await apiRequest(path, options);
    if (!response.ok) throw new Error(await errorMessage(response, fallback));
    return response.status === 204 ? null : response.json();
}
