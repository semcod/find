"""Versioned, inspectable intent vocabulary and a closed read-only query DSL.

The vocabulary maps PL/EN descriptions to capabilities, never repository names.
It is a deterministic semantic projection, not an unrestricted NL compiler.
"""

import re
import shlex
from dataclasses import asdict, dataclass

from .query import fold

VERSION = "intent-vocabulary/v1"
# Every group must match. These rules describe capabilities, independently of
# repository identity. Explicit contracts can add other canonical capability IDs.
VOCABULARY = {
    "nl-to-dsl": {
        "label": "Natural language to structured DSL",
        "groups": [r"\b(natural\s+language|nlp|nl|opis\w*|jezyk\w*\s+natural\w*|business\s+intent)",
                   r"\b(dsl|workflow|deklarac\w*)",
                   r"\b(compil\w*|translat\w*|transform\w*|convert\w*|generat\w*|przetwarz\w*|przekszt\w*|tlumacz\w*)"],
        "inputs": ["natural-language"], "outputs": ["dsl"],
    },
    "code-to-schema": {
        "label": "Code to schemas, API contracts and architecture graph",
        "groups": [r"\b(code|python\w*|kod\w*|ast)\b",
                   r"\b(schema\w*|schemat\w*|cqrs|kontrakt\w*|contracts?|call\s+graph|graf\w*)",
                   r"\b(extract\w*|analy\w*|transform\w*|convert\w*|generat\w*|wydob\w*|przekszt\w*|analiz\w*)"],
        "inputs": ["source-code"], "outputs": ["schema", "architecture-graph"],
    },
    "intent-contracts": {
        "label": "Declare and validate code intent contracts",
        "groups": [r"\b(intent\w*|intenc\w*)", r"\b(contract\w*|kontrakt\w*)"],
        "inputs": ["source-code", "intent-contract"], "outputs": ["findings"],
    },
    "failure-analysis": {
        "label": "Learn from recurring failures and tool outcomes",
        "groups": [r"\b(fail\w*|bled\w*|blad\w*|awari\w*|uster\w*)",
                   r"\b(recurr\w*|repeat\w*|pattern\w*|powtar\w*|wzorc\w*|learn\w*|uczac\w*|uczen\w*)",
                   r"\b(detect\w*|analy\w*|learn\w*|wykryw\w*|analiz\w*|uczen\w*)"],
        "inputs": ["events", "test-results"], "outputs": ["improvement-proposals"],
    },
    "dsl-comparison": {
        "label": "Compare DSLs and find composition opportunities",
        "groups": [r"\b(dsl|manifest\w*)", r"\b(compar\w*|porown\w*|complement\w*|komplement\w*|overlap\w*)"],
        "inputs": ["dsl-manifest"], "outputs": ["compatibility-report"],
    },
    "data-comparison": {
        "label": "Compare observations while preserving evidence",
        "groups": [r"\b(data|dany\w*|facts?|observation\w*|obserwac\w*)",
                   r"\b(compar\w*|porown\w*)"],
        "inputs": ["observations"], "outputs": ["differences"],
    },
    "documentation-generation": {
        "label": "Generate documentation from source code",
        "groups": [r"\b(documen\w*|dokument\w*)", r"\b(gener\w*|tworz\w*)"],
        "inputs": ["source-code"], "outputs": ["documentation"],
    },
}


def concepts(text):
    normalized = fold(text)
    return sorted(key for key, spec in VOCABULARY.items()
                  if all(re.search(pattern, normalized) for pattern in spec["groups"]))


@dataclass
class IntentQuery:
    capabilities: tuple = ()
    project: str = "*"
    org: str = "*"
    input: str = ""
    output: str = ""
    effect: str = ""
    limit: int = 5
    mode: str = "dsl"

    def dsl(self):
        fields = {"capability": ",".join(self.capabilities), "project": self.project,
                  "org": self.org, "input": self.input, "output": self.output,
                  "effect": self.effect, "limit": str(self.limit)}
        return " ".join(k + ":" + shlex.quote(v) for k, v in fields.items() if v not in ("", "*"))

    def to_dict(self):
        return {"schema": "subactor.search/intent-query/v1", **asdict(self)}


def compile_intent(text, mode="auto"):
    if not isinstance(text, str) or not text.strip() or len(text) > 2000:
        raise ValueError("Zapytanie intencji musi mieć 1..2000 znaków.")
    if mode not in {"auto", "nl", "dsl"}:
        raise ValueError("mode = auto|nl|dsl")
    query = IntentQuery()
    is_dsl = mode == "dsl" or (mode == "auto" and re.match(r"^\s*\w+:", text))
    if is_dsl:
        seen = set()
        for token in shlex.split(text):
            key, sep, value = token.partition(":")
            if not sep or key not in {"capability", "project", "org", "input", "output", "effect", "limit"}:
                raise ValueError("Intent DSL: capability:, project:, org:, input:, output:, effect:, limit:.")
            if key in seen or not value:
                raise ValueError("Puste lub powtórzone pole: " + key)
            seen.add(key)
            if key == "capability":
                values = value.split(",")
                if len(values) > 8 or any(not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,99}", v) for v in values):
                    raise ValueError("Nieprawidłowe identyfikatory capability.")
                query.capabilities = tuple(sorted(set(values)))
            elif key == "limit":
                if not value.isdigit() or not 1 <= int(value) <= 20:
                    raise ValueError("limit = 1..20")
                query.limit = int(value)
            else:
                if len(value) > 200 or not re.fullmatch(r"[\w.*?/-]+", value):
                    raise ValueError("Nieprawidłowy filtr: " + key)
                setattr(query, key, value)
    else:
        normalized = fold(text)
        # A broad goal can be recognized; qualifiers that would change its
        # meaning must never silently become an unfiltered positive query.
        if re.search(r"\b(nie|bez|not|without|except|offline|online|only|tylko)\b", normalized):
            raise ValueError("Ograniczenia NL wymagają jawnego DSL (np. effect:none); nie pomijam ich.")
        explicit = re.findall(r"(?<![\w/])[\w.-]+/[\w.*?-]+", text)
        if len(set(explicit)) > 1:
            raise ValueError("Użyj org: lub project: dla zakresu wielu repozytoriów.")
        if explicit:
            query.project = explicit[0]
            normalized = normalized.replace(fold(explicit[0]), " ")
        query.capabilities = tuple(concepts(normalized))
        query.mode = "nl"
    if not query.capabilities:
        raise ValueError("Nie rozpoznano wspieranej intencji. Zobacz intent-schema lub podaj capability:.")
    return query


def intent_schema():
    return {"schema": "subactor.search/intent-schema/v1", "vocabulary": VERSION,
            "fields": ["capability", "project", "org", "input", "output", "effect", "limit"],
            "capabilities": VOCABULARY, "authority": "retrieval_only",
            "semantics": "All requested capabilities and explicit filters must match one evidence record.",
            "nl_scope": "Controlled PL/EN capability descriptions; use DSL for strict constraints."}
