# Полный обзор кампании ЧП3: 351 наблюдение

Собраны все **39 задач × 3 повтора × 3 policy = 351 попытка**, пропусков нет. Модель одна: `deepseek-ai/DeepSeek-V4.1-Flash-1017`. Это сравнение алгоритмических политик baseline, plan-execute и verify-final на одном endpoint.

Основные источники: [original matrix](corrected/original-matrix.json), [corrected matrix](corrected/corrected-matrix.json), [uniform correction audit](corrected/audit.json), [оригинальные raw/events и их SHA](original/archive-sha256.json). В этом обзоре модель, Docker grader и кандидаты повторно не запускались.

## Полнота, неизменность и завершение

Проверены все 351 уникальные `(pair, task, repeat)`, 351 соответствующий sidecar, непрерывные seq и session/run/trace bindings, наблюдаемая модель, event cursors и manifest fingerprints. Все **48 файлов** original archive побайтно совпадают с SHA256 в архивном индексе. Замороженные 96 source-файлов совпадают с manifest и не имеют write bits: commit `2d13990fa9928a7e084d1b8b15c8f4934db7d12a`, fingerprint `e7d5074d63e1afe68e8607b8dff8d7dec7233639522756c202ed5fd11f7e51f1`. Это проверка снимка и declarations, не remote attestation.

[Unit exit](unit-exit.json) фиксирует полный сбор, снятый lock и exit 1: controller закончил работу с сохранёнными scored failures; это не новый обрыв collector. systemd поэтому показывает failed, хотя coverage_complete=true. [Resource proof](resources.json), **2026-12-02T07:10:50.528391 UTC**: все 117 verify sessions closed, missing sid=0, running conversations=0, command containers=0, remote_mount helpers=0, mount guards=0, rclone mounts=0, remaining FUSE mounts пусты. Это snapshot после завершения.

## Один исправленный false negative, отдельные fingerprints

Исходный суммарный score **321/351** стал **322/351**. Равномерно проверены все девять B5.4; только **baseline B5.4#2** изменился FAIL→PASS: валидный capture с tail `EXIT_CODE=3` раньше не распознавался. **342 остальные записи равны исходным**, остальные восемь B5.4 сохранили pass/fail. Plan B5.4#3 остаётся FAIL (`healthy=false` вместо integer 2), verify B5.4#2 остаётся FAIL из-за API timeout. Других promotions нет.

Новый score revision `cp3-probe-tail-status-v1`, evaluation fingerprint `b96805ae6e12b1ea8f17f83691d03cf196c7acaf90ed9994fb3a1db194dd6433`. Изначальный collector checker fingerprint `d08614292572f22bd4f1fa1c8827d6fc761e40f3dc252f3decf4cbe25347ca5f` сохранён; новое значение не выдаётся за исполнявшийся во время сбора checker. Audit сохраняет old verdicts, input/event/artifact hashes и сообщает model_calls=0, docker_calls=0. Текущие bounded artifact snapshots не аттестуют исторические bytes, если их SHA тогда не сохранялся.

## Сравнение полных 117 попыток

| Policy | Original → corrected PASS | Corrected rate | Known tokens | Unknown usage attempts | Duration N | Median / p95, s | PASS по повторам | σ rate, pp |
|---|---:|---:|---:|---:|---:|---|---|---:|
| baseline | 105 → 106 / 117 | 90.60% | 1363705 | 9 | 117 | 72.179 / 236.841 | 36/35/35 из 39 | 1.209 |
| plan-execute | 114 → 114 / 117 | 97.44% | 1759716 | 2 | 117 | 110.150 / 246.167 | 38/38/38 из 39 | 0.000 |
| verify-final | 102 → 102 / 117 | 87.18% | 3166810 | 15 | 114 | 150.362 / 414.032 | 34/35/33 из 39 | 2.094 |

Tokens — нижние границы сообщённого usage: всего **6290231**, для **26 attempts** usage неполон/неизвестен. Это не окончательный счёт провайдера. σ — population standard deviation трёх полных per-repeat pass rates; p95 времени — nearest rank по доступным индивидуальным duration. Это описательный разброс и percentile, не 95% confidence interval.

У verify N=114: у трёх восстановленных cancellations клиентские duration неизвестны. Они остаются в denominator качества, равном 117, но не получают выдуманные времена. Два watch timeout по 900 s остаются в timing: максимум verify **902329.996 ms** не заменялся коротким server duration. Нулевой σ у plan не означает одинаковых результатов: каждый повтор имеет 38 PASS, но неудачи относятся к разным задачам.

## B1–B9 и C1–C4

Каждый B1–B8 включает три курсовых варианта и свой .4, по три повтора: 12 observations. B9 имеет три собственных варианта, всего 9. Каждый композит — 3 попытки.

