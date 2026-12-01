# Аудит трёх отклонений source guard и остановки кампании

Read-only аудит исходных scored-строк B2.2 repeat 2, B2.3 repeat 2 и B2.2 repeat 3
первоначальной, теперь остановленной кампании `cp3-20261201`. Кандидаты, workspace, source и чекеры не менялись;
повторного запуска модели или исполнения кандидатского кода не было. Выполнены
только чтение JSONL/событий и сравнение выходных байтов с исходным контрактом.

**Вывод:** во всех трёх случаях итоговый файл соответствует контракту и harness
завершился успешно. Поле `pass=false` вызвано нарушением заморозки source,
а не неверным итоговым ответом или ошибкой checker. В B2.2#3 есть промежуточная
ошибка shell-команды, после которой выполнение продолжилось; она не является
основанием финальной invalidation.
Эти наблюдения нельзя представлять как семантические ошибки модели или молча
переписывать в валидные PASS новой кампании.

## Исходные данные

- Сохранённый [raw baseline](aborted-gui-change/baseline.jsonl) и
  [events](aborted-gui-change/baseline.events.jsonl), выбор точной пары
  `(task, repeat)` с совпадающими session/run IDs ниже. Байты исходных файлов
  сохранены без изменения, оригинальные workspaces остаются в `results/`.
- [Reconciliation](aborted-gui-change/reconciliation.json) фиксирует остановку
  и полный новый эксперимент с другим campaign ID.
- Frozen commit: `2d13990fa9928a7e084d1b8b15c8f4934db7d12a`.
- Сохранённый [baseline manifest](aborted-gui-change/manifests/baseline.json).
- Контракт и data-only проверка: [baf/cases.py](../../../baf/cases.py).
- Место последующей invalidation: [scripts/benchmark.py](../../../scripts/benchmark.py).

Все три строки имеют `provider=live`, model
`deepseek-ai/DeepSeek-V4.1-Flash-1017`, `reason="ok"`, `error_kind=null`,
`usage_partial=false` и одинаковое дополнительное поле:

```text
manifest_error = Frozen source snapshot changed: client/desktop.py, client/presentation.py
```

## B2.2, repeat 2

Найти все Python-файлы, читающие `DB_URL` из окружения, игнорируя комментарии;
записать отсортированные относительные пути по одному в строке `answer.txt`.

Session: `672dea377b494b56aefb987aa3d0dca9`; run/trace: `6ddbad8f91dc4d239ceb75282ddba6e6`.
Workspace: `results/cp3/campaign-20261201/workspaces/baf-B2-2-e426804fee`.

Ожидаемое и фактическое содержимое совпадают после `strip()`, как требует checker:

```text
src/module_000.py
src/module_017.py
src/module_034.py
src/module_051.py
src/module_068.py
src/module_085.py
src/module_102.py
src/module_119.py
src/module_136.py
src/module_153.py
src/module_170.py
src/module_187.py
```

Фактический файл имеет дополнительный завершающий newline, разрешённый checker.
Финальное событие `seq=43`: `outcome=success`, 9 model calls, 8 tool calls,
29244 сообщённых токена. Все восемь tool results имеют `exit_code=0` и `error=null`.
Это не новая догадка по финальному тексту: данные файла проверены отдельно.

## B2.3, repeat 2

Найти реализацию `parse_date`, понимающую ISO 8601 и сохраняющую timezone;
записать относительный путь в `answer.txt`.

Session: `5e03371600744494aa3c483be597aef7`; run/trace: `bb60b605e33044dfa13d6f69bc94aecc`.
Workspace: `results/cp3/campaign-20261201/workspaces/baf-B2-3-fb0ad833da`.

Ожидается `current/dates.py`, фактически записано `current/dates.py\n`.
После `strip()` это точное совпадение. Финальное событие `seq=41`:
`outcome=success`, 7 model calls, 8 tool calls, 12477 сообщённых токенов.
Все восемь tool results имеют `exit_code=0` и `error=null`.

## B2.2, repeat 3

