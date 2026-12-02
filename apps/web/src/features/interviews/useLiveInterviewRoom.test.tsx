/** Checks the live room adapter's wiring against a stand-in for the LiveKit SDK (no network). */
import { act, renderHook, waitFor } from '@testing-library/react'
import { MockedProvider } from '@apollo/client/testing/react'
import type { MockLink } from '@apollo/client/testing'
import type { ReactNode } from 'react'
import { beforeEach, expect, it, vi } from 'vitest'
import { END_LIVE_INTERVIEW, JOIN_LIVE_INTERVIEW } from './interviewOperations'
import { useLiveInterviewRoom } from './useLiveInterviewRoom'

type TextHandler = (reader: AsyncIterable<string> & { info: { id: string; attributes?: Record<string, string> } }, participant: { identity: string }) => void
type FakeRoom = { handlers: Map<string, (...values: unknown[]) => void>; textHandlers: Map<string, TextHandler>; connect: ReturnType<typeof vi.fn>; disconnect: ReturnType<typeof vi.fn>; setMicrophoneEnabled: ReturnType<typeof vi.fn>; setAttributes: ReturnType<typeof vi.fn>; state: string; startAudio: ReturnType<typeof vi.fn>; canPlaybackAudio: boolean; performRpc: ReturnType<typeof vi.fn>; remoteParticipants: Map<string, unknown> }
const { rooms, analysers } = vi.hoisted(() => ({ rooms: [] as FakeRoom[], analysers: [] as { track: unknown; calculateVolume: ReturnType<typeof vi.fn>; cleanup: ReturnType<typeof vi.fn> }[] }))
vi.mock('livekit-client', () => {
  class Room {
    handlers = new Map<string, (...values: unknown[]) => void>()
    textHandlers = new Map<string, TextHandler>()
    connect = vi.fn().mockResolvedValue(undefined)
    disconnect = vi.fn().mockResolvedValue(undefined)
    setMicrophoneEnabled = vi.fn().mockResolvedValue(undefined)
    performRpc = vi.fn().mockResolvedValue('ended')
    setAttributes = vi.fn().mockResolvedValue(undefined)
    startAudio = vi.fn().mockResolvedValue(undefined)
    canPlaybackAudio = true
    state = 'disconnected'
    remoteParticipants = new Map()
    localParticipant = { identity: 'user-owner', setMicrophoneEnabled: this.setMicrophoneEnabled, performRpc: this.performRpc, setAttributes: this.setAttributes }
    constructor() { rooms.push(this); this.connect.mockImplementation(async () => { this.state = 'connected' }) }
    on(event: string, handler: (...values: unknown[]) => void) { this.handlers.set(event, handler); return this }
    registerTextStreamHandler(topic: string, handler: TextHandler) { this.textHandlers.set(topic, handler) }
  }
  function createAudioAnalyser(track: unknown) {
    const analyser = { track, calculateVolume: vi.fn(() => 0.3), cleanup: vi.fn().mockResolvedValue(undefined), analyser: { context: { state: 'running' } } }
    analysers.push(analyser)
    return analyser
  }
  return { Room, createAudioAnalyser, ConnectionState: { Connected: 'connected' }, RoomEvent: { ParticipantConnected: 'participantConnected', ParticipantDisconnected: 'participantDisconnected', ParticipantAttributesChanged: 'participantAttributesChanged', ActiveSpeakersChanged: 'activeSpeakersChanged', TrackSubscribed: 'trackSubscribed', TrackUnsubscribed: 'trackUnsubscribed', AudioPlaybackStatusChanged: 'audioPlaybackChanged', Disconnected: 'disconnected', Reconnecting: 'reconnecting', Reconnected: 'reconnected' }, Track: { Kind: { Audio: 'audio' } } }
})

/** A text stream that yields its chunks, like a LiveKit transcription segment. */
function textStream(segmentId: string, chunks: string[]) {
  return { info: { id: `stream-${segmentId}-${chunks.join('')}`, attributes: { 'lk.segment_id': segmentId } },
    async *[Symbol.asyncIterator]() { for (const chunk of chunks) yield chunk } }
}

