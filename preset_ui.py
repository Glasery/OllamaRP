"""
Окна управления пресетами.

- PresetEditDialog - форма создания/редактирования одного пресета.
- PresetManager   - список пресетов одного типа с кнопками
                    Создать / Редактировать / Удалить.

Оба - модальные CTkToplevel. grab_set откладывается через after(), т.к.
только что созданное окно ещё не "viewable" и немедленный grab бросает
исключение. Все конкретные различия между типами блоков берутся из
blocks.BLOCK_SPECS, здесь только общий каркас UI.
"""
import json
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

import dynamic_memory
import emotions
import i18n
import model_params
import photos
import scenario_stages
from i18n import t
from blocks import BLOCK_SPECS, CHAR_BLOCKS
from ollama_client import chat_stream, list_models, OllamaError
from prompt_builder import build_field_generation_messages

TEXTBOX_HEIGHT = 150
PHOTO_PREVIEW = 96          # сторона круглого превью фото в форме пресета, px
# Радиус скругления заглушки «нет фото»: CTkLabel добавляет к ширине текста
# отступ по радиусу, и при радиусе в пол-превью заглушка растягивалась в
# широкую «таблетку»; небольшой радиус держит её квадратом PHOTO_PREVIEW.
PHOTO_PLACEHOLDER_RADIUS = 10
MEDIA_BTN_W = 190           # ширина кнопки добавления/выбора - ОДНА у аватара, галереи и эмотиконов

# Та же шкала отступов, что и в gui.py (дублируется, чтобы не заводить
# зависимость gui <- preset_ui). PAD_TIGHT - плотно, PAD - базовый,
# PAD_SEC - между смысловыми группами / поля модалок.
PAD_TIGHT = 4
PAD = 8
PAD_SEC = 16


def clean_params_of(obj) -> dict:
    return model_params.clean_params(getattr(obj, "params", None)) if obj is not None else {}


class _ModalToplevel(ctk.CTkToplevel):
    """Общая логика: transient + отложенный grab + аккуратное закрытие."""

    def _init_modal(self, master):
        self.transient(master)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(90, self._grab)

    def _grab(self):
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self.lift()
        self.focus_force()

    def _close(self):
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


class TextEditDialog(_ModalToplevel):
    """Простое модальное окно правки одного многострочного текста.
    После закрытия: result = строка (в т.ч. пустая) или None (отмена).
    Кнопка «Сбросить к стандартному» ставит default_text."""

    def __init__(self, master, title, text, default_text="", help_text=""):
        super().__init__(master)
        self.result = None
        self._default = default_text
        self.title(title)
        self.geometry("640x480")

        if help_text:
            ctk.CTkLabel(self, text=help_text, justify="left", wraplength=600,
                         text_color="gray", font=ctk.CTkFont(size=11)).pack(
                anchor="w", padx=PAD_SEC, pady=(PAD_SEC, PAD_TIGHT))

        self._box = ctk.CTkTextbox(self, wrap="word")
        self._box.pack(fill="both", expand=True, padx=PAD_SEC, pady=(PAD_TIGHT, PAD))
        self._box.insert("1.0", text or "")

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=PAD_SEC, pady=(0, PAD_SEC))
        ctk.CTkButton(bar, text=t("save"), command=self._save).pack(side="right")
        ctk.CTkButton(bar, text=t("cancel"), fg_color="gray30", hover_color="gray40",
                      command=self._close).pack(side="right", padx=(0, PAD_TIGHT))
        if default_text:
            ctk.CTkButton(bar, text=t("reset_default"), fg_color="gray30",
                          hover_color="gray40", command=self._reset).pack(side="left")

        self._init_modal(master)

    def _reset(self):
        self._box.delete("1.0", "end")
        self._box.insert("1.0", self._default)

    def _save(self):
        self.result = self._box.get("1.0", "end").strip()
        self._close()


