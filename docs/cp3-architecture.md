# Архитектура: legacy и строгий multiuser профиль

На одной Ubuntu поддерживаются два разных профиля. Multiuser feature из
`ffd80e3` дополняет систему; исторические **351 live attempts** измеряли frozen
`2d13990`, а не новые UID/broker/quota paths. Их corrected scores 106/114/102
остаются отдельным результатом [ЧП3](cp3-report.md).

| Профиль | Подключение | Инструменты | Модель и назначение |
|---|---|---|---|
| Legacy, поддерживается | Admin SSH 22 / gateway 18080, прежний remote_mount helper | UID/GID 1000, lease пишет legacy guard | Выбранный plan-execute, live DeepSeek; quality 351 относится к frozen 2d |
| Strict multiuser, установлен | Отдельный SSH 2222 / loopback gateway 18081, ForceCommand broker_client | UID/GID 20001 для Alice, 20002 для Bob; root lease authority | Отдельный Compose project `project-a-multiuser`, synthetic replay для приёмки |

Это один доверенный Linux-хост с разными Unix identities и container/DAC access
checks. Нового kernel на каждого tenant нет. Ubuntu VM имеет отдельное ядро от
Fedora; root broker, manager/watchdog и Docker daemon остаются trusted control plane.
[ADR 0013](adr/0013-multiuser-isolation.md), [multiuser](multiuser.md).

## Strict: папка, identity, lease и команда

```mermaid
flowchart TB
  subgraph Fedora["Fedora"]
    C["Клиент Alice + собственный HTTP token"]
    F["Локальная папка"]
    E["WebDAV exporter"]
    F --- E
  end
  subgraph Ubuntu["Одна Ubuntu VM"]
    S["SSH 2222: pa_u20001, ForceCommand broker_client"]
    B["Root broker: SO_PEERCRED → trusted profile"]
    P["Root config: owner, UID/GID, ports, modes, caps"]
    W["Systemd guard/rclone: UID 20001, supplementary groups cleared"]
    L["Root-owned authoritative lease v1"]
    R[("Root-private SQLite mount registry")]
    G["Gateway 18081: Bearer → owner"]
    H["Harness: admission + выбранная policy"]
    Q[("SQLite tenant quota ledger")]
    A[("SQLite conversation history")]
    M["Sandbox manager: owner/mode/expiry/UID checks"]
    D["Одноразовый Docker tool: lease UID, network none"]
    X["Независимый Docker watchdog"]
    RP["Отдельный LLM proxy: replay в strict приёмке"]
  end
  C -->|"SSH + разрешённые forwards"| S
  S -->|"Unix socket, peer UID"| B
  P --> B
  B -->|"Opaque ID + precreated mountpoint"| W
  E -->|"Reverse SSH/WebDAV"| W
  W -->|"Heartbeat после mount check + exporter probe"| B
  B --> L
  B --> R
  S -->|"Свой HTTP token, create/release"| G
  C -->|"RPC/SSE через SSH"| G
  G -->|"Internal owner"| H
  H --> Q
  H --> A
  H --> RP
  H --> M
  L --> M
  L --> X
  M --> D
  X -->|"Deadline/lease cleanup"| D
  W -->|"Bind /work"| D
```

Broker слушает `/run/project-a/workspace-broker.sock`, проверяет kernel
`SO_PEERCRED` и получает owner/UID/GID/allowed ports/modes/caps из root config.
Клиент не назначает server path или UID: broker генерирует `remote-<32hex>`,
создаёт owner mountpoint и запускает установленный root-owned worker код.
Trusted launcher очищает environment/groups и сбрасывает UID/GID **до** guard.
Worker не получает provider key/Docker socket и **не пишет/не удаляет root lease**.
Только broker продлевает lease после проверенного heartbeat; EOF long Unix
connection сначала отзывает lease, затем останавливает worker/unmount/удаляет
только пустой mountpoint. Registry/flock и root ownership отделены от worker.

Manager проверяет opaque ID, owner/mode/expiry и UID/GID из authoritative lease,
а не клиентские поля; watchdog сверяет immutable labels. `ro` дополнительно
ограничен exporter/rclone/Docker. Tool container не получает host root, БД,
Docker socket, SSH credentials или API key. Parent mount/session и одноразовая
команда имеют разные lifecycle; отмена не откатывает уже записанный файл.

### Реальный сценарий из установленной приёмки

Alice выбирает Fedora-папку с `src/alice_dates.py`, содержащим `parse_date`,
подключается как `pa_u20001` через 2222 и свой reverse port 22001. Broker связывает
peer UID 20001 с owner `alice`, выдаёт opaque workspace и root lease. Gateway
сопоставляет её HTTP token тому же owner; чужой token/path/owner не заменяет lease.
На bundled B2.1 «Find the file defining parse_date. Write its relative path to
answer.txt.» replay-harness запускает настоящий RunCommand под UID 20001 и
`answer.txt` появляется в исходной Fedora-папке. Bob UID 20002 не может открыть
Alice session/history/workspace; это проверено [37 SSH/FUSE checks](evidence/multiuser/remote.json).
Это автоматизированный headless сценарий, не утверждение о личном GUI-показе.

