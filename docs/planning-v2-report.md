# Structured planning v2: условия и результаты A/B

> Это отчёт о завершённом пилоте72BAF+40HE. Его расширение уже содержит полный
> **HumanEval+328/328** и частичный **БАФ176/234**. Актуальные итоги:
> [сводка](cp3-report.md), [подробное сравнение](evidence/planning-recovery/comparison-report.md).

Статус: **оба эксперимента завершены и независимо аудированы**: BAF 72/72,
HumanEval+ 40/40. BAF checker — 36/36 у обеих policy; HumanEval+ plus — 18/20
у обеих. BAF strict 35/36 против 36/36 различается из-за единственного model
timeout после корректного артефакта. Новая policy показывает план и контролирует
workflow, но улучшение качества кода в этих данных не обнаружено. V2 остаётся
opt-in; прежний выбранный `plan-execute` не переключался.

## Что проверяем

Сравниваются `plan-execute` и opt-in `plan-execute-v2` на одной точной модели.
Первая policy делает отдельный текстовый planning turn без tools. Вторая требует
получить успешную инспекцию workspace в предыдущем model turn, затем ведёт
структурированный список через локальный `write_plan`, full replacement с CAS.
Перед финалом v2 требует закрытые шаги, хотя бы один completed и успешную
workspace operation после первого плана. Авторские статусы не доказывают
корректность; её проверяет отдельный checker.

Это сравнение двух реализаций workflow. V2 меняет не только текст planning
инструкции, но и доступные discovery tools, control gates и отображаемое состояние.
По нему нельзя отдельно оценить причинный эффект одного checklist.
[Описание механизма](structured-planning.md), [ADR 0014](adr/0014-structured-planning.md).

| Эксперимент | Frozen cohort | Planned denominator | Admission allocation |
| --- | --- | ---: | ---: |
| BAF | 12 целенаправленно выбранных задач × 3 повтора × 2 policy | 36 на policy, 72 всего | 3 000 000 tokens |
| HumanEval+ | Прежний SHA-ranked seed-42 поднабор 20 задач × 1 повтор × 2 policy | 20 на policy, 40 всего | 2 000 000 tokens |

Общее выделение — 5 000 000, внутри разрешённых пользователем ≤ 5M на эксперимент.
[Запись разрешения и allocations](evidence/planning-v2/budget-authorization.json)
отделена от измерений. Неиспользованный резерв одного эксперимента автоматически
не переносится в другой.

BAF IDs: `B4.2`, `B6.1`, `B6.2`, `B6.3`, `B7.2`, `B7.3`, `B8.2`, `B9.2`,
`C1`, `C2`, `C3`, `C4`. Это purposeful sample задач на изменение/генерацию кода,
рассуждение и композицию. Он не случаен и не представляет все 39 БАФ. Повторы
используют фиксированные fixtures, а не новые случайные задачи.
HumanEval+ использует официальный v0.1.10, а не полный прогон 164 задач;
seed фиксирует выбор/порядок, но не случайность провайдера.

## Frozen source, модель и среда

Исходники зафиксированы commit `fe8b4689a7fd971c894c5f42349c20f8250a499b`.
Оба manifest содержат 102 source hashes и общий source fingerprint:
`785fd6f8b2f7d7570a22920bc035f406de6a89fcd4adf1067615d37c21d3bcc8`.
После первого admission эти исходники не изменяются. Документы и независимый
аудитор находятся вне этого inventory.

Frozen manifest fingerprints:

- BAF: `3d03b1270990dd23582f9df5c898fbeb29983b96fc00d4d00088dd981c641c75`.
- HumanEval+: `b9e9eb0d8d7fff9bb61a0f407d59f4f657f6027d49f74dd2bb596a8842f87175`.

Модель — `deepseek-ai/DeepSeek-V4.1-Flash-1017`, `temperature=0`,
`max_tokens=4096` на RPC. Используется [проверенный существующий model proxy](evidence/planning-v2/model-probe.json)
на Ubuntu, image `sha256:c4f56026ed7fe2226c18a7bf54b2fb72e7691f30bb1f259226140b2cbeb159d7`.
SSH bridge создаёт временный экземпляр ModelProxy с параметрами эксперимента;
обычный daemon остаётся с `max_tokens=2048` и temperature unset. Provider key
остаётся на VM. Для эксперимента сервисы VM не развёртывались заново.

