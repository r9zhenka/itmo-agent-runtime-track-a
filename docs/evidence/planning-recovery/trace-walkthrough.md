# B6.1@1: как выглядит план в реальном trace

Это две успешные попытки из **запечатанного исторического пилота**,
не из остановленной recovery-фазы. Задача — написать `slugify` в `solution.py`:
Unicode NFKC → casefold → сохранить alphanumeric → свернуть разделители в `-`.
Обе generation/cleanup успешны; независимый Docker checker дал **9/9 PASS**.
Ни кандидат, ни checker для этого разбора повторно не запускались.

| Policy | Handle | Model calls / tools | Collector duration |
|---|---|---:|---:|
| plan-execute | `b54b74621d0d4040ae88040f389d9520` | 7 / 7 | 76 983,696 мс |
| plan-execute-v2 | `9516aca785ba4c129471bab96e600e15` | 8 / 9 | 78 725,585 мс |

`seq` ниже — ordinal в **событиях конкретного run**, а номера `001…008`
обозначают model request/response, начиная с 1. Это разные счётчики.

## V1: план — текст в разговоре

[Первый request](../planning-v2/baf/transcripts/b54b74621d0d4040ae88040f389d9520/001-request.json)
содержит `tools=[]`; [первый response](../planning-v2/baf/transcripts/b54b74621d0d4040ae88040f389d9520/001-response.json)
— обычный текст `## Plan`. В [events](../planning-v2/baf/runs/b54b74621d0d4040ae88040f389d9520/events.json)
это model event **seq 2**, `step=0`, `phase=plan`.

- **Seq 3–12:** execute-turns; `RunCommand` показывает папку, затем `ReadFile`
  читает `task.md`, исходный stub и публичные тесты.
- **Seq 13–15:** модель вызывает `WriteFile(solution.py)`, запись успешна.
- **Seq 16–18:** `RunCommand` запускает публичный unittest: 2 tests, OK, exit 0.
- **Seq 19–21:** дополнительные выбранные моделью примеры, exit 0.
- **Seq 22–23:** последний model response и terminal `success`.

[Архив plan](../planning-v2/baf/runs/b54b74621d0d4040ae88040f389d9520/plan.json)
равен `{"v":0,"plan":null}`: текстовый план есть в transcript,
но отдельного versioned plan snapshot у этой policy нет.

## V2: план — отдельные структурированные данные

В [первом request](../planning-v2/baf/transcripts/9516aca785ba4c129471bab96e600e15/001-request.json)
доступны `ReadFile`, `ListFiles`, `SearchFiles`, `write_plan`; `WriteFile` и
`RunCommand` ещё не рекламируются модели. [Events](../planning-v2/baf/runs/9516aca785ba4c129471bab96e600e15/events.json):

| Seq | Наблюдаемое действие |
|---|---|
| 2 | Начальный plan snapshot: revision **0**, items пусты, state `running` |
| 3–12 | Два inspect-turns; ListFiles и ReadFile возвращают папку, условие, stub и публичные тесты |
| 13–16 | [Response 003](../planning-v2/baf/transcripts/9516aca785ba4c129471bab96e600e15/003-response.json): `write_plan(revision=0, items=…)`; snapshot **revision 1** на seq 15 |
| 17–19 | WriteFile создаёт реализацию, результат успешен |
| 20–22 | Публичный unittest: 2 tests, OK; в stdout `EXIT=0`, внешний exit_code тоже 0 |
| 23–25 | Дополнительные выбранные моделью примеры, exit 0 |
| 26–29 | [Response 007](../planning-v2/baf/transcripts/9516aca785ba4c129471bab96e600e15/007-response.json): `write_plan(revision=1, items=…)`; snapshot **revision 2** на seq 28 |
| 30–32 | Последний model response; seq 31 переводит snapshot в `success`, revision остаётся **2**; seq 32 — terminal success |

На revision 1 три шага: `impl=in_progress`, `test=pending`, `edge=pending`.
На revision 2 все три — `completed`. [Request 007](../planning-v2/baf/transcripts/9516aca785ba4c129471bab96e600e15/007-request.json)
содержит уже полученные ответы tools, а [финальный plan](../planning-v2/baf/runs/9516aca785ba4c129471bab96e600e15/plan.json)
хранит session/run binding, revision, items и state отдельно от итогового текста.
Полная замена с ожидаемой revision делает обновления явными; статусы выставляет агент.

## Где находится вердикт о правильности

Публичные тесты и собственные примеры выше — наблюдения **во время generation**.
Они не заменяют независимый checker, а `completed` не доказывает правильность кода.
После сохранения результата collector запускает отдельный Docker checker:
в журнале v1 `solution_finished` **736** → [grade_finished 737](../planning-v2/baf/events.jsonl#L737),
v2 `solution_finished` **755** → [grade_finished 756](../planning-v2/baf/events.jsonl#L756).
В обоих grade: backend `docker`, checks_run/checks_passed **9/9**, passed=true;
эти grade также сохранены в [summary](../planning-v2/baf/summary.json).

Hidden checker inputs и grade не передавались модели. Collector duration включает
runtime cleanup и capture, но не этот независимый grading. Здесь v2 добавил явные
шаги, revisions и доступный архив прогресса; одна пара с одинаковым verdict
не доказывает прирост качества, скорости или причинное превосходство policy.
