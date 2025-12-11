"""Create a new GitHub repository using MCP."""

from typing import Dict, Any
from mcp_registry.client import call_mcp_tool


def create_repository(
    name: str,
    description: str = "",
    private: bool = False,
    auto_init: bool = True,
) -> Dict[str, Any]:
    """Create a new GitHub repository via MCP.

    Args:
        name: Repository name
        description: Repository description
        private: Whether repository is private
        auto_init: Initialize with README

    Returns:
        Dict with success status and repository details
    """
    return call_mcp_tool(
        tool_name="github__create_repository",
        arguments={
            "name": name,
            "description": description,
            "private": private,
            "auto_init": auto_init,
        },
    )