## Три разные SQLite БД

| Хранилище | Где | Для чего |
|---|---|---|
| Conversation history | Harness `/data/history.sqlite3`, named history volume своего Compose project | User/final assistant и статусы, чтение только по HTTP owner |
| Tenant quota ledger | Strict harness `/data/tenant-limits.sqlite3` | Active session/run slots, daily model admissions/token reservations, lifetime counters |
| Mount registry | Host `/var/lib/project-a/workspaces.sqlite3`, root-private | Owner/UID/GID/mode/port/lifecycle mount; без токенов |

Quota ledger допускает модельный вызов до отправки и сохраняет unknown usage
резерв. Defaults: owner 2 active sessions/1 run, global 4 runs; quotas сервера
не задаются пользовательским prompt. Broker ограничивает active/setup connections
до чтения payload/создания thread, ports, mounts и lifetime rows (default 1000
на owner, включая closed/failed). Это логические admission caps, не физическая
квота размера SQLite/WAL и не гарантия QoS при любой атаке. Exporter limits
256 MiB/4096 entries относятся к стандартному клиенту; произвольный WebDAV endpoint
не становится доверенным enforcement этой квоты на хосте.

Systemd задаёт worker **и aggregate per-user slice** CPU/RAM/Tasks limits;
command containers имеют отдельные Docker limits и run admission. Worker slice
не является cgroup всех Docker-команд tenant. Host inspection подтверждает
конфигурацию/actual UID/groups/cgroups, не нагрузочный OOM/CPU-throttling тест.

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

## Три алгоритма и границы результатов

| Policy | Обязательный переход | Цена и граница |
|---|---|---|
| baseline | Модель → tools или final | Нет дополнительной фазы |
| plan-execute | Model без tools → непустой план → execution | План расходует общий model-call budget |
| verify-final | Первый final → verify → успешный tool → новый final | Tool может быть слабой проверкой; независимый grader остаётся отдельным |

Историческая кампания 2d13990 использовала 16 model calls, configured deadline 600 s,
tools ≤30 s, max_tokens 2048 и максимум 3 параллельные сессии; actual concurrency
перед 100M stop снижался из-за headroom. Это не числа нового strict quality run:
strict 37 checks выполнялись в replay, provider calls 0. Выбор plan-execute по
351 закреплён [ADR 0012](adr/0012-final-harness-selection.md) и не переоценивается
после добавления multiuser. Source/manifests — consistency checks, не remote attestation.

Внешний [HumanEval+ пилот](humaneval-plus.md) завершён на 20 выбранных задачах,
по одной попытке каждым способом: one-shot **17/20 (85%)**, plan-execute **18/20 (90%)**.
Agent использовал реальный local Harness controller на Fedora и borrowed manager
на Ubuntu; это отдельный manifest/budget от исторической кампании 351.
Known usage 210648 + held reserve 390000 за 3 unknown calls = conservative charge
600648/1000000; это не точное provider consumption. [Отчёт](humaneval-report.md),
[аудит](evidence/humaneval-plus/audit-pilot-final.json), [архив](evidence/humaneval-plus/pilot/README.md).
Разница в одну задачу при разных workflow/бюджетах не доказывает причинный эффект;
полный 164 benchmark и leaderboard rank не заявляются.

## Что проверено и что не проверено

- Historical HumanEval source `8b0a4bb`: [493 offline tests PASS/81.625 s](evidence/humaneval-plus/offline.json).
- Multiuser `ffd80e3`: [37/37 installed SSH/FUSE](evidence/multiuser/remote.json),
  [16/16 actual Docker](evidence/multiuser/tenant-docker.json),
  [host verification](evidence/multiuser/host-verification.json) и
  [actual resources](evidence/multiuser/host-resources.json).
- [435 multiuser offline](evidence/multiuser/offline.json), CP3 этапы 336/341 и
  Ubuntu 291/15 step acceptance — отдельные historical scopes.
- Current opt-in structured planning `fe8b468`: [620 offline PASS/88.787 s](evidence/planning-v2/offline.json)
  и [22/22 Docker checks](evidence/planning-v2/docker.json). Это не завершённая новая
  live quality comparison; [A/B статус](planning-v2-report.md) ведётся отдельно.
  Из 14 ADR записей [0014](adr/0014-structured-planning.md) описывает opt-in policy.

Это не новый CI/push, личная GUI-демонстрация, reboot acceptance или root-broker/
guard SIGKILL test. Последние две fault-проверки в 37-check host прогон не входили.
