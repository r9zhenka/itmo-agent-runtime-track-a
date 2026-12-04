# ЧП3: рассказ и демонстрация на 10–15 минут

Срок подготовки продлён пользователем; новая дата фиксации в этих материалах не установлена.

**Эксперимент завершён 351/351 live attempts.** Выбрана **plan-execute +
`deepseek-ai/DeepSeek-V4.1-Flash-1017`**: 114/117 после аудита; baseline 106/117,
verify-final 102/117. [ADR 0012](adr/0012-final-harness-selection.md) объясняет выбор
и цену: plan имеет больше reported tokens и выше median duration относительно
baseline. Это наблюдаемое сравнение фиксированной кампании, не причинное
доказательство превосходства policy и не выбор лучшей LLM.

[Исходная matrix](evidence/cp3/final-campaign/original/matrix.md): 321 PASS;
[corrected](evidence/cp3/final-campaign/corrected/corrected-matrix.md): 322.
Все 9 B5.4 проверены одинаково, только baseline#2 FAIL→PASS, 342 остальные записи
и raw/events/manifests сохранены; [audit](evidence/cp3/final-campaign/corrected/audit.json).
[Полные метрики](evidence/cp3/final-campaign/final-metrics.md),
[разбор](evidence/cp3/final-campaign/full-review.md) и
[архив](evidence/cp3/final-campaign/README.md) — основные артефакты показа.

[Deployment](evidence/cp3/final-campaign/selected-policy-deployment.json) подтверждён:
на Ubuntu plan-execute, пересоздан только harness, frozen source/images/точный model
ID/лимиты сохранены, generation requests 0. [Resources](evidence/cp3/final-campaign/resources.json):
117 final-cohort sessions closed, helpers/guards/rclone/FUSE/command containers 0.
Снимок `ffd80e3` добавил установленный strict multiuser профиль:
**37/37 SSH/FUSE**, **16/16 Docker**, реальные UID/groups/cgroups подтверждены
[host evidence](evidence/multiuser/host-verification.json). Исторический HumanEval
source `8b0a4bb`: [493/493 offline PASS, 81.625 s](evidence/humaneval-plus/offline.json).
Новый opt-in [structured planning](structured-planning.md) имеет отдельный
[620 offline PASS](evidence/planning-v2/offline.json) и
[22/22 Docker checks](evidence/planning-v2/docker.json) с synthetic model;
предыдущий core-stage прогон имел 573 теста. Улучшение live качества не заявлено. Новые [A/B результаты](planning-v2-report.md) завершены и аудированы: BAF72
и HE40; качество checker одинаково у v1/v2, цена v2 выше, поэтому она остаётся опцией.
Это отдельный эксперимент от исторической основной матрицы351.
Исторические 336 controller-stage, 341 post-campaign fixes и Ubuntu 291/15 steps
[своего снимка](evidence/cp3/ubuntu/summary.json) сохранены отдельно; эти числа
относятся к разным исходникам и не складываются в одну проверку текущей версии.
Frozen 2d13990 quality 351 и corrected 106/114/102 не переоценены новым feature.
Новый client guard/GUI не измерялись frozen CLI этой кампании. Новая CI, личная
устная репетиция и фактический пользовательский GUI-показ здесь не заявляются.

Слайды: [PDF](cp3-slides.pdf), [HTML](cp3-slides.html); ←/→ и N для заметок.

Рядом: [самопроверка 40 вопросов](cp3-self-check.md), [отчёт](cp3-report.md),
[архитектура ЧП3](cp3-architecture.md), [SQLite](history.md), [ADR index](adr/README.md).

## Два профиля: назвать до показа

