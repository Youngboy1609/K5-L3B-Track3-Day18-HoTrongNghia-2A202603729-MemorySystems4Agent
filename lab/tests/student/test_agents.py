from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config
from memory_store import CompactMemoryManager, estimate_tokens


def make_config(tmp_path: Path):
    """TODO CP5: build an isolated config for tests."""

    # Hint:
    # - point `state_dir` into tmp_path
    # - reduce compact threshold so compaction happens quickly in tests
    config = load_config(tmp_path)
    config.state_dir = tmp_path / "state"
    config.state_dir.mkdir(parents=True, exist_ok=True)
    config.compact_threshold_tokens = 80
    config.compact_keep_messages = 2
    config.confidence_threshold = 0.7
    return config


def test_user_markdown_read_write_edit(tmp_path: Path) -> None:
    """TODO CP5: verify `User.md` can be created, updated, and edited."""

    store = AdvancedAgent(make_config(tmp_path), force_offline=True).profile_store
    assert store.read_text("n") == ""
    store.write_text("n", "Huế và Huế")
    assert store.edit_text("n", "Huế", "Đà Lạt")
    assert store.read_text("n") == "Đà Lạt và Huế"
    assert not store.edit_text("n", "missing", "x")


def test_compact_trigger(tmp_path: Path) -> None:
    """TODO CP5: verify long threads trigger compaction."""

    agent = AdvancedAgent(make_config(tmp_path), force_offline=True)
    for index in range(16):
        agent.reply("user", "long", "Bối cảnh kỹ thuật dài để compact. " * 10 + str(index))
    context = agent.compact_memory.context(("user", "long"))
    assert agent.compaction_count("long") > 0
    assert len(context["messages"]) <= 2
    assert context["summary"].strip()


def test_cross_session_recall(tmp_path: Path) -> None:
    """TODO CP5: verify advanced remembers across sessions and baseline does not."""

    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    baseline.reply("user", "old", "Mình tên là Nghĩa.")
    assert "nghĩa" not in baseline.reply("user", "new", "Mình tên gì?")["response"].casefold()
    advanced = AdvancedAgent(config, force_offline=True)
    advanced.reply("user", "old", "Mình tên là Nghĩa.")
    restarted = AdvancedAgent(config, force_offline=True)
    assert "nghĩa" in restarted.reply("user", "new", "Mình tên gì?")["response"].casefold()


def test_compact_reduces_prompt_load_on_long_thread(tmp_path: Path) -> None:
    """Compare prompt load against Baseline and Advanced with compact disabled."""

    config = make_config(tmp_path)
    baseline, advanced = BaselineAgent(config, force_offline=True), AdvancedAgent(config, force_offline=True)
    control = AdvancedAgent(
        replace(config, state_dir=tmp_path / "control", compact_threshold_tokens=10**9),
        force_offline=True,
    )
    for index in range(36):
        text = "Tin tức kỹ thuật và bối cảnh dài về một hệ thống phần mềm. " * 10 + str(index)
        baseline.reply("user", "long", text)
        advanced.reply("user", "long", text)
        control.reply("user", "long", text)
    assert advanced.compaction_count("long") > 0
    assert advanced.prompt_token_usage("long") < baseline.prompt_token_usage("long")
    assert advanced.prompt_token_usage("long") < control.prompt_token_usage("long")
    assert control.compaction_count("long") == 0


def test_confidence_threshold_filters_uncertain_facts(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    config.confidence_threshold = 0.7
    agent = AdvancedAgent(config, force_offline=True)
    agent.reply("user", "thread", "Mình có lẽ đang sống ở Tokyo.")
    assert "location" not in agent._read_facts("user")
    config.confidence_threshold = 0.3
    agent = AdvancedAgent(config, force_offline=True)
    agent.reply("user", "thread", "Mình có lẽ đang sống ở Tokyo.")
    assert agent._read_facts("user")["location"] == "Tokyo"


def test_memory_decay_and_refresh_are_deterministic(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta, timezone

    config = make_config(tmp_path)
    agent = AdvancedAgent(config, force_offline=True)
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    recent = (now - timedelta(days=29)).isoformat()
    old = (now - timedelta(days=31)).isoformat()
    monkeypatch.setenv("MEMORY_DECAY_DAYS", "0")
    monkeypatch.setattr(AdvancedAgent, "_now", staticmethod(lambda: now), raising=False)
    agent.profile_store.write_text("user", f"# User profile\n- favorite_drink: trà | updated={old}\n")
    assert agent._read_facts("user")["favorite_drink"] == "trà"
    monkeypatch.setenv("MEMORY_DECAY_DAYS", "30")
    agent.profile_store.write_text("user", f"# User profile\n- favorite_drink: trà | updated={recent}\n")
    assert agent._read_facts("user")["favorite_drink"] == "trà"
    agent.profile_store.write_text("user", f"# User profile\n- favorite_drink: trà | updated={old}\n")
    assert "favorite_drink" not in agent._read_facts("user")
    agent.reply("user", "thread", "Đồ uống yêu thích của mình là trà.")
    restarted = AdvancedAgent(config, force_offline=True)
    assert "là trà." in restarted.reply("user", "recall", "Đồ uống yêu thích của mình là gì?")["response"]


def test_same_thread_label_and_similar_profile_ids_are_isolated(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    for agent_type in (BaselineAgent, AdvancedAgent):
        agent = agent_type(config, force_offline=True)
        agent.reply("user a", "shared", "Mình tên là Ngọc An.")
        answer = agent.reply("user_a", "shared", "Mình tên gì?")["response"]
        assert "Ngọc An" not in answer
        agent.reply("user_a", "shared", "Mình tên là Mai Chi.")
        assert "Ngọc An" in agent.reply("user a", "shared", "Mình tên gì?")["response"]


def test_summary_stays_bounded_after_repeated_compaction() -> None:
    memory = CompactMemoryManager(threshold_tokens=80, keep_messages=2)
    memory.append("long", "user", "Mình tên là Ngọc An.")
    messages = [f"Ghi chú {index}. " * 40 for index in range(25)]
    for message in messages:
        memory.append("long", "user", message)
    context = memory.context("long")
    assert len(context["messages"]) == 2
    assert [item["content"] for item in context["messages"]] == messages[-2:]
    assert "Ngọc An" in context["summary"]
    assert estimate_tokens(context["summary"]) <= 80


def test_compound_recall_and_correction_with_unlisted_place(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    agent = AdvancedAgent(config, force_offline=True)
    agent.reply("user", "learn", "Mình tên là Gia Hân, hiện ở Bảo Lộc và đang làm kỹ sư âm thanh.")
    agent.reply("user", "learn", "Mình không còn ở Bảo Lộc, giờ mình sống ở Sa Đéc.")
    agent.reply("user", "learn", "Đồ uống yêu thích là trà sen. Món ăn yêu thích là bánh cuốn.")
    agent.reply("user", "learn", "Nhắc lại đồ uống yêu thích của mình là gì.")
    agent.reply("user", "learn", "Mình nuôi một bé vẹt tên Mít. Mình có thể hỏi lại về nơi ở sau.")
    restarted = AdvancedAgent(config, force_offline=True)
    answer = restarted.reply(
        "user", "recall", "Mình còn ở Sa Đéc không, mình làm nghề gì, thích đồ uống và món ăn nào, nuôi con gì?"
    )["response"]
    for expected in ("Sa Đéc", "kỹ sư âm thanh", "trà sen", "bánh cuốn", "vẹt"):
        assert expected in answer
    assert "Bảo Lộc" not in answer
