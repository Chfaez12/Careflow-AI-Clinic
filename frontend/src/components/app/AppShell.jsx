"use client";

import { useState, useEffect, useCallback } from 'react';
import { Icon, initials } from '../shared/ui';
import { request } from '../../lib/api';
import { clearPageCache } from '../../lib/pageCache';
import { AuthScreen, RecoveryScreen, PendingScreen } from '../auth/AuthScreens';
import { Modal } from '../dialogs/Modal';
import { LogoutConfirmation } from '../dialogs/LogoutConfirmation';
import { EmergencyMessageDialog } from '../dialogs/EmergencyMessageDialog';
import { PageContent } from '../workspace/PageContent';
import { roleNames, navByRole } from '../shared/config.js';
import { pathForRoute, routeFromPath } from '../../lib/routes.js';
import { resetIdleClock, useIdleTimeout } from '../../lib/idleTimeout';
import { connectMessageSocket } from '../../lib/messageSocket';
import { invalidateSubscriptionCache, readSubscriptionCache, SUBSCRIPTION_CACHE_TTL, writeSubscriptionCache } from '../../lib/subscriptionCache';

async function findWorkspaceResults(role, clinicId, term) {
  const q = term.trim();
  if (q.length < 2) return [];
  const params = new URLSearchParams({ search: q, limit: '6' });
  if (role === 'super_admin') {
    const [clinics, users] = await Promise.allSettled([
      request(`/auth/platform/clinics?${params}`),
      request(`/auth/platform/users?${params}`),
    ]);
    return [
      ...(clinics.status === 'fulfilled' ? clinics.value.map(item => ({ label: item.name, detail: `Clinic · ${item.slug}`, page: 'Clinics', query: item.name })) : []),
      ...(users.status === 'fulfilled' ? users.value.map(item => ({ label: item.full_name || item.email, detail: `User · ${item.email}`, page: 'Users', query: item.full_name || item.email })) : []),
    ].slice(0, 8);
  }
  if (!clinicId) return [];
  if (['clinic_admin', 'doctor', 'nurse', 'receptionist'].includes(role)) {
    const path = role === 'doctor'
      ? `/auth/clinics/${clinicId}/doctor/patients?${params}`
      : `/auth/clinics/${clinicId}/patients?${params}`;
    const data = await request(path);
    const items = Array.isArray(data) ? data : data?.items || [];
    const page = role === 'doctor' || role === 'nurse' ? 'My patients' : 'Patients';
    return items.map(item => ({ label: `${item.first_name} ${item.last_name}`.trim(), detail: 'Patient record', page, query: `${item.first_name} ${item.last_name}`.trim() }));
  }
  if (role === 'billing_staff') {
    const data = await request(`/auth/clinics/${clinicId}/billing/claims?${params}`);
    return (data.items || []).map(item => ({ label: item.patient_name || 'Patient claim', detail: `Claim · ${item.payer_name || item.status}`, page: 'Claims', query: item.patient_name || q }));
  }
  return [];
}

