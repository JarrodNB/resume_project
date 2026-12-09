# Fills a new demo account with Maya Okafor's made-up profile, career library and saved jobs
# (Demo::MayaSampleData). Records are created through the same services real users go through,
# so validations, size limits and the career library embedding sync behave normally. No AI task
# is started: the visitor runs tailoring, interviews and the rest live.
#
# The text is ours, not the visitor's, so every screenable field is saved as already screened
# (the same way chat saves career context it wrote itself). That keeps the AI service from
# screening our own sample text again.
#
# The sample data is fixed, so a failure here is a bug: it raises and the caller's transaction
# rolls the whole demo account back.
module Demo
  class CopySampleDataService < ApplicationService
    class SampleDataInvalid < StandardError; end

    # @param user [User] a new, empty demo account
    def initialize(user:)
      @user = user
    end

    # @return [ServiceResult] success with the user
    # @raise [SampleDataInvalid] when any sample record fails validation
    def call
      copy_profile
      MayaSampleData::EXPERIENCES.each { |role| copy_experience(role) }
      MayaSampleData::PROJECTS.each { |project| save_entry(:project, Project, project) }
      MayaSampleData::EDUCATIONS.each { |education| save_entry(:education, Education, education) }
      MayaSampleData::SKILLS.each { |skill| save_entry(:skill, Skill, skill) }
      MayaSampleData::CAREER_CONTEXTS.each { |context| save_entry(:career_context, CareerContext, context) }
      MayaSampleData::JOBS.each { |job| copy_job(job) }
      success(@user)
    end

    private

    # The profile service clears screening marks on changed text, so the summary is marked
    # screened after it saves.
    def copy_profile
      check!(Users::UpdateProfileService.call(user: @user, attributes: MayaSampleData::PROFILE), "profile")
      @user.update_columns(screened_fields: User.screened_field_names)
    end

    def copy_experience(role)
      entry = save_entry(:experience, Experience, role[:attributes], highlights: role[:highlights])
      entry.highlights.update_all(screened_fields: ExperienceHighlight.screened_field_names)
    end

    def save_entry(kind, model, attributes, highlights: nil)
      result = CareerLibrary::SaveLibraryEntryService.call(user: @user, kind: kind, highlights: highlights,
        attributes: attributes.merge(screened_fields: model.screened_field_names))
      check!(result, kind).value
    end

    def copy_job(job)
      created = Jobs::CreateJobService.call(user: @user,
        attributes: job[:attributes].merge(screened_fields: Job.screened_field_names))
      saved = check!(created, "job").value
      check!(Jobs::MoveJobToStageService.call(job: saved, stage: job[:stage]), "job stage") unless job[:stage] == "unapplied"
    end

    def check!(result, what)
      return result if result.success?

      raise SampleDataInvalid, "Demo sample #{what} is invalid: #{result.errors.join(', ')}"
    end
  end
end
