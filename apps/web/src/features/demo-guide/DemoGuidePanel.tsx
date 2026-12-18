/** The voice guide's controls, shown only to demo accounts. Before the tour it is a quiet strip
 * under the demo banner with a "Start the guided tour" button. During the tour it becomes a black
 * bar with a blue top rule, fixed to the bottom of the screen (so it stays put while the guide moves
 * between pages), with a signal light for what the guide is doing (speaking, thinking, listening),
 * what it is saying (the latest words stay in view as the line grows), a Pause/Resume button (the
 * visitor looks around on their own; a click of their own on the app pauses the tour too, see
 * guideTakeOver.ts), a Next button (moves the tour to its next stop; the way on for a visitor without
 * a microphone), a mute button and an End button. See useDemoGuideRoom for the room.
 * Right after a demo link opens, the tour starts on its own (guideAutoStart.ts). Until the visitor
 * clicks or types on the page the browser plays no sound, so a dialog asks for that click: "Start the
 * tour", or "Explore on my own", which ends the tour.
 * Focus follows the swap: Start moves it to End, and the tour ending moves it back to Start, but
 * only when it would otherwise be lost (the focused button was removed), never away from the page. */
import { useEffect, useLayoutEffect, useRef, type RefObject } from 'react'
import { ChevronRight, Mic, MicOff, Pause, Play, Volume2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useAuth } from '@/features/auth/useAuth'
import { isDemoUser } from '@/features/demo/demoAccount'
import { clearGuideAutoStart, guideAutoStartRequested } from './guideAutoStart'
import { useDemoGuideRoom, type DemoGuideRoom } from './useDemoGuideRoom'

export function DemoGuidePanel() {
  const { user } = useAuth()
  if (!isDemoUser(user)) return null
  return <DemoGuideControls />
}

function DemoGuideControls() {
  const guide = useDemoGuideRoom()
  const inTour = guide.status !== 'idle' && guide.status !== 'failed'
  const startRef = useRef<HTMLButtonElement>(null)
  const endRef = useRef<HTMLButtonElement>(null)
  const wasInTour = useRef(inTour)
  const { start } = guide
  useEffect(() => {
    if (!guideAutoStartRequested()) return
    // A tick later, so React's development double mount can't start a tour and cancel it at once.
    const timer = setTimeout(() => {
      clearGuideAutoStart()
      void start()
    }, 0)
    return () => clearTimeout(timer)
  }, [start])
  useEffect(() => {
    if (inTour === wasInTour.current) return
    wasInTour.current = inTour
    const focusLost = !document.activeElement || document.activeElement === document.body
    if (focusLost) (inTour ? endRef : startRef).current?.focus()
  }, [inTour])
  if (!inTour) {
    return <section className="demo-guide-start" aria-label="Guided tour">
      <div className="demo-guide-start-inner">
        <p>Want a walkthrough? A voice guide can show you around and answer questions out loud.</p>
        <Button ref={startRef} type="button" variant="outline" size="sm" onClick={() => void guide.start()}>
          <Volume2 aria-hidden /> Start the guided tour
        </Button>
      </div>
      {guide.error && <p className="demo-guide-error" role="alert">{guide.error}</p>}
      {!guide.error && guide.notice && <p className="demo-guide-notice" role="status">{guide.notice}</p>}
    </section>
  }
  return <DemoGuideBar guide={guide} endRef={endRef} />
}

function statusText(guide: DemoGuideRoom) {
  if (guide.ending) return 'Ending the tour…'
  if (guide.status === 'joining' || guide.status === 'connecting') return 'Connecting to your guide…'
  if (guide.status === 'reconnecting') return 'Reconnecting…'
  if (guide.soundOff) return 'Click anywhere to hear your guide.'
  if (!guide.guideJoined) return 'Waiting for your guide…'
  if (guide.paused) return "Paused. Explore on your own; press Resume when you're ready."
  return guide.guideLine ? null : 'Your guide is here.'
}

/** What the tour shows, in order, for the sound prompt. */
const TOUR_STOPS = ['Your career library', 'A resume tailored to a saved job', 'A spoken practice interview'] as const

const ACTIVITY_WORDS = { speaking: 'Speaking', thinking: 'Thinking', listening: 'Listening' } as const

/** Asks for the click browsers need before they play sound. Any click or key press turns the sound on
 * (useDemoGuideRoom), which closes this; "Explore on my own" ends the tour instead. */
