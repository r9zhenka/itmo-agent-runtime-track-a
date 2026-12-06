# HumanEval+: итог внешнего пилота

> Исторический пилот one-shot vs agent:20задач. Последующий полный HumanEval+
> измеряет другой вопрос — v1 vs v2 на всех164задачах: [сводка результатов](cp3-report.md),
> [полный отчёт](evidence/planning-recovery/comparison-report.md). Полного one-shot164
> сравнения в репозитории не заявляется.

3 декабря 2026. Проверили **20 заранее выбранных задач × 2 режима**, по одному кандидату без повторной генерации. Модель в обоих режимах — `deepseek-ai/DeepSeek-V4.1-Flash-1017`.

**Результат: one-shot 17/20 (85%), наш plan-execute агент 18/20 (90%).** Разница — одна задача, на которой прямой вызов завершился ошибкой модели/транспорта. Этот пилот подтверждает работу внешней оценки и показывает цену агентного workflow; он не доказывает превосходство агента в написании кода или над моделями из публичного рейтинга.

[Методика и команды](humaneval-plus.md) · [все исходные данные прогона](evidence/humaneval-plus/pilot/README.md) · [независимый аудит](evidence/humaneval-plus/audit-pilot-final.json) · [manifest](evidence/humaneval-plus/pilot/manifest.json) · [машинная сводка](evidence/humaneval-plus/pilot/summary.json).

## Что и в каких условиях измеряли

- Официальный **HumanEval+ v0.1.10**, EvalPlus **0.3.1**. JSONL SHA256: `42526ec0e7d5f3ee0b06d6ced98f8c8bae3d76519151bfb3d36f79010645bd7f`.
- Поднабор 20 из 164 зафиксирован до генерации: SHA256-ранжирование ID с seed42. Список указан ниже; удачные задачи после просмотра результатов не отбирали.
- Одна попытка на задачу и режим. Первый режим чередуется по индексу задачи; выполнение последовательное, parallel=1. Платные вызовы после ошибки автоматически не повторяются.
- **one-shot**: официальный chat prompt EvalPlus, один model RPC, без инструментов. **plan-execute**: настоящий `runtime.Harness`, максимум16 model calls, собственные проверки через инструменты. Существующая удалённая SSH/WebDAV/rclone/FUSE-папка смонтирована в `/work`; команды работают в Docker на Ubuntu. Агентный Harness-controller работает на Fedora. Это экспериментальный adapter, не путь через GUI/gateway.
- Для каждого RPC: temperature=0, max_tokens=4096. Параметры применялись к временным экземплярам ModelProxy внутри существующего llm-proxy; основной daemon не перенастраивался. Ключ провайдера оставался на Ubuntu.
- Каждый сохранённый кандидат проверялся официальными `get_groundtruth` / `check_correctness`, base_only=False, fast_check=False. Для PASS должны пройти **base и все plus tests**; strict PASS также требует успешной генерации и освобождения ресурсов. Ошибки и отсутствующий код остаются в знаменателе20.
- Checker: отдельный Docker-контейнер на задачу, UID1000, network none, read-only root, cap-drop ALL, 1CPU/1GiB/64PIDs, tmpfs256MiB, wall-timeout120s. Candidate не выполняется Python-процессом на хосте. Образ: `sha256:a44cd1cb9670553ae79d70ffcb4e8f98043646a5cd4a99165c48bc74cd0944b4`.
- Исходники генерации и grading зафиксированы commit `8b0a4bb` и51 hashes в manifest. Образ существующих proxy/manager: `sha256:c4f56026ed7fe2226c18a7bf54b2fb72e7691f30bb1f259226140b2cbeb159d7`. Benchmark не разворачивал новый runtime.

Manifest fingerprint: `086c3a83b2e690faa3bc82c2e59fd1a64d8112b7a687320005ba9fb4cf0bde10`.

## Качество, время и стоимость

| Метрика | one-shot | plan-execute |
|---|---:|---:|
| Учтено попыток / запланировано |20/20|20/20|
| Успешная генерация |17/20|19/20|
| Base PASS для сохранённого кода / planned20 |17/20|19/20|
| Base AND plus PASS / planned20 |17/20|18/20|
| Strict PASS / planned20 |**17/20 (85%)**|**18/20 (90%)**|
| Ориентировочный Wilson95% для strict доли |64.0–94.8%|69.9–97.2%|
| Model RPC, включая ошибки |20|103|
| Tool calls |0|79|
| Известный reported total_tokens |17 285|193 363|
| Резерв unknown usage |260 000, 2 вызова|130 000, 1 вызов|
| Admission charge (known + held) |277 285|323 363|
| Медиана времени генерации, сек |15.628 (N=19)|50.029 (N=20)|
| p95 времени, nearest-rank, сек |93.109|111.262|

