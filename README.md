# Semcod Find

Pakiet `find` łączy lokalne wyszukiwanie projektów Semcod z biblioteką Dune.
Wymaga Pythona 3.11 lub nowszego i SQLite z FTS5. Wyszukiwanie działa bez klucza LLM.

## Instalacja i aktualizacja z Dune

    python3 -m pip install --upgrade find
    python3 -m find index --root ~/github
    python3 -m find projects --pattern '*/*bench*'
    subactor-search ask 'text:"uribench" limit:10'

W Pythonie użyj `from find import ask, projects`. Działa również dotychczasowe
`python3 -m subactor_search`. Instalacja pozostawia systemową komendę `find` bez zmian.
Przy odczycie `--db` ma pierwszeństwo. Jeśli nie ustawiono `XDG_CACHE_HOME`
i brakuje prywatnego indeksu, wyszukiwarka korzysta z istniejącego indeksu
usługi w `$XDG_STATE_HOME/subactor-search/index.sqlite` (domyślnie
`~/.local/state/subactor-search/index.sqlite`). Aby zaktualizować indeks
usługi, wskaż go jawnie przez `--db` przed poleceniem `index`.

Użytkownicy `find` 0.1.62 zachowują importy `dune` oraz polecenie `dune`.
Źródłem modułów Dune jest wydanie 0.1.62. Zmiany obejmują importy wewnętrzne,
obsługę wersji, logowanie i przykładową konfigurację. Dune korzysta z PyYAML,
Pydantic 2 i Requests. Jeśli aplikacja bezpośrednio korzysta z innych
zależności wcześniejszego wydania, zadeklaruj je we własnym projekcie.

## Uruchomienie

Z katalogu repozytorium, bez instalowania pakietu:

    PYTHONPATH=src python3 -m subactor_search index --root ~/github
    PYTHONPATH=src python3 -m subactor_search ask "Jak uruchomić semcod/todocs?"
    PYTHONPATH=src python3 -m subactor_search ask 'project:subactor/registry topic:stack'
    PYTHONPATH=src python3 -m subactor_search ask 'Jakie aktualne zadania ma subactor/platform?'
    PYTHONPATH=src python3 -m subactor_search ask 'project:subactor/platform kind:task text:"uvicorn workers"'
    PYTHONPATH=src python3 -m subactor_search ask 'org:autogrammar text:documentation kind:docs limit:5'
    PYTHONPATH=src python3 -m subactor_search projects --pattern 'semcod/*'
    PYTHONPATH=src python3 -m subactor_search benchmark
    PYTHONPATH=src python3 -m subactor_search serve --port 8766

Instalacja w środowisku Python:

    python3 -m pip install -e .
    subactor-search ask "Jak uruchomić semcod/todocs?" --json

API lokalne:

    curl --get http://127.0.0.1:8766/search --data-urlencode 'q=project:semcod/todocs topic:install'
    curl http://127.0.0.1:8766/health
    curl --get http://127.0.0.1:8766/projects --data-urlencode 'pattern=subactor/*'

Indeks domyślnie: ~/.cache/subactor-search/index.sqlite (respektuje XDG_CACHE_HOME).
Własna baza: opcja --db przed komendą.
Każde index odświeża snapshot; --org ogranicza zakres, np. --org semcod.
Źródłowe repozytoria są tylko odczytywane.

## Co dostajesz

- Mapę projektów, metadanych, języków i deklarowanych zależności.
- DSL oraz jawne tłumaczenie pytań PL/EN na DSL.
- Odpowiedzi z cytatami, ścieżką, liniami, hashem źródła i datą indeksowania.
- Informację o ograniczonym pokryciu, wieku danych i błędach odświeżenia.
- Odczyt kodu, Markdown, konfiguracji i istniejących raportów analizatorów.
- Lokalny benchmark odróżniający czas indeksowania od czasu zapytania.

NL v1 wykorzystuje reguły, słownik i wyszukiwanie tekstowe. Odpowiedź jest
wyciągiem dowodów, a nie generatywną analizą dowolnego problemu.
Brak wyniku nie oznacza braku funkcji w projekcie.

## Weryfikacja

    PYTHONPATH=src:. python3 -m pytest -q
    ./project/governance-check.sh

[Testy, DSL, architektura, pomiary i ograniczenia](docs/analysis/acceptance.md).
[Indeks dokumentacji](docs/README.md).

Bieżące zadania: `topic:tasks` / `kind:task` indeksują tylko README ticketów
ze statusem IN_PROGRESS, BLOCKED albo PLAN. Najwyższe numery mają pierwszeństwo
w limicie plików. To deklaracje głównego checkoutu, bez weryfikacji terminalnych
receipts, SQLite ticket storage ani zawartości innych worktrees. Logi uczestników
i intent.json nie wchodzą do indeksu.

Test odbiorczy na lokalnej flocie (przypadki obserwowane 2026-09-09):

    PYTHONPATH=src python3 tests/acceptance_fleet.py

Sprawdza CLI, HTTP, oczekiwane źródła bieżących zadań, hash pliku, zakres linii
oraz limit 15 sekund; wymaga wcześniej odświeżonego indeksu.
