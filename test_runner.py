"""
Test Runner with LangSmith Tracing

This module runs the synthetic GitHub questions dataset through the agent
and logs performance metrics to LangSmith including:
- Input/output tokens
- Cost estimation
- Latency
- Success/failure rates

Usage:
    # Run all questions
    uv run python test_runner.py

    # Run specific category
    uv run python test_runner.py --category repository_search

    # Run specific question by ID
    uv run python test_runner.py --question-id 1

Environment Variables:
    LANGSMITH_API_KEY     - LangSmith API key (required)
    LANGSMITH_PROJECT     - LangSmith project name (default: code-exec-mcp-eval)
"""

import os
import sys
import json
import time
import logging
import argparse
from pathlib import Path
from typing import Any, Dict, List
from datetime import datetime
from dotenv import load_dotenv

# Import LangSmith
from langsmith import traceable
from langsmith.run_helpers import get_current_run_tree

# Import synthetic dataset
from synthetic_test_dataset import (
    get_all_questions,
    get_questions_by_category,
    get_question_by_id,
)

# Import main agent functions
from main import _create_agent_executor, _calculate_cost
from constants import DEFAULT_MODEL_ID, DEFAULT_REGION

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s,p%(process)s,{%(filename)s:%(lineno)d},%(levelname)s,%(message)s",
)
logger = logging.getLogger(__name__)


@traceable(
    name="run_single_question",
    tags=["evaluation", "github", "synthetic"],
)
def _run_single_question(
    question: Dict[str, Any],
    agent: Any,
    config: Dict[str, Any],
    model_id: str,
) -> Dict[str, Any]:
    """Run a single question through the agent with tracing.

    Args:
        question: Question dictionary from dataset
        agent: Configured agent executor
        config: LangGraph config with thread_id
        model_id: Model ID for cost calculation

    Returns:
        Dictionary with results and metrics
    """
    logger.info(f"Running question {question['id']}: {question['question']}")

    start_time = time.time()
    error = None
    response_text = ""
    input_tokens = 0
    output_tokens = 0
    cache_read_tokens = 0
    cache_write_tokens = 0

    try:
        # Run the agent
        from langchain_core.messages import HumanMessage

        response = agent.invoke(
            {"messages": [HumanMessage(content=question["question"])]},
            config=config,
        )

        # Extract the final response
        if "messages" in response:
            last_message = response["messages"][-1]
            if hasattr(last_message, "content"):
                response_text = last_message.content
            else:
                response_text = str(last_message)

            # Extract token usage
            for msg in response["messages"]:
                if hasattr(msg, "usage_metadata"):
                    metadata = msg.usage_metadata
                    input_tokens += metadata.get("input_tokens", 0)
                    output_tokens += metadata.get("output_tokens", 0)

                    # Check for cache tokens
                    if isinstance(metadata, dict):
                        input_token_details = metadata.get("input_token_details", {})
                        cache_read_tokens += input_token_details.get("cache_read", 0)
                        cache_write_tokens += input_token_details.get("cache_creation", 0)
        else:
            response_text = str(response)

        success = True

    except Exception as e:
        logger.error(f"Error running question {question['id']}: {e}", exc_info=True)
        error = str(e)
        success = False

    end_time = time.time()
    latency = end_time - start_time

    # Calculate cost
    cost = _calculate_cost(
        model_id,
        input_tokens,
        output_tokens,
        cache_read_tokens,
        cache_write_tokens,
    )

    # Prepare result
    result = {
        "question_id": question["id"],
        "question": question["question"],
        "category": question["category"],
        "difficulty": question["difficulty"],
        "expected_tools": question["expected_tools"],
        "success": success,
        "error": error,
        "response": response_text,
        "latency_seconds": latency,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_tokens": cache_read_tokens,
        "cache_write_tokens": cache_write_tokens,
        "total_tokens": input_tokens + output_tokens,
        "estimated_cost_usd": cost,
        "model_id": model_id,
        "timestamp": datetime.utcnow().isoformat(),
    }

    # Add metadata to LangSmith run
    run_tree = get_current_run_tree()
    if run_tree:
        run_tree.extra = {
            "question_id": question["id"],
            "category": question["category"],
            "difficulty": question["difficulty"],
            "expected_tools": question["expected_tools"],
            "latency_seconds": latency,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_read_tokens": cache_read_tokens,
            "cache_write_tokens": cache_write_tokens,
            "total_tokens": input_tokens + output_tokens,
            "estimated_cost_usd": cost,
            "model_id": model_id,
        }

    logger.info(
        f"Question {question['id']} completed: "
        f"success={success}, latency={latency:.2f}s, "
        f"tokens={input_tokens + output_tokens}, cost=${cost:.6f}"
    )

    return result


