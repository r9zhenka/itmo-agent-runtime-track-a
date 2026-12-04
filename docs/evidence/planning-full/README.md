# Full planning A/B evidence

Статус: платный запуск начат 4 декабря 2026 года. Supervisor выполняет
HumanEval+, затем БАФ; полных результатов ещё нет. Исходники зафиксированы на
`beab3df93859fe83bd086f219f7113858e1f5404` (106 файлов).
[Протокол и бюджет](../../planning-full-experiment.md), [пилот](../../planning-v2-report.md).

- [Budget authorization](budget-authorization.json): 15M total, включая reuse.
- [654 offline tests](offline.json), [log](offline.log): PASS, без provider calls.
- [Все входные данные](input-preflight.json): 39 BAF и 164 HumanEval, без выполнения решений.
- [Model/images metadata](model-and-image-probe.json): provider completions 0, прежние images и proxy.
- [Preregistration](preregistration.json): исходные manifest hashes, лимиты и порядок запуска;
  provider calls до регистрации — 0.
- Начальные native audits: [HumanEval+](initial-humaneval-audit.json), [БАФ](initial-baf-audit.json).
  Проверены реальные frozen manifests и source inventory; native admissions ещё не было.
- Начальные union audits: [HumanEval+](initial-humaneval-union.json), [БАФ](initial-baf-union.json).
  Подтверждены старые архивы и точное разбиение полного набора; это не финальные scores.
- Real-Docker guard preflight: [HumanEval+](guard-humaneval.json), [БАФ](guard-baf.json):
  по 10 проверок PASS, включая cleanup, всего 20; provider calls — 0.
- [Native audit](audit_experiment.py) и [его тесты](test_audit_experiment.py).
- [Native descriptive analysis](analyze_results.py) и [тесты](test_analyze_results.py).
- [Независимое union aggregation](aggregate_full.py) и [тесты](test_aggregate_full.py).

Native audit проверяет только remaining ledger: 81/144 keys. Aggregate проверяет
все 117/164 task@repeat с учётом старых данных, отсутствие overlap, сохранение
old FAIL/unknown reserve и раздельные timings фаз. Старые calls не импортируются
как новые. Начальный native allowance — 12 043 934; прежний неизвестный reserve 130 000
сохранён в reused charge. `Native complete` не означает `full complete` без
проверки union. Полные показатели качества появятся только после фактического завершения.
