"""Knowledge Agent 的固定安全降级文案。

这些文案不包含模型生成的医疗判断，仅用于证据不足或安全门禁失败时终止。
"""

INSUFFICIENT_EVIDENCE_MESSAGE = (
    "当前工具未能提供足够证据，暂时无法给出可靠的医疗结论。"
)
MAX_STEPS_SAFETY_MESSAGE = (
    "已达到安全处理步数上限，当前无法给出可靠的医疗结论。"
)
