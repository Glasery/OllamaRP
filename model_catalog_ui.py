"""
Окно «Скачать модели»: проверенные модели с описанием, размером и скоростью,
кнопка скачивает модель прямо в Ollama.

- ModelDownloads - само скачивание (живёт у приложения, а не у окна: окно можно
  закрыть, скачивание продолжится). Сеть - в фоновом потоке; он только меняет
  поля, виджеты трогает главный поток через after().
- ModelCatalogWindow - немодальное окно со списком.
"""
import threading
import webbrowser
from tkinter import messagebox

import customtkinter as ctk

import i18n
import model_catalog as mc
from i18n import t
from ollama_client import OllamaError, list_models, pull_model

PAD_TIGHT, PAD, PAD_SEC = 4, 8, 16          # та же шкала, что в gui.py
POLL_MS = 250
WRAP = 600
LIBRARY_URL = "https://ollama.com/library"


class ModelDownloads:
    """Одно скачивание за раз. `on_change()` - перерисовать окно, `on_done()` -
    модель скачалась (обновить список моделей). Оба зовёт главный поток."""

    def __init__(self, root, on_change, on_done):
        self.root, self.on_change, self.on_done = root, on_change, on_done
        self.tag = None             # что качается сейчас
        self.status = ""
        self.done = self.total = 0
        self.result = {}            # тег -> ("ok" | "stopped" | "error", текст)
        self._cancel = threading.Event()
        self._finished = None       # (итог, текст) - ставит поток, забирает _poll

    @property
    def active(self) -> bool:
        return self.tag is not None

    def start(self, tag) -> bool:
        if self.active:
            return False
        self.tag, self.status, self.done, self.total = tag, "", 0, 0
        self.result.pop(tag, None)
        self._finished = None
        self._cancel = threading.Event()
        threading.Thread(target=self._work, args=(tag, self._cancel), daemon=True).start()
        self.on_change()
        self.root.after(POLL_MS, self._poll)
        return True

    def stop(self):
        self._cancel.set()

    @property
    def stopping(self) -> bool:
        return self.active and self._cancel.is_set()

    def _progress(self, status, done, total):
        self.status, self.done, self.total = status, done, total

    def _work(self, tag, cancel):
        try:
            ok = pull_model(tag, self._progress, cancel.is_set)
            self._finished = ("ok" if ok else "stopped", "")
        except OllamaError as e:
            self._finished = ("error", str(e))
        except Exception as e:                  # поток не должен умереть молча
            self._finished = ("error", f"{type(e).__name__}: {e}")

    def _poll(self):
        if self._finished is None:
            self.on_change()
            self.root.after(POLL_MS, self._poll)
            return
        tag, self.tag = self.tag, None
        self.result[tag] = self._finished
        if self._finished[0] == "ok":
            self.on_done()
        self.on_change()


def fmt_gb(value) -> str:
    """16.8 -> «16,8» (RU) / «16.8» (EN)."""
    s = f"{value:.1f}"
    return s.replace(".", ",") if i18n.get_lang() == "ru" else s


def timing_text(m) -> str:
    """«Ответ ≈14 с · 24 токена/с · …» - только то, что измерено."""
    if not m["reply_s"]:
        return t("mc_untested", gb=round(m["ram_gb"]))
    parts = [t("mc_reply", s=m["reply_s"]), t("mc_tps", n=m["tps"])]
    if m.get("memory_s"):
        parts.append(t("mc_memory", s=m["memory_s"]))
    if m.get("ram_gb"):
        parts.append(t("mc_ram", gb=fmt_gb(m["ram_gb"])))
    return " · ".join(parts)


