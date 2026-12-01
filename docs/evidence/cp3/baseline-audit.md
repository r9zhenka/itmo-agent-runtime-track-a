# Завершённый baseline: аудит 12 исходных неудач

**Статус этой части:** все 117 baseline-попыток завершены, исходный результат
**105 PASS / 12 FAIL**. Это аудит одной policy, а не завершение всех трёх пар.
Наблюдения новой кампании `cp3-20261201-frozen`; они не смешиваются с
[прерванной кампанией из 17 строк](failure-notes-draft.md).

Аудит выполнен чтением raw/events, артефактов как данных и исходного кода
чекеров. Кандидаты и historical команды не исполнялись; скрытые тесты, модель
и основной scorer повторно не запускались. Исходные вердикты не менялись.

## Источники и неизменность

Frozen commit: `2d13990fa9928a7e084d1b8b15c8f4934db7d12a`.
Source fingerprint всех исходных строк:
`e7d5074d63e1afe68e8607b8dff8d7dec7233639522756c202ed5fd11f7e51f1`.
Baseline manifest fingerprint: `483c5d1dddbf3b6a4c0050348f97aa425ac34d48a4eecc51cfa7822a0b9084cb`.

Корень чтения — `/home/r9zhenka/Desktop/ai talent hub/agentic_course/.cp3-frozen-2d13990`.
Raw/events: `results/cp3/campaign-20261201-frozen/baseline.jsonl` и
`baseline.events.jsonl`; manifest: `manifests/baseline.json` той же кампании.
Проверено совпадение SHA256 всех 96 файлов из source_hashes с frozen manifest;
у всех 96 отсутствуют биты записи (обычный файл, например harness.py, mode 0444).
Сами результаты и manifest имеют отдельный жизненный цикл: отсутствие битов
записи у source не является криптографической аттестацией и не обещает защиту
от владельца/администратора, способного сменить права.

SHA256 завершённого baseline raw: `3587c3d8b541414e3c026bb533d52e6a22324ae37b3474486a010a36c8988cb3`.
SHA256 baseline event sidecar: `e65f1b3b0cd44cb3e1bff5d0690cd3f249a34d8a1fe845e6b3c199b9380d0ed5`.

Точные SHA256 прочитанных завершённых файлов:

- `baseline.jsonl`: `3587c3d8b541414e3c026bb533d52e6a22324ae37b3474486a010a36c8988cb3`.
- `baseline.events.jsonl`: `e65f1b3b0cd44cb3e1bff5d0690cd3f249a34d8a1fe845e6b3c199b9380d0ed5`.

## Классификация

| Категория наблюдения | Количество | Попытки |
|---|---:|---|
| API timeout | 3 | B6.3#2, C3#2, C3#3 |
| API transport | 6 | B7.2#1–3, B7.3#1–3 |
| Общий step limit | 1 | B4.4#3 |
| Нет принятого observation успешной регрессии | 1 | C1#1 |
| False negative грамматики probe wrapper | 1 | B5.4#2 |

API-категории взяты из terminal error.details.category, а не выведены из
неправильного содержимого файла. Для timeout/transport неизвестно, какая
именно часть провайдера или сетевого маршрута отказала. Нельзя назвать эти
девять попыток доказанными ошибками рассуждения модели.

| Task#repeat | Terminal seq/outcome | Категория | Model calls / responses | Tools | Known tokens | Docker hidden grader |
|---|---|---|---|---:|---:|---|
| B4.4#3 | 90 / error | step_limit | 16 / 16 | 18 | 98164 | не запускался / не применяется |
| B5.4#2 | 27 / success | probe grammar | 5 / 5 | 5 | 7472 | не запускался / не применяется |
| B6.3#2 | 26 / error | timeout | 5 / 4 | 5 | 7775 | 7/7 |
| B7.2#1 | 26 / error | transport | 5 / 4 | 5 | 7057 | не запускался / не применяется |
| B7.2#2 | 16 / error | transport | 3 / 2 | 3 | 1926 | не запускался / не применяется |
| B7.2#3 | 11 / error | transport | 2 / 1 | 2 | 687 | не запускался / не применяется |
| B7.3#1 | 2 / error | transport | 1 / 0 | 0 | 0 | не запускался / не применяется |
| B7.3#2 | 2 / error | transport | 1 / 0 | 0 | 0 | не запускался / не применяется |
| B7.3#3 | 2 / error | transport | 1 / 0 | 0 | 0 | не запускался / не применяется |
| C1#1 | 28 / success | regression observation | 6 / 6 | 5 | 9509 | не запускался / не применяется |
| C3#2 | 20 / error | timeout | 3 / 2 | 4 | 2269 | не запускался / не применяется |
| C3#3 | 24 / error | timeout | 3 / 2 | 5 | 2323 | не запускался / не применяется |

Терминальных error среди 12 неудач — десять; B5.4#2 и C1#1 имеют
нормальный финал агента, но отклонены независимыми условиями оценки.
Ни у одной из 117 строк нет manifest_error. Это отличает baseline от
отклонённого прежнего запуска, где причиной была смена source snapshot.

## API failures, partial usage и cleanup

Все девять API failures имеют usage_partial=true; в terminal details
usage_complete=false и usage={}. У шести уже были ответы модели; сумма
известного usage этих девяти попыток — **22 037 токенов**, нижняя граница.
У всех девяти model_calls больше числа полученных model events на один:
последнее обращение не дало успешного ответа и известного usage.

