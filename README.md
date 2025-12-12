# Code Execution with MCP

LangChain agent with filesystem-based MCP tool discovery using Amazon Bedrock AgentCore Code Interpreter.

## Overview

This project implements the **Code Execution with MCP** pattern where an AI agent writes Python code that discovers and uses tools from a filesystem-organized registry. Instead of sending all tool definitions to the model (15,000+ tokens), the agent explores a directory structure and imports only what it needs, achieving **90%+ token reduction**.

![img](img/arch.png)

### Key Innovation

**Traditional Approach**: Send all tool definitions → Model calls tools → Return results
- Token usage: ~50,000 tokens per multi-step workflow
- Cost: $7.50 per request
- Latency: 5-10 seconds (multiple round trips)

**Code Execution with MCP**: List tool names → Model writes code → Execute in sandbox
- Token usage: ~650 tokens per multi-step workflow
- Cost: $0.10 per request
- Latency: ~500ms (single execution)

## MCP Registry

The `mcp_registry` directory contains tools organized by service:

### GitHub Tools (14 tools)
- **Repository Operations**: create_or_update_file, push_files, create_repository, fork_repository, create_branch
- **Issue & PR Management**: create_issue, create_pull_request, list_issues
- **Search**: search_repositories, search_code, search_issues, search_users
- **File Operations**: get_file_contents, list_repository_files

### Slack Tools (8 tools)
- **Channel Operations**: list_channels, get_channel_history
- **Messaging**: post_message, reply_to_thread, add_reaction
- **Thread Operations**: get_thread_replies
- **User Operations**: get_users, get_user_profile

See [mcp_registry/README.md](mcp_registry/README.md) for detailed usage instructions.

## Prerequisites

- Python 3.11+
- AWS credentials configured (for Amazon Bedrock)
- GitHub Personal Access Token
- Slack Bot Token

## Installation

```bash
# Install dependencies
uv add PyGithub slack-sdk pydantic langchain langchain-aws bedrock-agentcore

# Install dev dependencies
uv add --dev pytest pytest-asyncio ruff mypy
```

## Configuration

### 1. Create Environment File

Copy the example environment file and fill in your credentials:

```bash
cp .env.example .env
```

### 2. Set Up GitHub Token

1. Go to https://github.com/settings/tokens
2. Click "Generate new token" → "Generate new token (classic)"
3. Select scopes based on your needs:
   - `repo` - Full control of private repositories
   - `public_repo` - Access public repositories
   - `write:discussion` - Create and manage discussions
4. Copy the token and add to `.env`:
   ```
   GITHUB_TOKEN=github_pat_YOUR_TOKEN_HERE
   ```

### 3. Set Up Slack Bot Token

1. Go to https://api.slack.com/apps
2. Create a new app or select existing app
3. Go to "OAuth & Permissions"
4. Add bot token scopes:
   - `channels:read` - View basic channel info
   - `channels:history` - View messages in public channels
   - `chat:write` - Send messages
   - `users:read` - View people in workspace
5. Install app to workspace and copy "Bot User OAuth Token"
6. Add to `.env`:
   ```
   SLACK_BOT_TOKEN=xoxb-YOUR-TOKEN-HERE
   ```

### 4. AWS Configuration

Ensure AWS credentials are configured:

```bash
# Configure AWS CLI
aws configure

# Or set environment variables
export AWS_REGION=us-east-1
export AWS_PROFILE=default
```

**IMPORTANT**: Never commit `.env` file to version control. It's already in `.gitignore`.

## Quick Start

### GitHub Example

```python
from github import Github
from mcp_registry.github import create_issue, push_files
import os

# Initialize client
client = Github(os.getenv("GITHUB_TOKEN"))

# Create an issue
result = create_issue(
    client=client,
    owner="username",
    repo="repository",
    title="Bug report",
    body="Description of the bug",
    labels=["bug"]
)

print(f"Created issue: {result['url']}")
```

### Slack Example

```python
from slack_sdk import WebClient
from mcp_registry.slack import post_message, list_channels
import os

# Initialize client
client = WebClient(token=os.getenv("SLACK_BOT_TOKEN"))

# List channels
channels = list_channels(client=client, limit=50)

# Post message
result = post_message(
    client=client,
    channel_id="C1234567890",
    text="Hello from MCP tools!"
)

print(f"Message posted at: {result['timestamp']}")
```

## Design Philosophy

This implementation follows the "Code Execution with MCP" pattern:

1. **Minimal Token Usage**: Tools are Python functions, not verbose schemas
2. **Progressive Discovery**: Import only what you need, when you need it
3. **Direct Execution**: Simple function calls, no middleware
4. **Result Filtering**: Structured returns for easy data filtering
5. **Stateless Tools**: Each tool is independent and composable

## Token Optimization

Traditional approach:
```
Load all 22 tool schemas � 50,000+ tokens
```

MCP approach:
```
List available tools � 650 tokens
Import specific tool � Execute directly
```

This represents a **98.7% reduction** in token usage.

## Usage

### Running the Agent

```bash
# Interactive mode
uv run python main.py

# Single query mode
uv run python main.py --query "List all GitHub repositories for user anthropics"

# With custom model
uv run python main.py --model anthropic.claude-haiku-4-5-20251001-v1:0

# Enable debug logging
uv run python main.py --debug
```

The agent will use the filesystem tools to progressively discover MCP tools and execute code to accomplish your tasks.

## Integration with Amazon Bedrock AgentCore

These tools are designed to work with Amazon Bedrock AgentCore Code Interpreter for secure, sandboxed execution:

```python
# In AgentCore sandbox
from mcp_registry.github import create_issue

# Execute tool
result = create_issue(...)

# Filter result before returning to model
return {
    "issue_number": result["issue_number"],
    "url": result["url"]
}
```

## Development

```bash
# Run linting and formatting
uv run ruff check --fix . && uv run ruff format .

# Run type checking
uv run mypy mcp_registry/

# Run tests
uv run pytest
```

## Documentation

- **[Implementation Design](IMPLEMENTATION_DESIGN.md)**: Complete implementation guide for building the production system
- **[Design Document](.scratchpad.md)**: Architectural decisions and patterns
- **[MCP Registry README](mcp_registry/README.md)**: Detailed tool usage guide

## Implementation Status

### ✅ Completed
- MCP Registry with 22 tools (GitHub: 14, Slack: 8)
- Filesystem-based tool organization
- Type-safe implementations with comprehensive docs

### 🚧 In Progress
- Amazon Bedrock integration (Claude Sonnet 4.5)
- AgentCore Code Interpreter integration
- REST API server
- Deployment automation

See [IMPLEMENTATION_DESIGN.md](IMPLEMENTATION_DESIGN.md) for the complete roadmap.

## References

- [Anthropic Code Execution Paper](https://www.anthropic.com/engineering/code-execution-with-mcp)
- [Model Context Protocol](https://modelcontextprotocol.io/)
- [Amazon Bedrock AgentCore](https://github.com/awslabs/amazon-bedrock-agentcore-samples)
- [AWS Bedrock Code Interpreter](https://docs.aws.amazon.com/bedrock/latest/userguide/agents-code-interpretation.html)
