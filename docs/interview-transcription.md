# Interview answer transcription

The input selector controls how a candidate's recorded answer becomes text. It is
independent of browser/provider playback of the interviewer's saved reply. Streaming
transcription is the default; the browser remembers the signed-in owner's choice.
Choose another mode between answers in Interview settings. Recorded-audio fallback
messages remain beside the answer controls.

Voice modes keep a complete WebM or MP4 recording for preview and fallback. Transcribe recording
appears only in recorded mode or after live recognition failed at any point in the current
recording; a live answer that succeeded already has its words in the box. Browser
dictation appears live in the same answer box used for typing; streaming dictation appears
there a few seconds after Pause recording (see Streaming transcription). Interim words
update in place after any existing authored text, and the final transcript replaces
that provisional portion. The answer box stays editable during recording and finalization. Manual edits protect
the text already shown; new dictated words continue after it. Submission and another
capture wait until recording and recognition finish. Completed dictation appends to existing authored text once; later callbacks,
manual corrections and new interview revisions cannot overwrite the reviewed answer.
Discarding audio keeps reviewed text. Explicit Submit sends exactly that edited text
through the typed-answer contract. Browser and streaming results need no audio upload;
complete-recording review uploads once for transcription and never retranscribes on Submit. Supplied text remains
untrusted candidate input and goes through the same newest-answer screening and durable
turn acceptance as a transcribed recording. Failed recognition does not create a second
turn. Microphone denial cannot fall back without captured audio.

Pause recording pauses the answer in every input mode. Continue recording resumes the
same MediaRecorder container and retains earlier audio and edited text. Paused tracks
are disabled; the device is released on discard, re-record, submission, navigation,
or session completion. Recognition finishes at each pause and restarts on continuation.
The two-minute limit counts total active recording time, excluding pauses; the 10 MiB
limit applies to the complete answer. A paused answer can be previewed, transcribed,
edited, or submitted without continuing. Continuing waits for pending transcription.

## Microphone capture

Answer capture requests mono audio with echo cancellation, noise suppression, and
automatic gain control as preferred constraints. Browsers negotiate these preferences
with the device; unsupported preferences do not prevent recording. MediaRecorder
targets 128 kbps to avoid relying on browser encoding defaults. The same captured
stream feeds streaming transcription and the complete recording. Browser speech
recognition manages its own microphone input, so these settings do not control it.
Real-device listening checks are still needed to assess noise, distortion, and volume.

## Microphone timing

The interview lives at `/practice/interviews` (the Mock interview tab); older `/interviews` links redirect there.
Interview settings contain transcription mode, automatic microphone capture, and a
thinking pause of 0, 3, 5, or 10 seconds. Turning automatic capture off also sets
the thinking pause to Off and disables its selector. Automatic capture starts on with a
3-second thinking pause; the browser remembers the user's choices for the signed-in account.
After interviewer playback stops, the countdown runs before opening the microphone.
The Record answer button starts sooner. Typing or manually recording cancels the
automatic start for that prompt. Playback, settings, a hidden tab, and pending work
pause the countdown. Without hands-free mode, the microphone never submits an answer
automatically.

## Hands-free mode

Hands-free mode is an optional setting, on by default, shown next to automatic capture in
setup and in the room's settings. Turning it on also turns on automatic capture; turning
automatic capture off turns it off. It works only with live transcription (Streaming or
Browser); in Recorded mode the switch is disabled with a reason and the saved choice is
kept. It is a browser-only preference stored with the other microphone settings for the
signed-in account, so Rails, GraphQL and the AI service do not change.

- The browser reads loudness from the microphone the recorder already opened (a Web Audio
  analyser, no second permission prompt). It starts listening for silence only after live
  transcription has recognised a word in this recording. Streaming transcription returns the
  words only after the pause, so in Streaming mode it starts once the microphone has heard
  speech (sound for at least 0.3 s) instead.
- After the chosen silence length (Quick 1.5 s, Normal 2.5 s by default, or Patient 4 s),
  capture pauses through the normal Pause path and waits for the final transcript.
- If the final transcript has words, a 3-second auto-send countdown appears ("Sending in 3…",
  announced politely to screen readers) with Keep editing and Send now. When it finishes, the
  text is submitted exactly like Submit. A failed submit keeps the text and is not retried.
- Speaking during the countdown (sound above the silence level for about 0.3 s) cancels it
  and continues the same recording; new words are added after the earlier text. Pausing a
  recording mutes its own audio tracks, so the countdown listens to switched-on copies of
  those tracks from the same open microphone and stops them when the countdown ends.
- A blank final transcript means nothing usable was said, so recording simply continues.
- In hands-free mode, reaching the 2-minute or 10 MiB limit pauses the recording instead of
  discarding it, then starts the same countdown. That recording cannot be continued, so
  speaking does not cancel this countdown and Continue recording is disabled.
- The microphone stays off while the interviewer speaks; it reopens on its own after
  playback ends and the thinking time runs. Hands-free mode does not let the candidate
  interrupt the interviewer.

