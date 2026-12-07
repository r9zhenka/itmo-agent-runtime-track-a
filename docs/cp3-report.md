# ЧП3: итоговый эксперимент и выбор пары

## Актуальная сводка всех экспериментов

Реализованы четыре policy: `baseline`, `plan-execute`, `verify-final` и
`plan-execute-v2`. Они измерялись в разных кампаниях, поэтому v2 нельзя просто
добавить четвёртой колонкой в историческую матрицу351.

| Эксперимент | Покрытие | Результат | Статус |
|---|---|---|---|
| Основной БАФ: 39 задач ×3 ×3 policy | 351/351 | baseline106/117; plan-execute114/117; verify-final102/117 | Завершён |
| Полный HumanEval+: 164 задачи ×2 policy | 328/328 | v1 strict154/164; v2 strict146/164; Plus155/164 и151/164 | Завершён |
| Расширенный БАФ: 39 задач ×3 ×v1/v2 | 176/234 | По88 закрытых из117 на policy; ещё29+29 не начаты | Частичный, остановлен при HTTP503 |

### HumanEval+ и вторая вариация плана

`plan-execute` (v1) сначала формирует текстовый план без инструментов.
`plan-execute-v2` начинает с инспекции папки, затем сохраняет структурированный
план со статусами и revisions в SQLite; gate контролирует переход к исполнению
и финалу. Это управление процессом, а правильность оценивает независимый grader.

| Policy | HE Base | HE Plus сохранённого кода | Строгий успех | Known tokens |
|---|---:|---:|---:|---:|
| plan-execute | 161/164 | 155/164 | 154/164 | 1,658,429 |
| plan-execute-v2 | 159/164 | 151/164 | 146/164 | 3,257,490 |

Строгий успех требует успешного завершения generation/cleanup и Plus PASS.
Сохранённый верный код при operational FAIL остаётся strict FAIL. В этом
эксперименте v2 не дала прироста качества и использовала больше известных токенов;
основной выбор plan-execute сохраняется. Это не причинный или универсальный рейтинг.

HumanEval+ v0.1.10 / EvalPlus0.3.1; точная модель та же DeepSeek,
T=0, max_tokens4096, до16 model calls/run, parallel1. Пилот и два native timing
периода рассматриваются раздельно. Это агентный workflow с несколькими вызовами,
а не сравнимый напрямую с мировым one-shot leaderboard результат.

### БАФ v1/v2: что успели измерить

| Policy | Закрыто / запланировано | Strict PASS из закрытых | Checker PASS из закрытых | Не начато |
|---|---:|---:|---:|---:|
| plan-execute | 88/117 | 84/88 | 86/88 | 29 |
| plan-execute-v2 | 88/117 | 86/88 | 86/88 | 29 |

Это промежуточная наблюдаемая выборка, не полная итоговая точность на117 попытках.
В полной planned-матрице подтверждено84/117 и86/117 PASS, unresolved29 на policy.
Четыре последних run завершились HTTP503; соответствующие FAIL и неизвестный usage
сохранены. До их запуска было172/234 попытки; сейчас176/234. Повторов ради улучшения
оценки не было. Улучшение качества v2 на полном БАФ не установлено.

Данные доступны без API:
[полный сравнительный отчёт](evidence/planning-recovery/comparison-report.md),
[матрицы и метрики JSON](evidence/planning-recovery/comparison-metrics.json),
[архив HumanEval+](evidence/planning-recovery/final-raw/humaneval/export.json),
[partial БАФ snapshot](evidence/planning-recovery/final-raw/recovery-stop4/export.json),
[воспроизведение](evidence/planning-recovery/comparison-reproduce.md),
[разбор реального v1/v2 trace](evidence/planning-recovery/trace-walkthrough.md).
Оригинальные grades, raw и историческая матрица ниже не менялись.

## Основной эксперимент ЧП3: три пары, 351 попытка

**Завершено 351/351 live attempts**: 39 задач × 3 повтора × 3 policy на
`deepseek-ai/DeepSeek-V4.1-Flash-1017`. Выбрана **plan-execute + эта точная модель**:
после равномерного аудита **114/117**, baseline 106/117, verify-final 102/117.
Решение принято в [ADR 0012](adr/0012-final-harness-selection.md). Это выбор по
наблюдаемому качеству в данной кампании; provider/API, time-order, concurrency
и budget confounds не позволяют объявить причинное превосходство алгоритма.

