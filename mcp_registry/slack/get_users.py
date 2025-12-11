"""Get workspace users from Slack using MCP."""

from typing import Optional, Dict, Any
from mcp_registry.client import call_mcp_tool


def get_users(
    cursor: Optional[str] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    """Get workspace users' basic profiles via MCP.

    Args:
        cursor: Pagination cursor
        limit: Maximum number of users (default: 100, max: 200)

    Returns:
        Dict with success status and users list
    """
    return call_mcp_tool(
        tool_name="slack__get_users",
        arguments={
            "cursor": cursor,
            "limit": limit,
        },
    )
