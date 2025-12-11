"""List Slack channels using MCP."""

from typing import Optional, Dict, Any
from mcp_registry.client import call_mcp_tool


def list_channels(
    limit: int = 100,
    cursor: Optional[str] = None,
) -> Dict[str, Any]:
    """List public or pre-defined channels via MCP.

    Args:
        limit: Maximum number of channels (default: 100, max: 200)
        cursor: Pagination cursor

    Returns:
        Dict with success status and channels list
    """
    return call_mcp_tool(
        tool_name="slack__list_channels",
        arguments={
            "limit": limit,
            "cursor": cursor,
        },
    )
