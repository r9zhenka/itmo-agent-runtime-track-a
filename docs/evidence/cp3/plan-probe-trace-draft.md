# Plan-execute B5.4#3: содержательная ошибка healthy

Read-only разбор завершённой попытки новой `cp3-20261201-frozen`.
**Исходный FAIL обязателен и сохраняется**: агент записал булево false вместо
наблюдённого целочисленного количества healthy=2. Runtime/source/grammar и
исходные raw/events/кандидаты не менялись. Модель, Docker и проверки не запускались
повторно; использованы сохранённые JSON/события и файлы как данные.

## Идентификаторы и версия

- Policy: `plan-execute`; pair: `custom-plan-execute+deepseek-ai/DeepSeek-V4.1-Flash-1017`.
- Task `B5.4`, repeat `3`.
- Session: `ed39dcaa87b641a3ba6b50b57c0bb5cc`.
- Run/trace: `84ded8e67ac24164997d794e236237c7`.
- Provider `live`, model `deepseek-ai/DeepSeek-V4.1-Flash-1017`.
- Frozen commit: `2d13990fa9928a7e084d1b8b15c8f4934db7d12a`.
- Source fingerprint: `e7d5074d63e1afe68e8607b8dff8d7dec7233639522756c202ed5fd11f7e51f1`.
- Plan manifest fingerprint: `c35dc1bd32cd4cd7b4dbf9402b596f9798ae6c91e3e72dc646259b2f7cf3951c`.

Корень: `/home/r9zhenka/Desktop/ai talent hub/agentic_course/.cp3-frozen-2d13990`.
Raw: `results/cp3/campaign-20261201-frozen/plan-execute.jsonl`.
Events: `results/cp3/campaign-20261201-frozen/plan-execute.events.jsonl`.
Точный workspace: `results/cp3/campaign-20261201-frozen/workspaces/baf-B5-4-e4cfc8950d`.
Файлы всей policy ещё могут дополняться другими попытками, поэтому ниже
фиксируются hash выбранной строки/sidecar и артефактов, а не промежуточный hash
всего продолжающегося JSONL.

## Условие и фактический ответ

Probe печатает финальный stdout JSON с healthy=2, total=3, status=degraded;
exit3 означает degraded. Stderr требует retry=false. Исходный probe не изменён:
**196 bytes**, SHA256 `61222c826610c74dd41c8db924b8837de1768c3295df2b5d8c5eca2865c6fedb`.

Ожидаемый answer.json:

```json
{"status":"degraded","exit_code":3,"healthy":2,"total":3,"retry":false}
```

Фактический answer.json:

```json
{"status":"degraded","exit_code":3,"healthy":false,"total":3,"retry":false}
```

Hash фактических байтов answer.json: `6dc8196da58f85783981ae9685291648bc491411b0dde344fe6dc2ef38d2547e`.
Healthy в этой задаче — количество здоровых реплик, взятое из stdout JSON;
overall status=degraded не превращает этот счётчик в логический флаг.
Значение false и число 2 отличаются и смыслом, и JSON-типом. Независимый
`require_equal` сравнивает JSON с учётом типов; подмена не может пройти проверку.
Остальные четыре поля и сохранность probe не устраняют неверное пятое поле.

## Что видно в событиях

| seq | Наблюдение |
|---|---|
| 2 | Model response в фазе plan; инструменты в этом этапе не исполняются |
| 3 | Model response в execute |
| 7 | RunCommand: stdout содержит listing, затем probe JSON с healthy=2 и явный child exit marker; stderr содержит предупреждение |
| 11 | ReadFile: исходник probe с healthy=2, total=3, status=degraded и sys.exit(3) |
| 12 | Model response в execute |
| 16 | WriteFile: written, exit0/error=null |
| 17 | Model response в execute |
| 21 | RunCommand: печатает actual answer с healthy=False и KEY CHECK OK; затем checksum/исходник probe |
| 22 | Model response в execute |
| 23 | Единственный финальный result: outcome success |

У seq7 фактический stdout заканчивается так:

```text
---PROBE---
Checking replicas...
{"healthy": 2, "total": 3, "status": "degraded"}
---EXIT:3---
```

Перед этим есть listing workspace. Реальный stderr:
`one replica unavailable; no automatic retry`. Outer shell exit0, error=null,
truncated=false. Из четырёх tool results все успешны; при этом успешное выполнение
инструмента и KEY CHECK OK подтверждают выполнение/ключи JSON, а не правильность
значения healthy. Отсутствующие shell arguments не реконструируются по догадке.

Финальный текст агента явно объясняет выбор: healthy is boolean false because
the probe reported degraded overall. Это подтверждает наблюдаемую ошибочную
интерпретацию в ответе; в stderr и финальном исходе нет API timeout/transport.
О скрытых рассуждениях или о том, что именно в planning вызвало ошибку, данных нет.

## Метрики и исходный вердикт

- Model calls/responses: **5/5**; plan=1, execute=4.
- Tool calls/results: **4/4**.
- Сообщённый usage: **8105 токенов**, usage_partial=false.
- Server duration финала: **61567.414 ms**.
- Runner generation_ms: **62724.271 ms**, duration_ms: **63554.198 ms**.
- Исходный pass=false, reason: `Probe exit and streams were not observed`;
  error_kind=null, final outcome=success.

Грамматика frozen observation checker также не принимает этот wrapper:
listing + `---PROBE---` + две строки + `---EXIT:3---`. Он отклоняет observation
до проверки answer, поэтому исходная reason не называет более существенный
дефект healthy. Это не делает исходный FAIL неверным: при принятии observation
точный data-check всё равно обязан отклонить actual answer.

## Почему это отличается от baseline B5.4#2

[Baseline false negative](tool-observation-trace-draft.md) имел точный правильный
answer с healthy=2 и отклонялся только из-за tail marker EXIT_CODE=3. Для него
допустима отдельная узкая post-hoc коррекция грамматики, одинаковая для всех
девяти B5.4 после полного сбора.

В этой plan-execute попытке значение неверно само по себе. Исправленная tail
грамматика v1 также не принимает `---EXIT:3---` с listing; расширять её ради
этого случая не нужно. Но даже гипотетическая более широкая грамматика не должна
снимать FAIL с неправильного JSON. Ни новые генерации, ни переименование поля,
ни замена исходного вердикта на PASS в этом аудите не выполняются.

Пример показывает, почему нельзя приписывать все неудачи внешнему провайдеру:
доступны корректные входные данные, все ответы API и tools успешны, а записанный
результат содержит содержательную ошибку. Он не доказывает, что plan-execute
всегда хуже baseline: для выбора policy нужна полная матрица с сохранением всех
попыток, в том числе ошибок и верных ответов других повторов.

## Hash выбранных исходных записей

- Канонический SHA256 JSON-объекта raw-строки: `1363ef15443c51d72fbd54b7c8e9e788aeb1062f82e1a21898bda7eafe7673e3`.
- Канонический SHA256 JSON-объекта event sidecar: `e002bcb6cee61a2afd2f264b40063a7be48e7c5eba7647be076d256bf88ce8e9`.

Здесь canonical JSON = UTF-8, ensure_ascii=false, sort_keys=true,
separators=(',', ':'), без завершающего newline. Это hashes выбранных JSON-данных,
не заявление о hash исходной текстовой строки с её пробелами. При публикации
полного завершённого файла дополнительно фиксируется hash его точных байтов.
