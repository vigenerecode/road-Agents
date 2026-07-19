import { Link } from 'react-router-dom'

export function DemoUnavailablePage() {
  return (
    <main>
      <h1>演示控制台未开放</h1>
      <p>当前环境未启用只读开发诊断能力。</p>
      <Link to="/">返回患者问诊</Link>
    </main>
  )
}
