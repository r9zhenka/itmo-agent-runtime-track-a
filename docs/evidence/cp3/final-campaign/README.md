# Финальная кампания ЧП3: 351/351

39 задач × 3 повтора × 3 реальные policy на одной
`deepseek-ai/DeepSeek-V4.1-Flash-1017`; campaign ID `cp3-20261201-frozen`.
Выбрана **plan-execute**, 114/117 после аудита; baseline 106/117, verify 102/117.
[ADR 0012](../../../adr/0012-final-harness-selection.md) и
[итоговый отчёт](../../../cp3-report.md) объясняют цену и ограничения выбора.

## Исходные наблюдения

[Original matrix.md](original/matrix.md), [matrix.json](original/matrix.json):
351 unique attempts, coverage complete, 321 PASS (105 baseline, 114 plan, 102 verify).
[Независимый audit](independent-audit-original.json) воспроизводит метрики и
бюджет без новых обращений к модели.

В `original/` сохранены точные байты трёх raw JSONL и events JSONL, manifests,
config, budget, pilots, recovery и authorization. [Archive SHA256](original/archive-sha256.json)
фиксирует snapshot. Измеряемый source `2d13990` / fingerprint `e7d5074d…` неизменен;
поздний MAIN client guard не входил в CLI измерения.

## Равномерная версия оценки

[Corrected matrix.md](corrected/corrected-matrix.md),
[JSON](corrected/corrected-matrix.json), [combined 351 records](corrected/corrected.jsonl),
[audit.json](corrected/audit.json), [snapshots](corrected/snapshots.json),
[независимый corrected audit](independent-audit-corrected.json).

Все 9 B5.4 повторно оценены как данные: только baseline B5.4#2 FAIL→PASS,
321→322 PASS. Остальные 342 записи сохранены без переоценки, исходные
raw/events/manifests не изменены. Новых generation calls, Docker runs или импорта
кандидатов при коррекции нет. Это отдельный evaluation fingerprint, не подмена
collector provenance. Audit явно ограничен сохранёнными событиями и bounded data
snapshots; он не аттестует историческое состояние workspace вопреки внешним правкам.

## Метрики, базис и отказы

- [final-metrics.md](final-metrics.md): обе оценки, B1–B9/C1–C4, повторные доли,
  reported tokens/unknown usage, generation/duration, реальные N.
- [full-review.md](full-review.md): конкретные расхождения, API/tool/timeout/
  collector failures и границы причинных выводов.
- [Candidate artifacts.md](candidate-artifacts.md), [JSONL](candidate-artifacts.jsonl):
  54 code attempts/216 files, 212 read/4 missing. Текущие bytes/hashes/read errors,
  **не историческая аттестация grader**. Код при capture не исполнялся.

Corrected scores 106/117, 114/117, 102/117; C1–C4 totals 9/12,12/12,11/12.
У plan C2/C4 все нужные B и C прошли (`compatible_on_tested_tasks`); остальные
сочетания `basis_not_perfect`. Универсальное свойство базиса не доказано.
Provider/time-order/concurrency/budget confounds сохранены; три collector FAIL
не удалены и не превращены в PASS.

Scored reported tokens 6290231, uncertain usage 26. Conservative charge 110245813
при cap 200M — резервирование, не фактический bill. Три восстановленных verify
client timings неизвестны, N=114 вместо 117; серверные времена их не заменяют.

## Завершение и deployment

[Unit exit](unit-exit.json): coverage complete 351, exit 1 означает наличие FAIL,
не прерывание. [Resources](resources.json) на `2026-12-02T07:10:50Z`:
117 final-cohort sessions closed, running conversations 0, active containers/
helpers/guards/rclone/FUSE 0. Проверка не делала модельных запросов.

[Selected policy deployment](selected-policy-deployment.json) на
`2026-12-02T07:13:06Z`: HARNESS_POLICY=plan-execute сохранён на Ubuntu,
пересоздан только harness; source/images/model/параметры/лимиты совпадают
с frozen manifest, generation requests 0, API secrets не возвращены с VM.
Это операционное действие после измерения, не дополнительный quality run.

## История и проверки реализации

Исходный 100M stop на 288/351 и [архив 288](../campaign/README.md) неизменны.
[Явное разрешение 200M](../budget-authorization-200m.json) и
[versioned continuation](../authorized-continuation/prepare.json) перенесли
старые charge/FAIL, выполнив только 63 never-started слота. Исходные неудачи не
генерировались повторно. Recovery metadata находится в original/recovery.

Последняя [MAIN offline suite](../current-validation/authorized200-offline.json)
**336/336 PASS, 73.695 s**; Ubuntu [291 tests/15 integration steps](../ubuntu/summary.json)
имеет отдельный source scope. Это не новый GitHub CI run или доказательство
личной репетиции/actual user GUI demo. Все snapshots сохраняют собственные границы.

## Переносимая проверка и публикация

[Snapshot replay](snapshot-replay.md) воспроизводит исправление всех 9 B5.4
из опубликованных snapshots и событий: исходные workspaces, Docker, сеть и модель
не нужны. [Результат](snapshot-replay.json): 9/9 оценок совпали, 342 прочих записи
неизменны; имена файлов, размеры и SHA проверены до записи временных данных.

[Финальная проверка секретов](secret-review.json) сравнивает публикуемые файлы
с текущими токенами сервисов на Ubuntu и локальной `.env` Fedora, включая
дополнительные HTTP identities. Сами ключи и значения токенов не возвращаются.
Исторический secret-review остаётся отдельным снимком.