class _PhotoListSection:
    """Список фото в форме пресета (галерея / эмотиконы): заголовок, подсказка,
    кнопка добавления (можно выбрать сразу несколько файлов) и ряд превью с
    кнопкой «убрать» под каждым. Хранит ТОЛЬКО имена файлов (`self.names`);
    сами файлы импортирует `add_cb(path) -> имя` (бросает PhotoError)."""
    THUMB = 64            # максимальная сторона превью, px
    PER_ROW = 6
    TAG_W = 112           # ширина ячейки с выбором эмоции
    TAG_PER_ROW = 4

    def __init__(self, dlg, parent, title, hint, add_text, names, add_cb, png_only=False,
                 tags=None):
        # tags (dict имя файла -> эмоция) - под превью появляется выбор эмоции
        self.tags = dict(tags) if tags is not None else None
        self.dlg = dlg
        self.names = list(names or [])
        self._add_cb = add_cb
        self._png_only = png_only
        self._imgs = []                       # держим CTkImage, пока превью на экране
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(fill="x", pady=(PAD, PAD))
        head = ctk.CTkFrame(box, fg_color="transparent")
        head.pack(fill="x")
        ctk.CTkLabel(head, text=title, anchor="w", justify="left",
                     wraplength=330).pack(side="left", anchor="w")
        ctk.CTkButton(head, text=add_text, width=MEDIA_BTN_W, command=self._add).pack(
            side="right", anchor="n")
        if hint:
            ctk.CTkLabel(box, text=hint, anchor="w", justify="left", wraplength=470,
                         text_color="gray", font=ctk.CTkFont(size=11)).pack(
                fill="x", pady=(PAD_TIGHT, 0))
        self._grid = ctk.CTkFrame(box, fg_color="transparent")
        self._grid.pack(fill="x", pady=(PAD_TIGHT, 0))
        self.render()

    def render(self):
        for w in self._grid.winfo_children():
            w.destroy()
        self._imgs = []
        store = self.dlg._store
        tagged = self.tags is not None
        per_row = self.TAG_PER_ROW if tagged else self.PER_ROW
        cell_w = self.TAG_W if tagged else self.THUMB
        if not self.names:
            ctk.CTkLabel(self._grid, text=t("list_empty"), text_color="gray").grid(
                row=0, column=0, sticky="w")
            return
        for i, name in enumerate(self.names):
            cell = ctk.CTkFrame(self._grid, fg_color="transparent")
            cell.grid(row=i // per_row, column=i % per_row,
                      padx=PAD_TIGHT, pady=PAD_TIGHT, sticky="n")
            path = store.photo_path(name)
            pil = photos.load_rgba(path) if path else None
            if pil is not None:
                k = self.THUMB / max(pil.width, pil.height)
                size = (max(1, int(pil.width * k)), max(1, int(pil.height * k)))
                img = ctk.CTkImage(light_image=pil, dark_image=pil, size=size)
                self._imgs.append(img)
                lbl = ctk.CTkLabel(cell, text="", image=img, width=self.THUMB,
                                   height=self.THUMB)
            else:                              # файл пропал
                lbl = ctk.CTkLabel(cell, text="?", width=self.THUMB, height=self.THUMB,
                                   fg_color=("gray85", "gray20"), corner_radius=6)
            lbl.pack()
            if tagged:
                lang = i18n.get_lang()
                var = ctk.StringVar(value=emotions.label(self.tags.get(name, ""), lang) or "—")
                ctk.CTkOptionMenu(
                    cell, variable=var, values=["—"] + emotions.labels(lang), width=cell_w,
                    height=22, font=ctk.CTkFont(size=11), dynamic_resizing=False,
                    command=lambda v, n=name: self._set_tag(n, v)).pack(pady=(2, 0))
            ctk.CTkButton(cell, text="×", width=cell_w, height=20,
                          fg_color="gray30", hover_color="#a33333",
                          command=lambda n=name: self.remove(n)).pack(pady=(2, 0))

    def _set_tag(self, name, word):
        key = emotions.parse(word)
        if key:
            self.tags[name] = key
        else:
            self.tags.pop(name, None)

    def remove(self, name):
        if name in self.names:
            self.names.remove(name)
        if self.tags:
            self.tags.pop(name, None)
        self.render()

    def _add(self):
        if not photos.AVAILABLE:
            messagebox.showinfo(t("photo_err_title"), t("photo_need_pillow"),
                                parent=self.dlg)
            return
        exts = "*.png" if self._png_only else " ".join(f"*.{e}" for e in photos.EXTENSIONS)
        paths = filedialog.askopenfilenames(
            parent=self.dlg, title=t("photo_dlg_title"),
            filetypes=[(t("ft_images"), exts)] + ([] if self._png_only else [("*", "*.*")]))
        if not paths:
            return
        errors = []
        for path in paths:
            try:
                self.names.append(self._add_cb(path))
            except photos.EmoteError as e:     # не PNG / нет прозрачности - алерт
                errors.append(t(f"emote_err_{e.code}", name=Path(path).name))
            except photos.PhotoError as e:
                errors.append(t("emote_err_other", name=Path(path).name, err=e))
        self.render()
        if errors:
            title = t("emote_err_title") if self._png_only else t("photo_err_title")
            messagebox.showwarning(
                title, "\n".join(errors) + (t("emote_err_footer")
                                            if len(errors) < len(paths) else ""),
                parent=self.dlg)


