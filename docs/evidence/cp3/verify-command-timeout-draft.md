# Verify-final B2.2#1: timeout команды, а не запроса модели

Read-only аудит одной завершённой попытки новой `cp3-20261201-frozen`.
**Наблюдён command/tool deadline timeout.** Данных об API timeout в этом запуске
нет: все пять обращений к модели дали сохранённые ответы. Причина медленной
команды и её точные arguments не установлены. Source, кандидаты и raw/events
не менялись; команды, генерация и Docker не запускались повторно.

## Привязка

- Policy `verify-final`; task `B2.2`, repeat `1`.
- Session `4cf0ee34af8d496da069991828acda33`; run/trace `6cacbb6902ce4a2396659a311f02e3dc`.
- Provider live, model `deepseek-ai/DeepSeek-V4.1-Flash-1017`.
- Frozen commit `2d13990fa9928a7e084d1b8b15c8f4934db7d12a`.
- Source fingerprint `e7d5074d63e1afe68e8607b8dff8d7dec7233639522756c202ed5fd11f7e51f1`.
- Verify manifest fingerprint `6fd0cff52fe4f10f48b59fd52fe9b8a48100dcb2140b47f06b097b4ef884fa3b`.

Корень `/home/r9zhenka/Desktop/ai talent hub/agentic_course/.cp3-frozen-2d13990`.
Raw/events: `results/cp3/campaign-20261201-frozen/verify-final.jsonl` и
`verify-final.events.jsonl`. Workspace — `workspaces/baf-B2-2-8a17fd2d38` внутри этой кампании.
Остальные attempts могут продолжать дополнять файл; заметка относится только к
этим точным task/repeat/session/run, а не к текущему общему score verify-final.

## Задача и последовательность

Нужно найти все Python-файлы, читающие DB_URL из окружения, игнорируя комментарии,
и записать отсортированные пути по одному в строке answer.txt.

| seq model | Фаза | Сообщённые токены | Следующий tool result |
|---|---|---:|---|
| 2 | execute | 694 | seq6 RunCommand success, duration 842.493 ms |
| 7 | execute | 1424 | seq11 RunCommand success, 13157.432 ms |
| 12 | execute | 3129 | seq16 RunCommand success, 10361.848 ms |
| 17 | execute | 3637 | seq21 RunCommand success, 17217.3 ms |
| 22 | execute | 4200 | seq26 RunCommand timeout, 30349.398 ms |

Всего model_calls=5, model_responses_observed=5, tool_calls=5. Все tool calls —
RunCommand, ни WriteFile, ни ReadFile в этой последовательности нет. Все пять
model events имеют phase execute. До первого предварительного финала и открытия
verification run не дошёл: это не неудача внутри обязательного этапа verify.
Название выбранной policy не означает, что в каждом её неудачном запуске этот
этап уже успел начаться.

Seq6 выводит listing и часть путей; seq11 выводит число 200 и строки с DB_URL,
включая комментарии. Seq16 и seq21 оба показывают те же 12 строк реальных
чтений окружения в module_000, 017, 034, 051, 068, 085, 102, 119, 136, 153,
170, 187. Это наблюдаемые результаты четырёх успешных команд. Из них нельзя
восстановить точные shell-строки или внутренние мотивы повторного поиска.

## Пятый инструмент и терминальный результат

Operation ID `6cacbb6902ce4a2396659a311f02e3dc-4-0`:

- seq23: tool_start RunCommand;
- seq24: sandbox stage started;
- seq25: sandbox stage running;
- seq26: tool_result outcome error, error_kind timeout;
- seq27: единственный финальный result outcome error с тем же timeout fault.

В seq26 stdout/stderr пусты, exit_code=null, truncated=false,
duration_ms=30349.398. Error:

```json
{"kind":"timeout","message":"Command exceeded its deadline","retryable":false}
```

Настроенный предел одной операции — до 30 секунд, общий run deadline — 600,
максимум model calls — 16. Наблюдаемая длительность операции около 30.35 секунды
включает обработку и cleanup; это не доказательство обхода лимита. Общий run
завершился около 121.52 секунды и после пяти обращений к модели, поэтому
наблюдённый исход не является исчерпанием 600 секунд или 16 model calls.

Точная команда пятого инструмента не сохранена. Нельзя объявлять конкретный
алгоритм поиска, сетевое ожидание, зависимость от провайдера или состояние CPU
причиной timeout. Отдельное наблюдение cleanup на хосте здесь не выполнялось.
В raw нет cleanup_error/manifest_error: это отсутствие записанной ошибки,
а не отдельная проверка всех процессов после отказа.

## Артефакт и итоговая оценка

answer.txt отсутствует при чтении workspace. Все 200 исходных fixture-файлов
сравнились побайтно с исходными значениями. Поэтому даже ранее полученные в
stdout правильные 12 строк не заменяют требуемый output-файл.

Исходный verdict pass=false, error_kind=timeout, reason содержит тот же command
fault. Итоговый FAIL сохраняется. Для этой задачи hidden Python-function grader
не применяется. Новых результатов проверки или исправленного ответа не создавали.

Серверная duration финала — **121518.692 ms**, runner generation_ms —
**122659.011 ms**, runner duration_ms — **123364.852 ms**. Все эти значения
относятся к разным границам измерения и взяты из исходных наблюдений.

## Что означает usage_partial в этом случае

Сохранённые ответы сообщают **694 + 1424 + 3129 + 3637 + 4200 = 13084 токена**;
final/raw содержат то же значение. В отличие от
[API timeout B6.3](timeout-trace-draft.md), здесь нет разрыва между количеством
model calls и model responses, нет terminal kind model/category timeout или
ошибочного API response с usage_complete=false.

Однако raw usage_partial=true: runner консервативно ставит этот флаг для любого
итогового error_kind timeout, включая tool timeout. Флаг сохраняется как есть и
не переписывается. **Он сам по себе не доказывает потерянное шестое API-обращение
или неизвестный usage конкретного provider call.** Reported usage и budget charge
нужно объяснять отдельно; нельзя ошибочно приписать эту неудачу провайдеру.

## Граница вывода

Проверяемый факт — успешно исполнены четыре команды, пятая остановлена по deadline,
финального файла нет, verification-фаза не началась. Этот случай показывает
цену ограниченного выполнения и необходимость различать tool/API timeouts.
Он не доказывает, что сама verify policy вызвала замедление: нужен полный набор
сравнимых наблюдений, а не причинный вывод из одного выбранного запуска.
