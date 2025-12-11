"""Create or update a single file in a GitHub repository using MCP."""

from typing import Optional, Dict, Any
from mcp_registry.client import call_mcp_tool


def create_or_update_file(
    owner: str,
    repo: str,
    path: str,
    content: str,
    message: str,
    branch: str = "main",
    sha: Optional[str] = None,
) -> Dict[str, Any]:
    """Create or update a single file in a repository via MCP.

    Args:
        owner: Repository owner
        repo: Repository name
        path: File path in repository
        content: File content
        message: Commit message
        branch: Branch name (default: main)
        sha: SHA of file being replaced (for updates)

    Returns:
        Dict with success status and file details
    """
    return call_mcp_tool(
        tool_name="github__create_or_update_file",
        arguments={
            "owner": owner,
            "repo": repo,
            "path": path,
            "content": content,
            "message": message,
            "branch": branch,
            "sha": sha,
        },
    )
