/** Calls Rails account endpoints using browser cookies and Rails CSRF protection.
 * Only safe user details and a CSRF token are returned to JavaScript. */
import { API_URL } from '@/lib/apiConfig'

export interface AuthCredentials { email: string; password: string; name?: string }
/** Safe user fields. `demoExpiresAt` is set (ISO time) only for a short-lived demo account. */
export interface SessionUser { id: string; email: string; name: string | null; demoExpiresAt?: string | null }
export interface BrowserSession { user: SessionUser | null; csrfToken: string; taskOutcomeCursor?: string | null }

export class AuthRequestError extends Error {
  readonly messages: string[]
  readonly status?: number
  constructor(messages: string[], status?: number) {
    super(messages.join(' '))
    this.name = 'AuthRequestError'
    this.messages = messages
    this.status = status
  }
}
// Account pages and GraphQL share a provider, but REST failures arrive outside Apollo.
const invalidCsrfListeners = new Set<() => void>()
/** Refresh session state after an explicit CSRF rejection; never replay the write. */
export function onInvalidCsrf(listener: () => void): () => void {
  invalidCsrfListeners.add(listener)
  return () => { invalidCsrfListeners.delete(listener) }
}
const JSON_HEADERS = { 'Content-Type': 'application/json', Accept: 'application/json' }

export async function sessionRequest(signal?: AbortSignal): Promise<BrowserSession> {
  const response = await fetch(`${API_URL}/auth/session`, { credentials: 'include', cache: 'no-store', signal })
  if (!response.ok) throw new AuthRequestError(await readErrorMessages(response), response.status)
  return response.json()
}
export function signInRequest(credentials: AuthCredentials, csrfToken: string): Promise<BrowserSession> {
  return requestSession('/auth/sign_in', credentials, csrfToken)
}
/** Opens a demo link: Rails signs this browser out of any old account and into a fresh demo account.
 * Fails with 404 when the link is unknown, inactive, expired or full, and 429 when rate limited. */
export async function startDemoRequest(code: string, csrfToken: string): Promise<BrowserSession> {
  const response = await fetch(`${API_URL}/auth/demo`, {
    method: 'POST', credentials: 'include', headers: { ...JSON_HEADERS, 'X-CSRF-Token': csrfToken },
    body: JSON.stringify({ code }),
  })
  if (!response.ok) throw new AuthRequestError(await readErrorMessages(response), response.status)
  return response.json()
}
export function signUpRequest(credentials: AuthCredentials, turnstileToken: string, csrfToken: string): Promise<{ message: string }> {
  return accountRequest('/auth/sign_up', { user: credentials, turnstile_token: turnstileToken }, csrfToken)
}
export function resendConfirmationRequest(email: string, csrfToken: string): Promise<{ message: string }> {
  return accountRequest('/auth/confirmation', { user: { email } }, csrfToken)
}
/** Consumes an email link token. On success the API returns the confirmed email so sign-in can be prefilled. */
export function verifyEmailRequest(token: string, csrfToken: string): Promise<{ message: string; email?: string }> {
  return accountRequest('/auth/confirmation/verify', { confirmation_token: token }, csrfToken)
}
export function requestPasswordReset(email: string, csrfToken: string): Promise<{ message: string }> {
  return accountRequest('/auth/password', { user: { email } }, csrfToken)
}
export function resetPasswordRequest(token: string, password: string, confirmation: string, csrfToken: string): Promise<{ message: string }> {
  return accountRequest('/auth/password', { user: { reset_password_token: token, password, password_confirmation: confirmation } }, csrfToken, 'PUT')
}
export function changePasswordRequest(current: string, password: string, confirmation: string, csrfToken: string): Promise<{ message: string }> {
  return accountRequest('/auth/password/change', { user: { current_password: current, password, password_confirmation: confirmation } }, csrfToken, 'PATCH')
}
/** Permanently deletes the signed-in account; the server signs this browser out on success. */
export function deleteAccountRequest(current: string, csrfToken: string): Promise<{ message: string }> {
  return accountRequest('/auth/account', { user: { current_password: current } }, csrfToken, 'DELETE')
}
async function accountRequest(path: string, body: unknown, csrfToken: string, method = 'POST'): Promise<{ message: string }> {
  const response = await fetch(`${API_URL}${path}`, {
    method, credentials: 'include', headers: { ...JSON_HEADERS, 'X-CSRF-Token': csrfToken },
    body: JSON.stringify(body),
  })
  if (!response.ok) throw new AuthRequestError(await readErrorMessages(response), response.status)
  return response.json()
}
export async function signOutRequest(csrfToken: string): Promise<void> {
  const response = await fetch(`${API_URL}/auth/sign_out`, {
    method: 'DELETE', credentials: 'include', headers: { ...JSON_HEADERS, 'X-CSRF-Token': csrfToken },
  })
  if (!response.ok) throw new AuthRequestError(await readErrorMessages(response), response.status)
}
async function requestSession(path: string, credentials: AuthCredentials, csrfToken: string): Promise<BrowserSession> {
  const response = await fetch(`${API_URL}${path}`, {
    method: 'POST', credentials: 'include', headers: { ...JSON_HEADERS, 'X-CSRF-Token': csrfToken },
    body: JSON.stringify({ user: credentials }),
  })
  if (!response.ok) throw new AuthRequestError(await readErrorMessages(response), response.status)
  return response.json()
}
async function readErrorMessages(response: Response): Promise<string[]> {
  const body: { code?: string; errors?: string[]; error?: string } = await response.json().catch(() => ({}))
  if (response.status === 422 && body.code === 'invalid_csrf') invalidCsrfListeners.forEach((listener) => listener())
  if (body.errors?.length) return body.errors
  if (body.error) return [body.error]
  return [`Something went wrong (HTTP ${response.status}). Please try again.`]
}
