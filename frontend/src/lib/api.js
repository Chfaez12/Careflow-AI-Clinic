const API = (process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000').replace(/\/$/, '');
const REFRESH_PATH = '/auth/refresh';
const NO_REFRESH_PATHS = new Set([
  '/auth/login',
  '/auth/register',
  '/auth/clinic-signup',
  '/auth/session/exchange',
  REFRESH_PATH,
  '/auth/logout',
]);

let refreshInFlight = null;

function normalizedPath(path) {
  return path.split('?')[0].replace(/\/$/, '') || '/';
}

function signalSessionExpired() {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event('careflow:session-expired'));
  }
}

async function clearExpiredSession() {
  try {
    await fetch(`${API}/auth/logout`, { method: 'POST', credentials: 'include' });
  } catch {
    // The UI still needs to leave the authenticated state if the API is down.
  }
  signalSessionExpired();
}

async function refreshSession() {
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      let response;
      try {
        response = await fetch(`${API}${REFRESH_PATH}`, {
          method: 'POST',
          credentials: 'include',
        });
      } catch {
        return 'unavailable';
      }

      if (response.ok) return 'refreshed';
      if (response.status === 401 || response.status === 403) return 'expired';
      return 'unavailable';
    })().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

async function fetchWithRefresh(path, options) {
  let response = await fetch(`${API}${path}`, options);
  const route = normalizedPath(path);
  if (response.status !== 401 || NO_REFRESH_PATHS.has(route)) return response;

  const refreshResult = await refreshSession();
  if (refreshResult === 'expired') {
    await clearExpiredSession();
    return response;
  }
  if (refreshResult !== 'refreshed') return response;

  response = await fetch(`${API}${path}`, options);
  if (response.status === 401) await clearExpiredSession();
  return response;
}

function responseErrorMessage(data, fallback) {
  const detail = data?.detail ?? data?.message;
  if (Array.isArray(detail)) {
    const messages = detail.map((issue) => {
      if (typeof issue === 'string') return issue;
      if (!issue || typeof issue !== 'object') return String(issue);
      const location = Array.isArray(issue.loc)
        ? issue.loc.filter((part) => part !== 'body').join('.')
        : '';
      const message = issue.msg || issue.message || 'Invalid value.';
      return location ? `${location}: ${message}` : message;
    }).filter(Boolean);
    if (messages.length) return messages.join('; ');
  }
  if (typeof detail === 'string' && detail) return detail;
  if (detail && typeof detail === 'object') {
    return detail.message || JSON.stringify(detail);
  }
  return fallback;
}

export async function request(path, { method = 'GET', body, headers = {}, ...options } = {}) {
  const isForm = typeof FormData !== 'undefined' && body instanceof FormData;
  const response = await fetchWithRefresh(path, {
    method,
    credentials: 'include',
    // Only send Content-Type with a JSON body. A bodyless GET then counts as a "simple"
    // request and the browser skips the extra CORS preflight (OPTIONS) round trip.
    headers: { ...(isForm || body === undefined ? {} : { 'Content-Type': 'application/json' }), ...headers },
    body: isForm ? body : body ? JSON.stringify(body) : undefined,
    ...options,
  });
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(responseErrorMessage(data, `Request failed (${response.status})`));
  return data;
}

export async function downloadFile(path, fallbackName) {
  const response = await fetchWithRefresh(path, { credentials: 'include' });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(responseErrorMessage(data, `Download failed (${response.status})`));
  }
  const disposition = response.headers.get('Content-Disposition') || '';
  const filename = disposition.match(/filename="?([^";]+)"?/i)?.[1] || fallbackName;
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
