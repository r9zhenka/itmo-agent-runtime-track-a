# Planning A/B: просмотр, аудит и новый запуск

Здесь два разных действия: проверка сохранённых данных **без LLM** и запуск
**нового платного эксперимента**. Примеры ниже не выполнялись при подготовке
этой инструкции. Исторические BAF351 и HumanEval40 остаются отдельными архивами.
[Условия нового A/B](planning-v2-report.md), [evidence index](evidence/planning-v2/README.md).

## Посмотреть сохранённые результаты без LLM

Готовые независимо аудированные архивы:

```text
docs/evidence/planning-v2/baf/
docs/evidence/planning-v2/humaneval/
```

Обе кампании завершены. Их исходные рабочие данные сохранены отдельно в
`results/planning-ab/baf-v1-v2-seed42/` и `results/planning-ab/humaneval-v1-v2-seed42/`.
Не изменяйте raw или опубликованные архивы.

После появления архивов из корня репозитория можно открыть `report.md`,
`summary.json` и `manifest.json`. Для короткого просмотра:

```bash
python3 - <<'PY'
import json
from pathlib import Path
for name in ('baf', 'humaneval'):
    root = Path('docs/evidence/planning-v2') / name
    summary = json.loads((root / 'summary.json').read_text())
    print(json.dumps({
        'benchmark': name,
        'complete': summary['complete'],
        'stop_reason': summary.get('stop_reason'),
        'never_started': summary['never_started'],
        'budget': summary['budget'],
        'modes': summary['modes'],
    }, ensure_ascii=False, indent=2))
PY
```

Здесь не нужны Docker, SSH, API key или установленный EvalPlus. `complete=false`
и never-started слоты остаются видимыми; partial cohort не превращается в полный.
Known tokens — сообщённый usage, held — удержанные резервы неизвестных вызовов,
charge — admission accounting. Это не invoice; **known + held может повторно
включать partial reported usage**.

## Независимый read-only аудит архива

Источник истины — journal `events.jsonl`, SHA-bound candidates и transcripts;
summary проверяется против них. Независимый аудитор не импортирует runtime,
не исполняет candidates, не вызывает Docker/SSH/provider и не пишет в campaign.

Для проверки source hashes нужен **отдельный checkout исходников `fe8b468`**.
Более поздний код не следует выдавать за измеренный snapshot. Если commit уже
есть локально:

```bash
git worktree add --detach ../project-a-planning-source fe8b468
```

Затем из текущего checkout, содержащего архив и независимый аудитор:

```bash
python3 -B docs/evidence/planning-v2/audit_experiment.py \
  --campaign docs/evidence/planning-v2/baf \
  --source-root ../project-a-planning-source \
  --output /tmp/planning-baf-readonly-audit.json

python3 -B docs/evidence/planning-v2/audit_experiment.py \
  --campaign docs/evidence/planning-v2/humaneval \
  --source-root ../project-a-planning-source \
  --output /tmp/planning-humaneval-readonly-audit.json
```

Output создаётся эксклюзивно: выберите отсутствующий файл или уберите `--output`,
чтобы получить JSON в stdout. Не записывайте аудит поверх опубликованных evidence.
Аудитор проверяет cohort/order, journal chain, intents/settlements, no-retry,
reservations, artifacts/transcripts и source inventory. Это проверка доступных
данных и hashes, не независимая аттестация всех исторически исполненных байтов.

`--require-complete` добавляйте только для действительно полного cohort: он
требует все запланированные слоты, source verification и aligned summary.
Для корректного архива с budget stop эта проверка закономерно не пройдёт;
обычный аудит позволяет проверить его как partial. Во время live append можно
аудировать рабочий каталог без этого флага: возможное отставание summary от
полного journal prefix будет явно отражено.

Встроенные `scripts.planning_experiment summarize` и `audit` тоже не вызывают
LLM, но берут **writer lock** и перезаписывают derived summary/report. Их нельзя
запускать против активного controller или immutable опубликованного архива.
Для пересчёта используйте отдельную writable копию уже остановленной кампании:

```bash
cp -a docs/evidence/planning-v2/baf /tmp/planning-baf-derived-copy
python3 -B -m scripts.planning_experiment summarize \
  --campaign /tmp/planning-baf-derived-copy
```

Путь копии должен отсутствовать до `cp`; не совмещайте его с raw архивом.
Это внутренний replay ledger, а не замена независимому аудитору выше.

## Проверка Python 3.12 без LLM

После измерений выполнены 104/104 server-core tests на Python 3.12.10 из pinned
sandbox image; errors/skips 0. Это поднабор offline suite, не 104 новых теста.
[Receipt](evidence/planning-v2/python312-core-retry.json) фиксирует image,
source 102, embedded worker hashes и cleanup. Первый failed preflight обвязки
с 0 тестов сохранён отдельно и не заменён PASS.

