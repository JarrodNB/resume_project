/** Show saved coaching separately from the candidate's answer and interviewer speech.
 * During the interview the feedback opens in a dialog as soon as it arrives, so it is read without
 * scrolling; closing it leaves a short "feedback ready" bar to reopen it. Continue leaves the review
 * step explicitly. Saved review copies after the interview are read-only and stay inline. During a
 * demo tour the voice guide highlights the open dialog (its `interview-feedback` anchor).
 */
import { useState, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { SectionCard } from '@/components/SectionCard'
import './answerFeedback.css'

function coachingContent(value: unknown) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const content = value as Record<string, unknown>
  const strengths = Array.isArray(content.strengths) ? content.strengths.filter((item): item is string => typeof item === 'string') : []
  const improvements = Array.isArray(content.improvements) ? content.improvements.filter((item): item is string => typeof item === 'string') : []
  const example = typeof content.example_answer === 'string' ? content.example_answer : ''
  return strengths.length || improvements.length || example ? { strengths, improvements, example } : null
}

type Coaching = NonNullable<ReturnType<typeof coachingContent>>

export function InterviewAnswerFeedback({ coaching, answer, busy = false, continueDisabled = false, onContinue, onRetry, sectionId }: {
  coaching: unknown
  answer?: string
  busy?: boolean
  continueDisabled?: boolean
  onContinue?: () => void
  onRetry?: () => void
  sectionId?: string
}) {
  const content = coachingContent(coaching)
  if (!content && !onContinue) return null
  if (!onContinue) return <SectionCard tone="career_contexts" title="Answer feedback" sectionId={sectionId} contentClassName="text-sm">
    <div className="answer-feedback">
      {answer && <SavedAnswer answer={answer} />}
      {content && <FeedbackBody content={content} />}
    </div>
  </SectionCard>
  return <ReviewFeedback content={content} answer={answer} busy={busy} continueDisabled={continueDisabled} onContinue={onContinue} onRetry={onRetry} />
}

/** Opens once per mount; the page remounts it for each new review. */
function ReviewFeedback({ content, answer, busy, continueDisabled, onContinue, onRetry }: {
  content: Coaching | null
  answer?: string
  busy: boolean
  continueDisabled: boolean
  onContinue: () => void
  onRetry?: () => void
}) {
  const [open, setOpen] = useState(true)
  const actions = (autoFocus: boolean) => <>
    {onRetry && <Button variant="outline" disabled={busy || continueDisabled} onClick={onRetry}>Retry question</Button>}
    <Button autoFocus={autoFocus} disabled={busy || continueDisabled} onClick={onContinue}>{busy ? 'Continuing…' : 'Continue'}</Button>
  </>
  return <>
    <section aria-label="Answer feedback" className="answer-feedback-bar">
      <div className="answer-feedback-bar-text">
        <h3><span className="answer-feedback-ready" aria-hidden="true" />Feedback ready</h3>
        <p>Read it, then continue or answer this question again.</p>
      </div>
      <div className="answer-feedback-bar-actions">
        <Button variant="outline" onClick={() => setOpen(true)}>View feedback</Button>
        {actions(false)}
      </div>
    </section>
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent aria-describedby={undefined} data-tour="interview-feedback" className="answer-feedback-dialog">
        <header className="answer-feedback-head"><DialogTitle>Answer feedback</DialogTitle></header>
        <div className="answer-feedback-scroll">
          <div className="answer-feedback">
            {content ? <FeedbackBody content={content} /> : <p>Your answer is saved. Feedback is unavailable; you can continue the interview.</p>}
            {answer && <details className="answer-feedback-answer">
              <summary>Your answer</summary>
              <p>{answer}</p>
            </details>}
          </div>
        </div>
        <footer className="answer-feedback-foot">{actions(true)}</footer>
      </DialogContent>
    </Dialog>
  </>
}

function FeedbackBody({ content }: { content: Coaching }) {
  return <>
    {(content.strengths.length > 0 || content.improvements.length > 0) && <div className="answer-feedback-columns">
      <Points title="Strengths" kind="strength" values={content.strengths} />
      <Points title="Improvements" kind="improvement" values={content.improvements} />
    </div>}
    {content.example && <section className="answer-feedback-example" aria-labelledby="answer-feedback-example">
      <h4 id="answer-feedback-example">Example answer</h4>
      <p className="answer-feedback-note">Illustrative wording. Replace the marked [placeholders] with your own facts and check every personal detail before using it.</p>
      <p className="answer-feedback-example-text"><Placeholders text={content.example} /></p>
    </section>}
  </>
}

function SavedAnswer({ answer }: { answer: string }) {
  return <div className="answer-feedback-saved"><h4>Your saved answer</h4><p>{answer}</p></div>
}

function Points({ title, kind, values }: { title: string; kind: 'strength' | 'improvement'; values: string[] }) {
  return values.length > 0 && <section className="answer-feedback-points" data-kind={kind}>
    <h4>{title}<span>{values.length}</span></h4>
    <ul>{values.map((value, index) => <li key={index}>{value}</li>)}</ul>
  </section>
}

/** Marks [placeholder] spans in example wording so the candidate sees what they must replace. */
function Placeholders({ text }: { text: string }): ReactNode {
  return text.split(/(\[[^\]\n]{1,80}\])/u).map((part, index) => index % 2
    ? <span key={index} className="answer-feedback-placeholder">{part}</span>
    : part)
}
