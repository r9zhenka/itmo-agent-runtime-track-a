# HumanEval/22@1: общий edge case с bool и int

Обе новые попытки успешно завершили generation и cleanup. Сохранённый официальный
EvalPlus grade: **base PASS (3/3), plus FAIL (checked 953/953)**, error — null.
Кандидаты и reference здесь не выполнялись, grading не повторялся, feedback
генератору не передавался. Исходные FAIL остаются без изменений.

| Policy | Handle | Model / tool calls |
|---|---|---|
| plan-execute | `d503566763344b96b8cde29ae90d132b` | 5 / 5 |
| plan-execute-v2 | `7837ba500e8d4ab3ba7502e2d3289ce5` | 6 / 6 |

Оба сохранённых `solution.py` байт-в-байт одинаковы, SHA256
`7e8683c749a91d9cb6cab7ad005a604a5a1491ef612715ff2fa464ad58cbc603`.
Bundle SHA256: `960656ceb36bea976724c601dd2cd1bafd18f49ef10e9a1da5a37ce60d9ee7a1`.
Хеш исходника совпадает с grade; result/candidate/grade сверены с journal.
Другие fingerprints, seq и SHA — в [provenance JSON](humaneval-22-static-analysis.json).

## Конкретное различие

Public prompt просит отфильтровать список Python-значений, оставив только integers.
Оба кандидата используют условие `isinstance(value, int)`. Pinned canonical
использует более узкое `type(x) == int`.

В Python `bool` является подклассом `int`: проверка через `isinstance` пропускает
`True` и `False`, а сравнение точного типа их исключает. Это статически объясняет
общую уязвимость решений к boolean-значениям; v2 в этой паре её не устранил.

В **`plus_input[2]` (третья запись)** аргумент `values` равен:

```python
[True, False, None, 0, -10, "test", [], {}, 3.14]
```

По ручному разбору исходника оба кандидата вернут **`[True, False, 0, -10]`**,
canonical — **`[0, -10]`**. Это **inferred counterexample**, без запуска функции
или reference. В трёх base inputs boolean-значений нет. Архив grader содержит
агрегатные статусы, поэтому этот конкретный per-input verdict не выдаётся за
отдельно наблюдённый официальный результат.

Данные — pinned HumanEval+ v0.1.10, SHA256
`42526ec0e7d5f3ee0b06d6ced98f8c8bae3d76519151bfb3d36f79010645bd7f`.

## Граница вывода

Условие «only integers» не формулирует явно exact-type правило и Python-нюанс
`bool` как подкласса `int`. Надёжный вывод здесь — **оба решения используют
subclass predicate и расходятся с проверяемым canonical exact-type predicate**.
Это конкретный крайний случай типов, отличный от границы предложения в HE91.
Разбор не устанавливает причину выбора модели и не доказывает сравнительного
превосходства policy; официальные результаты полной кампании учитываются отдельно.
