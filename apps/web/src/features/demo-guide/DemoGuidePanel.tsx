/** The voice guide's controls, shown only to demo accounts. Before the tour it is a quiet strip
 * under the demo banner with a "Start the guided tour" button. During the tour it becomes a slim
 * black bar fixed to the bottom of the screen (so it stays put while the guide moves between pages)
 * with what the guide is saying, a Next button (moves the tour to its next stop; the way on for a
 * visitor without a microphone), a mute button and an End button. See useDemoGuideRoom for the room.
 * Focus follows the swap: Start moves it to End, and the tour ending moves it back to Start, but
 * only when it would otherwise be lost (the focused button was removed), never away from the page. */
import { useEffect, useRef, type RefObject } from 'react'
import { ChevronRight, Mic, MicOff, Volume2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/features/auth/useAuth'
import { isDemoUser } from '@/features/demo/demoAccount'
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
  if (!guide.guideJoined) return 'Waiting for your guide…'
  return guide.guideLine ? null : 'Your guide is here.'
}

function DemoGuideBar({ guide, endRef }: { guide: DemoGuideRoom; endRef: RefObject<HTMLButtonElement | null> }) {
  const status = statusText(guide)
  const connected = guide.status === 'connected' || guide.status === 'reconnecting'
  const muted = guide.microphone === 'muted'
  const noMicrophone = guide.microphone === 'unavailable'
  return <section className="demo-guide-bar" aria-label="Guided tour">
    <div className="demo-guide-bar-inner">
      <span className="band-bullet" aria-hidden />
      <div className="demo-guide-line">
        <span className="demo-guide-label">Guide</span>
        {/* The guide is heard; only status changes are announced, not every word of the transcript. */}
        <p role="status">{status}</p>
        {!status && <p className="demo-guide-words">{guide.guideLine}</p>}
      </div>
      <div className="demo-guide-actions">
        {guide.audioBlocked && connected && (
          <Button type="button" variant="ghost" size="sm" onClick={() => void guide.enableAudio()}><Volume2 aria-hidden /> Play audio</Button>
        )}
        <Button type="button" variant="ghost" size="sm" disabled={!connected || !guide.guideJoined || guide.ending || guide.movingOn}
          onClick={() => void guide.next()}>
          Next <ChevronRight aria-hidden />
        </Button>
        <Button type="button" variant="ghost" size="sm" disabled={!connected || guide.ending || guide.microphone === 'pending'}
          onClick={() => void guide.mute(!muted && !noMicrophone)}>
          {muted || noMicrophone ? <MicOff aria-hidden /> : <Mic aria-hidden />}
          {noMicrophone ? 'Try microphone' : muted ? 'Unmute' : 'Mute'}
        </Button>
        <Button ref={endRef} type="button" variant="outline" size="sm" disabled={guide.ending} onClick={() => void guide.end()}>End tour</Button>
      </div>
    </div>
    {noMicrophone && <p className="demo-guide-note">Your microphone is off, so the guide can't hear you. Press Next to move the tour along.</p>}
  </section>
}
