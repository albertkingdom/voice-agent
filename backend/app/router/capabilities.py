from dataclasses import dataclass


@dataclass
class RequiredCapabilities:
    tool_call: bool = False

    def as_frozenset(self) -> frozenset[str]:
        from app.providers.base import Capability

        caps: set[str] = set()
        if self.tool_call:
            caps.add(Capability.TOOL_CALL)
        return frozenset(caps)
