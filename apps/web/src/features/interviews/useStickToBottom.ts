/** Keeps a scrolling panel (live captions, the interview history) showing its newest text.
 * While the reader is at or near the bottom, each change to `content` jumps the panel's own
 * container to the bottom; if they scrolled up to read something earlier, it leaves them there
 * until they scroll back down. It sets scrollTop directly (no smooth scrolling, so nothing to
 * turn off for reduced motion) and never scrolls the page itself. A panel that mounts (such as
 * captions being shown again) starts at the bottom.
 */
import { useCallback, useLayoutEffect, useRef, type UIEvent } from 'react'

/** How close to the bottom, in pixels, still counts as "at the bottom". */
export const STICK_TO_BOTTOM_THRESHOLD_PX = 48

/** Whether a scroll container is at, or within the threshold of, its bottom. */
export function isNearBottom(element: Pick<HTMLElement, 'scrollHeight' | 'scrollTop' | 'clientHeight'>) {
  return element.scrollHeight - element.scrollTop - element.clientHeight <= STICK_TO_BOTTOM_THRESHOLD_PX
}

/** Pass anything that changes when the panel's text changes (a new array, a joined string).
 * Put `attach` on the scroll container as its ref and `onScroll` as its scroll handler. */
export function useStickToBottom<T extends HTMLElement>(content: unknown) {
  const element = useRef<T | null>(null)
  const pinned = useRef(true)
  const ref = useCallback((node: T | null) => {
    element.current = node
    if (!node) return
    pinned.current = true
    node.scrollTop = node.scrollHeight
  }, [])
  const onScroll = useCallback((event: UIEvent<T>) => { pinned.current = isNearBottom(event.currentTarget) }, [])
  useLayoutEffect(() => {
    const node = element.current
    if (node && pinned.current) node.scrollTop = node.scrollHeight
  }, [content])
  return { attach: ref, onScroll }
}
