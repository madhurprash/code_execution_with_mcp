"""Search for GitHub users using MCP."""

from typing import Dict, Any
from mcp_registry.client import call_mcp_tool


def search_users(
    query: str,
    limit: int = 30,
) -> Dict[str, Any]:
    """Search for GitHub users via MCP.

    Args:
        query: User search query
        limit: Maximum results

    Returns:
        Dict with success status and users list
    """
    return call_mcp_tool(
        tool_name="github__search_users",
        arguments={
            "query": query,
            "limit": limit,
        },
    )
