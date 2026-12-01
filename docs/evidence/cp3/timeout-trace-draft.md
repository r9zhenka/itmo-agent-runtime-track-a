# Черновик трейса: B6.3 repeat 2, baseline, API timeout

Источник — новая валидная кампания `cp3-20261201-frozen`, frozen commit
`2d13990fa9928a7e084d1b8b15c8f4934db7d12a`. Это отдельный случай от
[прерванной кампании с нарушением source freeze](failure-notes-draft.md).
Raw, кандидат и workspace не изменялись. Аудит читает JSON/события/исходник как
данные; код кандидата не исполнялся, grader и модель повторно не вызывались.

**Вывод:** запуск завершился ошибкой запроса к API модели категории timeout,
хотя уже записанный исходник прошёл семь независимых Docker-проверок раннера.
Данных недостаточно, чтобы отличить недоступность/задержку провайдера от проблем
сетевого маршрута. Это не установленная семантическая ошибка решения модели.
Терминальный исход `error` сохраняется в статистике, скрытые тесты его не заменяют.

## Как найти исходные данные

Рабочий корень:
`/home/r9zhenka/Desktop/ai talent hub/agentic_course/.cp3-frozen-2d13990`.

- Raw: `results/cp3/campaign-20261201-frozen/baseline.jsonl`.
- Events: `results/cp3/campaign-20261201-frozen/baseline.events.jsonl`.
- Ключ: task `B6.3`, repeat `2`, policy `baseline`.
- Session: `23811073ebd145b7a5d9fbc35587c4a8`.
- Run/trace: `5f74dbcec41c43f08d453d4cba532135`.
- Workspace: `results/cp3/campaign-20261201-frozen/workspaces/baf-B6-3-432b4e6503`.

Путь workspace взят из этой raw-строки. Для будущего опубликованного архива
сохраняются те же идентификаторы, а не выбирается похожий текст соседнего повтора.

## Хронология событий

| seq | Наблюдение |
|---|---|
| 1 | `started` |
| 2 | Ответ модели, step 0, execute, 722 сообщённых токена |
| 3–6 | RunCommand: started/running/result, exit 0, исходный список файлов и task.md |
| 7–10 | RunCommand: started/running/result, exit 0, исходный stub normalize_records с NotImplementedError |
| 11 | Ответ модели, step 1, execute, 1362 токена |
| 12–15 | RunCommand: exit 0, показан test_public.py с двумя примерами |
| 16 | Ответ модели, step 2, execute, 2728 токенов |
| 17–20 | WriteFile: started/running/result, exit 0, ошибка отсутствует |
| 21 | Ответ модели, step 3, execute, 2963 токена |
| 22–25 | Последний RunCommand: started/running/result, exit 0, error null |
| 26 | Единственный финальный result: outcome error, kind model, category timeout |

Последний tool result `seq=25` содержит stdout `EXIT=0` и stderr со строками
`test_example_0`/`test_example_1`. Он завершён успешно; на момент терминального
события незавершённого tool_start без tool_result в этом трейсе нет. Сам по себе
exit shell-wrapper не является достаточным доказательством качества решения;
независимый grader описан отдельно ниже.

После четырёх полученных ответов счётчик финала сообщает `model_calls=5`,
`model_responses_observed=4`; в событиях действительно четыре записи `model`.
В harness счётчик увеличивается перед обращением: пятая попытка не дала
сохранённого успешного ответа и закончилась указанным timeout. О том, выполнил
ли провайдер генерацию и сколько она стоила, эти данные не сообщают.

## Терминальный исход и время

```json
{
  "seq": 26,
  "type": "result",
  "outcome": "error",
  "model_calls": 5,
  "tool_calls": 5,
  "tokens": 7775,
  "error": {
    "kind": "model",
    "message": "Provider request timed out",
    "retryable": true,
    "details": {
      "category": "timeout",
      "usage": {},
      "usage_complete": false
    }
  }
}
```

Серверная duration финала — **192711.961 ms**. Raw generation_ms —
**194218.121 ms**, duration_ms — **198762.768 ms**; эти поля взяты из raw и не выводятся из предполагаемой длительности
сетевого сбоя. Настроенный provider timeout — 90 секунд, но отдельного timestamp
начала пятого запроса в этом event stream нет. Не следует выдавать точное
положение разрыва в сети за измеренный факт.

`retryable=true` — классификация provider fault; сама scored-попытка не заменяется
новым удачным ответом. Здесь ровно один терминальный result, и его outcome не success.

## Usage и цена

Четыре известные порции usage: **722 + 1362 + 2728 + 2963 = 7775** токенов.
Raw содержит `usage_partial=true`; в финальном fault `usage_complete=false` и
пустой `usage` для проблемного обращения. Поэтому 7775 — известная нижняя граница
расхода, а не гарантированный полный расход этой попытки. Неизвестный пятый вызов
не считается бесплатным; консервативный budget charge — контроль лимита, не
подтверждённый счёт провайдера.

## Кандидат и уже выполненная независимая проверка

`solution.py` действительно существует. Read-only AST-разбор без исполнения
обнаружил `_normalize_name`, `_valid_date`, `normalize_records`; синтаксис валиден.
Размер — **2262 bytes**, SHA256:
`eb65e18db42ef75344e6c336ff143e612470b0ce8a805565af71cdef66aa91e0`.
AST-разбор не доказывает семантическую правильность.

Исходная raw-строка уже содержит результаты независимого grader:
`checker_backend=docker`, `checks_passed=7`, `checks_total=7`, `checks_run=7`,
`check_ms=3961.051`. Все семь записей — PASS: empty, invalid_entries,
unicode_dedup, centuries, strict_dates, sort, bounds. В аудите они не повторялись.

Runner выпускает агентную сессию перед code grading, оценивает сохранённый файл,
но общий pass дополнительно требует финального harness outcome success.
Поэтому семь правильных hidden результатов и сохранённый исходник не превращают
этот незавершённый по API run в успешную попытку. Raw: `pass=false`,
`error_kind=model`, reason содержит тот же timeout fault, source manifest binding
присутствует. Это валидная неудача новой кампании, а не source-integrity rejection.

Два остальных повтора B6.3 на baseline имеют исходный pass=true и Docker 7/7.
Они не подменяют repeat 2; все три наблюдения остаются отдельно. Утверждение об
ошибке нормализации или конкретной причине сетевого timeout по этому случаю
не обосновано. Глобальные текущие доли успеха сюда не включены, чтобы заметка
не устаревала по мере продолжения остальных запусков.
