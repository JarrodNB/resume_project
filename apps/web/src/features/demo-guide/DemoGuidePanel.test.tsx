/** Checks the demo voice guide's panel and room wiring in the app shell against a stand-in for the LiveKit SDK (no network),
 * including the AI work updates pages send the guide. */
import { StrictMode, useState } from 'react'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MockedProvider } from '@apollo/client/testing/react'
import type { MockLink } from '@apollo/client/testing'
import { createMemoryRouter, RouterProvider, useBlocker } from 'react-router'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { AppLayout } from '@/components/AppLayout'
import { AuthContext, type AuthContextValue } from '@/features/auth/authContext'
import { END_DEMO_GUIDE, JOIN_DEMO_GUIDE } from './demoGuideOperations'
import { requestGuideAutoStart } from './guideAutoStart'
import { UNSAVED_CHANGES_ERROR } from './guideTools'
import { DEMO_GUIDE_AGENT_WAIT_MS, DEMO_GUIDE_PAUSE_ENDED_MESSAGE } from './useDemoGuideRoom'
import { useGuideWorkStatus } from './useGuideWork'

vi.mock('@/features/ai-tasks/TaskNotifications', () => ({ TaskNotifications: () => null }))
// jsdom can't make a trusted click, so a test click marked `visitorsOwn` stands in for one.
vi.mock('./guideTakeOver', async (importOriginal) => {
  const original = await importOriginal<typeof import('./guideTakeOver')>()
  return { ...original, isTakeOverClick: (event: MouseEvent) =>
    original.isTakeOverClick({ isTrusted: Reflect.get(event, 'visitorsOwn') === true, target: event.target }) }
})

type RpcHandler = (data: { requestId: string; callerIdentity: string; payload: string; responseTimeout: number }) => Promise<string>
type TextHandler = (reader: AsyncIterable<string> & { info: { id: string; attributes?: Record<string, string> } }, participant: { identity: string }) => void
interface FakeRoom {
  handlers: Map<string, (...values: unknown[]) => void>; textHandlers: Map<string, TextHandler>; rpc: Map<string, RpcHandler>
  connect: ReturnType<typeof vi.fn>; disconnect: ReturnType<typeof vi.fn>; setMicrophoneEnabled: ReturnType<typeof vi.fn>; startAudio: ReturnType<typeof vi.fn>
  performRpc: ReturnType<typeof vi.fn>; canPlaybackAudio: boolean; remoteParticipants: Map<string, { identity: string; isAgent: boolean }>
}
const { rooms, prepareRoom } = vi.hoisted(() => ({ rooms: [] as FakeRoom[], prepareRoom: { next: null as ((room: FakeRoom) => void) | null } }))
vi.mock('livekit-client', () => {
  class Room {
    handlers = new Map<string, (...values: unknown[]) => void>()
    textHandlers = new Map<string, TextHandler>()
    rpc = new Map<string, RpcHandler>()
    connect = vi.fn().mockResolvedValue(undefined)
    disconnect = vi.fn().mockResolvedValue(undefined)
    setMicrophoneEnabled = vi.fn().mockResolvedValue(undefined)
    startAudio = vi.fn().mockResolvedValue(undefined)
    performRpc = vi.fn().mockResolvedValue('{"ok":true}')
    canPlaybackAudio = true
    remoteParticipants = new Map()
    localParticipant = { identity: 'demo-visitor-1', setMicrophoneEnabled: this.setMicrophoneEnabled, performRpc: this.performRpc }
    constructor() { rooms.push(this); prepareRoom.next?.(this as unknown as FakeRoom) }
    on(event: string, handler: (...values: unknown[]) => void) { this.handlers.set(event, handler); return this }
    registerTextStreamHandler(topic: string, handler: TextHandler) { this.textHandlers.set(topic, handler) }
    registerRpcMethod(method: string, handler: RpcHandler) { this.rpc.set(method, handler) }
  }
  return { Room, RoomEvent: { ParticipantConnected: 'participantConnected', ParticipantDisconnected: 'participantDisconnected', ParticipantAttributesChanged: 'participantAttributesChanged', TrackSubscribed: 'trackSubscribed',
    AudioPlaybackStatusChanged: 'audioPlaybackChanged', Disconnected: 'disconnected', Reconnecting: 'reconnecting', Reconnected: 'reconnected' }, Track: { Kind: { Audio: 'audio' } },
    DisconnectReason: { UNKNOWN_REASON: 0, CLIENT_INITIATED: 1, DUPLICATE_IDENTITY: 2, SERVER_SHUTDOWN: 3 } }
})