Для нового такого прогона нужен локальный Docker и сохранившийся pinned image
из manifest. Source root должен совпадать с `fe8b468`. Из текущего checkout
с готовым evidence и ранее созданным worktree:

```bash
PLANNING_EVIDENCE_ROOT="$(pwd)/docs/evidence/planning-v2"
(
  cd ../project-a-planning-source
  python3 -B "$PLANNING_EVIDENCE_ROOT/check_python312_portable.py" \
    --execute-offline --manifest "$PLANNING_EVIDENCE_ROOT/baf/manifest.json" \
    --output /tmp/planning-python312-new.json
)
```

Выходной JSON и соответствующий log должны отсутствовать до запуска.
Контейнер получает только read-only code/test/config mounts и tmpfs, без
.env, домашнего каталога, SSH-ключей и Docker socket. Provider calls 0.
Проверить независимые audit/analysis helpers (synthetic, без Docker и LLM):

```bash
python3 -B -m unittest discover -s docs/evidence/planning-v2 -p 'test_*.py'
```

## Новый платный эксперимент: prerequisites

Новый запуск получает новые каталоги и manifest, а не дописывает исторический
архив. Нужны:

- Linux, Python 3.12+ и Docker Engine с поддержкой API v1.47; оператор — non-root
  пользователь с доступом к своему Docker socket, положительными UID/GID.
- Рабочий SSH alias, например `project-a-ubuntu`, в `~/.ssh/config`: BatchMode,
  заранее проверенный host key и право `docker exec` в существующий model proxy.
- На удалённом хосте уже работает Compose project, по умолчанию `project-a-cp1`,
  с сервисом `llm-proxy`: mode `live`, точная модель
  `deepseek-ai/DeepSeek-V4.1-Flash-1017`, базовый `max_tokens=2048`.
- Доступ к публичному pinned dataset и пакетам Docker build. EvalPlus ставится
  внутрь checker image; устанавливать его в host Python для controller не нужно.

**Обе policy исполняют инструменты в локальном Docker.** SSH используется только
для model bridge; новый серверный Harness, WebDAV/FUSE и remote workspace здесь
не нужны. Provider key/URL/proxy transport остаются внутри существующего
удалённого `llm-proxy`; ключ не переносится на controller и не передаётся в argv.
Bridge создаёт временный экземпляр ModelProxy с `temperature=0/max_tokens=4096`.
Обычный daemon не перенастраивается и VM-сервисы не пересоздаются.

CLI фиксирует seed42, точный model ID, BAF sample12×3 и HE sample20×1, две policy,
16 model calls/run, configured deadline600s и parallel1. Deadline не означает
точный полный wall-clock: текущий RPC и cleanup имеют свои таймауты. Контроллер
сам запускает независимый process-loss/container-deadline guard.

### Подготовить dataset и локальные images — без LLM

Команды выполняются из checkout исходников, выбранного **для нового запуска**.
Для повторения алгоритма исторического snapshot можно использовать отдельный
checkout `fe8b468`; новые images/host metadata всё равно получают свой manifest.

```bash
python3 -B -m scripts.humaneval prepare --directory .runtime/humanevalplus

docker build -f sandbox.Dockerfile \
  -t project-a-sandbox:planning-v2-local .

docker build -f evalplus.Dockerfile \
  -t project-a-evalplus:0.3.1 external_benchmarks
```

`prepare` загружает официальный HumanEval+ v0.1.10, проверяет pinned compressed/
JSONL SHA256 и сохраняет полный dataset164; для модели выбираются только public
prompt/entry point20 задач. Canonical solutions и hidden inputs используются
grader после генерации, без обратной связи агенту. Grader — официальный EvalPlus0.3.1;
oracle и candidate делят checker container, поэтому oracle не tamper-proof.

Sandbox Dockerfile берёт Python3.12.10 и копирует `file_tool.py/code_worker.py`.
Checker Dockerfile использует pinned Python base digest, EvalPlus0.3.1 и pinned
зависимости. Build выполняет доверенные инструкции Dockerfile; candidate code
не исполняется на host.

Снимите **свои** immutable IDs. Не подменяйте ими поля старых manifests:

```bash
PLANNING_SANDBOX_IMAGE="$(docker image inspect project-a-sandbox:planning-v2-local --format '{{.Id}}')"
PLANNING_GRADER_IMAGE="$(docker image inspect project-a-evalplus:0.3.1 --format '{{.Id}}')"
```

Используйте значение именно `.Id`, которое принимает этот Docker Engine.
Не заменяйте его вручную digest из другого поля image metadata. CLI проверяет
SHA256 identity и сохраняет выбранные IDs в **новый** manifest; IDs другой сборки
могут отличаться от исторических. Другой host/kernel/load — другие условия,
поэтому его таблица скорости не является точным повтором старых timings.

### Сначала plan: metadata probe, без generation

Выберите новые отсутствующие campaign paths и сохраните эти переменные для run:

