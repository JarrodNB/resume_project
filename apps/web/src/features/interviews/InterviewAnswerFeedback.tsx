/** Show saved coaching separately from the candidate's answer and interviewer speech.
 * During the interview, Continue leaves the review step explicitly; saved review copies are read-only.
 */
import { Button } from '@/components/ui/button'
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
  const body = <div className="grid gap-4">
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
    {onContinue && <div className="flex flex-wrap gap-3">
      <Button disabled={busy || continueDisabled} onClick={onContinue}>{busy ? 'Continuing…' : 'Continue'}</Button>
      {onRetry && <Button variant="outline" disabled={busy || continueDisabled} onClick={onRetry}>Retry question</Button>}
    </div>}
  </div>
  return onContinue ? <section aria-label="Answer feedback" className="grid gap-4 rounded-md border bg-muted/30 p-4 text-sm">
    <h3 className="text-base font-semibold">Answer feedback</h3>{body}
  </section> : <SectionCard tone="career_contexts" title="Answer feedback" sectionId={sectionId} contentClassName="text-sm">{body}</SectionCard>
}

function Points({ title, values }: { title: string; values: string[] }) {
  return values.length > 0 && <div className="grid content-start gap-2">
    <h4 className="font-medium">{title}</h4>
    <ul className="list-disc space-y-2 pl-5">{values.map((value, index) => <li key={index} className="max-w-prose break-words leading-relaxed">{value}</li>)}</ul>
  </div>
}
