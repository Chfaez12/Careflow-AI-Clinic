"use client";

import { useState, useEffect, useMemo, useCallback } from 'react';
import { EmptyState, HeaderIntro } from '../shared/ui';
import { request } from '../../lib/api';
import { readPageCache, writePageCache } from '../../lib/pageCache';
import { Overview } from '../dashboard/Overview';
import { PatientPage } from '../patients/PatientPage';
import { AppointmentPage } from '../scheduling/AppointmentPage';
import { DoctorAvailabilityPage } from '../scheduling/DoctorAvailabilityPage';
import { MessagePage } from '../messaging/MessagePage';
import { ImportPage, TeamPage, SetupPage, WaitingRoom } from '../clinic/ClinicPages';
import { BillingDashboard, ClaimsPage } from '../billing/ClaimsPage';
import { PatientCarePage } from '../portal/PatientCarePage';
import { PortalVoiceAssistant } from '../portal/PortalVoiceAssistant';
import { VisitTools } from '../visits/VisitPages';
import { PlatformPage } from '../platform/PlatformPage';
import { AnnouncementsPage, PlatformAuditLogPage, SystemHealthPage } from '../platform/PlatformTools';
import { SubscriptionPage } from '../billing/SubscriptionPage';
import { SubscriptionsPage } from '../platform/SubscriptionsPage';
import { AccountSettingsPage } from '../account/AccountSettingsPage';
import { ReportsPage } from '../reports/ReportsPage';

