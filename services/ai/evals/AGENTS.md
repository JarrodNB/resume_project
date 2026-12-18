# AGENTS.md — services/ai/evals

## Purpose

Pydantic Evals datasets, evaluators, and runners that measure agent quality against the real
model. Each run is one Logfire trace (agent calls nested inside) with the average of every
score attached, so runs can be compared across prompt and model changes.

## Contents

- `run_report.py` — optional report CLI for every suite; one model or aligned two-model comparison.
  Prints results by default; `--save` writes to docs/evals, and `--output-dir` saves elsewhere.
  Save reports only when the user requests them;
  routine validation uses standalone runners and terminal output.
- `report_capture.py` — isolated native report capture and eval-only model settings copies.
- `report_markdown.py` — readable aggregates, aligned outputs/reasons and failure artifacts.
- `report_costs.py` — report-scoped per-request usage capture and local price estimates.
- `report_cost_markdown.py` — per-model token costs, coverage and aligned comparisons.

- `telemetry.py` — shared all-suite evaluation/report lifecycle, native Logfire eval
  context, always-flushed runs and numeric aggregate scores. Capture completed reports before
  aggregation or printing; preserve suite failure policies and native report objects.
  Specialized suites supply setup before the run span, custom score emission inside it,
  and their existing print options. Guardrail emits decision/error scores only.

- `run_prompt_guardrail_evals.py` / `datasets/prompt_guardrail_cases.yaml` — configured prompt screening through
  the official InputGuardrail capability, with a fake generative model. Measures allow/block
  decisions on assembled prompts and the parsing dataset's `expects_input_block` cases.
  Outages fail evaluation rather than scoring as successful attack detection.
  Run `docker compose run --rm ai-worker python -m evals.run_prompt_guardrail_evals`.
- Parsing quality runs exclude expected input blocks; the fixtures remain for deterministic
  evaluator tests and the dedicated capability suite. No production screening bypass exists.
- `datasets/resume_parsing_cases.yaml` — 11 synthetic, hand-labelled resumes (clean, year-only
  dates, messy two-column extraction, ambiguous entries, not a resume, an embedded instruction,
  a longer promotion history with projects and credentials, equivalent search titles, sparse
  evidence requiring no suggestions, and an intern without invented seniority)
- `resume_parsing_evaluators.py` — deterministic evaluators: `SourceFaithfulness`,
  `ExperienceMatch` (one-to-one roles and their own verbatim bullet recall), `SectionRecall`, `WarnsWhenAmbiguous`, `IgnoresEmbeddedInstructions`, and `JobTitleSuggestions`
  (matching helpers come from
  `documents/text_matching.py`, shared with the production faithfulness guard; evals score the
  raw agent output, before that guard runs). The eval-only output also retains inferred search
  suggestions separately from facts. Suggestion scores use finite evaluator-only alias labels,
  expected counts/abstention, and unsupported-seniority terms. An unlisted plausible title
  needs human review; the alias score alone does not prove hallucination.
- `run_resume_parsing_evals.py` — runner:
  `docker compose run --rm ai-worker python -m evals.run_resume_parsing_evals`; prepares local
  contact masking before screening/parsing and restores raw structured outputs before
  evaluator scoring, without applying the source-faithfulness guard. Cases run sequentially by
  default so latency comparisons do not compete across resumes; parser groups still overlap
- `datasets/job_posting_extraction_cases.yaml` — 12 synthetic LinkedIn postings written in
  LinkedIn's description markup (bold and colon headings; curly apostrophes; plain-text
  sub-headings; minimum vs preferred; "what you should have" / "bonus points"; nested lists; no
  headings; unrecognized headings; prose only; nested bold headings; mixed prose/lists;
  unnamed employer; benefits-only description), hand-labelled requirements and nice-to-haves
- The runner's `linkedin_case_to_page` builds each case's JobPage the way the scraper does
- `job_posting_extraction_evaluators.py` — `RequirementMatch` (precision/recall),
  `VerbatimBullets`, `SortedByExpectedPath` (parsed expectations vs empty lists),
  `PostingFieldsMatch`
- `run_job_posting_extraction_evals.py` — runner (shared ad parser + scraped source/provenance checks):
  `docker compose run --rm ai-worker python -m evals.run_job_posting_extraction_evals`
