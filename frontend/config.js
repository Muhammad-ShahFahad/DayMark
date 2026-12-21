"use strict";

const localHosts = new Set(["localhost", "127.0.0.1", "[::1]"]);
// Locally the API is reached on the page's own host name, so the login cookie
// is same-site: localhost:5500 talks to localhost:8000, never 127.0.0.1:8000.
const apiBaseUrl = localHosts.has(window.location.hostname)
    ? `http://${window.location.hostname}:8000`
    : "https://student-deadline-tracker-nroz.onrender.com";

window.APP_CONFIG = {
    API_BASE_URL: apiBaseUrl,
    // Public OAuth client ID (Google shows it to every visitor). Keeping it here
    // lets the Google button render without waiting for the API to wake up.
    GOOGLE_CLIENT_ID: "360930764087-jjfaed8u1b3jm056jevrgftrlp98o551.apps.googleusercontent.com",
};
