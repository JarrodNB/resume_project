/** Reload and network recovery use a canonical owned read before any explicit resend. */
import { act, renderHook, waitFor } from '@testing-library/react'
import { MockedProvider } from '@apollo/client/testing/react'
import type { MockLink } from '@apollo/client/testing'
import { GraphQLError } from 'graphql'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { recordingUploadTimeout, useInterviewSession, useStartInterview } from './useInterviewSession'
import { loadPendingSubmission, savePendingSubmission } from './pendingSubmission'
import { RETRY_OPERATION, ABANDON_INTERVIEW, AUTHORIZE_RECORDING, BEGIN_INTERVIEW, INTERVIEW_QUERY, INTERVIEW_UPDATED, REGISTER_RECORDING, SUBMIT_TURN, START_RECORDED_TRANSCRIPTION, START_INTERVIEW, SKIP_QUESTION, START_INTERVIEW_FROM, CONTINUE_INTERVIEW } from './interviewOperations'
const snapshot = {
  feedback: null, review: null, jobContext: null,
  setup: { __typename: 'InterviewSetup' as const, questionCount: 9, questionFormat: 'mixed', difficulty: 'realistic', interviewer: 'daniel', focusAreas: [] },
  __typename: 'InterviewSession' as const, id: 'session', status: 'active', interviewType: 'basic', conversationMode: 'TURN_BASED', executionMode: 'fake', speechPlaybackMode: 'provider', preparedRole: {}, revision: 0, answerCap: 2, currentQuestionPosition: 0, expiresAt: '2026-10-27T00:00:00Z',
  questions: [{ __typename: 'InterviewSessionQuestion', id: 'question', content: 'Question', questionType: 'behavioral', position: 0, acceptedAnswerCount: 0, skipped: false, liveFeedback: null }],
  messages: [], operations: [],
}
const pending = { questionId: 'question', recordingId: 'recording', expectedRevision: 0, submissionKey: 'stable-key' }
const query = { query: INTERVIEW_QUERY, variables: { id: 'session' } }
const subscription = { request: { query: INTERVIEW_UPDATED, variables: { id: 'session' } }, result: { data: { interviewSessionUpdated: snapshot } } }
function mount(mocks: MockLink.MockedResponse[], subscribed: unknown = snapshot) {
  return renderHook(() => useInterviewSession('session', 'owner'), { wrapper: ({ children }) => <MockedProvider mocks={[{ ...subscription, result: { data: { interviewSessionUpdated: subscribed } } }, ...mocks]}>{children}</MockedProvider> })
}
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })
it('sends only the selected job id and setup when starting job-specific preparation', async () => {
  const setup = { questionCount: 5, questionFormat: 'mixed', difficulty: 'realistic', interviewer: 'daniel', focusAreas: [] }
  const mocks = [{ request: { query: START_INTERVIEW, variables: { careerFocus: null, setup, conversationMode: 'TURN_BASED', jobId: 'job-1' } },
    result: { data: { startInterview: { __typename: 'StartInterviewPayload', errors: [], interview: { ...snapshot, status: 'preparing' } } } } }]
  const { result } = renderHook(() => useStartInterview(), { wrapper: ({ children }) => <MockedProvider mocks={mocks}>{children}</MockedProvider> })
  await act(async () => { expect(await result.current.start('', setup, 'job-1')).toBe('session') })
  expect(result.current.error).toBeNull()
})
it('starts preparation with the selected length and trimmed career focus', async () => {
  const mocks = [{ request: { query: START_INTERVIEW, variables: { careerFocus: 'Laboratory', setup: { questionCount: 5, questionFormat: 'mixed', difficulty: 'realistic', interviewer: 'daniel', focusAreas: [] }, conversationMode: 'TURN_BASED' } },
    result: { data: { startInterview: { __typename: 'StartInterviewPayload', errors: [],
      interview: { ...snapshot, status: 'preparing', setup: { __typename: 'InterviewSetup', questionCount: 5, questionFormat: 'mixed', difficulty: 'realistic', interviewer: 'daniel', focusAreas: [] } } } } } }]
  const { result } = renderHook(() => useStartInterview(), { wrapper: ({ children }) => <MockedProvider mocks={mocks}>{children}</MockedProvider> })
  await act(async () => { expect(await result.current.start(' Laboratory ', { questionCount: 5, questionFormat: 'mixed', difficulty: 'realistic', interviewer: 'daniel', focusAreas: [] })).toBe('session') })
  expect(result.current.error).toBeNull()
})

it('starts with an earlier interview\'s setup by sending only its id, so Rails copies the setup, job and career focus', async () => {
  const mocks = [{ request: { query: START_INTERVIEW_FROM, variables: { fromInterviewId: 'live-session' } },
    result: { data: { startInterview: { __typename: 'StartInterviewPayload', errors: [], errorCode: null, interview: { ...snapshot, status: 'preparing' } } } } }]
  const { result } = renderHook(() => useStartInterview(), { wrapper: ({ children }) => <MockedProvider mocks={mocks}>{children}</MockedProvider> })
  await act(async () => { expect(await result.current.startFrom('live-session')).toBe('session') })
  expect(result.current.error).toBeNull()
})
it('reports a refused start from an earlier interview with its code', async () => {
  const mocks = [{ request: { query: START_INTERVIEW_FROM, variables: { fromInterviewId: 'live-session' } },
    result: { data: { startInterview: { __typename: 'StartInterviewPayload', errors: ['Daily limit reached'], errorCode: 'AI_DAILY_LIMIT', interview: null } } } }]
  const { result } = renderHook(() => useStartInterview(), { wrapper: ({ children }) => <MockedProvider mocks={mocks}>{children}</MockedProvider> })
  await act(async () => { expect(await result.current.startFrom('live-session')).toBeNull() })
  expect(result.current).toMatchObject({ error: 'Daily limit reached', errorCode: 'AI_DAILY_LIMIT' })
})

