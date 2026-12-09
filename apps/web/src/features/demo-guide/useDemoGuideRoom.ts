/** Connects a demo visitor to the voice guide's LiveKit room. This and the live interview's
 * `useLiveInterviewRoom` are the only modules that import `livekit-client`.
 *
 * `start()` (a click, or the demo link opening; see guideAutoStart.ts) asks Rails for a room with `joinDemoGuide`, connects with the
 * short-lived token, plays the guide's audio and turns on the microphone. A refused or missing
 * microphone does not stop the tour: the visitor can still listen, and `microphone` says
 * `unavailable` so the bar can explain that spoken questions need one. While connected it keeps the
 * guide's current line from LiveKit's `lk.transcription` text streams and answers the guide's UI
 * tools (`guideTools.ts`) over LiveKit RPC; only the agent participant may call them. `next()` (the
 * Next button) calls the guide's one RPC method, `guide.next`, which moves the tour to its next
 * stop; it is how a visitor without a microphone moves along. While connected it also sends the
 * guide `guide.work_update` when a page reports AI work changing (`guideWork.ts`); a failed send
 * is dropped and the tour goes on. `pause()` and `resume()` (the bar's Pause and Resume) call
 * `guide.pause` and `guide.resume`; a click of the visitor's own on the app while the tour runs
 * pauses it too, as a take-over (guideTakeOver.ts). The guide then stays quiet and leaves the screen
 * alone until they resume, press Next, or the pause runs past its limit and the guide leaves. `end()` closes
 * the room and calls `endDemoGuide`. The tour also ends when the guide leaves the room, when no
 * guide joins within 45 seconds, or when the connection drops for good. Leaving the app
 * (unmounting) ends it too.
 *
 * Browsers play no sound until the visitor clicks or types on the page, and the tour may start
 * before that. Until then `soundOff` is true (the bar asks for a click), and the first click or key
 * press anywhere plays the guide's audio and calls the guide's `guide.sound_on`, which its opening
 * waits for. The call is retried a few times, since the guide may not be listening the moment it joins.
 *
 * Rails hands every tab the same open connection and the same participant identity, so starting
 * the tour in a second tab pushes this tab out with `DUPLICATE_IDENTITY`. That tab then only resets
 * itself: calling `endDemoGuide` would end the tour the other tab is now using.
 */
import { use, useCallback, useEffect, useRef, useState } from 'react'
import { useApolloClient, useMutation } from '@apollo/client/react'
import { DisconnectReason, Room, RoomEvent, Track, type Participant, type RemoteTrack, type RpcInvocationData } from 'livekit-client'
import { useLocation, useNavigate } from 'react-router'
import { requestErrorMessage } from '@/graphql/requestErrorMessage'
import { END_DEMO_GUIDE, JOIN_DEMO_GUIDE } from './demoGuideOperations'
import { createGuideTools, GUIDE_RPC_METHODS } from './guideTools'
import { browserCanPlaySound } from './guideAutoStart'
import { GUIDE_PAUSE_METHOD, GUIDE_RESUME_METHOD, isTakeOverClick, type GuidePauseReason } from './guideTakeOver'
import { GUIDE_WORK_UPDATE_METHOD, GuideWorkContext } from './guideWork'
import { clearTourHighlight } from './tourHighlight'

export type DemoGuideStatus = 'idle' | 'joining' | 'connecting' | 'connected' | 'reconnecting' | 'failed'
export type DemoGuideMicrophone = 'pending' | 'on' | 'muted' | 'unavailable'
/** What the guide is doing, from the agent participant's `lk.agent.state` attribute (set by LiveKit Agents). */
export type DemoGuideActivity = 'speaking' | 'thinking' | 'listening' | null

