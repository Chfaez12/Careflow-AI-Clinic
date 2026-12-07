"use client";

import { useCallback, useEffect, useState } from 'react';
import { Button, EmptyInline, HeaderIntro, Metric, Panel } from '../shared/ui';
import { request } from '../../lib/api';

const money = value => new Intl.NumberFormat('en-PK', { style: 'currency', currency: 'PKR', maximumFractionDigits: 0 }).format(Number(value || 0));
const percent = value => value == null ? '—' : `${Math.round(Number(value) * 1000) / 10}%`;
const minutes = value => value == null ? '—' : `${Math.round(Number(value))} min`;
const hours = value => value == null ? '—' : `${Number(value).toLocaleString('en', { maximumFractionDigits: 1 })} h`;
const monthLabel = key => { const [year, month] = key.split('-').map(Number); return new Intl.DateTimeFormat('en', { month: 'short', year: '2-digit' }).format(new Date(year, month - 1, 1)); };
const isoDate = date => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;

function presetRange(preset) {
  const today = new Date();
  if (preset === 'this_month') return { start: isoDate(new Date(today.getFullYear(), today.getMonth(), 1)), end: isoDate(today) };
  if (preset === 'last_month') return { start: isoDate(new Date(today.getFullYear(), today.getMonth() - 1, 1)), end: isoDate(new Date(today.getFullYear(), today.getMonth(), 0)) };
  if (preset === 'year') return { start: isoDate(new Date(today.getFullYear(), 0, 1)), end: isoDate(today) };
  return { start: isoDate(new Date(today.getFullYear(), today.getMonth() - 5, 1)), end: isoDate(today) };
}

/** Simple grouped bar chart; each series is { key, label, className, format }. */
function BarChart({ rows, labelOf, series, label }) {
  const max = Math.max(1, ...rows.flatMap(row => series.map(item => Number(row[item.key] || 0))));
  return <><div className="revenue-chart" role="img" aria-label={label}>
    {rows.map(row => <div className="revenue-month" key={labelOf(row)}>
      <div className="revenue-bars">{series.map(item => <span key={item.key} className={`revenue-bar ${item.className}`} style={{ height: `${(Number(row[item.key] || 0) / max) * 100}%` }} title={`${item.label}: ${item.format(row[item.key])}`} />)}</div>
      <small>{labelOf(row)}</small>
    </div>)}
  </div><div className="revenue-legend">{series.map(item => <span key={item.key}><i className={item.className} />{item.label}</span>)}</div></>;
}

function UtilizationBar({ value }) {
  const share = Math.min(1, Number(value || 0));
  return <div className="util-cell"><div className="util-track"><span style={{ width: `${share * 100}%` }} className={value > 0.9 ? 'high' : value < 0.5 ? 'low' : ''} /></div><span>{percent(value)}</span></div>;
}