describe('useInterviewSession', () => {
  it('releases a lost retry identity recognized by a subscription even when processing failed', async () => {
    const identity = { ...pending, expectedRevision: 1, retryOperationId: 'accepted-turn' }
    savePendingSubmission('owner', 'session', identity)
    const review = { __typename: 'InterviewTurnReview', operationId: 'accepted-turn', answerMessageId: 'answer', promptMessageId: 'opening', coaching: {} }
    const reviewed = { ...snapshot, revision: 1, review }
    const failed = { ...reviewed, operations: [{ __typename: 'InterviewSessionOperation', id: 'retry', questionId: 'question', messageId: 'answer', kind: 'turn', reviewTranscript: null, expectedRevision: 1, status: 'failed', failureCode: 'execution_failed', checkpoint: null, submissionKey: identity.submissionKey, canRetry: false }] }
    const continued = vi.fn(() => ({ data: { continueInterview: { __typename: 'ContinueInterviewPayload', errors: [], interview: { ...snapshot, revision: 2 } } } }))
    const mocks = [
      { request: query, delay: 0, result: { data: { interviewSession: reviewed } } },
      { request: { query: INTERVIEW_UPDATED, variables: { id: 'session' } }, delay: 100, result: { data: { interviewSessionUpdated: failed } } },
      { request: { query: CONTINUE_INTERVIEW, variables: { interviewId: 'session', operationId: 'accepted-turn', expectedRevision: 1 } }, result: continued },
    ]
    const { result } = renderHook(() => useInterviewSession('session', 'owner'), { wrapper: ({ children }) => <MockedProvider mocks={mocks}>{children}</MockedProvider> })
    await waitFor(() => expect(result.current.retryOperationId).toBe('accepted-turn'))
    await waitFor(() => expect(result.current.interview?.operations[0]?.status).toBe('failed'))
    expect(result.current.unresolved).toBeNull()
    expect(loadPendingSubmission('owner', 'session')).toBeNull()
    act(() => { expect(result.current.cancelAnswerRetry()).toBe(true) })
    expect(result.current.retryOperationId).toBeNull()
    await act(async () => { expect(await result.current.continueInterview()).toBe(true) })
    expect(continued).toHaveBeenCalledOnce()
  })

  it('authorizes and transcribes retry audio against the same review without replacing it yet', async () => {
    const review = { __typename: 'InterviewTurnReview', operationId: 'accepted-turn', answerMessageId: 'answer', promptMessageId: 'opening', coaching: { example_answer: 'Saved example.' } }
    const reviewed = { ...snapshot, revision: 1, review }
    const put = vi.fn().mockResolvedValue({ ok: true })
    vi.stubGlobal('fetch', put)
    const submitted = vi.fn()
    const { result } = mount([
      { request: query, result: { data: { interviewSession: reviewed } } },
      { request: { query: AUTHORIZE_RECORDING, variables: { input: { interviewId: 'session', questionId: 'question', expectedRevision: 1, retryOperationId: 'accepted-turn', contentType: 'audio/webm', byteSize: 3, checksum: 'kAFQmDzST7DWlj99KOF/cg==' } } }, result: { data: { authorizeInterviewRecording: { __typename: 'AuthorizeInterviewRecordingPayload', errors: [], upload: { __typename: 'InterviewRecordingUpload', mediaId: 'recording', uploadUrl: 'https://storage.test/upload', headers: { 'Content-Type': 'audio/webm' }, expiresIn: 60 } } } } },
      { request: { query: REGISTER_RECORDING, variables: { input: { interviewId: 'session', mediaId: 'recording' } } }, result: { data: { registerInterviewRecording: { __typename: 'RegisterInterviewRecordingPayload', interview: reviewed, errors: [] } } } },
      { request: { query: START_RECORDED_TRANSCRIPTION, variables: { input: { interviewId: 'session', questionId: 'question', expectedRevision: 1, recordingId: 'recording', retryOperationId: 'accepted-turn' } } }, result: { data: { startRecordedTranscription: { __typename: 'StartRecordedTranscriptionPayload', operationId: 'capture', interview: reviewed, errors: [] } } } },
      { request: { query: SUBMIT_TURN, variables: () => true }, result: submitted },
    ], reviewed)
    await waitFor(() => expect(result.current.interview?.review).toBeTruthy())
    act(() => { result.current.startAnswerRetry() })
    const blob = new Blob(['abc'], { type: 'audio/webm' })
    await act(async () => { expect(await result.current.transcribeRecording(blob)).toBe('capture') })
    expect(put).toHaveBeenCalledOnce()
    expect(submitted).not.toHaveBeenCalled()
    expect(result.current.interview?.review?.coaching).toEqual(review.coaching)
  })

  it('preserves retry scope when recovering a recording after reload', async () => {
    const key = '11111111-1111-4111-8111-111111111111'
    vi.spyOn(crypto, 'randomUUID').mockReturnValue(key)
    const review = { __typename: 'InterviewTurnReview', operationId: 'accepted-turn', answerMessageId: 'answer', promptMessageId: 'opening', coaching: {} }
    const reviewed = { ...snapshot, revision: 1, review }
    const retained = { ...pending, expectedRevision: 1, transcriptionMode: 'browser' as const, transcriptDigest: 'a'.repeat(64), retryOperationId: 'accepted-turn' }
    savePendingSubmission('owner', 'session', retained)
    const fallback = { questionId: 'question', recordingId: 'recording', expectedRevision: 1, submissionKey: key, retryOperationId: 'accepted-turn' }
    const processing = { ...reviewed, operations: [{ __typename: 'InterviewSessionOperation', id: 'retry', questionId: 'question', messageId: 'answer', kind: 'turn', reviewTranscript: null, expectedRevision: 1, status: 'pending', failureCode: null, checkpoint: null, submissionKey: key, canRetry: false }] }
    const submitted = vi.fn(() => ({ data: { submitInterviewTurn: { __typename: 'SubmitInterviewTurnPayload', errors: [], interview: processing } } }))
    const { result } = mount([
      { request: query, result: { data: { interviewSession: reviewed } } },
      { request: query, result: { data: { interviewSession: reviewed } } },
      { request: { query: SUBMIT_TURN, variables: { input: { interviewId: 'session', ...fallback } } }, result: submitted },
    ], reviewed)
    await waitFor(() => expect(result.current.interview?.review).toBeTruthy())
    expect(result.current.retryOperationId).toBe('accepted-turn')
    await act(() => result.current.checkSavedStatus(true))
    expect(submitted).toHaveBeenCalledOnce()
    expect(result.current.interview?.review?.operationId).toBe('accepted-turn')
    expect(result.current.retryOperationId).toBe('accepted-turn')
  })

  it('allows Continue after a rejected retry is cancelled without losing the saved review', async () => {
    vi.stubGlobal('crypto', { randomUUID: () => 'retry-key', subtle: { digest: vi.fn().mockResolvedValue(new Uint8Array(32).fill(1).buffer) } })
    const review = { __typename: 'InterviewTurnReview', operationId: 'accepted-turn', answerMessageId: 'answer', promptMessageId: 'opening', coaching: { example_answer: 'Saved example.' } }
    const reviewed = { ...snapshot, revision: 1, review }
    const continued = vi.fn(() => ({ data: { continueInterview: { __typename: 'ContinueInterviewPayload', errors: [], interview: { ...snapshot, revision: 2 } } } }))
    const { result } = mount([
      { request: query, result: { data: { interviewSession: reviewed } } },
      { request: { query: SUBMIT_TURN, variables: () => true }, result: { data: { submitInterviewTurn: { __typename: 'SubmitInterviewTurnPayload', interview: reviewed, errors: ['This question reached its answer submission limit.'] } } } },
      { request: { query: CONTINUE_INTERVIEW, variables: { interviewId: 'session', operationId: 'accepted-turn', expectedRevision: 1 } }, result: continued },
    ], reviewed)
    await waitFor(() => expect(result.current.interview?.review).toBeTruthy())
    act(() => { result.current.startAnswerRetry() })
    await act(async () => { expect(await result.current.answerText('My retry.')).toBe(false) })
    expect(result.current.interview?.review?.coaching).toEqual(review.coaching)
    act(() => { expect(result.current.cancelAnswerRetry()).toBe(true) })
    await act(async () => { expect(await result.current.continueInterview()).toBe(true) })
    expect(continued).toHaveBeenCalledOnce()
  })

  it('clears a lost Continue identity when a newer replacement review arrives', async () => {
    const review = { __typename: 'InterviewTurnReview', operationId: 'accepted-turn', answerMessageId: 'answer', promptMessageId: 'opening', coaching: {} }
    const reviewed = { ...snapshot, revision: 1, review }
    const replacement = { ...reviewed, revision: 2, review: { ...review, operationId: 'replacement-turn' } }
    const continued = vi.fn(() => ({ data: { continueInterview: { __typename: 'ContinueInterviewPayload', errors: [], interview: { ...snapshot, revision: 3 } } } }))
    const { result } = mount([
      { request: query, result: { data: { interviewSession: reviewed } } },
      { request: { query: CONTINUE_INTERVIEW, variables: { interviewId: 'session', operationId: 'accepted-turn', expectedRevision: 1 } }, error: new Error('Lost response') },
      { request: query, result: { data: { interviewSession: replacement } } },
      { request: { query: CONTINUE_INTERVIEW, variables: { interviewId: 'session', operationId: 'replacement-turn', expectedRevision: 2 } }, result: continued },
    ], reviewed)
    await waitFor(() => expect(result.current.interview?.review).toBeTruthy())
    await act(async () => { expect(await result.current.continueInterview()).toBe(false) })
    await act(() => result.current.checkSavedStatus())
    await act(async () => { expect(await result.current.continueInterview()).toBe(true) })
    expect(continued).toHaveBeenCalledOnce()
  })

  it('submits a scoped retry, preserves saved coaching while processing and prevents Continue', async () => {
    const key = '11111111-1111-4111-8111-111111111111'
    vi.stubGlobal('crypto', { randomUUID: () => key, subtle: { digest: vi.fn().mockResolvedValue(new Uint8Array(32).fill(1).buffer) } })
    const review = { __typename: 'InterviewTurnReview', operationId: 'accepted-turn', answerMessageId: 'answer', promptMessageId: 'opening', coaching: { strengths: ['Specific.'], improvements: ['Add impact.'], example_answer: 'I delivered [impact].' } }
    const reviewed = { ...snapshot, revision: 1, review }
    const identity = { questionId: 'question', expectedRevision: 1, submissionKey: key, transcriptionMode: 'typed', transcriptDigest: '01'.repeat(32), retryOperationId: 'accepted-turn' }
    const processing = { ...reviewed, operations: [{ __typename: 'InterviewSessionOperation', id: 'retry', questionId: 'question', messageId: 'answer', kind: 'turn', reviewTranscript: null, expectedRevision: 1, status: 'pending', failureCode: null, checkpoint: null, submissionKey: key, canRetry: false }] }
    const submit = vi.fn(() => ({ data: { submitInterviewTurn: { __typename: 'SubmitInterviewTurnPayload', errors: [], interview: processing } } }))
    const continued = vi.fn()
    const { result } = mount([
      { request: query, result: { data: { interviewSession: reviewed } } },
      { request: { query: SUBMIT_TURN, variables: { input: { interviewId: 'session', ...identity, candidateTranscript: 'My improved answer.' } } }, result: submit },
      { request: { query: CONTINUE_INTERVIEW, variables: () => true }, result: continued },
    ], reviewed)
    await waitFor(() => expect(result.current.interview?.review).toBeTruthy())
    act(() => { expect(result.current.startAnswerRetry()).toBe(true) })
    expect(result.current.retryOperationId).toBe('accepted-turn')
    await act(async () => { expect(await result.current.answerText('My improved answer.')).toBe(true) })
    expect(submit).toHaveBeenCalledOnce()
    expect(result.current.interview?.review?.coaching).toEqual(review.coaching)
    await act(async () => { expect(await result.current.continueInterview()).toBe(false) })
    expect(continued).not.toHaveBeenCalled()
  })

  it('continues the same reviewed operation after a lost receipt and ignores duplicate clicks', async () => {
    const review = { __typename: 'InterviewTurnReview', operationId: 'accepted-turn', answerMessageId: 'answer', promptMessageId: 'opening', coaching: { strengths: ['Specific action.'], improvements: ['Add impact.'], example_answer: 'I delivered [impact].' } }
    const reviewed = { ...snapshot, revision: 1, review }
    const request = { query: CONTINUE_INTERVIEW, variables: { interviewId: 'session', operationId: 'accepted-turn', expectedRevision: 1 } }
    const continued = vi.fn(() => ({ data: { continueInterview: { __typename: 'ContinueInterviewPayload', errors: [], interview: { ...snapshot, revision: 2 } } } }))
    const { result } = mount([
      { request: query, result: { data: { interviewSession: reviewed } } },
      { request, delay: 10, error: new Error('Lost Continue response') },
      { request, delay: 10, result: continued },
    ], reviewed)
    await waitFor(() => expect(result.current.interview?.review?.operationId).toBe('accepted-turn'))
    await act(async () => { await Promise.all([result.current.continueInterview(), result.current.continueInterview()]) })
    expect(result.current.error).toBe('Lost Continue response')
    expect(result.current.interview?.review?.operationId).toBe('accepted-turn')
    await act(async () => { expect(await result.current.continueInterview()).toBe(true) })
    expect(continued).toHaveBeenCalledOnce()
    expect(result.current.interview?.revision).toBe(2)
    expect(result.current.interview?.review).toBeNull()
  })

  it('does not submit or skip another answer while a saved answer awaits review', async () => {
    const reviewed = { ...snapshot, review: { __typename: 'InterviewTurnReview', operationId: 'accepted-turn', answerMessageId: 'answer', promptMessageId: 'opening', coaching: {} } }
    const submit = vi.fn()
    const skip = vi.fn()
    const { result } = mount([
      { request: query, result: { data: { interviewSession: reviewed } } },
      { request: { query: SUBMIT_TURN, variables: () => true }, result: submit },
      { request: { query: SKIP_QUESTION, variables: () => true }, result: skip },
    ], reviewed)
    await waitFor(() => expect(result.current.interview?.review).toBeTruthy())
    await act(async () => { expect(await result.current.answerText('Another answer')).toBe(false) })
    await act(async () => { expect(await result.current.skipQuestion()).toBe(false) })
    expect(submit).not.toHaveBeenCalled()
    expect(skip).not.toHaveBeenCalled()
    expect(result.current.interview?.review).toBeTruthy()
  })

  it('keeps ambiguous submission recovery on failed abandon and clears it only after saved confirmation', async () => {
    savePendingSubmission('owner', 'session', pending)
    const abandonRequest = { query: ABANDON_INTERVIEW, variables: { interviewId: 'session' } }
    const { result } = mount([
      { request: query, result: { data: { interviewSession: snapshot } } },
      { request: abandonRequest, error: new Error('Disconnected') },
      { request: abandonRequest, result: { data: { abandonInterview: { __typename: 'AbandonInterviewPayload', interview: { ...snapshot, status: 'abandoned', revision: 1 }, errors: [] } } } },
    ])
    await waitFor(() => expect(result.current.loading).toBe(false))
    await act(async () => { expect(await result.current.abandonInterview()).toBe(false) })
    expect(loadPendingSubmission('owner', 'session')).toEqual(pending)
    expect(result.current.unresolved).toEqual(pending)
    await act(async () => { expect(await result.current.abandonInterview()).toBe(true) })
    expect(loadPendingSubmission('owner', 'session')).toBeNull()
    expect(result.current.unresolved).toBeNull()
    expect(result.current.interview?.status).toBe('abandoned')
  })
  it('reconciles an ambiguously accepted submission on reload without resending expired recording input', async () => {
    savePendingSubmission('owner', 'session', pending)
    const accepted = { ...snapshot, revision: 1, operations: [{ __typename: 'InterviewSessionOperation', id: 'operation', questionId: 'question', messageId: null, kind: 'turn', reviewTranscript: null, expectedRevision: null, status: 'accepted', failureCode: null, checkpoint: 'interviewer_finished', submissionKey: pending.submissionKey, canRetry: false }] }
    const resend = vi.fn(() => ({ data: { submitInterviewTurn: { interview: accepted, errors: [] } } }))
    const { result } = mount([
      { request: query, result: { data: { interviewSession: snapshot } } },
      { request: query, result: { data: { interviewSession: accepted } } },
      { request: { query: SUBMIT_TURN, variables: { input: { interviewId: 'session', ...pending } } }, result: resend },
    ])
    await waitFor(() => expect(result.current.loading).toBe(false))
    await act(() => result.current.checkSavedStatus(true))
    expect(result.current.unresolved).toBeNull()
    expect(resend).not.toHaveBeenCalled()
  })
  it('uploads exact signed headers and preserves the same submit identity after a lost reply', async () => {
    const key = '11111111-1111-4111-8111-111111111111'
    vi.spyOn(crypto, 'randomUUID').mockReturnValue(key)
    const put = vi.fn().mockResolvedValue({ ok: true })
    vi.stubGlobal('fetch', put)
    const identity = { ...pending, submissionKey: key }
    const accepted = { ...snapshot, revision: 1, operations: [{ __typename: 'InterviewSessionOperation', id: 'operation', questionId: 'question', messageId: null, kind: 'turn', reviewTranscript: null, expectedRevision: null, status: 'accepted', failureCode: null, checkpoint: null, submissionKey: key, canRetry: false }] }
    const submitRequest = { query: SUBMIT_TURN, variables: { input: { interviewId: 'session', ...identity } } }
    const { result } = mount([
      { request: query, result: { data: { interviewSession: snapshot } } },
      { request: { query: AUTHORIZE_RECORDING, variables: { input: { interviewId: 'session', questionId: 'question', expectedRevision: 0, contentType: 'audio/webm', byteSize: 3, checksum: 'kAFQmDzST7DWlj99KOF/cg==' } } }, result: { data: { authorizeInterviewRecording: { __typename: 'AuthorizeInterviewRecordingPayload', errors: [], upload: { __typename: 'InterviewRecordingUpload', mediaId: 'recording', uploadUrl: 'https://storage.test/upload', headers: { 'Content-Type': 'audio/webm', 'Content-MD5': 'kAFQmDzST7DWlj99KOF/cg==' }, expiresIn: 60 } } } } },
      { request: { query: REGISTER_RECORDING, variables: { input: { interviewId: 'session', mediaId: 'recording' } } }, result: { data: { registerInterviewRecording: { __typename: 'RegisterInterviewRecordingPayload', interview: snapshot, errors: [] } } } },
      { request: submitRequest, error: new Error('Lost response') },
      { request: query, result: { data: { interviewSession: snapshot } } },
      { request: submitRequest, result: { data: { submitInterviewTurn: { __typename: 'SubmitInterviewTurnPayload', interview: accepted, errors: [] } } } },
    ])
    await waitFor(() => expect(result.current.loading).toBe(false))
    const blob = new Blob(['abc'], { type: 'audio/webm;codecs=opus' })
    Object.defineProperty(blob, 'arrayBuffer', { value: async () => new Uint8Array([97, 98, 99]).buffer })
    let discard = false
    await act(async () => { discard = await result.current.answer(blob) })
    expect(discard).toBe(true)
    expect(result.current.unresolved).toEqual(identity)
    expect(put).toHaveBeenCalledWith('https://storage.test/upload', expect.objectContaining({ method: 'PUT', credentials: 'omit', body: blob, headers: { 'Content-Type': 'audio/webm', 'Content-MD5': 'kAFQmDzST7DWlj99KOF/cg==' } }))
    await act(() => result.current.checkSavedStatus(true))
    expect(result.current.unresolved).toBeNull()
    expect(put).toHaveBeenCalledOnce()
  })
  it('keeps the recording available when the submitted upload is definitively expired', async () => {
    const key = '11111111-1111-4111-8111-111111111111'
    vi.spyOn(crypto, 'randomUUID').mockReturnValue(key)
    const put = vi.fn().mockResolvedValue({ ok: true })
    vi.stubGlobal('fetch', put)
    const identity = { ...pending, submissionKey: key }
    const submitRequest = { query: SUBMIT_TURN, variables: { input: { interviewId: 'session', ...identity } } }
    const { result } = mount([
      { request: query, result: { data: { interviewSession: snapshot } } },
      { request: { query: AUTHORIZE_RECORDING, variables: { input: { interviewId: 'session', questionId: 'question', expectedRevision: 0, contentType: 'audio/webm', byteSize: 3, checksum: 'kAFQmDzST7DWlj99KOF/cg==' } } }, result: { data: { authorizeInterviewRecording: { __typename: 'AuthorizeInterviewRecordingPayload', errors: [], upload: { __typename: 'InterviewRecordingUpload', mediaId: 'recording', uploadUrl: 'https://storage.test/upload', headers: { 'Content-Type': 'audio/webm', 'Content-MD5': 'kAFQmDzST7DWlj99KOF/cg==' }, expiresIn: 60 } } } } },
      { request: { query: REGISTER_RECORDING, variables: { input: { interviewId: 'session', mediaId: 'recording' } } }, result: { data: { registerInterviewRecording: { __typename: 'RegisterInterviewRecordingPayload', interview: snapshot, errors: [] } } } },
      { request: submitRequest, result: { data: { submitInterviewTurn: { __typename: 'SubmitInterviewTurnPayload', interview: null, errors: ['This recording has expired.'] } } } },
    ])
    await waitFor(() => expect(result.current.loading).toBe(false))
    const blob = new Blob(['abc'], { type: 'audio/webm;codecs=opus' })
    Object.defineProperty(blob, 'arrayBuffer', { value: async () => new Uint8Array([97, 98, 99]).buffer })
    let discard = false
    await act(async () => { discard = await result.current.answer(blob) })
    expect(discard).toBe(false)
    expect(result.current.unresolved).toBeNull()
    expect(loadPendingSubmission('owner', 'session')).toBeNull()
    expect(result.current.error).toBe('This recording has expired.')
    expect(put).toHaveBeenCalledWith('https://storage.test/upload', expect.objectContaining({ method: 'PUT', credentials: 'omit', body: blob, headers: { 'Content-Type': 'audio/webm', 'Content-MD5': 'kAFQmDzST7DWlj99KOF/cg==' } }))
    expect(put).toHaveBeenCalledOnce()
  })
  it.each(['The interview changed. Reload and try again.', 'This recording has expired.'])('releases a definitively rejected identity: %s', async (message) => {
    savePendingSubmission('owner', 'session', pending)
    const { result } = mount([
      { request: query, result: { data: { interviewSession: snapshot } } },
      { request: query, result: { data: { interviewSession: snapshot } } },
      { request: { query: SUBMIT_TURN, variables: { input: { interviewId: 'session', ...pending } } }, result: { data: { submitInterviewTurn: { __typename: 'SubmitInterviewTurnPayload', interview: null, errors: [message] } } } },
    ])
    await waitFor(() => expect(result.current.loading).toBe(false))
    await act(() => result.current.checkSavedStatus(true))
    expect(result.current.error).toBe(message)
    expect(result.current.unresolved).toBeNull()
    expect(loadPendingSubmission('owner', 'session')).toBeNull()
  })
  it('never resends after an authorization error during reconciliation', async () => {
    savePendingSubmission('owner', 'session', pending)
    const resend = vi.fn(() => ({ data: {} }))
    const { result } = mount([
      { request: query, result: { data: { interviewSession: snapshot } } },
      { request: query, result: { errors: [new GraphQLError('Unauthorized')] } },
      { request: { query: SUBMIT_TURN, variables: { input: { interviewId: 'session', ...pending } } }, result: resend },
    ])
    await waitFor(() => expect(result.current.loading).toBe(false))
    await act(() => result.current.checkSavedStatus(true))
    expect(result.current.unresolved).toEqual(pending)
    expect(resend).not.toHaveBeenCalled()
    expect(result.current.error).toContain('Unauthorized')
  })
})

