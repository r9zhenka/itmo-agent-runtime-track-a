# Multiuser: отдельные владельцы на одном Linux-хосте

Статус: строгий профиль установлен на существующей Ubuntu; **37/37 сквозных
SSH/FUSE проверок прошли**, реальные UID/GID и systemd/container limits
подтверждены. Offline435/435 и Docker16/16 также прошли. Это не заявление
о полной изоляции от общего kernel или готовности к production.
[Решение ADR0013](adr/0013-multiuser-isolation.md) фиксирует границы модели.

## Профили и путь запроса

`MULTIUSER_MODE=0` — значение по умолчанию: остаётся прежний профиль доверенной
разработки. `MULTIUSER_MODE=1` включает проверки владельца и квот, но сам по себе
не устанавливает broker, аккаунты или SSH. Без подготовленного root-owned pool,
lease и tenant profile доступ отклоняется; fallback к обычному local bind нет.
`ALLOW_LOCAL_RW=1` не разрешает обход строгого режима.

В [примере конфигурации](examples/multiuser-broker.json) Alice использует
UID/GID 20001, Bob — 20002; соответствующие выделенные SSH-аккаунты установщика —
`pa_u20001` и `pa_u20002`. HTTP owner, UID/GID и разрешённые reverse ports задаёт
администратор. Клиент не выбирает server path, владельца или UID.

```mermaid
flowchart LR
  C[Клиент: локальная папка] -->|SSH 2222, ограниченные forwards| S[ForceCommand broker_client]
  S -->|Unix socket + SO_PEERCRED| B[Root workspace broker]
  B --> W[Systemd worker под выделенным UID]
  W -->|rclone/FUSE, reverse WebDAV| C
  B --> L[Root-owned lease + SQLite registry]
  S -->|Bearer token, gateway 18081| G[Gateway]
  G --> H[Harness: archive + quota ledger]
  H --> M[Sandbox manager]
  L --> M
  M --> D[Одноразовая command-песочница: UID из lease]
  L --> R[Независимый watchdog]
  R --> D
```

Порты 2222/18081 относятся к выделенному профилю установщика, отдельно от
административного SSH 22 и прежнего gateway 18080. Gateway слушает loopback;
клиент использует разрешённый SSH forward. Пример закрепляет порты 22001–22002
за Alice и 22003–22004 за Bob.

## Где проходит граница доверия

| Компонент | Проверка и полномочия |
|---|---|
| Gateway | Определяет owner по bearer token; публичный запрос не задаёт owner. Сессии и история авторизуются по owner. |
| Restricted SSH | Отдельный sshd с ForceCommand, без пользовательского shell/SFTP, TTY, rc, agent/X11 forwarding. PermitOpen разрешает только gateway; PermitListen — назначенные профилю loopback-порты. |
| Root broker | Проверяет SO_PEERCRED Unix-соединения, сопоставляет UID с профилем, выбирает opaque `remote-<32hex>` и заранее создаёт mountpoint. Registry хранит lifecycle/owner, не токены. |
| Mount worker | Запускается из установленного root-owned Python-кода, сбрасывает дополнительные группы и UID/GID до назначенных. Нет Docker socket и provider key. Worker сообщает heartbeat, но не пишет авторитетный lease. |
| Manager/watchdog | Оба — доверенная Docker control plane. Проверяют owner/mode/expiry lease; User контейнера берётся из lease, а не запроса. Watchdog использует immutable owner/workspace labels. |

[Broker](../runtime/workspace_broker.py) работает через
`/run/project-a/workspace-broker.sock`; конфигурация —
`/etc/project-a/workspace-broker.json`, registry —
`/var/lib/project-a/workspaces.sqlite3`. Исполняемый код устанавливается в
`/opt/project-a`, mount pool в примере — `/srv/project-a/workspaces`.
[SSH helper](../runtime/broker_client.py) не читает серверный `.env`: mount token
отправляет broker, HTTP token использует только для gateway create/release.

Lease v1 связывает `workspace, owner, uid, gid, mode, expires`. Pool/control
принадлежат root и не доступны для записи другим; lease — root-owned regular
single-link 0644. Чтение ограничено 4096 bytes, проверяет symlinks, права, поля и
срок. На каждом исполнении manager повторно проверяет owner и UID/GID mapping.
При потере worker/helper lease отзывается; manager/watchdog завершают операции.
Это не восстановление или повтор команды после неоднозначного сбоя.

