# Постоянный provider proxy: операционный артефакт

После бюджетной остановки выполнено переключение на transient user-unit
`project-a-provider-proxy.service`: [handover](handover.json),
[проверка доступа](live-validation.json). API-запросов генерации не было.
Runtime, images, параметры модели и прежние адреса проверены без изменений;
рабочая policy возвращена к baseline, без выбора победителя.

Это инфраструктура Fedora → Ubuntu вне замороженного исходника эксперимента.
Ключи API supervisor не читает. Transient unit отделён от терминального процесса;
автозапуск при входе и user lingering не включались. Ниже также приведён вариант
постоянной установки, который оператор может применить отдельно.

На Fedora локальный прокси слушает `127.0.0.1:12334`. Пользовательский systemd
держит один SSH-процесс с двумя обратными перенаправлениями:

- Ubuntu `/home/bebra/itmo-agent-runtime-track-a/.runtime/provider-proxy.sock`
  → Fedora `127.0.0.1:12334` — прежний Unix transport LLM proxy;
- Ubuntu `127.0.0.1:17890` → Fedora `127.0.0.1:12334` — прежний прокси Docker/apt.

Имена, адреса назначения, `.env`, модель и расположение bind mount не меняются.
TCP-порт на Ubuntu открыт только на loopback. SSH использует существующие
`/home/r9zhenka/.ssh/config`, alias `project-a-ubuntu`, ключ и known_hosts:
`BatchMode=yes`, `StrictHostKeyChecking=yes`, keepalive 15 s × 3,
`ExitOnForwardFailure=yes`. Мультиплексирование отключено, поэтому supervisor
владеет своим SSH-процессом. Пароли и интерактивное подтверждение host key
не поддерживаются.

## Безопасность переключения

Сначала оператор проверяет, что нет активных запросов, и завершает именно
предыдущий туннель штатным способом. Скрипт сам не ищет и не убивает чужие
процессы. Если существующий Unix socket принимает соединение, запуск завершается
ошибкой: живой socket никогда не удаляется.

Для оставшегося socket скрипт проверяет владельца, тип через `lstat`, отсутствие
symlink в компонентах пути и владельца/права каталога `.runtime`. Удаление
разрешено только после `AF_UNIX.connect()` с `ECONNREFUSED` и повторной проверки
inode/type/UID. Ошибки доступа, timeout и любой другой результат запрещают
удаление. `StreamLocalBindUnlink=no` сохраняет этот запрет и в OpenSSH.
Предполагается один оператор данного Unix-пользователя; права этого же
пользователя не образуют границу изоляции от параллельной подмены пути.

После запуска своего SSH скрипт ждёт успешного Unix connect без HTTP-данных.
Затем выполняет на Ubuntu **только**:

```sh
cd /home/bebra/itmo-agent-runtime-track-a
docker compose up --no-deps --force-recreate -d --wait --wait-timeout 90 llm-proxy
```

Это требуется при каждом новом туннеле: текущий Docker bind монтирует **файл
socket** в `/run/provider-proxy.sock`, поэтому контейнер удерживает прежний
inode. До переключения оператор сверяет фактический mount. Скрипт не изменяет
bind layout, не пересобирает образ и не перезапускает остальные сервисы.
Compose использует прежнюю конфигурацию репозитория; оператор обеспечивает её
неизменность. У пользователя `bebra` должен уже работать `docker compose` без
`sudo`. Пересоздание `llm-proxy` прерывает его текущие запросы, поэтому первое
переключение проводят после закрытия активных сессий.

После готовности supervisor ждёт SSH. При его выходе или ошибке refresh он
завершается ненулевым кодом; systemd повторяет весь цикл. SIGTERM/SIGINT закрывает
только дочерний SSH. Команда `systemctl --user stop` останавливает перезапуски.
Наличие SSH/сокета не доказывает доступность локального прокси или внешнего API;
скрипт не делает HTTP/LLM health-запросов.

## Проверка команды без запуска

В корне MAIN на Fedora:

```sh
python3 docs/evidence/cp3/operations/provider_proxy_supervisor.py --dry-run
```

Результат содержит argv и пути, без соединений и чтения `.env`. У аргументов
`--ssh-host`, `--ssh-config`, `--remote-repo`, `--remote-socket`,
`--local-proxy-port`, `--remote-tcp-port` есть явные defaults выше. Запуск SSH и
Compose идёт через argv без локального shell; аргументы удалённого Python
экранируются `shlex.join` для удалённого shell OpenSSH.

## Пользовательский unit Fedora

После проверки артефакта оператор сохраняет
`~/.config/systemd/user/project-a-provider-proxy.service`:

```ini
[Unit]
Description=Project A provider proxy forwards to Ubuntu
StartLimitIntervalSec=0

[Service]
Type=simple
ExecStart=/usr/bin/python3 "/home/r9zhenka/Desktop/ai talent hub/agentic_course/itmo-agent-runtime-track-a/docs/evidence/cp3/operations/provider_proxy_supervisor.py"
Restart=on-failure
RestartSec=10
StandardInput=null
KillMode=control-group
TimeoutStopSec=15

[Install]
WantedBy=default.target
```

`ExecStart` содержит путь с пробелами в кавычках формата systemd. Нельзя заменять
его shell-строкой с неэкранированными пользовательскими данными. Скрипт должен
оставаться доступен по этому абсолютному пути.

Следующие команды — **действия оператора после согласованного переключения**:

```sh
systemctl --user daemon-reload
systemctl --user enable --now project-a-provider-proxy.service
systemctl --user status project-a-provider-proxy.service
journalctl --user -u project-a-provider-proxy.service -n 40 --no-pager
```

Перезапуск: `systemctl --user restart project-a-provider-proxy.service`.
Остановка: `systemctl --user stop project-a-provider-proxy.service`.
Unit работает в пользовательской сессии Fedora; для работы после выхода из
сессии отдельно требуется настроенный user lingering, здесь он не включается.
Если старый туннель ещё жив, unit безопасно откажется и будет повторять попытки:
оператор завершает прежний конкретный туннель, не удаляет socket вручную.

Проверки после переключения: unit active; два reverse forward присутствуют;
`llm-proxy` healthy после recreate; остальные сервисы не пересозданы. Проверять
доступ к proxy/API отдельным HTTP-запросом можно только как отдельное действие
оператора. Скрипт не меняет VPN, Docker daemon proxy, apt и конфигурацию модели.

## Выполненная проверка

[Десять локальных проверок](provider-proxy-validation.json) проверяют socket guard
и порядок запуска; воспроизведение — `python3 -B validate_provider_proxy.py`
из этой папки. Они не являются частью 330 offline-тестов приложения.

[Живая проверка](live-validation.json) подтвердила source/images/limits,
список доступных моделей через прежний Unix proxy и HTTP 401 от Docker registry
через `127.0.0.1:17890` (ожидаемый запрос аутентификации, транспорт работает).
Образы не скачивались, генерации модели не выполнялись.

Для активного transient unit достаточно `systemctl --user status
project-a-provider-proxy.service`; его лог также находится в
`/tmp/project-a-provider-proxy.log`. Остановка выполняется через
`systemctl --user stop project-a-provider-proxy.service`.
