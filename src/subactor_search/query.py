"""Search DSL v1 and explicit Polish/English NL normalization."""

import re
import shlex
import unicodedata
from dataclasses import asdict, dataclass

from . import ask_profile

TOPICS = {
    "tasks": "IN_PROGRESS BLOCKED PLAN",
    "overview": "description overview purpose summary architecture",
    "stack": "dependencies python javascript typescript rust framework stack technology scripts name engines",
    "install": "install installation instalacja usage quickstart uruchomienie setup",
    "tests": "test tests pytest unittest testql coverage",
    "dependencies": "dependencies requires requirements depends",
    "api": "endpoint route api command cli",
    "config": "configuration konfiguracja environment settings config",
    "architecture": "architecture architektura components modules workflow",
}
TOPIC_WORDS = {
    "tasks": ("zadan", "zadani", "ticket", "task"),
    "overview": ("czym", "sluzy", "robi", "purpose", "about"),
    "stack": ("technolog", "jezyk", "stack", "framework", "napisany", "napisana", "napisane", "napisano"),
    "install": ("uruchom", "instal", "start", "run"),
    "tests": ("test", "testow", "sprawdzic", "coverage"),
    "dependencies": ("zalezn", "dependenc", "wymaga"),
    "api": ("api", "endpoint", "komend", "command"),
    "config": ("konfigur", "ustawien", "config", "environment"),
    "architecture": ("architektur", "architectur"),
}
STOP = set("a an the and or of for to in is are do does how what which where "
           "w z ze na do od o i oraz czy jak jakie jaki jaka ktore ktory ktora "
           "projekt projekty projektu projektow ma maja jest sa sie tego tym "
           "pokaz znajdz powiedz prosze uzywa uzywaja using uses use project projects "
           "jakiej jakich jakiego czym sluzy opis opisz napisany napisano ten ta to gdzie "
           "aktualne aktualnych biezace biezacych obecne current active teraz "
           "ktorych ktorym ktorego ktorej ktorymi "
           "wszystkie wszystkich wszystko wszystkim caly cala cale "
           "umieja potrafia umie potrafi mozna moga moze "
           "znalezienia szukania znalezc szukaj szukanie "
           "wykonania zrobienia zrobic zrob zadania celu aby zeby by "
           "systemie systemu system "
           "itd itp np "
           "pod przez we przy dla nad "
           "albo lub ani "
           "kazdy kazda kazde kazdego kazdej "
           "all find look looking can able could would should".split())


# Ordinary query vocabulary must not turn into an implicit repository scope.
# These names remain addressable through owner/repository or project: DSL.
GENERIC_ALIASES = STOP | set(TOPICS) | {
    "dsl", "nl", "nlp", "llm", "api", "cli", "mcp", "http", "json", "yaml",
    "python", "javascript", "typescript", "rust", "sql", "sqlite", "code",
    "docs", "documentation", "search", "test", "tests", "data", "schema",
    "shell", "terminal", "agent", "agents", "session", "sessions", "pc",
    "desktop", "bot", "drive", "driver", "tools", "tool", "client", "clients",
    "quality", "report", "runtime", "core", "backend", "contract", "contracts",
    "deployment", "deploy", "intent", "goal", "costs", "shared", "edge",
    "rebuild", "regres", "inspect", "performance", "modularity", "priority",
    "status", "merge", "logs", "offer", "brand", "skills", "mobile", "www",
    "examples", "scripts", "app", "web",
}


def _matches_topic_prefix(word: str, prefixes: tuple[str, ...]) -> bool:
    if "_" in word:
        return False
    for p in prefixes:
        if p == "run":
            if word in {"run", "runs", "running"}:
                return True
        elif word.startswith(p):
            return True
    return False


def fold(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower().replace("ł", "l"))
                   if not unicodedata.combining(c))


@dataclass
class Query:
    project: str = "*"
    org: str = "*"
    lang: str = ""
    kind: str = ""
    topic: str = ""
    text: str = ""
    limit: int = 8
    group: str = ""
    mode: str = "dsl"

    def to_dict(self):
        return {"schema": "subactor.search/query/v1", **asdict(self)}

    def dsl(self):
        pairs = [(k, str(v)) for k, v in asdict(self).items()
                 if k != "mode" and v not in ("", "*")]
        return " ".join(k + ":" + shlex.quote(v) for k, v in pairs)


