/** Opens a shareable demo link (`/demo/:code`): asks Rails for a fresh demo account, then goes home.
 * It uses the same session switch as sign-in (`startDemo` in AuthProvider), so the Apollo cache is
 * replaced and other tabs refresh. A signed-out visitor (or someone already in a demo) is started
 * automatically, but only once per code per page load: the session provider unmounts this page
 * whenever it reloads the session, so the guard lives outside React. Every later attempt is a click.
 * Someone signed in to a real account is asked first, because opening the demo signs them out.
 * A link that is unknown, switched off, expired or full shows one message; it never says which.
 * Once the demo account is ready it asks for the voice guide to start on its own (guideAutoStart.ts). */
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { LoaderCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { ErrorAlert } from '@/components/ErrorAlert'
import { AuthPageShell } from '@/features/auth/AuthPageShell'
import { AuthRequestError } from '@/features/auth/authApi'
import { useAuth } from '@/features/auth/useAuth'
import { requestGuideAutoStart } from '@/features/demo-guide/guideAutoStart'
import { TOO_MANY_REQUESTS_MESSAGE } from '@/graphql/requestErrorMessage'
import { isDemoUser } from './demoAccount'

type DemoFailure = { kind: 'unavailable' } | { kind: 'retry'; messages: string[] }

/** Codes this page load has already asked Rails for. Each request makes an account, so a remount
 * (or StrictMode's second effect run) must never send one on its own again. */
const requestedCodes = new Set<string>()
/** The last failure per code, so a remounted page still shows it instead of starting over. */
const lastFailures = new Map<string, DemoFailure>()

function describeFailure(error: unknown): DemoFailure {
  if (error instanceof AuthRequestError && error.status === 404) return { kind: 'unavailable' }
  if (error instanceof AuthRequestError && error.status === 429) {
    return { kind: 'retry', messages: error.messages.length ? error.messages : [TOO_MANY_REQUESTS_MESSAGE] }
  }
  if (error instanceof AuthRequestError) return { kind: 'retry', messages: error.messages }
  return { kind: 'retry', messages: ['Could not reach the server. Check your connection and try again.'] }
}

const footerLinkClass = 'font-medium text-foreground underline underline-offset-4'
const DEMO_DESCRIPTION = 'A private demo account with made-up sample data, deleted after 24 hours.'

export function DemoStartPage() {
  const { code = '' } = useParams()
  const { user, startDemo } = useAuth()
  const navigate = useNavigate()
  const [failure, setFailure] = useState<DemoFailure | null>(() => lastFailures.get(code) ?? null)
  const [pending, setPending] = useState(false)
  const [willAutoStart] = useState(() => !requestedCodes.has(code))
  const inFlight = useRef(false)
  const signedInToRealAccount = user !== null && !isDemoUser(user)

  // Sends the request. `pending` is set by the click handler; the automatic start already shows the loading view.
  const requestDemo = useCallback(async () => {
    inFlight.current = true
    requestedCodes.add(code)
    try {
      await startDemo(code)
      lastFailures.delete(code)
      requestGuideAutoStart()
      navigate('/', { replace: true })
    } catch (error) {
      const next = describeFailure(error)
      lastFailures.set(code, next)
      setFailure(next)
    } finally {
      inFlight.current = false
      setPending(false)
    }
  }, [code, startDemo, navigate])

  function openDemo() {
    if (inFlight.current) return
    setPending(true)
    void requestDemo()
  }

  useEffect(() => {
    if (signedInToRealAccount || inFlight.current || requestedCodes.has(code)) return
    void requestDemo()
  }, [code, signedInToRealAccount, requestDemo])

  if (failure?.kind === 'unavailable') {
    return <AuthPageShell title="This demo link isn't active" description="It may have expired or been switched off."
      footer={<Link to="/sign-in" className={footerLinkClass}>Sign in to your account</Link>}>
      <p className="mb-6">You can still try Careerdrafter with your own account.</p>
      <Button asChild size="lg" className="min-h-11 w-full"><Link to="/sign-up">Create an account</Link></Button>
    </AuthPageShell>
  }

  if (signedInToRealAccount && !failure) {
    return <AuthPageShell title="Open the demo?" description={DEMO_DESCRIPTION}
      footer={<Link to="/" className={footerLinkClass}>Back to the app</Link>}>
      <p className="mb-6">You're signed in as {user.email}. You'll be signed out of your account.</p>
      <Button size="lg" className="min-h-11 w-full" disabled={pending} onClick={openDemo}>Open the demo</Button>
    </AuthPageShell>
  }

  const footer = signedInToRealAccount
    ? <Link to="/" className={footerLinkClass}>Back to the app</Link>
    : <Link to="/sign-in" className={footerLinkClass}>Sign in to your account</Link>

  if (failure) {
    return <AuthPageShell title="We couldn't start your demo" description={DEMO_DESCRIPTION} footer={footer}>
      <div className="grid gap-4">
        <ErrorAlert messages={failure.messages} />
        <Button size="lg" className="min-h-11" disabled={pending} onClick={openDemo}>Try again</Button>
      </div>
    </AuthPageShell>
  }

  if (pending || willAutoStart) {
    return <AuthPageShell title="Setting up your demo" description={DEMO_DESCRIPTION} footer={footer}>
      <p role="status" className="flex items-center gap-3 text-sm text-muted-foreground">
        <LoaderCircle aria-hidden="true" className="size-5 animate-spin motion-reduce:animate-none" />
        Setting up your demo…
      </p>
    </AuthPageShell>
  }

  // Already tried this code on this page load (the page was remounted mid-request): wait for a click.
  return <AuthPageShell title="Open your demo" description={DEMO_DESCRIPTION} footer={footer}>
    <Button size="lg" className="min-h-11 w-full" onClick={openDemo}>Open the demo</Button>
  </AuthPageShell>
}
