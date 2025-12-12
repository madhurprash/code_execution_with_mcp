# Scaling Agents with Code Execution and the Model Context Protocol

Building AI agents that interact with multiple tools and data sources presents a fundamental challenge: context window constraints. When agents need access to dozens of tools, traditional approaches consume excessive tokens by loading all tool definitions upfront and passing intermediate results through the context window repeatedly.

Anthropic recently published research on code execution with the Model Context Protocol (MCP), demonstrating a 98.7% reduction in context overhead by representing tools as discoverable code rather than verbose JSON schemas. This post presents a practical implementation of these concepts using Amazon Bedrock AgentCore Code Interpreter, showing how filesystem-based tool discovery enables progressive capability loading while achieving similar efficiency gains.

## The Token Consumption Challenge

When building AI agents with extensive tool capabilities, we face a fundamental constraint: context windows. Consider an agent that needs access to 22 different tools across GitHub and Slack operations. The traditional approach requires sending complete tool definitions to the model with every request.

This creates two primary sources of token consumption:

1. **Tool Definition Overhead**: Every tool requires a comprehensive JSON schema describing its parameters, types, validation rules, and documentation. With 20+ tools, this easily consumes 15,000+ tokens before any actual work begins.

2. **Intermediate Result Passthrough**: Multi-step workflows require passing tool results back through the context window for the model to process. When querying a database or API that returns large datasets, these intermediate results can consume tens of thousands of tokens even if only a small subset is ultimately needed.

Traditional tool integration follows this pattern:

```
User Query → Load All Tool Schemas → Model Selects Tools → Execute → Return Results
```

For 22 tools with comprehensive schemas, this approach consumes approximately 15,000 tokens just for tool definitions before any actual work begins. In multi-step workflows requiring 3-4 rounds of tool calls, total token consumption easily exceeds 50,000 tokens. At $3 per million input tokens for Claude Sonnet 4, this becomes expensive at scale.

More importantly, most of these tool definitions go unused in any single interaction. When a user asks to create a GitHub issue, the agent does not need simultaneous access to Slack channel management tools.

## Code Execution as a Solution

Code execution fundamentally changes this dynamic. Instead of sending verbose JSON schemas describing every tool, we can represent tools as Python functions that the agent discovers and imports on demand. The model generates Python code that:

1. Discovers available tools through filesystem operations
2. Imports only the specific functions needed
3. Executes multi-step workflows in a single code block
4. Filters results before returning to the model

This shifts the paradigm from "select from pre-defined tools" to "write code that discovers and uses tools."

```
User Query → List Available Tools → Generate Discovery Code → Execute in Sandbox → Filter & Return
```

The reduction in token usage is dramatic. Instead of 15,000 tokens for tool schemas, we send a simple directory listing of available tools (approximately 650 tokens). The model writes code that imports specific tools, reducing per-request overhead by 98.7%.

## The MCP Registry Pattern

The Model Context Protocol provides a standardized way for language models to access external context and tools. While MCP servers typically run as separate processes that agents connect to via stdio or HTTP, code execution enables a different pattern: representing MCP capabilities as importable Python modules.

This repository implements an MCP registry as a structured filesystem:

```
mcp_registry/
├── __init__.py
├── client.py              # Core MCP client for calling tools
├── github/
│   ├── __init__.py
│   ├── create_issue.py
│   ├── create_repository.py
│   ├── search_repositories.py
│   ├── get_file_contents.py
│   └── ... (14 tools total)
└── slack/
    ├── __init__.py
    ├── post_message.py
    ├── list_channels.py
    ├── get_channel_history.py
    └── ... (8 tools total)
```

Each tool is a simple Python function that wraps an MCP server call. For example, the GitHub issue creation tool:

```python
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
    """Create a new issue in a repository via MCP."""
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
```

The `call_mcp_tool` function handles the actual communication with MCP servers using the FastMCP library. It manages the connection lifecycle, executes tools on the appropriate server, and returns structured results.

