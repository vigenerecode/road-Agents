import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const styles = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf8')

describe('Demo 样式可访问性门禁', () => {
  it('使用 100dvh、16px 正文和至少 44px 的主要点击区', () => {
    expect(styles).toMatch(/\.demo-shell\s*\{[^}]*min-height:\s*100dvh/s)
    expect(styles).toMatch(/\.demo-page\s*\{[^}]*font-size:\s*16px/s)
    expect(styles).toMatch(/\.demo-action[^}]*min-height:\s*44px/s)
    expect(styles).toMatch(/\.demo-sidebar nav a[^}]*min-height:\s*44px/s)
    expect(styles).toMatch(/\.demo-summary-grid a,[^}]*min-height:\s*44px/s)
    expect(styles).toMatch(/\.demo-eyebrow\s*\{[^}]*font-size:\s*16px/s)
    expect(styles).toMatch(/\.demo-sidebar__notice\s*\{[^}]*font-size:\s*16px/s)
  })

  it('提供移动抽屉、表格降级和 reduced-motion', () => {
    expect(styles).toMatch(/\.demo-table-scroll\s*\{[^}]*overflow-x:\s*auto/s)
    expect(styles).toMatch(/@media\s*\(max-width:\s*760px\)[\s\S]*\.demo-sidebar/s)
    expect(styles).toMatch(/@media\s*\(prefers-reduced-motion:\s*reduce\)/)
  })
})
