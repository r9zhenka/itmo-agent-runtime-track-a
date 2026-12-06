# ЧП3: самопроверка по нашей реализации

Здесь 40 коротких вопросов для устной тренировки. Сначала ответь сам, затем
раскрой ответ. Оценка: **0** — не объяснил; **1** — пересказал; **2** — объяснил
на конкретном примере и назвал границу гарантии. Максимум — 80, это учебная
самооценка, а не официальная шкала курса.

**Итог: 351/351 live attempts, все три пары по 117.** Выбрана **plan-execute +
`deepseek-ai/DeepSeek-V4.1-Flash-1017`**: 114/117, baseline 106/117,
verify-final 102/117 после uniform-аудита. [ADR 0012](adr/0012-final-harness-selection.md),
[исходная matrix](evidence/cp3/final-campaign/original/matrix.md),
[corrected matrix](evidence/cp3/final-campaign/corrected/corrected-matrix.md).
Проверены все 9 B5.4: только baseline#2 FAIL→PASS, 321→322 суммарно;
342 остальные записи и raw/events/manifests неизменны, новых генераций нет.
[Audit](evidence/cp3/final-campaign/corrected/audit.json) и
[независимые проверки](evidence/cp3/final-campaign/README.md) сохраняют обе версии.

Исторический HumanEval source `8b0a4bb`: [493/493 offline PASS, 81.625 s](evidence/humaneval-plus/offline.json).
Установленный multiuser feature `ffd80e3`: [37/37 SSH/FUSE](evidence/multiuser/remote.json),
[16/16 actual Docker](evidence/multiuser/tenant-docker.json),
[реальные UID/cgroups](evidence/multiuser/host-resources.json). Legacy 22/18080 live
plan-execute поддерживается рядом со strict 2222/18081 replay. Исторические 336/341,
435 multiuser и Ubuntu 291/15 steps — отдельные исторические snapshots.
Текущий opt-in structured planning `fe8b468`: [620 offline PASS, 88.787 s](evidence/planning-v2/offline.json)
и [22/22 Docker checks](evidence/planning-v2/docker.json), отдельно от live quality.
Новая [A/B проверка](planning-v2-report.md) завершила BAF 72 и HE 40: checker BAF 36/36
у обеих, HE plus 18/20 у обеих. V2 остаётся opt-in; charge 2 956 066/5M с резервом 130k,
allocations BAF 3M/HE 2M не менялись. Это отдельный scope, не пересчёт 351.
Frozen 2d13990 quality 351 не измеряет новые strict/planning features; 14 ADR records,
включая [0014](adr/0014-structured-planning.md).
Это не новый CI/push, reboot или root-broker/guard SIGKILL acceptance. Новый client guard/GUI проверены отдельно от measured frozen CLI
`2d13990`; матрица не измеряет их улучшение. [Resources](evidence/cp3/final-campaign/resources.json)
подтверждает 117 closed и отсутствие активных команд/mount helpers/guards/rclone/FUSE.
[Deployment plan-execute](evidence/cp3/final-campaign/selected-policy-deployment.json)
подтверждён после измерений без generation requests. Эти материалы не подтверждают
личную устную репетицию или фактический пользовательский GUI-показ.

Для короткой тренировки: вопросы 1–5, 9–12, 14–20, 23–40. Для полного прохода
ответь на все вопросы, затем покажи код или реальный артефакт к пяти из них.

Опорные материалы: [сценарий защиты](cp3-defense.md), [план эксперимента](cp3-plan.md),
[SQLite и API истории](history.md), [схемы ЧП3](cp3-architecture.md),
[remote mount](remote-mount.md), [каталог БАФ](baf.md),
[свои задачи](baf-additions.md), [ADR](adr/README.md).

Код: [harness](../runtime/harness.py), [gateway](../runtime/gateway.py),
[history](../runtime/history.py), [client API](../client/api.py),
[policy](../runtime/harness_policy.py), [анализатор ЧП3](../scripts/cp3_experiment.py).

## 1. Какова роль каждого основного компонента?

<details>
<summary>Ответ</summary>

Клиент экспортирует выбранную папку и общается с сервером. Gateway аутентифицирует HTTP identity и проверяет доступ, harness организует цикл модели и инструментов, llm-proxy обращается к провайдеру, sandbox-manager управляет контейнерами. SQLite хранит архив переписки, guard и watchdog отвечают за разные виды аварийной очистки.

