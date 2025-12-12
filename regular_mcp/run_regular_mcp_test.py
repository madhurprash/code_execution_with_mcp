"""
Test runner for GitHub MCP tools using the regular MCP agent.
This script runs all test questions from the synthetic test dataset.
"""

import os
import sys
import json
import time
import logging
import asyncio
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Any

# Add parent directory to path for imports
sys.path.append(str(Path(__file__).parent.parent))

# Import the agent components
from regular_mcp.regular_mcp_agent import _create_agent_async, _execute_agent_query

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s,p%(process)s,{%(filename)s:%(lineno)d},%(levelname)s,%(message)s",
)
logger = logging.getLogger(__name__)


def _load_test_dataset(
    dataset_path: str,
) -> Dict[str, Any]:
    """Load test dataset from JSON file.

    Args:
        dataset_path: Path to the JSON dataset file

    Returns:
        Dictionary containing test dataset
    """
    with open(dataset_path, 'r') as f:
        return json.load(f)


async def _run_test_suite_async(
    agent_executor: Any,
    questions: List[Dict[str, Any]],
    model_id: str,
    results_file: str,
) -> Dict[str, Any]:
    """Run all test questions through the agent.

    Args:
        agent_executor: Configured agent executor
        questions: List of test questions
        model_id: Model ID for cost calculation
        results_file: Path to save results

    Returns:
        Dictionary with test results and statistics
    """
    test_run_id = datetime.now().strftime('%Y%m%d_%H%M%S')

    # Create thread config for conversation management
    thread_id = f"test_run_{test_run_id}"
    config = {"configurable": {"thread_id": thread_id}}

    results = {
        "test_run": {
            "start_time": datetime.now().isoformat(),
            "test_run_id": test_run_id,
            "model_id": model_id,
            "total_questions": len(questions),
        },
        "questions": [],
        "statistics": {
            "total_latency": 0.0,
            "total_tokens": 0,
            "total_cost": 0.0,
            "by_category": {},
            "by_difficulty": {},
        }
    }

    # Run each question
    for i, question_data in enumerate(questions, 1):
        question = question_data["question"]
        question_id = question_data["id"]
        category = question_data["category"]
        difficulty = question_data["difficulty"]

        print(f"\n{'='*80}")
        print(f"Question {i}/{len(questions)} (ID: {question_id})")
        print(f"Category: {category} | Difficulty: {difficulty}")
        print(f"{'='*80}")
        print(f"Q: {question}")
        print(f"{'-'*80}")

        try:
            # Execute query with timing (async)
            start_time = time.time()
            result = await _execute_agent_query(agent_executor, question, config, model_id)
            end_time = time.time()

            # Print response (first 500 chars)
            response_preview = result['response'][:500]
            if len(result['response']) > 500:
                response_preview += "..."
            print(f"A: {response_preview}")
            print(f"\nMetrics: {result['latency_seconds']:.2f}s | "
                  f"{result['total_tokens']:,} tokens | "
                  f"${result['estimated_cost_usd']:.6f}")

            # Store results
            question_result = {
                "question_id": question_id,
                "question": question,
                "category": category,
                "difficulty": difficulty,
                "expected_tools": question_data.get("expected_tools", []),
                "response": result["response"],
                "metrics": {
                    "latency_seconds": result["latency_seconds"],
                    "input_tokens": result["input_tokens"],
                    "output_tokens": result["output_tokens"],
                    "total_tokens": result["total_tokens"],
                    "estimated_cost_usd": result["estimated_cost_usd"],
                },
                "success": True,
                "error": None,
            }

            # Update statistics
            results["statistics"]["total_latency"] += result["latency_seconds"]
            results["statistics"]["total_tokens"] += result["total_tokens"]
            results["statistics"]["total_cost"] += result["estimated_cost_usd"]

            # Update category stats
            if category not in results["statistics"]["by_category"]:
                results["statistics"]["by_category"][category] = {
                    "count": 0,
                    "total_latency": 0.0,
                    "total_tokens": 0,
                    "total_cost": 0.0,
                }
            results["statistics"]["by_category"][category]["count"] += 1
            results["statistics"]["by_category"][category]["total_latency"] += result["latency_seconds"]
            results["statistics"]["by_category"][category]["total_tokens"] += result["total_tokens"]
            results["statistics"]["by_category"][category]["total_cost"] += result["estimated_cost_usd"]

            # Update difficulty stats
            if difficulty not in results["statistics"]["by_difficulty"]:
                results["statistics"]["by_difficulty"][difficulty] = {
                    "count": 0,
                    "total_latency": 0.0,
                    "total_tokens": 0,
                    "total_cost": 0.0,
                }
            results["statistics"]["by_difficulty"][difficulty]["count"] += 1
            results["statistics"]["by_difficulty"][difficulty]["total_latency"] += result["latency_seconds"]
            results["statistics"]["by_difficulty"][difficulty]["total_tokens"] += result["total_tokens"]
            results["statistics"]["by_difficulty"][difficulty]["total_cost"] += result["estimated_cost_usd"]

        except Exception as e:
            logger.error(f"Failed to execute question {question_id}: {e}", exc_info=True)
            print(f"\nError: {e}")

            question_result = {
                "question_id": question_id,
                "question": question,
                "category": category,
                "difficulty": difficulty,
                "expected_tools": question_data.get("expected_tools", []),
                "response": None,
                "metrics": None,
                "success": False,
                "error": str(e),
            }

        results["questions"].append(question_result)

        # Save intermediate results after each question
        with open(results_file, 'w') as f:
            json.dump(results, f, indent=2)

        # Small delay between questions to avoid rate limits
        if i < len(questions):
            time.sleep(2)

    # Finalize results
    results["test_run"]["end_time"] = datetime.now().isoformat()
    results["test_run"]["duration_seconds"] = results["statistics"]["total_latency"]

    # Calculate averages
    if len(questions) > 0:
        results["statistics"]["avg_latency"] = results["statistics"]["total_latency"] / len(questions)
        results["statistics"]["avg_tokens"] = results["statistics"]["total_tokens"] / len(questions)
        results["statistics"]["avg_cost"] = results["statistics"]["total_cost"] / len(questions)

    # Save final results
    with open(results_file, 'w') as f:
        json.dump(results, f, indent=2)

    return results


