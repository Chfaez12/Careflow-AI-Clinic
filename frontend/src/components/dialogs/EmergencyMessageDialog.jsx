"use client";

import { useEffect, useState } from 'react';
import { Button, Icon, dateLabel, timeLabel } from '../shared/ui';
import { request } from '../../lib/api';

/** The emergency message an alert is about, for every staff member who was alerted (SRS FR-30). */
export function EmergencyMessageDialog({ clinicId, messageId, role, onClose, onHandled, onOpenPatient, onOpenMessages }) {
  const [data, setData] = useState(null), [error, setError] = useState(''), [busy, setBusy] = useState(false), [reply, setReply] = useState('');
  const base = `/auth/clinics/${clinicId}/messages/emergency/${messageId}`;
  useEffect(() => {
    let cancelled = false;
    request(base).then(result => { if (!cancelled) setData(result); }).catch(e => { if (!cancelled) setError(e.message); });
    return () => { cancelled = true; };
  }, [base]);
  const acknowledge = async () => {
    setBusy(true); setError('');
    try { const result = await request(`${base}/acknowledge`, { method: 'POST' }); setData(result); onHandled?.(result); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const sendReply = async event => {
    event.preventDefault();
    if (!reply.trim()) return;
    setBusy(true); setError('');
    try {
      await request(`${base}/reply`, { method: 'POST', body: { body: reply.trim() } });
      setReply('');
      const result = await request(base);
      setData(result); onHandled?.(result);
      // Refresh an open Messages page so the new conversation shows up.
      window.dispatchEvent(new CustomEvent('careflow:message', { detail: { type: 'resync' } }));
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const patient = data?.patient;
  const patientPage = ['doctor', 'nurse'].includes(role) ? 'My patients' : 'Patients';
  return <div className="modal-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}>
    <section className="modal-card emergency-dialog" role="dialog" aria-modal="true" aria-labelledby="emergency-title">
      <div className="modal-header">
        <div><span className="eyebrow emergency-eyebrow">Emergency message</span><h2 id="emergency-title">{patient?.name || 'Loading…'}</h2></div>
        <button className="icon-button" type="button" aria-label="Close" onClick={onClose}><Icon name="close" /></button>
      </div>
      {error && <div className="form-message">{error}</div>}
      {!data && !error && <div className="page-loading"><span className="spinner dark" />Loading message…</div>}
      {data && <>
        <blockquote className="emergency-quote">{data.body}</blockquote>
        <p className="form-helper">Sent {dateLabel(data.created_at)} at {timeLabel(data.created_at)}{data.assigned_to ? ` to ${data.assigned_to.full_name} (${data.assigned_to.role})` : ''}.</p>
        {data.handled_at
          ? <div className="form-message success">{data.handled_by?.full_name || 'A staff member'} is handling this (since {timeLabel(data.handled_at)}).</div>
          : <div className="form-message">Nobody has taken this yet. Contact the patient now, or tell them to call emergency services.</div>}
        {data.replies?.length > 0 && <div className="emergency-replies">{data.replies.map(item => <div key={item.id} className="emergency-reply"><small>{item.sender_name || 'Clinic'} replied · {timeLabel(item.created_at)}</small><p>{item.body}</p></div>)}</div>}
        {data.can_reply && <form className="emergency-reply-form" onSubmit={sendReply}>
          <label className="field"><span>Reply to the patient (they see this in their portal)</span>
            <textarea rows={3} maxLength={4000} value={reply} onChange={e => setReply(e.target.value)} placeholder="If you have chest pain now, call 1122 or go to the nearest emergency department. A doctor will call you shortly." /></label>
          <Button type="submit" disabled={busy || !reply.trim()}>{busy ? 'Sending…' : 'Send reply'}</Button>
        </form>}
        <div className="visit-summary-grid emergency-contacts">
          <div className="visit-fact"><small>Patient phone</small><strong>{patient?.phone ? <a href={`tel:${patient.phone}`}>{patient.phone}</a> : 'Not recorded'}</strong></div>
          <div className="visit-fact"><small>Emergency contact</small><strong>{patient?.emergency_contact_phone ? <><a href={`tel:${patient.emergency_contact_phone}`}>{patient.emergency_contact_phone}</a>{patient.emergency_contact_name ? ` · ${patient.emergency_contact_name}` : ''}</> : 'Not recorded'}</strong></div>
          <div className="visit-fact"><small>Date of birth</small><strong>{patient?.date_of_birth ? dateLabel(patient.date_of_birth) : '—'}</strong></div>
        </div>
        <div className="modal-actions">
          {!data.handled_at && <Button onClick={acknowledge} disabled={busy}>{busy ? 'Saving…' : "I'm handling it"}</Button>}
          {patient && <Button quiet onClick={() => onOpenPatient(patientPage, patient.id)}>Open patient record</Button>}
          {data.is_assigned_to_me && <Button quiet onClick={onOpenMessages}>Reply in Messages</Button>}
          <Button quiet onClick={onClose}>Close</Button>
        </div>
      </>}
    </section>
  </div>;
}
