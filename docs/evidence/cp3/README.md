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

Live-пилоты хранятся отдельно в results/cp3/campaign-20261201/pilot и не являются
scored попытками. Текущие scoredданные, manifests, матрица и выбранная пара
публикуются здесь только после реального завершения и проверки. До этого
эксперимент и вывод о лучшей паре остаются незавершёнными.

## Проверка текущего рабочего дерева

[current-validation/fedora-validation.json](current-validation/fedora-validation.json):
**326/326 offline-тестов PASS**, без пропусков, 2026-12-01. По сравнению с
замороженным снимком добавлены шесть тестов пользовательского UI и 19 тестов
узкого исправления B5.4/версионированной оценки. Это отдельная проверка текущего
дерева; она не меняет исходный checker в действующей live-кампании.
SHA проверенных файлов: [source-scope.json](current-validation/source-scope.json).

[ui/validation.json](ui/validation.json) и
[сценарий Tk с fake client](ui/tk_fake_client_check.py) фиксируют проверку нового
интерфейса без live-модели: отправка, события, отмена, reconnect и архив.
Это не подтверждение реального пользовательского GUI-показа через SSH.

[Аудит baseline](baseline-audit.md) отделяет реальные runtime/provider failures
от ложного отклонения формата B5.4.
[План score revision](tool-observation-trace-draft.md) требует равномерной
проверки всех девяти B5.4 только после полного сбора 351 наблюдения, без
повторных генераций и без изменения исходных raw/events/manifests.