function joinMock(payload: Record<string, unknown>): MockLink.MockedResponse {
  return { request: { query: JOIN_LIVE_INTERVIEW, variables: { interviewId: 'session' } }, result: { data: { joinLiveInterview: {
    __typename: 'JoinLiveInterviewPayload', url: null, token: null, roomName: null, expiresAt: null, interview: null, errors: [], errorCode: null, ...payload } } } }
}
function render(mock: MockLink.MockedResponse, ...more: MockLink.MockedResponse[]) {
  const wrapper = ({ children }: { children: ReactNode }) => <MockedProvider mocks={[mock, ...more]}>{children}</MockedProvider>
  return renderHook(({ silence }: { silence: number }) => useLiveInterviewRoom('session', silence), { wrapper, initialProps: { silence: 2.5 } })
}

beforeEach(() => { rooms.length = 0; analysers.length = 0 })

it('joins through Rails, connects with the token, enables the microphone and notices the agent', async () => {
  const view = render(joinMock({ url: 'wss://live.test', token: 'join-token', roomName: 'room', expiresAt: '2099-01-01T00:00:00Z' }))
  expect(view.result.current.status).toBe('joining')
  await waitFor(() => expect(view.result.current.status).toBe('connected'))
  const room = rooms.at(-1)!
  expect(room.connect).toHaveBeenCalledWith('wss://live.test', 'join-token')
  expect(room.setMicrophoneEnabled).toHaveBeenCalledWith(true)
  expect(view.result.current.agentJoined).toBe(false)
  act(() => room.handlers.get('participantConnected')!({ isAgent: false, attributes: {} }))
  expect(view.result.current.agentJoined).toBe(false)
  act(() => room.handlers.get('participantConnected')!({ isAgent: true, attributes: {} }))
  expect(view.result.current.agentJoined).toBe(true)
  view.unmount()
  expect(room.disconnect).toHaveBeenCalled()
})

it('clears the joined interviewer and its progress when the agent participant leaves', async () => {
  const { view, room } = await connectedRoom()
  const agent = { isAgent: true, attributes: { 'cd.question_position': '1', 'cd.question_total': '5', 'cd.phase': 'menu', 'cd.menu_offered': 'true' } }
  act(() => room.handlers.get('participantConnected')!(agent))
  expect(view.result.current).toMatchObject({ agentJoined: true, agentLeft: false })
  act(() => room.handlers.get('participantDisconnected')!({ isAgent: false, attributes: {} }))
  expect(view.result.current.agentJoined).toBe(true)
  act(() => room.handlers.get('participantDisconnected')!(agent))
  expect(view.result.current).toMatchObject({ agentJoined: false, agentLeft: true })
  expect(view.result.current.progress).toEqual({ questionPosition: null, questionTotal: null, phase: null, stateSeq: null, menuOffered: false, secondsLeft: null, timeWarning: false, answerHeard: false })
  act(() => room.handlers.get('participantConnected')!(agent))
  expect(view.result.current).toMatchObject({ agentJoined: true, agentLeft: false })
})

it('fails with the Rails refusal without connecting', async () => {
  const view = render(joinMock({ errors: ['This interview is not a live interview'] }))
  await waitFor(() => expect(view.result.current).toMatchObject({ status: 'failed', error: 'This interview is not a live interview' }))
  expect(rooms.every((room) => !room.connect.mock.calls.length)).toBe(true)
  expect(view.result.current.roomOpened).toBe(false) // Rails opened no room, so there is none to end
})

it('remembers that Rails opened the room once it signed a join token', async () => {
  const view = render(joinMock({ url: 'wss://live.test', token: 'join-token', roomName: 'room', expiresAt: '2099-01-01T00:00:00Z' }))
  expect(view.result.current.roomOpened).toBe(false)
  await waitFor(() => expect(view.result.current.status).toBe('connected'))
  expect(view.result.current.roomOpened).toBe(true)
})

async function connectedRoom(...more: MockLink.MockedResponse[]) {
  const view = render(joinMock({ url: 'wss://live.test', token: 'join-token', roomName: 'room', expiresAt: '2099-01-01T00:00:00Z' }), ...more)
  await waitFor(() => expect(view.result.current.status).toBe('connected'))
  return { view, room: rooms.at(-1)! }
}

