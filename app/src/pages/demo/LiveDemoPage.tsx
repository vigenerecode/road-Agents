import { Link } from 'react-router-dom'

export function LiveDemoPage() {
  return (
    <div className="demo-page">
      <header className="demo-page-header">
        <p className="demo-eyebrow">安全能力门禁</p>
        <h1>Live Demo 安全门禁</h1>
        <p className="demo-status-label">未开放（not_exposed）</p>
      </header>
      <section aria-labelledby="live-gate-heading">
        <h2 id="live-gate-heading">当前为什么不开放</h2>
        <p><strong>开发身份不等于认证。</strong>当前聊天接口信任客户端传入的身份字段，可能关联患者上下文、长期记忆或问诊状态。</p>
        <p>API Trace 与 Agent Trace 尚未安全关联，因此不能把一次浏览器请求和内部执行记录强行对应。</p>
        <p><strong>不要输入真实患者信息。</strong>当前页面不会收集或发送医疗文本。</p>
        <p>此页面不会要求 user_id、patient_id 或医疗文本，不会发送聊天请求，也不会把数据写入浏览器存储。</p>
      </section>
      <section aria-labelledby="requirements-heading">
        <h2 id="requirements-heading">开放前置条件</h2>
        <ul><li>由服务端生成不可枚举的演示会话</li><li>与患者库、长期记忆和问诊落库隔离</li><li>提供稳定、安全的 Trace 关联编号</li></ul>
      </section>
      <Link className="demo-action" to="/">返回患者问诊</Link>
    </div>
  )
}