it('begins reviewed preparation explicitly and updates the owned snapshot', async () => {
  const ready = { ...snapshot, status: 'ready' }
  const active = { ...snapshot, revision: 1 }
  const begin = vi.fn(() => ({ data: { beginInterview: { __typename: 'BeginInterviewPayload', interview: active, errors: [] } } }))
  const { result } = mount([
    { request: query, result: { data: { interviewSession: ready } } },
    { request: { query: BEGIN_INTERVIEW, variables: { interviewId: 'session' } }, result: begin, delay: 20 },
  ])
  await waitFor(() => expect(result.current.loading).toBe(false))
  expect(begin).not.toHaveBeenCalled()
  await act(async () => { await Promise.all([result.current.beginInterview(), result.current.beginInterview()]) })
  expect(begin).toHaveBeenCalledOnce()
  expect(result.current.interview?.revision).toBe(1)
  expect(result.current.error).toBeNull()
})

it('preserves role review after a failed begin and allows an explicit retry', async () => {
  const ready = { ...snapshot, status: 'ready' }
  const active = { ...snapshot, revision: 1 }
  const request = { query: BEGIN_INTERVIEW, variables: { interviewId: 'session' } }
  const { result } = mount([
    { request: query, result: { data: { interviewSession: ready } } },
    { request, error: new Error('Lost begin response') },
    { request, result: { data: { beginInterview: { __typename: 'BeginInterviewPayload', interview: active, errors: [] } } } },
  ])
  await waitFor(() => expect(result.current.loading).toBe(false))
  await act(() => result.current.beginInterview())
  expect(result.current.error).toContain('Lost begin response')
  await act(() => result.current.beginInterview())
  expect(result.current.interview?.revision).toBe(1)
})


