# Real committed rows and separate PostgreSQL connections show that demo visits arriving together,
# on different links, can't pass the daily cap across all links: every start waits on one shared
# advisory lock.
require "rails_helper"
require "timeout"

RSpec.describe Demo::StartDemoService do
  self.use_transactional_tests = false

  let!(:invites) { Array.new(4) { |index| create(:demo_invite, code: "link-#{index}") } }

  after do
    User.demo.find_each(&:destroy!)
    DeletedAccountAiSpend.delete_all
    DemoInvite.delete_all
  end

  it "creates no more than the all-links cap when visits on several links arrive at once" do
    stub_const("DEMO_ACCOUNTS_PER_DAY", 2)
    ready = Queue.new
    start = Queue.new
    threads = invites.map do |invite|
      Thread.new do
        ActiveRecord::Base.connection_pool.with_connection do
          ready << true
          start.pop
          described_class.call(code: invite.code)
        end
      end
    end
    Timeout.timeout(10) { invites.size.times { ready.pop } }
    invites.size.times { start << true }
    results = Timeout.timeout(60) { threads.map(&:value) }

    expect(results.count(&:success?)).to eq(2)
    expect(results.reject(&:success?).map(&:code)).to all(eq(:demo_link_unavailable))
    expect(User.demo.count).to eq(2)
    expect(DemoInvite.sum(:visits_count)).to eq(2)
  ensure
    threads&.each { |thread| thread.kill if thread.alive? }
    threads&.each(&:join)
  end
end