</details>

## 2. Как проходит одно сообщение через harness?

<details>
<summary>Ответ</summary>

message() сохраняет запрос в архив и добавляет его в рабочий контекст, затем запускает worker. run() передаёт историю модели, проверяет вызовы, выполняет их через manager и возвращает наблюдения в контекст. Ответ без tools завершает baseline; в plan-execute первый такой ответ переводит план в execution, а в verify-final первый кандидат открывает verification. Финал допустим только после policy gate; лимиты, ошибки и отмена также дают терминальный исход.

</details>

## 3. Почему на каждый вызов инструмента создаётся новый контейнер?

<details>
<summary>Ответ</summary>

Это упрощает ограничение времени, очистку дочерних процессов и получение чистого окружения вне workspace. Общая папка /work сохраняет файлы между вызовами. Цена — startup overhead и отсутствие сохранённого shell-состояния: cd в одном RunCommand не меняет каталог следующего.

</details>

## 4. Чем снять монтирование отличается от удалить контейнер?

<details>
<summary>Ответ</summary>

Монтирование делает клиентскую папку доступной на Ubuntu; контейнер — среда одного вызова инструмента, которой эта папка подключена. Удаление контейнера останавливает его процессы, но не обязательно снимает FUSE mount на хосте. Unmount отключает удалённый доступ, сохраняя исходные файлы на Fedora.

</details>

## 5. Кто выбирает ro/rw и что происходит при записи в ro?

<details>
<summary>Ответ</summary>

Пользователь выбирает режим перед Connect; он закрепляется за сессией, для смены нужно новое подключение. Запись отклоняется через read-only Docker mount, rclone и exporter; инструмент возвращает ошибку, исходный файл сохраняется. Запись в разрешённый временный /tmp контейнера может оставаться доступной.

</details>

## 6. От чего защищает exporter и где предел его квот?

<details>
<summary>Ответ</summary>

Запрещены traversal, .git, символические/жёсткие ссылки и неподдерживаемые специальные файлы. Содержимое ограничено 256 MiB, entries — 4096, загрузка файла — 64 MiB. Это проверяемые ограничения agent-write, а не квота доверенного локального пользователя; полного POSIX и полностью атомарного конфликта с редактором нет.

</details>

## 7. Под каким пользователем работают инструменты и насколько изолирован Docker?

<details>
<summary>Ответ</summary>

Legacy default — UID/GID 1000:1000. В strict root lease назначает Alice 20001:20001, Bob 20002:20002; клиент не выбирает UID. Capabilities сброшены, корень read-only, network none, CPU/RAM/PID/tmpfs limits сохраняются. Разные UID обеспечивают kernel DAC на 0700/0600, но контейнеры используют общее ядро Ubuntu. VM имеет отдельное ядро от Fedora; root broker, manager/watchdog и Docker daemon — trusted control plane.

</details>

## 8. Почему у инструмента нет сети, а модель всё равно отвечает?

<details>
<summary>Ответ</summary>

Внешний запрос делает llm-proxy с отдельным egress и API key, а не контейнер инструмента. Command-container имеет network none и не получает ключ, Docker socket или SSH credentials. Сеть между сервисами и интернет-доступ контейнера — разные настройки.

Установленный strict stack 18081 сейчас replay-only и не получает provider key; legacy live 18080 — отдельный project. 37 strict checks не являются оценкой live-модели.

</details>

## 9. Зачем одновременно SSH-helper, mount_guard и watchdog?

<details>
<summary>Ответ</summary>

SSH-helper — runtime.remote_mount, запущенный клиентом через SSH на Ubuntu. Отдельный host mount_guard владеет rclone/FUSE и очищает их при EOF управляющего pipe, включая смерть helper. Compose watchdog имеет Docker socket и независимо удаляет просроченные command-containers; очистка FUSE и контейнеров требует разных прав.

В strict SSH запускает broker_client через ForceCommand. Long Unix connection принадлежит подключению, root broker запускает systemd guard под назначенным UID; guard сообщает проверенный heartbeat, broker владеет root lease и mountpoint cleanup. Worker не пишет root metadata.

</details>

## 10. Кто обновляет lease и отправляется ли он по HTTP?

