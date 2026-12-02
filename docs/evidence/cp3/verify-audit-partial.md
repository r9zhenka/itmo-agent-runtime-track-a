# Verify-final: частичный аудит 54 из 117 попыток

**42 PASS / 12 FAIL из 54 наблюдений**; это незавершённая третья policy.
В совокупности собрано 288/351: baseline 105/117, plan-execute 114/117,
verify-final 42/54. Оставшиеся **63 слота не запускались**. Controller штатно
остановился с exit2 на budget guard: reported usage с прежним расходом
**4743409**, conservative charge **96415844** из разрешённых 100000000;
остаток **3584156** меньше резерва 4000000 на следующий запуск.
Эти значения относятся к моменту остановки. Это не полная матрица ЧП3;
новых обращений к модели или независимому grader в этом аудите нет.

## Привязки и сохранность доказательств

Читаются MAIN `results/cp3/campaign-20261201-resumed/verify-final.jsonl`,
`verify-final.events.jsonl` и `manifests/verify-final.json`. Campaign ID:
`cp3-20261201-frozen`; policy verify-final, доступная модель
`deepseek-ai/DeepSeek-V4.1-Flash-1017`, provider live.

- Raw SHA256: `f40c33a0cb4c124744dc86b19e44b87f719ba90a664eb21291d8d9385cad2db7`.
- Sidecar SHA256: `21d86716db480dcad28620425ee9e6f1f7d56c9628beca92534e5ec7013d9095`.
- Manifest file SHA256: `33f9485df3555972649453368e9a905ea307fe3a46cfa07406df423f43890a3e`.
- Manifest fingerprint: `6fd0cff52fe4f10f48b59fd52fe9b8a48100dcb2140b47f06b097b4ef884fa3b`.
- Frozen commit: `2d13990fa9928a7e084d1b8b15c8f4934db7d12a`;
  source fingerprint `e7d5074d63e1afe68e8607b8dff8d7dec7233639522756c202ed5fd11f7e51f1`.

Проверены все 54 уникальные `(task, repeat)`, соответствующие 54 sidecars,
непрерывные seq/session/run/trace, model provenance, event cursor и замороженные
source/fixture/checker/environment/manifest bindings. Recorded manifest/archive
errors отсутствуют. Все 96 source-файлов frozen worktree совпадают с manifest
по SHA256 и имеют нулевые write bits. Это проверка снимка, не удалённая
криптографическая аттестация VM.

В исходных sidecars: **42 success, 7 error, 3 cancelled и 2 без terminal**.
Последние два являются явно записанными runtime failures, а не успешными
наблюдениями с недостающими доказательствами. Их server extras хранятся отдельно.
Из 52 попыток с наблюдаемой моделью все отмечены verify-final; 49 получили
хотя бы один response в фазе verify. Все 42 PASS прошли verify-фазу.
Тексты model responses и аргументы инструментов не архивированы.

## Все 12 неудач: исходная классификация

| Task#repeat | Raw error_kind | Что подтверждают данные | Calls / responses | Known tokens |
|---|---|---|---:|---:|
| B2.2#1 | timeout | RunCommand превысил свой deadline; не API timeout | 5 / 5 | 13084 |
| B3.2#3 | transport | Реальный server cancelled после потери collector | 15 / 14 | 68282 |
| B3.3#1 | transport | Реальный server cancelled; новый bookkeeping repeat label | 14 / 13 | 47690 |
| B3.3#2 | transport | Реальный server cancelled; новый bookkeeping repeat label | 10 / 9 | 21139 |
| B4.1#3 | timeout | Watch900; server extra отдельно показывает model/transport | unknown / 7 | 16986 |
| B4.2#1 | model | Provider connection failed, category transport | 8 / 7 | 17185 |
| B4.2#2 | timeout | Watch900; server extra отдельно показывает model/transport | unknown / 8 | 19157 |
| B4.2#3 | model | Provider connection failed до первого response | 1 / 0 | 0 |
| B4.3#1 | model | Provider connection failed до первого response | 1 / 0 | 0 |
| B6.2#2 | model | Provider request timed out, category timeout | 9 / 8 | 28561 |
| B6.2#3 | model | Provider request timed out, category timeout | 9 / 8 | 41077 |
| B6.3#3 | model | Provider request timed out, category timeout | 8 / 7 | 20109 |

