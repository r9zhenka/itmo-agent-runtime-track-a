# Задержка collector после недоступности SSH-forward: read-only аудит

Снимок **2026-12-01 23:24–23:27 UTC**. Проверены исходные rows/sidecars
`results/cp3/campaign-20261201-resumed/verify-final.*.jsonl`, SQLite metadata
на Ubuntu (read-only) и существующие gateway SSE. Новых model calls, перезапусков,
изменений сессий, runtime или оригинальных результатов не выполнялось.

Это не доказанный бесконечный hang: оба подозрительных слота завершились локальным
watch timeout около 900 секунд. На сервере они завершились существенно раньше.

| Наблюдение | B4.1 #3 | B4.2 #2 |
|---|---|---|
| session_id | `2583850c3d8943da8ca61b5c56750ee0` | `54ba1fb6818046a9a314ebdc83066ba3` |
| run_id | `bf7ffcd258ba4706b76c8522b4fa4d6e` | `62c573d4682d47babfaaa70baa6a300a` |
| SQLite created UTC | 23:08:39.365237 | 23:09:25.568672 |
| SQLite assistant terminal UTC | 23:11:44.205272 | 23:11:44.255916 |
| SQLite conversation closed UTC | 23:11:48.654074 | 23:11:48.847162 |
| Server terminal seq | 37 | 58 |
| Server run duration_ms | 184637.075 | 138525.246 |
| Server terminal | error, model / transport | error, model / transport |
| Known tokens | 16986 | 19157 |
| Model calls / observed responses | 8 / 7 | 9 / 8 |
| Original collector last seq | 36 (tool_result) | 57 (tool_result) |
| Original collector generation_ms | 902261.832 | 901659.566 |
| Original collector verdict | FAIL, timeout | FAIL, timeout |

Оба серверных terminal errors сообщают `Provider connection failed`,
`category=transport`, `usage_complete=false`. Это ошибка соединения с API;
точная первопричина сети/провайдера из этих данных неизвестна. Серверные результаты
отсутствуют в первоначальных collector sidecars: следующий seq доступен через
серверный gateway, но не был получен исходным клиентом. Полные серверные extras
сохранены отдельно в [collector-watch-gap-full-events.json](collector-watch-gap-full-events.json).
Это дополнение к доказательствам, а не замена оригинальных raw rows или sidecars.

Для сравнения, B4.2 #1 (`ae613ea8ae884f398c18e091f5034096`) получил server terminal
seq61: error model/transport, duration_ms=152955.710, known tokens=17185,
8 calls / 7 responses. Его collector generation_ms=254377.825; он сохранил
саму API-ошибку. Все три строки имеют отдельную `cleanup_error`:
`Unmount failed; inspect server mountpoints before retrying`.

В **23:24:59.355633 UTC** для трёх соответствующих remote workspaces
`remote-ad02332f88234120b03cc02606806aa2`,
`remote-3081c623a15f46b19f0cb7275894e186`,
`remote-350c9856eefc4313af5aeaf1dea5ef07` не было mounts и running containers.
Всего на VM в этот момент найдено 3 процесса `runtime.remote_mount`; их точная
привязка к sid и exit codes прежних SSH/helper процессов не архивированы.
SQL status `closed` сам по себе не доказывает конкретный process exit.

## Что объясняет замороженный код

В commit `2d13990` `Client.watch()` повторяет retryable transport failures до
900-секундного deadline. `RemoteClient` проверяет `process.poll()` методом
`ensure_connected()` перед `send/history`, но наследует `event_batch()` без
такой проверки. HTTP-транспорт через недоступный SSH-forward может поэтому
возвращать retryable failure до истечения watch deadline, даже когда серверный
run уже завершился. Это согласуется с двумя пропущенными terminal events и
наблюдаемой задержкой, а не свидетельствует о продолжающейся модели 900 секунд.

`runtime.remote_mount` публикует cleanup error/closed и освобождает сессию в
`finally`; точная причина завершения helper и его OS exit status для этих двух
attempts в доступной телеметрии не установлены. Нельзя приписывать задержку
`WorkspaceServer.server_close()` только по длительности: локальные строки
зафиксировали именно timeout из `watch()`, и helper/cleanup диагностика отдельно
указывает unmount failure.

Проверка readiness helper перед чтением SSE — отдельное исправление MAIN,
рассматриваемое вне замороженной кампании. Здесь оно не применялось.
Матрица продолжает измерять исходный benchmark CLI с 900-секундным поведением;
отдельные server extras не меняют FAIL на PASS и не подменяют метрики/ошибки raw.