const DEMO_EXPIRY = '2026-12-05T12:00:00Z'
const GUIDE = { identity: 'agent-guide', isAgent: true }

function session(demoExpiresAt: string | null): AuthContextValue {
  return {
    user: { id: '1', email: 'demo-1@demo.invalid', name: null, demoExpiresAt },
    csrfToken: 'csrf', taskOutcomeCursor: '0',
    signIn: vi.fn(), startDemo: vi.fn(), signUp: vi.fn(), signOut: vi.fn(), expireSession: vi.fn(), signedOut: false, demoEnded: false,
  }
}

function joinMock(payload: Record<string, unknown>): MockLink.MockedResponse {
  return { request: { query: JOIN_DEMO_GUIDE }, result: { data: { joinDemoGuide: {
    __typename: 'JoinDemoGuidePayload', livekitUrl: null, token: null, connectionId: null, errors: [], errorCode: null, ...payload } } } }
}
const JOINED = joinMock({ livekitUrl: 'wss://guide.test', token: 'guide-token', connectionId: '42' })
function endMock(log?: string[]) {
  const result = vi.fn(() => (log?.push('end'), { data: { endDemoGuide: { __typename: 'EndDemoGuidePayload', errors: [], errorCode: null } } }))
  return { mock: { request: { query: END_DEMO_GUIDE, variables: { connectionId: '42' } }, result, maxUsageCount: 5 } as MockLink.MockedResponse, result }
}

function renderShell(mocks: MockLink.MockedResponse[], demoExpiresAt: string | null = DEMO_EXPIRY, strict = false) {
  const router = createMemoryRouter([{ element: <AppLayout />, children: [
    { path: '/', element: <><p>Home page</p><button type="button">Open a job</button></> },
    { path: '/library', element: <p>Library page</p> },
    { path: '/jobs', element: <p>Jobs page</p> },
    { path: '/editing', element: <EditingPage /> },
    { path: '/writing', element: <WritingPage /> },
  ] }], { initialEntries: ['/'] })
  const app = <AuthContext value={session(demoExpiresAt)}><MockedProvider mocks={mocks}><RouterProvider router={router} /></MockedProvider></AuthContext>
  const view = render(strict ? <StrictMode>{app}</StrictMode> : app)
  return { router, ...view }
}

/** A page whose unsaved changes warning stops every move, like the resume editor's. */
function EditingPage() {
  useBlocker(true)
  return <p>Editing page</p>
}

/** A page writing a resume draft, which it reports like the real resume page. */
function WritingPage() {
  const [done, setDone] = useState(false)
  useGuideWorkStatus('tailor_resume', done ? 'completed' : 'started')
  return <button type="button" onClick={() => setDone(true)}>Finish the draft</button>
}

async function startTour(...more: MockLink.MockedResponse[]) {
  // Unmounting at the end of a test ends the tour, so Rails always has an answer for that.
  const shell = renderShell([JOINED, ...more, endMock().mock])
  await userEvent.click(await screen.findByRole('button', { name: 'Start the guided tour' }))
  await waitFor(() => expect(rooms.at(-1)?.connect).toHaveBeenCalled())
  await screen.findByText('Waiting for your guide…')
  return { ...shell, room: rooms.at(-1)! }
}

function callRpc(room: FakeRoom, method: string, payload: unknown, callerIdentity = GUIDE.identity) {
  return room.rpc.get(method)!({ requestId: 'r1', callerIdentity, payload: JSON.stringify(payload), responseTimeout: 10_000 }).then((text) => JSON.parse(text))
}

beforeEach(() => { rooms.length = 0; prepareRoom.next = null; sessionStorage.clear() })
afterEach(() => { vi.useRealTimers(); Reflect.deleteProperty(navigator, 'getAutoplayPolicy') })

