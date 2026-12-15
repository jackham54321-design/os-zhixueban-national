from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class ModelRequest:
    purpose: str
    prompt_version: str
    input_text: str
    # Optional internal callback; it is never part of the provider payload.
    on_dispatch: Callable[[], None] | None = field(default=None, repr=False, compare=False)
    before_dispatch: Callable[[], None] | None = field(default=None, repr=False, compare=False)
    image: str | None = field(default=None, repr=False)
    reading: bool = False


@dataclass(frozen=True)
class ModelResponse:
    text: str
    citations: tuple[str, ...]
    no_hit: bool
    provider: str = ""
    model_name: str = ""
    thinking_enabled: bool = False
    reasoning_text: str | None = None
    usage: dict[str, int] = field(default_factory=dict)
    finish_reason: str = ""
    request_id: str | None = None


class ModelGateway(Protocol):
    def generate(self, request: ModelRequest) -> ModelResponse: ...


class DisabledModelGateway:
    def generate(self, request: ModelRequest) -> ModelResponse:
        del request
        raise RuntimeError(
            "Model provider is disabled. Choose a provider and configure credentials locally."
        )
