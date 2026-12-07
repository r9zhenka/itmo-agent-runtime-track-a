# Результаты экспериментов

[Единая сводка](../docs/cp3-report.md) включает все проведённые сравнения.
Рабочие generated outputs в `results/` по умолчанию игнорируются Git; публичные
проверенные снимки сохранены в `docs/evidence/` вместе с hashes и исходными версиями.

| Набор | Покрытие | Где смотреть |
|---|---|---|
| Основной БАФ: baseline / plan-execute / verify-final |351/351, завершён|[Матрица](../docs/evidence/cp3/final-campaign/corrected/corrected-matrix.md), [метрики](../docs/evidence/cp3/final-campaign/final-metrics.md)|
| Полный HumanEval+: plan-execute / plan-execute-v2 |328/328, завершён|[Сравнение и164-task matrix](../docs/evidence/planning-recovery/comparison-report.md), [raw](../docs/evidence/planning-recovery/final-raw/humaneval/export.json)|
| Расширенный БАФ v1/v2 |176/234, частичный;58 не начаты|[39-task matrix](../docs/evidence/planning-recovery/comparison-report.md), [partial raw](../docs/evidence/planning-recovery/final-raw/recovery-stop4/export.json)|

[Метрики JSON](../docs/evidence/planning-recovery/comparison-metrics.json),
[команды воспроизведения без API](../docs/evidence/planning-recovery/comparison-reproduce.md).
Разные эксперименты имеют отдельные условия; их scores не складываются в один рейтинг.
