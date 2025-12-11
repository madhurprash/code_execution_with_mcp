import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Constants
DEFAULT_MODEL_ID: str = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
MCP_REGISTRY_PATH: str = "mcp_registry"
DEFAULT_REGION: str = os.getenv("AWS_REGION", "us-east-1")

# Agent system prompt fpath
CODE_EXEC_SYSTEM_PROMPT_FPATH: str = "system_prompts/code_exec_prompt.txt"

# MCP Dependencies to install in sandbox
MCP_DEPENDENCIES: list[str] = [
    "fastmcp",  # MCP Protocol client
    "slack-sdk",
    "PyGithub",
    "pydantic",
]

# Code Interpreter Configuration
CODE_INTERPRETER_ID: str = os.getenv(
    "CODE_INTERPRETER_ID", ""
)  # Will be created if not providedc
CODE_INTERPRETER_NAME: str = "mcp_code"
CODE_INTERPRETER_DESCRIPTION: str = (
    "Code Interpreter for MCP tool discovery and execution"
)
# Execution role ARN - required for creating new interpreters
CODE_INTERPRETER_ROLE_ARN: str = os.getenv("CODE_INTERPRETER_ROLE_ARN", "")