it('recovers an unsaved recognized submission from retained audio after an owned read without storing text', async () => {
  const recognized = { ...pending, transcriptionMode: 'browser' as const, transcriptDigest: 'a'.repeat(64) }
  savePendingSubmission('owner', 'session', recognized)
  expect(JSON.stringify(loadPendingSubmission('owner', 'session'))).not.toContain('candidateTranscript')
  const key = '11111111-1111-4111-8111-111111111111'
  vi.spyOn(crypto, 'randomUUID').mockReturnValue(key)
  const fallback = { ...pending, submissionKey: key }
  const accepted = { ...snapshot, revision: 1, operations: [{ __typename: 'InterviewSessionOperation', id: 'operation', questionId: 'question', messageId: null, kind: 'turn', reviewTranscript: null, expectedRevision: null, status: 'pending', failureCode: null, checkpoint: null, submissionKey: key, canRetry: false }] }
  const submit = vi.fn(() => ({ data: { submitInterviewTurn: { __typename: 'SubmitInterviewTurnPayload', interview: accepted, errors: [] } } }))
  const { result } = mount([
    { request: query, result: { data: { interviewSession: snapshot } } },
    { request: query, result: { data: { interviewSession: snapshot } } },
    { request: { query: SUBMIT_TURN, variables: { input: { interviewId: 'session', ...fallback } } }, result: submit },
  ])
  await waitFor(() => expect(result.current.loading).toBe(false))
  expect(submit).not.toHaveBeenCalled()
  await act(() => result.current.checkSavedStatus(true))
  expect(submit).toHaveBeenCalledOnce()
  expect(result.current.unresolved).toBeNull()
})