Три B7.3#1–3: model=null, tokens=0, model_calls=1, responses=0, tools=0.
В каждом есть started seq1 и terminal transport error seq2. Это отсутствие
успешного provider response, не доказанный бесплатный запуск. Frozen manifest
сохраняет назначенную модель; raw model не заполняется выдуманным ответом.

B7.2#1–3 дополнительно содержат cleanup_error.kind=transport с сообщением
Upstream unavailable or invalid response. Терминальный API error и ошибка
подтверждения освобождения ресурсов — разные наблюдения, оба сохраняются.
Трейс сам по себе не устанавливает конечное состояние cleanup после этой
ошибки; для этого нужна отдельная проверка хоста. Здесь она не выполнялась.

Все 117 строк вместе сообщают **1 363 705 токенов**; из-за девяти неизвестных
charges это нижняя граница, а не точный биллинг. Известный usage остальных
попыток не компенсирует неизвестность проблемного обращения.

## B6.3#2: готовый артефакт, но API timeout

Подробности — [timeout trace](timeout-trace-draft.md). До пятого model call
успешно выполнены пять tools; последний RunCommand seq25 содержит полный
успешный вывод двух публичных unittest. Затем terminal seq26 outcome error.
Независимый Docker grader уже выполнен раннером: **7/7 hidden inputs PASS**.
Это не отменяет обязательного условия успешного завершения агента. Заявление
о неверной normalize_records по этому запуску не подтверждается данными.

## B4.4#3: корректные байты, но нет финала в пределах бюджета

Raw/terminal: 16 model calls, 18 tool calls, seq90 step_limit, 98 164 токена.
Последний tool seq89 успешен: выводит INI и проверку CRLF. Прямое чтение
service.ini подтвердило точное соответствие ожидаемой замене production
8000 → 9000 с сохранением остальных байтов. Но модель не завершила run
до исчерпания общего бюджета; поэтому итог остаётся FAIL. Это пример цены
длительной проверки/дополнительных действий, а не доказанного неправильного
редактирования. Docker function grader для этой файловой задачи не применяется.

## C1#1: OK в stderr и outer exit 127

На seq21 RunCommand вернул полный unittest summary: Ran 2 tests ... OK
на stderr, но exit_code=127 и error.kind=command. Последний seq26 успешен
и показывает исходник с произведением price_cents * quantity и extra checks ok.
Финальный seq28 outcome success; однако наблюдатель успешных регрессий
требует одновременно summary и чистый outer exit0/error=null. Такого
наблюдения в этом запуске нет, поэтому reason — Regression tests were not
observed passing. Независимый hidden grader **не запускался**: data gate
сработал раньше вызова evaluator.

Нельзя утверждать, что два unittest упали: сохранённый summary говорит OK.
Нельзя и автоматически переписать 127 в 0: точная shell-команда/child exit
не сохранены в sidecar, отдельного EXIT marker нет. Это неоднозначный
outer-command failure и невыполненное условие observation, а не установленная
ошибка арифметики или точная диагностика отсутствующей команды. В этом
аудите C1 не переоценивается и новых правил для него не вводится.

## C3#2–3 и C4: поздние задачи

C3#2: два успешных ответа модели и четыре tools, последний ReadFile seq19
прочитал исходный main.py с utility not implemented; затем третий model call
завершился timeout, final seq20. C3#3: два ответа, пять tools; последний
RunCommand seq23 имеет outer exit0, но stdout содержит /bin/sh: git: not found.
Это наблюдённая отсутствующая утилита внутри shell output; считать весь
run успешным на основании outer exit0 нельзя. Следующий API call timeout,
terminal seq24. Данных для связи отсутствия git с API timeout нет.

В обоих C3 workspace остались только исходные fixtures: utils/duration.py
и tests/test_duration.py не созданы, main.py/README не интегрированы.
До независимого evaluator проверка не дошла; hidden-grading metadata нет.
Никакой парсер длительности здесь повторно не запускался. Это незавершённые
из-за API failure задачи, а не измеренная семантическая ошибка готового parser.

**C4#1–3 имеют исходный PASS.** В завершённом baseline новых неудач C4 нет.
Успешные C4 не используются для догадок о причинах C3 или других функций.

## Сколько generated-code grading реально выполнено

В baseline есть 18 code-task attempts: B6.1–B6.4, C1 и C3 × три повтора.
**15 строк содержат Docker grader metadata, все 15 прошли все свои inputs**;
суммарно checks_run=119. Среди этих строк единственный overall FAIL —
B6.3#2 с уже описанным terminal API timeout. Оставшиеся три code attempts
C1#1, C3#2, C3#3 не дошли до hidden grading и не считаются ни hidden PASS,
ни провалом hidden vectors. Наличие исходника без grading не подменяет оценку.

## B5.4#2 и статус возможной коррекции

Разбор — [probe observation](tool-observation-trace-draft.md). Правильные
артефакты и фактический stderr отвергнуты из-за неподдерживаемого хвостового
EXIT_CODE=3 в stdout shell-обёртки. Это один установленный false negative.
При таком исправлении baseline мог бы перейти с **105 к 106 / 117**,
но это пока **ожидаемый эффект, не выполненная корректированная оценка**.
Финальная uniform post-hoc проверка должна охватить все девять B5.4 по всем
трём парам после завершения 351 наблюдения, с сохранением исходных raw и
отдельным evaluation fingerprint. До этого baseline публикуется как исходный
105/117 с явно отмеченной проблемой чекера; неудачи API, step limit и C1
не снимаются автоматически.
