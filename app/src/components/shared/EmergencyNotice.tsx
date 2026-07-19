import { PhoneCall, TriangleAlert } from 'lucide-react'

export function EmergencyNotice() {
  return (
    <section className="emergency-notice" role="alert" aria-labelledby="emergency-title">
      <div className="emergency-notice__icon" aria-hidden="true">
        <TriangleAlert />
      </div>
      <div className="emergency-notice__content">
        <h2 id="emergency-title">出现急症表现时，请优先线下急救</h2>
        <p>
          胸痛、呼吸困难、意识不清或大量出血时，立即拨打 120
          或前往急诊，不要等待在线回复。
        </p>
      </div>
      <a className="emergency-notice__call" href="tel:120">
        <PhoneCall aria-hidden="true" />
        拨打 120
      </a>
    </section>
  )
}
