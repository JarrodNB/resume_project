import { render } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { InterviewerFace } from './InterviewerFace'

afterEach(() => vi.unstubAllGlobals())

/** Runs queued animation frames by hand, so the mouth can be stepped. */
function manualFrames() {
  const queue: FrameRequestCallback[] = []
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => queue.push(callback))
  vi.stubGlobal('cancelAnimationFrame', () => { queue.length = 0 })
  return (now: number) => queue.splice(0).forEach((callback) => callback(now))
}

it('is hidden from screen readers and shows its mood', () => {
  const { container, rerender } = render(<InterviewerFace mood="idle" />)
  const face = container.querySelector('svg')!
  expect(face).toHaveAttribute('aria-hidden', 'true')
  expect(face).toHaveAttribute('data-mood', 'idle')
  rerender(<InterviewerFace mood="thinking" />)
  expect(face).toHaveAttribute('data-mood', 'thinking')
})

it('opens the mouth with the measured voice and closes it when speech stops', () => {
  const step = manualFrames()
  let volume = 0.5
  const { container, rerender } = render(<InterviewerFace mood="speaking" voiceLevel={() => volume} />)
  const face = container.querySelector('svg')!
  for (let frame = 1; frame <= 20; frame += 1) step(frame * 16)
  expect(Number(face.style.getPropertyValue('--mouth-open'))).toBe(1)
  volume = 0
  for (let frame = 21; frame <= 40; frame += 1) step(frame * 16)
  expect(Number(face.style.getPropertyValue('--mouth-open'))).toBe(0)
  rerender(<InterviewerFace mood="idle" />)
  expect(face.style.getPropertyValue('--mouth-open')).toBe('0')
})

it('stays still when reduced motion is on', () => {
  const step = manualFrames()
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('reduce') }))
  const { container } = render(<InterviewerFace mood="speaking" voiceLevel={() => 0.5} />)
  step(16)
  expect(container.querySelector('svg')!.style.getPropertyValue('--mouth-open')).toBe('0')
})
