"""Fork a GitHub repository using MCP."""

from typing import Optional, Dict, Any
from mcp_registry.client import call_mcp_tool


def fork_repository(
    owner: str,
    repo: str,
    organization: Optional[str] = None,
) -> Dict[str, Any]:
    """Fork an existing repository via MCP.

    Args:
        owner: Original repository owner
        repo: Original repository name
        organization: Organization to fork to (optional)

    Returns:
        Dict with success status and fork details
    """
    return call_mcp_tool(
        tool_name="github__fork_repository",
        arguments={
            "owner": owner,
            "repo": repo,
            "organization": organization,
        },
    )
