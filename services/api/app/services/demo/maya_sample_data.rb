# MADE-UP SAMPLE DATA. Maya Okafor, Tallow Books, Fernhill Health and every other person,
# company, school, number and posting in this file are invented for the demo. Nothing here
# comes from a real user. It matches the landing page's worked example
# (apps/landing/src/workedExample.ts) with more detail, so a demo account has a believable
# career library and a few saved jobs to work with.
#
# `Demo::CopySampleDataService` copies this into a new demo account. Keep it plain data:
# every value must pass the same validations as text a real user types. Contact details use
# reserved example domains and 555-01xx phone numbers so they can never reach anyone.
module Demo
  module MayaSampleData
    PROFILE = {
      name: "Maya Okafor",
      contact_email: "maya.okafor@example.com",
      phone: "(555) 014-2290",
      location: "Columbus, OH",
      links: [ { "label" => "Portfolio", "url" => "https://maya-okafor.example/portfolio" } ],
      summary: "Support analyst moving into product analytics. Five years at Tallow Books, first " \
        "leading the support team and now building the SQL reporting that tells support and " \
        "product which customers are about to leave and why. I like work where the numbers and " \
        "the customer conversations have to agree before anyone acts on them."
    }.freeze

    # Roles, newest first. A nil end_date means the role is current.
    EXPERIENCES = [
      {
        attributes: {
          title: "Support Analyst", company: "Tallow Books", location: "Columbus, OH (hybrid)",
          start_date: Date.new(2022, 3, 1), end_date: nil,
          description: "Tallow Books is an online book subscription service with about 80,000 " \
            "subscribers. I moved from leading the support team into its first analyst role, " \
            "reporting to the Head of Support and working closely with product."
        },
        highlights: [
          "Built the weekly churn report in SQL, so support could see accounts at risk; the " \
            "support leads use it every Monday to plan outreach calls",
          "Wrote the guide new analysts use to read the numbers, including what each churn " \
            "measure counts and the mistakes people make with it",
          "Tagged 18 months of cancellation tickets by reason with the support leads, so churn " \
            "could be split by cause for the first time",
          "Matched failed-payment tickets to account data and showed a billing-page bug touched " \
            "about 3% of renewals; product fixed it in the next sprint",
          "Kept a shared spreadsheet of ticket volume by product area with simple charts that " \
            "the support leads check each week"
        ]
      },
      {
        attributes: {
          title: "Customer Support Lead", company: "Tallow Books", location: "Columbus, OH",
          start_date: Date.new(2019, 6, 1), end_date: Date.new(2022, 2, 28),
          description: "Led a team of five support agents across two shifts, handling email and " \
            "chat for subscribers."
        },
        highlights: [
          "Ran 40 customer calls to learn why people cancelled, then wrote up the top reasons",
          "Kept first-response time under four hours through the 2021 holiday rush with a team of five",
          "Rewrote 60 help-centre articles; tickets on those topics fell by about a fifth over the next quarter",
          "Trained eight new agents and wrote the onboarding checklist the team still uses"
        ]
      },
      {
        attributes: {
          title: "Bookseller", company: "Riverside Readers", location: "Columbus, OH",
          start_date: Date.new(2017, 8, 1), end_date: Date.new(2019, 5, 31),
          description: "Independent bookshop with a busy children's section."
        },
        highlights: [
          "Ran stock counts and weekly reorders for the children's section",
          "Started a monthly reading-club newsletter that grew to 600 subscribers"
        ]
      }
    ].freeze

    PROJECTS = [
      {
        name: "Cancellation reasons tagger", role: "Creator",
        start_date: Date.new(2023, 1, 1), end_date: Date.new(2023, 4, 30), ongoing: false,
        description: "A small Python script and spreadsheet that tags free-text cancellation " \
          "survey comments by theme using keyword rules. I checked it against 300 comments I " \
          "labelled by hand and it agreed on about 85% of them, which was good enough for the " \
          "monthly churn review."
      },
      {
        name: "Library branch visits study", role: "Volunteer analyst",
        start_date: Date.new(2024, 2, 1), end_date: nil, ongoing: true,
        description: "Volunteer work for a local library friends group. I combined three years " \
          "of branch visit counts and event sign-ups in Google Sheets to show which evening " \
          "events brought new library card sign-ups, and presented it at their annual meeting."
      }
    ].freeze

    EDUCATIONS = [
      {
        institution: "Northline Community College", degree: "Certificate", field_of_study: "Data Analytics",
        start_date: Date.new(2021, 9, 1), end_date: Date.new(2022, 5, 31), ongoing: false,
        description: "Evening program: SQL, introductory statistics, spreadsheet modelling and Tableau basics."
      },
      {
        institution: "Harrow Valley University", degree: "B.A.", field_of_study: "English",
        start_date: Date.new(2013, 9, 1), end_date: Date.new(2017, 5, 31), ongoing: false,
        description: nil
      }
    ].freeze

    SKILLS = [
      { name: "SQL", category: "Data" },
      { name: "PostgreSQL", category: "Data" },
      { name: "Churn analysis", category: "Data" },
      { name: "Google Sheets", category: "Tools" },
      { name: "Excel", category: "Tools" },
      { name: "Metabase", category: "Tools" },
      { name: "Zendesk", category: "Tools" },
      { name: "Python (basic)", category: "Tools" },
      { name: "Customer interviews", category: "Research" },
      { name: "Survey analysis", category: "Research" },
      { name: "Writing for non-analysts", category: "Communication" },
      { name: "Training and onboarding", category: "Communication" }
    ].freeze

    # Notes that help the writing but never appear on a resume. The landing page's open gap
    # ("Presents findings to senior leaders") is left out on purpose so the demo can answer it live.
    CAREER_CONTEXTS = [
      {
        requirement: "Why I'm moving from support into product analytics",
        response: "I kept ending up as the person who turned support tickets into numbers the " \
          "product team would listen to. The billing-page bug is the clearest case: support had " \
          "felt it for months, but it only got fixed once I tied the tickets to renewal data. I " \
          "want that to be the whole job, closer to product decisions."
      },
      {
        requirement: "Working with engineers and data tools",
        response: "I don't write production code. I write my own SQL against a read-only copy of " \
          "our Postgres database, and I pair with our one data engineer when I need a new table " \
          "or a fix to how events are logged. I can read a little Python and change simple scripts."
      }
    ].freeze

    # Saved jobs with their posting text, as if pasted and parsed. The first is the landing
    # page's target job; stage is where the job sits on Maya's job map.
    JOBS = [
      {
        stage: "unapplied",
        attributes: {
          title: "Product Analyst", company: "Fernhill Health", location: "Remote (US)",
          url: "https://fernhillhealth.example/careers/product-analyst",
          description: <<~POSTING.strip,
            Fernhill Health makes appointment booking and reminder software for small community
            clinics. More than 1,200 clinics use Fernhill to fill their schedules and cut no-shows.

            We're hiring our second Product Analyst. You'll join the product team and help us
            decide what to build next by finding out how clinics actually use Fernhill, where they
            get stuck and why some of them leave. You'll work with product managers, designers and
            our customer success team, and you'll share what you find with the leadership team.

            This is a good fit for someone who has done analysis close to customers, for example in
            support, success or operations, and wants to move closer to product decisions.

            Salary range: $85,000 to $100,000. Fully remote within the US.
          POSTING
          requirements: [
            "Strong SQL",
            "Comfortable building dashboards in Looker, Tableau, Metabase or similar",
            "Talks to customers directly",
            "Presents findings to senior leaders",
            "2+ years in an analytical role"
          ],
          responsibilities: [
            "Build and maintain dashboards for product usage, retention and clinic health",
            "Dig into why clinics churn and share what you find with product and customer success",
            "Join customer calls to understand how clinics use Fernhill day to day",
            "Help product managers size problems and measure what shipped changes did",
            "Present a monthly product health review to the leadership team"
          ],
          nice_to_haves: [
            "Experience with A/B tests or product experiments",
            "Some Python or R",
            "Background in healthcare or another regulated industry"
          ]
        }
      },
      {
        stage: "applied",
        attributes: {
          title: "Insights Analyst", company: "Marlow & Pike", location: "Chicago, IL (hybrid)",
          url: "https://marlowandpike.example/jobs/insights-analyst",
          description: <<~POSTING.strip,
            Marlow & Pike is an online retailer of kitchen and home goods. Our Insights team turns
            customer feedback, reviews and order data into recommendations for the merchandising
            and customer experience teams.

            As an Insights Analyst you'll own our monthly customer feedback report, run small
            surveys and help teams understand why customers return products. Hybrid, three days a
            week in our Chicago office.
          POSTING
          requirements: [
            "SQL and spreadsheet skills",
            "Experience analyzing customer feedback or survey data",
            "Clear writing for non-technical readers",
            "1+ years in an analyst, research or customer-facing role"
          ],
          responsibilities: [
            "Own the monthly customer feedback report",
            "Design and analyze short customer surveys",
            "Partner with merchandising to understand product returns"
          ],
          nice_to_haves: [ "Retail or e-commerce experience", "Experience with text analysis tools" ]
        }
      },
      {
        stage: "interviewing",
        attributes: {
          title: "Support Ops Analyst", company: "Brightwell", location: "Remote (US)",
          url: "https://brightwell.example/careers/support-ops-analyst",
          description: <<~POSTING.strip,
            Brightwell makes scheduling software for home services businesses. Our support team
            answers about 15,000 conversations a month, and we want to use that data better.

            The Support Ops Analyst owns reporting for the support team: staffing forecasts,
            ticket trends and the quality program. You'll work with support leads every day and
            with product when ticket trends point to a bug or a confusing feature.
          POSTING
          requirements: [
            "Experience in a customer support team",
            "SQL or strong spreadsheet skills",
            "Experience with Zendesk, Intercom or a similar help desk",
            "Comfortable presenting trends to support leadership"
          ],
          responsibilities: [
            "Build weekly support reporting and staffing forecasts",
            "Spot ticket trends and raise them with product",
            "Run the support quality review program"
          ],
          nice_to_haves: [ "Workforce management experience", "Experience with Metabase or Looker" ]
        }
      }
    ].freeze
  end
end
