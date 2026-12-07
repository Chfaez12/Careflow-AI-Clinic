"use client";

import { useEffect, useRef, useState } from 'react';
import {
  Button,
  EmptyInline,
  HeaderIntro,
  Icon,
  Panel,
  SearchTools,
  StatusBadge,
  dateLabel,
  pretty,
} from '../shared/ui';
import { request } from '../../lib/api';

const PAGE_SIZE=50;
const ROLE_ORDER=['clinic_admin','doctor','nurse','receptionist','billing_staff','patient'];

// Users grouped by clinic: platform owners first, then each clinic with its
// clinic admin on top and the rest of its users by role, then users with no clinic.
function groupUsersByClinic(users){
  const owners=[],unassigned=[],clinics=new Map();
  users.forEach(user=>{
    if(user.is_super_admin){owners.push({user,role:'platform_owner'});return}
    const links=user.clinics||[];
    if(!links.length){unassigned.push({user,role:null});return}
    links.forEach(link=>{
      if(!clinics.has(link.clinic_id))clinics.set(link.clinic_id,{key:link.clinic_id,title:link.clinic_name||'Unnamed clinic',rows:[]});
      clinics.get(link.clinic_id).rows.push({user,role:link.role,membershipStatus:link.status});
    });
  });
  const rank=role=>{const i=ROLE_ORDER.indexOf(role);return i<0?ROLE_ORDER.length:i};
  const clinicGroups=[...clinics.values()].sort((a,b)=>a.title.localeCompare(b.title));
  clinicGroups.forEach(group=>group.rows.sort((a,b)=>rank(a.role)-rank(b.role)||(a.user.full_name||'').localeCompare(b.user.full_name||'')));
  return [
    ...(owners.length?[{key:'platform',title:'Platform',rows:owners}]:[]),
    ...clinicGroups,
    ...(unassigned.length?[{key:'none',title:'No clinic',rows:unassigned}]:[]),
  ];
}

function userStatus(user,membershipStatus){
  if(user.deleted_at)return 'Deleted';
  if(!user.is_active)return 'Inactive';
  if(membershipStatus&&membershipStatus!=='active')return pretty(membershipStatus);
  return 'Active';
}

