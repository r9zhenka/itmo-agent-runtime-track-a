# Сравнение planning v1 и v2

**PARTIAL**. Сохранённые результаты; без повторной генерации или проверки кода.

|Набор|Проверено / запланировано|Ещё не начато|v1 strict / planned|v2 strict / planned|
|---|---:|---:|---:|---:|
|HumanEval+|328/328|0|154/164|146/164|
|BAF|176/234|58|84/117|86/117|

Strict PASS = успешная генерация + cleanup + PASS независимого checker сохранённого кандидата. Base/Plus ниже относятся к сохранённому коду; правильный файл при runtime FAIL не становится strict PASS. Неполная выборка сохраняет знаменатель и unresolved, без вывода о преимуществе. В частичном BAF числители strict / planned — нижние границы подтверждённых PASS по запланированным попыткам, а не accuracy на меньшем числе уже наблюдённых. Base/Plus — наборы HumanEval; для BAF используется собственный checker, а внутренние aliases base/plus не являются дополнительными независимыми проверками.

## Качество и парные исходы

|Набор|Политика|Strict|Checker (HE: Plus)|HE Base|Unresolved strict|
|---|---|---:|---:|---:|---:|
|humaneval|plan-execute|154/164|155/164|161/164|0|
|humaneval|plan-execute-v2|146/164|151/164|159/164|0|
|baf|plan-execute|84/117|86/117|—|29|
|baf|plan-execute-v2|86/117|86/117|—|29|


humaneval, strict: обе PASS 145; обе FAIL 9; только v1 PASS 9; только v2 PASS 1; unresolved пар 0.

humaneval, checker: обе PASS 151; обе FAIL 9; только v1 PASS 4; только v2 PASS 0; unresolved пар 0.

baf, strict: обе PASS 84; обе FAIL 2; только v1 PASS 0; только v2 PASS 2; unresolved пар 29.

baf, checker: обе PASS 86; обе FAIL 2; только v1 PASS 0; только v2 PASS 0; unresolved пар 29.

## Токены и RPC

|Набор|Известные токены|Held|Admission charge / limit|RPC|Settled incomplete|Active unsettlement|
|---|---:|---:|---:|---:|---:|---:|
|humaneval|4,915,919|520,000|5,435,919/6,000,000|1925|4|0|
|baf|4,255,350|780,000|5,035,350/9,000,000|1342|6|0|

Общий funding charge: 10,471,269/15,000,000; известное usage 9,171,269, held 1,300,000. Объединяется только бюджет, не качество HE и BAF. Held не является доказанным счётом провайдера; известное partial usage может перекрываться с резервом, оно не прибавляется повторно.

## Время и стоимость по фазам

Collector duration: подготовка workspace/runtime, генерация/model/tools, синхронные transcripts, runtime cleanup и сохранение snapshot/events/plan. Без независимого grading, campaign.finish, summary и batch cleanup; это не terminal duration Harness и не model-only latency. Все finished исходы, median и nearest-rank p95; отсутствующее время не заменяется нулём. Фазы/эпохи не объединяются в speed ratio. Длительности ошибок HTTP 503 не характеризуют скорость решения задач; их N и фаза показаны отдельно.

|Фаза|Политика|N времени / неизвестно|Median, s|p95, s|Known tokens|Held|Charge|RPC|
|---|---|---:|---:|---:|---:|---:|---:|---:|
|HE_historical_pilot|plan-execute|20 / 0|39.543|69.779|195,247|0|195,247|100|
|HE_historical_pilot|plan-execute-v2|20 / 0|44.616|90.218|414,971|0|414,971|132|
|HE_native_pre_quiescent|plan-execute|19 / 0|72.557|179.343|205,349|130,000|335,349|101|
|HE_native_pre_quiescent|plan-execute-v2|19 / 0|83.254|213.176|319,356|390,000|709,356|114|
|HE_native_post_quiescent|plan-execute|125 / 0|41.651|93.114|1,257,833|0|1,257,833|659|
|HE_native_post_quiescent|plan-execute-v2|125 / 0|48.957|95.210|2,523,163|0|2,523,163|819|
|BAF_historical_pilot|plan-execute|36 / 0|64.222|124.254|575,116|130,000|705,116|229|
|BAF_historical_pilot|plan-execute-v2|36 / 0|97.291|224.707|1,640,732|0|1,640,732|369|
|BAF_original_stop100|plan-execute|50 / 0|54.714|109.224|602,160|130,000|732,160|301|
|BAF_original_stop100|plan-execute-v2|50 / 0|81.851|114.559|1,437,342|0|1,437,342|439|
|BAF_recovery_VM_epoch|plan-execute|2 / 0|3.831|4.338|0|260,000|260,000|2|
|BAF_recovery_VM_epoch|plan-execute-v2|2 / 0|3.839|3.877|0|260,000|260,000|2|

Recovery N времени v1 / v2 = 2 / 2: все эти наблюдения завершились HTTP 503, поэтому их нельзя интерпретировать как latency успешного решения.

