import { request } from './api';

// Where live (WebSocket) feeds connect.
//
// Normally they go to the API address with the login cookie. When the web app
// and API are on different sites (Vercel + Railway), set NEXT_PUBLIC_WS_URL to
// the API's own address (e.g. wss://careflow-api.up.railway.app): the browser
// won't send the cookie there, so the app first fetches a one-time 60-second
// ticket through its normal API connection and adds it to the socket URL.

const API = (process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000').replace(/\/$/, '');
const DIRECT_WS = (process.env.NEXT_PUBLIC_WS_URL || '').replace(/\/$/, '');

export async function liveSocketUrl(path) {
  if (!DIRECT_WS) return `${API.replace(/^http:/, 'ws:').replace(/^https:/, 'wss:')}${path}`;
  const { ticket } = await request('/auth/live-ticket', { method: 'POST' });
  return `${DIRECT_WS}${path}?ticket=${encodeURIComponent(ticket)}`;
}
