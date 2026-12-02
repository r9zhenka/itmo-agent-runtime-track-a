# Воспроизведение оценки B5.4 без старых рабочих папок

[verify_snapshot_regrade.py](verify_snapshot_regrade.py) воспроизводит исправленную
оценку всех **9 B5.4** из committed `corrected/snapshots.json`, original raw/events/
manifests и corrected records/audit. Абсолютные workspace paths из старых записей
не открываются: clone репозитория не требует оригинальных рабочих каталогов.

Из корня репозитория:

```bash
python3 -B docs/evidence/cp3/final-campaign/verify_snapshot_regrade.py \
  --output /tmp/cp3-snapshot-replay.json
```

Выходной файл должен быть новым: используется `open("x")`, существующие результаты
и входы не перезаписываются. Для повторного запуска выбрать другое имя output.
Сохранённый фактический результат: [snapshot-replay.json](snapshot-replay.json).

Подтверждено:

- Все 9 повторно полученных verdicts совпадают с committed corrected records.
- Все остальные 342 записи совпадают с original целиком.
- Runtime failure сохраняется даже при успешной data-проверке.
- Текущие version/checker hashes/evaluation fingerprint совпадают с опубликованным
  audit до оценивания. При другой версии скрипт прекращает работу.
- До первой временной записи проверяются все имена и metadata: разрешены только
  `probe.py` и `answer.json`; UTF-8, длина не более 65536 байтов и SHA256 должны
  совпадать. Три отрицательные проверки traversal/absolute/nested names отклонены.

Затем вызывается существующий `grade_data` и `validate_events`. `probe.py` остаётся
данными: его не импортируют и не запускают. Временные каталоги содержат только
проверенные bounded bytes и удаляются. Модель, Docker и сеть не вызываются;
[отчёт](snapshot-replay.json) фиксирует по этим операциям 0.

Это воспроизводимость опубликованной data-only оценки, а не новый live-прогон,
новый hidden grader или доказательство неизменности исторического filesystem
до захвата снимков. Скрипт не меняет original/corrected/raw и не пересоздаёт
вердикты остальных задач.
