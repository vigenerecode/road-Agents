import { useCallback, useEffect, useRef, useState } from 'react'
import { Menu, X } from 'lucide-react'
import { NavLink, Outlet } from 'react-router-dom'

const navigation = [
  { to: '/demo', label: '总览', end: true },
  { to: '/demo/health', label: '运行健康' },
  { to: '/demo/traces', label: 'Agent Trace' },
  { to: '/demo/benchmarks', label: 'Benchmark' },
  { to: '/demo/live', label: 'Live 门禁' },
] as const

export function DemoLayout() {
  const [menuOpen, setMenuOpen] = useState(false)
  const menuTriggerRef = useRef<HTMLButtonElement>(null)
  const menuCloseRef = useRef<HTMLButtonElement>(null)
  const sidebarRef = useRef<HTMLElement>(null)

  const closeMenu = useCallback(() => {
    setMenuOpen(false)
    menuTriggerRef.current?.focus()
  }, [])

  useEffect(() => {
    if (!menuOpen) return
    menuCloseRef.current?.focus()
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        closeMenu()
        return
      }
      if (event.key !== 'Tab') return
      const focusable = Array.from(
        sidebarRef.current?.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled])',
        ) ?? [],
      )
      if (focusable.length === 0) return
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [closeMenu, menuOpen])

  return (
    <div className="demo-shell">
      <a className="demo-skip-link" href="#demo-main">
        跳到主内容
      </a>

      <header className="demo-header">
        <div>
          <p className="demo-eyebrow">开发 / 面试演示，非患者服务</p>
          <p className="demo-product-title">工大医疗 Agent 工程演示台</p>
          <p>只读展示运行健康、脱敏 Trace、离线 Benchmark 与能力边界。</p>
        </div>
        <button
          ref={menuTriggerRef}
          className="demo-menu-trigger"
          type="button"
          aria-controls="demo-navigation"
          aria-expanded={menuOpen}
          aria-label="打开导航"
          onClick={() => setMenuOpen(true)}
        >
          <Menu aria-hidden="true" />
        </button>
      </header>

      <div className="demo-workspace">
        <aside
          ref={sidebarRef}
          id="demo-navigation"
          className={`demo-sidebar${menuOpen ? ' demo-sidebar--open' : ''}`}
          aria-label="演示台侧栏"
        >
          <div className="demo-sidebar__heading">
            <strong>工程运行诊断</strong>
            <button
              ref={menuCloseRef}
              type="button"
              aria-label="关闭导航"
              onClick={closeMenu}
            >
              <X aria-hidden="true" />
            </button>
          </div>
          <nav aria-label="演示台导航">
            {navigation.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={'end' in item ? item.end : false}
                onClick={() => {
                  if (menuOpen) closeMenu()
                }}
              >
                {item.label}
              </NavLink>
            ))}
          </nav>
          <p className="demo-sidebar__notice">
            Demo API 默认关闭，仅限可信本地环境使用。
          </p>
        </aside>

        {menuOpen ? (
          <button
            className="demo-sidebar-backdrop"
            type="button"
            aria-label="关闭导航遮罩"
            onClick={closeMenu}
          />
        ) : null}

        <main id="demo-main" className="demo-main" tabIndex={-1}>
          <Outlet />
        </main>
      </div>
    </div>
  )
}
