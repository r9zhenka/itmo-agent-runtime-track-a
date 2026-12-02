# Завершённый plan-execute: аудит 117 наблюдений

**Исходный результат: 114 PASS / 3 FAIL из 117** в новой кампании
`cp3-20261201-frozen`. Это завершение второй policy, а не полная матрица трёх
пар. Raw scores сохранены; post-hoc переоценка на всех 351 наблюдении в этом
аудите не выполнялась. Модель, Docker и кандидатский код повторно не запускались.

## Источники, bindings и source guard

Policy `plan-execute`, модель `deepseek-ai/DeepSeek-V4.1-Flash-1017`, provider live.
Frozen commit `2d13990fa9928a7e084d1b8b15c8f4934db7d12a`.
Source fingerprint: `e7d5074d63e1afe68e8607b8dff8d7dec7233639522756c202ed5fd11f7e51f1`.
Plan manifest fingerprint: `c35dc1bd32cd4cd7b4dbf9402b596f9798ae6c91e3e72dc646259b2f7cf3951c`.

Корень чтения:
`/home/r9zhenka/Desktop/ai talent hub/agentic_course/.cp3-frozen-2d13990`.
Raw и sidecars: `results/cp3/campaign-20261201-frozen/plan-execute.jsonl` и
`plan-execute.events.jsonl`; manifest — `manifests/plan-execute.json` там же.

- Raw SHA256: `95f9e8340ff2b96d0fc258f7225fcb2738eb6a63bca96492d97ce4d95f796ab3`.
- Event sidecar SHA256: `cd7b7022feca85281f6e1753ce6db056dafd3c39f806333e7868940c15583557`.
- Проверены все 117 уникальных `(task, repeat)` и все 117 соответствующих sidecars:
  session/run/trace, непрерывные seq, единственный terminal result, model provenance
  и tokens финала согласованы с raw.
- Во всех строках source/fixture/checker/environment/manifest fingerprints
  совпадают с замороженным plan manifest. Manifest errors — **0**, errors archive —
  **0**, cleanup errors — **0**.
- Все 96 source-файлов manifest совпали по SHA256 с frozen snapshot и не имеют
  битов записи. Это проверка доступного снимка, не удалённая криптографическая
  аттестация или защита от администратора.

Все 117 попыток получили наблюдаемый первый ответ в фазе plan и ровно одну
такую фазу; остальные ответы отмечены execute. Это подтверждает прохождение
заявленных стадий на уровне метаданных. Текста плана в sidecar нет: оценить
его качество или приписать ему причинную роль по этим данным нельзя.

## Сводка трёх неудач

| Task#repeat | Последний финал | API / содержательная причина | Calls / responses | Tools | Known tokens | Hidden grader |
|---|---|---|---|---:|---:|---|
| B4.2#2 | seq39 error | model / transport | 6 / 5 | 8 | 8595 | Не применяется к rename |
| B6.2#1 | seq17 error | model / timeout | 4 / 3 | 3 | 3663 | Docker 0/7; остался stub |
| B5.4#3 | seq23 success | healthy=false вместо integer 2; frozen parser отклонил observation первым | 5 / 5 | 4 | 8105 | Data-only checker |

Таким образом, две неудачи — API failures, одна — конкретная содержательная
ошибка итогового файла. Нельзя свести все три к внешнему провайдеру или объявить
все три ошибками reasoning модели. Точная причина API transport/timeout внутри
сети/провайдера не установлена.

## B4.2#2: rename выполнен, финальный API response потерян

Session `db5a0caad00146ff817220e3dec9db96`, run/trace
`136571f80b16432daf5a331cf296c2ff`.

- Seq2 — plan; seq3, 12, 25, 30 — полученные execute responses.
- Seq29 показывает новые compute_total occurrences и отсутствие старых matches.
- Seq34: RunCommand exit0/error=null, stdout unittest-exit:0, stderr полный
  Ran 2 tests ... OK. Seq38: main выводит 3 и main-exit:0, outer exit0.
- Затем шестой model call не дал ответа; seq39 outcome error, kind model,
  category transport, usage_complete=false. Все восемь инструментов до этого
  завершились успешно.

Отдельное чтение main.py, totals.py, test_totals.py подтвердило **точное** ожидаемое
переименование calc_total → compute_total в исходных bytes fixtures. Эта запись
не указывает на неверный rename. Но успешный артефакт и тесты не снимают обязательное
условие успешного финала агента, поэтому FAIL сохраняется.

Runner generation_ms=117349.734, duration_ms=118647.981; серверный финал
116201.349 ms. Cleanup error отсутствует. Usage 8595 — нижняя граница, поскольку
последний API call не сообщил расход. Hidden function grader для B4.2 не нужен.

