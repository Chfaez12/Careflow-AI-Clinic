"use client";

import { useEffect, useState } from 'react';
import { request } from '../../../lib/api';
import { invalidateSubscriptionCache, writeSubscriptionCache } from '../../../lib/subscriptionCache';

export default function BillingSuccessPage() {
  const [clinicId, setClinicId] = useState('');
  const [retry, setRetry] = useState(0);
  const [state, setState] = useState('checking');
  const [message, setMessage] = useState('');

  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get('clinic_id') || '';
    setClinicId(id);
  }, []);

  useEffect(() => {
    if (!clinicId) return;
    let cancelled = false;
    let timer;
    const check = async () => {
      setState('checking');
      setMessage('');
      for (let attempt = 0; attempt < 15; attempt += 1) {
        if (cancelled) return;
        try {
          const subscription = await request(`/api/v1/subscriptions/${clinicId}/sync`, { method: 'POST' });
          invalidateSubscriptionCache(clinicId);
          writeSubscriptionCache(clinicId, subscription);
          if (['active', 'trialing'].includes(subscription.status)) {
            setState('active');
            window.location.replace('/?page=Subscription&checkout=complete');
            return;
          }
          setMessage(`Stripe reports the subscription as “${subscription.status}”. Waiting for confirmation…`);
        } catch (error) {
          setMessage(error.message || 'Stripe has not confirmed the subscription yet.');
        }
        await new Promise(resolve => { timer = window.setTimeout(resolve, 2000); });
      }
      if (!cancelled) setState('pending');
    };
    check();
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [clinicId, retry]);

  const returnUrl = '/?page=Subscription';
  return <main className="billing-return-page"><section className="billing-return-card">
    <div className={`billing-return-mark ${state==='active'?'success':''}`}>{state==='active'?'✓':'↻'}</div>
    <span className="eyebrow muted-eyebrow">STRIPE CHECKOUT</span>
    <h1>{state==='pending'?'Payment received': 'Confirming your subscription'}</h1>
    <p>{state==='pending'
      ? 'Your payment was submitted, but CareFlow has not received an active subscription status yet. The page checked Stripe automatically. You can retry the sync or return to Subscription to review the current status.'
      : 'Your payment completed. CareFlow is checking Stripe directly and will return you to the Subscription page as soon as the plan is active. You do not need to pay again while this check is running.'}</p>
    {message&&<div className="form-message subscription-error">{message}</div>}
    {state==='pending'&&<button className="button button-primary" onClick={()=>setRetry(value=>value+1)}>Check Stripe again</button>}
    <a className="button button-quiet billing-return-link" href={returnUrl}>Return to Subscription</a>
    <small>CareFlow activates access only after Stripe confirms the subscription.</small>
  </section></main>;
}
