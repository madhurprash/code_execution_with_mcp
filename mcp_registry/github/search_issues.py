"""Search for issues across GitHub repositories using MCP."""

from typing import Dict, Any
from mcp_registry.client import call_mcp_tool


def search_issues(
    query: str,
    limit: int = 30,
) -> Dict[str, Any]:
    """Search for issues across repositories via MCP.

    Args:
        query: Issue search query
        limit: Maximum results

    Returns:
        Dict with success status and issues list
    """
    return call_mcp_tool(
        tool_name="github__search_issues",
        arguments={
            "query": query,
            "limit": limit,
        },
    )