```bash
PLANNING_BAF_CAMPAIGN="results/planning-ab/new-baf-$(date -u +%Y%m%dT%H%M%SZ)"
PLANNING_HE_CAMPAIGN="results/planning-ab/new-he-$(date -u +%Y%m%dT%H%M%SZ)"

python3 -B -m scripts.planning_experiment plan \
  --benchmark baf --campaign "$PLANNING_BAF_CAMPAIGN" \
  --ssh-host project-a-ubuntu --ssh-config "$HOME/.ssh/config" \
  --project project-a-cp1 --sandbox-image "$PLANNING_SANDBOX_IMAGE" \
  --grader-image "$PLANNING_GRADER_IMAGE" --seed 42 --token-budget 3000000

python3 -B -m scripts.planning_experiment plan \
  --benchmark humaneval --campaign "$PLANNING_HE_CAMPAIGN" \
  --dataset .runtime/humanevalplus/HumanEvalPlus-v0.1.10.jsonl \
  --ssh-host project-a-ubuntu --ssh-config "$HOME/.ssh/config" \
  --project project-a-cp1 --sandbox-image "$PLANNING_SANDBOX_IMAGE" \
  --grader-image "$PLANNING_GRADER_IMAGE" --seed 42 --token-budget 2000000
```

`plan` обращается к SSH/Docker для metadata и создаёт manifest/ledger, но не
вызывает provider completion. Проверьте модель, applied settings, image IDs,
source inventory и schedule перед generation. Defaults — BAF3M + HE2M; это
раздельные allocations, не общий автоматически переносимый остаток. Более
малый `--token-budget` допустим; повышать эти caps или менять frozen manifest
этот CLI не позволяет.

### run --execute-live: новые платные запросы

Следующие команды **вызывают модель**. Здесь выбран короткий batch2; полный
planned denominator остаётся72 BAF и40 HE, а не размер batch:

```bash
python3 -B -m scripts.planning_experiment run --execute-live \
  --benchmark baf --campaign "$PLANNING_BAF_CAMPAIGN" \
  --ssh-host project-a-ubuntu --ssh-config "$HOME/.ssh/config" \
  --project project-a-cp1 --sandbox-image "$PLANNING_SANDBOX_IMAGE" \
  --grader-image "$PLANNING_GRADER_IMAGE" --seed 42 --token-budget 3000000 \
  --max-new-solutions 2

python3 -B -m scripts.planning_experiment run --execute-live \
  --benchmark humaneval --campaign "$PLANNING_HE_CAMPAIGN" \
  --dataset .runtime/humanevalplus/HumanEvalPlus-v0.1.10.jsonl \
  --ssh-host project-a-ubuntu --ssh-config "$HOME/.ssh/config" \
  --project project-a-cp1 --sandbox-image "$PLANNING_SANDBOX_IMAGE" \
  --grader-image "$PLANNING_GRADER_IMAGE" --seed 42 --token-budget 2000000 \
  --max-new-solutions 2
```

Снимок файлов записывается после cleanup, durable result/candidate — до checker.
BAF применяет исходные checks и независимый Docker FunctionEvaluator; HumanEval+
проверяет сохранённый source официальными base+plus tests. Strict PASS также
требует успешных generation/cleanup. Нет automatic retries неизвестного RPC,
повторной генерации завершённых FAIL или auto-resume незаконченного attempt.

| Exit/status | Что проверить |
|---|---|
| `0` | Controller/batch завершился штатно. Это не означает «все задачи PASS» или `complete=true`; смотрите summary. |
| `2`, `stop_reason=budget_stop` | Следующий RPC не допущен по headroom. Никогда не удалять резервы и не повышать cap для обхода остановки. |
| `2`, `cleanup_failed` / `service_preflight_failed` | Это не успешный budget stop: проверять cleanup/guard/service evidence, не запускать следующий batch вслепую. |
| Другой error / отсутствующий итог | Сохранить journal, transcripts, guard logs и orphan state; сначала сверить фактические side effects и usage. |

`argparse` тоже может вернуть2 при ошибочных аргументах: одного exit code
недостаточно, нужны console и `summary.json.stop_reason`. Для продолжаемой штатной
кампании команда run допускает только ещё не начатые слоты и проверяет manifest;
её нельзя оборачивать в безусловный retry-loop. Вызов без durable settlement или
незавершённая попытка требуют отдельного разбора, а не нового experiment path
для повторения той же попытки. Returned error с `usage.complete=false` отличается:
settlement уже записан, резерв остаётся; новые RPC в этой попытке запрещены,
но отдельные заранее запланированные слоты допустимы при достаточном headroom.

После фактического завершения либо остановки сохраните source checkout,
manifest, journal, candidates, transcripts, per-run events/plan, summary/report,
guard/scratch cleanup receipts и независимый audit. Новый результат не заменяет
старые архивы и не доказывает причинного превосходства v2 или leaderboard rank.
