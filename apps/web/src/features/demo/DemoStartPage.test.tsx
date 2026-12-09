/** Demo links sign the browser in to a fresh demo account once per page load, then land on Home.
 * Later attempts are clicks only; a signed-in real account is asked first; dead links and rate limits explain themselves.
 * The page remembers requested codes for the whole page load, so every test uses its own code. */
import { StrictMode } from 'react'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'
import { AuthProvider } from '@/features/auth/AuthProvider'
import { RequireAuth } from '@/features/auth/RequireAuth'
import { useAuth } from '@/features/auth/useAuth'
import { clearGuideAutoStart, guideAutoStartRequested } from '@/features/demo-guide/guideAutoStart'
import { DemoStartPage } from './DemoStartPage'

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })
const signedOut = { user: null, csrfToken: 'csrf' }
const realSession = { user: { id: '1', email: 'ada@example.com', name: 'Ada', demoExpiresAt: null }, csrfToken: 'real-csrf' }
const demoSession = {
  user: { id: '9', email: 'demo-9@demo.invalid', name: 'Maya Okafor', demoExpiresAt: '2026-12-05T12:00:00Z' },
  csrfToken: 'demo-csrf', taskOutcomeCursor: '0',
}
const tooManyRequests = () => json({ errors: ['Too many requests. Please try again in 30 seconds.'] }, 429)

function HomeProbe() {
  const { user } = useAuth()
  return <p>Home for {user?.name}</p>
}

/** Stands in for anything that reloads the session (a CSRF rejection, another tab), which remounts the routes. */
function ExpireSessionButton() {
  const { expireSession } = useAuth()
  return <button type="button" onClick={() => expireSession()}>Reload session</button>
}

function renderDemoLink(code: string) {
  const router = createMemoryRouter([
    { path: '/demo/:code', element: <><DemoStartPage /><ExpireSessionButton /></> },
    { path: '/sign-up', element: <p>Sign up page</p> },
    { element: <RequireAuth />, children: [{ path: '/', element: <HomeProbe /> }] },
  ], { initialEntries: [`/demo/${code}`] })
  render(<StrictMode><AuthProvider><RouterProvider router={router} /></AuthProvider></StrictMode>)
  return router
}

/** Fetch stub: `/auth/demo` replies come from `demoReplies` in order; every session load returns `session`. */
function stubFetch(demoReplies: (() => Response | Promise<Response>)[], session: unknown = signedOut) {
  const fetch = vi.fn().mockImplementation((url: string) => {
    if (!url.endsWith('/auth/demo')) return Promise.resolve(json(session))
    const next = demoReplies.shift()
    return next ? Promise.resolve(next()) : new Promise(() => {})
  })
  vi.stubGlobal('fetch', fetch)
  return { fetch, demoCalls: () => fetch.mock.calls.filter(([url]) => String(url).endsWith('/auth/demo')) }
}

afterEach(() => { vi.unstubAllGlobals(); clearGuideAutoStart() })

it('creates one demo account, switches the session and goes home', async () => {
  const { demoCalls } = stubFetch([() => json(demoSession)])
  const router = renderDemoLink('acme-2026')
  expect(await screen.findByText('Home for Maya Okafor')).toBeVisible()
  expect(router.state.location.pathname).toBe('/')
  expect(guideAutoStartRequested()).toBe(true)
  expect(demoCalls()).toHaveLength(1)
  expect(demoCalls()[0][1]).toEqual(expect.objectContaining({
    method: 'POST', credentials: 'include', body: JSON.stringify({ code: 'acme-2026' }),
    headers: expect.objectContaining({ 'X-CSRF-Token': 'csrf' }),
  }))
})

it('shows a loading message while the demo is set up', async () => {
  stubFetch([() => new Promise<Response>(() => {})])
  renderDemoLink('loading-link')
  expect(await screen.findByText('Setting up your demo…')).toHaveAttribute('role', 'status')
})