class ModelCatalogWindow(ctk.CTkToplevel):
    def __init__(self, master, downloads):
        super().__init__(master)
        self.downloads = downloads
        self.installed = []
        self.rows = {}              # тег -> виджеты карточки
        self.title(t("mc_title"))
        self.geometry("860x720")
        self.minsize(720, 420)
        self.transient(master)

        ctk.CTkLabel(self, text=t("mc_intro"), anchor="w", justify="left", wraplength=820,
                     text_color="gray", font=ctk.CTkFont(size=12)).pack(
            fill="x", padx=PAD_SEC, pady=(PAD_SEC, PAD_TIGHT))
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(side="bottom", fill="x", padx=PAD_SEC, pady=(PAD, PAD_SEC))
        ctk.CTkButton(bar, text=t("info_close"), width=100, command=self.destroy).pack(side="right")
        ctk.CTkButton(bar, text=t("mc_library"), width=200, fg_color="gray30",
                      hover_color="gray40",
                      command=lambda: webbrowser.open(LIBRARY_URL)).pack(side="left")
        self.disk_label = ctk.CTkLabel(bar, text="", text_color="gray", font=ctk.CTkFont(size=12))
        self.disk_label.pack(side="left", padx=PAD_SEC)

        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=PAD, pady=(0, PAD_TIGHT))
        for group in mc.GROUPS:
            ctk.CTkLabel(body, text=t(f"mc_group_{group}"), anchor="w",
                         font=ctk.CTkFont(size=15, weight="bold")).pack(
                fill="x", padx=PAD, pady=(PAD, PAD_TIGHT))
            for m in mc.in_group(group):
                self._card(body, m)
        self.reload()
        self.after(90, self._raise)

    def _raise(self):
        if self.winfo_exists():
            self.lift()
            self.focus_force()

    def _card(self, parent, m):
        tag = m["tag"]
        card = ctk.CTkFrame(parent)
        card.pack(fill="x", padx=PAD_TIGHT, pady=(0, PAD))
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text=f"{m['name']}  ·  {t('mc_size', gb=fmt_gb(m['size_gb']))}",
                     anchor="w", font=ctk.CTkFont(size=14, weight="bold")).grid(
            row=0, column=0, sticky="ew", padx=(PAD_SEC, PAD), pady=(PAD, 0))
        ctk.CTkLabel(card, text=m["desc"].get(i18n.get_lang()) or m["desc"]["ru"], anchor="w",
                     justify="left", wraplength=WRAP, font=ctk.CTkFont(size=13)).grid(
            row=1, column=0, sticky="ew", padx=(PAD_SEC, PAD))
        ctk.CTkLabel(card, text=timing_text(m), anchor="w", justify="left", wraplength=WRAP,
                     text_color="gray", font=ctk.CTkFont(size=12)).grid(
            row=2, column=0, sticky="ew", padx=(PAD_SEC, PAD), pady=(0, PAD))
        btn = ctk.CTkButton(card, text=t("mc_download"), width=150,
                            command=lambda: self._on_button(m))
        btn.grid(row=0, column=1, rowspan=2, sticky="e", padx=(0, PAD_SEC), pady=(PAD, 0))
        ctk.CTkButton(card, text=t("mc_page"), width=150, height=22, fg_color="transparent",
                      border_width=1, text_color=("gray20", "gray80"), hover_color=("gray80", "gray30"),
                      command=lambda: webbrowser.open(mc.page_url(tag))).grid(
            row=2, column=1, sticky="e", padx=(0, PAD_SEC), pady=(0, PAD))
        prog = ctk.CTkFrame(card, fg_color="transparent")      # виден при скачивании / ошибке
        prog.grid(row=3, column=0, columnspan=2, sticky="ew", padx=PAD_SEC, pady=(0, PAD))
        pbar = ctk.CTkProgressBar(prog)
        pbar.set(0)
        label = ctk.CTkLabel(prog, text="", anchor="w", justify="left", wraplength=780,
                             font=ctk.CTkFont(size=12))
        label.pack(fill="x")
        prog.grid_remove()
        self.rows[tag] = {"btn": btn, "prog": prog, "bar": pbar, "label": label, "shown": None}

    # ------------------------------------------------------------ состояние
    def reload(self):
        """Перечитать установленные модели и место на диске."""
        try:
            self.installed = list_models()
        except OllamaError as e:
            self.installed = []
            messagebox.showwarning("Ollama", str(e), parent=self)
        free = mc.free_gb()
        self.disk_label.configure(text=t("mc_free", gb=fmt_gb(free)) if free is not None else "")
        self.refresh()

    def _state(self, tag):
        """-> (текст кнопки, активна, цвет, показать полосу, подпись, доля)."""
        d = self.downloads
        if d.tag == tag:
            frac = d.done / d.total if d.total else 0
            if d.stopping:
                text = t("mc_stopping")
            elif d.total and d.done < d.total:
                text = t("mc_progress", pct=int(frac * 100), done=fmt_gb(d.done / 1e9),
                         total=fmt_gb(d.total / 1e9))
            else:
                text = t("mc_checking") if d.total else t("mc_starting")
            return t("mc_stop"), not d.stopping, "stop", True, text, frac
        if mc.is_installed(tag, self.installed):
            return t("mc_installed"), False, "done", False, "", 0
        kind, err = d.result.get(tag, ("", ""))
        note = {"error": t("mc_error", err=err), "stopped": t("mc_stopped")}.get(kind, "")
        return t("mc_download"), not d.active, "get", False, note, 0

    COLORS = {"get": ("#1F6AA5", "#144870"), "stop": ("#8B2E2E", "#6E2424"), "done": ("gray30", "gray30")}

    def refresh(self):
        for tag, w in self.rows.items():
            st = self._state(tag)
            if st == w["shown"]:
                continue
            w["shown"] = st
            text, enabled, color, with_bar, note, frac = st
            w["btn"].configure(text=text, state="normal" if enabled else "disabled",
                               fg_color=self.COLORS[color][0], hover_color=self.COLORS[color][1])
            w["label"].configure(text=note)
            w["bar"].set(frac)
            if with_bar:
                w["bar"].pack(fill="x", pady=(0, PAD_TIGHT), before=w["label"])
            else:
                w["bar"].pack_forget()
            if with_bar or note:
                w["prog"].grid()
            else:
                w["prog"].grid_remove()

    def _on_button(self, m):
        d = self.downloads
        if d.tag == m["tag"]:
            d.stop()
            self.refresh()
            return
        if d.active:
            return
        free = mc.free_gb()
        size = fmt_gb(m["size_gb"])
        if not mc.enough_space(m["size_gb"], free):
            messagebox.showwarning(t("mc_title"), t("mc_no_space", gb=size, free=fmt_gb(free)), parent=self)
            return
        ask = t("mc_confirm", name=m["name"], gb=size)
        if free is not None:
            ask += "\n" + t("mc_free", gb=fmt_gb(free))
        if messagebox.askyesno(t("mc_title"), ask, parent=self):
            d.start(m["tag"])
