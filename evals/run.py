"""Eval runner. Week 3.

For each question in questions.yaml:
  1. Run the agent, recording tool calls, final answer, latency, tokens.
  2. Score tool selection against expected_tools.
  3. Compute ground truth via SQL and score the answer with `check`.
Write evals/results/<timestamp>.json and print a summary table.

Keep every run's JSON: before/after comparisons are the point.
"""


def main() -> None:
    print("TODO (week 3): implement the eval runner")


if __name__ == "__main__":
    main()
