/** Hooks pages use to tell the voice guide about AI work (see `guideWork.ts`). Both are harmless
 * for real accounts: with no tour running nothing is sent anywhere.
 *
 * `useGuideWorkStatus` is for a state the page shows (writing, ready, a question on screen): it
 * reports each new status once and keeps the page's state readable by `guide.describe_screen` while
 * the page is open. `useGuideWorkReport` is for one-off events (an answer was submitted, the
 * visitor left, a start was refused).
 */
import { use, useEffect } from 'react'
import { GuideWorkContext, type GuideWork, type GuideWorkStatus } from './guideWork'

/** Reports a one-off event to the guide. Stable across renders. */
export function useGuideWorkReport() {
  return use(GuideWorkContext).report
}

/** Reports `status` whenever it changes (null reports nothing), and keeps what the page shows for
 * the screen description: `screen` when given, otherwise the same status. */
export function useGuideWorkStatus<W extends GuideWork>(
  work: W,
  status: GuideWorkStatus<W> | null,
  screen?: { status: GuideWorkStatus<W>; question?: number; questions?: number; questionText?: string } | null,
) {
  const hub = use(GuideWorkContext)
  useEffect(() => { if (status) hub.report(work, status) }, [hub, work, status])
  const shown = screen === undefined ? status : screen?.status ?? null
  const question = screen?.question
  const questions = screen?.questions
  const questionText = screen?.questionText
  useEffect(() => {
    if (!shown) return
    return hub.show({ work, status: shown, question, questions, questionText })
  }, [hub, work, shown, question, questions, questionText])
}
