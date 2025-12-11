"""Add an emoji reaction to a Slack message using MCP."""

from typing import Dict, Any
from mcp_registry.client import call_mcp_tool


def add_reaction(
    channel_id: str,
    timestamp: str,
    reaction: str,
) -> Dict[str, Any]:
    """Add emoji reaction to a message via MCP.

    Args:
        channel_id: Channel ID
        timestamp: Message timestamp
        reaction: Emoji name (without colons)

    Returns:
        Dict with success status
    """
    return call_mcp_tool(
        tool_name="slack__add_reaction",
        arguments={
            "channel_id": channel_id,
            "timestamp": timestamp,
            "reaction": reaction,
        },
    )
