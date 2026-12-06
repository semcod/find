"""Versioned, inspectable intent vocabulary and a closed read-only query DSL.

The vocabulary maps PL/EN descriptions to capabilities, never repository names.
It is a deterministic semantic projection, not an unrestricted NL compiler.
"""

import re
import shlex
from dataclasses import asdict, dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit

from .query import fold

VERSION = "intent-vocabulary/v8"
INTENT_URI = "search://intent/query"
PIPELINE_STAGES = {"extract", "validate", "generate", "execute"}
QUERY_FIELDS = {"capability", "project", "org", "input", "output", "effect", "limit", "io", "text", "domain", "stage", "chain", "toolchain", "rerank"}
# Every group must match. These rules describe capabilities, independently of
# repository identity. Explicit contracts can add other canonical capability IDs.
VOCABULARY = {
    "nl-to-dsl": {
        "label": "Natural language to structured DSL",
        "stage": "generate",
        "groups": [r"\b(natural\s+language|nlp|nl|opis\w*|jezyk\w*\s+natural\w*|business\s+intent)",
                   r"\b(dsl|workflow|deklarac\w*)",
                   r"\b(compil\w*|translat\w*|transform\w*|convert\w*|generat\w*|przetwarz\w*|przekszt\w*|(?:prze)?tlumacz\w*|zamien\w*|konwert\w*)"],
        "inputs": ["natural-language"], "outputs": ["dsl", "dsl-manifest"],
    },
    "nl-to-cmd": {
        "label": "Natural language to shell, CLI and domain-specific commands",
        "stage": "generate",
        "groups": [r"\b(natural\s+language|nlp|nl|opis\w*|jezyk\w*\s+natural\w*)",
                   r"\b(command\w*|polecen\w*|komend\w*|cli|shell|bash|terminal\w*)",
                   r"\b(compil\w*|translat\w*|transform\w*|convert\w*|gener\w*|przetwarz\w*|przekszt\w*|(?:prze)?tlumacz\w*|zamien\w*|konwert\w*|tworz\w*)"],
        "inputs": ["natural-language"], "outputs": ["commands"],
    },
    "nl-to-uri": {
        "label": "Natural language to action URI and process routing",
        "stage": "generate",
        "groups": [r"\b(natural\s+language|nlp|nl|opis\w*|jezyk\w*\s+natural\w*)",
                   r"\b(uri|action\s+uri|routing\w*|proces\w*\s+uri)",
                   r"\b(resolv\w*|compil\w*|translat\w*|transform\w*|convert\w*|gener\w*|przetwarz\w*|przekszt\w*|(?:prze)?tlumacz\w*|zamien\w*|konwert\w*)"],
        "inputs": ["natural-language"], "outputs": ["uri"],
    },
    "code-to-schema": {
        "label": "Code to schemas, API contracts and architecture graph",
        "stage": "extract",
        "groups": [r"\b(code|python\w*|kod\w*|ast)\b",
                   r"\b(schema\w*|schemat\w*|cqrs|kontrakt\w*|contracts?|call\s+graph|graf\w*)",
                   r"\b(extract\w*|analy\w*|transform\w*|convert\w*|generat\w*|wydob\w*|przekszt\w*|analiz\w*)"],
        "inputs": ["source-code"], "outputs": ["schema", "architecture-graph"],
    },
    "code-to-flow": {
        "label": "Extract control flow, call graphs and diagram visualizations from code",
        "stage": "extract",
        "groups": [r"\b(code|kod\w*|python\w*|funkcj\w*|source\w*|ast)\b",
                   r"\b(flow\w*|flowchart\w*|diagram\w*|przeplyw\w*|mermaid)",
                   r"\b(extract\w*|gener\w*|visualiz\w*|render\w*|tworz\w*|wydob\w*|wizualiz\w*|analiz\w*)"],
        "inputs": ["source-code"], "outputs": ["flowchart", "call-graph"],
    },
    "pipeline-analysis": {
        "label": "Analyze, compose and validate processing pipelines and toolchains",
        "stage": "validate",
        "groups": [r"\b(pipeline\w*|potok\w*|toolchain\w*|lancuch\w*|przeplyw\w*)",
                   r"\b(analy\w*|compos\w*|validat\w*|orchestrat\w*|analiz\w*|kompozyc\w*|walid\w*|orkiestr\w*)"],
        "inputs": ["pipeline-manifest", "source-code"], "outputs": ["pipeline-topology", "stage-graph"],
    },
    "semantic-retrieval": {
        "label": "Lexical and semantic retrieval of projects, code and declarations",
        "stage": "extract",
        "groups": [r"\b(search\w*|retriev\w*|find\w*|szuk\w*|znajdz\w*|wyszuk\w*)",
                   r"\b(project\w*|projekt\w*|code\w*|kod\w*|flot\w*|fleet|repositor\w*|repozytor\w*|intenc\w*|intent\w*)",
                   r"\b(lexical\w*|semantic\w*|semantycz\w*|leksykal\w*|exact\w*|fts\w*|indeks\w*|index\w*)"],
        "inputs": ["query", "codebase"], "outputs": ["citations", "evidence"],
    },
    "intent-contracts": {
        "label": "Declare and validate code intent contracts",
        "stage": "validate",
        "groups": [r"\b(intent\w*|intenc\w*)", r"\b(contract\w*|kontrakt\w*)"],
        "inputs": ["source-code", "intent-contract"], "outputs": ["findings"],
    },
    "failure-analysis": {
        "label": "Learn from recurring failures and tool outcomes",
        "stage": "extract",
        "groups": [r"\b(fail\w*|bled\w*|blad\w*|awari\w*|uster\w*)",
                   r"\b(recurr\w*|repeat\w*|pattern\w*|powtar\w*|wzorc\w*|learn\w*|uczac\w*|uczen\w*)",
                   r"\b(detect\w*|analy\w*|learn\w*|wykryw\w*|analiz\w*|uczen\w*)"],
        "inputs": ["events", "test-results"], "outputs": ["improvement-proposals"],
    },
    "dsl-comparison": {
        "label": "Compare DSLs and find composition opportunities",
        "stage": "validate",
        "groups": [r"\b(dsl|manifest\w*)", r"\b(compar\w*|porown\w*|complement\w*|komplement\w*|overlap\w*)"],
        "inputs": ["dsl-manifest"], "outputs": ["compatibility-report"],
    },
    "data-comparison": {
        "label": "Compare observations while preserving evidence",
        "stage": "extract",
        "groups": [r"\b(data|dany\w*|facts?|observation\w*|obserwac\w*)",
                   r"\b(compar\w*|porown\w*)"],
        "inputs": ["observations"], "outputs": ["differences"],
    },
    "documentation-generation": {
        "label": "Generate documentation from source code",
        "stage": "generate",
        "groups": [r"\b(documen\w*|dokument\w*)", r"\b(gener\w*|tworz\w*)"],
        "inputs": ["source-code"], "outputs": ["documentation"],
    },
    "terminal-control": {
        "label": "Terminal and shell LLM agent driving, process monitoring and input response",
        "stage": "execute",
        "groups": [
            r"\b(terminal\w*|shell\w*|konsol\w*|pty|tty|tab\w*|karta\w*|repl|headless|client\w*|klient\w*)\b",
            r"\b(agent\w*|llm\w*|codex|claude|agy|aider|gemini|opencode|qwen|devin|sesj\w*|session\w*|prompt\w*)\b",
            r"\b(control\w*|drive\w*|driv\w*|sterow\w*|kontrolow\w*|zarzadz\w*|repl\w*|odpowied\w*|respond\w*|wait\w*|oczekuj\w*|inject\w*|input\w*|uruchom\w*|launch\w*|run\w*)\b",
        ],
        "inputs": ["terminal-session", "natural-language"], "outputs": ["terminal-response", "agent-action"],
    },
    "desktop-gui-control": {
        "label": "Desktop GUI window management, screen inspection and user input injection",
        "stage": "execute",
        "groups": [
            r"\b(desktop\w*|pulpit\w*|gui\w*|window\w*|okn\w*|screen\w*|ekran\w*|display\w*)\b",
            r"\b(control\w*|sterow\w*|kontrolow\w*|focus\w*|przelacz\w*|capture\w*|screenshot\w*|zrzut\w*|inject\w*|klik\w*|click\w*|type\w*|move\w*|przenies\w*)\b",
        ],
        "inputs": ["window-target", "input-event"], "outputs": ["gui-state", "screenshot"],
    },
    "env-map-generation": {
        "label": "Environment mapping for LLM agents (services, commands, runtime policies)",
        "stage": "generate",
        "groups": [
            r"\b(env\w*|environment\w*|srodowisk\w*)\b",
            r"\b(map\w*|mapow\w*|generat\w*|tworz\w*)\b",
            r"\b(llm|agent\w*|service\w*|uslug\w*)\b",
        ],
        "inputs": ["system-environment"], "outputs": ["environment-map"],
    },
    "ticket-orchestration": {
        "label": "Autonomous ticket analysis, backlog prioritization, DAG scheduling and execution orchestration",
        "stage": "execute",
        "groups": [
            r"\b(ticket\w*|backlog\w*|planfile\w*|sprint\w*|kampani\w*|campaign\w*|workstream\w*|task\s+(?:queue|scheduler|orchestr\w*|dispatch\w*|mesh|dag)|kolejk\w*\s+zadan\w*|orkiestracj\w*\s+zadan\w*)\b",
            r"\b(orchestrat\w*|orkiestr\w*|analy\w*|analiz\w*|priorit\w*|priorytet\w*|rank\w*|graph\w*|graf\w*|dag\w*|dispatch\w*|schedul\w*|harmonogram\w*|automat\w*|autonom\w*|execut\w*|wykon\w*|realiz\w*|manag\w*|zarzadz\w*|queue\w*|kolejk\w*)\b",
        ],
        "inputs": ["tickets", "backlog", "planfile"],
        "outputs": ["execution-plan", "pull-request", "prioritized-backlog"],
    },
    "git-forge-sync": {
        "label": "Multi-forge Git repository, issue, pull-request and Planfile synchronization",
        "stage": "execute",
        "groups": [
            r"\b(git\w*|github|gitlab|gitea|forgejo|bitbucket|onedev|forge\w*|multigit|dvcs|repositor\w*|repozytor\w*)\b",
            r"\b(sync\w*|synchroniz\w*|mirror\w*|federat\w*|multi-?(?:repo|git|forge|account)|clone\w*|migrat\w*|migrac\w*|orchestrat\w*|orkiestr\w*|planfile\w*|issue\w*|pull[- ]?request\w*|merge[- ]?request\w*)\b",
        ],
        "inputs": ["git-repository", "planfile", "forge-credentials"],
        "outputs": ["synchronized-repository", "forge-issues", "pull-request"],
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
    stage: str = ""
    input: str = ""
    output: str = ""
    effect: str = ""
    io: str = "inferred"
    limit: int = 5
    text: str = ""
    chain: str = ""
    rerank: bool = False
    mode: str = "dsl"

    def fields(self):
        fields = {"capability": ",".join(self.capabilities), "project": self.project,
                  "org": self.org, "domain": self.domain, "stage": self.stage,
                  "input": self.input, "output": self.output,
                  "effect": self.effect, "limit": str(self.limit)}
        if self.chain:
            fields["chain"] = self.chain
        if self.text:
            fields["text"] = self.text
        if self.io != "inferred":
            fields["io"] = self.io
        if self.rerank:
            fields["rerank"] = "true"
        return {k: v for k, v in fields.items() if v not in ("", "*")}

    @property
    def chain_endpoints(self) -> tuple[str, str] | None:
        if not self.chain or "->" not in self.chain:
            return None
        c_in, _, c_out = self.chain.partition("->")
        c_in, c_out = c_in.strip(), c_out.strip()
        if c_in and c_out:
            return (c_in, c_out)
        return None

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
                raise ValueError("Intent DSL: capability:, project:, org:, domain:, stage:, input:, output:, effect:, limit:, io:, text:, chain:.")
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
            elif key == "stage":
                if "*" not in value and "?" not in value and value not in PIPELINE_STAGES:
                    raise ValueError(f"stage musi być jednym z {sorted(PIPELINE_STAGES)} lub wzorcem glob.")
                query.stage = value
            elif key in {"chain", "toolchain"}:
                if "->" not in value:
                    raise ValueError(f"{key} wymaga formatu wejscie->wyjscie (np. source-code->documentation)")
                c_in, _, c_out = value.partition("->")
                c_in, c_out = c_in.strip(), c_out.strip()
                if not c_in or not c_out or not re.fullmatch(r"[\w.-]+", c_in) or not re.fullmatch(r"[\w.-]+", c_out):
                    raise ValueError(f"Nieprawidłowe typy wejścia/wyjścia w {key}: '{value}'")
                query.chain = f"{c_in}->{c_out}"
            elif key == "io":
                if value not in {"declared", "inferred"}:
                    raise ValueError("io = declared|inferred")
                query.io = value
            elif key == "rerank":
                if value.lower() not in {"true", "false", "1", "0", "llm"}:
                    raise ValueError("rerank = true|false|llm")
                query.rerank = value.lower() in {"true", "1", "llm"}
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
        
        # Natural language chain query extraction
        chain_match = re.search(
            r"\b(?:znajdz\w*|pokaz\w*|szukaj\w*|wyszukaj\w*|zbuduj\w*|wygeneruj\w*|stworz\w*|find\w*|get|show|build)?\s*"
            r"(?:lancuch\w*|potok\w*|toolchain\w*|pipeline\w*|chain\w*)\s+"
            r"(?:od|z|ze|from)\s+([\w.-]+)\s+(?:do|na|to|into)\s+([\w.-]+)\b",
            normalized,
        )
        if not chain_match:
            chain_match = re.search(
                r"\b(?:lancuch\w*|potok\w*|toolchain\w*|pipeline\w*|chain\w*)\s*[:=]?\s*([\w.-]+)\s*(?:->|-->|=>)\s*([\w.-]+)\b",
                normalized,
            )
        if chain_match:
            c_in = chain_match.group(1).strip()
            c_out = chain_match.group(2).strip()
            if c_in and c_out:
                query.chain = f"{c_in}->{c_out}"

        stage_match = re.search(r"\b(?:etap(?:ie|u)?|stadium|faz(?:a|ie|y)|stage)\s*[:=]?\s*(extract|validate|generate|execute|ekstrakcj\w*|walidacj\w*|generow\w*|wykonyw\w*|wykonan\w*)\b", normalized)
        if stage_match:
            s_val = stage_match.group(1)
            if s_val.startswith("ekstrakcj") or s_val == "extract":
                query.stage = "extract"
            elif s_val.startswith("walidacj") or s_val == "validate":
                query.stage = "validate"
            elif s_val.startswith("generow") or s_val == "generate":
                query.stage = "generate"
            elif s_val.startswith("wykon") or s_val == "execute":
                query.stage = "execute"
        query.capabilities = tuple(concepts(normalized))
        query.mode = "nl"
    if not query.capabilities and not query.text and not query.domain and not query.stage and not query.chain and not query.input and not query.output:
        raise ValueError("Nie rozpoznano wspieranej intencji. Zobacz intent-schema lub podaj capability:, domain:, stage:, chain:, input:, output: lub jawne leksykalne text:.")
    return query


def intent_schema():
    return {"schema": "subactor.search/intent-schema/v1", "vocabulary": VERSION,
            "fields": sorted(QUERY_FIELDS),
            "stages": sorted(PIPELINE_STAGES),
            "capabilities": VOCABULARY, "authority": "retrieval_only",
            "uri": {"operation": INTENT_URI, "effects": "none", "compilation_executes": False},
            "io_modes": {"inferred": "Allow declared or vocabulary-inferred I/O (compatible default)",
                         "declared": "Require explicit I/O on the same evidence record"},
            "rerank_modes": {"false": "Standard deterministic query matching",
                             "true": "Hybrid candidate retrieval with optional bounded LLM reranking"},
            "semantics": "All requested capabilities, lexical tokens and explicit filters must match one evidence record.",
            "lexical": {"field": "text", "max_characters": 300, "max_tokens": 16,
                        "sources": ["description", "operation_uri"], "equivalence_verified": False,
                        "grouping": "Distinct operation URIs per project for lexical catalog queries"},
            "chain": "Find multi-step composition toolchains connecting input to output (e.g. chain:source-code->documentation)",
            "nl_scope": "Controlled PL/EN capability descriptions; use DSL for strict constraints."}