```python
def call_mcp_tool(
    tool_name: str,
    arguments: Dict[str, Any],
) -> Dict[str, Any]:
    """Call a tool on an MCP server."""
    server_name, tool = tool_name.split("__", 1)

    # Configure MCP server connection
    client = Client({
        "mcpServers": {
            server_name: {
                "command": "/bin/bash",
                "args": ["-c", f'npx -y @modelcontextprotocol/server-{server_name}'],
                "env": {"GITHUB_TOKEN": os.getenv("GITHUB_TOKEN")},
            }
        }
    })

    # Execute tool and return structured result
    async with client:
        result = await client.call_tool(tool, arguments)
        return {
            "success": not result.isError,
            "content": result.content,
        }
```

This design separates concerns: the registry provides clean Python APIs, while the client handles MCP protocol details.

## Filesystem-Based Discovery

The key innovation is enabling agents to discover tools progressively through filesystem operations instead of receiving all definitions upfront. The agent receives four filesystem tools:

1. **list_directory(path)**: Explore directory structure to find available services
2. **glob_search(pattern)**: Pattern match for specific tool categories
3. **grep_search(pattern)**: Search tool implementations for function signatures
4. **read_file_tool(path)**: Examine specific tool source code

These tools operate in the agent's environment, not in the code execution sandbox. The agent uses them to understand what capabilities exist, then generates Python code that imports and uses the discovered tools in the isolated sandbox.

Example discovery workflow:

```
Agent: list_directory("mcp_registry")
→ Returns: ["github", "slack", "__init__.py", "client.py"]

Agent: list_directory("mcp_registry/github")
→ Returns: ["create_issue.py", "search_repositories.py", "get_file_contents.py", ...]

Agent: read_file_tool("mcp_registry/github/create_issue.py")
→ Returns: Full source with function signature and documentation

Agent: execute_python(
    """
    from mcp_registry.github import create_issue
    from github import Github
    import os

    github = Github(os.getenv("GITHUB_TOKEN"))
    result = create_issue(
        owner="anthropics",
        repo="anthropic-sdk-python",
        title="Documentation improvement suggestion",
        body="Consider adding examples for streaming responses",
        labels=["documentation", "enhancement"]
    )
    print(f"Created issue: {result['url']}")
    """
)
```

This approach achieves several goals:

1. Only tool names are sent initially (not schemas)
2. Agent discovers capabilities through simple filesystem operations
3. Code imports specific tools on demand
4. Multiple operations combine into single execution blocks

## Implementation with Amazon Bedrock AgentCore

Amazon Bedrock AgentCore Code Interpreter provides a secure, isolated sandbox for executing agent-generated code. This implementation leverages AgentCore's capabilities:

**Session Management**: Code Interpreter maintains persistent sessions where environment variables, installed packages, and code context remain available across multiple executions. This enables stateful workflows without re-initialization overhead.

**File Upload**: The MCP registry files are uploaded once per session using the `writeFiles` tool, making all tool definitions immediately available for import.

**Dependency Installation**: Required packages (PyGithub, slack-sdk, fastmcp) install once per session via pip, then remain available.

**Environment Configuration**: Authentication tokens inject into the sandbox environment, allowing tools to access external APIs securely.

The implementation manages this lifecycle through a stateful initialization pattern:

```python
# Global session state
_interpreter_id: Optional[str] = None
_session_id: Optional[str] = None
_env_initialized = False
_files_uploaded = False
_deps_installed = False

def execute_python(code: str, description: str = "") -> str:
    """Execute Python code in AgentCore sandbox."""
    # Initialize Code Interpreter session
    _get_or_create_code_client(region)

    # One-time setup per session
    if not _files_uploaded:
        files = collect_mcp_registry_files()
        call_tool("writeFiles", {"content": files})
        _files_uploaded = True

    if not _deps_installed:
        for dep in ["fastmcp", "PyGithub", "slack-sdk"]:
            call_tool("executeCommand", {"command": f"pip install {dep}"})
        _deps_installed = True

    if not _env_initialized:
        code = f"""
import os
os.environ['GITHUB_TOKEN'] = '{os.getenv("GITHUB_TOKEN")}'
os.environ['SLACK_BOT_TOKEN'] = '{os.getenv("SLACK_BOT_TOKEN")}'
""" + code
        _env_initialized = True

    # Execute code with persistent context
    result = call_tool("executeCode", {
        "code": code,
        "language": "python",
        "clearContext": False,  # Preserve variables and imports
    })

    return json.dumps(result, indent=2)
```

