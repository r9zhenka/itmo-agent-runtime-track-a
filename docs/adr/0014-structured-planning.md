# 0014 — Структурированный план как состояние run

Статус: принято как opt-in `plan-execute-v2`; [BAF 72/72 и HumanEval+ 40/40 завершены](../planning-v2-report.md).
Дополнение к оценке: полный HumanEval+ завершён328/328 (strict v1 154/164,
v2 146/164), расширенный БАФ частичен176/234. [Актуальное сравнение](../evidence/planning-recovery/comparison-report.md)
сохраняет v2 как opt-in и не даёт основания заменить исторический выбор0012.
Дополняет [0001](0001-harness.md) и [0010](0010-conversation-history.md).
Не заменяет исторический выбор policy в [0012](0012-final-harness-selection.md).

## Причина

Прежний `plan-execute` просит модель отдельным текстовым ходом составить план.
Этот текст не имеет revision, машинно проверяемых шагов и доступного после
рестарта snapshot. Нужен отображаемый прогресс с явными границами доступа и
записи, сохраняя небольшой harness на стандартной библиотеке.

## Решение

Добавить policy `plan-execute-v2`, не переключая существующие конфигурации.
За основу организации взяты статическая guidance и whole-plan replacement из
[официальной Pydantic Planning](https://pydantic.dev/docs/ai/harness/planning/)
(2026-12-03). Pydantic и его harness не становятся зависимостями проекта.

Новый run начинается с безопасной инспекции `ReadFile`/`ListFiles`/`SearchFiles`.
Результат успешного чтения должен быть получен моделью в предыдущем model
turn; read и заранее предложенный write_plan из одного ответа не открывают gate.
До этого нельзя сохранить план, до первого плана нельзя вызвать
`RunCommand`/`WriteFile`. Первый список содержит только pending/in_progress.
`write_plan` — локальный harness tool, full replacement с expected revision и
SQLite CAS; он не передаётся песочнице. До 32 шагов, каждый с уникальным
id/content/status, content ≤1000 символов и суммарно ≤32 KiB UTF-8, максимум один
in_progress. Предыдущие политики сохраняют свои три model-visible tools.

Для финала все шаги должны быть completed/cancelled, хотя бы один completed;
после первого плана нужна успешная workspace operation и непустой ответ.
Это контроль процесса, не oracle: статусы авторские, проверка инструмента может
быть семантически слабой. Независимый grader по-прежнему нужен для оценки кода.
Общий бюджет model calls и deadlines не увеличивается; сервисные defaults
остаются 16 calls / 600 s и ≤30 s на sandbox operation.

PlanStore хранит owner-bound snapshot по session/run в таблице `run_plans` того
же `HISTORY_DB` вне `/work`. Нового пути конфигурации и изменения history schema
version нет. `plan_get` выдаёт `{"v":0,"plan":snapshot}` только identity владельца;
owner в snapshot не включается. Live `plan` SSE несёт полный текст, metadata
traces исключают план/result и оставляют revision/state/counts. Формат экспортирован
в [planning.v0.schema.json](../../contracts/planning.v0.schema.json).

При завершении меняется только state/updated_at, а не статусы шагов или revision.
Реальный user message и пустой plan фиксируются одним `begin_with_history`
commit до acceptance/thread start. Ошибка любой INSERT откатывает admission и
не запускает model/tools. Отмена до первого worker turn всё равно закрывает
существующий plan; store не переиспользует duplicate run как новый запрос.
Terminal plan и ответ истории фиксируются одним `finish_with_history` commit
на общем SQLite connection/RLock. Ошибка history INSERT, plan UPDATE или commit
откатывает оба набора записей; plan event публикуется только после commit.
Borrowed connection закрывает HistoryStore, а не PlanStore.
После restart running→interrupted без повторного исполнения. Startup recovery
выполняет один harness process; `recover=False` допускает дополнительное
соединение без recovery. CAS не превращает эту схему в multiworker coordinator.

## Альтернативы и последствия

- Оставить текстовый план проще, но он не даёт структурированного UI/archive и CAS.
- Хранить `plan.md` в workspace даёт агенту возможность обойти API записью файла
  и смешивает control state с результатами задачи. Выбран серверный SQLite.
- Внедрить Pydantic Harness целиком означало бы сменить framework и зависимости;
  здесь перенесён ограниченный подход, а не обещана API-совместимость.
- Списки могут устареть или быть неверно закрыты моделью. Gate проверяет форму и
  минимальную последовательность действий, не истинность каждого утверждения.
- PlanStore хранит последний snapshot; отдельного журнала всех revisions и
  автоматического resume нет. SQLite WAL не заменяет backup/retention policy.
- Ошибка хранилища завершает run ошибкой; ошибочный CAS можно исправить по
  актуальному snapshot. Планирование расходует тот же конечный model budget.

Старые BAF/HumanEval+ raw и frozen manifests сохраняются. Hash-аудиты старых
измерений используют OLD source, включая checkout `.humaneval-plus`, а не v2.
Offline проверки не обосновывают улучшение качества. Новое BAF A/B завершено:
оба checker36/36, strict35/36 vs36/36 из-за timeout v1 после корректного кода.
HumanEval+ также завершён: base 19/20, plus/strict 18/20 у обеих policy.
Нового качества кода не показано; дополнительные tokens/calls/time делают
v2 опцией для наблюдаемого workflow, без переключения прежнего выбранного plan-execute. VM deployment не менялся; платные измерения и ограничения описаны в отчёте.

Подробности, payload и границы: [structured-planning.md](../structured-planning.md).
