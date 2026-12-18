# Operators manage demo links only through these rake tasks.
require "rails_helper"
require "rake"

RSpec.describe "demo rake tasks" do
  before(:all) do
    Rails.application.load_tasks unless Rake::Task.task_defined?("demo:create_invite")
  end

  def capture_stdout
    original = $stdout
    $stdout = StringIO.new
    yield
    $stdout.string
  ensure
    $stdout = original
  end

  def run(name, *args)
    task = Rake::Task[name]
    task.reenable
    expect { task.invoke(*args) }.to output.to_stdout
  end

  it "creates a link from a normalized slug plus a random suffix, with optional daily cap and expiry" do
    task = Rake::Task["demo:create_invite"]
    task.reenable
    output = capture_stdout { task.invoke(" Acme-2026 ", "Resume sent to Acme", "3", "2027-03-01") }

    invite = DemoInvite.sole
    expect(invite.code).to match(/\Aacme-2026-[a-z0-9]{6}\z/)
    expect(invite).to have_attributes(label: "Resume sent to Acme", daily_account_limit: 3,
      expires_at: Time.utc(2027, 3, 1), active: true)
    expect(output).to include("Code: #{invite.code}", "Path: /demo/#{invite.code}")
  end

  it "defaults a new link to 5 demo accounts a day" do
    run("demo:create_invite", "acme-2026", "Resume sent to Acme")
    expect(DemoInvite.sole.daily_account_limit).to eq(5)
  end

  it "tries a fresh suffix when the first one is taken" do
    create(:demo_invite, code: "acme-2026-aaaaaa")
    allow(DemoInvite).to receive(:code_with_random_suffix).and_return("acme-2026-aaaaaa", "acme-2026-bbbbbb")
    run("demo:create_invite", "acme-2026", "Resume sent to Acme")
    expect(DemoInvite.pluck(:code)).to contain_exactly("acme-2026-aaaaaa", "acme-2026-bbbbbb")
  end

  it "refuses an invalid code without creating anything" do
    task = Rake::Task["demo:create_invite"]
    task.reenable
    expect { task.invoke("bad_code!", "Label") }.to raise_error(SystemExit).and output(/Could not create demo link/).to_stderr
    expect(DemoInvite.count).to eq(0)
  end

  it "lists links with their visits" do
    create(:demo_invite, code: "acme-2026", visits_count: 3)
    task = Rake::Task["demo:list_invites"]
    task.reenable
    expect { task.invoke }.to output(/acme-2026\tactive\t.*visits=3/).to_stdout
  end

  it "deactivates a link" do
    invite = create(:demo_invite, code: "acme-2026")
    run("demo:deactivate_invite", "acme-2026")
    expect(invite.reload.active).to be(false)
  end
  it "lists a link's visits newest first, and says when there are none" do
    invite = create(:demo_invite, code: "acme-2026-k7f3x2")
    expect { Rake::Task["demo:list_visits"].tap(&:reenable).invoke("acme-2026-k7f3x2") }
      .to output("No visits yet for acme-2026-k7f3x2\n").to_stdout
    create(:demo_visit, demo_invite: invite, started_at: Time.utc(2026, 12, 1, 9))
    create(:demo_visit, demo_invite: invite, started_at: Time.utc(2026, 12, 2, 9), guide_started_at: Time.utc(2026, 12, 2, 9, 1),
      guide_rooms_count: 2, last_stop: "library", furthest_stop: "job_resume", guide_end_reason: "completed", guide_seconds: 330)
    create(:demo_visit, started_at: Time.utc(2026, 12, 3, 9)) # another link's

    task = Rake::Task["demo:list_visits"]
    task.reenable
    lines = capture_stdout { task.invoke("ACME-2026-K7F3X2") }.lines(chomp: true)
    expect(lines).to eq([
      "2026-12-02T09:00:00Z\tguide=yes\trooms=2\tlast_stop=library\tfurthest_stop=job_resume\tend=completed\tguide_minutes=5.5",
      "2026-12-01T09:00:00Z\tguide=no\trooms=0\tlast_stop=-\tfurthest_stop=-\tend=-\tguide_minutes=0.0"
    ])
  end

  it "refuses to list visits for an unknown link" do
    task = Rake::Task["demo:list_visits"]
    task.reenable
    expect { task.invoke("nope") }.to raise_error(SystemExit).and output(/No demo link/).to_stderr
  end
end
