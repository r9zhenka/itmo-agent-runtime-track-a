# Full planning A/B evidence

Статус: preflight, платные admissions ещё не начаты.
[Протокол и бюджет](../../planning-full-experiment.md), [пилот](../../planning-v2-report.md).

- [Budget authorization](budget-authorization.json):15M total, включая reuse.
- [654 offline tests](offline.json), [log](offline.log): PASS, без provider calls.
- [Все входные данные](input-preflight.json):39 BAF и164 HumanEval, без выполнения решений.
- [Model/images metadata](model-and-image-probe.json): provider completions0, прежние images и proxy.
- [Native audit](audit_experiment.py) и [его тесты](test_audit_experiment.py).
- [Native descriptive analysis](analyze_results.py) и [тесты](test_analyze_results.py).
- [Независимое union aggregation](aggregate_full.py) и [тесты](test_aggregate_full.py).

Native audit проверяет только remaining ledger81/144keys. Aggregate проверяет
все117/164 task@repeat с учётом старых данных, отсутствие overlap, сохранение
old FAIL/unknown reserve и раздельные timings фаз. Старые calls не импортируются
как новые. Полное качество появится только после фактического завершения.
