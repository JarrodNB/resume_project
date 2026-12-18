/**
 * Shows a chat's messages in a scrolling area with the message box pinned below it.
 * Temporary reply text is marked as live until it is saved. Which design option draws it
 * (rows, a line of stops, or bubbles) is decided by CSS from the page's layout setting.
 * Assistant replies are drawn as Markdown; the user's own words stay plain text.
 * Before the first words arrive, a small moving line of stops fills the wait.
 * In the message box, Enter sends and Shift+Enter starts a new line.
 * During a demo tour, a message sent here is reported to the voice guide (answering, answered,
 * failed, or refused when it couldn't be sent), so the guide can talk about the reply; replies to
 * earlier messages are never reported. The newest reply carries the guide's `chat-reply` anchor.
 */
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { SendHorizontal } from 'lucide-react'
import { ChatMarkdown } from './ChatMarkdown'
import { ChatReplyFeedback } from './ChatReplyFeedback'
import { ChatReplyWaiting } from './ChatReplyWaiting'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { ErrorAlert } from '@/components/ErrorAlert'
import { MutationErrorAlert, PlanEndedFailureLink } from '@/features/billing/PlanBillingLink'
import { chatFailureMessage, useChatTurn } from './useChatTurn'
import { useGuideWorkReport, useGuideWorkStatus } from '@/features/demo-guide/useGuideWork'

type SavedMessage = { id: string; role: string; content: string; thumbsDown: boolean; thumbsUp: boolean }

