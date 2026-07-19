import { Send, Square } from 'lucide-react'
import {
  type FormEvent,
  type KeyboardEvent,
  useEffect,
  useRef,
  useState,
} from 'react'

import { BrandMark } from '@/components/shared/BrandMark'
import { EmergencyNotice } from '@/components/shared/EmergencyNotice'
import {
  checkHealth,
  streamConsultation,
  type HealthCheck,
  type StreamConsultation,
} from '@/features/consultation/consultation.service'
import { createSessionId, getAnonymousUserId } from '@/lib/ids'

type MessageRole = 'user' | 'assistant'

interface ChatMessage {
  id: string
  role: MessageRole
  content: string
}

type RequestState = 'idle' | 'connecting' | 'streaming' | 'completed' | 'stopped' | 'failed'

interface ConsultationPageProps {
  stream?: StreamConsultation
  healthCheck?: HealthCheck
  userId?: string
  sessionId?: string
}

export function ConsultationPage({
  stream = streamConsultation,
  healthCheck = checkHealth,
  userId: providedUserId,
  sessionId: providedSessionId,
}: ConsultationPageProps) {
  const [input, setInput] = useState('')
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [requestState, setRequestState] = useState<RequestState>('idle')
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [health, setHealth] = useState<'checking' | 'ok' | 'unavailable'>('checking')
  const [userId] = useState(() => providedUserId ?? getAnonymousUserId())
  const [sessionId] = useState(() => providedSessionId ?? createSessionId())
  const controllerRef = useRef<AbortController | null>(null)
  const messageEndRef = useRef<HTMLDivElement | null>(null)

  const isBusy = requestState === 'connecting' || requestState === 'streaming'

  useEffect(() => {
    let active = true
    void healthCheck().then((result) => {
      if (active) setHealth(result.status)
    })
    return () => {
      active = false
    }
  }, [healthCheck])

  useEffect(() => {
    if (messages.length > 0) {
      messageEndRef.current?.scrollIntoView?.({ block: 'end', behavior: 'auto' })
    }
  }, [messages])

  useEffect(
    () => () => {
      controllerRef.current?.abort()
    },
    [],
  )

  async function sendMessage() {
    const content = input.trim()
    if (!content || isBusy || controllerRef.current) return

    const controller = new AbortController()
    const userMessage: ChatMessage = {
      id: `user-${crypto.randomUUID()}`,
      role: 'user',
      content,
    }
    const assistantMessageId = `assistant-${crypto.randomUUID()}`
    const assistantMessage: ChatMessage = {
      id: assistantMessageId,
      role: 'assistant',
      content: '',
    }

    controllerRef.current = controller
    setInput('')
    setErrorMessage(null)
    setRequestState('connecting')
    setMessages((current) => [...current, userMessage, assistantMessage])

    await stream(
      {
        user_id: userId,
        session_id: sessionId,
        message: content,
      },
      {
        onToken(token) {
          setRequestState('streaming')
          setMessages((current) =>
            current.map((message) =>
              message.id === assistantMessageId
                ? { ...message, content: `${message.content}${token}` }
                : message,
            ),
          )
        },
        onDone() {
          setRequestState('completed')
        },
        onError(error) {
          setRequestState(error.code === 'REQUEST_ABORTED' ? 'stopped' : 'failed')
          setErrorMessage(error.message)
        },
      },
      { signal: controller.signal },
    )

    if (controllerRef.current === controller) controllerRef.current = null
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void sendMessage()
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (
      event.key === 'Enter' &&
      !event.shiftKey &&
      !event.nativeEvent.isComposing
    ) {
      event.preventDefault()
      void sendMessage()
    }
  }

  function stopAnswer() {
    setRequestState('stopped')
    setErrorMessage('已停止本次回答。')
    controllerRef.current?.abort()
  }

  return (
    <main className="consultation-page">
      <div className="consultation-shell">
        <header className="consultation-header">
          <BrandMark />
          <div className={`service-status service-status--${health}`} role="status">
            <span aria-hidden="true" />
            {health === 'checking' && '正在检查问诊服务'}
            {health === 'ok' && '问诊服务已连接'}
            {health === 'unavailable' && '问诊服务暂时不可用'}
          </div>
          <p className="consultation-intro">
            帮助你整理症状和就医问题，通过多轮交流形成更清晰的就医描述。
          </p>
          <p className="medical-disclaimer">
            本系统仅用于医疗决策支持，不替代医生诊断，也不提供在线确诊。
          </p>
        </header>

        <EmergencyNotice />

        <section className="consultation-workspace" aria-label="智能问诊对话">
          <div
            className="message-list"
            aria-live="polite"
            aria-relevant="additions text"
          >
            {messages.length === 0 ? (
              <div className="empty-conversation">
                <h2>从你最困扰的症状开始</h2>
                <p>可以描述症状、持续时间、严重程度，以及已经采取过的处理。</p>
              </div>
            ) : (
              messages.map((message) => (
                <article
                  key={message.id}
                  className={`message message--${message.role}`}
                  aria-label={message.role === 'user' ? '你的消息' : '助手回答'}
                >
                  <p>
                    {message.content ||
                      (isBusy && message.role === 'assistant'
                        ? '正在整理你的问题…'
                        : '本次未收到有效回答。')}
                  </p>
                </article>
              ))
            )}
            <div ref={messageEndRef} />
          </div>

          {errorMessage && (
            <div className="request-feedback" role="status">
              {errorMessage}
            </div>
          )}

          <form className="composer" onSubmit={handleSubmit}>
            <label htmlFor="consultation-message">描述你的症状</label>
            <div className="composer__controls">
              <textarea
                id="consultation-message"
                value={input}
                onChange={(event) => setInput(event.target.value)}
                onKeyDown={handleKeyDown}
                placeholder="例如：从昨晚开始头痛，伴有轻微恶心……"
                rows={3}
                disabled={isBusy}
              />
              {isBusy ? (
                <button
                  className="composer__stop"
                  type="button"
                  onClick={stopAnswer}
                  aria-label="停止回答"
                >
                  <Square aria-hidden="true" />
                  <span>停止</span>
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={!input.trim()}
                  aria-label="发送消息"
                >
                  <Send aria-hidden="true" />
                  <span>发送</span>
                </button>
              )}
            </div>
            <p className="composer__hint">
              Enter 发送，Shift + Enter 换行。请勿填写姓名、证件号或联系电话。
            </p>
          </form>
        </section>
      </div>
    </main>
  )
}
