import { HeartPulse } from 'lucide-react'

export function BrandMark() {
  return (
    <div className="brand-mark">
      <span className="brand-mark__icon" aria-hidden="true">
        <HeartPulse />
      </span>
      <div>
        <p className="brand-mark__eyebrow">工大医疗</p>
        <h1>工大医疗智能问诊</h1>
      </div>
    </div>
  )
}
