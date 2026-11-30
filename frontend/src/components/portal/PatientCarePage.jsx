"use client";

import { useCallback, useEffect, useState } from 'react';
import { EmptyInline, HeaderIntro, Metric, Panel, StatusBadge, dateLabel, pretty } from '../shared/ui';
import { AppointmentLine } from '../dashboard/Overview';
import { request } from '../../lib/api';

export function PatientCarePage({data,page,clinicId,notify,reload}) {
  const [appointments,setAppointments]=useState(data?.appointments||[]);
  const [doctors,setDoctors]=useState([]);
  const upcomingAppointments=appointments.filter(appointment=>{
    const status=String(appointment.status||'').toLowerCase();
    return new Date(appointment.starts_at)>new Date()&&!['cancelled','canceled','completed','no_show','no-show'].includes(status);
  });
  const refreshPortal=useCallback(async()=>{
    try { const d=await request(`/auth/clinics/${clinicId}/portal/doctors`); setDoctors(d); }
    catch(error) { notify(error.message); }
  },[clinicId,notify]);
  useEffect(()=>{setAppointments(data?.appointments||[])},[data?.appointments]);
  useEffect(()=>{if(clinicId)refreshPortal()},[clinicId,refreshPortal]);

  return <><HeaderIntro eyebrow="YOUR HEALTH" title={page==='My care'?'Your care, all in one place.':'Your health records.'} description="A clear, private view of your health information."/>
    {page==='My care'&&<div className="metric-grid"><Metric label="Upcoming appointments" value={upcomingAppointments.length} icon="calendar"/><Metric label="Current medications" value={data?.medications?.length||0} icon="pulse" tone="lilac"/><Metric label="Known allergies" value={data?.allergies?.length||0} icon="note" tone="peach"/></div>}
    {page==='My care'&&<Panel title="Your care team" subtitle="Doctors currently assigned to your care"><div className="record-section">{doctors.map(d=><div className="record-line" key={d.staff_member_id}><span>{d.full_name}</span><span className="subtle-text">Assigned doctor</span></div>)}{!doctors.length&&<EmptyInline text="Your assigned doctors will appear here."/>}</div></Panel>}
    <div className="content-grid"><Panel title="Appointments" subtitle="Your scheduled care">{appointments.map(a=><AppointmentLine key={a.id} item={a}/>)}{!appointments.length&&<EmptyInline text="No appointments to show."/>}</Panel><Panel title="Medications & allergies" subtitle="Information shared with your care team"><div className="record-section"><strong>Medications</strong>{(data?.medications||[]).map(m=><div className="record-line" key={m.id}><span>{m.name}</span><small>{m.dose} · {m.frequency}</small></div>)}{!data?.medications?.length&&<p className="subtle-text">No active medications listed.</p>}</div><div className="record-section"><strong>Allergies</strong>{(data?.allergies||[]).map(a=><div className="record-line" key={a.id}><span>{a.substance}</span><StatusBadge value={a.severity||a.status}/></div>)}{!data?.allergies?.length&&<p className="subtle-text">No known allergies listed.</p>}</div></Panel></div>
    <Panel title="Signed clinical notes" subtitle="Your doctor’s signed visit notes">{(data?.signed_notes||[]).map(n=><article className="clinical-note" key={n.id}><div className="note-meta">Signed {dateLabel(n.signed_at)}</div><p>{n.content}</p></article>)}{!data?.signed_notes?.length&&<EmptyInline text="Signed visit notes will appear here."/>}</Panel><Panel title="Signed orders" subtitle="Prescriptions and lab orders"><div className="table-wrap"><table><thead><tr><th>TYPE</th><th>DETAILS</th><th>STATUS</th><th>SIGNED</th></tr></thead><tbody>{(data?.signed_orders||[]).map(o=><tr key={o.id}><td>{pretty(o.order_type)}</td><td>{o.details?.name||o.notes||'—'}</td><td><StatusBadge value={o.status}/></td><td>{dateLabel(o.signed_at)}</td></tr>)}</tbody></table></div></Panel>
  </>;
}
