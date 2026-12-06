"""Presentation for the native client; no network or session management lives here."""
import json


COLORS = {
    "background": "#0b1120", "panel": "#111b2e", "input": "#0c1526",
    "border": "#25324a", "text": "#e9effa", "muted": "#a0afc8",
    "accent": "#89b9ff", "button": "#94beff", "button_text": "#10213c",
    "hover": "#aecfff", "success": "#8bdbc0", "error": "#ffadb5",
    "code": "#17243a", "selection": "#304b75",
}


def apply_theme(root):
    """Use Tk's bundled widgets and installed fonts, with no extra dependencies."""
    from tkinter import font, ttk

    families = set(font.families(root))
    sans = next((name for name in ("Noto Sans", "Segoe UI", "DejaVu Sans")
                 if name in families), font.nametofont("TkDefaultFont").actual("family"))
    mono = next((name for name in ("Noto Sans Mono", "Consolas", "DejaVu Sans Mono")
                 if name in families), font.nametofont("TkFixedFont").actual("family"))
    font.nametofont("TkDefaultFont").configure(family=sans, size=11)
    font.nametofont("TkTextFont").configure(family=sans, size=12)
    font.nametofont("TkFixedFont").configure(family=mono, size=11)
    root.configure(background=COLORS["background"])
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=COLORS["background"], foreground=COLORS["text"],
                    font="TkDefaultFont", bordercolor=COLORS["border"],
                    lightcolor=COLORS["border"], darkcolor=COLORS["border"])
    style.configure("TFrame", background=COLORS["background"])
    style.configure("Panel.TFrame", background=COLORS["panel"])
    style.configure("TLabel", background=COLORS["background"], foreground=COLORS["text"])
    style.configure("Muted.TLabel", foreground=COLORS["muted"])
    style.configure("Panel.TLabel", background=COLORS["panel"])
    style.configure("PanelMuted.TLabel", background=COLORS["panel"], foreground=COLORS["muted"])
    style.configure("Title.TLabel", font=(sans, 21, "bold"))
    style.configure("Heading.TLabel", font=(sans, 13, "bold"))
    style.configure("PanelHeading.TLabel", background=COLORS["panel"], font=(sans, 12, "bold"))
    style.configure("Brand.TLabel", background=COLORS["panel"], foreground=COLORS["accent"],
                    font=(sans, 16, "bold"))
    style.configure("TButton", background=COLORS["code"], foreground=COLORS["text"],
                    borderwidth=1, padding=(12, 6), relief="flat", focusthickness=2,
                    focuscolor=COLORS["accent"])
    style.map("TButton", background=[("disabled", COLORS["panel"]), ("active", COLORS["selection"])],
              foreground=[("disabled", COLORS["muted"])])
    style.configure("Accent.TButton", background=COLORS["button"], foreground=COLORS["button_text"],
                    font=(sans, 11, "bold"))
    style.map("Accent.TButton", background=[("disabled", COLORS["code"]), ("active", COLORS["hover"])],
              foreground=[("disabled", COLORS["muted"]), ("active", COLORS["button_text"])])
    style.configure("Danger.TButton", foreground=COLORS["error"])
    style.configure("TEntry", fieldbackground=COLORS["input"], foreground=COLORS["text"],
                    insertcolor=COLORS["text"], padding=6, borderwidth=1)
    style.map("TEntry", fieldbackground=[("readonly", COLORS["input"])],
              bordercolor=[("focus", COLORS["accent"])])
    style.configure("TCombobox", fieldbackground=COLORS["input"], background=COLORS["code"],
                    foreground=COLORS["text"], arrowcolor=COLORS["muted"], padding=5)
    style.map("TCombobox", fieldbackground=[("readonly", COLORS["input"])],
              foreground=[("readonly", COLORS["text"])], selectbackground=[("readonly", COLORS["input"])],
              selectforeground=[("readonly", COLORS["text"])])
    root.option_add("*TCombobox*Listbox.background", COLORS["input"])
    root.option_add("*TCombobox*Listbox.foreground", COLORS["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", COLORS["selection"])
    style.configure("TNotebook", background=COLORS["background"], borderwidth=0, tabmargins=(0, 0, 0, 10))
    style.configure("TNotebook.Tab", background=COLORS["background"], foreground=COLORS["muted"],
                    padding=(16, 9), borderwidth=0)
    style.map("TNotebook.Tab", background=[("selected", COLORS["code"])],
              foreground=[("selected", COLORS["text"])])
    style.configure("Vertical.TScrollbar", background=COLORS["border"], troughcolor=COLORS["background"],
                    arrowcolor=COLORS["muted"], borderwidth=0, arrowsize=12)
    style.configure("TSeparator", background=COLORS["border"])


def text_area(parent, **options):
    from tkinter.scrolledtext import ScrolledText

    widget = ScrolledText(parent, background=COLORS["background"], foreground=COLORS["text"],
                          insertbackground=COLORS["accent"], selectbackground=COLORS["selection"],
                          selectforeground=COLORS["text"], relief="flat", borderwidth=0,
                          highlightthickness=0, padx=22, pady=18, font="TkTextFont", **options)
    # ScrolledText uses a classic Tk scrollbar rather than a ttk scrollbar.
    widget.vbar.configure(background=COLORS["border"], troughcolor=COLORS["background"],
                          activebackground=COLORS["selection"], highlightthickness=0, borderwidth=0)
    return widget


def result_message(event):
    """Keep failed outcomes and persistence errors visible beside any partial text."""
    outcome = event.get("outcome", "unknown")
    text = event.get("text") or ""
    error = event.get("error") or {}
    if error:
        text += ("\n\n" if text else "") + error.get("message", str(error))
    if not text:
        text = {"success": "Request completed.",
                "cancelled": "Run cancelled. Connect again to start a new session."}.get(
                    outcome, "Run ended: " + outcome)
    if event.get("history_persisted") is False and not error:
        text += "\n\nThe response could not be saved to history."
    metadata = [outcome.capitalize()]
    if "duration_ms" in event:
        metadata.append(f"{event['duration_ms'] / 1000:.1f}s")
    if "tool_calls" in event:
        metadata.append(f"{event['tool_calls']} tool calls")
    if "tokens" in event:
        metadata.append(f"{event['tokens']:,} tokens")
    return text, "  ·  ".join(metadata), outcome != "success" or bool(error)


def format_plan(snapshot):
    """Render server text literally, without chat Markdown or executable markup."""
    if snapshot is None:
        return "No plan saved for this run."
    heading = f"State: {snapshot['state']} · Revision: {snapshot['revision']}"
    lines = [heading, ""]
    lines.extend(f"[{item['status']}] {item['id']}: {item['content']}"
                 for item in snapshot["items"])
    if not snapshot["items"]:
        lines.append("No plan items yet.")
    return "\n".join(lines)


class PlanState:
    """Track one session/run; ignore replayed starts and older plan revisions."""
    def __init__(self):
        self.reset(None)

    def reset(self, session_id):
        self.session_id, self.run_id = session_id, None
        self.snapshot, self.revision = None, -1
        self.last_plan_seq, self.notice = -1, ""
        self.started = self.awaiting_start = False
        self.last_started_seq = -1
        self.retired_runs = set()

    def begin(self, session_id, run_id):
        if session_id != self.session_id:
            self.reset(session_id)
        if self.run_id and self.run_id != run_id:
            self.retired_runs.add(self.run_id)
        self.run_id, self.snapshot, self.revision = run_id, None, -1
        self.last_plan_seq, self.notice = -1, ""
        self.started, self.awaiting_start = False, True

    def apply(self, event):
        if event.get("session_id") != self.session_id:
            return False
        run_id = event.get("run_id")
        if event.get("type") == "started":
            seq = event.get("seq", -1)
            if (not run_id or run_id in self.retired_runs
                    or type(seq) is not int or seq <= self.last_started_seq):
                return False
            if run_id != self.run_id:
                # The message RPC may already have selected a newer run before
                # replay of a previous run reaches the UI queue.
                if self.awaiting_start:
                    return False
                self.begin(self.session_id, run_id)
            self.last_started_seq = seq
            self.awaiting_start = False
            if self.started:
                return False
            self.started = True
            return self.snapshot is None
        if run_id != self.run_id or self.run_id is None:
            return False
        seq = event.get("seq", -1)
        if type(seq) is not int or seq <= self.last_plan_seq:
            return False
        if event.get("type") == "result":
            if event.get("plan_persisted") is False:
                self.notice = "Error: final plan state could not be saved. Showing the last received snapshot."
            elif (self.snapshot and self.snapshot["state"] == "running"
                  and event.get("outcome") in ("error", "cancelled")):
                self.notice = "Run ended: " + event["outcome"] + ". No terminal plan snapshot was received."
            else:
                return False
            self.last_plan_seq = seq
            return True
        if event.get("type") != "plan":
            return False
        snapshot = event.get("plan")
        if not isinstance(snapshot, dict):
            return False
        revision = snapshot.get("revision")
        if (snapshot.get("session_id") != self.session_id
                or snapshot.get("run_id") != self.run_id
                or type(revision) is not int or revision < self.revision):
            return False
        self.last_plan_seq = seq
        if self.snapshot:
            terminal = {"success", "error", "cancelled", "interrupted"}
            if self.snapshot["state"] in terminal:
                return False
            if revision == self.revision and not (
                    self.snapshot["state"] == "running" and snapshot.get("state") in terminal
                    and snapshot.get("items") == self.snapshot["items"]):
                return False
        self.snapshot, self.revision = snapshot, revision
        self.notice = ""
        return True


class ChatView:
    """Own widgets and rendering; the desktop controller supplies all callbacks."""
    def __init__(self, root, values, remote):
        import tkinter as tk
        from tkinter import font, ttk

        apply_theme(root)
        root.title("Project A · Agent workspace")
        root.geometry("1180x820")
        root.minsize(860, 680)
        root.columnconfigure(1, weight=1)
        root.rowconfigure(0, weight=1)
        self.connection = tk.StringVar(value="Not connected")
        self.session = tk.StringVar(value="No active session")
        self.model = tk.StringVar(value="Model shown after first run")
        self.activity = tk.StringVar(value="Connect a workspace to get started")
        self.plan_state = PlanState()
        rail = ttk.Frame(root, style="Panel.TFrame", width=282)
        rail.grid(row=0, column=0, sticky="nsew")
        rail.grid_propagate(False)
        rail.columnconfigure(0, weight=1)
        rail.rowconfigure(0, weight=1)
        canvas = tk.Canvas(rail, background=COLORS["panel"], highlightthickness=0, width=282)
        canvas.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(rail, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        sidebar = ttk.Frame(canvas, style="Panel.TFrame", padding=(20, 18))
        panel = canvas.create_window(0, 0, anchor="nw", window=sidebar)

        def resize_sidebar(_event=None):
            needed, available = sidebar.winfo_reqheight(), canvas.winfo_height()
            canvas.itemconfigure(panel, width=canvas.winfo_width(), height=max(needed, available))
            canvas.configure(scrollregion=(0, 0, canvas.winfo_width(), max(needed, available)))
            if needed > available:
                scroll.grid(row=0, column=1, sticky="ns")
            else:
                scroll.grid_remove()
                canvas.yview_moveto(0)

        canvas.bind("<Configure>", resize_sidebar)
        sidebar.bind("<Configure>", resize_sidebar)
        sidebar.columnconfigure(0, weight=1)
        sidebar.rowconfigure(17, weight=1)
        ttk.Label(sidebar, text="A /  PROJECT A", style="Brand.TLabel").grid(row=0, sticky="w")
        ttk.Label(sidebar, text="ITMO  /  AGENT RUNTIME", style="PanelMuted.TLabel").grid(row=1, sticky="w", pady=(4, 16))
        ttk.Label(sidebar, text="Connection", style="PanelHeading.TLabel").grid(row=2, sticky="w")
        for row, key, label in ((3, "server", "SSH host" if remote else "Server"),
                                (5, "token", "Access token"), (7, "folder", "Workspace folder")):
            ttk.Label(sidebar, text=label, style="PanelMuted.TLabel").grid(row=row, sticky="w", pady=(6, 4))
            ttk.Entry(sidebar, textvariable=values[key], width=22,
                      show="•" if key == "token" else "",
                      state="readonly" if remote and key == "server" else "normal").grid(row=row + 1, sticky="ew")
        self.choose = ttk.Button(sidebar, text="Browse folders…")
        self.choose.grid(row=9, sticky="ew", pady=(6, 4))
        ttk.Label(sidebar, text="Local folder shared over SSH" if remote else "Folder on the server",
                  style="PanelMuted.TLabel", wraplength=220).grid(row=10, sticky="w", pady=(0, 8))
        access = ttk.Frame(sidebar, style="Panel.TFrame")
        access.grid(row=11, sticky="ew")
        ttk.Label(access, text="Access", style="PanelMuted.TLabel").pack(side="left")
        ttk.Combobox(access, textvariable=values["mode"], values=["rw", "ro"],
                     state="readonly", width=5).pack(side="right")
        self.connect = ttk.Button(sidebar, text="Connect workspace", style="Accent.TButton")
        self.connect.grid(row=12, sticky="ew", pady=(10, 12))
        ttk.Separator(sidebar).grid(row=13, sticky="ew", pady=(0, 12))
        ttk.Label(sidebar, text="Session", style="PanelHeading.TLabel").grid(row=14, sticky="w")
        ttk.Label(sidebar, textvariable=self.session, style="PanelMuted.TLabel",
                  wraplength=220).grid(row=15, sticky="w", pady=(6, 6))
        ttk.Label(sidebar, textvariable=self.model, style="PanelMuted.TLabel",
                  wraplength=220).grid(row=16, sticky="w", pady=(0, 14))
        self.history = ttk.Button(sidebar, text="Conversation history")
        self.history.grid(row=18, sticky="ew", pady=(12, 0))

        def scroll_sidebar(event):
            if sidebar.winfo_reqheight() > canvas.winfo_height():
                direction = (-1 if event.num == 4 else 1) if event.num in (4, 5) else (-1 if event.delta > 0 else 1)
                canvas.yview_scroll(direction, "units")
                return "break"

        def reveal_control(event):
            top = event.widget.winfo_rooty() - sidebar.winfo_rooty()
            bottom = top + event.widget.winfo_height()
            visible = canvas.canvasy(0)
            if top < visible or bottom > visible + canvas.winfo_height():
                canvas.yview_moveto(max(0, top - 18) / max(1, sidebar.winfo_height()))

        def bind_sidebar(widget):
            for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                widget.bind(sequence, scroll_sidebar, add="+")
            widget.bind("<FocusIn>", reveal_control, add="+")
            for child in widget.winfo_children():
                bind_sidebar(child)

        bind_sidebar(rail)
        main = ttk.Frame(root, padding=(26, 24, 26, 16))
        main.grid(row=0, column=1, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.rowconfigure(2, weight=1)
        header = ttk.Frame(main)
        header.grid(row=0, sticky="ew")
        ttk.Label(header, text="Let's build something.", style="Title.TLabel").pack(side="left")
        self.status_label = ttk.Label(header, textvariable=self.connection, style="Muted.TLabel")
        self.status_label.pack(side="right", padx=(12, 0))
        ttk.Label(main, text="One workspace. A conversation. Your agent at work.",
                  style="Muted.TLabel").grid(row=1, sticky="w", pady=(6, 20))
        tabs = ttk.Notebook(main)
        tabs.grid(row=2, sticky="nsew")
        chat_panel, events_panel, plan_panel = (ttk.Frame(tabs) for _ in range(3))
        tabs.add(chat_panel, text="Conversation")
        tabs.add(plan_panel, text="Plan")
        tabs.add(events_panel, text="Events")
        self.plan = text_area(plan_panel, wrap="word", state="disabled", width=30, height=6)
        self.plan.pack(fill="both", expand=True)
        self.render_plan()
        self.output = text_area(chat_panel, wrap="word", state="disabled", width=30, height=6)
        self.output.pack(fill="both", expand=True)
        self.events = text_area(events_panel, wrap="word", state="disabled", width=30,
                                height=6)
        self.events.configure(font="TkFixedFont")
        self.events.pack(fill="both", expand=True)
        self.output.tag_configure("user_role", foreground=COLORS["accent"],
                                  font=(font.nametofont("TkDefaultFont").actual("family"), 11, "bold"), spacing1=20, spacing3=8)
        self.output.tag_configure("assistant_role", foreground=COLORS["success"],
                                  font=(font.nametofont("TkDefaultFont").actual("family"), 11, "bold"), spacing1=20, spacing3=8)
        self.output.tag_configure("body", spacing1=3, spacing3=8, lmargin1=0, lmargin2=0)
        self.output.tag_configure("meta", foreground=COLORS["muted"], font="TkDefaultFont", spacing3=16)
        self.output.tag_configure("error", foreground=COLORS["error"])
        self.output.tag_configure("code", font="TkFixedFont", background=COLORS["code"],
                                  lmargin1=12, lmargin2=12, rmargin=12, spacing1=8, spacing3=8)
        self.welcome = ttk.Frame(chat_panel, padding=16)
        self.welcome.place(relx=0.5, rely=0.42, anchor="center")
        ttk.Label(self.welcome, text="✦", foreground=COLORS["accent"],
                  font=(font.nametofont("TkDefaultFont").actual("family"), 34)).pack(pady=(0, 12))
        ttk.Label(self.welcome, text="A little context. A lot of possibility.",
                  style="Heading.TLabel").pack()
        ttk.Label(self.welcome, text="Connect a folder and tell your agent what to do.\n"
                  "Read files, make changes, or work through an idea.", style="Muted.TLabel",
                  justify="center", wraplength=410).pack(pady=(10, 0))
        self._empty = True
        toolbar = ttk.Frame(main)
        toolbar.grid(row=3, sticky="ew", pady=(10, 12))
        self.reconnect = ttk.Button(toolbar, text="Reconnect events")
        self.reconnect.pack(side="left")
        self.cancel = ttk.Button(toolbar, text="Cancel run", style="Danger.TButton")
        self.cancel.pack(side="right")
        composer = ttk.Frame(main, style="Panel.TFrame", padding=12)
        composer.grid(row=4, sticky="ew")
        composer.columnconfigure(0, weight=1)
        self.prompt = tk.Text(composer, height=3, width=20, wrap="word", background=COLORS["panel"],
                              foreground=COLORS["text"], insertbackground=COLORS["accent"],
                              selectbackground=COLORS["selection"], font="TkTextFont", relief="flat",
                              highlightthickness=0, padx=4, pady=4, undo=True)
        self.prompt.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(composer, text="Your request  ·  Ctrl+Enter to send", style="PanelMuted.TLabel").grid(
            row=1, column=0, sticky="w", pady=(10, 0))
        self.send = ttk.Button(composer, text="Send message", style="Accent.TButton")
        self.send.grid(row=1, column=1, sticky="e", padx=(12, 0), pady=(10, 0))
        ttk.Label(main, textvariable=self.activity, style="Muted.TLabel").grid(row=5, sticky="w", pady=(10, 0))

    def _append(self, widget, text, tag=None):
        follow = widget.yview()[1] >= 0.98
        widget.configure(state="normal")
        widget.insert("end", text, tag or ())
        if follow:
            widget.see("end")
        widget.configure(state="disabled")

    def message(self, role, text, metadata="", error=False):
        if self._empty:
            self.welcome.place_forget()
            self._empty = False
        self._append(self.output, "YOU\n" if role == "user" else "AGENT\n", role + "_role")
        # Preserve code verbatim while giving fenced blocks a distinct surface.
        parts = text.split("```")
        for index, part in enumerate(parts):
            if index % 2:
                language, newline, code = part.partition("\n")
                if newline and all(char.isalnum() or char in "_+.#-" for char in language.strip()):
                    part = code
                self._append(self.output, part, "code")
            else:
                self._append(self.output, part, "error" if error else "body")
        self._append(self.output, "\n")
        if metadata:
            self._append(self.output, metadata + "\n", "meta")

    def notice(self, text):
        if self._empty:
            self.welcome.place_forget()
            self._empty = False
        self._append(self.output, text + "\n\n", "meta")

    def reset_plan(self, session_id):
        self.plan_state.reset(session_id)
        self.render_plan()

    def start_run(self, session_id, run_id):
        self.plan_state.begin(session_id, run_id)
        self.render_plan()

    def render_plan(self):
        self.plan.configure(state="normal")
        self.plan.delete("1.0", "end")
        text = format_plan(self.plan_state.snapshot)
        if self.plan_state.notice:
            text = self.plan_state.notice + "\n\n" + text
        self.plan.insert("end", text)
        self.plan.configure(state="disabled")

    def event(self, event):
        if self.plan_state.apply(event):
            self.render_plan()
        self._append(self.events, json.dumps(event, ensure_ascii=False, indent=2) + "\n\n")
        kind = event.get("type")
        if kind == "started":
            self.activity.set("Agent is working…")
        elif kind == "model":
            self.model.set(event.get("model", "Model") + "\n" + event.get("provider", ""))
            self.activity.set("Agent is planning the next step…")
        elif kind == "tool_start":
            tool = event.get("tool", "Tool")
            self.activity.set("Running " + tool + "…")
            self.notice("Tool  ·  " + tool)
        elif kind == "result":
            text, metadata, error = result_message(event)
            self.message("assistant", text, metadata, error)
            self.activity.set(metadata)

    def update_controls(self, state):
        busy = state["watching"] or state["connecting"]
        connected = bool(state["session"]) and not state.get("disconnect_reported")
        self.connect.configure(state="disabled" if busy else "normal")
        self.send.configure(state="normal" if connected and not busy else "disabled")
        self.reconnect.configure(state="normal" if state["run"] and not busy and connected else "disabled")
        self.cancel.configure(state="normal" if connected and not state["connecting"] else "disabled")
        if state["connecting"]:
            label, color = "Connecting…", COLORS["accent"]
        elif state.get("disconnect_reported"):
            label, color = "Disconnected", COLORS["error"]
        elif state["watching"]:
            label, color = "Working…", COLORS["accent"]
        elif connected:
            label, color = "Connected", COLORS["success"]
        else:
            label, color = "Not connected", COLORS["muted"]
        self.connection.set(label)
        self.status_label.configure(foreground=color)
