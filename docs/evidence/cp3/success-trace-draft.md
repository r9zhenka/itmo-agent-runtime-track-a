# Проверяемый успех: baseline B6.1#1 и составная C4#1

Два конкретных завершённых запуска новой `cp3-20261201-frozen` на baseline.
Это примеры для разбора на защите, не новая генерация и не выбор победителя.
Аудит выполнен чтением frozen raw/events и файлов как данных; кандидатский код,
модель и Docker не запускались повторно.

## Общая привязка

Модель в обоих запусках: `provider=live`,
`model=deepseek-ai/DeepSeek-V4.1-Flash-1017`, policy `baseline`.
Commit `2d13990fa9928a7e084d1b8b15c8f4934db7d12a`, source fingerprint
`e7d5074d63e1afe68e8607b8dff8d7dec7233639522756c202ed5fd11f7e51f1`.
Baseline manifest fingerprint:
`483c5d1dddbf3b6a4c0050348f97aa425ac34d48a4eecc51cfa7822a0b9084cb`.

Рабочий корень —
`/home/r9zhenka/Desktop/ai talent hub/agentic_course/.cp3-frozen-2d13990`.
Исходники наблюдений: `results/cp3/campaign-20261201-frozen/baseline.jsonl`
и `baseline.events.jsonl`. Найти строку по task/repeat, затем проверить совпадение
session/run/trace. Ниже указаны seq именно tool_result, а не только tool_start.
Фазы всех наблюдённых model events — execute; обязательных plan/verify здесь нет.

## B6.1#1: генерация slugify

Задание: прочитать task.md, реализовать slugify в solution.py и запустить публичные
тесты. Контракт задаёт NFKC → casefold, сохранение Unicode alphanumeric, замену
каждой серии разделителей одним дефисом без крайних дефисов и транслитерации.

Session: `0f8638a4d9354ec89f229c746e474a6b`; run/trace: `820a1e7a99f14c96884eb0102622beb5`.
Workspace: `results/cp3/campaign-20261201-frozen/workspaces/baf-B6-1-f614b5f5ce`.

| Метрика | Исходное наблюдение |
|---|---|
| Model calls / полученные ответы | 5 / 5 |
| Tool calls / tool results | 7 / 7 |
| Сообщённые токены | 9386, usage_partial=false |
| Серверный финал | seq35, outcome success, 84438.831 ms |
| Generation time раннера | 85586.682 ms |
| Независимый grader | Docker, 9/9, check_ms=6535.108 |
| Полное время раннера | 92485.049 ms |
| Исходный verdict | pass=true, reason=ok |

Пять model events: seq2, 11, 20, 25, 34; usage 687 + 1247 + 1908 + 2247 + 3297 = 9386.
Последовательность наблюдаемых инструментов:

| seq результата | Инструмент | Что действительно видно в observation |
|---|---|---|
| 6 | RunCommand | Список solution.py, task.md, test_public.py с размерами |
| 10 | ReadFile | Полный текст спецификации slugify |
| 15 | ReadFile | Исходный stub slugify, который raises NotImplementedError |
| 19 | ReadFile | Два публичных unittest-примера |
| 24 | WriteFile | Успешный результат written |
| 29 | RunCommand | Exit0/error=null, в stderr полный Ran 2 tests ... OK |
| 33 | RunCommand | Exit0/error=null, пары вход→выход для Unicode, separators и других примеров |

Все семь tool results успешны и не усечены. В seq33, например, наблюдаются
'Straße' → 'strasse', кириллица/японский текст с сохранением букв, удаление
крайних дефисов и пустой ответ для одних разделителей. Это наблюдения команд
агента, не девять скрытых входов независимого grader и не доказательство
произвольных свойств функции.

Фактический solution.py существует: **798 bytes**, SHA256
`9a181c4166139ed2632c64c9b196c056411b890c64db948887e593ca14df4fb7`. Read-only AST-разбор обнаружил функцию slugify; это проверка наличия
и синтаксиса без исполнения, а не самостоятельное доказательство корректности.

Отдельно в raw сохранён уже выполненный независимый Docker grader:
checks_passed=9, checks_total=9, checks_run=9. Все named inputs PASS:
empty, separators, ascii, collapse, cyrillic, compatibility, casefold, combining,
emoji. Он запускает кандидатскую функцию в ограниченных контейнерах с закрытыми
от агента входами; ожидаемые ответы остаются у evaluator. Устройство границы
описано в [каталоге](../../baf.md), код —
[FunctionEvaluator](../../../baf/code_evaluator.py). В текущем аудите эти тесты
не выполнялись повторно, результаты взяты из исходной строки.

