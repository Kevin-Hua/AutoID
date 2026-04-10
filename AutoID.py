#!/usr/bin/env python
"""
AMI CMS - Auto Clock-In  v1
═══════════════════════════════════════════════════════
• Live clock + session expiry + next-fire countdown
• Execute / Cancel buttons + Lock button
• Set Schedule: two trigger times + monthly calendar
• Unlocked → polls every 30 s using datetime.now()
• Locked   → exact after() timer to slot + pre-gen delay
• Tools → Options: enable/disable random delay, set minute range
  (seconds component always random 00–59)
• Session stored in autoid_session.json (valid 30 days via 2FA)
"""

import calendar as _cal
import datetime
import json
import os
import random
import threading
import time
import tkinter as tk
from tkinter import scrolledtext
from playwright.sync_api import sync_playwright

# ── Constants ──────────────────────────────────────────────────────────────────
URL_LOGIN        = "https://cms.ami.com.tw/cms/login"
EMAIL            = "kevinhua@ami.com"
HERE             = os.path.dirname(os.path.abspath(__file__))
SESSION_FILE     = os.path.join(HERE, "autoid_session.json")
SESSION_TS       = os.path.join(HERE, "autoid_session_ts.txt")
SESSION_DAYS     = 30
SCHEDULE_FILE    = os.path.join(HERE, "autoid_schedule.json")
OPTIONS_FILE     = os.path.join(HERE, "autoid_options.json")
LOG_FILE         = os.path.join(HERE, "log.log")
PRE_DELAY_MANUAL = 30          # seconds before manual Execute fires
CLOSE_MIN        = (3 * 60, 10 * 60)   # random browser-close delay range (s)
POLL_INTERVAL_MS = 30_000      # unlocked poll interval

# ── App Metadata ───────────────────────────────────────────────────────────────
_APP_VERSION   = "1.0.0"
_APP_NAME      = "RunTime"
_APP_COPYRIGHT = "\u00a9 2026 ThexehT"

# ── Icon ───────────────────────────────────────────────────────────────────────
_ICO_FILE = os.path.join(HERE, "Rewolf.ico")
if not os.path.exists(_ICO_FILE):
    _ICO_FILE = os.path.join(os.path.dirname(HERE), "Rewolf.ico")

# ── Colours ────────────────────────────────────────────────────────────────────
BG        = "#2b2b2b"
BG_PANEL  = "#1e1e1e"
FG        = "#d4d4d4"
CYAN      = "#56d1ff"
GOLD      = "#f0c040"
GREEN     = "#27ae60"
RED_HDR   = "#9b2335"
RED_ON    = "#c0392b"
BLUE      = "#1e6fb5"
GREY_OFF  = "#3a3a3a"
GREY_PAST = "#252525"
FG_PAST   = "#555555"
GREEN_ON  = "#1e7a40"
TODAY_BDR = "#f0c040"
FG_NUM    = "#ffffff"


# ── Helpers ────────────────────────────────────────────────────────────────────
def _default_on(d: datetime.date) -> bool:
    return d.weekday() < 5


def _load_sched() -> dict:
    base = {"t1h": 8, "t1m": 0, "t2h": 17, "t2m": 0,
            "enabled": False, "locked": False, "overrides": {}}
    if os.path.exists(SCHEDULE_FILE):
        try:
            data = json.loads(open(SCHEDULE_FILE).read())
            if "hour" in data and "t1h" not in data:
                data["t1h"] = data.pop("hour")
                data["t1m"] = data.pop("minute", 0)
                data.setdefault("t2h", 17); data.setdefault("t2m", 0)
            base.update(data)
        except Exception:
            pass
    return base


def _save_sched(data: dict):
    with open(SCHEDULE_FILE, "w") as f:
        json.dump(data, f, indent=2)


def _load_opts() -> dict:
    base = {"rand_enabled": True, "rand_min_min": 1, "rand_max_min": 10}
    if os.path.exists(OPTIONS_FILE):
        try:
            base.update(json.loads(open(OPTIONS_FILE).read()))
        except Exception:
            pass
    return base


def _save_opts(opts: dict):
    with open(OPTIONS_FILE, "w") as f:
        json.dump(opts, f, indent=2)


def _write_log(msg: str):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


# ── Random delay calculation ───────────────────────────────────────────────────
def _calc_delay(opts: dict) -> int:
    """Return pre-execution delay in seconds based on options.
    Always adds random 0-59 seconds.
    If rand_enabled: adds rand_min_min .. rand_max_min random minutes on top."""
    secs = random.randint(0, 59)
    if opts.get("rand_enabled", True):
        lo = max(0, opts.get("rand_min_min", 1))
        hi = max(lo, opts.get("rand_max_min", 10))
        secs += random.randint(lo, hi) * 60
    return secs