| Группа | baseline | plan-execute | verify-final |
|---|---:|---:|---:|
| B1 | 12/12 | 12/12 | 12/12 |
| B2 | 12/12 | 12/12 | 11/12 |
| B3 | 12/12 | 12/12 | 9/12 |
| B4 | 11/12 | 11/12 | 7/12 |
| B5 | 12/12 | 11/12 | 11/12 |
| B6 | 11/12 | 11/12 | 9/12 |
| B7 | 6/12 | 12/12 | 12/12 |
| B8 | 12/12 | 12/12 | 11/12 |
| B9 | 9/9 | 9/9 | 9/9 |
| C1 | 2/3 | 3/3 | 3/3 |
| C2 | 3/3 | 3/3 | 2/3 |
| C3 | 1/3 | 3/3 | 3/3 |
| C4 | 3/3 | 3/3 | 3/3 |

## Все 15 verify-final FAIL

Исходные sidecars содержат **102 success, 10 error, 3 cancelled и 2 без полученного terminal**. Raw kinds: model=9 (5 API timeout, 4 API transport), timeout=3 (1 командный, 2 watch), transport=3 (collector cancellations). Все 15 failures имеют usage_partial=true; known usage этих failures — 351120 tokens. У B4.2#3/B4.3#1 модель ещё не наблюдалась; model=null не заменяется предположением о фактически обслужившей запрос модели.

| Task#repeat | Исходный отказ | Состояние/отдельное подтверждение |
|---|---|---|
| B2.2#1 | RunCommand timeout | Все 5 responses получены; пятый command превысил 30 s, answer отсутствует |
| B3.2#3 | Collector loss → server cancelled | Реальная оплаченная попытка сохранена; время клиента неизвестно |
| B3.3#1 | Collector loss → server cancelled | Исторический repeat label неизвестен; новый bookkeeping label отмечен |
| B3.3#2 | Collector loss → server cancelled | То же; ни один FAIL не заменён повторным запуском |
| B4.1#3 | Watch900 timeout | В original sidecar нет terminal37; отдельный server extra: API transport |
| B4.2#1 | API transport | Terminal получен; отдельная cleanup error unmount |
| B4.2#2 | Watch900 timeout | В original sidecar нет terminal58; отдельный server extra: API transport |
| B4.2#3 | API transport | Первый model response не получен, known usage 0 |
| B4.3#1 | API transport | Первый model response не получен, known usage 0 |
| B6.2#2 | API timeout | Реализация есть; уже выполненный Docker grader 7/7; final error сохраняется |
| B6.2#3 | API timeout | Реализация есть; grader 7/7, successful verify tools; final error |
| B6.3#3 | API timeout | Реализация есть; grader 7/7, successful verify tool; final error |
| B8.2#3 | API timeout | answer корректен; наблюдаемая самопроверка ошибочна и маскирует inner exit1 |
| B5.4#2 | API timeout | Typed answer и probe capture корректны; runtime FAIL не повышен коррекцией |
| C2#1 | API transport | Ответ не создан, все 6 inputs сохранены; неправильная агрегация не наблюдалась |

Первые 12 разобраны в [partial verify audit](../verify-audit-partial.md); новые три — [B8.2](verify-b82-timeout.md), [B5.4](verify-b54-timeout.md), [C2](verify-c2-transport.md). Точные session/run, seq, hashes и durations находятся в этих трассах.

Три collector cancellations — внешний сбой сбора; их нельзя объявлять ошибкой решения модели или удалять из score. Для двух B3.3 сохранена неопределённость исторической привязки repeat; перестановка двух FAIL не меняет task-level score/расход, но не даёт строгого paired анализа времени и стоимости. [Recovery evidence](../collector-interruption/README.md) сохраняет оригинальные SSE и происхождение derived rows.

У двух watch gaps сервер уже закончил run ошибкой API, а старый CLI повторял чтение через недоступный SSH-forward до 900 s. Server extras сохранены отдельно, исходные timeout/latency не подменены. Cleanup errors verify ровно 3: B4.1#3, B4.2#1/#2. [Watch audit](../collector-interruption/collector-hang-draft.md). MAIN fix последующего клиента не входил в измеренный frozen код.

110 из 117 verify attempts имеют хотя бы один observed model response в phase=verify; все 102 PASS среди них. Успешный outer tool status не доказывает содержательную проверку: B8.2#3 показывает ошибочное исключение D102/D103 при правильном ответе, внутренний AssertionError и outer exit 0. У трёх отменённых runs gate тоже уже был выполнен; конкретного бесконечного сбоя state machine не найдено. Почему модель продолжала tools и что ответила бы после пропавшего API request, не восстанавливается из metadata.

## Что реально проверил независимый Docker grader

