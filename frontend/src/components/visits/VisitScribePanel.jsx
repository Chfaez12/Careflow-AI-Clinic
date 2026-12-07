'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { markActivity } from '../../lib/idleTimeout';
import { Room, RoomEvent } from 'livekit-client';
import { Button, Panel, dateLabel, timeLabel } from '../shared/ui';
import { request } from '../../lib/api';

export function VisitScribePanel({ clinicId, visitId, visit, notify, onConsentChange, onDraftsReady }) {
  const base = `/auth/clinics/${clinicId}/doctor/visits/${visitId}`;
  const roomRef = useRef(null);
  const statusRef = useRef(null);
  const pollBusyRef = useRef(false);
  const [status, setStatus] = useState(null);
  const [segments, setSegments] = useState([]);
  const [liveTranscripts, setLiveTranscripts] = useState({});
  const [consentChecked, setConsentChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState('');
  // A doctor talking to the patient isn't touching the screen: keep the session alive while recording.
  useEffect(() => { if (!connected) return undefined; markActivity(); const timer = window.setInterval(markActivity, 30000); return () => window.clearInterval(timer); }, [connected]);
  statusRef.current = status;

  const refresh = useCallback(async () => {
    const [nextStatus, nextSegments] = await Promise.all([
      request(`${base}/scribe/session`),
      request(`${base}/scribe/transcript`),
    ]);
    setStatus(nextStatus);
    setSegments(nextSegments);
  }, [base]);

  useEffect(() => {
    request(`${base}/scribe/session`)
      .then(setStatus)
      .catch(() => setStatus(null));
    return () => {
      const room = roomRef.current;
      if (room) {
        room.removeAllListeners();
        room.disconnect();
        roomRef.current = null;
      }
      if (statusRef.current?.status === 'active') {
        request(`${base}/scribe/stop`, { method: 'POST' }).catch(() => {});
      }
    };
  }, [base]);

  // Drop a finished live line once the same sequence number has been saved by the backend.
  useEffect(() => {
    const saved = new Set(segments.map(segment => segment.sequence_no));
    setLiveTranscripts(current => {
      const kept = Object.entries(current).filter(([, item]) => !(item.final && saved.has(item.sequenceNo)));
      return kept.length === Object.keys(current).length ? current : Object.fromEntries(kept);
    });
  }, [segments]);

  useEffect(() => {
    const shouldPoll = status?.status === 'active'
      || (status?.status === 'ended' && status?.draft_generation_status === 'not_started');
    if (!shouldPoll) return undefined;
    let alive = true;
    const poll = async () => {
      if (pollBusyRef.current) return;
      pollBusyRef.current = true;
      try {
        const [nextStatus, nextSegments] = await Promise.all([
          request(`${base}/scribe/session`),
          request(`${base}/scribe/transcript`),
        ]);
        if (!alive) return;
        setStatus(nextStatus);
        setSegments(nextSegments);
        if (nextStatus.draft_generation_status === 'generated') onDraftsReady?.();
      } catch (ex) {
        if (alive) setError(ex.message || 'Couldn’t refresh the transcript.');
      } finally {
        pollBusyRef.current = false;
      }
    };
    poll();
    const timer = window.setInterval(poll, 1800);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [base, onDraftsReady, status?.status, status?.draft_generation_status]);

  const recordConsent = async () => {
    setBusy(true);
    setError('');
    try {
      await request(`${base}/recording-consent`, { method: 'PUT', body: { consent_given: true } });
      setConsentChecked(false);
      await onConsentChange?.();
      notify?.('Consent recorded.');
    } catch (ex) {
      setError(ex.message || 'Couldn’t record consent. Try again.');
    } finally {
      setBusy(false);
    }
  };

  const connectScribe = async () => {
    setBusy(true);
    setError('');
    let room;
    try {
      if (!visit.recording_consent) throw new Error('Record the patient’s consent before starting transcription.');
      if (visit.status !== 'in_progress') {
        throw new Error('This visit is not active. Start the consultation first.');
      }
      const session = await request(`${base}/scribe/session`, { method: 'POST' });
      room = new Room({ adaptiveStream: true, dynacast: true });
      room.registerTextStreamHandler('careflow.scribe.transcript', async (reader) => {
        const attributes = reader.info?.attributes || {};
        // Interim and final updates for one utterance share segment_id; rev orders them.
        const segmentId = attributes.segment_id || reader.info?.id;
        const rev = Number(attributes.rev || 0);
        const isFinal = attributes.final === 'true';
        const sequenceNo = Number(attributes.sequence_no) || null;
        try {
          const text = (await reader.readAll()).trim();
          if (!segmentId || !text) return;
          setLiveTranscripts(current => {
            const existing = current[segmentId];
            if (existing && (existing.final || existing.rev > rev)) return current;
            return { ...current, [segmentId]: { text, final: isFinal, rev, sequenceNo } };
          });
        } catch (streamError) {
          console.warn('Could not read live scribe transcript stream.', streamError);
        }
      });
      room.on(RoomEvent.Disconnected, () => {
        if (roomRef.current === room) {
          roomRef.current = null;
          setConnected(false);
        }
      });
      await room.connect(session.server_url, session.participant_token);
      await room.localParticipant.setMicrophoneEnabled(true);
      roomRef.current = room;
      setConnected(true);
      setStatus({
        session_id: session.session_id,
        visit_id: visitId,
        status: 'active',
        draft_generation_status: 'not_started',
        started_at: session.started_at,
      });
      await refresh();
      notify?.('Transcription started.');
    } catch (ex) {
      if (room) room.disconnect();
      setConnected(false);
      setLiveTranscripts({});
      setError(ex.message || 'Couldn’t start transcription. Try again.');
      if (status?.status !== 'active') {
        request(`${base}/scribe/session`).then(setStatus).catch(() => setStatus(null));
      }
    } finally {
      setBusy(false);
    }
  };

  const stopScribe = async () => {
    setBusy(true);
    setError('');
    try {
      const result = await request(`${base}/scribe/stop`, { method: 'POST' });
      const room = roomRef.current;
      roomRef.current = null;
      if (room) {
        room.removeAllListeners();
        room.disconnect();
      }
      setConnected(false);
      setLiveTranscripts({});
      setStatus(result);
      await refreshTranscript();
      notify?.('Transcription stopped. Preparing AI suggestions…');
    } catch (ex) {
      setError(ex.message || 'Couldn’t stop transcription. Try again.');
    } finally {
      setBusy(false);
    }
  };

  const refreshTranscript = async () => {
    try {
      setSegments(await request(`${base}/scribe/transcript`));
    } catch {
      // Transcript remains available from the next refresh if the room just closed.
    }
  };

  return (
    <Panel title="Visit scribe" subtitle="With the patient’s consent, your microphone is transcribed live. CareFlow doesn’t store the audio, and AI suggestions stay unsigned until you review them.">
      {!visit.recording_consent ? (
        <div className="scribe-consent">
          <label className="consent-check">
            <input type="checkbox" checked={consentChecked} onChange={event => setConsentChecked(event.target.checked)} />
            <span>Patient has given permission to transcribe this consultation.</span>
          </label>
          <Button disabled={!consentChecked || busy} onClick={recordConsent}>{busy ? 'Saving…' : 'Record consent'}</Button>
        </div>
      ) : (
        <div className="scribe-controls">
          <div className="scribe-indicator">
            <span className={`scribe-dot ${connected ? 'is-connected' : status?.status === 'active' ? 'is-active' : ''}`} />
            <span>{connected ? 'Microphone connected' : status?.status === 'active' ? 'Session active · microphone disconnected' : status?.status === 'ended' && status?.draft_generation_status === 'not_started' ? 'Saving transcript and preparing drafts…' : status?.status === 'ended' ? 'Session ended' : status?.status === 'failed' ? 'Transcription couldn’t start' : 'Consent recorded'}</span>
          </div>
          {status?.status === 'active' ? (
            <div className="scribe-buttons">
              {!connected && <Button disabled={busy} onClick={connectScribe}>{busy ? 'Connecting…' : 'Reconnect microphone'}</Button>}
              <Button quiet disabled={busy} onClick={stopScribe}>{busy ? 'Stopping…' : 'Stop transcription'}</Button>
            </div>
          ) : status?.status === 'ended' ? (
            <Button quiet disabled>Transcription ended</Button>
          ) : status?.status === 'failed' ? (
            <Button quiet disabled>Contact support</Button>
          ) : (
            <Button disabled={busy || visit.status !== 'in_progress'} onClick={connectScribe}>
              {busy ? 'Starting…' : 'Start transcription'}
            </Button>
          )}
        </div>
      )}

      {error && <div className="form-message scribe-error" role="alert">{error}</div>}
      {status?.started_at && <p className="scribe-started">Session started {timeLabel(status.started_at)}</p>}
      {status?.status === 'ended' && status?.draft_generation_status === 'not_started' && <p className="scribe-processing" role="status">Saving the transcript and preparing AI suggestions. This usually takes under a minute.</p>}
      {status?.draft_generation_status === 'generated' && <p className="scribe-generated">AI note and order suggestions are ready in the draft review panel.</p>}
      {status?.draft_generation_status === 'not_available' && <p className="scribe-disclaimer">No AI suggestions were created for this visit. You can still document it manually using the transcript.</p>}

      <div className="scribe-transcript" aria-live="polite" aria-label="Visit transcript">
        {!segments.length && !Object.keys(liveTranscripts).length ? (
          <p className="scribe-empty">The transcript appears here as you speak.</p>
        ) : segments.map(segment => (
          <article className="scribe-segment" key={segment.id}>
            <div><strong>Conversation</strong><time>{dateLabel(segment.created_at)} · {timeLabel(segment.created_at)}</time></div>
            <p>{segment.text}</p>
          </article>
        ))}
        {Object.entries(liveTranscripts).map(([segmentId, item]) => (
          <article className="scribe-segment scribe-segment-live" key={`live-${segmentId}`}>
            <div><strong>Conversation · live</strong><span>{item.final ? 'Saving…' : 'Transcribing…'}</span></div>
            <p>{item.text}</p>
          </article>
        ))}
      </div>
      <p className="scribe-disclaimer">One microphone records the room, so speakers aren’t labelled. Check the transcript before using it in clinical notes.</p>
    </Panel>
  );
}