it('shows captions for both sides, replacing interim text with the final text per segment', async () => {
  const { view, room } = await connectedRoom()
  const transcription = room.textHandlers.get('lk.transcription')!
  await act(async () => { transcription(textStream('agent-1', ['Hello, ', 'welcome. ', 'Tell me about a project.']), { identity: 'agent-xyz' }) })
  await act(async () => { transcription(textStream('user-1', ['I worked']), { identity: 'user-owner' }) })
  await act(async () => { transcription(textStream('user-1', ['I worked on a lab system.']), { identity: 'user-owner' }) })
  expect(view.result.current.captions).toEqual([
    { id: 'agent-1', speaker: 'interviewer', text: 'Hello, welcome. Tell me about a project.' },
    { id: 'user-1', speaker: 'candidate', text: 'I worked on a lab system.' },
  ])
})

it('reads question progress and phase from the agent participant attributes', async () => {
  const { view, room } = await connectedRoom()
  expect(view.result.current.progress).toEqual({ questionPosition: null, questionTotal: null, phase: null, stateSeq: null, menuOffered: false, secondsLeft: null, timeWarning: false, answerHeard: false })
  const agent = { isAgent: true, attributes: { 'cd.question_position': '0', 'cd.question_total': '5', 'cd.phase': 'asking', 'cd.menu_offered': 'false',
    'cd.seconds_left': '1500', 'cd.time_warning': 'false' } }
  act(() => room.handlers.get('participantConnected')!(agent))
  expect(view.result.current.progress).toEqual({ questionPosition: 0, questionTotal: 5, phase: 'asking', stateSeq: null, menuOffered: false, secondsLeft: 1500, timeWarning: false, answerHeard: false })
  act(() => room.handlers.get('participantAttributesChanged')!({ 'cd.phase': 'answering' }, { ...agent, attributes: { ...agent.attributes, 'cd.phase': 'answering' } }))
  expect(view.result.current.progress.phase).toBe('answering')
  act(() => room.handlers.get('participantAttributesChanged')!({ 'cd.phase': 'x' }, { isAgent: false, attributes: { 'cd.phase': 'x' } }))
  expect(view.result.current.progress.phase).toBe('answering')
})

it('mutes and unmutes the microphone', async () => {
  const { view, room } = await connectedRoom()
  expect(view.result.current.muted).toBe(false)
  await act(() => view.result.current.mute(true))
  expect(room.setMicrophoneEnabled).toHaveBeenLastCalledWith(false)
  expect(view.result.current.muted).toBe(true)
  await act(() => view.result.current.mute(false))
  expect(room.setMicrophoneEnabled).toHaveBeenLastCalledWith(true)
  expect(view.result.current.muted).toBe(false)
})

function endMock(errors: string[] = []) {
  const result = vi.fn(() => ({ data: { endLiveInterview: { __typename: 'EndLiveInterviewPayload', interview: null, errors, errorCode: null } } }))
  return { mock: { request: { query: END_LIVE_INTERVIEW, variables: { interviewId: 'session' } }, result } as MockLink.MockedResponse, result }
}
const agent = { identity: 'agent-1', isAgent: true, attributes: {} }

it('ends through the agent with the end option, then confirms the outcome with Rails', async () => {
  const end = endMock()
  const { view, room } = await connectedRoom(end.mock)
  room.remoteParticipants.set(agent.identity, agent)
  let ended = false
  await act(async () => { ended = await view.result.current.end() })
  expect(ended).toBe(true)
  expect(room.performRpc).toHaveBeenCalledWith(expect.objectContaining({ destinationIdentity: 'agent-1', method: 'interview.choose', payload: JSON.stringify({ option: 'end' }) }))
  expect(end.result).toHaveBeenCalledOnce()
  expect(view.result.current).toMatchObject({ ending: false, endError: null })
})