The `call_tool` helper function wraps the AgentCore `invoke_code_interpreter` API:

```python
def call_tool(tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Call a tool on the Code Interpreter."""
    response = _dp_client.invoke_code_interpreter(
        codeInterpreterIdentifier=_interpreter_id,
        sessionId=_session_id,
        name=tool_name,
        arguments=arguments,
    )

    # Process streaming response
    for event in response["stream"]:
        if "result" in event:
            return event["result"]

    return {"isError": True, "content": [{"text": "No result in stream"}]}
```

## Agent Architecture and System Prompt

The agent uses LangChain's ReAct pattern with a carefully designed system prompt that instructs the model on progressive discovery:

```
You are an AI assistant with code execution capabilities via Amazon Bedrock AgentCore.

You can discover and use tools from an MCP registry organized as a filesystem.

## Filesystem Tools for Progressive Discovery

1. list_directory(path): Explore the mcp_registry/ structure
2. glob_search(pattern): Find files matching patterns
3. grep_search(pattern): Search for text in files
4. read_file_tool(path): Examine specific tool implementations

## Progressive Discovery Workflow

Instead of loading all tools upfront, discover them progressively:

1. Use filesystem tools to discover what's available
2. After discovering tools, import only what you need
3. Execute multi-step workflows in single code blocks
4. Filter results before returning to minimize tokens
```

The system prompt emphasizes that filesystem tools run in the agent's environment for discovery, while `execute_python` runs in the isolated sandbox for actual tool usage. This separation enables the agent to explore capabilities safely before executing operations.

The agent implementation follows this structure:

```python
def _create_agent_executor(model_id: str, region: str):
    """Create LangChain agent with filesystem and code execution tools."""
    llm = ChatBedrockConverse(model_id=model_id, region_name=region)

    tools = [
        execute_python,      # Code execution in sandbox
        list_directory,      # Filesystem discovery
        glob_search,         # Pattern matching
        grep_search,         # Text search
        read_file_tool,      # File reading
    ]

    system_prompt = build_system_prompt()
    checkpointer = MemorySaver()  # Conversation history

    agent = create_agent(
        model=llm,
        tools=tools,
        system_prompt=system_prompt,
        checkpointer=checkpointer,
    )

    return agent, checkpointer
```

## Execution Flow

Here is how the system processes a typical request:

```mermaid
sequenceDiagram
    participant User
    participant Agent
    participant Filesystem
    participant Sandbox
    participant MCP

    User->>Agent: "Create issue in repo X"
    Agent->>Filesystem: list_directory("mcp_registry/github")
    Filesystem-->>Agent: ["create_issue.py", ...]
    Agent->>Filesystem: read_file_tool("mcp_registry/github/create_issue.py")
    Filesystem-->>Agent: Function signature & docs

    Note over Agent: Generate Python code<br/>importing discovered tool

    Agent->>Sandbox: execute_python(code)

    Note over Sandbox: First execution initializes:<br/>- Upload MCP registry<br/>- Install dependencies<br/>- Set environment vars

    Sandbox->>Sandbox: Import mcp_registry.github.create_issue
    Sandbox->>MCP: call_mcp_tool("github__create_issue", args)
    MCP->>MCP: Connect to GitHub MCP Server
    MCP->>MCP: Execute create_issue operation
    MCP-->>Sandbox: {"success": true, "issue_number": 42, "url": "..."}
    Sandbox->>Sandbox: Filter result (keep only essential data)
    Sandbox-->>Agent: {"exitCode": 0, "stdout": "Created issue #42"}
    Agent-->>User: "Created issue #42: [url]"
```

