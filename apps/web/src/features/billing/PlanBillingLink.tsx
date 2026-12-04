/** Links to the Plan & billing page wherever the app says AI work is blocked because the free trial ended.
 * `MutationErrorAlert` is for mutation payloads (`errorCode: PLAN_ENDED`); `PlanEndedFailureLink` is for
 * chat and interview failures (failure code `plan_ended`). Neither looks at message text.
 * Demo accounts can't see billing, so they get a short plain note about the demo's AI limit instead.
 */
import { use, type ComponentProps } from 'react'
import { Link } from 'react-router'
import { ErrorAlert } from '@/components/ErrorAlert'
import { AuthContext } from '@/features/auth/authContext'
import { isDemoUser } from '@/features/demo/demoAccount'
import { PLAN_ENDED_ERROR_CODE, PLAN_ENDED_FAILURE_CODE } from '@/lib/planEnded'

export function PlanBillingLink() {
  // Read the context directly: some error views render outside AuthProvider (and in isolated tests).
  if (isDemoUser(use(AuthContext)?.user)) return <span>This demo has reached its AI limit for now.</span>
  return <Link to="/account/billing" className="rounded-sm font-medium underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring">Plan &amp; billing</Link>
}

/** The Plan & billing link when a mutation payload's `errorCode` is PLAN_ENDED; nothing otherwise. */
export function PlanEndedErrorLink({ errorCode }: { errorCode: string | null | undefined }) {
  return errorCode === PLAN_ENDED_ERROR_CODE ? <PlanBillingLink /> : null
}

type MutationErrorAlertProps = Omit<ComponentProps<typeof ErrorAlert>, 'messages' | 'action'> & {
  errors: string[]
  /** The mutation payload's `errorCode`. */
  errorCode?: string | null
}

/** ErrorAlert for a mutation's `errors`, with the Plan & billing link when `errorCode` is PLAN_ENDED. */
export function MutationErrorAlert({ errors, errorCode, ...alertProps }: MutationErrorAlertProps) {
  return <ErrorAlert {...alertProps} messages={errors} action={<PlanEndedErrorLink errorCode={errorCode} />} />
}

/** The action for an ErrorAlert about a failed chat reply or interview step: the billing link when the failure code is `plan_ended`. */
export function PlanEndedFailureLink({ failureCode }: { failureCode: string | null | undefined }) {
  return failureCode === PLAN_ENDED_FAILURE_CODE ? <PlanBillingLink /> : null
}