interface DemoGuideState {
  status: DemoGuideStatus
  /** Why the last start failed, in plain words. */
  error: string | null
  /** A short note after the tour stopped (it ended, or the end wasn't confirmed). */
  notice: string | null
  /** The guide agent is in the room. */
  guideJoined: boolean
  /** What the guide is saying now (its live transcript). */
  guideLine: string
  guideActivity: DemoGuideActivity
  microphone: DemoGuideMicrophone
  /** The browser blocked autoplay; `enableAudio` must be called from a click. */
  audioBlocked: boolean
  /** The visitor hasn't clicked or typed on the page yet, so the browser plays no sound and the guide waits. */
  soundOff: boolean
  ending: boolean
  /** A Next press is waiting for the guide's answer. */
  movingOn: boolean
  /** The visitor paused the tour (Pause, or a click of their own on the app) to look around. */
  paused: boolean
}

export interface DemoGuideRoom extends DemoGuideState {
  start: () => Promise<void>
  end: () => Promise<void>
  /** Asks the guide to move on to the next stop. */
  next: () => Promise<void>
  /** Pauses the tour so the visitor can look around; the guide stays quiet and leaves the screen alone. */
  pause: (reason?: GuidePauseReason) => Promise<void>
  /** Carries the tour on from where it paused. */
  resume: () => Promise<void>
  /** Mutes or unmutes the microphone; unmuting also retries a microphone that was unavailable. */
  mute: (on: boolean) => Promise<void>
  enableAudio: () => Promise<void>
}

export const DEMO_GUIDE_LIMIT_MESSAGE = "The guided tour isn't available right now."
export const DEMO_GUIDE_ENDED_MESSAGE = 'The guided tour has ended.'
export const DEMO_GUIDE_MOVED_MESSAGE = 'The tour moved to another tab.'
export const DEMO_GUIDE_NO_AGENT_MESSAGE = "The guide couldn't start. Try again in a minute."
export const DEMO_GUIDE_PAUSE_ENDED_MESSAGE = 'The guided tour ended after a long pause. You can start it again any time.'
/** A click this soon after the click that turned the sound on is part of that same click. */
const SOUND_CLICK_MS = 1000
/** The RPC method the guide agent answers when the visitor presses Next. */
export const GUIDE_NEXT_METHOD = 'guide.next'
/** The RPC method that tells the guide the browser may play its voice now. */
export const GUIDE_SOUND_ON_METHOD = 'guide.sound_on'
const SOUND_ON_TRIES = 5
const SOUND_ON_RETRY_MS = 1000
/** How long to wait, after connecting, for the guide agent to join the room. */
export const DEMO_GUIDE_AGENT_WAIT_MS = 45_000
const JOIN_FAILED_MESSAGE = "The guided tour couldn't start. Try again in a moment."
const IDLE: DemoGuideState = { status: 'idle', error: null, notice: null, guideJoined: false, guideLine: '', guideActivity: null, microphone: 'pending', audioBlocked: false, soundOff: false, ending: false, movingOn: false, paused: false }

function readActivity(participant: Participant): DemoGuideActivity {
  const state = participant.attributes?.['lk.agent.state']
  return state === 'speaking' || state === 'thinking' || state === 'listening' ? state : null
}

function guideIn(livekit: Room | null) {
  return livekit ? [...livekit.remoteParticipants.values()].find((participant) => participant.isAgent) : undefined
}

/** Whether the guide accepted a pause or resume (it answers `{ ok }`). */
function accepted(answer: string) {
  try { return (JSON.parse(answer) as { ok?: unknown }).ok === true } catch { return false }
}

function joinRefusal(errorCode: string | null | undefined, errors: string[] | undefined) {
  if (errorCode === 'DEMO_GUIDE_LIMIT') return DEMO_GUIDE_LIMIT_MESSAGE
  if (errorCode === 'DEMO_ONLY') return 'The guided tour is only for demo accounts.'
  return errors?.join(' ') || JOIN_FAILED_MESSAGE
}