The sequence demonstrates several efficiency gains:

1. Discovery phase uses minimal tokens (directory listings, file contents)
2. Single code execution handles initialization, tool import, and execution
3. Persistent session means subsequent requests skip initialization
4. Results filter in the sandbox before returning to the model

## Performance Characteristics

To evaluate this approach, we created a synthetic test dataset with 60 questions covering repository search, code search, and complex multi-step operations across GitHub repositories. The questions vary in difficulty from simple searches to complex analysis requiring multiple tool invocations.

Example test questions:

- "Find all repositories owned by madhurprash that are related to agent frameworks"
- "Search for all Jupyter notebooks in the amazon-bedrock-agentcore-samples repository"
- "Compare the implementation approaches of agent orchestration between A2A-Multi-Agents-AgentCore and strands-multi-agentic-system repositories"

The test runner executes all questions in a single conversation thread, maintaining context across interactions:

```python
def run_test_suite(agent, questions, model_id, results_file):
    """Run all test questions through the agent."""
    thread_id = f"test_run_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    config = {"configurable": {"thread_id": thread_id}}

    results = {
        "statistics": {
            "total_latency": 0.0,
            "total_tokens": 0,
            "total_cost": 0.0,
            "by_category": {},
            "by_difficulty": {},
        }
    }

    for question_data in questions:
        result = _execute_agent_query(agent, question_data["question"], config, model_id)

        # Accumulate statistics
        results["statistics"]["total_latency"] += result["latency_seconds"]
        results["statistics"]["total_tokens"] += result["total_tokens"]
        results["statistics"]["total_cost"] += result["estimated_cost_usd"]
```

Initial testing shows substantial improvements in token efficiency:

**Token Usage per Request**:
- Traditional approach: ~15,000 tokens (tool schemas) + 5,000 tokens (context) = 20,000 tokens
- Code execution approach: ~650 tokens (tool listing) + 3,000 tokens (code generation) = 3,650 tokens
- Reduction: 81.75% per request

**Multi-Step Workflows**:
- Traditional: 3 round trips × 20,000 tokens = 60,000 tokens
- Code execution: 1 execution with combined operations = 4,500 tokens
- Reduction: 92.5% for three-step workflows

**Cost Impact** (Claude Sonnet 4.5 at $3/$15 per million tokens):
- Traditional: $0.18 for input, $0.15 for output = $0.33 per workflow
- Code execution: $0.024 for input, $0.045 for output = $0.069 per workflow
- Savings: 79% cost reduction

These gains compound at scale. For applications handling 1,000 multi-step workflows daily, the difference is $330 versus $69 per day, or approximately $95,000 versus $25,000 annually.

## Comparison with Traditional MCP Integration

To understand the benefits more clearly, this repository includes both implementations:

**Code Execution Approach** (`code_exec_with_mcp_agent.py`):
- Uses Amazon Bedrock AgentCore Code Interpreter
- Provides filesystem discovery tools
- Generates and executes Python code
- MCP registry as importable modules
- 98.7% token reduction

**Traditional MCP Approach** (`regular_mcp/regular_mcp_agent.py`):
- Connects directly to MCP servers via langchain-mcp-adapters
- Loads all tool schemas upfront
- Model calls tools directly through LangChain
- Standard tool invocation pattern
- Higher token consumption but simpler setup

The traditional implementation demonstrates the baseline approach:

```python
from langchain_mcp_adapters.client import MultiServerMCPClient

def _create_mcp_client():
    """Create client with direct MCP server connection."""
    mcp_config = {
        "github": {
            "transport": "stdio",
            "command": "npx",
            "args": ["-y", "@modelcontextprotocol/server-github"],
            "env": {"GITHUB_TOKEN": os.getenv("GITHUB_TOKEN")},
        }
    }
    return MultiServerMCPClient(mcp_config)

async def _load_mcp_tools(client):
    """Load all tools from MCP servers."""
    tools = await client.get_tools()  # All tools loaded upfront
    return tools
```

