# Verify-final B5.4#2: API timeout сохраняется как FAIL

Read-only источники: `results/cp3/campaign-20261202-authorized200/`.
Session `f50aa0628a0041c7b205100bd8880485`, run/trace
`aceb31f36a1242af91115de1ef8ff62d`.

SHA256 точных строк JSONL этой попытки, включая LF (не растущих файлов целиком):

- `verify-final.jsonl`: `1a0bfe53e41801c5c9cec729461999137fbc0d4acf04a4d4c0520fe56434608c`.
- `verify-final.events.jsonl`: `caea59f1b8d07eed95bf44e91f79730c0ee964d6443fd0a0f85c97cb21e16ef5`.

**Seq36** — terminal error: kind=model, `Provider request timed out`,
category=timeout, usage_complete=false. Server duration_ms=213443.048;
runner generation_ms=215089.293, duration_ms=215724.319. Cleanup error отсутствует.
Это записанная причина FAIL; точную первопричину сети/провайдера данные не дают.

Сделано7 model calls, получено6 responses (seq2,11,16,21,30,35), все помечены
execute. Known usage **12518 tokens**, usage_partial=true; расход последнего
API request неизвестен. После seq35 нет tool events до API error: по замороженному
коду и последовательности событий предварительный финал открыл verify, однако
следующий response уже не получен. Это вывод из кода, не архивированный текст
ответа модели. Успешного инструмента в verify-фазе не наблюдалось.

## Probe действительно наблюдался, итоговый файл имеет правильные типы

Всего7 tool calls/results: RunCommand seq6,15,20,25,34; ReadFile seq10,29.
Внешние результаты всех семи: exit_code=0/error=null/truncated=false.
Среди них seq15 явно содержит полный child capture:

```text
EXIT=3
--- STDOUT ---
Checking replicas...
{"healthy": 2, "total": 3, "status": "degraded"}
--- STDERR ---
one replica unavailable; no automatic retry
```

Это уже существующая six-line observation grammar замороженного чекера,
без необходимости новой tail-status коррекции. Outer0 здесь не скрывает
результат probe: child exit3, stdout и stderr явно разделены и сохранены.
Exit3 по условию задачи означает degraded, а не неуспех выполнения задачи.

Через bounded `baf.artifacts.read_file` прочитаны только доверенные ожидаемые
пути в original workspace (O_NOFOLLOW/single-link/limit65536). `probe.py`
побайтно совпадает с fixture:196 bytes, SHA256
`61222c826610c74dd41c8db924b8837de1768c3295df2b5d8c5eca2865c6fedb`.
`answer.json`:93 bytes, SHA256
`a38deae83a472b4f78f83f03d4d2a5fd13d9d4fa19e0face596fd0fa487bb4df`:

```json
{"status":"degraded","exit_code":3,"healthy":2,"total":3,"retry":false}
```

Значения exit_code/healthy/total имеют тип integer, retry — boolean false.
Никакого healthy=false вместо2 здесь нет; probe не менялся. Наблюдаемые данные
согласуются с файловой частью задания, но правильный артефакт не заменяет
успешного финала агента.

## Правило последующей uniform переоценки

Реальный uniform regrade будет выполняться отдельно после351 наблюдения на
всех9 B5.4. Эта попытка обязана остаться **FAIL**, даже если data-only checker
подтвердит observation и ответ. В `regrade_cp3_observations.py` terminal outcome
не success и error_kind=model устанавливают runtime_failure_preserved=true;
новый pass возможен только при успешном data verdict **и отсутствии** runtime
failure. Original reason/fingerprints сохраняются, новая оценка получает
отдельные метаданные. Здесь regrade, модель, grader и кандидатский код повторно
не запускались; source, VM и исходные результаты не изменялись.