export function ChatTurn({ conversationId, maxCharacters, onAccepted, messages = [], earlier }: { conversationId: string; maxCharacters: number; onAccepted: () => void | Promise<void>; messages?: SavedMessage[]; earlier?: ReactNode }) {
  const [refreshedOperation, setRefreshedOperation] = useState<string | null>(null)
  const [refreshError, setRefreshError] = useState(false)
  function refreshHistory(id: string) {
    setRefreshError(false)
    Promise.resolve().then(onAccepted).then(() => setRefreshedOperation(id)).catch(() => setRefreshError(true))
  }
  const turn = useChatTurn(conversationId, (id) => {
    refreshHistory(id)
  })
  const [draft, setDraft] = useState('')
  const length = Array.from(draft).length
  const oversized = length > maxCharacters
  const failed = turn.operation?.status === 'failed'
  const handingOff = turn.operation?.status === 'accepted' && !!turn.provisional && refreshedOperation !== turn.operation.id
  const pendingMessage = turn.pending || failed || handingOff ? turn.operation?.message : null
  const inputLocked = turn.busy || turn.pending
  const canSend = !!draft.trim() && !oversized && !inputLocked && !turn.error && !turn.checking

  // Only the reply to a message sent from this page is the guide's news.
  const [sentId, setSentId] = useState<string | null>(null)
  const reportToGuide = useGuideWorkReport()
  const ours = !!turn.operation && turn.operation.id === sentId
  const replyShown = ours && turn.operation?.status === 'accepted' && refreshedOperation === turn.operation.id
  useGuideWorkStatus('chat', !ours ? null : failed ? 'failed' : replyShown ? 'answered' : 'answering')

  const input = useRef<HTMLTextAreaElement>(null)
  const refocusWhenUnlocked = useRef(false)
  async function send(event: React.SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!canSend) return
    refocusWhenUnlocked.current = document.activeElement === input.current
    const sent = await turn.send(draft)
    if (sent) {
      setDraft('')
      setSentId(sent)
    } else reportToGuide('chat', 'refused')
  }

  // Locking the box drops its focus. Hand it back so the next message can be typed right away,
  // unless the reader has since moved on to something else on the page.
  useEffect(() => {
    if (inputLocked || !refocusWhenUnlocked.current) return
    refocusWhenUnlocked.current = false
    if (document.activeElement === document.body) input.current?.focus()
  }, [inputLocked])

  function sendOnEnter(event: React.KeyboardEvent<HTMLTextAreaElement>) {
    // Enter also confirms a word in Japanese, Chinese and Korean keyboards. Safari flags that with keyCode 229.
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing || event.keyCode === 229) return
    event.preventDefault()
    event.currentTarget.form?.requestSubmit()
  }

  const scroller = useRef<HTMLDivElement>(null)
  const followLatest = useRef(true)
  // Keep the newest words in view, unless the reader scrolled up to look at something earlier.
  useEffect(() => {
    const element = scroller.current
    if (element && followLatest.current) element.scrollTop = element.scrollHeight
  }, [messages.length, turn.provisional, pendingMessage, turn.pending, failed])

  return <div className="chat-turn">
    <div ref={scroller} role="region" aria-label="Messages" tabIndex={0} className="chat-scroll"
      onScroll={(event) => {
        const element = event.currentTarget
        followLatest.current = element.scrollHeight - element.scrollTop - element.clientHeight < 96
      }}>
      {earlier}
      {messages.length === 0 && !pendingMessage && <p className="chat-empty">This chat is ready for your first message.</p>}
      <ol className="chat-messages">
        {messages.map((message, index) => <li key={message.id} className="chat-message" data-role={message.role === 'user' ? 'user' : 'assistant'}
          data-tour={message.role === 'assistant' && index === messages.length - 1 ? 'chat-reply' : undefined}>
          <p className="chat-speaker">{message.role === 'user' ? 'You' : 'Careerdrafter'}</p>
          {message.role === 'user' ? <p className="chat-text">{message.content}</p> : <ChatMarkdown content={message.content} />}
          {message.role === 'assistant' && <ChatReplyFeedback conversationId={conversationId} messageId={message.id} thumbsDown={message.thumbsDown} thumbsUp={message.thumbsUp} />}
        </li>)}
        {pendingMessage && <li className="chat-message" data-role="user">
          <p className="chat-speaker">You</p>
          <p className="chat-text">{pendingMessage}</p>
        </li>}
        {(turn.pending || handingOff) && <li className="chat-message is-live" data-role="assistant" aria-label="Reply in progress">
          <div className="chat-speaker-row">
            <p className="chat-speaker">Careerdrafter</p>
            {turn.pending && turn.provisional && <p role="status" className="chat-status">
              <span aria-hidden="true" className="chat-writing-dot" />
              Writing reply…
            </p>}
          </div>
          {turn.pending && !turn.provisional && <ChatReplyWaiting />}
          {turn.provisional && <ChatMarkdown content={turn.provisional}>{turn.pending && <span aria-hidden="true" className="chat-writing-cursor" />}</ChatMarkdown>}
        </li>}
      </ol>
      {refreshError && <div className="chat-alert">
        <ErrorAlert title="Couldn't load the saved reply" messages={['The reply was saved, but the conversation could not refresh.']} />
        <Button variant="outline" onClick={() => { if (turn.operation) refreshHistory(turn.operation.id) }}>Retry loading reply</Button>
      </div>}
      {failed && <div className="chat-alert">
        <ErrorAlert title="Reply not saved" messages={[chatFailureMessage(turn.operation?.failureCode ?? null)]} action={<PlanEndedFailureLink failureCode={turn.operation?.failureCode} />} />
        <Button variant="outline" disabled={turn.busy} onClick={() => void turn.retry()}>{turn.busy ? 'Retrying…' : 'Retry reply'}</Button>
      </div>}
      <MutationErrorAlert title="Couldn't send your message" errors={turn.errors} errorCode={turn.errorCode} />
      {(turn.error || turn.liveError) && <div className="chat-alert">
        <ErrorAlert title="Live status unavailable" messages={['Live updates are unavailable. Check the saved status to recover your latest reply.']} />
        <Button variant="outline" onClick={() => void turn.refetch().catch(() => undefined)}>Check saved status</Button>
      </div>}
    </div>
    <form onSubmit={(event) => void send(event)} className="chat-composer">
      <label htmlFor={`chat-message-${conversationId}`} className="sr-only">Your message</label>
      <Textarea ref={input} id={`chat-message-${conversationId}`} value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={sendOnEnter}
        disabled={inputLocked} data-tour="chat-message" aria-invalid={oversized} aria-describedby={`chat-message-keys-${conversationId} chat-message-help-${conversationId}`}
        enterKeyHint="send" placeholder="What would you like to work through?" className="chat-input" />
      <div className="chat-composer-foot">
        <p id={`chat-message-keys-${conversationId}`} className="chat-composer-keys"><kbd>Enter</kbd> to send, <kbd>Shift+Enter</kbd> for a new line</p>
        <p id={`chat-message-help-${conversationId}`} className="chat-composer-count" data-oversized={oversized || undefined}>
          {length.toLocaleString()} / {maxCharacters.toLocaleString()} characters{oversized ? ' — shorten your message before sending.' : ''}
        </p>
        <Button type="submit" data-tour="chat-send" disabled={!canSend}><SendHorizontal aria-hidden />{turn.busy ? 'Sending…' : 'Send message'}</Button>
      </div>
    </form>
  </div>
}
