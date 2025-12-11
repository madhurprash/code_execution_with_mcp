"""Create a pull request in a GitHub repository using MCP."""

from typing import Dict, Any
from mcp_registry.client import call_mcp_tool


def create_pull_request(
    owner: str,
    repo: str,
    title: str,
    head: str,
    base: str,
    body: str = "",
    draft: bool = False,
) -> Dict[str, Any]:
    """Create a new pull request via MCP.

    Args:
        owner: Repository owner
        repo: Repository name
        title: PR title
        head: Head branch name
        base: Base branch name
        body: PR body/description
        draft: Create as draft PR

    Returns:
        Dict with success status and PR details
    """
    return call_mcp_tool(
        tool_name="github__create_pull_request",
        arguments={
            "owner": owner,
            "repo": repo,
            "title": title,
            "head": head,
            "base": base,
            "body": body,
            "draft": draft,
        },
    )
