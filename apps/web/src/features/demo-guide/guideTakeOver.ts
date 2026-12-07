/** Pausing the voice guide, and telling when the visitor takes over the tour by clicking the app.
 *
 * The bar's Pause button pauses the tour (`guide.pause` with reason `button`); a click of the
 * visitor's own on the app while the tour runs does too (reason `took_over`), so the guide never
 * moves the screen out from under them. Resume calls `guide.resume` with `wandered`: whether the
 * visitor left the page the tour paused on, so the guide reopens it. See useDemoGuideRoom.
 *
 * Only a real click on something the visitor can use counts: a link, button, form field, tab, menu
 * item or editable text. The guide's own presses (guideTools.ts) are programmatic, so the browser
 * marks them untrusted. Clicks on empty space (refocusing the window), the end of a text-selection
 * drag, clicks on the guide's bar and in dialogs (the sound prompt, the app's own confirmations)
 * don't count, and scrolling or moving focus with the keyboard fires no click. */
export const GUIDE_PAUSE_METHOD = 'guide.pause'
export const GUIDE_RESUME_METHOD = 'guide.resume'
export type GuidePauseReason = 'button' | 'took_over'

/** The guide's own controls carry this attribute; clicks on them never pause the tour. */
export const GUIDE_CONTROLS_ATTRIBUTE = 'data-demo-guide-controls'
const NOT_THE_APP = `[${GUIDE_CONTROLS_ATTRIBUTE}], [role="dialog"], [role="alertdialog"]`
const INTERACTIVE = ['a[href]', 'button', 'input', 'select', 'textarea', 'label', 'summary', '[contenteditable=""]', '[contenteditable="true"]',
  ...['button', 'tab', 'menuitem', 'link', 'checkbox', 'switch', 'option'].map((role) => `[role="${role}"]`)].join(', ')

export function isTakeOverClick(event: Pick<MouseEvent, 'isTrusted' | 'target'>): boolean {
  if (!event.isTrusted) return false
  const target = event.target
  if (!(target instanceof Element) || target.closest(NOT_THE_APP) || !target.closest(INTERACTIVE)) return false
  // A drag that selected text ends in a click too; that is reading, not taking over.
  return !window.getSelection()?.toString()
}