| Что | Legacy/live quality | Strict multiuser acceptance |
|---|---|---|
| SSH/gateway | Admin 22 /18080 | Отдельный 2222 /loopback 18081 |
| Запуск mount | Прежний remote_mount helper/guard | ForceCommand broker_client → root broker → systemd guard |
| Lease/UID | Legacy guard пишет lease, default UID 1000 | Broker пишет authoritative owner/UID lease; Alice 20001, Bob 20002 |
| Модель | Выбранный plan-execute + live DeepSeek | Отдельный `project-a-multiuser`, replay, provider calls 0 |

Старая поддержка остаётся; quality-результаты принадлежат только frozen
legacy 351, а не strict replay. Ссылки: [multiuser](multiuser.md),
[37 SSH checks](evidence/multiuser/remote.json), [16 Docker](evidence/multiuser/tenant-docker.json),
[ADR 0013](adr/0013-multiuser-isolation.md). Всего 14 ADR records, включая opt-in [structured planning 0014](adr/0014-structured-planning.md).

Отдельный HumanEval+ пилот завершён: **40/40 попыток на тех же 20 выбранных задачах**,
one-shot **17/20 (85%)**, plan-execute **18/20 (90%)**. [Отчёт](humaneval-report.md),
[независимый аудит](evidence/humaneval-plus/audit-pilot-final.json),
[архив](evidence/humaneval-plus/pilot/README.md). Known usage — 210648 токенов;
390000 удержаны за 3 unknown calls; charge 600648/1000000 — консервативный учёт,
не измеренный расход провайдера. Это малый пилот разных workflow и бюджетов,
не полный HumanEval+ 164 и не leaderboard rank; перевес одной задачи не доказывает
причинного превосходства plan-execute. [Методика](humaneval-plus.md).
Новый CI/push, личная GUI-демонстрация, reboot и root-broker/guard SIGKILL
этими проверками не подтверждаются.

## Первая минута

> Я делаю среду исполнения coding-агента. Пользователь выбирает папку на Fedora,
> а инструменты агента работают с ней в ограниченных Docker-контейнерах на Ubuntu.
> Модель выбирает действие, харнес организует цикл, sandbox-manager исполняет
> инструмент, а gateway проверяет доступ клиента.
>
> Папка доступна через WebDAV, SSH-туннель и rclone/FUSE. Каждый вызов инструмента
> получает новый контейнер; файлы общей рабочей папки сохраняются. Для аварийной
> очистки монтирования и контейнеров предусмотрены разные независимые процессы.
> Переписка сохраняется в SQLite и доступна своему владельцу после рестарта;
> выполнение прерванной команды при этом не возобновляется.
>
> Качество измеряем отдельным набором из 39 задач с независимыми чекерами.
> В эксперименте сравнил 351 попытку: baseline, plan-execute и verify-final
> на одной DeepSeek. Выбрал plan-execute по 114/117 после аудита; это лучший
> наблюдаемый результат набора, с явными ограничениями сравнения.

После вводной назвать результат: «Все 351 попытка собрана, по 117 на policy.
После единообразной коррекции получены 106/114/102 PASS. Выбрал plan-execute
ради наблюдаемого качества, принимая рост токенов/времени относительно baseline.
API/time-order/concurrency/budget confounds не дают считать это чистым
причинным эффектом планирования».

## Порядок выступления

| Время | Что показать | Главная мысль |
|---|---|---|
|0:00–1:00|Цель и полный результат|Удалённая среда меняет настоящую папку; выбранная пара имеет 114/117|
|1:00–3:00|Схему и harness.py|Gateway → harness → model/tool → observation → policy gate/final|
|3:00–5:00|Mount, ro/rw и lifecycle|Mount принадлежит подключению, контейнер — операции; guard/watchdog чистят разное|
|5:00–6:30|History и SQLite|Owner-scoped архив после restart, без возобновления команд|
|6:30–8:00|39 задач и hidden grader|Оценка независима от публичного теста/заявления агента|
|8:00–11:00|Original/corrected matrix и 2–3 трейса|Равномерный audit, сохранённые FAIL и границы diagnosis|
|11:00–13:00|C1–C4 и ADR 0012|Plan 12/12 composites; совместимость базиса не универсальное доказательство|
|13:00–15:00|Цена и ограничения|Токены/время/unknown usage; почему выбранная policy не «лучшая вообще»|

