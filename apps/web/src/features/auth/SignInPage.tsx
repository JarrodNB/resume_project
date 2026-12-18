/** Returns users to their requested page after sign-in.
 * Arriving from a verified email link fills in the email (passed in router state, not the URL).
 * Recovery and verification links remain separate, accessible account-help actions.
 * After a demo account runs out on its own, it thanks the visitor and points them to sign-up.
 */
import { Link, useLocation, useNavigate } from 'react-router'
import type { AuthCredentials } from './authApi'
import { AuthForm } from './AuthForm'
import { AuthPageShell } from './AuthPageShell'
import { useAuth } from './useAuth'

/** Signs the user in, then navigates to the originally requested page (or home). */
export function SignInPage() {
  const { signIn, demoEnded } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const returnTo = (location.state as { from?: string } | null)?.from ?? '/'
  const notice = (location.state as { notice?: string } | null)?.notice
  const verifiedEmail = (location.state as { email?: unknown } | null)?.email

  async function handleSignIn(credentials: AuthCredentials) {
    await signIn(credentials)
    navigate(returnTo, { replace: true })
  }

  return (
    <AuthPageShell
      title="Welcome back"
      description="Sign in to continue your job search."
      footer={
        <span>
          New here?{' '}
          <Link to="/sign-up" className="font-medium text-foreground underline underline-offset-4">
            Create an account
          </Link>
        </span>
      }
    >
      {demoEnded && <p role="status" className="mb-4">
        Your demo has ended. Thanks for taking a look.{' '}
        <Link to="/sign-up" className="font-medium text-foreground underline underline-offset-4">Create your own account</Link>
      </p>}
      {notice && <p role="status" className="mb-4">{notice}</p>}
      <AuthForm submitLabel="Sign in" initialEmail={typeof verifiedEmail === 'string' ? verifiedEmail : undefined} onSubmit={handleSignIn} />
      <nav aria-label="Account help" className="auth-help-links">
        <Link to="/forgot-password">Forgot your password?</Link>
        <Link to="/verify-email">Need a verification email?</Link>
      </nav>
    </AuthPageShell>
  )
}
