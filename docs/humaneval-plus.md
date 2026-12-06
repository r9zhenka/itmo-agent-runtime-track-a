# HumanEval+: внешний пилот one-shot и нашего агента

Завершён пилот **20 заранее выбранных задач × 2 режима = 40 попыток**: one-shot
**17/20**, plan-execute **18/20**. [Итоговый отчёт](humaneval-report.md),
[архив с кодом и трейсами](evidence/humaneval-plus/pilot/README.md),
[независимый аудит](evidence/humaneval-plus/audit-pilot-final.json).
Полный прогон 164 × 2 не выполнен и текущим pilot-controller не разрешается.

## Данные и фиксированный поднабор

Используется официальный [HumanEval+ v0.1.10](https://github.com/evalplus/humanevalplus_release/releases/tag/v0.1.10),
все 164 задачи, и **EvalPlus 0.3.1**. Импортёр проверяет точные hashes gzip/JSONL,
схему и полный набор ID. Canonical solutions, base/plus inputs и contract нужны
только grader; генератор получает публичный `prompt` и `entry_point`.

В историческом worktree `.humaneval-plus` данные были подготовлены в
`results/humaneval-plus/data`. Они не входят в Git. В свежем клоне публичный
release нужно подготовить отдельно; ниже для воспроизведения используется
`.runtime/humanevalplus` в историческом source checkout.

JSONL SHA256: `42526ec0e7d5f3ee0b06d6ced98f8c8bae3d76519151bfb3d36f79010645bd7f`.
[Импортёр](../external_benchmarks/humaneval_data.py) выбирает 20 ID по сортировке
SHA256 строки `humanevalplus-pilot-v1:42:{task_id}`; выбранные ID затем упорядочены
по номеру. Seed 42 фиксирует именно поднабор, не случайность провайдера.
Список и его provenance входят в manifest до генерации; задачи не выбираются
после просмотра успехов. 20 задач не гарантируют представительность всех 164.

## Что сравниваем

| Режим | Исполнение | Доступные ресурсы |
|---|---|---|
| one-shot | Одна chat completion по официальному EvalPlus 0.3.1 OpenAI template | Один RPC, tools=[]; T=0, max_tokens= 4096 |
| plan-execute | Настоящий `runtime.Harness`, отдельный план, затем инструменты и проверка файла | Общий максимум 16 model calls, configured deadline 600 s, tools ≤30 s; те же T=0/max_tokens 4096 на RPC |

Модель — `deepseek-ai/DeepSeek-V4.1-Flash-1017`. Официальный chat-wrapper взят
из [codegen.py](https://github.com/evalplus/evalplus/blob/v0.3.1/evalplus/codegen.py#L172-L174)
и [OpenAI backend](https://github.com/evalplus/evalplus/blob/v0.3.1/evalplus/provider/openai.py#L21).
Это одна user-инструкция с публичным условием в Python fence, без system prompt,
canonical solution и скрытых тестов. Один ответ не заменяется несколькими вариантами.

Агентный controller запускается **на Fedora**, импортирует нашу реальную
[Harness](../runtime/harness.py) и policy plan-execute. Он не отправляет задачу
серверному harness через GUI/gateway message: существующий `RemoteClient` создаёт
удалённую SSH/FUSE-сессию, а [BorrowedSandbox](../external_benchmarks/agent_adapter.py)
привязывает ровно её manager SID к локальному virtual SID. Provision в локальном
Harness не создаёт вторую manager-сессию. Инструменты выполняются настоящим
sandbox-manager на Ubuntu; после release snapshot берётся из `solution.py`.
Условие находится в этом файле изначально; агент вправе написать свои проверки.

Серверный deploy, код и его лимиты не меняются: отдельный контейнер инструмента
на каждый вызов, network none, существующие CPU/RAM/PID/mount restrictions.
Model RPC идёт через операторский SSH и `docker exec` существующего llm-proxy image.
Внутри контейнера создаётся временный **ModelProxy instance** с T=0/max_tokens 4096;
daemon сохраняет свои 2048/temperature unset. URL/key/transports читаются только
внутри контейнера; provider key не переносится на Fedora и не выводится.
Probe фиксирует live mode, точный model ID, image/labels и hashes server/applied
extra options; перед вызовами проверяются image/options fingerprints.

Сравнение отвечает на вопрос о двух workflow. Оно **не изолирует эффект
планирования при равном бюджете**: агент имеет больше model calls, инструменты
и может проверять свои файлы. Режимы идут последовательно на одних задачах,
первый режим чередуется по frozen task index; нагрузки провайдера и времени
запуска всё равно могут различаться. 600 s — настроенный deadline, не строгий
предел полного wall-clock: текущий RPC и cleanup имеют собственные таймауты.

## Извлечение и независимая оценка

One-shot extractor берёт первый Python/untagged fence либо весь исходник,
проверяет AST и наличие entry point. Он не исполняет код, не чинит синтаксис,
не перебирает последующие ответы и не вырезает initialization/test statements.
Это наша версионированная минимальная extraction, **не официальный tree-sitter
sanitizer EvalPlus**. Raw response и извлечённый candidate сохраняются отдельно.
Агентный `solution.py` читается как данные только после release/cleanup.

После генерации запускаются официальные `get_groundtruth` и `check_correctness`
из EvalPlus 0.3.1, base_only=False/fast_check=False. Генератор не получает grader
feedback и не улучшает решение после скрытых тестов. Canonical и candidate
никогда не импортируются и не выполняются Python-процессом controller на хосте.

[Grader](../external_benchmarks/humaneval_grader.py) использует свежий Docker
контейнер: UID 1000, network none, read-only root, cap-drop ALL, no-new-privileges,
1 CPU/1 GiB/64 PIDs, tmpfs 256 MiB и внешний wall-timeout 120 s. Dataset/request mounts
read-only; API keys, Docker socket и дерево исходников хоста внутрь не передаются.
Но официальный oracle и candidate **делят checker container**: candidate может
читать доступные там данные. Это не tamper-proof oracle и не обещание защиты
от специально атакующего grading кода. Граница скрытых тестов гарантируется
во время генерации; при grading действует описанная контейнерная граница.

В отчёте различаются:

- **Code-only PLUS PASS** — base и extra tests прошли для сохранённого кода.
- **Strict PASS** — дополнительно успешны generation и cleanup.
- Ошибки, missing candidates, unfinished/never-started слоты остаются в planned
  denominator 20 на режим; неполный пилот не объявляется полным pass@1.

## Admission budget и восстановление

Пилот имеет cap **1,000,000** admission tokens. Перед каждым model RPC controller
сначала фиксирует durable intent и резерв **130,000**. Условие допуска —
serialized request ≤100,000 bytes, output ≤4096 tokens; резерв включает
консервативное предположение о framing/tokenization headroom. Это **не проверенная
верхняя граница provider billing** и не точный денежный счёт.

Полный известный usage заменяет резерв; partial/unknown usage его сохраняет.
Нет автоматических повторов provider/SSH ошибок. Начатый, но не завершённый
attempt или unsettled RPC блокирует новые paid calls до ручной reconciliation.
Повторный `run` при согласованном manifest может выполнять только never-started
слоты; существующий failed solution не генерируется заново. Grading уже сохранённых
finished artifacts можно продолжить без модельных вызовов.

Если headroom меньше следующего резерва, controller останавливается до RPC.
Cap 1M не гарантирует завершение всех 40 кандидатов. После пилота нужен прогноз
reported/unknown usage; полный 164 × 2 требует отдельного разрешения, нового
manifest и расширения controller, а не повышения числа в текущем journal.

## Проверить опубликованный архив без LLM

Архив относится к исходникам **`8b0a4bb`**. Новые structured-planning изменения
намеренно имеют другие hashes: проверка исторического manifest против текущего
корня должна обнаружить различие, а не обновить сохранённые hashes. Из корня
свежего клона создайте отдельный checkout; существующий `.humaneval-plus` менять
не нужно:

```bash
git worktree add --detach ../project-a-humaneval-source 8b0a4bb

python3 -B docs/evidence/humaneval-plus/audit_pilot.py \
  --campaign docs/evidence/humaneval-plus/pilot \
  --source-root ../project-a-humaneval-source \
  --require-complete --output /tmp/humaneval-audit.json
```

Аудит читает журнал, артефакты и исходники как данные: Docker, SSH и LLM не нужны.
Commit должен присутствовать в истории клона; каталог нового worktree и выходной
JSON должны отсутствовать. Аудитор не исправляет raw файлы или source hashes.

Для свежей проверки **сохранённых** кандидатов официальным checker нужны
локальный Docker и публичный dataset. Подготовка данных выполняется историческим
кодом, а Dockerfile и build context берутся из того же source checkout:

```bash
(
  cd ../project-a-humaneval-source
  python3 -B -m scripts.humaneval prepare --directory .runtime/humanevalplus
)
docker build -t project-a-evalplus:0.3.1 \
  -f ../project-a-humaneval-source/evalplus.Dockerfile \
  ../project-a-humaneval-source/external_benchmarks

python3 -B docs/evidence/humaneval-plus/regrade_saved.py \
  --campaign docs/evidence/humaneval-plus/pilot \
  --source-root ../project-a-humaneval-source \
  --dataset ../project-a-humaneval-source/.runtime/humanevalplus/HumanEvalPlus-v0.1.10.jsonl \
  --mode one-shot --output /tmp/humaneval-regrade-one-shot.json

python3 -B docs/evidence/humaneval-plus/regrade_saved.py \
  --campaign docs/evidence/humaneval-plus/pilot \
  --source-root ../project-a-humaneval-source \
  --dataset ../project-a-humaneval-source/.runtime/humanevalplus/HumanEvalPlus-v0.1.10.jsonl \
  --mode plan-execute --output /tmp/humaneval-regrade-agent.json
```

Helper сначала независимо проверяет архив. Journal и первоначальные оценки
остаются неизменными; код кандидатов запускается только в отдельном checker
container, model RPC нет. Фактический повтор уже подтвердил **17/20 и 18/20**:
[one-shot](evidence/humaneval-plus/regrade-one-shot.json),
[agent](evidence/humaneval-plus/regrade-plan-execute.json).

При пересборке transitive dependencies и image ID могут отличаться; исходные
versions/image ID записаны в [preflight](evidence/humaneval-plus/grader-preflight-v2.json).
Основные зависимости pinned в историческом Dockerfile. Новый отчёт сохраняет
фактический image ID/profile. Это code-only regrade: он не восстанавливает
отсутствующий ответ провайдера и не повторяет инфраструктурную ошибку генерации.

## Новый оплачиваемый пилот

Новый pilot текущим кодом — отдельный эксперимент с новым manifest, а не
повтор исторического измерения `8b0a4bb`. Для воспроизведения именно прежнего
controller запускайте приведённые ниже команды из source checkout
`../project-a-humaneval-source`, подготовленного выше. Нужны Docker для checker, существующий
admin SSH alias с pinned known_hosts и собственный HTTP client token в приватном
игнорируемом env-файле. Этот token используется только для create/release
заимствованной сессии; provider API key локально не требуется.

```bash
python3 -B -m scripts.humaneval prepare --directory results/humaneval-plus/data

# Только если grader image ещё не собран; загрузки зависимостей, без LLM.
docker build -t project-a-evalplus:0.3.1 -f evalplus.Dockerfile external_benchmarks

HE_DATA=results/humaneval-plus/data/HumanEvalPlus-v0.1.10.jsonl
HE_CAMPAIGN=results/humaneval-plus/pilot-new

python3 -B -m scripts.humaneval plan \
  --dataset "$HE_DATA" --campaign "$HE_CAMPAIGN" --seed 42 --token-budget 1000000 \
  --ssh-host project-a-ubuntu --ssh-config "$HOME/.ssh/config" \
  --client-env "$HOME/.config/project-a/client.env"
```

`prepare` скачивает/проверяет публичный release без генерации. `plan` делает
read-only SSH probes, проверяет локальный grader image и фиксирует manifest;
модель не вызывается. HTTP token-файл должен содержать ваш `CLIENT_TOKEN`;
его значения не добавляются в команды/manifest/документацию.

Команда ниже делает реальные платные вызовы. Используйте новый каталог кампании и явно выбранный бюджет; опубликованный архив повторно не генерируется:

```bash
python3 -B -m scripts.humaneval run --execute-live \
  --dataset "$HE_DATA" --campaign "$HE_CAMPAIGN" --seed 42 --token-budget 1000000 \
  --ssh-host project-a-ubuntu --ssh-config "$HOME/.ssh/config" \
  --client-env "$HOME/.config/project-a/client.env"

python3 -B -m scripts.humaneval summarize --campaign "$HE_CAMPAIGN"
```

Остальные реальные defaults: project=`project-a-cp1`,
server-repo=`/home/bebra/itmo-agent-runtime-track-a`, grader-image=`project-a-evalplus:0.3.1`.
Их можно передать явно; смена frozen manifest не допускается. `summarize` читает
journal/artifacts и обновляет отчёт без SSH/provider requests. Опциональный
`run --max-new-solutions N` останавливается после N новых кандидатов, но **не меняет
frozen denominator 20 × 2**. Он не превращает smoke из двух решений в полный пилот.

Campaign хранит manifest/source hashes, durable journal, кандидатов и hashes,
request/response transcripts, agent traces, grades, `summary.json` и `report.md`.
Это данные публичных benchmark tasks; реальные пользовательские переписки и
секреты не должны добавляться в evidence.

## Внешние опубликованные ориентиры

Официальная [EvalPlus leaderboard](https://evalplus.github.io/leaderboard.html)
указывает HumanEval+ 0.1.10, greedy pass@1 и различает chat/direct completion.
Ниже **три опубликованные строки**, не заявление о latest SOTA. Значения взяты
из [официального results.json](https://evalplus.github.io/results.json), snapshot
`2026-12-03T19:15:13Z`; [машиночитаемая запись](evidence/humaneval-plus/reference-leaderboard.json).
Версия пакета EvalPlus для каждой внешней строки не указана; наш pin 0.3.1 не
приписывается этим публикациям.

| Published model label | HumanEval base pass@1,% | HumanEval+ pass@1,% |
|---|---:|---:|
| GPT 4o (Aug 2024) |92.7|87.2|
| Qwen2.5-Coder-32B-Instruct |92.1|87.2|
| DeepSeek-V3 (Nov 2024) |91.5|86.6|

Это полные 164 model-level оценки; у нас завершённый 20-task workflow pilot,
разные бюджеты/инструменты, environment и extraction. **По этой таблице нельзя
присвоить нашему агенту место или утверждать превосходство над этими моделями.**
DeepSeek-V3 — другая модель, не наш DeepSeek-V4.1-Flash-1017. Публичность задач
также оставляет вопрос возможной тренировочной contamination.

## Локальные результаты

Все 40 попыток учтены; one-shot strict/code-only PLUS PASS **17/20**, plan-execute **18/20**. Известный usage **210 648**, held unknown usage **390 000**, admission charge **600 648 / 1 000 000**. Три ошибки генерации и одно прерывание контроллера не исключались из знаменателя. Один агентный кандидат прошёл base, но провалил plus tests.

Медиана генерации: **15.628 s** one-shot (N=19; одна duration неизвестна) и **50.029 s** agent (N=20). Это сравнение workflow с разными бюджетами; разница качества составляет одну задачу и не доказывает преимущество агента. Полная матрица, разбор ошибок, интервалы, расход и прогноз полного164×2 — в [итоговом отчёте](humaneval-report.md).