export function PageContent({role,page,clinicId,session,notify,reload,setModal,query,theme,setTheme,routeDetail=null,setRouteDetail}){
  const [data,setData]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(true),[search,setSearch]=useState('');
  const path=useMemo(()=>{
    if(role==='super_admin')return page==='Clinics'?'/auth/platform/clinics?limit=51&offset=0':page==='Users'?'/auth/platform/users?limit=51&offset=0':null;
    const base=`/auth/clinics/${clinicId}`;
    if(role==='clinic_admin')return ({Overview:`${base}/setup/onboarding`,Patients:`${base}/patients?limit=50&offset=0`,Appointments:`${base}/setup/appointments?limit=50&offset=0`,Messages:null, 'Team access':`${base}/members`,Imports:`${base}/imports/patients`,'Clinic setup':`${base}/setup/profile`,Subscription:`/api/v1/subscriptions/${clinicId}`})[page]||null;
    if(role==='doctor')return ({Overview:`${base}/doctor/dashboard`, 'My patients':`${base}/doctor/patients?limit=50&offset=0`,Appointments:`${base}/doctor/appointments?limit=50&offset=0`,Messages:`${base}/messages/inbox?pending_only=false`, 'Visit notes':`${base}/doctor/dashboard`})[page]||null;
    if(role==='nurse')return ({Overview:`${base}/nurse/dashboard`,'My patients':`${base}/patients?limit=50&offset=0`,Appointments:`${base}/nurse/dashboard`,Messages:null,Vitals:`${base}/nurse/dashboard`})[page]||null;
    if(role==='receptionist')return ({Overview:`${base}/reception/dashboard`,Patients:`${base}/patients?limit=50&offset=0`,Appointments:null,'Waiting room':`${base}/reception/waiting-room`,Messages:`${base}/messages/inbox?pending_only=false`})[page]||null;
    if(role==='billing_staff')return ({Overview:`${base}/billing/dashboard`,Claims:`${base}/billing/claims`,Messages:`${base}/messages/internal-recipients`})[page]||null;
    if(role==='patient')return ({'My care':`${base}/portal/me`,Appointments:`${base}/portal/appointments`,Messages:`${base}/portal/messages`,'Health records':`${base}/portal/me`})[page]||null;
    return null;
  },[role,page,clinicId]);
  const cacheKey=`${clinicId}|${role}|${page}|${query.trim()}`;
  const load=useCallback(async()=>{
    // Show the last copy of this page right away, then refresh it in the background.
    const cached=readPageCache(cacheKey);if(cached!==undefined){setData(cached);setBusy(false)}else setBusy(true);setError('');
    const show=value=>{setData(value);writePageCache(cacheKey,value)};
    if(role==='super_admin'&&page==='Overview'){try{const [summary,clinics,users]=await Promise.all([request('/auth/platform/overview'),request('/auth/platform/clinics?limit=5'),request('/auth/platform/users?limit=5')]);show({summary,clinics,users})}catch(e){if(cached===undefined)setError(e.message)}finally{setBusy(false)}return}try{if(page==='Messages'&&role!=='patient'){const base=`/auth/clinics/${clinicId}/messages`;const inboxPath=path;const [messages,recipients]=await Promise.all([inboxPath?request(inboxPath):Promise.resolve([]),request(`${base}/internal-recipients`)]);show({messages:Array.isArray(messages)?messages:[],recipients:Array.isArray(recipients)?recipients:[]});return}if(!path){setData([]);setBusy(false);return}const supportsSearch=(role==='super_admin'&&['Clinics','Users'].includes(page))||(['doctor','nurse'].includes(role)&&page==='My patients')||(['clinic_admin','receptionist'].includes(role)&&page==='Patients');const url=new URL(path,'http://careflow.local');if(supportsSearch&&query.trim())url.searchParams.set('search',query.trim());show(await request(`${url.pathname}${url.search}`))}catch(e){if(cached===undefined)setError(e.message)}finally{setBusy(false)}},[path,role,page,query,clinicId,cacheKey]);
  // Wait briefly only while a search is being typed; plain page changes load immediately.
  useEffect(()=>{if(!query.trim()){load();return undefined}const timer=window.setTimeout(load,180);return()=>window.clearTimeout(timer)},[load,query]);
  const filtered=useMemo(()=>{if(['Patients','My patients','Clinics','Users'].includes(page))return data;const q=(search||query).trim().toLowerCase();if(!q)return data;const array=Array.isArray(data)?data:Array.isArray(data?.items)?data.items:null;if(!array)return data;return Array.isArray(data)?array.filter(item=>JSON.stringify(item).toLowerCase().includes(q)):{...data,items:array.filter(item=>JSON.stringify(item).toLowerCase().includes(q))}},[data,search,query,page]);
  if(busy)return <div className="page-loading"><span className="spinner dark"/>Loading your workspace…</div>;
  if(error)return <div className="page-error"><div className="error-symbol">!</div><h2>This page couldn’t load</h2><p>{error}</p><button className="button button-primary" onClick={load}>Try again</button></div>;
  if(page==='Reports'&&role==='clinic_admin')return <ReportsPage clinicId={clinicId}/>;
  if(page==='Overview'&&role==='billing_staff')return <BillingDashboard data={data} setPage={name=>window.dispatchEvent(new CustomEvent('careflow:navigate',{detail:name}))}/>;
  if(page==='Overview')return <Overview role={role} data={data} session={session} setPage={name=>window.dispatchEvent(new CustomEvent('careflow:navigate',{detail:name}))} setModal={setModal} clinicId={clinicId} notify={notify} reload={reload}/>;
  if(page==='Patients'||page==='My patients')return <PatientPage role={role} data={filtered} search={search} setSearch={setSearch} setModal={setModal} clinicId={clinicId} reload={reload} notify={notify} detail={routeDetail} setDetail={setRouteDetail}/>;
  if(page==='Appointments')return <AppointmentPage role={role} data={data} setModal={setModal} clinicId={clinicId} reload={reload} notify={notify}/>;
  if(page==='Availability'&&role==='doctor')return <DoctorAvailabilityPage clinicId={clinicId} notify={notify}/>;
  if(page==='Messages')return <MessagePage role={role} data={data} clinicId={clinicId} session={session} notify={notify} reload={reload}/>;
  if(page==='Imports')return <ImportPage data={data} clinicId={clinicId} notify={notify} reload={reload}/>;
  if(page==='Team access')return <TeamPage data={data} setModal={setModal} clinicId={clinicId} reload={reload} notify={notify}/>;
  if(page==='Clinic setup')return <SetupPage data={data} clinicId={clinicId} notify={notify} reload={reload}/>;
  if(page==='Waiting room')return <WaitingRoom data={data} clinicId={clinicId} notify={notify} reload={reload}/>;
  if(page==='Claims')return <ClaimsPage data={data} clinicId={clinicId} notify={notify} reload={reload} query={query}/>;
  if(page==='Subscription'&&role==='clinic_admin')return <SubscriptionPage data={data} clinicId={clinicId} reload={reload} notify={notify}/>;
  if(page==='Settings')return <AccountSettingsPage session={session} notify={notify} theme={theme} setTheme={setTheme}/>;
  if(page==='Subscriptions'&&role==='super_admin')return <SubscriptionsPage search={query} notify={notify} reload={reload}/>;
  if(page==='Voice assistant'&&role==='patient')return <><HeaderIntro eyebrow="PATIENT PORTAL" title="Voice assistant" description="Ask about appointments or get connected with your care team."/><PortalVoiceAssistant clinicId={clinicId} setModal={setModal} notify={notify}/></>;
  if(page==='Health records'||page==='My care')return <PatientCarePage data={data} page={page} clinicId={clinicId} notify={notify} reload={reload}/>;
  if(page==='Visit notes'||page==='Vitals')return <VisitTools role={role} data={data} clinicId={clinicId} notify={notify} reload={reload} detail={routeDetail} setDetail={setRouteDetail}/>;
  if(role==='super_admin'&&page==='Audit log')return <PlatformAuditLogPage notify={notify}/>;
  if(role==='super_admin'&&page==='System health')return <SystemHealthPage notify={notify}/>;
  if(role==='super_admin'&&page==='Announcements')return <AnnouncementsPage notify={notify}/>;
  if(role==='super_admin')return <PlatformPage page={page} data={filtered} setSearch={setSearch} search={search} clinicId={clinicId} notify={notify} reload={reload}/>;
  return <EmptyState title={page} description="This section isn’t available yet."/>;
}
