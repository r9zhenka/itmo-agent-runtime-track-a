# BAF: итог наблюдения без повторного исполнения

Покрытие: 72/72; complete=True. Выборка: 12 задач × 3 повтора × 2 политики.

Strict PASS требует успешного завершения генерации, cleanup_ok и PASS независимого checker. Checker PASS оценивает сохранённый артефакт отдельно.

|Политика|Strict PASS / planned|Checker PASS / planned|Reported tokens|Held reserve|Admissions|Median / p95, s (N)|
|---|---:|---:|---:|---:|---:|---|
|plan-execute|35/36|36/36|575,116|130,000|229|64.222 / 124.254 (N=36)|
|plan-execute-v2|36/36|36/36|1,640,732|0|369|97.291 / 224.707 (N=36)|

|Задача|plan-execute strict / checker|plan-execute-v2 strict / checker|
|---|---:|---:|
|B7.3|3/3 / 3/3|3/3 / 3/3|
|B6.2|3/3 / 3/3|3/3 / 3/3|
|B8.2|3/3 / 3/3|3/3 / 3/3|
|B4.2|3/3 / 3/3|3/3 / 3/3|
|B6.3|3/3 / 3/3|3/3 / 3/3|
|B9.2|3/3 / 3/3|3/3 / 3/3|
|B6.1|3/3 / 3/3|3/3 / 3/3|
|C4|3/3 / 3/3|3/3 / 3/3|
|C1|3/3 / 3/3|3/3 / 3/3|
|C2|3/3 / 3/3|3/3 / 3/3|
|B7.2|3/3 / 3/3|3/3 / 3/3|
|C3|2/3 / 3/3|3/3 / 3/3|

Admission charge: 2,345,848/3,000,000; reported usage: 2,215,848; held: 130,000. Settled incomplete calls: 1; outstanding/unsettled: 0. Резерв не является фактическим счётом провайдера.

- plan-execute C3@2: strict FAIL, candidate checker PASS=True; terminal model/timeout, cleanup_ok=True. Попытка сохранена без повтора.

Settled incomplete usage — завершённый request_finished с complete=false, который удерживает резерв. Это не orphan с незавершённым RPC. В записанной попытке тайм-аут стал терминальным результатом; новых RPC в ней нет. Другие заранее запланированные уникальные слоты допускаются при наличии headroom. Никакого обнуления неизвестного расхода или повторного запуска не было.

|Политика|Tool|Ошибка tool_result|Количество|Strict success у попытки|
|---|---|---|---:|---|
|plan-execute|RunCommand|command: Nonzero exit code|1|True|
|plan-execute-v2|RunCommand|command: Nonzero exit code|4|True|
|plan-execute-v2|write_plan|validation: The first plan must contain only pending/in_progress steps|33|True|

Это числа событий tool_result, включая локальные отказы write_plan; они не равны числу запущенных команд или контейнеров. Ненулевой exit code во время самопроверки отделён от итогового verdict.

Разница strict PASS при тайм-ауте не доказывает разницу качества кода: сохранённый кандидат проверяется отдельно. Это описательный эксперимент с одной моделью; фиксированный порядок, вариативность ответов и внешнего сервиса не позволяют объявить политику причинно или глобально лучшей.

Проверены hash-chain журнала, 72 candidate hashes и 102 source hashes; source mismatches: []. Наблюдатель не запускал кандидатов, Docker или модель и не менял контроллер/бюджет. HumanEval — отдельная когорта; её итог здесь не оценивается.