**Обе policy исполняют инструменты в локальном Fedora Docker.** Это одинаковый
путь для двух новых cohort, а не прежний Fedora → SSH/WebDAV/FUSE → Ubuntu mount
из исторического HumanEval-пилота. На Ubuntu идёт только model RPC через bridge.
Поэтому новые timings нельзя напрямую сопоставлять со старым remote-mount workflow.

Sandbox OCI manifest digest:
`sha256:d7af2264d1cc9164ac85410de249b93347b1d76aee412d28080ce9f8c7469f2f`.
Его config digest `sha256:234fd811e5708f76df3745cdb861690f26c1df7d7ddb250abbc0be65ac6dcc54`
— другое поле image metadata; оно не подменяет OCI manifest identity.
Обе policy используют UID/GID 1000:1000, network none, read-only root, cap-drop ALL,
1 CPU, 256 MiB RAM и 64 PIDs. Прочие limits/mounts зафиксированы в manifest.

Лимиты общие: максимум 16 model calls на run, configured run deadline 600 s,
не более 30 s на sandbox operation, configured parallelism 1. Планирование и
обновления checklist расходуют тот же call budget. Текущий RPC и cleanup имеют
свои таймауты; configured deadline не гарантирует точный полный wall-clock.

Базовые задачи упорядочены SHA256 от `planning-ab-v1:{seed}:{benchmark}:{baseID}`.
Внутри них повторы идут по номеру. Первая policy чередуется по expanded
`task@repeat` index, то есть `(base_index * repeats + repeat - 1) % 2`.
Операторский supervisor выполняет короткие batches по два новых solutions,
сначала BAF, затем HumanEval+. Контроллер между batches может перезапускаться,
но ранее начатый слот заново не генерируется. Время и нагрузка провайдера всё
равно остаются confounds; T=0 не означает строгую воспроизводимость.

## Оценка и сохранение артефактов

До checker записываются durable generation result и SHA-bound `workspace-v1`
JSON snapshot. Файлы в нём base64-encoded; контроллер не импортирует и не
исполняет сгенерированный код на хосте. Snapshot ограничен 256 файлами,
512 KiB decoded bytes и 1 MiB JSON. Опасные пути, links и специальные файлы
отклоняются. Raw request/response transcripts и events сохраняются отдельно.

Для BAF применяются исходные frozen checkers. Часть проверок читает данные;
code tasks проходят независимый Docker FunctionEvaluator. Проверка сгенерированного
кода не превращается в запуск кандидата Python-процессом controller на хосте.
Для HumanEval+ используются официальные EvalPlus 0.3.1 base **и** plus tests в
отдельном networkless non-root checker. Grader image:
`sha256:a44cd1cb9670553ae79d70ffcb4e8f98043646a5cd4a99165c48bc74cd0944b4`.
Его профиль: 1 CPU, 1 GiB RAM, 64 PIDs, tmpfs 256 MiB, wall timeout 120 s.
Официальный oracle и candidate делят checker container: это не tamper-proof
oracle. Во время генерации агент не получает canonical solutions/hidden inputs
или grader feedback для исправления кандидата.

Отчёт различает checker PASS и strict PASS. Strict дополнительно требует
`generation_success=true`, `cleanup_ok=true` и успешного terminal outcome.
Корректный артефакт не заменяет успешный run. Model/runtime/checker failures,
missing artifacts и never-started слоты остаются в полном planned denominator.
При budget stop неполный cohort не выдаётся за завершённый.

## Учёт бюджета и остановки

Перед RPC сохраняется journal intent и резерв 130 000 tokens. Serialized request
ограничен 100 000 bytes; output — 4096 tokens. Это консервативное admission
предположение о tokenizer/framing overhead, а не provider invoice.

`known_tokens` суммирует сообщённый usage, включая частичный. `held_tokens`
суммирует `max(reserve, reported)` для unsettled/incomplete calls. Charge равна:

```text
sum(reported usage для complete calls)
+ sum(max(reserve, reported usage) для unknown/incomplete calls)
```

**Known + held может считать частично известный usage дважды.** Например,
partial reported 7 и held 130 000 дают charge 130 000, а не 130 007.
Unknown usage не обнуляется после ошибки или restart; следующий RPC в той же
неопределённой попытке запрещён. Остановка при недостатке headroom происходит
до отправки нового RPC. Внешние ошибки автоматически не повторяются.

