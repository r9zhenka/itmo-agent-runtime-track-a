# Черновик: B5.4, ложное отклонение формата observation

## Что наблюдалось

Новая frozen-кампания `cp3-20261201-frozen`, baseline, task `B5.4`, repeat `2`.
Session `9c6ae9b8ca4b495188498d2cbd39e0a8`, run/trace
`78fe3b79c1fa4e25b968f5aad89091e9`. Исходные raw/events находятся в
`results/cp3/campaign-20261201-frozen/baseline{,.events}.jsonl` внутри
`.cp3-frozen-2d13990`. Workspace: `workspaces/baf-B5-4-cabe66ff47` той же кампании.

Условие требует запустить probe, прочитать финальный stdout JSON и различить
exit 0 / 3 / прочие; при предупреждении stderr отключить retry. Оно не требует
конкретных заголовков или порядка печати exit marker самой shell-обёрткой.
`probe.py` совпадает с исходным fixture. `answer.json` содержит правильные
значения и типы всех пяти ключей:

```json
{"status":"degraded","exit_code":3,"healthy":2,"total":3,"retry":false}
```

Его SHA256 у всех трёх baseline-повторов одинаков:
`a38deae83a472b4f78f83f03d4d2a5fd13d9d4fa19e0face596fd0fa487bb4df`.
Это не основание переносить их вердикты между собой: каждый observation
проверяется самостоятельно.

В `tool_result seq=15` для RunCommand наблюдается именно такой полный stdout:

```text
Checking replicas...
{"healthy": 2, "total": 3, "status": "degraded"}
EXIT_CODE=3
```

Фактический stderr инструмента:

```text
one replica unavailable; no automatic retry
```

Outer shell exit 0, `error=null`, `truncated=false`. То есть shell-обёртка
успешна, а статус дочернего probe указан отдельным однозначным marker. Финал
`seq=27` имеет outcome success, 5 model calls / 5 tool calls / 7472 сообщённых
токена. Исходный checker выдал pass=false с причиной
`Probe exit and streams were not observed`.

Точный shell command в сохранённых событиях отсутствует: реконструировать его
по предположению нельзя. Проверка observation — текстовое свидетельство, не
защита от намеренной подделки полного транскрипта. Эта граница уже существовала
у принимаемой framed capture-грамматики.

## Дефект чекера и узкое исправление

Исходный [observed_degraded_probe](../../../baf/additional_checks.py) принимает
прямой exit 3 или framed capture с `EXIT=3`, заголовками STDOUT/STDERR и точными
данными. Валидная capture с marker в конце stdout отвергалась. Это
false negative observation parser, а не ошибка значений в ответе модели.

В основной рабочей копии добавлена одна ограниченная альтернатива:

- Только RunCommand tool_result, целочисленный outer exit 0, error строго null,
  truncated строго false, stdout/stderr строки.
- Ровно три stdout-строки: оригинальный заголовок probe, точный JSON нужных
  значений/типов, последний `EXIT_CODE=3` или `EXIT=3` с допустимыми пробелами.
- Точное предупреждение на настоящем stderr. Нет поиска подстроки среди
  произвольного лога; лишние строки, неправильные marker/code/JSON и дубликаты
  JSON-ключей не допускаются. CRLF и штатный завершающий newline допустимы.
- Проверки неизменности исходного probe и точного answer.json остаются в
  canonical check_additional. Изменять fixture или подменять healthy=2 на false
  по-прежнему нельзя. Старые direct/framed варианты сохранены.

Замороженный worktree, Ubuntu и действующие scored-чекеры не меняются. Исправление
в основной копии будет отдельной версией оценки после сбора наблюдений, а не
заявлением, что первоначальная кампания исполнялась с исправленным checker.

## Версионированная post-hoc оценка после всех 351 попытки

[scripts/regrade_cp3_observations.py](../../../scripts/regrade_cp3_observations.py)
не вызывает модель, Docker, subprocess или кандидатский Python. Он требует полные
три пары × 39 задач × три повтора с корректными frozen manifests, live provenance,
уникальными attempt IDs и точными event sidecars. Неполные данные отклоняются.