Для десяти минут оставить одну запись History и один успех/один отказ. Основная
таблица — полная 351, не историческая ЧП2 или snapshot 288. Длительность сценария
не подтверждает, что студент уже провёл личную репетицию.

## Архитектура: что объяснить без чтения всего кода

- **Клиент:** GUI/CLI, выбранная папка, экспорт WebDAV, SSH-туннель, RPC и события.
- **Gateway:** определяет principal по Bearer-токену, проверяет владельца активной
  сессии. Для истории передаёт владельца сам; внешний клиент не задаёт `owner`.
- **Harness:** хранит рабочую историю контекста в памяти, принимает сообщения,
  проверяет tool arguments, вызывает llm-proxy/sandbox-manager, выдаёт события
  и единственный терминальный результат. Ограничивает шаги и время.
- **LLM proxy:** обращается к провайдеру; именно ему доступен API key. Режим
  `live`, synthetic replay и recorded replay имеют разное происхождение результатов.
- **Sandbox-manager:** на каждый новый вызов ReadFile/WriteFile/RunCommand создаёт
  отдельный контейнер с общей папкой `/work`, затем удаляет контейнер.
- **SQLite history:** сохраняет пользовательские сообщения и финальные ответы,
  владельца и статусы в named volume. Не является полным рабочим контекстом агента.

Код: [harness](../runtime/harness.py), [gateway](../runtime/gateway.py),
[manager](../runtime/sandbox_manager.py), [history store](../runtime/history.py).
Ответ без tools завершает цикл только если его разрешает выбранная policy:
baseline принимает сразу, plan-execute сначала требует план, verify-final
задерживает первый кандидат до проверки инструментом. Значение `outcome=success`
означает нормальное завершение этого цикла; соответствие заданию проверяет
отдельный чекер.

### Короткий реальный strict сценарий

Alice подключает Fedora-папку с `src/alice_dates.py`/`parse_date` как `pa_u20001`
через 2222 и reverse port 22001. Root broker получает UID 20001 из SO_PEERCRED,
находит owner `alice` в серверном profile, создаёт opaque workspace и запускает
systemd guard под выделенным UID/GID с очищенными supplementary groups.
Worker после FUSE/probe шлёт heartbeat; только root broker выдаёт/продлевает lease.
Gateway получает owner из HTTP token, manager сверяет его с lease и запускает
настоящий RunCommand под UID 20001. Bundled B2.1 replay находит файл и пишет
`answer.txt` в исходную Fedora-папку. Bob UID 20002 не получает чужие session,
workspace/history; helper EOF отзывает lease и приводит к cleanup. Это
[автоматизированная приёмка](evidence/multiuser/remote.json), не личный GUI-показ.

## Монтирование, права и сбои

Путь данных: папка Fedora → локальный WebDAV exporter → обратный SSH-туннель →
rclone/FUSE на Ubuntu → Docker bind mount `/work`. Это доступ к исходным файлам,
а не независимая копия workspace. Для появления внешней правки файл нужно читать
заново. Модель получает содержимое через инструменты, а не прямой доступ к Fedora.

Режим `ro`/`rw` выбирает пользователь перед Connect. `ro` действует в exporter,
rclone и Docker. `.git`, traversal, символические и жёсткие ссылки запрещены;
экспорт ограничивает содержимое 256 MiB, число файлов/каталогов 4096, одну загрузку
64 MiB. Это ограничения agent-write, а не квота действий локального пользователя.
WebDAV не поддерживает всю POSIX-семантику, например произвольную дозапись и chmod.
Подробнее: [remote mount](remote-mount.md), [hardening](hardening.md).

