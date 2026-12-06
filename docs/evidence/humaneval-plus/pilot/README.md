# Завершённый пилот HumanEval+

Это неизменённая копия финальных данных `pilot-seed42`: 20 заранее выбранных задач × 2 режима, один кандидат на слот. Дата: 3 декабря 2026. Полный набор из 164 задач не прогонялся.

- [Основной отчёт](../../../humaneval-report.md): условия, результаты, ошибки и ограничения.
- [Manifest](manifest.json): модель, параметры, выбранные ID, hashes исходников и образов.
- [Journal](events.jsonl): 366 событий; SHA256 `23b21eb7e5999f95ebe0e91adcb88a53a375e158da3b346df56adc15a5d6e560`.
- [Summary](summary.json), [краткая машинная таблица](report.md).
- [Код кандидатов](candidates/), [запросы и полученные ответы](transcripts/), [агентные трейсы](agent-traces/).
- [Независимый аудит](../audit-pilot-final.json), [реестр файлов экспорта](../archive-export.json).

Итог: one-shot **17/20**, plan-execute **18/20**; известный usage **210 648**, сохранённый резерв неизвестного usage **390 000**, admission charge **600 648 / 1 000 000**. Резерв не является счётом провайдера. Все ошибки остаются в знаменателе 20. Из 123 model RPC сохранены 123 запроса и 119 полных ответов; у четырёх ошибочных вызовов полного ответа нет, usage одного из них известен.

Прерванный контроллером one-shot `HumanEval/145` учтён как FAIL без повторной генерации. [Исходный префикс журнала](../interrupted-journal-prefix.jsonl), [proof](../interruption-process-proof.json) и [receipt reconciliation](../reconcile-interruption-intent.json.applied.json) сохранены отдельно. Три административных события завершили учёт попытки, не вернули резерв и не создали модельный ответ.

Проверить архив из корня свежего клона без Docker и LLM. Manifest фиксирует
исторический source **`8b0a4bb`**; hashes нового structured-planning кода намеренно
отличаются. Подготовьте отдельный checkout, сохранив текущие файлы и оригинальный
`.humaneval-plus`:

```bash
git worktree add --detach ../project-a-humaneval-source 8b0a4bb

python3 -B docs/evidence/humaneval-plus/audit_pilot.py \
  --campaign docs/evidence/humaneval-plus/pilot \
  --source-root ../project-a-humaneval-source \
  --require-complete --output /tmp/humaneval-archive-audit.json
```

Commit должен присутствовать в истории клона, каталог worktree и output JSON
должны быть новыми. Сам аудит не обращается в сеть и читает кандидатов только
как данные. Не заменяйте frozen hashes текущими. Для нового Docker-прогона
сохранённого кода без LLM см. [методику и команды](../../../humaneval-plus.md):
`regrade_saved.py` также получает `--source-root ../project-a-humaneval-source`,
а Dockerfile и build context берутся из этого checkout. Не запускайте archived
candidate через Python на хосте.

Атрибуция: публичные условия задач происходят из OpenAI HumanEval и EvalPlus. Сохранены исходные [MIT notice](../licenses/HumanEval-MIT.txt) и [EvalPlus license](../licenses/EvalPlus-Apache-2.0.txt); это атрибуция включённых benchmark-материалов, не смена лицензии всего проекта.
