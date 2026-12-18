/** The voice guide's UI tools: what the browser does when the guide agent calls it over LiveKit RPC.
 *
 * There are exactly six methods (`guide.navigate`, `guide.highlight`, `guide.describe_screen`,
 * `guide.press`, `guide.answer`, `guide.ask_chat`), each taking a small JSON object and answering a small JSON
 * object. Only the pages, anchors and pressable buttons in `tourTargets.ts` are allowed; anything else, malformed JSON or unknown fields answer
 * `{ "ok": false, "error": "..." }` instead of doing something. Job pages open the visitor's own
 * saved job whose title matches (ignoring case and extra spaces), found through the saved jobs query.
 *
 * Navigation never takes the page out from under the visitor: it is refused while a dialog is open
 * or a text field with text in it has focus, and it reports a failure when the app's own unsaved
 * changes warning stops the move. A highlight waits briefly for its part to appear, since a page the
 * guide just opened may still be loading. Every answer comes well inside the agent's 5 s RPC timeout.
 * The screen description also says, in fixed sentences, what AI work the page shows (a resume
 * being written or ready, an interview preparing or on question N of M), read from what the pages
 * report through `guideWork.ts`, and on an interview question, the question itself.
 *
 * The demo guide runs the real AI work itself, so the visitor only has to watch. `guide.press`
 * outlines one allowlisted button (Start writing, Save resume, the Short round, the interview
 * setup's next button, Enter interview room) and clicks it a moment later, through the app's own
 * button and code path. `guide.answer` types the guide's answer as Maya into the interview answer
 * box and presses Submit answer. `guide.ask_chat` (the career chat demo) types one fixed sample
 * question, held here rather than sent by the agent, into the open chat's message box and presses
 * Send message. All three refuse rather than act over the visitor: while a dialog is
 * open, when the box already holds text, or once the visitor has paused the tour (checked
 * again after every wait and right before the click; that refusal carries `paused: true`, so the
 * guide does the step again when they resume). See docs/architecture/demo-guide.md.
 */
import type { ApolloClient } from '@apollo/client'
import { JOB_QUERY, JOBS_QUERY } from '@/features/jobs/jobsOperations'
import type { GuideWorkScreen } from './guideWork'
import { clearTourHighlight, findTourAnchor, highlightTourAnchor, visibleTourAnchors } from './tourHighlight'
import { isInterviewRoomPath, isJobTourPage, isTourAnchor, isTourPage, isTourPressAnchor, TOUR_PAGE_NAMES, tourPageForPath, tourPagePath } from './tourTargets'

export const GUIDE_RPC_METHODS = ['guide.navigate', 'guide.highlight', 'guide.describe_screen', 'guide.press', 'guide.answer', 'guide.ask_chat'] as const
export type GuideRpcMethod = (typeof GUIDE_RPC_METHODS)[number]

export interface GuideToolContext {
  client: ApolloClient
  /** Opens an app path with the router. */
  navigate: (path: string) => void | Promise<void>
  /** The path the visitor is on right now. */
  currentPath: () => string
  /** The AI work the current page shows (see `guideWork.ts`). */
  workOnScreen?: () => readonly GuideWorkScreen[]
  /** Whether the visitor has paused the tour (see `guideTakeOver.ts`); a paused tour gets no presses or answers. */
  paused?: () => boolean
}

/** At most this many saved job titles are read back, to keep the guide's answer short. */
const MAX_TITLES_READ = 6
const MAX_JOB_TITLE_LENGTH = 200
/** How long navigation may take to reach the new page before it counts as stopped. */
export const NAVIGATE_WAIT_MS = 1_000
/** How long a highlight waits for its part to appear on the page. */
export const HIGHLIGHT_WAIT_MS = 1_500
const POLL_MS = 50
/** How long a pressed button stays outlined before it is clicked, so the visitor sees what happens. */
export const PRESS_SHOW_MS = 700
/** How long a press waits for its button to become enabled (a form still settling). */
export const ENABLE_WAIT_MS = 1_500
/** Longest answer the guide may type, in characters (the answer box takes 4,000). */
export const MAX_GUIDE_ANSWER_LENGTH = 1_500
/** The question `guide.ask_chat` sends, as Maya, in the career chat demo. */
export const GUIDE_CHAT_QUESTION = 'Which of my experiences fit my saved jobs best, and what should I strengthen?'
/** Characters of the interviewer's question read back in the screen description. */
const MAX_QUESTION_READ = 600
export const UNSAVED_CHANGES_ERROR = 'The visitor has unsaved changes on this page.'
export const DIALOG_OPEN_ERROR = 'The visitor has a dialog open. Wait until they close it.'
export const TYPING_ERROR = 'The visitor is typing in a text field. Wait until they finish.'
export const PAUSED_ERROR = 'The visitor paused the tour, so nothing was pressed.'

