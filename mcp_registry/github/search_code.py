"""Search for code in GitHub repositories using MCP."""

from typing import Dict, Any
from mcp_registry.client import call_mcp_tool


def search_code(
    query: str,
    limit: int = 30,
) -> Dict[str, Any]:
    """Search for code in repositories via MCP.

    Args:
        query: Code search query
        limit: Maximum results

    Returns:
        Dict with success status and code results list
    """
    return call_mcp_tool(
        tool_name="github__search_code",
        arguments={
            "query": query,
            "limit": limit,
        },
    )
