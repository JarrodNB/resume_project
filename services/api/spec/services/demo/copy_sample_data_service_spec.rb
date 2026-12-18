# Maya's made-up data goes in through the normal library and job services, marked as already
# screened, with an embedding sync and no AI tasks.
require "rails_helper"

RSpec.describe Demo::CopySampleDataService do
  let(:user) { create(:user, :demo) }
  let(:data) { Demo::MayaSampleData }

  it "copies the profile, career library and saved jobs" do
    described_class.call(user: user)
    user.reload

    expect(user).to have_attributes(name: "Maya Okafor", contact_email: "maya.okafor@example.com", location: "Columbus, OH")
    expect(user.summary).to be_present
    expect(user.experiences.map(&:title)).to eq([ "Support Analyst", "Customer Support Lead", "Bookseller" ])
    expect(user.experiences.first.highlights.first.content).to start_with("Built the weekly churn report in SQL")
    expect(user.experiences.first.end_date).to be_nil
    expect(user.projects.count).to eq(data::PROJECTS.size)
    expect(user.educations.count).to eq(data::EDUCATIONS.size)
    expect(user.skills.map(&:name)).to eq(data::SKILLS.map { |skill| skill[:name] })
    expect(user.career_contexts.count).to eq(data::CAREER_CONTEXTS.size)
  end

  it "saves the jobs with their postings and job map stages" do
    described_class.call(user: user)

    target = user.jobs.find_by!(company: "Fernhill Health")
    expect(target).to have_attributes(title: "Product Analyst", stage: "unapplied")
    expect(target.description).to include("Fernhill Health makes appointment booking")
    expect(target.requirements).to include("Strong SQL", "Presents findings to senior leaders")
    expect(user.jobs.pluck(:company, :stage)).to contain_exactly(
      [ "Fernhill Health", "unapplied" ], [ "Marlow & Pike", "applied" ], [ "Brightwell", "interviewing" ])
    expect(user.jobs.find_by!(stage: "applied").applied_at).to be_present
  end

  it "marks every screenable field as already screened, because the text is ours" do
    described_class.call(user: user)
    user.reload

    expect(user.screened_fields).to match_array(User.screened_field_names)
    [ user.experiences, user.experiences.flat_map(&:highlights), user.projects, user.educations, user.skills,
      user.career_contexts, user.jobs ].each do |records|
      records.each { |record| expect(record.screened_fields).to match_array(record.class.screened_field_names) }
    end
  end

  it "queues the career library embedding sync and starts no AI work" do
    expect { described_class.call(user: user) }
      .to have_enqueued_job(CareerLibrary::SyncLibraryEmbeddingsJob).with(user.id).at_least(:once)
    expect(user.ai_tasks).to be_empty
  end

  it "keeps the landing page's open gap unanswered so the demo can answer it live" do
    described_class.call(user: user)
    expect(user.career_contexts.pluck(:requirement)).not_to include("Presents findings to senior leaders")
  end
end