export function PlatformPage({ page, data, setSearch, search, notify, reload }) {
  const [items,setItems]=useState(Array.isArray(data)?data.slice(0,PAGE_SIZE):[]);
  const [offset,setOffset]=useState(0),[hasMore,setHasMore]=useState(Array.isArray(data)&&data.length>PAGE_SIZE),[listBusy,setListBusy]=useState(false);
  const searchTimer=useRef(null);
  const [detail, setDetail] = useState(null);
  const [detailBusy, setDetailBusy] = useState(false);
  const [detailError, setDetailError] = useState('');
  const [clinicAction, setClinicAction] = useState('');
  const [confirmName, setConfirmName] = useState('');
  const [actionReason, setActionReason] = useState('');
  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState('');
  const isClinics = page === 'Clinics';
  useEffect(()=>{const rows=Array.isArray(data)?data:[];setItems(rows.slice(0,PAGE_SIZE));setOffset(0);setHasMore(rows.length>PAGE_SIZE)},[data]);
  useEffect(()=>()=>window.clearTimeout(searchTimer.current),[]);
  const loadPage=async(nextOffset=0,term=search)=>{
    setListBusy(true);
    try{
      const params=new URLSearchParams({limit:String(PAGE_SIZE+1),offset:String(nextOffset)});
      if(term?.trim())params.set('search',term.trim());
      const result=await request(`/auth/platform/${isClinics?'clinics':'users'}?${params}`);
      const rows=Array.isArray(result)?result:[];setItems(rows.slice(0,PAGE_SIZE));setHasMore(rows.length>PAGE_SIZE);setOffset(nextOffset);
    }catch(error){notify(error.message)}finally{setListBusy(false)}
  };
  const changeSearch=value=>{setSearch(value);setOffset(0);window.clearTimeout(searchTimer.current);searchTimer.current=window.setTimeout(()=>loadPage(0,value),220)};

  const closeDetail = () => {
    if (detailBusy || actionBusy) return;
    setDetail(null);
    setClinicAction('');
    setConfirmName('');
    setActionReason('');
    setDetailError('');
    setActionError('');
  };

  const openUser = async (userId) => {
    setDetail({ kind: 'user', data: null });
    setDetailBusy(true);
    setDetailError('');
    try {
      const result = await request(`/auth/platform/users/${userId}`);
      setDetail({ kind: 'user', data: result });
    } catch (error) {
      setDetailError(error.message);
    } finally {
      setDetailBusy(false);
    }
  };

  const openClinic = async (clinicId) => {
    setDetail({ kind: 'clinic', data: null, members: [] });
    setDetailBusy(true);
    setDetailError('');
    try {
      const [clinic, members] = await Promise.all([
        request(`/auth/platform/clinics/${clinicId}`),
        request(`/auth/platform/clinics/${clinicId}/members`),
      ]);
      setDetail({ kind: 'clinic', data: clinic, members });
    } catch (error) {
      setDetailError(error.message);
    } finally {
      setDetailBusy(false);
    }
  };

  const submitClinicAction = async (event) => {
    event.preventDefault();
    if (!detail?.data?.id || !clinicAction) return;
    setActionBusy(true);
    setActionError('');
    try {
      const path = `/auth/platform/clinics/${detail.data.id}`;
      const body = { confirm_clinic_name: confirmName };
      if (clinicAction === 'delete') {
        await request(path, { method: 'DELETE', body });
        notify('Clinic deleted');
      } else if (clinicAction === 'restore') {
        await request(`${path}/restore`, { method: 'POST', body });
        notify('Clinic restored');
      } else if (clinicAction === 'suspend') {
        const result = await request(`${path}/suspend`, { method: 'POST', body: { ...body, reason: actionReason || null } });
        const skipped = result.skipped_active_in_other_clinic ? `; ${result.skipped_active_in_other_clinic} kept because they work at another clinic` : '';
        notify(`Clinic suspended · ${result.accounts_disabled} accounts blocked${skipped}`);
      } else {
        const result = await request(`${path}/reactivate`, { method: 'POST', body: { ...body, reason: actionReason || null } });
        notify(`Clinic reactivated · ${result.accounts_enabled} accounts enabled`);
      }
      setClinicAction('');
      setConfirmName('');
      setActionReason('');
      setDetail(null);
      reload();
    } catch (error) {
      setActionError(error.message);
    } finally {
      setActionBusy(false);
    }
  };

  return (
    <>
      <HeaderIntro
        eyebrow="PLATFORM ADMINISTRATION"
        title={isClinics ? 'Clinic community' : 'Users'}
        description={isClinics
          ? 'Review clinic workspaces, membership, and access.'
          : 'Search users and review their clinic access.'}
      />
      <Panel
        title={page}
        subtitle={`${items.length?offset+1:0}–${offset+items.length} records${hasMore?' · more available':''}`}
        action={<SearchTools value={search} onChange={changeSearch} placeholder={`Search ${page.toLowerCase()}`} />}
      >
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {isClinics ? <><th>Clinic</th><th>Slug</th><th>Contact</th><th>Status</th><th /></> : <><th>Person</th><th>Email</th><th>Role</th><th>Status</th><th /></>}
              </tr>
            </thead>
            {isClinics ? <tbody>
              {items.map((item, index) => (
                <tr key={item.id}>
                  <td><div className="patient-cell"><div className={`avatar avatar-${index % 4}`}><Icon name="building" size={17} /></div><strong>{item.name}</strong></div></td>
                  <td className="mono-id">{item.slug}</td>
                  <td>{item.email || '—'}</td>
                  <td><StatusBadge value={item.deleted_at ? 'Deleted' : item.suspended_at ? 'Suspended' : item.is_active ? 'Active' : 'Inactive'} /></td>
                  <td><button className="button button-quiet compact" onClick={() => openClinic(item.id)}>View details</button></td>
                </tr>
              ))}
            </tbody> : groupUsersByClinic(items).map(group => (
              <tbody key={group.key}>
                <tr className="table-group-row"><td colSpan={5}><strong>{group.title}</strong><span>{group.rows.length} {group.rows.length === 1 ? 'user' : 'users'}</span></td></tr>
                {group.rows.map(({ user, role, membershipStatus }) => (
                  <tr key={`${group.key}-${user.id}`}>
                    <td><strong>{user.full_name || 'CareFlow user'}</strong></td>
                    <td>{user.email}</td>
                    <td>{role === 'platform_owner' ? 'Platform owner' : role ? pretty(role) : 'No clinic role'}</td>
                    <td><StatusBadge value={userStatus(user, membershipStatus)} /></td>
                    <td><button className="button button-quiet compact" onClick={() => openUser(user.id)}>View details</button></td>
                  </tr>
                ))}
              </tbody>
            ))}
          </table>
          {!items.length && <EmptyInline text={listBusy?`Loading ${page.toLowerCase()}…`:`No ${page.toLowerCase()} found.`} />}
        </div>
        {(hasMore||offset>0)&&<div className="table-actions"><Button quiet disabled={offset===0||listBusy} onClick={()=>loadPage(Math.max(0,offset-PAGE_SIZE))}>Previous</Button><span className="form-helper">Showing {items.length?offset+1:0}–{offset+items.length}</span><Button quiet disabled={!hasMore||listBusy} onClick={()=>loadPage(offset+PAGE_SIZE)}>Next</Button></div>}
      </Panel>

      {detail && (
        <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) closeDetail(); }}>
          <section className="modal-card platform-detail-card" role="dialog" aria-modal="true" aria-labelledby="platform-detail-title">
            <div className="modal-header">
              <div>
                <span className="eyebrow muted-eyebrow">{detail.kind === 'clinic' ? 'Clinic workspace' : 'Platform user'}</span>
                <h2 id="platform-detail-title">{detail.data?.name || detail.data?.profile?.full_name || (detailBusy ? 'Loading details…' : 'Details')}</h2>
              </div>
              <button className="icon-button" type="button" aria-label="Close details" disabled={detailBusy || actionBusy} onClick={closeDetail}><Icon name="close" /></button>
            </div>
            {detailError && <div className="form-message">{detailError}</div>}
            {detailBusy && <div className="page-loading"><span className="spinner dark" />Loading details…</div>}
            {!detailBusy && detail.data && detail.kind === 'clinic' && (
              <>
                <div className="platform-detail-grid">
                  <DetailItem label="Clinic name" value={detail.data.name} />
                  <DetailItem label="Slug" value={detail.data.slug} />
                  <DetailItem label="Contact email" value={detail.data.email} />
                  <DetailItem label="Phone" value={detail.data.phone} />
                  <DetailItem label="Timezone" value={detail.data.timezone} />
                  <DetailItem label="Created" value={dateLabel(detail.data.created_at)} />
                  <DetailItem label="Members" value={detail.data.member_count} />
                  <div className="platform-detail-item"><span>Status</span><StatusBadge value={detail.data.deleted_at ? 'Deleted' : detail.data.suspended_at ? 'Suspended' : detail.data.is_active ? 'Active' : 'Inactive'} /></div>
                  {detail.data.suspended_at && <DetailItem label="Suspended" value={`${dateLabel(detail.data.suspended_at)}${detail.data.suspension_reason ? ` · ${detail.data.suspension_reason}` : ''}`} />}
                  <div className="platform-detail-item"><span>Subscription</span><StatusBadge value={detail.data.subscription?.status || 'not_subscribed'} /></div>
                  <DetailItem label="Billing interval" value={detail.data.subscription?.plan_interval ? pretty(detail.data.subscription.plan_interval) : '—'} />
                  <DetailItem label="Billing period ends" value={dateLabel(detail.data.subscription?.current_period_end)} />
                </div>
                <Panel title="Clinic members" subtitle={`${detail.members?.length || 0} memberships`}>
                  <div className="table-wrap">
                    <table><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Status</th></tr></thead>
                      <tbody>{(detail.members || []).map((member) => <tr key={member.membership.id}><td>{member.profile.full_name || 'CareFlow user'}</td><td>{member.profile.email}</td><td>{pretty(member.membership.role)}</td><td><StatusBadge value={pretty(member.membership.status)} /></td></tr>)}</tbody>
                    </table>
                    {!detail.members?.length && <EmptyInline text="No clinic members found." />}
                  </div>
                </Panel>
                <ClinicTools clinic={detail.data} notify={notify} onChanged={() => openClinic(detail.data.id)} />
                <div className="platform-detail-actions">
                  {!detail.data.deleted_at && (detail.data.suspended_at
                    ? <button className="button button-primary" onClick={() => { setClinicAction('reactivate'); setActionError(''); }}>Reactivate clinic</button>
                    : <button className="button button-danger" onClick={() => { setClinicAction('suspend'); setActionError(''); }}>Suspend clinic and accounts</button>)}
                  {detail.data.deleted_at
                    ? <button className="button button-primary" onClick={() => { setClinicAction('restore'); setActionError(''); }}>Restore clinic</button>
                    : <button className="button button-danger" onClick={() => { setClinicAction('delete'); setActionError(''); }}>Delete clinic</button>}
                </div>
                {clinicAction && <form className="platform-confirm-form" onSubmit={submitClinicAction}>
                  <strong>{CLINIC_ACTION_TEXT[clinicAction].title}</strong>
                  <p className="modal-copy">Type <b>{detail.data.name}</b> to confirm. {CLINIC_ACTION_TEXT[clinicAction].help}</p>
                  <input aria-label="Confirm clinic name" value={confirmName} onChange={(event) => setConfirmName(event.target.value)} required minLength={2} maxLength={150} />
                  {['suspend', 'reactivate'].includes(clinicAction) && <input aria-label="Reason" placeholder="Reason (optional, saved in the audit log)" value={actionReason} onChange={(event) => setActionReason(event.target.value)} maxLength={500} />}
                  {actionError && <div className="form-message">{actionError}</div>}
                  <div className="modal-actions"><Button quiet type="button" disabled={actionBusy} onClick={() => { setClinicAction(''); setConfirmName(''); setActionReason(''); setActionError(''); }}>Cancel</Button><button className={CLINIC_ACTION_TEXT[clinicAction].danger ? 'button button-danger' : 'button button-primary'} disabled={actionBusy || confirmName.trim().toLocaleLowerCase() !== detail.data.name.trim().toLocaleLowerCase()}>{actionBusy ? 'Saving…' : CLINIC_ACTION_TEXT[clinicAction].button}</button></div>
                </form>}
              </>
            )}
            {!detailBusy && detail.data && detail.kind === 'user' && (
              <>
                <div className="platform-detail-grid">
                  <DetailItem label="Full name" value={detail.data.profile.full_name} />
                  <DetailItem label="Email" value={detail.data.profile.email} />
                  <DetailItem label="Phone" value={detail.data.profile.phone_number} />
                  <DetailItem label="Created" value={dateLabel(detail.data.profile.created_at)} />
                  <DetailItem label="Platform owner" value={detail.data.profile.is_super_admin ? 'Yes' : 'No'} />
                  <DetailItem label="Two-step verification" value={detail.data.profile.mfa_enabled ? 'On' : 'Off'} />
                  <DetailItem label="Email confirmed" value={detail.data.profile.email_verified ? 'Yes' : 'Not yet (invitation pending)'} />
                  {detail.data.profile.suspended_by_clinic_id && <DetailItem label="Disabled by" value="Clinic suspension (reactivate the clinic to restore)" />}
                  <div className="platform-detail-item"><span>Status</span><StatusBadge value={detail.data.profile.deleted_at ? 'Deleted' : detail.data.profile.is_active ? 'Active' : 'Inactive'} /></div>
                </div>
                <Panel title="Clinic memberships" subtitle={`${detail.data.memberships?.length || 0} memberships`}>
                  <div className="table-wrap"><table><thead><tr><th>Clinic</th><th>Role</th><th>Status</th></tr></thead>
                    <tbody>{(detail.data.memberships || []).map((membership) => <tr key={membership.id}><td>{membership.clinic?.name || membership.clinic_id}</td><td>{pretty(membership.role)}</td><td><StatusBadge value={pretty(membership.status)} /></td></tr>)}</tbody>
                  </table>{!detail.data.memberships?.length && <EmptyInline text="This user has no clinic memberships." />}</div>
                </Panel>
                <UserActions user={detail.data.profile} notify={notify} onDone={() => openUser(detail.data.profile.id)} />
              </>
            )}
            <div className="modal-actions"><Button quiet disabled={detailBusy || actionBusy} onClick={closeDetail}>Close</Button></div>
          </section>
        </div>
      )}
    </>
  );
}

