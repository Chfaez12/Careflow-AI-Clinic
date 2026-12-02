// In-memory cache of the last data each page loaded, so returning to a page shows it
// instantly while fresh data loads in the background. Memory only: nothing is written
// to disk, and it is cleared on logout, session expiry, and after any change (reload).
const MAX_AGE_MS = 2 * 60 * 1000;
const MAX_ENTRIES = 40;
const cache = new Map();

export function readPageCache(key) {
  const entry = cache.get(key);
  if (!entry) return undefined;
  if (Date.now() - entry.at > MAX_AGE_MS) {
    cache.delete(key);
    return undefined;
  }
  return entry.data;
}

export function writePageCache(key, data) {
  cache.delete(key);
  cache.set(key, { data, at: Date.now() });
  while (cache.size > MAX_ENTRIES) cache.delete(cache.keys().next().value);
}

export function clearPageCache() {
  cache.clear();
}