it('submits canonical typed text without audio and persists only its identity', async () => {
  const key = '11111111-1111-4111-8111-111111111111'
  vi.stubGlobal('crypto', { randomUUID: () => key, subtle: { digest: vi.fn().mockResolvedValue(new Uint8Array(32).fill(1).buffer) } })
  const text = 'I rebuilt the scheduler and checked duplicates stopped.'
  const identity = { questionId: 'question', expectedRevision: 0, submissionKey: key, transcriptionMode: 'typed', transcriptDigest: '01'.repeat(32) }
  const accepted = { ...snapshot, revision: 1, operations: [{ __typename: 'InterviewSessionOperation', id: 'operation', questionId: 'question', messageId: null, kind: 'turn', reviewTranscript: null, expectedRevision: null, status: 'pending', failureCode: null, checkpoint: null, submissionKey: key, canRetry: false }] }
  const submit = vi.fn(() => ({ data: { submitInterviewTurn: { __typename: 'SubmitInterviewTurnPayload', interview: accepted, errors: [] } } }))
  const { result } = mount([
    { request: query, result: { data: { interviewSession: snapshot } } },
    { request: { query: SUBMIT_TURN, variables: { input: { interviewId: 'session', ...identity, candidateTranscript: text } } }, result: submit },
  ])
  await waitFor(() => expect(result.current.loading).toBe(false))
  await act(async () => { expect(await result.current.answerText(text)).toBe(true) })
  expect(submit).toHaveBeenCalledOnce()
  expect(result.current.unresolved).toBeNull()
  expect(JSON.stringify(localStorage)).not.toContain(text)
})

