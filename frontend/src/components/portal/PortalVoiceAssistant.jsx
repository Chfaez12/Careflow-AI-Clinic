"use client";

import { useEffect, useRef, useState } from 'react';
import { DisconnectReason, Room, RoomEvent, Track } from 'livekit-client';
import { Button, Panel } from '../shared/ui';
import { request } from '../../lib/api';

export function PortalVoiceAssistant({ clinicId, setModal, notify }) {
  const [turns, setTurns] = useState([]);
  const [message, setMessage] = useState('');
  const [connecting, setConnecting] = useState(false);
  const [connected, setConnected] = useState(false);
  const [sending, setSending] = useState(false);
  const [consent, setConsent] = useState(false);
  const [microphoneEnabled, setMicrophoneEnabled] = useState(false);
  const [statusText, setStatusText] = useState('Type a message or start a conversation.');
  const roomRef = useRef(null);
  const connectionRef = useRef(null);
  const audioRef = useRef(null);
  const transcriptRef = useRef(null);
  const finalizedTranscriptIds = useRef(new Set());
  const transcriptTurnIds = useRef(new Map());

  useEffect(() => {
    const streaming = turns.some(turn => turn.streaming);
    transcriptRef.current?.scrollTo({
      top: transcriptRef.current.scrollHeight,
      behavior: streaming ? 'auto' : 'smooth',
    });
  }, [turns]);

  useEffect(() => () => {
    const room = roomRef.current;
    if (room) {
      room.removeAllListeners();
      room.disconnect();
    }
  }, []);

  const addTurn = (turn, replaceId = null) => {
    setTurns(items => {
      if (replaceId) {
        const index = items.findIndex(item => item.id === replaceId);
        if (index >= 0) {
          const updated = [...items];
          updated[index] = { ...updated[index], ...turn };
          return updated;
        }
      }
      return [...items, turn];
    });
  };

  const setTranscriptText = (id, role, text, isFinal, complete = false) => {
    if (!text || (!isFinal && finalizedTranscriptIds.current.has(id))) return;
    if (isFinal) finalizedTranscriptIds.current.add(id);
    setTurns(items => {
      let turnId = transcriptTurnIds.current.get(id);
      if (!turnId) {
        const latest = items[items.length - 1];
        turnId = role === 'you' && latest?.role === 'you' && latest.source === 'transcription'
          ? latest.id
          : id;
        transcriptTurnIds.current.set(id, turnId);
      }
      const index = items.findIndex(item => item.id === turnId);
      if (index < 0) {
        return [...items, {
          id: turnId,
          role,
          source: 'transcription',
          transcriptSegments: [{ id, text }],
          text,
          streaming: !complete,
        }];
      }
      const updated = [...items];
      // LiveKit sends interim and final streams for the same segment_id.
      // Replace the segment text so its final transcript doesn't duplicate
      // words already shown from interim updates. Consecutive user segments
      // are grouped into one message when speech pauses split a sentence.
      const segments = [...(updated[index].transcriptSegments || [])];
      const segmentIndex = segments.findIndex(segment => segment.id === id);
      if (segmentIndex < 0) segments.push({ id, text });
      else segments[segmentIndex] = { ...segments[segmentIndex], text };
      updated[index] = {
        ...updated[index],
        role,
        source: 'transcription',
        transcriptSegments: segments,
        text: segments.map(segment => segment.text).filter(Boolean).join(' '),
        streaming: !complete,
      };
      return updated;
    });
  };

  const openAction = action => {
    if (action === 'book_appointment') setModal({ type: 'patientBooking' });
    if (action === 'view_appointments') window.dispatchEvent(new CustomEvent('careflow:navigate', { detail: 'Appointments' }));
    if (action === 'contact_care_team') window.dispatchEvent(new CustomEvent('careflow:navigate', { detail: 'Messages' }));
  };

  const connectRoom = async () => {
    if (roomRef.current?.state === 'connected') return roomRef.current;
    if (connectionRef.current) return connectionRef.current;

    setConnecting(true);
    setStatusText('Connecting to CareFlow…');
    connectionRef.current = (async () => {
      const session = await request(`/auth/clinics/${clinicId}/portal/voice/session`, { method: 'POST' });
      const room = new Room({ adaptiveStream: true, dynacast: true });
      roomRef.current = room;
      room.registerTextStreamHandler('lk.transcription', async (reader, participantInfo) => {
        const attributes = reader.info?.attributes || {};
        const speaker = participantInfo.identity === room.localParticipant.identity ? 'you' : 'assistant';
        const segmentId = attributes['lk.segment_id'] || reader.info?.id || `${participantInfo.identity}-${Date.now()}`;
        const id = `transcript-${participantInfo.identity}-${segmentId}`;
        const isFinal = attributes['lk.transcription_final'] === 'true';
        if (isFinal) finalizedTranscriptIds.current.add(id);
        let transcript = '';
        try {
          for await (const chunk of reader) {
            transcript += chunk;
            setTranscriptText(id, speaker, transcript, isFinal);
          }
          if (transcript) setTranscriptText(id, speaker, transcript, isFinal, true);
        } catch {
          // Keep any text already received. LiveKit may abort a transcript stream
          // when the speaker is interrupted, in which case the partial text matches
          // what was actually spoken.
          if (transcript) setTranscriptText(id, speaker, transcript, isFinal, true);
          setStatusText('Part of the transcript couldn’t be displayed. You can keep talking.');
        }
      });
      room.on(RoomEvent.DataReceived, (payload, participant, _kind, topic) => {
        if (topic !== 'careflow.appointment.updated' || participant?.kind !== 'agent') return;
        try {
          const update = JSON.parse(new TextDecoder().decode(payload));
          if (update.type !== 'appointment.updated' || update.clinic_id !== clinicId) return;
          const actionLabel = update.action === 'book' ? 'booked' : update.action === 'reschedule' ? 'rescheduled' : 'cancelled';
          const when = update.starts_at ? ` for ${new Date(update.starts_at).toLocaleString()}` : '';
          addTurn({
            id: `appointment-update-${update.appointment_id}-${Date.now()}`,
            role: 'assistant',
            text: `CareFlow confirmed your appointment was ${actionLabel}${when}. Your appointment list is up to date.`,
            action: 'view_appointments',
          });
          notify(`Appointment ${actionLabel} and confirmed by CareFlow.`);
          window.dispatchEvent(new CustomEvent('careflow:appointment-updated', { detail: update }));
        } catch {
          // Ignore malformed or unrelated room data; appointment state still
          // comes from the authenticated CareFlow API.
        }
      });
      room.on(RoomEvent.TrackSubscribed, track => {
        if (track.kind === Track.Kind.Audio && audioRef.current) {
          const element = track.attach();
          element.autoplay = true;
          audioRef.current.appendChild(element);
        }
      });
      room.on(RoomEvent.TrackUnsubscribed, track => {
        track.detach().forEach(element => element.remove());
      });
      room.on(RoomEvent.ParticipantConnected, participant => {
        if (participant.kind === 'agent') setStatusText('CareFlow is ready.');
      });
      room.on(RoomEvent.Disconnected, reason => {
        if (roomRef.current === room) {
          roomRef.current = null;
          setConnected(false);
          setMicrophoneEnabled(false);
          // The assistant closes the room itself after a long silence.
          setStatusText(reason === DisconnectReason.ROOM_DELETED
            ? 'The conversation ended after a period of silence. Send a message or tap Talk by voice to start again.'
            : 'Conversation disconnected. Send a message to reconnect.');
        }
      });
      await room.connect(session.server_url, session.participant_token);
      setConnected(true);
      setStatusText(room.remoteParticipants.size ? 'CareFlow is ready.' : 'Connected. Waiting for CareFlow…');
      return room;
    })();

    try {
      return await connectionRef.current;
    } catch (error) {
      const room = roomRef.current;
      roomRef.current = null;
      if (room) await room.disconnect().catch(() => {});
      setConnected(false);
      setStatusText('Couldn’t connect to the assistant. Try again in a moment.');
      throw error;
    } finally {
      connectionRef.current = null;
      setConnecting(false);
    }
  };

  const sendText = async event => {
    event.preventDefault();
    const clean = message.trim();
    if (!clean || sending) return;
    setSending(true);
    setMessage('');
    const id = `text-${Date.now()}`;
    addTurn({ id, role: 'you', text: clean });
    try {
      const room = await connectRoom();
      await room.localParticipant.sendText(clean, { topic: 'lk.chat' });
      setStatusText('Message sent. CareFlow is responding…');
    } catch (error) {
      if (error.message === 'The voice assistant is not configured yet.') {
        try {
          const result = await request(`/auth/clinics/${clinicId}/portal/assistant/respond`, {
            method: 'POST',
            body: { message: clean },
          });
          addTurn({ id: `${id}-reply`, role: 'assistant', text: result.response, action: result.action });
          if (result.urgency === 'emergency') notify('For an emergency, contact local emergency services now.');
          setStatusText('Text chat is ready. Voice isn’t available right now.');
        } catch (fallbackError) {
          addTurn({ id: `${id}-error`, role: 'assistant', text: fallbackError.message || 'Couldn’t send your message. Try again.' });
        }
      } else {
        addTurn({ id: `${id}-error`, role: 'assistant', text: error.message || 'Couldn’t send your message. Try again.' });
      }
    } finally {
      setSending(false);
    }
  };

  const toggleMicrophone = async () => {
    if (!consent) return;
    try {
      const room = await connectRoom();
      await room.localParticipant.setMicrophoneEnabled(!microphoneEnabled);
      const enabled = !microphoneEnabled;
      setMicrophoneEnabled(enabled);
      setStatusText(enabled ? 'Microphone on. CareFlow is listening.' : 'Microphone off. You can continue by text.');
    } catch (error) {
      notify(error.message || 'Couldn’t start voice. Check your microphone permission and try again.');
    }
  };

  const endConversation = async () => {
    const room = roomRef.current;
    roomRef.current = null;
    if (room) {
      room.removeAllListeners();
      await room.disconnect();
    }
    audioRef.current?.replaceChildren();
    setConnected(false);
    setMicrophoneEnabled(false);
    transcriptTurnIds.current.clear();
    finalizedTranscriptIds.current.clear();
    setStatusText('Conversation ended. Your messages remain visible here.');
  };

  return <Panel title="CareFlow assistant">
    <div className="portal-voice-assistant">
      <div className="voice-session-status" role="status" aria-live="polite"><span className={connected?'voice-live-indicator':''}/>{statusText}</div>
      <div className="voice-transcript" ref={transcriptRef} aria-live="polite" aria-label="Conversation">
        {!turns.length&&<p className="subtle-text">Ask about an appointment, or type a message to get started.</p>}
        {turns.map(turn=><div className={`voice-turn ${turn.role}`} key={turn.id}><strong>{turn.role==='you'?'You':'CareFlow'}</strong><p>{turn.text}{turn.streaming&&<span className="voice-stream-cursor" aria-label="CareFlow is speaking"/>}</p>{turn.role==='assistant'&&turn.action&&turn.action!=='none'&&<button className="button button-quiet compact" type="button" onClick={()=>openAction(turn.action)}>{turn.action==='book_appointment'?'Book an appointment':turn.action==='view_appointments'?'Open appointments':'Message my care team'}</button>}</div>)}
        {(connecting||sending)&&<div className="voice-turn assistant"><strong>CareFlow</strong><p>{connecting?'Connecting…':'Thinking…'}</p></div>}
      </div>
      <form className="voice-composer" onSubmit={sendText}>
        <input value={message} onChange={event=>setMessage(event.target.value)} maxLength={2000} placeholder="Message CareFlow…" aria-label="Message the CareFlow assistant"/>
        <Button type="submit" disabled={!message.trim()||sending}>Send</Button>
      </form>
      <div className="voice-session-controls">
        <label className="voice-consent"><input type="checkbox" checked={consent} disabled={microphoneEnabled} onChange={event=>setConsent(event.target.checked)}/><span>Stream my voice to the assistant when the microphone is on.</span></label>
        <Button type="button" quiet disabled={!consent||connecting} onClick={toggleMicrophone}>{microphoneEnabled?'Turn microphone off':'Talk by voice'}</Button>
        {connected&&<Button type="button" quiet onClick={endConversation}>End conversation</Button>}
      </div>
      <div className="voice-audio-output" ref={audioRef} aria-hidden="true"/>
    </div>
  </Panel>;
}
