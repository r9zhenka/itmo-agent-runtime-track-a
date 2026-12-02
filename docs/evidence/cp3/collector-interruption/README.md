# Прерывание collector и продолжение без повторных генераций

Этот каталог фиксирует остановку локального collector около **2026-12-01
22:51:21 UTC**, извлечение трёх уже оплаченных run и последующее продолжение.
Это не новая успешная попытка вместо неудачной и не новая версия runtime.
Полный сравнительный результат на момент этой reconciliation ещё не получен.

## Что произошло и что удалось сохранить

Controller завершился с наблюдённым exit143. В исходном verify JSONL остались
23 завершённые строки, а три начатые сессии завершились на сервере cancelled
около того же времени. Источник SIGTERM и точная причинная цепочка вне collector
не установлены. Из surviving SQLite и SSE извлечены факты, а не предположения.

| Task | Session | Calls / responses | Known tokens | Полный SSE | Оригинальный metadata trace |
|---|---|---|---:|---|---|
| B3.2 | 68766ca220ea4e149bc0eb96bc89d30a | 15 / 14 | 68282 | [events](68766ca220ea4e149bc0eb96bc89d30a.full-events.json) | [JSONL](68766ca220ea4e149bc0eb96bc89d30a.server-original.jsonl) |
| B3.3, ранняя | e1bf416b6a294a04b9c35822c3af3fc0 | 14 / 13 | 47690 | [events](e1bf416b6a294a04b9c35822c3af3fc0.full-events.json) | [JSONL](e1bf416b6a294a04b9c35822c3af3fc0.server-original.jsonl) |
| B3.3, поздняя | b641f2ee566c483da6b084d17cc732f7 | 10 / 9 | 21139 | [events](b641f2ee566c483da6b084d17cc732f7.full-events.json) | [JSONL](b641f2ee566c483da6b084d17cc732f7.server-original.jsonl) |

Все три имеют единственный terminal cancelled, closed conversation и пустой
финальный assistant text. Они дошли до verify; последние tool results успешны.
У ранней B3.3 15 tool_result при 14 tool_calls: один результат относится к
validation failure до actual dispatch, поэтому эти счётчики не отождествляются.

Известная сумма — **137111 токенов**. Ещё три model calls начаты, но ответы до
отмены не получены; их биллинг неизвестен. Это нижняя граница, не точный счёт.
Три external-cancelled run сохраняются как **FAIL**, их нельзя объявлять
незапущенными, бесплатными или доказанными ошибками возможностей модели.

[Read-only аудит](recovery-audit.md) и [сводка](known-runs.json) содержат точные
seq, server timestamps, durations, phases и ограничения вывода. Полные SSE
payloads получены через watch старых run IDs без create/send; source/model key
и полная история переписок не выгружались. [History metadata](server-history-metadata.json)
содержит только три выбранные сессии и task ID/length/hash пользовательского текста.

`*.server-original.jsonl` сохранены **байт-в-байт**, SHA256 — в
[original-traces-capture.json](original-traces-capture.json). Предварительные
`*.trace-metadata.jsonl` — filtered capture с собственной hash-привязкой в
[capture.json](capture.json); они не выдаются за исходные байты. Все metadata
поля server trace, кроме timestamp, согласованы с полным SSE. Timestamp есть
в server JSONL, а в SSE отсутствует; отсутствующие client timing не выдумываются.

## Reconciliation: продолжение, а не выборочные retries

[Preview](recovery-preview.json) и [applied audit](recovery-applied.json) фиксируют:

- Все исходные baseline117, plan117 и verify23 скопированы в производную
  коллекцию; их точные original byte hashes сохранены. Исходная коллекция и
  оставшийся `campaign.lock` не изменены и не удалены.
- К verify добавлены ровно три реально наблюдённых cancellation, без новой
  генерации. Получены **260 наблюдений: 117 + 117 + 26**. Не начатыми оставались
  **91** слот, именно они допускаются к продолжению.
