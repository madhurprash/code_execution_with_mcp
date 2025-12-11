"""Push multiple files to a GitHub repository in a single commit using MCP."""

from typing import List, Dict, Any
from mcp_registry.client import call_mcp_tool


def push_files(
    owner: str,
    repo: str,
    branch: str,
    files: List[Dict[str, str]],
    message: str,
) -> Dict[str, Any]:
    """Push multiple files in a single commit via MCP.

    Args:
        owner: Repository owner
        repo: Repository name
        branch: Branch name
        files: List of dicts with 'path' and 'content' keys
        message: Commit message

    Returns:
        Dict with success status and commit details
    """
    return call_mcp_tool(
        tool_name="github__push_files",
        arguments={
            "owner": owner,
            "repo": repo,
            "branch": branch,
            "files": files,
            "message": message,
        },
    )
