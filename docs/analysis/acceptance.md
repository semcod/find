---
{
  "schema": "wellmanifest.docs/document/v1",
  "id": "acceptance",
  "kind": "analysis",
  "version": 5,
  "title": "Semcod Search: implementacja, bieżące zadania i odbiór",
  "status": "implemented",
  "owner": "semcod/search",
  "created": "2026-09-09",
  "updated": "2026-09-24",
  "review_after": "2026-10-09",
  "source_revision": "a06e6a6b14fba0e3be085e985e4107728b521939",
  "affected_repositories": [
    "semcod/search"
  ],
  "evidence": [
    "repo://semcod/search/3dcd061571a8cb78d2c98e8fcab7da2f32b9d5ac/subactor_search",
    "repo://semcod/search/3f8db992455df41a037948f14b77c641924f6810/test_search.py",
    "https://www.sqlite.org/fts5.html",
    "repo://semcod/search/a06e6a6b14fba0e3be085e985e4107728b521939/tests/intent_acceptance.py",
    "https://github.com/semcod/search/pull/18",
    "https://github.com/semcod/search/issues/21"
  ],
  "scope": "repository"
}
---

# Semcod Search: implementacja i odbiór lokalny

<!-- docs:section question -->
## Pytanie

Jak udostępnić w kilkanaście sekund informacje o projektach lokalnej floty
przez DSL i język naturalny, zachowując źródła oraz widoczne granice wiedzy?

<!-- docs:section scope -->
## Zakres

Właścicielem indeksu i interfejsów jest semcod/search. Repozytoria źródłowe
pozostają właścicielami kodu i deklaracji. Indeks SQLite jest pochodną,
odtwarzalną pamięcią podręczną. Obejmuje bezpośrednie katalogi owner/project
we wskazanym root, także katalogi bez Git. Dowiązania są pomijane. Checkout Git rozpoznany w skanowanym katalogu
zachowuje w coverage informację, czy jest głównym checkoutem czy linked worktree.
Nazwy repozytoriów logs, vendor i worktrees nie wykluczają ich z odkrywania;
reguły pomijania treści pozostają niezależne. Nie jest to audyt wdrożeń ani potwierdzenie dostępności usług.

<!-- docs:section method -->
## Metoda

