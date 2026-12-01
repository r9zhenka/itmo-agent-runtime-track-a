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