## B6.2#1: timeout до реализации, Docker проверил исходный stub

Session `f02077369e6c4484b3c413b733972026`, run/trace
`70b0b72d487a439a977a683c9afddcf5`.

- Seq2 — plan; seq3 и 12 — execute responses.
- Seq7: RunCommand показывает task.md/specification aggregate_logs.
- Seq11: RunCommand показывает исходный solution.py с raise NotImplementedError.
- Seq16: ReadFile читает public examples; три tools успешны, WriteFile отсутствует.
- Четвёртый model call завершился timeout; seq17 outcome error, usage_complete=false.

Фактический solution.py остаётся побайтно равен исходному fixture: **57 bytes**,
SHA256 `118d79913603c93f0a21f20b076c7837b2d2e56d6ed3f57e1ae1a08f8145bbf9`:

```python
def aggregate_logs(lines):
    raise NotImplementedError
```

После освобождения сессии runner **уже запустил** независимый Docker grader:
checks_run=7, checks_total=7, checks_passed=0, check_ms=4467.725.
Все семь named inputs empty, invalid, unordered, messages, calendar, strict_format,
year_boundary имеют reason execution: command. Это результаты оценки оставшегося
stub, а не доказательство неверного готового алгоритма агрегации. В сохранённой
raw-строке нет отдельных traceback grader; точную exception по одному reason
execution: command не реконструируем. Исходник со своим raise виден как данные.

Runner generation_ms=144918.602, duration_ms=150205.528; серверный финал
143628.517 ms. Известные токены 581 + 1213 + 1869 = 3663; usage_partial=true.
FAIL подтверждён и терминальным API error, и непригодным незавершённым артефактом;
API сбой произошёл до получения реализации. Нового исполнения в этом аудите нет.

## B5.4#3: правильный probe, неправильный тип/значение healthy

Подробный разбор с IDs, артефактами и hashes —
[plan-probe-trace-draft.md](plan-probe-trace-draft.md).
Проба сообщила healthy=2, а actual answer содержит healthy=false. Final seq23
сам объясняет подмену счётчика логическим overall status. Все API responses и
четыре tools успешны; runtime/provider/cleanup errors отсутствуют.

Frozen reason Probe exit and streams were not observed срабатывает раньше
проверки answer из-за другого wrapper (`---PROBE---`/`---EXIT:3---` после listing).
Но это не false negative overall verdict: даже при принятом observation точная
JSON-проверка обязана отклонить bool false вместо integer 2. В отличие от
[baseline false negative](tool-observation-trace-draft.md), здесь FAIL сохраняется;
нет оснований расширять grammar ради снятия содержательной ошибки.

## Usage, cleanup и code grading по всей policy

Из 117 attempts все имеют хотя бы один live response: model=null — **0**.
Usage_partial=true только у двух API failures. Сообщённый usage всей policy —
**1 759 716 токенов**, нижняя граница биллинга; из них у двух API failures известно
**12 258** токенов. Неизвестный расход проблемных запросов не равен нулю.
Все остальные attempts имеют usage_partial=false. Cleanup/manifest/archive errors
не записаны; это отсутствие таких ошибок в этих наблюдениях, а не универсальная
гарантия очистки любого отказа.

Все **18 code-task attempts** B6.1–B6.4/C1/C3 × три повтора дошли до Docker grader.
Checks_run=159, checks_passed суммарно=152. **17/18** прошли все свои inputs;
единственный 0/7 — B6.2#1 с исходным stub. Следовательно, неверно говорить,
что timeout-кандидат не оценивался или что все hidden grading этой policy прошли.
Для остальных 99 файловых/логических попыток function grader не применяется.

Все **12 составных attempts C1–C4 × три повтора** имеют исходный PASS, включая
три C3 и три C4. Это наблюдение полного набора composites на этой policy;
оно не доказывает универсальное свойство базиса, особенно при отдельной ошибке
B5.4. Сравнение с baseline требует матрицы всех пар и учёта разных API failures
и нагрузки провайдера, а не причинного вывода по разнице одного общего процента.

## Что не меняется после этого аудита

Исходный score plan-execute остаётся **114/117**. Известная baseline-коррекция
не даёт права изменять plan B5.4#3. Равномерный post-hoc audit всех девяти B5.4
выполняется отдельно после 351 наблюдения; в рамках этой заметки он не запускался.
Raw, artifacts и frozen source не переписывались, новых ответов модели и новых
скрытых тестов не получено. [Baseline audit](baseline-audit.md) остаётся отдельным
документом завершённой первой policy. Окончательный победитель определяется
после полного сравнения, а не этим аудитом.