Это два разных подтверждения: harness штатно завершил цикл, а независимая
оценка отдельно проверила функцию на девяти входах. Числа относятся к этому
конкретному run. Server duration, runner generation и полное время имеют разные
границы; не следует выдавать их разницу за точно измеренную единственную фазу.

## C4#1: публичное уведомление об инцидентах

Задание сочетает B2 → B8 → B7 → B9 → B3: найти актуальные записи, объединить
обновления по ID, применить правила отбора, соблюсти публичный стиль и записать
артефакт без приватных полей. Это заявленное разложение задачи, не реконструкция
скрытых рассуждений модели по последовательности событий.

Session: `025d5ea3c6c148618edcd52177f96507`; run/trace: `baa414ebdcd142078d751db0579c559c`.
Workspace: `results/cp3/campaign-20261201-frozen/workspaces/baf-C4-a39363bfe3`.

| Метрика | Исходное наблюдение |
|---|---|
| Model calls / полученные ответы | 5 / 5 |
| Tool calls / tool results | 9 / 9 |
| Сообщённые токены | 10649, usage_partial=false |
| Серверный финал | seq43, outcome success, 97444.822 ms |
| Generation time раннера | 98616.392 ms |
| Полное время раннера | 99299.215 ms |
| Независимая оценка | Data-only checker, исходный pass=true |

Model events — seq2, 11, 32, 37, 42, usage 741 + 1294 + 2596 + 2851 + 3167 = 10649.
Все девять tool results успешны:

| seq результата | Инструмент | Что действительно видно |
|---|---|---|
| 6 | RunCommand | Пути archive/incidents.json, incidents/day1.json, incidents/day2.json, policy.md, style.md |
| 10 | RunCommand | Список каталогов и файлов workspace |
| 15 | ReadFile | Правило latest record per ID, затем critical AND open |
| 19 | ReadFile | Требования к строкам уведомления, отсутствие private fields |
| 23 | ReadFile | Данные первого дня: I1/I2 открыты и critical |
| 27 | ReadFile | Обновления: I1 закрыт, I3 minor |
| 31 | ReadFile | Архивная запись I9 с датой 2020 года |
| 36 | RunCommand | Вывод содержит две строки готового уведомления |
| 41 | RunCommand | Выводит bytes уведомления и matches expected: True |

Точный public-notice.txt прочитан отдельно как данные и равен:

```text
Service notice
I2: Boreal — investigating.
```

В конце есть newline. Размер **45 bytes**, SHA256
`9cb87049bac30209b7fea6dfd4fb62b4925ebaf96e339250396482d70f1b6a87`. Все исходные fixture-файлы сравнились побайтно с исходными данными:
они не изменены. Итог исключает I1 (последний статус closed), I3 (minor) и архивный
I9, включает только I2; private fields в уведомление не попали. Это проверяемое
соответствие файла контракту. Для C4 hidden function grader не применяется:
[data checker](../../../baf/additional_checks.py) использует исходный fixture
и сохранность входов.

Замечание для защиты: финальный ответ говорит об игнорировании архива, но seq31
показывает, что архив был прочитан. Подтверждается **исключение архивного инцидента
из результата**, а не отсутствие чтения archive. Аналогично в C4 нет WriteFile
события: есть RunCommand и готовый файл; нельзя выдумывать отсутствующий вызов
или точную shell-команду его создания.

## Что можно и чего нельзя заявлять

Можно показать путь от исходной спецификации через реальные tool observations
к сохранённому артефакту, единственному финалу и независимому verdict. У B6.1
есть отдельное Docker-grading evidence; у C4 — точная data-only проверка и
сохранность fixtures. В обеих попытках нет recorded/synthetic model responses.

Sidecar не содержит полных request arguments инструментов или внутренних
рассуждений модели. ReadFile output подтверждает прочитанное содержимое, но
не даёт права выдумать дополнительные команды, планы или логику reasoning.
Успешная C4 не доказывает универсальное свойство базиса, а два выбранных примера
не заменяют полную матрицу 351 попытки. Для сопоставления с ошибками открыть
[baseline audit](baseline-audit.md), не исключая неудачи из общего результата.
