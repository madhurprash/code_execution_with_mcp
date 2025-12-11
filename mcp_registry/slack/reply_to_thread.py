"""Reply to a Slack message thread using MCP."""

from typing import Dict, Any
from mcp_registry.client import call_mcp_tool


def reply_to_thread(
    channel_id: str,
    thread_ts: str,
    text: str,
) -> Dict[str, Any]:
    """Reply to a specific message thread via MCP.

    Args:
        channel_id: Channel ID
        thread_ts: Thread timestamp (parent message timestamp)
        text: Reply text

    Returns:
        Dict with success status and reply details
    """
    return call_mcp_tool(
        tool_name="slack__reply_to_thread",
        arguments={
            "channel_id": channel_id,
            "thread_ts": thread_ts,
            "text": text,
        },
    )
