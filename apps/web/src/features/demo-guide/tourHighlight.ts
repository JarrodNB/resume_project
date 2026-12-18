/** Finds and outlines the page parts the voice guide points at.
 *
 * A part is any element marked `data-tour="<anchor>"`. Highlighting adds the `tour-highlight` class
 * (an ink ring, see index.css) until the guide highlights something else or changes page, at most
 * TOUR_HIGHLIGHT_MS (longer than any line the guide says about a part), and scrolls only when the part isn't fully on
 * screen: a short part to the middle, a tall one (most of the screen) to its top, so the page
 * around it stays in sight instead of jumping to a part's far end. Only one part is
 * outlined at a time; `clearTourHighlight` removes it early, which the guide does on navigation.
 */
import { TOUR_ANCHORS, type TourAnchor } from './tourTargets'

/** The longest an outline stays on, so the part stays marked while the guide talks about it. */
export const TOUR_HIGHLIGHT_MS = 30_000
const HIGHLIGHT_CLASS = 'tour-highlight'
/** A part taller than this share of the window scrolls to its top rather than its middle. */
const TALL_SHARE = 0.6

let current: { element: HTMLElement; timer: ReturnType<typeof setTimeout> } | null = null

/** The first rendered element marked with this anchor, or null when the page doesn't show one. */
export function findTourAnchor(anchor: TourAnchor, root: ParentNode = document): HTMLElement | null {
  const candidates = root.querySelectorAll<HTMLElement>(`[data-tour="${anchor}"]`)
  return [...candidates].find(isShown) ?? null
}

/** The allowlisted anchors the current page shows, in list order. */
export function visibleTourAnchors(root: ParentNode = document): TourAnchor[] {
  return TOUR_ANCHORS.filter((anchor) => findTourAnchor(anchor, root) !== null)
}

/** Outlines the anchor's element; returns whether it was there to outline. */
export function highlightTourAnchor(anchor: TourAnchor): boolean {
  clearTourHighlight()
  const element = findTourAnchor(anchor)
  if (!element) return false
  if (typeof element.scrollIntoView === 'function' && !fullyOnScreen(element)) {
    const reduceMotion = typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const tall = element.getBoundingClientRect().height > window.innerHeight * TALL_SHARE
    element.scrollIntoView({ block: tall ? 'start' : 'center', inline: 'nearest', behavior: reduceMotion ? 'auto' : 'smooth' })
  }
  element.classList.add(HIGHLIGHT_CLASS)
  current = { element, timer: setTimeout(clearTourHighlight, TOUR_HIGHLIGHT_MS) }
  return true
}

/** Removes the outline, if any. Safe to call at any time. */
export function clearTourHighlight() {
  if (!current) return
  clearTimeout(current.timer)
  current.element.classList.remove(HIGHLIGHT_CLASS)
  current = null
}

function fullyOnScreen(element: HTMLElement) {
  const box = element.getBoundingClientRect()
  return box.height > 0 && box.top >= 0 && box.bottom <= window.innerHeight
}

/** In the document and not hidden. Uses the browser's own visibility check where it exists. */
function isShown(element: HTMLElement) {
  if (!element.isConnected || element.closest('[hidden], [aria-hidden="true"], [inert]')) return false
  return typeof element.checkVisibility === 'function' ? element.checkVisibility() : true
}
