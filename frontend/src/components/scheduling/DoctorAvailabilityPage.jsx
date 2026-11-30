"use client";

import { useCallback, useEffect, useMemo, useState } from 'react';
import { Button, EmptyInline, HeaderIntro, Panel, StatusBadge } from '../shared/ui';
import { request } from '../../lib/api';

const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const todayLocal = () => {
  const now = new Date();
  now.setMinutes(now.getMinutes() - now.getTimezoneOffset());
  return now.toISOString().slice(0, 10);
};
const timeValue = value => String(value || '').slice(0, 5);

export function DoctorAvailabilityPage({ clinicId, notify }) {
  const [clinicHours, setClinicHours] = useState([]);
  const [rules, setRules] = useState([]);
  const [weekday, setWeekday] = useState(0);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [startDate, setStartDate] = useState(todayLocal());
  const [endDate, setEndDate] = useState('');
  const [startTime, setStartTime] = useState('');
  const [endTime, setEndTime] = useState('');

  const load = useCallback(async () => {
    setError('');
    try {
      const [hours, availability] = await Promise.all([
        request(`/auth/clinics/${clinicId}/doctor/clinic-hours`),
        request(`/auth/clinics/${clinicId}/doctor/availability`),
      ]);
      setClinicHours(hours || []);
      setRules(availability || []);
    } catch (ex) {
      setError(ex.message || 'Could not load your availability.');
    } finally {
      setLoading(false);
    }
  }, [clinicId]);

  useEffect(() => { load(); }, [load]);

  const selectedHours = useMemo(
    () => clinicHours.find(item => item.weekday === weekday),
    [clinicHours, weekday],
  );
  const clinicClosed = !selectedHours || selectedHours.is_closed;

  const saveAvailability = async event => {
    event.preventDefault();
    const body = {
      weekday,
      starts_at: startTime,
      ends_at: endTime,
      effective_from: startDate,
      effective_to: endDate || null,
    };
    setBusy(true);
    setError('');
    try {
      await request(`/auth/clinics/${clinicId}/doctor/availability`, { method: 'POST', body });
      setStartTime('');
      setEndTime('');
      setEndDate('');
      await load();
      notify('Your availability was saved');
    } catch (ex) {
      setError(ex.message || 'Could not save availability.');
    } finally {
      setBusy(false);
    }
  };

  const deactivate = async rule => {
    if (!window.confirm('Deactivate this availability rule?')) return;
    setBusy(true);
    setError('');
    try {
      await request(`/auth/clinics/${clinicId}/doctor/availability/${rule.id}`, { method: 'DELETE' });
      await load();
      notify('Availability rule deactivated');
    } catch (ex) {
      setError(ex.message || 'Could not deactivate availability.');
    } finally {
      setBusy(false);
    }
  };

  return <>
    <HeaderIntro eyebrow="DOCTOR SCHEDULE" title="My availability" description="Set the appointment windows when patients can book with you." />
    {error && <div className="form-message">{error}</div>}
    {loading ? <div className="page-loading">Loading your clinic hours…</div> : <>
      <Panel title="Clinic hours" subtitle="Your availability must stay within these hours.">
        <div className="table-wrap"><table><thead><tr><th>DAY</th><th>CLINIC HOURS</th></tr></thead><tbody>
          {WEEKDAYS.map((day, index) => {
            const hours = clinicHours.find(item => item.weekday === index);
            return <tr key={day}><td>{day}</td><td>{!hours || hours.is_closed ? 'Closed' : `${timeValue(hours.opens_at)}–${timeValue(hours.closes_at)}`}</td></tr>;
          })}
        </tbody></table></div>
      </Panel>
      <Panel title="Add an availability window" subtitle="Choose a weekday and a time range inside the clinic hours.">
        <form className="availability-form" onSubmit={saveAvailability}>
          <label className="field"><span>Weekday</span><select value={weekday} onChange={event => { setWeekday(Number(event.target.value)); setStartTime(''); setEndTime(''); }}>
            {WEEKDAYS.map((day, index) => <option value={index} key={day}>{day}</option>)}
          </select></label>
          {clinicClosed && <p className="form-helper">The clinic is closed on this weekday. Choose an open day to add availability.</p>}
          <div className="field-row">
            <label className="field"><span>Starts</span><input type="time" required disabled={clinicClosed} min={timeValue(selectedHours?.opens_at)} max={timeValue(selectedHours?.closes_at)} value={startTime} onChange={event => setStartTime(event.target.value)} /></label>
            <label className="field"><span>Ends</span><input type="time" required disabled={clinicClosed} min={startTime || timeValue(selectedHours?.opens_at)} max={timeValue(selectedHours?.closes_at)} value={endTime} onChange={event => setEndTime(event.target.value)} /></label>
          </div>
          <label className="field"><span>Effective from</span><input type="date" required min={todayLocal()} value={startDate} onChange={event => setStartDate(event.target.value)} /></label>
          <label className="field"><span>Effective to <small className="optional-label">Optional</small></span><input type="date" min={startDate || todayLocal()} value={endDate} onChange={event => setEndDate(event.target.value)} /></label>
          <Button type="submit" disabled={busy || clinicClosed}>{busy ? 'Saving…' : 'Save availability'}</Button>
        </form>
      </Panel>
    </>}
    <Panel title="My availability rules" subtitle="Only you can manage these appointment windows.">
      <div className="table-wrap"><table><thead><tr><th>DAY</th><th>TIME</th><th>EFFECTIVE PERIOD</th><th>STATUS</th><th /></tr></thead><tbody>
        {rules.map(rule => <tr key={rule.id}>
          <td>{WEEKDAYS[rule.weekday]}</td>
          <td>{timeValue(rule.starts_at)}–{timeValue(rule.ends_at)}</td>
          <td>{rule.effective_from}{rule.effective_to ? ` – ${rule.effective_to}` : ' onward'}</td>
          <td><StatusBadge value={rule.is_active ? 'active' : 'inactive'} /></td>
          <td>{rule.is_active && <Button quiet compact disabled={busy} onClick={() => deactivate(rule)}>Deactivate</Button>}</td>
        </tr>)}
      </tbody></table>{!rules.length && <EmptyInline text="You have not set any availability yet." />}</div>
    </Panel>
  </>;
}