Raw kinds суммарно: model=6 (3 transport + 3 timeout), timeout=3
(1 tool + 2 watch), transport=3 (восстановленные cancellations).
Server extras не переклассифицируют исходные строки. Содержательных checker
FAIL при terminal success в этих 54 строках нет; это не утверждение о
безошибочности всех артефактов или о качестве модели на оставшихся задачах.

## Командный timeout B2.2#1

Session `4cf0ee34af8d496da069991828acda33`, run
`6cacbb6902ce4a2396659a311f02e3dc`. Все пять model responses получены в execute,
до verify дело не дошло. Пятый RunCommand: seq23 start, seq24/25 progress,
seq26 timeout, duration_ms=30349.398, exit_code=null, stdout/stderr пусты.
Seq27 terminal error, server duration_ms=121518.692; runner generation_ms=122659.011,
duration_ms=123364.852. Answer отсутствует, исходные fixtures не изменены.
`usage_partial=true` здесь ставит общая политика runner по kind timeout:
это само по себе не доказательство отсутствующего API response.
Подробности: [command timeout](verify-command-timeout-draft.md).

## Три collector cancellations

Точные sid/run, полные SSE, server timestamps и механизм отдельного derived
восстановления: [collector-interruption](collector-interruption/README.md).
Server finals имеют outcome cancelled, а не success. Эти failures отражают
потерю collector, не доказывают неспособность модели решить задачу.

B3.2#3 привязан к единственному оставшемуся слоту. Историческая привязка двух
B3.3 sid к repeats1/2 недоступна: новые bookkeeping labels назначены по
`(server_created_at, session_id)` и помечены `repeat_label_recovered=true`;
workspace этих двух raw rows=null, сохранены оба возможных candidate paths.
Нельзя выдавать это за восстановленные исторические paired measurements.
Оба FAIL сохраняются, ни одной повторной генерации для замены результата не было.

У всех трёх отсутствует последний response: известно 137111 tokens, полный
расход неизвестен. Generation_ms и duration_ms не восстановлены; отдельные
server durations сохранены в recovery metadata. Gate был выполнен успешными
инструментами и не сбрасывал verified; конкретного бесконечного бага policy
не найдено. [Policy audit](collector-interruption/verify-policy-audit.md)
отделяет 91383 известных verify tokens от недоступного usage и от предположений
о причинах поведения модели.

## API failures и два watch gaps B4

B4.2#1 сохранил сам server terminal model/transport, seq61,
server duration_ms=152955.710, runner duration_ms=254501.042.
B4.2#3 и B4.3#1 имеют model=null, ноль наблюдаемых responses/known tokens;
нулевой reported usage не означает бесплатный неуспешный API request.

У B4.1#3 sidecar заканчивается tool_result36, а terminal37 доступен на сервере;
у B4.2#2 — tool_result57, terminal58 на сервере. Server extras показывают
model/transport и длительности 184637.075/138525.246ms, calls8/9 соответственно.
Collector сохранил исходные timeout с generation_ms=902261.832/901659.566;
максимальный raw duration всей policy **902329.996ms** у B4.1#3 остаётся в данных.
Его нельзя заменить более коротким server duration при подсчёте latency.

Замороженный watch повторяет retryable transport failures до 900 секунд;
event_batch не проверял завершение SSH helper перед очередным HTTP чтением.
Это согласуется с задержкой после недоступности forward. Точный OS exit/helper
причина не архивированы. SQL closed не равен доказанному process exit.
Отдельный MAIN client fix и его новые offline checks не входили в этот frozen
benchmark и не меняют его показатели. [Watch gap audit и server extras](collector-interruption/collector-hang-draft.md).