function SoundPrompt({ guide }: { guide: DemoGuideRoom }) {
  const open = guide.soundOff && (guide.status === 'connected' || guide.status === 'reconnecting') && !guide.ending
  return <Dialog open={open}>
    <DialogContent showCloseButton={false} className="demo-guide-prompt" onEscapeKeyDown={(event) => event.preventDefault()}
      onPointerDownOutside={(event) => event.preventDefault()}>
      <DialogHeader>
        <p className="demo-guide-prompt-kicker"><span className="demo-guide-signal" aria-hidden /> Guided tour</p>
        <DialogTitle className="demo-guide-prompt-title">Your voice guide is ready</DialogTitle>
        <DialogDescription>
          A short spoken tour of Careerdrafter. The guide moves the screen as it talks and runs real AI
          work on sample data.
        </DialogDescription>
      </DialogHeader>
      <ol className="demo-guide-prompt-stops">
        {TOUR_STOPS.map((stop, index) => <li key={stop}><span aria-hidden>{index + 1}</span>{stop}</li>)}
      </ol>
      <p className="demo-guide-prompt-hint"><Volume2 aria-hidden /> Turn your sound on. Ask questions out loud any time; your microphone is optional.</p>
      <DialogFooter className="demo-guide-prompt-actions">
        <Button type="button" variant="ghost" size="lg" data-guide-decline onClick={() => void guide.end()}>Explore on my own</Button>
        <Button type="button" size="lg" onClick={() => void guide.enableAudio()}><Volume2 aria-hidden /> Start the tour</Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
}

/** The guide's words as they arrive. The box holds two lines and keeps the newest words in view: a long
 * line scrolls up as it grows, with older words fading out at the top. */
function GuideWords({ line }: { line: string }) {
  const ref = useRef<HTMLParagraphElement>(null)
  useLayoutEffect(() => {
    const box = ref.current
    if (!box) return
    box.scrollTop = box.scrollHeight
    box.toggleAttribute('data-overflowing', box.scrollHeight > box.clientHeight + 1)
  }, [line])
  return <p ref={ref} className="demo-guide-words">{line}</p>
}

function DemoGuideBar({ guide, endRef }: { guide: DemoGuideRoom; endRef: RefObject<HTMLButtonElement | null> }) {
  const status = statusText(guide)
  const connected = guide.status === 'connected' || guide.status === 'reconnecting'
  const live = guide.status === 'connected'
  const muted = guide.microphone === 'muted'
  const noMicrophone = guide.microphone === 'unavailable'
  const microphoneLabel = noMicrophone ? 'Try microphone' : muted ? 'Unmute' : 'Mute'
  const activity = guide.guideJoined && !guide.soundOff && !guide.paused ? guide.guideActivity : null
  return <section className="demo-guide-bar" aria-label="Guided tour" data-activity={guide.paused ? 'paused' : activity ?? 'idle'} data-demo-guide-controls>
    <SoundPrompt guide={guide} />
    <div className="demo-guide-bar-inner">
      <span className="demo-guide-signal" aria-hidden />
      <div className="demo-guide-line">
        <span className="demo-guide-label">Guide{guide.paused
          ? <span className="demo-guide-activity"> · Paused</span>
          : activity && <span className="demo-guide-activity"> · {ACTIVITY_WORDS[activity]}</span>}</span>
        {/* The guide is heard; only status changes are announced, not every word of the transcript. */}
        <p role="status">{status}</p>
        {!status && <GuideWords line={guide.guideLine} />}
      </div>
      <div className="demo-guide-actions">
        {(guide.audioBlocked || guide.soundOff) && connected && (
          <Button type="button" variant="ghost" size="sm" onClick={() => void guide.enableAudio()}><Volume2 aria-hidden /> {guide.soundOff ? 'Hear your guide' : 'Play audio'}</Button>
        )}
        {/* Not while reconnecting: the guide couldn't hear the request. On a phone Pause and Mute show
            only their icons (their names stay as aria-label), so the row fits. */}
        {guide.paused
          ? <Button type="button" variant="outline" size="sm" data-guide-resume aria-label="Resume" disabled={!live || guide.ending}
            onClick={() => void guide.resume()}><Play aria-hidden /> <span className="demo-guide-action-text">Resume</span></Button>
          : <Button type="button" variant="ghost" size="sm" aria-label="Pause" disabled={!live || !guide.guideJoined || guide.soundOff || guide.ending || guide.movingOn}
            onClick={() => void guide.pause()}><Pause aria-hidden /> <span className="demo-guide-action-text">Pause</span></Button>}
        <Button type="button" variant="outline" size="sm" data-guide-next disabled={!connected || !guide.guideJoined || guide.ending || guide.movingOn}
          onClick={() => void guide.next()}>
          Next <ChevronRight aria-hidden />
        </Button>
        <span className="demo-guide-actions-rule" aria-hidden />
        <Button type="button" variant="ghost" size="sm" disabled={!connected || guide.ending || guide.microphone === 'pending'}
          aria-label={microphoneLabel} onClick={() => void guide.mute(!muted && !noMicrophone)}>
          {muted || noMicrophone ? <MicOff aria-hidden /> : <Mic aria-hidden />}
          <span className="demo-guide-action-text">{microphoneLabel}</span>
        </Button>
        <Button ref={endRef} type="button" variant="ghost" size="sm" disabled={guide.ending} onClick={() => void guide.end()}>End tour</Button>
      </div>
    </div>
    {noMicrophone && <p className="demo-guide-note">Your microphone is off, so the guide can't hear you. The tour carries on by itself; press Next to skip ahead.</p>}
  </section>
}
