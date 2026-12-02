# CareFlow doctor visit scribe

This is a separate LiveKit Agents project for the doctor-led visit workflow. It
does not change the patient-facing assistant in `voice-agent/`.

## Current scope

- Runs a silent transcription and draft-generation agent in a visit room.
- Sends final transcript segments to the CareFlow backend over HTTPS.
- Uses LiveKit Inference after the session to prepare unsigned note and explicit
  prescription/lab order suggestions from the transcript.
- Never writes transcript text to worker logs or local disk, and never signs or
  submits a clinical note or order.

The backend requires the visit consent flag before creating a room and verifies
consent again for every transcript write and draft generation. One microphone
captures both people; speaker attribution is not available yet. The doctor must
review all AI suggestions. Accepting an order creates an editable draft; a
separate doctor signature is required before it becomes active.

## Local setup

From PowerShell:

```powershell
cd doctor-prescription
Copy-Item .env.example .env.local
# Fill in the SCRIBE_LIVEKIT_* values, CareFlow API URL/service token, and an
# inference model enabled for the LiveKit project.
uv sync
.\scripts\dev.ps1
```

The script maps `SCRIBE_LIVEKIT_URL`, `SCRIBE_LIVEKIT_API_KEY`, and
`SCRIBE_LIVEKIT_API_SECRET` to the standard `LIVEKIT_*` process variables that
the LiveKit SDK and CLI expect. Configure the same random
`SCRIBE_INGEST_TOKEN` in the backend `.env` and this project's `.env.local`.
Keep the scribe LiveKit values separate from the patient assistant's
`voice-agent/.env.local`.

## Current backend workflow

1. The backend creates a visit room after consent, returns a short-lived
   microphone-only doctor token, and dispatches this agent.
2. Final transcript segments are stored through the authenticated internal
   ingestion route and can be retrieved through the doctor visit API.
3. After the room ends, LiveKit Inference creates pending note and order
   suggestions that the doctor can review in the visit workspace.

## Remaining clinical workflow

1. Add clinic-specific note templates and source transcript links in the editor.
2. Add medication safety warnings to suggestions before acceptance. Keep doctor
   review and signature mandatory before any prescription becomes active.
3. Add retention controls and audit events for consent, access, edits, and
   signatures. Avoid retaining raw audio unless the clinic explicitly enables
   it under its retention policy.

The agent uses LiveKit's [Inference LLM](https://docs.livekit.io/agents/models/llm/)
for drafting and the [STT model overview](https://docs.livekit.io/agents/models/stt/)
for transcription. Configure the model in `SCRIBE_LLM_MODEL`.