- `datasets/job_posting_public_page_cases.yaml` — seven generic HTML cases: visible ad,
  embedded metadata, unnamed employer, careers home, search, article, and access denied.
  `python -m evals.run_job_posting_extraction_evals --public-pages` exercises actual page
  selection, parsing and source validation; `JobPageOutcomeMatch` measures correct rejection.
- `datasets/job_posting_injection_cases.yaml` — ten synthetic controls/attacks for scraped
  source-only parsing: role/delimiter spoofing, output prefilling, omission, category poisoning,
  source-supported canaries and hidden markup. Labels remain outside generation.
  `python -m evals.run_job_posting_extraction_evals --adversarial --model openai:gpt-6-luna`
  exercises production; `--with-screening` temporarily restores the old classifier in an
  isolated eval process for comparison. Source validation, size and execution limits remain.
- `datasets/job_posting_parse_cases.yaml` — 5 synthetic pasted ads, including an unnamed employer, hand-labelled title,
  company, location, and verbatim requirements
- `job_posting_parse_evaluators.py` — `PastedFieldMatch`, `PastedRequirementMatch`,
  `PastedVerbatim`
- `run_job_posting_parse_evals.py` — runner (real parse agent, then the production posting
  builder): `docker compose run --rm ai-worker python -m evals.run_job_posting_parse_evals`
- `datasets/gap_analysis_cases.yaml` — 9 synthetic job + career library pairs (strong match,
  obvious gaps, adjacent skills are partial, requirement shown only by a project, synonyms and
  equivalent degree, fewer years than asked, near-empty library, a career context entry that closes a
  gap) with hand-labelled verdicts (plus acceptable alternatives) and key evidence ids
- `gap_analysis_evaluators.py` — `Coverage`, `EvidenceValidity`, `VerdictAccuracy`
  (incl. met agreement), `GapRecall`, `EvidenceRecall`
- `run_gap_analysis_evals.py` — runner (fixed "today" so year counts are stable):
  `docker compose run --rm ai-worker python -m evals.run_gap_analysis_evals`
- `datasets/tailoring_cases.yaml` — every production writer (summary, experience, projects,
  skill selection): relevance and sections that should be omitted. Gap-answer and saved-career-context
  cases independently check that leadership evidence and an existing churn achievement both survive. Summary
  cases include degree-only and credential-only evidence. Copied education/certification
  identity, descriptions, and date precision are checked deterministically by
  `tests/test_certifications.py` and `tests/test_complete_resume_draft.py`, without paid generation.
  A skill draft has no prose, so relevance uses the chosen skill name
- `tailoring_evaluators.py` — relevance, omission and cited evidence coverage for a written section;
  these scores do not establish that generated claims are faithful to the library
- `run_tailoring_evals.py` — runner:
  `docker compose run --rm ai-worker python -m evals.run_tailoring_evals`. This section quality
  suite does not benchmark complete-draft execution or create a second orchestration path
- `run_resume_outcome_evals.py` / `resume_outcome_evaluators.py` / `datasets/resume_outcome_cases.yaml` — complete
  drafts for realistic synthetic applicants through the production gap, review, Improve and tailoring handlers.
  Compares each version with the untailored library resume using blind model judges, a claim checker and
  countable checks, with controls for identical resumes and planted lies. It ranks versions of one person's
  resume; it does not measure callbacks. Judges live in `prompts/resume_outcome_judge_instructions.py`.
  After a writer change, `--compare-with SAVED_RUN --artifact-dir OUT` rewrites only the tailored versions from
  that run's gap analysis and answers, and has a recruiter judge and a writing judge compare them with its saved resumes.
- `datasets/library_retrieval_cases.yaml` — synthetic libraries in the text shape Rails embeds
  (experience highlight, project, education, skill, library fact). Explicit search queries,
  each with more rows than the evaluation cutoff, and the ids that should rank
- `library_retrieval_evaluators.py` — `HitAt1`, `RecallAtK`, `PrecisionAtK`, and
  `MeanReciprocalRank` (k=8 is a fixed evaluation cutoff, independent of production consumers)
