/** Safe session state shared by route guards and the per-session Apollo client. */
import { createContext } from 'react'
import type { AuthCredentials, BrowserSession } from './authApi'
export interface AuthContextValue extends BrowserSession {
  signIn: (credentials: AuthCredentials) => Promise<void>
  /** Signs this browser in to a fresh demo account from a demo link code. */
  startDemo: (code: string) => Promise<void>
  signUp: (credentials: AuthCredentials, turnstileToken: string) => Promise<void>
  signOut: () => Promise<void>
  expireSession: (broadcast?: boolean) => void
  /** True after someone signed out on purpose (here or in another tab), so the next sign-in starts at home. */
  signedOut: boolean
  /** True after a demo account's session ended on its own (not by signing out), so sign-in can say the demo is over. */
  demoEnded: boolean
}
export const AuthContext = createContext<AuthContextValue | null>(null)