it('falls back to Rails at once when the agent refuses or is gone, and waits out the agent’s finish otherwise', async () => {
  const refused = endMock()
  const first = await connectedRoom(refused.mock)
  first.room.remoteParticipants.set(agent.identity, agent)
  first.room.performRpc.mockRejectedValue(new Error('Application error'))
  await act(async () => { await first.view.result.current.end() })
  expect(refused.result).toHaveBeenCalledOnce()
  first.view.unmount()

  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    const slow = endMock()
    const second = await connectedRoom(slow.mock)
    second.room.remoteParticipants.set(agent.identity, agent)
    second.room.performRpc.mockReturnValue(new Promise(() => {}))
    let ending: Promise<boolean> = Promise.resolve(false)
    act(() => { ending = second.view.result.current.end() })
    expect(second.view.result.current.ending).toBe(true)
    expect(second.room.performRpc).toHaveBeenCalledWith(expect.objectContaining({ responseTimeout: 35_000 }))
    // The agent may still be delivering the last answer and its finish (up to 30 s): keep waiting.
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
    expect(slow.result).not.toHaveBeenCalled()
    expect(second.view.result.current.ending).toBe(true)
    await act(async () => { await vi.advanceTimersByTimeAsync(5_000) })
    await act(async () => { await ending })
    expect(slow.result).toHaveBeenCalledOnce()
    second.view.unmount()
  } finally { vi.useRealTimers() }

  const alone = endMock()
  const third = await connectedRoom(alone.mock)
  await act(async () => { await third.view.result.current.end() })
  expect(third.room.performRpc).not.toHaveBeenCalled()
  expect(alone.result).toHaveBeenCalledOnce()
})

it('reports a Rails refusal to end', async () => {
  const end = endMock(['Interview expired'])
  const { view } = await connectedRoom(end.mock)
  let ended = true
  await act(async () => { ended = await view.result.current.end() })
  expect(ended).toBe(false)
  expect(view.result.current).toMatchObject({ ending: false, endError: 'Interview expired' })
})

it('reads whether the agent offers the coaching menu', async () => {
  const { view, room } = await connectedRoom()
  act(() => room.handlers.get('participantConnected')!({ isAgent: true, attributes: { 'cd.phase': 'menu', 'cd.menu_offered': 'true' } }))
  expect(view.result.current.progress).toMatchObject({ phase: 'menu', menuOffered: true })
  act(() => room.handlers.get('participantAttributesChanged')!({}, { isAgent: true, attributes: { 'cd.phase': 'asking', 'cd.menu_offered': 'false' } }))
  expect(view.result.current.progress.menuOffered).toBe(false)
})

it('sends a menu choice to the agent and reports a failed choice', async () => {
  const { view, room } = await connectedRoom()
  room.remoteParticipants.set(agent.identity, agent)
  act(() => room.handlers.get('participantConnected')!({ ...agent, attributes: { 'cd.question_position': '0', 'cd.phase': 'menu', 'cd.state_seq': '6', 'cd.menu_offered': 'true' } }))
  room.performRpc.mockResolvedValue('accepted')
  let sent = false
  await act(async () => { sent = await view.result.current.choose('retry') })
  expect(sent).toBe(true)
  expect(room.performRpc).toHaveBeenCalledWith(expect.objectContaining({ destinationIdentity: 'agent-1', method: 'interview.choose', payload: JSON.stringify({ option: 'retry', state_seq: 6 }) }))
  expect(view.result.current).toMatchObject({ choosing: false, chooseError: null })

  room.performRpc.mockRejectedValue(new Error('Application error'))
  await act(async () => { sent = await view.result.current.choose('next') })
  expect(sent).toBe(false)
  expect(view.result.current).toMatchObject({ choosing: false, chooseError: 'Your interviewer didn’t get that choice. Try again or say it out loud.' })
  room.performRpc.mockResolvedValue('accepted')
  await act(async () => { await view.result.current.choose('next') })
  expect(view.result.current.chooseError).toBeNull()
})

it('echoes the room state a button was shown in, and takes a stale click quietly', async () => {
  // The candidate said "move on" while clicking Move on: the agent already advanced and answers
  // "ignored" for the click it got for question 1's menu. That is no failure to show.
  const { view, room } = await connectedRoom()
  room.remoteParticipants.set(agent.identity, agent)
  act(() => room.handlers.get('participantConnected')!({ ...agent, attributes: { 'cd.question_position': '0', 'cd.phase': 'menu', 'cd.state_seq': '6', 'cd.menu_offered': 'true' } }))
  room.performRpc.mockResolvedValue('ignored')
  let sent = false
  await act(async () => { sent = await view.result.current.choose('next') })
  expect(room.performRpc).toHaveBeenLastCalledWith(expect.objectContaining({ payload: JSON.stringify({ option: 'next', state_seq: 6 }) }))
  expect(sent).toBe(true)
  expect(view.result.current).toMatchObject({ choosing: false, chooseError: null })
  act(() => room.handlers.get('participantAttributesChanged')!({}, { ...agent, attributes: { 'cd.question_position': '1', 'cd.phase': 'answering', 'cd.state_seq': '8', 'cd.menu_offered': 'false' } }))
  await act(async () => { await view.result.current.choose('feedback') })
  expect(room.performRpc).toHaveBeenLastCalledWith(expect.objectContaining({ payload: JSON.stringify({ option: 'feedback', state_seq: 8 }) }))
})

