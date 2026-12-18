/** GraphQL for the demo voice guide. `joinDemoGuide` asks Rails for a LiveKit room (demo accounts
 * only; refused with `DEMO_GUIDE_LIMIT` when the guide allowance is low) and `endDemoGuide` closes
 * it again (safe to repeat). Rails makes no LiveKit call; see docs/architecture/demo-guide.md. */
import { graphql } from '@/graphql/generated'

export const JOIN_DEMO_GUIDE = graphql(`
  mutation JoinDemoGuide {
    joinDemoGuide(input: {}) { livekitUrl token connectionId errors errorCode }
  }
`)

export const END_DEMO_GUIDE = graphql(`
  mutation EndDemoGuide($connectionId: ID!) {
    endDemoGuide(input: {connectionId: $connectionId}) { errors errorCode }
  }
`)