it('explains an inactive link and points to sign-up', async () => {
  stubFetch([() => json({ error: 'demo_link_unavailable' }, 404)])
  renderDemoLink('old-link')
  expect(await screen.findByRole('heading', { name: "This demo link isn't active" })).toBeVisible()
  expect(screen.queryByText('demo_link_unavailable')).not.toBeInTheDocument()
  expect(guideAutoStartRequested()).toBe(false)
  await userEvent.click(screen.getByRole('link', { name: 'Create an account' }))
  expect(await screen.findByText('Sign up page')).toBeVisible()
})

it('shows the rate limit message and lets the visitor try again', async () => {
  const { demoCalls } = stubFetch([tooManyRequests, () => json(demoSession)])
  renderDemoLink('rate-limited')
  expect(await screen.findByText('Too many requests. Please try again in 30 seconds.')).toBeVisible()
  await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(await screen.findByText('Home for Maya Okafor')).toBeVisible()
  expect(demoCalls()).toHaveLength(2)
})

it('does not ask again on its own when a session reload remounts the page', async () => {
  const { demoCalls } = stubFetch([tooManyRequests])
  renderDemoLink('remounted')
  expect(await screen.findByText('Too many requests. Please try again in 30 seconds.')).toBeVisible()
  await userEvent.click(screen.getByRole('button', { name: 'Reload session' }))
  expect(await screen.findByText('Too many requests. Please try again in 30 seconds.')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Try again' })).toBeEnabled()
  expect(demoCalls()).toHaveLength(1)
})

it('never retries on its own after a CSRF rejection', async () => {
  const { fetch, demoCalls } = stubFetch([() => json({ code: 'invalid_csrf', errors: ['Your session changed. Please try again.'] }, 422)])
  renderDemoLink('stale-csrf')
  expect(await screen.findByText('Your session changed. Please try again.')).toBeVisible()
  // The rejection reloads the session (and remounts the page); wait for that, then make sure nothing else was sent.
  await vi.waitFor(() => {
    const urls = fetch.mock.calls.map(([url]) => String(url))
    expect(urls.slice(urls.findIndex((url) => url.endsWith('/auth/demo'))).some((url) => url.endsWith('/auth/session'))).toBe(true)
  })
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)) })
  expect(screen.getByRole('button', { name: 'Try again' })).toBeVisible()
  expect(demoCalls()).toHaveLength(1)
})

it('disables Try again while the retry is in flight, so a double-click sends one request', async () => {
  const { demoCalls } = stubFetch([tooManyRequests, () => new Promise<Response>(() => {})])
  renderDemoLink('double-click')
  const retry = await screen.findByRole('button', { name: 'Try again' })
  await userEvent.dblClick(retry)
  expect(screen.getByRole('button', { name: 'Try again' })).toBeDisabled()
  expect(demoCalls()).toHaveLength(2)
})

it('asks a signed-in real account before signing it out, then opens the demo once', async () => {
  const { demoCalls } = stubFetch([() => new Promise<Response>(() => {}), () => json(demoSession)], realSession)
  renderDemoLink('real-account')
  expect(await screen.findByText("You're signed in as ada@example.com. You'll be signed out of your account.")).toBeVisible()
  expect(screen.getByRole('link', { name: 'Back to the app' })).toHaveAttribute('href', '/')
  expect(demoCalls()).toHaveLength(0)
  await userEvent.dblClick(screen.getByRole('button', { name: 'Open the demo' }))
  expect(screen.getByRole('button', { name: 'Open the demo' })).toBeDisabled()
  expect(demoCalls()).toHaveLength(1)
  expect(demoCalls()[0][1]).toEqual(expect.objectContaining({ headers: expect.objectContaining({ 'X-CSRF-Token': 'real-csrf' }) }))
})

it('continues straight into a new demo for someone already in a demo', async () => {
  const { demoCalls } = stubFetch([() => json({ ...demoSession, user: { ...demoSession.user, name: 'Second demo' } })], demoSession)
  renderDemoLink('demo-to-demo')
  expect(await screen.findByText('Home for Second demo')).toBeVisible()
  expect(screen.queryByText(/You're signed in as/)).not.toBeInTheDocument()
  expect(demoCalls()).toHaveLength(1)
})