| Policy | Исходные PASS /117 | После аудита /117 | C1–C4 /12 | Reported tokens | Unknown usage runs |
|---|---:|---:|---:|---:|---:|
| baseline |105|106 (90.60%)|9|1363705|9|
| plan-execute |114|114 (97.44%)|12|1759716|2|
| verify-final |102|102 (87.18%)|11|3166810|15|

[Исходная matrix](evidence/cp3/final-campaign/original/matrix.md) содержит 321 PASS,
[corrected matrix](evidence/cp3/final-campaign/corrected/corrected-matrix.md) — 322.
[Uniform audit](evidence/cp3/final-campaign/corrected/audit.json) проверил все 9 B5.4;
только baseline B5.4#2 изменился FAIL→PASS. Остальные 342 записи, runtime failures
и исходные raw/events/manifests сохранены, повторной генерации/исполнения нет.
Независимые [original](evidence/cp3/final-campaign/independent-audit-original.json)
и [corrected](evidence/cp3/final-campaign/independent-audit-corrected.json) аудиты
подтверждают 351 unique attempts, полное покрытие и совпадение метрик.

[Полный архив](evidence/cp3/final-campaign/README.md),
[подробные метрики](evidence/cp3/final-campaign/final-metrics.md),
[разбор](evidence/cp3/final-campaign/full-review.md) и
[снимки candidate artifacts](evidence/cp3/final-campaign/candidate-artifacts.md)
дают пути к проверяемым данным. [Cleanup](evidence/cp3/final-campaign/resources.json):
117 финальных сессий closed, активных conversations/containers/helpers/guards/
rclone/FUSE нет. [Exit 1 контроллера](evidence/cp3/final-campaign/unit-exit.json)
означает полный сбор с сохранёнными FAIL, а не незавершённую кампанию.

[Deployment выбранной policy](evidence/cp3/final-campaign/selected-policy-deployment.json)
подтверждён `2026-12-02T07:13:06Z`: изменён только HARNESS_POLICY, пересоздан только
harness, source/images/model/лимиты совпадают с frozen manifest, generation calls 0.
Это отдельное операционное действие после измерений. MAIN проверен 336 offline
тестами; Ubuntu 291/15 steps — отдельная приёмка, не новая CI или устная репетиция.

## Вопрос эксперимента и три пары

Исследуем, как обязательное предварительное планирование и обязательный этап
перепроверки влияют на успех, расход токенов и время относительно обычного
агентного цикла при одинаковых внешних ограничениях.

