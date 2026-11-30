"use client";

import { useEffect, useState } from 'react';
import QRCode from 'qrcode';
import { HeaderIntro, Panel, Button } from '../shared/ui';
import { request } from '../../lib/api';

export function AccountSettingsPage({ session, notify }) {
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
      notify('Google Authenticator MFA enabled');
    } catch (ex) { setError(ex.message); }
    finally { setBusy(false); }
  };

  const disable = async event => {
    event.preventDefault();
    setBusy(true); setError('');
    try {
      await request('/auth/mfa/disable', { method: 'POST', body: { code: disableCode.trim() } });
      setEnabled(false); setDisableCode('');
      notify('Authenticator MFA disabled');
    } catch (ex) { setError(ex.message); }
    finally { setBusy(false); }
  };

  return <>
    <HeaderIntro eyebrow="ACCOUNT" title="Settings" description="Manage sign-in security for your CareFlow account." />
    <Panel title="Google Authenticator" subtitle={`Signed in as ${session.profile?.email || 'your account'}`}>
      {loading ? <p className="mfa-help">Loading security settings…</p> : enabled ? <>
        <div className="mfa-enabled"><span className="mfa-status-dot"/><div><strong>Two-step verification is on</strong><p>Use the current six-digit code from Google Authenticator every time you sign in.</p></div></div>
        <form className="mfa-form" onSubmit={disable}>
          <label className="field"><span>Authenticator code to turn it off</span><input inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} value={disableCode} onChange={event=>setDisableCode(event.target.value.replace(/\D/g,'').slice(0,6))} placeholder="000000" required/></label>
          <Button type="submit" quiet disabled={busy||disableCode.length!==6}>{busy?'Verifying…':'Turn off authenticator'}</Button>
        </form>
      </> : enrollment ? <>
        <p className="mfa-help">Scan this QR code in Google Authenticator. Then enter the six-digit code it generates to finish setup.</p>
        {qrImage&&<img className="mfa-qr" src={qrImage} alt="Google Authenticator setup QR code"/>}
        {qrError&&<p className="form-helper">The QR image could not be generated. You can still add MFA with the setup key below.</p>}
        {enrollment.secret&&<div className="mfa-manual-key"><span>Can’t scan? Enter this setup key manually</span><code>{enrollment.secret}</code></div>}
        <form className="mfa-form" onSubmit={confirmSetup}>
          <label className="field"><span>Six-digit authenticator code</span><input inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} value={code} onChange={event=>setCode(event.target.value.replace(/\D/g,'').slice(0,6))} placeholder="000000" required/></label>
          <div className="mfa-actions"><Button type="submit" disabled={busy||code.length!==6}>{busy?'Checking code…':'Enable two-step verification'}</Button><button className="button button-quiet" type="button" disabled={busy} onClick={()=>setEnrollment(null)}>Cancel</button></div>
        </form>
      </> : <>
        <p className="mfa-help">Add a second sign-in step using Google Authenticator. You’ll scan a QR code and confirm a code from the app before MFA is enabled.</p>
        <Button type="button" disabled={busy} onClick={beginSetup}>{busy?'Preparing setup…':'Set up Google Authenticator'}</Button>
      </>}
      {error&&<div className="form-message">{error}</div>}
    </Panel>
  </>;
}