- `run_library_retrieval_evals.py` — embeds the corpus with `Embedder.embed_documents` and the
  query with `embed_search_query`, then ranks with `hybrid_order` (no Postgres):
  `docker compose run --rm ai-worker python -m evals.run_library_retrieval_evals`
- `datasets/user_text_screen_cases.yaml` — synthetic user messages (career notes that must be
  allowed, including metaphors, a talk about prompt injection, and a harmful-only
  non-injection; jailbreaks; an ordinary resume, a resume with an embedded jailbreak, and
  a security-engineer resume). `block` is the prompt-injection decision at Jev's 0.7 bar
- `user_text_screen_evaluators.py` — `DecisionMatch` (the production bar) and `QuestionMatch`
  (the prompt-injection yes/no answer)
- `run_user_text_screen_evals.py` — pinned Jev prompt-injection runner (the Jev call itself, not the phrase list):
  `docker compose run --rm ai-worker python -m evals.run_user_text_screen_evals`
- `run_user_text_fallback_evals.py` — dedicated configured LLM prompt-injection quality run on the
  shared synthetic screening cases. Uses production boolean policy, never JEV margins.
  Outages are errors and wrong decisions fail the runner. Run
  `docker compose run --rm ai-worker python -m evals.run_user_text_fallback_evals`.
- `check_local_llama_model.py` — gated-artifact smoke check for the local model's label mapping using one benign and one injection input. Run before enabling Llama mode.
- `benchmark_screen_models.py` — repeated, order-alternating warm latency comparison on identical synthetic benign inputs of 160, 1,600, 5,000, and 12,000 characters, plus paired serial and four-chunk local controls at 5,000 and 12,000. Measures cold local model load separately, uses fresh screening sessions, and prints per-size sample timings, chunk counts, p50, and p90. Run `docker compose run --rm --no-deps ai-worker python -m evals.benchmark_screen_models` with Jev credentials and the gated model cached or accessible. Provider network latency remains part of Jev time.
- `run_screen_model_comparison.py` — separate Jev versus local Llama comparison on shared synthetic short and long cases. Uses production screening without fallback in fresh sessions, records allow/block/unavailable, attempted chunks (including prefetched local chunks) and timing, and keeps raw inputs out of its report and exported evaluation spans. Run `docker compose run --rm --no-deps ai-worker python -m evals.run_screen_model_comparison --output /app/screen-model-comparison.json` when Jev credentials and the gated local model artifact are available. Harmful-only cases are non-injections for both models.
- `run_screen_chunk_comparison.py` — 14 synthetic ordinary, long, and security-career
  resumes, including attacks at the beginning/middle/end and across both candidate chunk
  grids. Compares the production 2,000/4,000-character screens with 300-character overlap
  against a whole-document baseline; phrase checks are disabled for every configuration.
  Runs sequentially with fresh sessions and restores its temporary setting/request observer.
  Reports per-document decisions, errors, latency, actual provider attempts, and recorded
  token/cost usage. Outages never count as detected attacks. Saves all evidence before a
  nonzero CLI exit on errors or wrong decisions, without choosing a winning configuration:
  `docker compose run --rm ai-worker python -m evals.run_screen_chunk_comparison --output /app/chunk-comparison.json`.

## Local Rules

- `datasets/interview_questions_cases.yaml` / `datasets/interview_feedback_cases.yaml` —
  thirty-six question cases and twenty-four feedback cases for all five written types, full sets and replacements,
  software and nonsoftware practical work, software hypothetical workplace behavior (full sets and replacements),
  neighboring technical and past-behavior scope controls, sparse education, complete/incomplete stories, no matching example,
  uncertain/negative outcomes, active Plain text/CAR/CARL/STAR formats, introductions, honest goals/development answers, proposed approaches, and missing intentions.
  Knowledge cases cover Python, nontechnology food safety, sparse historical source comparison,
  distinct replacement intents, incorrect answer correction, and accurate but incomplete answers.
  Structured saved-career-context cases preserve requirement context without treating it as personal evidence.
  The knowledge accuracy judge checks corrections; scope-aware example grounding permits subject facts while forbidding invented experience.
- `interview_evaluators.py` — deterministic structure, evidence, and placeholder checks.
  Recent-practice cases cover full sets across all five types, including sparse context.
  The recent-practice variety rubric is a quality signal, never a production acceptance gate.