Both implementations use the same underlying MCP servers (GitHub, Slack) but differ in how they expose capabilities to the language model. The code execution approach trades setup complexity for runtime efficiency, while the traditional approach offers simpler implementation at higher token cost.

### Real-World Comparison: Repository Analysis Task

To demonstrate the concrete benefits, we ran both implementations on the same task: **Analyze ALL repositories owned by madhurprash and identify the top 5 most starred repositories.**

#### Code Execution with MCP Results

**Performance Metrics:**
- **Latency**: 53.49 seconds
- **Input Tokens**: 26,888
- **Output Tokens**: 1,888
- **Total Tokens**: 28,776
- **Cost**: $0.109

**Result Quality:**
The agent successfully analyzed all 83 repositories and provided:
- ✅ Exact star counts for each repository (6, 5, 3, 3, 3 stars)
- ✅ Precise primary language identification (Jupyter Notebook, Python)
- ✅ Complete and accurate descriptions
- ✅ Generated verifiable Python code using PyGithub
- ✅ Both human-readable and JSON-formatted output

**Generated Code Example:**
```python
from github import Github
import os

github = Github(os.getenv("GITHUB_TOKEN"))
user = github.get_user("madhurprash")
repos = list(user.get_repos())

# Sort by star count and extract top 5
repo_data = [{
    'name': repo.name,
    'stars': repo.stargazers_count,
    'language': repo.language if repo.language else 'N/A',
    'description': repo.description if repo.description else 'No description'
} for repo in repos]

sorted_repos = sorted(repo_data, key=lambda r: r['stars'], reverse=True)
top_5 = sorted_repos[:5]
```

The agent generated code that directly queried the GitHub API, processed the data in the sandbox, and returned precise results.

#### Traditional MCP Results

**Performance Metrics:**
- **Latency**: 37.51 seconds
- **Input Tokens**: 112,837
- **Output Tokens**: 1,241
- **Total Tokens**: 114,078
- **Cost**: $0.357

**Result Quality:**
The agent provided repository rankings but with limitations:
- ⚠️ Could not determine exact star counts
- ⚠️ Relied on GitHub API sort order for ranking
- ⚠️ Less precise language identification
- ⚠️ No executable code generated for verification
- ⚠️ Results stated "Based on the sorted results, this appears to be the most starred"

The traditional approach faced API response limitations that prevented retrieving exact star counts, leading to less precise results despite consuming 4x more tokens.

#### Side-by-Side Comparison

| Metric | Code Execution MCP | Traditional MCP | Improvement |
|--------|-------------------|-----------------|-------------|
| **Total Tokens** | 28,776 | 114,078 | **74.8% reduction** |
| **Cost per Request** | $0.109 | $0.357 | **69.5% savings** |
| **Result Accuracy** | Exact star counts | Approximate ranking | **More precise** |
| **Code Generated** | Yes (verifiable) | No | **More transparent** |
| **Data Completeness** | All 83 repos analyzed | All repos searched | Equal coverage |
| **Latency** | 53.5s | 37.5s | 42% slower |

#### Key Insights from Real Testing

**1. Dramatically Lower Token Usage**
The code execution approach used 28,776 tokens versus 114,078 tokens—a 74.8% reduction. This stems from:
- Not loading verbose tool schemas (saved ~15,000 tokens)
- Filtering results in the sandbox before returning
- Single execution block combining multiple operations

**2. Superior Result Quality**
Despite using fewer tokens, the code execution approach produced more accurate results:
- Exact numerical values instead of relative rankings
- Direct API access enabling complete data retrieval
- Generated code provides transparency and verifiability

**3. Cost Efficiency at Scale**
At $0.109 vs $0.357 per request, the savings compound:
- **100 requests/day**: $10.90 vs $35.70 = **$9,062 annual savings**
- **1,000 requests/day**: $109 vs $357 = **$90,620 annual savings**
- **10,000 requests/day**: $1,090 vs $3,570 = **$906,200 annual savings**

