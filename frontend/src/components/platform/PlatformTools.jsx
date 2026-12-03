"use client";

// Platform-owner tools: audit trail, system health and announcements.
// These screens show counts and platform actions only, never patient data.

import { useCallback, useEffect, useState } from 'react';
import { Button, EmptyInline, HeaderIntro, Panel, StatusBadge, dateLabel, pretty, timeLabel } from '../shared/ui';
import { request } from '../../lib/api';

const when = value => value ? `${dateLabel(value)} ${timeLabel(value)}` : '—';
const AUDIT_PAGE = 50;

export function PlatformAuditLogPage({ notify }) {
  const [items, setItems] = useState([]), [offset, setOffset] = useState(0), [hasMore, setHasMore] = useState(false);
  const [action, setAction] = useState(''), [busy, setBusy] = useState(true);
  const load = useCallback(async (nextOffset = 0, term = action) => {
    setBusy(true);
    try {
      const params = new URLSearchParams({ limit: String(AUDIT_PAGE), offset: String(nextOffset) });
      if (term.trim()) params.set('action', term.trim());
      const result = await request(`/auth/platform/audit-log?${params}`);
      setItems(result.items || []); setHasMore(Boolean(result.has_more)); setOffset(nextOffset);
    } catch (error) { notify(error.message); } finally { setBusy(false); }
  }, [action, notify]);
  useEffect(() => { load(0, ''); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return <>
    <HeaderIntro eyebrow="PLATFORM ADMINISTRATION" title="Platform audit log" description="Every action taken by platform owners: account changes, clinic changes, trials and announcements." />
    <Panel title="Platform actions" subtitle="Newest first" action={<form className="table-actions" onSubmit={e => { e.preventDefault(); load(0); }}><input className="platform-filter-input" placeholder="Filter by action, e.g. user.disabled" value={action} onChange={e => setAction(e.target.value)} /><Button type="submit" quiet>Filter</Button></form>}>
      <div className="table-wrap"><table><thead><tr><th>When</th><th>Who</th><th>Action</th><th>Target</th><th>Details</th></tr></thead>
        <tbody>{items.map(item => <tr key={item.id}>
          <td>{when(item.created_at)}</td>
          <td><strong>{item.actor_name || 'Removed user'}</strong><small>{item.actor_email || ''}</small></td>
          <td>{pretty(item.action.replace(/^platform\./, '').replaceAll('.', ' '))}</td>
          <td>{item.clinic_name ? item.clinic_name : pretty(item.target_type)}<small className="mono-id">{item.target_id ? item.target_id.slice(0, 8) : ''}</small></td>
          <td className="platform-audit-details">{item.details ? Object.entries(item.details).filter(([, v]) => v !== null && v !== '').map(([k, v]) => `${pretty(k)}: ${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' · ') : '—'}</td>
        </tr>)}</tbody></table>
        {!items.length && <EmptyInline text={busy ? 'Loading audit log…' : 'No platform actions recorded yet.'} />}
      </div>
      {(hasMore || offset > 0) && <div className="table-actions"><Button quiet disabled={offset === 0 || busy} onClick={() => load(Math.max(0, offset - AUDIT_PAGE))}>Previous</Button><Button quiet disabled={!hasMore || busy} onClick={() => load(offset + AUDIT_PAGE)}>Next</Button></div>}
    </Panel>
  </>;
}

function HealthRow({ label, value, ok }) {
  return <div className="hours-row"><span>{label}</span><span className="platform-health-value">{ok !== undefined && <StatusBadge value={ok ? 'OK' : 'Needs attention'} />}<strong>{value}</strong></span></div>;
}

export function SystemHealthPage({ notify }) {
  const [data, setData] = useState(null), [busy, setBusy] = useState(true);
  const load = useCallback(async () => {
    setBusy(true);
    try { setData(await request('/auth/platform/health')); } catch (error) { notify(error.message); } finally { setBusy(false); }
  }, [notify]);
  useEffect(() => { load(); }, [load]);
  const d = data;
  return <>
    <HeaderIntro eyebrow="PLATFORM ADMINISTRATION" title="System health" description="Integrations, background jobs and AI services across all clinics." action={<Button quiet onClick={load} disabled={busy}>{busy ? 'Checking…' : 'Check again'}</Button>} />
    {!d ? <EmptyInline text={busy ? 'Checking system health…' : 'Health information is unavailable.'} /> : <div className="content-grid">
      <Panel title="Integrations" subtitle={`Checked ${when(d.checked_at)}`}>
        <HealthRow label="Stripe billing" value={d.integrations.stripe ? 'Configured' : 'Not configured'} ok={d.integrations.stripe} />
        <HealthRow label="Patient voice assistant" value={d.integrations.voice_assistant ? 'Configured' : 'Not configured'} ok={d.integrations.voice_assistant} />
        <HealthRow label="Doctor AI scribe" value={d.integrations.ai_scribe ? 'Configured' : 'Not configured'} ok={d.integrations.ai_scribe} />
      </Panel>
      <Panel title="Background jobs" subtitle="Appointment outcome checker and event queue">
        <HealthRow label="Not-attended checker" value={d.no_show_sweeper.last_run_at ? `Last run ${when(d.no_show_sweeper.last_run_at)}` : 'Not run yet'} ok={d.no_show_sweeper.healthy} />
        {d.no_show_sweeper.last_error && <HealthRow label="Last error" value={d.no_show_sweeper.last_error} />}
        <HealthRow label="Queued events" value={`${d.outbox.pending} pending · ${d.outbox.failed} failed`} ok={d.outbox.failed === 0} />
        <HealthRow label="Oldest queued event" value={when(d.outbox.oldest_pending_at)} />
      </Panel>
      <Panel title="Stripe webhooks" subtitle="Payment updates from Stripe">
        <HealthRow label="Last received" value={when(d.stripe_webhooks.last_received_at)} />
        <HealthRow label="Received in the last 24 hours" value={d.stripe_webhooks.received_last_24h} />
      </Panel>
      <Panel title="AI scribe, last 24 hours" subtitle="Across all clinics">
        <HealthRow label="Sessions" value={d.ai_scribe_last_24h.sessions} />
        <HealthRow label="Failed to start" value={d.ai_scribe_last_24h.failed_to_start} ok={d.ai_scribe_last_24h.failed_to_start === 0} />
        <HealthRow label="Ended without AI drafts" value={d.ai_scribe_last_24h.no_drafts_created} ok={d.ai_scribe_last_24h.no_drafts_created === 0} />
      </Panel>
    </div>}
  </>;
}

export function AnnouncementsPage({ notify }) {
  const [items, setItems] = useState([]), [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(''), [level, setLevel] = useState('info'), [endsAt, setEndsAt] = useState('');
  const load = useCallback(async () => {
    try { setItems(await request('/auth/platform/announcements')); } catch (error) { notify(error.message); }
  }, [notify]);
  useEffect(() => { load(); }, [load]);
  const create = async event => {
    event.preventDefault(); setBusy(true);
    try {
      await request('/auth/platform/announcements', { method: 'POST', body: { message, level, ends_at: endsAt ? new Date(endsAt).toISOString() : null } });
      setMessage(''); setEndsAt(''); setLevel('info'); notify('Announcement published'); load();
    } catch (error) { notify(error.message); } finally { setBusy(false); }
  };
  const end = async item => {
    try { await request(`/auth/platform/announcements/${item.id}/end`, { method: 'POST' }); notify('Announcement ended'); load(); }
    catch (error) { notify(error.message); }
  };
  const live = item => item.is_active && (!item.ends_at || new Date(item.ends_at) > new Date());
  return <>
    <HeaderIntro eyebrow="PLATFORM ADMINISTRATION" title="Announcements" description="Show a banner to everyone signed in to CareFlow, for example planned maintenance." />
    <div className="content-grid">
      <Panel title="New announcement" subtitle="Appears at the top of every workspace">
        <form className="stacked-form" onSubmit={create}>
          <label><span>Message</span><textarea required minLength={3} maxLength={500} rows={3} value={message} onChange={e => setMessage(e.target.value)} placeholder="CareFlow will be unavailable tonight from 11 PM to 11:30 PM for maintenance." /></label>
          <div className="field-row">
            <label className="field"><span>Type</span><select value={level} onChange={e => setLevel(e.target.value)}><option value="info">Information</option><option value="warning">Warning</option><option value="critical">Critical</option></select></label>
            <label className="field"><span>Ends <span className="optional-label">Optional</span></span><input type="datetime-local" value={endsAt} onChange={e => setEndsAt(e.target.value)} /></label>
          </div>
          <Button type="submit" disabled={busy || message.trim().length < 3}>{busy ? 'Publishing…' : 'Publish announcement'}</Button>
        </form>
      </Panel>
      <Panel title="Recent announcements" subtitle="The latest 50">
        {items.map(item => <div className="hours-row platform-announcement-row" key={item.id}>
          <span><StatusBadge value={live(item) ? 'active' : 'ended'} /> {item.message}<small className="sub-cell">{pretty(item.level)} · {when(item.starts_at)}{item.ends_at ? ` → ${when(item.ends_at)}` : ''}</small></span>
          {live(item) && <Button quiet onClick={() => end(item)}>End now</Button>}
        </div>)}
        {!items.length && <EmptyInline text="No announcements yet." />}
      </Panel>
    </div>
  </>;
}
