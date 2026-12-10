// Holds ONLY the access token (never a password, never the user profile).
// sessionStorage scopes it to the current browser tab; the in-memory copy keeps the
// session working for this page load even if storage is unavailable (e.g. strict privacy modes).
const TOKEN_KEY = "medisync.access_token";

let memoryToken = null;

function storage() {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

export function getToken() {
  if (memoryToken) return memoryToken;
  try {
    return storage()?.getItem(TOKEN_KEY) || null;
  } catch {
    return null;
  }
}

export function setToken(token) {
  memoryToken = token;
  try {
    storage()?.setItem(TOKEN_KEY, token);
  } catch {
    // Storage unavailable or full: the in-memory copy still serves this page load.
  }
}

export function clearToken() {
  memoryToken = null;
  try {
    storage()?.removeItem(TOKEN_KEY);
  } catch {
    // Nothing else to clear.
  }
}
