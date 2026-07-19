/// <reference types="node" />

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { readFileSync } from 'node:fs'
import { describe, expect, it, vi } from 'vitest'

import App from '@/App'
import type { StreamConsultation } from '@/features/consultation/consultation.service'
import { ConsultationPage } from './ConsultationPage'

const patientStyles = readFileSync('src/index.css', 'utf8')

describe('ConsultationPage', () => {
  it('应用入口直接展示无需登录的患者问诊单页', () => {
    window.history.pushState({}, '', '/')
    render(<App />)

    expect(
      screen.getByRole('heading', { name: '工大医疗智能问诊', level: 1 }),
    ).toBeInTheDocument()
    expect(screen.queryByText('Agent管理')).not.toBeInTheDocument()
  })

  it('展示患者端品牌、能力说明、免责声明和问诊输入', () => {
    render(<ConsultationPage />)

    expect(
      screen.getByRole('heading', { name: '工大医疗智能问诊', level: 1 }),
    ).toBeInTheDocument()
    expect(screen.getByText(/帮助你整理症状和就医问题/)).toBeInTheDocument()
    expect(
      screen.getByText(/仅用于医疗决策支持，不替代医生诊断/),
    ).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('立即拨打 120')
    expect(screen.getByRole('textbox', { name: '描述你的症状' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '发送消息' })).toBeDisabled()
  })

  it('医疗安全和请求错误正文不小于 16px', () => {
    for (const selector of [
      '.medical-disclaimer',
      '.emergency-notice p',
      '.request-feedback',
      '.composer__hint',
    ]) {
      const escapedSelector = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
      expect(patientStyles).toMatch(
        new RegExp(`${escapedSelector}\\s*\\{[^}]*font-size:\\s*16px`, 's'),
      )
    }
  })

  it('发送用户消息并把流式 token 追加到助手消息', async () => {
    const user = userEvent.setup()
    const streamer = vi.fn<StreamConsultation>(async (request, handlers) => {
      handlers.onToken('建议先补充')
      handlers.onToken('症状持续时间。')
      handlers.onDone(request.session_id)
    })

    render(
      <ConsultationPage
        stream={streamer}
        healthCheck={async () => ({ status: 'ok' })}
        userId="anonymous-test"
        sessionId="session-test"
      />,
    )

    const textbox = screen.getByRole('textbox', { name: '描述你的症状' })
    await user.type(textbox, '头痛两天')
    await user.click(screen.getByRole('button', { name: '发送消息' }))

    expect(streamer).toHaveBeenCalledWith(
      {
        user_id: 'anonymous-test',
        session_id: 'session-test',
        message: '头痛两天',
      },
      expect.any(Object),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
    expect(await screen.findByText('头痛两天')).toBeInTheDocument()
    expect(
      await screen.findByText('建议先补充症状持续时间。'),
    ).toBeInTheDocument()
  })

  it('消息自动滚动不强制平滑动画', async () => {
    const user = userEvent.setup()
    const originalScrollIntoView = Element.prototype.scrollIntoView
    const scrollIntoView = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoView
    const streamer = vi.fn<StreamConsultation>(async (request, handlers) => {
      handlers.onToken('回答内容')
      handlers.onDone(request.session_id)
    })

    try {
      render(
        <ConsultationPage
          stream={streamer}
          healthCheck={async () => ({ status: 'ok' })}
          userId="anonymous-test"
          sessionId="session-test"
        />,
      )

      await user.type(
        screen.getByRole('textbox', { name: '描述你的症状' }),
        '需要问诊',
      )
      await user.click(screen.getByRole('button', { name: '发送消息' }))

      await waitFor(() => {
        expect(scrollIntoView).toHaveBeenLastCalledWith({
          block: 'end',
          behavior: 'auto',
        })
      })
    } finally {
      Element.prototype.scrollIntoView = originalScrollIntoView
    }
  })

  it('同一批次内重复提交时只发送一个请求', async () => {
    const pendingRequests: Array<() => void> = []
    const streamer = vi.fn<StreamConsultation>(
      () =>
        new Promise<void>((resolve) => {
          pendingRequests.push(resolve)
        }),
    )

    render(
      <ConsultationPage
        stream={streamer}
        healthCheck={async () => ({ status: 'ok' })}
        userId="anonymous-test"
        sessionId="session-test"
      />,
    )

    const textbox = screen.getByRole('textbox', { name: '描述你的症状' })
    fireEvent.change(textbox, { target: { value: '胸闷不适' } })
    const form = textbox.closest('form')
    expect(form).not.toBeNull()

    let requestCountWhilePending = 0
    await act(async () => {
      form?.dispatchEvent(
        new SubmitEvent('submit', { bubbles: true, cancelable: true }),
      )
      form?.dispatchEvent(
        new SubmitEvent('submit', { bubbles: true, cancelable: true }),
      )
      await Promise.resolve()
      requestCountWhilePending = streamer.mock.calls.length
      pendingRequests.forEach((resolve) => resolve())
      await Promise.resolve()
    })

    expect(requestCountWhilePending).toBe(1)
  })

  it('发送中允许停止接收并触发 AbortController', async () => {
    const user = userEvent.setup()
    let receivedSignal: AbortSignal | undefined
    const streamer = vi.fn<StreamConsultation>(
      (_request, handlers, options) =>
        new Promise<void>((resolve) => {
          receivedSignal = options?.signal
          options?.signal?.addEventListener('abort', () => {
            handlers.onError({
              code: 'REQUEST_ABORTED',
              message: '已停止本次回答。',
              retryable: false,
            })
            resolve()
          })
        }),
    )

    render(
      <ConsultationPage
        stream={streamer}
        healthCheck={async () => ({ status: 'ok' })}
        userId="anonymous-test"
        sessionId="session-test"
      />,
    )

    await user.type(
      screen.getByRole('textbox', { name: '描述你的症状' }),
      '持续咳嗽',
    )
    await user.click(screen.getByRole('button', { name: '发送消息' }))
    await user.click(await screen.findByRole('button', { name: '停止回答' }))

    expect(receivedSignal?.aborted).toBe(true)
    expect(await screen.findByText('已停止本次回答。')).toBeInTheDocument()
  })

  it('使用 Enter 发送，Shift+Enter 保留换行', async () => {
    const streamer = vi.fn<StreamConsultation>(async (request, handlers) => {
      handlers.onDone(request.session_id)
    })
    render(
      <ConsultationPage
        stream={streamer}
        healthCheck={async () => ({ status: 'ok' })}
        userId="anonymous-test"
        sessionId="session-test"
      />,
    )

    const textbox = screen.getByRole('textbox', { name: '描述你的症状' })
    fireEvent.change(textbox, { target: { value: '第一行' } })
    fireEvent.keyDown(textbox, { key: 'Enter', shiftKey: true })
    expect(textbox).toHaveValue('第一行')

    fireEvent.keyDown(textbox, { key: 'Enter' })
    expect(streamer).toHaveBeenCalledTimes(1)
  })
})
