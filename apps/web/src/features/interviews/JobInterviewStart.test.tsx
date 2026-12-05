/** Starting an interview for a saved job keeps the round choices, even when the start is rejected,
 * and a running guided tour hears about a refused start. */
import { fireEvent, screen } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import type { MockLink } from '@apollo/client/testing'
import type { InterviewSetupInput } from '@/graphql/generated/graphql'
import { JOB_QUERY } from '@/features/jobs/jobsOperations'
import { renderPage } from '@/test/renderPage'
import { PLAN_ENDED_MESSAGE } from '@/lib/planEnded'
import { InterviewSetup } from './InterviewSetup'
import { JobWorkspaceLayout } from '@/features/jobs/JobWorkspaceLayout'
import { JobInterviewTab } from './JobInterviewTab'
import { START_INTERVIEW } from './interviewOperations'
import { createGuideWorkHub, GuideWorkContext, type GuideWorkHub } from '@/features/demo-guide/guideWork'

vi.mock('@/features/auth/useAuth', () => ({ useAuth: () => ({ user: { id: 'owner' } }) }))
const job = { id: 'selected-job', title: 'Laboratory technician', company: 'Sample Labs', description: null,
  requirements: [], responsibilities: [], niceToHaves: [] }
const defaultSetup: InterviewSetupInput = { questionCount: 8, questionFormat: 'mixed', difficulty: 'realistic', interviewer: 'daniel', focusAreas: [] }
function startMock(setup = defaultSetup, result = vi.fn()): MockLink.MockedResponse {
  return { request: { query: START_INTERVIEW, variables: { careerFocus: null, setup, conversationMode: 'TURN_BASED', jobId: job.id } }, result }
}
function started() {
  return { data: { startInterview: { __typename: 'StartInterviewPayload', errors: [], errorCode: null, interview: {
    __typename: 'InterviewSession', id: 'new-session', status: 'preparing', interviewType: 'basic', conversationMode: 'TURN_BASED', executionMode: 'real', speechPlaybackMode: 'browser',
    preparedRole: {}, revision: 0, answerCap: 3, currentQuestionPosition: 0, expiresAt: '2026-11-01T00:00:00Z',
    jobContext: { ...job, __typename: 'InterviewJobContext' }, setup: { ...defaultSetup, __typename: 'InterviewSetup' }, questions: [], messages: [], operations: [],
  } } } }
}

function mount(mocks: MockLink.MockedResponse[], guide?: GuideWorkHub) {
  const setup = <InterviewSetup job={job} notice={null} />
  return renderPage({ path: '/jobs/:jobId/interview', url: '/jobs/selected-job/interview',
    element: guide ? <GuideWorkContext value={guide}>{setup}</GuideWorkContext> : setup, mocks,
    extraRoutes: [{ path: '/practice/interviews/:id', element: <p>Saved interview</p> }],
  })
}
beforeEach(() => { localStorage.clear(); vi.clearAllMocks() })

it('starts the chosen round for the selected job without checking for other interviews', async () => {
  const setup = { questionCount: 5, questionFormat: 'technical', difficulty: 'stretch', interviewer: 'maya', focusAreas: ['leadership'] }
  const prepare = vi.fn(started)
  mount([startMock(setup, prepare)])
  fireEvent.click(screen.getByRole('radio', { name: /Technical \/ Role/ }))
  fireEvent.click(screen.getByRole('radio', { name: /Stretch/ }))
  fireEvent.click(screen.getByRole('radio', { name: /Maya/ }))
  fireEvent.click(screen.getByRole('radio', { name: /Short/ }))
  fireEvent.click(screen.getByRole('button', { name: /Focus areas/ }))
  fireEvent.click(await screen.findByRole('checkbox', { name: 'Leadership' }))
  expect(screen.getByRole('button', { name: 'Remove Leadership' })).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Continue to settings' }))
  fireEvent.click(screen.getByRole('button', { name: 'Start interview' }))
  expect(await screen.findByText('Saved interview')).toBeVisible()
  expect(prepare).toHaveBeenCalledTimes(1)
})

it('shows the error and allows another try when the selected job is deleted after setup has loaded', async () => {
  const reject = vi.fn(() => ({ data: { startInterview: { __typename: 'StartInterviewPayload', interview: null, errors: ['Record not found'], errorCode: null } } }))
  renderPage({ path: '/jobs/:id', url: '/jobs/selected-job/interview', element: <JobWorkspaceLayout />,
    children: [{ path: 'interview', element: <JobInterviewTab /> }],
    mocks: [
      { request: { query: JOB_QUERY, variables: { id: job.id } }, result: { data: { job: { ...job, __typename: 'Job',
        stage: 'UNAPPLIED', location: null, url: null, notes: null, appliedAt: null, gapResponses: [], dismissedRequirements: [], latestGapAnalysis: null, resume: null } } } },
      startMock(defaultSetup, reject),
    ],
  })
  fireEvent.click(await screen.findByRole('button', { name: 'Continue to settings' }))
  fireEvent.click(screen.getByRole('button', { name: 'Start interview' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Record not found')
  expect(reject).toHaveBeenCalledTimes(1)
  expect(screen.getByRole('button', { name: 'Start interview' })).toBeEnabled()
})

it('links to Plan & billing when starting is refused because the trial ended', async () => {
  const refuse = vi.fn(() => ({ data: { startInterview: { __typename: 'StartInterviewPayload', interview: null, errors: ['Trial over.'], errorCode: 'PLAN_ENDED' } } }))
  mount([startMock(defaultSetup, refuse)])
  fireEvent.click(screen.getByRole('button', { name: 'Continue to settings' }))
  fireEvent.click(screen.getByRole('button', { name: 'Start interview' }))
  expect(await screen.findByRole('alert')).toHaveTextContent(PLAN_ENDED_MESSAGE)
  expect(screen.getByRole('link', { name: 'Plan & billing' })).toHaveAttribute('href', '/account/billing')
})

it('marks the next setup button for the guide and tells a running guided tour when the start is refused', async () => {
  const guide = createGuideWorkHub()
  const heard: string[] = []
  guide.connect((work, status) => { heard.push(`${work} ${status}`); return true })
  const refuse = vi.fn(() => ({ data: { startInterview: { __typename: 'StartInterviewPayload', interview: null, errors: ['The demo has reached its AI limit.'], errorCode: null } } }))
  mount([startMock(defaultSetup, refuse)], guide)
  const next = screen.getByRole('button', { name: 'Continue to settings' })
  expect(next).toHaveAttribute('data-tour', 'interview-start')
  fireEvent.click(next)
  const start = screen.getByRole('button', { name: 'Start interview' })
  expect(start).toHaveAttribute('data-tour', 'interview-start')
  fireEvent.click(start)
  expect(await screen.findByText('The demo has reached its AI limit.')).toBeVisible()
  expect(heard).toEqual(['interview refused'])
  expect(guide.onScreen()).toEqual([{ work: 'interview', status: 'refused' }])
})
