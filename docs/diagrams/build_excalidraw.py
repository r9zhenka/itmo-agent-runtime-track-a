"""Build an editable architecture board and SVG previews using only the stdlib.

Run from any directory: python3 docs/diagrams/build_excalidraw.py
Sources: docker-compose.yml, runtime/, client/, docs/cp3-architecture.md,
docs/remote-mount.md and docs/adr/0011-harness-comparison.md.
"""
import hashlib
import json
from html import escape
from pathlib import Path


BASE = Path(__file__).resolve().parent
INK = "#172b4d"
MUTED = "#52657f"
PAPER = "#ffffff"
TONES = {
    "blue": ("#edf5ff", "#9bbfe9", "#2463a6"),
    "purple": ("#f3efff", "#b9a5e6", "#7652b0"),
    "green": ("#edf9f3", "#94ccb0", "#27815b"),
    "orange": ("#fff5e7", "#e9bd7b", "#b87520"),
    "slate": ("#f1f5fa", "#b7c6d8", "#5c7390"),
}


class Board:
    def __init__(self):
        self.elements = []
        self.by_id = {}
        self.frames = []
        self.current_frame = None
        self.counter = 0

    def element(self, kind, x, y, width, height, **props):
        self.counter += 1
        identifier = props.pop("id", f"project-a-{self.counter:04d}")
        seed = int(hashlib.sha256(identifier.encode()).hexdigest()[:7], 16)
        item = {
            "id": identifier, "type": kind, "x": x, "y": y,
            "width": width, "height": height, "angle": 0,
            "strokeColor": INK, "backgroundColor": "transparent",
            "fillStyle": "solid", "strokeWidth": 1.5, "strokeStyle": "solid",
            "roughness": 0, "opacity": 100, "groupIds": [],
            "frameId": self.current_frame, "index": None,
            "roundness": {"type": 3} if kind == "rectangle" else None,
            "seed": seed, "version": 1, "versionNonce": seed,
            "isDeleted": False, "boundElements": [],
            "updated": 1796083200000, "created": None,
            "link": None, "locked": False,
            **props,
        }
        self.elements.append(item)
        self.by_id[identifier] = item
        return item

    def frame(self, identifier, name, x, y, width, height):
        self.current_frame = None
        item = self.element("frame", x, y, width, height, id=identifier, name=name)
        self.frames.append(item)
        self.current_frame = identifier
        return item

    def text(self, x, y, text, size=20, color=INK, width=400, group=None):
        lines = text.split("\n")
        return self.element(
            "text", x, y, width, len(lines) * size * 1.3,
            text=text, originalText=text, fontSize=size, fontFamily=2,
            baseFontSize=None, textAlign="left", verticalAlign="top",
            containerId=None, autoResize=False, lineHeight=1.3,
            strokeColor=color, strokeWidth=1,
            groupIds=[group] if group else [],
        )

    def rect(self, x, y, width, height, fill=PAPER, stroke="#d6e0ed", **props):
        return self.element("rectangle", x, y, width, height,
                            backgroundColor=fill, strokeColor=stroke, **props)

    def region(self, x, y, width, height, title, subtitle, tone):
        fill, stroke, color = TONES[tone]
        self.rect(x, y, width, height, fill, stroke, strokeStyle="dashed", opacity=70)
        self.text(x + 24, y + 22, title, 23, color, width - 48)
        self.text(x + 24, y + 58, subtitle, 17, MUTED, width - 48)

    def card(self, identifier, x, y, width, height, title, lines,
             tone="blue", kicker="", size=20):
        fill, stroke, color = TONES[tone]
        group = identifier + "-group"
        rect = self.rect(x, y, width, height, fill, stroke, id=identifier,
                         strokeWidth=1.8, groupIds=[group])
        self.rect(x + 18, y + 22, 5, 28, color, color, strokeWidth=0,
                  groupIds=[group])
        self.text(x + 34, y + 18, title, 26, INK, width - 54, group)
        offset = 61
        if kicker:
            self.text(x + 22, y + offset, kicker, 15, color, width - 44, group)
            offset += 30
        self.text(x + 22, y + offset, "\n".join(lines), size, MUTED, width - 44, group)
        return rect

    def arrow(self, points, tone="blue", start=None, end=None, both=False, dashed=False):
        x, y = points[0]
        relative = [[px - x, py - y] for px, py in points]
        arrow = self.element(
            "arrow", x, y,
            max(px for px, _ in points) - min(px for px, _ in points),
            max(py for _, py in points) - min(py for _, py in points),
            points=relative, strokeColor=TONES[tone][2], strokeWidth=2.5,
            strokeStyle="dashed" if dashed else "solid",
            roundness={"type": 2}, startArrowhead="arrow" if both else None,
            endArrowhead="arrow", startBinding=None, endBinding=None,
            elbowed=False,
        )
        for key, target_id, point in (("startBinding", start, points[0]),
                                       ("endBinding", end, points[-1])):
            if target_id:
                target = self.by_id[target_id]
                arrow[key] = {
                    "elementId": target_id, "focus": 0, "gap": 4,
                    "fixedPoint": [(point[0] - target["x"]) / target["width"],
                                   (point[1] - target["y"]) / target["height"]],
                    "mode": "orbit",
                }
                target["boundElements"].append({"id": arrow["id"], "type": "arrow"})
        return arrow

    def label(self, x, y, text, width=180, tone="blue"):
        return self.text(x, y, text, 17, TONES[tone][2], width)

    def validate(self):
        assert len(self.elements) == len(self.by_id), "Duplicate element ids"
        for item in self.elements:
            assert item["width"] >= 0 and item["height"] >= 0, item["id"]
            if item["frameId"]:
                assert item["frameId"] in self.by_id
            if item["type"] == "text":
                assert item["text"] and item["fontSize"] >= 15
            if item["type"] == "arrow":
                assert len(item["points"]) >= 2
                for key in ("startBinding", "endBinding"):
                    if item[key]:
                        target = self.by_id[item[key]["elementId"]]
                        assert {"id": item["id"], "type": "arrow"} in target["boundElements"]
        for item in self.elements:
            if item["type"] != "text" or not item["groupIds"]:
                continue
            group = item["groupIds"][0]
            container = next(el for el in self.elements
                             if el["type"] == "rectangle" and el["groupIds"] == [group])
            assert item["x"] >= container["x"] and item["y"] >= container["y"]
            assert item["x"] + item["width"] <= container["x"] + container["width"]
            assert item["y"] + item["height"] <= container["y"] + container["height"], item["text"]

    def svg(self, frame=None):
        elements = [el for el in self.elements if el["type"] != "frame"
                    and (frame is None or el["frameId"] == frame["id"])]
        x, y, width, height = ((frame["x"], frame["y"], frame["width"], frame["height"])
                               if frame else (0, 0, 2440, 2330))
        bits = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
                f'viewBox="{x} {y} {width} {height}" role="img" aria-label="Архитектура Project A">',
                '<title>Project A — архитектура агентного runtime</title>',
                '<desc>Клиент, четыре HTTP-сервиса, watchdog, удалённая папка, '
                'Docker-сандбоксы, история, агентный цикл и независимая оценка.</desc>',
                f'<rect x="{x}" y="{y}" width="{width}" height="{height}" fill="white"/>',
                '<defs>']
        for name, (_, _, color) in TONES.items():
            bits.append(f'<marker id="arrow-{name}" markerWidth="9" markerHeight="9" '
                        'refX="8" refY="4.5" orient="auto-start-reverse" markerUnits="userSpaceOnUse">'
                        f'<path d="M1 1 L8 4.5 L1 8" fill="none" stroke="{color}" '
                        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></marker>')
        bits.append('</defs><g font-family="Helvetica, Arial, sans-serif">')
        for item in elements:
            color = item["strokeColor"]
            if item["type"] == "rectangle":
                dash = ' stroke-dasharray="8 7"' if item["strokeStyle"] == "dashed" else ''
                bits.append(f'<rect x="{item["x"]}" y="{item["y"]}" width="{item["width"]}" '
                            f'height="{item["height"]}" rx="16" fill="{item["backgroundColor"]}" '
                            f'stroke="{color}" stroke-width="{item["strokeWidth"]}" '
                            f'opacity="{item["opacity"] / 100}"{dash}/>')
            elif item["type"] == "text":
                for index, line in enumerate(item["text"].split("\n")):
                    baseline = item["y"] + item["fontSize"] * (1 + 1.3 * index)
                    bits.append(f'<text x="{item["x"]}" y="{baseline}" font-size="{item["fontSize"]}" '
                                f'fill="{color}">{escape(line)}</text>')
            elif item["type"] == "arrow":
                tone = next(name for name, values in TONES.items() if values[2] == color)
                points = [(item["x"] + px, item["y"] + py) for px, py in item["points"]]
                path = "M" + " L".join(f"{px} {py}" for px, py in points)
                start = f' marker-start="url(#arrow-{tone})"' if item["startArrowhead"] else ''
                dash = ' stroke-dasharray="8 6"' if item["strokeStyle"] == "dashed" else ''
                bits.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="2.5" '
                            f'stroke-linejoin="round" stroke-linecap="round" '
                            f'marker-end="url(#arrow-{tone})"{start}{dash}/>')
        bits.append('</g></svg>')
        return "\n".join(bits) + "\n"