Время one-shot включает model RPC и extraction; время агента — создание удалённой сессии, Harness/model/tools и cleanup. Отдельный EvalPlus grading, ручное восстановление контроллера и ожидание между batch в эти значения не входят. У прерванного one-shot145 время неизвестно: его не подменяли нулём, поэтому N=19. Агентная медиана примерно в3.20 раза больше; известный usage — в11.19 раза больше, но в обоих режимах есть неизвестный расход.

На17 задачах оба режима получили PASS, на2 оба получили FAIL; ещё на1 агент получил PASS при model-error прямого запроса. Повторов нет, бюджет режимов различается, выборка мала. Разницу+5 процентных пунктов нельзя объяснять только планированием или считать устойчивым улучшением качества кода. Интервалы приведены как ориентир неопределённости долей, а не доказательство статистического превосходства на всех задачах.

### Весь запланированный поднабор

| HumanEval ID | one-shot | plan-execute |
|---|---|---|
| HumanEval/0 | PASS | PASS |
| HumanEval/1 | PASS | PASS |
| HumanEval/3 | PASS | PASS |
| HumanEval/14 | PASS | PASS |
| HumanEval/15 | PASS | PASS |
| HumanEval/21 | PASS | PASS |
| HumanEval/26 | PASS | PASS |
| HumanEval/30 | PASS | PASS |
| HumanEval/53 | PASS | PASS |
| HumanEval/55 | PASS | PASS |
| HumanEval/67 | PASS | PASS |
| HumanEval/75 | PASS | PASS |
| HumanEval/85 | PASS | PASS |
| HumanEval/111 | PASS | PASS |
| HumanEval/127 | PASS | PASS |
| HumanEval/129 | FAIL: model | PASS |
| HumanEval/132 | FAIL: model | FAIL: plus tests |
| HumanEval/143 | PASS | PASS |
| HumanEval/145 | FAIL: controller_interrupted | FAIL: model |
| HumanEval/149 | PASS | PASS |

## Что объясняют неудачи

| Задача и режим | Что фактически сохранилось | Как учтено |
|---|---|---|
|129, one-shot|`error_kind=model`, нет кандидата, usage неизвестен|FAIL, резерв130 000 сохранён|
|132, one-shot|`error_kind=model`, нет кандидата, известны4284 токена, включая4096 completion|FAIL; точная причина provider rejection/response не сохранена|
|132, agent|Генерация успешна; base14/14, plus1000 проверены, из них30 несовпадений|FAIL по официальным plus tests|
|145, one-shot|Контроллер завершился exit143 во время model RPC; ответа и кандидата нет|Административный FAIL, резерв130 000 сохранён, без повторной генерации|
|145, agent|Model-error на3-м RPC; сохранился исходный незавершённый stub|FAIL; неизвестный usage последнего RPC остаётся зарезервированным|

Для132 агент написал интерпретацию «subsequence». На входе `"[][][]"` его функция возвращает True, официальный oracle — False. Обычные тесты различие не обнаружили, дополнительные обнаружили30 случаев. Это пример полезности расширенных тестов и расхождения с интерпретацией официального oracle; формулировка условия допускает обсуждение значения «subsequence». [Диагностика](evidence/humaneval-plus/failure-132-diagnosis.json) выполнена в Docker по уже сохранённому коду после завершения попытки, без feedback в генератор и без изменения оценки.

У ошибочных RPC безопасный слой возвращает категорию ошибки и доступный usage, но не сохраняет весь исходный ответ провайдера. Поэтому нельзя уверенно утверждать, что129/145 были именно timeout или132 — именно превышением output limit. Это ограничение диагностики; отсутствие ответа не становится успешным решением.

### Прерывание контроллера и сохранность результатов

Причина внешнего SIGTERM/exit143 контроллера не установлена. Перед продолжением проверили отсутствие активного controller/model-exec; исходный префикс журнала сохранён отдельно. Под lock добавлены три административных события: неопределённый RPC остался с полным резервом, попытка one-shot145 закрыта как FAIL без кода. Остальные ранее начатые/завершённые слоты не генерировались повторно; выполнены только три never-started слота. Проверки восстановления и квитанции: [план](evidence/humaneval-plus/reconcile-readonly-plan.json), [исходный журнал](evidence/humaneval-plus/interrupted-journal-prefix.jsonl), [применённая запись](evidence/humaneval-plus/reconcile-interruption-intent.json.applied.json).

Независимый stdlib-аудитор заново проверил366 событий hash-chain,40 уникальных attempt keys,123 model-call intents, известный usage119 сохранённых ответов, кандидатов и51 hash исходников. Ещё у одного ошибочного вызова полный usage известен без raw response. Все40 слотов учтены; незавершённых/unsettled slots нет. Это проверка содержимого журнала, не отдельная process-level аттестация каждого исторического restart boundary.

