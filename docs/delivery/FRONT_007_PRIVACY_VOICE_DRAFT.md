# Voice and microphone privacy section: held draft (store prep O3)

**Status: HELD. Not published.** This is not the privacy policy and changes no public page. It is for founder or legal review. Nothing here may go into `gravitre.app/privacy` or a store listing until every HOLD line is settled and the text is approved.

- Source: [Core's O1 inventory](https://github.com/cesarbohjr/gravitre-saas-backend/issues/638#issuecomment-7665284300), read from `development` `c2a44f9c6`. It covers code only, not production settings or provider accounts.
- Directive: [7665367246](https://github.com/cesarbohjr/gravitre-saas-backend/issues/638#issuecomment-7665367246) says to keep code paths, derived Voice data, unknown production settings and third-party retention apart, and to make no unverified claim.

## 1. Code paths (what the code at `c2a44f9c6` does)

| Path | What it does with the microphone | Basis |
|---|---|---|
| Live voice socket `/api/voice/pipecat/ws` (phone, desktop, web) | Streams microphone audio to the speech-to-text provider. No code writes the audio to storage, a table or a file | Core O1 §1. Gated by `VOICE_PIPECAT_ENABLED`; see §3 |
| `/api/voice/stt`, `/api/voice/stt/live` | Reads the recording into memory, sends it to the speech-to-text provider, returns the transcript. Not stored | Core O1 §1 |
| `/api/voice/tts` | Sends the assistant's reply text to the text-to-speech provider. No user audio | Core O1 §2 |
| Tone-of-voice analysis (`AcousticTapProcessor`) | Keeps at most the last 8 seconds of microphone audio in memory, once per session, then clears it | Core O1 §1 |
| Transcripts | Saved as chat history (`conversations` / `conversation_messages`), the same as typed chat. No voice-specific expiry | Core O1 §3 |
| Training | Gravitre trains only with an organization's own versioned consent, limited to that organization. Acoustic features are excluded from learning | Core O1 §4 (`app/ml/training_consent.py`) |
| Custom agent voices (`agent_custom_voices`) | Stores voice samples a user chooses to upload. Not microphone capture | Core O1 §1. Include only if the apps offer it (they don't today) |
| Phone calls (Twilio) | Separate from the apps' microphone | Core O1 §2. Out of scope for the app policy unless phone voice is offered |

## 2. Derived Voice data

- **Transcripts** of what you say, kept with the conversation like typed messages.
- **Tone-of-voice features** from the 8-second analysis: prosody features, flags and a confidence score, saved in `audit_events` (`voice.acoustic.analyzed`, `voice.acoustic.flagged_for_review`) and linked to the user and conversation. They are not audio and are not used for training.

**Deletion: no promise can be made today.** Deleting a conversation sets `deleted_at` only: the messages stay, and no job purges them. Transcripts are therefore kept until an operator hard-deletes them. Whether deleting a conversation or an account should remove transcripts and tone-of-voice records is an open **product decision** (Core change, separate approval). This also blocks verified account deletion (store prep O2).

## 3. Unknown production settings (HOLD until checked by the owner)

| Setting | Why it matters | Who checks |
|---|---|---|
| `VOICE_PIPECAT_ENABLED` in production | Whether the live socket is used at all | Founder / Core |
| `VOICE_PIPECAT_STT` (Deepgram, or OpenAI `whisper-1`) | Which provider hears the audio | Founder / Core |
| Twilio call recording | Only if phone voice is offered | Founder |

## 4. Third-party retention and training (HOLD: provider account terms not verified)

| Provider | Receives | Retention | Trains on it? |
|---|---|---|---|
| Deepgram (speech to text) | Microphone audio | NOT VERIFIED | NOT VERIFIED. The code does not send `mip_opt_out=true`; the account-level setting must be checked |
| OpenAI `whisper-1` (only if configured) | Microphone audio | NOT VERIFIED | NOT VERIFIED |
| ElevenLabs (text to speech) | The assistant's reply text | NOT VERIFIED | NOT VERIFIED |
| OpenAI and/or Anthropic (language model, per the organization's policy) | Each turn's transcript | NOT VERIFIED | NOT VERIFIED |

## Draft wording (only what the code supports; HOLD lines stay out until settled)

> **Voice and microphone.** When you use Talk or Voice, Gravitre uses your microphone only while you are speaking to it. Your audio is sent to our speech-to-text provider to turn it into text, and we do not store the recording. To understand your tone, we briefly keep up to 8 seconds of audio in memory and then discard it; we keep only the resulting measurements (not audio), and we don't use them to train models.
>
> What you say is saved as text in your conversation, the same way as a typed message. **[HOLD: retention and deletion of transcripts and tone measurements, pending the product decision above.]**
>
> Spoken replies are created by our text-to-speech provider from the reply text; it does not receive your voice. **[HOLD: name providers and their retention and training terms once the account settings are confirmed.]**
>
> Gravitre does not use your voice or transcripts to train models unless your organization has given consent for its own workspace.

Claims deliberately left out: any deletion timeline, "we delete your transcripts", "providers don't keep your data", "no one trains on your voice".