function OperationsView({ report }) {
  const wait = report.wait_times || {}, attend = report.attendance || {}, util = report.utilization || {};
  const months = (report.by_month || []).map(row => ({ ...row, no_show_percent: row.no_show_rate == null ? 0 : row.no_show_rate * 100 }));
  return <>
    <div className="metric-grid">
      <Metric label="Average wait" value={minutes(wait.average_minutes)} change={wait.visits_measured ? `median ${minutes(wait.median_minutes)} · ${wait.visits_measured} visits` : 'no visits measured yet'} icon="pulse" />
      <Metric label="No-show rate" value={percent(attend.no_show_rate)} change={`${attend.no_shows || 0} of ${(attend.attended || 0) + (attend.no_shows || 0)} past appointments`} icon="calendar" tone="peach" />
      <Metric label="Doctor utilization" value={percent(util.utilization)} change={`${hours(util.booked_hours)} booked of ${hours(util.available_hours)}`} icon="team" tone="sky" />
      <Metric label="Cancellations" value={percent(attend.cancellation_rate)} change={`${attend.cancelled || 0} of ${attend.appointments || 0} booked`} icon="close" tone="lilac" />
    </div>
    <div className="content-grid admin-grid">
      <Panel title="Waiting and attendance by month" subtitle="Average wait in minutes and no-show rate (%)">
        {months.length ? <BarChart rows={months} labelOf={row => monthLabel(row.month)} label="Average wait and no-show rate by month"
          series={[{ key: 'average_wait_minutes', label: 'Average wait (min)', className: 'billed', format: minutes }, { key: 'no_show_percent', label: 'No-show rate (%)', className: 'collected', format: value => `${Math.round(value)}%` }]} /> : <EmptyInline text="No appointments in this period." />}
      </Panel>
      <Panel title="Wait details" subtitle="Measured from appointment time (or late check-in) to consultation start">
        <div className="visit-summary-grid">
          <div className="visit-fact"><small>Median wait</small><strong>{minutes(wait.median_minutes)}</strong></div>
          <div className="visit-fact"><small>Slowest 10% waited over</small><strong>{minutes(wait.p90_minutes)}</strong></div>
          <div className="visit-fact"><small>Waited over 30 min</small><strong>{wait.waited_over_30_minutes ?? 0} visits</strong></div>
          <div className="visit-fact"><small>Check-in to room</small><strong>{minutes(wait.average_check_in_to_room_minutes)}</strong></div>
          <div className="visit-fact"><small>Patients seen</small><strong>{attend.attended || 0}</strong></div>
          <div className="visit-fact"><small>Still upcoming</small><strong>{attend.upcoming || 0}</strong></div>
        </div>
      </Panel>
    </div>
    <Panel title="Busiest days" subtitle="Booked time as a share of doctors' available time, by weekday">
      <div className="table-wrap"><table><thead><tr><th>Day</th><th>Available</th><th>Booked</th><th>Utilization</th></tr></thead>
        <tbody>{(report.by_weekday || []).filter(row => row.available_hours || row.booked_hours).map(row => <tr key={row.weekday}><td><strong>{row.weekday}</strong></td><td>{hours(row.available_hours)}</td><td>{hours(row.booked_hours)}</td><td><UtilizationBar value={row.utilization} /></td></tr>)}</tbody>
      </table>{!(report.by_weekday || []).some(row => row.available_hours || row.booked_hours) && <EmptyInline text="No doctor availability set for this period. Doctors set it on their Availability page." />}</div>
    </Panel>
    <Panel title="By doctor" subtitle="Appointments, attendance, waiting and utilization">
      <div className="table-wrap"><table><thead><tr><th>Doctor</th><th>Appointments</th><th>Seen</th><th>No-show rate</th><th>Average wait</th><th>Booked / available</th><th>Utilization</th></tr></thead>
        <tbody>{(report.by_doctor || []).map(row => <tr key={row.doctor_id || 'none'}><td><strong>{row.doctor_name}</strong></td><td>{row.appointments}</td><td>{row.attended}</td><td>{percent(row.no_show_rate)}</td><td>{minutes(row.average_wait_minutes)}</td><td>{hours(row.booked_hours)} / {hours(row.available_hours)}</td><td><UtilizationBar value={row.utilization} /></td></tr>)}</tbody>
      </table>{!(report.by_doctor || []).length && <EmptyInline text="No appointments in this period." />}</div>
    </Panel>
    <p className="form-helper">Utilization above 100% means doctors were booked beyond the hours they made available. Waits before the appointment time (early arrivals) are not counted.</p>
  </>;
}

