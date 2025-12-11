"""List issues in a GitHub repository using MCP."""

from typing import Optional, List, Dict, Any
from mcp_registry.client import call_mcp_tool


def list_issues(
    owner: str,
    repo: str,
    state: str = "open",
    labels: Optional[List[str]] = None,
    limit: int = 30,
) -> Dict[str, Any]:
    """List issues in a repository via MCP.

    Args:
        owner: Repository owner
        repo: Repository name
        state: Issue state (open, closed, all)
        labels: Filter by labels
        limit: Maximum results

    Returns:
        Dict with success status and issues list
    """
    return call_mcp_tool(
        tool_name="github__list_issues",
        arguments={
            "owner": owner,
            "repo": repo,
            "state": state,
            "labels": labels or [],
            "limit": limit,
        },
    )