## Browser recognition

The browser's SpeechRecognition or webkitSpeechRecognition produces interim and final
results while the candidate speaks. Indexed results replace earlier versions rather
than appending duplicate interim/final words. Stop waits a bounded time for finalization.
Unsupported recognition, permission/service errors, unusable final text, and interruptions
select complete-recording transcription, with an explanation visible in the app.

Browser recognition availability and behavior depend on the device/browser. A browser
may send audio to its own recognition service; this is not a promise of on-device speech
processing. Feature detection and offline tests do not establish device support.

## Streaming transcription

The browser requests an owned capture capability through authenticated GraphQL and sends
it in the first WebSocket frame through the same-origin development proxy. Rails checks
the current interview, question, revision, expiry, resource limits and allowance. Only
the AI runtime connects to OpenAI; permanent provider credentials never reach the browser.

The browser converts microphone samples to mono PCM16 little-endian at 24 kHz, while
MediaRecorder independently retains the complete answer. Audio frames are bounded and
startup samples are buffered; an excessive backlog selects fallback rather than dropping
speech. The runtime uses explicit commit for the answer boundary and persists the complete
provider transcript in Rails before returning final text. Disconnect, cancellation and
finalization timeouts close this attempt; they do not automatically reopen a paid stream.

The fixed provider model is `gpt-transcribe`, told the answer is in English (`language="en"`;
interviews are English only, and on noise the model can otherwise guess another language).
It costs about a quarter of the streaming `gpt-live-transcribe` it replaced (US$0.0045 instead
of US$0.017 a minute), but transcribes the answer only once the browser commits it on Pause
recording. So the words are not shown while the candidate speaks: the finished text (and any
partial text just before it) arrives a few seconds after the pause. The AI runtime waits up to
20 seconds after the commit for it (`TRANSCRIPT_WAIT_SECONDS` in
`services/ai/interviews/live_transcription.py`) and the browser up to 25 seconds
(`FINAL_TRANSCRIPT_WAIT_MS` in `apps/web/src/features/interviews/streamingTranscription.ts`),
after which the attempt falls back to the retained recording. The AI runtime names the model
when it redeems the capture, so Rails records the usage under it; an AI runtime on the earlier
code names none and is recorded under `gpt-live-transcribe`.
The [official live transcription guide](https://developers.openai.com/api/docs/guides/realtime-transcription)
specifies a transcription session, manual commit, and PCM input. Live transcription has
its own conservative accounting reservation and reported-usage reconciliation. Missing
provider receipts remain unknown, including cancelled attempts. Browser elapsed time and
PCM length are not substitutes for provider billing receipts.

## Complete recording

After stopping, choose Transcribe recording to upload and seal the complete audio. A bounded
durable transcription operation runs asynchronously in the AI runtime using `gpt-transcribe`.
The result arrives through the interview subscription and fills the same editable answer box.
Review or replace it, then choose Submit answer. Transcription alone never invokes the
interviewer, advances the question, or consumes a response slot. Recognition fallback uses
this same flow. Transcription errors retain local audio and reviewed text; eligible failures
have an explicit bounded Retry transcription action. Repeated starts reuse the same sealed
recording and operation after a lost receipt. Discard, re-record, typing a replacement, and
changed interview revisions fence late text. Private capture text expires with its audio;
user edits stay only in memory. Local development retains provider usage records without
adding new spending gates. Historical audio-turn API callers remain compatible.

## Human device checks

Settings explains each mode and suggests streaming or recorded transcription when browser
recognition is unreliable. With browser recognition the answer box fills while live words
arrive; before any words arrive, a Listening for words status explains how to recover. With
streaming transcription a Listening status says the words appear a few seconds after Pause
recording. Silence alone is not treated as a failure. Known recognition/connection errors show Live transcription stopped and automatically
pause microphone recording, retaining the complete audio and words already shown.
Successful live recognition finalizes on Pause recording and needs no separate
transcription pass. After a failure, live words may be incomplete: review or edit
them, or explicitly choose Transcribe recording to recover the retained audio. Nothing is automatically submitted. Submit or discard the
current recording before changing modes, or type/correct the answer instead.

Use the retained local QA stack at `http://127.0.0.2:15176/practice/interviews`. On each mode,
record, stop, edit the recognized words, submit, and reload after acceptance. Verify the preference survives
reload and accepted dialogue advances once. Disconnect the streaming network or deny
recognition permission while permitting microphone capture, and verify the visible fallback
transcribes the same recording for editable review before final text submission. Also check cancel/re-record and rapid repeated Submit.

Desktop Chrome, Edge, Safari and Firefox, plus iOS Safari and Android Chrome, require
manual device testing over HTTPS with microphone permission. Check mobile interruption,
network loss and unsupported recognition. Backgrounding or locking the device may interrupt
capture. Do not infer measured latency gains from the implementation alone: measure
speech-end to transcript-ready separately from submit to accepted interviewer reply.