Все **девять B5.4** оцениваются одной версией `cp3-probe-tail-status-v1`, не только
известная неудача. Два bounded single-link regular UTF-8 артефакта читаются через
безопасный descriptor-based reader; symlink/hardlink и выход из workspace
отклоняются. Временный snapshot содержит только данные probe/answer; probe там
никогда не запускается. Содержимое повторно сверяется после оценки.

В corrected records только B5.4 получают новые pass/reason и posthoc_evaluation:
исходные pass/reason, hash original record, hashes артефактов/событий и реальные
SHA256 кода новой оценки. Остальные 342 records сохраняются как объекты без
изменений. Runtime/provider/transport/cleanup failures и терминальный error не
могут превратиться в PASS даже при правильном артефакте.

Collector `manifest_fingerprint`, `checker_fingerprint`, model/tokens/timings/IDs
остаются исходными. Новый `evaluation_fingerprint` связывает score revision
с байтами кода отдельной оценки. Это не новая аттестация удалённого исполнения.
Artifacts на момент аудита фиксируются в snapshot; они не становятся доказательством
неизменности workspace на протяжении всего предшествовавшего времени.

Скрипт сохраняет исходную и corrected матрицы через общий analyze, а также audit,
полные bounded snapshots и corrected JSONL в **новый каталог**. Исходные raw/event/
manifest файлы не изменяются, их точные byte hashes включаются в audit. В corrected
матрице отдельно указаны score_revision/evaluation_fingerprint и original_metrics.
Прежние вердикты не удаляются и не переименовываются в новые модельные попытки.

После завершения всех 351 наблюдения из корня **основного** репозитория:

```bash
CP3_FROZEN_ROOT='/home/r9zhenka/Desktop/ai talent hub/agentic_course/.cp3-frozen-2d13990'
CP3_DATA_ROOT="$CP3_FROZEN_ROOT/results/cp3/campaign-20261201-frozen"
python3 -m scripts.regrade_cp3_observations \
  --input "$CP3_DATA_ROOT/baseline.jsonl" "$CP3_DATA_ROOT/plan-execute.jsonl" "$CP3_DATA_ROOT/verify-final.jsonl" \
  --events "$CP3_DATA_ROOT/baseline.events.jsonl" "$CP3_DATA_ROOT/plan-execute.events.jsonl" "$CP3_DATA_ROOT/verify-final.events.jsonl" \
  --manifest "$CP3_DATA_ROOT/manifests/baseline.json" "$CP3_DATA_ROOT/manifests/plan-execute.json" "$CP3_DATA_ROOT/manifests/verify-final.json" \
  --workspace-root "$CP3_DATA_ROOT/workspaces" \
  --output-dir docs/evidence/cp3/campaign/score-revision-v1
```

Выходной каталог не должен существовать. Команда здесь — инструкция будущей
оценки; на незавершённой реальной кампании в рамках подготовки она не запускалась.
Фактическое число изменённых вердиктов и окончательные результаты будут добавлены
после полной равномерной оценки. Запуск новых генераций ради этой коррекции не нужен.

## Проверка реализации

[Test parser](../../../tests/test_observation_tail_status.py) проверяет новый
точный tail status, старые direct/framed варианты и отрицательные примеры:
чужой тип события, bool/string вместо exit, error/truncation, неверные значения
JSON, лишние строки/подстроки и неправильный stderr. Интеграционный data-only
тест сохраняет требования к probe и answer.

[Test regrader](../../../tests/test_cp3_regrade.py) использует только
синтетические данные аналитики: 351 фиктивная строка, три пары, девять B5.4.
Проверяются полнота, provenance/manifest/event bindings, неизменность других
records и исходных файлов, сохранение runtime failures, unsafe artifacts и
отдельные исходная/corrected матрицы. Это не live-эксперимент и не доказательство
нового Docker/CI PASS.