## Ресурсы и хранение

[Quota ledger](../runtime/tenant_limits.py) — отдельная SQLite WAL БД,
`/data/tenant-limits.sqlite3`. Она отделена от owner-scoped архива разговоров
`/data/history.sqlite3` и от host broker registry. Одновременно ledger обслуживает
один harness; restart помечает старые активные записи interrupted и сохраняет
неопределённые резервы, не возобновляя выполнение.

Настройки по умолчанию на owner при `TENANT_LIMITS_JSON={"alice":{},"bob":{}}`:

| Параметр | Значение |
|---|---:|
| Активные sessions / runs | 2 / 1 |
| Model admissions в сутки UTC | 200 |
| Условный дневной token budget | 20000000 |
| Резерв перед одним model RPC | 1000000 |
| Lifetime admissions sessions / runs | 1000 / 1000 |
| Максимум bytes финального ответа | 65536 |

`TENANT_GLOBAL_RUN_LIMIT=4` ограничивает общие активные runs.
Превышение ёмкости даёт 429/backpressure; FIFO-очереди и гарантии очередности нет.
Отмена, завершение и release освобождают execution slots; неоднозначные вызовы
не переисполняются. Полный usage уточняет charge, неизвестный сохраняет резерв
не ниже известных токенов. Это учёт допуска новых вызовов, не точный billing cap.

Ограничения archive — **логические** lifetime admission counts и reply bytes.
Они не являются физической filesystem quota SQLite/WAL/pages/служебных файлов,
не включают автоматическую ротацию и не обещают фиксированный объём диска.

HTTP-сервисы допускают не более 64 handler connections до запуска потоков.
У strict gateway `TENANT_HTTP_REQUEST_LIMIT=4`: authenticated owner занимает слот
до чтения POST body или SSE poll, слот освобождается на ошибке/EOF/disconnect.
Пятый запрос owner получает429, другая identity сохраняет свою ёмкость.
До получения auth headers владелец неизвестен: действует общий лимит 64 и
socket timeout 45 s, а не отдельная пользовательская квота; общий overload даёт 503.
Это ограничение ресурсов, не гарантия QoS при любой сетевой атаке.

Systemd ограничивает worker и aggregate per-user slice. В примере на worker/slice
CPUQuota 100%, MemoryMax 256 MiB, TasksMax 64; SSH user slice дополнительно ограничен
50% CPU/192 MiB/32 tasks. Установщик готовит отдельный Compose override для control
services: 0.5 CPU / 256 MiB / 128 PIDs на сервис. Фактические значения и размещение процессов
в cgroups подтверждены на Ubuntu в `host-resources.json`; это read-only inspection,
а не нагрузочная проверка OOM/CPU-throttling mount worker. Command-песочницы сохраняют network none, read-only
root, dropped capabilities и собственные CPU/RAM/PID/tmpfs ограничения.

## Установка и использование

[Установщик](../scripts/install_multiuser.py) по умолчанию делает dry-run.
Для реального применения нужны sudo/root, Linux systemd, Docker, OpenSSH server,
`/dev/fuse`, fusermount3 и закреплённый rclone 1.68.2. Следует заранее выбрать
свободные выделенные UID/GID/порты, публичные SSH-ключи и owner profiles.

Порядок развёртывания:

1. Проверить пример broker config, соответствие HTTP owners и SSH UID, выделенные
   порты и ключи. Секреты не записывать в Git.
2. Просмотреть dry-run установщика и изменения `/opt/project-a`, `/etc/project-a`,
   account/slice/unit/FUSE-настроек. Существующий admin sshd и legacy stack не
   должны использоваться вместо отдельного профиля.
3. Просмотреть [конкретный план для текущей Ubuntu](multiuser-deployment.md).
   Загрузка требует согласия, применение — sudo. В текущем развёртывании
   пользователь выполнил `--apply --start-runtime`, службы активны.
4. Проверить broker/SSH/systemd и реальные два клиента: запрет чужих ID/forward,
   EOF/SIGKILL, lease expiry, unmount/worker/container cleanup, cgroup limits.
   Нужны реальные результаты этой приёмки, а не только наличие unit-файлов.

