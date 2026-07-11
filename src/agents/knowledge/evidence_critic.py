"""兼容导入层；唯一 Gate 权威位于 ``critic_policy``。"""

from src.agents.knowledge.critic_policy import review_critic_request

review_evidence = review_critic_request

__all__ = ["review_evidence"]
