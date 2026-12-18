/** Only a real click on the app counts as the visitor taking over the tour. */
import { afterEach, expect, it } from 'vitest'
import { isTakeOverClick } from './guideTakeOver'

afterEach(() => { document.body.innerHTML = ''; window.getSelection()?.removeAllRanges() })

function click(target: Element, trusted = true) {
  return { isTrusted: trusted, target }
}

it('counts a real click on the app', () => {
  document.body.innerHTML = '<main><button>Save</button></main>'
  expect(isTakeOverClick(click(document.querySelector('button')!))).toBe(true)
})

it("ignores the guide's own presses, which the browser marks untrusted", () => {
  document.body.innerHTML = '<main><button>Save</button></main>'
  expect(isTakeOverClick(click(document.querySelector('button')!, false))).toBe(false)
})

it("ignores clicks on the guide's controls and in dialogs", () => {
  document.body.innerHTML = `<section data-demo-guide-controls><button id="next">Next</button></section>
    <div role="dialog"><button id="start">Start the tour</button></div>
    <div role="alertdialog"><button id="leave">Leave</button></div>`
  for (const id of ['next', 'start', 'leave']) expect(isTakeOverClick(click(document.getElementById(id)!))).toBe(false)
  expect(isTakeOverClick({ isTrusted: true, target: null })).toBe(false)
})

it('counts only clicks on things the visitor can use, not empty space or a text selection', () => {
  document.body.innerHTML = `<main><p id="text">Some text</p><a id="link" href="/jobs"><span id="inner">Jobs</span></a>
    <div id="tab" role="tab">Resume</div><label id="label">Short<input type="radio"></label></main>`
  for (const id of ['link', 'inner', 'tab', 'label']) expect(isTakeOverClick(click(document.getElementById(id)!))).toBe(true)
  expect(isTakeOverClick(click(document.getElementById('text')!))).toBe(false)
  expect(isTakeOverClick(click(document.querySelector('main')!))).toBe(false)
  const range = document.createRange()
  range.selectNodeContents(document.getElementById('inner')!)
  window.getSelection()!.addRange(range) // the end of a drag that selected text
  expect(isTakeOverClick(click(document.getElementById('link')!))).toBe(false)
})

