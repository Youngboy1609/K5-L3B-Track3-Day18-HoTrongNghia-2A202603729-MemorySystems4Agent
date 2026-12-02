from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
import json
from pathlib import Path
import tempfile
from typing import Any
import unicodedata

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import LabConfig, load_config


@dataclass
class BenchmarkRow:
    agent_name: str
    agent_tokens_only: int
    prompt_tokens_processed: int
    recall_score: float
    response_quality: float
    memory_growth_bytes: int
    compactions: int


def load_conversations(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))


def recall_points(answer: str, expected: list[str]) -> float:
    if not expected:
        return 0.0
    normalized = unicodedata.normalize("NFC", answer).casefold()
    matched = sum(unicodedata.normalize("NFC", item).casefold() in normalized for item in expected)
    if matched == len(expected):
        return 1.0
    return 0.5 if matched else 0.0


def heuristic_quality(answer: str, expected: list[str]) -> float:
    return 5 * recall_points(answer, expected)


def run_agent_benchmark(agent_name: str, agent, conversations: list[dict[str, Any]], config) -> BenchmarkRow:
    """Train and query each conversation in order, using a fresh thread for each recall."""
    users = {item["user_id"] for item in conversations}
    initial_memory = sum(agent.memory_file_size(user) for user in users)
    threads = []
    recalls = []
    for number, conversation in enumerate(conversations):
        user = conversation["user_id"]
        training_thread = f"training:{number}:{conversation['id']}"
        threads.append(training_thread)
        for message in conversation["turns"]:
            agent.reply(user, training_thread, message)
        for index, recall in enumerate(conversation["recall_questions"]):
            thread = f"recall:{number}:{index}"
            threads.append(thread)
            answer = agent.reply(user, thread, recall["question"])["response"]
            recalls.append((answer, recall["expected_contains"]))
    return BenchmarkRow(
        agent_name,
        sum(agent.token_usage(thread) for thread in threads),
        sum(agent.prompt_token_usage(thread) for thread in threads),
        sum(recall_points(answer, expected) for answer, expected in recalls) / len(recalls) if recalls else 0,
        sum(heuristic_quality(answer, expected) for answer, expected in recalls) / len(recalls) if recalls else 0,
        sum(agent.memory_file_size(user) for user in users) - initial_memory,
        sum(agent.compaction_count(thread) for thread in threads),
    )


def format_rows(rows: list[BenchmarkRow]) -> str:
    headers = (
        "Agent", "Agent tokens only", "Prompt tokens processed", "Cross-session recall",
        "Response quality", "Memory growth (bytes)", "Compactions",
    )
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for row in rows:
        values = (
            row.agent_name, str(row.agent_tokens_only), str(row.prompt_tokens_processed),
            f"{row.recall_score:.2f}", f"{row.response_quality:.2f}", str(row.memory_growth_bytes),
            str(row.compactions),
        )
        lines.append("| " + " | ".join(values) + " |")
    return "\n".join(lines)


def _live_smoke(config: LabConfig) -> None:
    """Compare the offline and live paths using two synthetic turns per agent."""
    if not config.live_mode:
        raise SystemExit("Live mode unavailable. Configure a provider and set LAB_FORCE_OFFLINE=0.")
    greeting = "Mình tên là Lan Anh. Mình đang sống ở Huế."
    query = "Mình tên gì và đang sống ở đâu?"
    expected = ["Lan Anh", "Huế"]
    print(f"Provider: {config.model.provider} | Model: {config.model.model_name}", flush=True)
    print("Agent | Mode | Recall | Provider input | Provider output | Recall answer", flush=True)
    usage_totals = [0, 0]
    usage_complete = True
    for mode in ("offline", "live"):
        for agent_type in (BaselineAgent, AdvancedAgent):
            with tempfile.TemporaryDirectory(prefix="memory-smoke-") as state:
                isolated = replace(config, state_dir=Path(state))
                try:
                    agent = agent_type(isolated, force_offline=mode == "offline")
                    first = agent.reply("synthetic", "train", greeting)
                    restarted = agent_type(isolated, force_offline=mode == "offline")
                    follow = restarted.reply("synthetic", "recall", query)
                except Exception as error:
                    raise SystemExit(f"{agent_type.__name__} {mode} failed ({type(error).__name__}).") from None
                usage = []
                for index, field in enumerate(("provider_input_tokens", "provider_output_tokens")):
                    values = [first.get(field), follow.get(field)]
                    total = sum(values) if all(isinstance(value, int) for value in values) else None
                    usage.append(total)
                    if mode == "live":
                        if total is None:
                            usage_complete = False
                        else:
                            usage_totals[index] += total
                score = recall_points(follow["response"], expected)
                answer = " ".join(follow["response"].split())
                print(f"{agent_type.__name__} | {follow['mode']} | {score:.2f} | {usage[0]} | {usage[1]} | {answer}")
    if usage_complete:
        print(f"Live usage across four calls: {usage_totals[0]} input, {usage_totals[1]} output tokens")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Day18 memory benchmarks.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--live-smoke", action="store_true", help="Compare offline and live on synthetic data.")
    modes.add_argument("--compare-compaction", action="store_true", help="Add an Advanced control on Stress.")
    options = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    if options.live_smoke:
        _live_smoke(load_config(root))
        return

    suites = (("Standard", "conversations.json"), ("Long-Context Stress", "advanced_long_context.json"))
    for label, filename in suites:
        conversations = load_conversations(root / "lab/raw-data" / filename)
        rows = []
        for name, agent_type in (("Baseline", BaselineAgent), ("Advanced", AdvancedAgent)):
            with tempfile.TemporaryDirectory(prefix="memory-lab-") as temporary:
                isolated = load_config(Path(temporary))
                isolated = replace(isolated, state_dir=Path(temporary) / "run")
                agent = agent_type(isolated, force_offline=True)
                rows.append(run_agent_benchmark(name, agent, conversations, isolated))
                if options.compare_compaction and filename == "advanced_long_context.json" and name == "Advanced":
                    control = replace(isolated, state_dir=Path(temporary) / "control", compact_threshold_tokens=10**9)
                    uncompacted = AdvancedAgent(control, force_offline=True)
                    rows.append(run_agent_benchmark("Advanced (compact disabled)", uncompacted, conversations, control))
        print(f"\n## {label}\n\n{format_rows(rows)}")


if __name__ == "__main__":
    main()