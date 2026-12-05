# POST /auth/demo signs a browser in to a new demo account and answers exactly like sign-in;
# any unusable link is one 404.
require "rails_helper"

RSpec.describe "Demo sign-in", type: :request do
  let(:headers) { { "CONTENT_TYPE" => "application/json", "ACCEPT" => "application/json", "HTTP_ORIGIN" => "http://localhost:5173" } }
  let(:me_query) { { query: "{ me { email name } }" }.to_json }
  let!(:invite) { create(:demo_invite, code: "acme-2026") }

  around do |example|
    previous = ActionController::Base.allow_forgery_protection
    ActionController::Base.allow_forgery_protection = true
    example.run
  ensure
    ActionController::Base.allow_forgery_protection = previous
  end

  def csrf_token
    get "/auth/session", headers: headers
    response.parsed_body.fetch("csrfToken")
  end

  def start_demo(code, token: csrf_token)
    post "/auth/demo", params: { code: code }.to_json, headers: headers.merge("X-CSRF-Token" => token)
  end

  def graphql_me
    post "/graphql", params: me_query, headers: headers.merge("X-CSRF-Token" => csrf_token)
    response.parsed_body.dig("data", "me")
  end

  it "creates a demo account, signs the browser in and returns the sign-in shape" do
    freeze_time do
      start_demo("acme-2026")

      expect(response).to have_http_status(:ok)
      user = User.demo.sole
      body = response.parsed_body
      expect(body.keys).to contain_exactly("user", "csrfToken", "taskOutcomeCursor")
      expect(body["user"]).to eq("id" => user.id, "email" => user.email, "name" => "Maya Okafor",
        "demoExpiresAt" => 24.hours.from_now.iso8601)
      expect(body["csrfToken"]).to be_present
      expect(body["taskOutcomeCursor"]).to eq("0")
      expect(invite.reload.visits_count).to eq(1)
    end
    expect(graphql_me).to eq("email" => User.demo.sole.email, "name" => "Maya Okafor")
  end

  it "uses the same keys as password sign-in, where demoExpiresAt is null" do
    start_demo("acme-2026")
    demo_body = response.parsed_body
    delete "/auth/sign_out", headers: headers.merge("X-CSRF-Token" => demo_body["csrfToken"])

    user = create(:user)
    post "/auth/sign_in", params: { user: { email: user.email, password: "a quiet orchard after rain" } }.to_json,
      headers: headers.merge("X-CSRF-Token" => csrf_token)
    sign_in_body = response.parsed_body

    expect(sign_in_body.keys).to match_array(demo_body.keys)
    expect(sign_in_body["user"].keys).to match_array(demo_body["user"].keys)
    expect(sign_in_body["user"]["demoExpiresAt"]).to be_nil

    get "/auth/session", headers: headers
    expect(response.parsed_body["user"]).to eq(sign_in_body["user"])
  end

  it "reports demoExpiresAt in the session bootstrap" do
    start_demo("acme-2026")
    get "/auth/session", headers: headers
    expect(response.parsed_body.dig("user", "demoExpiresAt")).to eq(User.demo.sole.demo_expires_at.iso8601)
  end

  it "signs a browser out of its real account before signing in to the demo" do
    real = create(:user)
    post "/auth/sign_in", params: { user: { email: real.email, password: "a quiet orchard after rain" } }.to_json,
      headers: headers.merge("X-CSRF-Token" => csrf_token)
    expect(response).to have_http_status(:ok)

    start_demo("acme-2026")

    expect(response).to have_http_status(:ok)
    expect(response.parsed_body.dig("user", "id")).not_to eq(real.id)
    expect(graphql_me["email"]).to eq(User.demo.sole.email)
    expect(real.reload).to have_attributes(name: "Test User", demo_expires_at: nil)
    expect(real.jobs).to be_empty
  end

  it "answers every unusable link with the same 404 and creates nothing" do
    expired = create(:demo_invite, code: "old-link", expires_at: 1.minute.ago)
    inactive = create(:demo_invite, code: "off-link", active: false)
    full = create(:demo_invite, code: "full-link", daily_account_limit: 0)

    [ "missing", expired.code, inactive.code, full.code, "Not A Code", "" ].each do |code|
      start_demo(code)
      expect(response).to have_http_status(:not_found)
      expect(response.parsed_body).to eq("error" => "demo_link_unavailable")
    end
    post "/auth/demo", params: {}.to_json, headers: headers.merge("X-CSRF-Token" => csrf_token)
    expect(response).to have_http_status(:not_found)
    expect(User.count).to eq(0)
  end

  it "keeps a signed-in browser's account when the link is unusable" do
    real = create(:user)
    post "/auth/sign_in", params: { user: { email: real.email, password: "a quiet orchard after rain" } }.to_json,
      headers: headers.merge("X-CSRF-Token" => csrf_token)

    start_demo("missing")

    expect(response).to have_http_status(:not_found)
    expect(graphql_me["email"]).to eq(real.email)
  end

  it "requires CSRF" do
    post "/auth/demo", params: { code: "acme-2026" }.to_json, headers: headers
    expect(response).to have_http_status(:unprocessable_content)
    expect(User.count).to eq(0)
  end

  it "rejects a password change from the demo session" do
    start_demo("acme-2026")
    patch "/auth/password/change", params: { user: { current_password: "x", password: "a brand new evening lantern",
      password_confirmation: "a brand new evening lantern" } }.to_json, headers: headers.merge("X-CSRF-Token" => response.parsed_body["csrfToken"])

    expect(response).to have_http_status(:unprocessable_content)
    expect(response.parsed_body["errors"]).to eq([ Accounts::ChangePasswordService::DEMO_REFUSED ])
  end

  context "when the demo's 24 hours are up but cleanup hasn't run yet" do
    before do
      start_demo("acme-2026")
      expect(response).to have_http_status(:ok)
    end

    it "treats the session as signed out on GET /auth/session" do
      travel Demo::StartDemoService::LIFETIME + 1.minute do
        get "/auth/session", headers: headers
        expect(response).to have_http_status(:ok)
        expect(response.parsed_body["user"]).to be_nil
        expect(User.demo.count).to eq(1)
      end
    end

    it "refuses GraphQL" do
      travel Demo::StartDemoService::LIFETIME + 1.minute do
        post "/graphql", params: me_query, headers: headers.merge("X-CSRF-Token" => csrf_token)
        expect(response).to have_http_status(:unauthorized)
      end
    end

    it "stops resolving the session for live connections" do
      session_id = Rack::Session::SessionId.new(cookies["_careerdrafter_session"])
      expect(BrowserSessions::ResolveSessionIdentityService.call(session_id: session_id)).to be_success
      travel Demo::StartDemoService::LIFETIME + 1.minute do
        expect(BrowserSessions::ResolveSessionIdentityService.call(session_id: session_id)).not_to be_success
      end
    end

    it "keeps working until then" do
      travel Demo::StartDemoService::LIFETIME - 1.minute do
        expect(graphql_me["name"]).to eq("Maya Okafor")
      end
    end
  end

  it "won't sign an ended demo account in" do
    user = create(:user, :demo, demo_expires_at: 1.minute.ago)
    expect(user).not_to be_active_for_authentication
    expect(user.inactive_message).to eq(:demo_ended)
  end
end
