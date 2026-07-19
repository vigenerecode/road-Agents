import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { EmergencyNotice } from './EmergencyNotice'

afterEach(cleanup)

describe('EmergencyNotice', () => {
  it('无需登录即可展示急症行动提示和 120 拨号入口', () => {
    render(<EmergencyNotice />)

    expect(screen.getByRole('alert')).toHaveTextContent(
      '立即拨打 120 或前往急诊，不要等待在线回复',
    )
    expect(screen.getByRole('link', { name: '拨打 120' })).toHaveAttribute(
      'href',
      'tel:120',
    )
  })
})
