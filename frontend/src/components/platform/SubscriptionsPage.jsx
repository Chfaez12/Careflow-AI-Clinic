"use client";

import { useEffect, useState } from 'react';
import { request } from '../../lib/api';
import { Button, EmptyInline, HeaderIntro, Icon, Panel, SearchTools, StatusBadge, dateLabel, pretty } from '../shared/ui';

const PAGE_SIZE = 25;

export function SubscriptionsPage({ search = '', notify, reload }) {
  const [status, setStatus] = useState('');
  const [interval, setInterval] = useState('');
  const [searchTerm, setSearchTerm] = useState(search);
  const [offset, setOffset] = useState(0);
  const [result, setResult] = useState({ items: [], total: 0 });
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [detail, setDetail] = useState(null);
  const [detailBusy, setDetailBusy] = useState(false);
  const [detailError, setDetailError] = useState('');
  const [cancelConfirm, setCancelConfirm] = useState(false);
  const [cancelBusy, setCancelBusy] = useState(false);

  useEffect(() => {
    let mounted = true;
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
    if ((searchTerm || search).trim()) params.set('search', (searchTerm || search).trim());
    if (status) params.set('status', status);
    if (interval) params.set('interval', interval);
    setBusy(true);
    setError('');
    request(`/auth/platform/subscriptions?${params}`)
      .then(data => { if (mounted) setResult(data); })
      .catch(exception => { if (mounted) setError(exception.message); })
      .finally(() => { if (mounted) setBusy(false); });
    return () => { mounted = false; };
  }, [search, searchTerm, status, interval, offset]);

  const openDetails = async clinicId => {
    setDetail({ clinicId, clinic: null, invoices: [] });
    setDetailBusy(true);
    setDetailError('');
    try {
      const [clinic, invoices] = await Promise.all([
        request(`/auth/platform/clinics/${clinicId}/subscription`),
        request(`/auth/platform/clinics/${clinicId}/subscription/invoices`),
      ]);
      setDetail({ clinicId, clinic, invoices: invoices.items || [] });
    } catch (exception) {
      setDetailError(exception.message);
    } finally {
      setDetailBusy(false);
    }
  };

  const formatInvoiceAmount = invoice => {
    const amount = (invoice.amount_paid || invoice.amount_due || 0) / 100;
    try { return new Intl.NumberFormat(undefined, { style: 'currency', currency: (invoice.currency || 'usd').toUpperCase() }).format(amount); }
    catch { return `${amount.toFixed(2)} ${(invoice.currency || '').toUpperCase()}`; }
  };

  const updateCancellation = async action => {
    if (!detail?.clinicId) return;
    setCancelBusy(true);
    setDetailError('');
    try {
      await request(`/auth/platform/clinics/${detail.clinicId}/subscription/${action}`, { method: 'POST' });
      setCancelConfirm(false);
      notify?.(action === 'cancel' ? 'Cancellation scheduled for period end' : 'Clinic subscription resumed');
      reload?.();
    } catch (exception) {
      setDetailError(exception.message);
    } finally {
      setCancelBusy(false);
    }
  };

  return <>
    <HeaderIntro eyebrow="PLATFORM BILLING" title="Clinic subscriptions" description="Review plan status, renewal dates, and Stripe invoices across CareFlow."/>
    <Panel title="Subscriptions" subtitle={`${result.total} matching clinics`} action={<div className="platform-subscription-toolbar"><SearchTools value={searchTerm} onChange={value=>{setSearchTerm(value);setOffset(0)}} placeholder="Search clinics"/><div className="platform-subscription-filters">
      <select aria-label="Filter by subscription status" value={status} onChange={event => { setStatus(event.target.value); setOffset(0); }}>
        <option value="">All statuses</option><option value="not_subscribed">Not subscribed</option><option value="active">Active</option><option value="trialing">Trialing</option><option value="past_due">Past due</option><option value="unpaid">Unpaid</option><option value="incomplete">Incomplete</option><option value="canceled">Canceled</option>
      </select>
      <select aria-label="Filter by billing interval" value={interval} onChange={event => { setInterval(event.target.value); setOffset(0); }}>
        <option value="">All plans</option><option value="month">Monthly</option><option value="year">Yearly</option>
      </select>
    </div></div>}>
      {error&&<div className="form-message">{error}</div>}
      <div className="table-wrap"><table><thead><tr><th>CLINIC</th><th>PLAN</th><th>STATUS</th><th>RENEWAL / END</th><th>CLINIC ACCESS</th><th/></tr></thead>
        <tbody>{result.items.map(item=><tr key={item.clinic_id}>
          <td><div><strong>{item.clinic_name}</strong><small className="platform-subscription-email">{item.clinic_email} · {item.clinic_slug}</small></div></td>
          <td>{item.plan_interval?pretty(item.plan_interval):'—'}</td>
          <td><StatusBadge value={item.status}/>{item.cancel_at_period_end&&<small className="platform-subscription-email">Cancels at period end</small>}</td>
          <td>{dateLabel(item.current_period_end)}</td>
          <td><StatusBadge value={item.clinic_deleted_at?'Archived':item.clinic_is_active?'Active':'Inactive'}/></td>
          <td><button className="button button-quiet compact" onClick={()=>openDetails(item.clinic_id)}>Billing details</button></td>
        </tr>)}</tbody></table>
        {busy&&<div className="page-loading"><span className="spinner dark"/>Loading subscriptions…</div>}
        {!busy&&!result.items.length&&<EmptyInline text="No subscriptions match these filters."/>}
      </div>
      <div className="platform-subscription-pagination"><span>{result.total?`${offset+1}–${Math.min(offset+PAGE_SIZE,result.total)} of ${result.total}`:'0 records'}</span><div><Button quiet disabled={offset===0||busy} onClick={()=>setOffset(value=>Math.max(0,value-PAGE_SIZE))}>Previous</Button><Button quiet disabled={offset+PAGE_SIZE>=result.total||busy} onClick={()=>setOffset(value=>value+PAGE_SIZE)}>Next</Button></div></div>
    </Panel>
    {detail&&<div className="modal-backdrop" onMouseDown={event=>{if(event.target===event.currentTarget&&!detailBusy)setDetail(null);}}><section className="modal-card platform-detail-card" role="dialog" aria-modal="true" aria-labelledby="platform-subscription-title">
      <div className="modal-header"><div><span className="eyebrow muted-eyebrow">CLINIC BILLING</span><h2 id="platform-subscription-title">{detail.clinic?.clinic_name||'Billing details'}</h2></div><button className="icon-button" aria-label="Close billing details" disabled={detailBusy} onClick={()=>setDetail(null)}><Icon name="close"/></button></div>
      {detailError&&<div className="form-message">{detailError}</div>}
      {detailBusy?<div className="page-loading"><span className="spinner dark"/>Loading billing details…</div>:detail.clinic&&<>
        <div className="platform-detail-grid"><Detail label="Status" value={<StatusBadge value={detail.clinic.status}/>} /><Detail label="Plan" value={detail.clinic.plan_interval?pretty(detail.clinic.plan_interval):'—'}/><Detail label="Period ends" value={dateLabel(detail.clinic.current_period_end)}/><Detail label="Cancel at period end" value={detail.clinic.cancel_at_period_end?'Yes':'No'}/><Detail label="Price ID" value={detail.clinic.price_id||'—'}/></div>
        {['active','trialing'].includes(detail.clinic.status)&&<div className="platform-subscription-actions">{detail.clinic.cancel_at_period_end?<><p>Cancellation is scheduled. Clinic access remains available until the period ends.</p><Button quiet disabled={cancelBusy} onClick={()=>updateCancellation('resume')}>{cancelBusy?'Updating…':'Resume subscription'}</Button></>:<Button quiet disabled={cancelBusy} onClick={()=>setCancelConfirm(true)}>Schedule cancellation</Button>}</div>}
        {cancelConfirm&&<div className="platform-confirm-form"><strong>Schedule clinic cancellation?</strong><p className="modal-copy">The clinic keeps access until {dateLabel(detail.clinic.current_period_end)}. Stripe will not renew the subscription after that date.</p><div className="modal-actions"><Button quiet disabled={cancelBusy} onClick={()=>setCancelConfirm(false)}>Keep subscription</Button><button className="button button-danger" disabled={cancelBusy} onClick={()=>updateCancellation('cancel')}>{cancelBusy?'Scheduling…':'Cancel at period end'}</button></div></div>}
        <Panel title="Invoices" subtitle={`${detail.invoices.length} recent invoices`}>
          <div className="table-wrap"><table><thead><tr><th>INVOICE</th><th>DATE</th><th>STATUS</th><th>AMOUNT</th><th/></tr></thead><tbody>{detail.invoices.map(invoice=><tr key={invoice.id}><td>{invoice.number||invoice.id}</td><td>{dateLabel(invoice.created_at)}</td><td><StatusBadge value={invoice.status}/></td><td>{formatInvoiceAmount(invoice)}</td><td>{invoice.hosted_invoice_url&&<a className="text-action" href={invoice.hosted_invoice_url} target="_blank" rel="noreferrer">View</a>}</td></tr>)}</tbody></table>{!detail.invoices.length&&<EmptyInline text="No Stripe invoices found for this clinic."/>}</div>
        </Panel>
      </>}
      <div className="modal-actions"><Button quiet disabled={detailBusy} onClick={()=>setDetail(null)}>Close</Button></div>
    </section></div>}
  </>;
}

function Detail({ label, value }) { return <div className="platform-detail-item"><span>{label}</span><strong>{value}</strong></div>; }
