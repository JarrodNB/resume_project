/** Lets app pages tell the voice guide about AI work they show (a resume being written, an
 * interview in progress, a chat reply), without the pages knowing anything about the tour.
 *
 * `AppLayout` makes one hub and shares it through `GuideWorkContext`. Pages use the hooks in
 * `useGuideWork.ts`; the guide room connects a sender while the tour runs. Each change is sent to
 * the guide once as `guide.work_update` `{ work, status }` (fixed words, never page text; see
 * "Work updates" in docs/architecture/demo-guide.md). With no tour running nothing is sent, and
 * outside `AppLayout` the context's default hub ignores everything. The hub also remembers what
 * work the current page shows, so `guide.describe_screen` can say it.
 */
import { createContext } from 'react'

/** The RPC method the guide agent answers with `{ ok }`. */
export const GUIDE_WORK_UPDATE_METHOD = 'guide.work_update'

/** The allowed status words for each kind of work. */
export const GUIDE_WORK_STATUSES = {
  tailor_resume: ['started', 'completed', 'failed', 'refused'],
  interview: ['preparing', 'ready', 'active', 'answered', 'reviewed', 'left', 'failed', 'refused'],
  chat: ['answering', 'answered', 'failed', 'refused'],
} as const
export type GuideWork = keyof typeof GUIDE_WORK_STATUSES
export type GuideWorkStatus<W extends GuideWork = GuideWork> = (typeof GUIDE_WORK_STATUSES)[W][number]

/** What the page shows about one piece of work right now. `question` and `questions` say where an
 * active interview is ("question 2 of 5"); `questionText` is the interviewer's question on screen
 * (Careerdrafter's own generated text), so the demo guide can answer it as Maya. */
export interface GuideWorkScreen<W extends GuideWork = GuideWork> {
  work: W
  status: GuideWorkStatus<W>
  question?: number
  questions?: number
  questionText?: string
}

/** Sends one update to the guide. Returns false when it couldn't be sent (no guide in the room). */
export type GuideWorkSender = (work: GuideWork, status: GuideWorkStatus) => boolean

export interface GuideWorkHub {
  /** Tells the guide that this work changed. Does nothing with no tour, or when the guide was
   * already told this status for this work. */
  report: <W extends GuideWork>(work: W, status: GuideWorkStatus<W>) => void
  /** Records what the page shows. Returns a function that removes it (only it, not a newer one). */
  show: (screen: GuideWorkScreen) => () => void
  /** What the current page shows, oldest first. */
  onScreen: () => GuideWorkScreen[]
  /** The guide room connects its sender while the tour runs, and null when it stops. */
  connect: (sender: GuideWorkSender | null) => void
}

export function createGuideWorkHub(): GuideWorkHub {
  let sender: GuideWorkSender | null = null
  const lastSent = new Map<GuideWork, GuideWorkStatus>()
  const screens = new Map<GuideWork, GuideWorkScreen>()
  return {
    report(work, status) {
      if (!sender || lastSent.get(work) === status) return
      if (sender(work, status)) lastSent.set(work, status)
    },
    show(screen) {
      screens.set(screen.work, screen)
      return () => { if (screens.get(screen.work) === screen) screens.delete(screen.work) }
    },
    onScreen: () => [...screens.values()],
    connect(next) {
      sender = next
      // A new tour starts with a guide that has heard nothing yet.
      lastSent.clear()
    },
  }
}

const IGNORED: GuideWorkHub = { report: () => {}, show: () => () => {}, onScreen: () => [], connect: () => {} }

export const GuideWorkContext = createContext<GuideWorkHub>(IGNORED)