# ── Automation ────────────────────────────────────────────────────────────────
def clock_in(log, set_cd, stop: threading.Event, close_secs: int | None = None):
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False, channel="chrome")

            if os.path.exists(SESSION_FILE):
                log("Loading saved session …")
                ctx = browser.new_context(storage_state=SESSION_FILE)
            else:
                log("No saved session — please log in manually.")
                ctx = browser.new_context()

            page = ctx.new_page()
            page.on("dialog", lambda dlg: (log(f"Dialog: {dlg.message}"), dlg.accept()))

            log("Navigating to CMS …")
            page.goto("https://cms.ami.com.tw/cms/", wait_until="domcontentloaded")

            if page.locator("#email").is_visible():
                log("Session expired — enter password + 2FA in the browser.")
                log("(Check 'Remember me 30 days' before submitting.)")
                page.fill("#email", EMAIL)
                page.focus("#password")
                page.wait_for_selector(
                    "input[value='線上打卡'], button:has-text('線上打卡')", timeout=0)
                log("Logged in. Saving session …")
                ctx.storage_state(path=SESSION_FILE)
                with open(SESSION_TS, "w") as _f:
                    _f.write(datetime.date.today().isoformat())
                log("Session saved.")

            log(f"Dashboard: {page.url}")
            log("Looking for 線上打卡 button …")
            btn = page.locator("input[value='線上打卡'], button:has-text('線上打卡')")
            btn.first.wait_for(state="visible", timeout=15_000)
            log("Clicking 線上打卡 …")
            btn.first.click()

            page.wait_for_timeout(3_000)
            total = close_secs if close_secs is not None else random.randint(*CLOSE_MIN)
            m, s = divmod(total, 60)
            log(f"Browser will close in {m}m {s}s …")
            for rem in range(total, 0, -1):
                if stop.is_set():
                    break
                rm, rs = divmod(rem, 60)
                set_cd(f"Browser closing in {rm}m {rs:02d}s …")
                time.sleep(1)
            set_cd("")
            browser.close()
            log("Browser closed. Done!")

    except Exception as exc:
        log(f"ERROR: {exc}")