class PresetEditDialog(_ModalToplevel):
    """Форма одного пресета. После закрытия result = объект или None."""

    def __init__(self, master, block, obj=None, gen_context=None, store=None):
        super().__init__(master)
        self.spec = BLOCK_SPECS[block]
        self._store = store                   # нужен для импорта фото
        self.block = block
        self.result = None
        self._base = obj                      # None => создаём новый

        # Контекст кнопки «Сгенерировать»: callable -> dict (модель, опции
        # семплинга, приёмник лога) либо None (кнопок не будет). Вызывается
        # в момент нажатия, чтобы модель/настройки были актуальными.
        self._gen_context = gen_context
        self._field_labels = i18n.field_labels(block)
        self._gen_btns = {}                   # attr -> кнопка «Сгенерировать»
        self._gen_q = queue.Queue()          # (attr, text|None, err|None) из потока
        self._gen_active = None              # attr, который сейчас генерится

        verb = t("editing") if obj is not None else t("new_preset")
        self.title(t("preset_win_title", verb=verb, title=i18n.block_title(block)))
        self.geometry("560x700")

        frame = ctk.CTkScrollableFrame(self)
        frame.pack(fill="both", expand=True, padx=PAD_SEC, pady=PAD_SEC)

        # Необязательное фото (персонаж / главный герой) - блок сверху формы.
        self._photo_name = getattr(obj, "photo", "") if obj is not None else ""
        self._photo_ctk = None                # держим ссылку, иначе превью пропадёт
        self._gallery = self._emotes = None
        if self.spec.get("photo") and store is not None:
            self._build_photo_row(frame)                       # АВАТАР (одно фото)
            self._gallery = _PhotoListSection(                 # ГАЛЕРЕЯ (несколько)
                self, frame, t("gallery_label"), "", t("gallery_add"),
                getattr(obj, "gallery", []) if obj is not None else [],
                add_cb=store.import_photo)
            # ЭМОТИКОНЫ (PNG-силуэты); у персонажей - с подписями эмоций
            tags = getattr(obj, "emote_tags", {}) if block in CHAR_BLOCKS else None
            self._emotes = _PhotoListSection(
                self, frame, t("emotes_label"),
                t("emotes_hint") + (" " + t("emotes_tags_hint") if tags is not None else ""),
                t("emotes_add"), getattr(obj, "emotes", []) if obj is not None else [],
                add_cb=store.import_emote, png_only=True, tags=tags)

        self._widgets = {}                    # attr -> (widget, wtype)
        for attr, _label, wtype in self.spec["fields"]:
            head = ctk.CTkFrame(frame, fg_color="transparent")
            head.pack(fill="x", pady=(PAD, PAD_TIGHT))
            ctk.CTkLabel(head, text=self._field_labels.get(attr, attr),
                         anchor="w").pack(side="left")
            # «Сгенерировать» - у всех полей, кроме имени/названия пресета
            # (имя пользователь всегда задаёт вручную).
            if gen_context is not None and attr != "name":
                b = ctk.CTkButton(head, text=t("generate"), width=118, height=24,
                                  command=lambda a=attr: self._generate_field(a))
                b.pack(side="right")
                self._gen_btns[attr] = b
            current = getattr(obj, attr, "") if obj is not None else ""
            if wtype == "textbox":
                widget = ctk.CTkTextbox(frame, height=TEXTBOX_HEIGHT, wrap="word")
                if current:
                    widget.insert("1.0", current)
            else:
                widget = ctk.CTkEntry(frame)
                if current:
                    widget.insert(0, current)
            widget.pack(fill="x")
            self._widgets[attr] = (widget, wtype)

        self._model_menu = None
        if self.spec.get("model_select"):
            self._build_model_select(frame, obj)

        if self.spec.get("dynamic_memory"):
            self._build_dynamic_memory(frame, obj)

        self._stg_on = None
        if self.spec.get("stages"):
            self._build_stages(frame, obj)

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=PAD_SEC, pady=(0, PAD_SEC))
        ctk.CTkButton(bar, text=t("save"), command=self._save).pack(side="right")
        ctk.CTkButton(bar, text=t("cancel"), fg_color="gray30", hover_color="gray40",
                      command=self._close).pack(side="right", padx=(0, PAD_TIGHT))

        self._init_modal(master)

    def _value(self, attr):
        widget, wtype = self._widgets[attr]
        if wtype == "textbox":
            return widget.get("1.0", "end").strip()
        return widget.get().strip()

    def _save(self):
        values = {attr: self._value(attr) for attr, _, _ in self.spec["fields"]}
        if self.spec.get("dynamic_memory"):
            values["dyn_enabled"] = self._dyn_state != "off"
            values["dyn_readonly"] = self._dyn_state == "read"
            values["dyn_memory"] = self._dyn_text_to_save()
            values["dyn_prompt"] = self._dyn_prompt
        if self._model_menu is not None:
            values["model"] = self._model_choices.get(self._model_menu.get(), "")
            params = self._params_to_save()
            if params is None:
                return
            values["params"] = params
        if self._stg_on is not None:
            values.update(self._stages_to_save())
        if self.spec.get("photo") and self._store is not None:
            values["photo"] = self._photo_name
            values["gallery"] = list(self._gallery.names)
            values["emotes"] = list(self._emotes.names)
            if self._emotes.tags is not None:
                values["emote_tags"] = {n: e for n, e in self._emotes.tags.items()
                                        if n in self._emotes.names}
        if not values.get("name"):
            messagebox.showwarning(t("preset_name_title"), t("preset_name_msg"),
                                   parent=self)
            return
        obj = self.spec["model"](**values)
        if self._base is not None:
            obj.id = self._base.id            # правка на месте, не дубль
        self.result = obj
        self._close()

    # --- «детальный сценарий» (этапы) ---------------------------------------------
    _ON_MAX_KEYS = ("advance", "pause", "stay")

    def _build_stages(self, frame, obj):
        """Галочка «Детальный сценарий», выбор «этапы дополняют / заменяют» и
        список этапов. Строки этапов перестраиваются целиком при любом
        изменении структуры (значения сначала собираются из полей)."""
        self._stg_data = [dict(s) for s in (getattr(obj, "stages", None) or [])]
        self._stg_mode = scenario_stages.clean_mode(getattr(obj, "stage_mode", "append"))
        self._stg_rows = []
        self._stg_on = tk.BooleanVar(value=bool(getattr(obj, "staged", False)))
        ctk.CTkSwitch(frame, text=t("stg_switch"), variable=self._stg_on,
                      command=self._stg_toggle).pack(anchor="w", pady=(PAD_SEC, PAD_TIGHT))
        self._stg_box = ctk.CTkFrame(frame, fg_color="transparent")
        self._stg_anchor = ctk.CTkFrame(frame, fg_color="transparent", height=1)
        self._stg_anchor.pack(fill="x")
        # у «Диалога» / «Группы» этап считается в ответах, у «Истории» - в абзацах:
        # показываем поля одного вида, сразу того, из которого открыли окно
        m = self.master
        while m is not None and not hasattr(m, "mode_value"):
            m = m.master
        self._stg_view = "story" if getattr(m, "mode_value", "") == "story" else "dialogue"
        vrow = ctk.CTkFrame(self._stg_box, fg_color="transparent")
        vrow.pack(fill="x", pady=(0, PAD_TIGHT))
        ctk.CTkLabel(vrow, text=t("stg_view_label")).pack(side="left", padx=(0, PAD_TIGHT))
        self._stg_view_labels = {k: t(f"stg_view_{k}") for k in ("dialogue", "story")}
        self._stg_view_seg = ctk.CTkSegmentedButton(
            vrow, values=list(self._stg_view_labels.values()), command=self._stg_view_changed)
        self._stg_view_seg.set(self._stg_view_labels[self._stg_view])
        self._stg_view_seg.pack(side="left")
        self._stg_top = top = ctk.CTkFrame(self._stg_box, fg_color="transparent")
        top.pack(fill="x")
        ctk.CTkLabel(top, text=t("stg_mode_label")).pack(side="left", padx=(0, PAD_TIGHT))
        self._stg_mode_labels = {"append": t("stg_mode_append"), "replace": t("stg_mode_replace")}
        self._stg_seg = ctk.CTkSegmentedButton(
            top, values=list(self._stg_mode_labels.values()), command=self._stg_mode_changed)
        self._stg_seg.set(self._stg_mode_labels[self._stg_mode])
        self._stg_seg.pack(side="left")
        self._stg_hint = ctk.CTkLabel(self._stg_box, text="", anchor="w", justify="left",
                                      wraplength=480, text_color="gray")
        self._stg_hint.pack(fill="x", pady=(PAD_TIGHT, 0))
        self._stg_list = ctk.CTkFrame(self._stg_box, fg_color="transparent")
        self._stg_list.pack(fill="x")
        ctk.CTkButton(self._stg_box, text=t("stg_add"), width=150,
                      command=self._stg_add).pack(anchor="w", pady=(PAD_TIGHT, 0))
        self._stg_render()
        self._stg_toggle()

    def _stg_toggle(self):
        if self._stg_on.get():
            self._stg_box.pack(fill="x", after=self._stg_anchor)
        else:
            self._stg_box.pack_forget()

    def _stg_view_changed(self, label):
        self._stg_harvest()
        self._stg_view = next(k for k, v in self._stg_view_labels.items() if v == label)
        self._stg_render()

    def _stg_mode_changed(self, label):
        self._stg_harvest()
        self._stg_mode = next(k for k, v in self._stg_mode_labels.items() if v == label)
        self._stg_render()

    def _stg_add(self):
        self._stg_harvest()
        self._stg_data.append(scenario_stages.clean_stage({}))
        self._stg_render()

    def _stg_move(self, i, d):
        self._stg_harvest()
        j = i + d
        if 0 <= j < len(self._stg_data):
            self._stg_data[i], self._stg_data[j] = self._stg_data[j], self._stg_data[i]
            self._stg_render()

    def _stg_del(self, i):
        self._stg_harvest()
        del self._stg_data[i]
        self._stg_render()

    def _stg_check_changed(self):
        self._stg_harvest()
        self._stg_render()

    def _stg_harvest(self):
        """Значения из полей -> self._stg_data."""
        for i, w in enumerate(self._stg_rows):
            d = self._stg_data[i]
            d["title"] = w["title"].get().strip()
            d["desc"] = w["desc"].get("1.0", "end").strip()
            for k in ("min", "paras", "regen"):
                if k in w:
                    d[k] = w[k].get().strip()
            if "cond" in w:
                d["cond"] = w["cond"].get("1.0", "end").strip()
                d["check"] = bool(w["check"].get())
            if "max" in w:
                d["max"] = w["max"].get().strip()
            if "on_max" in w and w["on_max"].get() != w["on_max_was"]:
                lbl = w["on_max"].get()
                d["on_max"] = next((k for k in self._ON_MAX_KEYS
                                    if t(f"stg_onmax_{k}") == lbl), "advance")

    def _stg_render(self):
        for child in self._stg_list.winfo_children():
            child.destroy()
        self._stg_rows = []
        replace = self._stg_mode == "replace"
        story = self._stg_view == "story"
        if story:                               # «дополняют / заменяют» - только про диалог
            self._stg_top.pack_forget()
        else:
            self._stg_top.pack(fill="x", before=self._stg_hint)
        self._stg_hint.configure(text=t("stg_hint_story" if story else
                                        "stg_hint_replace" if replace else "stg_hint_append"))
        n = len(self._stg_data)
        for i, raw in enumerate(self._stg_data):
            d = scenario_stages.clean_stage(raw)
            d["min"] = raw.get("min", d["min"])
            d["max"] = raw.get("max", d["max"])
            for k in ("paras", "regen"):
                d[k] = raw.get(k, d[k])
            box = ctk.CTkFrame(self._stg_list, border_width=1, border_color="gray40")
            box.pack(fill="x", pady=(PAD_TIGHT, 0))
            head = ctk.CTkFrame(box, fg_color="transparent")
            head.pack(fill="x", padx=PAD_TIGHT, pady=(PAD_TIGHT, 0))
            ctk.CTkLabel(head, text=t("stg_n", i=i + 1),
                         font=ctk.CTkFont(weight="bold")).pack(side="left")
            for txt, cmd, ok in (("✕", lambda k=i: self._stg_del(k), True),
                                 ("▼", lambda k=i: self._stg_move(k, 1), i < n - 1),
                                 ("▲", lambda k=i: self._stg_move(k, -1), i > 0)):
                ctk.CTkButton(head, text=txt, width=26, height=22, fg_color="gray30",
                              hover_color="gray40", command=cmd,
                              state="normal" if ok else "disabled").pack(side="right", padx=(2, 0))
            w = {}
            body = ctk.CTkFrame(box, fg_color="transparent")
            body.pack(fill="x", padx=PAD_TIGHT, pady=PAD_TIGHT)
            ctk.CTkLabel(body, text=t("stg_title"), anchor="w").pack(fill="x")
            w["title"] = ctk.CTkEntry(body)
            w["title"].insert(0, d["title"])
            w["title"].pack(fill="x")
            ctk.CTkLabel(body, text=t("stg_desc"), anchor="w").pack(fill="x", pady=(PAD_TIGHT, 0))
            w["desc"] = ctk.CTkTextbox(body, height=70, wrap="word")
            w["desc"].insert("1.0", d["desc"])
            w["desc"].pack(fill="x")
            if replace or story:
                ctk.CTkLabel(body, text=t("stg_cond_story" if story else "stg_cond"), anchor="w").pack(fill="x", pady=(PAD_TIGHT, 0))
                w["cond"] = ctk.CTkTextbox(body, height=50, wrap="word")
                w["cond"].insert("1.0", d["cond"])
                w["cond"].pack(fill="x")
                w["check"] = tk.BooleanVar(value=d["check"])
                ctk.CTkCheckBox(body, text=t("stg_check_story" if story else "stg_check"), variable=w["check"],
                                command=self._stg_check_changed).pack(anchor="w", pady=(PAD_TIGHT, 0))
            nums = ctk.CTkFrame(body, fg_color="transparent")
            nums.pack(fill="x", pady=(PAD_TIGHT, 0))
            if story:
                self._stg_story_fields(body, nums, w, d)
                self._stg_rows.append(w)
                continue
            checked = replace and d["check"]
            min_lbl = ("stg_min" if checked else "stg_min_nocheck") if replace else "stg_after"
            ctk.CTkLabel(nums, text=t(min_lbl)).pack(side="left")
            w["min"] = ctk.CTkEntry(nums, width=50)
            w["min"].insert(0, str(d["min"]))
            w["min"].pack(side="left", padx=(PAD_TIGHT, PAD))
            if checked:
                ctk.CTkLabel(nums, text=t("stg_max")).pack(side="left")
                w["max"] = ctk.CTkEntry(nums, width=50)
                w["max"].insert(0, str(d["max"]))
                w["max"].pack(side="left", padx=(PAD_TIGHT, 0))
                row = ctk.CTkFrame(body, fg_color="transparent")
                row.pack(fill="x", pady=(PAD_TIGHT, 0))
                ctk.CTkLabel(row, text=t("stg_onmax")).pack(side="left", padx=(0, PAD_TIGHT))
                w["on_max"] = ctk.CTkOptionMenu(
                    row, width=170, values=[t(f"stg_onmax_{k}") for k in self._ON_MAX_KEYS])
                w["on_max_was"] = t(f"stg_onmax_{d['on_max']}")
                w["on_max"].set(w["on_max_was"])
                w["on_max"].pack(side="left")
            self._stg_rows.append(w)
        if not n:
            ctk.CTkLabel(self._stg_list, text=t("stg_empty"), text_color="gray",
                         anchor="w").pack(fill="x", pady=(PAD_TIGHT, 0))

    def _stg_story_fields(self, body, nums, w, d):
        """Поля этапа для «Истории»: минимум абзацев и сколько раз дописывать."""
        for key, empty in (("paras", (0, "0", "")), ("regen", (None, ""))):
            ctk.CTkLabel(nums, text=t(f"stg_{key}")).pack(side="left")
            w[key] = ctk.CTkEntry(nums, width=54, placeholder_text=t("stg_auto"))
            if d[key] not in empty:
                w[key].insert(0, str(d[key]))
            w[key].pack(side="left", padx=(PAD_TIGHT, PAD))
        ctk.CTkLabel(body, text=t("stg_onmax_story"), anchor="w").pack(fill="x", pady=(PAD_TIGHT, 0))
        # «остаться» без предела в рассказе не бывает: после дописываний это та же пауза
        w["on_max"] = ctk.CTkOptionMenu(body, width=170, values=[t("stg_onmax_advance"), t("stg_onmax_pause")])
        w["on_max_was"] = t("stg_onmax_advance" if d["on_max"] == "advance" else "stg_onmax_pause")
        w["on_max"].set(w["on_max_was"])
        w["on_max"].pack(anchor="w")

    def _stages_to_save(self):
        self._stg_harvest()
        return {"staged": bool(self._stg_on.get()), "stage_mode": self._stg_mode,
                "stages": scenario_stages.clean_stages(self._stg_data)}

    # --- модель персонажа -------------------------------------------------------
    def _build_model_select(self, frame, obj):
        """Выбор модели, закреплённой за персонажем: «по умолчанию» (= из
        главного меню) или одна из установленных в Ollama. Закреплённая, но
        уже удалённая модель остаётся в списке с пометкой - чтобы сохранение
        карточки молча её не сбросило."""
        cur = (getattr(obj, "model", "") or "") if obj is not None else ""
        try:
            installed = list_models()
        except OllamaError:
            installed = []
        default = t("char_model_default")
        self._model_choices = {default: ""}
        for m in installed:
            self._model_choices[m] = m
        if cur and cur not in installed:
            self._model_choices[t("char_model_missing", name=cur)] = cur
        ctk.CTkLabel(frame, text=t("char_model_label"), anchor="w").pack(
            fill="x", pady=(PAD_SEC, PAD_TIGHT))
        self._model_menu = ctk.CTkOptionMenu(
            frame, values=list(self._model_choices), width=470, dynamic_resizing=False,
            command=lambda _v: self._refresh_param_hints())
        sel = next((lbl for lbl, m in self._model_choices.items() if m == cur), default)
        self._model_menu.set(sel)
        self._model_menu.pack(anchor="w")
        ctk.CTkLabel(frame, text=t("char_model_hint"), anchor="w",
                     justify="left", wraplength=470, text_color="gray",
                     font=ctk.CTkFont(size=11)).pack(fill="x", pady=(PAD_TIGHT, 0))
        self._build_param_fields(frame, obj)

    def _build_param_fields(self, frame, obj):
        """Свои параметры генерации персонажа: пустое поле - значение модели
        (рекомендованное) или Settings; в подсказке поля - что будет взято."""
        cur = clean_params_of(obj)
        ctk.CTkLabel(frame, text=t("char_params_label"), anchor="w").pack(
            fill="x", pady=(PAD_SEC, PAD_TIGHT))
        grid = ctk.CTkFrame(frame, fg_color="transparent")
        grid.pack(fill="x")
        self._param_entries = {}
        for i, key in enumerate(model_params.SAMPLING_KEYS):
            r, c = divmod(i, 2)
            ctk.CTkLabel(grid, text=key, anchor="w", width=120).grid(
                row=r, column=c * 2, sticky="w", padx=(0 if c == 0 else 16, 6), pady=2)
            e = ctk.CTkEntry(grid, width=100)
            if key in cur:
                e.insert(0, f"{cur[key]:g}")
            e.grid(row=r, column=c * 2 + 1, sticky="w", pady=2)
            self._param_entries[key] = e
        ctk.CTkButton(frame, text=t("char_params_clear"), width=MEDIA_BTN_W + 20,
                      fg_color="gray30", hover_color="gray40",
                      command=self._clear_params).pack(anchor="w", pady=(PAD_TIGHT, 0))
        ctk.CTkLabel(frame, text=t("char_params_hint"), anchor="w",
                     justify="left", wraplength=470, text_color="gray",
                     font=ctk.CTkFont(size=11)).pack(fill="x", pady=(PAD_TIGHT, 0))
        self._refresh_param_hints()

    def _refresh_param_hints(self):
        """Подсказки в пустых полях: значение из записи выбранной модели
        (model_params.json) или «Settings»."""
        if not getattr(self, "_param_entries", None):
            return
        model = self._model_choices.get(self._model_menu.get(), "")
        if not model:
            model = getattr(self.master, "model_var", None)
            model = model.get() if model is not None else ""
        rec = model_params.lookup(model) if model else None
        p = (rec or {}).get("params") or {}
        for key, e in self._param_entries.items():
            hint = f"{p[key]:g}" if key in p else ("-" if rec else "Settings")
            if e.get():
                continue
            e.configure(placeholder_text=hint)

    def _clear_params(self):
        for e in self._param_entries.values():
            e.delete(0, "end")
        self.focus_set()
        self._refresh_param_hints()

    def _params_to_save(self):
        """dict своих параметров или None (ошибка ввода - уже показана)."""
        out = {}
        for key, e in self._param_entries.items():
            txt = e.get().strip().replace(",", ".")
            if not txt:
                continue
            try:
                v = float(txt)
                if key in model_params.INT_KEYS:
                    v = int(v)
            except ValueError:
                messagebox.showwarning(t("char_params_label"),
                                       t("char_params_bad", key=key, value=txt), parent=self)
                return None
            out[key] = v
        return out

    # --- динамическая память (только персонаж-собеседник) -------------------
    def _build_dynamic_memory(self, frame, obj):
        self._dyn_initial = (getattr(obj, "dyn_memory", "") or "") if obj is not None else ""
        # три состояния: Выкл / Чтение (в промпт идёт, не обновляется) / Обновление
        self._dyn_state = dynamic_memory.dyn_state(obj) if obj is not None else "off"
        ctk.CTkLabel(frame, text=t("dyn_enable"), anchor="w").pack(
            fill="x", pady=(PAD_SEC, PAD_TIGHT))
        self._dyn_seg = ctk.CTkSegmentedButton(
            frame, values=[t(f"dyn_state_{st}") for st in dynamic_memory.STATES],
            command=self._on_dyn_seg)
        self._dyn_seg.set(t(f"dyn_state_{self._dyn_state}"))
        self._dyn_seg.pack(anchor="w", pady=(0, PAD_TIGHT))
        ctk.CTkLabel(frame, text=t("dyn_hint"), anchor="w",
                     justify="left", wraplength=470, text_color="gray",
                     font=ctk.CTkFont(size=11)).pack(fill="x")
        self._dyn_box = ctk.CTkTextbox(frame, height=TEXTBOX_HEIGHT, wrap="word")
        if self._dyn_initial:
            self._dyn_box.insert("1.0", self._dyn_initial)
        self._dyn_box.pack(fill="x", pady=(PAD_TIGHT, 0))
        # СВОИ правила обновления памяти этого персонажа ("" = стандартные)
        self._dyn_prompt = (getattr(obj, "dyn_prompt", "") or "") if obj is not None else ""
        row = ctk.CTkFrame(frame, fg_color="transparent")
        row.pack(fill="x", pady=(PAD_TIGHT, PAD))
        ctk.CTkButton(row, text=t("dyn_clear"), width=MEDIA_BTN_W + 20, fg_color="#8a3a3a",
                      hover_color="#a34a4a",
                      command=lambda: self._dyn_box.delete("1.0", "end")).pack(side="left")
        ctk.CTkButton(row, text=t("dyn_prompt_btn"), width=MEDIA_BTN_W + 20, fg_color="gray30",
                      hover_color="gray40", command=self._edit_dyn_prompt).pack(
            side="left", padx=(PAD_TIGHT, 0))

    def _edit_dyn_prompt(self):
        """Правка правил динамической памяти ЭТОГО персонажа (как «Промпт
        памяти» в панели памяти). Дефолт - под язык интерфейса; совпало со
        встроенным (любого языка) или пусто -> хранится "" (= стандартные,
        переключаются вместе с языком)."""
        default = dynamic_memory.default_rules(i18n.get_lang())
        dlg = TextEditDialog(self, t("dyn_prompt_dlg_title"),
                             self._dyn_prompt.strip() or default, default_text=default,
                             help_text=t("dyn_prompt_dlg_help"))
        self.wait_window(dlg)
        self._grab()                   # окно правки сняло grab - вернуть его форме
        if dlg.result is None:
            return
        new = dlg.result.strip()
        self._dyn_prompt = "" if (not new or new in dynamic_memory.builtin_rules()) else new

    def _on_dyn_seg(self, label):
        self._dyn_state = next((st for st in dynamic_memory.STATES
                                if t(f"dyn_state_{st}") == label), "off")

    def _dyn_text_to_save(self) -> str:
        """Текст динамической памяти для сохранения. Приложение обновляет её
        в фоне, пока форма открыта: если текст в поле не трогали (равен тому,
        что был при открытии), берём САМОЕ СВЕЖЕЕ из хранилища, иначе
        сохранение формы затёрло бы фоновое обновление."""
        text = self._dyn_box.get("1.0", "end").strip()
        if (text == self._dyn_initial.strip() and self._base is not None
                and self._store is not None):
            try:
                fresh = next((p for p in getattr(self._store, self.spec["load"])()
                              if p.id == self._base.id), None)
            except Exception:
                fresh = None
            if fresh is not None:
                return getattr(fresh, "dyn_memory", "") or ""
        # правка руками: приводим к каноническому виду (разделы + лимит), чтобы
        # структура не терялась; пусто остаётся пустым
        return dynamic_memory.normalize_text(text, i18n.get_lang()) if text else ""

    # --- фото (необязательное) ---------------------------------------------
    def _build_photo_row(self, frame):
        """АВАТАР - по той же схеме, что галерея и эмотиконы: заголовок слева,
        кнопка выбора справа (одной ширины), ниже превью с «×» под ним."""
        box = ctk.CTkFrame(frame, fg_color="transparent")
        box.pack(fill="x", pady=(PAD, PAD))
        head = ctk.CTkFrame(box, fg_color="transparent")
        head.pack(fill="x")
        ctk.CTkLabel(head, text=t("photo_label"), anchor="w", justify="left",
                     wraplength=330).pack(side="left", anchor="w")
        self._photo_pick_btn = ctk.CTkButton(head, text=t("photo_pick"),
                                             width=MEDIA_BTN_W, command=self._pick_photo)
        self._photo_pick_btn.pack(side="right", anchor="n")
        cell = ctk.CTkFrame(box, fg_color="transparent")
        cell.pack(anchor="w", padx=PAD_TIGHT, pady=(PAD_TIGHT, 0))
        # круглое превью ровно того вида, как фото будет выглядеть в чате
        self._photo_lbl = ctk.CTkLabel(cell, text=t("photo_none"), width=PHOTO_PREVIEW,
                                       height=PHOTO_PREVIEW, text_color="gray",
                                       fg_color=("gray85", "gray20"),
                                       corner_radius=PHOTO_PLACEHOLDER_RADIUS)
        self._photo_lbl.pack()
        self._photo_rm_btn = ctk.CTkButton(cell, text="×", width=PHOTO_PREVIEW, height=20,
                                           fg_color="gray30", hover_color="#a33333",
                                           command=self._remove_photo)
        self._photo_rm_btn.pack(pady=(2, 0))
        self._refresh_photo()

    def _refresh_photo(self):
        """Показать текущее фото в превью (или заглушку «нет фото»).
        Старое CTkImage держим, пока метка не переключена: если его
        PhotoImage соберёт GC раньше, tk.Label ссылается на несуществующую
        картинку и любой следующий configure падает TclError."""
        path = self._store.photo_path(self._photo_name) if self._photo_name else None
        pil = photos.make_avatar(path, PHOTO_PREVIEW * 2) if path else None
        old = self._photo_ctk
        if pil is None:
            self._photo_lbl.configure(image="", text=t("photo_none"),
                                      fg_color=("gray85", "gray20"),
                                      corner_radius=PHOTO_PLACEHOLDER_RADIUS)
            self._photo_ctk = None
            self._photo_pick_btn.configure(text=t("photo_pick"))
            self._photo_rm_btn.configure(state="disabled")
        else:
            new = ctk.CTkImage(light_image=pil, dark_image=pil,
                               size=(PHOTO_PREVIEW, PHOTO_PREVIEW))
            self._photo_lbl.configure(image=new, text="", fg_color="transparent")
            self._photo_ctk = new
            self._photo_pick_btn.configure(text=t("photo_change"))
            self._photo_rm_btn.configure(state="normal")
        del old

    def _pick_photo(self):
        if not photos.AVAILABLE:
            messagebox.showinfo(t("photo_err_title"), t("photo_need_pillow"), parent=self)
            return
        exts = " ".join(f"*.{e}" for e in photos.EXTENSIONS)
        path = filedialog.askopenfilename(
            parent=self, title=t("photo_dlg_title"),
            filetypes=[(t("ft_images"), exts), ("*", "*.*")])
        if not path:
            return
        try:
            name = self._store.import_photo(path)
        except photos.PhotoError as e:
            messagebox.showwarning(t("photo_err_title"),
                                   t("photo_err_msg", err=e), parent=self)
            return
        self._photo_name = name               # на диске лежит уже сейчас; если
        self._refresh_photo()                 # не сохранят - уберёт cleanup_photos

    def _remove_photo(self):
        self._photo_name = ""
        self._refresh_photo()

    # --- генерация значения поля моделью ----------------------------------
    def _generate_field(self, attr):
        """Кнопка «Сгенерировать» напротив поля: скрытый запрос к модели
        «придумай это поле», с учётом уже заполненных полей объекта."""
        if self._gen_active is not None:
            return
        ctx = self._gen_context() if callable(self._gen_context) else self._gen_context
        if not ctx or not ctx.get("model"):
            messagebox.showwarning(
                t("gen_title"), t("gen_pick_model"), parent=self)
            return
        values = {a: self._value(a) for a, _, _ in self.spec["fields"]}
        short = self._widgets[attr][1] == "entry"     # однострочное поле
        messages = build_field_generation_messages(
            self.block, attr, self._field_labels.get(attr, attr),
            values, self._field_labels, short=short, lang=i18n.get_lang())
        if short:
            # бэкстоп на случай, если модель всё равно уйдёт в прозу
            opts = dict(ctx.get("options") or {})
            opts["num_predict"] = 64
            ctx = {**ctx, "options": opts}

        self._gen_active = attr
        for b in self._gen_btns.values():
            b.configure(state="disabled")
        self._gen_btns[attr].configure(text="…")
        threading.Thread(target=self._gen_worker,
                         args=(ctx, messages, attr), daemon=True).start()
        self.after(100, self._poll_gen)

    def _gen_worker(self, ctx, messages, attr):
        model = ctx["model"]
        log, fmt = ctx.get("log"), ctx.get("fmt_log")
        if log is not None and fmt is not None:
            log.put(fmt(t("log_field_request", attr=attr, model=model),
                        json.dumps(messages, ensure_ascii=False, indent=2)))
        parts = []
        try:
            for ch in chat_stream(model, messages,
                                  options=ctx.get("options") or None,
                                  think=ctx.get("think"),
                                  keep_alive=ctx.get("keep_alive"),
                                  on_thinking=lambda _t: None):
                parts.append(ch)
        except OllamaError as e:
            if log is not None and fmt is not None:
                log.put(fmt(t("log_field_error", attr=attr, model=model), str(e)))
            self._gen_q.put((attr, None, str(e)))
            return
        text = "".join(parts).strip()
        if log is not None and fmt is not None:
            log.put(fmt(t("log_field_response", attr=attr, model=model),
                        text or t("log_empty")))
        self._gen_q.put((attr, text, None))

    def _poll_gen(self):
        if not self.winfo_exists():
            return
        try:
            attr, text, err = self._gen_q.get_nowait()
        except queue.Empty:
            if self._gen_active is not None:
                self.after(100, self._poll_gen)
            return
        self._gen_active = None
        try:
            for b in self._gen_btns.values():
                b.configure(state="normal")
            if attr in self._gen_btns:
                self._gen_btns[attr].configure(text=t("generate"))
        except tk.TclError:
            return                            # окно уже закрыли
        if err:
            messagebox.showwarning(
                t("gen_title"), t("gen_field_err", err=err), parent=self)
            return
        if not text:
            messagebox.showinfo(
                t("gen_title"), t("gen_empty"), parent=self)
            return
        self._set_field(attr, text)

    def _set_field(self, attr, text):
        widget, wtype = self._widgets[attr]
        if wtype == "textbox":
            widget.delete("1.0", "end")
            widget.insert("1.0", text)
        else:
            # entry - одной строкой: берём первую непустую строку ответа
            # (если модель всё же прислала несколько), схлопываем пробелы,
            # снимаем обрамляющие кавычки и точку в конце.
            line = next((s.strip() for s in text.splitlines() if s.strip()), "")
            line = " ".join(line.split()).strip('"«»').rstrip(" .")
            widget.delete(0, "end")
            widget.insert(0, line)