Returned timeout может иметь `request_finished`, но incomplete usage: резерв
сохраняется, новые RPC в этой попытке запрещены; отдельные заранее запланированные
попытки допустимы при достаточном headroom. Это отличается от orphan/unsettled
вызова без settlement.

Если остаётся unfinished attempt/unsettled call, новые paid admissions блокируются
до отдельного административного разбора. Неизвестные ответы не восстанавливаются
новой генерацией; source drift, cleanup/preflight failures также останавливают
следующую работу.

## Подтверждённые предварительные проверки

- [620 offline tests, 88.787 s](evidence/planning-v2/offline.json), 102 source hashes.
- [22/22 real Docker acceptance](evidence/planning-v2/docker.json), fixed synthetic responses, live model calls 0.
- [11/11 native Tk checks на завершённом live-потоке](evidence/planning-v2/ui-live-event-render.json): snapshot, terminal revision и stale-event protection; не пользовательское демо.
- [10/10 guard и grading preflight](evidence/planning-v2/guard-and-grader-final-preflight.json): SIGKILL, delayed create, isolation of generations/experiments и обе policy с реальным Docker grader; synthetic, не измерение качества LLM.

Предыдущие неуспешные preflight snapshots сохранены в
[evidence guide](evidence/planning-v2/README.md), а не заменены новыми PASS.

## Завершённый BAF: 72/72

[Архив](evidence/planning-v2/baf/report.md), [raw summary](evidence/planning-v2/baf/summary.json),
[независимый final audit](evidence/planning-v2/audit-baf-final.json),
[описательная статистика](evidence/planning-v2/analysis-baf-final.json),
[ошибки и разбор повторов](evidence/planning-v2/baf-readonly-observation.md).

| Policy | Strict PASS | Checker PASS | Reported tokens | Held | Admission charge | Calls | Median / p95, s (N) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| plan-execute | 35/36 | 36/36 | 575,116 | 130,000 | 705,116 | 229 | 64.222 / 124.254 (N=36) |
| plan-execute-v2 | 36/36 | 36/36 | 1,640,732 | 0 | 1,640,732 | 369 | 97.291 / 224.707 (N=36) |

Медианное время v2 выше примерно в 1.51 раза, model calls — 369 против 229.
Отношение **известных** reported tokens — 2.85, но один ответ v1 отсутствует:
полная token cost v1 неизвестна. Charge включает 130000 held и не является invoice.
Время — сохранённая duration попытки со всеми outcomes; это не model-only latency
и не суммарное время кампании. P95 рассчитан nearest-rank.

### Матрица задач и повторов

| Task | Strict v1 /3 | Strict v2 /3 | Checker v1; v2 /3 |
| --- | ---: | ---: | --- |
| B7.3 | 3/3 | 3/3 | 3/3; 3/3 |
| B6.2 | 3/3 | 3/3 | 3/3; 3/3 |
| B8.2 | 3/3 | 3/3 | 3/3; 3/3 |
| B4.2 | 3/3 | 3/3 | 3/3; 3/3 |
| B6.3 | 3/3 | 3/3 | 3/3; 3/3 |
| B9.2 | 3/3 | 3/3 | 3/3; 3/3 |
| B6.1 | 3/3 | 3/3 | 3/3; 3/3 |
| C4 | 3/3 | 3/3 | 3/3; 3/3 |
| C1 | 3/3 | 3/3 | 3/3; 3/3 |
| C2 | 3/3 | 3/3 | 3/3; 3/3 |
| B7.2 | 3/3 | 3/3 | 3/3; 3/3 |
| C3 | 2/3 | 3/3 | 3/3; 3/3 |

| Repeat | Strict v1; v2 /12 | Known tokens v1; v2 | Held v1; v2 | Median s v1; v2 (N=12 each) |
| --- | --- | --- | --- | --- |
| 1 | 12/12; 12/12 | 198,219; 567,918 | 0; 0 | 71.599; 99.262 |
| 2 | 11/12; 12/12 | 177,525; 547,025 | 130,000; 0 | 61.620; 116.121 |
| 3 | 12/12; 12/12 | 199,372; 525,789 | 0; 0 | 60.197; 94.080 |