it('reconciles a lost typed receipt and explicitly resends the same retained text and identity', async () => {
  const key = '11111111-1111-4111-8111-111111111111'
  vi.stubGlobal('crypto', { randomUUID: () => key, subtle: { digest: vi.fn().mockResolvedValue(new Uint8Array(32).fill(1).buffer) } })
  const text = 'My edited answer stays exactly this way.'
  const identity = { questionId: 'question', expectedRevision: 0, submissionKey: key, transcriptionMode: 'typed', transcriptDigest: '01'.repeat(32) }
  const request = { query: SUBMIT_TURN, variables: { input: { interviewId: 'session', ...identity, candidateTranscript: text } } }
  const accepted = { ...snapshot, revision: 1, operations: [{ __typename: 'InterviewSessionOperation', id: 'operation', questionId: 'question', messageId: null, kind: 'turn', reviewTranscript: null, expectedRevision: null, status: 'pending', failureCode: null, checkpoint: null, submissionKey: key, canRetry: false }] }
  const resend = vi.fn(() => ({ data: { submitInterviewTurn: { __typename: 'SubmitInterviewTurnPayload', interview: accepted, errors: [] } } }))
  const { result } = mount([
    { request: query, result: { data: { interviewSession: snapshot } } },
    { request, error: new Error('Lost response') },
    { request: query, result: { data: { interviewSession: snapshot } } },
    { request, result: resend },
  ])
  await waitFor(() => expect(result.current.loading).toBe(false))
  await act(async () => { expect(await result.current.answerText(text)).toBe(false) })
  expect(loadPendingSubmission('owner', 'session')).toEqual(identity)
  expect(JSON.stringify(localStorage)).not.toContain(text)
  expect(resend).not.toHaveBeenCalled()
  await act(() => result.current.checkSavedStatus(true))
  expect(resend).toHaveBeenCalledOnce()
  expect(result.current.unresolved).toBeNull()
})

