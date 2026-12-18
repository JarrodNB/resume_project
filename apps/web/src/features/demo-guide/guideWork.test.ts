/** Checks the hub pages use to tell the voice guide about AI work: nothing is sent without a tour,
 * each change is sent once, a new tour starts fresh, and the screen keeps only what pages show. */
import { expect, it, vi } from 'vitest'
import { createGuideWorkHub } from './guideWork'

it('sends nothing until a tour connects, then each change once per work', () => {
  const hub = createGuideWorkHub()
  hub.report('tailor_resume', 'started')
  const sender = vi.fn(() => true)
  hub.connect(sender)
  hub.report('tailor_resume', 'started')
  hub.report('tailor_resume', 'started')
  hub.report('interview', 'active')
  hub.report('interview', 'answered')
  hub.report('interview', 'active')
  hub.report('tailor_resume', 'completed')
  expect(sender.mock.calls).toEqual([
    ['tailor_resume', 'started'], ['interview', 'active'], ['interview', 'answered'], ['interview', 'active'], ['tailor_resume', 'completed'],
  ])
  hub.connect(null)
  hub.report('tailor_resume', 'failed')
  expect(sender).toHaveBeenCalledTimes(5)
})

it('tries again when the guide was not there yet, and starts fresh for a new tour', () => {
  const hub = createGuideWorkHub()
  const sender = vi.fn().mockReturnValueOnce(false).mockReturnValue(true)
  hub.connect(sender)
  hub.report('interview', 'preparing')
  hub.report('interview', 'preparing')
  hub.report('interview', 'preparing')
  expect(sender).toHaveBeenCalledTimes(2)
  hub.connect(sender)
  hub.report('interview', 'preparing')
  expect(sender).toHaveBeenCalledTimes(3)
})

it('keeps what pages show until they take it back, without a stale page removing a newer one', () => {
  const hub = createGuideWorkHub()
  const hideOld = hub.show({ work: 'interview', status: 'ready' })
  const hideNew = hub.show({ work: 'interview', status: 'active', question: 1, questions: 5 })
  hub.show({ work: 'tailor_resume', status: 'started' })
  hideOld()
  expect(hub.onScreen()).toEqual([{ work: 'interview', status: 'active', question: 1, questions: 5 }, { work: 'tailor_resume', status: 'started' }])
  hideNew()
  expect(hub.onScreen()).toEqual([{ work: 'tailor_resume', status: 'started' }])
})