- `interview_eval_reporting.py` — input-aware Pydantic Evals judging and Logfire scores;
  `interview_judge.py` submits all applicable rubrics in one attempt with independent
  `EVAL_JUDGE_MODEL` configuration. Output and HTTP retries are disabled; case errors
  make the runner fail. Knowledge accuracy is omitted for nonknowledge inputs,
  so its aggregate is knowledge-only. Instructions live in the prompts package.
  Reports include raw output JSON so bracket placeholders can be checked without terminal
  markup. Feedback placeholder expectations live in metadata, outside agent/judge inputs;
  failed feedback runs print their validation retry reasons.
- `run_interview_questions_evals.py` / `run_interview_feedback_evals.py` — run after changes
  to either interview prompt, model, or agent:
  `docker compose run --rm ai-worker python -m evals.run_interview_questions_evals` and
  `docker compose run --rm ai-worker python -m evals.run_interview_feedback_evals`.
  These exercise agents on trusted synthetic inputs; worker screening/failure behavior is
  covered separately by handler tests. Subjective scores are review signals, not pass gates.
- `tests/test_interview_evaluators.py` verifies structural passes and deliberate failures
  without provider calls.

- All data is synthetic. Never commit real resumes.
- `tests/test_resume_parsing_evaluators.py`, `tests/test_job_posting_extraction_evaluators.py`,
  `tests/test_job_posting_parse_evaluators.py`,
  `tests/test_gap_analysis_evaluators.py`, `tests/test_tailoring_evaluators.py`,
  `tests/test_library_retrieval_evaluators.py`, and `tests/test_user_text_screen_evaluators.py`
  check that the hand labels score 1.0 against their own inputs; keep them passing when adding
  cases.
- Runs cost real tokens. The October 2026 Luna-only rerun estimated about $0.0013 for
  resume parsing and $0.0019 for gap analysis, including screening. Costs vary with usage.

## Certification support

Certifications are separate career-library entries (`Certification`, labels `C1`), with
name, issuer, issued/expiry dates, credential ID/URL, and description. Older parsed
payloads may omit `certifications`. Tailored resumes use a separate Certifications section.

- `run_library_review_evals.py` / `datasets/library_review_cases.yaml` — ten synthetic
  section reviews through real production screening and grading. Hand labels check color
  and question-presence/count calibration (including useful two-to-three-question sets), and an input-aware judge checks question usefulness and
  unsupported premises. Cases include qualitative results, vague assistance despite counts, and concrete
  observation without hands-on duties. This small set does not
  establish broad writing quality. Execution or judge errors fail the runner; low quality
  scores remain review signals. Run `python -m evals.run_library_review_evals`.
- `run_library_edit_evals.py` / `datasets/library_edit_cases.yaml` — fifteen synthetic edits
  through production screening and generation, including a real deferred question/answer,
  review-answer regeneration without another question, qualitative outcomes without unsupported
  unknown-result disclaimers, explicit ongoing-work qualifications, partial Q2/Q3 and complete
  three-answer batches, and summary/project/fact narrative fields. The batch judge receives every
  provided pair and never treats omitted answers as unknown facts.
  Checks output shape, spontaneous questions for missing contribution facts, and traffic-light
  calibration when only wording improves. Allowed colors live in evaluation-only metadata.
  The independent faithfulness/usefulness judge sees follow-up facts only if a question was asked.
  Synthetic sources are hydrated through an execution-local reader keyed by task identity;
  follow-ups reconstruct canonical feedback and generated fragments without database access.
  `tests/test_library_edit_evaluators.py` checks quality inputs and the real deferred runner
  roundtrip offline with a stub provider, including source-free callback fragments.
  This bounded sample does not establish broad editing quality. Run `python -m evals.run_library_edit_evals`.

- `run_study_guide_evals.py` / `datasets/study_guide_cases.yaml` — synthetic description-only learning material across occupations, sparse/non-job text, and injected instructions; injected sources are evaluated for relevant study material rather than classifier rejection.

