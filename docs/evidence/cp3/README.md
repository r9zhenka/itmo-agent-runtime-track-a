# ЧП3: происхождение данных

## Доступ и версия

[provider-models.json](provider-models.json) фиксирует ровно одну модель,
доступную ключу курса на 2026-12-01. Секреты не публикуются. Дизайн трёх
алгоритмов до scored прогонов: [ADR0011](../../adr/0011-harness-comparison.md).

## Приёмка Ubuntu

[ubuntu/summary.json](ubuntu/summary.json): **15/15 PASS, cleanup PASS**.
Это выделенный replay Compose-проект, не основной live-стек. Включены:

- 291 offline-тест на VM.
- Docker isolation, 8 hardening checks и независимый code grader.
- Synthetic39/39 и recorded9/9, оба с quality_evaluation=false иtokens0.
- Реальные WebDAV, SSH/FUSE, helper SIGKILL и manager/harness SIGKILL.
- SQLite: два владельца, пагинация, сохранность после actualrestart и запрет
  чужого чтения/подмены owner/возобновления старой execution-сессии.

[ubuntu/source-manifest.json](ubuntu/source-manifest.json) фиксирует 129 файлов
проверенного снимка. После него добавлен только controller кампании и его
unit-тесты; runtime и три policy не менялись. Итоговая локальная suite301PASS
сохранена [отдельно](../cp3-preparation/fedora-validation.json).
Отчёты не подменяют друг друга и не доказывают выполнение всех проверок одной
неизменной версией всех вспомогательных scripts.

## Сравнительный эксперимент

**Текущий статус: running_authorized200.** Пользователь явно разрешил cap
**200 млн** `2026-12-02T05:46:40Z`: [авторизация](budget-authorization-200m.json).
Продолжение запущено `2026-12-02T05:57:43Z`, unit
`project-a-cp3-authorized200-20261202.service`: [start proof](authorized-continuation/start.json).
Output — MAIN `results/cp3/campaign-20261202-authorized200`, лог
`/tmp/project-a-cp3-authorized200.log`. Запланированы только 63 ранее never-started
слота; исходные FAIL не повторяются. [Подготовка](authorized-continuation/prepare.json)
фиксирует сохранение 288 прежних записей/sidecars и перенос charge 96 415 844.
Внешний версионированный adapter применяет новый cap, не меняя frozen source.

**Исторический snapshot стопа при cap 100 млн:** exit 2 по guard, **288/351** попыток:
baseline 117 (105 исходных PASS), plan-execute 117 (114 PASS), verify-final 54
(42 PASS/12 FAIL). Тогда оставались 63 never-started слота; три verify FAIL вызваны
внешним collector interruption. Полного ЧП3, финального победителя и score revision
пока нет; итоговая коррекция ждёт завершения 351 и равномерного аудита всех девяти B5.4.
Не начатые на этом snapshot попытки не объявляются ни PASS, ни FAIL.

[Budget-stop audit](collector-interruption/budget-stop-audit.json) фиксирует
консервативный charge **96415844/100000000**, remaining headroom **3584156** меньше
следующего резерва **4000000**. Известный reported usage — **4402412 scored tokens**,
**4743409** с ранее учтёнными CP3 pilots/manual/aborted runs. Charge не является
фактическим расходом провайдера. Эти числа относятся к историческому стопу,
а не к живому счётчику нового продолжения. Авторизация 200 млн не обнуляет
накопленную charge и unknown-usage резервы; исторические аудиты не переписываются.

Live-пилоты хранятся отдельно и не являются scored попытками.
[Исторический архив стопа](campaign/README.md) содержит все 288 результатов и sidecars,
manifests и [частичную матрицу](campaign/matrix.partial.md)
([JSON](campaign/matrix.partial.json)). Статус — partial,
`cp3_coverage_complete=false`; [независимая проверка](campaign/independent-audit-partial.json)
не нашла расхождений. [Общий поднабор из 54 попыток](campaign/partial-stop-review.md)
разбирается отдельно от несовпадающего состава полных и частичной серий.

### Collector SIGTERM: восстановление и первое продолжение

Измеряемый source по-прежнему frozen commit `2d13990`, fingerprint
`e7d5074d63e1afe68e8607b8dff8d7dec7233639522756c202ed5fd11f7e51f1`.
После прерывания collector исходный каталог frozen worktree
`results/cp3/campaign-20261201-frozen` сохранён неизменным. Его ledger содержал
117 baseline, 117 plan-execute и 23 verify-final наблюдения; это не полные 351.

[Recovery audit](collector-interruption/recovery-applied.json) документирует
производную копию в **основном дереве** `results/cp3/campaign-20261201-resumed`:
исходные raw/events сохранены как byte-exact prefix, добавлены три реально
начатые и отменённые сессии как FAIL без ретраев. Их полные SSE дочитаны по
существующим IDs. Известный usage 137111 частичен; три не полученных до отмены
ответа API сохраняют резерв 12 млн. Для трёх попыток нет client timings, их
не выдумывали. B3.3 repeat 1/2 — новые bookkeeping labels по времени создания
сессий; историческое соответствие номерам повторов/workspaces не доказано.

