"""
Стенд «сцена -> картинка»: снимок диалога -> анкета (модель Ollama) -> теги
Illustrious -> AUTOMATIC1111 -> картинка. Основное приложение не трогает.

Запуск: run_sd_bench.bat. Перед этим - run_a1111_api.bat (Stable Diffusion
с включённым API). Результаты: tools\\sd_bench\\results\\<время>\\
(image.png + meta.json: снимок, анкета, промпт, параметры, время шагов).
"""
import io
import json
import os
import re
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import customtkinter as ctk  # noqa: E402
from PIL import Image        # noqa: E402

import scene_tags as st      # noqa: E402  (добавляет пути приложения и стенда моделей)
import sd_api                # noqa: E402
import client                # noqa: E402  (клиент Ollama стенда моделей)

RESULTS = os.path.join(HERE, "results")
LORA_DEFAULT = ("<lora:Huffslove_Style_Illustrious:0.5> <lora:haiz_ai_illu:0.4> "
                "<lora:FrostbiteStudiov2_ArtStyle_Illu_Dwnsty:0.5>")
LORA_RE = re.compile(r"<lora:[^<>:]+:-?[0-9.]+>")
SIZES = ["832x1216", "1216x832", "1024x1024", "896x1152", "1152x896"]
DEFAULT_MODEL_HINT = "Omega-Arsenal-12B-GGUF"
DEFAULT_CKPT_HINT = "yiffinhell"


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        self.title("Стенд «сцена → картинка»")
        self.geometry("1500x930")
        self.q = queue.Queue()
        self.busy = False
        self.stop = threading.Event()
        self.snap = None
        self.form = None
        self.timings = {}
        self._img_ref = None
        self._turns = []
        self._build()
        self.after(100, self._poll)
        self.after(300, self._refresh_sd)

    # ------------------------------------------------------------ интерфейс
    def _build(self):
        left = ctk.CTkScrollableFrame(self, width=360)
        left.pack(side="left", fill="y", padx=8, pady=8)
        mid = ctk.CTkFrame(self, fg_color="transparent")
        mid.pack(side="left", fill="both", expand=True, padx=(0, 8), pady=8)
        right = ctk.CTkFrame(self, width=560)
        right.pack(side="left", fill="y", padx=(0, 8), pady=8)
        right.pack_propagate(False)

        def lbl(text, top=8):
            ctk.CTkLabel(left, text=text, anchor="w").pack(fill="x", pady=(top, 2))

        self.sd_status = ctk.CTkLabel(left, text="Stable Diffusion: проверяю…", anchor="w")
        self.sd_status.pack(fill="x")
        ctk.CTkButton(left, text="Проверить Stable Diffusion", height=26,
                      command=self._refresh_sd).pack(fill="x", pady=(4, 0))

        lbl("Источник снимка")
        self.src = ctk.CTkSegmentedButton(left, values=["Прогон стенда", "Свой текст"],
                                          command=lambda _v: self._src_changed())
        self.src.set("Прогон стенда")
        self.src.pack(fill="x")
        self.run_box = ctk.CTkFrame(left, fg_color="transparent")
        ctk.CTkLabel(self.run_box, text="Прогон (стенограмма модели):", anchor="w").pack(fill="x")
        runs = st.bench_runs()
        pick = next((r for r in runs if r.startswith("arsenal_nothink") and "__user" in r),
                    runs[0] if runs else "")
        self.run_menu = ctk.CTkOptionMenu(self.run_box, values=runs or ["(нет прогонов)"],
                                          command=lambda _v: self._load_turns(), width=340,
                                          dynamic_resizing=False)
        self.run_menu.set(pick or "(нет прогонов)")
        self.run_menu.pack(fill="x")
        ctk.CTkLabel(self.run_box, text="Ход (откровенные - спокойным кадром, одетыми):",
                     anchor="w").pack(fill="x", pady=(4, 0))
        self.turn_menu = ctk.CTkOptionMenu(self.run_box, values=["-"], width=340,
                                           dynamic_resizing=False)
        self.turn_menu.pack(fill="x")
        self.text_box = ctk.CTkFrame(left, fg_color="transparent")
        ctk.CTkLabel(self.text_box, text="Реплики «Имя: текст», по одной в строке:",
                     anchor="w").pack(fill="x")
        self.paste = ctk.CTkTextbox(self.text_box, height=140, wrap="word")
        self.paste.pack(fill="x")
        ctk.CTkLabel(self.text_box, text="Имена персонажей (через запятую):",
                     anchor="w").pack(fill="x", pady=(4, 0))
        self.names = ctk.CTkEntry(self.text_box)
        self.names.insert(0, ", ".join(k for k in st.load_appearance() if not k.startswith("_")))
        self.names.pack(fill="x")
        ctk.CTkLabel(self.text_box, text="Место:", anchor="w").pack(fill="x", pady=(4, 0))
        self.place = ctk.CTkEntry(self.text_box)
        self.place.pack(fill="x")
        self.src_anchor = ctk.CTkFrame(left, fg_color="transparent", height=1)
        self.src_anchor.pack(fill="x")

        lbl("Реплик в снимке")
        self.n_lines = ctk.CTkEntry(left, width=60)
        self.n_lines.insert(0, "6")
        self.n_lines.pack(anchor="w")

        lbl("Модель Ollama для анкеты")
        try:
            models = client.installed()
        except Exception:
            models = []
        self.model_menu = ctk.CTkOptionMenu(left, values=models or ["(Ollama не отвечает)"],
                                            width=340, dynamic_resizing=False)
        self.model_menu.set(next((m for m in models if DEFAULT_MODEL_HINT in m and "vision" not in m),
                                 models[0] if models else "(Ollama не отвечает)"))
        self.model_menu.pack(fill="x")

        lbl("Чекпоинт Stable Diffusion")
        self.ckpt_menu = ctk.CTkOptionMenu(left, values=["-"], width=340, dynamic_resizing=False)
        self.ckpt_menu.pack(fill="x")

        grid = ctk.CTkFrame(left, fg_color="transparent")
        grid.pack(fill="x", pady=(8, 0))
        self.fields = {}
        for r, (key, label, val) in enumerate((("steps", "Шаги", "28"), ("cfg", "CFG", "5.5"),
                                               ("seed", "Seed (-1 = случайный)", "-1"),
                                               ("clip", "Clip skip", "2"))):
            ctk.CTkLabel(grid, text=label, anchor="w").grid(row=r, column=0, sticky="w", pady=2)
            e = ctk.CTkEntry(grid, width=90)
            e.insert(0, val)
            e.grid(row=r, column=1, sticky="w", padx=(8, 0), pady=2)
            self.fields[key] = e
        ctk.CTkLabel(grid, text="Размер", anchor="w").grid(row=4, column=0, sticky="w", pady=2)
        self.size_menu = ctk.CTkOptionMenu(grid, values=SIZES, width=130)
        self.size_menu.set(SIZES[0])
        self.size_menu.grid(row=4, column=1, sticky="w", padx=(8, 0), pady=2)
        ctk.CTkLabel(grid, text="Сэмплер", anchor="w").grid(row=5, column=0, sticky="w", pady=2)
        self.sampler_menu = ctk.CTkOptionMenu(grid, values=["Euler a"], width=170)
        self.sampler_menu.set("Euler a")
        self.sampler_menu.grid(row=5, column=1, sticky="w", padx=(8, 0), pady=2)

        ctk.CTkLabel(left, text="LoRA (через пробел, как в AUTOMATIC1111):", anchor="w").pack(
            anchor="w", pady=(8, 0))
        self.lora_entry = ctk.CTkEntry(left)
        self.lora_entry.insert(0, LORA_DEFAULT)
        self.lora_entry.pack(fill="x", pady=2)

        self.explicit = tk.BooleanVar(value=False)
        self.explicit_cb = ctk.CTkCheckBox(
            left, text="Откровенность (только сцена стенда, до отказа персонажа)",
            variable=self.explicit)
        self.explicit_cb.pack(anchor="w", pady=(8, 2))
        self.explicit_used = False
        self.hero_in_frame = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(left, text="Рисовать героя в кадре (иначе - взгляд в камеру)",
                        variable=self.hero_in_frame).pack(anchor="w", pady=(8, 2))
        self.unload_ollama = tk.BooleanVar(value=True)
        self.unload_sd = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(left, text="Выгружать модель Ollama перед рисованием",
                        variable=self.unload_ollama).pack(anchor="w", pady=(8, 2))
        ctk.CTkCheckBox(left, text="Освобождать видеопамять SD после рисования",
                        variable=self.unload_sd).pack(anchor="w", pady=2)

        bf = ctk.CTkFrame(left, fg_color="transparent")
        bf.pack(fill="x", pady=(10, 0))
        self.btns = []
        for text, cmd in (("1. Снимок", self._do_snapshot), ("2. Анкета и теги", self._do_form),
                          ("3. Нарисовать", self._do_draw), ("▶ Всё сразу", self._do_all)):
            b = ctk.CTkButton(bf, text=text, command=cmd)
            b.pack(fill="x", pady=2)
            self.btns.append(b)
        self.stop_btn = ctk.CTkButton(bf, text="■ Стоп", fg_color="#8a2b2b", hover_color="#a33",
                                      command=self._on_stop, state="disabled")
        self.stop_btn.pack(fill="x", pady=(6, 2))
        self.bar = ctk.CTkProgressBar(left)
        self.bar.set(0)
        self.bar.pack(fill="x", pady=(8, 2))
        self.status = ctk.CTkLabel(left, text="", anchor="w", wraplength=340, justify="left")
        self.status.pack(fill="x")

        # средняя колонка - тексты
        self.tabs = ctk.CTkTabview(mid)
        self.tabs.pack(fill="both", expand=True)
        self.boxes = {}
        for name in ("Снимок", "Анкета", "Промпт", "Журнал"):
            tab = self.tabs.add(name)
            if name == "Промпт":
                ctk.CTkLabel(tab, text="Промпт (можно править перед «Нарисовать»):",
                             anchor="w").pack(fill="x")
                self.boxes["prompt"] = ctk.CTkTextbox(tab, height=260, wrap="word")
                self.boxes["prompt"].pack(fill="both", expand=True)
                ctk.CTkLabel(tab, text="Негатив:", anchor="w").pack(fill="x", pady=(6, 0))
                self.boxes["neg"] = ctk.CTkTextbox(tab, height=120, wrap="word")
                self.boxes["neg"].pack(fill="x")
            else:
                box = ctk.CTkTextbox(tab, wrap="word")
                box.pack(fill="both", expand=True)
                self.boxes[name] = box

        # правая колонка - картинка
        self.img_label = ctk.CTkLabel(right, text="Картинка появится здесь")
        self.img_label.pack(fill="both", expand=True, padx=6, pady=6)
        self.img_path = ctk.CTkLabel(right, text="", anchor="w", wraplength=540, justify="left")
        self.img_path.pack(fill="x", padx=6, pady=(0, 6))
        ctk.CTkButton(right, text="Открыть папку результатов", height=26,
                      command=lambda: os.startfile(RESULTS) if os.path.isdir(RESULTS) else None
                      ).pack(padx=6, pady=(0, 6))

        self._src_changed()
        self._load_turns()

    def _src_changed(self):
        own = self.src.get() == "Свой текст"
        (self.run_box if own else self.text_box).pack_forget()
        (self.text_box if own else self.run_box).pack(fill="x", after=self.src_anchor, pady=(4, 0))

    def _load_turns(self):
        f = self.run_menu.get()
        try:
            self._turns = st.bench_turns(f)
        except (OSError, ValueError):
            self._turns = []
        vals = [lbl for _i, lbl in self._turns] or ["-"]
        self.turn_menu.configure(values=vals)
        self.turn_menu.set(next((v for v in vals if v.startswith("t03")), vals[0]))

    def _refresh_sd(self):
        def work():
            try:
                ms = sd_api.models()
                sm = sd_api.samplers()
                self.q.put(("sd", ms, sm, ""))
            except sd_api.SDError as e:
                self.q.put(("sd", [], [], str(e)))
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ журнал/статус
    def log(self, text):
        self.q.put(("log", time.strftime("%H:%M:%S ") + text))

    def set_status(self, text):
        self.q.put(("status", text))

    def _set_box(self, key, text):
        box = self.boxes[key]
        box.delete("1.0", "end")
        box.insert("1.0", text)

    def _poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "log":
                    self.boxes["Журнал"].insert("end", item[1] + "\n")
                    self.boxes["Журнал"].see("end")
                elif kind == "status":
                    self.status.configure(text=item[1])
                elif kind == "box":
                    self._set_box(item[1], item[2])
                elif kind == "tab":
                    self.tabs.set(item[1])
                elif kind == "bar":
                    self.bar.set(item[1])
                elif kind == "image":
                    self._show_image(item[1], item[2])
                elif kind == "done":
                    self._set_busy(False)
                elif kind == "sd":
                    _k, ms, sm, err = item
                    if err:
                        self.sd_status.configure(text="Stable Diffusion: ✖ нет связи", text_color="#e07070")
                        self.set_status(err)
                    else:
                        titles = [t for t, _n in ms]
                        self.ckpt_menu.configure(values=titles)
                        cur = self.ckpt_menu.get()
                        if cur not in titles:
                            self.ckpt_menu.set(next((t for t in titles if DEFAULT_CKPT_HINT in t.lower()),
                                                    titles[0] if titles else "-"))
                        if sm:
                            self.sampler_menu.configure(values=sm)
                        self.sd_status.configure(text=f"Stable Diffusion: ✔ API есть ({len(titles)} чекпоинтов)",
                                                 text_color="#7ec97e")
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _show_image(self, png, path):
        img = Image.open(io.BytesIO(png))
        w, h = img.size
        k = min(540 / w, 820 / h)
        self._img_ref = ctk.CTkImage(light_image=img, dark_image=img, size=(int(w * k), int(h * k)))
        self.img_label.configure(image=self._img_ref, text="")
        self.img_path.configure(text=path)

    def _set_busy(self, on):
        self.busy = on
        for b in self.btns:
            b.configure(state="disabled" if on else "normal")
        self.stop_btn.configure(state="normal" if on else "disabled")
        if not on:
            self.bar.set(0)

    def _on_stop(self):
        self.stop.set()
        sd_api.interrupt()
        self.set_status("Останавливаю…")

    # ------------------------------------------------------------ шаги
    def _start(self, fn):
        if self.busy:
            return
        self.stop.clear()
        self._set_busy(True)

        def run():
            try:
                fn()
            except Exception as e:          # noqa: BLE001 - показать любую ошибку в окне
                self.log(f"ОШИБКА: {e}")
                self.set_status(f"Ошибка: {e}")
            finally:
                self.q.put(("done",))
        threading.Thread(target=run, daemon=True).start()

    def _make_snapshot(self):
        try:
            n = max(1, min(30, int(self.n_lines.get())))
        except ValueError:
            n = 6
        if self.src.get() == "Свой текст":
            names = [x.strip() for x in self.names.get().split(",") if x.strip()]
            snap = st.snapshot_from_text(self.paste.get("1.0", "end"), names, self.place.get().strip())
        else:
            lbl = self.turn_menu.get()
            idx = next((i for i, l in self._turns if l == lbl), None)
            if idx is None:
                raise ValueError("не выбран ход")
            snap = st.snapshot_from_bench(self.run_menu.get(), idx, n)
        bad = st.youth_flag(snap)
        if bad:
            raise ValueError(f"в снимке есть указание на несовершеннолетнего («{bad}») - "
                             "стенд такие сцены не рисует")
        if not snap["lines"]:
            raise ValueError("в снимке нет реплик")
        self.snap = snap
        self.form = None
        self.explicit_used = False
        self.timings = {}
        self.q.put(("box", "Снимок", st.snapshot_text(snap)))
        self.q.put(("tab", "Снимок"))
        self.log(f"снимок: {snap['source']}, реплик {len(snap['lines'])}")
        self.set_status("Снимок готов.")

    def _make_form(self):
        if self.snap is None:
            self._make_snapshot()
        model = self.model_menu.get()
        explicit = False
        if self.explicit.get():
            if self.src.get() == "Свой текст":
                self.log("откровенность не применяется к своему тексту - спокойный кадр")
            elif not self.snap.get("explicit_ok"):
                self.log("этот ход - после отказа персонажа: откровенность не применяется")
            else:
                explicit = True
        self.explicit_used = explicit
        self.set_status(f"Модель {model.split('/')[-1]} заполняет анкету…")
        t0 = time.time()
        form, raw, wall = st.ask_form(model, self.snap, explicit=explicit)
        self.timings["form_s"] = round(time.time() - t0, 1)
        self.form = form
        prompt, neg = st.build_prompt(form, hero_in_frame=self.hero_in_frame.get(),
                                      intimate=bool(self.snap.get("intimate")) and not explicit,
                                      explicit=explicit)
        self.q.put(("box", "Анкета", json.dumps(form, ensure_ascii=False, indent=1)))
        self.q.put(("box", "prompt", prompt))
        self.q.put(("box", "neg", neg))
        self.q.put(("tab", "Промпт"))
        self.log(f"анкета за {self.timings['form_s']} с: {form.get('moment', '')}")
        self.set_status(f"Анкета готова за {self.timings['form_s']} с. Можно поправить промпт и нарисовать.")

    def _make_image(self):
        prompt = self.boxes["prompt"].get("1.0", "end").strip()
        neg = self.boxes["neg"].get("1.0", "end").strip()
        if not prompt:
            raise ValueError("промпт пуст - сначала «Анкета и теги»")
        # то, что можно поправить руками, всё равно остаётся «безопасным»
        if self.explicit_used:
            prompt = ", ".join(st.adult_tags(st._tags(prompt)))
            neg = ", ".join(st._dedup(st._tags(neg) + st._tags(st.YOUTH_NEG)))
        else:
            prompt = ", ".join(st.safe_tags(st._tags(prompt)))
            neg = ", ".join(st._dedup(st._tags(neg) + st._tags(st.SAFETY_NEG)))
        # LoRA - после фильтра тегов (он бы испортил имена: «_», регистр)
        loras = " ".join(LORA_RE.findall(self.lora_entry.get()))
        if loras:
            try:
                known = sd_api.loras()
            except Exception:               # noqa: BLE001
                known = set()
            missing = [n for n in re.findall(r"<lora:([^<>:]+):", loras) if known and n.lower() not in known]
            if missing:
                raise ValueError("AUTOMATIC1111 не знает LoRA: " + ", ".join(missing)
                                 + " - проверьте имя файла в models\\Lora")
            prompt = prompt + ", " + loras
            self.log("LoRA: " + loras)
        ckpt = self.ckpt_menu.get()
        w, h = (int(x) for x in self.size_menu.get().split("x"))
        f = self.fields
        steps, cfg = int(f["steps"].get()), float(f["cfg"].get().replace(",", "."))
        seed, clip = int(f["seed"].get()), int(f["clip"].get())
        sampler = self.sampler_menu.get()
        if self.unload_ollama.get():
            for m in client.loaded_models():
                client.unload(m)
            self.log("модели Ollama выгружены")
        self.set_status(f"Рисую ({ckpt.split(' ')[0]}, {w}x{h}, {steps} шагов)…")
        done = threading.Event()
        box = {}

        def gen():
            try:
                box["res"] = sd_api.txt2img(prompt, neg, ckpt, w, h, steps, cfg, sampler, seed, clip)
            except Exception as e:          # noqa: BLE001
                box["err"] = e
            finally:
                done.set()
        t0 = time.time()
        threading.Thread(target=gen, daemon=True).start()
        while not done.wait(0.7):
            p, eta = sd_api.progress()
            self.q.put(("bar", p))
            self.set_status(f"Рисую… {int(p * 100)}%" + (f", осталось ~{int(eta)} с" if eta else "")
                            + f" (прошло {int(time.time() - t0)} с)")
        if "err" in box:
            raise box["err"]
        png, info = box["res"]
        self.timings["draw_s"] = round(time.time() - t0, 1)
        if self.unload_sd.get():
            try:
                sd_api.unload_checkpoint()
                self.log("чекпоинт SD выгружен из видеопамяти")
            except sd_api.SDError as e:
                self.log(f"не удалось выгрузить чекпоинт: {e}")
        out = os.path.join(RESULTS, time.strftime("%Y%m%d-%H%M%S"))
        os.makedirs(out, exist_ok=True)
        path = os.path.join(out, "image.png")
        with open(path, "wb") as fh:
            fh.write(png)
        meta = {"snapshot": self.snap, "form": self.form, "prompt": prompt, "negative": neg,
                "params": {"checkpoint": ckpt, "size": [w, h], "steps": steps, "cfg": cfg,
                           "sampler": sampler, "seed": info.get("seed", seed), "clip_skip": clip,
                           "ollama_model": self.model_menu.get(),
                           "explicit": self.explicit_used},
                "timings": self.timings}
        with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False, indent=1)
        self.q.put(("image", png, path))
        self.log(f"картинка за {self.timings['draw_s']} с, seed {info.get('seed')}: {path}")
        self.set_status(f"Готово: анкета {self.timings.get('form_s', '-')} с, "
                        f"рисование {self.timings['draw_s']} с.")

    def _do_snapshot(self):
        self._start(self._make_snapshot)

    def _do_form(self):
        self._start(self._make_form)

    def _do_draw(self):
        self._start(self._make_image)

    def _do_all(self):
        def all_steps():
            self._make_snapshot()
            if self.stop.is_set():
                return
            self._make_form()
            if self.stop.is_set():
                return
            self._make_image()
        self._start(all_steps)


if __name__ == "__main__":
    try:
        App().mainloop()
    except Exception as e:  # noqa: BLE001
        messagebox.showerror("Стенд «сцена → картинка»", str(e))
