# Подготовленное развёртывание на существующую Ubuntu

Статус: **установлено пользователем и проверено на Ubuntu**. После явного согласия
пользователя исходники и новые тестовые HTTP-токены переданы по существующему
проверенному SSH. Hashes всех98 публичных файлов совпали, private JSON имеет
права0600, UID/GID20001–20002 и выделенные порты свободны. Dry-run установщика
на Ubuntu прошёл. Пользователь выполнил `--apply --start-runtime`; все три
новых systemd services активны. 37/37 SSH/FUSE checks, реальные UID/cgroups и
очистка после потери SSH подтверждены в `docs/evidence/multiuser/`. Рабочий
legacy runtime и административный SSH не менялись.

Используется отдельный staging-каталог
`/home/bebra/project-a-multiuser-20261202`. Передаются runtime/baf/client/scripts,
Dockerfiles, Compose и публичный пример профилей, два публичных SSH-ключа и
новый private JSON с HTTP-токенами только для тестовых Alice/Bob. Приватные SSH-ключи
остаются на Fedora в ignored `.runtime/multiuser-deploy/`; существующие `.env`,
provider keys, переписки, результаты кампании и рабочие папки не передаются.

После загрузки можно сначала просмотреть dry-run на Ubuntu:

```bash
cd /home/bebra/project-a-multiuser-20261202
python3 -B -m scripts.install_multiuser \
  --config docs/examples/multiuser-broker.json \
  --key alice=/home/bebra/project-a-multiuser-20261202/.runtime/public-keys/alice.pub \
  --key bob=/home/bebra/project-a-multiuser-20261202/.runtime/public-keys/bob.pub \
  --identities /home/bebra/project-a-multiuser-20261202/.runtime/identities.json
```

Для применения той же команды добавляются `sudo` перед `python3`,
`--rclone /home/bebra/.local/bin/rclone --apply --start-runtime` в конце.
Пароль вводит администратор в своём терминале; передавать его ассистенту не нужно.

Установка создаёт выделенные `pa_u20001`/`pa_u20002`, root-owned код в
`/opt/project-a`, конфиги/ключи в `/etc/project-a`, registry в `/var/lib/project-a`,
mount pool в `/srv/project-a/workspaces`, broker/SSH/runtime systemd units и
ограниченные per-user slices. При необходимости включает `user_allow_other` в
`/etc/fuse.conf`. Новый SSH слушает2222, gateway — loopback18081, проект Compose —
`project-a-multiuser`; отдельные image tags не заменяют legacy image. Новый runtime
использует synthetic replay, без provider key. Административный22 и legacy18080
не используются для нового профиля.

При повторной установке сначала закрываются все новые mount sessions и явно
останавливаются только три выделенных сервиса: `project-a-multiuser-ssh.service`,
`project-a-multiuser-runtime.service`, `project-a-workspace-broker.service`.
Установщик отказывается копировать код поверх активных процессов и не сбрасывает
профили или registry. Автоматической миграции owner/UID/портов нет.

После установки host key нового SSH проверяется через уже доверенный admin SSH;
`StrictHostKeyChecking` остаётся включён. Затем
[`check_multiuser_remote.py`](../scripts/check_multiuser_remote.py) проверяет двух
пользователей, реальные операции в их папках, UID/GID, запрет чужих ресурсов,
ограничение SSH forwarding, RO, квоту и очистку после потери соединения.
Успешный отчёт сохранён в [remote.json](evidence/multiuser/remote.json):37/37,
без live model calls. Отдельные root-broker/guard SIGKILL и reboot в этом прогоне
не проверялись. Офлайн- и Docker-отчёты остаются отдельными от host-приёмки.
