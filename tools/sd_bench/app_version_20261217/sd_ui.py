"""
Вкладка «SD» правой панели: картинка текущей сцены через Stable Diffusion
(AUTOMATIC1111 с --api). Логика без окна - в sd_scene.py, все проверки -
в sd_rules.py.

Mixin к gui.App: использует self.store, self.history, self.active,
self._char_blocks(), self._model_for(), self._run_hidden(), self.log_queue,
self._fmt_log_entry(), self._refresh_photo_panels(), self._gallery_idx.

Режим картинки (обычный или откровенный соло) решает sd_rules.mode_for();
до и после анкеты - sd_rules.before_form() / after_form(). Все настройки
вкладки сохраняются в sd_settings.json сразу при изменении. Удаление из
галереи - в gui.py (_gallery_delete), здесь только добавление.
"""
import io
import queue
import threading
import time
import tkinter as tk

import customtkinter as ctk

import sd_rules
import sd_scene
from i18n import t
from ollama_client import OLLAMA_URL

PAD = 8
PAD_TIGHT = 4
PREVIEW_W = 330
PREVIEW_H = 470


def _err_text(e):
    s = str(e)
    if s.startswith("no_answer"):
        return t("sd_err_no_answer")
    if s == "no_api":
        return t("sd_err_no_api")
    if s == "no_image":
        return t("sd_err_no_image")
    return s