- Все прежние FAIL/PASS сохраняются. Результаты повторно не отбираются и не
  пересчитываются. Post-hoc B5.4 correction — отдельный шаг после 351 attempts.
- У B3.2 определён единственный незаписанный слот repeat3. У двух B3.3 исходная
  привязка repeat↔session неизвестна. Им назначены **новые bookkeeping labels**
  1/2 по server created_at, с repeat_label_recovered=true и явным описанием
  неизвестной исторической привязки.
- Для B3.3 workspace=null, оба возможных пути сохранены отдельно. Близкие birth
  times в [local-workspace-metadata.json](local-workspace-metadata.json) поддерживают
  хронологию, но не превращаются в заявленное доказательство SID→folder.
- SID/run/events/usage/server duration сохранены точно. Client generation_ms и
  duration_ms отсутствуют; они не заменены server timing. Их пропуски остаются
  видны в аналитике.

Перестановка двух одинаковых B3.3 FAIL не меняет task-level качество, сумму
расхода и разброс pass rates. Новые per-repeat стоимость/время нельзя называть
историческими или использовать как строгие paired measurements. Реконструкция
обозначена отдельно; это не восстановление недоступных фактов задним числом.

Реализация восстановления сохранена как [recover_campaign.py](recover_campaign.py).
Её копия и reconciliation входят в derived output, не в замороженный runtime.
Campaign ID остаётся `cp3-20261201-frozen`; derived collection находится в
**MAIN** `results/cp3/campaign-20261201-resumed`. Source продолжает исполняться из
read-only `.cp3-frozen-2d13990`, commit `2d13990`, fingerprint
`e7d5074d63e1afe68e8607b8dff8d7dec7233639522756c202ed5fd11f7e51f1`.

## Проверка ресурсов и бюджета перед продолжением

[Resource check](resource-check.json), **2026-12-01T23:00:41.264172+00:00**:
для трёх remote workspaces нет контейнеров и mounts, remote_mount helpers=0.
Это фактическая проверка этих ресурсов в указанное время, не универсальная
гарантия на все будущие отказы.

[Independent budget audit](resume-budget-audit.json),
**2026-12-01T23:05:15.615624+00:00**: 260 наблюдений; conservative charged
**63923055** при разрешённом лимите 100000000; headroom **36076945**.
Initial charge=255337 сохраняет прежнюю прерванную кампанию и ручной pilot;
шесть pilot-файлов также учитываются. Три восстановленных unknown-usage attempts
резервируют **12000000** консервативной charge суммарно. Это не 12 млн измеренных
токенов модели: reported usage 137111 и scheduling reserve — разные величины.
Добавлять их второй раз или удалять прежний расход нельзя.

Эти числа — snapshot **перед возобновлением**, а не текущий live-бюджет.
Последующие attempts будут менять derived ledger и его расход.

## Отдельный systemd controller

[Unit record](resume-unit.json): старт **2026-12-01T23:05:48.390185+00:00**,
`project-a-cp3-resumed-20261201.service`, user systemd, cwd frozen worktree,
log `/tmp/project-a-cp3-resumed.log`, output MAIN resumed collection.
Restart=no: нет автоматического повторного запуска collector после сбоя.
При нормальном завершении controller восстанавливает исходную policy verify-final;
выбор финальной production policy выполняется отдельно по завершённой матрице.

Запись unit фиксирует запуск и preflight, а не уже завершённые 351 attempts,
новый GitHub CI PASS или выбранного победителя. Исходные три cancellation
остаются failures, даже если оставшиеся 91 слот успешно завершатся.

## Проверка policy после прерывания

[Аудит verify-final](verify-policy-audit.md) сопоставляет переходы фаз и успешные
инструменты трёх сессий с замороженным кодом; отдельно отмечены границы
семантической проверки и неизвестный usage трёх незарегистрированных ответов.