# ── GUI ────────────────────────────────────────────────────────────────────────
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{_APP_NAME}  v{_APP_VERSION}")
        self.resizable(False, False)
        self.configure(bg=BG)
        if os.path.exists(_ICO_FILE):
            try:
                self.iconbitmap(_ICO_FILE)
            except Exception:
                pass

        self._cancel_flag  = threading.Event()
        self._stop_flag    = threading.Event()
        self._countdown_id: str | None = None
        self._sched        = _load_sched()
        self._opts         = _load_opts()
        self._overrides: dict[str, bool] = self._sched.get("overrides", {})

        today = datetime.date.today()
        self._view_year  = today.year
        self._view_month = today.month
        self._day_btns:  dict[str, tk.Button] = {}

        # scheduler state
        self._fired_keys: set = set()    # "YYYY-MM-DD HH:MM" → already fired
        self._poll_id:    str | None = None
        self._lock_var:   tk.BooleanVar   # created in _build_menu

        outer = tk.Frame(self, bg=BG, padx=12, pady=10)
        outer.pack(fill=tk.BOTH, expand=True)

        self._build_menu()
        self._build_clock(outer)
        self._build_cd_label(outer)
        self._build_exec_buttons(outer)
        self._build_schedule(outer)
        self._build_log(outer)

        self._tick_clock()
        self._tick_schedule()
        # restore lock state from last session
        if self._sched.get("locked", False):
            self._toggle_lock()

    # ── Menu ──────────────────────────────────────────────────────────────────
    def _build_menu(self):
        self._lock_var = tk.BooleanVar(value=False)
        menubar = tk.Menu(self, bg=BG_PANEL, fg=FG,
                          activebackground="#3c3c3c", activeforeground=CYAN,
                          relief=tk.FLAT, bd=0)
        self.config(menu=menubar)
        self._tools_menu = tk.Menu(menubar, tearoff=0, bg=BG_PANEL, fg=FG,
                                   activebackground="#3c3c3c", activeforeground=CYAN)
        menubar.add_cascade(label="Tools", menu=self._tools_menu)
        self._tools_menu.add_command(label="Options…", command=self._open_options)

    # ── Clock section ─────────────────────────────────────────────────────────
    def _build_clock(self, p):
        self._clock_lbl = tk.Label(p, text="", font=("Segoe UI", 22, "bold"),
                                   bg=BG, fg=CYAN)
        self._clock_lbl.pack(pady=(0, 2))

        self._sess_lbl = tk.Label(p, text="", font=("Segoe UI", 9), bg=BG, fg=FG)
        self._sess_lbl.pack(pady=(0, 1))
        self._refresh_sess_label()

        self._next_lbl = tk.Label(p, text="", font=("Segoe UI", 9),
                                  bg=BG, fg="#888888")
        self._next_lbl.pack(pady=(0, 1))

    def _build_cd_label(self, p):
        self._cd_lbl = tk.Label(p, text="", font=("Segoe UI", 11),
                                bg=BG, fg=GOLD, width=38)
        self._cd_lbl.pack()

    # ── Buttons row ───────────────────────────────────────────────────────────
    def _build_exec_buttons(self, p):
        row = tk.Frame(p, bg=BG)
        row.pack(pady=8)

        self._exec_btn = tk.Button(
            row, text="Execute", width=14, height=2,
            font=("Segoe UI", 11, "bold"),
            bg=BLUE, fg="white", activebackground="#155a94",
            relief=tk.FLAT, cursor="hand2", command=self._on_execute)
        self._exec_btn.pack(side=tk.LEFT, padx=(0, 10))

        self._cancel_btn = tk.Button(
            row, text="Cancel", width=10, height=2,
            font=("Segoe UI", 11),
            bg="#6b3030", fg="white", activebackground="#8b2020",
            relief=tk.FLAT, cursor="hand2", state=tk.DISABLED,
            command=self._on_cancel)
        self._cancel_btn.pack(side=tk.LEFT, padx=(0, 10))

        self._lock_btn = tk.Button(
            row, width=6, height=2,
            font=("Segoe UI", 10, "bold"),
            relief=tk.FLAT, cursor="hand2",
            command=self._toggle_lock)
        self._lock_btn.pack(side=tk.LEFT, padx=(10, 0))
        self._refresh_lock_btn()

        row2 = tk.Frame(p, bg=BG)
        row2.pack(pady=(0, 4))
        self._auth_btn = tk.Button(
            row2, text="🔑 Auth Test", width=20, height=1,
            font=("Segoe UI", 9),
            bg="#3a3a3a", fg=FG, activebackground="#4a4a4a",
            relief=tk.FLAT, cursor="hand2",
            command=self._test_auth)
        self._auth_btn.pack()

    # ── Schedule panel ────────────────────────────────────────────────────────
    def _build_schedule(self, p):
        self._spinboxes: list = []

        frame = tk.LabelFrame(p, text=" Set Schedule ",
                              font=("Segoe UI", 9, "bold"),
                              bg=BG, fg=FG, bd=1, relief=tk.GROOVE,
                              padx=8, pady=6)
        frame.pack(fill=tk.X, pady=(4, 4))

        def _make_time_row(label_text, h_val, m_val):
            row = tk.Frame(frame, bg=BG)
            row.pack(anchor=tk.CENTER, pady=(0, 4))
            tk.Label(row, text=label_text, bg=BG, fg=FG,
                     font=("Segoe UI", 9), width=8, anchor=tk.E
                     ).pack(side=tk.LEFT, padx=(0, 4))

            # allow only digits, max 2 chars
            vcmd = (self.register(
                lambda s: s == "" or (s.isdigit() and len(s) <= 2)
            ), "%P")

            hv = tk.StringVar(value=f"{h_val:02d}")
            sbh = tk.Spinbox(row, from_=0, to=23, width=3, textvariable=hv,
                             format="%02.0f", wrap=True,
                             font=("Segoe UI", 11, "bold"), justify=tk.CENTER,
                             bg=BG_PANEL, fg=CYAN, buttonbackground=BG_PANEL,
                             relief=tk.FLAT, highlightthickness=0,
                             validate="key", validatecommand=vcmd,
                             command=self._save)
            sbh.pack(side=tk.LEFT)
            sbh.bind("<FocusOut>", lambda e, v=hv: self._clamp_spinbox(v, 23))
            sbh.bind("<Return>",   lambda e, v=hv: self._clamp_spinbox(v, 23))
            self._spinboxes.append(sbh)

            tk.Label(row, text=":", bg=BG, fg=FG,
                     font=("Segoe UI", 13, "bold")).pack(side=tk.LEFT)

            mv = tk.StringVar(value=f"{m_val:02d}")
            sbm = tk.Spinbox(row, from_=0, to=59, width=3, textvariable=mv,
                             format="%02.0f", wrap=True,
                             font=("Segoe UI", 11, "bold"), justify=tk.CENTER,
                             bg=BG_PANEL, fg=CYAN, buttonbackground=BG_PANEL,
                             relief=tk.FLAT, highlightthickness=0,
                             validate="key", validatecommand=vcmd,
                             command=self._save)
            sbm.pack(side=tk.LEFT)
            sbm.bind("<FocusOut>", lambda e, v=mv: self._clamp_spinbox(v, 59))
            sbm.bind("<Return>",   lambda e, v=mv: self._clamp_spinbox(v, 59))
            self._spinboxes.append(sbm)
            return hv, mv

        self._t1h, self._t1m = _make_time_row(
            "Time 1:", self._sched["t1h"], self._sched["t1m"])
        self._t2h, self._t2m = _make_time_row(
            "Time 2:", self._sched["t2h"], self._sched["t2m"])

        en_row = tk.Frame(frame, bg=BG)
        en_row.pack(anchor=tk.CENTER, pady=(0, 6))
        self._en_var = tk.BooleanVar(value=self._sched.get("enabled", False))
        self._en_btn = tk.Button(en_row, font=("Segoe UI", 9, "bold"),
                                 relief=tk.FLAT, cursor="hand2", width=10,
                                 command=self._toggle_enable)
        self._en_btn.pack()
        self._refresh_en_btn()

        self._cal_frame = tk.Frame(frame, bg=BG)
        self._cal_frame.pack()
        self._build_calendar()

    def _build_calendar(self):
        for w in self._cal_frame.winfo_children():
            w.destroy()
        self._day_btns.clear()

        year, month = self._view_year, self._view_month

        nav = tk.Frame(self._cal_frame, bg=BG)
        nav.grid(row=0, column=0, columnspan=7, sticky="ew", pady=(0, 4))
        tk.Button(nav, text="◀", bg=BG, fg=FG, relief=tk.FLAT,
                  font=("Segoe UI", 10), cursor="hand2",
                  command=self._prev_month).pack(side=tk.LEFT)
        tk.Label(nav, text=datetime.date(year, month, 1).strftime("%B %Y"),
                 bg=BG, fg=CYAN, font=("Segoe UI", 11, "bold"),
                 width=16).pack(side=tk.LEFT, expand=True)
        tk.Button(nav, text="▶", bg=BG, fg=FG, relief=tk.FLAT,
                  font=("Segoe UI", 10), cursor="hand2",
                  command=self._next_month).pack(side=tk.RIGHT)

        for col, name in enumerate(["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]):
            tk.Label(self._cal_frame, text=name, width=5, bg=BG,
                     fg=RED_HDR if col in (0, 6) else FG,
                     font=("Segoe UI", 9, "bold")).grid(row=1, column=col, padx=1)

        today = datetime.date.today()
        weeks = _cal.Calendar(firstweekday=6).monthdayscalendar(year, month)
        for cal_row, week in enumerate(weeks, start=2):
            for col, day_num in enumerate(week):
                if day_num == 0:
                    tk.Label(self._cal_frame, text="", width=5,
                             bg=BG).grid(row=cal_row, column=col, padx=1, pady=1)
                    continue
                d       = datetime.date(year, month, day_num)
                key     = d.isoformat()
                is_wkend = col in (0, 6)
                is_past  = d < today
                is_today = d == today
                on       = self._is_day_on(d)
                if is_past:
                    btn = tk.Button(self._cal_frame, text=str(day_num), width=4,
                                    font=("Segoe UI", 9), relief=tk.FLAT,
                                    cursor="", fg=FG_PAST, bg=GREY_PAST,
                                    activebackground=GREY_PAST, state=tk.DISABLED,
                                    disabledforeground=FG_PAST)
                else:
                    btn = tk.Button(self._cal_frame, text=str(day_num), width=4,
                                    font=("Segoe UI", 9, "bold"), relief=tk.FLAT,
                                    cursor="hand2", fg=FG_NUM,
                                    disabledforeground=FG_NUM,
                                    highlightthickness=2 if is_today else 0,
                                    highlightbackground=TODAY_BDR,
                                    command=lambda k=key: self._toggle_day(k))
                btn.grid(row=cal_row, column=col, padx=1, pady=1)
                if not is_past:
                    self._day_btns[key] = btn
                    self._refresh_day_btn(key, is_wkend, on)

    def _is_day_on(self, d: datetime.date) -> bool:
        key = d.isoformat()
        return self._overrides.get(key, _default_on(d))

    def _refresh_day_btn(self, key: str, is_wkend: bool, on: bool):
        btn = self._day_btns.get(key)
        if btn is None:
            return
        if on:
            btn.config(bg=RED_ON if is_wkend else GREEN_ON,
                       activebackground=RED_ON if is_wkend else GREEN_ON)
        else:
            btn.config(bg=GREY_OFF, activebackground="#4a4a4a")

    def _toggle_day(self, key: str):
        if self._lock_var.get():
            return
        d = datetime.date.fromisoformat(key)
        if d < datetime.date.today():
            return
        new_val = not self._is_day_on(d)
        if new_val == _default_on(d):
            self._overrides.pop(key, None)
        else:
            self._overrides[key] = new_val
        self._refresh_day_btn(key, d.weekday() >= 5, new_val)
        self._save()

    def _prev_month(self):
        if self._view_month == 1:
            self._view_year -= 1; self._view_month = 12
        else:
            self._view_month -= 1
        self._build_calendar()

    def _next_month(self):
        if self._view_month == 12:
            self._view_year += 1; self._view_month = 1
        else:
            self._view_month += 1
        self._build_calendar()

    def _clamp_spinbox(self, var: tk.StringVar, max_val: int):
        """Clamp, zero-pad and save when a spinbox loses focus or Enter is pressed."""
        try:
            v = max(0, min(max_val, int(var.get())))
        except ValueError:
            v = 0
        var.set(f"{v:02d}")
        self._save()

    def _toggle_enable(self):
        self._en_var.set(not self._en_var.get())
        self._refresh_en_btn()
        self._save()

    def _refresh_en_btn(self):
        on = self._en_var.get()
        self._en_btn.config(text="● ON" if on else "○ OFF",
                            bg=GREEN if on else "#555555", fg="white",
                            activebackground=GREEN if on else "#666666")

    # ── Log panel ─────────────────────────────────────────────────────────────
    def _build_log(self, p):
        log_row = tk.Frame(p, bg=BG)
        log_row.pack(anchor=tk.W, pady=(4, 0))
        self._log_file_var = tk.BooleanVar(value=True)
        self._log_file_btn = tk.Button(log_row, font=("Segoe UI", 8, "bold"),
                                       relief=tk.FLAT, cursor="hand2", width=5,
                                       command=self._toggle_log_file)
        self._log_file_btn.pack(side=tk.LEFT, padx=(0, 5))
        self._refresh_log_file_btn()
        tk.Label(log_row, text="Save log to log.log",
                 bg=BG, fg=FG, font=("Segoe UI", 8)).pack(side=tk.LEFT)

        self._log_box = scrolledtext.ScrolledText(
            p, width=54, height=10, state=tk.DISABLED,
            font=("Consolas", 9), bg=BG_PANEL, fg=FG,
            relief=tk.FLAT, insertbackground="white")
        self._log_box.pack(pady=(2, 0))

    def _toggle_log_file(self):
        self._log_file_var.set(not self._log_file_var.get())
        self._refresh_log_file_btn()

    def _refresh_log_file_btn(self):
        on = self._log_file_var.get()
        self._log_file_btn.config(text="● ON" if on else "○ OFF",
                                  bg=GREEN if on else "#555555", fg="white",
                                  activebackground=GREEN if on else "#666666")

    # ── Clock tick (1 s) ──────────────────────────────────────────────────────
    def _tick_clock(self):
        self._clock_lbl.config(text=time.strftime("%H:%M"))
        self._refresh_sess_label()
        self._refresh_next_lbl()
        # align next tick to the start of the next minute
        now = datetime.datetime.now()
        ms_until_next_min = (60 - now.second) * 1000 - now.microsecond // 1000
        self.after(max(ms_until_next_min, 500), self._tick_clock)

    def _refresh_sess_label(self):
        if not os.path.exists(SESSION_TS):
            if os.path.exists(SESSION_FILE):
                saved = datetime.date.fromtimestamp(os.path.getmtime(SESSION_FILE))
            else:
                self._sess_lbl.config(text="No session saved", fg="#888888")
                return
        else:
            try:
                saved = datetime.date.fromisoformat(open(SESSION_TS).read().strip())
            except Exception:
                self._sess_lbl.config(text="Session: unknown", fg="#888888")
                return
        expires   = saved + datetime.timedelta(days=SESSION_DAYS)
        remaining = (expires - datetime.date.today()).days
        if remaining < 0:
            self._sess_lbl.config(
                text=f"Session EXPIRED {-remaining}d ago ({expires})", fg="#e74c3c")
        elif remaining <= 3:
            self._sess_lbl.config(
                text=f"Session expires in {remaining}d  ({expires})  ⚠", fg="#e67e22")
        else:
            self._sess_lbl.config(
                text=f"Session expires in {remaining}d  ({expires})", fg="#27ae60")

    # ── Next-fire label ───────────────────────────────────────────────────────
    def _read_slots(self) -> list[tuple[int, int]] | None:
        """Read and clamp spinbox values. Returns None if unparseable."""
        try:
            return [
                (max(0, min(23, int(self._t1h.get()))),
                 max(0, min(59, int(self._t1m.get())))),
                (max(0, min(23, int(self._t2h.get()))),
                 max(0, min(59, int(self._t2m.get())))),
            ]
        except ValueError:
            return None

    def _next_fire_dt(self) -> datetime.datetime | None:
        """Find next scheduled slot (up to 7 days ahead)."""
        if not self._en_var.get():
            return None
        slots = self._read_slots()
        if slots is None:
            return None
        now = datetime.datetime.now()
        for days_ahead in range(8):
            d = now.date() + datetime.timedelta(days=days_ahead)
            if not self._is_day_on(d):
                continue
            for h, m in sorted(slots):          # earliest slot first
                dt = datetime.datetime(d.year, d.month, d.day, h, m)
                if dt > now:
                    return dt
        return None

    def _eta_str(self, target: datetime.datetime) -> str:
        total_s = max(0, int((target - datetime.datetime.now()).total_seconds()))
        hh, mm  = divmod(total_s // 60, 60)
        if hh:   return f"{hh}h {mm}m"
        elif mm: return f"{mm}m"
        else:    return "< 1 min"

    def _delay_label(self) -> str:
        """Human-readable description of the configured delay."""
        if self._opts.get("rand_enabled", True):
            lo = self._opts.get("rand_min_min", 1)
            hi = self._opts.get("rand_max_min", 10)
            return f"+{lo}–{hi} min + 0–59 s"
        return "+0–59 s"

    def _next_fire_str(self) -> str:
        nxt = self._next_fire_dt()
        if nxt is None:
            return ""
        icon = "🔒" if self._lock_var.get() else "🔄"
        return (f"{icon} Next trigger: {nxt.strftime('%a %H:%M')}"
                f"  (in {self._eta_str(nxt)})  [{self._delay_label()}]")

    def _refresh_next_lbl(self):
        txt = self._next_fire_str()
        if txt:
            self._next_lbl.config(text=txt, fg=GOLD)
        else:
            self._next_lbl.config(text="Schedule OFF", fg="#555555")

    # ── Unified scheduler (unlocked=30 s, locked=minute-aligned) ──────────────
    def _tick_schedule(self):
        """Checks datetime.now() against slots; interval adapts to lock state."""
        self._poll_id = None
        today = datetime.date.today()
        # purge yesterday's fired keys
        self._fired_keys = {k for k in self._fired_keys
                            if k.startswith(today.isoformat())}
        if self._en_var.get() and self._is_day_on(today):
            now = datetime.datetime.now()
            key_min = f"{today.isoformat()} {now.hour:02d}:{now.minute:02d}"
            if key_min not in self._fired_keys:
                slots = self._read_slots() or [
                    (self._sched["t1h"], self._sched["t1m"]),
                    (self._sched["t2h"], self._sched["t2m"]),
                ]
                for h, m in slots:
                    if now.hour == h and now.minute == m:
                        if self._exec_btn["state"] == tk.NORMAL:
                            self._fired_keys.add(key_min)
                            self._do_fire()
                        break
        if self._lock_var.get():
            # align to next :00 boundary (same cadence as clock display)
            now = datetime.datetime.now()
            ms_next = max((60 - now.second) * 1000 - now.microsecond // 1000, 500)
            self._poll_id = self.after(ms_next, self._tick_schedule)
        else:
            self._poll_id = self.after(POLL_INTERVAL_MS, self._tick_schedule)

    # ── Shared fire logic ─────────────────────────────────────────────────────
    def _do_fire(self, delay: int | None = None):
        if delay is None:
            delay = _calc_delay(self._opts)
        dm, ds  = divmod(delay, 60)
        exec_dt = datetime.datetime.now() + datetime.timedelta(seconds=delay)
        self._log_msg(
            f"Schedule triggered at {time.strftime('%H:%M')} — "
            f"delay {dm}m {ds:02d}s → exec at {exec_dt.strftime('%H:%M:%S')}.")
        self._on_execute(pre_delay=delay, scheduled=True)

    # ── Logging ───────────────────────────────────────────────────────────────
    def _log_msg(self, msg: str):
        if self._log_file_var.get():
            _write_log(msg)
        def _append():
            self._log_box.config(state=tk.NORMAL)
            self._log_box.insert(tk.END, msg + "\n")
            self._log_box.see(tk.END)
            self._log_box.config(state=tk.DISABLED)
        self.after(0, _append)

    def _set_cd(self, msg: str):
        self.after(0, lambda: self._cd_lbl.config(text=msg))

    # ── Execute / countdown ───────────────────────────────────────────────────
    def _on_execute(self, pre_delay: int | None = None, scheduled: bool = False):
        self._exec_btn.config(state=tk.DISABLED)
        self._cancel_btn.config(state=tk.NORMAL)
        self._cancel_flag.clear()
        self._stop_flag.clear()
        self._close_secs: int | None = None
        n = pre_delay if pre_delay is not None else PRE_DELAY_MANUAL
        self._exec_target_dt = datetime.datetime.now() + datetime.timedelta(seconds=n)
        self._log_msg("─" * 42)
        if scheduled:
            m, s = divmod(n, 60)
            self._log_msg(f"Waiting {m}m {s:02d}s — press Cancel to abort.")
        else:
            self._log_msg(f"Starting in {n} s — press Cancel to abort.")
        self._run_countdown()

    def _run_countdown(self):
        if self._cancel_flag.is_set():
            self._cd_lbl.config(text="Cancelled.")
            self._reset_btns()
            return
        remaining = max(0, int(
            (self._exec_target_dt - datetime.datetime.now()).total_seconds()))
        if remaining <= 0:
            self._cd_lbl.config(text="Running automation …")
            self._launch()
            return
        if self._lock_var.get():
            # minute-resolution, aligned to next :00 boundary (same as clock)
            m = max(1, (remaining + 59) // 60)
            self._cd_lbl.config(
                text=f"Executing in {m} min …" if m > 1 else "Executing in < 1 min …")
            now = datetime.datetime.now()
            ms_next_min = max(
                (60 - now.second) * 1000 - now.microsecond // 1000, 500)
            self._countdown_id = self.after(ms_next_min, self._run_countdown)
        else:
            m, s = divmod(remaining, 60)
            self._cd_lbl.config(
                text=f"Executing in {f'{m}m {s:02d}s' if m else f'{s} s'} …")
            self._countdown_id = self.after(1000, self._run_countdown)

    def _launch(self):
        def worker():
            clock_in(self._log_msg, self._set_cd, self._stop_flag, self._close_secs)
            self.after(0, self._reset_btns)
        threading.Thread(target=worker, daemon=True).start()

    def _on_cancel(self):
        self._cancel_flag.set()
        self._stop_flag.set()
        if self._countdown_id:
            self.after_cancel(self._countdown_id)
            self._countdown_id = None
        self._cd_lbl.config(text="Cancelled.")
        self._log_msg("Cancelled by user.")
        self._reset_btns()

    def _reset_btns(self):
        self._exec_btn.config(state=tk.NORMAL)
        self._cancel_btn.config(state=tk.DISABLED)
        self._cd_lbl.config(text="")

    # ── Auth test ─────────────────────────────────────────────────────────────
    def _test_auth(self):
        self._auth_btn.config(state=tk.DISABLED, text="Testing…", fg=GOLD)
        def worker():
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=True, channel="chrome")
                    if os.path.exists(SESSION_FILE):
                        ctx = browser.new_context(storage_state=SESSION_FILE)
                        self._log_msg("[Auth] Checking session …")
                    else:
                        browser.close()
                        self._log_msg("[Auth] No session file found.")
                        self.after(0, lambda: self._auth_done(None))
                        return
                    page = ctx.new_page()
                    page.goto("https://cms.ami.com.tw/cms/",
                              wait_until="domcontentloaded", timeout=20_000)
                    expired = page.locator("#email").is_visible()
                    browser.close()
                self.after(0, lambda: self._auth_done(expired))
            except Exception as exc:
                self._log_msg(f"[Auth] ERROR: {exc}")
                self.after(0, lambda: self._auth_done(None))
        threading.Thread(target=worker, daemon=True).start()

    def _auth_done(self, expired: bool | None):
        if expired is None:
            self._auth_btn.config(text="🔑 Auth Test", fg=FG,
                                  bg="#5a2020", state=tk.NORMAL)
            self._log_msg("[Auth] Could not reach CMS.")
        elif expired:
            self._auth_btn.config(text="❌ Session Expired", fg="white",
                                  bg=RED_ON, state=tk.NORMAL)
            self._log_msg("[Auth] Session EXPIRED — please log in again.")
        else:
            self._auth_btn.config(text="✅ Session Valid", fg="white",
                                  bg=GREEN_ON, state=tk.NORMAL)
            self._log_msg("[Auth] Session is valid.")
        # reset label after 5 s
        self.after(5_000, lambda: self._auth_btn.config(
            text="🔑 Auth Test", fg=FG, bg="#3a3a3a"))

    # ── Lock ─────────────────────────────────────────────────────────────────
    def _toggle_lock(self):
        self._lock_var.set(not self._lock_var.get())
        locked = self._lock_var.get()
        state  = tk.DISABLED if locked else tk.NORMAL
        for w in self._spinboxes:
            w.config(state=state)
        self._en_btn.config(state=state)
        self._log_file_btn.config(state=state)
        for btn in self._day_btns.values():
            btn.config(state=state, cursor="" if locked else "hand2")
        self._tools_menu.entryconfig("Options…",
                                     state="disabled" if locked else "normal")
        self._refresh_lock_btn()
        self.title(f"{'🔒 ' if locked else ''}{_APP_NAME}  v{_APP_VERSION}")
        # persist lock state
        self._sched["locked"] = locked
        _save_sched(self._sched)
        # restart scheduler — it self-selects the right interval
        if self._poll_id:
            self.after_cancel(self._poll_id)
            self._poll_id = None
        self._tick_schedule()

    def _refresh_lock_btn(self):
        locked = self._lock_var.get()
        self._lock_btn.config(
            text="🔒" if locked else "🔓",
            bg="#7a5500" if locked else "#3a3a3a",
            fg=GOLD if locked else FG,
            activebackground="#9a6a00" if locked else "#4a4a4a")

    # ── Save ──────────────────────────────────────────────────────────────────
    def _save(self):
        if self._lock_var.get():
            return
        try:
            t1h = max(0, min(23, int(self._t1h.get())))
            t1m = max(0, min(59, int(self._t1m.get())))
            t2h = max(0, min(23, int(self._t2h.get())))
            t2m = max(0, min(59, int(self._t2m.get())))
        except ValueError:
            return
        self._sched = {"t1h": t1h, "t1m": t1m, "t2h": t2h, "t2m": t2m,
                       "enabled": bool(self._en_var.get()),
                       "locked": bool(self._lock_var.get()),
                       "overrides": dict(self._overrides)}
        _save_sched(self._sched)

    # ── Options dialog ────────────────────────────────────────────────────────
    def _open_options(self):
        _OptionsDialog(self, self._opts, self._on_opts_saved)

    def _on_opts_saved(self, opts: dict):
        self._opts = opts
        _save_opts(opts)


# ── Options dialog ─────────────────────────────────────────────────────────────
class _OptionsDialog(tk.Toplevel):
    """Tools → Options: random delay settings."""

    def __init__(self, parent, opts: dict, on_save):
        super().__init__(parent)
        self._on_save = on_save
        self._opts    = dict(opts)
        self.title("Options — Random Delay")
        self.resizable(False, False)
        self.configure(bg=BG)
        self.wm_attributes("-topmost", True)
        self.grab_set()
        if os.path.exists(_ICO_FILE):
            try:
                self.iconbitmap(_ICO_FILE)
            except Exception:
                pass
        self._build_ui()
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        self.geometry(
            f"+{(sw - self.winfo_width()) // 2}+{(sh - self.winfo_height()) // 2}")

    def _build_ui(self):
        FH = ("Segoe UI", 9, "bold")
        FN = ("Segoe UI", 10)
        FNB = ("Segoe UI", 10, "bold")
        PAD = {"padx": 16, "pady": 6}

        # ── Section title ──────────────────────────────────────────────────
        tk.Label(self, text="Random Pre-Execution Delay",
                 bg=BG, fg=CYAN, font=("Segoe UI", 11, "bold")
                 ).grid(row=0, column=0, columnspan=3, pady=(14, 6), padx=16, sticky="w")

        # ── Enable toggle ──────────────────────────────────────────────────
        tk.Label(self, text="Enable random delay:", bg=BG, fg=FG,
                 font=FN).grid(row=1, column=0, sticky="w", **PAD)
        self._rand_en_var = tk.BooleanVar(value=self._opts.get("rand_enabled", True))
        self._rand_en_btn = tk.Button(self, font=FH, relief=tk.FLAT,
                                      cursor="hand2", width=8,
                                      command=self._toggle_rand_en)
        self._rand_en_btn.grid(row=1, column=1, sticky="w", padx=(0, 16), pady=6)
        self._refresh_rand_en_btn()

        # ── Min / Max minutes ──────────────────────────────────────────────
        tk.Label(self, text="Min delay (minutes):", bg=BG, fg=FG,
                 font=FN).grid(row=2, column=0, sticky="w", **PAD)
        self._min_var = tk.StringVar(value=str(self._opts.get("rand_min_min", 1)))
        self._min_sb  = tk.Spinbox(self, from_=0, to=60, width=5,
                                   textvariable=self._min_var, wrap=False,
                                   font=FNB, justify=tk.CENTER,
                                   bg=BG_PANEL, fg=GOLD, buttonbackground=BG_PANEL,
                                   relief=tk.FLAT, highlightthickness=0)
        self._min_sb.grid(row=2, column=1, sticky="w", padx=(0, 16), pady=6)

        tk.Label(self, text="Max delay (minutes):", bg=BG, fg=FG,
                 font=FN).grid(row=3, column=0, sticky="w", **PAD)
        self._max_var = tk.StringVar(value=str(self._opts.get("rand_max_min", 10)))
        self._max_sb  = tk.Spinbox(self, from_=0, to=60, width=5,
                                   textvariable=self._max_var, wrap=False,
                                   font=FNB, justify=tk.CENTER,
                                   bg=BG_PANEL, fg=GOLD, buttonbackground=BG_PANEL,
                                   relief=tk.FLAT, highlightthickness=0)
        self._max_sb.grid(row=3, column=1, sticky="w", padx=(0, 16), pady=6)

        # ── Seconds note ───────────────────────────────────────────────────
        tk.Label(self, text="Seconds: always random 00–59",
                 bg=BG, fg="#888888", font=("Segoe UI", 8)
                 ).grid(row=4, column=0, columnspan=3, sticky="w", padx=16, pady=(0, 10))

        # ── Buttons ────────────────────────────────────────────────────────
        frm = tk.Frame(self, bg=BG)
        frm.grid(row=5, column=0, columnspan=3, pady=12)
        tk.Button(frm, text="Save", width=10, font=FH,
                  bg=GREEN, fg="white", activebackground="#1e9a50",
                  relief=tk.FLAT, cursor="hand2",
                  command=self._ok).pack(side=tk.LEFT, padx=8)
        tk.Button(frm, text="Cancel", width=10, font=FH,
                  bg="#555555", fg="white", activebackground="#666666",
                  relief=tk.FLAT, cursor="hand2",
                  command=self.destroy).pack(side=tk.LEFT, padx=8)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self._sync_spinbox_state()

    def _toggle_rand_en(self):
        self._rand_en_var.set(not self._rand_en_var.get())
        self._refresh_rand_en_btn()
        self._sync_spinbox_state()

    def _refresh_rand_en_btn(self):
        on = self._rand_en_var.get()
        self._rand_en_btn.config(
            text="● ON" if on else "○ OFF",
            bg=GREEN if on else "#555555", fg="white",
            activebackground=GREEN if on else "#666666")

    def _sync_spinbox_state(self):
        state = tk.NORMAL if self._rand_en_var.get() else tk.DISABLED
        self._min_sb.config(state=state)
        self._max_sb.config(state=state)

    def _ok(self):
        try:
            lo = max(0, int(self._min_var.get()))
            hi = max(lo, int(self._max_var.get()))
        except ValueError:
            return
        self._on_save({"rand_enabled": self._rand_en_var.get(),
                       "rand_min_min": lo, "rand_max_min": hi})
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
