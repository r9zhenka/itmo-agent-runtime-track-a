# Planning v2: результаты и evidence кампаний

Статус: source frozen на `fe8b468`. **BAF 72/72 и HumanEval+ 40/40 завершены,
экспортированы и независимо аудированы**. [Результаты и условия](../../planning-v2-report.md),
[просмотр/аудит/новый запуск](../../planning-v2-reproduce.md).

## Подтверждённые проверки

| Файл | Scope |
|---|---|
| [offline.json](offline.json) | 620 offline tests PASS, 88.787 s, 102 source hashes; не live quality. |
| [docker.json](docker.json) | 22/22 actual Docker checks с fixed synthetic model, live calls 0. |
| [guard-and-grader-final-preflight.json](guard-and-grader-final-preflight.json) | 10/10 actual SIGKILL/delayed-create/generation-isolation/обе policy + Docker grading; synthetic, не LLM score. |
| [model-probe.json](model-probe.json) | Read-only probe exact DeepSeek ID/image и T=0/max_tokens=4096 ephemeral options; не generation. |
| [budget-authorization.json](budget-authorization.json) | User authorization и отдельные allocations BAF 3M + HE 2M, всего 5M. |
| [ui-live-event-render.json](ui-live-event-render.json) | 11/11 native Tk checks на завершённом live-потоке; не пользовательское демо. |
| [python312-core-retry.json](python312-core-retry.json) | 104/104 server-core tests на Python 3.12.10 после измерений; поднабор 620, не новые unique tests. |
| [model-postflight.json](model-postflight.json) | Metadata proxy совпали с preflight; provider completions 0, VM services не менялись. |
| [watchdog-preflight.json](watchdog-preflight.json) | Отдельный lifecycle watchdog preflight, не оценка модели. |

Сохранены более ранние snapshots:
[offline-before-portable-image-manifests.json](offline-before-portable-image-manifests.json),
[docker-before-lifecycle-fix.json](docker-before-lifecycle-fix.json),
[docker-final-image-preflight-failed.json](docker-final-image-preflight-failed.json).
Это история исправлений; их статусы не переписываются последующими проверками.
Config digest `234fd811…` и OCI manifest digest sandbox `d7af2264…` обозначают
разные элементы image metadata. В manifest кампаний frozen OCI digest, не config
ID; проверка исходников/среды не должна молча заменять один другим.

## Две новые cohort

BAF: 12 targeted задач × 3 повтора × две policy = 72 слота, cap 3M.
HumanEval+: прежний seed-42 поднабор 20 задач × две policy = 40 слотов, cap 2M.
Denominator — 36 и 20 на policy соответственно даже при ошибках/budget stop.
Обе policy используют **локальный Fedora Docker**; только LLM bridge идёт на
существующий Ubuntu proxy. Старый SSH/FUSE путь исторического HumanEval-пилота
здесь не используется для инструментов.

Завершённый BAF archive:

- [Матрица и summary](baf/report.md), [manifest](baf/manifest.json), [journal](baf/events.jsonl).
- [Независимый финальный аудит](audit-baf-final.json): source 102, полный cohort, aligned summary.
- [Статистика](analysis-baf-final.json) и [разбор ошибок/повторов](baf-readonly-observation.md).
- [Export receipt и SHA-index](export-baf.json):1559 файлов, 12599938 байт, совпадают с source campaign.
- [Фактическая очистка](cleanup-baf-final.json): 0 контейнеров/guard, 72 временные папки удалены.

Strict 35/36 у v1 против 36/36 у v2, checker 36/36 у обеих. Разница — model timeout
`C3@2` v1 после записи корректного кода. Reported 2 215 848; held 130 000;
charge 2 345 848/3M, один settled incomplete RPC, outstanding 0. Цена этого RPC
неизвестна, он не повторялся. Само завершение cohort не означает полный usage.

Raw содержит manifests, candidates, transcripts, per-run events/plan/metadata,
guard readiness logs и scratch cleanup receipts. `.writer.lock` исключён.
Проверка hashes подтверждает сохранённые bytes, не историческое исполнение каждого
байта и не новое независимое grading. Pattern scan — ограниченная проверка,
не security аттестация. Предварительные `live-first-*` и `live-next-three-tasks`
JSON сохранены как ранние срезы; итог находится в final audit выше.

Завершённый HumanEval+ archive:

- [Матрица и summary](humaneval/report.md), [manifest](humaneval/manifest.json), [journal](humaneval/events.jsonl).
- [Независимый final audit](audit-humaneval-final.json), [обе кампании в analysis](analysis-final.json).
- [Подробный разбор](humaneval-readonly-observation.md), [статическое объяснение 132](humaneval-132-static-analysis.md).
- [Export receipt и SHA-index](export-humaneval.json): 682 файла, 3827259 байт.
- [Фактическая очистка](cleanup-humaneval-final.json): 0 owned containers/guard, 40 папок удалены.

