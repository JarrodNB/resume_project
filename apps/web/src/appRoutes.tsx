/**
 * Description: Route table for the web app (shared by the browser router and tests).
 * Index:
 *   - unknown URLs: NotFoundPage inside AppLayout when signed in (signed-out visitors are sent to sign in by RequireAuth)
 *   - appRoutes: public auth and legal pages (`/privacy`, `/terms`, `/account-deleted`), the `/demo/:code` demo link, then signed-in pages inside AppLayout grouped as Chat, Jobs, Library, and Practice
 *     (one saved job is a workspace with Fit, Resume, Study, Interview, and Posting tabs),
 *     plus redirects that keep old bookmarks (`/job-board`, `/import`, `/interview-prep`, `/interviews`) working
 */
import { Navigate, type RouteObject } from 'react-router'
import { AppLayout } from '@/components/AppLayout'
import { NotFoundPage } from '@/components/NotFoundPage'
import { RedirectToPath } from '@/components/RedirectToPath'
import { RequireAuth, RequireSignedOut } from '@/features/auth/RequireAuth'
import { SignInPage } from '@/features/auth/SignInPage'
import { SignUpPage } from '@/features/auth/SignUpPage'
import { VerifyEmailPage } from '@/features/auth/VerifyEmailPage'
import { ForgotPasswordPage } from '@/features/auth/ForgotPasswordPage'
import { PasswordUpdatePage, PasswordUpdatedPage } from '@/features/auth/PasswordUpdatePage'
import { AccountDeletedPage } from '@/features/account/AccountDeletedPage'
import { BillingPage } from '@/features/billing/BillingPage'
import { DemoAccountGate } from '@/features/demo/DemoAccountGate'
import { DemoStartPage } from '@/features/demo/DemoStartPage'
import { PrivacyPolicyPage } from '@/features/legal/PrivacyPolicyPage'
import { TermsPage } from '@/features/legal/TermsPage'
import { ChatPage } from '@/features/chat/ChatPage'
import { HomePage } from '@/features/home/HomePage'
import { CareerLibraryPage } from '@/features/career-library/CareerLibraryPage'
import { AddJobFromTextPage } from '@/features/jobs/AddJobFromTextPage'
import { AddJobFromUrlPage } from '@/features/jobs/AddJobFromUrlPage'
import { JobFitTab, JobPostingTab, JobStudyTab } from '@/features/jobs/JobWorkspaceTabs'
import { JobWorkspaceLayout } from '@/features/jobs/JobWorkspaceLayout'
import { JobPasteTaskPage } from '@/features/jobs/JobPasteTaskPage'
import { JobScrapeTaskPage } from '@/features/jobs/JobScrapeTaskPage'
import { JobBoardPage } from '@/features/job-board/JobBoardPage'
import { JobsPage } from '@/features/jobs/JobsPage'
import { ResumeImportTaskPage } from '@/features/resume-import/ResumeImportTaskPage'
import { ResumePage } from '@/features/resumes/ResumePage'
import { ResumesPage } from '@/features/resumes/ResumesPage'
import { InterviewPrepPage } from '@/features/interview-prep/InterviewPrepPage'
import { InterviewPage } from '@/features/interviews/InterviewPage'
import { JobInterviewTab } from '@/features/interviews/JobInterviewTab'
import { JobResumeTab, WriteJobResumePage } from '@/features/resume-tailoring/JobResumeTab'

export const appRoutes: RouteObject[] = [
  { path: '/verify-email', element: <VerifyEmailPage /> },
  { path: '/forgot-password', element: <ForgotPasswordPage /> },
  { path: '/reset-password', element: <PasswordUpdatePage /> },
  { path: '/password-updated', element: <PasswordUpdatedPage /> },
  { path: '/account-deleted', element: <AccountDeletedPage /> },
  { path: '/privacy', element: <PrivacyPolicyPage /> },
  { path: '/terms', element: <TermsPage /> },
  { path: '/demo/:code', element: <DemoStartPage /> },
  {
    element: <RequireSignedOut />,
    children: [
      { path: '/sign-in', element: <SignInPage /> },
      { path: '/sign-up', element: <SignUpPage /> },
    ],
  },
  {
    element: <RequireAuth />,
    children: [
      {
        element: <AppLayout />,
        children: [
          { path: '/account/security', element: <DemoAccountGate title="Account security"><PasswordUpdatePage change /></DemoAccountGate> },
          { path: '/account/billing', element: <DemoAccountGate title="Plan & billing"><BillingPage /></DemoAccountGate> },
          { index: true, element: <HomePage /> },
          { path: '/chat/:id?', element: <ChatPage /> },
          { path: '/library', element: <CareerLibraryPage /> },
          { path: '/library/import', element: <RedirectToPath to="/library" /> },
          { path: '/library/import/:aiTaskId', element: <ResumeImportTaskPage /> },
          { path: '/jobs', element: <JobsPage /> },
          { path: '/jobs/find', element: <JobBoardPage /> },
          { path: '/jobs/new', element: <AddJobFromUrlPage /> },
          { path: '/jobs/new/:aiTaskId', element: <JobScrapeTaskPage /> },
          { path: '/jobs/paste', element: <AddJobFromTextPage /> },
          { path: '/jobs/paste/:aiTaskId', element: <JobPasteTaskPage /> },
          {
            path: '/jobs/:id',
            element: <JobWorkspaceLayout />,
            children: [
              { index: true, element: <JobFitTab /> },
              { path: 'resume', element: <JobResumeTab /> },
              { path: 'resume/write', element: <WriteJobResumePage /> },
              { path: 'study', element: <JobStudyTab /> },
              { path: 'interview', element: <JobInterviewTab /> },
              { path: 'posting', element: <JobPostingTab /> },
            ],
          },
          { path: '/jobs/:id/tailor', element: <RedirectToPath to="/jobs/:id/resume" /> },
          { path: '/practice', element: <Navigate to="/practice/questions" replace /> },
          { path: '/practice/questions', element: <InterviewPrepPage /> },
          { path: '/practice/questions/:id/:questionId?', element: <Navigate to="/practice/questions" replace /> },
          { path: '/practice/interviews/:id?', element: <InterviewPage /> },
          { path: '/resumes', element: <ResumesPage /> },
          { path: '/resumes/:id', element: <ResumePage /> },
          { path: '/job-board', element: <RedirectToPath to="/jobs/find" /> },
          { path: '/import/:aiTaskId?', element: <RedirectToPath to="/library/import/:aiTaskId?" /> },
          { path: '/interview-prep/:id?', element: <Navigate to="/practice/questions" replace /> },
          { path: '/interviews/:id?', element: <RedirectToPath to="/practice/interviews/:id?" /> },
          { path: '*', element: <NotFoundPage /> },
        ],
      },
    ],
  },
]