class ToolRefusal extends Error {}
/** The visitor paused the tour; answered with `paused: true` so the guide redoes the step on resume. */
class PausedRefusal extends ToolRefusal {
  constructor() { super(PAUSED_ERROR) }
}

/** Builds the six handlers. Each takes the raw RPC payload and resolves to the JSON answer. */
export function createGuideTools(context: GuideToolContext): Record<GuideRpcMethod, (payload: string) => Promise<string>> {
  const stopIfPaused = () => { if (context.paused?.()) throw new PausedRefusal() }
  return {
    'guide.navigate': (payload) => answer(() => navigateTo(context, readPayload(payload, ['page', 'jobTitle']))),
    'guide.highlight': (payload) => answer(async () => {
      const { anchor } = readPayload(payload, ['anchor'])
      if (!isTourAnchor(anchor)) throw new ToolRefusal(`Unknown anchor: ${describeValue(anchor)}.`)
      await waitUntil(() => findTourAnchor(anchor) !== null, HIGHLIGHT_WAIT_MS)
      return { visible: highlightTourAnchor(anchor) }
    }),
    'guide.describe_screen': (payload) => answer(async () => {
      readPayload(payload, [])
      const path = context.currentPath()
      const { page, jobId } = tourPageForPath(path)
      // `jobTitles` is data for the agent's code (it opens a saved job by exact title), never read out.
      const jobTitles = await savedJobTitles(context.client)
      return { page, description: describeScreen(context.client, path, page, jobId, context.workOnScreen?.() ?? []), jobTitles }
    }),
    'guide.press': (payload) => answer(async () => {
      const { anchor } = readPayload(payload, ['anchor'])
      if (!isTourPressAnchor(anchor)) throw new ToolRefusal(`The guide can't press ${describeValue(anchor)}.`)
      stopIfPaused()
      if (dialogOpen()) throw new ToolRefusal(DIALOG_OPEN_ERROR)
      const button = await enabledControl(() => findTourAnchor(anchor))
      stopIfPaused()
      if (!button) throw new ToolRefusal(`The ${anchor} button isn't on screen or can't be pressed right now.`)
      highlightTourAnchor(anchor)
      await new Promise((resolve) => setTimeout(resolve, PRESS_SHOW_MS))
      stopIfPaused()
      if (!button.isConnected) throw new ToolRefusal(`The ${anchor} button went away before it was pressed.`)
      button.click()
      return { pressed: true }
    }),
    'guide.answer': (payload) => answer(async () => {
      const { text } = readPayload(payload, ['text'])
      if (typeof text !== 'string' || !text.trim()) throw new ToolRefusal('The answer needs some text.')
      if (text.length > MAX_GUIDE_ANSWER_LENGTH) throw new ToolRefusal(`Keep the answer under ${MAX_GUIDE_ANSWER_LENGTH} characters.`)
      stopIfPaused()
      if (dialogOpen()) throw new ToolRefusal(DIALOG_OPEN_ERROR)
      const box = findTourAnchor('interview-answer')
      if (!(box instanceof HTMLTextAreaElement) || box.disabled) throw new ToolRefusal("There's no interview answer box to type in right now.")
      if (box.value.trim()) throw new ToolRefusal(TYPING_ERROR)
      typeInto(box, text.trim())
      highlightTourAnchor('interview-answer')
      // Paused after typing: take the guide's text back out, so the box is empty when it tries again.
      const stopIfPausedAfterTyping = () => {
        if (context.paused?.()) typeInto(box, '')
        stopIfPaused()
      }
      const submit = await enabledControl(() => document.querySelector<HTMLElement>('[data-tour="interview-submit"]'))
      stopIfPausedAfterTyping()
      if (!submit) throw new ToolRefusal("The answer was typed, but Submit answer can't be pressed right now.")
      await new Promise((resolve) => setTimeout(resolve, PRESS_SHOW_MS))
      stopIfPausedAfterTyping()
      submit.click()
      return { submitted: true }
    }),
    'guide.ask_chat': (payload) => answer(async () => {
      readPayload(payload, [])
      stopIfPaused()
      if (dialogOpen()) throw new ToolRefusal(DIALOG_OPEN_ERROR)
      const box = await enabledControl(() => findTourAnchor('chat-message'))
      stopIfPaused()
      if (!(box instanceof HTMLTextAreaElement)) throw new ToolRefusal("There's no chat message box to type in right now.")
      if (box.value.trim()) throw new ToolRefusal(TYPING_ERROR)
      typeInto(box, GUIDE_CHAT_QUESTION)
      highlightTourAnchor('chat-message')
      const stopIfPausedAfterTyping = () => {
        if (context.paused?.()) typeInto(box, '')
        stopIfPaused()
      }
      const send = await enabledControl(() => document.querySelector<HTMLElement>('[data-tour="chat-send"]'))
      stopIfPausedAfterTyping()
      if (!send) throw new ToolRefusal("The question was typed, but Send message can't be pressed right now.")
      await new Promise((resolve) => setTimeout(resolve, PRESS_SHOW_MS))
      stopIfPausedAfterTyping()
      send.click()
      return { sent: true }
    }),
  }
}