def parse_dsl(text):
    result, seen = Query(), set()
    for token in shlex.split(text):
        key, sep, value = token.partition(":")
        if not sep or key not in {"project", "org", "lang", "kind", "topic", "text", "limit", "group"}:
            raise ValueError("DSL: użyj project:, org:, lang:, kind:, topic:, text:, limit:, group:.")
        if not value or (key != "text" and key in seen):
            raise ValueError("DSL: puste lub powtórzone pole: " + key)
        seen.add(key)
        if key == "limit":
            if not value.isdigit() or not 1 <= int(value) <= 50:
                raise ValueError("DSL: limit musi być w zakresie 1..50.")
            value = int(value)
        elif key == "text":
            value = (result.text + " " + value).strip() if result.text else value
        setattr(result, key, value)
    if result.kind and result.kind not in {"docs", "config", "code", "analysis", "task"}:
        raise ValueError("DSL: kind = docs|config|code|analysis|task.")
    if result.topic and result.topic not in TOPICS:
        raise ValueError("DSL: nieznany topic.")
    if result.group and result.group not in {"project", "none"}:
        raise ValueError("DSL: group = project|none.")
    if result.topic == "tasks" and not result.kind:
        result.kind = "task"
    return result


def parse_nl(text, project_ids):
    normalized = fold(text)
    if re.search(r"\b(nie|bez|not|without|except)\b", normalized):
        raise ValueError("NL v1 nie interpretuje negacji. Zadaj pytanie o obecne dane lub użyj DSL.")
    query = Query(mode="nl")
    triggers = tuple(p for prefixes in TOPIC_WORDS.values() for p in prefixes)
    explicit = re.findall(r"(?<![\w/])[\w.-]+/[\w.*-]+", text)
    if explicit:
        if len(set(explicit)) > 1:
            raise ValueError("NL v1: jedno repo na pytanie; dla floty użyj org: w DSL.")
        query.project = explicit[0]
        normalized = normalized.replace(fold(explicit[0]), " ")
        if len(explicit) == 1 and "*" not in query.project:
            topic = ask_profile.resolve_topic(normalized)
            if topic in TOPICS:
                query.topic = topic
                query.kind = "task" if topic == "tasks" else ""
                return query
    else:
        matches = [p for p in project_ids
                   if fold(p.split("/", 1)[1]) not in GENERIC_ALIASES and re.search(
            r"(?<![\w-])" + re.escape(fold(p.split("/", 1)[1])) + r"(?![\w-])", normalized)]
        if len(matches) > 1:
            matched_aliases = {fold(p.split("/", 1)[1]) for p in matches}
            explicit_proj_ref = any(
                re.search(r"\b(?:projekt\w*|project\w*|repo\w*|w)\s+" + re.escape(alias) + r"(?![\w-])", normalized)
                for alias in matched_aliases
            )
            all_words = re.findall(r"[\w+#.-]+", normalized)
            non_project_words = [
                w for w in all_words
                if w not in STOP and w not in matched_aliases and not _matches_topic_prefix(w, triggers)
            ]
            if not explicit_proj_ref and (len(matched_aliases) > 1 or len(non_project_words) > 1):
                matches = []
            else:
                raise ValueError("Niejednoznaczny projekt: " + ", ".join(matches[:8]) + ". Podaj owner/repo.")
        if matches:
            query.project = matches[0]
            normalized = normalized.replace(fold(matches[0].split("/", 1)[1]), " ")
    topic_normalized = re.sub(r"\b(wykonan\w*|cel\w*|tak\w*|dan\w*|zrobion\w*)\s+zadan\w*\b", " ", normalized)
    words = re.findall(r"[\w+#.-]+", normalized)
    topic_words = re.findall(r"[\w+#.-]+", topic_normalized)
    for topic, prefixes in TOPIC_WORDS.items():
        if any(_matches_topic_prefix(word, prefixes) for word in topic_words):
            query.topic = topic
            break
    # A topic is a convenience filter; meaningful terms beyond its trigger are retained.
    terms = [w for w in words if w not in STOP and not _matches_topic_prefix(w, triggers)]
    if query.topic == "overview" and query.project != "*":
        terms = []
    query.text = " ".join(terms[:24])
    if query.topic == "tasks":
        query.kind = "task"
    if not query.topic and not query.text and query.project == "*":
        raise ValueError("Podaj nazwę projektu albo temat wyszukiwania.")
    return query


def compile_query(text, project_ids, mode="auto"):
    if not isinstance(text, str) or not text.strip() or len(text) > 2000:
        raise ValueError("Zapytanie musi mieć 1..2000 znaków.")
    if mode not in {"auto", "nl", "dsl"}:
        raise ValueError("mode = auto|nl|dsl")
    is_dsl = mode == "dsl" or (mode == "auto" and re.match(r"^\s*\w+:", text))
    return parse_dsl(text) if is_dsl else parse_nl(text, project_ids)