<details>
<summary>Ответ</summary>

Mount guard примерно раз в секунду проверяет exporter через HTTP .agent-health по SSH-туннелю, затем записывает локальный JSON lease со сроком ещё на 10 секунд. Manager и watchdog читают этот файл. Сам lease не является периодическим HTTP-запросом к manager.

Это описание legacy. В strict root broker продлевает authoritative lease после heartbeat worker, который проверил FUSE и exporter. `.agent-health` — HTTP probe exporter, не HTTPlease-запрос к gateway; heartbeat идёт по worker control pipe.

</details>

## 11. Что продолжает работать после потери соединения?

<details>
<summary>Ответ</summary>

При обрыве только SSE сервер может продолжать задачу; клиент дочитывает сохранённые события по cursor. При потере SSH/папки начинается отзыв lease и остановка операций. Уже отправленный запрос провайдеру может потратить токены и завершиться позднее, но отменённый run не должен запускать по ответу новые инструменты.

MAIN `event_batch()` теперь проверяет подтверждённо умерший helper до HTTP и прекращает retry. Это отдельно проверено unit-тестами (четыре добавлены на историческом этапе 330; текущая structured-planning suite 620). Frozen CLI матрицы этого исправления не имел и мог ждать до 900 s. Серверный final/closed не доказывает неизвестный OS exit старого SSH-процесса.

</details>

## 12. Отмена откатывает запись файла? Можно ли просто повторить потерянный запрос?

<details>
<summary>Ответ</summary>

Нет: уже записанные изменения остаются. При обрыве ответ может потеряться после успешного побочного эффекта, поэтому автоматический повтор опасен. Request/operation IDs предотвращают повтор принятой операции только в пределах сохранённого состояния; после restart/eviction вечной гарантии дедупликации нет.

</details>

## 13. Как обеспечивается единственный финальный результат?

<details>
<summary>Ответ</summary>

finish() под общей блокировкой проверяет run.finished; отмена владеет финализацией после сигнала stop и подтверждения sandbox cleanup. Если допустимый policy финал уже произошёл, второй не публикуется. Outcome success означает нормальный конец агентного цикла после policy gate, а правильность артефакта устанавливает чекер.

</details>

## 14. Что именно SQLite сохраняет, а что остаётся только в памяти?

<details>
<summary>Ответ</summary>

БД хранит owner, session_id, workspace/mode, timestamps/status и пары пользовательский запрос — финальный ответ с run_id/seq. SYSTEM, промежуточные tool calls/outputs, план и служебные policy-turns отдельно не архивируются. Рабочий контекст модели, активные runs, SSE-буфер и управляющие монтированием процессы живут отдельно.

</details>

## 15. Кто такой пользователь default и может ли клиент указать чужой owner?

<details>
<summary>Ответ</summary>

CLIENT_TOKEN соответствует стабильному principal default; CLIENT_IDENTITIES_JSON задаёт дополнительные имена и разные токены. Gateway выводит owner из проверенного токена и добавляет его во внутренний запрос; внешняя схема не принимает owner. Список и конкретный диалог фильтруются по владельцу; чужой и неизвестный диалог возвращают одинаковый 403.

</details>

## 16. Что будет при общем токене или ротации токена?

<details>
<summary>Ответ</summary>

Клиенты с общим токеном считаются одним владельцем и видят общий архив. Для ротации токена с сохранением доступа оставить прежнее имя identity; повторная выдача этого имени передаст доступ к его истории. HTTP identity не создаёт отдельный Unix-аккаунт и не защищает от доверенного SSH/Docker администратора.

</details>

## 17. Что дают SQLite WAL, транзакции и RLock? Это бэкапы?

<details>
<summary>Ответ</summary>

WAL — журнал SQLite, транзакция объединяет связанные изменения, например вставку сообщения и обновление статуса. RLock сериализует доступ потоков одного harness к соединению SQLite. Это согласованность хранения, а не независимая резервная копия; несколько горизонтальных harness с общей этой БД не поддерживаются.

</details>

## 18. Как сохранить историю перед удалением volume?

<details>
<summary>Ответ</summary>

Для работающей БД использовать SQLite backup API, затем вынести согласованную копию за пределы удаляемого volume; пример в history.md. Обычный cp одного .sqlite3 может потерять данные, ещё находящиеся в WAL. restart и down без -v сохраняют историю; down -v и текущий make down удаляют volume.

