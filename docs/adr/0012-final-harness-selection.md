# 0012 — Итоговый выбор пары харнес + модель

Status: accepted selection, 2026-12-02. Supersedes deferred pair selection in ADR 0008;
ADR 0011 remains the accepted experiment design.

## Решение

Выбрана пара **custom-plan-execute + `deepseek-ai/DeepSeek-V4.1-Flash-1017`**
для текущего runtime и проверенного набора задач. Основание — полная кампания
**351/351 live attempts**, 39 задач × 3 повтора × 3 policy, и равномерный аудит
чекера B5.4. Это выбор по наблюдаемым результатам, а не доказательство причинного
превосходства алгоритма или лучшей LLM.

| Policy | Исходные PASS /117 | После аудита /117 | C1–C4 /12 | Reported tokens | Unknown usage runs | Duration median/p95,s (N) |
|---|---:|---:|---:|---:|---:|---|
| baseline |105|106|9|1363705|9|72.179 /236.841 (117)|
| plan-execute |114|114|12|1759716|2|110.150 /246.167 (117)|
| verify-final |102|102|11|3166810|15|150.362 /414.032 (114)|

[Исходная matrix](../evidence/cp3/final-campaign/original/matrix.md) сохраняет 321 PASS,
[исправленная](../evidence/cp3/final-campaign/corrected/corrected-matrix.md) — 322.
[Аудит](../evidence/cp3/final-campaign/corrected/audit.json) охватывает все 9 B5.4:
только baseline B5.4#2 меняется FAIL→PASS. Остальные 342 записи не переоценивались;
raw/events/manifests не изменены, новых LLM/Docker-вызовов при коррекции нет.
[Независимые проверки](../evidence/cp3/final-campaign/README.md) воспроизводят полноту
и обе версии счёта. Подробные [метрики](../evidence/cp3/final-campaign/final-metrics.md)
и [разбор](../evidence/cp3/final-campaign/full-review.md) дополняют это решение.

## Почему plan-execute

Plan-execute дал 114/117 (97.44%) против 106/117 baseline (90.60%) и 102/117
verify-final (87.18%). Все три повтора plan дали 38/39; все C1–C4 — 3/3.
Наблюдаемый компромисс: по сравнению с baseline больше reported tokens
(1.760M против 1.364M) и выше median duration (110.150 s против 72.179 s).
За этот фиксированный набор принимаем эту цену ради большего числа end-to-end
успехов. Более низкое reported usage baseline частично связано с ранними API
отказами; его нельзя принимать за точную сравнительную стоимость работы.

Альтернативы сохранены: baseline проще и не требует планирующего хода;
verify-final требует проверки перед финалом, но успешный tool может быть слабой
проверкой и в этой кампании не обеспечил лучший результат. У всех общий предел
16 model calls, configured run deadline 600 s и tool deadline ≤30 s. Plan/verify
расходуют тот же бюджет, model RPC/cleanup могут закончиться после run deadline.

## Базис и реальные отказы

Plan C2/C4 имеет `compatible_on_tested_tasks`: все участвующие B-группы и C
прошли. Для plan C1/C3, всех baseline и verify композиций статус
`basis_not_perfect`; B-результаты неидеальны даже там, где C проходит.
Контрпример «все B прошли, C упала» на этом наборе не наблюдался. Это описание
данных, не универсальное доказательство свойства базиса или независимости БАФ.

Все end-to-end FAIL сохранены, включая три внешних collector interruptions,
provider/API failures, timeout и step-limit. Semantically correct артефакт сам
по себе не заменяет успешный run: например, baseline B4.4#3 записал верный INI,
но исчерпал 16 model calls до финала. [Разбор](../evidence/cp3/final-campaign/full-review.md)
не приписывает алгоритму внешнюю ошибку и не превращает её в PASS.

## Происхождение и ограничения

Измеряемый commit `2d13990`, source fingerprint `e7d5074d…`, модель, fixtures,
чекеры, images/resources и configured parallel ≤3 зафиксированы до scored запусков.
Перед 100M stop budget guard снижал actual concurrency verify из-за headroom;
после 200M authorization запас восстановился. Остальная конфигурация зафиксирована;
это не обещает одинаковую доступность провайдера или фактический параллелизм. Политики
выполнялись последовательно; продолжение имело временной разрыв. Общий провайдер,
time-order, concurrency, бюджетное давление и неизвестный usage ограничивают
причинные выводы о качестве/скорости. Три повтора на фиксированных fixtures
не дают статистической значимости и не гарантируют перенос на другой проект.

Известные scored tokens 6290231 — нижняя граница, 26 usage-uncertain attempts.
Консервативная charge 110245813/200000000 не равна provider consumption. Стоп
при 100M и 288 наблюдениях сохранён исторически; явное разрешение 200M позволило
выполнить только 63 never-started слота без ретрая FAIL и обнуления резервов.
Для трёх восстановленных попыток клиентские timings неизвестны: verify N=114,
а не 117. Они не подменены серверным временем.

Матрица измеряла прежний frozen CLI с watch/retry до 900 s. Последующий MAIN client
fix и новый UI отдельно проверены, но их эффект не измерен этой кампанией.
[Архив candidate artifacts](../evidence/cp3/final-campaign/candidate-artifacts.md)
сохраняет текущие данные: 54 code attempts, 216 артефактов, 212 прочитаны и 4 отсутствуют.
Это не историческая аттестация байтов, которые видел grader.

## Последствия

[Deployment](../evidence/cp3/final-campaign/selected-policy-deployment.json)
подтверждён `2026-12-02T07:13:06Z`: на Ubuntu сохранён HARNESS_POLICY=plan-execute,
пересоздан только harness; source/images/model/лимиты совпадают с frozen manifest,
дополнительных generation requests 0. Секреты остались на VM. Это операционное
действие после измерений, не часть результата матрицы.

[ADR 0008](0008-evaluation.md) закрыт в части отложенного выбора; правила
replay/live provenance и независимой оценки сохраняются. [ADR 0011](0011-harness-comparison.md)
сохраняет заранее принятый дизайн. Дальнейшее изменение модели, limits или policies
требует новой проверки и не должно задним числом переписывать эту кампанию.