Cleanup errors записаны ровно у B4.1#3, B4.2#1 и B4.2#2:
`Unmount failed; inspect server mountpoints before retrying`. Read-only snapshot
23:24:59UTC показал отсутствие mounts/running containers у этих трёх workspaces;
это проверка состояния в тот момент, не стирание исходной cleanup error.

## Три B6 API timeouts: реализация сохранилась, финал остался ошибкой

| Task#repeat | Session / run | Terminal seq / server ms | Последний tool | Уже записанный independent grader |
|---|---|---|---|---|
| B6.2#2 | `8f237df81289404d8b8a12e43894cd08` / `a2a780f3938e48b4bc8bbe82f981dd16` | 50 / 349341.458 | seq49 RunCommand exit0 | Docker 7/7 |
| B6.2#3 | `2e2027e848214b8ca303803756b7a060` / `c5e766af91594fc0971476ea5e27cce2` | 54 / 408251.113 | seq53 RunCommand exit0 | Docker 7/7 |
| B6.3#3 | `c48c3ef8a6c743399efdb5d5dad57b07` / `6f8c09eab7e3467a91fe64c3a9cc230e` | 37 / 311355.566 | seq36 RunCommand exit0 | Docker 7/7 |

B6.2#2 получил восемь execute responses и не перешёл в verify.
B6.2#3 получил семь execute и один verify response; seq49 ReadFile и seq53
RunCommand в verify успешны. B6.3#3 получил шесть execute и один verify response;
seq36 успешно показал compile/public unittest (два tests OK), после чего
следующий API request не дал ответа. Для всех трёх terminal сообщает
`Provider request timed out`, category timeout, usage_complete=false.
Точная причина на стороне сети/провайдера неизвестна.

Стабильные solution.py прочитаны как данные; task.md/test_public.py побайтно
совпадают с исходными fixtures. Artifact sizes / SHA256:

- B6.2#2: 2166 bytes, `06c239133e84e051541c7008238efccbf0637fd82c31df6e5c2bbe83dba66c7c`.
- B6.2#3: 2341 bytes, `623fe08160b57fc1d69016739f2d0334b074bc5293ba2173e7f62441abed713e`.
- B6.3#3: 1841 bytes, `9cdaa53e90caf1184101f2ed1936f0883c4bb9c8c9014af8be0fd818bfcb7344`.

Исходный runner уже выполнил независимый Docker grader после остановки агента:
каждый timeout-кандидат прошёл все свои 7 hidden input groups. Всего девять
собранных B6.1–B6.3 attempts имеют Docker grading **69/69** checks passed.
Это ограниченные сохранённые проверки, не доказательство корректности на любом
входе. В этом аудите grader и код кандидатов не исполнялись. Correct artifact
не отменяет обязательного успешного финала: все три строки остаются FAIL.

## Неполные метрики и границы вывода

Known usage verify-final — **1278991 tokens**, из них **293270** у failures;
у всех 12 FAIL usage_partial=true, у остальных false. Known usage — нижняя
граница биллинга. Отсутствуют model_calls/tool_calls в двух watch-gap rows;
generation_ms/duration_ms — в трёх восстановленных cancellations;
workspace — в двух B3.3; model — у двух ранних API failures. Неизвестные значения
не заполнялись нулями. Server extras не подставлялись в исходные rows.

| Собранная группа | PASS / observed |
|---|---:|
| B1.1–B1.3 | 9 / 9 |
| B2.1–B2.3 | 8 / 9 |
| B3.1–B3.3 | 6 / 9 |
| B4.1–B4.3 | 4 / 9 |
| B5.1–B5.3 | 9 / 9 |
| B6.1–B6.3 | 6 / 9 |

У каждой из этих 18 задач собраны три повтора. При этом **все .4 cases,
B7–B9 и составные C1–C4 для verify-final ещё отсутствуют**. Поэтому полноценное
сравнение 39 задач × три policy и basis analysis для третьей policy сейчас
inconclusive_missing_data. Отсутствующие слоты не равны FAIL, но и не считаются PASS.
Полная uniform переоценка девяти B5.4 не запускалась: verify-final B5.4 ещё нет.
По этим частичным данным не объявляются победитель или готовность всего ЧП3.