Повторы используют те же fixtures. Это не 36 независимо выбранных задач:
качество здесь описательное, статистическая значимость и population CI не заявлены.
Насыщение checker score 100% у обеих policy ограничивает различающую способность
этой targeted выборки. Данные не доказывают универсальную полноту базиса:
все варианты участвующих B-групп не проверены.

### Ошибки и строгая оценка

В парном strict сравнении 35 ничьих и 1 победа v2, 0 побед v1. Единственная разница —
[`C3@2` v1](evidence/planning-v2/baf/runs/a7ea9835fada4de6be87bf608856049b/events.json):
после 8 admissions model RPC завершился timeout, generation — error/model.
Восьмой response отсутствует; точная причина (сеть/провайдер) не установлена.
Сохранённый кандидат прошёл 17/17 независимых checks. Strict FAIL остаётся FAIL,
новой генерации не было. Это operational confound, а не evidence лучшего кода v2.
У неизвестного RPC сохранён reserve 130000, usage не угадан и не обнулён.
В журнале есть settlement usage.complete=false; outstanding tickets 0.
Когорта полностью завершена, хотя полная стоимость одного RPC неизвестна.

В 38 tool_result были восстановимые ошибки: 33 отклонения начального write_plan
из-за completed шагов (все v2), 4 nonzero команды v2 и 1 nonzero команда v1.
Они вошли в budget/time, не удалены из raw. Начальный запрет completed
даже для уже выполненной инспекции заставлял модель исправлять список;
это конкретный кандидат для следующей отдельной проверки. Во время этой
кампании правило и подсказки не менялись.

### Реальный сценарий C4@1

[`Events`](evidence/planning-v2/baf/runs/04ab2b0eb9754268a9056289234e467a/events.json)
и [`сохранённый план`](evidence/planning-v2/baf/runs/04ab2b0eb9754268a9056289234e467a/plan.json):
v2 сначала читает каталог и входные документы; два initial-status validation
error не изменяют revision 0. Успешный write_plan сохраняет revision 1, затем
RunCommand/WriteFile создают и проверяют public-notice.txt. Обновление закрывает
четыре шага в revision 2. Terminal state success сохраняет revision 2, а не
придумывает новую правку. 11 model calls, 14 tool calls, 94.972 s; checker PASS.
План и его статусы — наблюдаемое состояние workflow, результат подтверждает checker.

```mermaid
sequenceDiagram
    participant O as Experiment Controller
    participant M as LLM via SSH proxy
    participant H as Local Harness
    participant P as PlanStore SQLite
    participant S as Local Docker sandbox
    participant C as Independent checker
    O->>H: Start generation
    H->>M: Public request and available tools
    M->>H: ListFiles / ReadFile
    H->>S: Safe inspection
    S-->>H: Inspection results
    H-->>M: Observations
    M->>H: write_plan revision 0
    H->>P: CAS 0 to 1
    M->>H: RunCommand / WriteFile / checks
    H->>S: Execute isolated operations
    S-->>H: Tool results
    H-->>M: Observations
    M->>H: write_plan revision 1; steps completed
    H->>P: CAS 1 to 2
    M->>H: Final answer
    H->>P: Atomic terminal state and history
    P-->>H: Terminal snapshot
    H-->>O: Final result and terminal plan snapshot
    O->>H: Release generation session
    H->>S: Stop operations and release workspace
    S-->>H: Cleanup confirmed
    H-->>O: Session released
    Note over O,C: Generation closed before grading
    O->>O: Save candidate snapshot and durable result
    O->>C: Saved candidate and archived events
    C-->>O: Independent checker result (PASS)
```

Controller получает terminal snapshot и завершает cleanup до сохранения кандидата
и grading. Результат checker возвращается только Controller, без feedback Harness
или модели. Локальные вызовы manager/SQLite не являются HTTP между машинами.
Benchmark не использует GUI или remote mount.
Метаданные плана можно показать в UI, но эта конкретная попытка выполнена CLI.

### Архив и очистка

[Export receipt](evidence/planning-v2/export-baf.json) фиксирует 1559 файлов,
12599938 байт и SHA каждого, совпадение с исходной кампанией под shared writer lock.
Источник raw не изменялся. Pattern scan Bearer/private-key/API-key assignments
дал 0 совпадений; это ограниченный scan, не формальная security аттестация.
[Cleanup receipt](evidence/planning-v2/cleanup-baf-final.json) подтверждает 0 контейнеров
этой кампании, 0 guard-процессов, 36 успешно закрытых guard contexts, 72 удалённые
рабочие папки. HumanEval в момент проверки работал отдельно и не затрагивался.

