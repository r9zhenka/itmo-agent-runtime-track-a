# HumanEval/91@1: статический разбор завершённой новой пары

Обе native попытки успешно завершили generation и cleanup, но получили
официальный **base PASS (6/6), plus FAIL (checked 1000/1000)**. Grader error — null.
Это новые slots full-cohort extension, не переиспользованные pilot outcomes.
Кандидаты, reference и checker в этом разборе не запускались; feedback генератору
не передавался, исходники и raw не менялись.

| Policy | Handle | Solution SHA256 |
|---|---|---|
| plan-execute | `f81e5b72e7fd46338520b64bd8eb6764` | `a91e478844e8648162291e52be02f86599dd2901dba3a48b0119d9d1ccef28f7` |
| plan-execute-v2 | `b0b7519354eb437d98439fa24763f425` | `3ba3bf8cc3f073d5f301ee682a36ca43f15c4ffeed348e545d7b8bcfa04da714` |

SHA `solution.py` совпадает с grade; bundle descriptor и его SHA проверены,
solution/grade записи совпали с journal. Полные fingerprints и event seq —
[provenance JSON](humaneval-91-static-analysis.json).

## Общий boundary mismatch

Задача считает предложения, начинающиеся со слова `I`; разделители — `.`, `?`, `!`.
V1 разбивает строку по разделителям, затем ищет `I` регулярным выражением,
допускающим конец строки сразу после буквы. V2 разбивает предложение на
whitespace tokens и сравнивает первый token с `I`.

В pinned canonical каждый trimmed фрагмент считается только при
`startswith("I ")` — после `I` обязателен ASCII space. Оба кандидата принимают
одиночный `I`, который эта проверка reference исключает. Различие реализаций:
V1 также допускает некоторые знаки пунктуации как границу слова; V2 требует
отдельный whitespace token. На рассматриваемом singleton mismatch общий.

## Конкретный контрпример — inferred

Аргумент **`"I"`** находится в **`plus_input[124]`** (125-я запись) и отсутствует
в base inputs. Это проверено сравнением JSON-данных pinned HumanEval+ v0.1.10,
SHA256 `42526ec0e7d5f3ee0b06d6ced98f8c8bae3d76519151bfb3d36f79010645bd7f`.

- V1: trimmed фрагмент — `I`, regex разрешает конец строки; inferred ответ **1**.
- V2: список words — единственный `I`; inferred ответ **1**.
- Canonical: `I` не начинается с `I `; inferred ответ **0**.

Это ручной вывод из control flow, а не новый запуск official checker. Архив grade
содержит агрегатный verdict без per-input flags; конкретный пример поэтому
помечен как inferred. Сохранённые официальные FAIL не изменяются.

## Ограничение интерпретации

Это другой boundary case, чем bracket/subsequence из HumanEval/132. Но и здесь
public prompt явно не определяет, считать ли одиночное слово `I` предложением.
Два примера в условии этот случай не разрешают. Поэтому корректная формулировка —
**расхождение с более узким правилом reference на границе однословного фрагмента**,
а не безусловно доказанная ошибка при любом прочтении public spec.

Планирование v2 не устранило это общее расхождение. Одна завершённая пара и
неоднозначная граница spec не доказывают превосходство какой-либо policy.
