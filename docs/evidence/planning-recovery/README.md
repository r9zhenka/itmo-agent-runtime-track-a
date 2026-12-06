# Восстановление полного БАФ после OOM

Статус: **recovery остановлен между batch после 4 из 62 попыток**
(2026-12-06 08:05:32 UTC). Все четыре закрыты и оценены; 58 не начинались.
Каждая попытка завершилась операционной ошибкой `model / category=http / HTTP 503`,
cleanup успешен, ответ с usage отсутствует. Старые и новые FAIL не повторяются.
Полный БАФ ещё не завершён; сравнительные выводы по незавершённой когорте не финализированы.

[Сравнительный отчёт](comparison-report.md), [полные матрицы JSON](comparison-metrics.json)
и [команды воспроизведения](comparison-reproduce.md) используют опубликованные raw-архивы,
включая [точный partial stop4](final-raw/recovery-stop4/export.json) и его
[переносимую проверку](recovery-stop4-verify.json). Снимок частичен: `seal_complete=true`
подтверждает копирование, `complete=false` сохраняет незавершённость эксперимента.

Независимые текущие [native audit](stop4-audit.json) и
[объединение трёх фаз](stop4-union.json) подтвердили hash chain, source inventory 109,
совпадение summary с журналом, отсутствие unfinished handles и unsettled tickets.
Settled unknown usage сохраняется отдельно от незавершённых RPC: закрытый журнал
не означает известный фактический расход.

## Когорты и неизменяемые данные

| Фаза БАФ | Закрыто / запланировано в фазе | Charge | Held |
|---|---:|---:|---:|
| [Исторический пилот](../planning-v2/baf/summary.json) | 72 / 72 | 2 345 848 | 130 000 |
| [Запечатанный stop100](stop100/export.json) | 100 / 162 исходных native | 2 169 502 | 130 000 |
| Recovery, текущая остановка | 4 / 62 | 520 000 | 520 000 |
| Объединение полной когорты | **176 / 234** | **5 035 350** | **780 000** |

Архив stop100 содержит 1 972 persisted raw-файла; `complete=false` честно означает
частичную исходную когорту, а `seal_complete=true` — завершённое копирование
закрытого префикса. Его journal, кандидаты, оценки, transcripts и cleanup receipts
сохранены без изменений. Пилот запечатан отдельно; никакие старые model events
не импортировались в recovery-журнал.

Recovery продолжает ровно исходный `parent_schedule[100:]`: 31 task@repeat,
62 slots, включая только B8.3@3 для частично выполненной задачи. После текущих
четырёх ошибок остаётся 58 untouched slots. На policy полной когорты запланировано
117 попыток; 29 на policy пока не начинались. Старый checkout `.planning-full`
и его 106 execution-файлов не менялись.

## Источник и проверки

Текущая исполняемая версия — commit
`def62d09ecc81fb712ef5d56a071b5c732192973`, source fingerprint
`72fe69444c288019d5c148c7bd03b2e76824064585a70b92fecf31758e5c4885`.
Recovery manifest fingerprint:
`50025a821ef808b5fe1b9b1d02d67812c896fcc7d96fc1ad09b28e85e9444138`.

- [Финальная preregistration](preregistration-final.json) связывает manifest,
  source и проверки до первого нового model call.
- [Финальное сравнение исходников](source-comparison-final.json): 104 прежних
  execution-файла идентичны; изменены только guard phase dispatch, schedule
  delegation и recovery summary denominators. Добавлены три collector-модуля.
  Runtime, adapter, metering, tools, checkers, Dockerfiles и contracts совпадают.
- [Финальный actual Docker guard preflight](guard-final.json) проверяет lifecycle
  с актуальным recovery manifest без LLM и сгенерированного кандидата.
- [Нулевой native audit](initial-native-final.json) и
  [нулевой three-phase union](initial-union-final.json) относятся к моменту до admissions;
  текущие результаты находятся в stop4 receipts выше.
