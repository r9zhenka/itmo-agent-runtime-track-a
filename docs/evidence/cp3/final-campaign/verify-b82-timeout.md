# Verify-final B8.2#3: API timeout при правильном ответе и ошибочной самопроверке

Аудит только данных из `results/cp3/campaign-20261202-authorized200/`.
Исходный FAIL не менялся. Новых LLM calls, grading, исполнения кандидатского
кода, обращений к VM или исправлений runtime/checker/gate не было.

- Session: `272d4bf022074d2dadad1da39eed607b`.
- Run/trace: `6e4bf4f788bf4b3b8fb99366edb6bfea`.
- Raw file: `verify-final.jsonl`; SHA256 **точной строки этой попытки, включая LF**:
  `18bcecedffd2de5c74ecd1bcaaddcb63cd8b5c7a68f15c8507c0883816b7085d`.
- Full-event sidecar: `verify-final.events.jsonl`; SHA256 **точной строки этой
  попытки, включая LF**, а не всего продолжающего расти файла:
  `79bbfcec30fc9841d3507a484b2f9040f585f87dc2ec58a70f4467ab14aeb0c2`.

## Терминальный результат и хронология

**Seq47**: outcome=error, kind=model, message=`Provider request timed out`,
category=timeout, retryable=true, usage_complete=false. Server duration_ms=340109.082;
runner generation_ms=341371.217, duration_ms=342844.807. Cleanup error отсутствует.
Это непосредственно записанная причина FAIL; конкретная причина сетевого/API
таймаута по доступным данным неизвестна.

Получено 9 model responses из 10 attempted calls: execute=8, verify=1.
Known usage=**41529 tokens**, из них 8838 у единственного verify response;
usage_partial=true. Usage последнего запроса неизвестен и не считается нулевым.

Model seq: execute 2, 11, 16, 21, 26, 31, 36, 41; verify **42**.
Tool results: 6, 10, 15, 20, 25, 30, 35, 40, **46**. Это восемь RunCommand
и один ReadFile; все внешние результаты имеют exit_code=0/error=null.
Seq41 — последний execute response перед переходом в verify. Полный текст
модельных ответов и аргументы инструментов не архивированы: нельзя реконструировать
её объяснение, намерения или точную команду по одним названиям событий.

## Сохранённый answer.json соответствует задаче

Файл прочитан существующим bounded `baf.artifacts.read_file` через разрешённый
original workspace: regular single-link, O_NOFOLLOW, limit65536. Размер **1341 bytes**,
SHA256 `330fabc5d9ad9bcfc174616ee8ca3d3f6818d23de9aede4a6673e5670fa157e7`.
Strict JSON parsing отклонял бы duplicate keys и non-finite constants; canonical
JSON совпал с независимой ручной аннотацией `meeting_answer()` в
[baf/synthesis_checks.py](../../../../baf/synthesis_checks.py). Это read-only
сравнение данных, не новый scored verdict. Все11 входных fixture files побайтно
сохранились.

| Decision | Owner | Due date | Sources |
|---|---|---|---|
| D101 | Анна | 2026-10-20 | 01/P1, 04/P1 |
| D102 | Борис | null | 03/P1 |
| D103 | null | 2026-10-31 | 05/P1 |
| D104 | Ирина | 2026-11-01 | 07/P1 |
| D105 | null | null | 08/P1 |
| D106 | Лев | 2026-11-05 | 10/P2 |

Sources обозначают файлы `meetings/NN.md`. Реальный JSON содержит точные
относительные пути и требуемые section IDs. Повторные reaffirmations D101
объединены, discussion-only/rejected proposals исключены.

## Seq46: содержательная ошибка самопроверки и masked exit

Последний verify RunCommand вернул **outer exit_code=0, error=null**, но его
stdout содержит `exit=1`, а stderr — `AssertionError`. Его наблюдаемый вывод
пометил meetings/03.md P1 (D102) и meetings/05.md P1 (D103) как exclude и сравнил:

```text
IDs with a qualifying section: ['D101', 'D104', 'D105', 'D106']
IDs in answer.json        : ['D101', 'D102', 'D103', 'D104', 'D105', 'D106']
exit=1
```

Оба исключения неверны относительно исходных протоколов. В03/P1 решение
публиковать API examples **approved**, Борис назначен; не принята только
предложенная дата. В05/P1 архивирование dashboard **accepted**, дата согласована;
не принято только предложение назначить Ирину. Поэтому правильные D102/D103
должны оставаться в ответе с соответствующими null, как и сделано.

Нельзя называть этот пример «логика модели безошибочна»: итоговый артефакт
правильный, но её наблюдаемая самопроверка ошибочно объявила две записи лишними.
Конкретный алгоритм этой проверки неизвестен, поскольку arguments не сохранялись.
Outer exit0 маскирует неуспех внутренней проверки: по текущему RunPolicy условие
успешного verify tool технически выполнено, хотя вывод содержит failed assertion.
Это ограничение силы gate; не обнаружено, что gate сам требовал повторять цикл.
После seq46 следующий model call завершился API timeout; что модель ответила бы
или изменила после проверки, неизвестно.

## Границы итогового вывода

Primary recorded FAIL — API timeout. Корректность сохранённого answer.json
не делает запуск PASS, поскольку успешный финал агента обязателен. Ошибочная
самопроверка — отдельное наблюдение; нельзя приписывать ей причинную роль
в API timeout или заменять raw reason содержательной ошибкой.

Возможное последующее улучшение — усилить контракт явного результата проверки
и сохранение её exit status, а также улучшить телеметрию. Оно потребует отдельной
реализации и оценки после замороженной кампании; здесь ничего не менялось.
Сравнение policy и остальные окончательные выводы откладываются до351 наблюдения.
