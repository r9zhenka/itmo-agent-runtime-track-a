# Воспроизведение частичного сравнения

Это чтение сохранённых JSON/JSONL и metadata. Скрипт не импортирует runtime/ledger, не исполняет candidates или graders, не обращается к Docker, SSH и LLM. Все исходные FAIL, четыре recovery HTTP 503 и 58 незапущенных попыток сохраняются. `--require-complete` на текущих данных обязан отказать.

Нужен Python 3 со стандартной библиотекой. Для чтения сохранённых измерений создаются два отдельных checkout: source106 для исходного HumanEval и source109 для recovery. Более поздний CI fix меняет `scripts/check_all.py`, поэтому текущий checkout нельзя выдавать за измеренный source109. Код этих checkout не запускается — независимые аудиторы читают его файлы и сверяют hashes:

```bash
git worktree add --detach .runtime/reproduce-source106 beab3df93859fe83bd086f219f7113858e1f5404
git worktree add --detach .runtime/reproduce-source109 def62d09ecc81fb712ef5d56a071b5c732192973
```

Если этот checkout уже существует, повторно создавать его не нужно. Из корня recovery-репозитория:

```bash
PLANNING_REPORT_DIR="$(mktemp -d)"
python3 -B docs/evidence/planning-recovery/compare_final.py \
  --he-native docs/evidence/planning-recovery/final-raw/humaneval/raw \
  --recovery docs/evidence/planning-recovery/final-raw/recovery-stop4/raw \
  --source-root .runtime/reproduce-source109 \
  --old-source-root .runtime/reproduce-source106 \
  --he-boundary-audit docs/evidence/planning-recovery/final-raw/humaneval/context/monitor-stop-38-audit.json \
  --he-resume-receipt docs/evidence/planning-recovery/final-raw/humaneval/context/operational-resume-1796469225565981529.json \
  --he-quiescent-receipt docs/evidence/planning-recovery/final-raw/humaneval/context/operational-quiescent-check.json \
  --output "$PLANNING_REPORT_DIR/comparison-metrics.json" \
  --markdown "$PLANNING_REPORT_DIR/comparison-report.md"
python3 -B docs/evidence/planning-recovery/test_compare_final.py -v
```

Выходы создаются эксклюзивно: существующие JSON/Markdown не перезаписываются. Дата формирования и пути в независимых вложенных receipt могут различаться; данные, матрицы, epoch boundary hashes, known/held/charge и fixed denominators обязаны совпасть. Scope: 9 data-only regressions в [comparison-tests.json](comparison-tests.json), а не новый полный product suite. Отдельное доказательство переносимости HE — [humaneval-portable-full-audit.json](humaneval-portable-full-audit.json).

Текущий статус: HE 328/328, BAF 176/234, оставшиеся 58 BAF не запускались. Root/operator сообщил об HTTP 503 провайдера и пользовательском ответе SSO `SSO is temporarily unavailable`; срок действия аккаунта и причинная связь с каждым RPC не установлены. Оплаченных вызовов или повторных grading при формировании сравнения: 0.
