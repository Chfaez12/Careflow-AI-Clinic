"use client";

import { useEffect, useState } from 'react';
import { request } from '../../lib/api';
import { invalidateSubscriptionCache } from '../../lib/subscriptionCache';
import { Button, HeaderIntro, Panel, StatusBadge } from '../shared/ui';

const plans = [
  { interval: 'month', name: 'Monthly', cadence: 'Billed every month', note: 'Pay month to month. Cancel anytime.' },
  { interval: 'year', name: 'Yearly', cadence: 'Billed once a year', note: 'One payment per year.' },
];

export function SubscriptionPage({ data, clinicId, reload, notify }) {
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [invoices, setInvoices] = useState([]);
  const [invoiceBusy, setInvoiceBusy] = useState(true);
  const [portalBusy, setPortalBusy] = useState(false);
  const [refreshBusy, setRefreshBusy] = useState(false);
  const [resumeCheckoutUrl, setResumeCheckoutUrl] = useState('');
  const [cancelDialog, setCancelDialog] = useState(false);
  const [cancelBusy, setCancelBusy] = useState(false);
  const status = data?.status || 'not_subscribed';
  const active = ['active', 'trialing'].includes(status);

  useEffect(() => {
    let mounted = true;
    request(`/api/v1/subscriptions/${clinicId}/invoices`)
      .then(result => { if (mounted) setInvoices(result.items || []); })
      .catch(() => { if (mounted) setInvoices([]); })
      .finally(() => { if (mounted) setInvoiceBusy(false); });
    return () => { mounted = false; };
  }, [clinicId]);

  const startCheckout = async interval => {
    setBusy(interval);
    setError('');
    try {
      const result = await request(`/api/v1/subscriptions/${clinicId}/checkout`, {
        method: 'POST',
        body: { interval },
      });
      if (!result?.checkout_url) throw new Error('Checkout couldn’t be started. Try again.');
      window.location.assign(result.checkout_url);
    } catch (exception) {
      setError(exception.message || 'Checkout couldn’t be started. Try again.');
      setBusy('');
    }
  };

  const openBillingPortal = async () => {
    setPortalBusy(true);
    setError('');
    try {
      const result = await request(`/api/v1/subscriptions/${clinicId}/portal`, { method: 'POST' });
      if (!result?.portal_url) throw new Error('Billing management couldn’t be opened. Try again.');
      window.location.assign(result.portal_url);
    } catch (exception) {
      setError(exception.message || 'Billing management couldn’t be opened. Try again.');
      setPortalBusy(false);
    }
  };

  const refreshFromStripe = async () => {
    setRefreshBusy(true);
    setError('');
    try {
      const result = await request(`/api/v1/subscriptions/${clinicId}/sync`, { method: 'POST' });
      invalidateSubscriptionCache(clinicId);
      window.dispatchEvent(new Event('careflow:subscription-changed'));
      setResumeCheckoutUrl(result.checkout_url || '');
      if (['active', 'trialing'].includes(result.status) || !result.checkout_pending) reload();
      else setError('A checkout is already in progress. Resume it below to avoid paying twice.');
    } catch (exception) {
      setError(exception.message || 'Couldn’t refresh the subscription status. Try again.');
    } finally {
      setRefreshBusy(false);
    }
  };

  const cancelAtPeriodEnd = async () => {
    setCancelBusy(true);
    setError('');
    try {
      await request(`/api/v1/subscriptions/${clinicId}/cancel`, { method: 'POST' });
      invalidateSubscriptionCache(clinicId);
      window.dispatchEvent(new Event('careflow:subscription-changed'));
      setCancelDialog(false);
      reload();
    } catch (exception) {
      setError(exception.message || 'Couldn’t schedule the cancellation. Try again.');
    } finally {
      setCancelBusy(false);
    }
  };

  const resumeSubscription = async () => {
    setCancelBusy(true);
    setError('');
    try {
      await request(`/api/v1/subscriptions/${clinicId}/resume`, { method: 'POST' });
      invalidateSubscriptionCache(clinicId);
      window.dispatchEvent(new Event('careflow:subscription-changed'));
      reload();
    } catch (exception) {
      setError(exception.message || 'Couldn’t resume the subscription. Try again.');
    } finally {
      setCancelBusy(false);
    }
  };

  const invoiceAmount = invoice => {
    const amount = (invoice.amount_paid || invoice.amount_due || 0) / 100;
    try { return new Intl.NumberFormat(undefined, { style: 'currency', currency: (invoice.currency || 'usd').toUpperCase() }).format(amount); }
    catch { return `${amount.toFixed(2)} ${(invoice.currency || '').toUpperCase()}`; }
  };

  return <>
    <HeaderIntro eyebrow="CLINIC PLAN" title="Subscription and billing" description="Choose monthly or yearly billing for your clinic."/>
    <Panel title="Current subscription" subtitle="Status updates automatically after each payment." action={data?.can_manage_billing&&<div className="subscription-manage-actions"><Button quiet disabled={portalBusy} onClick={openBillingPortal}>{portalBusy?'Opening…':'Manage plan and payment'}</Button>{active&&(data.cancel_at_period_end?<Button quiet disabled={cancelBusy} onClick={resumeSubscription}>{cancelBusy?'Updating…':'Resume subscription'}</Button>:<Button quiet disabled={cancelBusy} onClick={()=>setCancelDialog(true)}>Cancel subscription</Button>)}</div>}>
      <div className="subscription-status-row">
        <div><span className="subscription-label">Plan status</span><div className="subscription-current"><StatusBadge value={status}/>{data?.plan_interval&&<span>{data.plan_interval === 'year' ? 'Yearly' : 'Monthly'} plan</span>}</div></div>
        {data?.current_period_end&&<div><span className="subscription-label">Current period ends</span><strong>{new Intl.DateTimeFormat(undefined,{dateStyle:'medium'}).format(new Date(data.current_period_end))}</strong></div>}
      {data?.cancel_at_period_end&&<p className="subscription-note cancellation-scheduled">Cancellation is scheduled for {data.current_period_end?new Intl.DateTimeFormat(undefined,{dateStyle:'long'}).format(new Date(data.current_period_end)):'the end of this billing period'}. Your clinic keeps access until then, and you can resume at any time before that.</p>}
      </div>
      {data?.manual_trial&&active&&<p className="subscription-note">Your clinic is on a free trial until {data.current_period_end?new Intl.DateTimeFormat(undefined,{dateStyle:'medium'}).format(new Date(data.current_period_end)):'further notice'}. Choose a plan below to keep access after it ends.</p>}{active&&!data?.manual_trial&&!data?.cancel_at_period_end&&<p className="subscription-note">Your subscription is active. You can update payment details, switch between monthly and yearly billing, or cancel at the end of this period.</p>}
    </Panel>
    {data?.checkout_pending&&<Panel title="Checkout in progress" subtitle="We’re checking your open checkout to prevent a duplicate payment.">
      <p className="subscription-note">Don’t start another payment while this checkout is open. Refresh to see its latest status.</p>
      {resumeCheckoutUrl&&<a className="button button-primary subscription-resume" href={resumeCheckoutUrl}>Resume existing checkout</a>}
    </Panel>}
    {(!active||data?.manual_trial)&&!data?.checkout_pending&&<>
      <div className="subscription-plan-grid">
        {plans.map(plan=><article className="subscription-plan-card" key={plan.interval}>
          <div className="subscription-plan-top"><div><span className="eyebrow muted-eyebrow">CAREFlow CLINIC</span><h2>{plan.name}</h2></div><span className="subscription-plan-mark">✳</span></div>
          <p className="subscription-cadence">{plan.cadence}</p>
          <p className="subscription-plan-note">{plan.note}</p>
          <div className="subscription-includes"><span>✓ A secure workspace for your whole clinic</span><span>✓ Scheduling, visits, messaging, and billing</span><span>✓ Secure payments through Stripe</span></div>
          <Button disabled={!!busy} onClick={()=>startCheckout(plan.interval)}>{busy===plan.interval?'Opening Stripe…':`Continue with ${plan.name}`}</Button>
        </article>)}
      </div>
      <p className="subscription-footnote">You’ll see the final price and currency on the secure Stripe checkout page before you pay.</p>
    </>}
    <Panel title="Invoices and receipts" subtitle="Download invoices and receipts for your clinic.">
      {invoiceBusy?<div className="subtle-text">Loading invoices…</div>:invoices.length?<div className="table-wrap"><table><thead><tr><th>Invoice</th><th>Date</th><th>Status</th><th>Amount</th><th/></tr></thead><tbody>{invoices.map(invoice=><tr key={invoice.id}><td>{invoice.number||invoice.id}</td><td>{invoice.created_at?new Intl.DateTimeFormat(undefined,{dateStyle:'medium'}).format(new Date(invoice.created_at)):'—'}</td><td><StatusBadge value={invoice.status}/></td><td>{invoiceAmount(invoice)}</td><td>{invoice.hosted_invoice_url&&<a className="text-action" href={invoice.hosted_invoice_url} target="_blank" rel="noreferrer">View</a>}</td></tr>)}</tbody></table></div>:<p className="subscription-note">No invoices yet. They appear here after your first payment.</p>}
    </Panel>
    {error&&<div className="form-message subscription-error">{error}</div>}
    <div className="subscription-actions"><Button quiet disabled={refreshBusy} onClick={refreshFromStripe}>{refreshBusy?'Checking…':'Refresh subscription status'}</Button><span>After paying, it can take a few seconds for your plan status to update.</span></div>
    {cancelDialog&&<div className="modal-backdrop" onMouseDown={event=>{if(event.target===event.currentTarget&&!cancelBusy)setCancelDialog(false);}}><section className="modal-card" role="dialog" aria-modal="true" aria-labelledby="cancel-subscription-title"><div className="modal-header"><div><span className="eyebrow muted-eyebrow">Cancel plan</span><h2 id="cancel-subscription-title">Cancel your subscription?</h2></div><button className="icon-button" aria-label="Close cancellation confirmation" disabled={cancelBusy} onClick={()=>setCancelDialog(false)}>×</button></div><p className="modal-copy">Your clinic will keep access through {data?.current_period_end?new Intl.DateTimeFormat(undefined,{dateStyle:'long'}).format(new Date(data.current_period_end)):'the end of the current billing period'}. It won’t renew, and your team will lose access to clinic tools when it ends. You can resume at any time before then.</p>{error&&<div className="form-message">{error}</div>}<div className="modal-actions"><Button quiet disabled={cancelBusy} onClick={()=>setCancelDialog(false)}>Keep subscription</Button><button className="button button-danger" disabled={cancelBusy} onClick={cancelAtPeriodEnd}>{cancelBusy?'Scheduling…':'Cancel at period end'}</button></div></section></div>}
  </>;
}
