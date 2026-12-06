# Полное сравнение plan-execute и plan-execute-v2

Статус на 6 декабря 2026: **HumanEval+ завершён — 328/328**;
БАФ — **176/234**, ещё 58 слотов не начинались. Исходная native-фаза БАФ
остановилась после 100 попыток при потере SSH. После восстановления ВМ отдельная
recovery-фаза сохранила четыре новых HTTP 503 и приостановлена: недоступны API
провайдера и, по сообщению пользователя, его SSO.
[Текущий статус и бюджет](evidence/planning-recovery/README.md),
[завершённый HumanEval+](evidence/planning-full/monitor-he-complete.md).
Ниже сохранён протокол исходной full-фазы; recovery имеет отдельный frozen source,
manifest и запрет grants/повторов. Это расширение [пилота](planning-v2-report.md),
без слияния веток или deployment.

Исходники зафиксированы на `beab3df93859fe83bd086f219f7113858e1f5404`:
106 файлов в [preregistration](evidence/planning-full/preregistration.json).
[Начальные аудиты и guard receipts](evidence/planning-full/README.md) сохранены
до платных admissions; preflight не измеряет качество модели.

## Полный набор и переиспользование

| Benchmark | Полный набор | Уже измерено | Новых попыток |
|---|---|---:|---:|
| HumanEval+ | 164 задачи × 1 повтор × 2 policy | 20 задач, 40 попыток | 144 задачи, 288 попыток |
| БАФ | 39 задач × 3 повтора × 2 policy | 12 задач, 72 попытки | 27 задач, 162 попытки |

Полная матрица содержит 562 попытки; 450 выполняются в новой фазе. Все результаты пилота
сохраняются, включая FAIL, model timeout и неизвестный usage. Это объединение
двух фаз, а не новый однородный прогон всех задач. Старые запросы, timestamps и
история не переписываются и не выдаются за новые model admissions.

Новый native ledger содержит только оставшиеся task@repeat. Его manifest
связывает полный набор, reuse-поднабор, SHA исходного manifest/journal/summary,
export/audit receipts и проверку совместимости. Все 2 241 архивных файла
проверяются по SHA. `Native complete` не означает `full complete` без проверки union.

Повторное использование разрешено только при неизменных исходниках runtime,
tools, adapters, fixtures, graders, contracts и сборки образов; меняется только
обвязка учёта и запуска. Три изменённых старых collector-файла и четыре новых
модуля перечисляются в compatibility receipt. Образы, observable model profile,
public prompts, resource profiles и controller environment сверяются отдельно.
Время и token metrics публикуются по фазам; provider/time/order confounds остаются.

## Бюджет

| Benchmark | Одобренный total | Уже учтено | Начальный native cap |
|---|---:|---:|---:|
| HumanEval+ | 6 000 000 | 610 218 | 5 389 782 |
| БАФ | 9 000 000 | 2 345 848 | 6 654 152 |
| Всего | 15 000 000 | 2 956 066 | 12 043 934 |

[Разрешение пользователя](evidence/planning-full/budget-authorization.json).
Старый reserve 130 000 за BAF timeout входит в reused charge и не исчезает.
Admission charge включает резервы и не является provider invoice. Known и held
могут пересекаться на partial usage: их нельзя безусловно складывать.

При budget stop контроллер прекращает новые платные admissions и запрашивает
отдельное численное разрешение пользователя. Сам запрос не является approval.
После одобрения native `budget_granted` event увеличивает cap только вперёд,
сохраняя original manifest и raw prefix. Approval reference/hash уникальны,
все прежние attempts должны быть закрыты и graded. Новых запросов в попытке
с неизвестным usage и повторной генерации уже начатых слотов нет.

`grant-budget --new-total-cap` означает total с reused charge;
`--new-native-cap` означает только allowance новой фазы. Эти величины различаются.
Сам supervisor не создаёт grants и не вызывает автоматические API retries.
При неопределённом завершении/потере процесса дальнейшая работа блокируется
до административного разбора; неизвестный usage не заменяется нулём.

## Условия

Exact model `deepseek-ai/DeepSeek-V4.1-Flash-1017`, `temperature = 0`,
`max_tokens = 4096` на RPC, 16 model calls/run, configured run deadline 600 s,
operation timeout ≤ 30 s, `parallel = 1`. Output-limit failures при этих условиях
остаются FAIL; лимиты не меняются после просмотра результатов.

Обе policy исполняют tools в локальном Fedora Docker. На существующем Ubuntu
идёт только model RPC через SSH bridge. В исходной full-фазе VM services и ключи
не менялись. Последующие reboot, остановка проблемного multiuser control plane
и новый proxy CID явно отражены в [recovery transition](evidence/planning-recovery/vm-transition-final.json);
тайминги разных операционных эпох не объединяются.
Sandbox image `sha256:d7af2264d1cc9164ac85410de249b93347b1d76aee412d28080ce9f8c7469f2f`.
EvalPlus image `sha256:a44cd1cb9670553ae79d70ffcb4e8f98043646a5cd4a99165c48bc74cd0944b4`.
HumanEval+ v0.1.10, EvalPlus 0.3.1; dataset SHA
`42526ec0e7d5f3ee0b06d6ced98f8c8bae3d76519151bfb3d36f79010645bd7f`.
Модель получает только public prompt/entry point. Canonical/hidden inputs
используются checker после закрытия генерации, без feedback агенту.

Полный набор задач сортируется SHA256(`planning-full-ab-v1:42:benchmark:baseID`),
затем удаляются все reused bases. Первая policy чередуется по remaining expanded
`task@repeat` index; старые задачи сохраняют исходный порядок своей фазы.
Последовательные batch по 2 новым попыткам, сначала HumanEval+, затем БАФ. При ошибке controller,
preflight, guard или cleanup supervisor останавливается для разбора.

## Данные и проверка

Рабочие каталоги:

```text
results/planning-full/humaneval-full-reuse-seed42/
results/planning-full/baf-full-reuse-seed42/
.runtime/full-planning/status.json
```

Нативный audit и независимая полная матрица не вызывают Docker или LLM:

```bash
python3 -B docs/evidence/planning-full/audit_experiment.py \
  --campaign results/planning-full/humaneval-full-reuse-seed42 \
  --source-root . --output /tmp/full-he-native-audit.json
python3 -B docs/evidence/planning-full/aggregate_full.py \
  --campaign results/planning-full/humaneval-full-reuse-seed42 \
  --source-root . --output /tmp/full-he-union.json
```

Для БАФ заменить campaign path. Пока работа идёт, использовать partial audit;
`--require-complete` применяется только после фактического завершения.
Output должен отсутствовать. Архивы и старые scores не перезаписывать.
После завершения будут сохранены manifests, journals, transcripts, artifacts,
checks и cleanup receipts. Preflight не является измерением качества модели.
