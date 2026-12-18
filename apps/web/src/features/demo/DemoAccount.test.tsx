/** Demo accounts see the demo banner and no way into password, account deletion or billing; real accounts are unchanged. */
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { MockedProvider } from '@apollo/client/testing/react'
import { expect, it, vi } from 'vitest'
import { AuthContext, type AuthContextValue } from '@/features/auth/authContext'
import { appRoutes } from '@/appRoutes'

vi.mock('@/features/ai-tasks/TaskNotifications', () => ({ TaskNotifications: () => null }))
vi.mock('@/features/home/HomePage', () => ({ HomePage: () => <p>Home page</p> }))
vi.mock('@/features/billing/BillingPage', () => ({ BillingPage: () => <p>Billing form</p> }))

function session(demoExpiresAt: string | null): AuthContextValue {
  return {
    user: { id: '1', email: demoExpiresAt ? 'demo-1@demo.invalid' : 'ada@example.com', name: null, demoExpiresAt },
    csrfToken: 'csrf', taskOutcomeCursor: '0',
    signIn: vi.fn(), startDemo: vi.fn(), signUp: vi.fn(), signOut: vi.fn(), expireSession: vi.fn(), signedOut: false, demoEnded: false,
  }
}

function renderApp(url: string, demoExpiresAt: string | null) {
  const router = createMemoryRouter(appRoutes, { initialEntries: [url] })
  render(<AuthContext value={session(demoExpiresAt)}><MockedProvider><RouterProvider router={router} /></MockedProvider></AuthContext>)
}

const DEMO_EXPIRY = '2026-12-05T12:00:00Z'

it('shows the demo banner only to demo accounts', async () => {
  renderApp('/', DEMO_EXPIRY)
  expect(await screen.findByRole('complementary', { name: 'Demo account' })).toHaveTextContent('made-up sample data for Maya Okafor')
})

it('shows no demo banner to real accounts', async () => {
  renderApp('/', null)
  expect(await screen.findByText('Home page')).toBeVisible()
  expect(screen.queryByRole('complementary', { name: 'Demo account' })).not.toBeInTheDocument()
})

it('hides security and billing links from a demo account menu', async () => {
  renderApp('/', DEMO_EXPIRY)
  await userEvent.click(await screen.findByRole('button', { name: 'Account menu' }))
  const menu = await screen.findByRole('menu')
  expect(within(menu).queryByRole('menuitem', { name: /Account and data/ })).not.toBeInTheDocument()
  expect(within(menu).queryByRole('menuitem', { name: /Plan & billing/ })).not.toBeInTheDocument()
  expect(within(menu).getByText('Demo account')).toBeVisible()
  expect(within(menu).queryByText('demo-1@demo.invalid')).not.toBeInTheDocument()
})

it('keeps security and billing links for real accounts', async () => {
  renderApp('/', null)
  await userEvent.click(await screen.findByRole('button', { name: 'Account menu' }))
  const menu = await screen.findByRole('menu')
  expect(within(menu).getByRole('menuitem', { name: /Account and data/ })).toBeVisible()
  expect(within(menu).getByRole('menuitem', { name: /Plan & billing/ })).toBeVisible()
})

it.each([
  ['/account/security', 'Account security'],
  ['/account/billing', 'Plan & billing'],
])('explains instead of showing %s to a demo account', async (url, title) => {
  renderApp(url, DEMO_EXPIRY)
  expect(await screen.findByRole('heading', { name: title })).toBeVisible()
  expect(screen.getByText("This isn't available in a demo account.")).toBeVisible()
  expect(screen.queryByLabelText('Current password')).not.toBeInTheDocument()
  expect(screen.queryByText('Billing form')).not.toBeInTheDocument()
})

it('still shows the billing page to real accounts', async () => {
  renderApp('/account/billing', null)
  expect(await screen.findByText('Billing form')).toBeVisible()
})