const CLINIC_ACTION_TEXT = {
  delete: { title: 'Confirm clinic deletion', button: 'Delete clinic', danger: true,
    help: 'Staff and patients lose access to this clinic. Their accounts are not banned. You can restore it later.' },
  restore: { title: 'Confirm clinic restoration', button: 'Restore clinic', danger: false,
    help: 'Restores the clinic with its previous status and access.' },
  suspend: { title: 'Suspend clinic and all its accounts', button: 'Suspend clinic', danger: true,
    help: 'Turns the clinic off and blocks sign-in for every account tied to it: owner, staff and patients. People who also belong to another active clinic keep their account but lose access to this clinic. Nothing is deleted.' },
  reactivate: { title: 'Reactivate clinic', button: 'Reactivate clinic', danger: false,
    help: 'Turns the clinic back on and re-enables only the accounts this suspension blocked. Accounts disabled for other reasons stay disabled.' },
};

function DetailItem({ label, value }) {
  return <div className="platform-detail-item"><span>{label}</span><strong>{value ?? '—'}</strong></div>;
}


// ---------------------------------------------------------------------------
// Account recovery and access. Every action asks for the user's email, so the
// wrong account is never changed, and is written to the platform audit log.
// ---------------------------------------------------------------------------
const USER_ACTIONS = {
  'mfa-reset': { label: 'Reset two-step verification', path: 'mfa/reset', method: 'POST', danger: false, done: 'Two-step verification reset',
    help: 'Removes their authenticator. They sign in with their password and set up a new one in Settings.' },
  'password-reset': { label: 'Send password reset email', path: 'password-reset', method: 'POST', danger: false, done: 'Password reset email sent',
    help: 'Emails the user a link to choose a new password.' },
  'resend-invite': { label: 'Resend invitation', path: 'resend-invite', method: 'POST', danger: false, done: 'Invitation sent again',
    help: 'Sends the invitation email again for a user who has not accepted it yet.' },
  disable: { label: 'Disable account', path: 'disable', method: 'POST', danger: true, done: 'Account disabled',
    help: 'Blocks sign-in everywhere immediately. If this user is a clinic admin, their clinic is suspended too and every account tied to it (staff and patients) is blocked, except people who also belong to another active clinic.' },
  enable: { label: 'Enable account', path: 'enable', method: 'POST', danger: false, done: 'Account enabled',
    help: 'Lets this user sign in again. If their clinic was suspended because they were disabled, it is reactivated along with the accounts that suspension blocked.' },
};