class PresetManager(_ModalToplevel):
    """Список пресетов одного типа. on_change() зовётся после каждой правки."""

    def __init__(self, master, store, block, on_change=None, gen_context=None):
        super().__init__(master)
        self.store = store
        self.block = block
        self.spec = BLOCK_SPECS[block]
        self.on_change = on_change
        self.gen_context = gen_context        # прокидывается в PresetEditDialog

        self.title(t("presets_win_title", title=i18n.block_title(block)))
        self.geometry("440x480")

        ctk.CTkLabel(self, text=i18n.block_title(block),
                     font=ctk.CTkFont(size=15, weight="bold")).pack(
            anchor="w", padx=PAD_SEC, pady=(PAD_SEC, PAD_TIGHT))
        ctk.CTkLabel(self, text=t("dbl_click_edit"),
                     font=ctk.CTkFont(size=11), text_color="gray").pack(
            anchor="w", padx=PAD_SEC)

        self.listbox = tk.Listbox(
            self, activestyle="none", exportselection=False, borderwidth=0,
            bg="#2b2b2b", fg="#dcdcdc", highlightthickness=0, relief="flat",
            selectbackground="#1f6aa5", selectforeground="#ffffff",
            font=("Segoe UI", 11))
        self.listbox.pack(fill="both", expand=True, padx=PAD_SEC, pady=PAD)
        self.listbox.bind("<Double-Button-1>", lambda e: self._edit())

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=PAD_SEC, pady=(0, PAD_SEC))
        ctk.CTkButton(bar, text=t("create"), width=84, command=self._create).pack(side="left")
        ctk.CTkButton(bar, text=t("edit"), width=118,
                      command=self._edit).pack(side="left", padx=PAD_TIGHT)
        ctk.CTkButton(bar, text=t("delete"), width=84, fg_color="#a33333",
                      hover_color="#c44444", command=self._delete).pack(side="left")
        ctk.CTkButton(bar, text=t("close"), width=84, fg_color="gray30",
                      hover_color="gray40", command=self._close).pack(side="right")

        self._items = []
        self._reload()
        self._init_modal(master)

    # --- данные ---
    def _load(self):
        return getattr(self.store, self.spec["load"])()

    def _reload(self, select_id=None):
        self._items = self._load()
        self.listbox.delete(0, "end")
        for obj in self._items:
            self.listbox.insert("end", obj.name or t("unnamed"))
        if select_id is not None:
            for i, obj in enumerate(self._items):
                if obj.id == select_id:
                    self.listbox.selection_set(i)
                    self.listbox.see(i)
                    break

    def _selected(self):
        sel = self.listbox.curselection()
        return self._items[sel[0]] if sel else None

    def _notify(self):
        if self.on_change:
            self.on_change()

    # --- действия ---
    def _create(self):
        self._run_editor(None)

    def _edit(self):
        obj = self._selected()
        if obj is None:
            messagebox.showinfo(t("pick_preset_title"), t("pick_preset_msg"),
                                parent=self)
            return
        self._run_editor(obj)

    def _run_editor(self, obj):
        dlg = PresetEditDialog(self, self.block, obj=obj,
                               gen_context=self.gen_context, store=self.store)
        self.wait_window(dlg)
        self.after(50, self._grab)            # вернуть grab менеджеру
        if dlg.result is not None:
            getattr(self.store, self.spec["upsert"])(dlg.result)
            self._reload(select_id=dlg.result.id)
            self._notify()

    def _delete(self):
        obj = self._selected()
        if obj is None:
            messagebox.showinfo(t("pick_preset_title"), t("pick_preset_msg"),
                                parent=self)
            return
        if not messagebox.askyesno(
                t("delete_preset_title"),
                t("delete_preset_msg", name=obj.name or t("unnamed")), parent=self):
            return
        getattr(self.store, self.spec["delete"])(obj.id)
        self._reload()
        self._notify()
