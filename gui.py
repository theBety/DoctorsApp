import json
import multiprocessing
import os
import queue
import time
import tkinter as tk
import webbrowser
from tkinter import messagebox, scrolledtext, ttk

import mainLoop

# Pastel pink color palette
BG = "#FFF0F6"
PANEL = "#FFE4EF"
BOX = "#FFF7FA"
PINK = "#F4A6C1"
PINK_DARK = "#D65B8A"
PINK_HOVER = "#EC8FB2"
TEXT = "#4A2334"
MUTED = "#B58B9D"
BORDER = "#F3BDD1"

PRESETS = {
    "VO1 - Simple (2 days, 5 doctors)": {
        "days": 2, "first_day": 0,
        "shifts_min_amount": {"amount_for_day": 2, "amount_for_night": 2},
        "doctors": [
            {"name": "Novák", "certification": ["senior"]},
            {"name": "Svoboda", "certification": ["senior"]},
            {"name": "Dvořáková", "certification": []},
            {"name": "Černý", "certification": []},
            {"name": "Procházka", "certification": []},
        ],
        "rules": {"max_shifts_per_day": 1, "day_after_night_allowed": True},
        "preferences": [
            {"doctor": "Novák", "shift": "den", "weight": 2},
            {"doctor": "Svoboda", "shift": "noc", "weight": 1},
        ],
    },
    "VT2 - Availability & limits (Fri-Sun)": {
        "days": 3, "first_day": 4,
        "shifts_min_amount": {"amount_for_day": 2, "amount_for_night": 2, "weekend_day": 2, "weekend_night": 1},
        "doctors": [
            {"name": "Novák", "certification": ["senior"]},
            {"name": "Svoboda", "certification": ["senior"]},
            {"name": "Dvořáková", "certification": []},
            {"name": "Černý", "certification": []},
            {"name": "Procházka", "certification": []},
            {"name": "Kučerová", "certification": []},
        ],
        "rules": {
            "max_shifts_per_day": 1, "day_after_night_allowed": False,
            "dispo": [
                {"doctor": "Novák", "days": "vikend", "shift": "noc"},
                {"doctor": "Dvořáková", "days": [0], "shift": "obe"},
            ],
            "docs_req": [
                {"doctor": "Novák", "type": "celkem", "shift": "den", "min": 1, "max": 3},
                {"doctor": "Svoboda", "type": "celkem", "shift": "obe", "min": None, "max": 2},
            ],
        },
        "preferences": [
            {"doctor": "Novák", "shift": "den", "weight": 2},
            {"doctor": "Kučerová", "shift": "noc", "weight": 2},
        ],
    },
    "VU3 - Certifications & pairs (Fri-Sun)": {
        "days": 3, "first_day": 4,
        "shifts_min_amount": {"amount_for_day": 2, "amount_for_night": 2},
        "doctors": [
            {"name": "Novák", "certification": ["senior", "aro"]},
            {"name": "Svoboda", "certification": ["senior"]},
            {"name": "Dvořáková", "certification": ["senior", "aro"]},
            {"name": "Černý", "certification": ["aro"]},
            {"name": "Procházka", "certification": []},
            {"name": "Kučerová", "certification": ["aro"]},
        ],
        "rules": {
            "max_shifts_per_day": 1, "day_after_night_allowed": False,
            "two_nights_row": ["*"], "max_days_row": {"*": 3},
            "min_cert_per_shift": {"senior": 1, "aro": 1},
            "cant_tog": [["Novák", "Dvořáková"]],
            "tog_on_weekends": [["Procházka", "Kučerová"]],
            "only_with": [{"doctor": "Procházka", "partners": ["Novák", "Svoboda", "Dvořáková", "Kučerová"]}],
        },
        "preferences": [
            {"doctor": "Dvořáková", "shift": "den", "weight": 3},
            {"doctor": "Černý", "shift": "noc", "weight": 1},
        ],
    },
    "O4V - Four weeks (30 days, 8 doctors)": {
        "days": 30, "first_day": 3,
        "shifts_min_amount": {"amount_for_day": 2, "amount_for_night": 1},
        "doctors": [
            {"name": "Novák", "certification": ["senior"]},
            {"name": "Svoboda", "certification": ["senior"]},
            {"name": "Dvořáková", "certification": ["senior"]},
            {"name": "Veselý", "certification": ["senior"]},
            {"name": "Černý", "certification": []},
            {"name": "Procházka", "certification": []},
            {"name": "Kučerová", "certification": []},
            {"name": "Beneš", "certification": []},
        ],
        "rules": {
            "max_shifts_per_day": 1, "day_after_night_allowed": False,
            "two_nights_row": ["*"], "max_days_row": {"*": 5},
            "min_cert_per_shift": {"senior": 1},
            "docs_req": [
                {"doctor": "Novák", "type": "tyden", "shift": "obe", "min": 2, "max": 4},
                {"doctor": "Svoboda", "type": "tyden", "shift": "obe", "min": 2, "max": 4},
            ],
        },
        "preferences": [
            {"doctor": "Novák", "shift": "den", "weight": 2},
            {"doctor": "Kučerová", "shift": "den", "weight": 1},
        ],
    },
}


class ScheduleApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Doctor Shift Planner")
        self.root.geometry("1120x720")
        self.root.configure(bg=BG)

        self.running = False
        self.processes = []
        self.worker_rows = []
        self.saved_schedules = []
        self.last_config = None
        self.log_path = None
        self.after_id = None
        self.mode = "UNLIMITED"
        self.timeout_s = 10.0
        self.start_time = 0.0

        self._setup_styles()
        self._build_ui()
        self._load_preset(list(PRESETS.keys())[0])
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _setup_styles(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", background=BOX, fieldbackground=BOX, foreground=TEXT, rowheight=24)
        style.configure("Treeview.Heading", background=PINK, foreground=TEXT, font=("Segoe UI", 9, "bold"))
        style.map("Treeview", background=[("selected", PANEL)], foreground=[("selected", TEXT)])
        style.configure("TCombobox", fieldbackground=BOX, background=PINK, foreground=TEXT)

    def _build_ui(self):
        header = tk.Label(
            self.root, text="Doctor Shift Planner", bg=BG, fg=PINK_DARK,
            font=("Segoe UI", 16, "bold"), pady=6,
        )
        header.pack(fill=tk.X)

        main = tk.Frame(self.root, bg=BG, padx=10, pady=4)
        main.pack(fill=tk.BOTH, expand=True)

        # Left side: preset picker + JSON text
        left = tk.LabelFrame(main, text=" Configuration (JSON) ", bg=BG, fg=PINK_DARK,
                             font=("Segoe UI", 9, "bold"), padx=8, pady=6)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))

        preset_row = tk.Frame(left, bg=BG)
        preset_row.pack(fill=tk.X, pady=(0, 6))
        tk.Label(preset_row, text="Preset:", bg=BG, fg=TEXT, font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        self.preset_var = tk.StringVar()
        box = ttk.Combobox(preset_row, textvariable=self.preset_var, values=list(PRESETS.keys()), state="readonly")
        box.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 0))
        box.bind("<<ComboboxSelected>>", lambda _e: self._load_preset(self.preset_var.get()))

        self.json_text = scrolledtext.ScrolledText(
            left, font=("Consolas", 10), bg=BOX, fg=TEXT, insertbackground=PINK_DARK,
            relief="flat", highlightbackground=BORDER, highlightthickness=1, width=48,
        )
        self.json_text.pack(fill=tk.BOTH, expand=True)

        # Right side: controls + worker table + best schedule
        right = tk.Frame(main, bg=BG)
        right.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        ctrl = tk.LabelFrame(right, text=" Settings ", bg=BG, fg=PINK_DARK,
                             font=("Segoe UI", 9, "bold"), padx=8, pady=6)
        ctrl.pack(fill=tk.X, pady=(0, 8))

        def make_entry(label_text, default, row, col, width=7):
            tk.Label(ctrl, text=label_text, bg=BG, fg=TEXT).grid(row=row, column=col, sticky="w", padx=4, pady=3)
            var = tk.StringVar(value=default)
            tk.Entry(ctrl, textvariable=var, width=width, bg=BOX, fg=TEXT, insertbackground=PINK_DARK,
                     relief="flat", highlightbackground=BORDER, highlightthickness=1).grid(row=row, column=col + 1, sticky="w", padx=4)
            return var

        tk.Label(ctrl, text="Mode:", bg=BG, fg=TEXT).grid(row=0, column=0, sticky="w", padx=4, pady=3)
        self.mode_var = tk.StringVar(value="UNLIMITED")
        ttk.Combobox(ctrl, textvariable=self.mode_var, values=["UNLIMITED", "LIMIT", "TIMEOUT"],
                     state="readonly", width=12).grid(row=0, column=1, sticky="w", padx=4)

        self.proc_var = make_entry("Processes:", str(min(4, max(1, os.cpu_count() or 2))), 0, 2)
        self.limit_var = make_entry("Limit N:", "50", 1, 0)
        self.timeout_var = make_entry("Timeout (s):", "10", 1, 2)
        self.max_saved_var = make_entry("Max saved:", "10", 1, 4)

        btns = tk.Frame(ctrl, bg=BG)
        btns.grid(row=2, column=0, columnspan=6, sticky="w", pady=(8, 4))

        def make_btn(text, cmd, primary=False, disabled=False):
            return tk.Button(
                btns, text=text, command=cmd, font=("Segoe UI", 9, "bold"),
                bg=PINK_DARK if primary else PINK, fg="white" if primary else TEXT,
                activebackground=PINK_HOVER, activeforeground=TEXT, disabledforeground=MUTED,
                relief="flat", padx=12, pady=4, cursor="hand2",
                state=tk.DISABLED if disabled else tk.NORMAL,
            )

        self.btn_start = make_btn("Start", self.start, primary=True)
        self.btn_start.pack(side=tk.LEFT, padx=3)
        self.btn_pause = make_btn("Pause", self.pause, disabled=True)
        self.btn_pause.pack(side=tk.LEFT, padx=3)
        self.btn_stop = make_btn("Stop", self.stop, disabled=True)
        self.btn_stop.pack(side=tk.LEFT, padx=3)
        self.btn_export = make_btn("Export HTML", self.export_html, disabled=True)
        self.btn_export.pack(side=tk.LEFT, padx=3)

        self.summary_var = tk.StringVar(value="Ready.")
        tk.Label(ctrl, textvariable=self.summary_var, bg=BG, fg=PINK_DARK,
                 font=("Segoe UI", 9, "bold")).grid(row=3, column=0, columnspan=6, sticky="w", padx=4, pady=(2, 0))

        # Worker table
        tree_box = tk.LabelFrame(right, text=" Workers ", bg=BG, fg=PINK_DARK,
                                 font=("Segoe UI", 9, "bold"), padx=6, pady=6)
        tree_box.pack(fill=tk.X, pady=(0, 8))

        cols = ("worker", "pid", "state", "prefix", "checked", "found", "done_tasks")
        self.tree = ttk.Treeview(tree_box, columns=cols, show="headings", height=5)
        for col, title, width in [
            ("worker", "Worker", 78), ("pid", "PID", 66), ("state", "State", 95),
            ("prefix", "Prefix", 190), ("checked", "Branches", 70),
            ("found", "Found", 60), ("done_tasks", "Tasks", 55),
        ]:
            self.tree.heading(col, text=title)
            self.tree.column(col, width=width, anchor=tk.W)
        self.tree.pack(fill=tk.X)

        # Best schedule preview
        res_box = tk.LabelFrame(right, text=" Best schedule preview ", bg=BG, fg=PINK_DARK,
                                font=("Segoe UI", 9, "bold"), padx=6, pady=6)
        res_box.pack(fill=tk.BOTH, expand=True)

        self.preview_text = scrolledtext.ScrolledText(
            res_box, font=("Consolas", 10), bg=BOX, fg=TEXT,
            relief="flat", highlightbackground=BORDER, highlightthickness=1,
        )
        self.preview_text.pack(fill=tk.BOTH, expand=True)

    def _load_preset(self, name):
        self.preset_var.set(name)
        self.json_text.delete("1.0", tk.END)
        self.json_text.insert("1.0", json.dumps(PRESETS[name], indent=2, ensure_ascii=False))

    def start(self):
        if self.running:
            return

        # 1. Read and validate JSON + numbers
        try:
            config = json.loads(self.json_text.get("1.0", tk.END))
        except json.JSONDecodeError as e:
            messagebox.showerror("Invalid JSON", str(e))
            return

        errors = mainLoop.validate_config(config)
        if errors:
            messagebox.showerror("Config errors", "\n".join(errors))
            return

        try:
            n_proc = int(self.proc_var.get())
            limit_n = int(self.limit_var.get())
            timeout_s = float(self.timeout_var.get())
            max_saved = int(self.max_saved_var.get())
            mode = self.mode_var.get()
            if n_proc < 1 or max_saved < 0:
                raise ValueError("Processes must be >= 1 and Max saved >= 0.")
            if mode == "LIMIT" and limit_n < 1:
                raise ValueError("Limit N must be >= 1.")
            if mode == "TIMEOUT" and timeout_s <= 0:
                raise ValueError("Timeout must be > 0.")
        except ValueError as e:
            messagebox.showerror("Invalid setting", str(e))
            return

        # 2. Check feasibility and generate starting prefixes
        unavail = mainLoop.make_unvaiability(config)
        count_for_slot = mainLoop.get_count_for_shift(config)
        logic_errors = mainLoop.check_is_correct(config, unavail, count_for_slot)
        if logic_errors:
            messagebox.showerror("No solution possible", "\n".join(logic_errors))
            return

        prefixes, depth = mainLoop.generate_prefixes(config, unavail, count_for_slot, n_proc)
        if not prefixes:
            messagebox.showinfo("Result", "No valid schedule found.")
            return

        # 3. Prepare shared queues, events, locks, and log
        self.last_config = config
        self.mode = mode
        self.timeout_s = timeout_s
        self.saved_schedules = []
        self.preview_text.delete("1.0", tk.END)

        self.log_path = mainLoop.create_log_path()
        mainLoop.log_line(self.log_path, f"START: mode={mode}, procs={n_proc}, prefixes={len(prefixes)}, depth={depth}")

        self.task_queue = multiprocessing.Queue()
        self.result_queue = multiprocessing.Queue()
        self.status_queue = multiprocessing.Queue()
        self.run_event = multiprocessing.Event()
        self.run_event.set()
        self.stop_event = multiprocessing.Event()
        self.state_lock = multiprocessing.Lock()
        self.log_lock = multiprocessing.Lock()
        self.totally_found = multiprocessing.Value("q", 0)
        self.saved_examples = multiprocessing.Value("i", 0)

        # Put all prefixes + poison pills (None) into the queue before starting
        for p in prefixes:
            self.task_queue.put(p)
        for _ in range(n_proc):
            self.task_queue.put(None)

        # 4. Reset table and start worker processes
        for row in self.tree.get_children():
            self.tree.delete(row)
        self.worker_rows = []
        self.processes = []

        for wid in range(n_proc):
            row = self.tree.insert("", tk.END, values=(f"Worker-{wid}", "-", "starting", "-", 0, 0, 0))
            self.worker_rows.append(row)
            proc = multiprocessing.Process(
                target=mainLoop.worker,
                args=(
                    wid, config, unavail, count_for_slot,
                    self.task_queue, self.result_queue, self.status_queue,
                    self.run_event, self.stop_event, self.state_lock, self.log_lock,
                    self.log_path, self.totally_found, self.saved_examples,
                    mode, limit_n, max_saved,
                ),
            )
            proc.start()
            self.processes.append(proc)

        self.start_time = time.monotonic()
        self.running = True
        self.btn_start.config(state=tk.DISABLED)
        self.btn_pause.config(state=tk.NORMAL, text="Pause")
        self.btn_stop.config(state=tk.NORMAL)
        self.btn_export.config(state=tk.DISABLED)
        self.after_id = self.root.after(100, self._poll_queues)

    def pause(self):
        if self.run_event.is_set():
            self.run_event.clear()
            self.btn_pause.config(text="Resume")
        else:
            self.run_event.set()
            self.btn_pause.config(text="Pause")

    def stop(self):
        self.stop_event.set()
        self.run_event.set()  # wake up paused workers
        self.btn_pause.config(state=tk.DISABLED)
        self.btn_stop.config(state=tk.DISABLED)

    def _drain_queues(self):
        while True:
            try:
                info = self.status_queue.get_nowait()
            except queue.Empty:
                break
            wid = info["wid"]
            if wid < len(self.worker_rows):
                self.tree.item(
                    self.worker_rows[wid],
                    values=(f"Worker-{wid}", info["pid"], info["state"], info["prefix"],
                            info["checked"], info["found"], info["done_tasks"]),
                )

        while True:
            try:
                self.saved_schedules.append(self.result_queue.get_nowait())
            except queue.Empty:
                break

    def _poll_queues(self):
        self._drain_queues()
        elapsed = time.monotonic() - self.start_time

        if self.mode == "TIMEOUT" and elapsed >= self.timeout_s and not self.stop_event.is_set():
            mainLoop.log_line(self.log_path, "TIMEOUT -> stop", self.log_lock)
            self.stop()

        branches = sum(int(self.tree.set(r, "checked")) for r in self.worker_rows)
        self.summary_var.set(
            f"Found: {self.totally_found.value} | Saved: {len(self.saved_schedules)} | "
            f"Branches: {branches} | Time: {elapsed:.2f} s"
        )

        if all(not p.is_alive() for p in self.processes):
            for p in self.processes:
                p.join(timeout=0.5)
            self._drain_queues()
            self.saved_schedules.sort(key=lambda x: x[0], reverse=True)
            self._show_best_schedule()

            branches = sum(int(self.tree.set(r, "checked")) for r in self.worker_rows)
            mainLoop.log_line(
                self.log_path,
                f"DONE: found={self.totally_found.value}, saved={len(self.saved_schedules)}, time={elapsed:.2f}s",
                self.log_lock,
            )
            self.summary_var.set(
                f"Done  Found: {self.totally_found.value} | Saved: {len(self.saved_schedules)} | "
                f"Branches: {branches} | Time: {elapsed:.2f} s"
            )
            self.running = False
            self.after_id = None
            self.btn_start.config(state=tk.NORMAL)
            self.btn_pause.config(state=tk.DISABLED, text="Pause")
            self.btn_stop.config(state=tk.DISABLED)
            if self.saved_schedules:
                self.btn_export.config(state=tk.NORMAL)
            return

        self.after_id = self.root.after(100, self._poll_queues)

    def _show_best_schedule(self):
        self.preview_text.delete("1.0", tk.END)
        if not self.saved_schedules:
            self.preview_text.insert("1.0", "No schedules saved.")
            return

        score, schedule = self.saved_schedules[0]
        first = self.last_config.get("first_day", 0)
        days = self.last_config["days"]
        doctors = [d["name"] for d in self.last_config["doctors"]]
        counts = {name: [0, 0] for name in doctors}

        lines = [f"Best schedule (score: {score})", "=" * 46]
        for d in range(days):
            day_team, night_team = schedule[2 * d], schedule[2 * d + 1]
            for name in day_team:
                counts[name][0] += 1
            for name in night_team:
                counts[name][1] += 1
            tag = " [WEEKEND]" if mainLoop.is_weekend(first, d) else ""
            lines.append(f"{mainLoop.what_day_today(first, d)}{tag}")
            lines.append(f"  Day:   {', '.join(day_team)}")
            lines.append(f"  Night: {', '.join(night_team)}")
        lines.append("-" * 46)
        lines.append("Shifts per doctor (day / night / total):")
        for name in doctors:
            dn, nc = counts[name]
            lines.append(f"  {name:<14} {dn:>2} / {nc:>2} / {dn + nc:>2}")
        if len(self.saved_schedules) > 1:
            lines.append(f"\n(+ {len(self.saved_schedules) - 1} more saved — click 'Export HTML' to see them)")
        self.preview_text.insert("1.0", "\n".join(lines))

    def export_html(self):
        path = mainLoop.export_html(self.last_config, self.saved_schedules)
        webbrowser.open(f"file://{path}")

    def _on_close(self):
        if self.after_id is not None:
            self.root.after_cancel(self.after_id)
        if self.running:
            self.stop_event.set()
            self.run_event.set()
            for p in self.processes:
                p.join(timeout=0.5)
        self.root.destroy()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    root = tk.Tk()
    app = ScheduleApp(root)
    root.mainloop()