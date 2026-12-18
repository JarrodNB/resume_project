/** Keep the current interview turn in focus, with the complete saved dialogue nearby.
 * After "Submit answer" the stage shows progress (spinner, dimmed question, "Answer received")
 * and briefly announces "Next question ready" when the next reply lands; reloads announce nothing.
 * While the interview is active the workspace enters focus mode: its navigation steps aside.
 * Saved text permits answering even when speech fails; actual playback and capture never overlap.
 * Saved server state controls progression; recording, review and submission remain explicit, except that
 * optional hands-free mode pauses on silence and sends after a countdown the candidate can stop.
 * The History panel keeps its newest message in view unless the candidate scrolled up to reread.
 * Live sessions share preparation and review, but entering the room opens LiveInterviewRoom instead.
 * A running guided tour hears how a turn-based interview is going (preparing, ready, a question on
 * screen, an answer submitted, the visitor leaving it); without a tour that does nothing.
 */
import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react'
import { Link, Navigate, useLocation, useParams } from 'react-router'
import { SaveInterviewAnswer } from './SaveInterviewAnswer'
import { useStickToBottom } from './useStickToBottom'
import { InterviewAnswerFeedback } from './InterviewAnswerFeedback'
import { useInterviewDeadline } from './useInterviewDeadline'
import { CompletedInterviewReview } from './CompletedInterviewReview'
import { InterviewSetup } from './InterviewSetup'
import { InterviewRoleStep } from './InterviewRoleStep'
import { handsFreeAvailable, TRANSCRIPTION_HELP } from './transcriptionHelp'
import { InterviewMicrophoneSettings } from './InterviewMicrophoneSettings'
import { interviewerOptions } from './interviewSetupOptions'
import { ErrorAlert } from '@/components/ErrorAlert'
import { PageHeading } from '@/components/PageHeading'
import { useFocusMode } from '@/components/useFocusMode'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { Mic, Pause, Check, LoaderCircle, RotateCcw, Settings, Volume2, VolumeX } from 'lucide-react'
import './interviewRoom.css'
import { useAuth } from '@/features/auth/useAuth'
import { PlanEndedErrorLink, PlanEndedFailureLink } from '@/features/billing/PlanBillingLink'
import { interviewFailureMessage, interviewFailureTitles } from './interviewFailureMessage'
import { AvoidInterviewPromptButton } from './AvoidInterviewPromptButton'
import { InterviewClarification } from './InterviewClarification'
import { InterviewCareerReferences } from './InterviewCareerReferences'
import { SkipInterviewQuestionButton } from './SkipInterviewQuestionButton'
import { currentInterviewPrompt } from './currentInterviewPrompt'
import { InterviewPreparation } from './InterviewPreparation'
import { LiveInterviewRoom } from './LiveInterviewRoom'
import { InterviewerFace } from './InterviewerFace'
import { InterviewJobSource } from './InterviewJobSource'
import { AbandonInterviewButton } from './AbandonInterviewButton'
import { RecentInterviews } from './RecentInterviews'
import { AnswerEditor } from './AnswerEditor'
import { useInterviewAnswerCapture } from './useInterviewAnswerCapture'
import { RecordingReview } from './RecordingReview'
import { RecordingUnsavedChanges } from './RecordingUnsavedChanges'
import { BrowserInterviewSpeech } from './BrowserInterviewSpeech'
import { InterviewAudio } from './InterviewAudio'
import { useAutomaticMicrophone } from './useAutomaticMicrophone'
import { useInterviewMicSettings } from './useInterviewMicSettings'
import { useHandsFreeAnswer } from './useHandsFreeAnswer'
import { useNewInterviewSpeech } from './useNewInterviewSpeech'
import { useStreamedInterviewSpeech } from './useStreamedInterviewSpeech'
import { finishInterviewTiming, keyInterviewTiming, startInterviewTiming, STREAMED_SPEECH_TIMING } from './interviewLatency'
import type { TranscriptionMode } from './transcriptionCapture'
import { useTranscriptionPreference } from './useTranscriptionPreference'
import { useInterviewStreaming } from './useInterviewStreaming'
import { useInterviewSession } from './useInterviewSession'
import { useGuideWorkReport, useGuideWorkStatus } from '@/features/demo-guide/useGuideWork'
import type { GuideWorkStatus } from '@/features/demo-guide/guideWork'
import type { InterviewSnapshotFragment } from '@/graphql/generated/graphql'

export function InterviewPage() {
  const { id } = useParams()
  const { user } = useAuth()
  // The overview and a session share this route, so key the overview by the navigation entry:
  // each arrival (including "Practice again") starts its setup steps fresh.
  const location = useLocation()
  return <div className="interview-page grid w-full max-w-6xl gap-6">
    <PageHeading title="Mock interview" description="Practice a full spoken interview using your career library and a saved job or fictional role." />
    {id ? <OwnedInterview key={`${user?.id}:${id}`} id={id} /> : <InterviewOverview key={location.key} navigationState={location.state} />}
  </div>
}

