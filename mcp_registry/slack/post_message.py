"""Post a message to a Slack channel using MCP."""

from typing import Dict, Any
from mcp_registry.client import call_mcp_tool


def post_message(
    channel_id: str,
    text: str,
) -> Dict[str, Any]:
    """Post a message to a Slack channel via MCP.

    Args:
        channel_id: Channel ID
        text: Message text

    Returns:
        Dict with success status and message details
    """
    return call_mcp_tool(
        tool_name="slack__post_message",
        arguments={
            "channel_id": channel_id,
            "text": text,
        },
    )