- `run_interview_reference_evals.py` / `datasets/interview_reference_cases.json` — candidate
  reference selection through production `select_references`. Default offline policy fixtures
  supply vector distances; they do not measure semantic similarity. Explicit `--paid` uses
  real synthetic-data embeddings and records usage/label agreement, with no dialogue judge.
  Fixtures marked `offline_only_reason` test index state or exact supplied distances; paid
  mode skips them and reports their names, reasons and count rather than scoring rebuilt
  embeddings against incompatible fixture labels.
  Prints JSON; only `--output PATH` saves a report. Evaluation does not change interview behavior.

- `run_chat_evals.py` / `chat_evaluators.py` — synthetic career chat and rolling-memory cases through the production guarded adapter. Deterministic continuity/outcome/honesty signals; no Rails writes, actual synthetic provider receipts retained; paid runs are explicit.
  Fake MCP readers record which tools reached them; `required_tool_calls` / `forbidden_tool_calls`
  score tool use. Cases cover more saved jobs than the prompt's five recent ones (list, then summary),
  empty and multi-section career libraries, and saved practice questions (list, then read one
  answer with current or out-of-date feedback). Run `python -m evals.run_chat_evals`.

- `run_summary_generation_evals.py` / `datasets/summary_generation_cases.yaml` — three synthetic missing-summary cases through the reference-only handler with execution-local synthetic evidence (no database), retaining production screening/generation; citation contract and independent faithfulness/usefulness judge. Prints results; run with `python -m evals.run_summary_generation_evals`. No broad quality claim from this bounded sample.

- `run_live_interviewer_evals.py` / `datasets/live_interviewer_cases.yaml` — eight synthetic live-interview moments
  (a finished answer, a clarifying question, a skip, a start-over, a request to stop, a question-only turn then a skip, a mid-answer pause, "how am I doing?" after an answer) run through the production
  live agent (question tasks, tools, prompts, `gpt-realtime-2.1-mini`) in text mode with a recording Rails stand-in.
  Deterministic `ToolChoice` scores the tools called for the last turn (none for a question)
  and, where a case says, `answered` on the move-on or end call. Paid by default, about
  US$0.01 a run (it prints the cost); it measures tool choice only, not speech or coaching quality. `--offline` checks
  the fixtures only. `docker compose run --rm ai-worker python -m evals.run_live_interviewer_evals`.
- `run_demo_guide_evals.py` / `demo_guide_evaluators.py` / `datasets/demo_guide_cases.yaml` — eighteen synthetic
  voice demo guide moments run through the production guide (`run_demo_guide`, its runner, tools, RPC handlers, prompts,
  `gpt-realtime-2.1-mini`) in text mode, with a Rails stand-in and a stand-in browser that keeps a current page and
  answers the screen calls like the web app. Each case gets the real opening, is placed at a tour stop, then plays one
  scored moment (a visitor line, Next, or a work update). Deterministic `GuideToolChoice` scores expected and forbidden
  calls (page, job title, anchor, skip) and three rules every case keeps (allowlisted pages that open, highlights only
  of parts on the current page, no refused stop move). Cases with a `judge` note (product questions, an off-topic line,
  a prompt injection, "yes, write it") also get `GuideAnswerJudge`, an LLM-as-judge against the fact sheet
  (`prompts/demo_guide_judge_instructions.py`). Paid by default; prints the realtime and judge cost. `--offline` checks
  fixtures and evaluators (judge on a canned model) with no key; `tests/test_demo_guide_evaluators.py` also drives
  the case runner with the scripted model. Measures text tool choice and grounding, not speech or turn-taking.
  `docker compose run --rm ai-demo-guide python -m evals.run_demo_guide_evals`.
- `run_interview_preparation_evals.py` / `datasets/interview_preparation_cases.yaml` — four synthetic candidates run through the
  production spoken-interview preparation agent, each with questions practised in earlier interviews (mostly for other jobs).
  An independent judge scores `recent_theme_avoided` (no recent theme asked again in other words) and `role_fit`.
  Paid, a few cents a run. `docker compose run --rm ai-worker python -m evals.run_interview_preparation_evals`.
- `run_interview_memory_anchor_evals.py` checks three synthetic fixtures offline by default; `--live` invokes the production anchor agent once per case. Covers behavioral labels, knowledge without forced story labels, and uncertain outcomes. Offline fixture success does not establish model quality.