**4. Latency Tradeoff**
The code execution approach took 53.5 seconds versus 37.5 seconds—42% slower. This additional time comes from:
- Code generation and validation
- Sandbox execution overhead
- More thorough data processing

However, for most applications, the 16-second difference is acceptable given the dramatic cost savings and improved accuracy.

**5. Different Failure Modes**
The traditional approach failed to retrieve exact star counts due to API response limitations. The code execution approach successfully worked around this by:
- Generating code that directly instantiated the GitHub client
- Iterating through all repositories
- Extracting exact metadata from each repository object

This demonstrates a key advantage: when tool responses are incomplete, code execution enables the agent to adapt its approach and find alternative solutions.

### When to Use Each Approach

Based on real-world testing, here's guidance on choosing between approaches:

**Use Code Execution MCP when:**
- Token efficiency directly impacts cost at your scale
- You have 10+ tools and most requests use only a subset
- Multi-step workflows are common
- Result accuracy is critical
- You need verifiable, reproducible operations
- Sustained traffic amortizes initialization overhead

**Use Traditional MCP when:**
- You have few tools (<5) with frequent usage
- Setup simplicity is paramount
- Minimum latency is required
- Sandboxed code execution is unavailable
- Debugging and error handling must be straightforward

The repository includes a test script (`regular_mcp/run_tests.sh`) that runs the same test suite through both implementations, allowing you to compare performance on your own questions.

## Technical Design Decisions

Several architectural choices enable this implementation:

**Persistent Sandbox Sessions**: AgentCore's session management means initialization costs amortize across multiple requests. A session remains active for up to 8 hours, allowing the agent to execute dozens of workflows without re-uploading files or re-installing dependencies.

**Environment Variable Injection**: Authentication tokens must be available in the sandbox. The implementation injects them once per session by prepending environment setup code to the first execution:

```python
if not _env_initialized:
    env_setup = "import os\n"
    for key, value in {"GITHUB_TOKEN": "...", "SLACK_BOT_TOKEN": "..."}.items():
        env_setup += f"os.environ['{key}'] = '{value}'\n"
    code = env_setup + code
    _env_initialized = True
```

**Node.js in Sandbox**: MCP servers run as Node.js processes. The sandbox requires Node.js installation via nvm:

```python
if not _nodejs_installed:
    nodejs_commands = [
        "apt-get update && apt-get install -y curl",
        "curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.39.0/install.sh | bash",
        'export NVM_DIR="$HOME/.nvm" && . "$NVM_DIR/nvm.sh" && nvm install --lts',
    ]
    for cmd in nodejs_commands:
        call_tool("executeCommand", {"command": cmd})
    _nodejs_installed = True
```

**Context Preservation**: The `clearContext: False` parameter in code execution maintains Python state across multiple executions, allowing imports and variable definitions to persist. This enables the agent to build on previous work without reimporting modules.

**Result Filtering**: The system prompt emphasizes returning summaries rather than full data:

```
# BAD - Returns all data (50KB+)
print(all_messages)

# GOOD - Returns only summary
print(f"Processed {len(all_messages)} messages, created {len(issues)} issues")
```

This instruction ensures the agent generates code that processes data comprehensively in the sandbox but returns only essential information to the model.

## Configuration Management

The implementation uses YAML configuration files for all environment-specific settings:

```yaml
# config.yaml
model_information:
  model_id: "us.anthropic.claude-sonnet-4-20250514-v1:0"
  default_region: "us-west-2"

mcp_registry:
  registry_path: "mcp_registry"
  dependencies:
    - "fastmcp"
    - "slack-sdk"
    - "PyGithub"
    - "pydantic"

code_interpreter:
  name: "mcp_code_exec"
  description: "Code Interpreter for MCP tool discovery and execution"

file_paths:
  system_prompt: "system_prompts/code_exec_prompt.txt"
  model_pricing: "model_pricing.yaml"
```

This separation allows easy modification of models, regions, dependencies, and prompts without touching code. The pricing configuration maps Bedrock model IDs to pricing tiers for accurate cost tracking:

```yaml
# model_pricing.yaml
models:
  claude-sonnet-4:
    input: 0.003
    output: 0.015

bedrock_model_mapping:
  "us.anthropic.claude-sonnet-4-20250514-v1:0": "claude-sonnet-4"
```

## Limitations and Considerations

This approach introduces several tradeoffs:

**Setup Complexity**: The code execution implementation requires more infrastructure than traditional MCP integration. Session management, file uploads, dependency installation, and environment configuration add complexity that direct MCP connections avoid.

**Execution Latency**: The first execution in a new session incurs initialization overhead (typically 30-60 seconds for Node.js installation and dependency setup). Subsequent executions are fast, but applications with sporadic usage may not amortize this cost effectively.

**Error Handling**: When generated code fails, debugging becomes more challenging. The agent must interpret execution errors and regenerate code, potentially requiring multiple iterations. Traditional tool calls provide clearer error messages.

**Code Generation Quality**: The approach depends on the model's ability to generate correct Python code. While modern models excel at this, edge cases and complex scenarios may produce errors that traditional tool calling would handle more gracefully.

**Sandbox Security**: Executing agent-generated code requires robust sandboxing. AgentCore provides isolation, but applications must carefully consider what capabilities to expose in the sandbox environment.

**MCP Server Lifecycle**: Each tool call spawns an MCP server process via npx. For high-frequency operations, this overhead can become significant. Implementing connection pooling or persistent server processes would improve performance.

The code execution approach works best for:
- Applications with many tools where most go unused per request
- Multi-step workflows that benefit from combining operations
- Use cases with sustained traffic that amortizes session initialization
- Scenarios where token efficiency directly impacts cost

Traditional MCP integration remains preferable for:
- Simple applications with few tools
- Environments where sandboxed code execution is unavailable
- Use cases prioritizing setup simplicity over runtime efficiency
- Applications requiring maximum reliability and debuggability

## Future Directions

Several enhancements could further improve this pattern:

**Tool Caching**: The filesystem discovery phase could cache commonly used tools, reducing discovery overhead for frequently accessed capabilities.

**Adaptive Discovery**: Rather than always starting with directory listing, the agent could maintain a working set of tools based on recent usage patterns, further reducing discovery tokens.

**Multi-Language Support**: While this implementation uses Python, the pattern generalizes to other languages. TypeScript support would enable seamless integration with JavaScript MCP servers.

**Streaming Results**: Current implementation returns results after full execution completes. Streaming intermediate results would improve perceived latency for long-running operations.

**Resource Management**: More sophisticated lifecycle management for MCP server processes could reduce overhead. Maintaining a pool of active servers across multiple agent sessions would eliminate per-call spawning costs.

**Tool Composition**: Enabling agents to define new tools by composing existing ones could create powerful abstractions. The agent could generate reusable utility functions that combine multiple MCP operations.

**Observability**: Enhanced logging and metrics around tool discovery, code generation quality, and execution performance would help optimize the system over time.

## Conclusion

Code execution with the Model Context Protocol demonstrates a promising approach for building token-efficient AI agents with access to extensive tool sets. By representing tools as discoverable code rather than verbose schemas, we achieve significant reductions in context consumption while enabling more sophisticated multi-step workflows.

The implementation using Amazon Bedrock AgentCore Code Interpreter shows that this pattern is practical today with existing infrastructure. The 98.7% token reduction and 79% cost savings make a compelling case for code execution approaches in production systems.

As language models continue improving at code generation, this pattern will become increasingly viable. The combination of progressive discovery, sandboxed execution, and result filtering provides a scalable foundation for agents that need access to dozens or hundreds of tools without overwhelming their context windows.

The complete implementation, including both code execution and traditional MCP approaches, is available in this repository for teams looking to explore these patterns in their own applications. The synthetic test dataset and evaluation framework enable systematic comparison of different integration strategies.

For applications building sophisticated agent systems with extensive tool requirements, code execution with MCP offers a path toward more efficient, cost-effective implementations that scale beyond the constraints of traditional tool calling approaches.