В legacy контейнер инструмента по умолчанию UID/GID 1000:1000; в strict UID/GID
20001/20002 берётся из root lease, а не публичного запроса. В обоих profiles нет capabilities/сети,
с read-only корнем и ограниченным tmpfs. Manager и watchdog имеют Docker socket
и входят в доверенную часть системы. Контейнер разделяет ядро Ubuntu; отдельное
ядро от Fedora обеспечивает VM. Нельзя выдавать контейнер за полноценную VM.

В legacy `runtime.remote_mount` — SSH-helper на Ubuntu; он запускает host
mount_guard/rclone. Guard примерно раз в секунду проверяет `.agent-health` и
сам обновляет legacy lease на 10 s. В strict эту роль разделяют broker_client,
root workspace_broker и systemd guard: worker проверяет mount/exporter и сообщает
heartbeat, но root lease пишет только broker. Per-user slice ограничивает worker
aggregate CPU/RAM/PIDs, Docker-команды имеют свои отдельные limits и run admissions.
Manager читает lease перед/во время операции, отдельный Compose watchdog удаляет
контейнеры с истёкшим deadline или недействующим lease. Guard очищает монтирование
при закрытии управляющего pipe, даже если helper погиб от SIGKILL.

При обрыве только SSE операция может продолжаться: клиент дочитывает события
по cursor, пока они сохранены в памяти. Потеря SSH/папки приводит к отзыву или
истечению lease и остановке операций. Cancel не откатывает записанные файлы.
Неоднозначную операцию после обрыва нельзя автоматически повторять: эффект мог
уже произойти. Guard SIGKILL, отказ Docker/хоста могут требовать ручной очистки.

## SQLite: показать на защите

Открыть [history.md](history.md), затем `HistoryStore.begin()`/`finish()` и ветку
`history_list`/`history_get` в gateway. Пояснить четыре отличия:

1. **Identity:** `CLIENT_TOKEN` даёт имя `default`; дополнительные разные токены
   из `CLIENT_IDENTITIES_JSON` дают именованных владельцев. Общий токен — общий
   владелец. HTTP identity не создаёт отдельного Unix-пользователя.
2. **Данные:** архив содержит запрос пользователя и финальный ответ на запуск,
   workspace/mode/timestamps/status. Промежуточные tool calls и SYSTEM отдельно
   не архивируются. Пользовательские секреты в тексте попадут в БД как есть.
3. **Постоянство:** `/data/history.sqlite3` в named volume `history`; WAL и
   транзакции защищают согласованность записи. WAL не является резервной копией.
4. **Рестарт:** бывшие `running` помечаются `interrupted`. Старую переписку можно
   читать по владельцу, но команды, монтирование, SSE-буфер и контекст не оживают.

В strict есть ещё две отдельные БД: harness tenant-limits SQLite для session/run/
model admissions и host broker registry для mount lifecycle/UID binding. Это не
архив сообщений. Tenant defaults 2 sessions/1 run на owner, global 4 runs; полный
usage уточняет charge, unknown сохраняет резерв. Broker default 1000 lifetime
mount rows и tenant lifetime counts — логические caps, не filesystem quota SQLite.
Worker не имеет доступа к root registry или provider key. Подробнее: [лимиты](multiuser.md).

Архив и SSE имеют разные `seq`. Активные/закрытые сессии ограничены в оперативном
кеше; удаление из него не удаляет архив. Автоматического срока хранения и удаления
истории пока нет. При ошибке сохранения финального ответа harness сообщает
`outcome=error` с `history_persisted=false`: молчаливого обещания сохранности нет.

`docker compose restart` и обычный `down` сохраняют volume. `down -v` и текущий
`make down` его удаляют. Для согласованной копии работающей БД использовать SQLite
backup API из [инструкции](history.md), затем сохранить копию вне volume.

## БАФ и независимая проверка

Набор: 24 задачи курса B1–B8, восемь наших вариантов B1.4–B8.4, новая B9 из трёх
задач и четыре составные C1–C4 — 39. [Каталог](baf.md),
[обоснование своих задач](baf-additions.md).