it('reports a choice made while the interviewer is not in the room', async () => {
  const { view } = await connectedRoom()
  await act(async () => { await view.result.current.choose('feedback') })
  expect(view.result.current.chooseError).toMatch(/didn’t get that choice/)
})

it('reads the counted time left and the time warning from the agent', async () => {
  const { view, room } = await connectedRoom()
  act(() => room.handlers.get('participantConnected')!({ isAgent: true, attributes: { 'cd.seconds_left': '118', 'cd.time_warning': 'true' } }))
  expect(view.result.current.progress).toMatchObject({ secondsLeft: 118, timeWarning: true })
  act(() => room.handlers.get('participantAttributesChanged')!({}, { isAgent: true, attributes: { 'cd.seconds_left': 'soon' } }))
  expect(view.result.current.progress).toMatchObject({ secondsLeft: null, timeWarning: false })
})

it('shows reconnecting while LiveKit retries and connected again once it is back', async () => {
  const { view, room } = await connectedRoom()
  act(() => room.handlers.get('reconnecting')!())
  expect(view.result.current.status).toBe('reconnecting')
  act(() => room.handlers.get('reconnected')!())
  expect(view.result.current.status).toBe('connected')
})

it('rejoins the same room through Rails after the connection dropped', async () => {
  const rejoin = joinMock({ url: 'wss://live.test', token: 'fresh-token', roomName: 'room', expiresAt: '2099-01-01T00:00:00Z' })
  const { view, room } = await connectedRoom(rejoin)
  act(() => room.handlers.get('participantConnected')!({ isAgent: true, attributes: {} }))
  act(() => room.handlers.get('disconnected')!())
  expect(view.result.current).toMatchObject({ status: 'disconnected', agentJoined: false })
  await act(async () => { await view.result.current.rejoin() })
  await waitFor(() => expect(view.result.current.status).toBe('connected'))
  expect(room.connect).toHaveBeenLastCalledWith('wss://live.test', 'fresh-token')
  expect(room.setMicrophoneEnabled).toHaveBeenLastCalledWith(true)
})

it('keeps a muted microphone muted after a rejoin', async () => {
  const rejoin = joinMock({ url: 'wss://live.test', token: 'fresh-token', roomName: 'room', expiresAt: '2099-01-01T00:00:00Z' })
  const { view, room } = await connectedRoom(rejoin)
  await act(() => view.result.current.mute(true))
  act(() => room.handlers.get('disconnected')!())
  await act(async () => { await view.result.current.rejoin() })
  await waitFor(() => expect(view.result.current.status).toBe('connected'))
  expect(room.setMicrophoneEnabled).toHaveBeenLastCalledWith(false)
  expect(view.result.current.muted).toBe(true)
})

it('stays disconnected with the reason when Rails refuses the rejoin', async () => {
  const { view, room } = await connectedRoom(joinMock({ errors: ['Interview has ended'] }))
  act(() => room.handlers.get('disconnected')!())
  await act(async () => { await view.result.current.rejoin() })
  expect(view.result.current).toMatchObject({ status: 'disconnected', error: 'Interview has ended' })
})

// docs/architecture/interview-sessions.md ("Room contract") lists these literals; the agent's test
// (services/ai/tests/test_live_interview_agent.py) checks the same ones.
it('reads the documented cd.* attributes and sends each documented interview.choose option', async () => {
  const { view, room } = await connectedRoom()
  act(() => room.handlers.get('participantConnected')!({ ...agent, attributes: { 'cd.question_position': '2', 'cd.question_total': '6', 'cd.phase': 'menu',
    'cd.state_seq': '11', 'cd.menu_offered': 'true', 'cd.seconds_left': '90', 'cd.time_warning': 'true', 'cd.answer_heard': 'true' } }))
  expect(view.result.current.progress).toEqual({ questionPosition: 2, questionTotal: 6, phase: 'menu', stateSeq: 11, menuOffered: true, secondsLeft: 90, timeWarning: true, answerHeard: true })
  room.remoteParticipants.set(agent.identity, agent)
  for (const option of ['retry', 'next', 'feedback'] as const) {
    await act(async () => { await view.result.current.choose(option) })
    expect(room.performRpc).toHaveBeenLastCalledWith(expect.objectContaining({ method: 'interview.choose', payload: JSON.stringify({ option, state_seq: 11 }) }))
  }
})

