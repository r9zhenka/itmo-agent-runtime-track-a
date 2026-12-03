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

Установщик по умолчанию dry-run. После явного согласия на передачу пользователь
выполнил root-установку на существующей Ubuntu; отдельный replay runtime,
SSH2222 и gateway18081 работают. Исторический legacy gateway18080 также здоров.

## Выполненная приёмка

- Offline435/435 и реальный Docker16/16.
- Установленный SSH/FUSE профиль:37/37 checks, `complete=true`, `passed=true`,
  live model calls0. Два настоящих пользователя работают со своими папками,
  чужие workspace/session/history/events/cancel запрещены; RO escalation и
  реальные записи при RO отклоняются, quotas разделены.
- Проверены ForceCommand и назначенные forwarding scopes; дополнительные
  SFTP-пробы отклонены самим sshd до запуска helper.
- Реальные UID/GID20001/20002; root-owned installed runtime hashes; mount worker
  без supplementary groups/эффективных capabilities. Два аккаунта без Docker,
  sudo/wheel/root group membership.
- Фактические worker/per-user/SSH slices и пять control containers имеют
  заданные CPU/RAM/PID limits. Это inspection, без отдельного worker OOM-теста.
- Потеря клиентского SSH процесса удаляет его lease/mount/command containers;
  другой пользователь продолжает работу. Лишних worker/rclone не осталось.

Публичные отчёты: [docs/evidence/multiuser/](evidence/multiuser/).
[Установка](multiuser-deployment.md) выполнена; новые платные model calls не нужны.

## Дополнительные сценарии, ещё не проверенные на установленном профиле

Отдельные принудительные SIGKILL root-broker/guard, Docker daemon failure,
перезагрузка хоста и нагрузочное исчерпание ресурсов mount worker в этом прогоне
не выполнялись. Source/fixture tests не считаются доказательством этих host-сбоев.
Production-ready статус не заявляется.

## Явные ограничения

Shared kernel/root control plane; admission429 без FIFO; archive bounds не
physical FS quota; token reservation не exact billing. Exporter 256 MiB / 4096 entries
остаётся клиентской логической квотой и обходится локальными изменениями.
Pre-auth HTTP соединения имеют общий cap 64/timeout 45 s без owner attribution.
Эти ограничения должны сохраняться в объяснении системы и итоговой приёмке.