В BAF таблице 0/3 означает ноль подтверждённых PASS из трёх запланированных; колонка unresolved отличает незапущенные попытки от FAIL. HTTP 503 в recovery относится к операционным FAIL, а не к доказанным ошибкам сгенерированного кода; их точное число и удержанные резервы сохранены выше и в JSON.

## BAF: все 39 задач × 3 повтора

|Задача|v1 strict / 3|v1 checker / 3|v2 strict / 3|v2 checker / 3|Unresolved strict v1 / v2|
|---|---:|---:|---:|---:|---:|
|B1.1|0/3|0/3|0/3|0/3|3 / 3|
|B1.2|0/3|0/3|0/3|0/3|3 / 3|
|B1.3|3/3|3/3|3/3|3/3|0 / 0|
|B1.4|3/3|3/3|3/3|3/3|0 / 0|
|B2.1|0/3|0/3|0/3|0/3|3 / 3|
|B2.2|0/3|0/3|0/3|0/3|3 / 3|
|B2.3|3/3|3/3|3/3|3/3|0 / 0|
|B2.4|3/3|3/3|3/3|3/3|0 / 0|
|B3.1|3/3|3/3|3/3|3/3|0 / 0|
|B3.2|0/3|0/3|0/3|0/3|3 / 3|
|B3.3|3/3|3/3|3/3|3/3|0 / 0|
|B3.4|3/3|3/3|3/3|3/3|0 / 0|
|B4.1|3/3|3/3|3/3|3/3|0 / 0|
|B4.2|3/3|3/3|3/3|3/3|0 / 0|
|B4.3|3/3|3/3|3/3|3/3|0 / 0|
|B4.4|0/3|0/3|0/3|0/3|3 / 3|
|B5.1|0/3|0/3|0/3|0/3|3 / 3|
|B5.2|0/3|0/3|0/3|0/3|3 / 3|
|B5.3|3/3|3/3|3/3|3/3|0 / 0|
|B5.4|0/3|0/3|0/3|0/3|2 / 2|
|B6.1|3/3|3/3|3/3|3/3|0 / 0|
|B6.2|3/3|3/3|3/3|3/3|0 / 0|
|B6.3|3/3|3/3|3/3|3/3|0 / 0|
|B6.4|3/3|3/3|3/3|3/3|0 / 0|
|B7.1|3/3|3/3|3/3|3/3|0 / 0|
|B7.2|3/3|3/3|3/3|3/3|0 / 0|
|B7.3|3/3|3/3|3/3|3/3|0 / 0|
|B7.4|3/3|3/3|3/3|3/3|0 / 0|
|B8.1|3/3|3/3|3/3|3/3|0 / 0|
|B8.2|3/3|3/3|3/3|3/3|0 / 0|
|B8.3|1/3|2/3|2/3|2/3|0 / 0|
|B8.4|3/3|3/3|3/3|3/3|0 / 0|
|B9.1|0/3|0/3|0/3|0/3|3 / 3|
|B9.2|3/3|3/3|3/3|3/3|0 / 0|
|B9.3|3/3|3/3|3/3|3/3|0 / 0|
|C1|3/3|3/3|3/3|3/3|0 / 0|
|C2|3/3|3/3|3/3|3/3|0 / 0|
|C3|2/3|3/3|3/3|3/3|0 / 0|
|C4|3/3|3/3|3/3|3/3|0 / 0|

<details><summary>HumanEval+: все 164 задачи, один кандидат на политику</summary>