## Хватило ли миллиона токенов

**Для этого пилота — да.** Known usage210 648 плюс held390 000 даёт charge600 648 из1 000 000. Резерв130 000 записывается до каждого RPC; при полном usage заменяется известным расходом, при неизвестном сохраняется. Это admission ledger, не счёт провайдера и не доказанная верхняя граница его биллинга.

Механическое масштабирование20→164 для двух режимов даёт около **1.73 млн известных токенов**; если масштабировать admission charge с текущими unknown reserves — около **4.93 млн**. Это прогноз по малому поднабору, без гарантии: сложность задач, длина диалогов и ошибки различаются. Миллион для полного164×2 обещать нельзя. Текущий controller намеренно разрешает только20×2; полный эксперимент требует отдельного решения, нового manifest и расширения runner. Контроллер пилота после завершения не делал дополнительных платных вызовов.

## Сопоставление с опубликованными моделями

[Официальная EvalPlus leaderboard](https://evalplus.github.io/leaderboard.html) и её [results.json](https://evalplus.github.io/results.json), snapshot3 декабря2026, дают следующие **полные164-task** HumanEval+ результаты:

| Опубликованная модель | HumanEval+ greedy pass@1, % |
|---|---:|
|GPT4o (Aug2024)|87.2|
|Qwen2.5-Coder-32B-Instruct|87.2|
|DeepSeek-V3 (Nov2024)|86.6|

[Сохранённый snapshot](evidence/humaneval-plus/reference-leaderboard.json). Это три опубликованных ориентира, не выборка latest SOTA. Их версию evaluator/environment не приписываем нашему pin0.3.1. Публичных per-task артефактов этих трёх строк для пересчёта ровно наших20 ID не нашли. Сопоставимого рейтинга по поднабору поэтому нет.

**Наши85%/90% на20 workflow-попытках нельзя ранжировать рядом с этими full164 model-level значениями.** Различаются поднабор, tools/call budget, extraction, окружение и учёт инфраструктурных ошибок. Наш extractor минимальный, не официальный tree-sitter sanitizer; T=0 не гарантирует детерминизм API. В публичных задачах также возможна тренировочная contamination.

## Проверка реализации и пределы выводов

- До запуска:493 offline tests PASS; реальные correct/wrong/timeout/isolation проверки grader PASS. Все20 canonical solutions прошли итоговый profile v2:220 base+13 619 plus vectors. [Offline](evidence/humaneval-plus/offline.json), [grader preflight](evidence/humaneval-plus/grader-preflight-v2.json).
- Свежий Docker regrade сохранённых кандидатов повторил все40 code-only исходов: [one-shot17/20](evidence/humaneval-plus/regrade-one-shot.json), [agent18/20](evidence/humaneval-plus/regrade-plan-execute.json). Образ совпал с исходным; model calls0. Первичный journal и оценки не менялись.
- Начальный preflight выявил слишком маленький file-size limit16MiB: canonical reference HumanEval/15 не смог записать свой промежуточный cache (`OSError27`). Он сохранён как инфраструктурная ошибка и исправлен **до scored generation** увеличением только fsize до256MiB; сами официальные тесты не менялись. [Диагностика15](evidence/humaneval-plus/grader-reference15-diagnostic.json).
- При генерации скрытые inputs/canonical не входят в workspace/model context. В grading официальный oracle и candidate делят один checker container. Это **не tamper-proof oracle** против специально атакующего кандидата. Проверенные границы: контейнер, отсутствие ключа/API/Docker socket/сети, ограничения ресурсов.
- Общий БАФ-эксперимент39×3×3=351 сохраняется отдельно. HumanEval+ дополняет его внешней проверкой синтеза Python-функций; не заменяет инфраструктурное демо, multiuser acceptance или GUI rehearsal.

После исходного пилота и fresh regrade [финальный снимок ресурсов](evidence/humaneval-plus/post-pilot-cleanup.json) подтвердил: grader/command containers0, mount workers0 и FUSE0; обычные сервисы Ubuntu продолжают работать. Это проверка состояния в указанный момент, не аттестация всех промежуточных состояний.

Для защиты можно открыть успешный **HumanEval/0**: [events](evidence/humaneval-plus/pilot/agent-traces/0f54b3b5dbad43faa786d9bf99639a21/events.json), [сохранённый код](evidence/humaneval-plus/pilot/candidates/87c526a0283a0977e3adb3b17856f3eb227c75e619352b153f7b05f84f595f3b.py) и итоговую grade в summary. Достаточно показать итоговую таблицу, этот trace и контрпример132. Команды независимого аудита архива и Docker regrade без LLM находятся в [методике](humaneval-plus.md). Новое выполнение модели не требуется для проверки опубликованного кода и результатов.
