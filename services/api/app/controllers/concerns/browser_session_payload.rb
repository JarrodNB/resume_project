# The JSON a browser gets when it bootstraps, signs in or starts a demo: the safe user fields,
# a fresh Rails CSRF token and the AI task outcome watermark. One shape for every endpoint
# that hands the browser a session, so the web app reads them all the same way.
# Safe user fields: id, email, name and demoExpiresAt (ISO 8601, or null for real accounts).
module BrowserSessionPayload
  extend ActiveSupport::Concern

  private

  # The outcome watermark is captured before the browser can start new workspace work.
  def session_payload(user)
    { user: user && safe_user_fields(user), csrfToken: form_authenticity_token,
      taskOutcomeCursor: user ? (user.ai_task_outcomes.maximum(:sequence) || 0).to_s : nil }
  end

  def safe_user_fields(user)
    { id: user.id, email: user.email, name: user.name, demoExpiresAt: user.demo_expires_at&.iso8601 }
  end

  # Marks the session as freshly authenticated; BrowserSessions::ResolveSessionIdentityService
  # expires it a day later.
  def stamp_authenticated_session
    session[:authenticated_at] = Time.current.to_i
  end
end