Python 3.11+ zapewnia parser TOML, SQLite, procesy Git, CLI i HTTP bez zależności
runtime. FTS5 zapewnia indeks pełnotekstowy, ranking BM25 i fragmenty trafień;
to funkcje opisane w [dokumentacji SQLite](https://www.sqlite.org/fts5.html).
Wybór tego stosu dla lokalnej floty jest decyzją projektu, popartą poniższym pomiarem.

Indeksowanie działa osobno od zapytań. Dla Git lista plików pochodzi z ls-files
z respektowaniem ignorowanych plików nieśledzonych. Git HEAD jest etykietą
obserwacji, a hash jest liczony z faktycznie przeczytanych bajtów workspace;
brudne lub nieśledzone pliki nie są przedstawiane jako treść commita.
W katalogach bez Git skan ma limit głębokości 6. Treść nie jest wykonywana.

Domyślne limity na projekt: 80 plików, 512 KiB łącznie, 128 KiB na plik.
Każdy limit i powód pominięcia ma ślad w coverage. Sekrety w znanych formatach
są maskowane, pliki .env i nazwy wskazujące credentials/secrets pomijane.
To ograniczanie ryzyka, nie formalna gwarancja wykrycia wszystkich sekretów.
Baza ma uprawnienia 0600 i nie jest publikowana w Git.

Zmiana hasha przebudowuje projekcję projektu w transakcji. Niezmieniony projekt
odświeża datę obserwacji bez przepisywania FTS. Usunięcia są uzgadniane wyłącznie
w skanowanym root i zakresie organizacji. Nieudane odczyty zachowują wcześniejszy
snapshot z błędem aktualizacji. Zapytanie ma limit SQL 12 sekund i maksymalnie
50 fragmentów. Poszczególne projekty są atomowe; cała flota aktualizuje się stopniowo.

<!-- docs:section evidence -->
## Dowody

source_revision wskazuje scalony commit aktualnej implementacji. Historyczny
pomiar poniżej zachowuje własny identyfikator poddrzewa src. Aktualizacja
[PR #10](https://github.com/semcod/search/pull/10) przeszła 34 testy i 7 subtestów;
status indeksu pokazuje świeżość, błędy odświeżania i rodzaje checkoutów.
Dokładny kod można odczytać przez:

    git show 3dcd061571a8cb78d2c98e8fcab7da2f32b9d5ac:subactor_search/search.py

Walidacja lokalna: 23 testy oraz 7 subtestów przeszło przez pytest i włączony
plugin governance. Obejmują prawdziwy HTTP, polskie pytania, izolację projektów,
hash cytowania, aktualizacje i usunięcia FTS, filtr języka, błędny DSL, metaznaki
SQL, dowiązania, maskowanie, ignorowane pliki Git, brak HEAD i datowanie danych.

Pomiar po pełnym odświeżeniu: Python 3.13.12, SQLite 3.53.0, lokalny Linux.
Ostatni skan zakończony 2026-09-09T18:14:40.434870+00:00:

| Metryka | Wynik |
| --- | --- |
| Odkryte i zindeksowane projekty | 833 |
| Fragmenty w FTS | 104494 |
| Błędy odświeżenia | 0 |
| Pierwsze indeksowanie wcześniejszą rewizją | 59.629 s; 2 repo bez HEAD wymagały poprawki |
| Kolejne odświeżenie całej floty | 49.752 s |
| Zmienione / niezmienione projekty w odświeżeniu | 36 / 797 |
| Zapytania w końcowej serii | 40 |
| Mediana | 2.181 ms |
| P95 | 128.124 ms |
| Maksimum | 158.158 ms |

Benchmark obejmuje 5 iteracji po 8 zapytań: pięć rozłożonych po flocie
projektów, tekst sqlite, temat testów i pytanie NL o instalację.
Każde zapytanie otwiera połączenie, pobiera dane i formatuje odpowiedź.
To sekwencyjny pomiar bibliotek na gotowym indeksie; nie pomiar cold-start,
wydajności pod obciążeniem ani jakości semantycznej wszystkich możliwych pytań.

<!-- docs:section facts -->
## Fakty: interfejs i kontrakt

CLI udostępnia index, ask, projects, status, benchmark, serve.
HTTP jest tylko do odczytu, domyślnie 127.0.0.1:8766: GET /health,
GET /search?q=...&mode=auto oraz GET /projects?pattern=owner/*.
Serwer odrzuca obcy Host i żądania z Origin; nie udostępnia zapisu do indeksu
ani wykonywania repozytoriów. Odpowiedzi mają Cache-Control: no-store.

DSL v1 to pola klucz:wartość rozdzielone spacjami; wartości wielowyrazowe
wymagają cudzysłowu. Nie ma SQL, zagnieżdżonych wyrażeń ani wykonania poleceń.

| Pole | Znaczenie |
| --- | --- |
| project | Id owner/repo lub wzorzec glob, np. subactor/* |
| org | Organizacja albo wzorzec glob |
| lang | Język rozpoznany z rozszerzeń, np. Python; także skrypty pomocnicze |
| kind | docs, code, config, analysis, task |
| topic | overview, stack, install, tests, dependencies, api, config, architecture, tasks |
| text | Wymagane słowa/frazy wyszukiwania; składnia FTS jest generowana bezpiecznie |
| limit | 1..50, domyślnie 8 |

Przykłady:

    project:semcod/todocs topic:install limit:5
    org:autogrammar kind:docs text:documentation
    lang:Python text:sqlite limit:10
    project:subactor/registry topic:stack

NL v1 wykrywa owner/repo lub jednoznaczną krótką nazwę, temat pytania i słowa
wyszukiwania. Odpowiedź pokazuje skompilowany DSL. Wspiera pytania PL/EN,
np. „Jak uruchomić semcod/todocs?” oraz „W jakiej technologii napisano
subactor/registry?”. Niejednoznaczność, negacja i nieprawidłowe filtry zwracają
jawny błąd. Niewspierane znaczenie może wymagać prostszego pytania lub DSL.

Wynik answer/v1 zawiera answer_type=extractive, cytaty, id projektu, ścieżkę,
linie, SHA-256 pliku, HEAD przy indeksowaniu, datę indeksowania i coverage.
URI source:// jest lokalnym identyfikatorem dowodu, nie zarejestrowaną komendą
wykonawczą ani zastępstwem artifact://. Cytat jest maskowaną projekcją;
hash wskazuje oryginalne bajty pliku, nie tekst po maskowaniu.

Istniejące raporty todocs, code2llm/code2schema/code2logic, mdflow i data2dsl
są indeksowane jako tekst/JSON/TOON w repozytoriach w granicach limitów.
Znane ścieżki map TOON i .nlp2dsl/registry/environment.* mają jawny odczyt,
także gdy są ignorowane w Git. Search nie uruchamia tych analizatorów
i nie deklaruje adaptera semantycznego dla każdego ich schematu.
Profile package.json i pyproject.toml są parsowane strukturalnie.

### Wyszukiwanie intencji — odbiór 2026-09-24, ticket-013/014

Wersja 4 dodaje warstwę możliwości do istniejącego Search. Osobny projekt
`subactor/search-intent` powielałby discovery, SQLite, cytowanie oraz CLI/HTTP/MCP;
w tym wdrożeniu właścicielem tych odpowiedzialności pozostaje `semcod/search`.
Nie dodano zależności runtime. Integracje są adapterami wersjonowanych formatów,
bez importowania ani uruchamiania kodu analizowanych repozytoriów.

Przepływ: opis PL/EN → walidowany IntentQuery → indeks możliwości → pasująca
deklaracja lub raport → źródło, hash, obserwowany HEAD i ograniczenia pokrycia.
To ograniczona projekcja semantyczna: siedem jawnych pojęć i reguły PL/EN,
a nie embeddingi ani model rozumiejący dowolną intencję. Parser nie wykorzystuje
nazw repozytoriów do przypisywania możliwości. Generyczne słowo „DSL” nie
zawęża wyniku do repozytorium o takiej nazwie. Pole `project:` wymaga jawnego
wyboru; w NL rozpoznawany jest identyfikator `owner/repo`.

| Źródło | Wykorzystanie w Search | Granica wiedzy |
| --- | --- | --- |
| Wellmanifest DSL manifest v1, używany przez autogrammar/* i diff-dsl | purpose, domain, effectModel, polecenia i mappings | Deklaracja projektu, nie dowód wykonania |
| Intract `scan --json` | capability z identyfikatora kontraktu, zgłoszona ścieżka i zakres | Ten format nie deklaruje wejść, wyjść ani efektów |
| code2schema SchemaIR | funkcje, role CQRS, side_effects | Dowód pochodzi z raportu; zgodność wskazanego kodu nie jest weryfikowana |
| Reflex `reflex.analysis/v1` | zdarzenia repozytorium i zgodność head_sha z obserwowanym HEAD | Dane pomocnicze; bez wpływu na ranking i bez automatycznych poprawek |
| README oraz package metadata | opisowe możliwości i profil zależności | Reguły mogą dać fałszywe trafienie lub pominąć funkcję |

Wzorzec NL → DSL → walidacja jest zgodny z kierunkiem nl-dsl-llm. Search
nie uruchamia jego LLM ani nie przenosi mockowego fallbacku. Reflex pomaga
powiązać poszukiwaną funkcję z powtarzającymi się problemami procesu; nie
zastępuje analizy AST, testów ani niezależnej oceny proponowanej zmiany.

Polecenia, uruchamiane z checkoutu zawierającego ticket-013:

```sh
PYTHONPATH=src python3 -m subactor_search index-intents --root ~/github --org autogrammar --org subactor --org semcod
PYTHONPATH=src python3 -m subactor_search intent 'Znajdź projekt do przetwarzania opisu na DSL' --json
PYTHONPATH=src python3 -m subactor_search intent 'Z kodu Pythona chcę wydobyć kontrakty API i graf wywołań' --json
PYTHONPATH=src python3 -m subactor_search intent 'Szukam narzędzia wykrywającego powtarzające się błędy agentów' --json
PYTHONPATH=src python3 -m subactor_search intent 'capability:nl-to-dsl org:autogrammar input:natural-language effect:controlled-effects'
PYTHONPATH=src python3 -m subactor_search intent-schema
PYTHONPATH=src python3 tests/intent_acceptance.py --root ~/github
```

Flaga globalna `--db /ścieżka/intent.sqlite`, podana przed komendą, pozwala
wydzielić cache. `index-intents` nie przebudowuje istniejącego indeksu FTS.
HTTP udostępnia `GET /intent?q=...&mode=auto` i `GET /intent/schema` przez
istniejący serwer loopback. MCP udostępnia `search_intents` i `intent_schema`.

DSL: `capability:`, `project:`, `org:`, `input:`, `output:`, `effect:`, `limit:`.
Wszystkie możliwości oddzielone przecinkami i filtry muszą pasować do jednego
rekordu dowodowego; nie skleja się obietnic z różnych plików. Filtry wejścia
i wyjścia obejmują również typy wywnioskowane przez słownik, oznaczone jako
`inferred_inputs` i `inferred_outputs`. Efekty wymagają jawnej wartości źródła;
`descriptive` nie oznacza `none`. Ranking preferuje jawne kontrakty i manifesty,
następnie raporty analizatorów, metadane pakietu i opis README. Brak trafienia
nie dowodzi braku funkcji. Negacje oraz kwalifikatory offline/online/only/tylko
w NL wymagają DSL; inne swobodne kwalifikatory mogą nie zostać odwzorowane.
Do ścisłych wymagań należy używać DSL i odczytać zwróconą interpretację.

Indeks czyta stałą listę plików z katalogu głównego projektu: README.md,
readme.md, pyproject.toml, package.json, dsl-manifest.json, project_schema.json,
schema.json, intract-scan.json, intract-report.json, reflex.analysis.json,
reflex-report.json. Dowiązania są pomijane. Limit README wynosi 128 KiB,
pozostałego pliku 4 MiB, projektu 8 MiB i 512 rekordów. Inne nazwy i zagnieżdżone
raporty nie są automatycznie odnajdywane. To adaptery formatów, bez obietnicy,
że każde repozytorium ma już wygenerowany zgodny raport.

Digest wybranych plików i wersji adaptera/słownika pozwala pominąć ponowne
parsowanie niezmienionych projektów. Każdy odczyt nadal sprawdza bajty,
więc wykrywa zmianę bez nowego commita. Błąd odświeżenia zachowuje poprzedni
snapshot i oznacza coverage. Czas indexed_at jest czasem ostatniej obserwacji;
HEAD nie poświadcza czystego checkoutu. Hash dotyczy faktycznych bajtów pliku.

#### Pomiary i trzy przykłady

Świeża baza: 234 repozytoria, 568 rekordów, 12.273 s; kolejne odświeżenie: 1.346 s, 234 niezmienionych projektów. Zero błędów akwizycji.

| Zapytanie | Potwierdzony wynik | Pozycja | Mediana 10 zapytań |
| --- | --- | --- | --- |
| Znajdź projekt do przetwarzania opisu na DSL | autogrammar/nlp2dsl | 1 | 0.887 ms |
| Z kodu Pythona chcę wydobyć kontrakty API i graf wywołań | autogrammar/code2schema | 3 | 2.709 ms |
| Szukam narzędzia wykrywającego powtarzające się błędy agentów | subactor/reflex | 1 | 0.784 ms |

Pomiary biblioteczne obejmują nowe połączenie SQLite na każde zapytanie; cache systemu plików nie był kontrolowany. Nie obejmują startu CLI ani obciążenia wieloma klientami. Test sprawdza obecność oczekiwanego projektu w pierwszych pięciu wynikach i zgodność SHA-256 z plikiem live. Nie jest oceną precision/recall dla całej floty. code2schema zajmuje trzecie miejsce, więc ranking nadal wymaga poprawy dla szczegółowych kontraktów wyjściowych.

Walidacja: 44 testy i 20 subtestów, pełny managed governance; test parytetu CLI/HTTP/MCP, brak zapisu podczas zapytań, filtrowanie, błędne formaty, redakcja, inkrementalność i zachowanie starego snapshotu po błędzie.

Receipt lokalnego odbioru: SHA-256 `6d1409c4d64badc1911411f9b2c184dce46bfbb721ac0a2765290842e0786869`. Źródła trzech trafień:

- `autogrammar/nlp2dsl/dsl-manifest.json`: SHA-256 `4b79e25edcdd27f82e0d5663aefa122dd1a5595917c4ddf67c636946b353fbb9`, linia 8, selector `/purpose`.
- `autogrammar/code2schema/README.md`: SHA-256 `cdb156193e9631ca41e9af0491abd6e0e5e155ee28b7517d870fc2b4c1028f43`, linia 18, selector `prose`.
- `subactor/reflex/README.md`: SHA-256 `fc24039981afa1f8bea2fec467419be3fcf4ecb56d6e954ff431195e7dd74311`, linia 3, selector `prose`.

#### Lokalny Planfile i GitHub Issues

**Końcowy wynik audytu: synchronizacja częściowo poprawna.** Tworzenie, brak duplikatów i zamykanie issue z lokalnego `done` działają. Zdalne zamknięcie issue ujawniło opisany poniżej defekt importu; lokalny rekord odzyskano, ale adapter Planfile 0.1.126 wymaga poprawki.

Początkowo lokalny Planfile nie miał skonfigurowanej integracji GitHub. Dodano przez jego CLI `integrations.github.repo=semcod/search`. Selektywne wysłanie STARTER-009..013 utworzyło [Issues 13–17](https://github.com/semcod/search/issues?q=is%3Aissue+label%3Aplanfile). Powtórna wysyłka nie utworzyła duplikatów. Pobranie `--direction from --managed-only` zaktualizowało te same pięć zgłoszeń i nie utworzyło nowych lokalnych ticketów. Lokalna zmiana STARTER-012 na done zamknęła [issue 16](https://github.com/semcod/search/issues/16); stan CLOSED odczytano ponownie z GitHub.

| Planfile | GitHub | Zakres |
| --- | --- | --- |
| STARTER-009 | #13 | Implementacja intencji |
| STARTER-010 | #14 | Kolizje nazw w starym parserze NL; nowa ścieżka intent nie stosuje generycznych aliasów |
| STARTER-011 | #15 | Stary indeks FTS: świeżość i szerokie zapytania |
| STARTER-012 | #16 | Brak konfiguracji sync — naprawiono i sprawdzono |
| STARTER-013 | #17 | Osobny problem governance w Reflex |

Sprawdzono ręczną synchronizację w obie strony i trwałe powiązania. Nie skonfigurowano harmonogramu ani automatycznego rozwiązywania równoczesnych konfliktów. Ponowne wysłanie po normalizacji danych z GitHub może wykonać aktualizację istniejącego issue. Zgłoszenia #15 i #17 pozostają backlogiem; ten ticket nie naprawia starego FTS ani governance innego repozytorium.

#### Rewizje źródeł adapterów

- `autogrammar/nlp2dsl@18d573a52354270d3e6ccbf64ddc2407fd4fdb25`.
- `autogrammar/intract@a926e505b277c1d82cdfd7177520f7397ba0ea32`.
- `autogrammar/code2schema@00c22180d27d5721942d98d512f6c6802f3bb224`.
- `autogrammar/diff-dsl@f920dacb3967540500013f1c3e7dc6494acf065f`.
- `subactor/reflex@d8044de94edca0af3ecce74ae9f809aec964db24`.
- `wellmanifest/nl-dsl-llm@2040efe37b9eb898350f3fec0285a2d4e69d4e34`.

To identyfikatory checkoutów obserwowanych podczas analizy. Pochodzenie konkretnego wyniku wiąże hash pliku, nie sama nazwa ani HEAD repozytorium.


<!-- docs:section hypotheses -->
## Hipotezy

FTS5 wystarczy do tej wielkości floty przy typowych pytaniach o konkretne
projekty. Pomiar to potwierdza dla wybranej serii. Embeddingi i model generatywny
mogą poprawić rozumienie swobodnych parafraz; ich wpływu na jakość i budżet
15 sekund nie mierzono, więc nie są domyślną częścią runtime.

<!-- docs:section limitations -->
## Ograniczenia

Zaimplementowano szybkie, cytowane wyszukiwanie i wyciągi źródłowe.
Nie zagwarantowano odpowiedzi na każde dowolne pytanie semantyczne.
Brak trafienia to no_evidence, a nie stwierdzenie nieistnienia funkcji.
Snapshot jest oznaczany jako stale po 24 h albo błędzie odświeżenia.
Źródła mogą zmienić się wcześniej: podczas zapytania nie ma odczytu live.

Duże pliki i nieobsługiwane formaty mogą być pominięte; kod poniżej limitu
plików może nie wejść do indeksu, gdy dokumentacja ma pierwszeństwo.
Aktualizacja ponownie czyta wybrane pliki, żeby wykrywać zmiany bez zmiany
HEAD; nie jest to watcher. Dokumenty mogą zawierać sprzeczne/stare deklaracje,
które nadal są cytowanymi danymi, a nie automatycznie potwierdzonymi faktami.
Repozytoria są rozpoznawane według lokalnego owner/repo; aliasów i migracji
remote nie uzgadnia się automatycznie.

Governance zaktualizowano do opublikowanego new-project 0.20.19, SHA
3e95fa287dc2991006b95536c3a81326268aa0b8, w osobnym tickecie 002
(commit 9b6376f010629233d045959eb14ca69aa8f9c947). Usuwa to blokadę
starego hooka i odziedziczone findingi kopii LOCAL_CI_PUBLICATION.md.
Utworzono prywatne repozytorium https://github.com/semcod/search;
pierwsza referencja main zawiera zweryfikowaną adopcję. Implementacja Search
jest dostarczana osobnym PR z gałęzi ticket/001-local-project-search.

W sprawdzonych lokalnych konfiguracjach OneDev/Validator nie ma profilu
semcod/search. Testy poniżej są lokalną walidacją; nie stanowią niezależnego
zatwierdzenia PR, protected merge ani wdrożenia produkcyjnego.

### Odbiór w kontekście zadań — 2026-09-09

Test ujawnił pomijanie ticketów oraz wypieranie nowszych opisów przez stare
lokalne deklaracje IN_PROGRESS. Dodano kontrolowany odczyt wyłącznie
project/ticket-NNN/README.md ze statusem IN_PROGRESS, BLOCKED lub PLAN.
Wyższe numery mają pierwszeństwo przy wyborze plików i w topic:tasks;
numer nie jest dowodem czasu aktualizacji. Odczyt nagłówka ma limit 4 KiB,
a odkrywanie 2000 wpisów katalogu project. Obowiązują też limity całego projektu.
Ukończone opisy wypadają przy odświeżeniu. Nie czyta się logów, intentów,
SQLite ticket storage, innych worktrees ani terminalnych receipts.

Powtarzalny test: PYTHONPATH=src python3 tests/acceptance_fleet.py.
Sprawdza 6 przypadków przez osobny proces CLI i prawdziwy loopback HTTP:

| Pytanie/przypadek | Oczekiwany dowód |
| --- | --- |
| NL: aktualne zadania subactor/platform | project/ticket-403/README.md |
| DSL: Platform, kind:task, uvicorn workers | project/ticket-403/README.md |
| NL: aktualne zadania subactor/validator-agent | project/ticket-386/README.md |
| DSL: Validator, kind:task, documentation gate | project/ticket-386/README.md |
| NL: uruchomienie semcod/todocs | README.md |
| Nieistniejący projekt | no_evidence, bez zapożyczania dowodów |

Wszystkie 12 prób przeszło; maksymalnie 236.423 ms łącznie ze startem procesu
CLI (HTTP maks. 58.642 ms). Dla oczekiwanych cytatów zweryfikowano SHA-256
względem pliku live oraz zakres linii. Sam Search nadal czyta snapshot;
sprawdzenie live jest częścią testu odbiorczego. Przypadki odnoszą się do źródeł
obserwowanych w podanej dacie i mogą wymagać zmiany po ich zamknięciu.
Odświeżenie 112 projektów Subactora trwało 8.662 s, bez błędów.
Digest prywatnego receipt testu: SHA-256 ca0bcbde41220e43ec3ec6030d2dbfe464211ca0a81d1f8b2c91a2af30f0a645.

### Powtórzenie po pełnym odświeżeniu floty

Indekser v2: 833 projekty, 103469 fragmentów, 61.629 s, zero błędów.
Powtórzony odbiór: 12/12, maksimum 225.726 ms; hash receipt
badc1b026fb4832788170d48a2a8d742facd6148164a7613e598aae8992abcab.
Benchmark gotowego indeksu: 40 zapytań, mediana 2.581 ms,
P95 161.149 ms, maksimum 169.993 ms. Wszystkie poniżej 15 s.
Governance i checker docs przeszły bez findingów; Platform artifacts:check
potwierdził 714 poprawnych artefaktów, bez driftu i bez modyfikacji rejestru.

<!-- docs:section recommendations -->
## Zalecenia

Używać gotowego indeksu do codziennych pytań, a przed decyzjami zależnymi od
bieżącej treści uruchamiać index dla konkretnej organizacji lub pełnej floty.
Zwiększać limity tylko tam, gdzie coverage wskazuje brak potrzebnych źródeł.
Przed publikacją podłączyć testy i checker dokumentacji do chronionego lokalnego
OneDev oraz niezależnego Validatora. Ewentualne NL przez subllm i integracja
z kontrolerem wymagają osobnego kontraktu i obserwowanego testu; obecne komendy
nie stanowią załadowanej strategii automatycznego działania Subactora.


### Uzupełnienie zaleceń — wersja 4

Do wyszukiwania możliwości używać `intent`; stare `ask` pozostaje przydatne do cytowanego wyszukiwania tekstu. Kolejne usprawnienia powinny objąć zestaw ocenianych pytań z negatywnymi przykładami, dokładniejsze kontrakty wejść/wyjść, eksporty adapterów z jawnym hash kodu oraz śledzenie zmian plików. Embeddingi lub LLM warto dodać dopiero z pomiarem jakości i kosztu wobec tej bazy. Automatyczne ponowne użycie znalezionego komponentu wymaga sprawdzenia licencji, interfejsu i testów w projekcie docelowym; sam wynik wyszukiwania nie jest zgodą na wykonanie kodu.

Wersja 4 dokumentuje implementację ticket-013 (PR18), a wcześniejsze pomiary wersji 1–3 zachowano powyżej. Chroniony OneDev i niezależny Validator zweryfikowały i scaliły PR18; to zaobserwowany stan tego PR, nie deklaracja weryfikacji każdego projektu we flocie.


### Uzupełnienie audytu — wersja 5, ticket-015

Po scaleniu PR19 GitHub zamknął issue #13. Selektywny import do Planfile ogłosił powodzenie, ale zapisał w STARTER-009 status `closed`. Następne `ticket list --format json` pominęło rekord, ponieważ `Ticket.status` dopuszcza `open`, `in_progress`, `review`, `done`, `blocked`, `canceled`, `failed`. Także `ticket update --status done` nie odnalazło niepoprawnego rekordu. To przypadek inny niż przetestowana wcześniej zmiana lokalne `done` → GitHub `closed`.

Przyczyna w zainstalowanym Planfile 0.1.126: `planfile/sync/operations.py`, funkcja `_update_local_ticket`, przepisuje `ext_data["status"]` bez normalizacji do modelu lokalnego. Zarejestrowano STARTER-015 i [GitHub issue #21](https://github.com/semcod/search/issues/21). Wymagany test regresji: zdalne zamknięcie → lokalne `done`, walidacja po zapisie, powtórzony import; zachowanie rozróżnienia `canceled`/`failed`, jeżeli jest znane.

Odzyskanie było ograniczone do STARTER-009: zachowano kopię wadliwego YAML, uzyskano `Store.mutation_lock`, zmieniono status na `done`, zweryfikowano model i zapisano przez atomowy writer Planfile wraz z cache. Ponowny odczyt CLI zwrócił prawidłowy rekord. Nie zmieniono kodu ani wersji zainstalowanego Planfile; błąd może wrócić przy kolejnym imporcie takiego zamknięcia. Do czasu poprawki należy weryfikować lokalne statusy po imporcie zdalnych zamknięć.

Receipt odzyskania: SHA-256 `2825eec4b48d841fb4cf71179d43f28ea43d942fa0f4209bb13c6a1ad47de5b7`. YAML przed: `f044c6e2807069270cfa50d20c7ca296707af1216ffd47660a1663d7c504caa5`; po: `ad5c8257da0b10add6986cfdf96608ff7c557de804c38c0bbe9d3e43e3f92243`. Surowe dane pozostają w prywatnym recovery.

W czasie publikacji znaleziono także mylący skrót błędu OneDev: publiczny status wskazywał wcześniejsze, nieblokujące `STD-PACK-MISSING`, podczas gdy właściwym błędem dokumentu był `DOCS_SCOPE`. Zakres dokumentu poprawiono i chronione CI przeszło. Ulepszenie diagnostyki CI zapisano jako STARTER-014 / [issue #20](https://github.com/semcod/search/issues/20).

Wersja 5 uzupełnia historyczny odbiór wersji 4; nie zmienia implementacji wyszukiwarki ani jej pomiarów. Ostatecznie utworzono siedem powiązań STARTER-009..015 ↔ issues #13, #14, #15, #16, #17, #20, #21. Wyszukiwarka i jej dokumentacja są dostarczone; poprawki starego parsera, FTS, Reflex, diagnostyki CI oraz importu Planfile pozostają osobnymi zgłoszeniami.
