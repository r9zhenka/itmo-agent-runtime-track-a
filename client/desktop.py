"""Tk is included in Python distributions; Linux may require python3-tk."""
import json
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from runtime.common import Fault
from .api import Client, validate_workspace
from .presentation import ChatView, COLORS, format_plan, text_area



class HistoryWindow:
    """Read-only, paginated history; all Tk work stays on the UI thread."""
    def __init__(self, parent, client):
        self.client = client
        self.window = tk.Toplevel(parent)
        self.window.title("Conversation history")
        self.window.geometry("1060x680")
        self.window.minsize(780, 520)
        self.window.configure(background=COLORS["background"])
        self.window.columnconfigure(1, weight=1)
        self.window.rowconfigure(1, weight=1)
        self.closed = False
        self.replies = queue.Queue()
        self.conversations = []
        self.selected = None
        self.before = self.after = None
        self.list_generation = self.message_generation = self.plan_generation = 0
        self.run_ids = []
        self.plan_run = tk.StringVar(value="")
        self.loading_list = self.loading_messages = False
        self.status = tk.StringVar(value="")
        ttk.Label(self.window, text="Conversation history", style="Title.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=20, pady=20)
        self.listbox = tk.Listbox(self.window, width=32, exportselection=False,
                                  background=COLORS["panel"], foreground=COLORS["text"],
                                  selectbackground=COLORS["selection"], selectforeground=COLORS["text"],
                                  font="TkDefaultFont", relief="flat", borderwidth=0,
                                  highlightthickness=1, highlightbackground=COLORS["border"],
                                  highlightcolor=COLORS["accent"], activestyle="none")
        self.listbox.grid(row=1, column=0, sticky="nsew", padx=8)
        self.listbox.bind("<<ListboxSelect>>", self.select)
        tabs = ttk.Notebook(self.window)
        tabs.grid(row=1, column=1, sticky="nsew", padx=(0, 8))
        messages_panel, plan_panel = ttk.Frame(tabs), ttk.Frame(tabs)
        tabs.add(messages_panel, text="Messages")
        tabs.add(plan_panel, text="Saved plan")
        self.transcript = text_area(messages_panel, wrap="word", state="disabled", width=30)
        self.transcript.pack(fill="both", expand=True)
        self.saved_plan = text_area(plan_panel, wrap="word", state="disabled", width=30)
        self.saved_plan.pack(fill="both", expand=True)
        controls = ttk.Frame(self.window)
        controls.grid(row=2, column=0, columnspan=2, sticky="ew", padx=8, pady=8)
        ttk.Button(controls, text="Refresh", command=self.refresh).pack(side="left")
        self.more_list = ttk.Button(controls, text="More conversations", command=self.load_list)
        self.more_list.pack(side="left", padx=6)
        self.more_messages = ttk.Button(controls, text="More messages", command=self.load_messages)
        self.more_messages.pack(side="left")
        ttk.Label(self.window, textvariable=self.status, wraplength=950).grid(
            row=3, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 8))
        plan_controls = ttk.Frame(self.window)
        plan_controls.grid(row=4, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 8))
        ttk.Label(plan_controls, text="Saved message run").pack(side="left")
        self.run_selector = ttk.Combobox(plan_controls, textvariable=self.plan_run,
                                         state="readonly", width=36)
        self.run_selector.pack(side="left", padx=6)
        self.run_selector.bind("<<ComboboxSelected>>", self.load_plan)
        self.plan_button = ttk.Button(plan_controls, text="View plan", command=self.load_plan)
        self.plan_button.pack(side="left")
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        self.window.after(80, self.poll)

    def close(self):
        self.closed = True
        self.window.destroy()

    def write(self, text, clear=False):
        self.transcript.configure(state="normal")
        if clear:
            self.transcript.delete("1.0", "end")
        self.transcript.insert("end", text)
        self.transcript.configure(state="disabled")

    def clear_plan(self):
        self.plan_generation += 1
        self.run_ids.clear()
        self.plan_run.set("")
        self.run_selector.configure(values=())
        self.plan_button.configure(state="disabled")
        self.write_plan("Select a saved message run to view its plan.")

    def write_plan(self, text):
        self.saved_plan.configure(state="normal")
        self.saved_plan.delete("1.0", "end")
        self.saved_plan.insert("end", text)
        self.saved_plan.configure(state="disabled")

    def load_plan(self, _event=None):
        run_id = self.plan_run.get()
        if not self.selected or run_id not in self.run_ids:
            return
        self.plan_generation += 1
        generation = (self.list_generation, self.message_generation, self.plan_generation)
        sid = self.selected
        self.write_plan("Loading saved plan…")
        self.request("plan", generation, lambda: self.client.plan_get(sid, run_id))

    def request(self, kind, generation, operation):
        def work():
            try:
                result, error = operation(), None
            except Exception as exc:
                result, error = None, str(exc)
            self.replies.put((kind, generation, result, error))
        threading.Thread(target=work, daemon=True).start()

    def refresh(self):
        self.list_generation += 1
        self.message_generation += 1
        self.clear_plan()
        self.conversations.clear()
        self.listbox.delete(0, "end")
        self.selected = self.before = self.after = None
        self.loading_list = self.loading_messages = False
        self.more_messages.configure(state="disabled")
        self.write("Select a conversation to view saved messages.\n", clear=True)
        self.load_list()

    def load_list(self):
        if self.loading_list or (self.conversations and self.before is None):
            return
        self.loading_list = True
        self.more_list.configure(state="disabled")
        self.status.set("Loading conversations…")
        before = self.before
        self.request("list", self.list_generation,
                     lambda: self.client.history_list(before=before))

    def select(self, _event=None):
        selection = self.listbox.curselection()
        if not selection:
            return
        item = self.conversations[selection[0]]
        if item["session_id"] == self.selected:
            return
        self.selected = item["session_id"]
        self.message_generation += 1
        self.clear_plan()
        self.loading_messages = False
        self.after = 0
        self.write(f"Session: {self.selected}\nWorkspace: {item['workspace']}\n"
                   f"Mode: {item['mode']} · Status: {item['status']}\n\n", clear=True)
        self.load_messages()

    def load_messages(self):
        if not self.selected or self.loading_messages or self.after is None:
            return
        self.loading_messages = True
        self.more_messages.configure(state="disabled")
        self.status.set("Loading messages…")
        sid, after = self.selected, self.after
        generation = (self.list_generation, self.message_generation)
        self.request("messages", generation,
                     lambda: self.client.history_get(sid, after=after))

    def poll(self):
        if self.closed or not self.window.winfo_exists():
            return
        while not self.replies.empty():
            kind, generation, result, error = self.replies.get_nowait()
            if kind == "list":
                if generation != self.list_generation:
                    continue
                self.loading_list = False
                if not error:
                    self.before = result["next_before"]
                    for item in result["conversations"]:
                        self.conversations.append(item)
                        self.listbox.insert("end", f"{item['session_id'][:12]} · {item['status']} · {item['workspace']}")
                self.more_list.configure(state="normal" if error or self.before is not None else "disabled")
            elif kind == "plan":
                if generation != (self.list_generation, self.message_generation, self.plan_generation):
                    continue
                if error:
                    self.write_plan("Saved plan unavailable. Older servers may not support plans.\n" + error)
                else:
                    snapshot = result.get("plan")
                    if snapshot and (snapshot.get("session_id") != self.selected
                                     or snapshot.get("run_id") != self.plan_run.get()):
                        continue
                    self.write_plan(format_plan(snapshot))
            elif kind == "messages":
                if generation != (self.list_generation, self.message_generation):
                    continue
                self.loading_messages = False
                if not error:
                    self.after = result["next_after"]
                    for item in result["messages"]:
                        run_id = item.get("run_id")
                        if run_id and run_id not in self.run_ids:
                            self.run_ids.append(run_id)
                        self.write(f"{item['role']} · {item['status']} · {item['created_at']}\n{item['text']}\n\n")
                    self.run_selector.configure(values=tuple(self.run_ids))
                    self.plan_button.configure(state="normal" if self.run_ids else "disabled")
                    if self.run_ids and not self.plan_run.get():
                        self.plan_run.set(self.run_ids[0])
                    if not result["messages"] and self.after is None:
                        self.write("No saved messages on this page.\n")
                self.more_messages.configure(state="normal" if error or self.after is not None else "disabled")
            self.status.set(error or "History is view only. To send a message, use the active connection in the main window.")
        self.window.after(80, self.poll)