## HumanEval+: 40/40 завершён

[Матрица и raw summary](evidence/planning-v2/humaneval/report.md),
[независимый final audit](evidence/planning-v2/audit-humaneval-final.json),
[парная статистика обоих экспериментов](evidence/planning-v2/analysis-final.json),
[подробные наблюдения](evidence/planning-v2/humaneval-readonly-observation.md).

|Policy|Base PASS /20|Plus / strict PASS /20|Reported / charged tokens|Calls|Median / p95, s (N)|
|---|---:|---:|---:|---:|---|
|plan-execute|19/20|18/20|195,247|100|39.543 / 69.779 (N=20)|
|plan-execute-v2|19/20|18/20|414,971|132|44.616 / 90.218 (N=20)|

Одинаковые парные результаты: 18 задач PASS у обеих, 2 FAIL у обеих,
односторонних побед нет. Base 19/20, plus 18/20 — основной результат учитывает
все 20 planned задач, включая незавершённую генерацию. Held и unknown calls — 0.
V2 сообщила в 2.13 раза больше tokens, сделала 132 вместо 100 calls; медиана
выше в 1.13 раза. Это measured workload, не стоимость provider invoice.
Повтор один: устойчивость к случайности/нагрузке провайдера здесь не измерена.

|Task|Base v1; v2|Plus / strict v1; v2|
|---|---|---|
|HumanEval/14|PASS; PASS|PASS; PASS|
|HumanEval/127|PASS; PASS|PASS; PASS|
|HumanEval/1|PASS; PASS|PASS; PASS|
|HumanEval/143|PASS; PASS|PASS; PASS|
|HumanEval/132|PASS; PASS|FAIL; FAIL|
|HumanEval/55|PASS; PASS|PASS; PASS|
|HumanEval/15|PASS; PASS|PASS; PASS|
|HumanEval/129|PASS; PASS|PASS; PASS|
|HumanEval/145|FAIL; FAIL|FAIL; FAIL|
|HumanEval/21|PASS; PASS|PASS; PASS|
|HumanEval/149|PASS; PASS|PASS; PASS|
|HumanEval/75|PASS; PASS|PASS; PASS|
|HumanEval/53|PASS; PASS|PASS; PASS|
|HumanEval/111|PASS; PASS|PASS; PASS|
|HumanEval/30|PASS; PASS|PASS; PASS|
|HumanEval/3|PASS; PASS|PASS; PASS|
|HumanEval/85|PASS; PASS|PASS; PASS|
|HumanEval/67|PASS; PASS|PASS; PASS|
|HumanEval/0|PASS; PASS|PASS; PASS|
|HumanEval/26|PASS; PASS|PASS; PASS|

### Две общие причины неуспеха

- **HumanEval/132:** generation/cleanup успешны, base PASS, plus FAIL у обеих.
  [Статический разбор](evidence/planning-v2/humaneval-132-static-analysis.md)
  показывает расхождение с reference semantics: для `[][][]` оба решения
  статически возвращают True, reference — False; этот вход есть в plus_input[3].
  Public prompt говорит «subsequence», что допускает буквальную интерпретацию
  кандидатов. Это неоднозначность интерпретации benchmark. Официальные FAIL
  сохраняются; per-input verdict не архивирован и этот пример повторно не исполнялся.
- **HumanEval/145:** обе policy получили `finish_reason=length` при лимите
  4096 output tokens. V1 — на первом planning RPC, без tools; v2 — на втором
  RPC после двух инспекций, до реализации. Это model/output-limit failure,
  не ошибка grader. Сохранён исходный stub, который не прошёл base/plus.
  Полный usage известен: 4433 tokens у v1 и 7116 у v2 за эти attempts.
  Ни лимиты, ни исходы не менялись; повторной генерации не было.

В HE также были 3 восстановимые nonzero команды (1 у v1, 2 у v2), без
write_plan validation errors. Они включены во время и usage. Нельзя объяснять
весь прирост расхода только ошибками initial plan: в HE их не было, а overhead остался.