</details>

## 19. Что история умеет после перезапуска сервера?

<details>
<summary>Ответ</summary>

Старый владелец может читать сохранённые диалоги через history_list/history_get, даже когда прежнего session_id нет среди активных. Бывшие running помечаются interrupted. Команды, mount, рабочий контекст и активная сессия автоматически не восстанавливаются; старый статус open тоже не обещает живую сессию.

</details>

## 20. Можно ли использовать seq из архива как cursor SSE?

<details>
<summary>Ответ</summary>

Нет, это разные последовательности. В SQLite seq нумерует архивные сообщения user/assistant; SSE seq нумерует runtime events, включая model/tool progress/result. Архив не восстанавливает потерянный буфер событий и не является command replay journal.

</details>

## 21. Что произойдёт при ошибке записи истории?

<details>
<summary>Ответ</summary>

Запрос пользователя сохраняется до запуска worker; если begin() не сохранился, новая работа не должна тихо начаться. Если запись финала не удалась, harness выдаёт result с outcome error и history_persisted=false. Это не откатывает уже выполненные инструменты и не доказывает, что запись во внешнюю папку не произошла.

</details>

## 22. Какие приватные данные есть в архиве и сколько он хранится?

<details>
<summary>Ответ</summary>

User text и final assistant text сохраняются как есть; если человек вставил секрет, он тоже попадёт в БД. Автоматической редакции, шифрования на уровне приложения, удаления и срока хранения пока нет. Volume и backup требуют защиты как сама переписка; архив не нужно публиковать как benchmark evidence.

</details>

## 23. Откуда взялись 39 задач и какая из них наша новая БАФ?

<details>
<summary>Ответ</summary>

24 задачи B1–B8 соответствуют каталогу курса; мы реализовали fixtures/checkers и добавили восемь своих B1.4–B8.4. B9 — три задачи переписывания фактов по явным ограничениям стиля; C1–C3 составные из курса, C4 — наша составная. Итого 24 + 8 + 3 + 4 = 39; инфраструктурные тесты в это число не входят.

БАФ — способность решать определённый тип задачи, а ReadFile/WriteFile/RunCommand — инструменты. Б6 остаётся базисной генерацией кода, хотя для её выполнения нужны чтение, запись и запуск команд. Число использованных инструментов само по себе не делает задачу составной.

</details>

## 24. Чем независимый чекер отличается от тестов, которые запустил агент?

<details>
<summary>Ответ</summary>

Чекер использует исходные ожидания вне агентной сессии и проверяет артефакты/наблюдения после работы. Для кода он переносит ограниченный исходник в свежие Docker-контейнеры со скрытыми входами, а эталон и решение pass остаются снаружи. Изменить публичный test-файл или написать pass=true недостаточно; host не импортирует код кандидата.

</details>

## 25. Какие выводы дают live, synthetic replay и recorded replay?

<details>
<summary>Ответ</summary>

Live измеряет реальную пару харнес + модель. Synthetic replay выполняет заранее заданный сценарий и проверяет инфраструктуру; recorded replay воспроизводит захваченные реальные ответы при проверенном контексте. Повтор записи не является новым измерением качества и не расходует новые модельные токены; эти provenance нельзя смешивать в одной live-матрице.

</details>

## 26. Сколько пар и запусков требует ЧП3 и какие модели допустимы?

<details>
<summary>Ответ</summary>

A-11 требует минимум три пары, а не три модели: 39 задач × 3 повтора × 3 policy = 351 scored attempts. У нас одна разрешённая модель `deepseek-ai/DeepSeek-V4.1-Flash-1017` и baseline, plan-execute, verify-final. Дата и основание допуска зафиксированы; пилоты отдельно.

Выполнены 351/351, по 117 на каждую пару, `cp3_coverage_complete=true`. После uniform-аудита: 106/117 baseline, 114/117 plan, 102/117 verify. Исторический стоп 288/351 при 100M преодолён только после явного разрешения 200M; 63 отсутствовавших слота выполнены без ретрая старых FAIL. Полнота не означает 100% успеха или автоматический зачёт устной защиты.

</details>

## 27. Какие настройки должны быть одинаковыми и что доказывает manifest?

<details>
<summary>Ответ</summary>