SYNONYMS = {
    "dokumentacje": ["documentation", "docs"], "dokumentacji": ["documentation", "docs"],
    "generowanie": ["generation", "generator"], "generuje": ["generate", "generator"],
    "wyszukiwanie": ["search"], "uwierzytelnianie": ["authentication", "auth"],
    "logowanie": ["login", "authentication"], "baza": ["database"], "bazy": ["database"],
    # Desktop / Window / GUI
    "pulpit": ["desktop", "gui", "display"], "pulpitu": ["desktop", "gui", "display"],
    "okno": ["window", "gui"], "okna": ["window", "windows", "gui"], "okien": ["window", "windows"],
    "ekran": ["screen", "display"], "ekranu": ["screen", "display"],
    "desktop": ["desktop", "gui", "window", "pulpit"],
    # Control / Automation / Driver
    "kontrolowac": ["control", "driver", "manage", "inject", "controller"],
    "kontrola": ["control", "controller", "management"],
    "kontrolowanie": ["control", "controlling", "automation"],
    "sterowanie": ["control", "driver", "drive", "inject"],
    "sterowac": ["control", "driver", "drive"],
    "zarzadzanie": ["manage", "management", "orchestration"],
    "orkiestracja": ["orchestration", "orchestrator", "orchestrate", "dispatch", "schedule"],
    "orkiestrowac": ["orchestrate", "orchestration", "orchestrator", "dispatch", "schedule"],
    "orchestration": ["orchestration", "orchestrator", "orchestrate", "orkiestracja", "dispatch"],
    "analiza": ["analysis", "analyze", "analyzer", "analiza"],
    "analizowac": ["analyze", "analysis", "analyzer", "inspect", "scan"],
    "ticket": ["ticket", "tickets", "task", "tasks", "planfile", "backlog"],
    "tickety": ["tickets", "ticket", "tasks", "task", "planfile", "backlog"],
    "ticketow": ["tickets", "ticket", "tasks", "task", "planfile", "backlog"],
    "backlog": ["backlog", "queue", "planfile", "tickets", "sprint"],
    "kolejka": ["queue", "backlog", "dispatch", "schedule"],
    "automatyzacja": ["automation", "automate", "autonomous"],
    "automatyzowac": ["automate", "automation", "autonomous"],
    "autonomicznie": ["autonomous", "autonomy", "automated", "automation"],
    "autonomiczny": ["autonomous", "autonomy", "automated", "automation"],
    "cykliczny": ["cyclic", "periodic", "cron", "interval", "loop"],
    "cyklicznie": ["periodic", "interval", "loop", "cron"],
    "control": ["control", "driver", "manage", "inject", "kontrola"],
    # Terminal / Shell / Session / Tabs
    "terminal": ["terminal", "console", "pty", "tty", "shell"],
    "terminala": ["terminal", "console", "pty", "tty", "shell"],
    "terminale": ["terminal", "console", "pty", "tty", "shell"],
    "terminali": ["terminal", "console", "pty", "tty", "shell"],
    "konsola": ["console", "terminal", "cli"],
    "konsole": ["console", "terminal", "cli"],
    "sesja": ["session", "repl"], "sesje": ["session", "sessions", "repl"],
    "sesji": ["session", "sessions", "repl"],
    "karta": ["tab"], "karty": ["tabs"], "kart": ["tabs"],
    "taby": ["tab", "tabs"], "tabow": ["tab", "tabs"],
    # Response / Reply / Waiting
    "odpowiedz": ["reply", "response", "answer"], "odpowiedzi": ["reply", "response", "answer"],
    "odpowiadac": ["reply", "respond"], "odpowiadanie": ["reply", "respond", "responding"],
    "czekanie": ["wait", "waiting"], "oczekujace": ["waiting", "pending", "idle"],
    "oczekujacych": ["waiting", "pending", "idle"], "oczekuje": ["waiting", "pending", "wait"],
    "oczekuja": ["waiting", "pending", "wait"],
    "reply": ["reply", "response", "answer"], "response": ["response", "reply", "answer"],
    # Keyboard / Input / Mouse
    "klawiatura": ["keyboard", "keys", "input"], "klawiatury": ["keyboard", "keys", "input"],
    "pisanie": ["type", "typing", "inject", "input"], "wpisywanie": ["type", "typing", "inject", "input"],
    "wpisac": ["type", "inject", "write"], "napisac": ["type", "inject", "write"],
    "napisanie": ["type", "inject", "write"], "mysz": ["mouse", "cursor", "click"],
    # Process / Monitor / Inspect / Scanner
    "proces": ["process", "pid"], "procesy": ["process", "processes", "pid"],
    "procesow": ["processes", "pid"],
    "sprawdzanie": ["check", "monitor", "watch", "inspect", "scan"],
    "sprawdzic": ["check", "inspect", "scan"],
    "monitorowanie": ["monitor", "watch", "observe", "scan"],
    "sledzenie": ["track", "watch", "monitor"],
    "wyszukiwarka": ["search", "finder", "query"], "wyszukiwarke": ["search", "finder"],
    # Package / Tool
    "paczka": ["package", "module", "library"], "paczki": ["package", "packages", "module"],
    "paczke": ["package", "module"], "narzedzie": ["tool", "utility"],
    "narzedzia": ["tool", "tools", "utilities"],
    # Ecosystem drivers & clients
    "tillm": ["tillm", "shell", "terminal", "client", "agent", "driver"],
    "gillm": ["gillm", "gui", "desktop", "window", "automation"],
    "hillm": ["hillm", "hardware", "device", "input", "mouse", "keyboard"],
    "shell": ["shell", "terminal", "console", "pty", "tty", "bash"],
    "klient": ["client", "agent", "session", "llm"],
    "klienta": ["client", "agent", "session"],
    "klientow": ["clients", "agents", "sessions"],
    "klienty": ["clients", "agents", "sessions"],
    "sterownik": ["driver", "controller", "control"],
    "sterowniki": ["drivers", "controllers", "control"],
    "driver": ["driver", "controller", "control", "drive"],
    "drives": ["driver", "drive", "control"],
    # Git / Forge / Sync / Credentials
    "synchronizacja": ["sync", "synchronization", "mirror", "replicate"],
    "synchronizowac": ["sync", "synchronize", "mirror", "replicate"],
    "repozytorium": ["repository", "repo", "git"],
    "repozytoria": ["repositories", "repos", "git"],
    "repozytoriow": ["repositories", "repos", "git"],
    "migracja": ["migration", "migrate", "transfer", "move"],
    "klucze": ["keys", "tokens", "credentials", "secrets", "lockerless"],
    "klucz": ["key", "token", "credential", "secret"],
}


