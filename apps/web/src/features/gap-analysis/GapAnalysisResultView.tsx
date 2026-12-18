/**
 * A finished comparison on the Fit tab: the summary, then requirements grouped by what needs the
 * user, starting with gaps to fill. Saving or dismissing moves a row to another group, which removes
 * the button that was pressed, so keyboard focus returns to the top of the results. Saved answers
 * do not change the AI verdict; hide the broad summary while answered gaps remain to avoid
 * presenting its missing-evidence claims as current facts.
 */
import { useRef, type ReactNode } from 'react'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import { groupAssessments } from './groupAssessments'
import { CollapsedRequirementRow, DismissedRequirementRow, OpenRequirementRow } from './RequirementAssessmentItem'
import type { AssessedRequirement, GapAnalysisResult } from './parseGapAnalysisResult'
import type { SavedGapResponse } from './savedGapResponse'

/** Shows the summary and every assessed requirement in its group. */
export function GapAnalysisResultView({
  jobId,
  analysis,
  responses,
  dismissedRequirements,
  comparedNote,
}: {
  jobId: string
  analysis: GapAnalysisResult
  responses: SavedGapResponse[]
  dismissedRequirements: string[]
  comparedNote: ReactNode
}) {
  const resultsRef = useRef<HTMLDivElement>(null)
  const groups = groupAssessments(analysis.assessments, responses.map((item) => item.requirement), dismissedRequirements)
  const hasAnsweredGaps = analysis.assessments.some((assessment) =>
    assessment.verdict !== 'met' && responses.some((response) => response.requirement === assessment.requirement),
  )
  const responseFor = (assessment: AssessedRequirement) => responses.find((item) => item.requirement === assessment.requirement) ?? null
  const onMoved = () => resultsRef.current?.focus({ preventScroll: true })
  const rowProps = (assessment: AssessedRequirement) => ({ jobId, assessment, response: responseFor(assessment), onMoved })

  return (
    <div ref={resultsRef} tabIndex={-1} className="grid gap-7 outline-none">
      {analysis.warnings.length > 0 && (
        <div className="grid gap-1">
          {analysis.warnings.map((warning) => (
            <p key={warning} className="text-sm text-muted-foreground">
              {warning}
            </p>
          ))}
        </div>
      )}
      <section aria-label="Comparison summary" className="grid gap-3 border-l-4 border-foreground bg-muted py-4 pr-4 pl-5">
        {hasAnsweredGaps ? (
          <p className="max-w-[65ch]" role="status">
            Your saved answers are shown below and are available when writing your resume. The findings are from your last comparison.
          </p>
        ) : analysis.summary && <p className="max-w-[60ch] text-lg leading-snug font-semibold">{analysis.summary}</p>}
        <p className="flex flex-wrap items-center gap-2">
          {groups.gaps.length > 0 && <Badge variant="outline" className="border-signal-action text-signal-action-text">{groups.gaps.length} {groups.gaps.length === 1 ? 'gap' : 'gaps'}</Badge>}
          {groups.couldBeStronger.length > 0 && <Badge variant="outline" className="border-foreground text-foreground">{groups.couldBeStronger.length} partly met</Badge>}
          {groups.met.length > 0 && <Badge variant="outline" className="border-signal-done text-signal-done-text">{groups.met.length} met</Badge>}
        </p>
        {(groups.gaps.length > 0 || groups.couldBeStronger.length > 0) && (
          <p className="text-sm text-muted-foreground">Add real details to cover these, or dismiss what you can't answer.</p>
        )}
        <div className="border-t border-border pt-3">{comparedNote}</div>
      </section>
      <RequirementGroup tour={groups.gaps.length > 0 ? 'job-gap-open' : undefined} title="Gaps to fill" count={`${groups.gaps.length} ${groups.gaps.length === 1 ? 'gap' : 'gaps'}`} countClass="border-signal-action text-signal-action-text" empty={groups.gaps.length === 0}>
        {groups.gaps.map((assessment) => <OpenRequirementRow key={assessment.requirement} {...rowProps(assessment)} />)}
      </RequirementGroup>
      <RequirementGroup tour={groups.gaps.length === 0 ? 'job-gap-open' : undefined} title="Could be stronger" count={`${groups.couldBeStronger.length} partly met`} countClass="border-foreground text-foreground" empty={groups.couldBeStronger.length === 0}>
        {groups.couldBeStronger.map((assessment) => <OpenRequirementRow key={assessment.requirement} {...rowProps(assessment)} />)}
      </RequirementGroup>
      <RequirementGroup title="Answered" count={`${groups.answered.length} answered`} countClass="border-foreground text-foreground" empty={groups.answered.length === 0}>
        {groups.answered.map((assessment) => <OpenRequirementRow key={assessment.requirement} {...rowProps(assessment)} />)}
      </RequirementGroup>
      <RequirementGroup title="Met" count={`${groups.met.length} met`} countClass="border-signal-done text-signal-done-text" empty={groups.met.length === 0}>
        {groups.met.map((assessment) => <CollapsedRequirementRow key={assessment.requirement} {...rowProps(assessment)} />)}
      </RequirementGroup>
      <RequirementGroup title="Nice to have" empty={groups.niceToHave.length === 0}>
        {groups.niceToHave.map((assessment) => <CollapsedRequirementRow key={assessment.requirement} {...rowProps(assessment)} />)}
      </RequirementGroup>
      <RequirementGroup title="Dismissed" empty={groups.dismissed.length === 0}>
        {groups.dismissed.map((assessment) => <DismissedRequirementRow key={assessment.requirement} jobId={jobId} assessment={assessment} onMoved={onMoved} />)}
      </RequirementGroup>
    </div>
  )
}

/** A titled group of rows on an ink rule; nothing when empty. */
function RequirementGroup({
  tour,
  title,
  count,
  countClass,
  empty,
  children,
}: {
  /** The demo guide's anchor for the open requirements a visitor can answer (gaps, else partly met). */
  tour?: 'job-gap-open'
  title: string
  count?: string
  countClass?: string
  empty: boolean
  children: ReactNode
}) {
  if (empty) return null
  return (
    <section data-tour={tour}>
      <h3 className="flex items-center gap-2 border-b-2 border-foreground pb-2.5 text-base leading-tight font-bold">
        {title}
        {count && <Badge variant="outline" className={cn(countClass)}>{count}</Badge>}
      </h3>
      <ul>{children}</ul>
    </section>
  )
}