/** The control once it is on screen and enabled (a disabled button, or a label around a disabled
 * input, waits), or null when that doesn't happen in time. */
async function enabledControl(find: () => HTMLElement | null): Promise<HTMLElement | null> {
  const usable = () => {
    const control = find()
    if (!control) return false
    const input = control instanceof HTMLLabelElement ? control.querySelector('input') : control
    return !(input as HTMLButtonElement | HTMLInputElement | null)?.disabled
  }
  return await waitUntil(usable, HIGHLIGHT_WAIT_MS + ENABLE_WAIT_MS) ? find() : null
}

/** Sets a React-controlled text box's value the way typing would, so the app's own state updates. */
function typeInto(box: HTMLTextAreaElement, text: string) {
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set?.call(box, text)
  box.dispatchEvent(new Event('input', { bubbles: true }))
}

function dialogOpen() {
  return document.querySelector('[role="dialog"], [role="alertdialog"], dialog[open]') !== null
}

async function answer(run: () => Promise<Record<string, unknown>>) {
  try {
    return JSON.stringify({ ok: true, ...await run() })
  } catch (cause) {
    const error = cause instanceof ToolRefusal ? cause.message : 'The browser could not do that.'
    return JSON.stringify(cause instanceof PausedRefusal ? { ok: false, error, paused: true } : { ok: false, error })
  }
}

/** Parses the payload as a JSON object holding only the allowed fields. */
function readPayload(payload: string, allowed: string[]): Record<string, unknown> {
  let value: unknown
  try { value = JSON.parse(payload || '{}') } catch { throw new ToolRefusal('The payload is not valid JSON.') }
  if (typeof value !== 'object' || value === null || Array.isArray(value)) throw new ToolRefusal('The payload must be a JSON object.')
  const unknown = Object.keys(value).filter((key) => !allowed.includes(key))
  if (unknown.length) throw new ToolRefusal(`Unknown field: ${unknown.join(', ')}.`)
  return value as Record<string, unknown>
}

async function navigateTo(context: GuideToolContext, { page, jobTitle }: Record<string, unknown>) {
  if (!isTourPage(page)) throw new ToolRefusal(`Unknown page: ${describeValue(page)}.`)
  let path: string
  let jobId: string | null = null
  if (isJobTourPage(page)) {
    if (typeof jobTitle !== 'string' || !jobTitle.trim() || jobTitle.length > MAX_JOB_TITLE_LENGTH) {
      throw new ToolRefusal(`The ${page} page needs jobTitle, a saved job's title.`)
    }
    jobId = await savedJobIdForTitle(context.client, jobTitle)
    path = tourPagePath(page, jobId)
  } else {
    if (jobTitle !== undefined && jobTitle !== null) throw new ToolRefusal(`The ${page} page takes no jobTitle.`)
    path = tourPagePath(page)
  }
  const busy = visitorBusyReason()
  if (busy) throw new ToolRefusal(busy)
  clearTourHighlight()
  await context.navigate(path)
  // An unsaved changes warning stops the move without an error, so check where the visitor is.
  const arrived = await waitUntil(() => {
    const here = tourPageForPath(context.currentPath())
    return here.page === page && (jobId === null || here.jobId === jobId)
  }, NAVIGATE_WAIT_MS)
  if (!arrived) throw new ToolRefusal(UNSAVED_CHANGES_ERROR)
  return { page }
}

/** Why moving the page now would get in the visitor's way, or null when it wouldn't. Some edit
 * dialogs have no unsaved changes warning, so an open dialog or a filled-in focused field means wait. */
function visitorBusyReason(): string | null {
  if (dialogOpen()) return DIALOG_OPEN_ERROR
  const active = document.activeElement
  const typed = active instanceof HTMLTextAreaElement
    || (active instanceof HTMLInputElement && TEXT_INPUT_TYPES.has(active.type))
    ? active.value
    : active instanceof HTMLElement && active.isContentEditable ? active.textContent ?? '' : ''
  return typed.trim() ? TYPING_ERROR : null
}

const TEXT_INPUT_TYPES = new Set(['text', 'search', 'email', 'url', 'tel', 'number', 'password'])

/** Checks again every few milliseconds until `check` passes or the time runs out. */
async function waitUntil(check: () => boolean, timeoutMs: number) {
  const deadline = Date.now() + timeoutMs
  while (!check()) {
    if (Date.now() >= deadline) return false
    await new Promise((resolve) => setTimeout(resolve, POLL_MS))
  }
  return true
}

