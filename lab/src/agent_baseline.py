from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from config import LabConfig, load_config
from memory_store import ThreadKey, estimate_tokens, extract_profile_updates, recall_response
from model_provider import build_chat_model, input_tokens_from_usage, message_text


@dataclass
class SessionState:
    messages: list[dict[str, str]] = field(default_factory=list)
    token_usage: int = 0
    prompt_tokens_processed: int = 0


class BaselineAgent:
    """Keep within-session history only."""

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.sessions: dict[ThreadKey, SessionState] = {}
        self.langchain_agent = self._maybe_build_langchain_agent()

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        key = (user_id, thread_id)
        if self.langchain_agent is not None:
            return self._reply_live(key, message)
        return self._reply_offline(key, message)

    def token_usage(self, thread_id: str) -> int:
        return sum(state.token_usage for key, state in self.sessions.items() if key[1] == thread_id)

    def prompt_token_usage(self, thread_id: str) -> int:
        return sum(state.prompt_tokens_processed for key, state in self.sessions.items() if key[1] == thread_id)

    def compaction_count(self, thread_id: str) -> int:
        return 0

    def memory_file_size(self, user_id: str) -> int:
        return 0

    def _reply_offline(self, thread_id: ThreadKey, message: str) -> dict[str, Any]:
        state = self.sessions.setdefault(thread_id, SessionState())
        prompt_tokens = sum(estimate_tokens(item["content"]) for item in state.messages) + estimate_tokens(message)
        facts = {}
        for item in state.messages:
            if item["role"] == "user":
                facts.update(extract_profile_updates(item["content"]))
        facts.update(extract_profile_updates(message))
        answer = recall_response(facts, message) or "Mình đã ghi nhận thông tin."
        self._record_turn(state, message, answer, prompt_tokens)
        return {"response": answer, "prompt_tokens": prompt_tokens, "mode": "offline"}

    def _reply_live(self, thread_id: ThreadKey, message: str) -> dict[str, Any]:
        state = self.sessions.setdefault(thread_id, SessionState())
        prompt = [(item["role"], item["content"]) for item in state.messages] + [("user", message)]
        result = self.langchain_agent.invoke(prompt)
        answer = message_text(result)
        provider_input = input_tokens_from_usage([result])
        prompt_tokens = provider_input if provider_input is not None else sum(estimate_tokens(text) for _, text in prompt)
        self._record_turn(state, message, answer, prompt_tokens)
        return {
            "response": answer,
            "prompt_tokens": prompt_tokens,
            "mode": "live",
            "provider_input_tokens": provider_input,
            "provider_output_tokens": (getattr(result, "usage_metadata", None) or {}).get("output_tokens"),
        }

    @staticmethod
    def _record_turn(state: SessionState, message: str, answer: str, prompt_tokens: int) -> None:
        state.prompt_tokens_processed += prompt_tokens
        state.token_usage += estimate_tokens(message) + estimate_tokens(answer)
        state.messages.extend([{"role": "user", "content": message}, {"role": "assistant", "content": answer}])

    def _maybe_build_langchain_agent(self):
        if self.config.live_mode and not self.force_offline:
            return build_chat_model(self.config.model)