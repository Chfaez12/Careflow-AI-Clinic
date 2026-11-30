const PREFIX = 'careflow:subscription:';
export const SUBSCRIPTION_CACHE_TTL = 60_000;

export function readSubscriptionCache(clinicId) {
  if (typeof window === 'undefined' || !clinicId) return null;
  try {
    const raw = window.localStorage.getItem(`${PREFIX}${clinicId}`);
    if (!raw) return null;
    const cached = JSON.parse(raw);
    if (!cached?.data?.status || !Number.isFinite(cached.checkedAt)) return null;
    return { ...cached.data, clinic_id: clinicId, checkedAt: cached.checkedAt };
  } catch {
    return null;
  }
}

export function writeSubscriptionCache(clinicId, data) {
  if (typeof window === 'undefined' || !clinicId || !data?.status) return;
  try {
    window.localStorage.setItem(`${PREFIX}${clinicId}`, JSON.stringify({
      data: {
        status: data.status,
        plan_interval: data.plan_interval ?? null,
        current_period_end: data.current_period_end ?? null,
        cancel_at_period_end: Boolean(data.cancel_at_period_end),
        can_manage_billing: Boolean(data.can_manage_billing),
        checkout_pending: Boolean(data.checkout_pending),
      },
      checkedAt: Date.now(),
    }));
  } catch {
    // Storage can be unavailable; subscription checks still work without caching.
  }
}

export function invalidateSubscriptionCache(clinicId) {
  if (typeof window === 'undefined' || !clinicId) return;
  try { window.localStorage.removeItem(`${PREFIX}${clinicId}`); } catch {}
}