Замораживаются fixtures/checkers/runtime snapshot, Docker images/resources, transport, параллелизм и общие лимиты; различия модели/алгоритма харнеса объявляются заранее. Manifest и fingerprints связывают raw observations с декларацией и обнаруживают несовместимые данные. Они не удостоверяют удалённый процесс: отдельно нужны фактические preflight/source/image checks; новое имя без отличия модели/harнесс-конфигурации не создаёт пару.

</details>

## 28. Можно ли исключить timeout или повторить неудачу ради лучшего результата?

<details>
<summary>Ответ</summary>

Неудачи остаются в scored attempts; повтор ради лучшего ответа не заменяет исходный FAIL. Три collector-interruption записи восстановлены по реальным событиям как FAIL, без новых create/send. Для двух B3.3 новые bookkeeping labels 1/2 явно не выдаются за историческую привязку.

Разрешено исправить дефект оценки единообразно, сохранив raw и audit: все 9 B5.4 проверены, только baseline#2 FAIL→PASS; 342 другие записи не затронуты, LLM/Docker calls 0. Это отдельная версия scores, не повтор попытки.

Итоговые reported scored tokens 6290231 с 26 uncertain-usage runs; консервативная charge 110245813/200M не равна биллингу. Исторический guard при 100M остановил сбор на 288 из-за резерва; пользователь разрешил 200M, старую charge и unknown usage не обнуляли.

</details>

## 29. Что означают разброс, p95 и два вида времени в матрице?

<details>
<summary>Ответ</summary>

Разброс — population σ/range долей успеха полных повторов; на трёх повторах это описание, не статистическая значимость. После аудита PASS по повторам: baseline 36/35/35 из 39, plan 38/38/38, verify 34/35/33. Generation_ms — до grading, duration_ms включает grading/cleanup. Timing N=117/117/114: три восстановленных клиентских времени verify неизвестны и не выдуманы.

Duration median/p95,s: baseline 72.179/236.841; plan 110.150/246.167; verify 150.362/414.032. Для трёх наблюдений nearest-rank p95 равен максимуму; для общих timings используется реальное N. Все пары теперь имеют один знаменатель 117, но provider/time-order/concurrency/budget confounds остаются. Три внешних collector FAIL не превращаются в PASS; гипотетический диапазон чувствительности не заменяет записанный 102/117 verify.

</details>

## 30. Как проверяется свойство базиса и почему это не доказательство?

<details>
<summary>Ответ</summary>

Для C1–C4 сравниваем успех участвующих B-групп с успехом составной задачи по заданному разложению. Все B и C успешны — совместимо с гипотезой на этом наборе; все B успешны, C падает — наблюдаемый контрпример, причину ищем в трейсе. Нельзя перемножать вероятности без независимости или причинно приписывать один FAIL конкретной БАФ.

C1–C4 в сумме: baseline 9/12, plan 12/12, verify 11/12. У plan C2/C4 — `compatible_on_tested_tasks`, все нужные B и C прошли. У остальных сочетаний `basis_not_perfect`: входящие B неидеальны, даже если C проходит. Контрпример «все B прошли, C упала» здесь не наблюдался. Это не доказательство универсального базиса.

</details>

## 31. Какую пару мы выбрали и чем это подтверждено?

<details>
<summary>Ответ</summary>

Выбрана **custom-plan-execute + `deepseek-ai/DeepSeek-V4.1-Flash-1017`** по полной 351-attempt кампании: 114/117 после аудита против 106/117 baseline и 102/117 verify, все C1–C4 plan прошли. [ADR 0012](adr/0012-final-harness-selection.md) объясняет выбор и альтернативы.

Цена относительно baseline: reported 1.760M против 1.364M токенов, duration median 110.150 s против 72.179 s. Unknown usage и ранние API failures ограничивают сравнение стоимости; последовательный запуск, concurrency и time-order не дают доказать причинное превосходство policy.

[Deployment](evidence/cp3/final-campaign/selected-policy-deployment.json) выполнен после измерений: HARNESS_POLICY=plan-execute, пересоздан только harness, source/images/model/лимиты совпадают с frozen manifest, дополнительных generation requests 0. Исторический возврат к baseline во время стопа не был выбором победителя.

</details>

## 32. Какие ограничения нужно назвать и что означает готовность к защите?

