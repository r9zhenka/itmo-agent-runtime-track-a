# Multiuser isolation: состояние реализации и оставшаяся приёмка

Отдельный worktree/branch `feature/multiuser-isolation`, исходная база `a31a1d0`.
Исторический CP3 frozen source и scored results не изменяются. Новая VM не
требуется; общий kernel и root/Docker control plane остаются доверенной границей.
[Архитектура и развёртывание](multiuser.md), [ADR0013](adr/0013-multiuser-isolation.md).

## Реализовано

1. **Owner → отдельный UID/GID.** Strict `MULTIUSER_MODE=1` принимает только
   opaque remote ID и root-owned lease v1. Owner берётся из HTTP token,
   сопоставляется с lease, Docker User берётся из trusted UID/GID. Права,
   symlinks/hardlinks, expiry/mode и per-command mapping проверяются; watchdog
   удаляет контейнер с неверным owner/lease. По умолчанию остаётся mode 0.
2. **Mount broker и ограниченный SSH.** Root Unix broker использует SO_PEERCRED,
   серверные профили/ports, приватный SQLite registry и отдельный systemd worker.
   Worker не пишет lease и не читает server `.env`. Restricted entrypoint,
   root-owned wrappers и installer готовят SSH 2222/gateway 18081, ForceCommand,
   PermitOpen/PermitListen; admin SSH/legacy runtime остаются отдельными.
3. **Ресурсы и допуск.** Systemd worker/per-user slices и control-service Compose
   override подготовлены установщиком. SQLite owner/global admission caps,
   суточные model calls/reservations и корректное освобождение slots реализованы.
   Backpressure возвращает429, FIFO нет. HTTP global cap 64 до thread spawn и
   strict owner cap 4 до body/SSE ограничивают slow-body ресурсы.
4. **Архив и персистентный учёт.** Owner-scoped conversation history сохраняется;
   отдельный quota ledger учитывает lifetime sessions/runs и reply bytes.
   Restart не повторяет операции и удерживает unknown-usage reservation.
   Лимиты логические, физический размер SQLite/WAL не квотируется.
5. **Подготовлены проверки и установка.** Offline regressions покрывают
   Alice/Bob/forged leases, broker peer mismatch, квоты/restart/history,
   slow-body/SSE admission, restricted client и installer dry-run. Реальный
   Docker test 16/16 PASS проверил UID 20001/20002/kernel DAC/cancel/reaper на
   одноразовых bind fixtures без создания host accounts и без LLM.

Установщик по умолчанию dry-run; наличие кода не означает применения root
настроек. Конкретная команда установки предоставляется отдельно после review.
Общий технический статус — **готово к host-приёмке, не production-ready**.

## Осталось подтвердить на реальном установленном профиле

Итог локально: 435/435 offline и16/16 реальный Docker; отчёты в
`docs/evidence/multiuser/`. Загрузка исходников и новых test HTTP identities
на Ubuntu требует явного согласия после отказа автоматической проверки;
установка требует sudo. [Конкретный план](multiuser-deployment.md).

- Применение root-owned account/key/wrapper/broker/sshd/unit/FUSE настроек
  и запуск отдельного replay runtime. Пока не выполнено: требуется sudo.
- Два настоящих Unix/SSH peer: отказ shell/SFTP/чужих ports/чужого workspace,
  разделённые history/quotas, правильный UID/GID реального FUSE mount.
- Фактические aggregate user slice/worker/control-service cgroups и отсутствие
  дополнительной группы Docker у выделенных пользователей.
- SIGKILL/EOF реального helper/worker/broker: lease revoke, отсутствие leaked
  command containers, FUSE mounts, rclone и worker units. Результат записать
  отдельно; offline stubs и обычные bind mounts этой проверки не заменяют.

Для этого не нужны новые платные model calls. Не следует расширять Docker 16/16
на неподтверждённые SSH/FUSE/systemd свойства.

## Явные ограничения

Shared kernel/root control plane; admission429 без FIFO; archive bounds не
physical FS quota; token reservation не exact billing. Exporter 256 MiB / 4096 entries
остаётся клиентской логической квотой и обходится локальными изменениями.
Pre-auth HTTP соединения имеют общий cap 64/timeout 45 s без owner attribution.
Эти ограничения должны сохраняться в объяснении системы и итоговой приёмке.
