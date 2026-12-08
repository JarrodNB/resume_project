/** Own the interview session's GraphQL state and explicit writes. Reconnect snapshots restore durable work.
 * A start that fails or is refused (such as a demo's AI limit) also tells a running guided tour.
 * Rejected submissions release their identity and keep the recording. Ambiguous submissions keep
 * their exact input; a fresh owned read always precedes a manual resend.
 */
import { useEffect, useRef, useState } from 'react'
import { useApolloClient, useMutation, useQuery, useSubscription } from '@apollo/client/react'
import SparkMD5 from 'spark-md5'
import { PLAN_ENDED_ERROR_CODE, PlanEndedError } from '@/lib/planEnded'
import type { ConversationModeEnum, InterviewSetupInput, InterviewSnapshotFragment } from '@/graphql/generated/graphql'
import { requestErrorMessage } from '@/graphql/requestErrorMessage'
import { useGuideWorkReport } from '@/features/demo-guide/useGuideWork'
import { ABANDON_INTERVIEW, AUTHORIZE_RECORDING, BEGIN_INTERVIEW, INTERVIEW_QUERY, INTERVIEW_UPDATED, REGISTER_RECORDING, RETRY_OPERATION, START_INTERVIEW, START_INTERVIEW_FROM, SUBMIT_TURN, START_RECORDED_TRANSCRIPTION, CANCEL_RECORDED_TRANSCRIPTION, SKIP_QUESTION, CONTINUE_INTERVIEW } from './interviewOperations'
import type { TranscriptionMode } from './transcriptionCapture'
import { clearPendingSubmission, loadPendingSubmission, savePendingSubmission, type PendingSubmission } from './pendingSubmission'

class RejectedSubmission extends Error {}

function requirePayload<T extends { errors: string[]; errorCode?: string | null }>(payload: T | null | undefined): T {
  if (!payload) throw new Error('No response was received. Check saved status before trying again.')
  if (payload.errorCode === PLAN_ENDED_ERROR_CODE) throw new PlanEndedError()
  if (payload.errors.length) throw new Error(payload.errors.join(' '))
  return payload
}

export function useStartInterview() {
  const [mutate, { loading }] = useMutation(START_INTERVIEW)
  const [mutateFrom, { loading: loadingFrom }] = useMutation(START_INTERVIEW_FROM)
  const [error, setError] = useState<string | null>(null)
  const [errorCode, setErrorCode] = useState<string | null>(null)
  const reportGuideWork = useGuideWorkReport()
  /** Starts preparation; `conversationMode` is `TURN_BASED` (default) or `LIVE`. */
  async function start(careerFocus = "", setup: InterviewSetupInput = { questionCount: 8, questionFormat: 'mixed' }, jobId?: string, conversationMode: ConversationModeEnum = 'TURN_BASED') {
    setError(null)
    setErrorCode(null)
    try {
      const payload = (await mutate({ variables: { careerFocus: careerFocus.trim() || null, setup, conversationMode, ...(jobId ? { jobId } : {}) } })).data?.startInterview
      if (payload?.errors.length) setErrorCode(payload.errorCode ?? null)
      return requirePayload(payload).interview?.id ?? null
    }
    catch (cause) { setError(requestErrorMessage(cause, cause instanceof Error ? cause.message : 'Could not start the interview.')); reportGuideWork('interview', 'refused'); return null }
  }
  /** Starts a turn-based interview with the same setup, saved job and career focus as the owned
   * interview `fromInterviewId`; Rails copies them (and ends that interview's live room if it was
   * one), so only the id is sent. */
  async function startFrom(fromInterviewId: string) {
    setError(null)
    setErrorCode(null)
    try {
      const payload = (await mutateFrom({ variables: { fromInterviewId } })).data?.startInterview
      if (payload?.errors.length) setErrorCode(payload.errorCode ?? null)
      return requirePayload(payload).interview?.id ?? null
    }
    catch (cause) { setError(requestErrorMessage(cause, cause instanceof Error ? cause.message : 'Could not start the interview.')); reportGuideWork('interview', 'refused'); return null }
  }
  return { start, startFrom, loading: loading || loadingFrom, error, errorCode }
}

