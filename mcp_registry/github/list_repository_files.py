"""List files in a GitHub repository directory using MCP."""

from typing import Dict, Any
from mcp_registry.client import call_mcp_tool


def list_repository_files(
    owner: str,
    repo: str,
    path: str = "",
    branch: str = "main",
) -> Dict[str, Any]:
    """List files in a repository directory via MCP.

    Args:
        owner: Repository owner
        repo: Repository name
        path: Directory path (default: root)
        branch: Branch name (default: main)

    Returns:
        Dict with success status and files list
    """
    return call_mcp_tool(
        tool_name="github__list_repository_files",
        arguments={
            "owner": owner,
            "repo": repo,
            "path": path,
            "branch": branch,
        },
    )
