# Снимки кандидатских файлов: полный эксперимент

351 исходное наблюдение, 54 попытки с кодом и 216 файлов: 212 прочитаны, 4 отсутствуют. Добавлены 9 новых попыток без повторного исполнения кода.

Это текущие данные после завершения и освобождения ресурсов, **не историческая аттестация байтов при grading**: исходный grader не записывал source SHA. Сохраняются source/fixture bytes, SHA256 и явные read_errors. Четыре отсутствующих файла относятся к прежним неудачам baseline; отсутствие не заполнено вымышленным кодом.

- [JSONL данных](candidate-artifacts.jsonl), SHA256 `bd406690b0711ae3093a6e6b78d27996f68aa43f917997372553a6c41682e1d7`.
- [Скрипт](capture_candidates.py) читает bounded regular single-link files через O_NOFOLLOW; кандидаты не исполняются и не импортируются.
- [Предварительная проверка ресурсов](resources.json):117 закрытых сессий; активных запусков, контейнеров, helpers, guards, rclone и FUSE-монтирований нет.
- [Исторический снимок 45 попыток с кодом](../campaign/candidate-artifacts.md) сохранён отдельно.

Явные пропуски:

- C3 #2 — `tests/test_duration.py`: FileNotFoundError.
- C3 #2 — `utils/duration.py`: FileNotFoundError.
- C3 #3 — `tests/test_duration.py`: FileNotFoundError.
- C3 #3 — `utils/duration.py`: FileNotFoundError.
