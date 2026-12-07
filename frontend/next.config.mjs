/**
 * Security headers for every page.
 *
 * The content security policy lists exactly what CareFlow loads:
 * - its own scripts, styles and (self-hosted) fonts,
 * - the CareFlow API, including its WebSockets (NEXT_PUBLIC_API_URL),
 * - LiveKit for the voice assistant and visit scribe (*.livekit.cloud),
 * - data:/blob: images and media (authenticator QR code, audio).
 * Add more connect sources with CSP_EXTRA_CONNECT_SRC (space-separated).
 *
 * Next.js inlines small bootstrap scripts, so script-src needs 'unsafe-inline';
 * the other rules (no framing, no plugins, no foreign scripts or form targets,
 * locked base URI) still apply. Development also needs 'unsafe-eval' for fast refresh.
 */
const isDev = process.env.NODE_ENV !== 'production';

const apiUrl = new URL(process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000');
const apiOrigin = apiUrl.origin;
const apiSocketOrigin = `${apiUrl.protocol === 'https:' ? 'wss:' : 'ws:'}//${apiUrl.host}`;
const isLocalApi = ['localhost', '127.0.0.1', '[::1]'].includes(apiUrl.hostname);

// Split hosting (e.g. Vercel + Railway): the browser calls /backend/* on this
// site, which Vercel forwards to BACKEND_ORIGIN, so the login cookie stays
// first-party. Live feeds connect straight to NEXT_PUBLIC_WS_URL with a ticket.
const backendOrigin = (process.env.BACKEND_ORIGIN || '').replace(/\/$/, '');
const directSocketOrigin = process.env.NEXT_PUBLIC_WS_URL ? new URL(process.env.NEXT_PUBLIC_WS_URL).origin.replace(/^http/, 'ws') : null;

const connectSrc = [
  "'self'",
  apiOrigin,
  apiSocketOrigin,
  ...(directSocketOrigin ? [directSocketOrigin] : []),
  'https://*.livekit.cloud',
  'wss://*.livekit.cloud',
  ...(process.env.CSP_EXTRA_CONNECT_SRC || '').split(/\s+/).filter(Boolean),
  ...(isDev ? ['ws:', 'wss:'] : []), // fast-refresh socket in development
];

const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ''}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "media-src 'self' blob:",
  "worker-src 'self' blob:",
  `connect-src ${connectSrc.join(' ')}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join('; ');

const securityHeaders = [
  { key: 'Content-Security-Policy', value: csp },
  { key: 'X-Frame-Options', value: 'DENY' },
  { key: 'X-Content-Type-Options', value: 'nosniff' },
  { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
  // The microphone is used by the voice assistant and visit scribe; nothing else is.
  { key: 'Permissions-Policy', value: 'microphone=(self), camera=(), geolocation=(), payment=(), usb=()' },
  { key: 'Cross-Origin-Opener-Policy', value: 'same-origin' },
  // HTTPS-only for a year, but only for a real production deployment, never for localhost.
  ...(!isDev && !isLocalApi
    ? [{ key: 'Strict-Transport-Security', value: 'max-age=31536000; includeSubDomains' }]
    : []),
];

/** @type {import('next').NextConfig} */
const nextConfig = {
  poweredByHeader: false,
  // The Docker image sets NEXT_OUTPUT=standalone for a small self-contained server.
  // Vercel builds leave it unset.
  ...(process.env.NEXT_OUTPUT === 'standalone' ? { output: 'standalone' } : {}),
  async headers() {
    return [{ source: '/:path*', headers: securityHeaders }];
  },
  async rewrites() {
    return backendOrigin ? [{ source: '/backend/:path*', destination: `${backendOrigin}/:path*` }] : [];
  },
};

export default nextConfig;
