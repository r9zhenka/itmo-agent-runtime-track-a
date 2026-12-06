# CI: архив доказательств в disposable checkout

GitHub run [47702267004](https://github.com/r9zhenka/itmo-agent-runtime-track-a/actions/runs/47702267004),
commit `8a5ebde`: job `offline` прошёл, job `docker` остановился в
`offline-unit-cli-http`. Один из 681 теста получил `FileNotFoundError`:
`docs/evidence/planning-v2/baf/manifest.json`. Последующее удаление контейнеров
и volumes было штатной очисткой изолированного стенда.
[Машиночитаемая причина](failed-run.json).

`copy_source()` переносил код и тесты, но не sealed pilot archive, который читает
новый provenance-тест. Локальная регрессионная проверка дополнительно выявила
пропущенный публичный `compose.llm-proxy.yml`: копия имела108 source files вместо109.

## Исправление

- Копируется публичный Compose overlay вместе с остальными источниками.
- Из pilot evidence копируются только файлы из `export-baf.json:file_index`
  плюс явно названные export/audit metadata. Сохраняются `.watchers` и вложенные
  transcripts/artifacts; посторонние файлы в docs, `.env` и workspaces не копируются.
- Регрессия запускает точный падавший provenance-тест из скопированного каталога;
  прежняя проверка исключения приватных данных расширена.
- Команды анализа используют отдельные frozen source106/source109 checkout:
  [обновлённое воспроизведение](../planning-recovery/comparison-reproduce.md).

## Проверки и границы

- Целевые `tests.test_measurements` + `tests.test_planning_reuse`: **17/17 PASS**.
- [Весь offline-набор в disposable checkout](offline-copy-short.json):
  **682/682 PASS**, skipped0, Python3.14.10, [log](offline-copy-short.log).
  Все109 execution files в копии побайтно совпали с текущим исправленным кодом.
- [Повторный анализ исторических архивов](reproduced-comparison.json) через
  clean frozen106/109 source прошёл; [проверка](reproduction-check.json)
  подтвердила точное совпадение benchmark matrices, input hashes, budgets и
  timing definition с опубликованными измерениями. Модель/кандидаты не запускались.
- Первый локальный full-run был ошибочно помещён в глубокий `.runtime/...` путь:
  Unix socket превысил предел длины, и11 broker tests не смогли стартовать.
  [Неуспешный отчёт](offline-copy.json) и [log](offline-copy.log) сохранены.
  Успешный повтор выше использовал короткий HOME-based каталог, как сам `check_all`.
  Ради этой ошибки подготовки runtime/broker не менялся, тесты не исключались.

Это локальная проверка исправленного падавшего этапа, **не новый зелёный GitHub CI**
и не полный повтор Docker/FUSE/SSH acceptance. Последующие Docker-этапы должен
подтвердить workflow после публикации исправления. Реальный LLM не требуется.
Измеренные commits, manifests, raw journals, прежние FAIL и unknown holds сохранены.