function stubSoundAllowed(allowed: boolean) {
  Object.defineProperty(navigator, 'getAutoplayPolicy', { configurable: true, value: () => (allowed ? 'allowed' : 'allowed-muted') })
}

it('starts the tour on its own right after a demo link opens and tells the guide sound is on', async () => {
  stubSoundAllowed(true)
  requestGuideAutoStart()
  renderShell([JOINED, endMock().mock])
  await waitFor(() => expect(rooms).toHaveLength(1))
  const room = rooms[0]
  expect(await screen.findByText('Waiting for your guide…')).toBeVisible()
  expect(sessionStorage.length).toBe(0)
  room.remoteParticipants.set(GUIDE.identity, GUIDE)
  act(() => room.handlers.get('participantConnected')!(GUIDE))
  await waitFor(() => expect(room.performRpc).toHaveBeenCalledWith({ destinationIdentity: GUIDE.identity, method: 'guide.sound_on', payload: '' }))
})

it('starts under React StrictMode, whose double mount must not cancel the start', async () => {
  stubSoundAllowed(true)
  requestGuideAutoStart()
  renderShell([JOINED, endMock().mock], DEMO_EXPIRY, true)
  expect(await screen.findByText('Waiting for your guide…')).toBeVisible()
  expect(rooms).toHaveLength(1)
})

