# Подготовка ЧП3: локальные проверки

Это инфраструктурные проверки без live-вызовов модели, не сравнительная матрица.

- `history-docker/summary.json`: отдельный Compose-стек, сохранность SQLite после
  настоящего restart harness/gateway, изоляция двух владельцев, Docker hardening,
  независимый code grader и 39/39 synthetic BAF. Cleanup прошёл.
- `history-docker/history-acceptance.json`: пагинация, два владельца, попытка
  подменить owner, прежняя переписка после restart, запрет исполнения старого sid.
- `history-docker/baf.jsonl`: provider synthetic-replay, новый расход токенов 0;
  эти результаты не измеряют качество LLM.
- `history-docker-initial/`: сохранён первый неуспешный запуск. Проверки SQLite,
  Docker и grader прошли, BAF runner обратился к стандартному порту вместо
  GATEWAY_PORT из окружения временного стека. Ошибка была до обращения к модели;
  неудачи не заменены. После исправления precedence портов выполнен новый запуск.

Из-за отсутствия FUSE/доступа к Ubuntu эта локальная проверка не является полной
`make check-all` и не заменяет SSH/FUSE acceptance. На Fedora использованы
существующие cached images. Для проверки нового runtime построен отдельный
образ от cached `project-a-service:cp1` с актуальными `runtime`/`baf` и правами
`/data`; идентификаторы base/test image и хеши исходников сохранены в summary.
Это явно отличается от новой сборки штатного Dockerfile на Ubuntu. Уникальный
тестовый image, контейнеры, сети и volumes удалены; чужие стеки не менялись.

Исходный временный driver запускал последовательно offline build, Compose up,
`python3 -m scripts.check_history --project ...`, `scripts.docker_check`,
`scripts.check_b6` и `scripts.benchmark --parallel 3 --repeats 1`. Нормальное
воспроизведение после подготовки Ubuntu — `make check-all CHECK_ARGS=--existing-sshd`,
который теперь включает conversation-history-restart в выделенном replay-стеке.

Хеши Docker-проверки относятся к её снимку. Последующие изменения анализатора
эксперимента не являются изменениями проверенного runtime. Исторические отчёты
ЧП2 и их ревизии остаются в прежних каталогах.


Для воспроизведения именно локальной проверки из корня проекта:

```bash
python3 docs/evidence/cp3-preparation/run_local_check.py
```

Нужны Docker-доступ обычного пользователя и уже существующие cached images
`project-a-service:cp1`/`project-a-sandbox:cp1`. Скрипт строит уникальный тестовый
образ без сети, использует случайный локальный порт, временный checkout и новые
токены только в окружении, затем удаляет свои ресурсы. Выводится только публичная
диагностика; отчёты появляются в `results/cp3/history-docker/`. Предыдущий отчёт
в этом ignored-каталоге при повторе обновляется; опубликованные evidence не меняются.


После добавления трёх алгоритмов и controller эксперимента полный Fedora-набор
прошёл **301 тест за 69.831 s**: `python3 -B -m scripts.validate`,
[fedora-validation.json](fedora-validation.json). Это офлайн-проверки, а не Docker
или live-качество. [Source manifest](source-manifest.json) фиксирует окончательные
исходники подготовки; Docker-only отчёт выше относится к своему более раннему
снимку. Фактическая Ubuntu-приёмка новой версии сохраняется отдельно.
