# ЧП3: происхождение итоговых данных

**Кампания завершена 351/351 live attempts**, 39 задач × 3 повтора × 3 policy на
`deepseek-ai/DeepSeek-V4.1-Flash-1017`. Выбрана **plan-execute**, 114/117 после
uniform-аудита против 106/117 baseline и 102/117 verify-final:
[ADR 0012](../../adr/0012-final-harness-selection.md), [отчёт](../../cp3-report.md).
Это выбор по наблюдаемому результату, с provider/time-order/concurrency/budget
confounds, без утверждения причинного превосходства.

## Финальная кампания

[Путеводитель архива](final-campaign/README.md) связывает:

- [Original matrix](final-campaign/original/matrix.md), 351 наблюдение, 321 PASS,
  исходные raw/events/manifests/config/budget/pilots/recovery/authorization.
- [Corrected matrix](final-campaign/corrected/corrected-matrix.md), 322 PASS,
  [combined 351 JSONL](final-campaign/corrected/corrected.jsonl) и
  [uniform audit](final-campaign/corrected/audit.json). Проверены все 9 B5.4;
  только baseline B5.4#2 FAIL→PASS, 342 другие записи не затронуты. Коррекция
  не исполняет код и не вызывает LLM/Docker; raw/events/manifests неизменны.
- [Независимый original audit](final-campaign/independent-audit-original.json)
  и [corrected audit](final-campaign/independent-audit-corrected.json): полное
  покрытие, unique attempts и воспроизведение метрик обеих версий.
- [Полные метрики](final-campaign/final-metrics.md) и
  [review](final-campaign/full-review.md): группы B1–B9, C1–C4, цена/время/разброс,
  реальные FAIL и ограничения вывода.
- [Candidate artifacts](final-campaign/candidate-artifacts.md),
  [JSONL](final-campaign/candidate-artifacts.jsonl): 54 code attempts/216 artifacts,
  212 read/4 missing. Это текущие bytes/hashes/read errors после очистки,
  не историческая grader attestation. Кандидаты не исполнялись/не импортировались.
- [Resources](final-campaign/resources.json): 117 финальных сессий closed, running
  conversations 0, containers/helpers/guards/rclone/FUSE 0. [Exit 1](final-campaign/unit-exit.json)
  означает полный сбор с FAIL, не прерванный collector.
- [Deployment](final-campaign/selected-policy-deployment.json) подтверждён
  `2026-12-02T07:13:06Z`: HARNESS_POLICY=plan-execute, пересоздан только harness,
  source/images/model/лимиты совпадают с frozen manifest; generation requests 0.
  Секреты остались на VM. Это действие после измерений, не новый scored run.

Reported scored tokens 6290231, usage uncertain у 26 попыток; с ранее учтёнными
CP3 manual/pilots/aborted runs известно 6631228. Conservative charge 110245813/200M
не равна provider consumption: unknown-usage резервы не обнулены.

## Модель, source и границы измерения

[Provider models](provider-models.json) фиксирует одну доступную ключу модель
на 2026-12-01; [eligibility](../../model-eligibility.md) — основание допуска.
[ADR0011](../../adr/0011-harness-comparison.md) зафиксировал алгоритмы до результатов.
Измеряемый commit `2d13990`, source fingerprint
`e7d5074d63e1afe68e8607b8dff8d7dec7233639522756c202ed5fd11f7e51f1` не менялись.
Внешний [authorization adapter](authorized-continuation/prepare.json) версионирует
новый cap контроллера, не измеряемый runtime/CLI.

Frozen CLI сохраняет прежний watch/retry до900s. Более поздний MAIN
`RemoteClient.event_batch()` guard проверен отдельно и не измерен этой матрицей.
Он завершает чтение при подтверждённо умершем helper, сохраняя transient SSE
retry для живого процесса. Серверный final/closed не доказывает неизвестный
исторический OS exit SSH-helper; unit-тест не восстанавливает отсутствующий факт.

## Приёмка реализации: разные snapshots

- [Ubuntu summary](ubuntu/summary.json): 291 offline tests, 15/15 integration
  steps и cleanup PASS, [129-file snapshot](ubuntu/source-manifest.json).
  Docker isolation/hardening/hidden grader, SSH/FUSE, helper/manager/harness SIGKILL,
  SQLite restart/two-owner API. Synthetic39/39 и recorded9/9 имеют
  quality_evaluation=false и не являются live-оценкой модели.
- [Fedora preparation](../cp3-preparation/fedora-validation.json): 301 tests.
- [MAIN UI/checker stage](current-validation/fedora-validation.json): 326 tests,
  [scope](current-validation/source-scope.json). Исходный frozen checker не заменён.
- [MAIN client fix](current-validation/client-fix-validation.json): 330 tests,
  [scope](current-validation/client-fix-source-scope.json), включая 4 remote-events regressions.
- Историческая [MAIN offline suite на этапе завершения кампании](current-validation/authorized200-offline.json):
  **336/336 PASS, 73.695 s**, failures/errors/skips 0, `2026-12-02T06:05:32Z`.
  Добавлены 6 authorization-adapter tests; source hashes сохранены в отчёте.
  Docker integration/live generation эта suite не запускала.
- [Tk fake-client check](ui/validation.json), [script](ui/tk_fake_client_check.py)
  проверяет callbacks/history/reconnect без модели; не подтверждает actual user GUI demo.

Новый GitHub CI run, личная устная репетиция или единая полная приёмка всех
вспомогательных scripts одной ревизией не заявляются.

## Исторические остановки и восстановление

[Исторический архив 288](campaign/README.md) и его partial matrix сохранены
неизменно; они не заменяют финальную 351. Collector SIGTERM recovery добавил
три реально начатые cancelled attempts как FAIL по существующим SSE, без ретраев:
[recovery](collector-interruption/recovery-applied.json). Для B3.3 labels 1/2 — новое
bookkeeping, историческая привязка к repeat/workspace неизвестна. Три отсутствующих
client timings не выдуманы; verify N=114. Три внешних FAIL остаются confound,
не объявлены алгоритмической ошибкой модели и не превращены в PASS.

При cap 100M guard остановился на 288/351 с charge 96415844:
[исторический stop audit](collector-interruption/budget-stop-audit.json).
Пользователь явно разрешил 200M `2026-12-02T05:46:40Z`:
[authorization](budget-authorization-200m.json). [Preparation](authorized-continuation/prepare.json)
сохранил 288 старых записей/charge, [start 05:57:43Z](authorized-continuation/start.json)
запустил только 63 never-started слота. Output завершённой кампании — MAIN
`results/cp3/campaign-20261202-authorized200`; старые каталоги не переписаны.

[Baseline restore](collector-interruption/baseline-restore.json) — операционное
действие при историческом стопе, не выбор пары. [Proxy supervisor](operations/README.md),
[handover](operations/handover.json) и [metadata validation](operations/live-validation.json)
фиксируют восстановление прежних forwards без generation requests. Итоговый
plan-execute deployment имеет отдельное доказательство выше.
