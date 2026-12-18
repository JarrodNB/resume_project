/** Show saved coaching separately from the candidate's answer and interviewer speech.
 * During the interview the feedback opens in a dialog as soon as it arrives, so it is read without
 * scrolling; closing it leaves a short bar to reopen it. Continue leaves the review step explicitly.
 * Saved review copies after the interview are read-only and stay inline. During a demo tour the
 * voice guide highlights the open dialog (its `interview-feedback` anchor).
 */
import { useState, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { SectionCard } from '@/components/SectionCard'

function coachingContent(value: unknown) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const content = value as Record<string, unknown>
  const strengths = Array.isArray(content.strengths) ? content.strengths.filter((item): item is string => typeof item === 'string') : []
  const improvements = Array.isArray(content.improvements) ? content.improvements.filter((item): item is string => typeof item === 'string') : []
  const example = typeof content.example_answer === 'string' ? content.example_answer : ''
  return strengths.length || improvements.length || example ? { strengths, improvements, example } : null
}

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
  const details = <div className="grid gap-4">
    {answer && <div className="grid gap-2"><h4 className="font-medium">Your saved answer</h4><p className="max-w-prose whitespace-pre-wrap break-words leading-relaxed">{answer}</p></div>}
    {content ? <>
      <div className="grid gap-4 md:grid-cols-2">
        <Points title="Strengths" values={content.strengths} />
        <Points title="Improvements" values={content.improvements} />
      </div>
      {content.example && <div className="grid gap-2 rounded-md bg-muted p-3">
        <h4 className="font-medium">Example answer</h4>
        <p className="text-xs text-muted-foreground">Illustrative wording. Replace [placeholders] with your own facts and check every personal detail before using it.</p>
        <p className="max-w-prose whitespace-pre-wrap break-words leading-relaxed">{content.example}</p>
      </div>}
    </> : <p>Your answer is saved. Feedback is unavailable; you can continue the interview.</p>}
  </div>
  if (!onContinue) return <SectionCard tone="career_contexts" title="Answer feedback" sectionId={sectionId} contentClassName="text-sm">{details}</SectionCard>
  return <ReviewFeedback details={details} busy={busy} continueDisabled={continueDisabled} onContinue={onContinue} onRetry={onRetry} />
}

/** Opens once per mount; the page remounts it for each new review. */
function ReviewFeedback({ details, busy, continueDisabled, onContinue, onRetry }: {
  details: ReactNode
  busy: boolean
  continueDisabled: boolean
  onContinue: () => void
  onRetry?: () => void
}) {
  const [open, setOpen] = useState(true)
  const actions = (autoFocus: boolean) => <>
    <Button autoFocus={autoFocus} disabled={busy || continueDisabled} onClick={onContinue}>{busy ? 'Continuing…' : 'Continue'}</Button>
    {onRetry && <Button variant="outline" disabled={busy || continueDisabled} onClick={onRetry}>Retry question</Button>}
  </>
  return <>
    <section aria-label="Answer feedback" className="grid gap-3 rounded-md border bg-muted/30 p-4 text-sm">
      <h3 className="text-base font-semibold">Answer feedback</h3>
      <p className="text-muted-foreground">Your feedback is ready. Read it, then continue or retry this question.</p>
      <div className="flex flex-wrap gap-3">
        <Button variant="outline" onClick={() => setOpen(true)}>View feedback</Button>
        {actions(false)}
      </div>
    </section>
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent aria-describedby={undefined} data-tour="interview-feedback" className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader><DialogTitle>Answer feedback</DialogTitle></DialogHeader>
        {details}
        <DialogFooter>{actions(true)}</DialogFooter>
      </DialogContent>
    </Dialog>
  </>
}

function Points({ title, values }: { title: string; values: string[] }) {
  return values.length > 0 && <div className="grid content-start gap-2">
    <h4 className="font-medium">{title}</h4>
    <ul className="list-disc space-y-2 pl-5">{values.map((value, index) => <li key={index} className="max-w-prose break-words leading-relaxed">{value}</li>)}</ul>
  </div>
}
