"""Versioned, inspectable intent vocabulary and a closed read-only query DSL.

The vocabulary maps PL/EN descriptions to capabilities, never repository names.
It is a deterministic semantic projection, not an unrestricted NL compiler.
"""

import re
import shlex
from dataclasses import asdict, dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit

from .query import fold

VERSION = "intent-vocabulary/v3"
INTENT_URI = "search://intent/query"
QUERY_FIELDS = {"capability", "project", "org", "input", "output", "effect", "limit", "io", "text", "domain"}
# Every group must match. These rules describe capabilities, independently of
# repository identity. Explicit contracts can add other canonical capability IDs.
VOCABULARY = {
    "nl-to-dsl": {
        "label": "Natural language to structured DSL",
        "groups": [r"\b(natural\s+language|nlp|nl|opis\w*|jezyk\w*\s+natural\w*|business\s+intent)",
                   r"\b(dsl|workflow|deklarac\w*)",
                   r"\b(compil\w*|translat\w*|transform\w*|convert\w*|generat\w*|przetwarz\w*|przekszt\w*|(?:prze)?tlumacz\w*|zamien\w*|konwert\w*)"],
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


def lexical_terms(text):
    """Bounded exact tokens; hyphenated operation identities retain direction."""
    return tuple(sorted(set(re.findall(r"\w+(?:[.-]\w+)*", fold(text)))))


@dataclass
class IntentQuery:
    capabilities: tuple = ()
    project: str = "*"
    org: str = "*"
    domain: str = ""
    input: str = ""
    output: str = ""
    effect: str = ""
    io: str = "inferred"
    limit: int = 5
    text: str = ""
    mode: str = "dsl"

    def fields(self):
        fields = {"capability": ",".join(self.capabilities), "project": self.project,
                  "org": self.org, "domain": self.domain, "input": self.input, "output": self.output,
                  "effect": self.effect, "limit": str(self.limit)}
        if self.text:
            fields["text"] = self.text
        if self.io != "inferred":
            fields["io"] = self.io
        return {k: v for k, v in fields.items() if v not in ("", "*")}

    def dsl(self):
        return " ".join(k + ":" + shlex.quote(v) for k, v in self.fields().items())

    def uri(self):
        """Canonical read-only action URI; serialization grants no execution."""
        return INTENT_URI + "?" + urlencode(self.fields())

    def to_dict(self):
        return {"schema": "subactor.search/intent-query/v1", **asdict(self)}


def uri_fields(text):
    # Adopt the exact URI boundary of wellmanifest/nl-uri-dsl-llm at
    # 0b9f0f11647607b711ad248b978c13f95dbd33e2, not its semantic-v1 runtime.
    # urllib strips some control characters: reject before it can normalize.
    if any(ord(c) <= 32 or ord(c) >= 127 for c in text) or "#" in text:
        raise ValueError("URI wymaga kodowania parametrów i nie dopuszcza fragmentów.")
    if re.search(r"%(?![0-9A-Fa-f]{2})", text):
        raise ValueError("Nieprawidłowe kodowanie URI.")
    parsed = urlsplit(text)
    if (parsed.scheme, parsed.netloc, parsed.path) != ("search", "intent", "/query"):
        raise ValueError("Jedyna zarejestrowana operacja: " + INTENT_URI)
    return parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True,
                     max_num_fields=len(QUERY_FIELDS), encoding="utf-8", errors="strict")


def compile_intent(text, mode="auto"):
    is_uri = bool(isinstance(text, str) and mode != "nl"
                  and re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", text))
    max_length = 16000 if is_uri else 2000
    if not isinstance(text, str) or not text.strip() or len(text) > max_length:
        raise ValueError(f"Zapytanie intencji musi mieć 1..{max_length} znaków.")
    if mode not in {"auto", "nl", "dsl"}:
        raise ValueError("mode = auto|nl|dsl")
    query = IntentQuery()
    is_dsl = mode == "dsl" or (mode == "auto" and re.match(r"^\s*\w+:", text))
    if is_dsl or is_uri:
        seen = set()
        fields = uri_fields(text) if is_uri else [
            (token.partition(":")[0], token.partition(":")[2]) for token in shlex.split(text)]
        for key, value in fields:
            if key not in QUERY_FIELDS:
                raise ValueError("Intent DSL: capability:, project:, org:, domain:, input:, output:, effect:, limit:, io:, text:.")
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
            elif key == "text":
                if (len(value) > 300 or not value.strip()
                        or any(ord(c) < 32 or ord(c) == 127 for c in value)
                        or not 1 <= len(lexical_terms(value)) <= 16):
                    raise ValueError("text wymaga 1..16 tokenów, do 300 znaków, bez znaków sterujących.")
                query.text = value
            elif key == "io":
                if value not in {"declared", "inferred"}:
                    raise ValueError("io = declared|inferred")
                query.io = value
            else:
                if len(value) > 200 or not re.fullmatch(r"[\w.*?/-]+", value):
                    raise ValueError("Nieprawidłowy filtr: " + key)
                setattr(query, key, value)
        if is_uri:
            query.mode = "uri"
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
        if re.search(r"\b(dsl|workflow)\s+(to|into|na|do)\s+(natural\s+language|jezyk\w*\s+natural\w*|opis\w*)", normalized):
            raise ValueError("Odwrotny kierunek konwersji nie jest wspieraną intencją NL.")
        query.capabilities = tuple(concepts(normalized))
        query.mode = "nl"
    if not query.capabilities and not query.text and not query.domain:
        raise ValueError("Nie rozpoznano wspieranej intencji. Zobacz intent-schema lub podaj capability:, domain: lub jawne leksykalne text:.")
    return query


def intent_schema():
    return {"schema": "subactor.search/intent-schema/v1", "vocabulary": VERSION,
            "fields": sorted(QUERY_FIELDS),
            "capabilities": VOCABULARY, "authority": "retrieval_only",
            "uri": {"operation": INTENT_URI, "effects": "none", "compilation_executes": False},
            "io_modes": {"inferred": "Allow declared or vocabulary-inferred I/O (compatible default)",
                         "declared": "Require explicit I/O on the same evidence record"},
            "semantics": "All requested capabilities, lexical tokens and explicit filters must match one evidence record.",
            "lexical": {"field": "text", "max_characters": 300, "max_tokens": 16,
                        "sources": ["description", "operation_uri"], "equivalence_verified": False,
                        "grouping": "Distinct operation URIs per project for lexical catalog queries"},
            "nl_scope": "Controlled PL/EN capability descriptions; use DSL for strict constraints."}
