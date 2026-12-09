/** A quiet strip across the signed-in workspace that reminds a demo visitor the account and its
 * data are made up and temporary. Renders nothing for real accounts. */
import { useAuth } from '@/features/auth/useAuth'
import { DEMO_PERSONA_NAME, isDemoUser } from './demoAccount'

export function DemoBanner() {
  const { user } = useAuth()
  if (!isDemoUser(user)) return null
  return <aside className="demo-banner" aria-label="Demo account">
    <p>You're exploring a demo account with made-up sample data for {DEMO_PERSONA_NAME}. It's deleted after 24 hours.</p>
  </aside>
}
