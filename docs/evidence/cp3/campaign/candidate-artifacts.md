# Снимок кандидатских файлов остановленного набора 288

[JSONL archive](candidate-artifacts.jsonl) содержит **45 code-task observations**:
18 baseline, 18 plan-execute, 9 verify-final. Это выбранные из исходных 288 строк
задачи с `check=python_function` или `code_task`: B6.1–B6.4, C1, C3 там, где они
фактически запускались. В архиве **171 ожидаемый файл**: 167 успешно прочитаны,
четыре явно отсутствуют. Никаких новых PASS, hidden tests или модельных ответов
не получено; исходные raw rows/sidecars и scores сохранены.

**Это post-run current data snapshot, а не аттестация точных исторических bytes,
переданных grader.** Оригинальный FunctionEvaluator читал ограниченный snapshot,
но не записывал его source SHA256 в результат. Текущие hashes доказывают, какие
bytes сохранены теперь; наличие старого Docker verdict не связывает их
криптографически с историческим запуском. Поля `original_result` копируют прежний
вердикт отдельно и не являются повторной оценкой сохранённого кода.

## Метод

[Capture script](capture_candidates.py) исполняет только доверенный код захвата
и замороженные repository helpers. Перед чтением он проверяет ровно 117/117/54
уникальных исходных наблюдения, их manifest bindings и source snapshot; после
чтения повторно сверяет hashes входных raw/manifests. Python кандидатов не
импортируется, не компилируется и не выполняется. Grader, Docker и LLM не вызываются.

Читаются только `source_file` (по умолчанию `solution.py`) и перечисленные
в доверенном fixture имена. Для C3 дополнительно явно запрашиваются
`tests/test_duration.py`, `main.py`, `README.md`. Поиск файлов и обход
недоверенного дерева отсутствуют. Для каждого workspace требуется прямое
дочернее расположение под одним из двух заранее разрешённых roots после
`resolve`: original frozen workspaces или resumed workspaces. В текущем checkout
resumed `workspaces` — известная ссылка на original frozen workspaces;
разрешается этот явно заданный root, а не произвольная ссылка кандидата.
Сам workspace не может быть symlink.

Все candidate bytes получены существующей `baf.artifacts.read_file`, limit=65536:
`O_NOFOLLOW` у workspace/промежуточных компонентов/файла, regular file,
single link, чтение не более limit+1. Missing, symlink, hardlink, oversized и
другие unsafe/read errors записываются как явный `read_error`, без подмены
пустыми bytes. Реальный пустой файл имеет size0, base64 пустой строки и SHA256.

Для каждого прочитанного файла сохраняются bytes в base64, SHA256, размер и,
если возможно, UTF-8 text. `match_initial` сравнивает bytes с начальным fixture
только там, где этот путь присутствовал в fixture; для новых файлов исходного
содержимого не предполагается. Есть sid/run/task/repeat/pair, original raw hash,
исходные fingerprints, время захвата и SHA capture script/helper.

[Resource snapshot](../collector-interruption/budget-stop-resources.json),
2026-12-02T00:05:56.258200UTC: все54 verify sessions closed, missing sid=0,
running conversations=0, command containers=0, remote_mount helpers=0.
Это подтверждает остановку текущего cohort до захвата, но не историческую
неизменность всех кандидатских файлов после grading.

## Честно сохранённые неудачи

У baseline C3#2 и C3#3 отсутствуют `utils/duration.py` и
`tests/test_duration.py`: четыре `FileNotFoundError` сохранены в архиве.
Сохранившиеся `main.py`/`README.md` по-прежнему совпадают с начальным fixture.
Отсутствие реализации не заменено stub, пустой строкой или reference solution.

Baseline C1#1 содержит текущий исправленный `src/pricing.py`, но original result
остаётся FAIL `Regression tests were not observed passing`, backend/checks=null:
предварительный observation gate не допустил independent function grader.
Наличие файла сейчас не означает, что независимая проверка тогда выполнялась.
Аналогично baseline C3#2/#3 не имеют grader result. Остальные42 code observations
сохраняют прежние Docker grading metadata, включая plan B6.2#1 с0/7;
результаты не пересчитывались. У plan B6.2#1 `solution.py` всё ещё совпадает
с исходным stub (`match_initial=true`), что также явно сохранено.

## Повторить захват как отдельный новый snapshot

Из MAIN repository, при сохранённых original workspace paths:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 docs/evidence/cp3/campaign/capture_candidates.py \
  --output /tmp/candidate-artifacts-new.jsonl
```

Выход создаётся с режимом `x`: существующий файл не перезаписывается.
Script намеренно ограничен закрытым 288-row cohort; после продолжения ledger
до351 он откажется считать такой запуск тем же снимком. Для воспроизведения
после продолжения следует явно передать сохранённый `--input-dir` с теми же288
raw/manifests; `--resumed-workspace-root` по умолчанию указывает на исходный
resumed workspace root и задаётся отдельно от input-dir. Это не гарантирует совпадение времени
снимка и не заменяет исторический snapshot. Сам JSONL пригоден для data-only
просмотра bytes без запуска кода.

SHA256 сохранённого JSONL:
`394d956e8ab8758c4479657284b5e66561662f9e856fe6d563feaacd35a145f7`.
