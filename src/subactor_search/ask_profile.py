"""Small ApiFit profile for the topic portion of a scoped project query."""

from functools import lru_cache

PHRASES = {
    "tasks": (
        ["pokaż zadania", "pokaż zadania w", "lista zadań dla"],
        ["show tasks in", "list tasks for"],
    ),
    "overview": (["co robi", "do czego służy"], ["what is", "describe"]),
    "dependencies": (
        ["pokaż zależności", "jakie zależności ma"],
        ["show dependencies of", "list dependencies for"],
    ),
    "tests": (["pokaż testy w", "jak sprawdzić"], ["show tests in", "how to test"]),
}


def profile():
    """Only expose fixed topic filters. The host resolves the repository separately."""
    return {
        "schema": "wellmanifest.api-registry/v1",
        "version": "1.0.0",
        "services": [{"id": "find", "name": "Semcod Find", "protocol": "cli"}],
        "endpoints": [
            {
                "id": "find." + topic,
                "service": "find",
                "protocol": "cli",
                "title": topic,
                "readOnly": True,
                "cli": {
                    "binary": "subactor-search",
                    "commandTemplate": "subactor-search ask topic:" + topic,
                },
                "nlIntents": [
                    {"lang": "pl", "phrases": pl},
                    {"lang": "en", "phrases": en},
                ],
            }
            for topic, (pl, en) in PHRASES.items()
        ],
    }


@lru_cache(maxsize=1)
def _library():
    """Defer the optional runtime dependency until a scoped NL query arrives."""
    try:
        from apifit.ask import ask
    except ModuleNotFoundError as exc:
        if exc.name not in ("apifit", "apifit.ask"):
            raise
        return None
    from apifit import Incompatible

    return ask, Incompatible


def resolve_topic(text):
    """Match one exact PL/EN topic with ApiFit, leaving free text to the native parser."""
    library = _library()
    if library is None:
        return None
    ask, incompatible = library
    try:
        result = ask(text, profile())
    except incompatible:
        return None
    if result.get("schema") != "apifit/ask/v1" or result.get("executed") is not False:
        return None
    for topic in PHRASES:
        if result.get("operation") == "find." + topic and result.get("argv") == [
            "subactor-search",
            "ask",
            "topic:" + topic,
        ]:
            return topic
    return None