function RevenueView({ report }) {
  const totals = report.totals || {};
  const doctors = report.by_doctor || [];
  return <>
    <div className="metric-grid">
      <Metric label="Collected" value={money(totals.collected)} change={`${percent(totals.collection_rate)} of billed`} icon="card" />
      <Metric label="Billed" value={money(totals.billed)} change={`${totals.claims || 0} bills · ${totals.billed_visits || 0} visits`} icon="receipt" tone="sky" />
      <Metric label="Outstanding" value={money(totals.outstanding)} change="owed by patients and insurers" icon="pulse" tone="peach" />
      <Metric label="Rejected claims" value={totals.rejected_claims || 0} change={`${percent(totals.rejection_rate)} · ${money(totals.rejected_amount)}`} icon="close" tone="lilac" />
    </div>
    <div className="content-grid admin-grid">
      <Panel title="Billed vs collected" subtitle="By month, in your clinic's time zone">
        {(report.by_month || []).length ? <BarChart rows={report.by_month} labelOf={row => monthLabel(row.month)} label="Billed and collected amounts by month"
          series={[{ key: 'billed', label: 'Billed', className: 'billed', format: money }, { key: 'collected', label: 'Collected', className: 'collected', format: money }]} /> : <EmptyInline text="No months in this period." />}
      </Panel>
      <Panel title="Where the money comes from" subtitle="Collected in this period">
        <div className="visit-summary-grid">
          <div className="visit-fact"><small>From patients</small><strong>{money(totals.collected_from_patients)}</strong></div>
          <div className="visit-fact"><small>From insurers</small><strong>{money(totals.collected_from_payers)}</strong></div>
          {(report.by_billing_type || []).map(row => <div className="visit-fact" key={row.billing_type}><small>{row.billing_type === 'self_pay' ? 'Self-pay bills' : 'Insurance claims'}</small><strong>{money(row.collected)}</strong></div>)}
          <div className="visit-fact"><small>Collected per billed visit</small><strong>{money(totals.collected_per_visit)}</strong></div>
          <div className="visit-fact"><small>Patient balances due</small><strong>{money(totals.outstanding_patient_balance)}</strong></div>
          <div className="visit-fact"><small>Waiting on insurers</small><strong>{money(totals.outstanding_with_payers)}</strong></div>
        </div>
      </Panel>
    </div>
    <Panel title="Revenue by doctor" subtitle="Based on the doctor who saw the patient">
      <div className="table-wrap"><table>
        <thead><tr><th>Doctor</th><th>Visits</th><th>Bills</th><th>Billed</th><th>Collected</th></tr></thead>
        <tbody>{doctors.map(row => <tr key={row.doctor_id || 'none'}><td><strong>{row.doctor_name}</strong></td><td>{row.visits}</td><td>{row.claims}</td><td>{money(row.billed)}</td><td>{money(row.collected)}</td></tr>)}</tbody>
      </table>{!doctors.length && <EmptyInline text="No bills in this period." />}</div>
    </Panel>
    <p className="form-helper">Amounts in Pakistani rupees (PKR). Cancelled bills are left out.</p>
  </>;
}

const TABS = [['operations', 'Operations'], ['revenue', 'Revenue']];

export function ReportsPage({ clinicId }) {
  const [tab, setTab] = useState('operations');
  const [range, setRange] = useState(() => presetRange('six_months'));
  const [preset, setPreset] = useState('six_months');
  const [doctorId, setDoctorId] = useState('');
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setBusy(true); setError('');
    try {
      const params = new URLSearchParams({ start: range.start, end: range.end });
      if (doctorId) params.set('doctor_id', doctorId);
      const result = await request(`/auth/clinics/${clinicId}/reports/${tab}?${params}`);
      setReport({ tab, data: result });
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }, [clinicId, range, doctorId, tab]);
  useEffect(() => { load(); }, [load]);

  const choosePreset = value => { setPreset(value); if (value !== 'custom') setRange(presetRange(value)); };
  const current = report?.tab === tab ? report.data : null;

  return <>
    <HeaderIntro eyebrow="CLINIC OWNER" title="Reports" description="How your clinic is running: waiting times, attendance, doctor utilization and revenue." action={<Button quiet onClick={load} disabled={busy}>Refresh</Button>} />
    <div className="report-tabs" role="tablist">{TABS.map(([key, label]) => <button key={key} role="tab" aria-selected={tab === key} className={`filter-pill ${tab === key ? 'active' : ''}`} onClick={() => setTab(key)}>{label}</button>)}</div>
    <div className="filters-row revenue-filters">
      <label className="field"><span>Period</span><select value={preset} onChange={e => choosePreset(e.target.value)}>
        <option value="this_month">This month</option><option value="last_month">Last month</option><option value="six_months">Last 6 months</option><option value="year">This year</option><option value="custom">Custom</option>
      </select></label>
      <label className="field"><span>From</span><input type="date" value={range.start} max={range.end} onChange={e => { setPreset('custom'); setRange(r => ({ ...r, start: e.target.value })); }} /></label>
      <label className="field"><span>To</span><input type="date" value={range.end} min={range.start} onChange={e => { setPreset('custom'); setRange(r => ({ ...r, end: e.target.value })); }} /></label>
      <label className="field"><span>Doctor</span><select value={doctorId} onChange={e => setDoctorId(e.target.value)}>
        <option value="">All doctors</option>{(current?.doctors || report?.data?.doctors || []).map(d => <option key={d.id} value={d.id}>{d.full_name}</option>)}
      </select></label>
    </div>
    {error && <div className="form-message">{error}</div>}
    {!current ? (busy ? <div className="page-loading"><span className="spinner dark" />Loading report…</div> : null)
      : tab === 'operations' ? <OperationsView report={current} /> : <RevenueView report={current} />}
    {current && <p className="form-helper">Period {current.period?.start} to {current.period?.end} · times in {current.period?.timezone}.</p>}
  </>;
}