[Независимый снимок](collector-interruption/resume-budget-audit.json) на
`2026-12-01T23:05:15Z`: 260 наблюдений, включая verify-final 26 (22 PASS/4 FAIL),
91 never-started слот; консервативный charge **63923055/100000000**, не actual bill.
[Проверка ресурсов](collector-interruption/resource-check.json) не нашла оставшихся
контейнеров/монтирований трёх сессий.

[Продолжение](collector-interruption/resume-unit.json) запущено в `23:05:48Z`:
`project-a-cp3-resumed-20261201.service`, лог `/tmp/project-a-cp3-resumed.log`,
код запускается из прежнего frozen worktree, результаты пишутся в resumed output.
На этой исторической границе сохранённые попытки не повторялись; затем продолжение
дошло до описанной выше бюджетной остановки. Три collector failures остаются end-to-end
FAIL и отдельным внешним confound; они не доказывают неспособность модели.
Новый разрешённый unit продолжает только отсутствующие слоты в отдельном
`campaign-20261202-authorized200`; прежние каталоги остаются историей.
Это промежуточный статус, без нового победителя, итогового score или regrade.

## Проверка текущего рабочего дерева

[current-validation/fedora-validation.json](current-validation/fedora-validation.json):
**326/326 offline-тестов PASS**, без пропусков, 2026-12-01. Это сохранённый
UI/checker-stage: к предыдущим 301 добавлены шесть тестов пользовательского UI
и 19 тестов узкого исправления B5.4/версионированной оценки.
[Source scope этого этапа](current-validation/source-scope.json) не заменяется
последующей проверкой. Исходный checker действующей frozen-кампании не изменён.

Предыдущий MAIN client-fix этап:
[current-validation/client-fix-validation.json](current-validation/client-fix-validation.json),
**330/330 offline PASS**, без пропусков, `2026-12-01T23:28:16Z`. Добавлены четыре
регрессии `tests/test_remote_events.py` для исправления `client/remote.py`.
[Scope девяти файлов](current-validation/client-fix-source-scope.json) фиксирует
точные SHA256 этой проверки. Это offline evidence, без нового live experiment
или Docker integration; исторические 291 Ubuntu и 301 Fedora остаются отдельно.

**Последняя MAIN offline-проверка:**
[current-validation/authorized200-offline.json](current-validation/authorized200-offline.json),
**336/336 PASS**, failures/errors/skips 0, **73.695 s**, `2026-12-02T06:05:32Z`.
Добавлены шесть тестов внешнего authorized-continuation adapter; точные source
hashes сохранены в отчёте. Это standard-library suite без Docker integration
и live-model evaluation. Она не заменяет прежние 326/330 этапы и не меняет
исторические 301 Fedora /291 Ubuntu: measured frozen runtime/policies прежние.

MAIN `RemoteClient.event_batch()` вызывает `ensure_connected()` перед HTTP:
подтверждённо завершившийся или отсутствующий SSH-helper приводит к non-retryable
transport error, а живой helper сохраняет SSE retry/cursor. Условные сценарии
проверены unit-тестами. Frozen benchmark CLI `2d13990` не менялся: в нём сохраняется
прежнее повторение retryable HTTP-ошибок без этого guard, вплоть до watch timeout
900 секунд. Текущая матрица измеряет старый CLI, а не исправленный MAIN-клиент.
Наличие серверного финала/closed не устанавливает фактический OS exit helper или
его код: этот факт для задержанного сбора не был сохранён.

[ui/validation.json](ui/validation.json) и
[сценарий Tk с fake client](ui/tk_fake_client_check.py) фиксируют проверку нового
интерфейса без live-модели: отправка, события, отмена, reconnect и архив.
Это не подтверждение реального пользовательского GUI-показа через SSH.

[Аудит baseline](baseline-audit.md) отделяет реальные runtime/provider failures
от ложного отклонения формата B5.4.
[План score revision](tool-observation-trace-draft.md) требует равномерной
проверки всех девяти B5.4 только после полного сбора 351 наблюдения, без
повторных генераций и без изменения исходных raw/events/manifests.

## Историческое состояние VM перед разрешённым продолжением

После стопа cap 100 млн все 54 тогдашние сессии verify-final были закрыты, активных командных контейнеров и mount helpers
не осталось: [проверка ресурсов](collector-interruption/budget-stop-resources.json).
[Исходный baseline восстановлен](collector-interruption/baseline-restore.json)
как рабочий default, без объявления победителя.

[Proxy supervisor](operations/README.md) запущен как transient user-unit Fedora:
[handover](operations/handover.json), [живая проверка](operations/live-validation.json).
Проверены прежние source/images/limits, metadata API и Docker registry через
прежние forwards; новых запросов генерации не выполнялось.
