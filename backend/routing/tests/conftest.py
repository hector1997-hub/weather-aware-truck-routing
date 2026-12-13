"""Shared test doubles. No test may reach a real external API."""

import json
from collections.abc import Callable
from typing import Any

import pytest
import requests
from django.core.cache import cache


class FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.ok = 200 <= status_code < 400
        self.text = json.dumps(payload)

    def json(self) -> Any:
        return self._payload


class FakeSession:
    """Records calls and answers them with a handler(method, url, kwargs) -> FakeResponse."""

    def __init__(self, handler: Callable[[str, str, dict], FakeResponse]) -> None:
        self.handler = handler
        self.calls: list[tuple[str, str, dict]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((method, url, kwargs))
        return self.handler(method, url, kwargs)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Tests must not make real HTTP requests.")

    monkeypatch.setattr(requests.Session, "request", blocked)


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    cache.clear()
