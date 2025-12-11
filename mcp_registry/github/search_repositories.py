"""Search for GitHub repositories using MCP."""

from typing import Dict, Any
from mcp_registry.client import call_mcp_tool


def search_repositories(
    query: str,
    limit: int = 30,
) -> Dict[str, Any]:
    """Search for repositories via MCP.

    Args:
        query: Search query (supports GitHub search syntax)
        limit: Maximum results

    Returns:
        Dict with success status and repositories list
    """
    return call_mcp_tool(
        tool_name="github__search_repositories",
        arguments={
            "query": query,
            "limit": limit,
        },
    )