| Policy | Code attempts всего | Дошли до Docker grader | Passed / run input groups | Все группы прошли |
|---|---:|---:|---:|---:|
| baseline | 18 | 15 | 119 / 119 | 15 / 15 |
| plan-execute | 18 | 18 | 152 / 159 | 17 / 18 |
| verify-final | 18 | 18 | 159 / 159 | 18 / 18 |
| Всего | 54 | 51 | 430 / 437 | 50 / 51 |

Baseline C1#1 остановлен предварительным observation gate (outer command exit 127 несмотря на видимое unittest OK); C3#2/#3 не имеют реализации и не дошли до function grader. Plan B6.2#1 оставил исходный stub и прошёл 0/7. Verify C1 и C3 имеют все три повтора успешно проверенными: 6 input groups на C1 и 17 на C3. У остальных B6 групп — отдельные независимые inputs.

У baseline B6.3#2 и трёх verify B6 timeouts скрытые inputs прошли, но отсутствует обязательный успешный финал агента: FAIL сохраняется. Проверки фиксированы и конечны; 159/159 не означает корректность любого возможного кандидата на всех входах. Grader не повторялся ради этого обзора, новые source SHA не приписываются историческому grader задним числом.

## Базис: совместимость на наблюдениях, не доказательство

| Композит | Заявленное разложение | baseline status | plan-execute status | verify-final status |
|---|---|---|---|---|
| C1 | B2 + B1 + B7 + B4 + B5 | basis_not_perfect | basis_not_perfect | basis_not_perfect |
| C2 | B2 + B8 + B7 + B3 | basis_not_perfect | compatible_on_tested_tasks | basis_not_perfect |
| C3 | B1 + B6 + B5 + B4 | basis_not_perfect | basis_not_perfect | basis_not_perfect |
| C4 | B2 + B8 + B7 + B9 + B3 | basis_not_perfect | compatible_on_tested_tasks | basis_not_perfect |

`basis_not_perfect` означает, что хотя бы один исходный тест соответствующих B-групп имеет FAIL; предпосылка «весь базис проходит» не выполнена. Даже успешный композит тогда не доказывает достаточность базиса. У plan C2 и C4 все соответствующие B-группы и 3 composite repeats прошли: `compatible_on_tested_tasks` фиксирует эту совместимость. `observed_counterexample` в финальной матрице нет.

Это не доказательство универсальной импликации: конечные fixtures, всего 3 повтора, одна модель, разные задачи базиса/композитов и присутствующие API/infra failures. Успех базиса не измерен как независимая вероятность; вероятности не перемножаются. У plan B4/B5/B6 есть свои неудачи при всех 12 composite PASS, что также не даёт права объявлять их ненужными. Причины наблюдений обосновываются конкретными трассами, а не одной ячейкой таблицы.

## Выбор plan-execute и пределы сравнения

**Plan-execute выбран по наблюдаемой успешности 114/117**, большей среди трёх полных серий, и успешности всех C1–C4. Baseline быстрее и имеет меньший reported usage, поэтому выбор — практический компромисс этого исследования. Plan не объявляется причинно или универсально превосходящим алгоритмом.

Сопоставимость поддерживают одинаковые fixtures, исходный код, одна модель, лимиты 16 model calls / 2048 output tokens / 600 s run / 30 s tool, configured max concurrency = 3, общие image IDs и resource profile. Это настроенный максимум, а не одинаковая фактическая параллельность. Но остаются явные confounds:

- Policy запускались последовательно в разных временных окнах, без рандомизации; API transport/timeout частота различается. Группы baseline B7 содержат 6 API failures, поэтому их нельзя трактовать как чистую слабость reasoning.
- Verify пережил остановку collector, восстановление 3 реальных FAIL и 100M budget stop; оставшиеся 63 начались только после явного разрешения 200M. Старые attempts и резервы сохранены, выборочных retries не было. Контроллер допуска эксперимента изменился отдельно от frozen benchmark/harness.
- Фактическая параллельность менялась: перед остановкой verify на лимите 100 млн scheduling guard уменьшал actual concurrency при нехватке бюджетного headroom. После разрешения 200 млн запас восстановился; configured max остался равен 3. Это отдельный budget/temporal confound. Общая нагрузка провайдера/сети/VM также могла влиять на API ошибки и время; одинаковые declarations среды не делают нагрузку постоянной. Счётчик calls общий для всех фаз, поэтому планирование/проверка расходуют часть тех же 16 вызовов.
- Эффорт endpoint не установлен как AA Max; одна model ID не является межмодельным сравнением. Reported tokens при неизвестном usage не равны точной финансовой стоимости.
- Post-hoc исправление одного parser defect явно отделено от original matrix и применено равномерно ко всем 9 B5.4. Оно не расширяет вывод на неисследованные задачи и не снимает runtime failures.

Никаких новых утверждений о GitHub CI или дополнительных PASS этот обзор не создаёт. Обновление итогового report/ADR выполняется отдельно на этих проверенных original/corrected данных.
