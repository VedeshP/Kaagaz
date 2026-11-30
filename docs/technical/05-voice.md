# 5. Voice

Code: `agent/live_stt.py`, `agent/voice.py`, `web/app/audio.js`, `web/app/aurora.js`.

## Listening, in order of preference
1. **Live:** microphone, AudioWorklet, WebSocket `/ws/stt`, Sarvam realtime. Words appear while you speak.
2. **Browser:** Chrome's own `SpeechRecognition`, also live. Used for the rest of the visit after the first failure of 1.
3. **Record and send:** a WAV of up to 29 s to `/voice`, for browsers without 2.

### Live path
- The worklet resamples whatever rate the microphone has to 16 kHz mono PCM16 by linear interpolation and posts 100 ms
  frames. Audio captured while the socket is still connecting is kept and sent first.
- The agent relays frames to `wss://api.sarvam.ai/speech-to-text-realtime/ws`: `saaras:v4`, `stream_type=fast`,
  `mode=codemix` (Hindi in Devanagari, English words in Latin), 50 or fewer domain keyterms, and a 1.2 s silence to end
  a turn, because elderly speakers pause. The key never reaches the browser.
- Sarvam revises a partial by sending it again from the first word. The browser shows the new version only once it is
  as long as the one on screen, so the text does not flicker.
- One listening session lasts at most 60 s.

Browser messages: `ready`, `speech_start`, `partial`, `speech_end`, `final`, `done`, `error {fallback: "browser"}`.

## Speaking
- Each reply gets a key: SHA-256 of model, voice, language and text. `audio_url` is `/tts/<key>.mp3`.
- Order: committed audio (`data/audio/`, 48 fixed sentences), runtime cache, then Sarvam `bulbul:v4-flash` streamed to the
  browser while being saved.
- Errors are raised before the first byte, so the API can still answer 503 and the browser uses `speechSynthesis`.
- Because interview sentences come word for word from the rule file, most are already recorded and play at once.

Captions follow the audio position. A streamed MP3 has no known length, so it is estimated from the text.

## Live conversation states
`connecting`, `listening`, `thinking`, `speaking`, back to `listening`; `paused` on silence or a blocked microphone. The
microphone is closed while Kaagaz speaks, so it never hears itself. Pressing the button interrupts. A generation
counter (`S.gen`) discards anything that arrives after a new conversation starts.

## The glow
A WebGL fragment shader of three soft ribbons. Height follows the loudness (microphone or reply), colour moves from blue
(you) to copper (Kaagaz). Rendered at reduced resolution; `prefers-reduced-motion` slows it.

## Errors
| Code | Meaning | Browser does |
|---|---|---|
| `no_key`, `credits_exhausted`, `rate_limited`, `network`, `provider_error` | service problem | use the browser's speech |
| `bad_audio`, `too_long`, `no_speech` | recording problem | ask to say it again |

The microphone needs https or localhost.
