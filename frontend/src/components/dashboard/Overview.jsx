"use client";

import { Button, EmptyInline, HeaderIntro, Icon, Metric, Panel, StatusBadge, dateLabel, initials, pretty, timeLabel } from '../shared/ui';
import { AddPatientMenu } from '../patients/PatientActions';

export function Overview({role,data,setPage,setModal,clinicId,notify,reload}){
  const name=(data?.profile?.full_name||'').split(' ')[0]||'there';
  const date=new Intl.DateTimeFormat('en',{weekday:'long',month:'long',day:'numeric'}).format(new Date());
  const patientUpcomingAppointments=(data?.appointments||[]).filter(appointment=>{
    const status=String(appointment.status||'').toLowerCase();
    return new Date(appointment.starts_at)>new Date()&&!['cancelled','canceled','completed','no_show','no-show'].includes(status);
  });
  if(role==='super_admin'){
    const summary=data?.summary||{};
    const currencies=summary.mrr_by_currency||[];
    const mrr=currencies.length===1?new Intl.NumberFormat(undefined,{style:'currency',currency:currencies[0].currency,maximumFractionDigits:0}).format(currencies[0].amount):currencies.length?`${currencies.length} currencies`:'—';
    const pastDue=summary.status_counts?.past_due||0;
    return <><HeaderIntro eyebrow="PLATFORM OVERVIEW" title="The bigger picture." description="A clear view across your CareFlow community." action={<Button icon="plus" onClick={()=>setPage('Clinics')}>Explore clinics</Button>}/><div className="metric-grid"><Metric label="Registered clinics" value={summary.clinic_count??'—'} icon="building"/><Metric label="People on platform" value={summary.user_count??'—'} icon="users" tone="lilac"/><Metric label="Active subscriptions" value={summary.active_subscription_count??'—'} icon="receipt" tone="sky"/><Metric label="Monthly recurring revenue" value={mrr} change={pastDue?`${pastDue} past due`:undefined} icon="pulse" tone="peach"/></div><Panel title="Platform administration" subtitle={`${summary.subscription_count??0} subscriptions · ${pastDue} past-due accounts`}><div className="shortcut-grid"><Shortcut icon="building" title="Clinics" text="Review clinic workspaces and access" onClick={()=>setPage('Clinics')}/><Shortcut icon="receipt" title="Subscriptions" text="Review billing status and invoices" onClick={()=>setPage('Subscriptions')}/><Shortcut icon="team" title="Users" text="Find people across the platform" onClick={()=>setPage('Users')}/></div></Panel></>;
  }
  if(role==='patient')return <><HeaderIntro eyebrow="YOUR CARE" title={`Hello, ${data?.patient?.first_name||name}.`} description="Your care, appointments, and clinic messages in one place."/><div className="metric-grid"><Metric label="Upcoming appointments" value={patientUpcomingAppointments.length} icon="calendar"/><Metric label="Active medications" value={(data?.medications||[]).length} icon="pulse" tone="lilac"/><Metric label="Health records" value={(data?.signed_notes||[]).length} icon="note" tone="sky"/></div><div className="content-grid"><Panel title="Next appointment" subtitle="Your upcoming visit" action={<button className="link-button" onClick={()=>setPage('Appointments')}>View all <Icon name="arrow" size={14}/></button>}>{patientUpcomingAppointments.length?patientUpcomingAppointments.slice(0,1).map(a=><AppointmentLine key={a.id} item={a}/>):<EmptyInline text="No upcoming appointments yet."/>}</Panel><Panel title="A little peace of mind" subtitle="Your care team is here for you"><div className="care-note"><span className="care-note-icon"><Icon name="message"/></span><div><strong>Have a question?</strong><p>Send a secure message to your care team whenever you need help.</p><Button quiet onClick={()=>setPage('Messages')}>Open messages</Button></div></div></Panel></div></>;
  if(role==='clinic_admin'){
    const checks=data?.checklist||{};const completed=Object.values(checks).filter(Boolean).length;
    return <><div className="welcome-row"><div><div className="eyebrow muted-eyebrow">{date.toUpperCase()}</div><h1>A better day starts here, {name}.</h1><p>Your clinic is in good hands. Here’s the view from today.</p></div><AddPatientMenu setModal={setModal}/></div><div className="metric-grid"><Metric label="Setup progress" value={`${completed}/${Object.keys(checks).length||6}`} change={data?.complete?'Ready to go':'Keep building'} icon="pulse"/><Metric label="Patient records" value={data?.counts?.patients??'—'} icon="users" tone="lilac"/><Metric label="Care team" value={data?.counts?.doctors??'—'} change="active doctors" icon="team" tone="sky"/><Metric label="Import activity" value={data?.counts?.imported_jobs??0} change="patient uploads" icon="upload" tone="peach"/></div><div className="content-grid admin-grid"><Panel title="Your clinic, at a glance" subtitle="Small steps create a smoother practice." action={<button className="link-button" onClick={()=>setPage('Clinic setup')}>Clinic setup <Icon name="arrow" size={14}/></button>}><SetupProgress checklist={checks} setPage={setPage}/></Panel><Panel title="Make it yours" subtitle="Get your team and patient list into CareFlow."><div className="action-stack"><ActionCard icon="team" title="Invite your team" text="Bring your doctors and staff into the clinic." onClick={()=>setPage('Team access')}/><ActionCard icon="upload" title="Import patient records" text="Bring existing patient data with you." onClick={()=>setPage('Imports')}/><ActionCard icon="message" title="Staff conversations" text="Coordinate securely with your clinic team." onClick={()=>setPage('Messages')}/></div></Panel></div></>;
  }
  const isDoc=role==='doctor',isNurse=role==='nurse',isReception=role==='receptionist';
  const appointments=data?.appointments||[],activeVisits=data?.active_visits||[];
  const arrivals=appointments.filter(item=>['arrived','in_room'].includes(item.status));
  const pendingMessages=data?.messages_needing_review||[];
  return <>
    <div className="welcome-row">
      <div>
        <div className="eyebrow muted-eyebrow">{date.toUpperCase()}</div>
        <h1>{isDoc?`Good morning, ${name}.`:isNurse?`Here for the details, ${name}.`:isReception?`Let’s make today flow, ${name}.`:`Welcome, ${name}.`}</h1>
        <p>{isDoc?'Your schedule, your patients, and the work that matters today.':isNurse?'A thoughtful view of your patients and their care.':isReception?'Everything at the front desk, in one clear view.':'Your clinic work at a glance.'}</p>
      </div>
      {isReception&&<Button icon="plus" onClick={()=>setModal({type:'appointment'})}>New appointment</Button>}
    </div>
    <div className="metric-grid">
      <Metric label="Today’s appointments" value={appointments.length} icon="calendar"/>
      <Metric label={isDoc?'Active visits':isNurse?'Active patient visits':'Checked in'} value={isReception?arrivals.length:activeVisits.length} icon="pulse" tone="lilac"/>
      <Metric label="Patients in your care" value={data?.assigned_patient_count??data?.assigned_patients?.length??'—'} icon="users" tone="sky"/>
      {!isNurse&&<Metric label={isReception?'Still scheduled':'Needs your attention'} value={isReception?appointments.filter(item=>['scheduled','confirmed','requested','booked'].includes(item.status)).length:pendingMessages.length} icon={isReception?'calendar':'message'} tone="peach"/>}
    </div>
    <div className="content-grid">
      <Panel title="Today’s schedule" subtitle="A calm look at what’s coming up" action={<button className="link-button" onClick={()=>setPage('Appointments')}>Full schedule <Icon name="arrow" size={14}/></button>}>
        {appointments.length?appointments.slice(0,5).map((item,index)=><ScheduleLine key={item.id} item={item} index={index}/>):<EmptyInline text="No appointments on the schedule just yet."/>}
      </Panel>
      <Panel title={isReception?'Waiting room':isNurse?'Patients in your care':'Care team inbox'} subtitle={isDoc?'Patient messages that need attention':isNurse?'Patients assigned to you':'The details that need a closer look'} action={<button className="link-button" onClick={()=>setPage(isReception?'Waiting room':isNurse?'My patients':'Messages')}>View all <Icon name="arrow" size={14}/></button>}>
        {isDoc&&pendingMessages.slice(0,3).map(message=><div className="attention-line" key={message.id}>
          <span className={`priority-dot ${message.triage_level||'routine'}`}/>
          <div><strong>{message.patient_name||'Patient'} · {pretty(message.triage_level||'routine')} message</strong><p>{message.body}</p><small>{dateLabel(message.created_at)} · {timeLabel(message.created_at)}</small></div>
        </div>)}
        {isDoc&&!pendingMessages.length&&<div className="quiet-empty"><span>✳</span><strong>All caught up</strong><p>No patient messages need your attention.</p></div>}
        {isNurse&&(data?.assigned_patients||[]).slice(0,5).map(patient=><div className="attention-line" key={patient.id}>
          <span className="priority-dot routine"/><div><strong>{patient.first_name} {patient.last_name}</strong><p>Assigned patient</p></div>
        </div>)}
        {isNurse&&!data?.assigned_patients?.length&&<EmptyInline text="No patients are assigned to your care yet."/>}
        {isReception&&arrivals.slice(0,5).map(item=><div className="attention-line" key={item.id}>
          <span className="priority-dot urgent"/><div><strong>{item.patient_name||'Patient'}</strong><p>{dateLabel(item.starts_at)} · {timeLabel(item.starts_at)}</p></div><StatusBadge value={item.status}/>
        </div>)}
        {isReception&&!arrivals.length&&<EmptyInline text="Checked-in patients will appear here."/>}
      </Panel>
    </div>
  </>;
}

