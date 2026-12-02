from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from vi_text import find_known_locations, normalize_text, split_sentences


PROFILE_FIELDS = {
    "name": "Tên",
    "location": "Nơi ở hiện tại",
    "profession": "Nghề nghiệp hiện tại",
    "response_style": "Style trả lời mong muốn",
    "interests": "Mối quan tâm kỹ thuật",
    "favorite_drink": "Đồ uống yêu thích",
    "favorite_food": "Món ăn yêu thích",
    "pet": "Thú cưng",
}
ThreadKey = str | tuple[str, str]

_SUBJECT = r"(?:mình|tôi|em)"
_PATTERNS = {
    "name": rf"(?:{_SUBJECT}\s+tên(?:\s+là)?|tên\s+(?:của\s+)?{_SUBJECT}\s+là)\s+([^,;.!?]+)",
    "profession": (
        rf"(?:{_SUBJECT}\s+(?:đang\s+)?làm(?!\s+việc\b)|(?:và|hiện)\s+đang\s+làm(?!\s+việc\b)"
        r"|nghề(?: nghiệp)?(?: của mình| hiện tại| mới)?(?: thì)?\s+(?:vẫn\s+)?là"
        rf"|(?:giờ\s+)?{_SUBJECT}\s+(?:vừa\s+)?chuyển nghề sang|giờ\s+(?:{_SUBJECT}\s+)?chuyển sang)"
        r"\s+((?!(?:sống|ở|làm việc|học)\b)[^,;.!?]+)"
    ),
    "response_style": (
        rf"(?:{_SUBJECT}\s+(?:vẫn\s+)?muốn\s+(?:(?:bạn|style|kiểu|câu)\s+)?trả lời"
        rf"|hãy trả lời|{_SUBJECT}\s+thích cách giải thích)\s+([^.!?]+)"
    ),
    "interests": (
        rf"{_SUBJECT}\s+(?:đang\s+)?(?:quan tâm(?:\s+nhiều)?(?:\s+đến)?|thích tìm hiểu|đang học thêm về)"
        r"\s+([^.!?]+)"
    ),
    "favorite_drink": rf"(?:đồ uống yêu thích(?: của {_SUBJECT})? là|{_SUBJECT} (?:thích|vẫn) uống)\s+([^,;.!?]+)",
    "favorite_food": rf"(?:món ăn yêu thích(?: của {_SUBJECT})? là|{_SUBJECT} thích ăn)\s+([^,;.!?]+)",
    "pet": rf"{_SUBJECT}\s+(?:nuôi\s+(?:một\s+)?(?:(?:con|bé)\s+)?|có\s+(?:một\s+)?(?:con|bé)\s+)([^,;.!?]+)",
}
_LOCATION = re.compile(
    rf"(?:\b{_SUBJECT}\s+(?:(?:có lẽ|hình như|vẫn|đang|hiện(?: tại)?)\s+)*(?:sống\s+)?ở"
    r"|\b(?:hiện(?: tại)?|đang)\s+(?:sống\s+)?ở"
    r"|\bnơi ở(?: hiện tại)?\s+(?:là|đã cập nhật từ)|\bchuyển sang sống ở)"
    r"\s+([^,;.!?]+)",
    re.IGNORECASE,
)
_RECALL_FIELDS = {
    "name": r"\btên\b|\blà ai\b",
    "location": r"ở đâu|nơi ở|đang sống|\bcòn ở\b",
    "profession": r"\bnghề\b|làm gì|công việc hiện tại",
    "response_style": r"(?:style|kiểu|cách|phong cách)\s+(?:trả lời|giải thích)",
    "interests": r"quan tâm|sở thích kỹ thuật",
    "favorite_drink": r"đồ uống|thích uống",
    "favorite_food": r"món ăn|thích ăn",
    "pet": r"thú cưng|nuôi con gì",
}
_QUESTION = re.compile(r"\b(?:là gì|ở đâu|nghề gì|tên gì|như thế nào|phải không|nào)$")


