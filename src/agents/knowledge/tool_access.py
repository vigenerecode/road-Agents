"""Shared role policy for framework tools and the custom Tool Registry."""

OPERATION_ROLES = ("operator", "admin", "doctor")
PRESCRIPTION_ROLES = ("doctor", "pharmacist", "admin")

TOOL_ALLOWED_ROLES: dict[str, tuple[str, ...]] = {
    "search_knowledge_sql": OPERATION_ROLES,
    "nl2sql_query": OPERATION_ROLES,
    "review_prescription_tool": PRESCRIPTION_ROLES,
    "prescription_review": PRESCRIPTION_ROLES,
}


def tool_visible_to_role(tool_name: str, role: str) -> bool:
    allowed_roles = TOOL_ALLOWED_ROLES.get(tool_name)
    return allowed_roles is None or role in allowed_roles
