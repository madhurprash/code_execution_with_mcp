"""Create a new branch in a GitHub repository using MCP."""

from typing import Dict, Any
from mcp_registry.client import call_mcp_tool


def create_branch(
    owner: str,
    repo: str,
    branch: str,
    from_branch: str = "main",
) -> Dict[str, Any]:
    """Create a new branch in a repository via MCP.

    Args:
        owner: Repository owner
        repo: Repository name
        branch: New branch name
        from_branch: Source branch (default: main)

    Returns:
        Dict with success status and branch details
    """
    return call_mcp_tool(
        tool_name="github__create_branch",
        arguments={
            "owner": owner,
            "repo": repo,
            "branch": branch,
            "from_branch": from_branch,
        },
    )
