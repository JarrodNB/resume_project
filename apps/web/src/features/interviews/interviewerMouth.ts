/** Decide how far the drawn interviewer's mouth is open, from 0 (closed) to 1 (wide open).
 * With a real voice level (the live room's LiveKit audio), the mouth follows it. Saved audio and the
 * browser voice don't expose their sound, so while they play the mouth "talks" on its own: short
 * syllables of random size with an occasional pause, which reads as speech without matching words.
 * Every value is eased toward its target so the mouth never snaps.
 */

/** A single syllable or pause: the mouth eases toward `open` until `until` (milliseconds). */
type Syllable = { open: number; until: number }

/** Turns raw analyser volume (speech sits around 0.1 to 0.4) into a mouth opening. */
const VOICE_GAIN = 2.6
/** Below this the voice counts as silence, so room noise doesn't flutter the mouth. */
const VOICE_FLOOR = 0.04
/** How much of the gap to the target each frame closes. */
const EASING = 0.35

/** Make a mouth that talks without a voice level. `random` is injectable for tests. */
export function createTalkingMouth(random: () => number = Math.random) {
  let syllable: Syllable | null = null
  return (now: number) => {
    if (!syllable || now >= syllable.until) {
      const pause = random() < 0.14
      syllable = pause
        ? { open: 0, until: now + 180 + random() * 220 }
        : { open: 0.35 + random() * 0.65, until: now + 110 + random() * 120 }
    }
    return syllable.open
  }
}

/** Mouth opening for a measured voice volume. */
export function mouthForVoice(volume: number) {
  if (!Number.isFinite(volume) || volume < VOICE_FLOOR) return 0
  return Math.min(1, (volume - VOICE_FLOOR) * VOICE_GAIN)
}

/** One easing step from the current opening toward the target. */
export function easeMouth(current: number, target: number) {
  const next = current + (target - current) * EASING
  return Math.abs(next - target) < 0.01 ? target : next
}