export function SetupProgress({checklist,setPage}){const labels={clinic_profile:'Complete your clinic profile',business_hours:'Set your clinic hours',active_doctor:'Add an active doctor',doctor_availability:'Set doctor availability',room_configured:'Add a room',patient_record_imported:'Import your patient records'};return <div className="checklist">{Object.entries(labels).map(([key,label],i)=><button key={key} className={`check-row ${checklist[key]?'done':''}`} onClick={()=>setPage(key==='patient_record_imported'?'Imports':'Clinic setup')}><span className="check-circle">{checklist[key]?'✓':<span>{String(i+1).padStart(2,'0')}</span>}</span><span>{label}</span>{!checklist[key]&&<Icon name="chevron" size={16}/>}</button>)}</div>}

export function ScheduleLine({item,index}){return <div className="schedule-line"><div className="schedule-time">{timeLabel(item.starts_at)}</div><div className={`schedule-mark mark-${index%4}`}/><div className="schedule-person"><div className={`avatar avatar-${index%4}`}>{initials(item.patient_name)}</div><div><strong>{item.patient_name||'Patient appointment'}</strong><small>{item.reason||'Follow-up visit'}</small></div></div><StatusBadge value={item.status}/></div>}

export function AppointmentLine({item}){return <div className="next-appointment"><div className="appointment-date"><strong>{new Intl.DateTimeFormat('en',{day:'2-digit'}).format(new Date(item.starts_at))}</strong><span>{new Intl.DateTimeFormat('en',{month:'short'}).format(new Date(item.starts_at))}</span></div><div><strong>{item.reason||'Clinic visit'}</strong><p>{dateLabel(item.starts_at)} · {timeLabel(item.starts_at)}</p></div><StatusBadge value={item.status}/></div>}

export function Shortcut({icon,title,text,onClick}){return <button className="shortcut" onClick={onClick}><div className="shortcut-icon"><Icon name={icon}/></div><div><strong>{title}</strong><p>{text}</p></div><Icon name="arrow" size={16}/></button>}

export function ActionCard({icon,title,text,onClick}){return <button className="action-card" onClick={onClick}><span className="action-icon"><Icon name={icon}/></span><span><strong>{title}</strong><small>{text}</small></span><Icon name="chevron" size={16}/></button>}