def _print_summary(
    results: Dict[str, Any],
) -> None:
    """Print test results summary.

    Args:
        results: Test results dictionary
    """
    stats = results["statistics"]

    print(f"\n{'='*80}")
    print("TEST SUITE SUMMARY")
    print(f"{'='*80}")
    print(f"Total Questions: {results['test_run']['total_questions']}")
    print(f"Total Time: {stats['total_latency']:.2f}s")
    print(f"Total Tokens: {stats['total_tokens']:,}")
    print(f"Total Cost: ${stats['total_cost']:.6f}")

    if results['test_run']['total_questions'] > 0:
        print(f"\nAverage per Question:")
        print(f"  Latency: {stats['avg_latency']:.2f}s")
        print(f"  Tokens: {stats['avg_tokens']:,.0f}")
        print(f"  Cost: ${stats['avg_cost']:.6f}")

    if stats["by_category"]:
        print(f"\nBy Category:")
        for category, cat_stats in sorted(stats["by_category"].items()):
            print(f"  {category}:")
            print(f"    Questions: {cat_stats['count']}")
            print(f"    Avg Latency: {cat_stats['total_latency']/cat_stats['count']:.2f}s")
            print(f"    Avg Tokens: {cat_stats['total_tokens']/cat_stats['count']:,.0f}")
            print(f"    Total Cost: ${cat_stats['total_cost']:.6f}")

    if stats["by_difficulty"]:
        print(f"\nBy Difficulty:")
        for difficulty, diff_stats in sorted(stats["by_difficulty"].items()):
            print(f"  {difficulty}:")
            print(f"    Questions: {diff_stats['count']}")
            print(f"    Avg Latency: {diff_stats['total_latency']/diff_stats['count']:.2f}s")
            print(f"    Avg Tokens: {diff_stats['total_tokens']/diff_stats['count']:,.0f}")
            print(f"    Total Cost: ${diff_stats['total_cost']:.6f}")

    # Count successful vs failed
    successful = sum(1 for q in results["questions"] if q["success"])
    failed = len(results["questions"]) - successful
    print(f"\nResults:")
    print(f"  Successful: {successful}")
    print(f"  Failed: {failed}")

    success_rate = (successful / len(results["questions"]) * 100) if results["questions"] else 0
    print(f"  Success Rate: {success_rate:.1f}%")


