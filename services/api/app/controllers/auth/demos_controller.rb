# `POST /auth/demo`: turns a demo link code into a fresh demo account and signs this browser in
# to it (Demo::StartDemoService does the work). Requires Rails CSRF like every other auth write.
# Success returns the same JSON as sign-in. Any unusable link is one 404, so the response never
# says whether a code exists. A browser already signed in to another account is signed out of
# it first, so a demo never touches a real account.
module Auth
  class DemosController < ApplicationController
    include BrowserSessionPayload

    def create
      result = Demo::StartDemoService.call(code: params[:code])
      unless result.success?
        render json: { error: "demo_link_unavailable" }, status: :not_found
        return
      end

      sign_out
      reset_session
      sign_in(:user, result.value)
      stamp_authenticated_session
      render json: session_payload(result.value), status: :ok
    end
  end
end