Установщик готовит `project-a-workspace-broker.service` и
`project-a-multiuser-ssh.service`; с `--start-runtime` также создаётся
`project-a-multiuser-runtime.service` для запуска после перезагрузки без сборки
образов. Runtime — отдельный Compose project
`project-a-multiuser`, отдельные image tags и loopback gateway 18081.
Новый runtime создаётся в replay, без provider key. Повторная установка требует
заранее остановить только эти три выделенных сервиса и закрыть mounts. Установщик
проверяет inactive/failed, берёт installation и broker registry flock до проверки
записей и копирования файлов; обновление живого worker запрещено. Приватные клиентские параметры
в `/etc/project-a/clients/` root-only; их передачу владельцу организует администратор.

После установки CLI поддерживает `--multiuser`, `--ssh-host`, назначенный
`--remote-export-port`; defaults SSH 2222/gateway 18081. `--server-repo` для этого
профиля не нужен: код берётся из установленного root-owned entrypoint.
[Клиент](../client/__main__.py) сохраняет прежний режим без `--multiuser`.

## Что уже проверено и что ещё открыто

Итоговый offline suite: **435/435 PASS**, 76.726 s.
[Отчёты и hashes исходников](evidence/multiuser/offline.json) сохранены вместе
с Docker- и parser-проверками в `docs/evidence/multiuser/`.

Локальный **реальный Docker 16/16 PASS**, Docker 29.9.3: controller root/CapEff0,
оба UID 20001/20002, папки 0700, read/write собственного bind, Bob PermissionError
даже при дополнительном bind Alice, запрет чужого ID/mode/expired lease,
отмена Alice без остановки Bob и cleanup/reaper только своего instance.
Commands не получают Docker CLI/socket, source, секреты или token env.
Сам Docker-test не создавал host accounts и не менял сервисы; temporary fixtures
и контейнеры удалены. Отдельная Ubuntu-установка создала два выделенных профиля. Скрипт: [check_tenant_docker.py](../scripts/check_tenant_docker.py).
Отчёт и отдельная data-only validation: `results/multiuser/tenant-docker.json`
и `tenant-docker.validation.json`; JSON содержит время, image ID и source SHA.

Сквозная проверка подготовлена в
[check_multiuser_remote.py](../scripts/check_multiuser_remote.py): два отдельных
SSH-ключа, запрет shell/посторонних forwards, собственные записи с UID/GID,
чужие сессии/история/leases, quota, RO и потеря SSH с отдельной read-only проверкой
очистки через административный SSH. До задач она проверяет replay mode отдельного
LLM proxy. На установленном профиле скрипт прошёл **37/37 checks** с `complete=true`,
`passed=true` и без live model calls. [Отчёт](evidence/multiuser/remote.json).

Offline tests также покрывают broker peer/profile/lease, tenant quotas/history,
restricted client, installer dry-run и HTTP slow-body admission. Они не доказывают
работу установленного SSH/FUSE/systemd или сбои реального mount worker.
Отдельные [host-resources](evidence/multiuser/host-resources.json) и
[host-verification](evidence/multiuser/host-verification.json) подтверждают
реальные worker UID/GID20001, пустые supplementary groups, CapEff0, host-visible
FUSE, cgroup limits worker/slice/SSH user и пяти control containers; обе Unix
учётки без docker/sudo/wheel/root groups. Проверены root-owned22 runtime source
files и hashes, запрет SFTP для обеих учёток, отсутствие worker/rclone leftovers
и здоровье gateway18080/18081. Bob UID/GID20002 проверен самим SSH/FUSE сценарием.

Потеря реального клиентского SSH процесса проверена: её lease/mount/command
containers удалены, Bob продолжил работу. Принудительные SIGKILL отдельно
root-broker/guard, отказ Docker daemon и reboot хоста **в этом прогоне не
проверялись**. Нельзя приписывать эти свойства отчёту37 checks.

Остаётся общий kernel и доверенная root/Docker control plane. Нет отдельного
ядра на пользователя, защиты от root/kernel/Docker escape или полной
межпользовательской сетевой/физической дисковой изоляции. Экспортные 256 MiB / 4096
entries обеспечивает клиентский WorkspaceServer: прямые локальные изменения
обходят этот logical exporter budget. Поэтому его нельзя называть серверной
physical filesystem quota или независимой от клиента защитой storage backend.