def estimate_tokens(text: str) -> int:
    """Approximate one token per four characters, excluding outer whitespace."""
    return (len(text.strip()) + 3) // 4


@dataclass
class UserProfileStore:
    """Store one UTF-8 Markdown profile per user."""

    root_dir: Path

    def path_for(self, user_id: str) -> Path:
        if not user_id.strip() or re.search(r"[/\\:\x00-\x1f]", user_id) or ".." in user_id:
            raise ValueError("Unsafe user id")
        # Keep established lowercase paths. Hex encoding distinguishes all other IDs on Windows.
        reserved = re.fullmatch(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", user_id)
        simple = re.fullmatch(r"[a-z0-9_-][a-z0-9._-]*", user_id) and not user_id.endswith(".")
        folder = user_id if simple and not reserved else "~" + user_id.encode("utf-8").hex()
        if len(folder) > 255:
            raise ValueError("User id is too long")
        path = self.root_dir.resolve() / folder / "User.md"
        if path.resolve() != path:
            raise ValueError("Profile path must not use a symlink")
        return path

    def read_text(self, user_id: str) -> str:
        path = self.path_for(user_id)
        try:
            return path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return ""

    def write_text(self, user_id: str, content: str) -> Path:
        path = self.path_for(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as temporary:
            draft = Path(temporary.name)
            try:
                temporary.write(content)
                temporary.close()
                draft.replace(path)
            finally:
                draft.unlink(missing_ok=True)
        return path

    def edit_text(self, user_id: str, search_text: str, replacement: str) -> bool:
        content = self.read_text(user_id)
        if not search_text or search_text not in content:
            return False
        self.write_text(user_id, content.replace(search_text, replacement, 1))
        return True

    def file_size(self, user_id: str) -> int:
        try:
            return self.path_for(user_id).stat().st_size
        except FileNotFoundError:
            return 0


def extract_profile_updates(message: str) -> dict[str, str]:
    """Extract facts from affirmative sentences and explicit corrections."""
    updates = {}
    for sentence in split_sentences(message):
        folded = sentence.casefold().strip(" .!")
        if "?" in sentence or _QUESTION.search(folded) or folded.startswith(
            ("nhắc lại ", "hãy nhắc ", "bạn thử nhớ lại ", "nếu sau này ")
        ):
            continue
        if any(marker in folded for marker in ("chỉ là câu đùa", "chỉ là nơi", "đừng lấy", "ví dụ cũ")):
            continue
        place = _current_location(sentence)
        if place:
            updates["location"] = place
        for field_name, pattern in _PATTERNS.items():
            matches = list(re.finditer(pattern, sentence, re.IGNORECASE))
            if not matches:
                continue
            value = matches[-1].group(1).strip()
            value = re.split(r"\s+(?:chứ không|nhưng|như cũ|để dùng)\b", value, maxsplit=1, flags=re.IGNORECASE)[0]
            if field_name == "response_style":
                if value.casefold().startswith("còn "):
                    continue
                value = re.sub(r"\bngắn(?!\s+gọn)\b", "ngắn gọn", value, flags=re.IGNORECASE)
            if field_name == "pet":
                value = re.split(r"\s+tên\b", value, maxsplit=1, flags=re.IGNORECASE)[0]
            updates[field_name] = value
        if "interests" not in updates:
            interest = re.search(rf"{_SUBJECT}\s+(?:vẫn\s+)?thích\s+([^.!?]+)", sentence, re.IGNORECASE)
            if interest and "," in interest[1] and not any(
                key in updates for key in ("response_style", "favorite_drink", "favorite_food")
            ):
                updates["interests"] = interest[1].strip()
    return updates


def _current_location(sentence: str) -> str | None:
    for match in reversed(list(_LOCATION.finditer(sentence))):
        prefix = sentence[:match.start()].casefold()
        if re.search(r"(?:không(?: còn)?(?: sống)?|chứ không|lúc đầu mình nói)\s*$", prefix):
            continue
        value = re.split(
            r"\s+(?:chứ|và|để|nhưng|dù|trong|cho)\b", match[1], maxsplit=1, flags=re.IGNORECASE
        )[0].strip()
        if "cập nhật từ" in match[0].casefold() and re.search(r"\s+sang\s+", value, re.IGNORECASE):
            value = re.split(r"\s+sang\s+", value, maxsplit=1, flags=re.IGNORECASE)[1]
        known = find_known_locations(value)
        if known and known[0][1] == 0:
            return known[0][0]
        if re.fullmatch(r"(?:[A-ZÀ-ỸĐ][\w-]*)(?:\s+[A-ZÀ-ỸĐ][\w-]*){0,5}", value):
            return value
    return None


def recall_response(facts: dict[str, str], message: str) -> str | None:
    query = normalize_text(message).casefold()
    if "?" not in query and not any(term in query for term in ("nhắc", "tóm tắt", "là gì", "ở đâu")):
        return None
    answers = []
    for key, pattern in _RECALL_FIELDS.items():
        if re.search(pattern, query):
            label = PROFILE_FIELDS[key]
            answers.append(f"{label} của bạn là {facts[key]}." if key in facts else f"Mình chưa biết {label.lower()} của bạn.")
    return " ".join(answers) if answers else None


def summarize_messages(messages: list[dict[str, str]], max_items: int = 6) -> str:
    """Summarize user messages with a fixed allowance for facts and notes."""
    return _summarize(messages, "", 128, max_items)


def _summarize(messages: list[dict[str, str]], previous: str, token_limit: int, max_items: int) -> str:
    facts = {}
    notes = []
    for line in previous.splitlines():
        key, _, value = line.partition(": ")
        if key in PROFILE_FIELDS:
            facts[key] = value
        else:
            notes.append(line.removeprefix("- "))
    for message in messages:
        if message["role"] != "user":
            continue
        content = normalize_text(message["content"])
        if not content:
            continue
        updates = extract_profile_updates(content)
        facts.update(updates)
        if not updates:
            notes.append(content[:80].strip())

    lines = []
    remaining = token_limit * 4
    for key, value in facts.items():
        prefix = f"{key}: "
        # Reserve space across fields before spending the rest on recent notes.
        allowance = min(96, token_limit * 4 // len(facts), remaining)
        if allowance > len(prefix):
            line = prefix + value[:allowance - len(prefix)].strip()
            lines.append(line)
            remaining -= len(line) + 1
    if max_items > 0:
        for note in reversed(list(dict.fromkeys(notes))[-max_items:]):
            if remaining <= 3:
                break
            line = "- " + note[:remaining - 3].strip()
            lines.append(line)
            remaining -= len(line) + 1
    return "\n".join(lines)


@dataclass
class CompactMemoryManager:
    """Keep recent messages verbatim and summarize older context."""

    threshold_tokens: int
    keep_messages: int
    state: dict[ThreadKey, dict[str, object]] = field(default_factory=dict)

    def append(self, thread_id: ThreadKey, role: str, content: str) -> None:
        state = self.state.setdefault(thread_id, {"messages": [], "summary": "", "compactions": 0})
        messages = state["messages"]
        messages.append({"role": role, "content": content})
        keep = max(0, self.keep_messages)
        combined = "\n".join([state["summary"], *(item["content"] for item in messages)])
        if len(messages) > keep and estimate_tokens(combined) > self.threshold_tokens:
            split = len(messages) - keep
            budget = max(1, min(128, self.threshold_tokens // 3))
            state["summary"] = _summarize(messages[:split], state["summary"], budget, max_items=6)
            state["messages"] = messages[split:]
            state["compactions"] += 1

    def context(self, thread_id: ThreadKey) -> dict[str, object]:
        state = self.state.get(thread_id, {"messages": [], "summary": "", "compactions": 0})
        return {**state, "messages": [item.copy() for item in state["messages"]]}

    def compaction_count(self, thread_id: ThreadKey) -> int:
        return self.context(thread_id)["compactions"]