async def _main_async() -> None:
    """Async main entry point for the test runner."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Test runner for regular MCP agent with synthetic dataset",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    # Run all tests with default settings
    uv run python regular_mcp/run_regular_mcp_test.py

    # Run with custom dataset and output file
    uv run python regular_mcp/run_regular_mcp_test.py --dataset custom_tests.json --output results.json

    # Run with custom model
    uv run python regular_mcp/run_regular_mcp_test.py --model us.anthropic.claude-sonnet-4-20250514-v1:0

    # Enable debug logging
    uv run python regular_mcp/run_regular_mcp_test.py --debug

Environment Variables:
    GITHUB_TOKEN       - GitHub personal access token (required)
    AWS_REGION         - AWS region (default: us-west-2)
    LANGSMITH_API_KEY  - LangSmith API key (optional, for tracing)
""",
    )

    parser.add_argument(
        "--dataset",
        type=str,
        default="synthetic_test_dataset.json",
        help="Path to test dataset JSON file (default: synthetic_test_dataset.json)",
    )

    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Path to save results JSON file (default: test_results/regular_mcp_results_<timestamp>.json)",
    )

    # Load config for defaults
    from utils import load_config
    config = load_config()
    default_model_id = config.get("model_information", {}).get(
        "model_id", "us.anthropic.claude-sonnet-4-20250514-v1:0"
    )
    default_region = config.get("model_information", {}).get("default_region", "us-west-2")

    parser.add_argument(
        "--model",
        type=str,
        default=default_model_id,
        help=f"Amazon Bedrock model ID (default: {default_model_id})",
    )

    parser.add_argument(
        "--region",
        type=str,
        default=os.getenv("AWS_REGION", default_region),
        help=f"AWS region (default: {default_region})",
    )

    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging",
    )

    args = parser.parse_args()

    # Configure debug logging if requested
    if args.debug:
        logging.getLogger().setLevel(logging.DEBUG)
        logger.debug("Debug logging enabled")

    # Validate environment
    logger.info("Validating environment")
    if not os.getenv("GITHUB_TOKEN"):
        logger.error("GITHUB_TOKEN environment variable is not set")
        print("\nError: GITHUB_TOKEN environment variable is required")
        print("Please set it in your .env file or environment")
        sys.exit(1)

    # Set default output file if not specified
    if args.output is None:
        results_dir = Path(__file__).parent.parent / "test_results"
        results_dir.mkdir(exist_ok=True)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        args.output = str(results_dir / f"regular_mcp_results_{timestamp}.json")

    # Load test dataset
    dataset_path = args.dataset
    if not Path(dataset_path).is_absolute():
        # Resolve relative to parent directory
        dataset_path = str(Path(__file__).parent.parent / dataset_path)

    logger.info(f"Loading test dataset from {dataset_path}")
    dataset = _load_test_dataset(dataset_path)
    questions = dataset["test_dataset"]["questions"]
    logger.info(f"Loaded {len(questions)} test questions")

    # Enable LangSmith tracing if API key is set
    if os.getenv("LANGSMITH_API_KEY"):
        os.environ["LANGSMITH_TRACING"] = "true"
        langsmith_project = os.getenv("LANGSMITH_PROJECT", "regular-mcp-agent-testing")
        os.environ["LANGSMITH_PROJECT"] = langsmith_project
        logger.info(f"LangSmith tracing enabled (project: {langsmith_project})")
    else:
        logger.info("LangSmith tracing disabled (no API key)")

    # Create agent
    try:
        logger.info("Creating regular MCP agent...")
        agent_executor, checkpointer, mcp_client = await _create_agent_async(
            model_id=args.model,
            region=args.region,
            verbose=args.debug,
        )
    except Exception as e:
        logger.error(f"Failed to create agent: {e}", exc_info=True)
        print(f"\nError creating agent: {e}")
        sys.exit(1)

    try:
        # Run test suite
        logger.info(f"Starting test suite with {len(questions)} questions")
        print(f"\nRunning test suite on {len(questions)} questions...")
        print(f"Results will be saved to: {args.output}")

        results = await _run_test_suite_async(
            agent_executor,
            questions,
            args.model,
            args.output,
        )

        # Print summary
        _print_summary(results)

        logger.info(f"Results saved to {args.output}")
        print(f"\nResults saved to: {args.output}")

    finally:
        # Cleanup MCP client
        if mcp_client:
            logger.info("Cleaning up MCP client")
            # Note: MultiServerMCPClient cleanup is handled automatically


def main() -> None:
    """Main entry point for the test runner."""
    asyncio.run(_main_async())


if __name__ == "__main__":
    main()