def launch(server, token, workspace_root, remote=None):
    root = tk.Tk()
    default_folder = "demo" if not remote and workspace_root and (Path(workspace_root) / "demo").is_dir() else ""
    values = {"server": tk.StringVar(value=remote["ssh_host"] if remote else server), "token": tk.StringVar(value=token),
              "folder": tk.StringVar(value=default_folder), "mode": tk.StringVar(value="rw")}
    state = {"client": None, "session": None, "run": None, "cursor": 0, "watching": False, "connecting": False}
    messages = queue.Queue()
    view = ChatView(root, values, remote)
    prompt = view.prompt

    def choose():
        if remote:
            selected = filedialog.askdirectory()
            if selected:
                values["folder"].set(selected)
            return
        if not workspace_root:
            messages.put(("log", "Run the client from itmo-agent-runtime-track-a so it can read WORKSPACE_ROOT from .env."))
            return
        selected = filedialog.askdirectory(initialdir=workspace_root or ".")
        if selected:
            try:
                folder = str(Path(selected).resolve().relative_to(Path(workspace_root).resolve()))
                validate_workspace(folder)
                values["folder"].set(folder)
            except ValueError:
                messages.put(("log", "Choose a folder inside WORKSPACE_ROOT."))
            except Fault as exc:
                messages.put(("log", str(exc)))

    view.choose.configure(command=choose)

    def worker(fn, daemon=True):
        def work():
            try:
                fn()
            except Exception as exc:
                messages.put(("log", str(exc)))
            finally:
                messages.put(("idle", None))
        threading.Thread(target=work, daemon=daemon).start()

    def connect():
        if state["watching"] or state["connecting"]:
            return
        folder, mode = values["folder"].get(), values["mode"].get()
        try:
            if remote:
                if not folder or not Path(folder).is_dir():
                    raise Fault("validation", "Choose an existing local folder")
            else:
                validate_workspace(folder)
        except Fault as exc:
            messages.put(("log", str(exc)))
            return
        state["connecting"] = True
        if remote:
            from .remote import RemoteClient
            client = RemoteClient(values["token"].get(), **remote)
        else:
            client = Client(values["server"].get(), values["token"].get())
        old_client, old_session = state["client"], state["session"]

        def work():
            try:
                if old_session:
                    try:
                        old_client.release(old_session)
                    except Fault as exc:
                        if not remote:
                            raise
                        old_client.close()
                        messages.put(("log", "Previous connection cleanup: " + str(exc)))
                session = client.create(folder, mode)
                if state.get("closing"):
                    client.release(session)
                else:
                    messages.put(("connected", (client, session)))
            finally:
                messages.put(("connect_done", None))
        worker(work, daemon=False)

    def watch(client, session, run, cursor):
        for event in client.watch(session, run, cursor):
            messages.put(("event", event))

    def send():
        text = prompt.get("1.0", "end").strip()
        if not state["session"]:
            messages.put(("log", "Choose a folder and click Connect before sending a message."))
            return
        if not text:
            messages.put(("log", "Type your request in the Message box below, then click Send."))
            prompt.focus_set()
            return
        if state["watching"] or state["connecting"]:
            messages.put(("log", "Wait for the current request to finish, or cancel it first."))
            return
        state["watching"] = True
        client, session, cursor = state["client"], state["session"], state["cursor"]
        messages.put(("user", text))
        prompt.delete("1.0", "end")

        def work():
            try:
                run = client.send(session, text)
                messages.put(("run", run))
                watch(client, session, run, cursor)
            finally:
                messages.put(("watch_done", None))
        worker(work)

    def reconnect():
        if not state["run"] or state["watching"]:
            return
        state["watching"] = True

        def work():
            try:
                watch(state["client"], state["session"], state["run"], state["cursor"])
            finally:
                messages.put(("watch_done", None))
        worker(work)

    def cancel():
        if state["session"]:
            client, session = state["client"], state["session"]
            worker(lambda: messages.put(("log", json.dumps(client.cancel(session)))))

    def history():
        if remote:
            client = state["client"]
            if client is None:
                messages.put(("log", "Click Connect before viewing history through the SSH tunnel."))
                return
            try:
                client.ensure_connected()
            except Fault:
                messages.put(("log", "Remote folder disconnected. Click Connect before viewing history."))
                return
        else:
            client = Client(values["server"].get(), values["token"].get())
        HistoryWindow(root, client)

    for button, callback in ((view.connect, connect), (view.reconnect, reconnect),
                             (view.cancel, cancel), (view.history, history), (view.send, send)):
        button.configure(command=callback)
    view.update_controls(state)

    def submit_shortcut(_event):
        send()
        return "break"

    prompt.bind("<Control-Return>", submit_shortcut)

    display = view.notice

    def poll():
        while not messages.empty():
            kind, data = messages.get_nowait()
            if kind == "connected":
                state.update(client=data[0], session=data[1], cursor=0, run=None, disconnect_reported=False)
                view.reset_plan(data[1])
                view.session.set("Session " + data[1][:12])
                view.model.set("Model shown after first run")
                view.activity.set("Workspace connected. Write your request below.")
                display("Connected: " + data[1])
                prompt.focus_set()
            elif kind == "connect_done":
                state["connecting"] = False
            elif kind == "watch_done":
                state["watching"] = False
            elif kind == "run":
                state["run"] = data
                view.start_run(state["session"], data)
            elif kind == "event":
                if data.get("session_id") != state["session"] or data["seq"] <= state["cursor"]:
                    continue
                state["cursor"] = data["seq"]
                view.event(data)
                if data["type"] == "result" and data["run_id"] == state["run"]:
                    state["run"] = None
            elif kind == "user":
                view.message("user", data)
            elif kind == "log":
                display(data)
        client = state["client"]
        if (remote and client and state["session"] and not state["connecting"]
                and not state.get("disconnect_reported")
                and (client.process is None or client.process.poll() is not None)):
            state["disconnect_reported"] = True
            display("Remote folder disconnected. Click Connect to create a new mount/session.")
        view.update_controls(state)
        root.after(80, poll)

    def close():
        state["closing"] = True
        if state["session"]:
            client, session = state["client"], state["session"]
            # Non-daemon cleanup survives closing the window.
            def release():
                try:
                    client.release(session)
                except Exception as exc:
                    print("Session cleanup failed: " + str(exc), file=sys.stderr)
            threading.Thread(target=release).start()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    root.after(80, poll)
    root.mainloop()