/** Two-step setup plus recent interviews. "Practice again" arrives with saved choices and skips to the round. */
function InterviewOverview({ navigationState }: { navigationState: { interviewEnded?: string; practiceSetup?: unknown } | null }) {
  const [step, setStep] = useState<'role' | 'round'>(navigationState?.practiceSetup ? 'round' : 'role')
  return <>
    {navigationState?.interviewEnded === 'abandoned' && <p role="status" className="text-sm">Interview ended. You can start another whenever you’re ready.</p>}
    {step === 'role' ? <InterviewRoleStep onPracticeRole={() => setStep('round')} /> : <>
      <InterviewSetup key={JSON.stringify(navigationState?.practiceSetup ?? null)} initialSetup={navigationState?.practiceSetup} onChangeRole={() => setStep('role')} />
    </>}
    {step === 'role' && <><RecentInterviews /><InterviewPrivacy /></>}
  </>
}
export function InterviewPrivacy() {
  return <details className="border-t pt-4 text-sm text-muted-foreground">
      <summary className="cursor-pointer py-2 font-medium text-foreground focus-visible:outline-2 focus-visible:outline-ring">Interview details and privacy</summary>
      <div className="grid gap-3 pt-3">
        <p className="max-w-prose leading-relaxed">Record up to 2 minutes / 10 MiB. Source audio is deleted after success or permanent failure; abandoned uploads expire after 1 hour. Saved speech expires 1 hour after completion; saved text lasts 7 days.</p>
        <ProviderNotice />
      </div>
    </details>
}
function OwnedInterview({ id }: { id: string }) {
  const { user } = useAuth()
  const state = useInterviewSession(id, user?.id ?? '')
  const [liveEntered, setLiveEntered] = useState(false)
  const interview = state.interview
  const live = interview?.conversationMode === 'LIVE'
  if (interview && live && !state.loadError && (interview.status === 'active' || (interview.status === 'ready' && liveEntered))) return <LiveInterviewRoom interview={interview} />
  return <TurnBasedInterview id={id} state={state} begin={live ? async () => setLiveEntered(true) : state.beginInterview} />
}

/** Preparation, the turn-based room and completed review. A live session uses it until it enters
 * its room, so `begin` opens the live room for live sessions and calls beginInterview otherwise. */