- Историческая [offline-проверка 681 tests PASS](offline-final.json),
  [log](offline-final.log) и более ранние preflight receipts сохранены.
  Это предшествующий этап подготовки, а не новый результат CI финальной версии.

## Проверки и готовый архив HumanEval+

[Финальные целевые regression tests](final-pins-offline.json): **43/43 PASS**,
[проверки экспортёра](export-tests.json): **12/12 PASS**. Полный предыдущий
набор 681 тест остаётся отдельным историческим результатом.

[Архив HumanEval+ native288](final-raw/humaneval/export.json) содержит 4 962 файла
(26 742 918 байт исходных данных), включая transcripts, artifacts, grades и cleanup.
[Независимый union](final-raw/humaneval/union.json) покрывает все 328 попыток
со старым запечатанным пилотом; [переносимая проверка](humaneval-archive-verify.json)
подтвердила SHA и внутреннюю согласованность архива. Raw не исполнялся повторно.
[Разбор реального B6.1@1](trace-walkthrough.md) показывает разницу планов v1/v2.
[Receipt остановки](pause-after-provider-503.json) фиксирует состояние, резервы
и условия продолжения оставшихся 58 слотов.

## Причина текущей остановки и бюджет

В двух batch по две попытки выполнено четыре отдельных model RPC. У каждого
`request_maybe_sent=true`, `usage_complete=false`, usage неизвестен; каждый
сохраняет резерв 130 000. Это четыре сохранённых операционных FAIL,
а не четыре доказанных семантических ошибки модели.

Дополнительный authenticated metadata `GET /models` также получил HTTP 503:
[receipt](provider-metadata-after-503.json). Он не создавал completion и не возвращает
endpoint или credentials. Подтверждён ответ availability error, но его конкретная
причина — состояние сервиса, аккаунта или иная причина — не установлена.
Автоматические повторы четырёх начатых slots не выполняются. Запрошена проверка
статуса аккаунта провайдера; дальнейшие admissions приостановлены.
Пользователь также сообщил об ответе UI входа `SSO is temporarily unavailable`.
Это отдельное пользовательское наблюдение недоступности SSO; гипотеза об истечении
доступа к аккаунту после продления дедлайна не подтверждена.

BAF cap остаётся **9 000 000**, grants — 0:
`2 345 848 + 2 169 502 + 520 000 = 5 035 350` charge.
Исходный recovery cap — **4 484 650**; после остановки его headroom — **3 964 650**.
Глобальный charge с сохранёнными HumanEval-фазами — **10 471 269 / 15 000 000**.
Known БАФ — 4 255 350, held — 780 000; неизвестные резервы не выдаются
за подтверждённый invoice или точное число потраченных provider tokens.

## Операционная эпоха ВМ

Пользователь отключил `project-a-multiuser-runtime.service` и перезагрузил Ubuntu.
[Фактический final transition](vm-transition-final.json) сохраняет предыдущие
[наблюдение после первого reboot](vm-transition.json) и
[незавершённую попытку containment](oom-containment-pending.json) отдельными receipts.
В наблюдении после последнего reboot: SSH доступен, RAM available 3.3 GiB,
swap used 0, runc processes 0; проблемный unit отключён, control containers exited.
Точная причина прежнего OOM не установлена.

Наблюдаемый proxy CID сменился с `17c028…` на `9fade1…` до новых admissions.
Образ, модель, T=0, max_tokens=4096 и extra hashes совпадают, но VM/container
и фоновая нагрузка представляют отдельную операционную эпоху. Это не заявление
о неизменной полной инфраструктуре. Длительности pilot, stop100 и recovery
публикуются раздельно, без общего speed ratio.

Ни этот README, ни data-only аудит не выполняли новый provider, SSH, Docker,
кандидат или grader call. Предыдущие receipts и raw не изменялись.
