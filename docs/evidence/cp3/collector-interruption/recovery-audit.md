# Collector interruption: read-only reconciliation evidence

Controller сообщил exit143 около **2026-12-01 22:51:21 UTC**. На момент сбора
verify ledger содержал 23 строки; три session IDs ниже в них отсутствовали.
Аудит не устанавливает, кто отправил сигнал процессу.

## Источники

- [History metadata](server-history-metadata.json): только три заданные сессии;
  user text сокращён до task ID, длины и SHA256. Полной БД или переписки нет.
- [Capture manifest](capture.json) и `*.trace-metadata.jsonl`: filtered metadata.
- [Original manifest](original-traces-capture.json) и `*.server-original.jsonl`:
  **байт-в-байт исходные metadata-only server traces**, hashes совпали с первой capture.
- `*.full-events.json`: **полные SSE event payloads**, включая tool results,
  полученные по watch существующих run IDs. Это parsed JSON, не HTTP wire bytes.
- [Known runs](known-runs.json) и [workspace metadata](local-workspace-metadata.json):
  IDs, counters, phases, directory birth times, размеры и hashes файлов.

Все поля оригинального server metadata, кроме timestamp, сверились с полными
SSE events. Timestamp в SSE нет; его источник — отдельный исходный server JSONL.
SQL читался mode=ro/query_only. Provider key не извлекался, не использовался и не публиковался; create/send не вызывались.
Ни сервисы, ни source, ни исходный ledger, ни candidates не изменялись.

## Фактически начатые и отменённые run

| Task | Session | Created at | Final seq | Calls / responses | Tool calls / result events | Known tokens |
|---|---|---:|---:|---|---|---:|
| B3.2 | `68766ca220ea4e149bc0eb96bc89d30a` | 1796165177.306067 | 68 | 15 / 14 | 13 / 13 | 68282 |
| B3.3 | `e1bf416b6a294a04b9c35822c3af3fc0` | 1796165180.4119165 | 72 | 14 / 13 | 14 / 15 | 47690 |
| B3.3 | `b641f2ee566c483da6b084d17cc732f7` | 1796165299.524752 | 55 | 10 / 9 | 11 / 11 | 21139 |

Все три conversation closed, message status cancelled, assistant text пуст.
У каждого единственный terminal outcome cancelled, все дошли до verify, последние
tool results успешны. Terminal timestamps из server JSONL:
1796165480.8738093, 1796165481.0424974, 1796165481.0597537. Они согласуются по времени
с остановкой collector; это не доказательство причины конкретного системного сигнала.

У e1bf... есть 15 tool_result при tool_calls=14: один validation result не
дошёл до actual tool dispatch. Серверный счётчик не заменяется числом событий.
Сумма известного usage **137111**, ещё три API calls начаты без полученного до
cancel ответа. Их окончательный usage неизвестен. Эти попытки не являются
незапущенными/бесплатными и остаются в учёте attempts и общего расхода.

## Что известно о task, workspace и repeat

SQL prefix доказывает B3.2 для 68766... и B3.3 для e1bf.../b641... . Prompt hashes
двух B3.3 одинаковы. Сам сервер номера repeat не сохранил. В ledger уже есть
B3.2#1/#2, единственный отсутствующий слот этой задачи — #3.

Локальные unrecorded directories birth UTC и близкие server created times:

- B3.2 `baf-B3-2-125589dd9a`: 22:46:16.831206670 → server22:46:17.306067.
- B3.3 `baf-B3-3-b8c2878f4f`: 22:46:19.862127566 → server22:46:20.4119165.
- B3.3 `baf-B3-3-ca879fa7cd`: 22:48:19.069016395 → server22:48:19.524752.

Хронология поддерживает ассоциацию каталогов и сессий, но не является сохранённым
полем SID→folder→original-repeat. Содержимое файлов не заменяет отсутствующий
нормальный финал/checker verdict; все эти реальные run завершились отменой.

## Допустимые новые bookkeeping labels

Двум exchangeable B3.3 с одинаковыми prompts/config можно детерминированно
назначить **новые служебные** labels1/2 по created_at: ранняя e1bf... →1, поздняя
b641... →2. Обязательны repeat_label_recovered=true, original_repeat_unknown=true
и описание метода. Историческую привязку нельзя объявлять доказанной. Их два
одинаковых FAIL дают неизменные task aggregate quality/cost и pass-rate spread
при перестановке. Per-repeat tokens/time после такой процедуры не исторические
и не могут служить строгими paired measurements между policies.

Точные SID/run/events/server duration/usage сохраняются. Client generation_ms и
полное client duration потерянный collector не записал; их нельзя выдумывать или
незаметно подменять server duration. В рамках этого аудита reconstructed scored
records не создавались. Следующий шаг должен сохранить отдельную provenance,
все исходные evidence и полный учёт затрат, не получать новые PASS или заменяющие
ответы модели. Внешняя отмена не доказывает содержательную ошибку verify policy.