function TurnBasedInterview({ id, state, begin }: { id: string; state: ReturnType<typeof useInterviewSession>; begin: () => Promise<void> }) {
  const { user } = useAuth()
  const [transcriptionMode, setTranscriptionMode] = useTranscriptionPreference(user?.id ?? '')
  const interview = state.interview
  const reviewExpired = useInterviewDeadline(interview?.review ? interview.expiresAt : null)
  const startStreaming = useInterviewStreaming(interview, state.retryOperationId)
  const retrying = Boolean(state.retryOperationId)
  const stageRef = useRef<HTMLElement>(null)
  const [retryCount, setRetryCount] = useState(0)
  const [abandoned, setAbandoned] = useState(false)
  const microphone = useInterviewMicSettings(user?.id ?? '')
  // The saved hands-free choice is kept but inactive while recorded transcription is chosen.
  const handsFreeActive = microphone.handsFree && handsFreeAvailable(transcriptionMode)
  const answer = useInterviewAnswerCapture({ session: state, abandoned: abandoned || reviewExpired, mode: transcriptionMode, startStreaming, pauseAtLimit: handsFreeActive, onModeChange: setTranscriptionMode })
  const { recorder, text: draftText, terminal, start: startCapture } = answer
  const { operation: reviewOperation, pending: reviewPending, saving: savingRecording } = answer.review
  const [muted, setMuted] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [referenceVisitId] = useState(() => crypto.randomUUID())
  const [careerContextOpen, setCareerContextOpen] = useState(false)
  const [pendingTranscriptionMode, setPendingTranscriptionMode] = useState<TranscriptionMode | null>(null)
  const [skipOpen, setSkipOpen] = useState(false)
  const handsFree = useHandsFreeAnswer({ enabled: handsFreeActive, silenceSeconds: microphone.silenceSeconds, recorder, stop: answer.stop, resume: answer.resume })
  const [pageVisible, setPageVisible] = useState(!document.hidden)
  useEffect(() => {
    const changed = () => setPageVisible(!document.hidden)
    document.addEventListener('visibilitychange', changed)
    return () => document.removeEventListener('visibilitychange', changed)
  }, [])
  const [playingMessageId, setPlayingMessageId] = useState<string | null>(null)
  const speechPlaying = playingMessageId !== null
  const playbackChanged = useCallback((playing: boolean, messageId: string) => {
    setPlayingMessageId((current) => playing ? messageId : current === messageId ? null : current)
  }, [])
  const newSpeech = useNewInterviewSpeech(interview)
  // Coaching is reviewed before the next interviewer response is made public or spoken.
  const { speech: streamedSpeech, speechStarted: streamedSpeechStarted } = useStreamedInterviewSpeech(interview, newSpeech.consume, false)
  useFocusMode(interview?.status === 'active' && !reviewExpired && !state.loadError)
  const guideWork = interviewGuideWork(interview, Boolean(state.loadError), speechPlaying)
  useGuideWorkStatus('interview', guideWork.status, guideWork.screen)
  const reportGuideWork = useGuideWorkReport()
  const wasActive = useRef(false)
  useEffect(() => { if (interview?.status === 'active') wasActive.current = true }, [interview?.status])
  // Leaving the page of an interview that got going lets the guide pick the tour up again.
  useEffect(() => () => { if (wasActive.current) reportGuideWork('interview', 'left') }, [reportGuideWork])
  const recordingWarning = <RecordingUnsavedChanges textDraft={Boolean(draftText)} dirty={!terminal && (Boolean(draftText) || Boolean(recorder.recording) || recorder.status === 'recording' || recorder.status === 'requesting' || recorder.status === 'finalizing')} />
  const autoPrompt = interview ? currentInterviewPrompt(interview).reply : undefined
  const thinkingTime = useAutomaticMicrophone({
    // Each retry starts the question over, so it gets its own thinking pause.
    promptId: autoPrompt?.id && (retrying ? `${autoPrompt.id}:retry:${retryCount}` : autoPrompt.id),
    enabled: microphone.automatic,
    seconds: microphone.seconds,
    paused: (Boolean(interview?.review) && !retrying) || terminal || !pageVisible || settingsOpen || careerContextOpen || skipOpen || interview?.status !== 'active' || speechPlaying || state.loading || Boolean(state.loadError) || state.busy || Boolean(state.unresolved) || state.skipPending || Boolean(recorder.error) || reviewPending || savingRecording || Boolean(interview?.operations.some((item) => item.kind === 'turn' && (item.status === 'pending' || item.status === 'running'))),
    answered: Boolean(draftText) || recorder.status !== 'idle' || Boolean(recorder.recording),
    start: startCapture,
  })
  // Announce "Next question ready" only when a reply arrives after an answer submitted in this page session.
  const [answerSubmitted, setAnswerSubmitted] = useState(false)
  const [nextQuestionReady, setNextQuestionReady] = useState(false)
  const [trackedPromptId, setTrackedPromptId] = useState(autoPrompt?.id)
  if (autoPrompt?.id !== trackedPromptId) {
    setTrackedPromptId(autoPrompt?.id)
    if (autoPrompt?.id && answerSubmitted) { setAnswerSubmitted(false); setNextQuestionReady(true) }
  }
  // A new prompt after a submission in this page ends the reply wait and starts the wait for sound.
  // When streamed speech carries on with the saved reply, its player (not the reply's) finishes both waits.
  const autoPromptId = autoPrompt?.id
  const playbackMode = interview?.speechPlaybackMode
  const streamedSpeechKey = useEffectEvent(() => streamedSpeech?.key)
  useEffect(() => {
    if (!autoPromptId || finishInterviewTiming('submit-to-reply') === null) return
    const streamedKey = streamedSpeechKey()
    const detail = streamedKey ? STREAMED_SPEECH_TIMING : { mode: playbackMode ?? 'unknown' }
    startInterviewTiming('reply-to-audio', detail, streamedKey ?? autoPromptId)
    keyInterviewTiming('submit-to-audio', streamedKey ?? autoPromptId, detail)
  }, [autoPromptId, playbackMode])
  useEffect(() => {
    if (!nextQuestionReady) return
    const timer = setTimeout(() => setNextQuestionReady(false), 4000)
    return () => clearTimeout(timer)
  }, [nextQuestionReady])
  const { attach: attachHistory, onScroll: onHistoryScroll } = useStickToBottom<HTMLOListElement>(interview?.messages)
  if (!interview || state.loadError) return <>
    {recordingWarning}
    <div className="grid gap-3">
      <p role={state.loadError ? 'alert' : 'status'}>{state.loadError ? 'Could not load this interview. It may be unavailable, expired, or outside your account.' : 'Loading saved interview…'}</p>
      {state.loadError && <Link className="text-sm underline underline-offset-4" to="/practice/interviews">Back to interviews</Link>}
      {state.loadError && <Button variant="outline" onClick={() => void state.checkSavedStatus()}>Check saved status</Button>}
    </div>
  </>
  if (interview.status === 'completed') return <>{recordingWarning}<CompletedInterviewReview interview={interview} /></>
  if (interview.executionMode !== 'real') return <div className="grid gap-3">
    <p>This older scripted session is retired. Start a real spoken interview to continue.</p>
    <Link className="justify-self-start text-sm underline underline-offset-4" to="/practice/interviews">Start a new interview</Link>
  </div>
  const abandonControl = <AbandonInterviewButton beforeStart={interview.status === 'preparing' || interview.status === 'ready'} busy={state.busy || savingRecording} textDraft={Boolean(draftText)} dirty={Boolean(draftText) || Boolean(recorder.recording) || recorder.status === 'recording' || (recorder.status === 'requesting' || recorder.status === 'finalizing')} error={state.error} abandon={state.abandonInterview} onAbandoned={() => setAbandoned(true)} />
  const recentLink = <Link className="justify-self-start text-sm underline underline-offset-4" to="/practice/interviews">Recent interviews</Link>
  if (abandoned || interview.status === 'abandoned') return <>{recordingWarning}<Navigate to={interview.jobContext?.id ? `/jobs/${interview.jobContext.id}/interview` : '/practice/interviews'} replace state={{ interviewEnded: 'abandoned' }} /></>
  if (interview.status === 'expired' || reviewExpired) return <>{recordingWarning}<div className="grid gap-2"><h2 className="text-xl font-semibold">Interview expired</h2><p>This interview can no longer be continued. Start a new interview when you’re ready.</p></div>{recentLink}</>
  if (interview.status === 'preparing' || interview.status === 'ready') return <>{recordingWarning}<InterviewPreparation interview={interview} busy={state.busy} error={state.error} errorCode={state.errorCode} disconnected={Boolean(state.subscriptionError)} retry={state.retryOperation} refresh={() => state.checkSavedStatus()} begin={begin} />{abandonControl}<InterviewPrivacy /></>
  const browserSpeech = interview.speechPlaybackMode === 'browser'
  const operations = interview.operations
  const currentTurn = operations.filter((operation) => operation.kind === 'turn' &&
    (operation.expectedRevision == null || operation.expectedRevision === interview.revision)).at(-1)
  const { question, reply } = currentInterviewPrompt(interview)
  const speech = reply && operations.find((operation) => operation.messageId === reply.id && operation.kind === 'speech')
  const turnActive = currentTurn?.status === 'pending' || currentTurn?.status === 'running'
  const hasQuestionText = Boolean(question && reply?.content.trim())
  const historyMessages = interview.messages
  const canRecord = (!interview.review || retrying) && interview.status === 'active' && hasQuestionText && !state.loading && !state.loadError && !state.busy && !state.unresolved && !state.skipPending && !turnActive && !speechPlaying
  const recordingLocked = state.busy || savingRecording || Boolean(state.unresolved)
  const transcriptionSettingsLocked = ['requesting', 'recording', 'finalizing'].includes(recorder.status) || recordingLocked || turnActive
  function switchTranscriptionMode(mode: TranscriptionMode) {
    answer.changeMode(mode)
    setPendingTranscriptionMode(null)
  }
  const roomTitle = interview.review && !retrying ? 'Review your feedback'
    : interview.status === 'completed' ? 'Interview complete'
    : savingRecording || reviewPending ? 'Transcribing your recording'
    : state.unresolved && !state.busy ? 'Check your submission'
    : state.busy ? 'Saving changes'
    : turnActive ? 'Your interviewer is thinking'
    : recorder.status === 'finalizing' ? 'Finalizing your transcript'
    : recorder.status === 'recording' ? 'Your turn — recording'
    : recorder.status === 'requesting' ? 'Allow microphone access'
    : recorder.status === 'ready' ? 'Recording paused'
    : draftText || recorder.candidateTranscript ? 'Review your answer'
    : recorder.recording ? 'Review your recording'
    : !hasQuestionText ? 'Waiting for your question'
    : speechPlaying ? 'Your interviewer is speaking'
    : 'Your turn'
  return <>
    {recordingWarning}
    {interview.jobContext && <InterviewJobSource job={interview.jobContext} />}
    <div className="flex flex-wrap items-center justify-end gap-3">
      {interview.status === 'active' && abandonControl}
      {interview.status === 'active' && <Dialog open={settingsOpen} onOpenChange={(open) => { setSettingsOpen(open); if (!open) setPendingTranscriptionMode(null) }}>
        <DialogTrigger asChild><Button variant="ghost" size="icon" className="size-11" aria-label="Interview settings" title="Interview settings"><Settings aria-hidden="true" /></Button></DialogTrigger>
        <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Interview settings</DialogTitle>
            <DialogDescription>Choose when the microphone opens and how your answers are transcribed. These settings are remembered for future interviews.</DialogDescription>
          </DialogHeader>
          <InterviewMicrophoneSettings microphone={microphone} mode={transcriptionMode} />
          <label className="grid max-w-md gap-2 text-sm" htmlFor="interview-transcription-mode">Answer transcription
            <select id="interview-transcription-mode" aria-describedby="interview-transcription-help interview-transcription-recovery" className="min-h-11 rounded-md border bg-background px-3 py-2" value={transcriptionMode} disabled={transcriptionSettingsLocked} onChange={(event) => {
              const mode = event.target.value as TranscriptionMode
              if (mode === transcriptionMode) return
              if (draftText || recorder.recording) setPendingTranscriptionMode(mode)
              else switchTranscriptionMode(mode)
            }}>
              <option value="streaming">Streaming transcription</option><option value="browser">Browser recognition</option><option value="recorded">Recorded audio transcription</option>
            </select>
          </label>
          <p id="interview-transcription-help" className="text-sm leading-relaxed text-muted-foreground">{TRANSCRIPTION_HELP[transcriptionMode]}</p>
          <p id="interview-transcription-recovery" className="text-sm leading-relaxed text-muted-foreground">If browser recognition gives missing or inaccurate words, try Streaming transcription or Recorded audio transcription. Changing modes discards your current recording and answer text so you can start again. You can always type or correct your answer.</p>
          {pendingTranscriptionMode && <div className="grid gap-3 border-t pt-4">
            <p role="alert" className="text-sm">Switching modes will discard your current recording and answer text.</p>
            <div className="flex flex-wrap gap-3">
              <Button variant="outline" onClick={() => setPendingTranscriptionMode(null)}>Keep current mode</Button>
              <Button variant="destructive" disabled={transcriptionSettingsLocked} onClick={() => switchTranscriptionMode(pendingTranscriptionMode)}>Discard and switch</Button>
            </div>
          </div>}
          {transcriptionSettingsLocked && <p className="text-sm text-muted-foreground">Pause recording and wait for processing to finish before changing the mode for your next recording.</p>}
        </DialogContent>
      </Dialog>}
    </div>
    {(state.loadError || state.subscriptionError) && <div className="grid gap-2"><p role="alert">Live updates are unavailable. Check saved status to recover the current state.</p><Button variant="outline" className="justify-self-start" disabled={state.busy} onClick={() => void state.checkSavedStatus()}>Check saved status</Button></div>}
    <div className="interview-room">
    <section ref={stageRef} aria-label="Current interview turn" className="interview-stage" data-recording={recorder.status === 'recording'} data-speaking={speechPlaying} data-waiting={state.busy || turnActive}>
      <InterviewerFace mood={speechPlaying ? 'speaking' : recorder.status === 'recording' ? 'listening' : state.busy || turnActive ? 'thinking' : 'idle'} />
      {question && <p className="text-sm text-muted-foreground">Question {interview.questions.toSorted((a, b) => a.position - b.position).findIndex((item) => item.id === question.id) + 1} of {interview.questions.length}{reply?.kind === 'follow_up' && ` · Follow-up ${interview.messages.filter((message) => message.questionId === question.id && message.kind === 'follow_up' && message.position <= reply.position).length}`}</p>}
      <p className="interview-identity">{interviewerOptions.find((option) => option.value === interview.setup?.interviewer)?.label ?? 'Your interviewer'}</p>
      <div role="status" aria-live="polite" aria-busy={savingRecording || reviewPending || state.busy || turnActive} className="grid gap-2">
        <h2 className="interview-status">{(state.busy || turnActive) && <LoaderCircle className="mr-2 inline animate-spin motion-reduce:animate-none" size={16} aria-hidden="true" />}{thinkingTime !== null ? `Thinking time — mic opens in ${thinkingTime}s` : roomTitle}</h2>
        {turnActive && !state.busy && <p className="interview-received text-sm"><Check className="mr-1 inline" size={16} aria-hidden="true" />Answer received</p>}
        {nextQuestionReady && <p className="text-sm font-medium">Next question ready</p>}
        {interview.status === 'completed' && <p className="text-sm text-muted-foreground">Your conversation is saved.</p>}
        {turnActive && <p className="text-sm text-muted-foreground">We’re processing your answer and preparing the next reply. You can reload safely.</p>}
        {savingRecording && <p className="text-sm text-muted-foreground">Your recording is being uploaded for transcription. Review and edit the text before submitting.</p>}
      </div>
    {retrying && <div className="interview-retry">
      <div className="interview-retry-strip">
        <span className="interview-retry-label"><RotateCcw size={15} aria-hidden="true" />Answering this question again</span>
        <Button variant="ghost" size="sm" disabled={state.busy || turnActive || reviewPending || savingRecording || Boolean(state.unresolved)} onClick={() => { if (state.cancelAnswerRetry()) answer.clear() }}>Cancel retry</Button>
      </div>
      <p className="interview-retry-help">Your earlier answer and feedback stay saved until this answer goes through. Cancel retry brings them back.</p>
    </div>}
    {question && !reply && interview.status === 'active' && <p className="interview-question whitespace-pre-wrap break-words">{question.content}</p>}
    {reply && <div className="grid gap-4">
      {reply.acknowledgement && <p className="max-w-prose whitespace-pre-wrap break-words text-sm leading-relaxed">{reply.acknowledgement}</p>}
      <p className="interview-question whitespace-pre-wrap break-words">{reply.content}</p>
      <div className="interview-question-actions" role="group" aria-label="Question controls">
      {interview.status === 'active' && interview.executionMode === 'real' && <InterviewClarification key={`clarification:${reply.id}`} interviewId={id} message={reply} disabled={Boolean(interview.review) || turnActive || state.busy} />}
      {interview.status === 'active' && interview.executionMode === 'real' && (reply.kind === 'opening' || reply.kind === 'follow_up') && <AvoidInterviewPromptButton key={`avoid:${reply.id}`} interviewId={id} messageId={reply.id} avoided={reply.avoided} disabled={Boolean(interview.review) || turnActive || state.busy} />}
      {interview.status === 'active' && <SkipInterviewQuestionButton pending={state.skipPending} dirty={Boolean(draftText) || Boolean(recorder.recording)} disabled={Boolean(interview.review) || (!canRecord && !state.skipPending) || turnActive || state.loading || Boolean(state.loadError) || Boolean(state.unresolved) || speechPlaying || reviewPending || savingRecording || recorder.status === "recording" || recorder.status === "requesting" || recorder.status === "finalizing"} busy={state.busy} error={state.error} skip={state.skipQuestion} onOpenChange={setSkipOpen} onSkipped={answer.clear} />}
      {browserSpeech && <BrowserInterviewSpeech key={streamedSpeech?.key ?? reply.id} messageId={streamedSpeech?.key ?? reply.id} text={streamedSpeech?.text ?? reply.spokenContent ?? reply.content} streaming={streamedSpeech?.streaming} automatic={!interview.review && (Boolean(streamedSpeech) || newSpeech.messageId === reply.id)} onAutomaticAttempt={newSpeech.consume} muted={muted} disabled={(recorder.status === 'requesting' || recorder.status === 'finalizing') || recorder.status === 'recording'} otherSpeechPlaying={speechPlaying && playingMessageId !== (streamedSpeech?.key ?? reply.id)} onPlayingChange={playbackChanged} onSpeechStart={streamedSpeechStarted} />}
      {!browserSpeech && speech?.status === 'accepted' && <InterviewAudio key={reply.id} interviewId={id} messageId={reply.id} automatic={!interview.review && newSpeech.messageId === reply.id} onAutomaticAttempt={newSpeech.consume} muted={muted} disabled={(recorder.status === 'requesting' || recorder.status === 'finalizing') || recorder.status === 'recording'} otherSpeechPlaying={speechPlaying && playingMessageId !== reply.id} onPlayingChange={playbackChanged} />}
      <Button variant="ghost" size="icon" className="size-11" aria-label={muted ? 'Unmute interviewer' : 'Mute interviewer'} title={muted ? 'Unmute interviewer' : 'Mute interviewer'} aria-pressed={muted} onClick={() => setMuted(!muted)}>{muted ? <VolumeX aria-hidden="true" /> : <Volume2 aria-hidden="true" />}</Button>
      </div>
      {interview.status === 'active' && state.skipPending && !state.busy && <p role="status" className="text-sm text-muted-foreground">The skip response was not confirmed. Retry skip to check the same question safely before answering.</p>}
      {!browserSpeech && (speech?.status === 'failed' || speech?.status === 'expired') && <div className="grid gap-2"><ErrorAlert title={interviewFailureTitles.speech} messages={[interviewFailureMessage('speech', speech.failureCode)]} action={<PlanEndedFailureLink failureCode={speech.failureCode} />} />{speech.canRetry ? <Button className="justify-self-start" variant="outline" disabled={state.busy} onClick={() => void state.retryOperation(speech.id)}>Retry speech</Button> : <p className="text-sm">This speech cannot be retried. Its audio may have expired or reached the recovery limit.</p>}</div>}
    </div>}
    {state.unresolved && !savingRecording && !state.busy && <div className="grid gap-3 border-t pt-5"><p role="alert">The submission response was not confirmed. Check saved status before retrying. If an unsaved answer cannot be recovered, you will need to type it again after reloading. Your reviewed text is never replaced by recording transcription.</p><div className="flex flex-wrap gap-3"><Button variant="outline" disabled={state.busy} onClick={() => void state.checkSavedStatus()}>Check saved status</Button><Button disabled={state.busy || state.loading || Boolean(state.loadError)} onClick={() => void state.checkSavedStatus(true)}>Retry same submission</Button></div></div>}
    {(currentTurn?.status === 'failed' || currentTurn?.status === 'expired') && <div className="grid gap-2"><ErrorAlert title={interviewFailureTitles.turn} messages={[interviewFailureMessage('turn', currentTurn.failureCode)]} action={<PlanEndedFailureLink failureCode={currentTurn.failureCode} />} />{currentTurn.canRetry ? <Button className="justify-self-start" variant="outline" disabled={state.busy} onClick={() => void state.retryOperation(currentTurn.id)}>Retry answer processing</Button> : <p className="text-sm">Record a new answer to continue.</p>}</div>}
    {interview.review && !retrying && <InterviewAnswerFeedback key={`feedback:${interview.review.operationId}`} coaching={interview.review.coaching} answer={interview.messages.find((message) => message.id === interview.review?.answerMessageId)?.content} busy={state.busy} continueDisabled={retrying || turnActive || reviewPending || savingRecording || Boolean(state.unresolved)} onContinue={() => void state.continueInterview()} onRetry={() => {
      if (!state.startAnswerRetry()) return
      answer.clear()
      setRetryCount((count) => count + 1)
      stageRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })
    }} />}
    {interview.status === 'active' && (!interview.review || retrying) && <div className="grid gap-4 border-t pt-5">
      <AnswerEditor recordingControls={recorder.status === 'recording' ? <Button variant="outline" onClick={answer.stop}><Pause size={20} aria-hidden="true" />Pause recording</Button> : <Button variant="outline" disabled={!canRecord || (recorder.status === 'requesting' || recorder.status === 'finalizing') || savingRecording || reviewPending || recorder.limitReached} onClick={recorder.status === 'ready' ? answer.resume : startCapture}><Mic size={20} aria-hidden="true" />{recorder.status === 'finalizing' ? 'Pausing recording…' : recorder.status === 'requesting' ? 'Requesting microphone…' : recorder.status === 'ready' ? 'Continue recording' : 'Record answer'}</Button>} text={draftText} onTextChange={(text) => { handsFree.endCountdown(); answer.edit(text) }}
        capturing={answer.capturing}
        autoSend={handsFree.countingDown} onAutoSendEnd={handsFree.endCountdown}
        disabled={!canRecord}
        onSubmit={async (text) => { const saved = await answer.submit(text); if (saved) { setAnswerSubmitted(true); reportGuideWork('interview', 'answered') } return saved }} />
      {recorder.recording && <div className="flex flex-wrap gap-3 [&_button]:min-h-11">
          {answer.review.canTranscribe && <Button disabled={!canRecord || savingRecording} aria-busy={savingRecording} onClick={() => { if (canRecord) void answer.transcribe() }}>{savingRecording && <LoaderCircle className="animate-spin motion-reduce:animate-none" aria-hidden="true" />}{savingRecording ? 'Transcribing recording…' : 'Transcribe recording'}</Button>}
          <Button variant="outline" disabled={recordingLocked} onClick={answer.discardRecording}>Discard recording</Button>
          <Button variant="outline" disabled={!canRecord || savingRecording} onClick={startCapture}>Re-record</Button>
      </div>}
      {recorder.status === 'ready' && <p className="text-sm text-muted-foreground">{recorder.limitReached ? 'This answer reached the 2-minute recording limit. Review and submit it, or re-record.' : answer.review.canTranscribe && !draftText ? 'Continue recording to add more, or transcribe your recording to review the words.' : 'Continue recording to add more, or review and submit your answer.'}</p>}
      {recorder.status === 'finalizing' && <p role="status">Finishing transcription before review…</p>}
      {reviewPending && <div className="grid gap-2"><p role="status">Transcribing your recording… You can type a replacement answer to cancel transcription.</p><Button variant="outline" disabled={state.busy} onClick={answer.cancelReview}>Cancel transcription</Button></div>}
      {answer.review.canRestore && <Button variant="outline" onClick={answer.reviewSavedTranscript}>Review saved transcript</Button>}
      {(reviewOperation?.status === 'failed' || reviewOperation?.status === 'expired') && <div className="grid gap-2"><p role="alert">Transcription unavailable. Your recording and any edited text are retained.</p>{reviewOperation.canRetry && <Button variant="outline" disabled={state.busy} onClick={() => void state.retryOperation(reviewOperation.id)}>Retry transcription</Button>}</div>}
      {recorder.recording && <RecordingReview recording={recorder.recording} />}
      {recorder.status === 'recording' && <p role="status">Recording… Up to 2 minutes of total recording time.</p>}
      {recorder.status === 'recording' && recorder.effectiveMode === 'browser' && !recorder.transcript && !recorder.fallbackReason && <div role="status" className="grid gap-1 text-sm"><p className="font-medium">Listening for words…</p><p>If you are speaking and no words appear in Your answer, pause recording and choose Transcribe recording. You can also type your answer.</p></div>}
      {recorder.status === 'recording' && recorder.effectiveMode === 'streaming' && !recorder.transcript && !recorder.fallbackReason && <div role="status" className="grid gap-1 text-sm"><p className="font-medium">Listening…</p><p>Your words appear in Your answer a few seconds after you pause recording. You can also type your answer.</p></div>}
      {recorder.status === 'recording' && recorder.effectiveMode === 'recorded' && !recorder.fallbackReason && <p className="text-sm text-muted-foreground">This mode records audio first. Pause recording, then choose Transcribe recording to see the words.</p>}
      {recorder.fallbackReason && <div role="status" className="grid gap-1 text-sm"><p className="font-medium">Live transcription stopped</p><p>{recorder.fallbackReason}</p><p>{recorder.status === 'recording' && recorder.recordingWithoutLive ? 'Still recording, without live words. Pause when you’re done, then choose Transcribe recording to get your text.' : recorder.status === 'recording' ? 'Pausing your microphone and keeping your recording…' : recorder.status === 'finalizing' ? 'Your microphone is paused. Your recording is being finalized for review.' : savingRecording || reviewPending ? 'Transcribing your retained recording. Your edited answer stays under your control.' : answer.review.reviewed ? 'Review and edit your answer before submitting. Your recording is retained.' : 'Your microphone is paused and your recording is safe. The live words may be incomplete. Review or edit them, or choose Transcribe recording to recover the complete recording.'}</p></div>}
      {!browserSpeech && hasQuestionText && speech?.status !== 'accepted' && <p className="text-sm text-muted-foreground">You can read the question and record your answer while interviewer audio is unavailable.</p>}
      {recorder.error && <p role="alert" className="text-destructive">{recorder.error}</p>}
    </div>}
    {state.error && <p role="alert" className="text-destructive">{state.error} <PlanEndedErrorLink errorCode={state.errorCode} /></p>}
    </section>
    {/* Career examples sit beside the answer so they never push it below the fold. */}
    <div className="interview-side">
    {interview.status === 'active' && interview.executionMode === 'real' && (reply?.kind === 'opening' || reply?.kind === 'follow_up') && <InterviewCareerReferences key={`references:${reply.id}`} ownerId={user?.id ?? ''} interviewId={id} visitId={referenceVisitId} message={reply} disabled={Boolean(interview.review) || turnActive || state.busy} />}
    <aside className="interview-transcript" aria-label="History">
      <h2 className="mb-4 text-lg font-semibold">History</h2>
      <ol ref={attachHistory} onScroll={onHistoryScroll} className="interview-exchanges">
        {historyMessages.map((message) => <li key={message.id} className="interview-exchange" data-speaker={message.kind === 'answer' ? 'you' : 'interviewer'}>
          <p className="text-sm font-medium">{message.kind === 'answer' ? 'Your transcript' : 'Interviewer'}</p>
          {message.acknowledgement && <p className="max-w-prose whitespace-pre-wrap break-words text-sm leading-relaxed">{message.acknowledgement}</p>}
          <p className="max-w-prose whitespace-pre-wrap break-words text-sm leading-relaxed">{message.content}</p>
          <SaveInterviewAnswer interview={interview} message={message} onPreviewOpenChange={setCareerContextOpen} />
        </li>)}
      </ol>
      {!historyMessages.length && <p className="text-sm text-muted-foreground">Your conversation will appear here as the interview progresses.</p>}
    </aside>
    </div>
    </div>
    {interview.status === 'active' && <InterviewPrivacy />}
  </>
}

