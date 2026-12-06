# HumanEval+: итог наблюдения без повторного исполнения

Покрытие: 40/40; complete=True. Фиксированная выборка: 20 задач из 164, seed 42, один кандидат на задачу и политику.

Base — базовые тесты; Plus-suite — расширенные тесты; candidate PASS требует Base и Plus. Strict PASS дополнительно требует generation_success, cleanup_ok и успешного терминального результата. Все planned слоты остаются в знаменателе.

|Политика|Base / planned|Base+Plus candidate / planned|Strict / planned|Reported tokens|Held reserve|Admissions|Median / p95, s (N)|
|---|---:|---:|---:|---:|---:|---:|---|
|plan-execute|19/20|18/20|18/20|195,247|0|100|39.543 / 69.779 (N=20)|
|plan-execute-v2|19/20|18/20|18/20|414,971|0|132|44.616 / 90.218 (N=20)|

В парной таблице ячейка содержит Base / Plus-suite / Strict. — означает незавершённую оценку; PASS/FAIL относятся к сохранённой единственной попытке.

|Задача|plan-execute|plan-execute-v2|
|---|---|---|
|HumanEval/14|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/127|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/1|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/143|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/132|PASS / FAIL / FAIL|PASS / FAIL / FAIL|
|HumanEval/55|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/15|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/129|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/145|FAIL / FAIL / FAIL|FAIL / FAIL / FAIL|
|HumanEval/21|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/149|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/75|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/53|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/111|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/30|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/3|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/85|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/67|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/0|PASS / PASS / PASS|PASS / PASS / PASS|
|HumanEval/26|PASS / PASS / PASS|PASS / PASS / PASS|

Admission charge: 610,218/2,000,000; reported usage: 610,218; held: 0. Settled incomplete calls: 0; outstanding/unsettled: 0. Резервы не являются фактическим счётом провайдера.

- plan-execute HumanEval/132@1: strict FAIL; checker: Base=True, Plus-suite=False; generation_success=True, cleanup_ok=True. Попытка сохранена без повтора.
- plan-execute-v2 HumanEval/132@1: strict FAIL; checker: Base=True, Plus-suite=False; generation_success=True, cleanup_ok=True. Попытка сохранена без повтора.
- plan-execute HumanEval/145@1: strict FAIL; runtime model/finish_reason/length; generation_success=False, cleanup_ok=True. Попытка сохранена без повтора.
- plan-execute-v2 HumanEval/145@1: strict FAIL; runtime model/finish_reason/length; generation_success=False, cleanup_ok=True. Попытка сохранена без повтора.

У обеих политик задача 132 имеет одинаковое несовпадение расширенному эталону при успешных базовых тестах. В задаче 145 зафиксирован finish_reason=length при лимите вывода 4096 токенов; usage этих RPC известен полностью. Эти случаи отделены от неизвестного расхода или тайм-аута.

Settled incomplete usage содержит завершённый request_finished с complete=false и удерживает резерв. Это отличается от orphan с незавершённым RPC: последний блокирует безопасное продолжение после перезапуска. Неизвестный расход не обнуляется; новая независимая заранее запланированная попытка допускается только при наличии бюджета для резерва.

|Политика|Tool|Ошибка tool_result|Количество|Strict success у попытки|
|---|---|---|---:|---|
|plan-execute|RunCommand|command: Nonzero exit code|1|True|
|plan-execute-v2|RunCommand|command: Nonzero exit code|2|True|

Здесь зарегистрированы три ненулевых exit code RunCommand; отказов write_plan не наблюдалось. Это числа событий tool_result, а не число запущенных команд или контейнеров. Самопроверки агента отделены от независимого grader.

Latency — записанный duration_ms генерации и её завершения; время независимого grader учитывается отдельно. Показаны N, median и nearest-rank p95, включая неуспешные генерации с известным временем. Сеть и нагрузка общего модельного сервиса влияют на время. Reported tokens — известная часть usage; при неполном usage это не полный расход. Неизвестный вызов удерживает резерв и не повторяется.

20 задач и один кандидат на политику не дают оценки всего набора из 164 или стабильности повторов. Фиксированный порядок, вариативность ответов и внешнего сервиса ограничивают выводы; парные результаты описательны и не объявляют политику глобально лучшей. BAF оценивается отдельно: его единственная strict-разница возникла из операционного тайм-аута при корректном кандидате, а не из выигрыша качества кода.

Проверены hash-chain журнала, 40 candidate hashes и 102 source hashes; source mismatches: []. Наблюдатель не исполнял кандидатов, Docker или модель, не менял контроллер/бюджет и не делал повторных попыток.
