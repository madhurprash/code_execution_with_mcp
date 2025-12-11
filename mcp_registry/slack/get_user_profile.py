"""Get detailed user profile from Slack using MCP."""

from typing import Dict, Any
from mcp_registry.client import call_mcp_tool


def get_user_profile(
    user_id: str,
) -> Dict[str, Any]:
    """Get detailed profile for a specific user via MCP.

    Args:
        user_id: User ID

    Returns:
        Dict with success status and user profile details
    """
    return call_mcp_tool(
        tool_name="slack__get_user_profile",
        arguments={
            "user_id": user_id,
        },
    )
