"use client";

// Staff sessions end after 15 minutes without activity (SRS NFR-11).
//
// Activity is any key press, click, touch, scroll or mouse movement in any
// CareFlow tab: the time of the last activity is shared through localStorage,
// so working in one tab keeps the others signed in, and signing out in one tab
// signs out all of them. A warning appears one minute before sign-out.
//
// Screens that are busy without input (a live AI scribe recording) keep the
// session alive by calling markActivity() or dispatching "careflow:activity".

import { useCallback, useEffect, useRef, useState } from 'react';

export const IDLE_TIMEOUT_MS = 15 * 60 * 1000;
export const IDLE_WARNING_MS = 60 * 1000;
const STORAGE_KEY = 'careflow:last-activity';
const SIGNED_OUT_KEY = 'careflow:idle-signed-out';
const CHECK_EVERY_MS = 1000;
const WRITE_EVERY_MS = 5000; // throttle localStorage writes from mouse movement
const EVENTS = ['keydown', 'pointerdown', 'mousemove', 'wheel', 'touchstart', 'scroll'];

function readLastActivity() {
  try { const value = Number(window.localStorage.getItem(STORAGE_KEY)); return Number.isFinite(value) && value > 0 ? value : null; } catch { return null; }
}

function writeLastActivity(value) {
  try { window.localStorage.setItem(STORAGE_KEY, String(value)); } catch { /* private mode: this tab still tracks itself */ }
}

/** Call on a fresh sign-in, so an old timestamp from a previous session can't end the new one. */
export function resetIdleClock() {
  if (typeof window !== 'undefined') writeLastActivity(Date.now());
}

export function markActivity() {
  if (typeof window !== 'undefined') window.dispatchEvent(new Event('careflow:activity'));
}

/** Seconds left before an idle sign-out, or null when the timer is off. */
export function useIdleTimeout({ enabled, onTimeout, timeoutMs = IDLE_TIMEOUT_MS, warningMs = IDLE_WARNING_MS }) {
  const last = useRef(Date.now());
  const lastWrite = useRef(0);
  const fired = useRef(false);
  const timeoutRef = useRef(onTimeout);
  const [secondsLeft, setSecondsLeft] = useState(null);
  timeoutRef.current = onTimeout;

  const touch = useCallback((force = false) => {
    const now = Date.now();
    last.current = now;
    if (force || now - lastWrite.current > WRITE_EVERY_MS) { lastWrite.current = now; writeLastActivity(now); }
  }, []);

  useEffect(() => {
    if (!enabled) { setSecondsLeft(null); return undefined; }
    fired.current = false;
    // A session left idle while the browser was closed or asleep ends on return.
    const stored = readLastActivity();
    if (stored && Date.now() - stored >= timeoutMs) {
      fired.current = true;
      timeoutRef.current?.('expired');
      return undefined;
    }
    touch(true);
    const onActivity = () => { if (!fired.current) touch(); };
    const onStorage = event => {
      if (event.key === STORAGE_KEY && event.newValue) last.current = Math.max(last.current, Number(event.newValue) || 0);
      if (event.key === SIGNED_OUT_KEY && event.newValue && !fired.current) { fired.current = true; timeoutRef.current?.('other_tab'); }
    };
    const onVisible = () => { if (document.visibilityState === 'visible') { const shared = readLastActivity(); if (shared) last.current = Math.max(last.current, shared); } };
    EVENTS.forEach(name => window.addEventListener(name, onActivity, { passive: true, capture: true }));
    window.addEventListener('careflow:activity', onActivity);
    window.addEventListener('storage', onStorage);
    document.addEventListener('visibilitychange', onVisible);
    const timer = window.setInterval(() => {
      if (fired.current) return;
      const shared = readLastActivity();
      if (shared) last.current = Math.max(last.current, shared);
      const remaining = timeoutMs - (Date.now() - last.current);
      if (remaining <= 0) {
        fired.current = true;
        setSecondsLeft(null);
        try { window.localStorage.setItem(SIGNED_OUT_KEY, String(Date.now())); } catch { /* ignore */ }
        timeoutRef.current?.('idle');
        return;
      }
      setSecondsLeft(remaining <= warningMs ? Math.ceil(remaining / 1000) : null);
    }, CHECK_EVERY_MS);
    return () => {
      EVENTS.forEach(name => window.removeEventListener(name, onActivity, { capture: true }));
      window.removeEventListener('careflow:activity', onActivity);
      window.removeEventListener('storage', onStorage);
      document.removeEventListener('visibilitychange', onVisible);
      window.clearInterval(timer);
    };
  }, [enabled, timeoutMs, warningMs, touch]);

  const stayActive = useCallback(() => { touch(true); setSecondsLeft(null); }, [touch]);
  return { secondsLeft, stayActive };
}
