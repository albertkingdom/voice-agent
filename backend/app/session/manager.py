import uuid
from dataclasses import dataclass, field

MAX_HISTORY_TURNS = 20


@dataclass
class ConversationTurn:
    role: str  # "user" | "assistant"
    content: str


@dataclass
class VoiceSession:
    session_id: str
    provider_id: str
    history: list[ConversationTurn] = field(default_factory=list)

    def add_turn(self, role: str, content: str) -> None:
        self.history.append(ConversationTurn(role=role, content=content))
        # Truncate oldest turns if over limit
        if len(self.history) > MAX_HISTORY_TURNS * 2:
            self.history = self.history[-(MAX_HISTORY_TURNS * 2):]

    def history_dicts(self) -> list[dict]:
        return [{"role": t.role, "content": t.content} for t in self.history]


class SessionManager:
    def __init__(self) -> None:
        self._sessions: dict[str, VoiceSession] = {}

    def create(self, provider_id: str) -> VoiceSession:
        session_id = str(uuid.uuid4())
        session = VoiceSession(session_id=session_id, provider_id=provider_id)
        self._sessions[session_id] = session
        return session

    def get(self, session_id: str) -> VoiceSession | None:
        return self._sessions.get(session_id)

    def remove(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)


session_manager = SessionManager()
