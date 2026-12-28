"""Loading a story's model while the player is reading. #2369.

The host drops a model that has been idle, and the next call loads it again: 42 s was
measured, with nothing on the page to say why. So the page asks for the load when a story is
opened and when somebody starts to type, and `loading` is what it shows meanwhile.
"""

from __future__ import annotations

import json
import threading
import urllib.request
from collections.abc import Iterable

from combat_engine.story import llm

#: The models being loaded now, by host and name. One load each, however many ask.
_LOADING: set[tuple[str, str]] = set()
_LOCK = threading.Lock()


def _key(role: llm.Role) -> tuple[str, str]:
    return role.base_url.rstrip("/"), role.model


def _resident(role: llm.Role) -> bool:
    """The host has it in memory already. Raises when nobody answers."""
    with urllib.request.urlopen(f"{_key(role)[0]}/api/ps", timeout=5) as fh:
        return role.model in {str(m.get("model", "")) for m in json.loads(fh.read())["models"]}


def _load(role: llm.Role) -> None:
    key = _key(role)
    try:
        if not _resident(role):
            with _LOCK:
                _LOADING.add(key)
            llm.warm(role)
    except (llm.NoModel, OSError, ValueError, KeyError):
        pass  # The story's own first call says what is wrong, where it can be answered.
    finally:
        with _LOCK:
            _LOADING.discard(key)
            _ASKED.discard(key)


#: Asked about and not finished: looking counts, or two at once would both load it.
_ASKED: set[tuple[str, str]] = set()


def wake(roles: Iterable[llm.Role]) -> None:
    """Load each model that is not loaded, in the background. Returns at once."""
    for role in {_key(r): r for r in roles if r.local}.values():
        with _LOCK:
            if _key(role) in _ASKED:
                continue
            _ASKED.add(_key(role))
        threading.Thread(target=_load, args=(role,), daemon=True).start()


def loading(roles: Iterable[llm.Role]) -> bool:
    with _LOCK:
        return any(_key(role) in _LOADING for role in roles)
