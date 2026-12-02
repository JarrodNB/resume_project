/** Verifies that interview panels follow new text only while the reader is at the bottom.
 * jsdom has no layout, so each test sets the scroll sizes by hand.
 */
import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'
import { LiveCaptions } from './LiveCaptions'
import type { LiveCaption } from './useLiveInterviewRoom'
import { isNearBottom } from './useStickToBottom'

/** Gives the caption log fake layout: a 200px window onto `scrollHeight` pixels of text. */
function layOut(element: HTMLElement, scrollHeight: number) {
  Object.defineProperty(element, 'clientHeight', { configurable: true, value: 200 })
  Object.defineProperty(element, 'scrollHeight', { configurable: true, value: scrollHeight })
}

const first: LiveCaption[] = [{ id: 'a1', speaker: 'interviewer', text: 'Tell me about a project.' }]

it('counts a container within the threshold of its bottom as at the bottom', () => {
  expect(isNearBottom({ scrollHeight: 1000, clientHeight: 200, scrollTop: 800 })).toBe(true)
  expect(isNearBottom({ scrollHeight: 1000, clientHeight: 200, scrollTop: 760 })).toBe(true)
  expect(isNearBottom({ scrollHeight: 1000, clientHeight: 200, scrollTop: 500 })).toBe(false)
})

it('keeps the newest caption in view as captions arrive and grow', () => {
  const { rerender } = render(<LiveCaptions captions={first} />)
  const log = screen.getByRole('log', { name: 'Captions' })
  layOut(log, 600)
  rerender(<LiveCaptions captions={[...first, { id: 'c1', speaker: 'candidate', text: 'I rebuilt' }]} />)
  expect(log.scrollTop).toBe(600)
  layOut(log, 700)
  rerender(<LiveCaptions captions={[...first, { id: 'c1', speaker: 'candidate', text: 'I rebuilt our lab scheduler.' }]} />)
  expect(log.scrollTop).toBe(700)
})

it('leaves a reader who scrolled up where they are, until they return to the bottom', () => {
  const { rerender } = render(<LiveCaptions captions={first} />)
  const log = screen.getByRole('log', { name: 'Captions' })
  layOut(log, 600)
  log.scrollTop = 100
  fireEvent.scroll(log)
  rerender(<LiveCaptions captions={[...first, { id: 'c1', speaker: 'candidate', text: 'I rebuilt' }]} />)
  expect(log.scrollTop).toBe(100)

  log.scrollTop = 400
  fireEvent.scroll(log)
  layOut(log, 700)
  rerender(<LiveCaptions captions={[...first, { id: 'c1', speaker: 'candidate', text: 'I rebuilt our lab scheduler.' }]} />)
  expect(log.scrollTop).toBe(700)
})
