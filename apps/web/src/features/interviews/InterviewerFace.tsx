/** A drawn interviewer face, in the same ink-line style as the rest of the app, that shows what the
 * interviewer is doing: waiting quietly (blinking now and then), listening while the candidate answers
 * (a slow nod), thinking while the AI works (eyes up and the blue "AI working" ring), or speaking.
 * While speaking, the mouth follows `voiceLevel` when the caller can measure the real voice, and talks
 * on its own otherwise (see interviewerMouth). The face is decorative: status text says the same thing
 * for screen readers. With reduced motion turned on it stays still, and the thinking ring stays faint.
 */
import { useEffect, useRef } from 'react'
import { createTalkingMouth, easeMouth, mouthForVoice } from './interviewerMouth'

export type InterviewerMood = 'idle' | 'listening' | 'thinking' | 'speaking'

type Props = {
  mood: InterviewerMood
  /** Reads the interviewer's current voice volume (0 to 1). Called once per animation frame. */
  voiceLevel?: () => number
}

function prefersReducedMotion() {
  return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

export function InterviewerFace({ mood, voiceLevel }: Props) {
  const face = useRef<SVGSVGElement>(null)
  // Move the mouth one frame at a time through a CSS variable, so speech never re-renders React.
  useEffect(() => {
    const element = face.current
    if (!element) return
    const talking = mood === 'speaking' || Boolean(voiceLevel)
    if (!talking || prefersReducedMotion()) { element.style.setProperty('--mouth-open', '0'); return }
    const talk = createTalkingMouth()
    let open = 0
    let frame = requestAnimationFrame(function step(now) {
      const target = voiceLevel ? mouthForVoice(voiceLevel()) : talk(now)
      const next = easeMouth(open, target)
      if (next !== open) { open = next; element.style.setProperty('--mouth-open', open.toFixed(3)) }
      frame = requestAnimationFrame(step)
    })
    return () => { cancelAnimationFrame(frame); element.style.setProperty('--mouth-open', '0') }
  }, [mood, voiceLevel])
  return <svg ref={face} className="interviewer-face" data-mood={mood} viewBox="0 0 120 120" aria-hidden="true" focusable="false">
    <circle className="interviewer-face-ring" cx="60" cy="48" r="38" />
    <path className="interviewer-face-line" d="M22 118 C22 96 38 86 60 86 C82 86 98 96 98 118" />
    <g className="interviewer-face-head">
      <circle className="interviewer-face-line interviewer-face-skin" cx="60" cy="48" r="30" />
      <g className="interviewer-face-brows">
        <path className="interviewer-face-line" d="M44 36.5 L53 35.5" />
        <path className="interviewer-face-line" d="M67 35.5 L76 36.5" />
      </g>
      <g className="interviewer-face-eyes">
        <ellipse cx="48.5" cy="45" rx="3" ry="3.6" />
        <ellipse cx="71.5" cy="45" rx="3" ry="3.6" />
      </g>
      <path className="interviewer-face-line interviewer-face-smile" d="M52 61 Q60 66 68 61" />
      <ellipse className="interviewer-face-mouth" cx="60" cy="62" rx="7" ry="6" />
    </g>
  </svg>
}
