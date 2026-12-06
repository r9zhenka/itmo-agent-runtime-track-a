# Что означает duration_ms в полном сравнении

Метрика — сохранённый **collector result.duration_ms**, а не duration terminal event Harness.
Нормальный путь использует `time.monotonic()` от `planning_adapter.py:198` до `:294`.

Включены подготовка workspace и runtime/session, planning, model calls, рабочие инструменты,
синхронное сохранение RPC transcripts, runtime cleanup, snapshot рабочей папки и сохранение events/plan.
Не включены независимый grading, последующий `campaign.finish`, запись summary/report,
очистка всего batch и промежутки между пакетами.

Подпись для таблиц: **длительность генерации, runtime cleanup и сохранения snapshot;
монотонные часы, без независимого grading**. Это не model-only latency и не полное время кампании.

В исключительном adapter-exception пути collector использует внешний монотонный интервал,
который начинается до mkdtemp. Поэтому общее определение — сохранённая длительность попытки collector.

Median — statistics.median по всем finished исходам с конечной неотрицательной duration.
P95 — nearest rank, ceil(0.95 × N). Отсутствующие duration учитываются отдельно и не заменяются нулями.
HumanEval timing в итоговых таблицах разделён на historical pilot, native до границы 38 попыток
и native после проверки прокси. Общий speed ratio между фазами не рассчитывается.

Связанные строки frozen source:

- external_benchmarks/planning_adapter.py:198–294 — normal generation timer и cleanup/snapshot.
- external_benchmarks/agent_adapter.py:65–83 — синхронные metering/transcripts.
- scripts/planning_experiment.py:384–410 — exception fallback, finish и последующий grading.
- scripts/planning_experiment.py:218–228 — median и nearest-rank p95.
- docs/evidence/planning-full/analyze_results.py:113–129 — независимый расчёт.

Это статический разбор кода, без model/Docker/candidate calls и без изменения измерений.