export function useDemoGuideRoom(): DemoGuideRoom {
  const [join] = useMutation(JOIN_DEMO_GUIDE)
  const [endGuide] = useMutation(END_DEMO_GUIDE)
  const client = useApolloClient()
  const work = use(GuideWorkContext)
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const [state, setState] = useState<DemoGuideState>(IDLE)
  const roomRef = useRef<Room | null>(null)
  const connectionRef = useRef<string | null>(null)
  /** Bumped by End and by leaving the app, so a start still waiting on Rails gives up. */
  const attemptRef = useRef(0)
  /** The start still asking Rails for a room. Another start before then (a double click) does nothing,
   * unless End or leaving the app gave up on that one. */
  const joiningRef = useRef<number | null>(null)
  /** The latest start's join, which settles once any room it opened too late is closed again. */
  const joinQueueRef = useRef<Promise<void>>(Promise.resolve())
  /** Ends the tour if the guide agent never joins. */
  const agentTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  /** Stops waiting for the visitor's first click (removes the page listeners). */
  const stopWaitingForSoundRef = useRef<(() => void) | null>(null)
  /** Stops watching for the visitor taking over (removes the page listener). */
  const stopWatchingTakeOverRef = useRef<(() => void) | null>(null)
  /** Paused, kept in step with `paused` for listeners and the guide leaving; and the page it paused on. */
  const pausedRef = useRef(false)
  const pausedPathRef = useRef<string | null>(null)
  /** A Next press is waiting for the guide; a take-over then would race it (Next resumes the tour). */
  const movingOnRef = useRef(false)
  const pathRef = useRef(pathname)
  const navigateRef = useRef(navigate)
  const update = useCallback((change: Partial<DemoGuideState>) => setState((previous) => ({ ...previous, ...change })), [])

  useEffect(() => { navigateRef.current = navigate }, [navigate])
  // A highlight belongs to the page it was made on.
  useEffect(() => {
    pathRef.current = pathname
    clearTourHighlight()
  }, [pathname])

  /** Forgets the room locally (no Rails call). Returns the connection it was using. */
  const dropRoom = useCallback(() => {
    const livekit = roomRef.current
    const connectionId = connectionRef.current
    roomRef.current = null
    connectionRef.current = null
    if (livekit) work.connect(null)
    if (agentTimerRef.current) clearTimeout(agentTimerRef.current)
    agentTimerRef.current = null
    stopWaitingForSoundRef.current?.()
    stopWaitingForSoundRef.current = null
    stopWatchingTakeOverRef.current?.()
    stopWatchingTakeOverRef.current = null
    pausedRef.current = false
    clearTourHighlight()
    if (livekit) void livekit.disconnect()
    return connectionId
  }, [work])

  /** Leaves the room and tells Rails, once per room. Resolves whether Rails confirmed the end. */
  const closeRoom = useCallback(async () => {
    const connectionId = dropRoom()
    if (!connectionId) return true
    try {
      const result = await endGuide({ variables: { connectionId } })
      return Boolean(result.data?.endDemoGuide) && !result.data?.endDemoGuide?.errors.length
    } catch { return false }
  }, [dropRoom, endGuide])

  const finish = useCallback(async (notice: string | null) => {
    const attempt = attemptRef.current
    await closeRoom()
    // A newer start may already be under way; its state wins.
    if (attempt === attemptRef.current) setState({ ...IDLE, notice })
  }, [closeRoom])

  useEffect(() => () => {
    // Leaving the app ends the tour; Rails also closes quiet rooms on its own.
    attemptRef.current += 1
    void closeRoom()
  }, [closeRoom])

  const pause = useCallback(async (reason: GuidePauseReason = 'button') => {
    const livekit = roomRef.current
    const guide = guideIn(livekit)
    if (!livekit || !guide || pausedRef.current) return
    pausedRef.current = true
    pausedPathRef.current = pathRef.current
    clearTourHighlight()
    update({ paused: true })
    let ok = false
    try {
      ok = accepted(await livekit.localParticipant.performRpc({ destinationIdentity: guide.identity, method: GUIDE_PAUSE_METHOD, payload: JSON.stringify({ reason }) }))
    } catch { /* Not paused: the bar shows Pause again. */ }
    if (!ok && roomRef.current === livekit) {
      pausedRef.current = false
      update({ paused: false })
    }
  }, [update])

  const resume = useCallback(async () => {
    const livekit = roomRef.current
    const guide = guideIn(livekit)
    if (!livekit || !guide || !pausedRef.current) return
    const wandered = pathRef.current !== pausedPathRef.current
    pausedRef.current = false
    update({ paused: false })
    let ok = false
    try {
      ok = accepted(await livekit.localParticipant.performRpc({ destinationIdentity: guide.identity, method: GUIDE_RESUME_METHOD, payload: JSON.stringify({ wandered }) }))
    } catch { /* Still paused: the visitor can press Resume again. */ }
    if (!ok && roomRef.current === livekit) {
      pausedRef.current = true
      update({ paused: true })
    }
  }, [update])

  const start = useCallback(async () => {
    if (roomRef.current || connectionRef.current || joiningRef.current === attemptRef.current) return
    const attempt = ++attemptRef.current
    joiningRef.current = attempt
    setState({ ...IDLE, status: 'joining' })
    // Joins run one at a time. Rails reuses an open connection, so a start that was ended while
    // Rails was opening its room must finish closing that room before the next start asks for one;
    // otherwise the next start could be handed the very connection that is about to be closed.
    const previousJoin = joinQueueRef.current
    let releaseJoin: () => void = () => {}
    joinQueueRef.current = new Promise<void>((resolve) => { releaseJoin = resolve })
    let payload
    try {
      await previousJoin
      if (attempt !== attemptRef.current) return
      try {
        payload = (await join()).data?.joinDemoGuide
      } catch (cause) {
        if (attempt === attemptRef.current) update({ status: 'failed', error: requestErrorMessage(cause, JOIN_FAILED_MESSAGE) })
        return
      }
      if (attempt !== attemptRef.current) {
        // Ended while Rails was opening the room: close it again.
        if (payload?.connectionId) await endGuide({ variables: { connectionId: payload.connectionId } }).catch(() => { /* Rails closes quiet rooms itself. */ })
        return
      }
    } finally {
      if (joiningRef.current === attempt) joiningRef.current = null
      releaseJoin()
    }
    if (!payload?.livekitUrl || !payload.token || !payload.connectionId) {
      update({ status: 'failed', error: joinRefusal(payload?.errorCode, payload?.errors) })
      return
    }
    connectionRef.current = payload.connectionId
    // Echo cancellation keeps the guide's voice from the speakers out of the microphone.
    const livekit = new Room({ audioCaptureDefaults: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
    roomRef.current = livekit
    const current = () => roomRef.current === livekit
    const audio: HTMLMediaElement[] = []
    const tools = createGuideTools({ client, currentPath: () => pathRef.current, navigate: (path) => navigateRef.current(path), workOnScreen: work.onScreen, paused: () => pausedRef.current })
    for (const method of GUIDE_RPC_METHODS) {
      livekit.registerRpcMethod(method, async ({ callerIdentity, payload: body }: RpcInvocationData) => {
        if (!livekit.remoteParticipants.get(callerIdentity)?.isAgent) return JSON.stringify({ ok: false, error: 'Only the guide can use this.' })
        return tools[method](body)
      })
    }
    let segmentId: string | null = null
    livekit.registerTextStreamHandler('lk.transcription', (reader, participant) => {
      if (participant.identity === livekit.localParticipant.identity) return
      const id = reader.info.attributes?.['lk.segment_id'] ?? reader.info.id
      segmentId = id
      void (async () => {
        let text = ''
        try {
          for await (const chunk of reader) {
            text += chunk
            // A newer line replaces this one; a late chunk of an older line is dropped.
            if (current() && segmentId === id) update({ guideLine: text })
          }
        } catch { /* A dropped stream leaves the line as far as it got. */ }
      })()
    })
    let soundOn = browserCanPlaySound()
    let guideToldSoundOn = false
    const tellGuideSoundIsOn = async () => {
      const guide = [...livekit.remoteParticipants.values()].find((participant) => participant.isAgent)
      if (!soundOn || guideToldSoundOn || !guide) return
      guideToldSoundOn = true
      for (let tries = 1; tries <= SOUND_ON_TRIES && current(); tries++) {
        try {
          await livekit.localParticipant.performRpc({ destinationIdentity: guide.identity, method: GUIDE_SOUND_ON_METHOD, payload: '' })
          return
        } catch {
          await new Promise((resolve) => setTimeout(resolve, SOUND_ON_RETRY_MS))
        }
      }
    }
    const noticeGuide = (participant: Participant) => {
      if (!participant.isAgent || !current()) return
      if (agentTimerRef.current) clearTimeout(agentTimerRef.current)
      agentTimerRef.current = null
      update({ guideJoined: true, guideActivity: readActivity(participant) })
      void tellGuideSoundIsOn()
    }
    livekit.on(RoomEvent.ParticipantConnected, noticeGuide)
    livekit.on(RoomEvent.ParticipantAttributesChanged, (_changed: Record<string, string>, participant: Participant) => {
      if (participant.isAgent && current()) update({ guideActivity: readActivity(participant) })
    })
    const endedMessage = () => pausedRef.current ? DEMO_GUIDE_PAUSE_ENDED_MESSAGE : DEMO_GUIDE_ENDED_MESSAGE
    livekit.on(RoomEvent.ParticipantDisconnected, (participant: Participant) => {
      if (participant.isAgent && current()) void finish(endedMessage())
    })
    livekit.on(RoomEvent.TrackSubscribed, (track: RemoteTrack) => {
      if (track.kind !== Track.Kind.Audio) return
      const element = track.attach(); audio.push(element); document.body.append(element)
    })
    livekit.on(RoomEvent.AudioPlaybackStatusChanged, (playing: boolean) => { if (current()) update({ audioBlocked: !playing }) })
    livekit.on(RoomEvent.Reconnecting, () => { if (current()) update({ status: 'reconnecting' }) })
    livekit.on(RoomEvent.Reconnected, () => { if (current()) update({ status: 'connected' }) })
    livekit.on(RoomEvent.Disconnected, (reason?: DisconnectReason) => {
      audio.splice(0).forEach((element) => element.remove())
      if (!current()) return
      if (reason === DisconnectReason.DUPLICATE_IDENTITY) {
        // Another tab joined with the same identity and now uses this connection: leave it open.
        dropRoom()
        setState({ ...IDLE, notice: DEMO_GUIDE_MOVED_MESSAGE })
        return
      }
      void finish(endedMessage())
    })
    try {
      update({ status: 'connecting' })
      await livekit.connect(payload.livekitUrl, payload.token)
    } catch {
      if (!current()) return
      await closeRoom()
      if (attempt === attemptRef.current) setState({ ...IDLE, status: 'failed', error: "Couldn't connect to the guided tour. Check your connection and try again." })
      return
    }
    if (!current()) return
    update({ status: 'connected', audioBlocked: !livekit.canPlaybackAudio, soundOff: !soundOn })
    let soundClickAt = -Infinity
    // A click of the visitor's own on the app pauses the tour, so the guide never moves the screen
    // out from under them. Not before the sound is on (the tour hasn't really started), nor the click
    // that turned it on.
    const takeOver = (event: MouseEvent) => {
      if (!current() || !soundOn || pausedRef.current || movingOnRef.current || event.timeStamp - soundClickAt < SOUND_CLICK_MS) return
      if (isTakeOverClick(event)) void pause('took_over')
    }
    window.addEventListener('click', takeOver, { capture: true })
    stopWatchingTakeOverRef.current = () => window.removeEventListener('click', takeOver, { capture: true })
    if (!soundOn) {
      // The first click or key press anywhere lets the browser play sound; it must start the audio itself.
      const turnSoundOn = (event: Event) => {
        // Declining the tour is the one click that shouldn't wake the guide.
        if (event.target instanceof Element && event.target.closest('[data-guide-decline]')) return
        stopWaitingForSoundRef.current?.()
        stopWaitingForSoundRef.current = null
        if (!current()) return
        soundOn = true
        soundClickAt = event.timeStamp
        livekit.startAudio().catch(() => { /* The Play audio button stays for another try. */ })
        update({ soundOff: false })
        void tellGuideSoundIsOn()
      }
      const options = { capture: true }
      window.addEventListener('pointerdown', turnSoundOn, options)
      window.addEventListener('keydown', turnSoundOn, options)
      stopWaitingForSoundRef.current = () => {
        window.removeEventListener('pointerdown', turnSoundOn, options)
        window.removeEventListener('keydown', turnSoundOn, options)
      }
    }
    work.connect((kind, status) => {
      const guide = [...livekit.remoteParticipants.values()].find((participant) => participant.isAgent)
      if (!current() || !guide) return false
      const payload = JSON.stringify({ work: kind, status })
      // A lost update only means the guide says less; the tour goes on.
      livekit.localParticipant.performRpc({ destinationIdentity: guide.identity, method: GUIDE_WORK_UPDATE_METHOD, payload }).catch(() => {})
      return true
    })
    agentTimerRef.current = setTimeout(() => { if (current()) void finish(DEMO_GUIDE_NO_AGENT_MESSAGE) }, DEMO_GUIDE_AGENT_WAIT_MS)
    livekit.remoteParticipants.forEach(noticeGuide)
    try {
      await livekit.localParticipant.setMicrophoneEnabled(true)
      if (current()) update({ microphone: 'on' })
    } catch {
      // Denied or missing: the visitor can still listen.
      if (current()) update({ microphone: 'unavailable' })
    }
  }, [client, closeRoom, dropRoom, endGuide, finish, join, pause, update, work])

  const end = useCallback(async () => {
    const attempt = ++attemptRef.current
    update({ ending: true })
    const confirmed = await closeRoom()
    if (attempt === attemptRef.current) setState({ ...IDLE, notice: confirmed ? null : "The tour stopped. If it didn't close properly, it closes on its own in a few minutes." })
  }, [closeRoom, update])

  const next = useCallback(async () => {
    const livekit = roomRef.current
    const guide = guideIn(livekit)
    if (!livekit || !guide) return
    movingOnRef.current = true
    update({ movingOn: true })
    try {
      // What the guide says next is the visitor's feedback, so its answer is not shown.
      await livekit.localParticipant.performRpc({ destinationIdentity: guide.identity, method: GUIDE_NEXT_METHOD, payload: '' })
      // Next also resumes a paused tour, at the next stop.
      if (roomRef.current === livekit) {
        pausedRef.current = false
        update({ paused: false })
      }
    } catch { /* The visitor can press Next again. */ } finally {
      movingOnRef.current = false
      if (roomRef.current === livekit) update({ movingOn: false })
    }
  }, [update])

  const mute = useCallback(async (on: boolean) => {
    const livekit = roomRef.current
    if (!livekit) return
    try {
      await livekit.localParticipant.setMicrophoneEnabled(!on)
      if (roomRef.current === livekit) update({ microphone: on ? 'muted' : 'on' })
    } catch {
      if (roomRef.current === livekit) update({ microphone: 'unavailable' })
    }
  }, [update])

  const enableAudio = useCallback(async () => {
    const livekit = roomRef.current
    if (!livekit) return
    try {
      await livekit.startAudio()
      if (roomRef.current === livekit) update({ audioBlocked: false })
    } catch { /* The button stays so the visitor can try again. */ }
  }, [update])

  return { ...state, start, end, next, pause, resume, mute, enableAudio }
}