type InterviewGuideStatus = GuideWorkStatus<'interview'>

/** The interview's state in the guide's words: what to report (null reports nothing) and what the
 * page shows for the screen description. While the interviewer works on a submitted answer there is
 * nothing new to report, but the screen says the answer is in. */
/** What the voice guide is told about this interview. A question counts as on screen (`active`)
 * only once the interviewer has finished reading it out, so the demo guide doesn't talk over it. */
function interviewGuideWork(interview: InterviewSnapshotFragment | null | undefined, loadError: boolean, speechPlaying: boolean): {
  status: InterviewGuideStatus | null
  screen: { status: InterviewGuideStatus; question?: number; questions?: number; questionText?: string } | null
} {
  const plain = (status: InterviewGuideStatus) => ({ status, screen: { status } })
  if (!interview || loadError || interview.executionMode !== 'real') return { status: null, screen: null }
  const stopped = (status?: string) => status === 'failed' || status === 'expired'
  if (interview.status === 'preparing') {
    return plain(stopped(interview.operations.find((item) => item.kind === 'preparation')?.status) ? 'failed' : 'preparing')
  }
  if (interview.status === 'ready') return plain('ready')
  if (interview.status !== 'active') return { status: null, screen: null }
  const turn = interview.operations.filter((item) => item.kind === 'turn').at(-1)
  if (stopped(turn?.status)) return plain('failed')
  if (turn?.status === 'pending' || turn?.status === 'running') return { status: null, screen: { status: 'answered' } }
  if (interview.review) return plain('reviewed')  // the answer's feedback, waiting for Continue
  const { question, reply } = currentInterviewPrompt(interview)
  if (!question || !reply?.content.trim()) return { status: null, screen: null }
  const number = interview.questions.toSorted((a, b) => a.position - b.position).findIndex((item) => item.id === question.id) + 1
  const screen = { status: 'active' as const, question: number, questions: interview.questions.length, questionText: reply.content }
  return { status: speechPlaying ? null : 'active', screen }
}

export function ProviderNotice() {
  return <p className="max-w-prose text-sm leading-relaxed text-muted-foreground">Career details, your chosen focus and any selected job details go to TypeSafe for screening and OpenAI for interview preparation. Browser recognition may use your browser’s remote speech service. Streaming mode sends audio to OpenAI while you speak; recorded mode and recognition fallback send the complete recording to OpenAI for transcription before you review and submit your answer. Screened text goes to TypeSafe and OpenAI for interview replies. Interviewer text is read by your browser’s voice by default. When provider speech is enabled, saved text goes to OpenAI to generate audio. When career examples are enabled, saved details from your career library appear as optional answer guidance. Search text from the question and, for follow-ups, your accepted answer goes to OpenAI for retrieval embeddings. References are separate from the interviewer’s dialogue and never fill your answer. Provider requests incur charges; references do not generate answers or grade your performance.</p>
}