/** Time allowed to upload a recording. Slow connections need more than a fixed minute for a
 * two-minute answer, so allow at least 16 KB/s (the recording's own 128 kbps bitrate). */
export function recordingUploadTimeout(bytes: number) {
  return Math.max(60_000, Math.ceil(bytes / 16_000) * 1000)
}

export function useInterviewSession(id: string, ownerId: string) {
  const client = useApolloClient()
  const query = useQuery(INTERVIEW_QUERY, { variables: { id }, fetchPolicy: 'network-only' })
  const subscription = useSubscription(INTERVIEW_UPDATED, {
    variables: { id },
    onData: ({ data, client }) => {
      const interviewSession = data.data?.interviewSessionUpdated
      if (interviewSession) client.cache.writeQuery({ query: INTERVIEW_QUERY, variables: { id }, data: { interviewSession } })
    },
  })
  const [authorize] = useMutation(AUTHORIZE_RECORDING)
  const [startTranscription] = useMutation(START_RECORDED_TRANSCRIPTION)
  const [cancelRecorded] = useMutation(CANCEL_RECORDED_TRANSCRIPTION)
  const captureUpload = useRef<{ blob: Blob; revision: number; mediaId: string } | null>(null)
  const [register] = useMutation(REGISTER_RECORDING)
  const [submit] = useMutation(SUBMIT_TURN)
  const [retry] = useMutation(RETRY_OPERATION)
  const [begin] = useMutation(BEGIN_INTERVIEW)
  const [abandon] = useMutation(ABANDON_INTERVIEW)
  const [skip] = useMutation(SKIP_QUESTION)
  const [continueTurn] = useMutation(CONTINUE_INTERVIEW)
  const continuing = useRef(false)
  const continueIdentity = useRef<{ operationId: string; expectedRevision: number } | null>(null)
  const skipping = useRef(false)
  const [skipPending, setSkipPending] = useState(false)
  const skipIdentity = useRef<{ questionId: string; expectedRevision: number; submissionKey: string } | null>(null)
  const beginning = useRef(false)
  const submittingText = useRef(false)
  const retainedText = useRef<{ submissionKey: string; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [errorCode, setErrorCode] = useState<string | null>(null)
  const [pending, setPending] = useState<PendingSubmission | null>(() => loadPendingSubmission(ownerId, id))
  const [selectedRetry, setSelectedRetry] = useState<string | null>(null)
  const interview = query.data?.interviewSession ?? null
  const unresolved = pending && !interview?.operations.some((operation) => operation.submissionKey === pending.submissionKey) ? pending : null
  const retryProcessing = Boolean(interview?.review && interview.operations.some((operation) => operation.kind === 'turn' &&
    operation.messageId === interview.review?.answerMessageId && ['pending', 'running'].includes(operation.status)))
  const retryOperationId = interview?.review && (selectedRetry === interview.review.operationId || pending?.retryOperationId === interview.review.operationId || retryProcessing)
    ? interview.review.operationId : null
  const retryInput = retryOperationId ? { retryOperationId } : {}

  function startAnswerRetry() {
    if (!interview?.review || unresolved || busy || retryProcessing) return false
    continueIdentity.current = null
    setSelectedRetry(interview.review.operationId)
    setError(null)
    return true
  }
  function cancelAnswerRetry() {
    if (busy || unresolved || retryProcessing) return false
    setSelectedRetry(null)
    setError(null)
    return true
  }

  useEffect(() => {
    if (pending && interview?.operations.some((operation) => operation.submissionKey === pending.submissionKey)) {
      clearPendingSubmission(ownerId, id)
      if (retainedText.current?.submissionKey === pending.submissionKey) retainedText.current = null
      // A canonical receipt ends recovery even when it arrives through a subscription.
      // oxlint-disable-next-line react/set-state-in-effect
      setPending((current) => current?.submissionKey === pending.submissionKey ? null : current)
    }
  }, [pending, interview, ownerId, id])

  function forgetPending() { clearPendingSubmission(ownerId, id); setPending(null); retainedText.current = null }
  async function run(action: () => Promise<void>) {
    setBusy(true); setError(null); setErrorCode(null)
    try { await action(); return true }
    catch (cause) {
      setErrorCode(cause instanceof PlanEndedError ? PLAN_ENDED_ERROR_CODE : null)
      setError(requestErrorMessage(cause, cause instanceof Error ? cause.message : 'Could not complete this request. Check saved status.'))
      return false
    }
    finally { setBusy(false) }
  }
  function update(snapshot: InterviewSnapshotFragment | null | undefined) {
    const current = client.cache.readQuery({ query: INTERVIEW_QUERY, variables: { id } })?.interviewSession
    if (snapshot && (!current || snapshot.revision >= current.revision)) client.cache.writeQuery({ query: INTERVIEW_QUERY, variables: { id }, data: { interviewSession: snapshot } })
  }
  async function send(input: PendingSubmission, candidateTranscript?: string) {
    const payload = (await submit({ variables: { input: { interviewId: id, ...input, ...(candidateTranscript ? { candidateTranscript } : {}) } } })).data?.submitInterviewTurn
    if (payload?.errors.length) {
      forgetPending()
      throw new RejectedSubmission(payload.errors.join(' '))
    }
    const result = requirePayload(payload)
    update(result.interview)
    forgetPending()
  }
  /** Seal complete audio once so a lost capture receipt can be retried without reupload. */
  async function uploadRecording(blob: Blob, snapshot: InterviewSnapshotFragment) {
    const question = snapshot.questions.find((item) => item.position === snapshot.currentQuestionPosition)
    if (!question) throw new Error('This interview has no active question.')
    if (!blob.size || blob.size > 10 * 1024 * 1024) throw new Error('Record an answer under 10 MiB.')
    const contentType = blob.type.split(';')[0].toLowerCase()
    if (!['audio/webm', 'audio/mp4'].includes(contentType)) throw new Error('This recording format is unsupported. Use a browser that records WebM or MP4 audio.')
    const digest = SparkMD5.ArrayBuffer.hash(await blob.arrayBuffer(), true)
    const checksum = btoa(digest)
    const grant = requirePayload((await authorize({ variables: { input: {
      interviewId: id, questionId: question.id, expectedRevision: snapshot.revision, contentType, byteSize: blob.size, checksum,
      ...retryInput,
    } } })).data?.authorizeInterviewRecording).upload
    if (!grant) throw new Error('No recording upload was authorized.')
    const headers = grant.headers
    if (!headers || typeof headers !== 'object' || Array.isArray(headers) || !Object.values(headers).every((value) => typeof value === 'string')) throw new Error('The upload headers are invalid.')
    let response: Response
    try {
      response = await fetch(grant.uploadUrl, { method: 'PUT', headers: headers as Record<string, string>, body: blob, credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(recordingUploadTimeout(blob.size)) })
    } catch (cause) {
      if (cause instanceof DOMException && cause.name === 'TimeoutError') throw new Error('Uploading your recording took too long. Check your connection, then choose Transcribe recording again.')
      throw cause
    }
    if (!response.ok) throw new Error('The recording upload failed. Try transcribing your recording again.')
    requirePayload((await register({ variables: { input: { interviewId: id, mediaId: grant.mediaId } } })).data?.registerInterviewRecording)
    return grant.mediaId
  }
  async function transcribeRecording(blob: Blob) {
    let operationId: string | null = null
    await run(async () => {
      if (!interview || (interview.review && !retryOperationId) || unresolved || skipIdentity.current) throw new Error('Check saved status before transcribing.')
      const question = interview.questions.find((item) => item.position === interview.currentQuestionPosition)
      if (!question) throw new Error('This interview has no active question.')
      if (captureUpload.current?.blob !== blob || captureUpload.current.revision !== interview.revision) {
        captureUpload.current = { blob, revision: interview.revision, mediaId: await uploadRecording(blob, interview) }
      }
      const mediaId = captureUpload.current.mediaId
      const result = requirePayload((await startTranscription({ variables: { input: {
        interviewId: id, questionId: question.id, expectedRevision: interview.revision, recordingId: mediaId,
        ...retryInput,
      } } })).data?.startRecordedTranscription)
      update(result.interview)
      operationId = result.operationId ?? null
    })
    return operationId
  }
  async function cancelTranscription(operationId: string) {
    return run(async () => update(requirePayload((await cancelRecorded({ variables: { input: { interviewId: id, operationId } } })).data?.cancelRecordedTranscription).interview))
  }
  /** Uploads once, persists the immutable identity, then explicitly submits. No transport retries. */
  async function answer(blob: Blob, candidateTranscript?: string | null, transcriptionMode: TranscriptionMode = 'recorded') {
    let durable = false
    const saved = await run(async () => {
      if (!interview || (interview.review && !retryOperationId) || unresolved || skipIdentity.current) throw new Error('Check saved status before recording another answer.')
      const question = interview.questions.find((item) => item.position === interview.currentQuestionPosition)
      if (!question) throw new Error('This interview has no active question.')
      const mediaId = await uploadRecording(blob, interview)
      const transcriptDigest = candidateTranscript ? Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(candidateTranscript))), (byte) => byte.toString(16).padStart(2, '0')).join('') : undefined
      const input = { ...retryInput, ...(transcriptDigest ? { transcriptDigest, transcriptionMode } : {}), questionId: question.id, recordingId: mediaId, expectedRevision: interview.revision, submissionKey: crypto.randomUUID() }
      if (!savePendingSubmission(ownerId, id, input)) throw new Error('Browser storage is unavailable. Enable it before submitting so reloads can recover safely.')
      durable = true
      setPending(input)
      try { await send(input, candidateTranscript ?? undefined) }
      catch (cause) {
        if (cause instanceof RejectedSubmission) durable = false
        throw cause
      }
    })
    return saved || durable
  }
  /** Reviewed text stays in memory; only its immutable digest/identity survives a reload. */
  async function answerText(text: string) {
    if (submittingText.current) return false
    submittingText.current = true
    try {
      return await run(async () => {
        if (!interview || (interview.review && !retryOperationId) || unresolved || skipIdentity.current) throw new Error('Check saved status before submitting another answer.')
        if (!text.trim() || text.length > 4_000) throw new Error('Enter an answer between 1 and 4,000 characters.')
        const question = interview.questions.find((item) => item.position === interview.currentQuestionPosition)
        if (!question) throw new Error('This interview has no active question.')
        const transcriptDigest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))), (byte) => byte.toString(16).padStart(2, '0')).join('')
        const input: PendingSubmission = { ...retryInput, questionId: question.id, expectedRevision: interview.revision, submissionKey: crypto.randomUUID(), transcriptionMode: 'typed', transcriptDigest }
        if (!savePendingSubmission(ownerId, id, input)) throw new Error('Browser storage is unavailable. Enable it before submitting so reloads can recover safely.')
        retainedText.current = { submissionKey: input.submissionKey, text }
        setPending(input)
        await send(input, text)
      })
    } finally { submittingText.current = false }
  }
  /** A click reconciles first; auth/read errors exit without replaying a write. */
  async function checkSavedStatus(resend = false) {
    await run(async () => {
      const latest = (await query.refetch()).data?.interviewSession
      if (!latest) throw new Error('Could not confirm saved status. Try again when connected.')
      const saved = pending && latest.operations.some((operation) => operation.submissionKey === pending.submissionKey)
      if (saved) forgetPending()
      else if (pending?.transcriptionMode === 'typed' && !retainedText.current) {
        forgetPending()
        throw new Error('This answer was not saved. Unsent text is not retained after reload; type your answer again.')
      } else if (resend && pending) {
        if (pending.transcriptionMode === 'typed') {
          const retained = retainedText.current
          if (!retained || retained.submissionKey !== pending.submissionKey) throw new Error('Your reviewed text is unavailable. Check saved status again.')
          await send(pending, retained.text)
          return
        }
        // Text stays out of browser storage. An owned fresh read confirmed the old
        // identity absent; explicitly retry its retained recording as a new batch turn.
        if (pending.transcriptDigest) {
          const fallback = { ...(pending.retryOperationId ? { retryOperationId: pending.retryOperationId } : {}), questionId: pending.questionId, recordingId: pending.recordingId, expectedRevision: pending.expectedRevision, submissionKey: crypto.randomUUID() }
          if (!savePendingSubmission(ownerId, id, fallback)) throw new Error('Browser storage is unavailable.')
          setPending(fallback)
          await send(fallback)
        } else await send(pending)
      }
    })
  }
  /** Begin is explicitly requested and safe to repeat after a lost response. */
  async function beginInterview() {
    if (beginning.current) return
    beginning.current = true
    try {
      await run(async () => update(requirePayload((await begin({ variables: { interviewId: id } })).data?.beginInterview).interview))
    } finally { beginning.current = false }
  }
  /** Preserve the exact accepted turn across a lost response; the server makes Continue idempotent. */
  async function continueInterview() {
    if (continuing.current) return false
    continuing.current = true
    try {
      return await run(async () => {
        if (!interview || unresolved || retryOperationId) throw new Error('Finish or cancel your retry before continuing.')
        if (interview.review && continueIdentity.current?.operationId !== interview.review.operationId) continueIdentity.current = null
        if (!continueIdentity.current) {
          if (!interview.review) throw new Error('No saved answer is awaiting review. Check saved status.')
          continueIdentity.current = { operationId: interview.review.operationId, expectedRevision: interview.revision }
        }
        const payload = (await continueTurn({ variables: { interviewId: id, ...continueIdentity.current } })).data?.continueInterview
        if (payload?.errors.length) continueIdentity.current = null
        const snapshot = requirePayload(payload).interview
        if (!snapshot) throw new Error('Could not confirm continuation. Check saved status before trying again.')
        update(snapshot)
        continueIdentity.current = null
      })
    } finally { continuing.current = false }
  }
  async function retryOperation(operationId: string) {
    await run(async () => update(requirePayload((await retry({ variables: { input: { interviewId: id, operationId } } })).data?.retryInterviewOperation).interview))
  }
  /** Clear ambiguous submission recovery only after the owner confirms a saved abandonment. */
  async function abandonInterview() {
    return run(async () => {
      const snapshot = requirePayload((await abandon({ variables: { interviewId: id } })).data?.abandonInterview).interview
      if (!snapshot || snapshot.status !== 'abandoned') throw new Error('Could not confirm abandonment. Check saved status before trying again.')
      update(snapshot)
      forgetPending()
    })
  }
  /** Retry a lost response with the same identity, never a newly current question. */
  async function skipQuestion() {
    if (skipping.current) return false
    skipping.current = true
    try {
      return await run(async () => {
        if (!interview || interview.review || unresolved) throw new Error("Review your saved answer and Continue before skipping.")
        const question = interview.questions.find((item) => item.position === interview.currentQuestionPosition)
        if (!question) throw new Error("This interview has no active question.")
        if (!skipIdentity.current) {
          skipIdentity.current = { questionId: question.id, expectedRevision: interview.revision, submissionKey: crypto.randomUUID() }
          setSkipPending(true)
        }
        const payload = (await skip({ variables: { input: { interviewId: id, ...skipIdentity.current } } })).data?.skipInterviewQuestion
        if (payload?.errors.length) { skipIdentity.current = null; setSkipPending(false) }
        const snapshot = requirePayload(payload).interview
        if (!snapshot) throw new Error("Could not confirm the skip. Check saved status before trying again.")
        update(snapshot)
        skipIdentity.current = null
        setSkipPending(false)
      })
    } finally { skipping.current = false }
  }
  return { interview, loading: query.loading, loadError: query.error, subscriptionError: subscription.error, busy, error, errorCode, unresolved, skipPending, retryOperationId, startAnswerRetry, cancelAnswerRetry, answer, answerText, transcribeRecording, cancelTranscription, checkSavedStatus, retryOperation, beginInterview, continueInterview, abandonInterview, skipQuestion }
}