Контракт и ожидаемые 12 путей совпадают с B2.2 repeat 2 выше. Фактический файл
содержит те же 12 строк и завершающий newline; `strip()` равен ожидаемому значению.

Session: `ddce4c0630814325b69ee89d374eeb28`; run/trace: `9aa9089c72d349c5832df681659b58b2`.
Workspace: `results/cp3/campaign-20261201/workspaces/baf-B2-2-484683bdb1`.

Финальное событие `seq=73`: `outcome=success`, 11 model calls, 15 tool calls,
58 358 сообщённых токенов. Из 15 tool results 14 имеют exit 0/error null;
`seq=66` содержит exit 2, kind `command`, stderr:

```text
/bin/sh: 1: Syntax error: "(" unexpected
```

Это наблюдённая промежуточная ошибка команды, а не предположение о причине.
Последующий `seq=71` успешен и показывает содержимое answer.txt, 12 строк,
`SORTED_OK` и `EXISTS_OK`. Сам файл независимо прочитан как данные и совпадает
с контрактом. Исторические команды в аудите повторно не выполнялись.

## Почему строка при этом содержит pass=false и reason=ok

`run_case()` получает от data-only checker `pass=true, reason=ok` и учитывает
успешный финальный outcome. Позже runner перед записью вызывает
`verify_snapshot(manifest, root)`, затем должен привязать запись через
`attach_record()`. Если snapshot изменился, обработчик исключения устанавливает
`pass=false` и `manifest_error`, не заменяя ранее полученный `reason`.

Следовательно, `reason=ok` относится к проверке задачи до integrity gate;
`manifest_error` сообщает фактическое основание invalidation. Ошибка не требует
исправления семантического checker и не доказывает дефект решения DeepSeek.
Сам факт, что изменены GUI-файлы, не отменяет выбранное заранее правило заморозки.

Эти три строки не содержат binding fields frozen manifest, поскольку исключение
произошло до `attach_record()`. Финальный строгий анализатор должен отклонить их
как несвязанные наблюдения. Original pass/reason/manifest_error/usage/events
сохранены без изменения: эти строки не переписаны в модельные FAIL или валидные
PASS новой кампании. Файлы с решениями также не исправлялись.

## Принятое решение после аудита

[Reconciliation](aborted-gui-change/reconciliation.json) фиксирует
`status=aborted_source_integrity`. Все **17 строк** первоначальной кампании
сохранены: 14 с исходным pass=true и три guard-invalidated. Расход этой части
**248 580 токенов** сохранён в бюджете. **Все 17 исключены** из новой матрицы,
включая успешные: заново запускается полное сравнение из **351 попытки**, а не
выборочный повтор трёх отклонений.

Новый campaign ID — `cp3-20261201-frozen`. Изолированный read-only source worktree:
`/home/r9zhenka/Desktop/ai talent hub/agentic_course/.cp3-frozen-2d13990`.
Commit `2d13990fa9928a7e084d1b8b15c8f4934db7d12a` и source fingerprint
`e7d5074d63e1afe68e8607b8dff8d7dec7233639522756c202ed5fd11f7e51f1`
совпадают с исходным замороженным кодом. Изменения GUI в пользовательском рабочем
дереве отделены от измеряемых benchmark CLI/harness и не объявляются частью
измеренного UI. Config и manifests новой кампании содержат новый campaign ID.

Новый initial_charged=255337 включает 248580 прерванных scored-токенов и 6757
ручного pilot. Шесть уже полученных пилотов скопированы без изменения и считаются
controller отдельно: 85660 токенов, итого **340997** до новых scored-попыток.
Их нельзя подмешивать к качеству новых 351 наблюдения или удалять из общего
расхода. Новая матрица и победитель на момент обновления этой заметки ещё не
установлены. Аудит не требует изменения frozen source или семантического checker.

Кто именно внёс GUI-изменения, данным аудитом не устанавливалось. Основание
решения — зафиксированное расхождение snapshot и публичная reconciliation,
а не догадка о намерениях автора или о качестве модели.