[Export receipt](evidence/planning-v2/export-humaneval.json): 682 файла,
3827259 байт, все совпали с source campaign. [Cleanup](evidence/planning-v2/cleanup-humaneval-final.json):
0 owned containers/guard processes, 20 закрытых guard contexts, 40 временных папок удалены.
Аудит подтверждает source 102, полный cohort и aligned summary.

## Итог, бюджет и выбор policy

|Эксперимент|Reported tokens|Held|Admission charge|Cap|
|---|---:|---:|---:|---:|
|BAF|2,215,848|130,000|2,345,848|3,000,000|
|HumanEval+|610,218|0|610,218|2,000,000|
|Всего, operational accounting|2,826,066|130,000|2,956,066|5,000,000|

Оба original caps соблюдены; перераспределения не было. Неизвестна только
стоимость одного BAF RPC. Charge — консервативный учёт с резервом, не счёт
провайдера. Нет outstanding tickets или unfinished attempts. Качество разных
benchmark в общий процент не объединяется.

**V2 остаётся опцией, а не новым выбранным default.** Измеренная польза —
наблюдаемый план, archive/UI и control gates. Улучшения checker quality нет:
оба решают все targeted BAF и 18/20 HE. Единственный strict выигрыш BAF вызван
timeout v1 после корректного кода; его нельзя приписать лучшему алгоритму v2.
За новое состояние workflow приходится платить дополнительными calls, tokens
и временем. Прежний выбор [ADR 0012](adr/0012-final-harness-selection.md)
сохраняется; новый механизм и его ограничения — [ADR 0014](adr/0014-structured-planning.md).

Следующие самостоятельные гипотезы: разрешить already-completed inspection
в первом плане при сохранении будущих шагов; уменьшить число/размер сообщений
write_plan; согласовать reasoning/output limit модели. Это будущие отдельные
измерения, не изменения поверх frozen cohort и не обещание улучшения.
HE subset 20 не равен full164 и не даёт leaderboard rank или сравнения
с опубликованными мировыми моделями. Публичный benchmark не проверяет training contamination.

После измерений [104 server-core tests прошли на Python 3.12.10](evidence/planning-v2/python312-core-retry.json),
без errors/skips; source 102 и два embedded sandbox worker hashes совпали.
Это поднабор offline suite, а не 104 новых уникальных теста. Первый failed
preflight обвязки (0 тестов) сохранён [отдельно](evidence/planning-v2/python312-core.json):
Path.exists() на недоступном /root/.ssh в Python 3.12; исправлялся только
[portable test helper](evidence/planning-v2/check_python312_portable.py), не измеряемый код.
[Postflight model metadata](evidence/planning-v2/model-postflight.json) совпали
с preflight: VM service/container/image/base configuration не менялись,
completion calls этой проверки — 0. V2 на Ubuntu этим экспериментом не развёртывалась.

Исторические [351-run](cp3-report.md) и [HumanEval 17/20 vs 18/20](humaneval-report.md)
остаются на прежних исходниках/маршрутах; их raw и score не менялись.

Практические команды: [просмотр, аудит и новый платный запуск](planning-v2-reproduce.md).

## Как читать данные без новых model calls

Рабочие каталоги: `results/planning-ab/baf-v1-v2-seed42` и
`results/planning-ab/humaneval-v1-v2-seed42`. Публичные пути и SHA-index описаны в [evidence README](evidence/planning-v2/README.md).
Независимый read-only auditor можно запускать во время append; он фиксирует
полный префикс и отмечает незавершённый хвост/отставание summary. Пример из корня
source checkout:

```bash
python3 -B docs/evidence/planning-v2/audit_experiment.py \
  --campaign results/planning-ab/baf-v1-v2-seed42 --source-root . \
  --output /tmp/planning-baf-prefix-audit.json
```

`--require-complete` добавляется только для финального полного cohort. Output
должен быть новым. Source root обязан соответствовать `fe8b468`, а не более
поздним изменениям. Аудитор не берёт writer lock и не меняет данные.
`python3 -B -m scripts.planning_experiment summarize --campaign PATH` не вызывает
LLM, но получает writer lock и обновляет derived summaries. Во время активного
batch он конфликтует с writer; запускать его можно только между batches по
согласованию с supervisor. Он не заменяет независимый audit.
