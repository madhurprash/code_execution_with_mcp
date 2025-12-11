"""Get contents of a file from a GitHub repository using MCP."""

from typing import Dict, Any
from mcp_registry.client import call_mcp_tool


def get_file_contents(
    owner: str,
    repo: str,
    path: str,
    branch: str = "main",
) -> Dict[str, Any]:
    """Get contents of a file from repository via MCP.

    Args:
        owner: Repository owner
        repo: Repository name
        path: File path in repository
        branch: Branch name (default: main)

    Returns:
        Dict with success status and file content
    """
    return call_mcp_tool(
        tool_name="github__get_file_contents",
        arguments={
            "owner": owner,
            "repo": repo,
            "path": path,
            "branch": branch,
        },
    )
