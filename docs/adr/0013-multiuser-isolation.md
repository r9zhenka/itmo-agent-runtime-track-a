# 0013 — Владельцы, выделенные UID и контролируемое монтирование

Статус: решение принято; профиль установлен пользователем на Ubuntu,
37/37 SSH/FUSE checks и фактические UID/cgroup properties подтверждены. Это дополнение к
[0002](0002-sandbox.md), [0005](0005-mounting.md), [0006](0006-sessions.md) и
[0010](0010-conversation-history.md); исторические результаты ЧП3 не изменяются.

## Причина

Bearer owner изолирует HTTP sessions/history, но общий UID/SSH-доступ и
неограниченные ресурсы допуска не дают достаточной границы между участниками
на одном хосте. Нужен отдельный строгий профиль без обязательной новой VM.

## Решение

Сохраняем default `MULTIUSER_MODE=0`. При 1 manager принимает только opaque
remote IDs с авторитетным root-owned lease v1: owner/UID/GID/mode/expiry.
Gateway выводит owner из token, harness передаёт его manager; UID/GID клиента
не принимаются. Lease owner/mapping повторно проверяются перед командами,
immutable owner labels проверяет независимый watchdog.

Host broker определяет peer через Unix SO_PEERCRED и серверный профиль,
создаёт mountpoint и SQLite registry entry, запускает установленный worker под
выделенным UID/GID через systemd. Worker не получает Docker socket/provider key
и не может сам продлить root lease. Проверенные heartbeat продлевает broker;
EOF/потеря worker отзывает lease. Права/symlink/hardlink/schema/expiry ошибки
закрывают доступ. Root и Docker control plane остаются доверенными.

Выделенный sshd использует ForceCommand, root-owned код, назначенные UID,
фиксированные PermitOpen/PermitListen, без shell/SFTP/TTY/rc/agent forwarding.
Профиль установщика по умолчанию SSH 2222 и loopback gateway 18081, отдельно от
admin 22 / legacy 18080. Установщик работает dry-run до явного `--apply` и готовит
отдельный Compose project; существующий admin доступ не подменяется.

Персистентный SQLite quota ledger ограничивает owner sessions/runs/model
admissions, суточные условные token reservations, lifetime archive admissions и
reply bytes. Restart сохраняет неопределённые резервы, не повторяет команды.
При отсутствии ёмкости возвращается 429; FIFO-очереди нет. Global HTTP cap 64
приобретается до handler thread; strict owner HTTP cap 4 — после auth, до body/SSE.
Systemd workers/user slices и отдельные control-service cgroups ограничивают
CPU/RAM/PIDs после установки.

## Последствия и границы

- Существующий trusted-development workflow сохраняется. Strict deployment
  требует отдельных профилей, ключей, root-owned установки и согласованных
  HTTP owners/Unix UID/reverse ports; включения одной переменной недостаточно.
- Один kernel и привилегированная root/Docker control plane не дают полной
  изоляции от root, kernel bugs или container escape. Новой VM здесь нет.
- 429 — backpressure без гарантии справедливой FIFO. До auth headers fairness
  по owner отсутствует: есть только global connection cap и timeout.
- Quota ledger/reply caps ограничивают логические записи; это не physical
  filesystem quota SQLite/WAL. Неизвестный provider usage держит reservation,
  но финансовый billing cap не доказан.
- Exporter quota 256 MiB / 4096 entries остаётся клиентской логической границей;
  локальные изменения обходят её. Она не заменяет серверную storage quota.

## Проверка и дальнейшая приёмка

Локальный реальный Docker 16/16 подтвердил разные UID, kernel DAC на папках 0700,
owner/mode/lease rejection, отсутствие секретов/socket в command containers,
раздельную отмену и ограниченный cleanup. Offline scenarios покрывают broker,
квоты, историю, HTTP admission, restricted client и installer dry-run.
Отдельная установленная host-приёмка37/37 подтверждает SSH2222/FUSE, разделение
двух пользователей, RO/quotas/history и очистку после потери клиентского SSH.
Фактические UID/cgroup properties записаны отдельными read-only reports.
Root-broker/guard SIGKILL, отказ Docker daemon и reboot в этом прогоне не проверены;
production-ready статус не заявляется. Отчёты: `docs/evidence/multiuser/`.

Подробности и актуальные настройки: [docs/multiuser.md](../multiuser.md).