# Only expand measurement vocabulary after a natural-language query misses.
# Literal DSL terms and the ordinary first pass must retain their exact meaning.
_MEASUREMENTS = {
    "benchmark": ("benchmarks",), "benchmarku": ("benchmark", "benchmarks"),
    "benchmarki": ("benchmark", "benchmarks"), "benchmarkow": ("benchmark", "benchmarks"),
    "mierzyc": ("measure", "measurement", "measurements"),
    "pomiar": ("measurement",), "pomiary": ("measurements",),
    "wydajnosc": ("performance",), "wydajnosci": ("performance",),
    "powtarzalnie": ("repeatable", "reproducible"), "poprawnosc": ("correctness",),
    "porownuje": ("compares", "comparison", "benchmark"),
    "porownanie": ("comparison", "benchmark"),
}
_MEASUREMENT_CONTEXT = {
    "modele": ("model", "models"), "modeli": ("model", "models"),
    "rejestru": ("registry",), "rejestr": ("registry",),
    "adresowanych": ("addressable",), "anomalii": ("anomaly", "anomalies"),
    "dopasowaniem": ("matcher", "matching"), "komponentow": ("components",),
    "wynikow": ("results",), "decyzyjnych": ("decision",),
    "kodu": ("code",), "generowania": ("generation", "generating"),
    "refaktoryzacji": ("refactoring", "refactor"),
}


def _word_clause(word, extra=()):
    choices = (word, *SYNONYMS.get(fold(word), ()), *extra)
    return "(" + " OR ".join('"' + w.replace('"', '""') + '"' for w in choices) + ")"


def fallback_expressions(query):
    """Try translated conjunctions before admitting partial matches."""
    words = re.findall(r"\w+", query.text)[:24]
    if len(words) < 2 or " OR " in query.text:
        return
    if query.mode == "nl" and any(w in _MEASUREMENTS for w in words):
        terms = [
            _word_clause(w, _MEASUREMENTS.get(w, _MEASUREMENT_CONTEXT.get(w, ())))
            for w in words if w not in {"chce", "szukam"}
        ]
        yield " AND ".join(terms)
        if len(terms) > 1:
            yield " OR ".join(terms)
    else:
        yield match_expression(query, relaxed=True)


def match_expression(query, relaxed=False):
    if not query.text and query.topic:
        return " OR ".join('"' + word + '"' for word in TOPICS[query.topic].split())
    if not query.text:
        return ""

    if " OR " in query.text:
        or_parts = [p.strip() for p in query.text.split(" OR ") if p.strip()]
        clause_terms = []
        for part in or_parts:
            sub_words = re.findall(r"\w+", part, re.UNICODE)[:12]
            sub_terms = [_word_clause(word) for word in sub_words]
            if sub_terms:
                clause_terms.append("(" + " AND ".join(sub_terms) + ")")
        if clause_terms:
            return " OR ".join(clause_terms)

    words = re.findall(r"\w+", query.text, re.UNICODE)[:24]
    terms = [_word_clause(word) for word in words]
    if not terms:
        if query.topic:
            return " OR ".join('"' + word + '"' for word in TOPICS[query.topic].split())
        return ""
    if relaxed:
        return " OR ".join(terms)
    return " AND ".join(terms)
