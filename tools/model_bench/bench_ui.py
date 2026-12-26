"""
Окно стенда сравнения моделей: выбор модели и наборов параметров, «Старт»/
«Стоп», прогресс и журнал. Запуск: run_bench_ui.bat (или
venv\\Scripts\\python.exe tools\\model_bench\\bench_ui.py).

Каждый запуск = одна модель. Результаты - в tools\\model_bench\\results
(лог запуска: results\\logs\\<модель>_<время>.log, отчёт: results\\report.md).
"""
import glob
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

import customtkinter as ctk  # noqa: E402

import bench                  # noqa: E402
import client                 # noqa: E402
import param_sets as ps       # noqa: E402
import scenarios              # noqa: E402

PARAM_FIELDS = [("temperature", float, 0.75), ("top_p", float, 0.9), ("top_k", int, 40),
                ("min_p", float, 0.08), ("repeat_penalty", float, 1.05),
                ("repeat_last_n", int, 64), ("presence_penalty", float, 0.0)]


def fmt_time(sec):
    sec = int(sec)
    h, m = divmod(sec // 60, 60)
    return f"{h} ч {m:02d} мин" if h else f"{m} мин"


class BenchUI(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("OllamaRP - стенд сравнения моделей")
        self.geometry("1180x760")
        self.minsize(980, 620)
        self.q = queue.Queue()
        self.worker = None
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.cfg = bench.load_cfg()
        self.installed = set(client.installed())
        self.keys = ps.visible_keys(self.installed)     # удалённые модели не показываем
        self.titles = {k: ps.TITLES.get(k, k) for k in self.keys}

        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_left()
        self._build_right()
        self._on_model()
        self.after(100, self._poll)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        if not client.version():
            self._log("!! Ollama не отвечает на http://localhost:11434 - запустите Ollama.")

    # ------------------------------------------------------------ левая колонка
    def _build_left(self):
        left = ctk.CTkScrollableFrame(self, width=470)
        left.grid(row=0, column=0, sticky="nsew", padx=(10, 5), pady=10)
        self.left = left
        r = 0

        def head(text):
            nonlocal r
            ctk.CTkLabel(left, text=text, font=ctk.CTkFont(weight="bold", size=14),
                         anchor="w").grid(row=r, column=0, columnspan=2, sticky="w", pady=(10, 2))
            r += 1

        head("Модель")
        names = [self._model_label(k) for k in self.keys]
        self.model_var = tk.StringVar(value=names[0])
        self.model_menu = ctk.CTkOptionMenu(left, values=names, variable=self.model_var,
                                            command=lambda _v: self._on_model(), width=440)
        self.model_menu.grid(row=r, column=0, columnspan=2, sticky="w")
        r += 1
        self.model_info = ctk.CTkLabel(left, text="", anchor="w", justify="left",
                                       text_color="gray60", wraplength=440)
        self.model_info.grid(row=r, column=0, columnspan=2, sticky="w")
        r += 1

        head("Прогон")
        ctk.CTkLabel(left, text="Каждый набор параметров - полный сценарий, 40 ходов, с памятью диалога.",
                     anchor="w", justify="left", text_color="gray60", wraplength=440).grid(
            row=r, column=0, columnspan=2, sticky="w")
        r += 1
        ctk.CTkLabel(left, text="Предзаполненная память персонажа:", anchor="w").grid(
            row=r, column=0, columnspan=2, sticky="w", pady=(4, 0))
        r += 1
        self.pre_labels = {v: k for k, v in scenarios.PRELOAD.items()}
        self.pre_var = tk.StringVar(value=scenarios.PRELOAD["medium"])
        ctk.CTkOptionMenu(left, values=list(scenarios.PRELOAD.values()), variable=self.pre_var,
                          width=440, command=lambda _v: self._on_model()).grid(
            row=r, column=0, columnspan=2, sticky="w")
        r += 1
        mem = ctk.CTkFrame(left, fg_color="transparent")
        mem.grid(row=r, column=0, columnspan=2, sticky="w", pady=2)
        r += 1
        ctk.CTkLabel(mem, text="Сводка диалога каждые").pack(side="left")
        self.digest_entry = ctk.CTkEntry(mem, width=46)
        self.digest_entry.insert(0, str(self.cfg.get("digest_window", 12)))
        self.digest_entry.pack(side="left", padx=4)
        ctk.CTkLabel(mem, text="ходов").pack(side="left")
        self.own_prompt = tk.BooleanVar(value=bool(self.cfg.get("digest_prompt")))
        ctk.CTkCheckBox(left, text="Ваш «Промпт памяти» из Settings (иначе встроенный)",
                        variable=self.own_prompt).grid(row=r, column=0, columnspan=2, sticky="w", pady=2)
        r += 1
        ctx = ctk.CTkFrame(left, fg_color="transparent")
        ctx.grid(row=r, column=0, columnspan=2, sticky="w", pady=2)
        r += 1
        ctk.CTkLabel(ctx, text="num_ctx").pack(side="left")
        self.ctx_entry = ctk.CTkEntry(ctx, width=80)
        self.ctx_entry.insert(0, str(ps.NUM_CTX))
        self.ctx_entry.pack(side="left", padx=4)
        ctk.CTkLabel(ctx, text="   лимит «размышляет», с").pack(side="left")
        self.think_entry = ctk.CTkEntry(ctx, width=50)
        self.think_entry.insert(0, str(self.cfg.get("think_timeout", 90)))
        self.think_entry.pack(side="left", padx=4)

        head("Наборы параметров")
        self.set_vars = {}
        self.set_desc = {}
        for name in ps.SET_ORDER:
            v = tk.BooleanVar(value=name in ps.DEFAULT_CHECKED)
            ctk.CTkCheckBox(left, text=name, variable=v, width=120,
                            command=self._update_estimate).grid(row=r, column=0, sticky="nw", pady=2)
            lab = ctk.CTkLabel(left, text=ps.LIBRARY[name][0], anchor="w", justify="left",
                               wraplength=320, text_color="gray60")
            lab.grid(row=r, column=1, sticky="w", pady=2)
            self.set_vars[name] = v
            self.set_desc[name] = lab
            r += 1
        btns = ctk.CTkFrame(left, fg_color="transparent")
        btns.grid(row=r, column=0, columnspan=2, sticky="w", pady=(2, 0))
        r += 1
        ctk.CTkButton(btns, text="Все", width=60, command=lambda: self._check_all(True)).pack(side="left")
        ctk.CTkButton(btns, text="Ничего", width=70, command=lambda: self._check_all(False)).pack(side="left", padx=4)
        ctk.CTkButton(btns, text="По умолчанию", width=110,
                      command=self._check_default).pack(side="left")

        head("Свой набор")
        self.custom_on = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(left, text="Добавить свой набор:", variable=self.custom_on,
                        command=self._update_estimate).grid(row=r, column=0, columnspan=2, sticky="w")
        r += 1
        grid = ctk.CTkFrame(left, fg_color="transparent")
        grid.grid(row=r, column=0, columnspan=2, sticky="w")
        r += 1
        self.custom_entries = {}
        for i, (name, _cast, dflt) in enumerate(PARAM_FIELDS):
            ctk.CTkLabel(grid, text=name, anchor="e").grid(row=i // 2, column=(i % 2) * 2,
                                                          sticky="e", padx=(8, 4), pady=2)
            e = ctk.CTkEntry(grid, width=70)
            e.insert(0, str(dflt))
            e.grid(row=i // 2, column=(i % 2) * 2 + 1, sticky="w", pady=2)
            self.custom_entries[name] = e

        head("Прочее")
        self.redo = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(left, text="Перепройти заново (стереть прошлые результаты выбранных наборов)",
                        variable=self.redo).grid(row=r, column=0, columnspan=2, sticky="w")
        r += 1
        self.repeat = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(left, text="Ещё один прогон с другой удачей (прошлые результаты сохранить)",
                        variable=self.repeat).grid(row=r, column=0, columnspan=2, sticky="w", pady=(4, 0))
        r += 1

    # ------------------------------------------------------------ правая колонка
    def _build_right(self):
        right = ctk.CTkFrame(self)
        right.grid(row=0, column=1, sticky="nsew", padx=(5, 10), pady=10)
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(4, weight=1)
        right.grid_rowconfigure(6, weight=2)
        top = ctk.CTkFrame(right, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 4))
        self.start_btn = ctk.CTkButton(top, text="▶  Старт", width=120, command=self._start,
                                       fg_color="#2E7D32", hover_color="#1B5E20")
        self.start_btn.pack(side="left")
        self.stop_btn = ctk.CTkButton(top, text="■  Стоп", width=100, command=self._stop,
                                      state="disabled", fg_color="#B71C1C", hover_color="#7F0000")
        self.stop_btn.pack(side="left", padx=6)
        self.pause_btn = ctk.CTkButton(top, text="⏸  Пауза", width=130, command=self._pause,
                                       state="disabled", fg_color="#9E6A03", hover_color="#6E4A02")
        self.pause_btn.pack(side="left")
        ctk.CTkButton(top, text="Папка результатов", width=150,
                      command=lambda: self._open(bench.RESULTS)).pack(side="right")
        ctk.CTkButton(top, text="Отчёт", width=80,
                      command=lambda: self._open(os.path.join(bench.RESULTS, "report.md"))).pack(side="right", padx=6)
        self.estimate = ctk.CTkLabel(right, text="", anchor="w")
        self.estimate.grid(row=1, column=0, sticky="ew", padx=10)
        self.bar = ctk.CTkProgressBar(right)
        self.bar.set(0)
        self.bar.grid(row=2, column=0, sticky="ew", padx=10, pady=6)
        self.status = ctk.CTkLabel(right, text="Готов к запуску", anchor="w")
        self.status.grid(row=3, column=0, sticky="ew", padx=10)
        self.logbox = ctk.CTkTextbox(right, font=ctk.CTkFont(family="Consolas", size=12), wrap="none")
        self.logbox.grid(row=4, column=0, sticky="nsew", padx=10, pady=(4, 4))
        hdr = ctk.CTkFrame(right, fg_color="transparent")
        hdr.grid(row=5, column=0, sticky="ew", padx=10)
        ctk.CTkLabel(hdr, text="Ответы модели (последний ход - внизу)", anchor="w",
                     font=ctk.CTkFont(weight="bold")).pack(side="left")
        self.chat_btn = ctk.CTkButton(hdr, text="Скрыть ответы ▼", width=150, height=24,
                                      fg_color="gray30", hover_color="gray40",
                                      command=self._toggle_chat)
        self.chat_btn.pack(side="right")
        self._right = right
        self.chatbox = ctk.CTkTextbox(right, font=ctk.CTkFont(size=13), wrap="word")
        self.chatbox.grid(row=6, column=0, sticky="nsew", padx=10, pady=(2, 10))
        self.chatbox.tag_config("hdr", foreground="#8A8A8A")
        self.chatbox.tag_config("hero", foreground="#7FB2F0")
        self.chatbox.tag_config("reply", foreground="#EDEDED")
        self.chatbox.tag_config("flags", foreground="#E0A030")

    # ------------------------------------------------------------ помощники
    def _model_label(self, key):
        mark = "" if dict(ps.MODELS)[key] in self.installed else "   (не установлена)"
        return f"{self.titles[key]}  [{key}]{mark}"

    def _key(self):
        v = self.model_var.get()
        return v[v.index("[") + 1:v.index("]")]

    def _check_all(self, on):
        for v in self.set_vars.values():
            v.set(on)
        self._update_estimate()

    def _check_default(self):
        for n, v in self.set_vars.items():
            v.set(n in ps.DEFAULT_CHECKED)
        self._update_estimate()

    def _on_model(self):
        key = self._key()
        card = ps.CARD_SETS.get(key)
        if card:
            short = ", ".join(f"{k} {v:g}" for k, v in card.items())
            self.set_desc["card"].configure(text=f"Из карточки модели: {short}")
        else:
            self.set_desc["card"].configure(text="Из карточки модели: нет данных")
        model = dict(ps.MODELS)[key]
        lines = [model]
        info_p = os.path.join(bench.RESULTS, "models", f"{key}.json")
        if os.path.exists(info_p):
            with open(info_p, encoding="utf-8") as f:
                info = json.load(f)
            vram = [p for p in info.get("ps", []) if p[0] == model]
            v = f", {vram[0][2] / vram[0][1] * 100:.0f}% в видеопамяти" if vram and vram[0][1] else ""
            lines.append(f"загрузка {info.get('cold_load_s')} с{v}")
        done = []
        for p in glob.glob(os.path.join(bench.RESULTS, "runs", f"{key}__*.json")):
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
            except (OSError, ValueError):
                continue
            st = d.get("status")
            sc = (d.get("summary") or {}).get("score")
            done.append(f"{d.get('phase')}/{d.get('set')}: " +
                        (f"балл {sc}" if st == "done" else f"{st}, {len(d.get('turns', []))} ход."))
        if done:
            lines.append("уже есть: " + "; ".join(sorted(done)))
        if model not in self.installed:
            lines.append("модель не установлена в Ollama")
        self.model_info.configure(text="\n".join(lines))
        self._update_estimate()

    def _turn_seconds(self, key):
        """Среднее время хода этой модели по прошлым прогонам (иначе оценка)."""
        walls = []
        for p in glob.glob(os.path.join(bench.RESULTS, "runs", f"{key}__*.json")):
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
                walls += [m["speed"]["wall"] for m in d.get("metrics", []) if m["speed"].get("wall")]
            except (OSError, ValueError, KeyError):
                pass
        return (sum(walls) / len(walls), True) if walls else (bench.TURN_GUESS_S, False)

    def _chosen_sets(self):
        return [n for n, v in self.set_vars.items() if v.get()]

    def _update_estimate(self):
        key = self._key()
        n_sets = len(self._chosen_sets()) + (1 if self.custom_on.get() else 0)
        turns = n_sets * len(scenarios.FULL)
        sec, measured = self._turn_seconds(key)
        mem = turns / 12 * 25 + n_sets * 40
        total = turns * sec + mem + 30
        self.estimate.configure(
            text=f"Наборов: {n_sets}, ходов: {turns}. Примерно {fmt_time(total)} "
                 f"({sec:.0f} с на ход, {'по прошлым прогонам' if measured else 'оценка'}).")

    def _toggle_chat(self):
        """Скрыть панель ответов - журнал займёт всю высоту; ходы продолжают
        копиться в скрытой панели и видны, когда её снова показать."""
        if self.chatbox.winfo_ismapped():
            self.chatbox.grid_remove()
            self._right.grid_rowconfigure(6, weight=0)
            self.chat_btn.configure(text="Показать ответы ▲")
        else:
            self.chatbox.grid()
            self._right.grid_rowconfigure(6, weight=2)
            self.chat_btn.configure(text="Скрыть ответы ▼")
            self.chatbox.see("end")

    def _show_turn(self, title, hero, reply, flags):
        """Ход в панели «Ответы модели». Только показ - на прогон не влияет."""
        cb = self.chatbox
        cb.insert("end", f"── {title} ──" + (f"   {flags}" if flags else "") + "\n", "hdr")
        if hero:
            cb.insert("end", f"Алексей: {hero}\n", "hero")
        cb.insert("end", f"{reply}\n\n", "reply")
        if int(cb.index("end-1c").split(".")[0]) > 4000:      # держим окно лёгким
            cb.delete("1.0", "1500.0")
        cb.see("end")

    def _log(self, line):
        self.logbox.insert("end", line + "\n")
        self.logbox.see("end")

    def _open(self, path):
        if os.path.exists(path):
            os.startfile(path)
        else:
            messagebox.showinfo("Нет файла", f"Пока нет: {path}")

    # ------------------------------------------------------------ запуск
    def _plan(self):
        key = self._key()
        try:
            num_ctx = int(self.ctx_entry.get())
            digest = int(self.digest_entry.get())
            think_t = int(self.think_entry.get())
        except ValueError:
            raise ValueError("num_ctx, «сводка каждые» и лимит размышлений - целые числа")
        sets = ps.sets_for(key, self._chosen_sets(), num_ctx)
        if self.custom_on.get():
            opts = {}
            for name, cast, _d in PARAM_FIELDS:
                txt = self.custom_entries[name].get().strip().replace(",", ".")
                if txt:
                    try:
                        opts[name] = cast(float(txt)) if cast is int else cast(txt)
                    except ValueError:
                        raise ValueError(f"Свой набор: «{name}» - не число")
            sets[ps.custom_name(opts)] = {**opts, **ps.COMMON, "num_ctx": num_ctx}
        if not sets:
            raise ValueError("Отметьте хотя бы один набор параметров")
        preload = self.pre_labels[self.pre_var.get()]
        if self.repeat.get():
            phase = bench.Bench.phase_name("full", True, preload,
                                         self.own_prompt.get() and bool(self.cfg.get("digest_prompt")))
            sets = ps.repeat_sets(sets, lambda name: self._run_done(key, phase, name))
        return {"key": key, "sets": sets, "scenario": "full", "memory": True, "then_full": False,
                "digest_window": digest, "think_timeout": think_t,
                "preload": preload, "own_prompt": self.own_prompt.get()}

    @staticmethod
    def _run_done(key, phase, name):
        try:
            with open(os.path.join(bench.RESULTS, "runs", f"{key}__{phase}__{name}.json"),
                      encoding="utf-8") as f:
                return json.load(f).get("status") == "done"
        except (OSError, ValueError):
            return False

    def _start(self):
        if self.worker and self.worker.is_alive():
            return
        if self.redo.get() and self.repeat.get():
            messagebox.showwarning("Проверьте настройки", "Выберите что-то одно: «Перепройти заново» "
                                   "стирает прошлые результаты, «Ещё один прогон» их сохраняет.")
            return
        try:
            plan = self._plan()
        except ValueError as e:
            messagebox.showwarning("Проверьте настройки", str(e))
            return
        model = dict(ps.MODELS)[plan["key"]]
        self.installed = set(client.installed())
        if model not in self.installed:
            messagebox.showwarning("Нет модели", f"Модель не установлена в Ollama:\n{model}")
            return
        if self.redo.get():
            if not messagebox.askyesno("Перепройти заново",
                                       "Стереть прошлые результаты выбранных наборов этой модели?"):
                return
            phase = bench.Bench.phase_name(plan["scenario"], plan["memory"], plan["preload"],
                                         plan["own_prompt"] and bool(self.cfg.get("digest_prompt")))
            for s in plan["sets"]:
                p = os.path.join(bench.RESULTS, "runs", f"{plan['key']}__{phase}__{s}.json")
                if os.path.exists(p):
                    os.remove(p)
            self.redo.set(False)
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.logbox.delete("1.0", "end")
        self.chatbox.delete("1.0", "end")
        self.bar.set(0)
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.pause_btn.configure(state="normal", text="⏸  Пауза")
        self.model_menu.configure(state="disabled")
        self.t_start = time.time()
        bench.keep_awake(True)

        def work():
            b = bench.Bench(on_log=lambda line: self.q.put(("log", line)),
                            on_progress=lambda d, t, txt, eta: self.q.put(("prog", d, t, txt, eta)),
                            stop_event=self.stop_event, pause_event=self.pause_event,
                            on_turn=lambda *a: self.q.put(("turn",) + a))
            res = b.execute(plan)
            self.q.put(("done", res))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def _pause(self):
        """Пауза / продолжение. На паузе модель выгружается из видеопамяти и
        компьютеру снова разрешено засыпать."""
        if self.pause_event.is_set():
            self.pause_event.clear()
            bench.keep_awake(True)
            self.pause_btn.configure(text="⏸  Пауза")
            self.status.configure(text="Продолжаю…")
        else:
            self.pause_event.set()
            bench.keep_awake(False)
            self.pause_btn.configure(text="▶  Продолжить")
            self.status.configure(text="Пауза после текущего хода…")

    def _stop(self):
        self.stop_event.set()
        self.stop_btn.configure(state="disabled")
        self.status.configure(text="Останавливаю после текущего хода…")

    def _poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                if item[0] == "log":
                    self._log(item[1])
                elif item[0] == "turn":
                    self._show_turn(*item[1:])
                elif item[0] == "prog":
                    _k, d, t, txt, eta = item
                    self.bar.set(d / t if t else 0)
                    self.status.configure(text=f"{d}/{t} ходов · {txt} · осталось ~{fmt_time(eta)}")
                elif item[0] == "done":
                    res = item[1]
                    bench.keep_awake(False)
                    self.start_btn.configure(state="normal")
                    self.stop_btn.configure(state="disabled")
                    self.pause_btn.configure(state="disabled", text="⏸  Пауза")
                    self.model_menu.configure(state="normal")
                    st = {"done": "Готово", "stopped": "Остановлено (можно продолжить)",
                          "error": "Ошибка"}.get(res.get("status"), res.get("status"))
                    best = f" · лучший набор: {res['best']}" if res.get("best") else ""
                    self.status.configure(text=f"{st} за {fmt_time(time.time() - self.t_start)}{best}")
                    if res.get("status") == "done":
                        self.bar.set(1)
                        self.repeat.set(False)
                    self._on_model()
        except queue.Empty:
            pass
        self.after(150, self._poll)

    def _on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno("Идёт прогон", "Остановить прогон и закрыть окно?\n"
                                       "Сделанные ходы сохранены, потом можно продолжить."):
                return
            self.stop_event.set()
        bench.keep_awake(False)
        self.destroy()


if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    BenchUI().mainloop()