B9 проверяет переписывание фактов под явные ограничения стиля: формат, порядок,
лексика, исключение приватных данных. Чекер детерминированный; это узкий контракт,
а не универсальная оценка творческого письма. C4 объединяет поиск актуальных
инцидентов, синтез, правила отбора, публичный стиль и сохранение результата.

Чекер читает итоговые файлы и наблюдённые события независимо от сообщения агента.
Для B6 и code composites исходник передаётся в отдельный ограниченный Docker-grader;
скрытые входы доступны только проверке, ожидаемые ответы остаются вне контейнера.
Публичные тесты можно изменить, но этим нельзя изменить независимый oracle.
Synthetic replay проверяет infrastructure, recorded replay воспроизводит захваченные
ответы, live измеряет пару. Эти режимы в матрице качества не смешиваются.

## Финальный эксперимент: как разобрать

[A-11](https://github.com/deeppavlov/agentic-course-itmo/blob/main/projects/A-agent-runtime.md) требует минимум три
реальные пары, а не три разные модели; две пары — лишь минимум допуска. API курса
подтвердил одну доступную модель `deepseek-ai/DeepSeek-V4.1-Flash-1017`. Поэтому
фиксируем её и сравниваем три алгоритма управления харнеса. Это вывод о стратегиях
на одной модели, а не о превосходстве моделей или переносимости на другие модели.

| Policy | Как меняет выполнение | Цена и граница |
|---|---|---|
| `baseline` | Обычный цикл модель → инструменты; ответ без tool calls завершает run | Нет обязательного отдельного планирования/перепроверки |
| `plan-execute` | Первый model turn без tools должен дать непустой план; затем открывается execution | План расходует один из общих model calls; это предварительный план без чтения workspace |
| `verify-final` | Первый кандидат финального ответа открывает verification; нужен минимум один успешный вызов реального инструмента в этой фазе, затем новый финал | Дополнительные обращения расходуют общий бюджет; успешный инструмент не доказывает правильность решения |

[RunPolicy](../runtime/harness_policy.py) задаёт переходы фаз, а
[harness](../runtime/harness.py) применяет их. Поэтому это разные алгоритмы:
управление действительно запрещает tools при планировании и задерживает финал
до verification; различается не только имя пары или необязательная просьба в prompt.
Все три ветки присутствуют в одном snapshot; policy фиксируется конфигурацией.

Общие пределы: **16 model calls на весь run**, включая plan/verify, до 30 секунд
на каждый инструмент и настроенный run deadline 600 секунд. Уже начатый model RPC
и очистка имеют отдельные таймауты и могут завершиться после этого дедлайна;
600 секунд — не строгая верхняя граница полного wall-clock времени. Дополнительных
16 вызовов на фазу нет; исчерпание бюджета означает ошибку. Параметры модели, исходные задачи/чекеры,
Docker images/resources, transport и настроенный максимум 3 сессии фиксированы.
Actual concurrency перед 100M stop снижался из-за budget headroom; 200M разрешение
восстановило запас, поэтому постоянная concurrency 3 не гарантировалась. Дополнительные ходы
могут уменьшить оставшийся execution budget — это измеряемая цена policy.

События `model` содержат `harness_policy` и `phase`; финальный `result` содержит
`model_calls`/`tool_calls`. По ним проверяется фактическое прохождение стадий,
а не только объявленная настройка. SQLite по-прежнему архивирует исходный запрос
пользователя и финальный ответ; план и управляющие verification-turns отдельно
в пользовательский архив не записываются.

Все 39 задач × 3 свежие попытки × 3 пары выполнены: 351/351, по 117.
[Original audit](evidence/cp3/final-campaign/independent-audit-original.json) и
[corrected audit](evidence/cp3/final-campaign/independent-audit-corrected.json)
подтверждают полное покрытие и совпадение метрик. Manifest связывает декларацию
и raw, не является удалённой аттестацией; фактические source/image probes отдельны.

| Policy | Original→corrected PASS /117 | C1/C2/C3/C4 (каждая /3) | Tokens reported | Unknown | Duration median/p95,s (N) |
|---|---|---|---:|---:|---|
|baseline|105→106|2/3/1/3|1363705|9|72.179 /236.841 (117)|
|plan-execute|114→114|3/3/3/3|1759716|2|110.150 /246.167 (117)|
|verify-final|102→102|3/2/3/3|3166810|15|150.362 /414.032 (114)|

Объяснить по порядку:

1. **Revision:**321→322 PASS. Все 9 B5.4 regraded одинаково, только baseline#2
   изменился. 342 прочие записи и все raw/events/manifests сохранены, новых calls 0.
2. **Разброс:** corrected repeat counts baseline 36/35/35, plan 38/38/38,
   verify 34/35/33 из 39. Три повтора — описательный разброс, не значимость.
3. **Цена:** reported 6290231 scored tokens, 26 uncertain usage. Conservative
   charge 110245813/200M — резервирование, не provider bill. Generation и duration
   разные метрики, три восстановленных verify client timings неизвестны (N=114).
4. **Отказы:** baseline B4.4#3 имеет правильный файл, но step-limit до final;
   baseline C1#1 `Ran 2 tests/OK` при exit 127 не даёт PASS. B5.4#2 — реальный
   дефект парсера наблюдения, исправлен единообразно. API/collector/timeout не удалены.
   [Full review](evidence/cp3/final-campaign/full-review.md) связывает детали с events;
   отсутствующие tool args не выдумываются.
5. **Artifacts:** [54 code attempts/216 files](evidence/cp3/final-campaign/candidate-artifacts.md):
   212 прочитаны, 4 отсутствуют. Это current bytes/hashes, а не historical grader attestation;
   при архивировании код не запускался.

## Свойство базиса и выбор пары

| Composite | Заданные составляющие | Baseline /3 | Plan /3 | Verify /3 |
|---|---|---:|---:|---:|
|C1 bugfix|B2→B1→B7→B4→B5|2|3|3|
|C2 расходы|B2→B8→B7→B3|3|3|2|
|C3 код/тесты|B1→B6→B5→B4|1|3|3|
|C4 уведомление|B2→B8→B7→B9→B3|3|3|3|

У plan C2/C4 все входящие B и C прошли: `compatible_on_tested_tasks`. Остальные
сочетания имеют `basis_not_perfect`: входящие B неидеальны, даже если C проходит.
Контрпример «все B прошли, C упала» не наблюдался; универсальное свойство не
доказано. Номер повтора разных задач не означает одну цепочку исполнения;
вероятности БАФ не перемножать без основания независимости.

Выбор **plan-execute + точный DeepSeek ID** принят в [ADR 0012](adr/0012-final-harness-selection.md):
114/117 против 106/117 baseline и 102/117 verify, все композиции 12/12. Относительно
baseline принимаем reported 1.760M против 1.364M и median 110.150 s против 72.179 s.
Ранние provider failures снижают reported cost baseline; сравнение не является
точным биллингом. Общий провайдер, последовательный порядок, concurrency,
перерыв/бюджетные ограничения не дают заявлять причинное превосходство.

## Демонстрация и запасной маршрут без провайдера

Deployment plan-execute подтверждён metadata-only без генерации; это не
подтверждение живой демонстрации студента. Для репетиции сначала показать
сохранённую History, полную matrix, code и archive. Отдельный GUI-показ после
preflight: [команды подключения](cp2-defense.md), запуск `python3 -m client gui`
из корня MAIN на Fedora. Подготовить новую фикстуру **до Connect**; ReadFile →
WriteFile, локальная правка → повторное чтение, затем новая ro-сессия и отказ
записи. Открыть History и пояснить owner. Не показывать реальные секреты.

Если SSH или провайдер недоступны, не менять основной live stack для имитации
успеха. Показать сохранённые архитектуру, исторические трейсы и текущий код,
явно назвав дату/ревизию evidence. Для воспроизводимого локального показа SQLite
можно выполнить из корня проекта без модели, сети и Docker:

```bash
python3 - <<'PYHISTORY'
from pathlib import Path
from tempfile import TemporaryDirectory
from runtime.common import Fault
from runtime.history import HistoryStore

with TemporaryDirectory(prefix='cp3-history-demo-') as directory:
    path = Path(directory) / 'history.sqlite3'
    store = HistoryStore(path)
    store.create('demo-session', 'alice', 'demo', 'ro')
    store.begin('demo-session', 'demo-run', 'Demo question')
    store.finish('demo-session', 'demo-run', 'success', 'Demo answer')
    store.close()
    store = HistoryStore(path)
    print('After reopen:', store.get('alice', 'demo-session')['messages'])
    try:
        store.get('bob', 'demo-session')
    except Fault as error:
        print('Other owner denied:', error.status)
    store.close()
PYHISTORY
```

Этот пример показывает повторное открытие БД и фильтр владельца в хранилище.
Он не проверяет HTTP-аутентификацию, deployed named volume, Docker-изоляцию или
качество LLM. Проверки клиентского API/аналитики можно отдельно запустить:

```bash
python3 -m unittest tests.test_history tests.test_history_client tests.test_cp3_experiment -v
```

Настоящий тест restart/изоляции владельцев в Compose выполнен в шаге
`conversation-history-restart` [приёмки Ubuntu](evidence/cp3/ubuntu/summary.json).
Его реализует [scripts/check_history.py](../scripts/check_history.py) в disposable
replay stack через `make check-all CHECK_ARGS=--existing-sshd` на подготовленной
Ubuntu. Не запускать его против основной live-системы. Новый повтор оценивать
по его собственному отчёту; сохранённый PASS относится к указанному снимку.

## Критерии готовности

- [x] Frozen 2d/351, HumanEval 8b/493, strict 37/Docker 16 и planning 620/Docker 22 (ранее core 573) имеют отдельные scopes.
- [x] Одна разрешённая модель, три реальных policy, 351/351 live attempts и manifests.
- [x] Полная original/corrected matrix, единообразный B5.4 audit, сохранены FAIL/unknown usage.
- [x] Разобраны C1–C4, реальные трассы, ограничения и принятый ADR 0012; deployment подтверждён отдельно.
- [x] SQLite owner/restart проверены в isolated Compose; backup/volume/no-auto-resume объяснены.
- [ ] Студент лично провёл GUI-показ/запасной маршрут и репетицию 10–15 минут.
- [ ] Студент отвечает на [самопроверку](cp3-self-check.md) своими словами.
- [ ] Перед публикацией завершён финальный review и получено разрешение на push.

## История для дополнительного вопроса

Первый cap 100M дал stop 288/351, не потерю результатов. После явного разрешения
200M продолжили только 63 never-started слота; исходные FAIL и charge сохранили.
Три collector interruptions восстановили по SSE как FAIL без новых create/send.
[История в отчёте](cp3-report.md) и [архив 288](evidence/cp3/campaign/README.md)
сохранены неизменно. Текущий итог 351 и выбор не заменяют эти исторические данные.

## Опубликованный CI

MAIN `a31a1d0` прошёл [GitHub Actions46977010493](https://github.com/r9zhenka/itmo-agent-runtime-track-a/actions/runs/46977010493):
`offline` и `docker`, включая `make test-ci` и изолированный `make check-all`.
[Снимок проверки](evidence/cp3/current-main-ci.json) относится только к этому SHA;
Новые planning-v2 проверки локальные; отдельная GitHub CI для этих изменений здесь не заявляется.