function sameTitle(left: string, right: string) {
  const normal = (text: string) => text.trim().replace(/\s+/g, ' ').toLowerCase()
  return normal(left) === normal(right)
}

async function savedJobIdForTitle(client: ApolloClient, jobTitle: string) {
  const { data } = await client.query({ query: JOBS_QUERY, fetchPolicy: 'cache-first' })
  const jobs = data?.jobs ?? []
  const job = jobs.find((candidate) => sameTitle(candidate.title, jobTitle))
  if (job) return job.id
  const titles = jobs.slice(0, MAX_TITLES_READ).map((candidate) => candidate.title)
  throw new ToolRefusal(titles.length
    ? `No saved job is titled "${jobTitle.trim()}". Saved jobs: ${titles.join('; ')}.`
    : 'There are no saved jobs.')
}

/** The visitor's saved job titles (a few), or the cached ones when they can't be fetched. */
async function savedJobTitles(client: ApolloClient) {
  try {
    const { data } = await client.query({ query: JOBS_QUERY, fetchPolicy: 'cache-first' })
    return (data?.jobs ?? []).slice(0, MAX_TITLES_READ).map((job) => job.title)
  } catch {
    return cachedJobTitles(client)
  }
}

/** A few short sentences: the page (and its job), the anchors on screen, listed job titles, and
 * the AI work the page shows. */
function describeScreen(client: ApolloClient, path: string, page: ReturnType<typeof tourPageForPath>['page'], jobId: string | null, work: readonly GuideWorkScreen[]) {
  const jobTitle = jobId ? cachedJobTitle(client, jobId) : null
  const where = page === 'other' && isInterviewRoomPath(path)
    ? 'The visitor is in a practice interview.'
    : `The visitor is on ${TOUR_PAGE_NAMES[page]}${jobTitle ? `, "${jobTitle}"` : ''}.`
  const anchors = visibleTourAnchors()
  const shown = [anchors.length ? `Highlightable parts on screen: ${anchors.join(', ')}` : 'No highlightable parts are on screen']
  if (page === 'jobs' && anchors.includes('jobs-list')) {
    const titles = cachedJobTitles(client)
    if (titles.length) shown.push(`saved jobs listed: ${titles.join('; ')}`)
  }
  return [where, `${shown.join('; ')}.`, ...work.map(describeWork).filter(Boolean)].join(' ')
}

/** A fixed sentence for the AI work a page shows. Only numbers and the interviewer's question (the
 * app's own generated text) come from the page. */
function describeWork(screen: GuideWorkScreen): string {
  if (screen.work === 'chat') {
    switch (screen.status) {
      case 'answering': return 'The career chat is writing a reply.'
      case 'answered': return "The career chat's reply is on screen."
      case 'failed': return "The career chat couldn't reply."
      default: return ''
    }
  }
  if (screen.work === 'tailor_resume') {
    switch (screen.status) {
      case 'started': return 'A resume draft is being written; it usually takes about a minute.'
      case 'completed': return 'The resume draft is ready to review.'
      case 'failed': return "The resume draft couldn't be written."
      case 'refused': return "The resume draft couldn't start; the page says why."
      default: return ''
    }
  }
  switch (screen.status) {
    case 'preparing': return 'The interview questions are being prepared.'
    case 'ready': return 'The interview is ready to enter.'
    case 'active': return screen.question && screen.questions
      ? `The interview is on question ${screen.question} of ${screen.questions}.${screen.questionText?.trim() ? ` The interviewer asked: "${screen.questionText.trim().slice(0, MAX_QUESTION_READ)}"` : ''}`
      : 'The interview is waiting for its next question.'
    case 'answered': return 'The visitor submitted an answer and the interviewer is replying.'
    case 'reviewed': return 'Feedback on the answer is on screen, waiting for Continue.'
    case 'failed': return 'The interview hit a problem.'
    case 'refused': return "The interview couldn't start; the page says why."
    default: return ''
  }
}

function cachedJobTitles(client: ApolloClient) {
  try {
    return (client.readQuery({ query: JOBS_QUERY })?.jobs ?? []).slice(0, MAX_TITLES_READ).map((job) => job.title)
  } catch { return [] }
}

function cachedJobTitle(client: ApolloClient, jobId: string) {
  try {
    return client.readQuery({ query: JOB_QUERY, variables: { id: jobId } })?.job?.title
      ?? client.readQuery({ query: JOBS_QUERY })?.jobs.find((job) => job.id === jobId)?.title
      ?? null
  } catch { return null }
}

function describeValue(value: unknown) {
  return typeof value === 'string' ? `"${value.slice(0, 60)}"` : 'missing'
}