У обеих policy base 19/20, plus/strict 18/20; парные outcomes одинаковы.
132 — base PASS/plus FAIL и ambiguity reference semantics; 145 — model
finish_reason=length при 4096 output tokens, до реализации. Оценки и лимиты
не менялись, feedback от checker не передавался генератору.

| Кампания | Reported | Held | Admission charge | Cap |
|---|---:|---:|---:|---:|
| BAF | 2,215,848 | 130,000 | 2,345,848 | 3,000,000 |
| HumanEval+ | 610,218 | 0 | 610,218 | 2,000,000 |
| Operational totals | 2,826,066 | 130,000 | 2,956,066 | 5,000,000 |

Перераспределения не было. Качество разных benchmark не объединено в общий score.
Удорожание v2 наблюдается в обеих когортах; улучшение качества кода не показано,
поэтому v2 остаётся opt-in. Полный вывод — в [отчёте](../../planning-v2-report.md).

Первый Python 3.12 preflight не запустил тесты из-за PermissionError самой
обвязки на /root/.ssh. Сохранены [failed receipt](python312-core.json),
[log](python312-core.log) и [исходный helper](check_python312.py).
Исправлялась только обвязка: [portable helper](check_python312_portable.py),
[PASS receipt](python312-core-retry.json), [log](python312-core-retry.log).
Ни один frozen source файл не менялся; execution hash указан в каждом receipt.

Рабочие исходные кампании находятся под `results/planning-ab/` и не изменялись.
Публичные архивы выше проверяются read-only; writer CLI против них запускать не нужно.

Старые [351 BAF attempts](../cp3/final-campaign/README.md) и
[40 HumanEval attempts](../humaneval-plus/pilot/README.md) остаются отдельными
кампаниями; их raw и оценки не изменяются.

## Независимый read-only audit

[audit_experiment.py](audit_experiment.py) использует только stdlib, без импорта
ledger/runtime, Docker, provider calls, исполнения candidates или записи в campaign.
[test_audit_experiment.py](test_audit_experiment.py) содержит synthetic regressions.
Аудитор проверяет frozen cohort/order, hash chain, intents/settlements, no-retry,
reserve accounting, SHA/stat/path/base64 bounds artifacts, raw usage и source
hash inventory. Summary сверяется с replay, а не принимается за источник истины.

Во время live append можно получить bounded prefix snapshot:

```bash
python3 -B docs/evidence/planning-v2/audit_experiment.py \
  --campaign results/planning-ab/baf-v1-v2-seed42 --source-root . \
  --output /tmp/planning-baf-prefix-audit.json
```

Повторить для HE, заменив campaign path и output. Для финальной полной проверки
добавить `--require-complete`; она требует все frozen slots, source root и aligned
summary. Output создаётся через x-create и должен отсутствовать. Во время работы
summary может отставать от journal; это показывается отдельно. Missing responses
и incomplete usage не подменяются нулём или придуманным ответом.

`--source-root` должен указывать на source checkout `fe8b468`, чей fingerprint
совпадает с manifest. Из более позднего клона можно создать отдельный checkout:

```bash
git worktree add --detach ../project-a-planning-source fe8b468
```

После этого передайте `--source-root ../project-a-planning-source`; raw не меняйте.
Аудит подтверждает текущее совпадение файлов с frozen hashes, но не выдаёт их за
независимую историческую аттестацию каждого исполненного байта. Process restart
boundaries не входят в journal: структурная no-retry проверка не является
полной process-level no-resume attestation.

## Summarize и бюджет

`python3 -B -m scripts.planning_experiment summarize --campaign PATH` не вызывает
модель, но берёт exclusive writer lock и перезаписывает derived summary/report.
Во время активного batch его не запускать; допустим только между batches после
согласования с supervisor. Встроенный CLI `audit` тоже использует writer и не
заменяет независимый read-only auditor.

Known usage — нижняя граница по всем сообщённым tokens. Held — весь
`max(reserve, reported)` по incomplete/unsettled calls. Charge — complete usage
плюс held по неизвестным calls; **known + held может дважды включить partial
reported usage**. Reservations не являются provider billing. Ошибочные/неизвестные
попытки не удаляются и не повторяются для улучшения счёта.

Полнота, outcomes и cleanup обеих кампаний подтверждены выше. Postflight не
является deployment, новым GitHub CI или пользовательским GUI demo.