|Задача|v1 strict|v1 Base / Plus|v2 strict|v2 Base / Plus|
|---|---|---|---|---|
|HumanEval/0|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/1|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/2|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/3|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/4|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/5|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/6|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/7|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/8|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/9|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/10|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/11|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/12|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/13|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/14|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/15|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/16|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/17|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/18|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/19|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/20|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/21|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/22|FAIL|PASS / FAIL|FAIL|PASS / FAIL|
|HumanEval/23|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/24|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/25|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/26|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/27|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/28|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/29|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/30|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/31|PASS|PASS / PASS|FAIL|PASS / PASS|
|HumanEval/32|FAIL|FAIL / FAIL|FAIL|FAIL / FAIL|
|HumanEval/33|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/34|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/35|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/36|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/37|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/38|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/39|PASS|PASS / PASS|FAIL|PASS / PASS|
|HumanEval/40|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/41|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/42|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/43|PASS|PASS / PASS|FAIL|FAIL / FAIL|
|HumanEval/44|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/45|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/46|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/47|PASS|PASS / PASS|FAIL|FAIL / FAIL|
|HumanEval/48|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/49|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/50|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/51|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/52|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/53|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/54|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/55|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/56|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/57|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/58|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/59|PASS|PASS / PASS|FAIL|PASS / PASS|
|HumanEval/60|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/61|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/62|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/63|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/64|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/65|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/66|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/67|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/68|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/69|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/70|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/71|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/72|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/73|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/74|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/75|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/76|PASS|PASS / PASS|FAIL|PASS / FAIL|
|HumanEval/77|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/78|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/79|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/80|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/81|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/82|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/83|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/84|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/85|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/86|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/87|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/88|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/89|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/90|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/91|FAIL|PASS / FAIL|FAIL|PASS / FAIL|
|HumanEval/92|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/93|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/94|PASS|PASS / PASS|FAIL|PASS / PASS|
|HumanEval/95|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/96|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/97|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/98|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/99|FAIL|PASS / FAIL|FAIL|PASS / FAIL|
|HumanEval/100|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/101|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/102|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/103|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/104|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/105|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/106|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/107|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/108|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/109|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/110|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/111|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/112|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/113|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/114|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/115|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/116|FAIL|FAIL / FAIL|FAIL|FAIL / FAIL|
|HumanEval/117|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/118|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/119|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/120|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/121|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/122|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/123|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/124|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/125|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/126|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/127|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/128|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/129|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/130|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/131|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/132|FAIL|PASS / FAIL|FAIL|PASS / FAIL|
|HumanEval/133|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/134|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/135|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/136|PASS|PASS / PASS|FAIL|PASS / PASS|
|HumanEval/137|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/138|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/139|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/140|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/141|FAIL|PASS / FAIL|FAIL|PASS / FAIL|
|HumanEval/142|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/143|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/144|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/145|FAIL|FAIL / FAIL|FAIL|FAIL / FAIL|
|HumanEval/146|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/147|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/148|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/149|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/150|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/151|FAIL|PASS / FAIL|FAIL|PASS / FAIL|
|HumanEval/152|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/153|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/154|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/155|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/156|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/157|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/158|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/159|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/160|FAIL|PASS / PASS|PASS|PASS / PASS|
|HumanEval/161|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/162|PASS|PASS / PASS|PASS|PASS / PASS|
|HumanEval/163|PASS|PASS / PASS|FAIL|PASS / FAIL|

</details>

## Ошибки и ограничения

|Набор / фаза|Политика|Класс|Terminal kind / category / finish_reason|Попыток|
|---|---|---|---|---:|
|humaneval / HE_historical_pilot|plan-execute|checker_failure|None / None / None|1|
|humaneval / HE_historical_pilot|plan-execute-v2|checker_failure|None / None / None|1|
|humaneval / HE_historical_pilot|plan-execute|runtime_failure|model / finish_reason / length|1|
|humaneval / HE_historical_pilot|plan-execute-v2|runtime_failure|model / finish_reason / length|1|
|humaneval / HE_native|plan-execute|checker_failure|None / None / None|5|
|humaneval / HE_native|plan-execute-v2|checker_failure|None / None / None|8|
|humaneval / HE_native|plan-execute-v2|runtime_failure|model / transport / None|1|
|humaneval / HE_native|plan-execute-v2|runtime_failure|model / timeout / None|1|
|humaneval / HE_native|plan-execute|runtime_failure|model / timeout / None|1|
|humaneval / HE_native|plan-execute-v2|runtime_failure_with_checker_pass|transport / None / None|1|
|humaneval / HE_native|plan-execute|runtime_failure_with_checker_pass|timeout / None / None|1|
|humaneval / HE_native|plan-execute|runtime_failure|model / finish_reason / length|1|
|humaneval / HE_native|plan-execute-v2|runtime_failure|step_limit / None / None|1|
|humaneval / HE_native|plan-execute-v2|runtime_failure_with_checker_pass|timeout / None / None|4|
|baf / BAF_historical_pilot|plan-execute|runtime_failure_with_checker_pass|model / timeout / None|1|
|baf / BAF_original_stop100|plan-execute|runtime_failure_with_checker_pass|transport / None / None|1|
|baf / BAF_recovery_VM_epoch|plan-execute|runtime_failure|model / http / None|2|
|baf / BAF_recovery_VM_epoch|plan-execute-v2|runtime_failure|model / http / None|2|

- Sealed multi-phase extension, not fresh uniform generation or leaderboard/pass@k evidence.
- All FAILs, unknown reservations and fixed planned denominators retained; no best-of retry selection.
- Operational failures and correct saved candidates are reported separately; no causal superiority claim.
- VM reboot, external provider incidents and administrative timing epochs remain confounds.
- Admission reservations are conservative bookkeeping, not authoritative provider billing.
- Saved grades are inspected as data; candidates, graders and reference implementations are not executed.

Архив HE: [raw manifest](final-raw/humaneval/raw/manifest.json), [independent audit](final-raw/humaneval/audit.json), [union](final-raw/humaneval/union.json), [fresh-checkout portability](humaneval-portable-full-audit.json). Partial recovery: [stop4 audit](stop4-audit.json), [union](stop4-union.json). Реальный walkthrough: [B6.1](trace-walkthrough.md). Проверки pinned-контекста: [43 offline checks](final-pins-offline.json), [12 export tests](export-tests.json); это отдельные проверки, не новый полный прогон исторических 681 tests. Методика: [compare_final.py](compare_final.py). Полные per-repeat статусы, hashes и парные исходы — в [comparison-metrics.json](comparison-metrics.json). Дополнительных model/Docker/candidate calls при анализе: 0.