@traceable(
    name="run_evaluation_batch",
    tags=["evaluation", "github", "batch"],
)
def _run_evaluation_batch(
    questions: List[Dict[str, Any]],
    model_id: str,
    region: str,
) -> Dict[str, Any]:
    """Run a batch of questions and collect metrics.

    Args:
        questions: List of questions to run
        model_id: Model ID to use
        region: AWS region

    Returns:
        Dictionary with batch results and aggregate metrics
    """
    logger.info(f"Starting evaluation batch with {len(questions)} questions")

    batch_start_time = time.time()

    # Create agent
    agent, checkpointer = _create_agent_executor(
        model_id=model_id,
        region=region,
        verbose=False,
    )

    # Create config with thread ID
    thread_id = f"eval_batch_{int(time.time())}"
    config = {"configurable": {"thread_id": thread_id}}

    # Run all questions
    results = []
    for question in questions:
        result = _run_single_question(question, agent, config, model_id)
        results.append(result)

    batch_end_time = time.time()
    batch_latency = batch_end_time - batch_start_time

    # Calculate aggregate metrics
    successful_runs = [r for r in results if r["success"]]
    failed_runs = [r for r in results if not r["success"]]

    total_tokens = sum(r["total_tokens"] for r in results)
    total_cost = sum(r["estimated_cost_usd"] for r in results)
    avg_latency = sum(r["latency_seconds"] for r in results) / len(results) if results else 0

    summary = {
        "total_questions": len(questions),
        "successful": len(successful_runs),
        "failed": len(failed_runs),
        "success_rate": len(successful_runs) / len(questions) if questions else 0,
        "total_latency_seconds": batch_latency,
        "avg_latency_seconds": avg_latency,
        "total_tokens": total_tokens,
        "total_cost_usd": total_cost,
        "model_id": model_id,
        "region": region,
    }

    logger.info(f"Batch evaluation completed:")
    logger.info(f"  Success rate: {summary['success_rate']*100:.1f}%")
    logger.info(f"  Total tokens: {summary['total_tokens']:,}")
    logger.info(f"  Total cost: ${summary['total_cost_usd']:.4f}")

    return {
        "summary": summary,
        "results": results,
    }


def main() -> None:
    """Main entry point for test runner."""
    parser = argparse.ArgumentParser(
        description="Test Runner with LangSmith Tracing",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        "--category",
        type=str,
        choices=["repository_search", "code_search", "issue_search", "complex"],
        help="Run questions from specific category only",
    )

    parser.add_argument(
        "--question-id",
        type=int,
        help="Run specific question by ID",
    )

    parser.add_argument(
        "--model",
        type=str,
        default=DEFAULT_MODEL_ID,
        help=f"Amazon Bedrock model ID (default: {DEFAULT_MODEL_ID})",
    )

    parser.add_argument(
        "--region",
        type=str,
        default=os.getenv("AWS_REGION", DEFAULT_REGION),
        help=f"AWS region (default: {DEFAULT_REGION})",
    )

    parser.add_argument(
        "--output",
        type=str,
        default="evaluation_results.json",
        help="Output file for results",
    )

    args = parser.parse_args()

    # Check for LangSmith API key
    if not os.getenv("LANGSMITH_API_KEY"):
        logger.error("LANGSMITH_API_KEY environment variable not set")
        print("\nError: LANGSMITH_API_KEY must be set")
        print("Set it in your .env file or export it")
        sys.exit(1)

    # Set LangSmith project
    langsmith_project = os.getenv("LANGSMITH_PROJECT", "code-exec-mcp-eval")
    os.environ["LANGSMITH_PROJECT"] = langsmith_project
    os.environ["LANGSMITH_TRACING"] = "true"
    logger.info(f"Using LangSmith project: {langsmith_project}")

    # Select questions
    if args.question_id:
        question = get_question_by_id(args.question_id)
        if not question:
            logger.error(f"Question {args.question_id} not found")
            sys.exit(1)
        questions = [question]
    elif args.category:
        questions = get_questions_by_category(args.category)
    else:
        questions = get_all_questions()

    logger.info(f"Running {len(questions)} questions")

    # Run evaluation
    try:
        batch_result = _run_evaluation_batch(
            questions=questions,
            model_id=args.model,
            region=args.region,
        )

        # Save results
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(batch_result, f, indent=2, default=str)

        print(f"\n{'='*80}")
        print("EVALUATION SUMMARY")
        print(f"{'='*80}")
        summary = batch_result["summary"]
        print(f"Total Questions: {summary['total_questions']}")
        print(f"Successful: {summary['successful']} ({summary['success_rate']*100:.1f}%)")
        print(f"Failed: {summary['failed']}")
        print(f"Total Latency: {summary['total_latency_seconds']:.2f}s")
        print(f"Avg Latency: {summary['avg_latency_seconds']:.2f}s")
        print(f"Total Tokens: {summary['total_tokens']:,}")
        print(f"Total Cost: ${summary['total_cost_usd']:.4f}")
        print(f"\nResults saved to: {args.output}")
        print("View traces: https://smith.langchain.com/")

    except Exception as e:
        logger.error(f"Evaluation failed: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