<details>
<summary>Ответ</summary>

Legacy shared-SSH профиль остаётся доверенной разработкой без разделения Unix identities. Новый strict профиль добавляет разные UID/GID, kernel DAC, broker-owned leases и quotas на одном доверенном Linux-хосте; он не создаёт отдельный kernel/VM каждому tenant. Нет full POSIX, полного устранения гонок с редактором или auto-resume команд. Docker socket у manager/watchdog, root broker и администратор остаются trusted.

Историческая quality 351/frozen 2d, обе версии оценки, ADR 0012 и live deployment plan-execute сохранены. Multiuser ffd80e3 имеет 37 SSH/FUSE+16 Docker checks; исторические 493 offline HumanEval source `8b0a4bb` — отдельный снимок. Candidate archive — текущие bytes/hashes, не historical grader attestation. Отдельный HumanEval+ пилот завершил 40/40 попыток на 20 задачах: one-shot 17/20 (85%), plan-execute 18/20 (90%); это не полный 164 или leaderboard rank. [Отчёт](humaneval-report.md) и [архив](evidence/humaneval-plus/pilot/README.md) сохраняют его отдельный scope. Личная готовность требует рассказа 10–15 минут и фактического GUI-показа; новые CI/push/reboot/rootbroker SIGKILL этими evidence не подтверждены.

</details>

## 33. Почему наши три policy являются разными харнесами, а не переименованием?

<details>
<summary>Ответ</summary>

RunPolicy меняет разрешённые переходы выполнения. Baseline завершает run при ответе без tools; plan-execute требует первый непустой план без инструментов и только затем execution; verify-final задерживает первый финальный ответ до успешного tool result в новой verification-фазе и следующего финала. Это исполняемые ограничения state machine в одном открытом коде; одна просьба «думай тщательнее» или другое имя такой разницы не создаёт.

</details>

## 34. Не получает ли plan-execute или verify-final больший бюджет?

<details>
<summary>Ответ</summary>

У всех policy максимум 16 model calls суммарно, configured run deadline 600 s и до 30 s на инструмент. Начатый model RPC и cleanup могут завершиться позднее: 600 s — не строгий предел всего wall-clock. Plan/verification расходуют общий бюджет и оставляют меньше execution-ходов; дополнительных 16 вызовов на фазу нет.

Общий campaign cap отдельно: исторически 100M, с явного разрешения 2026-12-02T05:46:40Z — 200M. Финальная conservative charge 110245813 ниже 200M, reported scored tokens 6290231 с 26 uncertain usage. Остановка на прежних 100M не доказывала фактический spend 100M. События сохраняют policy/phase и model_calls/tool_calls; SQLite — только real user/final assistant.

</details>

## 35. Что именно гарантирует verify-final и чем это отличается от grader?

<details>
<summary>Ответ</summary>

После первого кандидата финала нужен хотя бы один фактически выполненный инструмент без ошибки в verification-фазе, затем новый финал; прежние успешные инструменты не засчитываются. Сам агент выбирает проверку, поэтому успешный ReadFile или слабая команда ещё не доказывают правильность результата. Независимый grader применяет собственные ожидания вне контекста агента; verify-final его не заменяет. Повторный финал без успешного verification-tool или исчерпание общих лимитов дают ошибку.

</details>

## 36. Зачем одновременно Unix UID и HTTP owner в strict профиле?

<details>
<summary>Ответ</summary>

SO_PEERCRED сообщает broker настоящий peer UID, который root profile связывает с owner/UID/GID/портами. Gateway отдельно получает HTTP owner из bearer token. Manager требует совпадения owner/mode/expiry с root lease; HTTP token другого владельца не превращает Alice mount в Bob workspace. UID/path/owner из публичного запроса не принимаются. Разные SSH keys/accounts и HTTP identities настраивает администратор, регистрации аккаунтов из prompt нет.

</details>

## 37. Кто владеет strict mount и почему worker не пишет lease?

<details>
<summary>Ответ</summary>

Root broker выбирает opaque ID, создаёт owner mountpoint, хранит lifecycle в root-private SQLite и запускает guard через systemd. Trusted launcher очищает environment/supplementary groups и сбрасывает UID/GID до guard. Worker проверяет FUSE/exporter и шлёт heartbeat; только root broker пишет authoritative lease. EOF helper socket сначала отзывает lease, затем stop/unmount/empty-rmdir; обычная setup ошибка с доказанной очисткой не должна навсегда занимать capacity. Нельзя выдавать проверку helper loss за фактически выполненный root-broker/guard SIGKILL test.

