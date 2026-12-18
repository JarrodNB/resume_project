/** The fixed lists the voice guide may use to move the app: the pages it may open, the
 * `data-tour` anchors it may highlight and the few buttons it may press (the on-request demos use
 * the same lists). These match "UI tools" and "New pages and anchors" in
 * docs/architecture/demo-guide.md; anything outside them is refused. Also works out which tour
 * page a URL is. */

/** Pages the guide may open with `guide.navigate`. The `job*` pages need a saved job's title. */
export const TOUR_PAGES = ['home', 'library', 'jobs', 'job', 'job_resume', 'job_resume_write', 'job_interview', 'practice', 'chat'] as const
export type TourPage = (typeof TOUR_PAGES)[number]

/** Pages that belong to one saved job, so `guide.navigate` needs `jobTitle` for them. */
export const JOB_TOUR_PAGES = ['job', 'job_resume', 'job_resume_write', 'job_interview'] as const satisfies readonly TourPage[]
export type JobTourPage = (typeof JOB_TOUR_PAGES)[number]

/** Elements marked `data-tour="<anchor>"` that the guide may highlight. */
export const TOUR_ANCHORS = [
  'nav-library', 'nav-jobs', 'nav-practice', 'nav-chat',
  'library-summary', 'library-experience', 'library-skills', 'library-career-context',
  'jobs-list', 'jobs-add', 'job-posting', 'job-gap-analysis', 'job-resume-tab', 'job-interview-tab', 'practice-questions',
  'resume-start-writing', 'resume-draft', 'resume-save', 'interview-setup-conversation', 'interview-setup-type',
  'interview-setup-difficulty', 'interview-setup-interviewer', 'interview-setup-length', 'interview-length-short',
  'interview-start', 'interview-answer-settings', 'interview-mic-tap', 'interview-enter-room', 'interview-answer',
  'interview-feedback', 'chat-new', 'chat-message', 'chat-reply', 'resume-export', 'job-gap-open',
] as const
export type TourAnchor = (typeof TOUR_ANCHORS)[number]

/** The buttons the demo guide may press with `guide.press`: starting and saving the resume draft,
 * picking the short round, the tap-to-record microphone (so no microphone opens while the guide
 * types Maya's answers), the interview setup's next button, entering the interview room and
 * starting a new chat (for the career chat demo). */
export const TOUR_PRESS_ANCHORS = [
  'resume-start-writing', 'resume-save', 'interview-length-short', 'interview-mic-tap', 'interview-start',
  'interview-enter-room', 'chat-new',
] as const satisfies readonly TourAnchor[]
export type TourPressAnchor = (typeof TOUR_PRESS_ANCHORS)[number]

export function isTourPage(value: unknown): value is TourPage {
  return typeof value === 'string' && (TOUR_PAGES as readonly string[]).includes(value)
}

export function isJobTourPage(page: TourPage): page is JobTourPage {
  return (JOB_TOUR_PAGES as readonly string[]).includes(page)
}

export function isTourAnchor(value: unknown): value is TourAnchor {
  return typeof value === 'string' && (TOUR_ANCHORS as readonly string[]).includes(value)
}

export function isTourPressAnchor(value: unknown): value is TourPressAnchor {
  return typeof value === 'string' && (TOUR_PRESS_ANCHORS as readonly string[]).includes(value)
}

/** Where a page lives. Job pages take the saved job's id. */
export function tourPagePath(page: TourPage, jobId?: string): string {
  switch (page) {
    case 'home': return '/'
    case 'library': return '/library'
    case 'jobs': return '/jobs'
    case 'practice': return '/practice/questions'
    case 'chat': return '/chat'
    case 'job': return `/jobs/${jobId}`
    case 'job_resume': return `/jobs/${jobId}/resume`
    // Opening the write route directly skips the "Compare this job first?" dialog.
    case 'job_resume_write': return `/jobs/${jobId}/resume/write`
    case 'job_interview': return `/jobs/${jobId}/interview`
  }
}

/** Plain names the guide reads back in `guide.describe_screen`. */
export const TOUR_PAGE_NAMES: Record<TourPage | 'other', string> = {
  home: 'Home',
  library: 'the career library',
  jobs: 'the saved jobs list',
  job: 'a saved job',
  job_resume: "a saved job's Resume tab",
  job_resume_write: "a saved job's write-a-resume page",
  job_interview: "a saved job's Interview tab",
  practice: 'the practice questions page',
  chat: 'Chat',
  other: 'a page outside the tour',
}

/** Paths under /jobs that are not one saved job. */
const JOBS_SUBPAGES = new Set(['find', 'new', 'paste'])

/** Which tour page a path is, and the saved job's id on job pages. Other paths are `other`. */
export function tourPageForPath(pathname: string): { page: TourPage | 'other'; jobId: string | null } {
  const path = pathname.replace(/\/+$/, '') || '/'
  if (path === '/') return { page: 'home', jobId: null }
  if (path === '/library') return { page: 'library', jobId: null }
  if (path === '/jobs') return { page: 'jobs', jobId: null }
  if (path === '/practice/questions') return { page: 'practice', jobId: null }
  if (path === '/chat' || path.startsWith('/chat/')) return { page: 'chat', jobId: null }
  const job = /^\/jobs\/([^/]+)(?:\/([^/]+))?(?:\/([^/]+))?/.exec(path)
  if (job && !JOBS_SUBPAGES.has(job[1])) {
    const tab = job[2] ?? ''
    if (tab === '') return { page: 'job', jobId: job[1] }
    if (tab === 'resume') return { page: job[3] === 'write' ? 'job_resume_write' : 'job_resume', jobId: job[1] }
    if (tab === 'interview') return { page: 'job_interview', jobId: job[1] }
    return { page: 'other', jobId: job[1] }
  }
  return { page: 'other', jobId: null }
}

/** A practice interview's own page (`/practice/interviews/:id`). It isn't a page the guide opens,
 * but the visitor reaches it from a job's Interview tab, so the screen description names it. */
export function isInterviewRoomPath(pathname: string) {
  return /^\/practice\/interviews\/[^/]+\/?$/.test(pathname)
}