it('asks for re-entry after reload when a typed identity is absent from the server, without replaying a write', async () => {
  const identity = { questionId: 'question', expectedRevision: 0, submissionKey: 'typed-key', transcriptionMode: 'typed' as const, transcriptDigest: 'a'.repeat(64) }
  savePendingSubmission('owner', 'session', identity)
  const { result } = mount([
    { request: query, result: { data: { interviewSession: snapshot } } },
    { request: query, result: { data: { interviewSession: snapshot } } },
  ])
  await waitFor(() => expect(result.current.loading).toBe(false))
  expect(result.current.unresolved).toEqual(identity)
  await act(() => result.current.checkSavedStatus(true))
  expect(result.current.error).toContain('type your answer again')
  expect(result.current.unresolved).toBeNull()
  expect(loadPendingSubmission('owner', 'session')).toBeNull()
})

it.each(['network', 'plan'])('uploads recorded review once and preserves recovery after a %s refusal', async (failure) => {
  sessionStorage.clear()
  const put = vi.fn().mockResolvedValue({ ok: true })
  vi.stubGlobal('fetch', put)
  const startRequest = { query: START_RECORDED_TRANSCRIPTION, variables: { input: { interviewId: 'session', questionId: 'question', expectedRevision: 0, recordingId: 'recording' } } }
  const { result } = mount([
    { request: query, result: { data: { interviewSession: snapshot } } },
    { request: { query: AUTHORIZE_RECORDING, variables: { input: { interviewId: 'session', questionId: 'question', expectedRevision: 0, contentType: 'audio/webm', byteSize: 3, checksum: 'kAFQmDzST7DWlj99KOF/cg==' } } }, result: { data: { authorizeInterviewRecording: { __typename: 'AuthorizeInterviewRecordingPayload', errors: [], upload: { __typename: 'InterviewRecordingUpload', mediaId: 'recording', uploadUrl: 'https://storage.test/upload', headers: { 'Content-Type': 'audio/webm' }, expiresIn: 60 } } } } },
    { request: { query: REGISTER_RECORDING, variables: { input: { interviewId: 'session', mediaId: 'recording' } } }, result: { data: { registerInterviewRecording: { __typename: 'RegisterInterviewRecordingPayload', interview: snapshot, errors: [] } } } },
    failure === 'network' ? { request: startRequest, error: new Error('Lost capture receipt') } :
      { request: startRequest, result: { data: { startRecordedTranscription: { __typename: 'StartRecordedTranscriptionPayload', operationId: null, interview: null, errors: ['Subscribe to continue.'], errorCode: 'PLAN_ENDED' } } } },
    { request: startRequest, result: { data: { startRecordedTranscription: { __typename: 'StartRecordedTranscriptionPayload', operationId: 'capture', interview: snapshot, errors: [], errorCode: null } } } },
  ])
  await waitFor(() => expect(result.current.loading).toBe(false))
  const blob = new Blob(['abc'], { type: 'audio/webm' })
  await act(async () => expect(await result.current.transcribeRecording(blob)).toBeNull())
  expect(result.current.errorCode).toBe(failure === 'plan' ? 'PLAN_ENDED' : null)
  await act(async () => expect(await result.current.transcribeRecording(blob)).toBe('capture'))
  expect(result.current.errorCode).toBeNull()
  expect(put).toHaveBeenCalledOnce()
  expect(result.current.interview?.revision).toBe(0)
  expect(result.current.interview?.operations).toEqual([])
  expect(loadPendingSubmission('owner', 'session')).toBeNull()
})

