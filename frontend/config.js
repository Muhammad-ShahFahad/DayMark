"use strict";

const localHosts = new Set(["localhost", "127.0.0.1", "[::1]"]);
const apiBaseUrl = localHosts.has(window.location.hostname)
    ? "http://127.0.0.1:8000"
    : "https://student-deadline-tracker-nroz.onrender.com";

window.APP_CONFIG = {
    API_BASE_URL: apiBaseUrl,
};
