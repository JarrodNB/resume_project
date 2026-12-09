/** The Plan & billing link appears only for a plan-ended code, and never for a demo account. */
import type { ReactNode } from 'react'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { AuthContext } from '@/features/auth/authContext'
import { MutationErrorAlert, PlanEndedFailureLink } from './PlanBillingLink'

function AsDemoUser({ children }: { children: ReactNode }) {
  return <AuthContext value={{
    user: { id: '9', email: 'demo-9@demo.invalid', name: null, demoExpiresAt: '2026-12-05T12:00:00Z' }, csrfToken: 'csrf',
    signIn: vi.fn(), startDemo: vi.fn(), signUp: vi.fn(), signOut: vi.fn(), expireSession: vi.fn(), signedOut: false, demoEnded: false,
  }}><MemoryRouter>{children}</MemoryRouter></AuthContext>
}

describe('MutationErrorAlert', () => {
  it('links to billing when the mutation returned PLAN_ENDED', () => {
    render(<MemoryRouter><MutationErrorAlert errors={['Subscribe to keep going.']} errorCode="PLAN_ENDED" /></MemoryRouter>)
    expect(screen.getByText('Subscribe to keep going.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Plan & billing' })).toHaveAttribute('href', '/account/billing')
  })

  it('adds no link for other or missing codes, even with the same message', () => {
    render(<MemoryRouter><MutationErrorAlert errors={['Your free trial has ended. Subscribe to keep using AI features.']} errorCode={null} /></MemoryRouter>)
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })
})

describe('PlanEndedFailureLink', () => {
  it('gives the billing link only for the plan_ended failure code', () => {
    const { rerender } = render(<MemoryRouter><PlanEndedFailureLink failureCode="plan_ended" /></MemoryRouter>)
    expect(screen.getByRole('link', { name: 'Plan & billing' })).toBeInTheDocument()
    rerender(<MemoryRouter><PlanEndedFailureLink failureCode="execution_failed" /></MemoryRouter>)
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
    rerender(<MemoryRouter><PlanEndedFailureLink failureCode={null} /></MemoryRouter>)
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })
})

describe('for a demo account', () => {
  it('says the demo hit its AI limit instead of linking to billing', () => {
    const { rerender } = render(<AsDemoUser><MutationErrorAlert errors={['Out of AI use.']} errorCode="PLAN_ENDED" /></AsDemoUser>)
    expect(screen.getByText('This demo has reached its AI limit for now.')).toBeInTheDocument()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
    rerender(<AsDemoUser><PlanEndedFailureLink failureCode="plan_ended" /></AsDemoUser>)
    expect(screen.getByText('This demo has reached its AI limit for now.')).toBeInTheDocument()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })
})
