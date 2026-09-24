---
{
  "schema": "wellmanifest.docs/document/v1",
  "id": "acceptance",
  "kind": "analysis",
  "version": 3,
  "title": "Semcod Search: implementacja, bieżące zadania i odbiór",
  "status": "implemented",
  "owner": "semcod/search",
  "created": "2026-09-09",
  "updated": "2026-09-24",
  "review_after": "2026-10-09",
  "source_revision": "f0ac11a63dd60967a3aa8494f1eae493fbf0e9b3",
  "affected_repositories": ["semcod/search"],
  "evidence": [
    "repo://semcod/search/3dcd061571a8cb78d2c98e8fcab7da2f32b9d5ac/subactor_search",
    "repo://semcod/search/3f8db992455df41a037948f14b77c641924f6810/test_search.py",
    "https://www.sqlite.org/fts5.html"
  ]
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
