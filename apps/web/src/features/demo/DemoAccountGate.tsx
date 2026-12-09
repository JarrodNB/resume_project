/** Route wrapper for pages a demo account may not use (password and account deletion, billing).
 * Demo accounts have no known email or password and can't start checkout, so they see a short
 * explanation instead of the page. Real accounts see the page unchanged. */
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { PageHeading } from '@/components/PageHeading'
import { useAuth } from '@/features/auth/useAuth'
import { isDemoUser } from './demoAccount'

interface DemoAccountGateProps {
  title: string
  children: ReactNode
}

export function DemoAccountGate({ title, children }: DemoAccountGateProps) {
  const { user } = useAuth()
  if (!isDemoUser(user)) return children
  return <div className="max-w-3xl">
    <PageHeading title={title} description="This isn't available in a demo account." />
    <p className="mt-8 max-w-[65ch] text-muted-foreground">
      Demo accounts have no email, password or plan of their own, and they're deleted after 24 hours.
      To keep your work, sign out and create your own account.
    </p>
    <Link to="/" className="mt-6 inline-flex min-h-11 items-center underline underline-offset-4">Back to home</Link>
  </div>
}
