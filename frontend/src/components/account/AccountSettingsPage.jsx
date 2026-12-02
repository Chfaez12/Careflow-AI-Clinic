"use client";

import { useEffect, useState } from 'react';
import QRCode from 'qrcode';
import { HeaderIntro, Panel, Button } from '../shared/ui';
import { request } from '../../lib/api';

export function AccountSettingsPage({ session, notify, theme = 'light', setTheme = () => {} }) {
  const [enabled, setEnabled] = useState(false);
  const [enrollment, setEnrollment] = useState(null);
  const [code, setCode] = useState('');
  const [disableCode, setDisableCode] = useState('');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [qrError, setQrError] = useState(false);
  const [qrImage, setQrImage] = useState('');

  const refresh = async () => {
    const status = await request('/auth/mfa/status');
    setEnabled(Boolean(status.enabled));
  };

  useEffect(() => {
    let active = true;
    request('/auth/mfa/status')
      .then(status => { if (active) setEnabled(Boolean(status.enabled)); })
      .catch(ex => { if (active) setError(ex.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    setQrImage('');
    setQrError(false);
    if (!enrollment?.uri) {
      setQrError(Boolean(enrollment));
      return () => { active = false; };
    }
    QRCode.toDataURL(enrollment.uri, {
      errorCorrectionLevel: 'M',
      margin: 2,
      width: 240,
      color: { dark: '#173d36', light: '#ffffff' },
    }).then(image => {
      if (active) setQrImage(image);
    }).catch(() => {
      if (active) setQrError(true);
    });
    return () => { active = false; };
  }, [enrollment]);

  const beginSetup = async () => {
    setBusy(true); setError('');
    try {
      setEnrollment(await request('/auth/mfa/enroll', { method: 'POST' }));
      setCode('');
      setQrError(false);
    } catch (ex) { setError(ex.message); }
    finally { setBusy(false); }
  };

  const confirmSetup = async event => {
    event.preventDefault();
    if (!enrollment) return;
    setBusy(true); setError('');
    try {
      await request('/auth/mfa/verify', { method: 'POST', body: {
        factor_id: enrollment.factor_id,
        challenge_id: enrollment.challenge_id,
        code: code.trim(),
      } });
      setEnrollment(null); setCode(''); await refresh();
      notify('Two-step verification turned on');
    } catch (ex) { setError(ex.message); }
    finally { setBusy(false); }
  };

  const disable = async event => {
    event.preventDefault();
    setBusy(true); setError('');
    try {
      await request('/auth/mfa/disable', { method: 'POST', body: { code: disableCode.trim() } });
      setEnabled(false); setDisableCode('');
      notify('Two-step verification turned off');
    } catch (ex) { setError(ex.message); }
    finally { setBusy(false); }
  };

  return <>
    <HeaderIntro eyebrow="ACCOUNT" title="Settings" description="Manage how CareFlow looks and how you sign in." />
    <Panel title="Appearance" subtitle="Choose a theme for this browser. Changes save automatically.">
      <div className="theme-options" role="group" aria-label="Appearance theme">
        <button type="button" className={`theme-choice ${theme==='system'?'selected':''}`} aria-pressed={theme==='system'} onClick={()=>setTheme('system')}>
          <span className="theme-choice-icon" aria-hidden="true">◐</span><span><strong>System</strong><small>Match your device setting</small></span>
        </button>
        <button type="button" className={`theme-choice ${theme==='light'?'selected':''}`} aria-pressed={theme==='light'} onClick={()=>setTheme('light')}>
          <span className="theme-choice-icon" aria-hidden="true">☀</span><span><strong>Light</strong><small>Light background for bright rooms</small></span>
        </button>
        <button type="button" className={`theme-choice ${theme==='dark'?'selected':''}`} aria-pressed={theme==='dark'} onClick={()=>setTheme('dark')}>
          <span className="theme-choice-icon" aria-hidden="true">☾</span><span><strong>Dark</strong><small>Dark background for low light</small></span>
        </button>
      </div>
    </Panel>
    <Panel title="Google Authenticator" subtitle={`Signed in as ${session.profile?.email || 'your account'}`}>
      {loading ? <p className="mfa-help">Loading security settings…</p> : enabled ? <>
        <div className="mfa-enabled"><span className="mfa-status-dot"/><div><strong>Two-step verification is on</strong><p>You’ll enter a six-digit code from Google Authenticator each time you sign in.</p></div></div>
        <form className="mfa-form" onSubmit={disable}>
          <label className="field"><span>Enter an authenticator code to turn it off</span><input inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} value={disableCode} onChange={event=>setDisableCode(event.target.value.replace(/\D/g,'').slice(0,6))} placeholder="000000" required/></label>
          <Button type="submit" quiet disabled={busy||disableCode.length!==6}>{busy?'Verifying…':'Turn off two-step verification'}</Button>
        </form>
      </> : enrollment ? <>
        <p className="mfa-help">Scan this QR code with Google Authenticator, then enter the six-digit code it shows to finish setup.</p>
        {qrImage&&<img className="mfa-qr" src={qrImage} alt="Google Authenticator setup QR code"/>}
        {qrError&&<p className="form-helper">The QR code couldn’t be displayed. Use the setup key below instead.</p>}
        {enrollment.secret&&<div className="mfa-manual-key"><span>Can’t scan the code? Enter this setup key in the app</span><code>{enrollment.secret}</code></div>}
        <form className="mfa-form" onSubmit={confirmSetup}>
          <label className="field"><span>Six-digit authenticator code</span><input inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} value={code} onChange={event=>setCode(event.target.value.replace(/\D/g,'').slice(0,6))} placeholder="000000" required/></label>
          <div className="mfa-actions"><Button type="submit" disabled={busy||code.length!==6}>{busy?'Verifying…':'Turn on two-step verification'}</Button><button className="button button-quiet" type="button" disabled={busy} onClick={()=>setEnrollment(null)}>Cancel</button></div>
        </form>
      </> : <>
        <p className="mfa-help">Protect your account with a code from Google Authenticator each time you sign in. Setup takes about a minute.</p>
        <Button type="button" disabled={busy} onClick={beginSetup}>{busy?'Preparing setup…':'Set up Google Authenticator'}</Button>
      </>}
      {error&&<div className="form-message">{error}</div>}
    </Panel>
  </>;
}