it('connects at once and asks for a click in a dialog before the guide speaks when the browser blocks sound', async () => {
  stubSoundAllowed(false)
  requestGuideAutoStart()
  renderShell([JOINED, endMock().mock])
  await waitFor(() => expect(rooms).toHaveLength(1))
  const room = rooms[0]
  const dialog = await screen.findByRole('dialog', { name: 'Your voice guide is ready' })
  expect(dialog).toBeVisible()
  room.remoteParticipants.set(GUIDE.identity, GUIDE)
  act(() => room.handlers.get('participantConnected')!(GUIDE))
  expect(room.performRpc).not.toHaveBeenCalled()
  await userEvent.click(screen.getByRole('button', { name: 'Start the tour' }))
  expect(room.startAudio).toHaveBeenCalled()
  await waitFor(() => expect(room.performRpc).toHaveBeenCalledWith({ destinationIdentity: GUIDE.identity, method: 'guide.sound_on', payload: '' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  expect(await screen.findByText('Your guide is here.')).toBeVisible()
})

it('ends the tour without waking the guide when the visitor would rather explore alone', async () => {
  stubSoundAllowed(false)
  requestGuideAutoStart()
  const end = endMock()
  renderShell([JOINED, end.mock])
  await waitFor(() => expect(rooms).toHaveLength(1))
  const room = rooms[0]
  room.remoteParticipants.set(GUIDE.identity, GUIDE)
  act(() => room.handlers.get('participantConnected')!(GUIDE))
  await userEvent.click(await screen.findByRole('button', { name: 'Explore on my own' }))
  await waitFor(() => expect(end.result).toHaveBeenCalledTimes(1))
  expect(room.performRpc).not.toHaveBeenCalled()
  expect(await screen.findByRole('button', { name: 'Start the guided tour' })).toBeVisible()
})

it("shows whether the guide is speaking, thinking or listening", async () => {
  const { room } = await startTour()
  const guide = { ...GUIDE, attributes: { 'lk.agent.state': 'listening' } }
  room.remoteParticipants.set(guide.identity, guide)
  act(() => room.handlers.get('participantConnected')!(guide))
  expect(await screen.findByText(/Listening/)).toBeVisible()
  guide.attributes = { 'lk.agent.state': 'speaking' }
  act(() => room.handlers.get('participantAttributesChanged')!({ 'lk.agent.state': 'speaking' }, guide))
  expect(await screen.findByText(/Speaking/)).toBeVisible()
  expect(screen.getByRole('region', { name: 'Guided tour' })).toHaveAttribute('data-activity', 'speaking')
})

it('tries guide.sound_on again when the guide is not listening yet', async () => {
  stubSoundAllowed(true)
  const { room } = await startTour()
  room.performRpc.mockRejectedValueOnce(new Error('unsupported method'))
  room.remoteParticipants.set(GUIDE.identity, GUIDE)
  act(() => room.handlers.get('participantConnected')!(GUIDE))
  await waitFor(() => expect(room.performRpc).toHaveBeenCalledTimes(2), { timeout: 3000 })
})

it('does not start on its own without a fresh demo link', async () => {
  stubSoundAllowed(true)
  renderShell([])
  expect(await screen.findByRole('button', { name: 'Start the guided tour' })).toBeVisible()
  expect(rooms).toHaveLength(0)
})

it('shows the guide panel only to demo accounts', async () => {
  const real = renderShell([], null)
  expect(await screen.findByText('Home page')).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Start the guided tour' })).not.toBeInTheDocument()
  real.unmount()
  renderShell([])
  expect(await screen.findByRole('button', { name: 'Start the guided tour' })).toBeVisible()
})

it('joins through Rails, connects, turns on the microphone and shows what the guide says', async () => {
  const { room } = await startTour()
  expect(room.connect).toHaveBeenCalledWith('wss://guide.test', 'guide-token')
  expect(room.setMicrophoneEnabled).toHaveBeenCalledWith(true)
  expect([...room.rpc.keys()]).toEqual(['guide.navigate', 'guide.highlight', 'guide.describe_screen', 'guide.press', 'guide.answer', 'guide.ask_chat'])
  room.remoteParticipants.set(GUIDE.identity, GUIDE)
  act(() => room.handlers.get('participantConnected')!(GUIDE))
  expect(await screen.findByText('Your guide is here.')).toBeVisible()
  const transcription = room.textHandlers.get('lk.transcription')!
  await act(async () => {
    transcription({ info: { id: 's1', attributes: { 'lk.segment_id': 'seg-1' } }, async *[Symbol.asyncIterator]() { yield 'Welcome to '; yield 'Careerdrafter.' } }, { identity: GUIDE.identity })
  })
  expect(screen.getByText('Welcome to Careerdrafter.')).toBeVisible()
  await act(async () => {
    transcription({ info: { id: 's2', attributes: { 'lk.segment_id': 'seg-2' } }, async *[Symbol.asyncIterator]() { yield 'my own words' } }, { identity: 'demo-visitor-1' })
  })
  expect(screen.queryByText('my own words')).not.toBeInTheDocument()
})

it('says the tour is not available when Rails refuses with DEMO_GUIDE_LIMIT', async () => {
  renderShell([joinMock({ errors: ['The guided tour isn’t available right now.'], errorCode: 'DEMO_GUIDE_LIMIT' })])
  await userEvent.click(await screen.findByRole('button', { name: 'Start the guided tour' }))
  expect(await screen.findByRole('alert')).toHaveTextContent("The guided tour isn't available right now.")
  expect(rooms).toHaveLength(0)
  expect(screen.getByRole('button', { name: 'Start the guided tour' })).toBeEnabled()
})

it('shows a plain message when the join request or the connection fails', async () => {
  renderShell([{ request: { query: JOIN_DEMO_GUIDE }, error: new Error('Network down') }])
  await userEvent.click(await screen.findByRole('button', { name: 'Start the guided tour' }))
  expect(await screen.findByRole('alert')).toHaveTextContent("The guided tour couldn't start. Try again in a moment.")
})

it('tells Rails the tour ended when LiveKit refuses the connection', async () => {
  const end = endMock()
  prepareRoom.next = (room) => room.connect.mockRejectedValue(new Error('could not establish signal connection'))
  renderShell([JOINED, end.mock])
  await userEvent.click(await screen.findByRole('button', { name: 'Start the guided tour' }))
  expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't connect to the guided tour. Check your connection and try again.")
  await waitFor(() => expect(end.result).toHaveBeenCalledTimes(1))
  expect(rooms[0].disconnect).toHaveBeenCalled()
})

it('keeps the tour going without a microphone and points to Next', async () => {
  prepareRoom.next = (room) => room.setMicrophoneEnabled.mockRejectedValueOnce(Object.assign(new Error('Permission denied'), { name: 'NotAllowedError' }))
  const { room } = await startTour()
  expect(await screen.findByText(/The tour carries on by itself; press Next to skip ahead\./)).toBeVisible()
  expect(room.disconnect).not.toHaveBeenCalled()
  await userEvent.click(screen.getByRole('button', { name: 'Try microphone' }))
  expect(room.setMicrophoneEnabled).toHaveBeenLastCalledWith(true)
  expect(await screen.findByRole('button', { name: 'Mute' })).toBeEnabled()
  expect(screen.queryByText(/The tour carries on by itself/)).not.toBeInTheDocument()
})

it('asks the guide to move on when Next is pressed, once the guide has joined', async () => {
  const { room } = await startTour()
  expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
  room.remoteParticipants.set(GUIDE.identity, GUIDE)
  act(() => room.handlers.get('participantConnected')!(GUIDE))
  let answer: (text: string) => void = () => {}
  room.performRpc.mockReturnValueOnce(new Promise<string>((resolve) => { answer = resolve }))
  await userEvent.click(await screen.findByRole('button', { name: 'Next' }))
  expect(room.performRpc).toHaveBeenCalledWith({ destinationIdentity: GUIDE.identity, method: 'guide.next', payload: '' })
  expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
  await act(async () => answer('{"ok":true}'))
  expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled()
})

it('mutes and unmutes the microphone', async () => {
  const { room } = await startTour()
  await userEvent.click(await screen.findByRole('button', { name: 'Mute' }))
  expect(room.setMicrophoneEnabled).toHaveBeenLastCalledWith(false)
  await userEvent.click(await screen.findByRole('button', { name: 'Unmute' }))
  expect(room.setMicrophoneEnabled).toHaveBeenLastCalledWith(true)
  expect(await screen.findByRole('button', { name: 'Mute' })).toBeVisible()
})

it('offers to play audio when the browser blocks it', async () => {
  const { room } = await startTour()
  act(() => room.handlers.get('audioPlaybackChanged')!(false))
  await userEvent.click(await screen.findByRole('button', { name: 'Play audio' }))
  expect(room.startAudio).toHaveBeenCalled()
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Play audio' })).not.toBeInTheDocument())
})

it('ends the tour through Rails and disconnects', async () => {
  const end = endMock()
  const { room } = await startTour(end.mock)
  await userEvent.click(screen.getByRole('button', { name: 'End tour' }))
  expect(await screen.findByRole('button', { name: 'Start the guided tour' })).toBeVisible()
  expect(room.disconnect).toHaveBeenCalled()
  expect(end.result).toHaveBeenCalledTimes(1)
  // The room's own disconnect event after End changes nothing.
  act(() => room.handlers.get('disconnected')!())
  expect(screen.queryByText('The guided tour has ended.')).not.toBeInTheDocument()
})

it('closes the room again when End is pressed while Rails is still opening it', async () => {
  const end = endMock()
  renderShell([{ ...JOINED, delay: 1500 }, end.mock])
  await userEvent.click(await screen.findByRole('button', { name: 'Start the guided tour' }))
  await userEvent.click(await screen.findByRole('button', { name: 'End tour' }))
  expect(await screen.findByRole('button', { name: 'Start the guided tour' })).toBeVisible()
  await waitFor(() => expect(end.result).toHaveBeenCalledTimes(1), { timeout: 4000 })
  expect(rooms).toHaveLength(0)
})

it('ends the tour when the visitor leaves the app', async () => {
  const end = endMock()
  const { room, unmount } = await startTour(end.mock)
  unmount()
  expect(room.disconnect).toHaveBeenCalled()
  await waitFor(() => expect(end.result).toHaveBeenCalledTimes(1))
})

it('ends the tour when the guide leaves the room', async () => {
  const end = endMock()
  const { room } = await startTour(end.mock)
  act(() => room.handlers.get('participantDisconnected')!({ identity: 'someone', isAgent: false }))
  expect(screen.getByRole('button', { name: 'End tour' })).toBeVisible()
  act(() => room.handlers.get('participantDisconnected')!(GUIDE))
  expect(await screen.findByText('The guided tour has ended.')).toBeVisible()
  expect(end.result).toHaveBeenCalledTimes(1)
  expect(room.disconnect).toHaveBeenCalled()
})

it('lets the guide navigate and highlight, and refuses callers that are not the guide', async () => {
  const { room, router } = await startTour()
  room.remoteParticipants.set(GUIDE.identity, GUIDE)
  room.remoteParticipants.set('visitor-2', { identity: 'visitor-2', isAgent: false })
  expect(await callRpc(room, 'guide.navigate', { page: 'library' }, 'visitor-2')).toEqual({ ok: false, error: 'Only the guide can use this.' })
  expect(router.state.location.pathname).toBe('/')
  // Not inside act(): the tool waits for the app to render the new page, which act() would hold back.
  const moved = callRpc(room, 'guide.navigate', { page: 'library' })
  expect(await screen.findByText('Library page')).toBeVisible()
  expect(await moved).toEqual({ ok: true, page: 'library' })
  expect(await act(() => callRpc(room, 'guide.highlight', { anchor: 'nav-jobs' }))).toEqual({ ok: true, visible: true })
  const jobsLink = screen.getByRole('link', { name: 'Jobs' })
  expect(jobsLink).toHaveClass('tour-highlight')
  expect(await act(() => callRpc(room, 'guide.describe_screen', {}))).toMatchObject({ ok: true, page: 'library',
    description: 'The visitor is on the career library. Highlightable parts on screen: nav-library, nav-jobs, nav-practice, nav-chat.' })
  // The visitor moving to another page removes the outline.
  await userEvent.click(jobsLink)
  expect(await screen.findByText('Jobs page')).toBeVisible()
  expect(jobsLink).not.toHaveClass('tour-highlight')
})

it('moves focus to End after Start and back to Start after End', async () => {
  await startTour()
  expect(screen.getByRole('button', { name: 'End tour' })).toHaveFocus()
  await userEvent.click(screen.getByRole('button', { name: 'End tour' }))
  expect(await screen.findByRole('button', { name: 'Start the guided tour' })).toHaveFocus()
})

it('ends the tour through Rails when the connection drops for good', async () => {
  const end = endMock()
  const { room } = await startTour(end.mock)
  act(() => room.handlers.get('disconnected')!(0))
  expect(await screen.findByText('The guided tour has ended.')).toBeVisible()
  await waitFor(() => expect(end.result).toHaveBeenCalledTimes(1))
  expect(room.disconnect).toHaveBeenCalled()
})

it('only resets this tab, without ending the shared connection, when another tab takes the tour over', async () => {
  const end = endMock()
  const { room, unmount } = await startTour(end.mock)
  act(() => room.handlers.get('disconnected')!(2))
  expect(await screen.findByText('The tour moved to another tab.')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Start the guided tour' })).toBeVisible()
  unmount()
  await new Promise((resolve) => setTimeout(resolve, 50))
  expect(end.result).not.toHaveBeenCalled()
})

it('closes a room opened too late before asking Rails for the next one', async () => {
  const log: string[] = []
  const end = endMock(log)
  const join = (delay: number) => ({ ...JOINED, delay, result: () => (log.push('join'), JOINED.result as never) }) as MockLink.MockedResponse
  renderShell([join(300), join(0), end.mock])
  await userEvent.click(await screen.findByRole('button', { name: 'Start the guided tour' }))
  await userEvent.click(await screen.findByRole('button', { name: 'End tour' }))
  await userEvent.click(await screen.findByRole('button', { name: 'Start the guided tour' }))
  await waitFor(() => expect(rooms.at(-1)?.connect).toHaveBeenCalled(), { timeout: 3000 })
  // The first start's room is closed before the second start's join, so the second start can't be
  // handed the connection that is being closed.
  expect(log).toEqual(['join', 'end', 'join'])
  expect(rooms).toHaveLength(1)
  expect(await screen.findByText('Waiting for your guide…')).toBeVisible()
})

it('gives up with a plain message when no guide joins in time', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  const end = endMock()
  const { room } = await startTour(end.mock)
  await act(() => vi.advanceTimersByTimeAsync(DEMO_GUIDE_AGENT_WAIT_MS - 1000))
  expect(screen.getByRole('button', { name: 'End tour' })).toBeVisible()
  await act(() => vi.advanceTimersByTimeAsync(1000))
  expect(await screen.findByText("The guide couldn't start. Try again in a minute.")).toBeVisible()
  expect(room.disconnect).toHaveBeenCalled()
  await waitFor(() => expect(end.result).toHaveBeenCalledTimes(1))
})

it('keeps waiting no longer once the guide has joined', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  const { room } = await startTour()
  room.remoteParticipants.set(GUIDE.identity, GUIDE)
  act(() => room.handlers.get('participantConnected')!(GUIDE))
  await act(() => vi.advanceTimersByTimeAsync(DEMO_GUIDE_AGENT_WAIT_MS * 2))
  expect(screen.getByText('Your guide is here.')).toBeVisible()
  expect(room.disconnect).not.toHaveBeenCalled()
})

it('tells the guide when an unsaved changes warning stopped its move', async () => {
  const { room, router } = await startTour()
  room.remoteParticipants.set(GUIDE.identity, GUIDE)
  await act(() => router.navigate('/editing'))
  expect(await screen.findByText('Editing page')).toBeVisible()
  expect(await act(() => callRpc(room, 'guide.navigate', { page: 'library' }))).toEqual({ ok: false, error: UNSAVED_CHANGES_ERROR })
  expect(router.state.location.pathname).toBe('/editing')
})

it('tells the guide about AI work a page shows, once per change, and stops when the tour ends', async () => {
  const { room, router } = await startTour()
  room.remoteParticipants.set(GUIDE.identity, GUIDE)
  act(() => room.handlers.get('participantConnected')!(GUIDE))
  await act(() => router.navigate('/writing'))
  const workUpdates = () => room.performRpc.mock.calls.map(([call]) => call).filter((call) => call.method === 'guide.work_update')
  await waitFor(() => expect(workUpdates()).toEqual([
    { destinationIdentity: GUIDE.identity, method: 'guide.work_update', payload: '{"work":"tailor_resume","status":"started"}' },
  ]))
  room.performRpc.mockRejectedValueOnce(new Error('Response timeout'))
  await userEvent.click(screen.getByRole('button', { name: 'Finish the draft' }))
  expect(workUpdates().map((call) => JSON.parse(call.payload))).toEqual([{ work: 'tailor_resume', status: 'started' }, { work: 'tailor_resume', status: 'completed' }])
  expect(await act(() => callRpc(room, 'guide.describe_screen', {}))).toMatchObject({ ok: true,
    description: expect.stringMatching(/The resume draft is ready to review\.$/) })
  // A failed send changes nothing for the visitor.
  expect(screen.getByRole('button', { name: 'End tour' })).toBeVisible()
  await userEvent.click(screen.getByRole('button', { name: 'End tour' }))
  await act(() => router.navigate('/'))
  await act(() => router.navigate('/writing'))
  expect(workUpdates()).toHaveLength(2)
})

it('sends no work updates before the guide has joined', async () => {
  const { room, router } = await startTour()
  await act(() => router.navigate('/writing'))
  expect(await screen.findByRole('button', { name: 'Finish the draft' })).toBeVisible()
  expect(room.performRpc).not.toHaveBeenCalled()
})

async function guideJoins(room: FakeRoom) {
  room.remoteParticipants.set(GUIDE.identity, GUIDE)
  act(() => room.handlers.get('participantConnected')!(GUIDE))
  await screen.findByRole('button', { name: 'Pause' })
}

/** A click the browser would mark as the visitor's own (testing-library's clicks count as untrusted, like the guide's presses). */
function visitorClick(target: Element) {
  const event = new MouseEvent('click', { bubbles: true, cancelable: true })
  Reflect.set(event, 'visitorsOwn', true)
  act(() => { target.dispatchEvent(event) })
}

function rpcCalls(room: FakeRoom, method: string) {
  return room.performRpc.mock.calls.map(([call]) => call as { method: string; payload: string })
    .filter((call) => call.method === method).map((call) => JSON.parse(call.payload) as unknown)
}

it('pauses the tour and resumes it, telling the guide whether the visitor wandered off', async () => {
  stubSoundAllowed(true)
  const { room, router } = await startTour()
  await guideJoins(room)
  await userEvent.click(screen.getByRole('button', { name: 'Pause' }))
  expect(rpcCalls(room, 'guide.pause')).toEqual([{ reason: 'button' }])
  expect(await screen.findByText("Paused. Explore on your own; press Resume when you're ready.")).toBeVisible()
  expect(screen.getByRole('region', { name: 'Guided tour' })).toHaveAttribute('data-activity', 'paused')
  await act(() => router.navigate('/library'))
  await userEvent.click(screen.getByRole('button', { name: 'Resume' }))
  expect(rpcCalls(room, 'guide.resume')).toEqual([{ wandered: true }])
  expect(await screen.findByRole('button', { name: 'Pause' })).toBeEnabled()
  await userEvent.click(screen.getByRole('button', { name: 'Pause' }))
  await userEvent.click(await screen.findByRole('button', { name: 'Resume' }))
  expect(rpcCalls(room, 'guide.resume')).toEqual([{ wandered: true }, { wandered: false }])
})

it("pauses when the visitor clicks something on the app themselves, not for the guide's presses, the bar or empty space", async () => {
  stubSoundAllowed(true)
  const { room } = await startTour()
  await guideJoins(room)
  await userEvent.click(screen.getByRole('button', { name: 'Open a job' })) // untrusted, like the guide's own presses
  visitorClick(screen.getByRole('button', { name: 'Mute' }))
  visitorClick(screen.getByText('Home page')) // plain text: refocusing the window, or reading
  expect(rpcCalls(room, 'guide.pause')).toEqual([])
  visitorClick(screen.getByRole('button', { name: 'Open a job' }))
  expect(rpcCalls(room, 'guide.pause')).toEqual([{ reason: 'took_over' }])
  expect(await screen.findByRole('button', { name: 'Resume' })).toBeVisible()
  visitorClick(screen.getByRole('button', { name: 'Open a job' })) // already paused
  expect(rpcCalls(room, 'guide.pause')).toHaveLength(1)
})

it('ignores a take-over click while a Next press is waiting for the guide, which resumes the tour anyway', async () => {
  stubSoundAllowed(true)
  const { room } = await startTour()
  await guideJoins(room)
  let answer: (text: string) => void = () => {}
  room.performRpc.mockReturnValueOnce(new Promise<string>((resolve) => { answer = resolve }))
  await userEvent.click(screen.getByRole('button', { name: 'Next' }))
  visitorClick(screen.getByRole('button', { name: 'Open a job' }))
  await act(async () => answer('{"ok":true}'))
  expect(rpcCalls(room, 'guide.pause')).toEqual([])
  expect(screen.getByRole('button', { name: 'Pause' })).toBeEnabled()
})

it('turns Pause and Resume off while the connection is coming back', async () => {
  stubSoundAllowed(true)
  const { room } = await startTour()
  await guideJoins(room)
  act(() => room.handlers.get('reconnecting')!())
  expect(screen.getByRole('button', { name: 'Pause' })).toBeDisabled()
  act(() => room.handlers.get('reconnected')!())
  await userEvent.click(screen.getByRole('button', { name: 'Pause' }))
  act(() => room.handlers.get('reconnecting')!())
  expect(await screen.findByRole('button', { name: 'Resume' })).toBeDisabled()
})

it('stays unpaused when the guide refuses the pause', async () => {
  stubSoundAllowed(true)
  const { room } = await startTour()
  await guideJoins(room)
  room.performRpc.mockResolvedValueOnce('{"ok":false,"error":"The tour is ending."}')
  await userEvent.click(screen.getByRole('button', { name: 'Pause' }))
  expect(await screen.findByRole('button', { name: 'Pause' })).toBeVisible()
  expect(screen.queryByText(/Paused\./)).not.toBeInTheDocument()
})

it('resumes when Next is pressed while paused', async () => {
  stubSoundAllowed(true)
  const { room } = await startTour()
  await guideJoins(room)
  await userEvent.click(screen.getByRole('button', { name: 'Pause' }))
  await userEvent.click(await screen.findByRole('button', { name: 'Next' }))
  expect(await screen.findByRole('button', { name: 'Pause' })).toBeVisible()
})

it('says the tour ended after a long pause when the guide leaves while paused', async () => {
  stubSoundAllowed(true)
  const { room } = await startTour()
  await guideJoins(room)
  await userEvent.click(screen.getByRole('button', { name: 'Pause' }))
  await screen.findByRole('button', { name: 'Resume' })
  room.remoteParticipants.delete(GUIDE.identity)
  act(() => room.handlers.get('participantDisconnected')!(GUIDE))
  expect(await screen.findByText(DEMO_GUIDE_PAUSE_ENDED_MESSAGE)).toBeVisible()
})