it('retries a lost skip response with the same question revision and identity', async () => {
  const key = '11111111-1111-4111-8111-111111111111'
  vi.spyOn(crypto, 'randomUUID').mockReturnValue(key)
  const request = { query: SKIP_QUESTION, variables: { input: { interviewId: 'session', questionId: 'question', expectedRevision: 0, submissionKey: key } } }
  const completed = { ...snapshot, status: 'completed', revision: 1, questions: [{...snapshot.questions[0], skipped: true}] }
  const { result } = mount([
    { request: query, result: { data: { interviewSession: snapshot } } },
    { request, error: new Error('Connection lost') },
    { request, result: { data: { skipInterviewQuestion: { __typename: 'SkipInterviewQuestionPayload', errors: [], interview: completed } } } },
  ])
  await waitFor(() => expect(result.current.loading).toBe(false))
  await act(async () => { expect(await result.current.skipQuestion()).toBe(false) })
  expect(result.current.interview?.revision).toBe(0)
  await act(async () => { expect(await result.current.skipQuestion()).toBe(true) })
  expect(result.current.interview?.status).toBe('completed')
  expect(result.current.interview?.questions[0].skipped).toBe(true)
  expect(crypto.randomUUID).toHaveBeenCalledOnce()
})

it('reconciles the original skip when live progression advances after a lost response', async () => {
  const key = '11111111-1111-4111-8111-111111111111'
  vi.spyOn(crypto, 'randomUUID').mockReturnValue(key)
  const advanced = { ...snapshot, revision: 1, currentQuestionPosition: 1, questions: [
    {...snapshot.questions[0], skipped: true}, {...snapshot.questions[0], id: 'next', position: 1, skipped: false},
  ] }
  const request = { query: SKIP_QUESTION, variables: { input: { interviewId: 'session', questionId: 'question', expectedRevision: 0, submissionKey: key } } }
  const mocks = [
    { request: query, result: { data: { interviewSession: snapshot } } },
    { request: { query: INTERVIEW_UPDATED, variables: { id: 'session' } }, delay: 250, result: { data: { interviewSessionUpdated: advanced } } },
    { request, error: new Error('Connection lost') },
    { request, result: { data: { skipInterviewQuestion: { __typename: 'SkipInterviewQuestionPayload', errors: [], interview: advanced } } } },
  ]
  const { result } = renderHook(() => useInterviewSession('session', 'owner'), { wrapper: ({ children }) => <MockedProvider mocks={mocks}>{children}</MockedProvider> })
  await waitFor(() => expect(result.current.loading).toBe(false))
  await act(async () => { expect(await result.current.skipQuestion()).toBe(false) })
  await waitFor(() => expect(result.current.interview?.revision).toBe(1))
  expect(result.current.skipPending).toBe(true)
  await act(async () => { expect(await result.current.answerText('Do not submit while unresolved')).toBe(false) })
  await act(async () => { expect(await result.current.skipQuestion()).toBe(true) })
  expect(result.current.skipPending).toBe(false)
  expect(result.current.interview?.currentQuestionPosition).toBe(1)
  expect(crypto.randomUUID).toHaveBeenCalledOnce()
})

it('preserves a plan-ended retry refusal and clears it after a successful retry', async () => {
  sessionStorage.clear()
  const request = { query: RETRY_OPERATION, variables: { input: { interviewId: 'session', operationId: 'operation' } } }
  const { result } = mount([
    { request: query, result: { data: { interviewSession: snapshot } } },
    { request, result: { data: { retryInterviewOperation: { __typename: 'RetryInterviewOperationPayload', interview: null, errors: ['Subscribe to continue.'], errorCode: 'PLAN_ENDED' } } } },
    { request, result: { data: { retryInterviewOperation: { __typename: 'RetryInterviewOperationPayload', interview: snapshot, errors: [], errorCode: null } } } },
  ])
  await waitFor(() => expect(result.current.loading).toBe(false))
  await act(() => result.current.retryOperation('operation'))
  expect(result.current.errorCode).toBe('PLAN_ENDED')
  await act(() => result.current.retryOperation('operation'))
  expect(result.current.errorCode).toBeNull()
  expect(result.current.error).toBeNull()
})

it('gives slow connections time to upload a full two-minute recording', () => {
  expect(recordingUploadTimeout(3)).toBe(60_000)
  // A two-minute answer at 128 kbps is about 1.9 MB.
  expect(recordingUploadTimeout(1_920_000)).toBe(120_000)
  expect(recordingUploadTimeout(10 * 1024 * 1024)).toBe(656_000)
})

it('explains a timed-out recording upload and keeps the recording for another try', async () => {
  sessionStorage.clear()
  const put = vi.fn().mockRejectedValue(new DOMException('signal timed out', 'TimeoutError'))
  vi.stubGlobal('fetch', put)
  const { result } = mount([
    { request: query, result: { data: { interviewSession: snapshot } } },
    { request: { query: AUTHORIZE_RECORDING, variables: { input: { interviewId: 'session', questionId: 'question', expectedRevision: 0, contentType: 'audio/webm', byteSize: 3, checksum: 'kAFQmDzST7DWlj99KOF/cg==' } } }, result: { data: { authorizeInterviewRecording: { __typename: 'AuthorizeInterviewRecordingPayload', errors: [], upload: { __typename: 'InterviewRecordingUpload', mediaId: 'recording', uploadUrl: 'https://storage.test/upload', headers: { 'Content-Type': 'audio/webm' }, expiresIn: 60 } } } } },
  ])
  await waitFor(() => expect(result.current.loading).toBe(false))
  await act(async () => expect(await result.current.transcribeRecording(new Blob(['abc'], { type: 'audio/webm' }))).toBeNull())
  expect(result.current.error).toBe('Uploading your recording took too long. Check your connection, then choose Transcribe recording again.')
})
