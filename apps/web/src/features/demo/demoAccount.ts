/** Tells whether the signed-in account is a short-lived demo account.
 * Rails sets `demoExpiresAt` only on demo accounts; real accounts get null (or older servers omit it). */
import type { SessionUser } from '@/features/auth/authApi'

/** The made-up person whose sample data fills every demo account. */
export const DEMO_PERSONA_NAME = 'Maya Okafor'

export function isDemoUser(user: SessionUser | null | undefined): boolean {
  return Boolean(user?.demoExpiresAt)
}
