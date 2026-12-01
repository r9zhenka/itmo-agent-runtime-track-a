# Архитектура ЧП3: история и три алгоритма

Эта схема дополняет [подробную архитектуру ЧП2](cp2-architecture.md). Файловая
песочница и монтирование прежние; добавлены SQLite-архив и выбор алгоритма
харнеса. Наличие схемы не подтверждает завершение сравнительных прогонов.

```mermaid
flowchart TB
    subgraph Fedora["Fedora: клиент и независимый grader"]
        GUI["GUI / CLI"]
        Files["Выбранная папка"]
        Export["WebDAV exporter: ro/rw, квоты"]
        Grader["Независимый checker: отдельные Docker-контейнеры для кода"]
        Files --- Export
    end
    subgraph Ubuntu["Ubuntu VM: отдельное ядро от Fedora"]
        Helper["SSH-helper"]
        Guard["Host mount_guard"]
        Fuse["rclone / FUSE"]
        subgraph Compose["Docker Compose: управление"]
            Gateway["Gateway: token → principal"]
            Harness["Harness: один выбранный алгоритм"]
            Proxy["LLM proxy: единственный получатель provider key"]
            Manager["Sandbox manager"]
            Watchdog["Независимый watchdog"]
            History[("SQLite: history volume /data")]
        end
        Engine["Docker daemon / socket"]
        Command["Одноразовый контейнер инструмента: UID/GID 1000, сеть none"]
    end
    Model["Провайдер: фиксированная модель DeepSeek"]
    GUI -->|"SSH: JSON RPC / SSE"| Gateway
    GUI -->|"SSH: управление подключением"| Helper
    Export -->|"Обратный SSH-туннель"| Fuse
    Helper --> Guard
    Guard -->|"Lease, контроль и очистка"| Fuse
    Gateway -->|"Проверка владельца / internal RPC"| Harness
    Harness --> Proxy
    Proxy -->|"HTTPS через provider-транспорт"| Model
    Harness -->|"user / final assistant / статусы"| History
    Harness -->|"start / events / cancel / release"| Manager
    Manager --> Engine
    Watchdog -->|"Deadline / lease"| Engine
    Engine --> Command
    Fuse -->|"bind mount /work"| Command
    Files -->|"Результаты в исходной папке"| Grader
```

Только manager и watchdog имеют Docker socket. Только harness монтирует
`history` volume. Контейнер инструмента не получает ни socket, ни БД, ни API key.
Gateway определяет HTTP identity; один SSH-аккаунт и Docker-хост остаются общей
доверенной границей, отдельной ОС-изоляции пользователей схема не обещает.

## Чтение архива после перезапуска

```mermaid
sequenceDiagram
    participant C as Клиент
    participant G as Gateway
    participant H as Harness
    participant DB as SQLite volume
    C->>G: history_list или history_get + Bearer
    G->>G: Определить principal; внешний owner запрещён
    G->>H: Internal RPC с owner=principal
    H->>DB: SELECT с фильтром owner
    DB-->>H: Диалоги / сообщения страницы
    H-->>G: Данные и следующий cursor
    G-->>C: Только доступная этому владельцу история
```

Архив переживает restart сервисов и удаление старой сессии из оперативного кэша.
Он не восстанавливает gateway owners, модельный контекст, SSE-буфер или
исполнение команд. После рестарта старые незавершённые записи `running` становятся
`interrupted`; для новой работы создаётся новое подключение. Режим просмотра
History не исполняет сообщения. Подробности: [SQLite](history.md).

## Три алгоритма на одной модели

| Policy | Обязательный переход | Цена и граница |
|---|---|---|
| baseline | Модель → tools или окончательный ответ | Нет дополнительного этапа |
| plan-execute | Сначала модель без tools → непустой план → execution | Один из 16 вызовов потрачен на план |
| verify-final | Первый финал → verify → успешный инструмент → новый финал | Дополнительная проверка расходует общий бюджет; её смысл может быть слабым |

У всех одинаковые 16 model calls, настроенный run deadline 600 s, ≤30 s на инструмент,
max_tokens=2048 и три параллельные сессии. Текущий model RPC и очистка имеют отдельные
таймауты и могут завершиться позже дедлайна; это не строгий предел wall-clock времени. Planning и verification не получают
скрытые тесты и не заменяют grader. Реальные переходы находятся в
[RunPolicy](../runtime/harness_policy.py), а их цена наблюдается в событиях
`harness_policy`/`phase` и финальных `model_calls`/`tool_calls`.

В эксперименте меняется только выбранная policy. Все три ветки находятся в
одном снимке кода и образе. Источники, настройки, среда, fixtures и чекеры связаны
manifest; наблюдаемая policy сверяется с ним. Это проверка согласованности и
deployment preflight, а не криптографическая аттестация доверенного Docker-хоста.
Сравнение относится к стратегиям одной модели. Метод: [ADR 0011](adr/0011-harness-comparison.md).
