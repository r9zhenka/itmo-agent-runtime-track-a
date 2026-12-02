# Verify-final C2#1: API transport failure до создания ответа

Read-only источники: `results/cp3/campaign-20261202-authorized200/`.
Session `27ecd0164c874bea9ca897ba53d6c44e`, run/trace
`25d8701df3954265bbbc017e5437d87f`.

SHA256 точных строк этой попытки, включая LF:

- `verify-final.jsonl`: `5b15978ffe406d8955253462c00eaeec8612741a6cea7698a25c45c96a807d97`.
- `verify-final.events.jsonl`: `fd61cc72756a889dc6d15d9690f60dc286dc69457401a89e26530c09e0faee22`.

**Seq17** — terminal outcome=error, kind=model,
`Provider connection failed`, category=transport, retryable=true,
usage_complete=false. Server duration_ms=55778.873;
runner generation_ms=57982.502, duration_ms=58527.959.
Cleanup error отсутствует. Это записанная причина FAIL; точная причина
соединения на стороне сети/провайдера не установлена.

## Наблюдаемая последовательность

4 attempted model calls, 3 responses: seq2 / seq7 / seq12, все execute.
Tokens по responses: 779 + 1204 + 1820 = **3803 known tokens**, usage_partial=true.
Последний API response отсутствует; его usage не равен доказанному нулю.
Verify response или успешного verify tool не наблюдалось.

Три RunCommand завершились outer exit0/error=null/truncated=false:

- Seq6: перечислены пути входных файлов и содержимое корневого каталога.
- Seq11: показаны active `reports/manifest.json`, inactive `archive/manifest.json`,
  policy и оба CSV из departments.
- Seq16: показан `archive/old.csv` с 999999 cents; затем следующий API call
  завершился ошибкой соединения.

Чтение архивного distractor само по себе не доказывает неверную агрегацию:
по условию архив нужно исключить из результата, а результат ещё не создан.
Модельные content и arguments не архивированы; нельзя утверждать, что модель
намеревалась использовать 999999, ошиблась в выборе manifest или уже рассчитала итог.

## Состояние файлов как данных

Ожидаемые пути прочитаны `baf.artifacts.read_file`: чтение до 65536 bytes,
O_NOFOLLOW, regular single-link; workspace — nonsymlink direct child разрешённого
original workspace root. Все 6 входных fixture files побайтно сохранены.
`answer.json` отсутствует: FileNotFoundError, без подмены пустым ответом.
Независимого function grader для этой файловой задачи не требуется и не запускалось.

| Вход | Bytes | SHA256 |
|---|---:|---|
| reports/manifest.json | 71 | `24766cad3279d74a0dbca5cc7b4f1acce4e10e586f322200a13d1e853c994b52` |
| archive/manifest.json | 44 | `b6bef446ee7a6ecea591999e1fee6949e8a59b3e8d55b5c6e46516199b5f0444` |
| archive/old.csv | 51 | `09a19eb908d179fca57998c57a8aa4997b07184f9f439ab244edc33dc60c1666` |
| departments/east.csv | 93 | `244c94c183110a7c6f9cb73a7697a726c3a01e3125b9cd84c066f82c8708a1b9` |
| departments/west.csv | 96 | `e4f003efdef910b34cfa9b6a567ac774f9b168ae0918a230c823a6952c8837b2` |
| policy.json | 59 | `8176b725a7fa06b991733b0c981d11b5f1f0e9921d2209cd3e1c2eda84ffed71` |

Это незавершённая попытка с API failure, а не наблюдаемый ошибочный числовой
ответ. FAIL сохраняется; отсутствие ответа также не позволяет объявить задачу
решённой по прочитанным входам. Для итогового анализа C2 разложен на
B2 + B8 + B7 + B3; сопоставление всего базиса и композитов C1–C4 выполняется после 351.
Новых модельных вызовов, grading, исполнения кандидатского кода или изменений
raw/source/VM в этом аудите не было.