Ключ курса открывает одну модель: `deepseek-ai/DeepSeek-V4.1-Flash-1017`.
[Наблюдение API моделей](evidence/cp3/provider-models.json) и
[проверка допустимости](model-eligibility.md) фиксируют источник и дату.
[A-11.1](https://github.com/deeppavlov/agentic-course-itmo/blob/main/projects/A-agent-runtime.md)
требует минимум три пары; число разных моделей отдельно не задано.
Используем одну фиксированную модель и три реализованных алгоритма харнеса.
Это сравнение стратегий на этой модели, а не сравнение моделей или frameworks.

| Пара | Policy | Реальное управление | Цена |
|---|---|---|---|
| `custom-baseline+deepseek-ai/DeepSeek-V4.1-Flash-1017` | baseline | Ответ без tool calls завершает run | Нет обязательных отдельных этапов |
| `custom-plan-execute+deepseek-ai/DeepSeek-V4.1-Flash-1017` | plan-execute | Первый ход без tools обязан дать непустой план, затем execution | План тратит общий budget и строится до чтения workspace |
| `custom-verify-final+deepseek-ai/DeepSeek-V4.1-Flash-1017` | verify-final | Первый финал предварительный; нужен успешный реальный tool result после открытия verification и следующий финал | Проверка расходует общий budget; успешный tool не гарантирует верность решения |

[RunPolicy](../runtime/harness_policy.py) задаёт исполняемые переходы состояния,
[harness](../runtime/harness.py) запрещает инструменты в plan и применяет gate
перед финалом. Переименование или увеличение лимита не создаёт дополнительной
пары. Все ветки присутствуют в общей кодовой базе и выбираются `HARNESS_POLICY`.

## Модель и допустимость

По [правилам курса 0-1](https://github.com/deeppavlov/agentic-course-itmo/blob/main/projects/README.md#0-1-модели)
DeepSeek 4.1/4.0 Flash разрешены явно; на этом основан допуск. Точная версия
провайдера — `deepseek-ai/DeepSeek-V4.1-Flash-1017`. Параметр `max_tokens=2048`,
остальные параметры генерации оставлены по умолчанию провайдера.

При проверке **2026-12-01** [Artificial Analysis](https://artificialanalysis.ai/models/deepseek-v4-1-flash-1017)
показывал **32 для Max**, Intelligence Index **v5.0.2**;
[обзор релизов](https://artificialanalysis.ai/models/releases) — диапазон **19–32**
по трём effort levels. Это справочная оценка конкретного варианта AA: соответствие
нашего endpoint режиму Max не установлено. Нельзя приписывать ему балл 32 как
измеренное качество нашей конфигурации. Историческое наблюдение ЧП2 33/v5.0.1
остаётся отдельным и не заменяет новую проверку. Provider model ID также не
является независимым доказательством используемых им весов.

## Замороженные источники и версии оценки

Campaign ID `cp3-20261201-frozen`, commit
`2d13990fa9928a7e084d1b8b15c8f4934db7d12a`. Source worktree
`../.cp3-frozen-2d13990` защищён от записи. [Public config](evidence/cp3/final-campaign/original/config.json)
и [manifests](evidence/cp3/final-campaign/README.md) созданы до scored прогонов.
Source allowlist не содержит `.env`, пользовательские workspaces или текст отчёта.
Различие policy объявлено заранее, остальная конфигурация зафиксирована.

| Поле baseline manifest | SHA256 fingerprint |
|---|---|
| Source snapshot | `e7d5074d63e1afe68e8607b8dff8d7dec7233639522756c202ed5fd11f7e51f1` |
| Fixtures | `6ff667a5613c765649261586d2272db9c577a35e2aea74709bf32bc74067de3d` |
| Checkers | `d08614292572f22bd4f1fa1c8827d6fc761e40f3dc252f3decf4cbe25347ca5f` |
| Environment | `885d870420654a7008f5bbe212ec33533635558e576ed82f3434982d0fd3f937` |
| Baseline manifest | `483c5d1dddbf3b6a4c0050348f97aa425ac34d48a4eecc51cfa7822a0b9084cb` |

Финальный [original archive](evidence/cp3/final-campaign/original/archive-sha256.json)
сохраняет raw/events/manifests/config/budget/pilots/recovery/authorization как байты.
Переносы между output-каталогами сохраняют исходные префиксы; новые строки — только
ранее не запускавшиеся слоты. Budget adapter изменил разрешённую границу контроллера,
не измеряемый runtime/harness/CLI. Fingerprints проверяют согласованность данных,
но не являются удалённой аттестацией исполнения или доказательством весов модели.

Поздние GUI-изменения и MAIN `RemoteClient.event_batch()` guard не вошли в frozen
benchmark. Поэтому ни UX нового интерфейса, ни эффект guard нельзя приписать
этой live-матрице. Серверный final/closed не восстанавливает отсутствующий OS exit
старого SSH-helper. [Отдельные client tests](evidence/cp3/current-validation/client-fix-validation.json)
проверяют условие подтверждённо умершего процесса, не меняя исторические FAIL.

## Общая среда и бюджет

| Параметр | Зафиксированное значение |
|---|---|
| Harness | `custom-python`, версия `cp3-policy-v1`, `runtime/harness.py` |
| Максимум model calls | **16 суммарно на run**, включая plan и verification |
| Генерация | `max_tokens=2048` на обращение; effort/defaults провайдера не установлены как AA Max |
| Контекст | Ограничение сериализованной истории 180000 символов |
| Tool calls в одном model turn | Не более 8, исполняются последовательно |
| Run deadline | Настроенный дедлайн 600 секунд; не строгий предел полного wall-clock времени |
| Tool deadline | До 30 секунд и не больше оставшегося run time |
| Provider timeout | 90 секунд |
| Параллелизм | Максимум 3 независимых сессии внутри одной policy; actual scheduling ограничен budget headroom |
| Порядок policies | baseline → plan-execute → verify-final |
| Транспорт | Fedora exporter → SSH → Ubuntu rclone/FUSE → `/work` |
| Command sandbox | 1 CPU, RAM 256 MiB, 64 PIDs, tmpfs 64 MiB |
| Workspace exporter | До 256 MiB содержимого и 4096 entries |
| Изоляция инструмента | UID/GID 1000:1000, read-only root, network none |
| История | SQLite archive включён для всех пар; команды не воспроизводятся из БД |

Каждый новый вызов инструмента выполняется в свежем контейнере; общая рабочая
папка сохраняется между вызовами одной сессии. Hidden code grading выполняется
отдельными Docker-контейнерами на Fedora, после release агентной сессии.
Ключ модели остаётся у llm-proxy; command-container не получает его или Docker socket.

Ubuntu server: **24.04**, kernel `6.8.0-139-generic`, два CPU, память 4009872 KiB,
Python хоста 3.12.3, Python контейнера 3.12.10. Grading host: Linux/Fedora,
kernel `7.3.3-100.fc43.x86_64`, Python 3.14.10. Immutable image IDs из manifest:

| Роль образа | ID |
|---|---|
| Service | `sha256:c4f56026ed7fe2226c18a7bf54b2fb72e7691f30bb1f259226140b2cbeb159d7` |
| Sandbox на Ubuntu | `sha256:cd061345ed43ae813c8b5e71061608724c3937a1281de67c344e7d9a6683354e` |
| Grader на Fedora | `sha256:e56f775ec30576784b8ceb54bfb91844edb1b5205196c7e4ad43ce3249405dc2` |

Run deadline проверяется между операциями и после обращения к модели. Уже
начатый model RPC и очистка имеют отдельные таймауты и могут завершиться после
дедлайна; полное wall-clock время не ограничено строго 600 секундами.

Перед стопом 100M scheduling guard снижал actual concurrency verify из-за
оставшегося headroom; после разрешения 200M запас восстановился. Поэтому
настроенный максимум 3 не означает постоянные три одновременные попытки.

Равенство верхней границы не означает равный фактический расход: plan и verify
используют те же 16 обращений и оставляют меньше ходов execution. Этот компромисс
является частью эксперимента. Фазы видны в `model.phase`/`harness_policy`, итоговые
`model_calls`/`tool_calls` сохраняются в result и raw observations.

С `2026-12-02T05:46:40Z` верхняя разрешённая граница кампании — **200 млн токенов**,
не целевой расход. Предыдущая граница 100 млн и остановка на ней сохранены в аудите.
Контроллер учитывает сообщённые токены и консервативную резервную charge при
неизвестном usage, включая headroom на in-flight runs. Usage без отчёта провайдера
не становится нулём; это ограничение наблюдаемой стоимости, а не точный счёт биллинга.

## Финальные метрики и цена решения

Все 351 scored attempts сообщают 6290231 токен; usage uncertain у 26 попыток.
С учётом ранних CP3 manual/pilots/aborted series известно 6631228 токенов.
Это нижняя граница reported usage, а не точный счёт провайдера.
[Независимый бюджетный аудит](evidence/cp3/final-campaign/independent-audit-original.json)
подтверждает conservative charge **110245813/200000000**, headroom 89754187.
Резервы при неизвестных/in-flight ответах не сняты; charge не равна расходу.

| Policy | PASS по повторам /39 | Population σ/range,п.п. | Generation median/p95,s | Duration median/p95,s | Timing N |
|---|---|---|---|---|---:|
| baseline |36,35,35|1.209 /2.564|70.923 /230.733|72.179 /236.841|117|
| plan-execute |38,38,38|0 /0|107.109 /245.393|110.150 /246.167|117|
| verify-final |34,35,33|2.094 /5.128|149.417 /409.816|150.362 /414.032|114|

Таблица использует corrected scores. Generation заканчивается до независимого
grading; duration включает grading/cleanup. Для трёх восстановленных verify
попыток клиентское время не было сохранено, N=114, его не подменяли серверным.
Три повтора не дают статистической значимости; nearest-rank p95 при N=3 — максимум.
B1–B9/C1–C4, все repeat rates и модельные/tool counters опубликованы в
[матрице](evidence/cp3/final-campaign/corrected/corrected-matrix.md) и
[metrics](evidence/cp3/final-campaign/final-metrics.md).

Plan дал 8 дополнительных наблюдаемых успехов относительно corrected baseline,
12 относительно verify; все его повторы 38/39, все C1–C4 прошли. Цена относительно
baseline — больше reported tokens (1.760M против 1.364M) и выше median duration
(110.150 s против 72.179 s). Ранние API failures уменьшают reported cost baseline,
поэтому это не точное сравнение стоимости одинаково завершённой работы.

## Набор задач и метод оценивания

39 задач: 24 B1–B8 по каталогу курса, восемь своих B1.4–B8.4, три B9 и четыре
составных C1–C4. На каждой паре три свежие попытки каждой задачи: **117 на пару,
351 scored attempt всего**. Рабочая папка подготавливается заново для попытки.

Чекеры сравнивают файлы и факты событий с исходными ожиданиями. Для B6 и code
composites исходник кандидата запускается в ограниченном Docker-grader на скрытых
входах; ожидаемые ответы остаются вне контейнера и контекста агента. Изменение
публичных тестов и самодельное `pass=true` не заменяют независимый результат.
Все обязательные hidden inputs должны пройти; cleanup failure не даёт success.

Scored результаты — только `provider=live`. Synthetic replay и recorded replay
подтверждают инфраструктуру/воспроизводимость, а не новую оценку модели. Дубликат
`(pair, task, repeat)` отклоняется. Неудачи, provider errors, timeout, пропуски и
неизвестный usage не удаляются и не заменяются более удачным ответом.
При прерывании controller оставляет lock; сначала сверяются in-flight эффекты
и платные попытки, затем решается вопрос безопасного продолжения.

## Свойство базиса и C1–C4

| Composite | Разложение | Baseline /3 | Plan /3 | Verify /3 |
|---|---|---:|---:|---:|
| C1: bugfix | B2→B1→B7→B4→B5 |2|3|3|
| C2: расходы | B2→B8→B7→B3 |3|3|2|
| C3: код и тесты | B1→B6→B5→B4 |1|3|3|
| C4: уведомление | B2→B8→B7→B9→B3 |3|3|3|

Для plan C2/C4 все участвующие B-группы и C прошли: статус
`compatible_on_tested_tasks`. Для plan C1/C3, всех baseline и verify композиций
`basis_not_perfect`: хотя C может пройти, нужные B неидеальны. Контрпример
«все B прошли, C упала» не наблюдался. Это совместимость на фиксированном наборе,
не доказательство универсального базиса. Повторы разных задач не составляют
одну причинную цепочку, вероятности БАФ не перемножаются без независимости.
[Полный разбор](evidence/cp3/final-campaign/full-review.md) сохраняет причины отказов.

## Разбор успехов, ошибок и артефактов

- Plan успешно завершил все C1–C4 (12/12), включая независимую проверку кода
  в C1/C3. Агент не видит hidden expected outputs; публичный test log не заменяет grader.
- Baseline B4.4#3 записал правильный INI побайтно, но исчерпал 16 model calls
  до final. [Трейс](evidence/cp3/step-limit-trace-draft.md) отделяет semantic artifact
  correctness от end-to-end FAIL; верный файл сам по себе не исправляет run.
- Baseline C1#1 показал `Ran 2 tests/OK`, но тот же tool result имел exit 127.
  Это не false-negative только из-за stderr/формата. [Разбор](evidence/cp3/c1-trace-draft.md)
  сохраняет FAIL; точные аргументы команды не архивировались и не выдуманы.
- B5.4#2 baseline был отклонён узким парсером наблюдения. Все9 попыток
  проверены единообразно как данные; лишь эта одна меняет вердикт. Audit не
  затрагивает timeout/provider/collector failures, не выполняет новый код и не вызывает LLM.
- Три collector interruptions остаются внешним end-to-end confound, API/timeout/
  transport ошибки — не повод удалять строки. [Full review](evidence/cp3/final-campaign/full-review.md)
  и отдельные трейс-разборы связывают диагнозы с имеющимися событиями.

[Candidate snapshot](evidence/cp3/final-campaign/candidate-artifacts.md): 54 code attempts,
216 артефактов, 212 прочитаны, 4 отсутствуют. [JSONL](evidence/cp3/final-campaign/candidate-artifacts.jsonl)
содержит bounded bytes/hashes/read errors после закрытия ресурсов. Это текущие
данные, а не историческая аттестация файлов при grading: исходный grader не сохранял
source SHA. Кандидаты при архивировании не исполнялись и не импортировались.

## Выбор и deployment

Выбрана **custom-plan-execute + `deepseek-ai/DeepSeek-V4.1-Flash-1017`** — лучший
наблюдаемый результат 114/117 на данном наборе и 12/12 композиций. Принимаем
наблюдаемую дополнительную цену относительно baseline. Verify gate не гарантирует
содержательной проверки; успешный ReadFile/команда может быть недостаточной.
[ADR 0012](adr/0012-final-harness-selection.md) сохраняет альтернативы и ограничения;
[ADR 0008](adr/0008-evaluation.md) закрыт в части deferred selection.

Deployment на Ubuntu подтверждён [отдельным metadata-only probe](evidence/cp3/final-campaign/selected-policy-deployment.json):
policy plan-execute, source/images/точный model ID/параметры/лимиты совпадают
с frozen manifest; пересоздан только harness, generation requests 0. Секреты не
выгружались с VM. Это не дополнительный scored run и не новый GUI quality test.

## Проверки реализации и их границы

- [Ubuntu acceptance](evidence/cp3/ubuntu/summary.json): 291 offline tests,
  15/15 integration steps и cleanup PASS на [129-file snapshot](evidence/cp3/ubuntu/source-manifest.json).
  Проверены Docker/SSH/FUSE, watchdog/guard аварии, history restart и два owner,
  synthetic39/39 и recorded9/9. Это отдельный инфраструктурный снимок.
- [Подготовка Fedora](evidence/cp3-preparation/fedora-validation.json): 301 tests.
  Позже сохранены [326 UI/checker-stage](evidence/cp3/current-validation/fedora-validation.json),
  [330 client-fix-stage](evidence/cp3/current-validation/client-fix-validation.json).
- Историческая MAIN [offline suite на этапе завершения кампании](evidence/cp3/current-validation/authorized200-offline.json):
  **336/336 PASS, 73.695 s**, без failures/errors/skips. Включены 6 regressions
  authorization adapter. Эта suite не выполняла Docker integration или live generation.
- [Fake-client Tk smoke](evidence/cp3/ui/validation.json) проверил callbacks/потоки/
  history/reconnect отдельно от модели. Он не подтверждает actual user GUI demo.

Все эти scopes остаются отдельно; новый GitHub CI run или личная устная репетиция
не заявляются. Реализация включает owner-scoped SQLite archive, но не auto-resume
команд, full POSIX или ОС-мультитенантность общего SSH-аккаунта.

## Воспроизведение без новых модельных вызовов

Открыть [архив](evidence/cp3/final-campaign/README.md) с исходными JSONL/manifests
и [audit](evidence/cp3/final-campaign/corrected/audit.json). Analytic freeze/manifest
проверки не доказывают исполнение на VM; фактические source/image probes сохранены
отдельно. Для проверки только исправленной parser-оценки используются уже
сохранённые данные, без повторной генерации или импорта кандидатов.

```bash
python3 -B -m unittest discover -s tests -v
python3 -m scripts.cp3_experiment analyze --help
python3 -m scripts.regrade_cp3_observations --help
```

Точные пути frozen source и input hashes зафиксированы в archive/audit. Новые
измерения требуют отдельного output/campaign/config и соответствующего разрешения;
существующие FAIL/байты не заменяются. Metadata-only deployment и архивирование
не отправляли generation requests.

## Ограничения интерпретации и системы

- Три повтора на фиксированных fixtures измеряют наблюдаемый разброс этой пары
  на этих задачах, не обобщение на все проекты. При n=3 nearest-rank p95 равен
  максимуму; σ/range не означают статистическую значимость.
- Новые GUI-изменения пользовательского рабочего дерева не измерялись frozen
  benchmark-клиентом; их UX нельзя объявлять проверенным этой live-матрицей.
- Policies запускаются последовательно на общем провайдере. Нагрузка, задержки,
  cache effects и неизвестные provider defaults могут меняться; скорость нельзя
  целиком причинно приписать policy. Время и ошибки сохраняются.
- В эксперименте одна модель. Нельзя делать вывод о лучших моделях или переносе
  порядка policies на другой endpoint/effort/model family.
- Дополнительное verification-действие не гарантирует адекватность выбранного
  теста; независимый checker остаётся отдельным источником оценки.
- Равенство результатов B и C на конечном наборе не доказывает универсальное
  свойство базиса. Повторы разных задач не являются одной причинной цепочкой.
- Manifest подтверждает согласованность деклараций/raw, не удалённую аттестацию.
  Неизвестный usage ограничивает точность стоимости; failures не исключаются.
- SQLite хранит user/final assistant и статусы, а не полный рабочий контекст,
  промежуточные tools, plan/verify или журнал повторного исполнения команд.
  Архив переживает restart, но старые процессы/сессии автоматически не продолжаются.
- SSE reconnect использует ограниченное окно событий в памяти; SQLite archive
  не является источником восстановления SSE. WAL не backup; постоянный volume
  и согласованная внешняя копия имеют разные назначения.
- HTTP owner не является ОС-изоляцией общего SSH-аккаунта. Manager/watchdog с
  Docker socket доверенные. WebDAV не full POSIX; остаётся окно гонки с локальным
  редактором и границы cleanup при отказе Docker/guard/хоста.

## История эксперимента: остановки и продолжения

Это история, не текущий статус неполноты. Измеряемая кампания завершена 351/351.

1. Предварительная `cp3-20261201` прервана после 17 строк из-за несовместимого
   изменения source. Все 17 исключены из новой матрицы; [reconciliation](evidence/cp3/aborted-gui-change/reconciliation.json)
   и исходные данные сохранены, known usage 248580 учтён, плюс manual pilot 6757.
2. Шесть отдельных пилотов дали 85660 reported tokens; с предысторией 340997.
   Они не подменяют scored attempts новой frozen кампании.
3. Collector SIGTERM оставил 117 baseline, 117 plan и 23 verify. Три уже начатые
   отменённые попытки восстановлены по существующим полным SSE как FAIL, без
   новых create/send: [recovery](evidence/cp3/collector-interruption/recovery-applied.json).
   Известно 137111 tokens, ещё 3 unreturned API calls сохраняют 12M резерв.
   Для двух B3.3 новые labels 1/2 — bookkeeping, историческая привязка к repeat/workspace
   неизвестна. Три клиентских timings не выдумывались.
4. Первое продолжение `23:05:48Z` использовало byte-exact prefixes. При cap 100M
   guard остановился на 288/351, charge 96415844 и headroom 3584156<4M:
   [stop audit](evidence/cp3/collector-interruption/budget-stop-audit.json),
   [исторический архив 288](evidence/cp3/campaign/README.md). Этот snapshot неизменен.
5. Пользователь ответил «Да» на cap 200M `2026-12-02T05:46:40Z`:
   [authorization](evidence/cp3/budget-authorization-200m.json). Версионированный
   [adapter](evidence/cp3/authorized-continuation/prepare.json) перенёс charge и 288
   записи; [unit started 05:57:43Z](evidence/cp3/authorized-continuation/start.json)
   запустил только 63 never-started слота в `results/cp3/campaign-20261202-authorized200`.
   Завершение с exit 1 подтвердило 351 попытку; [cleanup](evidence/cp3/final-campaign/resources.json)
   предшествовал выбору/deployment. Исторические 100M аудиты не переписывались.
