"""Create a new issue in a GitHub repository using MCP."""

from typing import Optional, List, Dict, Any
from mcp_registry.client import call_mcp_tool


def create_issue(
    owner: str,
    repo: str,
    title: str,
    body: str = "",
    assignees: Optional[List[str]] = None,
    labels: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Create a new issue in a repository via MCP.

    Args:
        owner: Repository owner
        repo: Repository name
        title: Issue title
        body: Issue body/description
        assignees: List of assignee usernames
        labels: List of label names

    Returns:
        Dict with success status and issue details
    """
    return call_mcp_tool(
        tool_name="github__create_issue",
        arguments={
            "owner": owner,
            "repo": repo,
            "title": title,
            "body": body,
            "assignees": assignees or [],
            "labels": labels or [],
        },
    )