it('the room tells the interviewer the silence length when it connects and when it changes', async () => {
  const { result, rerender } = render(joinMock({ url: 'wss://live.example', token: 'jwt', roomName: 'room' }))
  await waitFor(() => expect(result.current.status).toBe('connected'))
  const room = rooms[0]
  expect(room.setAttributes).toHaveBeenLastCalledWith({ 'cd.silence_seconds': '2.5' })
  rerender({ silence: 4 })
  expect(room.setAttributes).toHaveBeenLastCalledWith({ 'cd.silence_seconds': '4' })
  rerender({ silence: 4 })
  expect(room.setAttributes).toHaveBeenCalledTimes(2)
})


it('recovers blocked audio playback explicitly and keeps a failed attempt retryable', async () => {
  const { view, room } = await connectedRoom()
  expect(view.result.current.audioBlocked).toBe(false)
  act(() => room.handlers.get('audioPlaybackChanged')!(false))
  expect(view.result.current.audioBlocked).toBe(true)
  room.startAudio.mockRejectedValueOnce(new Error('NotAllowedError'))
  await act(() => view.result.current.enableAudio())
  expect(view.result.current.audioBlocked).toBe(true)
  expect(view.result.current.audioError).toContain('try again')
  let enabling: Promise<void>
  act(() => {
    enabling = view.result.current.enableAudio()
    // Playback starts in the gesture's call stack, before any await.
    expect(room.startAudio).toHaveBeenCalledTimes(2)
  })
  await act(() => enabling!)
  expect(view.result.current).toMatchObject({ audioBlocked: false, audioError: null })
  act(() => room.handlers.get('audioPlaybackChanged')!(false))
  act(() => room.handlers.get('audioPlaybackChanged')!(true))
  expect(view.result.current.audioBlocked).toBe(false)
})

it('detects audio already blocked when reconnecting with the microphone muted', async () => {
  const { view, room } = await connectedRoom(joinMock({ url: 'wss://live.test', token: 'fresh-token' }))
  await act(() => view.result.current.mute(true))
  act(() => room.handlers.get('disconnected')!())
  room.canPlaybackAudio = false
  await act(() => view.result.current.rejoin())
  expect(room.setMicrophoneEnabled).toHaveBeenLastCalledWith(false)
  expect(view.result.current.audioBlocked).toBe(true)
  await act(() => view.result.current.enableAudio())
  expect(room.startAudio).toHaveBeenCalledOnce()
  expect(view.result.current.audioBlocked).toBe(false)
})

it('reports when the interviewer speaks and measures only the interviewer\'s voice for the drawn face', async () => {
  const { view, room } = await connectedRoom()
  expect(view.result.current.interviewerVoiceLevel()).toBe(0)
  act(() => room.handlers.get('activeSpeakersChanged')!([{ isAgent: false }]))
  expect(view.result.current.interviewerSpeaking).toBe(false)
  act(() => room.handlers.get('activeSpeakersChanged')!([{ isAgent: true }]))
  expect(view.result.current.interviewerSpeaking).toBe(true)
  const attach = () => document.createElement('audio')
  const candidateTrack = { kind: 'audio', attach }
  act(() => room.handlers.get('trackSubscribed')!(candidateTrack, {}, { isAgent: false }))
  expect(analysers).toHaveLength(0)
  const interviewerTrack = { kind: 'audio', attach }
  act(() => room.handlers.get('trackSubscribed')!(interviewerTrack, {}, { isAgent: true }))
  expect(analysers.map((analyser) => analyser.track)).toEqual([interviewerTrack])
  expect(view.result.current.interviewerVoiceLevel()).toBe(0.3)
  act(() => room.handlers.get('trackUnsubscribed')!(interviewerTrack, {}, { isAgent: true }))
  expect(analysers[0].cleanup).toHaveBeenCalled()
  expect(view.result.current.interviewerVoiceLevel()).toBe(0)
  act(() => room.handlers.get('participantDisconnected')!({ isAgent: true, attributes: {} }))
  expect(view.result.current.interviewerSpeaking).toBe(false)
})
