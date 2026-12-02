// Address-bar routes for the workspace sections.
//
// Every sidebar section has its own path ("Team access" -> /team-access), so a
// refresh reopens it, Back/Forward move between sections, and links can be
// bookmarked or shared. A few sections also take one detail id
// (/patients/<id> opens that patient's chart, /visit-notes/<id> opens a visit).
// Paths only ever contain section names and record ids, never names or other
// patient details, so nothing sensitive ends up in browser history.
//
// Plain module (no "use client"): the server-side catch-all route also uses it
// to return a real 404 for unknown paths.
import { navByRole } from '../components/shared/config.js';

const ALWAYS_AVAILABLE = ['Overview', 'Settings', 'Subscription'];
const ALL_PAGES = [...new Set([
  ...ALWAYS_AVAILABLE,
  ...Object.values(navByRole).flat().map(([label]) => label),
])];

// Sections whose detail view can be opened straight from the address bar.
const DETAIL_PAGES = new Set(['Patients', 'My patients', 'Visit notes', 'Vitals']);
const RECORD_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function slugForPage(page) {
  return String(page).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
}

const PAGE_BY_SLUG = new Map(ALL_PAGES.map((page) => [slugForPage(page), page]));

export function pathForRoute(page, detail = null) {
  if (!page || page === 'Overview' || !PAGE_BY_SLUG.has(slugForPage(page))) return '/';
  const base = `/${slugForPage(page)}`;
  return detail && DETAIL_PAGES.has(page) && RECORD_ID.test(detail) ? `${base}/${detail}` : base;
}

/** Turn a pathname into { page, detail }. Unknown paths fall back to Overview. */
export function routeFromPath(pathname) {
  const parts = String(pathname || '/').split('/').filter(Boolean).map((part) => {
    try { return decodeURIComponent(part); } catch { return part; }
  });
  if (!parts.length) return { page: 'Overview', detail: null };
  const page = PAGE_BY_SLUG.get(parts[0].toLowerCase());
  if (!page) return { page: 'Overview', detail: null };
  const detail = parts[1] && DETAIL_PAGES.has(page) && RECORD_ID.test(parts[1]) ? parts[1].toLowerCase() : null;
  return { page, detail };
}

/** Used by the catch-all route: true only for paths the workspace can show. */
export function isWorkspacePath(segments) {
  if (!Array.isArray(segments) || !segments.length || segments.length > 2) return false;
  const page = PAGE_BY_SLUG.get(String(segments[0]).toLowerCase());
  if (!page || page === 'Overview') return false; // Overview lives at "/"
  if (segments.length === 1) return true;
  return DETAIL_PAGES.has(page) && RECORD_ID.test(String(segments[1]));
}