function App(){
  const [session,setSession]=useState(null),[loading,setLoading]=useState(true),[authMode,setAuthMode]=useState('login'),[notice,setNotice]=useState('');
  const [recoveryPath,setRecoveryPath]=useState('');
  const [clinicId,setClinicId]=useState(''),[page,setPage]=useState('Overview'),[routeDetail,setRouteDetail]=useState(null),[mobileOpen,setMobileOpen]=useState(false),[refresh,setRefresh]=useState(0),[modal,setModal]=useState(null),[query,setQuery]=useState(''),[activeQuery,setActiveQuery]=useState(''),[clinicInfo,setClinicInfo]=useState(null),[searchResults,setSearchResults]=useState([]),[searchBusy,setSearchBusy]=useState(false),[searchOpen,setSearchOpen]=useState(false);
  // Change section: always starts at the section's main view (no open chart or visit).
  const openPage=useCallback(next=>{setPage(next);setRouteDetail(null)},[]);
  // Platform announcements: loaded once per sign-in and refreshed every 5 minutes; dismissing hides one until reload.
  const [announcements,setAnnouncements]=useState([]),[dismissedAnnouncements,setDismissedAnnouncements]=useState([]);
  const [logoutPrompt,setLogoutPrompt]=useState(false),[logoutBusy,setLogoutBusy]=useState(false);
  const [emergencyAlerts,setEmergencyAlerts]=useState([]),[openEmergency,setOpenEmergency]=useState(null);
  const [notifications,setNotifications]=useState([]),[unreadNotifications,setUnreadNotifications]=useState(0),[notificationsOpen,setNotificationsOpen]=useState(false);
  const [subscriptionState,setSubscriptionState]=useState(null);
  const [theme,setTheme]=useState('dark');
  useEffect(()=>{
    try{
      const saved=window.localStorage.getItem('careflow-theme');
      if(['light','dark','system'].includes(saved))setTheme(saved);
    }catch{}
  },[]);
  useEffect(()=>{
    const media=window.matchMedia('(prefers-color-scheme: dark)');
    const apply=()=>{document.documentElement.dataset.theme=theme==='system'?(media.matches?'dark':'light'):theme};
    apply();
    if(theme!=='system')return;
    media.addEventListener('change',apply);
    return()=>media.removeEventListener('change',apply);
  },[theme]);
  const changeTheme=useCallback(value=>{
    const next=['light','dark','system'].includes(value)?value:'dark';
    setTheme(next);
    try{window.localStorage.setItem('careflow-theme',next)}catch{}
  },[]);
  const notify=useCallback((message)=>{setNotice(message);window.setTimeout(()=>setNotice(''),4500)},[]);
  const reload=useCallback(()=>{clearPageCache();setRefresh(v=>v+1)},[]);
  useEffect(()=>{const path=window.location.pathname;const params=new URLSearchParams(window.location.search);const legacyPage=params.get('page');if(legacyPage){setPage(legacyPage)}else{const route=routeFromPath(path);setPage(route.page);setRouteDetail(route.detail)}const linkType=new URLSearchParams(window.location.hash.replace(/^#/, '')).get('type');const inviteFlow=path==='/auth/accept-invite'||linkType==='invite';const recoveryFlow=path==='/auth/reset-password'||linkType==='recovery';if(inviteFlow||recoveryFlow){const flowPath=inviteFlow?'/auth/accept-invite':'/auth/reset-password';if(path!==flowPath)window.history.replaceState({},document.title,`${flowPath}${window.location.hash}`);setRecoveryPath(flowPath);setLoading(false);return}request('/auth/my-profile').then(data=>setSession(data)).catch(()=>setSession(null)).finally(()=>setLoading(false))},[]);
  useEffect(()=>{const onSessionExpired=()=>{clearPageCache();setSession(null);setClinicId('');openPage('Overview')};window.addEventListener('careflow:session-expired',onSessionExpired);return()=>window.removeEventListener('careflow:session-expired',onSessionExpired)},[]);
  useEffect(()=>{if(!session)return;const active=(session.memberships||[]).filter(m=>m.status==='active');const available=active.find(m=>m.clinic_id===clinicId)||active[0];if(available&&available.clinic_id!==clinicId)setClinicId(available.clinic_id);if(session.profile?.is_super_admin)setClinicId('')},[session,clinicId]);
  useEffect(()=>{if(!clinicId){setClinicInfo(null);return}let active=true;request(`/auth/clinics/${clinicId}/membership`).then(data=>{if(active)setClinicInfo(data.clinic||null)}).catch(()=>{if(active)setClinicInfo(null)});return()=>{active=false}},[clinicId]);
  useEffect(()=>{const onNavigate=e=>{openPage(e.detail);setActiveQuery('');setQuery('')};window.addEventListener('careflow:navigate',onNavigate);return()=>window.removeEventListener('careflow:navigate',onNavigate)},[]);
  const membership=(session?.memberships||[]).find(m=>m.clinic_id===clinicId&&m.status==='active');
  const role=session?.profile?.is_super_admin?'super_admin':membership?.role||((session?.memberships||[]).find(m=>m.status==='invited')?.role);
  // Keep the address bar in step with what is on screen (/messages,
  // /patients/<id>, ...). A new section or detail adds a history entry so Back and
  // Forward work; restoring or tidying the current address replaces it instead.
  useEffect(()=>{
    if(!session||recoveryPath)return;
    const target=pathForRoute(page,routeDetail);
    if(window.location.pathname===target&&!window.location.search)return;
    const here=routeFromPath(window.location.pathname);
    const sameView=!window.location.search.includes('page=')&&here.page===page&&here.detail===(routeDetail||null);
    const legacy=new URLSearchParams(window.location.search).has('page');
    window.history[(sameView||legacy)?'replaceState':'pushState'](window.history.state,'',target);
  },[page,routeDetail,session,recoveryPath]);
  useEffect(()=>{
    if(!session){setAnnouncements([]);return}
    let active=true;
    const load=()=>request('/auth/announcements').then(items=>{if(active)setAnnouncements(Array.isArray(items)?items:[])}).catch(()=>{});
    load();const timer=window.setInterval(load,5*60*1000);
    return()=>{active=false;window.clearInterval(timer)};
  },[session]);
  // Browser Back/Forward: show whatever the address now says.
  useEffect(()=>{
    const onPopState=()=>{const route=routeFromPath(window.location.pathname);setPage(route.page);setRouteDetail(route.detail);setActiveQuery('');setQuery('');setMobileOpen(false)};
    window.addEventListener('popstate',onPopState);
    return()=>window.removeEventListener('popstate',onPopState);
  },[]);
  // A page restored from the address bar must exist for this role (for example after
  // signing in as a different user, or an old or edited link); otherwise use Overview.
  useEffect(()=>{
    // Wait until the clinic (and so the real role) is chosen after a refresh.
    if(!role||(role!=='super_admin'&&!membership&&(session?.memberships||[]).some(m=>m.status==='active')))return;
    const allowed=new Set([...(navByRole[role]||[]).map(([label])=>label),'Overview','Settings','Subscription']);
    if(!allowed.has(page))openPage('Overview');
  },[role,page,membership,session,openPage]);
  useEffect(()=>{
    if(!clinicId||!role||role==='super_admin'){setSubscriptionState(null);return}
    let mounted=true,timer;
    const check=async()=>{
      try{
        const result=await request(`/api/v1/subscriptions/${clinicId}`);
        if(!mounted)return;
        const checked={clinic_id:clinicId,...result};
        setSubscriptionState(checked);writeSubscriptionCache(clinicId,checked);
        if(!['active','trialing'].includes(result.status))timer=window.setTimeout(check,4000);
        else if(result.cancel_at_period_end)timer=window.setTimeout(check,60000);
      }catch{
        if(mounted){setSubscriptionState(current=>current?.clinic_id===clinicId?current:{clinic_id:clinicId,status:'unknown'});timer=window.setTimeout(check,15000)}
      }
    };
    const cached=readSubscriptionCache(clinicId);
    if(cached){
      const {checkedAt,...subscription}=cached;
      setSubscriptionState(subscription);
      const age=Date.now()-checkedAt;
      if(age<SUBSCRIPTION_CACHE_TTL)timer=window.setTimeout(check,SUBSCRIPTION_CACHE_TTL-age);
      else check();
    }else{
      setSubscriptionState(current=>current?.clinic_id===clinicId?current:null);
      check();
    }
    const onSubscriptionChanged=()=>{
      invalidateSubscriptionCache(clinicId);
      window.clearTimeout(timer);
      check();
    };
    window.addEventListener('careflow:subscription-changed',onSubscriptionChanged);
    return()=>{mounted=false;window.clearTimeout(timer);window.removeEventListener('careflow:subscription-changed',onSubscriptionChanged)};
  },[clinicId,role]);
  const clinic=clinicInfo||session?.memberships?.find(m=>m.clinic_id===clinicId)?.clinic;
  const currentSubscription=subscriptionState?.clinic_id===clinicId?subscriptionState:null;
  // While the subscription check is still running, show a loading state instead of
  // briefly flashing the "workspace is locked" screen on every load.
  const subscriptionPending=Boolean(clinicId&&role&&role!=='super_admin'&&!currentSubscription);
  const subscriptionLocked=Boolean(clinicId&&role&&role!=='super_admin'&&currentSubscription&&!['active','trialing'].includes(currentSubscription.status));
  const visiblePage=subscriptionLocked&&page!=='Settings'?(role==='clinic_admin'?'Subscription':'SubscriptionRequired'):page;
  const notificationBase=role==='super_admin'?'/auth/platform/notifications':role&&clinicId?`/auth/clinics/${clinicId}/notifications`:'';
  const loadNotifications=useCallback(async()=>{
    if(!notificationBase)return;
    try{
      const result=await request(`${notificationBase}?limit=30`),items=result.items||[];
      setNotifications(items);setUnreadNotifications(Number(result.unread_count||0));
      // Fallback for FR-30 alerts if the live connection missed one: unread emergency notifications.
      const unreadEmergencies=items.filter(item=>item.event_type==='patient.message.emergency'&&!item.read_at);
      if(unreadEmergencies.length&&role==='doctor')setEmergencyAlerts(current=>{const known=new Set(current.map(alert=>alert.message_id));const added=unreadEmergencies.filter(item=>item.resource_id&&!known.has(item.resource_id)).map(item=>({message_id:item.resource_id,title:item.title,created_at:item.created_at}));return added.length?[...current,...added]:current});
    }
    catch{setNotifications([]);setUnreadNotifications(0)}
  },[notificationBase,role]);
  useEffect(()=>{
    if(!notificationBase){setNotifications([]);setUnreadNotifications(0);return}
    loadNotifications();
    const timer=window.setInterval(loadNotifications,30000);
    return()=>window.clearInterval(timer);
  },[notificationBase,loadNotifications]);
  // SRS FR-30: staff get emergency patient-message alerts live, on every page.
  // Emergency banners are for doctors only.
  const alertRole=role==='doctor';
  useEffect(()=>{
    if(!clinicId||!alertRole||subscriptionLocked)return undefined;
    return connectMessageSocket(clinicId,event=>{
      if(event?.type==='emergency.acknowledged'){setEmergencyAlerts(current=>current.map(alert=>alert.message_id===event.message_id?{...alert,handled_by:event.handled_by}:alert));loadNotifications();return}
      if(event?.type!=='emergency.alert')return;
      setEmergencyAlerts(current=>current.some(alert=>alert.message_id===event.message_id)?current:[...current,{message_id:event.message_id,title:`Emergency: message from ${event.patient_name||'a patient'}`,created_at:event.created_at}]);
      loadNotifications();
      try{const audio=new (window.AudioContext||window.webkitAudioContext)();const tone=audio.createOscillator(),gain=audio.createGain();tone.frequency.value=880;gain.gain.value=0.08;tone.connect(gain).connect(audio.destination);tone.start();tone.stop(audio.currentTime+0.35)}catch{/* sound is optional */}
    });
  },[clinicId,alertRole,subscriptionLocked,loadNotifications]);
  const resolveEmergency=async(alert,open)=>{
    setEmergencyAlerts(current=>current.filter(item=>item.message_id!==alert.message_id));
    const related=notifications.filter(item=>item.resource_id===alert.message_id&&!item.read_at);
    await Promise.allSettled(related.map(item=>request(`${notificationBase}/${item.id}/read`,{method:'PATCH'})));
    if(related.length)loadNotifications();
    if(open){setActiveQuery('');setQuery('');openPage('Messages')}
  };
  const closeEmergencyDialog=()=>setOpenEmergency(null);
  const emergencyHandled=result=>{setEmergencyAlerts(current=>current.filter(item=>item.message_id!==result.id));loadNotifications()};
  const openEmergencyPatient=(targetPage,patientId)=>{setOpenEmergency(null);setActiveQuery('');setQuery('');openPage(targetPage);setRouteDetail(patientId)};
  useEffect(()=>{
    const onMessage=()=>loadNotifications();
    window.addEventListener('careflow:message',onMessage);
    return()=>window.removeEventListener('careflow:message',onMessage);
  },[loadNotifications]);
  useEffect(()=>{
    const term=query.trim();
    if(term.length<2){setSearchResults([]);setSearchBusy(false);return}
    let active=true;
    const timer=window.setTimeout(async()=>{
      setSearchBusy(true);
      try{const results=await findWorkspaceResults(role,clinicId,term);if(active)setSearchResults(results)}
      catch{if(active)setSearchResults([])}
      finally{if(active)setSearchBusy(false)}
    },220);
    return()=>{active=false;window.clearTimeout(timer)};
  },[query,role,clinicId]);
  const pageMatches=(navByRole[role]||[]).map(([label])=>label).filter(label=>label.toLowerCase().includes(query.trim().toLowerCase())).slice(0,4).map(label=>({label,detail:'Go to page',page:label,query:''}));
  const visibleSearchResults=query.trim().length>=2?[...pageMatches,...searchResults].slice(0,8):[];
  const selectSearchResult=result=>{const committed=result.query||'';openPage(result.page);setQuery(committed);setActiveQuery(committed);setSearchOpen(false);setMobileOpen(false)};
  const openNotification=async notification=>{
    try{await request(`${notificationBase}/${notification.id}/read`,{method:'PATCH'});setNotifications(items=>items.map(item=>item.id===notification.id?{...item,read_at:new Date().toISOString()}:item));setUnreadNotifications(count=>Math.max(0,count-(notification.read_at?0:1)))}catch(error){notify(error.message);return}
    setNotificationsOpen(false);setActiveQuery('');setQuery('');if(notification.target_page)openPage(notification.target_page);
  };
  const readAllNotifications=async()=>{
    try{await request(`${notificationBase}/read-all`,{method:'POST'});const now=new Date().toISOString();setNotifications(items=>items.map(item=>({...item,read_at:item.read_at||now})));setUnreadNotifications(0)}catch(error){notify(error.message)}
  };
  const clearNotifications=async()=>{
    if(!notifications.length)return;
    try{await request(`${notificationBase}/clear-all`,{method:'DELETE'});setNotifications([]);setUnreadNotifications(0);notify('Notifications cleared')}catch(error){notify(error.message)}
  };
  const setAuth=(data,options={})=>{resetIdleClock();setSession(data);setAuthMode('login');openPage(options.startSubscription?'Subscription':'Overview');setNotice('');};
  const logout=()=>setLogoutPrompt(true);
  // Staff (not patients) are signed out after 15 minutes without activity.
  const idleSignOut=useCallback(async()=>{try{await request('/auth/logout',{method:'POST'})}catch{/* the session may already be gone */}clearPageCache();setSession(null);setClinicId('');setModal(null);setLogoutPrompt(false);openPage('Overview');setAuthMode('login');setNotice('You were signed out after 15 minutes without activity. Sign in again to continue.')},[]);
  const idle=useIdleTimeout({enabled:Boolean(session&&role&&role!=='patient'),onTimeout:idleSignOut});
  const confirmLogout=async()=>{setLogoutBusy(true);try{await request('/auth/logout',{method:'POST'});clearPageCache();setSession(null);setClinicId('');openPage('Overview');setLogoutPrompt(false)}catch(e){notify(`Couldn’t sign you out. Try again. ${e.message}`)}finally{setLogoutBusy(false)}};
  if(recoveryPath)return <RecoveryScreen invite={recoveryPath.endsWith('accept-invite')} onComplete={data=>{window.history.replaceState({},'', '/');setRecoveryPath('');if(data){setAuth(data)}else{setSession(null);setAuthMode('login');setNotice('Password updated. Sign in with your new password.')}}}/>;
  if(loading)return <div className="boot"><div className="brand-mark"><Icon name="pulse" size={22}/></div><span>CareFlow</span><div className="loading-line"/></div>;
  if(!session)return <AuthScreen mode={authMode} setMode={setAuthMode} onAuth={setAuth} notify={notify} notice={notice}/>;
  if(!role)return <><PendingScreen session={session} onLogout={logout}/>{logoutPrompt&&<LogoutConfirmation onCancel={()=>setLogoutPrompt(false)} onConfirm={confirmLogout} busy={logoutBusy}/>}</>;
  const nav=subscriptionLocked?(role==='clinic_admin'?[['Subscription','card']]:[]):(navByRole[role]||navByRole.clinic_admin).filter(([label])=>!(label==='Voice assistant'&&clinic?.features?.voice_assistant_enabled===false));
  return <div className={`app-shell ${subscriptionLocked?'subscription-locked':''}`}>
    {mobileOpen&&<button className="mobile-scrim" onClick={()=>setMobileOpen(false)} aria-label="Close navigation"/>}
    <aside className={`sidebar ${mobileOpen?'open':''}`}>
      <div className="brand-lockup"><div className="brand-mark"><Icon name="pulse" size={21}/></div><div className="brand-type">CareFlow<span>CLINIC </span></div><button className="mobile-close icon-button" onClick={()=>setMobileOpen(false)}><Icon name="close"/></button></div>
      <div className="clinic-switcher">{clinicId?<><span className="clinic-avatar">{initials(clinic?.name||'Care')}</span><span className="clinic-switch-label"><strong>{clinic?.name||'Your clinic'}</strong><small>{roleNames[role]}</small></span></>:<><span className="clinic-avatar owner">✳</span><span className="clinic-switch-label"><strong>CareFlow platform</strong><small>{roleNames[role]}</small></span></>}</div>
      <div className="nav-caption">WORKSPACE</div>
      <nav className="primary-nav">{nav.map(([label,icon])=><button key={label} onClick={()=>{openPage(label);setActiveQuery('');setQuery('');setMobileOpen(false)}} className={`nav-item ${visiblePage===label?'selected':''}`}><Icon name={icon}/><span>{label}</span>{label==='Messages'&&role!=='patient'&&<i className="nav-dot"/>}</button>)}</nav>
      {clinicId&&role==='clinic_admin'&&!subscriptionLocked&&<div className="sidebar-bottom-card"><div className="sidebar-card-icon"><Icon name="pulse"/></div><strong>Finish setting up your clinic</strong><p>A few steps remain before your team can start.</p><button onClick={()=>openPage('Clinic setup')}>View setup <Icon name="arrow" size={14}/></button></div>}
      <div className="sidebar-footer"><div className="user-mini"><div className="avatar avatar-small">{initials(session.profile?.full_name)}</div><span><strong>{session.profile?.full_name||'CareFlow user'}</strong><small>{roleNames[role]}</small></span><button className="icon-button signout" title="Sign out" onClick={logout}><Icon name="logout" size={17}/></button></div></div>
    </aside>
    <main className="main-area">
      <header className="topbar"><div className="topbar-left"><button className="mobile-menu icon-button" onClick={()=>setMobileOpen(true)}><span className="hamburger">☰</span></button><div className="breadcrumb">{role==='super_admin'?'Platform':clinic?.name||'CareFlow'} <Icon name="chevron" size={14}/> <strong>{visiblePage}</strong></div></div><div className="topbar-actions"><div className="global-search"><label className="search-box"><Icon name="search" size={17}/><input aria-label="Search workspace" placeholder="Search patients, claims, and pages…" value={query} onFocus={()=>setSearchOpen(true)} onBlur={()=>window.setTimeout(()=>setSearchOpen(false),120)} onChange={e=>{setQuery(e.target.value);if(activeQuery)setActiveQuery('');setSearchOpen(true)}} onKeyDown={e=>{if(e.key==='Escape')setSearchOpen(false);if(e.key==='Enter'&&visibleSearchResults.length)selectSearchResult(visibleSearchResults[0])}}/><kbd>↵</kbd></label>{searchOpen&&query.trim().length>=2&&<div className="global-search-results" role="listbox">{searchBusy&&<div className="global-search-hint">Searching your workspace…</div>}{!searchBusy&&visibleSearchResults.map((result,index)=><button type="button" role="option" key={`${result.page}-${result.label}-${index}`} onMouseDown={event=>event.preventDefault()} onClick={()=>selectSearchResult(result)}><span className="global-search-result-icon"><Icon name={result.detail==='Go to page'?'grid':'search'} size={15}/></span><span><strong>{result.label}</strong><small>{result.detail}</small></span><Icon name="chevron" size={14}/></button>)}{!searchBusy&&!visibleSearchResults.length&&<div className="global-search-hint">No matching patients, claims, or pages.</div>}</div>}</div>{session.memberships?.filter(m=>m.status==='active').length>1&&<select className="clinic-select" value={clinicId} onChange={e=>{setClinicId(e.target.value);openPage('Overview');setQuery('');setActiveQuery('')}}>{session.memberships.filter(m=>m.status==='active').map(m=><option key={m.clinic_id} value={m.clinic_id}>{m.clinic?.name||m.clinic_id.slice(0,8)}</option>)}</select>}<div className="notification-wrap"><button className="icon-button notification" aria-label="Notifications" aria-expanded={notificationsOpen} onClick={()=>setNotificationsOpen(open=>!open)}><Icon name="bell" size={19}/>{unreadNotifications>0&&<span className="notification-count">{unreadNotifications>99?'99+':unreadNotifications}</span>}</button>{notificationsOpen&&<section className="notification-menu" aria-label="Notifications"><div className="notification-menu-head"><div><strong>Notifications</strong><small>{unreadNotifications?`${unreadNotifications} unread`:'You’re all caught up'}</small></div><div className="notification-menu-actions">{unreadNotifications>0&&<button className="notification-action" type="button" title="Mark all as read" aria-label="Mark all notifications as read" onClick={readAllNotifications}><Icon name="check" size={16}/></button>}{notifications.length>0&&<button className="notification-action clear" type="button" title="Clear all notifications" aria-label="Clear all notifications" onClick={clearNotifications}><Icon name="trash" size={16}/></button>}</div></div><div className="notification-list">{notifications.map(item=><button type="button" key={item.id} className={`notification-item ${item.read_at?'read':''}`} onClick={()=>openNotification(item)}><span className="notification-unread-dot"/><span className="notification-copy"><strong>{item.title}</strong><small>{item.body}</small><time>{new Intl.DateTimeFormat(undefined,{dateStyle:'medium',timeStyle:'short'}).format(new Date(item.created_at))}</time></span></button>)}{!notifications.length&&<div className="notification-empty">No notifications yet. Updates about appointments, messages, and records appear here.</div>}</div></section>}</div><button type="button" className="avatar top-avatar" aria-label="View profile" title="View profile" onClick={()=>setModal({type:'profile'})}>{initials(session.profile?.full_name)}</button></div></header>
      {emergencyAlerts.map(alert=><div key={alert.message_id} className="emergency-alert" role="alert"><span className="emergency-dot" aria-hidden="true"/><div><strong>{alert.title}</strong><span>{alert.handled_by?`${alert.handled_by} is handling it.`:'Possible emergency symptoms. Read the message and contact the patient now.'}</span></div><button type="button" className="button button-danger" onClick={()=>setOpenEmergency(alert.message_id)}>View message</button><button type="button" className="icon-button" aria-label="Dismiss emergency alert" onClick={()=>resolveEmergency(alert,false)}><Icon name="close" size={15}/></button></div>)}{announcements.filter(item=>!dismissedAnnouncements.includes(item.id)).map(item=><div key={item.id} className={`announcement-banner ${item.level}`} role={item.level==='critical'?'alert':'status'}><span>{item.message}</span><button type="button" className="icon-button" aria-label="Dismiss announcement" onClick={()=>setDismissedAnnouncements(ids=>[...ids,item.id])}><Icon name="close" size={15}/></button></div>)}<div className="page-content">{subscriptionPending?<div className="page-loading"><span className="spinner dark"/>Loading your workspace…</div>:subscriptionLocked&&role!=='clinic_admin'?<div className="subscription-required"><div className="subscription-required-mark">✳</div><span className="eyebrow muted-eyebrow">Subscription required</span><h1>This workspace is unavailable</h1><p>Your clinic’s subscription isn’t active. Ask a clinic administrator to renew it to restore access to patients and scheduling.</p><button className="button button-quiet" onClick={()=>window.location.reload()}>Check again</button></div>:<PageContent key={`${role}-${visiblePage}-${clinicId}-${refresh}`} role={role} page={visiblePage} clinicId={clinicId} session={session} notify={notify} reload={reload} setModal={setModal} query={activeQuery} theme={theme} setTheme={changeTheme} routeDetail={routeDetail} setRouteDetail={setRouteDetail}/>}</div>
    </main>
    {notice&&<div className="toast"><span className="toast-check">✓</span>{notice}</div>}
    {modal&&<Modal modal={modal} onClose={()=>setModal(null)} clinicId={clinicId} role={role} reload={reload} notify={notify} session={session}/>}
    {logoutPrompt&&<LogoutConfirmation onCancel={()=>setLogoutPrompt(false)} onConfirm={confirmLogout} busy={logoutBusy}/>}
    {openEmergency&&<EmergencyMessageDialog clinicId={clinicId} messageId={openEmergency} role={role} onClose={closeEmergencyDialog} onHandled={emergencyHandled} onOpenPatient={openEmergencyPatient} onOpenMessages={()=>{const alert=emergencyAlerts.find(item=>item.message_id===openEmergency)||{message_id:openEmergency};setOpenEmergency(null);resolveEmergency(alert,true)}}/>}
    {idle.secondsLeft!=null&&<div className="modal-backdrop idle-backdrop"><section className="modal-card idle-card" role="alertdialog" aria-modal="true" aria-labelledby="idle-title" aria-describedby="idle-text"><h2 id="idle-title">Are you still there?</h2><p id="idle-text" aria-live="polite">For patient privacy, you will be signed out in <strong>{idle.secondsLeft} second{idle.secondsLeft===1?'':'s'}</strong>.</p><div className="table-actions"><button className="button button-primary" autoFocus onClick={idle.stayActive}>Stay signed in</button><button className="button button-quiet" onClick={idleSignOut}>Sign out now</button></div></section></div>}
  </div>
}

export default App;
