/** Starts the voice guide on its own when a demo link opens. DemoStartPage asks for it once the new
 * demo account is ready, and DemoGuidePanel starts the tour as it appears. The request lives in
 * sessionStorage, so it survives the session switch but not a new tab, and is used once.
 * Browsers play sound only after the visitor has interacted with the page (clicked, tapped or typed),
 * so the tour connects at once and the guide waits for that first interaction before speaking
 * (useDemoGuideRoom, `soundOff`). */
const AUTO_START_KEY = 'careerdrafter.demoGuideAutoStart'

export function requestGuideAutoStart() {
  try { sessionStorage.setItem(AUTO_START_KEY, '1') } catch { /* Without storage the visitor presses Start. */ }
}

export function guideAutoStartRequested() {
  try { return sessionStorage.getItem(AUTO_START_KEY) === '1' } catch { return false }
}

export function clearGuideAutoStart() {
  try { sessionStorage.removeItem(AUTO_START_KEY) } catch { /* Nothing to clear. */ }
}

/** Whether the page may play the guide's voice now, without a click first. */
export function browserCanPlaySound() {
  const withPolicy = navigator as Navigator & { getAutoplayPolicy?: (type: 'mediaelement') => string }
  if (typeof withPolicy.getAutoplayPolicy === 'function') return withPolicy.getAutoplayPolicy('mediaelement') === 'allowed'
  // A browser without either check is assumed to allow it; the Play audio button covers a wrong guess.
  return navigator.userActivation?.hasBeenActive ?? true
}
