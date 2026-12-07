import { request } from './api';
import { liveSocketUrl } from './liveSocket';

export function connectMessageSocket(clinicId, onMessage, onStatus = () => {}) {
  let socket;
  let retryTimer;
  let stopped = false;
  let retryCount = 0;
  let refreshing = false;

  const connect = async () => {
    if (stopped) return;
    try {
      const url = await liveSocketUrl(`/auth/clinics/${clinicId}/messages/live`);
      if (stopped) return;
      socket = new WebSocket(url);
    } catch {
      scheduleReconnect();
      return;
    }

    socket.onopen = () => {
      retryCount = 0;
      onStatus('connected');
    };
    socket.onmessage = event => {
      try {
        const payload = JSON.parse(event.data);
        if (payload.type === 'ping') {
          if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: 'pong' }));
          return;
        }
        onMessage(payload);
      } catch {
        // Ignore malformed frames and keep the connection alive.
      }
    };
    socket.onerror = () => socket.close();
    socket.onclose = event => {
      onStatus(event.code === 4403 ? 'forbidden' : 'reconnecting');
      if (event.code === 4403) return;
      if (event.code === 4401 && !refreshing) {
        refreshing = true;
        request('/auth/refresh', { method: 'POST' })
          .then(() => {
            scheduleReconnect(250);
          })
          .catch(() => {
            stopped = true;
            window.dispatchEvent(new Event('careflow:session-expired'));
          })
          .finally(() => {
            refreshing = false;
          });
        return;
      }
      scheduleReconnect();
    };
  };

  function scheduleReconnect(delay) {
    if (stopped || retryTimer) return;
    const backoff = delay ?? Math.min(1000 * (2 ** retryCount), 15000);
    retryCount += 1;
    retryTimer = window.setTimeout(() => {
      retryTimer = null;
      connect();
    }, backoff);
  }

  connect();
  return () => {
    stopped = true;
    window.clearTimeout(retryTimer);
    socket?.close(1000, 'Messages view closed');
  };
}
