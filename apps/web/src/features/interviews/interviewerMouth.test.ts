import { expect, it } from 'vitest'
import { createTalkingMouth, easeMouth, mouthForVoice } from './interviewerMouth'

it('talks in syllables that hold their size until they end, with pauses', () => {
  const rolls = [0.5, 0.5, 0.05, 0]
  const mouth = createTalkingMouth(() => rolls.shift() ?? 0.5)
  const first = mouth(0)
  expect(first).toBeCloseTo(0.675)
  expect(mouth(100)).toBe(first)
  expect(mouth(1000)).toBe(0)
})

it('keeps the mouth closed for silence and opens it with louder speech, up to fully open', () => {
  expect(mouthForVoice(0)).toBe(0)
  expect(mouthForVoice(0.03)).toBe(0)
  expect(mouthForVoice(Number.NaN)).toBe(0)
  expect(mouthForVoice(0.2)).toBeGreaterThan(mouthForVoice(0.1))
  expect(mouthForVoice(0.9)).toBe(1)
})

it('eases toward the target and settles on it', () => {
  expect(easeMouth(0, 1)).toBeCloseTo(0.35)
  let open = 0
  for (let frame = 0; frame < 20; frame += 1) open = easeMouth(open, 1)
  expect(open).toBe(1)
})