function UserActions({ user, notify, onDone }) {
  const [action, setAction] = useState(''), [email, setEmail] = useState(''), [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const available = [
    user.mfa_enabled && 'mfa-reset',
    user.email_verified ? 'password-reset' : 'resend-invite',
    !user.is_super_admin && (user.is_active ? 'disable' : 'enable'),
  ].filter(Boolean);
  const chosen = USER_ACTIONS[action];
  const submit = async event => {
    event.preventDefault(); if (!chosen) return;
    setBusy(true); setError('');
    try {
      const result = await request(`/auth/platform/users/${user.id}/${chosen.path}`, { method: chosen.method, body: { confirm_email: email, reason: reason || null } });
      const clinics = result?.clinics_suspended?.length || result?.clinics_reactivated?.length || 0;
      notify(clinics ? `${chosen.done} · ${clinics} clinic${clinics === 1 ? '' : 's'} ${action === 'disable' ? 'suspended' : 'reactivated'}, ${result.accounts_disabled ?? result.accounts_enabled} other accounts ${action === 'disable' ? 'blocked' : 'enabled'}` : chosen.done); setAction(''); setEmail(''); setReason(''); onDone();
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  };
  return <Panel title="Account actions" subtitle="Recovery and access for this user">
    <div className="platform-detail-actions">{available.map(key => <button key={key} type="button" className={USER_ACTIONS[key].danger ? 'button button-danger' : 'button button-quiet'} onClick={() => { setAction(key); setError(''); }}>{USER_ACTIONS[key].label}</button>)}</div>
    {chosen && <form className="platform-confirm-form" onSubmit={submit}>
      <strong>{chosen.label}</strong>
      <p className="modal-copy">{chosen.help} Type <b>{user.email}</b> to confirm.</p>
      <input aria-label="Confirm email" value={email} onChange={e => setEmail(e.target.value)} required />
      <input aria-label="Reason" placeholder="Reason (optional, saved in the audit log)" value={reason} onChange={e => setReason(e.target.value)} maxLength={500} />
      {error && <div className="form-message">{error}</div>}
      <div className="modal-actions"><Button quiet type="button" disabled={busy} onClick={() => { setAction(''); setEmail(''); setReason(''); setError(''); }}>Cancel</Button>
        <button className={chosen.danger ? 'button button-danger' : 'button button-primary'} disabled={busy || email.trim().toLowerCase() !== String(user.email).toLowerCase()}>{busy ? 'Working…' : chosen.label}</button></div>
    </form>}
  </Panel>;
}

// ---------------------------------------------------------------------------
// Clinic usage (counts only, never patient data), feature switches and trials.
// ---------------------------------------------------------------------------
function ClinicTools({ clinic, notify, onChanged }) {
  const [usage, setUsage] = useState(null), [features, setFeatures] = useState(clinic.features || {});
  const [days, setDays] = useState('14'), [trialBusy, setTrialBusy] = useState(false), [featureBusy, setFeatureBusy] = useState('');
  useEffect(() => {
    let active = true;
    request(`/auth/platform/clinics/${clinic.id}/usage`).then(value => { if (active) setUsage(value); }).catch(error => notify(error.message));
    return () => { active = false; };
  }, [clinic.id, notify]);
  const toggle = async (field, value) => {
    setFeatureBusy(field);
    try { setFeatures(await request(`/auth/platform/clinics/${clinic.id}/features`, { method: 'PATCH', body: { [field]: value } })); notify(value ? 'Feature turned on' : 'Feature turned off'); }
    catch (error) { notify(error.message); } finally { setFeatureBusy(''); }
  };
  const grantTrial = async () => {
    setTrialBusy(true);
    try { const result = await request(`/auth/platform/clinics/${clinic.id}/trial`, { method: 'POST', body: { days: Number(days) } }); notify(`Trial active until ${dateLabel(result.trial_ends_at)}`); onChanged(); }
    catch (error) { notify(error.message); } finally { setTrialBusy(false); }
  };
  const members = usage?.members_by_role || {};
  const subscription = clinic.subscription || {};
  const stripeManaged = ['active', 'trialing', 'past_due', 'unpaid'].includes(subscription.status) && !subscription.manual_trial;
  return <>
    <Panel title="Usage" subtitle={usage ? `This month, since ${dateLabel(usage.month_start)}` : 'Loading usage…'}>
      {usage && <div className="platform-detail-grid">
        <DetailItem label="Patients" value={usage.patients} />
        <DetailItem label="Staff" value={Object.entries(members).filter(([role]) => role !== 'patient').reduce((sum, [, n]) => sum + n, 0)} />
        <DetailItem label="Patient portal accounts" value={members.patient || 0} />
        <DetailItem label="Appointments" value={usage.appointments_this_month} />
        <DetailItem label="Visits" value={usage.visits_this_month} />
        <DetailItem label="AI scribe sessions" value={`${usage.scribe_sessions_this_month} (${usage.scribe_minutes_this_month} min)`} />
        <DetailItem label="Voice assistant sessions" value={usage.voice_sessions_this_month} />
        <DetailItem label="Last activity" value={usage.last_activity_at ? dateLabel(usage.last_activity_at) : 'None yet'} />
      </div>}
    </Panel>
    <Panel title="Features" subtitle="Turn paid AI features on or off for this clinic">
      {[['ai_scribe_enabled', 'Doctor AI scribe', 'Live transcription and AI-drafted notes and orders during visits.'],
        ['voice_assistant_enabled', 'Patient voice assistant', 'Patients can book and manage appointments by voice.']].map(([field, label, help]) =>
        <label className="consent-check platform-feature-toggle" key={field}>
          <input type="checkbox" checked={features[field] !== false} disabled={featureBusy === field} onChange={e => toggle(field, e.target.checked)} />
          <span><strong>{label}</strong><small className="sub-cell">{help}</small></span>
        </label>)}
    </Panel>
    <Panel title="Free trial" subtitle={subscription.manual_trial ? `Trial ends ${dateLabel(subscription.current_period_end)}` : stripeManaged ? 'This clinic is billed through Stripe' : 'Give this clinic access without payment'}>
      {stripeManaged ? <p className="form-helper">Trials for Stripe subscriptions are managed in Stripe.</p> :
        <div className="table-actions"><select aria-label="Trial length" value={days} onChange={e => setDays(e.target.value)}>{[7, 14, 30, 60, 90].map(n => <option key={n} value={n}>{n} days</option>)}</select>
          <Button disabled={trialBusy} onClick={grantTrial}>{trialBusy ? 'Saving…' : subscription.manual_trial ? 'Extend trial' : 'Start trial'}</Button></div>}
      <p className="form-helper">The trial ends on its own. The clinic admin can subscribe at any time during or after it.</p>
    </Panel>
  </>;
}
