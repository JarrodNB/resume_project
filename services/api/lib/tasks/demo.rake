# Operator commands for demo links (`/demo/<code>`); there is no admin UI. Examples:
#   bin/rails "demo:create_invite[acme-2026,Resume sent to Acme]"
#   bin/rails "demo:create_invite[acme-2026,Resume sent to Acme,3,2027-03-01]"  (daily cap, expiry date UTC)
#   bin/rails demo:list_invites
#   bin/rails "demo:deactivate_invite[acme-2026-k7f3x2]"
# create_invite adds a random suffix to the slug (acme-2026 becomes e.g. acme-2026-k7f3x2), so a
# code can't be guessed from the company name on a resume; it prints the final code and path.
# Turning a link off stops new demos; existing demo accounts run out normally.
namespace :demo do
  desc "Create a demo link: demo:create_invite[slug,label,daily_account_limit,expires_on] (a random suffix is added to the slug)"
  task :create_invite, [ :slug, :label, :daily_account_limit, :expires_on ] => :environment do |_task, args|
    slug = args[:slug].to_s.strip.downcase
    attributes = { label: args[:label].to_s.strip }
    attributes[:daily_account_limit] = Integer(args[:daily_account_limit]) if args[:daily_account_limit].present?
    attributes[:expires_at] = Date.iso8601(args[:expires_on]).in_time_zone("UTC") if args[:expires_on].present?
    invite = DemoInvite.new(attributes.merge(code: DemoInvite.code_with_random_suffix(slug)))
    # A suffix clash is very unlikely; try a fresh one a few times before reporting it.
    3.times do
      break unless invite.invalid? && invite.errors.of_kind?(:code, :taken)

      invite.code = DemoInvite.code_with_random_suffix(slug)
    end
    abort "Could not create demo link: #{invite.errors.full_messages.join(', ')}" unless invite.save
    puts "Created demo link #{invite.code} (#{invite.label}), up to #{invite.daily_account_limit} demo accounts a day"
    puts "Code: #{invite.code}"
    puts "Path: /demo/#{invite.code}"
  rescue ArgumentError, Date::Error => error
    abort "Could not create demo link: #{error.message}"
  end

  desc "List demo links with their visit counts"
  task list_invites: :environment do
    DemoInvite.order(:created_at).each do |invite|
      status = if !invite.active? then "inactive"
      elsif invite.expires_at && invite.expires_at <= Time.current then "expired"
      else "active"
      end
      puts [ invite.code, status, invite.label, "visits=#{invite.visits_count}",
        "last_visit=#{invite.last_visited_at&.iso8601 || '-'}", "daily_limit=#{invite.daily_account_limit}",
        "expires=#{invite.expires_at&.iso8601 || '-'}" ].join("\t")
    end
  end

  desc "Turn off a demo link: demo:deactivate_invite[code]"
  task :deactivate_invite, [ :code ] => :environment do |_task, args|
    invite = DemoInvite.find_by(code: args[:code].to_s.strip.downcase)
    abort "No demo link with code #{args[:code].inspect}" unless invite
    invite.update!(active: false)
    puts "Deactivated demo link #{invite.code}"
  end
end
