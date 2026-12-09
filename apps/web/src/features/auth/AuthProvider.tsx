/** Loads the browser session before rendering routes and isolates session transitions.
 * Cookies remain private to the browser. Failed bootstrap requests show an app availability
 * message and offer a retry without changing the requested route or clearing credentials.
 * When a demo account's session ends without anyone signing out (its 24 hours are up), it sets
 * `demoEnded` so the sign-in page can say so. That lasts until the page reloads or someone signs in. */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { onInvalidCsrf, sessionRequest, signInRequest, signOutRequest, signUpRequest, startDemoRequest, type AuthCredentials, type BrowserSession, type SessionUser } from './authApi'
import { AuthContext, type AuthContextValue } from './authContext'
import { PRODUCT_NAME, productStorageKey } from '@/lib/productName'
import { LoaderCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<BrowserSession | null>(null)
  const [error, setError] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [signedOut, setSignedOut] = useState(false)
  const [demoEnded, setDemoEnded] = useState(false)
  const generation = useRef(0)
  // The last signed-in user and whether someone signed out on purpose, read when the next session arrives.
  const lastUser = useRef<SessionUser | null>(null)
  const deliberateSignOut = useRef(false)
  const broadcasts = useRef<BroadcastChannel | null>(null)

  const expireSession = useCallback((broadcast = false) => {
    if (broadcast) broadcasts.current?.postMessage('changed')
    generation.current++
    setSession(null)
    setError(false)
    setAttempt((value) => value + 1)
  }, [])

  useEffect(() => onInvalidCsrf(expireSession), [expireSession])

  useEffect(() => {
    if (typeof BroadcastChannel === 'undefined') return
    const channel = new BroadcastChannel('careerdrafter-session')
    broadcasts.current = channel
    channel.onmessage = (event?: MessageEvent) => {
      if (event?.data === 'signed-out') { deliberateSignOut.current = true; setSignedOut(true) }
      expireSession()
    }
    return () => { channel.close(); broadcasts.current = null }
  }, [expireSession])

  useEffect(() => {
    localStorage.removeItem(productStorageKey('authToken'))
    const controller = new AbortController()
    const current = ++generation.current
    sessionRequest(controller.signal).then((value) => {
      if (current !== generation.current) return
      if (lastUser.current?.demoExpiresAt && !value.user && !deliberateSignOut.current) setDemoEnded(true)
      lastUser.current = value.user
      setSession(value)
      setError(false)
    }).catch(() => { if (!controller.signal.aborted && current === generation.current) setError(true) })
    return () => controller.abort()
  }, [attempt])

  const startSession = useCallback(async (request: () => Promise<BrowserSession>) => {
    const current = ++generation.current
    const value = await request()
    if (current === generation.current) {
      lastUser.current = value.user
      deliberateSignOut.current = false
      setSession(value)
      setSignedOut(false)
      setDemoEnded(false)
      broadcasts.current?.postMessage('changed')
    }
  }, [])
  const signIn = useCallback(async (credentials: AuthCredentials) => {
    if (session) await startSession(() => signInRequest(credentials, session.csrfToken))
  }, [session, startSession])
  const startDemo = useCallback(async (code: string) => {
    if (session) await startSession(() => startDemoRequest(code, session.csrfToken))
  }, [session, startSession])
  const signUp = useCallback(async (credentials: AuthCredentials, turnstileToken: string) => {
    if (session) await signUpRequest(credentials, turnstileToken, session.csrfToken)
  }, [session])
  const signOut = useCallback(async () => {
    if (!session) return
    // Set before the request: a CSRF rejection reloads the session mid-request, and that is still not a demo running out.
    deliberateSignOut.current = true
    // Keep the session visible if the server could not confirm revocation.
    await signOutRequest(session.csrfToken)
    broadcasts.current?.postMessage('signed-out')
    setSignedOut(true)
    expireSession()
  }, [session, expireSession])
  if (error) return <main className="flex min-h-svh items-center justify-center px-6 py-12">
    <div className="grid w-full max-w-md justify-items-start gap-6">
      <div role="alert" className="grid gap-3">
        <h1 className="text-2xl font-semibold tracking-tight">We couldn’t load {PRODUCT_NAME}</h1>
        <p className="text-sm leading-relaxed text-muted-foreground">Something went wrong on our side. Please try again in a moment.</p>
      </div>
      <Button type="button" className="min-h-11" onClick={() => { setError(false); setAttempt((value) => value + 1) }}>Try again</Button>
    </div>
  </main>
  if (!session) return <main className="flex min-h-svh items-center justify-center px-6 py-12">
    <p role="status" className="session-check flex items-center gap-3 text-sm text-muted-foreground">
      <LoaderCircle aria-hidden="true" className="size-5 animate-spin motion-reduce:animate-none" />
      Checking your session…
    </p>
  </main>
  const value: AuthContextValue = { ...session, signIn, startDemo, signUp, signOut, expireSession, signedOut, demoEnded }
  return <AuthContext value={value}>{children}</AuthContext>
}