class SDTabMixin:
    # ------------------------------------------------------------ построение
    def _build_sd_tab(self, tab):
        self._sd = self.store.load_sd_settings()
        self._sd_q = queue.Queue()
        self._sd_busy = False
        self._sd_stop = threading.Event()
        self._sd_replies = 0
        self._sd_last = None            # {"png": bytes, "path": Path, "added": bool}
        self._sd_save_job = None
        self._sd_vars = {}

        tab.grid_rowconfigure(1, weight=1)
        tab.grid_columnconfigure(0, weight=1)
        bar = ctk.CTkFrame(tab, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, PAD_TIGHT))
        self._sd_draw_btn = ctk.CTkButton(bar, text=t("sd_draw_btn"), width=150,
                                          command=lambda: self._sd_start(auto=False))
        self._sd_draw_btn.pack(side="left")
        self._sd_stop_btn = ctk.CTkButton(bar, text=t("sd_stop_btn"), width=70, state="disabled",
                                          fg_color="#8a2d2d", hover_color="#a33",
                                          command=self._sd_on_stop)
        self._sd_stop_btn.pack(side="left", padx=(PAD_TIGHT, 0))
        self._sd_gallery_btn = ctk.CTkButton(bar, text=t("sd_to_gallery_btn"), width=96,
                                             state="disabled", fg_color="gray30",
                                             hover_color="gray40", command=self._sd_add_last)
        self._sd_gallery_btn.pack(side="left", padx=(PAD_TIGHT, 0))

        body = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        self._sd_body = body

        self._sd_status = ctk.CTkLabel(body, text=t("sd_status_idle"), anchor="w", justify="left",
                                       wraplength=PREVIEW_W, text_color="gray")
        self._sd_status.pack(fill="x")
        self._sd_bar = ctk.CTkProgressBar(body)
        self._sd_bar.set(0)
        self._sd_bar.pack(fill="x", pady=(2, PAD_TIGHT))
        self._sd_img = ctk.CTkLabel(body, text=t("sd_preview_empty"), text_color="gray",
                                    width=PREVIEW_W, height=120)
        self._sd_img.pack(pady=(0, PAD_TIGHT))
        self._sd_img_ctk = None
        self._sd_prompt_box = ctk.CTkTextbox(body, height=70, wrap="word",
                                             font=ctk.CTkFont(size=10), state="disabled")
        self._sd_prompt_box.pack(fill="x", pady=(0, PAD))

        s = self._sd
        # --- авто
        self._sd_section(body, t("sd_sec_auto"))
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.pack(fill="x")
        self._sd_check(row, "auto", t("sd_auto")).pack(side="left")
        self._sd_entry(row, "auto_every", 50).pack(side="left", padx=(PAD_TIGHT, PAD_TIGHT))
        ctk.CTkLabel(row, text=t("sd_auto_replies")).pack(side="left")
        self._sd_check(body, "auto_gallery", t("sd_auto_gallery")).pack(anchor="w", pady=(2, 0))

        # --- теги
        self._sd_section(body, t("sd_sec_tags"))
        ctk.CTkLabel(body, text=t("sd_always_pos"), anchor="w").pack(fill="x")
        self._sd_text(body, "always_pos").pack(fill="x")
        ctk.CTkLabel(body, text=t("sd_always_neg"), anchor="w").pack(fill="x", pady=(PAD_TIGHT, 0))
        self._sd_text(body, "always_neg").pack(fill="x")
        ctk.CTkLabel(body, text=t("sd_loras"), anchor="w").pack(fill="x", pady=(PAD_TIGHT, 0))
        self._sd_text(body, "loras", height=48).pack(fill="x")

        # --- Stable Diffusion
        self._sd_section(body, t("sd_sec_sd"))
        ctk.CTkLabel(body, text=t("sd_url"), anchor="w").pack(fill="x")
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.pack(fill="x")
        self._sd_entry(row, "url", 210).pack(side="left")
        ctk.CTkButton(row, text=t("sd_check_btn"), width=96,
                      command=self._sd_check_server).pack(side="left", padx=(PAD_TIGHT, 0))
        self._sd_server_lbl = ctk.CTkLabel(body, text="", anchor="w", justify="left",
                                           wraplength=PREVIEW_W, text_color="gray")
        self._sd_server_lbl.pack(fill="x")
        grid = ctk.CTkFrame(body, fg_color="transparent")
        grid.pack(fill="x", pady=(PAD_TIGHT, 0))
        r = 0
        ctk.CTkLabel(grid, text=t("sd_checkpoint"), anchor="w").grid(row=r, column=0, sticky="w")
        self._sd_ckpt_menu = self._sd_menu(grid, "checkpoint", [s["checkpoint"] or "—"], 220)
        self._sd_ckpt_menu.grid(row=r, column=1, sticky="w", padx=(PAD, 0), pady=1)
        r += 1
        ctk.CTkLabel(grid, text=t("sd_sampler"), anchor="w").grid(row=r, column=0, sticky="w")
        self._sd_sampler_menu = self._sd_menu(grid, "sampler", [s["sampler"]], 160)
        self._sd_sampler_menu.grid(row=r, column=1, sticky="w", padx=(PAD, 0), pady=1)
        r += 1
        ctk.CTkLabel(grid, text=t("sd_size"), anchor="w").grid(row=r, column=0, sticky="w")
        sizes = list(dict.fromkeys([s["size"], *sd_scene.SIZES]))
        self._sd_menu(grid, "size", sizes, 130).grid(row=r, column=1, sticky="w",
                                                     padx=(PAD, 0), pady=1)
        for key, lbl in (("steps", "sd_steps"), ("cfg", "sd_cfg"), ("seed", "sd_seed"),
                         ("clip_skip", "sd_clip")):
            r += 1
            ctk.CTkLabel(grid, text=t(lbl), anchor="w").grid(row=r, column=0, sticky="w")
            self._sd_entry(grid, key, 90).grid(row=r, column=1, sticky="w", padx=(PAD, 0), pady=1)

        # --- анкета
        self._sd_section(body, t("sd_sec_form"))
        grid = ctk.CTkFrame(body, fg_color="transparent")
        grid.pack(fill="x")
        ctk.CTkLabel(grid, text=t("sd_form_model"), anchor="w").grid(row=0, column=0, sticky="w")
        self._sd_model_menu = self._sd_menu(grid, "form_model", [self._sd_model_label("")], 220,
                                            to_value=self._sd_model_value,
                                            to_label=self._sd_model_label)
        self._sd_model_menu.grid(row=0, column=1, sticky="w", padx=(PAD, 0), pady=1)
        ctk.CTkLabel(grid, text=t("sd_lines"), anchor="w").grid(row=1, column=0, sticky="w")
        self._sd_entry(grid, "lines", 60).grid(row=1, column=1, sticky="w", padx=(PAD, 0), pady=1)
        self._sd_check(body, "hero_in_frame", t("sd_hero_in_frame")).pack(anchor="w", pady=(2, 0))
        self._sd_check(body, "unload_ollama", t("sd_unload_ollama")).pack(anchor="w", pady=(2, 0))
        self._sd_check(body, "free_vram", t("sd_free_vram")).pack(anchor="w", pady=(2, 0))
        ctk.CTkLabel(body, text=t("sd_hint"), anchor="w", justify="left", wraplength=PREVIEW_W,
                     font=ctk.CTkFont(size=10), text_color="gray").pack(fill="x", pady=(PAD, 2))

        self.after(1500, self._sd_check_server)       # списки чекпоинтов/сэмплеров, если SD уже запущен

    # ---- маленькие помощники формы (каждое изменение сразу сохраняется)
    def _sd_section(self, parent, text):
        ctk.CTkLabel(parent, text=text, anchor="w",
                     font=ctk.CTkFont(size=13, weight="bold")).pack(fill="x", pady=(PAD, 2))

    def _sd_check(self, parent, key, text):
        v = tk.BooleanVar(value=bool(self._sd[key]))
        self._sd_vars[key] = ("bool", v)
        v.trace_add("write", lambda *_: self._sd_changed())
        return ctk.CTkCheckBox(parent, text=text, variable=v, checkbox_width=18, checkbox_height=18)

    def _sd_entry(self, parent, key, width):
        v = tk.StringVar(value=str(self._sd[key]))
        self._sd_vars[key] = ("str", v)
        v.trace_add("write", lambda *_: self._sd_changed())
        return ctk.CTkEntry(parent, textvariable=v, width=width)

    def _sd_text(self, parent, key, height=56):
        box = ctk.CTkTextbox(parent, height=height, wrap="word")
        box.insert("1.0", self._sd[key])
        self._sd_vars[key] = ("text", box)
        box.bind("<KeyRelease>", lambda _e: self._sd_changed())
        box.bind("<<Paste>>", lambda _e: self.after(50, self._sd_changed))
        return box

    def _sd_menu(self, parent, key, values, width, to_value=None, to_label=None):
        to_label = to_label or (lambda x: x or "—")
        to_value = to_value or (lambda x: "" if x == "—" else x)
        m = ctk.CTkOptionMenu(parent, values=values, width=width, dynamic_resizing=False,
                              command=lambda _v: self._sd_changed())
        m.set(to_label(self._sd[key]))
        self._sd_vars[key] = ("menu", m, to_value)
        return m

    def _sd_model_label(self, v):
        return v or t("sd_model_chat")

    def _sd_model_value(self, label):
        return "" if label == t("sd_model_chat") else label

    def _sd_collect(self) -> dict:
        d = dict(self._sd)
        for key, spec in self._sd_vars.items():
            kind = spec[0]
            if kind == "bool":
                d[key] = bool(spec[1].get())
            elif kind == "str":
                d[key] = spec[1].get()
            elif kind == "text":
                d[key] = spec[1].get("1.0", "end").strip()
            elif kind == "menu":
                d[key] = spec[2](spec[1].get())
        return sd_scene.normalize(d)

    def _sd_changed(self):
        if self._sd_save_job is not None:
            try:
                self.after_cancel(self._sd_save_job)
            except Exception:
                pass
        self._sd_save_job = self.after(500, self._sd_save)

    def _sd_save(self):
        self._sd_save_job = None
        self._sd = self._sd_collect()
        try:
            self.store.save_sd_settings(self._sd)
        except OSError as e:
            self._sd_set_status(t("sd_err_save", err=e))

    def _sd_set_status(self, text, color="gray"):
        try:
            self._sd_status.configure(text=text, text_color=color)
        except tk.TclError:
            pass

    # ---- сервер: проверка, списки
    def _sd_check_server(self):
        url = self._sd_collect()["url"]

        def work():
            c = sd_scene.Client(url)
            try:
                models, samplers = c.models(), c.samplers()
                self._sd_q.put(("server", True, models, samplers))
            except sd_scene.SDError as e:
                self._sd_q.put(("server", False, _err_text(e), None))
        threading.Thread(target=work, daemon=True).start()
        self._sd_poll_soon()

    def _sd_fill_models(self):
        try:
            models = list_models_safe()
        except Exception:
            models = []
        vals = [t("sd_model_chat"), *models]
        self._sd_model_menu.configure(values=vals)

    # ------------------------------------------------------------ рисование
    def _sd_start(self, auto=False):
        if self._sd_busy:
            return
        self._sd_save()
        s = dict(self._sd)
        hero = self.active.get("protagonist")
        hero_name = (getattr(hero, "name", "") or "").strip()
        blocks = self._char_blocks() or tuple(b for b in ("character",) if self.active.get(b))
        chars = [self.active.get(b) for b in blocks if self.active.get(b) is not None]
        names = [(c.name or "").strip() for c in chars if (c.name or "").strip()]
        cards = {(c.name or "").strip(): (c.appearance or "").strip() for c in chars}
        if hero is not None and hero_name:
            cards[hero_name] = (getattr(hero, "appearance", "") or "").strip()
        env = self.active.get("environment")
        place = "; ".join(x for x in (getattr(env, "name", ""), getattr(env, "location", ""),
                                      getattr(env, "time_of_day", ""), getattr(env, "weather", ""),
                                      getattr(env, "atmosphere", "")) if x) if env else ""
        snap = sd_scene.snapshot(self.history, s["lines"], hero_name, names, cards, place)
        if not snap["lines"]:
            if not auto:
                self._sd_set_status(t("sd_no_lines"), "#e0a040")
            return
        model = s["form_model"] or self._model_for(blocks[0] if blocks else None)
        if not model or self._no_model(model):
            self._sd_set_status(t("sd_no_model"), "#e0a040")
            return
        s["_hero"] = hero_name
        owner = blocks[0] if blocks else "character"
        owner_obj = self.active.get(owner)
        mode = sd_rules.mode_for(owner_obj)
        if sd_rules.card_blocked(owner_obj):
            self.log_queue.put(self._fmt_log_entry("SD", t("sd_explicit_blocked")))
        self._sd_busy = True
        self._sd_stop.clear()
        self._sd_draw_btn.configure(state="disabled")
        self._sd_stop_btn.configure(state="normal")
        self._sd_bar.set(0)
        self._sd_set_status(t("sd_st_form", model=model.split("/")[-1]))
        threading.Thread(target=self._sd_worker, args=(s, snap, model, owner, auto, mode),
                         daemon=True).start()
        self._sd_poll_soon()

    def _sd_worker(self, s, snap, model, owner, auto, mode):
        q = self._sd_q

        def stop(key, **kw):
            q.put(("done", None, t(key, **kw)))

        try:
            t0 = time.time()
            why = sd_rules.before_form(mode, snap)
            if why:
                return stop(why, name=mode.explicit)
            names = [mode.explicit] if mode.solo else snap["names"]
            raw = self._run_hidden(
                model, sd_scene.form_messages(snap, mode),
                {"temperature": 0.4, "num_ctx": 8192, "num_predict": 700},
                "0" if s["unload_ollama"] else None,
                t("log_sd_form_req"), t("log_sd_form_resp"), stop_event=self._sd_stop,
                response_format=sd_scene.form_schema(names, mode))
            if self._sd_stop.is_set():
                return stop("sd_st_stopped")
            if not raw:
                return stop("sd_err_form_empty")
            try:
                form = sd_scene.parse_form(raw)
            except ValueError:
                return stop("sd_err_form_json")
            t_form = time.time() - t0
            why = sd_rules.after_form(mode, form)
            if why:
                return stop(why)
            prompt, neg = sd_scene.build_prompt(form, s, mode)
            q.put(("prompt", prompt))
            c = sd_scene.Client(s["url"])
            want = sd_scene.LORA_NAME_RE.findall(prompt)
            if want:
                known = c.loras()
                missing = [n for n in want if n.lower() not in known]
                if missing:
                    return stop("sd_err_lora", names=", ".join(missing))
            if s["unload_ollama"]:
                sd_scene.unload_ollama(OLLAMA_URL)
            q.put(("status", t("sd_st_draw")))
            box, ev = {}, threading.Event()

            def gen():
                try:
                    box["res"] = c.txt2img(prompt, neg, s)
                except Exception as e:      # noqa: BLE001
                    box["err"] = e
                finally:
                    ev.set()
            t1 = time.time()
            threading.Thread(target=gen, daemon=True).start()
            while not ev.wait(0.7):
                if self._sd_stop.is_set():
                    c.interrupt()
                p, eta = c.progress()
                q.put(("progress", p, eta, time.time() - t1))
            if self._sd_stop.is_set():
                return stop("sd_st_stopped")
            if "err" in box:
                q.put(("done", None, _err_text(box["err"])))
                return
            png, seed = box["res"]
            t_draw = time.time() - t1
            if s["free_vram"]:
                try:
                    c.unload_checkpoint()
                except sd_scene.SDError:
                    pass
            meta = {"moment": form.get("moment"), "explicit": mode.solo, "form": form, "prompt": prompt,
                    "negative": neg, "seed": seed, "form_model": model,
                    "settings": {k: v for k, v in s.items() if not k.startswith("_")},
                    "lines": snap["lines"], "form_s": round(t_form, 1),
                    "draw_s": round(t_draw, 1)}
            path = self.store.save_sd_image(png, meta)
            q.put(("image", png, path, owner, auto, round(t_form), round(t_draw)))
        except Exception as e:              # noqa: BLE001
            q.put(("done", None, _err_text(e)))

    def _sd_on_stop(self):
        self._sd_stop.set()
        self._sd_set_status(t("sd_st_stopping"))

    # ---- очередь от потоков -> окно
    def _sd_poll_soon(self):
        if not getattr(self, "_sd_polling", False):
            self._sd_polling = True
            self.after(150, self._sd_poll)

    def _sd_poll(self):
        try:
            while True:
                item = self._sd_q.get_nowait()
                self._sd_handle(item)
        except queue.Empty:
            pass
        except tk.TclError:
            return
        if self._sd_busy or not self._sd_q.empty():
            self.after(200, self._sd_poll)
        else:
            self._sd_polling = False
            self.after(600, self._sd_poll_tail)

    def _sd_poll_tail(self):
        # проверка сервера закончилась уже после остановки опроса
        if not self._sd_q.empty() and not getattr(self, "_sd_polling", False):
            self._sd_poll_soon()

    def _sd_handle(self, item):
        kind = item[0]
        if kind == "server":
            ok, a, b = item[1], item[2], item[3]
            if ok:
                self._sd_server_lbl.configure(text=t("sd_server_ok", n=len(a)), text_color="#5fbf5f")
                cur = self._sd["checkpoint"]
                vals = list(a) or ["—"]
                if cur and cur not in vals:
                    match = next((m for m in vals if m.split(" [")[0] == cur.split(" [")[0]), None)
                    cur = match or cur
                self._sd_ckpt_menu.configure(values=vals)
                self._sd_ckpt_menu.set(cur if cur else vals[0])
                self._sd_sampler_menu.configure(values=b or ["Euler a"])
                if self._sd["sampler"] not in (b or []):
                    self._sd_sampler_menu.set((b or ["Euler a"])[0])
                self._sd_changed()
            else:
                self._sd_server_lbl.configure(text=a, text_color="#e0a040")
            self._sd_fill_models()
        elif kind == "status":
            self._sd_set_status(item[1])
        elif kind == "prompt":
            self._sd_prompt_box.configure(state="normal")
            self._sd_prompt_box.delete("1.0", "end")
            self._sd_prompt_box.insert("1.0", item[1])
            self._sd_prompt_box.configure(state="disabled")
        elif kind == "progress":
            p, eta, el = item[1], item[2], item[3]
            self._sd_bar.set(max(0.0, min(1.0, p)))
            self._sd_set_status(t("sd_st_drawing", p=int(p * 100), el=int(el))
                                + (t("sd_st_eta", eta=int(eta)) if eta else ""))
        elif kind == "image":
            _, png, path, owner, auto, tf, td = item
            self._sd_finish()
            self._sd_last = {"png": png, "path": path, "owner": owner, "added": False}
            self._sd_show(png)
            msg = t("sd_st_done", tf=tf, td=td)
            if auto or self._sd["auto_gallery"]:
                if self._sd["auto_gallery"]:
                    msg += " " + self._sd_add_last(quiet=True)
            self._sd_set_status(msg, "#5fbf5f")
            self._sd_gallery_btn.configure(
                state="disabled" if self._sd_last["added"] else "normal")
        elif kind == "done":
            self._sd_finish()
            self._sd_set_status(item[2], "#e0a040")

    def _sd_finish(self):
        self._sd_busy = False
        try:
            self._sd_draw_btn.configure(state="normal")
            self._sd_stop_btn.configure(state="disabled")
            self._sd_bar.set(0)
        except tk.TclError:
            pass

    def _sd_show(self, png):
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(png))
            k = min(PREVIEW_W / im.width, PREVIEW_H / im.height)
            size = (max(1, int(im.width * k)), max(1, int(im.height * k)))
            self._sd_img_ctk = ctk.CTkImage(light_image=im, dark_image=im, size=size)
            self._sd_img.configure(image=self._sd_img_ctk, text="", height=size[1])
        except Exception:                   # noqa: BLE001
            self._sd_img.configure(text=t("sd_preview_empty"))

    # ---- галерея
    def _sd_add_last(self, quiet=False):
        last = self._sd_last
        if not last or last["added"]:
            return ""
        owner = last.get("owner") or "character"
        obj = self.active.get(owner)
        if obj is None:
            msg = t("sd_gallery_no_owner")
            if not quiet:
                self._sd_set_status(msg, "#e0a040")
            return msg
        try:
            name = self.store.import_photo(str(last["path"]))
        except Exception as e:              # noqa: BLE001
            msg = t("sd_gallery_err", err=e)
            if not quiet:
                self._sd_set_status(msg, "#e0a040")
            return msg
        self._gallery_append(owner, obj, name)
        last["added"] = True
        self._sd_gallery_btn.configure(state="disabled")
        msg = t("sd_gallery_added", name=obj.name or "—")
        if not quiet:
            self._sd_set_status(msg, "#5fbf5f")
        return msg

    def _gallery_append(self, owner, obj, name):
        self._gallery_set(obj, [*(obj.gallery or []), name])
        for block in getattr(self, "_photo_panels", {}):
            if self._side_owner(block) == owner:
                self._gallery_idx[block] = len(obj.gallery) - 1
        self._refresh_photo_panels()

    # ---- авто: каждые N ответов
    def _sd_on_reply(self):
        if not getattr(self, "_sd", None) or not self._sd.get("auto"):
            return
        if self.mode_value not in ("dialogue", "group"):
            return
        self._sd_replies += 1
        if self._sd_replies >= int(self._sd["auto_every"]) and not self._sd_busy:
            self._sd_replies = 0
            self._sd_start(auto=True)


def list_models_safe():
    from ollama_client import list_models
    return list_models()
