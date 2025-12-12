"""
Test runner for GitHub MCP tools using the code execution agent.
This script runs all test questions in a multi-turn conversation format.
"""

import os
import sys
import json
import time
import logging
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Any

# Import the agent components
from code_exec_with_mcp_agent import (
    _create_agent_executor,
    _execute_agent_query,
    get_and_clear_generated_code_history,
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s,p%(process)s,{%(filename)s:%(lineno)d},%(levelname)s,%(message)s",
)
logger = logging.getLogger(__name__)


def load_test_dataset(
    dataset_path: str,
) -> Dict[str, Any]:
    """Load test dataset from JSON file."""
    with open(dataset_path, 'r') as f:
        return json.load(f)


def run_test_suite(
    agent: Any,
    questions: List[Dict[str, Any]],
    model_id: str,
    results_file: str,
) -> Dict[str, Any]:
    """Run all test questions through the agent in a multi-turn conversation.

    Args:
        agent: Configured agent executor
        questions: List of test questions
        model_id: Model ID for cost calculation
        results_file: Path to save results

    Returns:
        Dictionary with test results and statistics
    """
    # Thread ID for conversation history (maintains context across questions)
    thread_id = f"test_run_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    config = {"configurable": {"thread_id": thread_id}}

    results = {
        "test_run": {
            "start_time": datetime.now().isoformat(),
            "model_id": model_id,
            "thread_id": thread_id,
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
            # Execute query with timing
            start_time = time.time()
            result = _execute_agent_query(agent, question, config, model_id)
            end_time = time.time()

            # Get generated code history for this question
            generated_code = get_and_clear_generated_code_history()

            # Print response
            print(f"A: {result['response'][:500]}...")  # Print first 500 chars
            print(f"\nMetrics: {result['latency_seconds']:.2f}s | "
                  f"{result['total_tokens']:,} tokens | "
                  f"${result['estimated_cost_usd']:.6f}")
            if generated_code:
                print(f"Generated Code: {len(generated_code)} code snippet(s)")

            # Store results
            question_result = {
                "question_id": question_id,
                "question": question,
                "category": category,
                "difficulty": difficulty,
                "expected_tools": question_data.get("expected_tools", []),
                "response": result["response"],
                "generated_code": generated_code,  # Add generated code to results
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

            # Get any generated code even on error
            generated_code = get_and_clear_generated_code_history()

            question_result = {
                "question_id": question_id,
                "question": question,
                "category": category,
                "difficulty": difficulty,
                "expected_tools": question_data.get("expected_tools", []),
                "response": None,
                "generated_code": generated_code,  # Include even on error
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
    results["statistics"]["avg_latency"] = results["statistics"]["total_latency"] / len(questions)
    results["statistics"]["avg_tokens"] = results["statistics"]["total_tokens"] / len(questions)
    results["statistics"]["avg_cost"] = results["statistics"]["total_cost"] / len(questions)

    # Save final results
    with open(results_file, 'w') as f:
        json.dump(results, f, indent=2)

    return results


def print_summary(
    results: Dict[str, Any],
) -> None:
    """Print test results summary."""
    stats = results["statistics"]

    print(f"\n{'='*80}")
    print("TEST SUITE SUMMARY")
    print(f"{'='*80}")
    print(f"Total Questions: {results['test_run']['total_questions']}")
    print(f"Total Time: {stats['total_latency']:.2f}s")
    print(f"Total Tokens: {stats['total_tokens']:,}")
    print(f"Total Cost: ${stats['total_cost']:.6f}")
    print(f"\nAverage per Question:")
    print(f"  Latency: {stats['avg_latency']:.2f}s")
    print(f"  Tokens: {stats['avg_tokens']:,.0f}")
    print(f"  Cost: ${stats['avg_cost']:.6f}")

    print(f"\nBy Category:")
    for category, cat_stats in sorted(stats["by_category"].items()):
        print(f"  {category}:")
        print(f"    Questions: {cat_stats['count']}")
        print(f"    Avg Latency: {cat_stats['total_latency']/cat_stats['count']:.2f}s")
        print(f"    Avg Tokens: {cat_stats['total_tokens']/cat_stats['count']:,.0f}")
        print(f"    Total Cost: ${cat_stats['total_cost']:.6f}")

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


def main() -> None:
    """Main test runner entry point."""
    # Get command line arguments
    dataset_path = sys.argv[1] if len(sys.argv) > 1 else "synthetic_test_dataset.json"
    results_file = sys.argv[2] if len(sys.argv) > 2 else "test_results.json"

    # Load test dataset
    logger.info(f"Loading test dataset from {dataset_path}")
    dataset = load_test_dataset(dataset_path)
    questions = dataset["test_dataset"]["questions"]

    logger.info(f"Loaded {len(questions)} test questions")

    # Create agent
    logger.info("Creating agent executor")
    agent, checkpointer = _create_agent_executor(verbose=False)

    # Get model ID from config
    from utils import load_config
    config = load_config()
    model_id = config.get("model_information", {}).get("model_id", "us.anthropic.claude-sonnet-4-5-20250929-v1:0")

    # Run test suite
    logger.info("Starting test suite")
    results = run_test_suite(agent, questions, model_id, results_file)

    # Print summary
    print_summary(results)

    logger.info(f"Results saved to {results_file}")


if __name__ == "__main__":
    main()