def build():
    b = Board()
    overview = b.frame("overview", "Система целиком · клиент / сервер / провайдер", 0, 0, 2440, 1480)
    b.text(60, 40, "Project A / Agent Runtime", 46, width=1500)
    b.text(60, 108, "Клиент, свой харнесс и одноразовые сандбоксы — вся система на одной доске.",
           24, MUTED, 1850)
    b.text(2020, 64, "СРЕЗ РЕАЛИЗАЦИИ\n01.12.2026", 19, MUTED, 350)
    for x, tone, text in ((60, "blue", "Управление"), (450, "green", "Файлы"),
                          (790, "purple", "Модель"), (1140, "orange", "Контроль и очистка"),
                          (1670, "slate", "Хранение")):
        b.arrow([(x, 195), (x + 50, 195)], tone)
        b.text(x + 68, 180, text, 20, TONES[tone][2], 350)

    b.region(60, 245, 360, 1140, "КЛИЕНТ · LINUX", "Исходная папка остаётся здесь", "blue")
    b.region(470, 245, 1500, 1140, "СЕРВЕР · LINUX / VM",
             "Compose: 4 HTTP-сервиса + watchdog. SSH / FUSE / Docker Engine — на хосте.", "slate")
    b.region(2020, 245, 360, 420, "ПРОВАЙДЕР", "Внешняя API-модель", "purple")
    b.rect(495, 335, 1435, 310, "#ffffff", "#d5ddeb", strokeStyle="dashed", opacity=75)
    b.text(515, 347, "КОНТУР ЗАПРОСОВ И МОДЕЛИ  /  JSON RPC v0", 16, MUTED, 700)

    b.card("client", 90, 390, 300, 190, "Desktop / CLI",
           ["Чат, события, история", "Выбор папки · ro / rw", "Cancel · reconnect"],
           kicker="client/desktop.py · api.py")
    b.card("gateway", 520, 390, 290, 190, "Gateway",
           ["Bearer → principal", "Владелец сессии", "JSON RPC + SSE"],
           kicker="runtime/gateway.py")
    b.card("harness", 920, 390, 420, 240, "Свой harness",
           ["Контекст и цикл модели", "Проверка tools и аргументов", "Policy · лимиты · один result", "История и metadata-трейсы"],
           "purple", "runtime/harness.py")
    b.card("proxy", 1530, 390, 340, 190, "LLM proxy",
           ["Только здесь provider key", "live / replay / recorded", "Адаптер API · usage"],
           "purple", "runtime/llm_proxy.py")
    b.card("provider", 2050, 390, 300, 190, "Модель LLM",
           ["messages + tools", "Ответ или tool calls", "В эксперименте: DeepSeek"],
           "purple", "HTTPS / chat completions", size=18)
    b.arrow([(390, 475), (520, 475)], start="client", end="gateway", both=True)
    b.label(405, 422, "SSH -L\nRPC / SSE", 115)
    b.arrow([(810, 475), (920, 475)], start="gateway", end="harness", both=True)
    b.label(824, 423, "internal\nRPC", 95)
    b.arrow([(1340, 475), (1530, 475)], "purple", "harness", "proxy", True)
    b.label(1365, 442, "complete", 155, "purple")
    b.arrow([(1870, 475), (2050, 475)], "purple", "proxy", "provider", True)
    b.label(1900, 442, "HTTPS", 135, "purple")
    b.text(520, 598, "127.0.0.1:18080\nЕдинственный published port", 16, MUTED, 360)

    b.card("folder", 90, 760, 300, 190, "Папка клиента",
           ["Оригиналы и результаты", "Правки видны в обе стороны", "Без копии на сервере"],
           "green", "Выбранный workspace", size=18)
    b.arrow([(240, 580), (240, 760)], "blue", "client", "folder")
    b.label(255, 650, "выбор", 120)
    b.text(90, 995, "Экспорт: 256 MiB · 4096 entries\n.git скрыт · symlink запрещён\nWebDAV-подмножество, не POSIX", 17, MUTED, 310)
    b.card("export", 90, 1140, 300, 190, "WebDAV export",
           ["Loopback · свой credential", "ro / rw · квоты", "PUT → atomic replace"],
           "green", "client/workspace_server.py", size=18)
    b.arrow([(90, 855), (75, 855), (75, 1235), (90, 1235)],
            "green", "folder", "export", True)

    b.card("mount", 520, 760, 300, 190, "SSH / mount guard",
           ["Helper владеет сессией", "Guard следит за туннелем", "EOF → revoke и unmount"],
           "orange", "Host-процессы вне Compose", size=18)
    b.arrow([(390, 550), (450, 550), (450, 705), (670, 705), (670, 760)],
            "blue", "client", "mount")
    b.label(485, 673, "SSH: жизненный цикл", 300)
    b.card("fuse", 520, 1140, 350, 190, "rclone / FUSE",
           ["Серверный mount + lease", "Без дискового VFS-кеша", "Исходные данные у клиента"],
           "green", "rclone 1.68.2 · mount_guard", size=18)
    b.arrow([(390, 1235), (520, 1235)], "green", "export", "fuse", True)
    b.label(407, 1180, "SSH -R\nWebDAV", 110, "green")
    b.arrow([(670, 950), (670, 1140)], "orange", "mount", "fuse", dashed=True)
    b.label(687, 1026, "lease\ncleanup", 150, "orange")

    b.card("manager", 920, 760, 350, 170, "Sandbox manager",
           ["Операции и блокировка папки", "Deadline · cancel · cleanup", "Доступ к Docker socket"],
           "orange", "runtime/sandbox_manager.py", size=18)
    b.arrow([(1040, 630), (1040, 760)], "blue", "harness", "manager", True)
    b.label(1060, 668, "start / events\ncancel / release", 260)
    b.card("engine", 1050, 980, 430, 110, "Docker Engine",
           ["Создать / остановить / удалить контейнер"],
           "orange", size=18)
    b.arrow([(1110, 930), (1110, 980)], "orange", "manager", "engine")
    b.label(1126, 945, "Docker API", 200, "orange")
    b.card("watchdog", 1530, 980, 340, 170, "Watchdog",
           ["Отдельно от manager", "Проверяет deadline и lease", "Тоже имеет Docker socket"],
           "orange", "runtime/sandbox_watchdog.py", size=18)
    b.arrow([(1530, 1035), (1480, 1035)], "orange", "watchdog", "engine", dashed=True)
    b.card("sandbox", 1050, 1160, 430, 170, "Контейнер инструмента",
           ["Новый на каждую операцию · /work", "non-root · no network · read-only root", "1 CPU · 256 MiB · 64 PIDs"],
           "green", "RunCommand / ReadFile / WriteFile", size=18)
    b.arrow([(1265, 1090), (1265, 1160)], "orange", "engine", "sandbox")
    b.label(1280, 1110, "create / remove", 210, "orange")
    b.arrow([(870, 1235), (1050, 1235)], "green", "fuse", "sandbox", True)
    b.label(890, 1200, "bind → /work", 160, "green")

    b.rect(1530, 685, 340, 245, "#f1f5fa", "#b7c6d8", id="storage")
    b.text(1552, 704, "Хранилища harness", 25, INK, 296)
    b.text(1552, 752, "SQLite · volume history", 21, TONES["slate"][2], 296)
    b.text(1552, 787, "user / final assistant / статусы", 18, MUTED, 296)
    b.text(1552, 835, "JSONL · volume traces", 21, TONES["slate"][2], 296)
    b.text(1552, 870, "ID · исходы · время · токены\nБез prompts и tool output", 18, MUTED, 296)
    b.arrow([(1340, 595), (1430, 595), (1430, 805), (1530, 805)],
            "slate", "harness", "storage")
    b.label(1445, 665, "запись", 95, "slate")

    b.card("boundary-note", 2020, 715, 360, 285, "Границы доступа",
           ["Клиент: CLIENT_TOKEN", "Внутри: INTERNAL_TOKEN", "Provider key: только proxy", "Socket: manager + watchdog", "Sandbox: ни ключей, ни БД,", "ни Docker socket"],
           "slate", size=18)
    b.card("limits-note", 2020, 1030, 360, 355, "Важные ограничения",
           ["SQLite переживает restart,", "но не возобновляет сессию.", "", "Cancel останавливает процесс,", "а уже записанные файлы остаются.", "", "Неясный исход команды:", "без автоматического повтора.", "События есть, token-stream нет."],
           "slate", size=18)
    b.text(60, 1415, "Основной сценарий: две Linux-машины через SSH. Локальный RW bind — только при ALLOW_LOCAL_RW=1.",
           19, MUTED, 2300)

    loop = b.frame("agent-loop", "Внутри harness · цикл и три policy", 60, 1550, 1120, 760)
    b.rect(60, 1550, 1120, 760, PAPER, "#d6e0ed")
    b.text(90, 1580, "Как агент выполняет запрос", 32, width=1030)
    b.card("loop-input", 90, 1660, 300, 130, "Запрос и контекст",
           ["SYSTEM + user + assistant", "Tool results в текущей сессии"], size=18)
    b.card("loop-model", 450, 1660, 300, 130, "Вызов модели",
           ["Контекст + схемы tools", "Через LLM proxy"], "purple", size=18)
    b.card("loop-gate", 810, 1660, 300, 130, "Policy gate",
           ["Разрешён ли финал?", "Зависит от выбранной policy"], "purple", size=18)
    b.arrow([(390, 1725), (450, 1725)], "blue", "loop-input", "loop-model")
    b.arrow([(750, 1725), (810, 1725)], "purple", "loop-model", "loop-gate")
    b.card("loop-tool", 450, 1880, 300, 135, "Исполнить tool",
           ["Аргументы → manager", "Контейнер → tool result"], "green", size=18)
    b.card("loop-final", 810, 1880, 300, 135, "Один final result",
           ["Ответ / ошибка → клиент", "Архив + метрики + исход"], "slate", size=18)
    b.arrow([(600, 1790), (600, 1880)], "green", "loop-model", "loop-tool")
    b.label(614, 1818, "tool calls", 170, "green")
    b.arrow([(450, 1945), (410, 1945), (410, 1825), (480, 1825), (480, 1790)],
            "green", "loop-tool", "loop-model")
    b.label(100, 1868, "Результат инструмента\nдобавляется в контекст.\nМодель выбирает\nследующий шаг.", 285, "green")
    b.arrow([(960, 1790), (960, 1880)], "purple", "loop-gate", "loop-final")
    b.label(976, 1818, "финал\nразрешён", 100, "purple")
    b.card("policy-baseline", 90, 2070, 300, 150, "baseline",
           ["Модель выбирает tools", "или окончательный ответ"], "purple", size=18)
    b.card("policy-plan", 450, 2070, 300, 150, "plan-execute",
           ["Сначала план без tools,", "затем исполнение"], "purple", size=18)
    b.card("policy-verify", 810, 2070, 300, 150, "verify-final",
           ["Первый финал → успешный", "tool → новый финал"], "purple", size=18)
    b.text(90, 2250, "Общий бюджет: 16 model calls · run 600 s · tool ≤ 30 s · context ≤ 180 000 символов.",
           18, MUTED, 1030)

    evaluation = b.frame("evaluation", "БАФ и независимая оценка", 1240, 1550, 1140, 760)
    b.rect(1240, 1550, 1140, 760, PAPER, "#d6e0ed")
    b.text(1270, 1580, "Как проверяется результат", 32, width=1030)
    b.card("baf", 1270, 1660, 310, 180, "39 задач БАФ",
           ["24 общих задачи B1–B8", "8 собственных вариантов", "3 задачи B9 + 4 C1–C4"],
           "blue", "baf/ · fixtures + checkers", size=18)
    b.card("campaign", 1630, 1660, 310, 180, "План сравнения",
           ["3 policy × одна модель", "39 задач × 3 повтора", "Свежая папка на попытку"],
           "purple", "scripts/cp3_campaign.py", size=18)
    b.card("grader", 1990, 1660, 310, 180, "Независимый grader",
           ["Проверяет данные / файлы", "B6, C1, C3: отдельный Docker", "53 скрытых входных вектора"],
           "green", "Checker не доступен агенту", size=17)
    b.arrow([(1580, 1750), (1630, 1750)], "blue", "baf", "campaign")
    b.arrow([(1940, 1750), (1990, 1750)], "green", "campaign", "grader")
    b.card("ci", 1270, 1910, 490, 165, "CI и инфраструктура",
           ["GUI / CLI: подключение, отмена, reconnect", "Изоляция, лимиты, сбои, cleanup, mount", "Replay проверяет runtime, а не качество LLM"],
           "slate", size=18)
    b.card("metrics", 1810, 1910, 490, 165, "Матрица и доказательства",
           ["Успех по задачам и парам · разброс", "Токены · время · исходы · сырые события", "Код и конфигурация связаны manifest"],
           "slate", size=18)
    b.arrow([(2145, 1840), (2145, 1910)], "green", "grader", "metrics")
    b.text(1270, 2135, "Сравниваются стратегии управления одной моделью.\nПлан и verify расходуют тот же общий бюджет.\nУспешный verify-tool не заменяет независимый checker.",
           22, MUTED, 1030)
    b.text(1270, 2250, "Эта доска показывает устройство и метод эксперимента; результаты прогонов здесь не заявлены.",
           18, MUTED, 1030)

    b.validate()
    # Excalidraw expects each frame after its contiguous block of children.
    ordered = []
    for frame in b.frames:
        ordered.extend(el for el in b.elements if el["frameId"] == frame["id"])
        ordered.append(frame)
    assert len(ordered) == len(b.elements)
    scene = {
        "type": "excalidraw", "version": 2, "source": "https://excalidraw.com",
        "elements": ordered,
        "appState": {
            "viewBackgroundColor": PAPER, "theme": "light", "gridSize": None,
            "zoom": {"value": 0.5}, "scrollX": 0, "scrollY": 0,
            "frameRendering": {"enabled": True, "clip": True, "name": True, "outline": True},
        },
        "files": {},
    }
    (BASE / "project-a-architecture.excalidraw").write_text(
        json.dumps(scene, ensure_ascii=False, indent=2) + "\n")
    (BASE / "project-a-architecture.svg").write_text(b.svg())
    for frame, filename in ((overview, "project-a-overview.svg"),
                             (loop, "project-a-agent-loop.svg"),
                             (evaluation, "project-a-evaluation.svg")):
        (BASE / filename).write_text(b.svg(frame))
    print(f"Created editable board: {len(b.elements)} elements, {len(b.frames)} frames; bindings verified.")


if __name__ == "__main__":
    build()