</details>

## 38. Чем отличаются три SQLite БД и какие лимиты сохраняются после restart?

<details>
<summary>Ответ</summary>

History хранит owner-scoped user/final assistant. Strict tenant-limits ledger хранит session/run/model admissions, daily token reservations и lifetime counters. Host broker registry хранит mount owner/UID/GID/mode/port/status, без токенов. Это отдельные БД и задачи. Unknown usage сохраняет резерв; restart не обнуляет counts и не возобновляет команды. Broker default 1000 archived mount rows на owner считает и closed/failed до создания нового пути; tenant lifetime defaults 1000 sessions/runs. Эти caps логические, не физическая квота SQLite/WAL и не автоматическое удаление истории.

</details>

## 39. Per-user systemd slice ограничивает все команды tenant?

<details>
<summary>Ответ</summary>

Она ограничивает mount workers и их aggregate CPU/RAM/Tasks; в проверенном profile CPUQuota 100%,MemoryMax 256MiB,TasksMax 64. SSH user slice и control services имеют свои limits. Docker commands — отдельные cgroups с UID из lease и собственными CPU/RAM/PIDs, плюс per-owner active runs/global run cap. Нельзя приписывать worker slice ресурсы всех Docker-команд. Host inspection подтвердил actual UID/groups/cgroup placement и configured bounds, не OOM/throttling stress test. Exporter 256MiB/4096 — client-side ограничения, не доверенная host disk quota против произвольного WebDAV endpoint.

</details>

## 40. Что доказали 37 SSH checks, 16 Docker и 493 offline, а что остаётся отдельно?

<details>
<summary>Ответ</summary>

37 проверок установленного replay stack подтвердили restricted SSH 2222/FUSE, UID 20001/20002, собственные папки, запрет чужих ресурсов/forwards, RO/quota и cleanup после SSH loss. 16 real Docker checks проверили UID/DAC/cancel/reaper; 493 offline относятся к historical 8b0a4bb HumanEval source, 435 — к multiuser snapshot; текущие 620 offline/22 Docker относятся к opt-in structured planning и не измеряют live quality. Это не новые live quality scores, CI или личная демонстрация. Reboot и root-broker/guard SIGKILL не проверялись этим host прогоном.

351 quality attempts на 2d13990 по-прежнему дают corrected 106/114/102 и выбор plan-execute. Отдельный HumanEval+ пилот one-shot против реального local Harness с borrowed Ubuntu manager завершён: 40/40 попыток на одинаковых 20 выбранных задачах, one-shot 17/20 (85%), plan-execute 18/20 (90%). Это не полный 164 ranking, а разница в одну задачу при разных workflow/бюджетах не доказывает причинного превосходства. [Отчёт](humaneval-report.md), [аудит](evidence/humaneval-plus/audit-pilot-final.json), [архив](evidence/humaneval-plus/pilot/README.md).

Known usage — 210648 токенов; 390000 удержаны за 3 unknown calls; charge 600648/1000000 — консервативный admission/budget учёт, не фактический provider consumption.

</details>

## Проверка готовности

- [ ] Объясняю путь запроса, файла и события без подсказки, различаю guard/watchdog.
- [ ] Объясняю SQLite archive, HTTP owner, WAL/backup и пределы restart recovery.
- [ ] Объясняю три policy на одной модели, общий бюджет и неизменную среду по manifests.
- [x] Опубликованы все 351 scored attempt, original/corrected матрицы и failures без подмены replay.
- [ ] Разбираю реальный успех и неудачу; отделяю наблюдение от догадки о причине.
- [ ] Объясняю ограничения трёх повторов и проверки свойства базиса.
- [ ] Выбор пары подтверждён новой кампанией и ADR, а не заготовленным ответом.
- [ ] Проверки текущей ревизии и ручная репетиция выполнены; есть запасной показ
      без провайдера, обозначенный как локальная/историческая демонстрация.

Если нужного результата ещё нет, правильный ответ — назвать недостающее
доказательство и следующий шаг. Не заполняй пробел предположением о PASS.
