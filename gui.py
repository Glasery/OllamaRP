"""
Главное окно приложения. CustomTkinter = обычные нативные виджеты
поверх Tkinter, никакого браузера или веб-вьюшки внутри.

Сетевой вызов к Ollama идёт в отдельном потоке (threading.Thread),
чтобы не подвешивать окно на время генерации ответа. Поток кладёт
кусочки текста в очередь (queue.Queue), а GUI-поток забирает их оттуда
каждые 50мс через self.after() - это стандартный безопасный способ
обновлять Tkinter-виджеты из фонового потока.

На главном экране НЕТ полей конфигурации - только выбор пресета по
блокам плюс кнопка «Настроить», открывающая менеджер пресетов (создать
/ редактировать / удалить). Всё про блоки - в blocks.py, окна
редактирования - в preset_ui.py.

Левая панель зависит от режима (переключатель dialogue/story сверху):
- dialogue: Главный герой (Вы) / Персонаж (один) / Локация / Сценарий /
  Конфиг-промпт;
- story:    Главный герой (Вы) / Персонажи (несколько) / Сценарий /
  Конфиг-промпт + поля «Размер истории» и «Дополнительные детали».
  Локации в истории меняются, поэтому блока «Локация» тут нет.
Переключение - _apply_mode_view(): все секции строятся один раз,
показываются/прячутся через pack/pack_forget.

Левая колонка - CTkTabview из двух вкладок: «Сцена» (описанные выше
селекторы пресетов) и «Settings» (параметры генерации: temperature,
top_p, num_ctx, seed, stop, reasoning и т.д.). Настройки Settings
собираются в models.InferenceConfig и уходят в КАЖДЫЙ запрос - и в
диалоге, и в истории; лежат в settings.json.

Справа от чата - панель Logs: сырой дамп каждого запроса, уходящего в
модель (ровно тот словарь, что идёт в requests.post), полного ответа
модели и, для reasoning-моделей, блока размышлений. Пишется через
отдельную очередь self.log_queue, которую тот же _poll_queue разгребает.
"""
import json
import queue
import random
import re
import subprocess
import sys
import threading
import time
import traceback
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, filedialog

import customtkinter as ctk

import dynamic_memory
import emotions
import quiet
import wardrobe
import group_chat
import copy
import scenario_stages
import story_run
import i18n
import model_catalog_ui
import model_params
import overlay
import photos
from i18n import t
import help_texts
from blocks import BLOCK_SPECS, BLOCK_ORDER, CHAR_BLOCKS
from inference_spec import INFERENCE_FIELDS
from models import InferenceConfig, EMOTES_MODES, CHAT_FONT_DEFAULT, clamp_chat_font
from storage import PresetStore
from prompt_builder import (build_system_prompt, build_group_system_prompt, strip_reasoning,
                            build_segment_summary_messages,
                            build_consolidation_messages,
                            build_compress_messages,
                            digest_boundary, estimate_tokens, next_num_ctx,
                            is_duplicate_speech, find_repeat_loop,
                            STRUCTURED_DIALOGUE_SCHEMA,
                            memory_block, recent_start, MEM_KEEP_RAW_ENTRIES,
                            digest_system, own_digest_prompt)
from preset_ui import PresetManager, TextEditDialog
from story_ui import StoryRunMixin
from sessions import SessionStore, SessionError, normalize_snapshot
from sessions_ui import SessionsDialog
from ollama_client import (list_models, model_capabilities, chat_stream,
                           parse_structured_reply, OllamaError, OllamaStallError,
                           OllamaThinkTimeoutError)

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

NONE_CHOICE = "—"  # пункт "блок не используется"

# Единая шкала отступов (px). В разметке используются ТОЛЬКО эти размеры,
# чтобы промежутки не были «рандомными»:
#   PAD_TIGHT - подпись ↔ её поле, элементы внутри одной группы;
#   PAD       - базовый: поля панелей, между колонками, между блоками, кнопки;
#   PAD_SEC   - между смысловыми группами (заголовок+поля) в списке настроек.
# Отдельные «подогнанные» отступы (выравнивание трёх подсказок по низу,
# сдвиг колонки кнопок под первое поле) намеренно оставлены как есть - они
# помечены комментариями на месте.
PAD_TIGHT = 4
PAD = 8
PAD_SEC = 16

# Три главные колонки (Сцена/Settings · чат · Logs/Память) - равной ширины
# (weight=1 у всех) и не уже COL_MIN.
COL_MIN = 500
# Высота «шапки» под таб-баром каждой из трёх колонок («Пресеты сцены» /
# «Диалог» / тулбар Logs-Память). Фиксированная и одинаковая -> низ шапки
# (= верх основного блока) на одной линии во всех трёх колонках.
HEAD_H = 44
# Высота двух верхних полос (выбор модели / статус сцены). Фиксированная и
# одинаковая для обеих: `pack_propagate(False)` -> полосы визуально равны,
# содержимое (28 px) центрируется по вертикали.
BAR_H = 40
# Вкладка «Сцена»: область селекторов - фикс. `PRESET_MIN_H`. Подобрано так,
# чтобы без прокрутки помещались И 5 селекторов dialogue, И набор story с
# одним добавленным персонажем («Размер истории» виден целиком). Поле
# «Доп. детали» резиновое (`weight=1`, минимум `DETAILS_MIN_H`) - забирает
# весь лишний запас по высоте и растёт вверх.
PRESET_MIN_H = 410
DETAILS_MIN_H = 145

# Послойная «бегущая память»: сколько последних сегментов-сводок держим как
# есть; что старше - вливается в `mem_head` отдельным запросом (см.
# App._fold_segment). Вход каждого скрытого запроса памяти от длины
# диалога не зависит.
MEM_SEGMENTS_KEEP = 3
# Аварийный предел на число сегментов (если уплотнение почему-то не
# срабатывает - чтобы память всё же не росла бесконечно).
MEM_SEGMENTS_MAX = MEM_SEGMENTS_KEEP + 8
# Гарантированный минимум контекста для скрытых запросов памяти: вход у них
# ограничен, но пользовательский num_ctx может быть мал/не задан.
MEM_MIN_NUM_CTX = 8192
# «Сжать пример»: мягкий потолок на генерацию за ОДИН скрытый запрос.
# Нужен, чтобы шаг не превращался в один огромный многоминутный запрос
# (виден прогресс, работает «Стоп»), но не дробим слишком мелко - лишние
# запросы = лишний prompt-eval и общий рост времени.
COMPRESS_CHUNK_OUT_CAP = 2400

# «Продолжить историю»: перед КАЖДОЙ генерацией продолжения ужимаем всё,
# что уже написано с прошлого пересказа (КРОМЕ последнего куска - см.
# STORY_RECAP_KEEP_RAW_TURNS), в краткий пересказ - вместо того чтобы, как
# раньше, слать сырой текст истории целиком при каждом продолжении (на
# длинной «максимально подробной» истории это быстро упирается в
# контекст). Механика - как у бегущей памяти диалога
# (build_segment_summary_messages/build_consolidation_messages), только
# по кнопке, а не каждые N ходов: self.story_recap копится последовательно
# (см. App._story_recap_worker), self.story_recap_upto - сколько записей
# self.history уже пересказано.
STORY_RECAP_CHUNK_FRACTION = 0.4   # доля num_ctx на один кусок пересказа
STORY_RECAP_CONSOLIDATE_TOKENS = 1500  # пересказ разросся - сжимаем его самого
# Последние N ходов (пара user+assistant = 1 ход) НЕ пересказываем, шлём
# как есть, дословно. Без этого модель видит только сухую 4-8-предложную
# сводку и НИ ОДНОГО реального слова из уже написанного - на практике это
# выглядело как «начинает заново» (нет ни точного места обрыва, ни стиля,
# ни темпа последней сцены). Одного последнего хода обычно достаточно для
# прямой преемственности, а рост контекста всё равно ограничен.
STORY_RECAP_KEEP_RAW_TURNS = 1

# Диалог: детектор «персонаж повторил реплику». Узкое `repeat_last_n` (по
# умолчанию 64) не ловит повтор фразы с хода 2-3 назад. Если РЕЧЕВАЯ часть
# ответа почти совпадает с одной из последних - молча перегенерируем
# (усилив разнообразие), максимум DUP_MAX_RETRIES раз, с пометкой в чате.
DUP_RATIO = 0.86            # порог похожести (difflib ratio)
DUP_WINDOW = 8             # сколько последних ответов персонажа сравнивать
DUP_MIN_LEN = 24          # реплики короче не проверяем ("Да.", "Хорошо.")
DUP_MAX_RETRIES = 2

# История/диалог без разбивки на структуру: детектор «генерация зациклилась
# на повторе абзацев». Особенно бьёт длинные истории (num_predict без
# лимита) - штраф за повтор узкий и не покрывает период цикла; на практике
# модель повторяет не строгим периодом, а ротацией из нескольких похожих
# шаблонов вперемешку с заголовками глав. Ловим это ПРЯМО ПО ХОДУ стрима
# (не ждём конца ответа): при обнаружении обрываем поток, визуально
# откатываем зациклившийся хвост (маркер __TRIM__ в token_queue) и пробуем
# ещё раз с усиленным анти-повтором, продолжая с последнего чистого места -
# см. find_repeat_loop() в prompt_builder.py.
LOOP_TAIL_CHECK = 10      # сколько последних абзацев проверяем на повтор
LOOP_WINDOW = 30          # среди какого числа предыдущих абзацев ищем совпадение
LOOP_RATIO = 0.85         # порог похожести (difflib ratio; было 0.88 - реальный
                          # экспорт показал, что деградация часто идёт не точным
                          # повтором, а «расползающимся» перефразом того же самого
                          # абзаца, и часть пар не дотягивала до 0.88)
LOOP_MIN_BLOCK_LEN = 12   # абзацы короче не проверяем ("Да.", "---")
LOOP_MIN_HITS = 3         # столько абзацев-повторов в хвосте = зацикливание
                          # (было 4 - тот же экспорт показал детекцию впритык
                          # к самому последнему абзацу; с 3 срабатывает раньше)
LOOP_MAX_RETRIES = 2

# Зависание модели (ответ уже пошёл, но токены перестали приходить дольше
# stall_timeout из Settings, обычно на этапе «размышляет»): обрываем запрос
# и шлём его заново, максимум STALL_MAX_RETRIES раз, дальше - ошибка в чат.
# См. ollama_client.chat_stream(stall_timeout=...) и App._generate_worker.
STALL_MAX_RETRIES = 3
# Модель РАЗМЫШЛЯЕТ дольше think_timeout и ответ не начался (токены идут, поэтому
# таймаут «молчания» не срабатывает): обрываем и шлём заново, максимум
# THINK_MAX_RETRIES раз; со 2-й попытки размышления отключаются (если модель умеет).
THINK_MAX_RETRIES = 3

# Аватарка рядом с репликой в диалоге: высота = столько строк текста чата
# (считаем от шрифта, поэтому ровно ложится и при масштабе экрана 125/150 %);
# между аватаркой и текстом - треть строки.
AVATAR_LINES = 2.4

# Внутреннее значение режима везде "dialogue"/"story"/"chat"; подпись
# вкладки центрального таб-бара - через i18n (MODE_LABELS()/MODE_HINTS()).
_MODE_KEYS = ("dialogue", "group", "story", "chat")


def MODE_LABELS():
    return {m: t(f"mode_{m}") for m in _MODE_KEYS}


def MODE_FROM_LABEL():
    return {v: k for k, v in MODE_LABELS().items()}


def MODE_HINTS():
    return {m: t(f"hint_{m}") for m in _MODE_KEYS}


def TAB_SETTINGS():
    return t("tab_settings")


def STORY_SIZE_CHOICES():
    """Варианты «Размера истории» под текущий язык (0-й — NONE_CHOICE)."""
    return i18n.story_size_choices(NONE_CHOICE)


class App(StoryRunMixin, ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Ollama RP")
        self.geometry("1560x860")

        self.store = PresetStore()
        _saved = self.store.load_settings()
        self._ui_language = _saved.ui_language
        self._last_model = _saved.last_model   # для _refresh_models() на старте
        i18n.set_lang(self._ui_language)
        self._rebuilding_ui = False   # идёт пересборка интерфейса под смену языка
        self.history = []            # накопленный диалог, который уходит модели
        self.sessions = SessionStore(self.store.data_dir)   # сохранённые диалоги
        self._sessions_win = None
        # динамическая память персонажа: новые сводки памяти диалога, ещё не
        # учтённые в ней, и колбэк «после дособирания перед сохранением»
        self.dyn_new = []
        self._dyn_then = None
        # режим «Группа»: очереди новых сводок по персонажам (id -> [сводки]),
        # какие очереди пополняет `_fold_segment` (None = обычная dyn_new) и
        # состояние планировщика реплик (см. `_group_*`)
        self.dyn_q = {}
        self._dyn_queues = None
        self._group = self._group_blank()
        # «Детальный сценарий»: текущий этап (см. scenario_stages, _stage_*)
        self._stage = scenario_stages.blank_state()
        self._stage_token = 0              # номер запроса к «судье» (старые ответы - мимо)
        self._stage_conts = {}             # токен -> что делать после ответа судьи
        # «История» по частям (story_run / story_ui)
        self._story = story_run.blank()
        self._sr = None
        self._last_req = {}                # модель -> (options, keep_alive) последнего запроса
        # «Группа»: временно заглушённые персонажи (block -> bool). Заглушённый
        # молчит и «отсутствует» в сцене: герой общается с оставшимся, автодиалог
        # недоступен; ничего не пишется ему в динамическую память
        self._group_muted = {b: False for b in (*CHAR_BLOCKS, "protagonist")}
        self._group_back = {}              # недавно разглушённые: блок -> сколько реплик их не замечают
        self._group_right = "character2"   # чей эмотикон/фото справа: говоривший последним из 2-го и 3-го
        self._speaker_tag = None
        self._dyn_limit = dynamic_memory.DYN_MEMORY_LIMIT   # из Settings, обновляется при запуске запросов
        self.token_queue = queue.Queue()
        self.log_queue = queue.Queue()   # сырые запросы/ответы для панели Logs
        self.generating = False
        self.mode_value = "dialogue"
        self.stop_event = None       # threading.Event, новый на каждую генерацию
        self._model_caps = set()     # capabilities модели, которая сейчас отвечает (/api/show)
        self._caps_model = None      # ...для какой это модели
        self._caps_cache = {}        # model -> capabilities (модели персонажей)
        # Послойная «бегущая память»:
        #   mem_head      - долговременная память (сжимается уплотнением, потом
        #                   не трогается);
        #   mem_segments  - недавние сводки-сегменты (каждый = ровно N ходов,
        #                   собирается ОДИН раз и больше не пересобирается);
        #   chat_digest   - производная строка (mem_head + сегменты) для показа
        #                   и подстановки в промпт - держится в синхроне
        #                   `_render_memory()`;
        #   digested_upto - сколько записей self.history уже учтено.
        self.mem_head = ""
        self.mem_segments = []
        self.chat_digest = ""
        self.digested_upto = 0
        # «Продолжить историю»: краткий пересказ истории до story_recap_upto
        # (записей self.history) - см. константы STORY_RECAP_* выше.
        # Независимо от mem_head/digested_upto - те только для dialogue.
        self.story_recap = ""
        self.story_recap_upto = 0
        self._story = story_run.blank()
        # Аватарки в чате (см. _begin_turn): кэш PhotoImage по (файл, размер) и
        # реестр имя-в-Tk -> PhotoImage (нужен, чтобы пересобрать чат со
        # всеми картинками при смене языка); _hang - идёт ход с аватаркой.
        # Не путать с _chat_images - вложениями к сообщению режима «Чат».
        self._avatar_cache = {}
        self._avatar_images = {}
        self._hang = False
        # Эмотиконы поверх интерфейса: сторона ("left"/"right") -> PhotoOverlay;
        # _emote_idx - какой по счёту эмотикон сейчас у блока (меняется на
        # каждый ответ в чате); _emotes_mode - режим кнопки вверху ("all" /
        # "companion" / "hidden")
        # (запоминается в настройках); галерея: _gallery_idx - текущее фото
        # блока, _gallery_owner - чей это пресет (смена пресета - с первого).
        self._overlays = {}
        self._ov_job = None
        self._emote_idx = {}
        # эмотикон по эмоции реплики (emotions.py): _emo_blocks - у кого из персонажей
        # это действует в текущей генерации; _emo_seq/_emo_latest - номер последнего
        # запроса персонажа (ответ на старую реплику отбрасывается)
        self._emo_blocks = frozenset()
        self._emo_seq = 0
        self._emo_latest = {}
        self._emo_thread = None
        # «Кто во что одет» (wardrobe.py): _wd_gone - снятое раньше (нужно запросу
        # учёта, на экране его нет), _wd_upto - до какой записи истории реплики уже
        # учтены, _wd_start - список на момент первой реплики (вернётся после
        # «Очистить»). Сам учёт - тихая задача (`_wd_job`, см. «тихие задачи»)
        self._wd_gone = {}
        self._wd_upto = 0
        self._wd_start = None
        self._wd_clothes = ""                    # копия _wd_mem_clothes для фоновых потоков
        self._wd_mem_state = ({}, {})            # и (надето, снято) - для проверки сводки
        self._wd_open = False
        self._wd_suggesting = False
        self._wd_last_suggest = ""
        # очередь «тихих задач» (quiet.py): _q_thread - идущая задача, _q_stop -
        # прервать её; _q_gen - «поколение» диалога (очистка / загрузка / правка
        # памяти: ответ старого поколения не записывается); _q_cfg - настройки
        # последнего хода; _q_forced - что сделать после сборки памяти ПЕРЕД
        # репликой; _q_tried - ключи уже сделанных попыток (без бесконечных повторов)
        self._q_thread = None
        self._q_stop = threading.Event()
        self._q_gen = 0
        self._q_cfg = {}
        self._q_forced = None
        self._q_tried = set()
        self._q_reply_ok = None
        self._q_force_done = False
        self._emotes_mode = _saved.emotes_mode
        self._ignore_char_models = bool(_saved.ignore_char_models)
        self._chat_fs = clamp_chat_font(_saved.chat_font)
        self._gallery_idx = {}
        self._gallery_owner = {}
        self._history_backup = []    # копия истории до «Сжать пример»
        self._details_backup = ""    # копия «Доп. деталей» до «Сжать пример»
        self._just_compressed = False  # только что сжали и авто-перезапустили
        self._rebuilding = False     # идёт пересборка памяти / сжатие
        self._digest_prompt = ""     # свой system-промпт генерации памяти ("" -> дефолт)
        self._right_hidden = False   # панель Logs/Память свёрнута
        self._left_hidden = False    # левая панель (Сцена/Settings) свёрнута

        # Активно выбранный пресет по каждому блоку (одиночный выбор):
        # объект целиком или None.
        self.active = {block: None for block in BLOCK_ORDER}
        # Режим story: несколько персонажей (список объектов Character).
        self.story_characters = []
        self.block_menus = {}        # block -> (CTkOptionMenu, StringVar)
        self._managers = {}          # block -> открытое окно PresetManager

        self._build_layout()
        self._build_context_menu()
        self._bind_clipboard()
        self._seed_defaults()
        self._populate_block_menus()
        self._refresh_story_char_pick()
        self._startup_select()
        self._render_story_characters()
        self._apply_mode_view(self.mode_value)
        self._load_inference_into_widgets(_saved)
        self._apply_right_panel_visibility()
        self._apply_left_panel_visibility()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        # фигуры «поверх интерфейса» следят за главным окном
        self.bind("<Configure>", self._on_root_configure, add="+")
        self.bind("<Unmap>", self._on_root_unmap, add="+")
        self.bind("<Map>", self._on_root_map, add="+")
        self._refresh_models()
        self._poll_queue()

    def _on_close(self):
        self._overlay_destroy_all()
        try:
            self.store.save_settings(self._collect_inference_config())
        except Exception:
            pass
        self.destroy()

    # ----------------------------------------------- смена языка ----
    def _on_lang_change(self, choice):
        lang = "en" if choice == "EN" else "ru"
        if lang == i18n.get_lang():
            return
        if (self.generating or self._rebuilding or self._rebuilding_ui
                or self._group_running()):
            self._lang_seg.set("EN" if i18n.get_lang() == "en" else "RU")
            messagebox.showinfo(t("lang_busy_title"), t("lang_busy"))
            return
        # снимок состояния делаем ДО смены языка (индексы «Размера истории»
        # и имена вкладок ещё на старом языке).
        snap = self._snapshot_ui()
        i18n.set_lang(lang)
        self._ui_language = lang
        try:
            self.store.save_settings(self._collect_inference_config())
        except Exception:
            pass
        self._relayout_language(snap)

    def _relayout_language(self, snap):
        """Пересобрать весь интерфейс под новый язык, сохранив состояние
        (сцена, история чата, ввод, настройки, свёрнутые панели)."""
        self._rebuilding_ui = True
        self._overlay_hide_all()              # вернутся в _restore_ui -> _sync_side_tabs
        for a in ("_about_win", "_help_win", "_faq_win", "_cheat_win", "_models_win"):
            w = getattr(self, a, None)
            if w is not None and w.winfo_exists():
                try:
                    w.destroy()
                except Exception:
                    pass
            setattr(self, a, None)
        for mgr in list(self._managers.values()):
            try:
                mgr.destroy()
            except Exception:
                pass
        self._managers = {}
        for w in (self._top_bar, self._info_bar, self._body):
            try:
                w.destroy()
            except Exception:
                pass
        self._build_context_menu()
        self._build_layout()
        self._restore_ui(snap)
        self._rebuilding_ui = False

    def _snapshot_ui(self) -> dict:
        choices = STORY_SIZE_CHOICES()
        cur_size = self.story_size_var.get()
        return {
            "mode": self.mode_value,
            "inf": self._collect_inference_config(),
            "active": dict(self.active),
            "story_characters": list(self.story_characters),
            "story_size_idx": choices.index(cur_size) if cur_size in choices else 0,
            "dlg_details": self.dialogue_details_box.get("1.0", "end-1c"),
            "story_details": self.story_details_box.get("1.0", "end-1c"),
            "story_parts": bool(self._story_parts_var.get()),
            "wd_text": self._wd_text(),
            "wd_on": bool(self._wd_on_var.get()),
            "act": self.act_box.get("1.0", "end-1c"),
            "reply": self.reply_box.get("1.0", "end-1c"),
            "story_input": self.story_input.get("1.0", "end-1c"),
            "chat_msg": self.chat_msg_box.get("1.0", "end-1c"),
            "chat_text": self.chat_box.get("1.0", "end-1c"),
            "chat_dump": self._dump_chat(),
            "logs_text": self.logs_box.get("1.0", "end-1c"),
            "mem_head": self.mem_head,
            "mem_segments": list(self.mem_segments),
            "digested_upto": self.digested_upto,
            "group_to": self._group_to_var.get(),
            "left_settings": self._left_tabs.get() == self._tab_settings,
            "left_photo": self._left_tabs.get() == self._tab_photo,
            "right_memory": self._right_tabs.get() == self._tab_memory,
            "right_photo": self._right_tabs.get() == self._tab_photo,
            "models": list(self.model_menu.cget("values")),
            "model": self.model_var.get(),
            "model_caps": set(self._model_caps),
        }

    def _restore_ui(self, snap: dict):
        # модель + бейдж reasoning (без сетевого запроса)
        models = snap["models"] or ["..."]
        if self._no_model(snap["model"]):
            models = [t("no_models")]
        self.model_menu.configure(values=models)
        self.model_var.set(models[0] if self._no_model(snap["model"]) else snap["model"])
        self._model_caps = snap["model_caps"]
        self._caps_model = snap["model"]
        self._render_reasoning_badge()
        self._lang_seg.set("EN" if i18n.get_lang() == "en" else "RU")

        # пресеты сцены
        self._populate_block_menus()
        self.active = snap["active"]
        for block in BLOCK_ORDER:
            obj = self.active.get(block)
            _, var = self.block_menus[block]
            var.set(obj.name if (obj and obj.name) else NONE_CHOICE)
        self.story_characters = snap["story_characters"]
        self._refresh_story_char_pick()
        self._render_story_characters()

        # размер истории
        choices = STORY_SIZE_CHOICES()
        i = snap["story_size_idx"]
        self.story_size_var.set(choices[i] if 0 <= i < len(choices) else NONE_CHOICE)

        self._story_parts_var.set(snap["story_parts"])

        # вкладка «Настройки» (числовые поля + digest_prompt + флаги панелей)
        self._load_inference_into_widgets(snap["inf"])

        # текстовые поля
        for box, key in ((self.dialogue_details_box, "dlg_details"),
                         (self.story_details_box, "story_details"),
                         (self.act_box, "act"), (self.reply_box, "reply"),
                         (self.story_input, "story_input"),
                         (self.chat_msg_box, "chat_msg")):
            if snap[key]:
                box.insert("1.0", snap[key])
        self._wd_set_text(snap["wd_text"])
        self._wd_on_var.set(snap["wd_on"])

        # лента чата: переигрываем дамп (текст + теги: курсив действий, поля
        # абзаца + аватарки); нет дампа - как раньше, plain-текстом
        if snap["chat_text"].strip():
            self._replay_chat(snap.get("chat_dump") or [], snap["chat_text"])
        if snap["logs_text"].strip():
            self._append_log(snap["logs_text"])
        self.mem_head = snap["mem_head"]
        self.mem_segments = list(snap["mem_segments"])
        self.digested_upto = snap["digested_upto"]
        self._render_memory()

        # режим + вкладки + панели
        self._on_mode_change(snap["mode"])
        gt = snap.get("group_to") or ""
        if gt in list(self._group_to_menu.cget("values")):
            self._group_to_var.set(gt)
        # ВАЖНО: по одному set() на панель. CTkTabview.set() через 100 мс
        # «забывает» все вкладки, кроме названной; два set() подряд с разными
        # именами гасили только что показанную вкладку (пустая панель).
        dlg_photos = self._dlg_like() and self._gallery_on()
        left = (self._tab_photo if snap["left_photo"] and dlg_photos
                else self._tab_settings if snap["left_settings"] else self._tab_scene)
        right = (self._tab_photo if snap["right_photo"] and dlg_photos
                 else self._tab_memory if snap["right_memory"]
                 and self._dlg_like() else self._tab_logs)
        self._set_tab(self._left_tabs, left)
        self._set_tab(self._right_tabs, right)
        self._sync_side_tabs()
        self._on_right_tab()
        self._on_left_tab()
        self._apply_right_panel_visibility()
        self._apply_left_panel_visibility()
        self._refresh_active_label()

    # -------------------------------------- копирование / вставка везде ----
    def _bind_clipboard(self):
        """Ctrl+C/V/X/A при русской (и любой не-латинской) раскладке.
        Латиницу Tk обрабатывает сам, здесь ловим по физической клавише
        (Windows VK) и по кириллическим keysym. bind_all -> действует во
        всех виджетах приложения, включая модальные окна."""
        self.bind_all("<Control-KeyPress>", self._on_ctrl_key, add="+")
        self.bind_all("<Button-3>", self._show_context_menu, add="+")

    def _on_ctrl_key(self, event):
        ks = event.keysym.lower()
        if ks in ("c", "v", "x", "a"):
            return                       # латиница - у Tk уже есть биндинги
        kc = event.keycode              # Windows VK: C=67 V=86 X=88 A=65
        w = event.widget
        if ks == "cyrillic_es" or kc == 67:
            virt = "<<Copy>>"
        elif ks == "cyrillic_em" or kc == 86:
            virt = "<<Paste>>"
        elif ks == "cyrillic_che" or kc == 88:
            virt = "<<Cut>>"
        elif ks == "cyrillic_ef" or kc == 65:
            virt = "select_all"
        else:
            return
        try:
            if virt == "select_all":
                self._select_all(w)
            else:
                w.event_generate(virt)
            return "break"
        except (tk.TclError, AttributeError):
            return

    @staticmethod
    def _select_all(w):
        cls = w.winfo_class()
        try:
            if cls == "Text":
                w.tag_remove("sel", "1.0", "end")
                w.tag_add("sel", "1.0", "end-1c")
                w.mark_set("insert", "end-1c")
            elif cls in ("Entry", "TEntry"):
                w.selection_range(0, "end")   # без icursor - он сбрасывает выделение
            else:
                w.event_generate("<<SelectAll>>")
        except (tk.TclError, AttributeError):
            try:
                w.event_generate("<<SelectAll>>")
            except tk.TclError:
                pass

    def _build_context_menu(self):
        m = tk.Menu(self, tearoff=0)
        m.add_command(label=t("ctx_cut"), command=lambda: self._ctx_do("<<Cut>>"))
        m.add_command(label=t("ctx_copy"), command=lambda: self._ctx_do("<<Copy>>"))
        m.add_command(label=t("ctx_paste"), command=lambda: self._ctx_do("<<Paste>>"))
        m.add_separator()
        m.add_command(label=t("ctx_select_all"),
                      command=lambda: self._ctx_do("select_all"))
        self._ctx_menu = m
        self._ctx_target = None
        self._ctx_labels = (t("ctx_cut"), t("ctx_paste"))

    def _show_context_menu(self, event):
        w = event.widget
        if w.winfo_class() not in ("Entry", "TEntry", "Text"):
            return
        self._ctx_target = w
        disabled = str(w.cget("state")) == "disabled"
        for label in self._ctx_labels:
            self._ctx_menu.entryconfigure(label,
                                          state="disabled" if disabled else "normal")
        try:
            w.focus_set()
        except tk.TclError:
            pass
        try:
            self._ctx_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._ctx_menu.grab_release()

    def _ctx_do(self, what):
        w = self._ctx_target
        if w is None:
            return
        try:
            if what == "select_all":
                self._select_all(w)
            else:
                w.event_generate(what)
        except (tk.TclError, AttributeError):
            pass

    # ---------------------------------------------------------- layout ----
    def _build_layout(self):
        top = ctk.CTkFrame(self, height=BAR_H)
        top.pack(fill="x", padx=PAD, pady=(PAD, 0))
        top.pack_propagate(False)
        self._top_bar = top

        ctk.CTkLabel(top, text=t("model_label")).pack(side="left", padx=(PAD, PAD_TIGHT))
        self.model_var = tk.StringVar(value="")
        # фикс. ширина: длинные имена моделей (hf.co/...) не должны распирать
        # верхнюю панель и толкать кнопки за край окна.
        # держатель: в нём либо меню моделей, либо (когда отвечает модель,
        # закреплённая за персонажем) неактивная плашка «Модель персонажа: …»
        holder = ctk.CTkFrame(top, fg_color="transparent")
        holder.pack(side="left", padx=PAD_TIGHT)
        self.model_menu = ctk.CTkOptionMenu(
            holder, variable=self.model_var, values=["..."], width=260,
            dynamic_resizing=False,
            command=self._on_model_selected)
        self.model_menu.pack(side="left")
        self._char_model_box = ctk.CTkOptionMenu(
            holder, values=[""], width=260, dynamic_resizing=False, state="disabled")
        self._ignore_char_var = tk.BooleanVar(value=bool(getattr(self, "_ignore_char_models", False)))
        ctk.CTkCheckBox(top, text=t("ignore_char_models"), variable=self._ignore_char_var,
                        command=self._on_ignore_char_models, checkbox_width=18,
                        checkbox_height=18).pack(side="left", padx=PAD_TIGHT)
        ctk.CTkButton(top, text=t("refresh_models"), width=140,
                      command=self._refresh_models).pack(side="left", padx=PAD_TIGHT)
        ctk.CTkButton(top, text=t("about"), width=120, fg_color="gray30",
                      hover_color="gray40", command=self._open_about).pack(
            side="left", padx=PAD_TIGHT)
        ctk.CTkButton(top, text=t("help"), width=90, fg_color="gray30",
                      hover_color="gray40", command=self._open_help).pack(
            side="left", padx=PAD_TIGHT)
        ctk.CTkButton(top, text=t("download_models"), width=130, fg_color="gray30",
                      hover_color="gray40", command=self._open_model_library).pack(
            side="left", padx=PAD_TIGHT)
        ctk.CTkButton(top, text=t("open_cmd"), width=120, fg_color="gray30",
                      hover_color="gray40", command=self._open_cmd).pack(
            side="left", padx=PAD_TIGHT)
        ctk.CTkButton(top, text=t("faq"), width=64, fg_color="gray30",
                      hover_color="gray40", command=self._open_faq).pack(
            side="left", padx=PAD_TIGHT)
        # Переключатель языка - в правом верхнем углу.
        self._lang_seg = ctk.CTkSegmentedButton(
            top, values=["RU", "EN"], width=96, command=self._on_lang_change)
        self._lang_seg.set("EN" if i18n.get_lang() == "en" else "RU")
        self._lang_seg.pack(side="right", padx=(PAD_TIGHT, PAD))
        ctk.CTkLabel(top, text=t("lang_label")).pack(side="right", padx=(PAD, PAD_TIGHT))
        # свернуть/показать эмотиконы (видна только когда они включены, диалог)
        self._emote_btn = ctk.CTkButton(
            top, text=t("emotes_mode_all"), width=230, fg_color="gray30",
            hover_color="gray40", command=self._toggle_emotes)
        # Переключатель режимов - это таб-бар центральной колонки
        # (см. _build_chat_panel), в верхней панели его нет.

        info = ctk.CTkFrame(self, height=BAR_H)
        info.pack(fill="x", padx=PAD, pady=(PAD, 0))
        info.pack_propagate(False)
        self._info_bar = info
        # Индикатор reasoning - во второй строке, слева от активных пресетов:
        # «Reasoning:» обычным цветом + enabled/disabled серым.
        self._reasoning_badge = ctk.CTkFrame(info, fg_color="transparent")
        self._reasoning_badge.pack(side="left", padx=(PAD, 0), pady=PAD_TIGHT)
        self._reasoning_prefix = ctk.CTkLabel(
            self._reasoning_badge, text="", font=ctk.CTkFont(size=12))
        self._reasoning_prefix.pack(side="left")
        self._reasoning_state = ctk.CTkLabel(
            self._reasoning_badge, text="", font=ctk.CTkFont(size=12),
            text_color="gray")
        self._reasoning_state.pack(side="left", padx=(PAD_TIGHT, 0))
        self.active_label = ctk.CTkLabel(info, text="", anchor="w",
                                         font=ctk.CTkFont(size=12))
        self.active_label.pack(side="left", padx=PAD, pady=PAD_TIGHT)
        # «Детальный сценарий»: «Этап 2/5: … · реплика 8 (6–14)» + ◀ / Дальше ▶
        self._stage_bar = ctk.CTkFrame(info, fg_color="transparent")
        self._stage_label = ctk.CTkLabel(self._stage_bar, text="", font=ctk.CTkFont(size=12))
        self._stage_label.pack(side="left", padx=(0, PAD_TIGHT))
        ctk.CTkButton(self._stage_bar, text="◀", width=28, height=22,
                      fg_color="gray30", hover_color="gray40",
                      command=self._on_stage_back).pack(side="left", padx=(0, 2))
        ctk.CTkButton(self._stage_bar, text=t("stage_next_btn"), width=80, height=22,
                      command=self._on_stage_next).pack(side="left")
        # живой статус генерации: ⏳ ждём -> 💭 размышляет -> ✍ отвечает
        self.gen_status = ctk.CTkLabel(info, text="", anchor="e",
                                       font=ctk.CTkFont(size=12, weight="bold"))
        self.gen_status.pack(side="right", padx=PAD, pady=PAD_TIGHT)

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=PAD, pady=(PAD, PAD_TIGHT))
        self._body = body
        # Три колонки равной ширины (weight=1 у всех, одинаковый minsize).
        # Зазоры между панелями одинаковые (PAD+PAD_TIGHT = 12): боковые
        # панели отдают PAD со своей внутренней стороны, чат - PAD_TIGHT с
        # каждой из двух -> все три ПАНЕЛИ теряют по 8 px и остаются равными.
        # Ширина не зависит от режима/вкладки - содержимое всегда уже колонки.
        for col in (0, 1, 2):
            body.grid_columnconfigure(col, weight=1, minsize=COL_MIN)
        body.grid_rowconfigure(0, weight=1)

        # Колонка 0: вкладки Сцена / Settings.
        self._left_col = ctk.CTkFrame(body, fg_color="transparent")
        self._left_col.grid(row=0, column=0, sticky="nsew", padx=(0, PAD))
        self._left_col.grid_rowconfigure(0, weight=1)
        self._left_col.grid_columnconfigure(0, weight=1)

        self._left_tabs = ctk.CTkTabview(self._left_col, width=390,
                                         command=self._on_left_tab)
        self._left_tabs.grid(row=0, column=0, sticky="nsew")
        self._tab_scene = t("tab_scene")
        self._tab_settings = t("tab_settings")
        self._tab_photo = t("tab_photo")        # одно имя: вкладки в разных Tabview
        self._left_tabs.add(self._tab_scene)
        self._left_tabs.add(self._tab_settings)
        self._left_tabs.add(self._tab_photo)
        self._left_seg = self._left_tabs._segmented_button   # для configure(values=)
        self._photo_panels = {}                 # block -> виджеты панели «Фото»
        self._build_preset_panel(self._left_tabs.tab(self._tab_scene))
        self._build_settings_panel(self._left_tabs.tab(self._tab_settings))
        # слева - фото выбранного главного героя (вы), справа - собеседника
        self._build_photo_tab(self._left_tabs.tab(self._tab_photo), "protagonist")

        # Кнопка «свернуть» - оверлеем в левом верхнем углу колонки, вровень
        # с переключателем вкладок (у CTkTabview таб-бар по центру, слева
        # пусто). place() не занимает ячейку сетки -> вкладки не съезжают.
        self._left_collapse_btn = ctk.CTkButton(
            self._left_col, text="‹", width=28, height=26, fg_color="gray30",
            hover_color="gray40", command=self._toggle_left_panel)
        self._left_collapse_btn.place(x=0, y=10)

        # Узкая полоска «развернуть», видна только когда левая панель свёрнута.
        lstrip = ctk.CTkFrame(body, width=26)
        lstrip.grid(row=0, column=0, sticky="ns", padx=(0, PAD))
        lstrip.grid_propagate(False)
        ctk.CTkButton(lstrip, text="›\n" + "\n".join(t("tab_scene")), width=20,
                      fg_color="gray25", hover_color="gray35",
                      command=self._toggle_left_panel).pack(
            fill="both", expand=True, padx=PAD_TIGHT // 2, pady=PAD_TIGHT // 2)
        lstrip.grid_remove()
        self._left_reopen = lstrip

        self._build_chat_panel(body)
        self._build_logs_panel(body)

    # ---------------------------------------- справочные окна ----
    def _open_about(self):
        self._open_info_window("_about_win", "about")

    def _open_help(self):
        self._open_info_window("_help_win", "help")

    def _open_faq(self):
        self._open_info_window("_faq_win", "faq")

    def _open_model_library(self):
        """Окно с проверенными моделями: описание, размер, скорость, скачивание
        прямо в Ollama. Скачивание принадлежит приложению - окно можно закрыть."""
        win = getattr(self, "_models_win", None)
        if win is not None and win.winfo_exists():
            win.reload()
            win.lift()
            win.focus_force()
            return
        if getattr(self, "_downloads", None) is None:
            self._downloads = model_catalog_ui.ModelDownloads(
                self, self._on_download_change, self._on_model_downloaded)
        self._models_win = model_catalog_ui.ModelCatalogWindow(self, self._downloads)

    def _on_download_change(self):
        win = getattr(self, "_models_win", None)
        if win is not None and win.winfo_exists():
            win.refresh()

    def _on_model_downloaded(self):
        """Модель скачалась: показать её в списке (выбранная модель не меняется)."""
        self._refresh_models()
        win = getattr(self, "_models_win", None)
        if win is not None and win.winfo_exists():
            win.reload()

    def _open_cmd(self):
        """Открыть системную командную строку + окно-шпаргалку по Ollama."""
        self._open_info_window("_cheat_win", "cheatsheet")
        try:
            if sys.platform == "win32":
                subprocess.Popen("cmd /K",
                                 creationflags=subprocess.CREATE_NEW_CONSOLE)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-a", "Terminal"])
            else:
                for term in ("x-terminal-emulator", "gnome-terminal",
                             "konsole", "xterm"):
                    try:
                        subprocess.Popen([term])
                        break
                    except FileNotFoundError:
                        continue
        except Exception as e:
            messagebox.showwarning(t("cmd_failed_title"), t("cmd_failed_msg", err=e))

    def _open_info_window(self, attr, name):
        """Немодальное окно со скроллом справочного текста. Повторный клик
        по кнопке не плодит копии - существующее окно поднимается наверх."""
        title = t(f"{name}_title")
        blocks = help_texts.blocks(name)
        win = getattr(self, attr, None)
        if win is not None and win.winfo_exists():
            win.lift()
            win.focus_force()
            return
        win = ctk.CTkToplevel(self)
        win.title(title)
        win.geometry("760x680")
        win.transient(self)
        setattr(self, attr, win)

        frame = ctk.CTkScrollableFrame(win, fg_color="transparent")
        frame.pack(fill="both", expand=True, padx=PAD_SEC, pady=PAD_SEC)
        wrap = 680
        for kind, text in blocks:
            if kind == "h":
                ctk.CTkLabel(frame, text=text, anchor="w", justify="left",
                             wraplength=wrap,
                             font=ctk.CTkFont(size=15, weight="bold")).pack(
                    fill="x", anchor="w", pady=(PAD_SEC, PAD_TIGHT))
            elif kind == "q":
                ctk.CTkLabel(frame, text=text, anchor="w", justify="left",
                             wraplength=wrap,
                             font=ctk.CTkFont(size=13, weight="bold")).pack(
                    fill="x", anchor="w", pady=(PAD_SEC, 2))
            elif kind == "li":
                row = ctk.CTkFrame(frame, fg_color="transparent")
                row.pack(fill="x", anchor="w", pady=(0, 2))
                ctk.CTkLabel(row, text="•", anchor="nw", width=14,
                             font=ctk.CTkFont(size=13)).pack(
                    side="left", anchor="n", padx=(PAD, PAD_TIGHT))
                ctk.CTkLabel(row, text=text, anchor="w", justify="left",
                             wraplength=wrap - 24,
                             font=ctk.CTkFont(size=13)).pack(
                    side="left", anchor="n", fill="x")
            else:  # "p"
                ctk.CTkLabel(frame, text=text, anchor="w", justify="left",
                             wraplength=wrap, font=ctk.CTkFont(size=13)).pack(
                    fill="x", anchor="w", pady=(0, PAD_TIGHT))

        bar = ctk.CTkFrame(win, fg_color="transparent")
        bar.pack(fill="x", padx=PAD_SEC, pady=(0, PAD_SEC))
        ctk.CTkButton(bar, text=t("info_close"), width=100,
                      command=win.destroy).pack(side="right")

        def _raise():
            if win.winfo_exists():
                win.lift()
                win.focus_force()
        win.after(90, _raise)

    def _build_preset_panel(self, parent):
        # Вкладка «Сцена», сетка:
        #   row 0 - шапка «Пресеты сцены», фикс. высота HEAD_H (как тулбар
        #           Logs и подпись «Диалог» -> верх скролла на одной линии);
        #   row 1 - скролл с селекторами: фикс. высота PRESET_MIN_H (столько
        #           же и на dialogue, и на story-с-парой-персонажей). Длинный
        #           список - скроллится, не выталкивая блоки ниже;
        #   row 2 - «Дополнительные детали»: РЕЗИНОВОЕ (weight=1), забирает
        #           весь лишний вертикальный запас, растёт ВВЕРХ; низ поля
        #           остаётся на линии с низом «Твоя реплика» / `logs_box`;
        #   row 3 - подсказка про «—» на сером фоне вкладки: ВСЕГДА видна.
        parent.grid_rowconfigure(0, weight=0)
        parent.grid_rowconfigure(1, weight=0, minsize=PRESET_MIN_H)
        parent.grid_rowconfigure(2, weight=1, minsize=DETAILS_MIN_H)
        parent.grid_rowconfigure(3, weight=0)
        parent.grid_columnconfigure(0, weight=1)

        phead = ctk.CTkFrame(parent, fg_color="transparent", height=HEAD_H)
        phead.grid(row=0, column=0, sticky="ew")
        phead.grid_propagate(False)
        phead.grid_columnconfigure(0, weight=1)
        phead.grid_rowconfigure(0, weight=1)
        ctk.CTkLabel(phead, text=t("scene_presets"), corner_radius=6,
                     fg_color=("gray75", "gray25")).grid(
            row=0, column=0, sticky="ew", padx=PAD_TIGHT)

        panel = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        panel.grid(row=1, column=0, sticky="nsew")
        self._preset_panel = panel
        self._autohide_scrollbar(panel)

        # Селекторные строки для всех блоков с одиночным выбором.
        self._dyn_segs = {}              # block -> переключатель динамической памяти
        self._mute_rows = {}             # block -> строка с переключателем «Заглушить»
        self._mute_vars = {}
        self._mute_switches = {}
        self.block_rows = {b: self._make_selector_row(panel, b) for b in BLOCK_ORDER}

        # --- «Кто во что одет» («Диалог», «Группа»): галка + сворачиваемый список ---
        wsec = ctk.CTkFrame(panel, fg_color="transparent")
        whead = ctk.CTkFrame(wsec, fg_color="transparent")
        whead.pack(fill="x")
        self._wd_on_var = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(whead, text=t("wd_track"), variable=self._wd_on_var).pack(side="left")
        self._wd_toggle_btn = ctk.CTkButton(whead, text="", width=90,     # как «Настроить»
                                            command=self._wd_toggle)
        self._wd_toggle_btn.pack(side="right")
        # «Следить за эмоциями» - настройка emote_emotions (хранится в Settings, как
        # раньше: _build_settings_panel регистрирует эту галку в _inf_widgets), но
        # стоит здесь, рядом с одеждой: обе - скрытые запросы после реплики персонажа.
        self._emo_chk = ctk.CTkCheckBox(wsec, text=t("emo_track"))
        if not overlay.AVAILABLE:
            self._emo_chk.configure(state="disabled")      # не Windows / нет Pillow
        self._emo_chk.pack(anchor="w", pady=(PAD_TIGHT, 0))
        body = ctk.CTkFrame(wsec, fg_color="transparent")
        # по полю на каждого человека на сцене (имя - подпись над полем)
        self._wd_rows_frame = ctk.CTkFrame(body, fg_color="transparent")
        self._wd_rows_frame.pack(fill="x", pady=(PAD_TIGHT, 0))
        self._wd_rows = []                      # [(имя, рамка, поле)]
        self._wd_empty_lbl = ctk.CTkLabel(self._wd_rows_frame, text=t("wd_no_names"), anchor="w",
                                          text_color="gray")
        self._wd_suggest_btn = ctk.CTkButton(body, text=t("wd_suggest"), command=self._wd_suggest)
        self._wd_suggest_btn.pack(anchor="w", pady=(PAD_TIGHT, 0))
        ctk.CTkLabel(body, text=t("wd_help"), anchor="w", justify="left", wraplength=380,
                     text_color="gray", font=ctk.CTkFont(size=11)).pack(fill="x", pady=(PAD_TIGHT, 0))
        self._wd_body = body
        self.wardrobe_section = wsec
        self._wd_render_open()

        # --- «Группа»: лимит реплик автодиалога ---
        gsec = ctk.CTkFrame(panel, fg_color="transparent")
        grow = ctk.CTkFrame(gsec, fg_color="transparent")
        grow.pack(fill="x")
        ctk.CTkLabel(grow, text=t("group_turns_label"), anchor="w").pack(side="left")
        self._group_turns_var = tk.StringVar(
            value=str(getattr(self, "_group_turns_keep", group_chat.AUTO_TURNS_DEFAULT)))
        self._group_turns_edited = 0.0          # когда поле правили (см. _group_apply_limit)
        self._group_turns_var.trace_add(
            "write", lambda *_a: setattr(self, "_group_turns_edited", time.monotonic()))
        ctk.CTkEntry(grow, width=70, textvariable=self._group_turns_var,
                     justify="center").pack(side="right")
        ctk.CTkLabel(gsec, text=t("group_turns_help"), anchor="w", justify="left",
                     wraplength=380, text_color="gray",
                     font=ctk.CTkFont(size=11)).pack(fill="x", pady=(PAD_TIGHT, 0))
        # --- «Группа»: средняя длина реплики (ползунок, символов речи) ---
        lrow = ctk.CTkFrame(gsec, fg_color="transparent")
        lrow.pack(fill="x", pady=(PAD, 0))
        ctk.CTkLabel(lrow, text=t("group_len_label"), anchor="w").pack(side="left")
        self._group_len_val_lbl = ctk.CTkLabel(lrow, text="", anchor="e")
        self._group_len_val_lbl.pack(side="right")
        self._group_len_var = tk.IntVar(value=group_chat.REPLY_LEN_DEFAULT)
        step = 10
        self._group_len_slider = ctk.CTkSlider(
            gsec, from_=group_chat.REPLY_LEN_MIN, to=group_chat.REPLY_LEN_MAX,
            number_of_steps=(group_chat.REPLY_LEN_MAX - group_chat.REPLY_LEN_MIN) // step,
            variable=self._group_len_var, command=lambda _v: self._on_group_len())
        self._group_len_slider.pack(fill="x", pady=(PAD_TIGHT, 0))
        ctk.CTkLabel(gsec, text=t("group_len_help"), anchor="w", justify="left",
                     wraplength=380, text_color="gray",
                     font=ctk.CTkFont(size=11)).pack(fill="x", pady=(PAD_TIGHT, 0))
        self._on_group_len(save=False)
        # --- «Группа»: пауза между репликами (ползунок, секунды) ---
        drow = ctk.CTkFrame(gsec, fg_color="transparent")
        drow.pack(fill="x", pady=(PAD, 0))
        ctk.CTkLabel(drow, text=t("group_delay_label"), anchor="w").pack(side="left")
        self._group_delay_val_lbl = ctk.CTkLabel(drow, text="", anchor="e")
        self._group_delay_val_lbl.pack(side="right")
        self._group_delay_var = tk.IntVar(value=group_chat.REPLY_DELAY_DEFAULT)
        delay_slider = ctk.CTkSlider(gsec, from_=0, to=group_chat.REPLY_DELAY_MAX,
                                     number_of_steps=group_chat.REPLY_DELAY_MAX,
                                     variable=self._group_delay_var,
                                     command=lambda _v: self._on_group_delay())
        delay_slider.pack(fill="x", pady=(PAD_TIGHT, 0))
        # Колесо мыши над ползунком крутит панель, а не значение: иначе при
        # прокрутке настроек сцены ползунок, оказавшийся под курсором, менялся сам.
        for sl in (self._group_len_slider, delay_slider):
            sl._canvas.unbind("<MouseWheel>")
        ctk.CTkLabel(gsec, text=t("group_delay_help"), anchor="w", justify="left",
                     wraplength=380, text_color="gray",
                     font=ctk.CTkFont(size=11)).pack(fill="x", pady=(PAD_TIGHT, 0))
        self._on_group_delay(save=False)
        self.group_params_section = gsec

        # --- story: несколько персонажей ---
        sec = ctk.CTkFrame(panel, fg_color="transparent")
        ctk.CTkLabel(sec, text=t("story_chars_label"), anchor="w").pack(anchor="w")
        pick = ctk.CTkFrame(sec, fg_color="transparent")
        pick.pack(fill="x", pady=(PAD_TIGHT, 0))
        self.story_char_pick_var = tk.StringVar(value=NONE_CHOICE)
        self.story_char_pick_menu = ctk.CTkOptionMenu(
            pick, variable=self.story_char_pick_var, values=[NONE_CHOICE])
        ctk.CTkButton(pick, text=t("configure_btn"), width=90,
                      command=lambda: self._open_manager("character")).pack(side="right")
        ctk.CTkButton(pick, text=t("add_btn"), width=80,
                      command=self._add_story_character).pack(side="right", padx=(0, PAD_TIGHT))
        self.story_char_pick_menu.pack(side="left", fill="x", expand=True, padx=(0, PAD_TIGHT))
        self.story_chars_list = ctk.CTkFrame(sec, fg_color="transparent")
        self.story_chars_list.pack(fill="x", pady=(PAD_TIGHT, 0))
        self.story_char_section = sec

        # --- story: «Размер истории» (только меню; «Доп. детали» - ниже) ---
        sec2 = ctk.CTkFrame(panel, fg_color="transparent")
        ctk.CTkLabel(sec2, text=t("story_size_label"), anchor="w").pack(anchor="w")
        self.story_size_var = tk.StringVar(value=NONE_CHOICE)
        self.story_size_menu = ctk.CTkOptionMenu(
            sec2, variable=self.story_size_var, values=STORY_SIZE_CHOICES(),
            dynamic_resizing=False)
        self.story_size_menu.pack(fill="x", pady=(PAD_TIGHT, 0))
        # писать несколькими запросами, пока не пройдены все этапы (story_run)
        self._story_parts_var = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(sec2, text=t("story_parts"), variable=self._story_parts_var,
                        command=self._stage_refresh, checkbox_width=18,
                        checkbox_height=18).pack(anchor="w", pady=(PAD_TIGHT, 0))
        self.story_params_section = sec2

        # режим Chat: сцены и памяти нет, эта вкладка не используется
        self._chat_note = ctk.CTkLabel(
            panel, justify="left", text_color="gray", font=ctk.CTkFont(size=12),
            text=t("chat_mode_note"))

        # --- «Дополнительные детали»: row 2, резиновое поле. Растёт вверх на
        # весь лишний запас (row 2 `weight=1`), низ остаётся на линии с
        # низом «Твоя реплика» и панели Logs. `height=156` - только минимум.
        # Своё поле на каждый режим (переключается в _apply_mode_view).
        host = ctk.CTkFrame(parent, fg_color="transparent")
        host.grid(row=2, column=0, sticky="nsew", pady=(PAD, 0))
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(1, weight=1)   # поле тянется
        ctk.CTkLabel(host, text=t("extra_details_label"),
                     anchor="w").grid(row=0, column=0, sticky="w")
        self.dialogue_details_box = ctk.CTkTextbox(host, height=156, wrap="word")
        self.dialogue_details_box.grid(row=1, column=0, sticky="nsew")
        self.story_details_box = ctk.CTkTextbox(host, height=156, wrap="word")
        self.story_details_box.grid(row=1, column=0, sticky="nsew")
        self._details_host = host

        # Подсказка про «—» - на сером фоне вкладки, в самом низу; в один ряд
        # с Ctrl+Enter под чатом и пояснением под Logs/Память.
        self._left_hint = ctk.CTkLabel(
            parent, text=t("none_hint", none=NONE_CHOICE),
            font=ctk.CTkFont(size=10), text_color="gray", anchor="w",
            justify="left", wraplength=380)
        # нижний отступ меньше (у CTkTabview свой внутренний паддинг снизу),
        # чтобы низ подсказки встал на линию с Ctrl+Enter под чатом.
        self._left_hint.grid(row=3, column=0, sticky="ew", pady=(3, 2))

        # всё, что _apply_mode_view прячет/показывает (pack внутри скролла)
        self._panel_sections = (list(self.block_rows.values())
                                + [self.story_char_section,
                                   self.story_params_section,
                                   self.group_params_section,
                                   self.wardrobe_section,
                                   self._chat_note])

    def _autohide_scrollbar(self, sframe):
        """Полоса прокрутки CTkScrollableFrame видна, только когда содержимое
        реально не влезает. Проверка отложена на `after_idle` (разрывает
        синхронную рекурсию «grid полосы → <Configure> → …»), читает
        актуальный `canvas.yview()` и триггерится и прокруткой
        (`yscrollcommand`), и изменением размеров (`<Configure>`)."""
        try:
            bar = sframe._scrollbar
            canvas = sframe._parent_canvas
        except AttributeError:
            return
        st = {"pending": False}

        def _check():
            st["pending"] = False
            if not bar.winfo_exists():
                return
            try:
                lo, hi = canvas.yview()
            except Exception:
                return
            need = (float(hi) - float(lo)) < 0.999
            if need != bool(bar.winfo_ismapped()):
                bar.grid() if need else bar.grid_remove()

        def _schedule(*_a):
            if not st["pending"]:
                st["pending"] = True
                self.after_idle(_check)

        orig_set = bar.set

        def _set(lo, hi):
            orig_set(lo, hi)
            _schedule()

        canvas.configure(yscrollcommand=_set)
        sframe.bind("<Configure>", _schedule, add="+")
        canvas.bind("<Configure>", _schedule, add="+")
        sframe._autohide_recheck = _schedule   # дёргать после смены раскладки
        self.after(200, _check)

    def _make_selector_row(self, panel, block):
        row = ctk.CTkFrame(panel, fg_color="transparent")
        ctk.CTkLabel(row, text=i18n.block_title(block), anchor="w").pack(anchor="w")
        controls = ctk.CTkFrame(row, fg_color="transparent")
        controls.pack(fill="x", pady=(PAD_TIGHT, 0))
        var = tk.StringVar(value=NONE_CHOICE)
        menu = ctk.CTkOptionMenu(
            controls, variable=var, values=[NONE_CHOICE],
            command=lambda choice, b=block: self._on_select_preset(b, choice))
        # «Настроить» прижата к правому краю (в линию с краем полей ниже),
        # селектор тянется на всю оставшуюся ширину.
        ctk.CTkButton(controls, text=t("configure_btn"), width=90,
                      command=lambda b=block: self._open_manager(b)).pack(side="right")
        menu.pack(side="left", fill="x", expand=True, padx=(0, PAD_TIGHT))
        self.block_menus[block] = (menu, var)
        if BLOCK_SPECS[block].get("dynamic_memory"):
            # динамическая память персонажа: Выкл / Чтение / Обновление -
            # то же, что в форме персонажа, но под рукой на экране диалога
            drow = ctk.CTkFrame(row, fg_color="transparent")
            drow.pack(fill="x", pady=(PAD_TIGHT, 0))
            ctk.CTkLabel(drow, text="🧠", width=24).pack(side="left")
            labels = [t(f"dyn_state_{st}") for st in dynamic_memory.STATES]
            seg = ctk.CTkSegmentedButton(
                drow, values=labels, font=ctk.CTkFont(size=11),
                command=lambda v, b=block: self._on_dyn_state_pick(b, v))
            seg.pack(side="left", fill="x", expand=True)
            self._dyn_segs[block] = seg
        if block in (*CHAR_BLOCKS, "protagonist"):
            # «Группа»: временный мьют (виден только в этом режиме, см. _apply_mode_view);
            # у героя - персонажи к нему не обращаются и автодиалог не встаёт
            mrow = ctk.CTkFrame(row, fg_color="transparent")
            mvar = tk.BooleanVar(value=bool(self._group_muted.get(block)))
            sw = ctk.CTkSwitch(mrow, text=t("group_mute_hero_label" if block == "protagonist"
                                            else "group_mute_label"), variable=mvar,
                               command=lambda b=block: self._on_group_mute(b))
            sw.pack(anchor="w")
            self._mute_switches[block] = sw
            self._mute_rows[block] = mrow
            self._mute_vars[block] = mvar
        return row

    def _on_group_mute(self, block):
        """Переключатель «Заглушить»: персонаж молчит и «отсутствует» в сцене,
        герой общается с оставшимся, автодиалог недоступен."""
        want = bool(self._mute_vars[block].get())
        if block == "protagonist":
            if want and len(self._group_active_blocks()) < 2:
                self._mute_vars[block].set(False)
                messagebox.showinfo(t("group_err_title"), t("group_err_hero_needs_two"))
                return
            # цепочку не трогаем: следующая реплика уже пойдёт без обращений к герою
            # (или с напоминанием, что он вернулся)
            self._group_muted[block] = want
            self._group_mark_back(block, not want)
            self._refresh_active_label()
            if not self.generating:
                self.gen_status.configure(text=t("st_group_hero_muted") if want else "")
            return
        left = [b for b in self._group_active_blocks() if b != block]
        if want and (not left or (len(left) < 2 and self._group_muted.get("protagonist"))):
            self._mute_vars[block].set(False)
            messagebox.showinfo(t("group_err_title"), t(
                "group_err_hero_muted_char" if left else "group_err_both_muted"))
            return
        self._group_muted[block] = want
        self._group_mark_back(block, not want)
        if want and self._group_running():
            self._group["pause"] = True       # цепочка остановится после текущей реплики
        r = self._group_roster()
        self._refresh_group_to_menu()
        self._refresh_active_label()
        self._sync_group_ui()
        self._overlay_reposition()
        if want and r["active"]:
            obj = self.active.get(block)
            self.gen_status.configure(text=t(
                "st_group_muted" if r["solo"] else "st_group_muted_some",
                muted=obj.name if obj else "?", active=", ".join(r["active"])))
        elif not self.generating:
            self.gen_status.configure(text="")

    def _group_mark_back(self, block, back: bool):
        """Разглушили посреди разговора - напоминать об этом персонажам, пока к
        участнику не обратятся (см. group_chat.back_text); заглушили - забыть."""
        if back and self.history:
            # -1: реплика, которая сейчас пишется, о возвращении ещё не знает
            self._group_back[block] = -1 if self.generating else 0
        else:
            self._group_back.pop(block, None)

    def _group_back_names(self, r) -> dict:
        """{имя: счётчик} вернувшихся, кто сейчас в сцене."""
        names = {b: n for b, n, _o in r["in_scene"]}
        if not r["hero_muted"]:
            names["protagonist"] = r["hero"]
        return {names[b]: k for b, k in self._group_back.items() if b in names}

    def _group_blocks(self) -> list:
        """Слоты персонажей «Группы»: первые два - всегда, третий - если выбран."""
        return [b for b in CHAR_BLOCKS if b != "character3" or self.active.get(b) is not None]

    def _group_active_blocks(self) -> list:
        return [b for b in self._group_blocks() if not self._group_muted.get(b)]

    def _group_fix_mutes(self):
        """Состав сцены мог измениться (третьего убрали, загружено сохранение):
        заглушение не должно оставить сцену без говорящих."""
        m = self._group_muted
        if self.active.get("character3") is None:
            m["character3"] = False
        if not self._group_active_blocks():
            m.update({b: False for b in CHAR_BLOCKS})
        if len(self._group_active_blocks()) < 2:
            m["protagonist"] = False
        try:
            for b, var in self._mute_vars.items():
                if bool(var.get()) != bool(m.get(b)):
                    var.set(bool(m.get(b)))
            self._mute_switches["character3"].configure(
                state="disabled" if self.active.get("character3") is None else "normal")
        except (AttributeError, KeyError, tk.TclError):
            pass                               # окно ещё строится

    def _refresh_dyn_toggles(self):
        """Переключатели динамической памяти под выбранных персонажей."""
        for block, seg in getattr(self, "_dyn_segs", {}).items():
            obj = self.active.get(block)
            try:
                seg.configure(state="normal" if obj is not None else "disabled")
                seg.set(t(f"dyn_state_{dynamic_memory.dyn_state(obj)}"))
            except tk.TclError:
                pass

    def _on_dyn_state_pick(self, block, label):
        """Клик по переключателю: записать состояние в активный объект и в
        сохранённый пресет (только эти поля - правки формы не затираем)."""
        obj = self.active.get(block)
        if obj is None:
            return
        state = next((st for st in dynamic_memory.STATES
                      if t(f"dyn_state_{st}") == label), "off")
        for o in (obj, *[self.active.get(b) for b in CHAR_BLOCKS
                         if self.active.get(b) is not None and self.active[b].id == obj.id]):
            dynamic_memory.set_state(o, state)
        try:
            stored = next((p for p in self.store.load_characters() if p.id == obj.id), None)
            if stored is not None:
                dynamic_memory.set_state(stored, state)
                self.store.upsert_character(stored)
        except Exception as e:
            self.log_queue.put(self._fmt_log_entry("DYNAMIC MEMORY: save error", str(e)))
        self._refresh_dyn_toggles()

    # ------------------------------------------------- вкладка Settings ----
    def _build_settings_panel(self, parent):
        panel = ctk.CTkScrollableFrame(parent, label_text=t("gen_params"))
        panel.pack(fill="both", expand=True)
        WRAP = 300   # минимальная ширина переноса (узкая колонка / свёрнуто)

        # Пояснительные подписи переносятся по фактической ширине колонки:
        # на весь экран они занимают всё доступное место, при сужении - не
        # уже WRAP. Список (label, extra): extra прибавляется к базовой
        # ширине (у жирных заголовков полей чуть шире).
        self._settings_wrap = []

        intro = ctk.CTkLabel(
            panel, justify="left", anchor="w", wraplength=WRAP,
            text_color="gray", font=ctk.CTkFont(size=11),
            text=t("settings_intro"))
        intro.pack(fill="x", anchor="w", padx=PAD, pady=(PAD, PAD_TIGHT))
        self._settings_wrap.append((intro, 0))

        self._inf_widgets = {}     # attr -> (kind, widget)
        for spec in INFERENCE_FIELDS:
            if spec["attr"] == "emote_emotions":     # галка - на вкладке «Сцена», у одежды
                self._inf_widgets["emote_emotions"] = ("bool", self._emo_chk)
                continue
            lbl = ctk.CTkLabel(panel, text=i18n.inf_label(spec["attr"], spec["label"]),
                               anchor="w", justify="left", wraplength=WRAP + 20,
                               font=ctk.CTkFont(weight="bold"))
            lbl.pack(fill="x", anchor="w", padx=PAD, pady=(PAD_SEC, 0))
            self._settings_wrap.append((lbl, 20))
            kind = spec["kind"]
            if kind == "think":
                _tl = i18n.think_labels()
                w = ctk.CTkOptionMenu(panel, values=list(_tl.values()), width=170)
                w.set(_tl[None])
                w.pack(anchor="w", padx=PAD, pady=(PAD_TIGHT, 0))
            elif kind == "bool":
                # «Галерея» гасит/включает вкладки «Фото», «Эмотиконы» -
                # окна поверх интерфейса и кнопку «скрыть» вверху
                cmd = (self._sync_side_tabs
                       if spec["attr"] in ("show_gallery", "show_emotes")
                       else self._render_model_params if spec["attr"] == "use_model_params"
                       else None)
                w = ctk.CTkCheckBox(panel, text="", command=cmd)
                if spec["attr"] in ("show_emotes", "emote_emotions") and not overlay.AVAILABLE:
                    w.configure(state="disabled")      # не Windows / нет Pillow
                w.pack(anchor="w", padx=PAD, pady=(PAD_TIGHT, 0))
            elif kind == "stoplist":
                w = ctk.CTkTextbox(panel, height=64, wrap="none")
                w.pack(fill="x", padx=PAD, pady=(PAD_TIGHT, 0))
            else:
                w = ctk.CTkEntry(panel, placeholder_text=spec.get("ph", ""))
                w.pack(fill="x", padx=PAD, pady=(PAD_TIGHT, 0))
            self._inf_widgets[spec["attr"]] = (kind, w)

            help_lbl = ctk.CTkLabel(
                panel, text=i18n.inf_help(spec["attr"], spec["help"]),
                justify="left", anchor="w",
                wraplength=WRAP, text_color="gray",
                font=ctk.CTkFont(size=11))
            help_lbl.pack(fill="x", anchor="w", padx=PAD, pady=(PAD_TIGHT, 0))
            self._settings_wrap.append((help_lbl, 0))
            if spec["attr"] == "use_model_params":
                # что применяется к выбранной модели прямо сейчас
                self._model_params_lbl = ctk.CTkLabel(
                    panel, text="", justify="left", anchor="w", wraplength=WRAP,
                    text_color=("#1a7f37", "#6fdc8c"), font=ctk.CTkFont(size=11, weight="bold"))
                self._model_params_lbl.pack(fill="x", anchor="w", padx=PAD, pady=(PAD_TIGHT, 0))
                self._settings_wrap.append((self._model_params_lbl, 0))

        # Пересчёт переноса по ширине видимой области скролла.
        _canvas = panel._parent_canvas

        def _relayout_settings_wrap(_e=None):
            # отложенный after(200) может сработать уже после destroy панели
            # (пересборка под смену языка) - тихо выходим.
            try:
                if not _canvas.winfo_exists():
                    return
                w = _canvas.winfo_width()
            except tk.TclError:
                return
            if w <= 1:
                return
            base = max(WRAP, w - 2 * PAD - PAD_TIGHT)
            for lbl, extra in self._settings_wrap:
                try:
                    lbl.configure(wraplength=base + extra)
                except tk.TclError:
                    pass

        _canvas.bind("<Configure>", _relayout_settings_wrap, add="+")
        self.after(200, _relayout_settings_wrap)

        bar = ctk.CTkFrame(panel, fg_color="transparent")
        bar.pack(fill="x", padx=PAD, pady=PAD_SEC)
        ctk.CTkButton(bar, text=t("save_settings"),
                      command=self._save_inference).pack(side="left")
        ctk.CTkButton(bar, text=t("optimal_btn"), width=84,
                      command=self._optimal_inference).pack(side="left", padx=PAD_TIGHT)
        ctk.CTkButton(bar, text=t("clear_btn"), width=84, fg_color="gray30",
                      hover_color="gray40",
                      command=self._reset_inference).pack(side="left")

    def _no_model(self, model):
        return not model or model in ("...", t("no_models"), "модели не найдены",
                                      "no models found")

    def _update_model_caps(self):
        """Спросить /api/show о модели, которая сейчас отвечает (из главного
        меню или закреплённой за персонажем), и обновить бейдж reasoning."""
        model = self._model_for()
        self._caps_model = model
        if self._no_model(model):
            self._model_caps = set()
        else:
            self._model_caps = model_capabilities(model)
            self._caps_cache[model] = self._model_caps
        self._render_reasoning_badge()
        self._render_model_params()

    def _caps_of(self, model) -> set:
        """Capabilities любой модели (кэш; /api/show - только в первый раз)."""
        if self._no_model(model):
            return set()
        if model == getattr(self, "_caps_model", None):
            return self._model_caps
        cache = self._caps_cache
        if model not in cache:
            cache[model] = model_capabilities(model)
        return cache[model]

    # --- картинки в режиме «Чат» ----------------------------------------------
    CHAT_IMG_MAX_SIDE = 1024        # больше модели всё равно не нужно, а base64 растёт

    def _model_sees_images(self, model) -> bool:
        """Модель со зрением? Нет - алерт и False."""
        if "vision" in self._caps_of(model):
            return True
        messagebox.showerror(t("chat_attach_none_title"),
                             t("chat_attach_none", model=model or "-"))
        return False

    def _on_chat_attach(self):
        """«🖼 Картинка»: проверить модель, выбрать файл, уменьшить, запомнить."""
        if not self._model_sees_images(self._model_for()):
            return
        path = filedialog.askopenfilename(
            parent=self, title=t("chat_attach_pick"),
            filetypes=[(t("chat_attach_files"), "*.png *.jpg *.jpeg *.webp *.gif *.bmp")])
        if not path:
            return
        try:
            import base64, io, os
            from PIL import Image
            with Image.open(path) as im:
                im = im.convert("RGB")
                im.thumbnail((self.CHAT_IMG_MAX_SIDE, self.CHAT_IMG_MAX_SIDE))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=90)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        except Exception as e:
            messagebox.showerror(t("chat_attach_none_title"), t("chat_attach_bad", err=e))
            return
        self._chat_images.append((os.path.basename(path), b64))
        self._render_chat_images()

    def _chat_clear_images(self):
        self._chat_images = []
        self._render_chat_images()

    def _render_chat_images(self):
        names = ", ".join(n for n, _b in self._chat_images)
        self._chat_att_lbl.configure(text=t("chat_attached", names=names) if names else "")
        if names:
            self._chat_att_clear.pack(side="left", padx=(PAD_TIGHT, 0))
        else:
            self._chat_att_clear.pack_forget()

    # --- модели персонажей ---------------------------------------------------
    def _installed_models(self) -> list:
        try:
            return [m for m in self.model_menu.cget("values") if not self._no_model(m)]
        except (AttributeError, tk.TclError):
            return []

    def _char_blocks(self) -> tuple:
        """Персонажи, которые сейчас отвечают: «Диалог» - собеседник,
        «Группа» - все в сцене (кроме заглушённых); в остальных режимах - никто."""
        if self.mode_value == "dialogue":
            return ("character",)
        if self.mode_value == "group":
            return tuple(self._group_active_blocks())
        return ()

    def _char_obj(self, block):
        """Персонаж блока, если его модель/параметры сейчас в силе: режим
        «Диалог»/«Группа» и галочка «Игнорировать…» снята. Иначе None."""
        if block not in CHAR_BLOCKS or self.mode_value not in ("dialogue", "group"):
            return None
        v = getattr(self, "_ignore_char_var", None)
        if v is not None and v.get():
            return None
        return self.active.get(block)

    def _char_params_of(self, block) -> dict:
        """Свои параметры генерации персонажа (только заданные ключи)."""
        return model_params.clean_params(getattr(self._char_obj(block), "params", None))

    def _lead_block(self):
        blocks = self._char_blocks()
        return blocks[0] if blocks else None

    def _char_model_of(self, block) -> str:
        """Модель, закреплённая за персонажем блока, если она работает
        сейчас (см. _char_obj) и установлена. Иначе ""."""
        obj = self._char_obj(block)
        m = (getattr(obj, "model", "") or "").strip() if obj is not None else ""
        return m if m and m in self._installed_models() else ""

    def _model_for(self, block=None) -> str:
        """Модель для запроса: закреплённая за персонажем `block` (по
        умолчанию - первым отвечающим), иначе - из главного меню."""
        if block is None:
            block = self._lead_block()
        return self._char_model_of(block) or self.model_var.get()

    def _render_model_selector(self):
        """Меню моделей или плашка «Модель персонажа: …». Плашка - когда ВСЕ
        отвечающие персонажи работают на своих моделях (выбор в меню тогда
        ни на что не влияет); иначе меню активно."""
        box = getattr(self, "_char_model_box", None)
        if box is None:
            return
        blocks = self._char_blocks()
        own = [self._char_model_of(b) for b in blocks]
        if blocks and all(own):
            # какая именно - видно в карточке персонажа (и в Logs каждого запроса)
            text = t("char_model_one") if len(set(own)) == 1 else t("char_model_many")
            box.configure(values=[text])
            box.set(text)
            if not box.winfo_manager():
                self.model_menu.pack_forget()
                box.pack(side="left")
        elif box.winfo_manager() or not self.model_menu.winfo_manager():
            box.pack_forget()
            self.model_menu.pack(side="left")
        if self._model_for() != getattr(self, "_caps_model", None):
            self._update_model_caps()

    def _on_ignore_char_models(self):
        self._ignore_char_models = bool(self._ignore_char_var.get())
        self._render_model_selector()
        try:
            self.store.save_settings(self._collect_inference_config())
        except Exception:
            pass

    def _render_model_params(self):
        """Строка под галочкой «Рекомендованные параметры модели»: что сейчас
        применяется к выбранной модели (model_params.json)."""
        lbl = getattr(self, "_model_params_lbl", None)
        if lbl is None:
            return
        try:
            on = bool(self._inf_widgets["use_model_params"][1].get())
            model = self._model_for()
        except (KeyError, AttributeError, tk.TclError):
            return
        if self._no_model(model):
            text = ""
        elif not on:
            text = t("mp_off")
        else:
            rec = model_params.lookup(model)
            if not rec:
                text = t("mp_none")
            else:
                key = "mp_verified" if rec.get("verified") else "mp_card"
                text = t(key, params=model_params.describe(rec["params"]))
                if model_params.think_locked(model):
                    text += t("mp_think_locked")
                elif rec.get("think") is False:
                    text += t("mp_think_off")
        try:
            lbl.configure(text=text)
        except tk.TclError:
            pass

    def _on_model_selected(self, _value=None):
        """Пользователь выбрал модель в верхнем меню - обновить бейдж
        reasoning и СРАЗУ запомнить выбор на диск (не ждать «Сохранить» в
        Settings или закрытия окна), чтобы при следующем запуске активной
        осталась именно она, а не первая по алфавиту/времени пулла."""
        self._update_model_caps()
        try:
            self.store.save_settings(self._collect_inference_config())
        except Exception:
            pass

    def _render_reasoning_badge(self):
        if "thinking" in self._model_caps:
            self._reasoning_prefix.configure(text="Reasoning:")
            self._reasoning_state.configure(text="enabled")
        elif self._model_caps:
            self._reasoning_prefix.configure(text="Reasoning:")
            self._reasoning_state.configure(text="disabled")
        else:
            self._reasoning_prefix.configure(text="")
            self._reasoning_state.configure(text="")

    def _resolve_reasoning(self, want, model=None):
        """
        want (вкладка Settings): None='как у модели' / True='включить' /
        False='выключить'. Возвращает (think, nudge):
          think - что слать в chat_stream (True/False/None);
          nudge - добавлять ли в промпт просьбу рассуждать в <think>.

        Модель С capability "thinking":
          want None/True -> think=True; want False -> think=False; nudge=False.
        Модель БЕЗ capability (официальный think дал бы 400):
          want True  -> think=None, nudge=True  (наталкиваем промптом);
          want None/False -> think=None, nudge=False (не трогаем).
        Инлайновые <think>...</think> из ответа режутся всегда, отдельно.
        """
        model = model or self._model_for()
        if model_params.think_locked(model):
            return False, False              # запись модели: размышления выключены всегда
        if "thinking" in self._caps_of(model):
            return (False if want is False else True), False
        pref = model_params.think_pref(model)
        if pref is not None:
            # Ollama не отметила capability, но модель понимает think
            # (запись в model_params.json, напр. Omega-Arsenal на Gemma 4:
            # думает всегда, хотя шаблон велит не думать) - шлём явно.
            return (pref if want is None else bool(want)), False
        return (None, want is True)

    def _think_off_ok(self, model=None) -> bool:
        """Можно ли слать официальный think=False (иначе Ollama вернёт 400):
        у модели есть capability thinking или запись model_params с think."""
        model = model or self._model_for()
        return ("thinking" in self._caps_of(model)
                or model_params.think_pref(model) is not None)

    @staticmethod
    def _parse_num(text, cast):
        text = (text or "").strip()
        if not text:
            return None
        try:
            return cast(text)
        except ValueError:
            return None

    def _collect_inference_config(self, for_request: bool = False,
                                  model: str = None, block="lead") -> InferenceConfig:
        """Значения вкладки Settings. for_request=True - для запроса к модели:
        если включены «Рекомендованные параметры модели» и для выбранной
        модели есть запись в model_params.json, её ручки семплинга заменяют
        поля Settings (сами Settings не меняются). Для сохранения в
        settings.json - всегда for_request=False."""
        _tfl = i18n.think_from_label()
        kwargs = {}
        for attr, (kind, w) in self._inf_widgets.items():
            if kind == "think":
                kwargs[attr] = _tfl.get(w.get())
            elif kind == "bool":
                kwargs[attr] = bool(w.get())
            elif kind == "stoplist":
                kwargs[attr] = w.get("1.0", "end").strip()
            elif kind == "float":
                kwargs[attr] = self._parse_num(w.get(), float)
            elif kind == "int":
                kwargs[attr] = self._parse_num(w.get(), int)
            else:  # "str"
                kwargs[attr] = w.get().strip()
        kwargs["digest_prompt"] = getattr(self, "_digest_prompt", "")
        kwargs["right_panel_hidden"] = getattr(self, "_right_hidden", False)
        kwargs["left_panel_hidden"] = getattr(self, "_left_hidden", False)
        kwargs["emotes_mode"] = getattr(self, "_emotes_mode", "all")
        gv = getattr(self, "_group_turns_var", None)
        kwargs["group_turns"] = group_chat.clamp_turns(gv.get() if gv is not None else None)
        lv = getattr(self, "_group_len_var", None)
        kwargs["group_reply_len"] = group_chat.clamp_reply_len(lv.get() if lv is not None else None)
        dv = getattr(self, "_group_delay_var", None)
        kwargs["group_reply_delay"] = group_chat.clamp_reply_delay(dv.get() if dv is not None else None)
        kwargs["ui_language"] = getattr(self, "_ui_language", "ru")
        kwargs["chat_font"] = getattr(self, "_chat_fs", CHAT_FONT_DEFAULT)
        iv = getattr(self, "_ignore_char_var", None)
        kwargs["ignore_char_models"] = bool(iv.get()) if iv is not None else \
            bool(getattr(self, "_ignore_char_models", False))
        # плейсхолдеры ("...", "модели не найдены") не запоминаем - иначе
        # сохранение в момент, когда Ollama временно недоступна/список
        # моделей пуст, затёрло бы последнюю реально выбранную. В этом
        # случае просто оставляем то, что уже было запомнено раньше.
        cur_model = getattr(self, "model_var", None)
        cur_model = cur_model.get() if cur_model is not None else ""
        if self._no_model(cur_model):
            kwargs["last_model"] = getattr(self, "_last_model", "")
        else:
            kwargs["last_model"] = cur_model
            self._last_model = cur_model
        cfg = InferenceConfig(**kwargs)
        # block: чей это запрос ("lead" - первый отвечающий персонаж, None -
        # ничей: тогда своих параметров персонажа нет)
        if block == "lead":
            block = self._lead_block()
        req_model = model or self._model_for(block)
        if for_request and not self._no_model(req_model):
            cfg, _rec = model_params.apply(cfg, req_model)
        if for_request and block:
            cfg = model_params.apply_overrides(cfg, self._char_params_of(block))
        return cfg

    def _load_inference_into_widgets(self, cfg: InferenceConfig, ui_state: bool = True):
        # ui_state=False: только числовые поля Settings (кнопки «Optimal» /
        # «Очистить» не должны трогать промпт памяти и состояние панелей).
        if ui_state:
            self._digest_prompt = own_digest_prompt(cfg.digest_prompt)
            self._right_hidden = bool(cfg.right_panel_hidden)
            self._left_hidden = bool(cfg.left_panel_hidden)
            self._emotes_mode = cfg.emotes_mode
            self._ignore_char_models = bool(cfg.ignore_char_models)
            if getattr(self, "_ignore_char_var", None) is not None:
                self._ignore_char_var.set(self._ignore_char_models)
            self._group_turns_var.set(str(cfg.group_turns))
            self._group_len_var.set(group_chat.clamp_reply_len(cfg.group_reply_len))
            self._on_group_len(save=False)
            self._group_delay_var.set(group_chat.clamp_reply_delay(cfg.group_reply_delay))
            self._on_group_delay(save=False)
        _tl = i18n.think_labels()
        for attr, (kind, w) in self._inf_widgets.items():
            val = getattr(cfg, attr)
            if kind == "think":
                w.set(_tl.get(val, _tl[None]))
            elif kind == "bool":
                w.select() if val else w.deselect()
            elif kind == "stoplist":
                w.delete("1.0", "end")
                if val:
                    w.insert("1.0", val)
            else:
                w.delete(0, "end")
                if val is not None and val != "":
                    w.insert(0, str(val))
        self._render_model_params()
        # галки «Галерея»/«Эмотиконы» могли смениться программно (Optimal /
        # Очистить / загрузка настроек) - вкладки «Фото» подстроить
        if hasattr(self, "_left_seg") and hasattr(self, "_tab_logs"):
            self._sync_side_tabs()

    def _on_group_delay(self, save: bool = True):
        """Ползунок «Пауза между репликами» («Группа»): подпись и отложенное
        сохранение в settings.json. Применяется со следующей реплики."""
        try:
            raw = self._group_delay_var.get()
        except (tk.TclError, ValueError):
            raw = None
        v = group_chat.clamp_reply_delay(raw)
        if raw != v:
            self._group_delay_var.set(v)
        self._group_delay_val_lbl.configure(
            text=t("group_delay_value", n=v) if v else t("group_delay_off"))
        if not save:
            return
        job = getattr(self, "_group_delay_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass

        def _save():
            self._group_delay_job = None
            try:
                self.store.save_settings(self._collect_inference_config())
            except Exception:
                pass
        self._group_delay_job = self.after(800, _save)

    def _on_group_len(self, save: bool = True):
        """Ползунок «Средняя длина реплики» («Группа»): подпись со значением
        (шаг 10 символов) и отложенное сохранение в settings.json (не на
        каждый шаг перетаскивания). Применяется со следующей реплики."""
        try:
            raw = self._group_len_var.get()
        except (tk.TclError, ValueError):
            raw = None
        v = group_chat.clamp_reply_len(raw)
        v = int(round(v / 10.0)) * 10
        if raw != v:
            self._group_len_var.set(v)
        self._group_len_val_lbl.configure(text=t("group_len_value", n=v))
        if not save:
            return
        job = getattr(self, "_group_len_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass

        def _save():
            self._group_len_job = None
            try:
                self.store.save_settings(self._collect_inference_config())
            except Exception:
                pass
        self._group_len_job = self.after(800, _save)

    def _save_inference(self):
        self.store.save_settings(self._collect_inference_config())
        messagebox.showinfo(t("settings_saved_title"), t("settings_saved_msg"))

    def _optimal_inference(self):
        """Вернуть все поля к рекомендованным значениям."""
        self._load_inference_into_widgets(InferenceConfig.optimal(), ui_state=False)

    def _reset_inference(self):
        """Очистить все поля (модель решает всё сама)."""
        self._load_inference_into_widgets(InferenceConfig(), ui_state=False)

    def _apply_mode_view(self, mode):
        """Показать нужный набор секций левой панели под текущий режим."""
        for w in self._panel_sections:
            w.pack_forget()
        if mode == "dialogue":
            rows = [self.block_rows["protagonist"], self.block_rows["character"],
                    self.block_rows["environment"], self.block_rows["scenario"],
                    self.block_rows["system_config"], self.wardrobe_section]
        elif mode == "group":
            rows = [self.block_rows["protagonist"], self.block_rows["character"],
                    self.block_rows["character2"], self.block_rows["character3"],
                    self.block_rows["environment"], self.block_rows["scenario"],
                    self.block_rows["system_config"], self.wardrobe_section,
                    self.group_params_section]
        elif mode == "story":
            rows = [self.block_rows["protagonist"], self.story_char_section,
                    self.block_rows["scenario"], self.block_rows["system_config"],
                    self.story_params_section]
        else:  # chat - сцена не используется
            rows = [self._chat_note]
        for w in rows:
            w.pack(fill="x", padx=PAD, pady=PAD_TIGHT)
        for blk, mrow in self._mute_rows.items():      # мьют - только в «Группе»
            if mode == "group":
                mrow.pack(fill="x", pady=(PAD_TIGHT, 0))
            else:
                mrow.pack_forget()

        # «Дополнительные детали» под скроллом: своё поле на режим; в chat
        # блок и подсказка про «—» не нужны.
        if mode == "chat":
            self._details_host.grid_remove()
            self._left_hint.grid_remove()
        else:
            self._details_host.grid()
            self._left_hint.grid()
            self.dialogue_details_box.grid_remove()
            self.story_details_box.grid_remove()
            (self.story_details_box if mode == "story"
             else self.dialogue_details_box).grid()     # «Группа» делит поле с «Диалогом»

        # Память - только диалог. В story/chat кнопку вкладки «Память»
        # прячем (дайджест не генерируется и к запросу не цепляется); сам
        # фрейм вкладки жив, содержимое не пересобирается.
        # В режиме Chat левую колонку сразу показываем на «Настройки».
        if mode == "chat":
            try:
                self._set_tab(self._left_tabs, self._tab_settings)
            except Exception:
                pass
        # «Память» и «Фото» - только диалог (остальные режимы - прячем
        # кнопки вкладок; фреймы живы, ничего не пересобирается), «Фото»
        # ещё и неактивна при выключенной настройке: см. _sync_side_tabs.
        self._sync_side_tabs()

        rc = getattr(self._preset_panel, "_autohide_recheck", None)
        if rc:
            rc()
        self._refresh_active_label()

    # --------------------------------------------- story: несколько персонажей ----
    def _refresh_story_char_pick(self):
        names = [p.name for p in self._load_block_presets("character") if p.name]
        values = [NONE_CHOICE] + names
        self.story_char_pick_menu.configure(values=values)
        if self.story_char_pick_var.get() not in values:
            self.story_char_pick_var.set(values[0])

    def _add_story_character(self):
        name = self.story_char_pick_var.get()
        if not name or name == NONE_CHOICE:
            return
        obj = next((p for p in self._load_block_presets("character")
                    if p.name == name), None)
        if obj is None or any(c.id == obj.id for c in self.story_characters):
            return
        self.story_characters.append(obj)
        self._render_story_characters()
        self._refresh_active_label()

    def _remove_story_character(self, char_id):
        self.story_characters = [c for c in self.story_characters if c.id != char_id]
        self._render_story_characters()
        self._refresh_active_label()

    def _render_story_characters(self):
        for w in self.story_chars_list.winfo_children():
            w.destroy()
        if not self.story_characters:
            ctk.CTkLabel(self.story_chars_list, text=t("no_chars"),
                         font=ctk.CTkFont(size=11), text_color="gray").pack(anchor="w")
            return
        for c in self.story_characters:
            r = ctk.CTkFrame(self.story_chars_list, fg_color="transparent")
            r.pack(fill="x", pady=(PAD_TIGHT, 0))
            ctk.CTkButton(r, text="✕", width=26, fg_color="#a33333",
                          hover_color="#c44444",
                          command=lambda cid=c.id: self._remove_story_character(cid)
                          ).pack(side="left")
            ctk.CTkLabel(r, text=c.name or t("unnamed"), anchor="w").pack(
                side="left", padx=(PAD_TIGHT, 0))
        rc = getattr(getattr(self, "_preset_panel", None), "_autohide_recheck", None)
        if rc:
            rc()

    _MODES = ["dialogue", "group", "story", "chat"]

    def _build_chat_panel(self, parent):
        # Центр - тоже CTkTabview (как боковые панели -> одинаковый хром и
        # выравнивание), но его таб-бар = ПЕРЕКЛЮЧАТЕЛЬ РЕЖИМОВ: клик по
        # вкладке зовёт _on_mode_change. Содержимое (chat_box + поля ввода)
        # построено ОДИН раз как ребёнок самого CTkTabview и лежит поверх
        # (пустых) вкладок в том же ряду - не пересоздаётся при смене режима.
        col = ctk.CTkFrame(parent, fg_color="transparent")
        col.grid(row=0, column=1, sticky="nsew", padx=PAD_TIGHT)
        col.grid_rowconfigure(0, weight=1)
        col.grid_columnconfigure(0, weight=1)

        self._chat_tabs = ctk.CTkTabview(col, width=390,
                                         command=self._on_chat_tab_switch)
        self._chat_tabs.grid(row=0, column=0, sticky="nsew")
        _ml = MODE_LABELS()
        for m in self._MODES:
            self._chat_tabs.add(_ml[m])
        self._chat_tabs.set(_ml[self.mode_value])

        body = ctk.CTkFrame(self._chat_tabs, fg_color="transparent")
        # тот же ряд и тот же внутренний отступ (corner_radius), что CTkTabview
        # даёт своим фреймам-вкладкам -> контент ровно на их месте.
        _cr = self._chat_tabs.cget("corner_radius")
        body.grid(row=3, column=0, sticky="nsew", padx=_cr, pady=_cr)
        body.grid_rowconfigure(1, weight=1)          # 0 - шапка HEAD_H, 1 - чат, 2 - ввод
        body.grid_columnconfigure(0, weight=1)
        self._chat_body = body

        # Ряд HEAD_H - как «Пресеты сцены» слева и тулбар Logs справа. Внутри -
        # плашка с однострочной подсказкой по текущему режиму (текст ставит
        # _apply_input_mode из MODE_HINTS).
        mh = ctk.CTkFrame(body, fg_color="transparent", height=HEAD_H)
        mh.grid(row=0, column=0, sticky="ew")
        mh.grid_propagate(False)
        mh.grid_columnconfigure(0, weight=1)
        mh.grid_rowconfigure(0, weight=1)
        self._mode_hint = ctk.CTkLabel(
            mh, text="", corner_radius=6, fg_color=("gray75", "gray25"),
            font=ctk.CTkFont(size=12))
        self._mode_hint.grid(row=0, column=0, sticky="ew", padx=PAD_TIGHT)
        # размер шрифта чата и полей ввода (ещё Ctrl + колесо / + / − / 0)
        for i, (txt, step) in enumerate((("A−", -1), ("A+", 1))):
            ctk.CTkButton(mh, text=txt, width=34, height=26, fg_color="gray30", hover_color="gray40",
                          command=lambda d=step: self._chat_zoom(d)).grid(
                row=0, column=1 + i, padx=(0, PAD_TIGHT))
        self._chat_font = ctk.CTkFont(size=self._chat_fs)

        self.chat_box = ctk.CTkTextbox(body, wrap="word", state="disabled", font=self._chat_font)
        self.chat_box.grid(row=1, column=0, sticky="nsew", pady=(0, PAD))
        # Строки действий/чувств - курсивом + приглушённым цветом.
        # CTkTextbox.tag_config запрещает font=, поэтому работаем с
        # внутренним tkinter.Text напрямую. Если не вышло - _action_tag=None
        # и действия оборачиваются в *звёздочки* (см. _action_piece).
        self._action_tag = None
        try:
            tb = self.chat_box._textbox
            base = tkfont.Font(font=tb.cget("font"))
            self._chat_italic = tkfont.Font(family=base.actual("family"),
                                            size=base.actual("size"),
                                            slant="italic")
            tb.tag_configure("action", font=self._chat_italic,
                             foreground="#9aa4b0")
            self._action_tag = "action"
        except Exception:
            self._action_tag = None
        # Имя говорящего («Группа»): «Имя → Кому» жирным и цветом.
        self._speaker_tag = None
        try:
            tb = self.chat_box._textbox
            base_b = tkfont.Font(font=tb.cget("font"))
            self._chat_bold = tkfont.Font(family=base_b.actual("family"),
                                          size=base_b.actual("size"), weight="bold")
            tb.tag_configure("speaker", font=self._chat_bold, foreground="#7fb3ff")
            self._speaker_tag = "speaker"
        except Exception:
            self._speaker_tag = None
        # Поля абзаца для хода с аватаркой: первая строка начинается с самой
        # аватарки (уже с зазором справа), все остальные строки хода - и
        # перенесённые, и после \n - сдвинуты ровно на её ширину, так что
        # текст реплики идёт ровной колонкой правее фото. Размер аватарки -
        # от высоты строки шрифта чата (масштаб экрана учтён сам).
        self._avatar_px = 0
        self._avatar_gap = 0
        try:
            ls = tkfont.Font(font=self.chat_box._textbox.cget("font")).metrics("linespace")
            self._avatar_px = max(28, int(ls * AVATAR_LINES))
            self._avatar_gap = max(6, ls // 3)
            w = self._avatar_px + self._avatar_gap
            tb = self.chat_box._textbox
            tb.tag_configure("hang1", lmargin1=0, lmargin2=w)
            tb.tag_configure("hang", lmargin1=w, lmargin2=w)
        except Exception:
            self._avatar_px = 0

        form = ctk.CTkFrame(body, fg_color="transparent")
        # нижний отступ = как у боковых подсказок (`pady=(3, 2)`), чтобы низ
        # `_dlg_hint` / `reply_box` совпал с `_left_hint` / `logs_box`.
        form.grid(row=2, column=0, sticky="ew", pady=(0, 2))
        form.grid_columnconfigure(0, weight=1)

        # Колонки ввода тянутся по высоте колонки кнопок (row 0), нижнее поле
        # каждого режима забирает разницу -> его низ совпадает с низом
        # «Экспорт…». Подсказка Ctrl+Enter вынесена под обе колонки (row 1).

        # --- ввод для режима dialogue: действие + реплика ---
        self._dlg_input = ctk.CTkFrame(form, fg_color="transparent")
        self._dlg_input.grid(row=0, column=0, sticky="nsew")
        self._dlg_input.grid_columnconfigure(0, weight=1)
        self._dlg_input.grid_rowconfigure(3, weight=1)   # «реплика» тянется вниз
        hdr = ctk.CTkFrame(self._dlg_input, fg_color="transparent", height=28)
        hdr.grid(row=0, column=0, sticky="ew")
        self._dlg_action_lbl = ctk.CTkLabel(hdr, text=t("dlg_action_label"), anchor="w")
        self._dlg_action_lbl.pack(side="left")
        # «Группа»: кому адресована реплика героя (в «Диалоге» скрыто). Стоит в
        # правом верхнем углу всей формы - над колонкой кнопок, на одной линии с
        # подписью «Действие героя» (28 px - высота строки подписи, как у pady кнопок).
        # Ширина списка = ширине колонки кнопок (124): левый край ровно над кнопками,
        # подпись «Кому:» - левее, над полем ввода.
        self._group_to_wrap = ctk.CTkFrame(form, fg_color="transparent", width=214, height=28)
        self._group_to_wrap.pack_propagate(False)
        to_inner = ctk.CTkFrame(self._group_to_wrap, fg_color="transparent")
        to_inner.pack(side="right")               # содержимое прижато к правому краю формы
        ctk.CTkLabel(to_inner, text=t("group_to_label")).pack(
            side="left", padx=(0, PAD_TIGHT))
        self._group_to_var = tk.StringVar(value="")
        self._group_to_menu = ctk.CTkOptionMenu(
            to_inner, variable=self._group_to_var, values=[t("group_to_all")],
            width=124, height=24, dynamic_resizing=False)
        self._group_to_menu.pack(side="left")
        self.act_box = ctk.CTkTextbox(self._dlg_input, height=52, wrap="word", font=self._chat_font)
        self.act_box.grid(row=1, column=0, sticky="ew")
        ctk.CTkLabel(self._dlg_input, text=t("dlg_reply_label"),
                     anchor="w").grid(row=2, column=0, sticky="w", pady=(PAD, 0))
        self.reply_box = ctk.CTkTextbox(self._dlg_input, height=48, wrap="word", font=self._chat_font)
        self.reply_box.grid(row=3, column=0, sticky="nsew")

        # --- ввод для режима story: свободные указания / правки ---
        self._story_input = ctk.CTkFrame(form, fg_color="transparent")
        self._story_input.grid(row=0, column=0, sticky="nsew")
        self._story_input.grid_columnconfigure(0, weight=1)
        self._story_input.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(self._story_input, text=t("story_input_label"),
                     anchor="w").grid(row=0, column=0, sticky="w")
        self.story_input = ctk.CTkTextbox(self._story_input, height=48, wrap="word", font=self._chat_font)
        self.story_input.grid(row=1, column=0, sticky="nsew")

        # --- ввод для режима chat: просто сообщение ---
        self._chat_input = ctk.CTkFrame(form, fg_color="transparent")
        self._chat_input.grid(row=0, column=0, sticky="nsew")
        self._chat_input.grid_columnconfigure(0, weight=1)
        self._chat_input.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(self._chat_input, text=t("chat_msg_label"),
                     anchor="w").grid(row=0, column=0, sticky="w")
        self.chat_msg_box = ctk.CTkTextbox(self._chat_input, height=48, wrap="word", font=self._chat_font)
        self.chat_msg_box.grid(row=1, column=0, sticky="nsew")
        # картинки к следующему сообщению: [(имя файла, base64)]
        self._chat_images = []
        arow = ctk.CTkFrame(self._chat_input, fg_color="transparent")
        arow.grid(row=2, column=0, sticky="ew", pady=(PAD_TIGHT, 0))
        ctk.CTkButton(arow, text=t("chat_attach_btn"), width=110, height=24,
                      command=self._on_chat_attach).pack(side="left")
        self._chat_att_lbl = ctk.CTkLabel(arow, text="", anchor="w",
                                          font=ctk.CTkFont(size=11))
        self._chat_att_lbl.pack(side="left", padx=(PAD, 0))
        self._chat_att_clear = ctk.CTkButton(arow, text=t("chat_attach_clear"), width=24,
                                             height=24, fg_color="transparent",
                                             command=self._chat_clear_images)

        # Подсказка Ctrl+Enter - под колонками ввода и кнопок, во всю ширину.
        hint_kw = dict(anchor="w", justify="left", wraplength=560,
                       font=ctk.CTkFont(size=10), text_color="gray")
        self._dlg_hint = ctk.CTkLabel(form, text=t("hint_send_dialogue"), **hint_kw)
        self._group_hint = ctk.CTkLabel(form, text=t("hint_send_group"), **hint_kw)
        self._story_hint = ctk.CTkLabel(form, text=t("hint_send_story"), **hint_kw)
        self._chat_hint = ctk.CTkLabel(form, text=t("hint_send_chat"), **hint_kw)
        for h in (self._dlg_hint, self._group_hint, self._story_hint, self._chat_hint):
            h.grid(row=1, column=0, columnspan=2, sticky="w", pady=(3, 0))
            h.grid_remove()

        btns = ctk.CTkFrame(form, fg_color="transparent")
        # pady=(28, 0) - НЕ из общей шкалы: опускает колонку на высоту подписи
        # над первым полем, чтобы «Отправить» встала ровно на его верхний край.
        btns.grid(row=0, column=1, sticky="n", padx=(PAD, 0), pady=(28, 0))
        self.send_btn = ctk.CTkButton(btns, text=t("send"), width=124,
                                      command=self._on_send)
        self.send_btn.pack(fill="x")
        self.stop_btn = ctk.CTkButton(btns, text=t("stop"), width=124,
                                      fg_color="#a33333", hover_color="#c44444",
                                      state="disabled", command=self._on_stop)
        self.stop_btn.pack(fill="x", pady=(PAD_TIGHT, 0))
        # «Группа»: автодиалог (▶ Авто / ⏸ Пауза) и одна реплика (⏭ Шаг) -
        # одной строкой, видна только в этом режиме
        self._group_btns = ctk.CTkFrame(btns, fg_color="transparent")
        self._group_auto_btn = ctk.CTkButton(
            self._group_btns, text=t("group_auto_btn"), width=62,
            command=self._on_group_auto)
        self._group_auto_btn.pack(side="left")
        self._group_step_btn = ctk.CTkButton(
            self._group_btns, text=t("group_step_btn"), width=58,
            fg_color="gray30", hover_color="gray40", command=self._on_group_step)
        self._group_step_btn.pack(side="left", padx=(PAD_TIGHT, 0))
        self.clear_btn = ctk.CTkButton(btns, text=t("clear_btn"), width=124,
                                       command=self._on_clear)
        self.clear_btn.pack(fill="x", pady=(PAD_TIGHT, 0))
        # «Очистить всё»: чат + память + панель Logs (см. _on_clear_all).
        self._clear_all_btn = ctk.CTkButton(btns, text=t("clear_all"), width=124,
                                            fg_color="#8a3a3a", hover_color="#a34a4a",
                                            command=self._on_clear_all)
        self._clear_all_btn.pack(fill="x", pady=(PAD_TIGHT, 0))
        self.export_btn = ctk.CTkButton(btns, text=t("export"), width=124,
                                        fg_color="gray30", hover_color="gray40",
                                        command=self._export_conversation)
        self.export_btn.pack(fill="x", pady=(PAD_TIGHT, 0))
        self.sessions_btn = ctk.CTkButton(btns, text=t("sessions_btn"), width=124,
                                          fg_color="gray30", hover_color="gray40",
                                          command=self._open_sessions)
        self.sessions_btn.pack(fill="x", pady=(PAD_TIGHT, 0))

        for w in (self.act_box, self.reply_box, self.story_input, self.chat_msg_box):
            w.bind("<Control-Return>", lambda e: self._on_send() or "break")
        for w in (self.chat_box, self.act_box, self.reply_box, self.story_input, self.chat_msg_box):
            w.bind("<Control-MouseWheel>",
                   lambda e: self._chat_zoom(1 if e.delta > 0 else -1) or "break")
        for seq, d in (("equal", 1), ("plus", 1), ("KP_Add", 1), ("minus", -1),
                       ("KP_Subtract", -1), ("0", 0), ("KP_0", 0)):
            self.bind(f"<Control-Key-{seq}>", lambda e, d=d: self._chat_zoom(d) or "break")
        self._chat_zoom(None)

        self._chat_body.tkraise()   # контент поверх (пустых) фреймов вкладок
        self._apply_input_mode(self.mode_value)

    def _chat_zoom(self, step):
        """Шрифт чата: +1 / −1, 0 - обычный, None - только применить текущий."""
        if step is not None:
            fs = clamp_chat_font(CHAT_FONT_DEFAULT if step == 0 else self._chat_fs + step)
            if fs == self._chat_fs:
                return
            self._chat_fs = fs
            self._chat_font.configure(size=fs)
            job = getattr(self, "_chat_zoom_job", None)
            if job:
                self.after_cancel(job)

            def _save():
                self._chat_zoom_job = None
                try:
                    self.store.save_settings(self._collect_inference_config())
                except Exception:
                    pass
            self._chat_zoom_job = self.after(800, _save)
        # курсив действий и жирные имена - свои шрифты тегов, их меняем следом
        try:
            size = tkfont.Font(font=self.chat_box._textbox.cget("font")).actual("size")
            for f in (self._chat_italic, self._chat_bold):
                f.configure(size=size)
        except Exception:
            pass
        k = self._chat_fs / CHAT_FONT_DEFAULT          # поля ввода - те же две строки
        for w, h in ((self.act_box, 52), (self.reply_box, 48), (self.story_input, 48),
                     (self.chat_msg_box, 48)):
            w.configure(height=max(h, round(h * k)))

    def _on_chat_tab_switch(self):
        """Клик по вкладке центрального таб-бара = смена режима работы."""
        self._chat_body.tkraise()   # вернуть контент поверх только что перегриженного фрейма вкладки
        self._on_mode_change(MODE_FROM_LABEL()[self._chat_tabs.get()])

    def _apply_input_mode(self, mode):
        parts = {"dialogue": (self._dlg_input, self._dlg_hint),
                 "group": (self._dlg_input, self._group_hint),
                 "story": (self._story_input, self._story_hint),
                 "chat": (self._chat_input, self._chat_hint)}
        for frame, hint in parts.values():
            frame.grid_remove()
            hint.grid_remove()
        frame, hint = parts.get(mode, parts["dialogue"])
        frame.grid()
        hint.grid()
        # элементы только режима «Группа»: адресат и кнопки автодиалога
        self._dlg_action_lbl.configure(
            text=t("group_action_label" if mode == "group" else "dlg_action_label"))
        if mode == "group":
            self._group_to_wrap.grid(row=0, column=0, columnspan=2, sticky="ne")
            self._group_to_wrap.lift()
            self._group_btns.pack(fill="x", pady=(PAD_TIGHT, 0), before=self.clear_btn)
        else:
            self._group_to_wrap.grid_remove()
            self._group_btns.pack_forget()
        self._sync_group_ui()
        self._mode_hint.configure(text=MODE_HINTS().get(mode, ""))

    def _read_input(self):
        return (self.act_box.get("1.0", "end").strip(),
                self.reply_box.get("1.0", "end").strip())

    def _clear_input(self):
        self.act_box.delete("1.0", "end")
        self.reply_box.delete("1.0", "end")

    def _build_logs_panel(self, parent):
        # Зеркало левой колонки: обёртка `_right_col` + `CTkTabview` с
        # вкладками Logs / Память (тот же вид, что «Сцена / Settings»
        # слева). Кнопка «свернуть» «›» - в правом верхнем углу, зеркально
        # «‹» слева. У каждой вкладки свой контент: тулбар + текстбокс +
        # серая подсказка внизу.
        self._right_col = ctk.CTkFrame(parent, fg_color="transparent")
        self._right_col.grid(row=0, column=2, sticky="nsew", padx=(PAD, 0))
        self._right_col.grid_rowconfigure(0, weight=1)
        self._right_col.grid_columnconfigure(0, weight=1)

        self._tab_logs = t("tab_logs")
        self._tab_memory = t("tab_memory")
        self._right_tabs = ctk.CTkTabview(self._right_col, width=390,
                                          command=self._on_right_tab)
        self._right_tabs.grid(row=0, column=0, sticky="nsew")
        self._right_tabs.add(self._tab_logs)
        self._right_tabs.add(self._tab_memory)
        self._right_tabs.add(self._tab_photo)
        self._right_tab = self._right_tabs._segmented_button   # для configure(values=)
        self._build_logs_tab(self._right_tabs.tab(self._tab_logs))
        self._build_memory_tab(self._right_tabs.tab(self._tab_memory))
        self._build_photo_tab(self._right_tabs.tab(self._tab_photo), "character")

        # «свернуть» - оверлеем в правом верхнем углу колонки, зеркально
        # левой кнопке; place() не занимает ячейку сетки.
        self._right_collapse_btn = ctk.CTkButton(
            self._right_col, text="›", width=28, height=26, fg_color="gray30",
            hover_color="gray40", command=self._toggle_right_panel)
        self._right_collapse_btn.place(relx=1.0, x=0, y=10, anchor="ne")

        # Узкая полоска «развернуть», видна только когда панель свёрнута.
        strip = ctk.CTkFrame(parent, width=26)
        strip.grid(row=0, column=2, sticky="ns", padx=(PAD, 0))
        strip.grid_propagate(False)
        ctk.CTkButton(strip, text="‹\n" + "\n".join(t("tab_logs_short")), width=20,
                      fg_color="gray25", hover_color="gray35",
                      command=self._toggle_right_panel).pack(
            fill="both", expand=True, padx=PAD_TIGHT // 2, pady=PAD_TIGHT // 2)
        strip.grid_remove()
        self._right_reopen = strip

        self._on_right_tab()

    def _build_logs_tab(self, tab):
        tab.grid_rowconfigure(1, weight=1)
        tab.grid_columnconfigure(0, weight=1)
        bar = ctk.CTkFrame(tab, fg_color="transparent", height=HEAD_H)
        bar.grid(row=0, column=0, sticky="ew")
        bar.grid_propagate(False)
        bar.grid_columnconfigure(0, weight=1)
        bar.grid_rowconfigure(0, weight=1)
        inner = ctk.CTkFrame(bar, fg_color="transparent")
        inner.grid(row=0, column=0)   # группа кнопок по центру тулбара
        self._logs_clear_btn = ctk.CTkButton(inner, text=t("clear_btn"), width=90,
                                             command=self._clear_logs)
        self._logs_clear_btn.pack(side="left")
        self._logs_export_btn = ctk.CTkButton(
            inner, text=t("export"), width=96, fg_color="gray30",
            hover_color="gray40", command=self._export_logs)
        self._logs_export_btn.pack(side="left", padx=(PAD_TIGHT, 0))
        self.logs_box = ctk.CTkTextbox(
            tab, wrap="none", state="disabled",
            font=ctk.CTkFont(family="Consolas", size=11))
        self.logs_box.grid(row=1, column=0, sticky="nsew")
        ctk.CTkLabel(
            tab, anchor="w", justify="left", wraplength=440,
            font=ctk.CTkFont(size=10), text_color="gray",
            text=t("logs_hint")).grid(row=2, column=0, sticky="w", pady=(3, 2))

    def _build_memory_tab(self, tab):
        tab.grid_rowconfigure(1, weight=1)
        tab.grid_columnconfigure(0, weight=1)
        bar = ctk.CTkFrame(tab, fg_color="transparent", height=HEAD_H)
        bar.grid(row=0, column=0, sticky="ew")
        bar.grid_propagate(False)
        bar.grid_columnconfigure(0, weight=1)
        bar.grid_rowconfigure(0, weight=1)
        inner = ctk.CTkFrame(bar, fg_color="transparent")
        inner.grid(row=0, column=0)   # группа кнопок по центру тулбара
        self._mem_prompt_btn = ctk.CTkButton(inner, text=t("mem_prompt_btn"), width=116,
                                             command=self._edit_digest_prompt)
        self._mem_rebuild_btn = ctk.CTkButton(inner, text=t("mem_rebuild_btn"), width=100,
                                              command=self._rebuild_digest)
        self._mem_apply_btn = ctk.CTkButton(inner, text=t("mem_apply_btn"), width=90,
                                            command=self._apply_digest_edit)
        self._mem_export_btn = ctk.CTkButton(
            inner, text=t("export"), width=90, fg_color="gray30",
            hover_color="gray40", command=self._export_memory)
        self._mem_prompt_btn.pack(side="left")
        self._mem_rebuild_btn.pack(side="left", padx=(PAD_TIGHT, 0))
        self._mem_apply_btn.pack(side="left", padx=(PAD_TIGHT, 0))
        self._mem_export_btn.pack(side="left", padx=(PAD_TIGHT, 0))
        self.memory_box = ctk.CTkTextbox(tab, wrap="word", font=ctk.CTkFont(size=12))
        self.memory_box.grid(row=1, column=0, sticky="nsew")
        ctk.CTkLabel(
            tab, anchor="w", justify="left", wraplength=440,
            font=ctk.CTkFont(size=10), text_color="gray",
            text=t("memory_hint")).grid(row=2, column=0, sticky="w", pady=(3, 2))

    def _on_right_tab(self, *_):
        """Вызывается CTkTabview при клике по вкладке (и вручную)."""
        if self._right_tabs.get() == self._tab_memory:
            self._refresh_memory_box()
        self._refresh_photo_panels()

    def _on_left_tab(self, *_):
        self._refresh_photo_panels()

    # ------------------------------------- фото персонажа: три вида (диалог) ----
    # У персонажа и главного героя (форма пресета) - три НЕЗАВИСИМЫХ вида
    # фото, каждый включается своей галкой в Settings:
    #   АВАТАР    (`photo`)   - одно фото, рисуется в чате рядом с репликами;
    #   ГАЛЕРЕЯ   (`gallery`) - несколько фото, ТОЛЬКО вкладка «Фото»
    #                           (слева - герой, справа - собеседник), стрелками
    #                           можно листать;
    #   ЭМОТИКОНЫ (`emotes`)  - PNG-силуэты на прозрачном фоне, ТОЛЬКО поверх
    #                           интерфейса (overlay.py), на каждый ответ в чате
    #                           сменяются по кругу, вручную - нельзя.
    # В промпт модели ничего из этого не попадает.
    PHOTO_CAPTION_H = 30
    EMOTE_MAX_UP = 1.25         # эмотикон не растягиваем больше чем на 25 %

    _SIDES = {"left": ("protagonist", "_left_tabs", "_left_col"),
              "right": ("character", "_right_tabs", "_right_col")}

    def _dlg_like(self) -> bool:
        """Режимы с боковыми вкладками «Память»/«Фото» и эмотиконами."""
        return self.mode_value in ("dialogue", "group")

    def _side_owner(self, panel_block):
        """Чей пресет показывает панель/окно стороны. Обычно: слева герой,
        справа персонаж. В «Группе» героя-наблюдателя не показываем: слева
        первый персонаж, справа второй или третий - кто говорил последним."""
        if self.mode_value == "group":
            return {"protagonist": "character",
                    "character": self._group_right_block()}.get(panel_block, panel_block)
        return panel_block

    def _group_right_block(self):
        shown = [b for b in self._group_active_blocks() if b != "character"]
        if self._group_right in shown:
            return self._group_right
        return shown[0] if shown else "character2"

    def _owner_side(self, owner):
        """Сторона экрана для эмотикона владельца (None - не показывается)."""
        if self.mode_value == "group":
            return {"character": "left", self._group_right_block(): "right"}.get(owner)
        return "left" if owner == "protagonist" else "right"

    def _set_tab(self, tabs, name):
        """Программно выбрать вкладку CTkTabview. Его set() через 100 мс
        отложенно «забывает» все вкладки, кроме названной, - если рядом (в
        пределах 100 мс) был другой set(), выбранная вкладка пропадала
        (пустая панель). Поэтому после отложенных «забываний» текущую
        вкладку ещё раз выкладываем на место (идемпотентно)."""
        if tabs.get() != name:
            tabs.set(name)

        def _reassert():
            try:
                if tabs.winfo_exists() and tabs.get() in tabs._tab_dict:
                    tabs._set_grid_current_tab()
                    self._refresh_photo_panels()
            except tk.TclError:
                pass
        self.after(110, _reassert)          # сразу после отложенных «забываний» (100 мс)

    def _setting_on(self, attr) -> bool:
        w = self._inf_widgets.get(attr) if hasattr(self, "_inf_widgets") else None
        return bool(w is not None and w[1].get())

    def _avatars_on(self) -> bool:
        return bool(photos.AVAILABLE and self._setting_on("show_avatars"))

    def _gallery_on(self) -> bool:
        return bool(photos.AVAILABLE and self._setting_on("show_gallery"))

    def _emotes_on(self) -> bool:
        """Эмотиконы сейчас должны быть на экране: галка, Windows, диалог и
        режим кнопки вверху не «скрыты»."""
        return bool(overlay.AVAILABLE and self._setting_on("show_emotes")
                    and self._dlg_like()
                    and getattr(self, "_emotes_mode", "all") != "hidden")

    def _owner_files(self, block, kind):
        """Имена файлов вида kind ('gallery'/'emotes') активного пресета блока."""
        return list(getattr(self.active.get(block), kind, []) or [])

    # ---- ГАЛЕРЕЯ: вкладки «Фото» ----
    # Фото вписывается в панель целиком, а прозрачный PNG просто сливается с
    # цветом панели: Tk складывает альфа-канал картинки с фоном виджета.
    def _build_photo_tab(self, tab, block):
        # place(), а не grid/pack: размер картинки не должен влиять на
        # геометрию колонки (иначе большое фото расталкивало бы панели).
        img = ctk.CTkLabel(tab, text="", fg_color="transparent", justify="center",
                           wraplength=330, text_color="gray")
        img.place(relx=0.5, rely=0.5, anchor="center")
        cap = ctk.CTkLabel(tab, text="", fg_color="transparent", text_color="gray",
                           font=ctk.CTkFont(size=12))
        cap.place(relx=0.5, rely=1.0, anchor="s", y=-PAD_TIGHT)
        prev_b = ctk.CTkButton(tab, text="‹", width=38, height=30,
                               fg_color="gray30", hover_color="gray40",
                               command=lambda b=block: self._gallery_step(b, -1))
        next_b = ctk.CTkButton(tab, text="›", width=38, height=30,
                               fg_color="gray30", hover_color="gray40",
                               command=lambda b=block: self._gallery_step(b, +1))
        del_b = ctk.CTkButton(tab, text=t("gallery_del_btn"), width=34, height=30,
                              fg_color="gray30", hover_color="#8a2d2d",
                              command=lambda b=block: self._gallery_delete(b))
        del_all_b = ctk.CTkButton(tab, text=t("gallery_del_all_btn"), width=60, height=30,
                                  fg_color="gray30", hover_color="#8a2d2d",
                                  command=lambda b=block: self._gallery_delete(b, all_=True))
        self._photo_panels[block] = {"tab": tab, "img": img, "cap": cap,
                                     "prev": prev_b, "next": next_b,
                                     "del": del_b, "del_all": del_all_b,
                                     "ctk": None, "job": None, "key": None}
        tab.bind("<Configure>", lambda _e, b=block: self._schedule_photo_panel(b))

    def _gallery_step(self, block, delta):
        n = len(self._owner_files(self._side_owner(block), "gallery"))
        if n > 1:
            self._gallery_idx[block] = (self._gallery_idx.get(block, 0) + delta) % n
            self._schedule_photo_panel(block)

    def _schedule_photo_panel(self, block):
        """Перерисовать панель чуть позже (одним разом на пачку Configure при
        изменении размера окна)."""
        p = self._photo_panels.get(block)
        if not p:
            return
        if p["job"] is not None:
            try:
                self.after_cancel(p["job"])
            except Exception:
                pass
        p["job"] = self.after(40, lambda b=block: self._render_photo_panel(b))

    def _refresh_photo_panels(self):
        """Выбранный пресет/фото/настройки сменились: обновить галереи и
        эмотиконы на обеих сторонах."""
        for block in getattr(self, "_photo_panels", {}):
            self._schedule_photo_panel(block)
        self._overlay_reposition()

    def _render_photo_panel(self, block):
        p = self._photo_panels.get(block)
        if not p:
            return
        p["job"] = None
        try:
            tab, img, cap = p["tab"], p["img"], p["cap"]
            if not tab.winfo_exists():
                return
            owner = self._side_owner(block)
            obj = self.active.get(owner)
            title = i18n.block_title(owner)

            def show_text(txt, caption=""):
                p["ctk"], p["key"] = None, None
                img.configure(image="", text=txt)
                img.place_configure(rely=0.5, y=0, anchor="center")
                cap.configure(text=caption)
                for k in ("prev", "next", "del", "del_all"):
                    p[k].place_forget()

            if obj is None:
                show_text(t("photo_panel_none", title=title))
                return
            files = self._owner_files(owner, "gallery")
            # у другого пресета - снова с первого фото
            if self._gallery_owner.get(block) != obj.id:
                self._gallery_owner[block] = obj.id
                self._gallery_idx[block] = 0
            pil, name, n, i = None, "", len(files), 0
            if n:
                i = self._gallery_idx.get(block, 0) % n
                name = files[i]
                path = self.store.photo_path(name)
                pil = self._photo_pil(path)
            if pil is None:
                show_text(t("photo_panel_empty", name=obj.name or "—", title=title),
                          obj.name or "")
                return
            # область под картинку: вся панель за вычетом подписи и полей
            sc = tab._get_widget_scaling() or 1.0
            avail_w = int(tab.winfo_width() / sc) - 2 * PAD
            avail_h = int(tab.winfo_height() / sc) - self.PHOTO_CAPTION_H - 2 * PAD
            if avail_w < 40 or avail_h < 40:
                return                         # вкладка не показана / ещё не разложена
            k = min(avail_w / pil.width, avail_h / pil.height, 1.5)
            size = (max(1, int(pil.width * k)), max(1, int(pil.height * k)))
            key = (name, size)
            if p["key"] != key:                # тот же кадр - не пересоздаём
                p["ctk"] = ctk.CTkImage(light_image=pil, dark_image=pil, size=size)
                p["key"] = key
                img.configure(image=p["ctk"], text="")
            # картинка - от верха панели, чтобы не заезжать на подпись/стрелки
            img.place_configure(rely=0.0, y=PAD, anchor="n")
            caption = obj.name or ""
            if n > 1:                           # листалка: стрелки и счётчик
                caption += "  ·  " + t("gallery_counter", i=i + 1, n=n)
                p["prev"].place(relx=0.0, rely=1.0, x=PAD, y=-PAD_TIGHT, anchor="sw")
                p["next"].place(relx=1.0, rely=1.0, x=-PAD, y=-PAD_TIGHT, anchor="se")
            else:
                p["prev"].place_forget()
                p["next"].place_forget()
            # удалить: текущее фото - в левом верхнем углу, все - в правом
            p["del"].place(relx=0.0, rely=0.0, x=PAD, y=PAD, anchor="nw")
            if n > 1:
                p["del_all"].place(relx=1.0, rely=0.0, x=-PAD, y=PAD, anchor="ne")
            else:
                p["del_all"].place_forget()
            cap.configure(text=caption)
        except tk.TclError:
            pass                               # окно пересобирают/закрывают

    def _gallery_store_obj(self, obj):
        """Сохранённый пресет того же id (персонаж или герой) + функция записи."""
        for load, save in ((self.store.load_characters, self.store.upsert_character),
                           (self.store.load_protagonists, self.store.upsert_protagonist)):
            stored = next((p for p in load() if p.id == obj.id), None)
            if stored is not None:
                return stored, save
        return None, None

    def _gallery_set(self, obj, files):
        """Новый список галереи: в активные объекты того же id и в пресет."""
        for o in list(self.active.values()):
            if o is not None and getattr(o, "id", None) == obj.id and hasattr(o, "gallery"):
                o.gallery = list(files)
        stored, save = self._gallery_store_obj(obj)
        if stored is not None:
            stored.gallery = list(files)
            save(stored)

    def _gallery_delete(self, block, all_=False):
        """Кнопки ✕ / ✕ все на вкладке «Фото»: удалить текущее фото или все
        (с подтверждением; файлы, на которые больше никто не ссылается,
        удаляются из photos/)."""
        owner = self._side_owner(block)
        obj = self.active.get(owner)
        files = list(getattr(obj, "gallery", []) or []) if obj is not None else []
        if not files:
            return
        i = self._gallery_idx.get(block, 0) % len(files)
        if all_:
            if not messagebox.askyesno(t("gallery_del_title"),
                                       t("gallery_del_all_q", n=len(files), name=obj.name or "—")):
                return
            files = []
        else:
            if not messagebox.askyesno(t("gallery_del_title"),
                                       t("gallery_del_q", i=i + 1, n=len(files))):
                return
            files.pop(i)
            self._gallery_idx[block] = max(0, min(i, len(files) - 1))
        self._gallery_set(obj, files)
        try:
            self.store.cleanup_photos()
        except OSError:
            pass
        self._refresh_photo_panels()

    def _photo_pil(self, path):
        """PIL-картинка фото (RGBA, с сохранением прозрачности) из кэша."""
        if not path:
            return None
        key = str(path)
        cache = self.__dict__.setdefault("_photo_pil_cache", {})
        if key not in cache:
            cache[key] = photos.load_rgba(path)
        return cache[key]

    # ---- ЭМОТИКОНЫ: PNG-силуэты поверх интерфейса (overlay.py) ----
    # По одному окну на сторону: слева эмотикон героя, справа - собеседника.
    # Нижний край ВСЕХ - низ экрана (монитора, где окно приложения), поэтому
    # они стоят на одном уровне и могут выходить за рамки приложения.
    # По горизонтали - по центру своей колонки, ширина ограничена колонкой
    # (чат по умолчанию не закрываем); остальное - на подборе картинок
    # пользователем. Клики проходят сквозь окна. Меняются на каждый ответ в
    # чате (_emote_advance); один эмотикон - не меняется.
    def _emote_pil(self, block):
        files = self._owner_files(block, "emotes")
        if not files:
            return None
        i = self._emote_idx.get(block, 0) % len(files)
        return self._photo_pil(self.store.photo_path(files[i]))

    def _emotion_blocks(self) -> frozenset:
        """(главный поток) Персонажи, чей эмотикон выбирается по эмоции реплики:
        галка включена, эмотиконы на экране, у персонажа больше одной картинки и
        хотя бы одна подписана. У остальных картинки меняются по кругу."""
        if not (self._emotes_on() and self._setting_on("emote_emotions")):
            return frozenset()
        out = set()
        for b in self._char_blocks():
            files = self._owner_files(b, "emotes")
            tags = getattr(self.active.get(b), "emote_tags", None) or {}
            if len(files) > 1 and any(tags.get(f) for f in files):
                out.add(b)
        return frozenset(out)

    def _emotion_ask(self, model, options, keep_alive, block):
        """(фоновый поток) Реплика готова и уже в истории -> спросить её эмоцию
        в ОТДЕЛЬНОМ потоке: ни «Отправить», ни следующая реплика её не ждут."""
        obj = self.active.get(block)
        if obj is None or not self.history:
            return
        lang = i18n.get_lang()
        msgs = emotions.build_messages(
            self.history[-1]["content"],
            self.history[-2]["content"] if len(self.history) > 1 else "", lang)
        self._emo_seq += 1
        seq = self._emo_latest[block] = self._emo_seq
        name, char_id = obj.name or "?", obj.id

        def work():
            txt = self._run_hidden(model, msgs, emotions.options(options), keep_alive,
                                   t("log_emotion_req", name=name),
                                   t("log_emotion_resp", name=name),
                                   response_format=emotions.schema(lang))
            self.token_queue.put(("__EMOTION__", block, char_id, seq, emotions.parse(txt)))
        self._emo_thread = threading.Thread(target=work, daemon=True)
        self._emo_thread.start()

    def _emotion_done(self, block, char_id, seq, emotion):
        """(главный поток) Эмоция известна -> подходящая картинка. Не разобрали /
        ответ устарел / персонажа сменили - картинка остаётся прежней."""
        obj = self.active.get(block)
        if not emotion or self._emo_latest.get(block) != seq or obj is None or obj.id != char_id:
            return
        self._emote_idx[block] = emotions.pick(
            self._owner_files(block, "emotes"), getattr(obj, "emote_tags", None),
            emotion, self._emote_idx.get(block, 0))
        side = self._owner_side(block)
        if side is not None:
            self._overlay_place(side)

    def _emote_advance(self, block, step=True):
        """Новый ответ в чате: эмотикон этой стороны -> следующий по кругу
        (step=False - картинку выберет эмоция реплики, см. _emotion_done)."""
        if self.mode_value == "group" and block != "character" and block != self._group_right:
            self._group_right = block          # справа - тот, кто сейчас говорит
            self._refresh_photo_panels()
        if step and len(self._owner_files(block, "emotes")) > 1:
            self._emote_idx[block] = self._emote_idx.get(block, 0) + 1
        side = self._owner_side(block)
        if side is not None:
            self._overlay_place(side)

    def _overlay_hide(self, side):
        ov = self._overlays.get(side)
        if ov is not None:
            ov.hide()

    def _overlay_hide_all(self):
        for side in list(self._overlays):
            self._overlay_hide(side)

    def _overlay_destroy_all(self):
        for ov in list(self._overlays.values()):
            ov.destroy()
        self._overlays = {}

    def _overlay_place(self, side):
        """Поставить/обновить эмотикон этой стороны по текущей геометрии окна."""
        block, _tabs_attr, col_attr = self._SIDES[side]
        col = getattr(self, col_attr)
        try:
            # режим «только собеседник»: эмотикон героя (левая сторона) не рисуем
            # (в «Группе» слева персонаж, там режим «собеседник» не действует)
            shown = self._emotes_on() and not (
                side == "left" and self._emotes_mode == "companion"
                and self.mode_value != "group")
            owner = self._side_owner(block)
            if shown and self.mode_value == "group" and self._group_muted.get(owner):
                shown = False                      # заглушён: в сцене отсутствует
            pil = self._emote_pil(owner) if shown else None
            ok = (pil is not None and col.winfo_viewable()
                  and self.state() != "iconic")
        except tk.TclError:
            ok = False
        if not ok:
            self._overlay_hide(side)
            return
        ov = self._overlays.get(side)
        if ov is None:
            try:
                ov = self._overlays[side] = overlay.PhotoOverlay(self)
            except Exception:
                return
        mon_bottom = overlay.monitor_bounds(self)[3]
        avail_h = max(80, mon_bottom - self.winfo_rooty())
        x0, w = col.winfo_rootx(), col.winfo_width()
        avail_w = max(40, w - 20)
        k = min(avail_w / pil.width, avail_h / pil.height, self.EMOTE_MAX_UP)
        tw, th = max(1, int(pil.width * k)), max(1, int(pil.height * k))
        x = x0 + (w - tw) // 2
        y = mon_bottom - th                      # общий нижний край - низ экрана
        ov.show(ov.render(pil, tw, th), x, y)

    def _overlay_reposition(self):
        """Окно сдвинули/изменили, настройки/пресет/кнопка сменились - переставить."""
        self._ov_job = None
        for side in ("left", "right"):
            self._overlay_place(side)

    def _schedule_overlay(self, delay=30):
        """Переставить эмотиконы через `delay` мс (одним разом на пачку событий)."""
        if not self._overlays and not self._emotes_on():
            return
        if self._ov_job is not None:
            try:
                self.after_cancel(self._ov_job)
            except Exception:
                pass
        self._ov_job = self.after(delay, self._overlay_reposition)

    def _on_root_configure(self, e):
        if e.widget is self:
            self._schedule_overlay(16)

    def _on_root_unmap(self, e):
        if e.widget is self:
            self._overlay_hide_all()          # окно свернули - эмотиконов не должно быть

    def _on_root_map(self, e):
        if e.widget is self:
            self._schedule_overlay(60)

    def _toggle_emotes(self):
        """Кнопка вверху: все -> только собеседник -> скрыты -> все... (так
        можно освободить левое меню, оставив собеседника, или убрать обоих,
        чтобы добраться до обоих меню). Режим запоминается."""
        i = EMOTES_MODES.index(self._emotes_mode) if self._emotes_mode in EMOTES_MODES else 0
        self._emotes_mode = EMOTES_MODES[(i + 1) % len(EMOTES_MODES)]
        if self._emotes_mode == "companion" and self.mode_value == "group":
            self._emotes_mode = EMOTES_MODES[(i + 2) % len(EMOTES_MODES)]   # в «Группе» режима нет
        self._sync_emotes_ui()
        try:
            self.store.save_settings(self._collect_inference_config())
        except Exception:
            pass

    def _sync_emotes_ui(self):
        """Кнопка режима эмотиконов видна только когда есть что переключать
        (галка, Windows, диалог); подпись = текущий режим; заодно
        переставляет сами окна."""
        btn = getattr(self, "_emote_btn", None)
        if btn is not None:
            show = bool(overlay.AVAILABLE and self._setting_on("show_emotes")
                        and self._dlg_like())
            try:
                if show:
                    btn.configure(text=t(f"emotes_mode_{self._emotes_mode}"))
                    if not btn.winfo_ismapped():
                        btn.pack(side="right", padx=(PAD, PAD_TIGHT))
                elif btn.winfo_ismapped():
                    btn.pack_forget()
            except tk.TclError:
                pass
        self._overlay_reposition()

    def _sync_side_tabs(self):
        """Набор и доступность вкладок боковых панелей под режим и настройки:
        «Память» и «Фото» - только в диалоге; «Фото» (галерея) неактивна, если
        галка «Галерея» выключена (или нет Pillow). Зовётся при смене режима,
        переключении галок, загрузке настроек и пересборке окна."""
        dlg = self._dlg_like()
        on = self._gallery_on()
        lvals = [self._tab_scene, self._tab_settings] + ([self._tab_photo] if dlg else [])
        rvals = [self._tab_logs] + ([self._tab_memory, self._tab_photo] if dlg else [])
        # выбранная вкладка исчезла/неактивна -> на первую
        if self._left_tabs.get() not in lvals or (
                self._left_tabs.get() == self._tab_photo and not on):
            self._set_tab(self._left_tabs, self._tab_scene)
        if self._right_tabs.get() not in rvals or (
                self._right_tabs.get() == self._tab_photo and not on):
            self._set_tab(self._right_tabs, self._tab_logs)
        self._left_seg.configure(values=lvals)
        self._right_tab.configure(values=rvals)
        for seg in (self._left_seg, self._right_tab):
            btn = seg._buttons_dict.get(self._tab_photo)
            if btn is not None:
                btn.configure(state="normal" if on else "disabled")
        self._refresh_photo_panels()
        self._sync_emotes_ui()

    def _toggle_right_panel(self):
        self._right_hidden = not self._right_hidden
        self._apply_right_panel_visibility()
        try:
            self.store.save_settings(self._collect_inference_config())
        except Exception:
            pass

    def _apply_right_panel_visibility(self):
        """Свернуть/развернуть панель Logs/Память. Свёрнута: колонка 2
        отдаётся под узкую полоску (weight=0), её место делят чат и левая
        панель. Развёрнута: снова равная треть (weight=1, minsize=COL_MIN)."""
        if self._right_hidden:
            self._right_col.grid_remove()
            self._right_reopen.grid()
            self._body.grid_columnconfigure(2, weight=0, minsize=0)
        else:
            self._right_reopen.grid_remove()
            self._right_col.grid()
            self._body.grid_columnconfigure(2, weight=1, minsize=COL_MIN)
        self._body.update_idletasks()   # чат перерисовывается сразу, без «нудж»
        self._schedule_overlay(60)

    def _toggle_left_panel(self):
        self._left_hidden = not self._left_hidden
        self._apply_left_panel_visibility()
        try:
            self.store.save_settings(self._collect_inference_config())
        except Exception:
            pass

    def _apply_left_panel_visibility(self):
        """Свернуть/развернуть левую панель (вкладки Сцена/Settings), тем же
        приёмом, что и панель Logs справа: свёрнута - колонка 0 под полоску
        (weight=0), место делят соседи; развёрнута - равная треть
        (weight=1, minsize=COL_MIN)."""
        if self._left_hidden:
            self._left_col.grid_remove()
            self._left_reopen.grid()
            self._body.grid_columnconfigure(0, weight=0, minsize=0)
        else:
            self._left_reopen.grid_remove()
            self._left_col.grid()
            self._body.grid_columnconfigure(0, weight=1, minsize=COL_MIN)
        self._body.update_idletasks()
        self._schedule_overlay(60)

    def _refresh_memory_box(self):
        self.memory_box.delete("1.0", "end")
        self.memory_box.insert("1.0", self.chat_digest)

    def _apply_digest_edit(self):
        """Ручная правка окна памяти: весь текст становится долговременной
        памятью (mem_head), недавние сводки-сегменты очищаются."""
        self.mem_head = self.memory_box.get("1.0", "end").strip()
        self.mem_segments = []
        self._render_memory()
        self._quiet_reset()

    def _edit_digest_prompt(self):
        """Правка system-промпта, которым генерируется память. Дефолт - под
        текущий язык (`prompt_builder.digest_system`); пустой
        `_digest_prompt` = «использовать дефолт», т.е. промпт памяти
        переключается вместе с языком автоматически."""
        default = digest_system(i18n.get_lang())
        cur = self._digest_prompt.strip() or default
        dlg = TextEditDialog(
            self, t("mem_prompt_dlg_title"), cur, default_text=default,
            help_text=t("mem_prompt_dlg_help"))
        self.wait_window(dlg)
        if dlg.result is None:
            return
        # пусто или совпадает с любым из встроенных -> хранить пусто
        self._digest_prompt = own_digest_prompt(dlg.result)
        self.store.save_settings(self._collect_inference_config())

    # ------------------------------------------------- пресеты: селекторы ----
    def _load_block_presets(self, block):
        return getattr(self.store, BLOCK_SPECS[block]["load"])()

    def _seed_defaults(self):
        """Первый запуск: если по блоку нет ни одного пресета - создать
        примеры: русский ("seed") и английский ("seed_en") - язык интерфейса
        можно сменить в любой момент, и пример должен быть на нём."""
        for block, spec in BLOCK_SPECS.items():
            if not self._load_block_presets(block):
                for key in ("seed", "seed_en"):
                    if key in spec:
                        getattr(self.store, spec["upsert"])(spec[key]())

    def _populate_block_menus(self):
        for block in BLOCK_ORDER:
            self._refresh_block_menu(block)

    def _refresh_block_menu(self, block, select=None):
        names = [p.name for p in self._load_block_presets(block) if p.name]
        values = [NONE_CHOICE] + names
        menu, var = self.block_menus[block]
        menu.configure(values=values)
        if select is not None:
            var.set(select if select in values else NONE_CHOICE)
        elif var.get() not in values:
            var.set(NONE_CHOICE)

    @staticmethod
    def _default_preset(block, presets):
        """Пресет по умолчанию: при английском интерфейсе - английский пример
        (если он есть), иначе первый в списке."""
        spec = BLOCK_SPECS[block]
        if i18n.get_lang() == "en" and "seed_en" in spec:
            en_name = spec["seed_en"]().name
            for p in presets:
                if p.name == en_name:
                    return p
        return presets[0]

    def _startup_select(self):
        """Автовыбор первого пресета каждого блока, чтобы приложение было
        рабочим сразу после запуска."""
        for block in BLOCK_ORDER:
            if block == "character3":       # третий - только по желанию пользователя
                continue
            presets = self._load_block_presets(block)
            if block == "character2":       # второй персонаж - другой, чем первый (если есть)
                first_id = getattr(self.active.get("character"), "id", None)
                presets = [p for p in presets if p.id != first_id]
            if presets:
                first = self._default_preset(block, presets)
                self.active[block] = first
                _, var = self.block_menus[block]
                var.set(first.name or NONE_CHOICE)
        chars = self._load_block_presets("character")
        if chars and not self.story_characters:
            self.story_characters = [self._default_preset("character", chars)]
        self._refresh_active_label()

    def _on_select_preset(self, block, choice):
        if choice == NONE_CHOICE:
            self.active[block] = None
        else:
            self.active[block] = next(
                (p for p in self._load_block_presets(block) if p.name == choice), None)
        if block == "scenario":
            self._stage = {**scenario_stages.blank_state(), "start": len(self.history)}
            self._story_cancel()
            self._story = story_run.blank()
        self._refresh_active_label()

    def _open_manager(self, block):
        existing = self._managers.get(block)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        self._managers[block] = PresetManager(
            self, self.store, block,
            on_change=lambda b=block: self._after_manager_change(b),
            gen_context=self._preset_gen_context)

    def _preset_gen_context(self):
        """Контекст для кнопки «Сгенерировать» в редакторе пресета: текущая
        модель + опции семплинга из Settings + приёмник лога. Вызывается в
        момент нажатия, поэтому всегда актуально. None -> модель не выбрана."""
        model = self.model_var.get()
        if self._no_model(model):
            return None
        inf = self._collect_inference_config(for_request=True, model=model, block=None)
        opts = inf.to_options()
        opts.pop("stop", None)              # стоп-строки чата тут только мешают
        opts["num_predict"] = 400           # поле карточки - это несколько фраз
        return {
            "model": model,
            "options": opts or None,
            "keep_alive": inf.keep_alive or None,
            # официальный think=False нельзя слать модели без capability -
            # вернёт 400; там оставляем None (инлайн <think> вырежет клиент).
            "think": False if self._think_off_ok(model) else None,
            "log": self.log_queue,
            "fmt_log": self._fmt_log_entry,
        }

    def _after_manager_change(self, block):
        """Список пресетов блока изменился (создание/правка/удаление).
        Обновляем меню и, если активный пресет удалён/переименован,
        подстраиваем self.active и выбранное значение."""
        presets = self._load_block_presets(block)
        # у всех слотов персонажей один список пресетов: обновляем все
        for blk in (CHAR_BLOCKS if block in CHAR_BLOCKS else (block,)):
            active = self.active.get(blk)
            if active is not None:
                match = next((p for p in presets if p.id == active.id), None)
                self.active[blk] = match
                self._refresh_block_menu(
                    blk, select=match.name if match else NONE_CHOICE)
            else:
                self._refresh_block_menu(blk)

        # список персонажей story-режима тоже мог поехать
        if block in CHAR_BLOCKS:
            by_id = {p.id: p for p in presets}
            self.story_characters = [by_id[c.id] for c in self.story_characters
                                     if c.id in by_id]
            self._refresh_story_char_pick()
            self._render_story_characters()

        self._refresh_active_label()

    def _refresh_active_label(self):
        self._group_fix_mutes()
        self._wd_sync_rows()
        self._stage_refresh()
        def nm(block):
            obj = self.active.get(block)
            return obj.name if obj and obj.name else NONE_CHOICE
        if self.mode_value == "chat":
            self.active_label.configure(text=t("active_chat"))
            return
        if self.mode_value == "dialogue":
            parts = [f"{t('lbl_you')}: {nm('protagonist')}",
                     f"{t('lbl_character')}: {nm('character')}",
                     f"{t('lbl_location')}: {nm('environment')}",
                     f"{t('lbl_scenario')}: {nm('scenario')}",
                     f"{t('lbl_configuration')}: {nm('system_config')}"]
        elif self.mode_value == "group":
            def who(block, lbl):
                return f"{t(lbl)}: {nm(block)}{' 🔇' if self._group_muted.get(block) else ''}"
            parts = [who("protagonist", "lbl_you"),
                     *[who(b, f"lbl_{b}") for b in self._group_blocks()],
                     f"{t('lbl_location')}: {nm('environment')}",
                     f"{t('lbl_scenario')}: {nm('scenario')}",
                     f"{t('lbl_configuration')}: {nm('system_config')}"]
        else:
            chars = ", ".join(c.name or "?" for c in self.story_characters) or NONE_CHOICE
            parts = [f"{t('lbl_you')}: {nm('protagonist')}",
                     f"{t('lbl_characters')}: {chars}",
                     f"{t('lbl_scenario')}: {nm('scenario')}",
                     f"{t('lbl_configuration')}: {nm('system_config')}"]
        self.active_label.configure(text="   ·   ".join(parts))
        self._render_model_selector()
        self._refresh_dyn_toggles()       # состояние динамической памяти выбранных
        if hasattr(self, "_group_to_menu"):
            self._refresh_group_to_menu()
        self._refresh_photo_panels()      # выбранный пресет сменился - и фото тоже

    def _active_or_empty(self, block):
        return self.active[block] or BLOCK_SPECS[block]["model"]()

    def _story_size_value(self) -> str:
        """Выбранный «Размер истории» как текст для промпта; NONE_CHOICE -> ""."""
        v = self.story_size_var.get()
        return "" if v == NONE_CHOICE else v

    # ------------------------------------------------------- обработчики ----
    def _update_send_btn_label(self):
        """Текст кнопки отправки: story - «Сгенерировать историю», пока
        ничего не написано, «Продолжить историю» - как только появился хоть
        один ход (см. _on_send/_reset_story_recap); dialogue/chat - «Отправить»."""
        if self.mode_value == "story":
            self.send_btn.configure(
                text=t("continue_story_btn") if self.history else t("generate_story"))
        else:
            self.send_btn.configure(text=t("send"))

    def _reset_story_recap(self):
        """Сбросить пересказ истории (Очистить/Очистить всё/«Сжать пример»
        заменил историю - старый пересказ ей больше не соответствует)."""
        self.story_recap = ""
        self.story_recap_upto = 0
        self._story = story_run.blank()

    def _on_mode_change(self, value):
        self._quiet_cancel()
        if value != "group" and self._group_running():
            self._group_cancel()                  # ушли из «Группы» - цепочку реплик не продолжаем
            if self.stop_event is not None:
                self.stop_event.set()
        if value != "story":
            self._story_cancel()
        self.mode_value = value
        self._update_send_btn_label()
        # синхронизировать таб-бар (клик по нему уже выставил вкладку сам)
        label = MODE_LABELS()[value]
        if self._chat_tabs.get() != label:
            self._chat_tabs.set(label)
            self._chat_body.tkraise()
        self._apply_mode_view(value)
        self._apply_input_mode(value)
        if value == "group":
            self._refresh_group_to_menu()
        self._render_model_selector()
        self._stage_refresh()

    def _refresh_models(self):
        try:
            models = list_models()
        except OllamaError as e:
            messagebox.showwarning("Ollama", str(e))
            models = []
        if not models:
            models = [t("no_models")]
        self.model_menu.configure(values=models)
        # На старте self.model_var пуст -> подставляем последнюю запомненную
        # модель (settings.json), если она есть среди установленных, иначе
        # первую из списка. При повторном нажатии «Обновить» уже во время
        # работы приоритет - у ТЕКУЩЕГО выбора (мог смениться после старта),
        # запомненная - запасной вариант.
        cur = self.model_var.get()
        preferred = cur if cur in models else getattr(self, "_last_model", "")
        self.model_var.set(preferred if preferred in models else models[0])
        self._update_model_caps()
        self._render_model_selector()

    def _append_chat(self, text: str, tag: str = None):
        # длинный рассказ читают, пока он пишется: отмотали вверх - не дёргаем вниз
        follow = self._sr is None or self.chat_box.yview()[1] > 0.995
        self.chat_box.configure(state="normal")
        if tag:
            self.chat_box.insert("end", text, tag)
        else:
            self.chat_box.insert("end", text)
        if self._hang:
            self._retag_turn()
        if follow:
            self.chat_box.see("end")
        self.chat_box.configure(state="disabled")

    # --------------------------------------- аватарки рядом с репликами ----
    # Ход с аватаркой = абзац: [аватарка][текст...]. Аватарка - обычный
    # символ-картинка в начале хода (Text.image_create), а поля абзаца
    # (теги hang1/hang) сдвигают весь остальной текст хода на её ширину -
    # верстка чата не меняется: картинка не окно и не колонка, просто
    # символ в строке, переносы слов считает сам Tk. Нет фото / фича выключена
    # -> ничего этого не происходит, чат выглядит как раньше.
    def _photo_for(self, block) -> str:
        """Имя файла фото активного пресета блока ('character'/'protagonist')
        или '' (нет фото / файл пропал / нет Pillow / нет места под аватарку)."""
        if not photos.AVAILABLE or self._avatar_px <= 0:
            return ""
        name = getattr(self.active.get(block), "photo", "") or ""
        return name if name and self.store.photo_path(name) else ""

    def _avatar_image(self, name):
        """Tk-картинка аватарки (круг, с зазором справа) - из кэша."""
        key = (name, self._avatar_px, self._avatar_gap)
        if key not in self._avatar_cache:
            path = self.store.photo_path(name)
            pil = photos.make_avatar(path, self._avatar_px, self._avatar_gap) if path else None
            ph = photos.to_tk(pil, master=self)
            self._avatar_cache[key] = ph
            if ph is not None:
                self._avatar_images[str(ph)] = ph    # реестр: имя в Tk -> объект
        return self._avatar_cache[key]

    def _begin_turn(self, name):
        """Начать ход с аватаркой `name` (имя файла из пресета). Пусто/не
        вышло - обычный ход без аватарки."""
        self._end_turn()
        if not name or self._avatar_px <= 0:
            return
        img = self._avatar_image(name)
        if img is None:
            return
        tb = self.chat_box._textbox
        self.chat_box.configure(state="normal")
        tb.mark_set("turn_start", "end-1c")
        tb.mark_gravity("turn_start", "left")      # вставки справа не сдвигают метку
        tb.image_create("end-1c", image=img, align="center")
        self._hang = True
        self._retag_turn()
        self.chat_box.configure(state="disabled")

    def _end_turn(self):
        self._hang = False

    def _dump_chat(self):
        """Содержимое ленты чата как список (вид, значение, позиция): текст,
        включения/выключения тегов и картинки - чтобы при пересборке окна
        (смена языка) вернуть чат ровно таким же, с курсивом и аватарками."""
        try:
            return list(self.chat_box._textbox.dump("1.0", "end-1c", text=True,
                                                    image=True, tag=True))
        except tk.TclError:
            return []

    def _replay_chat(self, dump, fallback_text):
        tb = self.chat_box._textbox
        self.chat_box.configure(state="normal")
        try:
            if not dump:
                tb.insert("1.0", fallback_text)
                return
            active = set()
            for kind, val, _idx in dump:
                if kind == "tagon":
                    active.add(val)
                elif kind == "tagoff":
                    active.discard(val)
                elif kind == "text":
                    tb.insert("end-1c", val, tuple(sorted(active - {"sel"})))
                elif kind == "image":
                    # Tk называет повторные вставки одной картинки
                    # "pyimage3#1", "pyimage3#2"... - отрезаем суффикс
                    img = self._avatar_images.get(str(val).split("#")[0])
                    if img is not None:
                        tb.image_create("end-1c", image=img, align="center")
        finally:
            self.chat_box.configure(state="disabled")

    def _retag_turn(self):
        """Выставить поля абзаца на весь ход: первая строка - hang1, остальное
        - hang. Зовётся после каждой вставки текста в ход (дёшево: 2 тега)."""
        tb = self.chat_box._textbox
        try:
            tb.tag_remove("hang1", "turn_start", "end")
            tb.tag_remove("hang", "turn_start", "end")
            first_end = tb.index("turn_start lineend")
            tb.tag_add("hang1", "turn_start", first_end)
            if tb.compare(first_end, "<", "end-1c"):
                tb.tag_add("hang", first_end, "end-1c")
        except tk.TclError:
            self._hang = False

    def _action_piece(self, text: str):
        """(строка, тег) для строки действия в чате: курсивом, либо *…* если
        курсив недоступен. Строка уже с завершающим переводом строки."""
        if self._action_tag:
            return text + "\n", self._action_tag
        return f"*{text}*\n", None

    def _append_log(self, text: str):
        self.logs_box.configure(state="normal")
        self.logs_box.insert("end", text)
        self.logs_box.see("end")
        self.logs_box.configure(state="disabled")

    def _clear_logs(self):
        self.logs_box.configure(state="normal")
        self.logs_box.delete("1.0", "end")
        self.logs_box.configure(state="disabled")

    @staticmethod
    def _fmt_log_entry(title: str, body: str) -> str:
        """Один блок лога: заголовок с меткой времени + тело AS IS."""
        ts = time.strftime("%H:%M:%S")
        return f"\n========== {title}  [{ts}] ==========\n{body}\n"

    def _refresh_busy_buttons(self):
        """Доступность кнопок по состоянию «идёт генерация / цепочка реплик».
        «Группа»: между репликами цепочки (и пока она идёт) интерфейс «занят»,
        а «Отправить» остаётся доступной - реплика героя встанет после текущей."""
        flag = self.generating
        busy = flag or self._group_running()
        self.send_btn.configure(
            state="disabled" if (flag and self.mode_value != "group") else "normal")
        self.clear_btn.configure(state="disabled" if busy else "normal")
        self.export_btn.configure(state="disabled" if busy else "normal")
        self.sessions_btn.configure(state="disabled" if busy else "normal")
        self.stop_btn.configure(state="normal" if busy else "disabled")
        self._mem_rebuild_btn.configure(state="disabled" if busy else "normal")
        self._clear_all_btn.configure(state="disabled" if busy else "normal")
        self._lang_seg.configure(state="disabled" if busy else "normal")
        self._sync_group_ui()

    def _set_generating(self, flag: bool):
        self.generating = flag
        self._refresh_busy_buttons()
        self.gen_status.configure(text=t("st_wait") if flag else "")

    def _on_stop(self):
        if self._group_running():
            self._group_cancel()                  # цепочка реплик «Группы» - вся
        if self.stop_event is not None:
            self.stop_event.set()
        self.stop_btn.configure(state="disabled")

    def _on_clear(self):
        if self.generating or self._rebuilding or self._group_running():
            return
        if self.history and not messagebox.askyesno(
                t("clear_dlg_title"), t("clear_dlg_msg")):
            return
        self.history = []
        self._group_back = {}
        self._stage = scenario_stages.blank_state()
        self._reset_memory()
        self._reset_story_recap()
        self._wd_reset(back_to_start=True)
        self._quiet_reset()
        self._update_send_btn_label()
        self.chat_box.configure(state="normal")
        self.chat_box.delete("1.0", "end")
        self.chat_box.configure(state="disabled")
        if self._right_tabs.get() == self._tab_memory:
            self._refresh_memory_box()

    def _on_clear_all(self):
        """Одной кнопкой (верхняя панель): чат + история + бегущая память +
        панель Logs. Пресеты и настройки не трогает."""
        if self.generating or self._rebuilding or self._group_running():
            return
        if not messagebox.askyesno(t("clear_all_title"), t("clear_all_msg")):
            return
        self.history = []
        self._group_back = {}
        self._stage = scenario_stages.blank_state()
        self._reset_memory()
        self._reset_story_recap()
        self._wd_reset(back_to_start=True)
        self._quiet_reset()
        self._update_send_btn_label()
        self.chat_box.configure(state="normal")
        self.chat_box.delete("1.0", "end")
        self.chat_box.configure(state="disabled")
        self._clear_logs()
        self._refresh_memory_box()

    # ------------------------------------- динамическая память персонажа ----
    # См. dynamic_memory.py. Короткая схема:
    #   * `self.dyn_new` - новые сводки памяти ДИАЛОГА, ещё не учтённые в
    #     динамической памяти (пополняется в `_fold_segment`);
    #   * авто-обновление - в конце генерации, но НЕ в тот ход, когда только что
    #     собиралась память диалога (`folded`): два скрытых запроса подряд
    #     заставили бы ждать слишком долго - динамическая память обновится
    #     на следующем ходу;
    #   * единственное исключение - сохранение диалога: по согласию
    #     пользователя сначала дособирается память диалога (хвост), сразу за
    #     ней обновляется динамическая (`_dyn_flush_worker`);
    #   * результат записывается в пресет персонажа в ГЛАВНОМ потоке
    #     (маркер `__DYN_MEMORY__`), чтобы не гоняться с правками пресетов.
    def _dyn_targets(self, inf=None):
        """[(персонаж, очередь сводок)] - чья динамическая память сейчас
        ОБНОВЛЯЕТСЯ: состояние «Обновление» (не «Выкл»/«Чтение») и память
        диалога включена (`digest_window` > 0 - на ней всё и держится).
        «Диалог»: активный персонаж (очередь `dyn_new`). «Группа»: все
        персонажи, у каждого своя очередь (`dyn_q`). Только из UI-потока."""
        inf = inf or self._collect_inference_config()
        if (inf.digest_window or 0) <= 0:
            return []
        if self.mode_value == "dialogue":
            ch = self.active.get("character")
            if dynamic_memory.dyn_state(ch) == "update":
                return [(ch, self.dyn_new)]
        elif self.mode_value == "group":
            out = []
            for blk in self._group_active_blocks():   # заглушённых в сцене нет
                ch = self.active.get(blk)
                if dynamic_memory.dyn_state(ch) == "update":
                    out.append((ch, self.dyn_q.setdefault(ch.id, [])))
            return out
        return []

    def _dyn_char(self, inf=None):
        """Активный собеседник «Диалога», если его динамическая память сейчас
        обновляется (см. `_dyn_targets`)."""
        if self.mode_value != "dialogue":
            return None
        targets = self._dyn_targets(inf)
        return targets[0][0] if targets else None

    def _dyn_update(self, model, options, keep_alive, char, queue=None) -> str:
        """Один скрытый запрос «обнови динамическую память» (из фонового
        потока). -> "changed" / "same" / "fail" / "skip" (нечего обрабатывать).
        Новые события (`queue`, по умолчанию `dyn_new`) считаются обработанными
        при "changed" и "same"; при "fail" остаются - попробуем в следующий раз."""
        queue = self.dyn_new if queue is None else queue
        if not queue:
            return "skip"
        self.token_queue.put("__DYN_BUILDING__")
        prot = self.active.get("protagonist")
        lang = i18n.get_lang()
        # "delta" (обычно): модель возвращает только ИЗМЕНЕНИЯ - вывод в десятки
        # раз короче, запрос быстрый; "full" - полная перезапись, только когда
        # память заполнена (>= REWRITE_AT предела) и её надо сжать
        mode = dynamic_memory.choose_mode(char.dyn_memory, self._dyn_limit, lang)
        msgs = dynamic_memory.build_messages(
            char.name, getattr(prot, "name", "") or "", char.dyn_memory,
            list(queue), limit=self._dyn_limit, lang=lang,
            rules=getattr(char, "dyn_prompt", ""), mode=mode)
        # ответ - JSON по схеме (structured outputs): разделы гарантированы форматом
        if mode == "delta":
            schema, num_predict = dynamic_memory.DYN_DELTA_SCHEMA, 900
        else:
            schema, num_predict = dynamic_memory.DYN_SCHEMA, int(self._dyn_limit / 1.5) + 600
        text = self._run_hidden(
            model, msgs, self._mem_opts(options, num_predict), keep_alive,
            t("log_dyn_request", name=char.name or "?", model=model) + f" [{mode}]",
            t("log_dyn_response", name=char.name or "?", model=model) + f" [{mode}]",
            response_format=schema)
        status, new = dynamic_memory.interpret_reply(
            text, char.dyn_memory, self._dyn_limit, lang, mode)
        name = char.name or "?"
        if status == "changed":
            char.dyn_memory = new
            self.token_queue.put(("__DYN_MEMORY__", char.id, new))
            self.log_queue.put(self._fmt_log_entry(
                t("log_dyn_updated", name=name, chars=len(new)), new))
        elif status == "same":
            self.log_queue.put(self._fmt_log_entry(t("log_dyn_same", name=name), ""))
        else:
            self.log_queue.put(self._fmt_log_entry(t("log_dyn_failed", name=name), ""))
        if status != "fail":
            del queue[:]
        return status

    def _apply_dyn_memory(self, char_id, text):
        """(главный поток) Записать новую динамическую память: в активные
        объекты (собеседник диалога / персонажи story) и в сохранённый пресет
        - только это поле, чтобы не затереть правки, сделанные в форме."""
        for obj in (*(self.active.get(b) for b in CHAR_BLOCKS), *self.story_characters):
            if obj is not None and obj.id == char_id:
                obj.dyn_memory = text
        try:
            stored = next((p for p in self.store.load_characters() if p.id == char_id), None)
            if stored is not None:
                stored.dyn_memory = text
                self.store.upsert_character(stored)
        except Exception as e:
            self.log_queue.put(self._fmt_log_entry("DYNAMIC MEMORY: save error", str(e)))

    def _dyn_flush_needed(self) -> bool:
        """Есть ли что дособрать перед сохранением: необработанные сводки или
        ходы, ещё не свёрнутые в память диалога."""
        targets = self._dyn_targets()
        if not targets:
            return False
        return (any(q for _c, q in targets)
                or len(self.history) // 2 * 2 > self.digested_upto)

    def _dyn_target_names(self) -> str:
        return ", ".join(c.name or "?" for c, _q in self._dyn_targets())

    def _dyn_flush_start(self, then):
        """Дособрать память диалога (хвост), затем обновить динамическую -
        ЕДИНСТВЕННОЕ место, где эти два запроса идут подряд. `then(status)`
        зовётся в главном потоке по окончании."""
        self._quiet_reset()
        self._wd_mem_clothes()
        model = self._model_for()
        inf = self._collect_inference_config(for_request=True)
        N = inf.digest_window or 6
        targets = self._dyn_targets(inf)
        self._dyn_queues = ([q for _c, q in targets] if self.mode_value == "group"
                            else None)        # куда `_fold_segment` кладёт новые сводки
        self._dyn_limit = inf.dyn_limit()
        self._dyn_then = then
        self._rebuilding = True
        for b in (self.send_btn, self.clear_btn, self._clear_all_btn,
                  self._mem_rebuild_btn, self.sessions_btn):
            b.configure(state="disabled")
        self.gen_status.configure(text=t("st_memory"))
        threading.Thread(
            target=self._dyn_flush_worker,
            args=(model, N, inf.to_options(), inf.keep_alive or None,
                  inf.digest_prompt, targets),
            daemon=True).start()

    def _dyn_flush_worker(self, model, N, options, keep_alive, digest_prompt, targets):
        status = "fail"
        try:
            end = len(self.history) // 2 * 2
            start = self.digested_upto
            if end > start:
                self.digested_upto = end
                step = max(2, N * 2)
                while start < end:
                    e = min(start + step, end)
                    self._fold_segment(model, list(self.history[start:e]), start, e,
                                       options, keep_alive, digest_prompt)
                    start = e
            results = [self._dyn_update(model, options, keep_alive, c, q)
                       for c, q in targets]
            status = ("fail" if "fail" in results else
                      "changed" if "changed" in results else "same")
        except Exception as e:
            self.log_queue.put(self._fmt_log_entry(t("log_mem_error", model=model), str(e)))
        self.token_queue.put(("__DYN_FLUSH_DONE__", status))

    # ------------------------------------------ сохранённые диалоги ----
    # Снимок состояния -> sessions.SessionStore (один JSON на сохранение).
    # Что входит: режим, модель, история (self.history), бегущая память
    # (mem_head/mem_segments/digested_upto), пересказ истории, СОДЕРЖИМОЕ
    # чата (текст + курсив + аватарки - аватарка хранится именем файла фото),
    # выбранные пресеты блоков и персонажи story (полные копии - на случай,
    # что пресет потом удалят), размер истории, «Дополнительные детали» и
    # недописанные поля ввода. НЕ входят: Logs (одноразовая телеметрия),
    # Settings (глобальные, не про диалог), эмотиконы/галерея (визуал).
    def _session_default_name(self) -> str:
        if self.mode_value == "story":
            who = ", ".join(c.name for c in self.story_characters if c.name)
        elif self.mode_value == "group":
            who = " + ".join(self.active[b].name for b in CHAR_BLOCKS
                             if self.active.get(b) and self.active[b].name)
        elif self.mode_value == "dialogue":
            o = self.active.get("character")
            who = o.name if (o and o.name) else ""
        else:
            who = ""
        who = who or MODE_LABELS().get(self.mode_value, self.mode_value)
        return t("sess_default_name", who=who, date=time.strftime("%d.%m.%Y %H:%M"))

    def _chat_segments(self) -> list:
        """Лента чата -> список сегментов: {"t": текст, "tags": [...]} и
        {"img": имя файла фото}. Теги: курсив действий, поля абзаца аватарки."""
        # имя картинки в Tk -> имя файла фото (аватарка хранится по имени файла)
        by_tk = {str(ph): key[0] for key, ph in self._avatar_cache.items() if ph is not None}
        segs, active = [], set()
        for kind, val, _idx in self._dump_chat():
            if kind == "tagon":
                active.add(val)
            elif kind == "tagoff":
                active.discard(val)
            elif kind == "text":
                segs.append({"t": val, "tags": sorted(active - {"sel"})})
            elif kind == "image":
                name = by_tk.get(str(val).split("#")[0])
                if name:
                    segs.append({"img": name})
        return segs

    def _load_chat_segments(self, segs):
        tb = self.chat_box._textbox
        self.chat_box.configure(state="normal")
        try:
            tb.delete("1.0", "end")
            for seg in segs if isinstance(segs, list) else []:
                if not isinstance(seg, dict):
                    continue
                if isinstance(seg.get("t"), str):
                    tags = tuple(x for x in seg.get("tags", []) if isinstance(x, str))
                    tb.insert("end-1c", seg["t"], tags)
                elif isinstance(seg.get("img"), str):
                    img = self._avatar_image(seg["img"]) if self._avatar_px > 0 else None
                    if img is not None:           # фото пропало - аватарки просто не будет
                        tb.image_create("end-1c", image=img, align="center")
            tb.see("end")
        finally:
            self.chat_box.configure(state="disabled")

    def _session_snapshot(self) -> dict:
        return {
            "mode": self.mode_value,
            "model": "" if self._no_model(self.model_var.get()) else self.model_var.get(),
            "history": [{k: v for k, v in m.items() if k != "images"} for m in self.history],
            "mem_head": self.mem_head,
            "mem_segments": list(self.mem_segments),
            "digested_upto": self.digested_upto,
            "story_recap": self.story_recap,
            "story_recap_upto": self.story_recap_upto,
            "dyn_new": list(self.dyn_new),
            "dyn_q": {k: list(v) for k, v in self.dyn_q.items()},
            "group": {"turns": group_chat.clamp_turns(self._group_turns_var.get()),
                      "to": self._group_to_var.get(),
                      "muted": [b for b, v in self._group_muted.items() if v]},
            "chat": self._chat_segments(),
            "stage": dict(self._stage),
            "story_run": copy.deepcopy(self._story),
            "story_parts": bool(self._story_parts_var.get()),
            "scene": {b: (self.active[b].to_dict() if self.active.get(b) else None)
                      for b in BLOCK_ORDER},
            "story_characters": [c.to_dict() for c in self.story_characters],
            "story_size": self._story_size_value(),
            "dialogue_details": self.dialogue_details_box.get("1.0", "end-1c"),
            "story_details": self.story_details_box.get("1.0", "end-1c"),
            "wardrobe": {"on": bool(self._wd_on_var.get()), "text": self._wd_text(),
                         "gone": {w: list(v) for w, v in self._wd_gone.items()},
                         "upto": self._wd_upto, "start": self._wd_start},
            "draft": {"act": self.act_box.get("1.0", "end-1c"),
                      "reply": self.reply_box.get("1.0", "end-1c"),
                      "story": self.story_input.get("1.0", "end-1c"),
                      "chat": self.chat_msg_box.get("1.0", "end-1c")},
        }

    def _restore_preset(self, block, d, restored):
        """Пресет блока из снимка: жив в хранилище (по id) - берём ТЕКУЩУЮ
        версию (правки после сохранения не теряются); удалён - возвращаем из
        снимка в хранилище (имя -> `restored`, чтобы сообщить пользователю)."""
        if not isinstance(d, dict):
            return None
        spec = BLOCK_SPECS[block]
        obj = spec["model"].from_dict(d)
        presets = self._load_block_presets(block)
        for p in presets:
            if p.id == obj.id:
                return p
        # хранилище склеивает пресеты по ИМЕНИ (_upsert): возврат удалённого
        # пресета поверх другого с тем же именем затёр бы чужие данные - берём
        # существующий
        for p in presets:
            if obj.name and p.name == obj.name:
                return p
        getattr(self.store, spec["upsert"])(obj)
        restored.append(obj.name or "?")
        return obj

    def _session_apply(self, d: dict) -> dict:
        """Применить снимок. -> {"restored": [имена пресетов], "model_missing":
        имя или ""}. Только в основном потоке, вне генерации. Снимок сначала
        нормализуется (типы полей гарантированы): искажённый файл не должен
        падать на середине и оставлять диалог наполовину загруженным."""
        d = normalize_snapshot(d, dynamic_memory.DYN_NEW_MAX_ITEMS)
        restored = []
        for b in BLOCK_ORDER:
            self.active[b] = self._restore_preset(b, (d.get("scene") or {}).get(b), restored)
        chars = []
        for cd in d.get("story_characters") or []:
            obj = self._restore_preset("character", cd, restored)
            if obj is not None:
                chars.append(obj)
        self.story_characters = chars
        for b in BLOCK_ORDER:                       # меню под загруженные пресеты
            o = self.active.get(b)
            self._refresh_block_menu(b, select=o.name if o and o.name else NONE_CHOICE)
        self._refresh_story_char_pick()
        self._render_story_characters()

        size = d.get("story_size") or ""
        self.story_size_var.set(size if size in STORY_SIZE_CHOICES() else NONE_CHOICE)

        def put(box, text):
            box.delete("1.0", "end")
            if isinstance(text, str) and text:
                box.insert("1.0", text)
        put(self.dialogue_details_box, d.get("dialogue_details"))
        put(self.story_details_box, d.get("story_details"))
        wd = d.get("wardrobe") or {}
        self._wd_reset()
        self._quiet_reset()
        self._wd_on_var.set(bool(wd.get("on")))
        self._wd_set_text(wd.get("text") if isinstance(wd.get("text"), str) else "")
        self._wd_gone = wardrobe.clean_gone(wd.get("gone"), self._wd_state())
        self._wd_start = wd.get("start") if isinstance(wd.get("start"), str) else None
        draft = d.get("draft") or {}
        for box, key in ((self.act_box, "act"), (self.reply_box, "reply"),
                         (self.story_input, "story"), (self.chat_msg_box, "chat")):
            put(box, draft.get(key))

        hist = [m for m in d.get("history") or []
                if isinstance(m, dict) and m.get("role") in ("user", "assistant")
                and isinstance(m.get("content"), str)]
        self.history = [dict(m) for m in hist]       # role/content (+ speaker/to в «Группе»)
        n = len(self.history)
        self.mem_head = d.get("mem_head") if isinstance(d.get("mem_head"), str) else ""
        self.mem_segments = [s for s in d.get("mem_segments") or [] if isinstance(s, str)]
        self.digested_upto = min(max(int(d.get("digested_upto") or 0), 0), n)
        self._wd_upto = min(max(int(wd.get("upto") or 0), 0), n)
        self.story_recap = d.get("story_recap") if isinstance(d.get("story_recap"), str) else ""
        self.story_recap_upto = min(max(int(d.get("story_recap_upto") or 0), 0), n)
        self.dyn_new = [s for s in d.get("dyn_new") or [] if isinstance(s, str)][
            -dynamic_memory.DYN_NEW_MAX_ITEMS:]
        self.dyn_q = {k: list(v) for k, v in (d.get("dyn_q") or {}).items()}
        self._dyn_queues = None
        self._group = self._group_blank()
        self._story = story_run.clean(d.get("story_run"), n)
        self._story_parts_var.set(bool(d.get("story_parts")))
        plan = self._story["plan"] if d.get("mode") == "story" else None
        self._stage = scenario_stages.clean_state(
            d.get("stage") or {}, len(plan["stages"] if plan else
                                      getattr(self.active.get("scenario"), "stages", None) or []), n)
        grp = d.get("group") or {}
        self._group_turns_var.set(str(group_chat.clamp_turns(grp.get("turns"))))
        raw_muted = grp.get("muted") or []
        self._group_muted = {b: b in raw_muted for b in (*CHAR_BLOCKS, "protagonist")}
        self._group_back = {}
        self._group_right = "character2"
        self._group_fix_mutes()
        self._history_backup, self._details_backup = [], ""
        self._just_compressed = False
        self._render_memory()
        self._load_chat_segments(d.get("chat"))
        self._end_turn()
        self._emote_idx = {}
        self._emo_latest = {}

        mode = d.get("mode") if d.get("mode") in self._MODES else "dialogue"
        self._on_mode_change(mode)
        missing = ""
        model = d.get("model") or ""
        if model:
            if model in list(self.model_menu.cget("values")):
                self.model_var.set(model)
                self._update_model_caps()
            else:
                missing = model
        self._refresh_active_label()
        self._refresh_group_to_menu()
        if (grp.get("to") or "") in list(self._group_to_menu.cget("values")):
            self._group_to_var.set(grp["to"])
        self._sync_side_tabs()
        self._refresh_memory_box()
        return {"restored": restored, "model_missing": missing}

    def _sessions_blocked(self) -> bool:
        if (self.generating or self._rebuilding or self._rebuilding_ui
                or self._group_running()):
            messagebox.showinfo(t("sess_title"), t("sess_busy"))
            return True
        return False

    def _open_sessions(self):
        if self._sessions_blocked():
            return
        win = getattr(self, "_sessions_win", None)
        if win is not None and win.winfo_exists():
            win.lift()
            win.focus_force()
            return
        self._sessions_win = SessionsDialog(
            self, self.sessions, self._session_default_name(),
            save_cb=self._session_save, load_cb=self._session_load)

    def _session_save(self, name, session_id) -> bool:
        parent = getattr(self, "_sessions_win", None) or self
        if self._sessions_blocked():
            return False
        if not self.history and not self.chat_box.get("1.0", "end-1c").strip():
            messagebox.showinfo(t("sess_title"), t("sess_nothing"), parent=parent)
            return False
        # Динамическая память включена и есть что дособрать: предлагаем обновить
        # её ПЕРЕД сохранением (иначе последние события не попадут в память
        # персонажа). Это единственное место, где память диалога и динамическая
        # идут двумя запросами подряд.
        if self._dyn_flush_needed():
            ans = messagebox.askyesnocancel(
                t("sess_title"), t("sess_dyn_q", name=self._dyn_target_names()),
                parent=parent)
            if ans is None:
                return False
            if ans:
                if self._no_model(self.model_var.get()):
                    return self._session_save_now(name, session_id, note=t("sess_dyn_nomodel"))
                self._dyn_flush_start(
                    lambda status, n=name, s=session_id: self._session_save_done(n, s, status))
                return False                    # сохранение завершится асинхронно
        return self._session_save_now(name, session_id)

    def _session_save_done(self, name, session_id, status):
        note = t("sess_dyn_failed") if status == "fail" else None
        if self._session_save_now(name, session_id, note=note):
            win = getattr(self, "_sessions_win", None)
            if win is not None and win.winfo_exists():
                win.render()

    def _session_save_now(self, name, session_id, note=None) -> bool:
        parent = getattr(self, "_sessions_win", None) or self
        try:
            meta = self.sessions.save(self._session_snapshot(), name, session_id)
        except SessionError as e:
            messagebox.showerror(t("sess_title"), t("sess_err", err=e), parent=parent)
            return False
        msg = t("sess_saved", name=meta["name"]) + (f"\n\n{note}" if note else "")
        messagebox.showinfo(t("sess_title"), msg, parent=parent)
        return True

    def _session_load(self, session_id) -> bool:
        parent = getattr(self, "_sessions_win", None) or self
        if self._sessions_blocked():
            return False
        name = next((m["name"] for m in self.sessions.list() if m["id"] == session_id), "")
        try:
            data = self.sessions.load(session_id)
        except SessionError as e:
            messagebox.showerror(t("sess_title"),
                                 t("sess_err_read", name=name or session_id, err=e),
                                 parent=parent)
            return False
        if (self.history or self.chat_box.get("1.0", "end-1c").strip()) and \
                not messagebox.askyesno(t("sess_title"), t("sess_replace_q", name=name),
                                        parent=parent):
            return False
        try:
            info = self._session_apply(data)
        except Exception as e:                    # повреждённое содержимое
            messagebox.showerror(t("sess_title"),
                                 t("sess_err_read", name=name or session_id, err=e),
                                 parent=parent)
            return False
        notes = [t("sess_loaded", name=name)]
        if info["restored"]:
            notes.append(t("sess_restored_presets", names=", ".join(info["restored"])))
        if info["model_missing"]:
            notes.append(t("sess_model_missing", model=info["model_missing"]))
        messagebox.showinfo(t("sess_title"), "\n\n".join(notes), parent=self)
        return True

    # ----------------------------------------------------- экспорт ----
    def _export_plain(self, text, dlg_title, default_name):
        """Сохранить произвольный текст (лог / память) в .txt (UTF-8)."""
        text = (text or "").strip()
        if not text:
            messagebox.showinfo(t("export_menu_title"), t("export_nothing"))
            return
        path = filedialog.asksaveasfilename(
            parent=self, title=dlg_title, defaultextension=".txt",
            initialfile=default_name, filetypes=[(t("ft_txt"), "*.txt")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.rstrip() + "\n")
        except Exception as e:
            messagebox.showerror(t("export_menu_title"), t("export_save_err", err=e))
            return
        messagebox.showinfo(t("export_menu_title"), t("export_saved", path=path))

    def _export_logs(self):
        self._export_plain(
            self.logs_box.get("1.0", "end"), t("export_logs_dlg_title"),
            f"ollama_rp_logs_{time.strftime('%Y-%m-%d_%H%M')}")

    def _export_memory(self):
        self._export_plain(
            self.chat_digest, t("export_memory_dlg_title"),
            f"ollama_rp_memory_{time.strftime('%Y-%m-%d_%H%M')}")

    def _export_conversation(self):
        if self.generating or self._rebuilding:
            return
        if not self.history:
            messagebox.showinfo(t("export_menu_title"), t("export_empty"))
            return
        fname = f"{self.mode_value}_{time.strftime('%Y-%m-%d_%H%M')}"
        path = filedialog.asksaveasfilename(
            parent=self, title=t("export_dlg_title"),
            defaultextension=".txt", initialfile=fname,
            filetypes=[(t("ft_txt"), "*.txt"), (t("ft_docx"), "*.docx")])
        if not path:
            return
        try:
            if path.lower().endswith(".docx"):
                self._write_docx(path)
            else:
                self._write_txt(path)
        except ImportError:
            messagebox.showerror(t("export_menu_title"), t("export_docx_err"))
            return
        except Exception as e:
            messagebox.showerror(t("export_menu_title"), t("export_save_err", err=e))
            return
        messagebox.showinfo(t("export_menu_title"), t("export_saved", path=path))

    def _export_title(self):
        labels = MODE_LABELS()
        return (f"{labels.get(self.mode_value, self.mode_value)} — "
                f"{time.strftime('%Y-%m-%d %H:%M')} — {self._model_for()}")

    def _export_scene(self):
        """Компактная шапка сцены из активных пресетов (для dialogue/story)."""
        out = []
        a = self.active
        if self.mode_value == "dialogue":
            for key, lbl in (("protagonist", t("lbl_protagonist")),
                             ("character", t("lbl_character")),
                             ("environment", t("lbl_location")),
                             ("scenario", t("lbl_scenario")),
                             ("system_config", t("lbl_configuration"))):
                o = a.get(key)
                if o and o.name:
                    out.append(f"{lbl}: {o.name}")
        elif self.mode_value == "group":
            for key, lbl in (("protagonist", t("lbl_protagonist")),
                             ("character", t("lbl_character")),
                             ("character2", t("lbl_character2")),
                             ("character3", t("lbl_character3")),
                             ("environment", t("lbl_location")),
                             ("scenario", t("lbl_scenario")),
                             ("system_config", t("lbl_configuration"))):
                o = a.get(key)
                if o and o.name:
                    out.append(f"{lbl}: {o.name}")
        elif self.mode_value == "story":
            o = a.get("protagonist")
            if o and o.name:
                out.append(f"{t('lbl_protagonist')}: {o.name}")
            cs = ", ".join(c.name for c in self.story_characters if c.name)
            if cs:
                out.append(f"{t('lbl_characters')}: {cs}")
            o = a.get("scenario")
            if o and o.name:
                out.append(f"{t('lbl_scenario')}: {o.name}")
            sz = self._story_size_value()
            if sz:
                out.append(f"{t('lbl_size')}: {sz}")
        return out

    def _export_turns(self):
        """Ходы истории -> последовательность (kind, text):
        'action' - действие/чувства (в docx курсивом, в txt в *…*),
        'line'   - строка речи/текста (первая с префиксом «Кто:»),
        'note'   - авторское указание в story, 'gap' - разделитель."""
        if self.mode_value == "group":            # реплики подписаны именами участников
            for m in self.history:
                content = (m.get("content") or "").strip()
                if not content:
                    continue
                who = group_chat.label(m, t("lbl_character"), i18n.get_lang())
                said = False
                for ln in content.split("\n"):
                    ln = ln.strip()
                    if not ln:
                        continue
                    if len(ln) > 1 and ln.startswith("*") and ln.endswith("*"):
                        yield ("action", ln[1:-1].strip())
                    else:
                        yield ("line", f"{who}: {ln}" if not said else ln)
                        said = True
                yield ("gap", "")
            return
        o = self.active.get("character")
        char_name = o.name if (o and o.name) else t("lbl_character")
        auto_msgs = {"Напиши историю.", "Продолжай историю.",
                     t("write_story"), t("continue_story")}
        for m in self.history:
            role = m["role"]
            content = (m["content"] or "").strip()
            if not content:
                continue

            if self.mode_value == "story" and role == "user":
                if content in auto_msgs:
                    continue
                yield ("note", content)
                continue

            if self.mode_value == "story":                 # assistant
                for ln in content.split("\n"):
                    ln = ln.strip()
                    if len(ln) > 1 and ln.startswith("*") and ln.endswith("*"):
                        yield ("action", ln[1:-1].strip())
                    elif ln:
                        yield ("line", ln)
                yield ("gap", "")
                continue

            if self.mode_value == "chat":
                who = t("you_prefix") if role == "user" else t("model_prefix")
            else:
                who = t("you_prefix") if role == "user" else char_name
            said = False
            for ln in content.split("\n"):
                ln = ln.strip()
                if not ln:
                    continue
                if len(ln) > 1 and ln.startswith("*") and ln.endswith("*"):
                    yield ("action", ln[1:-1].strip())
                else:
                    yield ("line", f"{who}: {ln}" if not said else ln)
                    said = True
            yield ("gap", "")

    def _write_txt(self, path):
        lines = [self._export_title(), ""]
        scene = self._export_scene()
        if scene:
            lines += scene + [""]
        lines += ["=" * 48, ""]
        for kind, text in self._export_turns():
            if kind == "action":
                lines.append(f"  *{text}*")
            elif kind == "note":
                lines.append(f"[{t('note_prefix')}: {text}]")
            elif kind == "gap":
                lines.append("")
            else:
                lines.append(text)
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines).rstrip() + "\n")

    def _write_docx(self, path):
        from docx import Document
        doc = Document()
        doc.add_heading(self._export_title(), level=1)
        scene = self._export_scene()
        if scene:
            for s in scene:
                doc.add_paragraph().add_run(s).italic = True
            doc.add_paragraph()
        for kind, text in self._export_turns():
            if kind == "gap":
                continue
            p = doc.add_paragraph()
            if kind == "action":
                p.add_run(text).italic = True
            elif kind == "note":
                p.add_run(f"[{t('note_prefix')}: {text}]").italic = True
            elif ": " in text:
                who, rest = text.split(": ", 1)
                p.add_run(who + ": ").bold = True
                p.add_run(rest)
            else:
                p.add_run(text)
        doc.save(path)

    def _on_send(self):
        if self.mode_value == "group":            # свой планировщик реплик (см. _group_*)
            self._on_send_group()
            return
        self._dyn_queues = None                   # «Диалог»: сводки идут в dyn_new
        if self.generating or self._rebuilding:
            return
        model = self._model_for()
        if self._no_model(model):
            messagebox.showwarning(t("pick_model_title"), t("pick_model_msg"))
            return
        lang = i18n.get_lang()

        inf = self._collect_inference_config(for_request=True)
        think, nudge = self._resolve_reasoning(inf.think)
        structured = bool(inf.structured_dialogue) and self.mode_value == "dialogue"
        if structured:
            nudge = False   # <think>-префикс несовместим с format:json
        # бегущая память - только для диалога
        digest_window = (inf.digest_window or 0) if self.mode_value == "dialogue" else 0

        av_user = av_char = ""     # имена файлов аватарок (только dialogue, см. ниже)

        # --- режим Chat: голый чат без system-промпта; влияют только Settings ---
        if self.mode_value == "chat":
            text = self.chat_msg_box.get("1.0", "end").strip()
            imgs = list(self._chat_images)
            if not text and not imgs:
                return
            if imgs and not self._model_sees_images(model):
                return                                  # алерт показан, вложения остались
            msg = {"role": "user", "content": text}
            if imgs:
                msg["images"] = [b for _n, b in imgs]
            self.history.append(msg)
            self.chat_msg_box.delete("1.0", "end")
            self._chat_clear_images()
            notes = "".join(f"\n{t('chat_img_note', name=n)}" for n, _b in imgs)
            self._append_chat(f"\n\n{t('you_prefix')}: {text}{notes}\n")
            opts = inf.to_options()
            if any(m.get("images") for m in self.history):
                ng = model_params.vision_num_gpu(model)
                if ng is not None:
                    opts["num_gpu"] = ng                # см. model_params.vision_num_gpu
            self.stop_event = threading.Event()
            self._set_generating(True)
            threading.Thread(
                target=self._generate_worker,
                args=(model, list(self.history), self.stop_event, opts,
                      think, inf.keep_alive or None, None, False, 0, "\n\n",
                      inf.digest_prompt, inf.stall_seconds(), ""),
                kwargs={"think_timeout": inf.think_seconds()},
                daemon=True).start()
            return

        # --- story по частям: цепочка запросов, см. story_ui ---
        if self.mode_value == "story" and self._story_parts_on():
            self._story_begin(model, inf, think, nudge)
            return

        # --- story: продолжаем существующую историю, а пересказ ещё не
        # свежий (появились новые непересказанные ходы ЗА ВЫЧЕТОМ последних
        # STORY_RECAP_KEEP_RAW_TURNS - те всегда шлются как есть, дословно)
        # - сначала пересобрать пересказ отдельным скрытым запросом (см.
        # STORY_RECAP_* / _story_recap_worker), и уже ПОСЛЕ этого вызвать
        # _on_send() заново для самой генерации. Текст в story_input (если
        # есть) при этом не трогается - переживёт паузу и будет учтён на
        # повторном вызове.
        if self.mode_value == "story" and self.history \
                and self.story_recap_upto < max(
                    0, len(self.history) - STORY_RECAP_KEEP_RAW_TURNS * 2):
            self._start_story_recap(model, inf)
            return

        if self.mode_value == "dialogue":
            action, reply = self._read_input()
            if not action and not reply:
                return
            self._quiet_cancel()                  # тихая задача не задерживает реплику
            self._q_set_cfg(inf, digest_window)
            forced_done, self._q_force_done = self._q_force_done, False
            if not forced_done and quiet.fold_overdue(len(self.history), self.digested_upto,
                                                      digest_window):
                self._quiet_force(model, self._on_send)   # память отстала - собрать до реплики
                return                                    # (не вышло - реплика всё равно идёт)
            system_prompt = build_system_prompt(
                character=self._active_or_empty("character"),
                environment=self._active_or_empty("environment"),
                scenario=self._stage_prompt_scn(self._active_or_empty("scenario")),
                mode="dialogue",
                system_config=self._active_or_empty("system_config"),
                protagonist=self._active_or_empty("protagonist"),
                extra_details=self.dialogue_details_box.get("1.0", "end").strip(),
                reasoning_nudge=nudge,
                structured_dialogue=structured,
                lang=lang)
            # реплика в истории - в каноничном виде "*действие*\nречь"
            pending_user = "\n".join(p for p in (
                f"*{action}*" if action else "", reply) if p)

            # фото героя/персонажа рядом с репликами (необязательно и
            # отключаемо в Settings); пустая строка = ход без аватарки
            if inf.show_avatars:
                av_user = self._photo_for("protagonist")
                av_char = self._photo_for("character")

            def _commit():
                self.history.append({"role": "user", "content": pending_user})
                self._clear_input()
                self._append_chat("\n\n")   # два отступа перед своим ходом
                self._begin_turn(av_user)
                self._emote_advance("protagonist")   # новая реплика - следующий эмотикон
                if action:
                    self._append_chat(*self._action_piece(action))
                if reply:
                    if action:
                        self._append_chat("\n")
                    self._append_chat(f"{t('you_prefix')}: {reply}\n")
                self._end_turn()
        else:
            system_prompt = build_system_prompt(
                characters=list(self.story_characters),
                scenario=self._story_flat_scn(self._active_or_empty("scenario")),
                mode="story",
                system_config=self._active_or_empty("system_config"),
                protagonist=self._active_or_empty("protagonist"),
                story_size=self._story_size_value(),
                story_details=self.story_details_box.get("1.0", "end").strip(),
                reasoning_nudge=nudge,
                lang=lang)
            note = self.story_input.get("1.0", "end").strip()
            if note:
                pending_user, _marker = note, f"\n[{t('note_prefix')}: {note}]\n"
            elif not self.history:
                pending_user, _marker = t("write_story"), f"\n{t('story_gen_marker')}\n"
            else:
                pending_user, _marker = t("continue_story"), f"\n{t('story_cont_marker')}\n"

            def _commit():
                self._append_chat(_marker)
                self.history.append({"role": "user", "content": pending_user})
                self.story_input.delete("1.0", "end")
                self._update_send_btn_label()

        # --- сборка system-промпта и хвоста истории (одинаково для превью и
        # реального запроса) ---
        def _build_recent(hist):
            sp = system_prompt
            if digest_window > 0:
                # память + живой хвост (с перекрытием - см. recent_start)
                return (system_prompt + memory_block(self.chat_digest, lang),
                        hist[recent_start(self.digested_upto):])
            if self.mode_value == "story" and self.story_recap.strip():
                # пересказ уже собран (или собирается прямо перед этим
                # вызовом, см. проверку выше) - сырым шлём только то, что
                # НЕ покрыто пересказом (обычно - только что закоммиченная
                # реплика pending_user); всё более старое - только пересказом,
                # иначе контекст рос бы с каждым «Продолжить», как раньше
                sp = system_prompt + memory_block(self.story_recap, lang)
                return sp, hist[self.story_recap_upto:]
            return sp, list(hist)

        # --- предпроверка контекста ДО фиксации хода (history/chat_box чисты) ---
        sp0, recent0 = _build_recent(self.history)
        preview = ([{"role": "system", "content": sp0}] + recent0
                   + [{"role": "user", "content": pending_user}])
        opts = inf.to_options()
        verdict = self._preflight_context(preview, inf, opts)
        if verdict == "cancel":
            return
        if verdict == "compress":
            self._compress_example(model, inf, preview)
            return
        # verdict is None (влезает / «продолжить как есть») или "increase"
        # (в opts уже подставлен новый num_ctx)

        _commit()
        self._dyn_limit = inf.dyn_limit()      # предел динамической памяти (Settings)
        sp, recent = _build_recent(self.history)
        messages = self._stage_inject([{"role": "system", "content": sp}] + recent, lang)
        messages = self._wd_inject(messages, lang)

        response_format = STRUCTURED_DIALOGUE_SCHEMA if structured else None
        reply_sep = "\n\n" if self.mode_value == "dialogue" else ""

        # Новый Event на каждую генерацию - переиспользовать один нельзя,
        # иначе он останется выставленным и следующая генерация оборвётся сразу.
        self.stop_event = threading.Event()
        self._emo_blocks = self._emotion_blocks()
        self._set_generating(True)
        threading.Thread(
            target=self._generate_worker,
            args=(model, messages, self.stop_event, opts, think,
                  inf.keep_alive or None, response_format, structured,
                  digest_window, reply_sep, inf.digest_prompt,
                  inf.stall_seconds(), av_char, self._dyn_char(inf)),
            kwargs={"think_timeout": inf.think_seconds()},
            daemon=True).start()



    # ------------------------------------------------ тихие задачи ----
    # См. quiet.py. После реплики «Диалога» (маркер __DONE__ после __REPLY_OK__) и
    # после цепочки реплик «Группы» - _quiet_kick: следующая готовая задача в своём
    # потоке; её результат -> __QUIET__ -> _quiet_done (запись целиком, в главном
    # потоке) -> следующая. Новый ход / очистка / загрузка прерывают задачу.
    def _q_set_cfg(self, inf, n_turns):
        """Настройки хода для тихих задач (как у самой реплики)."""
        self._dyn_limit = inf.dyn_limit()
        self._q_cfg = {"N": n_turns or 0, "prompt": inf.digest_prompt,
                       "dyn_char": self._dyn_char(inf),
                       "opts": inf.to_options(), "keep": inf.keep_alive or None}

    def _q_opts(self, model):
        """Параметры скрытых запросов - как у ПОСЛЕДНЕЙ реплики (num_ctx, num_gpu):
        другой размер контекста заставил бы Ollama перезагрузить модель."""
        got = self._last_req.get(model)
        if got:
            return dict(got[0] or {}), got[1]
        if not self._q_cfg:
            inf = self._collect_inference_config(for_request=True)
            return inf.to_options(), inf.keep_alive or None
        return dict(self._q_cfg.get("opts") or {}), self._q_cfg.get("keep")

    def _quiet_cancel(self):
        if self._q_thread is not None and self._q_thread.is_alive():
            self._q_stop.set()

    def _quiet_reset(self):
        """Диалог очистили / загрузили / память правили: идущая задача прерывается,
        её ответ (старое «поколение») не записывается."""
        self._quiet_cancel()
        self._q_gen += 1
        self._q_tried = set()

    def _quiet_jobs(self, model) -> dict:
        jobs = {}
        if not self._q_forced:
            jobs["wardrobe"] = self._wd_job(model)
        if self.mode_value == "dialogue" and not self.generating:
            jobs["fold"] = self._fold_job(model)
            if not self._q_forced and jobs["fold"] is None:
                jobs["dyn"] = self._dyn_job(model)
        return {k: v for k, v in jobs.items()
                if v is not None and quiet.attempt_key(k, *v[1]) not in self._q_tried}

    def _quiet_kick(self, model=None):
        """(главный поток) Запустить следующую тихую задачу, если она есть."""
        if self._q_thread is not None and self._q_thread.is_alive():
            return
        if (self.generating or self._rebuilding or self._group_running()) and not self._q_forced:
            return
        model = model or self._q_cfg.get("model") or self._model_for()
        self._q_cfg["model"] = model
        jobs = self._quiet_jobs(model)
        kind = quiet.pick({k: True for k in jobs}, forced=bool(self._q_forced))
        if kind is None:
            self._quiet_finish_forced()
            return
        _kind, key, work = jobs[kind]
        key = quiet.attempt_key(kind, *key)
        self._q_tried.add(key)
        stop = self._q_stop = threading.Event()
        gen = self._q_gen
        if not self.generating and kind in ("fold", "dyn"):
            self.gen_status.configure(text=t("st_quiet_memory" if kind == "fold" else "st_quiet_dyn"))

        def run():
            try:
                res = work(stop)
            except Exception as e:                    # noqa: BLE001 - задача не роняет приложение
                self.log_queue.put(self._fmt_log_entry(f"QUIET TASK {kind}: error", str(e)))
                res = None
            self.token_queue.put(("__QUIET__", kind, gen, stop.is_set(), res, key))
        self._q_thread = threading.Thread(target=run, daemon=True)
        self._q_thread.start()

    def _quiet_done(self, kind, gen, stopped, res, key):
        """(главный поток) Тихая задача закончилась: записать результат (если не
        прервана и не устарела) и взять следующую. Прерванную - повторить потом
        (сбой - нет: та же задача в том же состоянии второй раз не идёт)."""
        if self.gen_status.cget("text") in (t("st_quiet_memory"), t("st_quiet_dyn")):
            self.gen_status.configure(text="")
        if gen == self._q_gen and not stopped and res is not None:
            if kind == "wardrobe":
                self._wd_done(*res)
            elif kind == "fold":
                self._fold_commit(res)
            elif kind == "dyn":
                self._dyn_commit(res)
        if stopped:
            self._q_tried.discard(key)
        self.after(10, self._quiet_kick)               # идёт реплика - _quiet_kick подождёт

    def _quiet_force(self, model, then):
        """Сводка памяти слишком отстала: собрать её ДО реплики (интерфейс занят,
        как при сборке раньше), затем `then()`."""
        self._q_forced = then
        self._q_cfg["model"] = model
        self._rebuilding = True
        for b in (self.send_btn, self.clear_btn, self._clear_all_btn,
                  self._mem_rebuild_btn, self.sessions_btn):
            b.configure(state="disabled")
        self.gen_status.configure(text=t("st_memory"))
        self._quiet_kick(model)

    def _quiet_finish_forced(self):
        then, self._q_forced = self._q_forced, None
        if then is None:
            return
        self._rebuilding = False
        for b in (self.send_btn, self.clear_btn, self._clear_all_btn,
                  self._mem_rebuild_btn, self.sessions_btn):
            b.configure(state="normal")
        self.gen_status.configure(text="")
        self._q_force_done = True
        self.after(60, then)

    def _fold_job(self, model):
        """Тихая задача «сводка памяти диалога»: один кусок истории (до N ходов)
        -> сводка; при переполнении - уплотнение старых сводок. Считается на
        копиях, записывается в _fold_commit."""
        N = int(self._q_cfg.get("N") or 0)
        span = quiet.fold_span(len(self.history), self.digested_upto, N)
        if span is None:
            return None
        if self._q_forced and not quiet.fold_overdue(len(self.history), self.digested_upto, N):
            return None
        a, b = span
        seg = [dict(m) for m in self.history[a:b]]
        head0, segs0 = self.mem_head, list(self.mem_segments)
        names = self._mem_names()
        lang = i18n.get_lang()
        msgs = build_segment_summary_messages(self._render_memory(), seg,
                                              system_prompt=self._q_cfg.get("prompt") or "",
                                              lang=lang, clothes=self._wd_mem_clothes(), **names)
        mem_state = self._wd_mem_state
        opts, keep = self._q_opts(model)
        ta, tb = a // 2 + 1, b // 2
        stub = t("mem_segment_stub", a=ta, b=tb)
        titles = (t("log_mem_seg_request", model=model, a=ta, b=tb),
                  t("log_mem_seg_response", model=model, a=ta, b=tb),
                  t("log_mem_consolidate_request", model=model),
                  t("log_mem_consolidate_response", model=model))

        def work(stop):
            text = self._run_hidden(model, msgs, self._mem_opts(opts, 500), keep,
                                    titles[0], titles[1], stop_event=stop)
            if stop.is_set():
                return None
            got = bool((text or "").strip())
            summary = self._wd_check_summary((text or "").strip(), mem_state) or stub
            head, segs = head0, segs0 + [summary]
            while len(segs) > MEM_SEGMENTS_KEEP:
                c_text = self._run_hidden(
                    model, build_consolidation_messages(head, [segs[0]], lang=lang, **names),
                    self._mem_opts(opts, 900), keep, titles[2], titles[3], stop_event=stop)
                if stop.is_set():
                    return None
                if c_text and c_text.strip():
                    head, segs = c_text.strip(), segs[1:]
                elif len(segs) > MEM_SEGMENTS_MAX:
                    head, segs = (head + "\n\n" + segs[0]).strip(), segs[1:]
                else:
                    break                              # попробуем на следующем рубеже
            return a, b, seg, head0, segs0, head, segs, summary, got
        return ("fold", (a, b, len(head0), len(segs0)), work)

    def _fold_commit(self, res):
        """(главный поток) Записать сводку целиком - только если за это время
        ничего не поменялось (история, память, рубеж)."""
        a, b, seg, head0, segs0, head, segs, summary, got = res
        if (self.digested_upto != a or self.history[a:b] != seg
                or self.mem_head != head0 or self.mem_segments != segs0):
            return
        self.mem_head, self.mem_segments, self.digested_upto = head, segs, b
        if got:
            self.dyn_new.append(summary)
            del self.dyn_new[:-dynamic_memory.DYN_NEW_MAX_ITEMS]
        self._render_memory()
        if self._right_tabs.get() == self._tab_memory:
            self._refresh_memory_box()

    def _dyn_job(self, model):
        """Тихая задача «динамическая память персонажа»: накопилось
        DYN_MIN_NEW новых сводок. Записывается в _dyn_commit."""
        char = self._q_cfg.get("dyn_char")
        if char is None or len(self.dyn_new) < dynamic_memory.DYN_MIN_NEW:
            return None
        consumed, old = list(self.dyn_new), char.dyn_memory
        prot = self.active.get("protagonist")
        lang = i18n.get_lang()
        limit = self._dyn_limit
        mode = dynamic_memory.choose_mode(old, limit, lang)
        msgs = dynamic_memory.build_messages(
            char.name, getattr(prot, "name", "") or "", old, consumed, limit=limit,
            lang=lang, rules=getattr(char, "dyn_prompt", ""), mode=mode)
        if mode == "delta":
            schema, num_predict = dynamic_memory.DYN_DELTA_SCHEMA, 900
        else:
            schema, num_predict = dynamic_memory.DYN_SCHEMA, int(limit / 1.5) + 600
        opts, keep = self._q_opts(model)
        name = char.name or "?"

        def work(stop):
            text = self._run_hidden(
                model, msgs, self._mem_opts(opts, num_predict), keep,
                t("log_dyn_request", name=name, model=model) + f" [{mode}]",
                t("log_dyn_response", name=name, model=model) + f" [{mode}]",
                stop_event=stop, response_format=schema)
            if stop.is_set():
                return None
            status, new = dynamic_memory.interpret_reply(text, old, limit, lang, mode)
            return char, old, consumed, status, new
        return ("dyn", (char.id, len(consumed), len(old or "")), work)

    def _dyn_commit(self, res):
        char, old, consumed, status, new = res
        name = char.name or "?"
        if char.dyn_memory != old or self.dyn_new[:len(consumed)] != consumed:
            return                       # память правили / сводки сменились - в другой раз
        if status == "changed":
            char.dyn_memory = new
            self._apply_dyn_memory(char.id, new)
            self._append_log(self._fmt_log_entry(t("log_dyn_updated", name=name, chars=len(new)), new))
        elif status == "same":
            self._append_log(self._fmt_log_entry(t("log_dyn_same", name=name), ""))
        else:
            self._append_log(self._fmt_log_entry(t("log_dyn_failed", name=name), ""))
        if status != "fail":
            del self.dyn_new[:len(consumed)]

    # ------------------------------------------------ «Кто во что одет» ----
    # См. wardrobe.py. Список - в поле на вкладке «Сцена» (по строке на человека),
    # в каждый запрос реплики идёт справкой в конце последней реплики героя. Раз в
    # wardrobe.TRACK_EVERY реплик персонажа скрытый запрос обновляет список - уже
    # ПОСЛЕ показанной реплики, пока пользователь её читает. Пользователь отправил
    # новый ход раньше, чем учёт закончился, - учёт прерывается и повторится после
    # следующей реплики (охватит и её): ждать его не приходится никогда.
    # Поля - по одному на человека: герой и персонажи сцены, плюс те, у кого в
    # списке что-то осталось от прежнего состава (чтобы вещи не пропадали молча;
    # очищенное поле такого человека исчезает при следующей смене состава).
    # Наружу список по-прежнему текстом «Имя: вещь, вещь» по строкам.
    def _wd_text(self) -> str:
        lines = []
        for name, _row, box in getattr(self, "_wd_rows", []):
            v = " ".join(box.get("1.0", "end-1c").split())
            if v:
                lines.append(f"{name}: {v}")
        return "\n".join(lines)

    def _wd_set_text(self, text):
        state = wardrobe.parse_text(text or "")
        names = self._wd_names()
        self._wd_build_rows(names + [n for n in state if n not in names])
        nothing = wardrobe.nothing_word(i18n.get_lang())
        for name, _row, box in self._wd_rows:
            box.delete("1.0", "end")
            if name in state:
                box.insert("1.0", ", ".join(state[name]) or nothing)

    def _wd_sync_rows(self):
        """Состав сцены сменился - поля под новый состав, вещи сохраняются."""
        if getattr(self, "_wd_rows", None) is None:
            return
        names = self._wd_names()
        text = self._wd_text()
        extra = [n for n in wardrobe.parse_text(text) if n not in names]
        if [n for n, _r, _b in self._wd_rows] != names + extra:
            self._wd_set_text(text)

    def _wd_build_rows(self, names):
        if [n for n, _r, _b in self._wd_rows] != names:
            for _n, row, _b in self._wd_rows:
                row.destroy()
            self._wd_rows = []
            cast = set(self._wd_names())
            for name in names:
                row = ctk.CTkFrame(self._wd_rows_frame, fg_color="transparent")
                row.pack(fill="x", pady=(0, PAD_TIGHT))
                lbl = ctk.CTkLabel(row, text=f"{name}:", anchor="w",
                                   font=ctk.CTkFont(size=12, weight="bold"))
                if name not in cast:            # уже не на сцене: вещи остались в списке
                    lbl.configure(text_color="gray")
                lbl.pack(fill="x")
                box = ctk.CTkTextbox(row, height=44, wrap="word")
                box.pack(fill="x")
                self._wd_rows.append((name, row, box))
        if names:
            self._wd_empty_lbl.pack_forget()
        else:
            self._wd_empty_lbl.pack(fill="x")

    def _wd_state(self) -> dict:
        return wardrobe.parse_text(self._wd_text())

    def _wd_active(self) -> bool:
        return (bool(self._wd_on_var.get()) and self.mode_value in ("dialogue", "group")
                and bool(self._wd_state()))

    def _wd_toggle(self):
        self._wd_open = not self._wd_open
        self._wd_render_open()

    def _wd_render_open(self):
        if self._wd_open:
            self._wd_body.pack(fill="x")
        else:
            self._wd_body.pack_forget()
        self._wd_toggle_btn.configure(text=t("wd_hide" if self._wd_open else "wd_show"))
        rc = getattr(self._preset_panel, "_autohide_recheck", None)
        if rc:
            rc()

    def _wd_cancel(self):
        self._quiet_cancel()

    def _wd_reset(self, back_to_start=False):
        """Новый диалог: учёт с нуля; back_to_start - вернуть список, каким он был
        к первой реплике (после «Очистить»)."""
        self._wd_cancel()
        self._wd_upto = 0
        self._wd_gone = {}
        if back_to_start and self._wd_start is not None:
            self._wd_set_text(self._wd_start)
        self._wd_start = None

    def _wd_inject(self, messages, lang):
        """(главный поток, ход уже в истории) Справка «сейчас надето» в запрос."""
        self._wd_mem_clothes()                  # для сводки памяти внутри хода («Группа»)
        if not self._wd_active():
            return messages
        self._quiet_cancel()                    # учёт не должен задерживать реплику
        if self._wd_start is None or len(self.history) <= 1:
            self._wd_start = self._wd_text()
        state = self._wd_state()
        if not wardrobe.has_items(state):
            return messages
        lag = len(self.history) - 1 > self._wd_upto     # есть ещё не учтённые реплики
        return wardrobe.add_note(messages, wardrobe.note(state, lag, lang))

    def _wd_mem_clothes(self) -> str:
        """(главный поток) Список «кто во что одет» для сводки памяти диалога
        (prompt_builder.SEGMENT_CLOTHES_RULE): память не ведёт его второй раз.
        Пусто - учёт выключен. Копия - в `_wd_clothes` для фоновых потоков."""
        state = self._wd_state() if self._wd_active() else {}
        has = wardrobe.has_items(state)
        self._wd_clothes = wardrobe.worn_text(state, i18n.get_lang()) if has else ""
        self._wd_mem_state = (({w: list(v) for w, v in state.items()},
                               {w: list(v) for w, v in self._wd_gone.items()}) if has else ({}, {}))
        return self._wd_clothes

    def _wd_check_summary(self, summary, mem_state):
        """(любой поток) Сводка памяти: вычеркнуть «снятая вещь на ней»
        (wardrobe.strip_gone_claims), вычеркнутое - в Logs."""
        state, gone = mem_state
        text, dropped = wardrobe.strip_gone_claims(summary, state, gone)
        if dropped:
            self.log_queue.put(self._fmt_log_entry(t("log_wd_mem_drop"), "\n".join(dropped)))
        return text or summary

    def _wd_speaker(self, m) -> str:
        if m.get("speaker"):
            return m["speaker"]
        obj = self.active.get("protagonist" if m.get("role") == "user" else "character")
        return (obj.name if obj and obj.name else "") or (
            t("you_prefix") if m.get("role") == "user" else "?")

    def _wd_job(self, model):
        """(главный поток) Тихая задача «обновить список одежды», если пора:
        с прошлого учёта накопилось wardrobe.TRACK_EVERY реплик персонажа."""
        if not self._wd_active():
            return None
        self._wd_upto = min(self._wd_upto, len(self.history))
        seg = self.history[self._wd_upto:]
        if sum(m.get("role") == "assistant" for m in seg) < wardrobe.TRACK_EVERY:
            return None
        upto = len(self.history)
        seg = seg[-wardrobe.MAX_LINES:]
        lines = [(self._wd_speaker(m), m.get("content") or "") for m in seg]
        state = self._wd_state()
        gone = wardrobe.clean_gone(self._wd_gone, state)
        lang = i18n.get_lang()
        msgs = wardrobe.build_track_messages(state, gone, lines, lang)
        fmt = wardrobe.track_schema(state, gone, lang)
        opts, keep = self._q_opts(model)
        opts = wardrobe.options(opts, wardrobe.TRACK_TOKENS)
        text0 = self._wd_text()

        def work(stop):
            raw = self._run_hidden(model, msgs, opts, keep, t("log_wd_req"), t("log_wd_resp"),
                                   stop_event=stop, response_format=fmt)
            return raw, text0, state, gone, lines, upto, lang
        return ("wardrobe", (upto, self._wd_upto, text0), work)

    def _wd_done(self, raw, text0, state, gone, lines, upto, lang):
        """(главный поток) Ответ учёта. Пользователь успел поправить список -
        его правка главнее."""
        if raw is None or upto > len(self.history):
            return
        self._wd_upto = upto
        if self._wd_text() != text0:
            return
        new, gone2, changed = wardrobe.apply_reply(raw, state, gone, lines, lang)
        self._wd_gone = gone2
        if changed:
            self._wd_set_text(wardrobe.format_text(new))

    def _wd_names(self) -> list:
        """Кто на сцене: герой и персонажи режима (имена пресетов)."""
        blocks = ["protagonist", "character"] + (
            ["character2", "character3"] if self.mode_value == "group" else [])
        out = []
        for b in blocks:
            obj = self.active.get(b)
            n = (obj.name or "").strip() if obj else ""
            if n and n not in out:
                out.append(n)
        return out

    def _wd_scene_text(self) -> str:
        """Всё, от чего зависит одежда: место, погода, сценарий, внешность."""
        parts = []
        env = self.active.get("environment")
        if env:
            parts.append("; ".join(x for x in (env.name, env.location, env.time_of_day,
                                               env.weather, env.atmosphere) if x))
        scn = self._stage_prompt_scn(self.active.get("scenario"))
        if scn:
            parts.append("\n".join(x for x in (scn.base_scenario, scn.additional_params) if x))
        blocks = ["protagonist", "character"] + (
            ["character2", "character3"] if self.mode_value == "group" else [])
        for b in blocks:
            obj = self.active.get(b)
            if obj and obj.name:
                parts.append(f"{obj.name}: " + " ".join(
                    x for x in (obj.appearance, (obj.biography or "")[:600]) if x))
        details = self.dialogue_details_box.get("1.0", "end").strip()
        if details:
            parts.append(details)
        return "\n\n".join(p for p in parts if p.strip())

    def _wd_suggest(self):
        if self._wd_suggesting:
            return
        names = self._wd_names()
        if not names:
            messagebox.showinfo(t("wd_title"), t("wd_no_names"))
            return
        model = self._model_for()
        if self._no_model(model):
            messagebox.showwarning(t("pick_model_title"), t("pick_model_msg"))
            return
        cur = self._wd_text().strip()
        if cur and cur != self._wd_last_suggest.strip() and not messagebox.askyesno(
                t("wd_title"), t("wd_replace_q")):
            return
        lang = i18n.get_lang()
        msgs = wardrobe.build_suggest_messages(names, self._wd_scene_text(), lang)
        inf = self._collect_inference_config(for_request=True)
        opts = wardrobe.options(inf.to_options(), wardrobe.SUGGEST_TOKENS)
        opts["temperature"] = 0.7                     # «ещё раз» - другой вариант
        keep = inf.keep_alive or None
        self._wd_suggesting = True
        self._wd_suggest_btn.configure(state="disabled", text=t("wd_suggesting"))

        def work():
            raw = self._run_hidden(model, msgs, opts, keep, t("log_wd_sug_req"),
                                   t("log_wd_sug_resp"),
                                   response_format=wardrobe.suggest_schema(names))
            self.token_queue.put(("__WD_SUGGEST__", raw, names))
        threading.Thread(target=work, daemon=True).start()

    def _wd_suggest_done(self, raw, names):
        self._wd_suggesting = False
        self._wd_suggest_btn.configure(state="normal", text=t("wd_suggest"))
        got = wardrobe.parse_suggest(raw, names)
        if not got:
            messagebox.showwarning(t("wd_title"), t("wd_suggest_fail"))
            return
        text = wardrobe.format_text({n: got.get(n, []) for n in names})
        self._wd_set_text(text)
        self._wd_last_suggest = text
        self._wd_gone = {}
        if not self.history:
            self._wd_start = None

    # ------------------------------------------------ режим «Группа» ----
    # Два персонажа + герой-наблюдатель (см. group_chat.py). Один запрос =
    # одна реплика одного персонажа; кто говорит дальше - решает КОД по полю
    # `to` ответа (кому адресована реплика). Состояние планировщика - `_group`:
    #   running      - идёт «цепочка» реплик (после реплики героя / «▶ Авто» / «⏭ Шаг»);
    #   auto         - автодиалог (цепочка до лимита реплик), иначе короткая цепочка;
    #   pause        - мягкая пауза: цепочка остановится ПОСЛЕ текущей реплики;
    #   chain_left   - сколько реплик персонажей ещё можно в этой цепочке;
    #   queue        - кому ОБЯЗАТЕЛЬНО ответить (после «Всем» от героя);
    #   next         - кто говорит следующим;
    #   pending_hero - реплика героя, набранная во время генерации (встанет после текущей);
    #   hero_skipped - к герою обратились, а он промолчал (для директивы модели).
    @staticmethod
    def _group_blank():
        return {"running": False, "auto": False, "pause": False, "chain_left": 0,
                "queue": [], "next": None, "pending_hero": None, "hero_skipped": False,
                "first": False, "wait_job": None, "limit": 0, "done": 0}

    def _group_running(self) -> bool:
        return bool(self._group.get("running"))

    def _group_roster(self) -> dict:
        """Состав сцены. `in_scene` - [(слот, имя, объект)] незаглушённых
        персонажей, `active` - их имена, `solo` - имя, если такой один;
        `err` - код ошибки состава (см. group_chat.roster_error)."""
        hero_obj = self.active.get("protagonist")
        hero = ((hero_obj.name or "").strip() if hero_obj else "") or t("lbl_you")
        slots = []
        for b in self._group_blocks():
            o = self.active.get(b)
            slots.append((b, (o.name or "").strip() if o else "", o))
        err = group_chat.roster_error(hero, [n for _b, n, _o in slots])
        in_scene = [s for s in slots if not self._group_muted.get(s[0])]
        active = [n for _b, n, _o in in_scene]
        return {"hero_obj": hero_obj, "hero": hero, "err": err,
                "in_scene": in_scene, "active": active,
                "muted_names": [s[1] for s in slots if s not in in_scene],
                "solo": active[0] if len(active) == 1 else "",
                "hero_muted": bool(self._group_muted.get("protagonist")) and len(active) >= 2}

    def _group_to_name(self) -> str:
        """Выбранный адресат реплики героя: имя персонажа или "" (= всем)."""
        v = self._group_to_var.get()
        solo = self._group_roster()["solo"]
        if solo:
            return solo                          # остальные заглушены - говорить можно только с этим
        return "" if v == t("group_to_all") else v

    def _refresh_group_to_menu(self):
        """Список адресатов под выбранных персонажей: [имена..., Всем]."""
        r = self._group_roster()
        values = [n for n in r["active"] if n]
        if len(r["active"]) >= 2:
            values.append(t("group_to_all"))     # «Всем» - только когда есть кому ответить кроме одного
        if not values:
            values = [t("group_to_all")]
        self._group_to_menu.configure(values=values)
        if self._group_to_var.get() not in values:
            self._group_to_var.set(values[0])

    def _sync_group_ui(self):
        """Кнопки автодиалога под текущее состояние планировщика."""
        g = self._group
        busy = g["running"] or self.generating
        try:
            if g["running"]:
                if g["pause"]:
                    self._group_auto_btn.configure(text=t("group_pausing_btn"), state="disabled")
                else:
                    self._group_auto_btn.configure(text=t("group_pause_btn"), state="normal")
            else:
                self._group_auto_btn.configure(
                    text=t("group_auto_btn"),
                    state="disabled" if (self.generating or self._rebuilding) else "normal")
            # при мьюте кнопки НЕ отключены: клик показывает алерт, почему автодиалога нет
            self._group_step_btn.configure(
                state="disabled" if (busy or self._rebuilding) else "normal")
        except tk.TclError:
            pass

    def _group_stop_chain(self, reason=None):
        """Остановить цепочку реплик. reason: "paused" / "limit" / "wait:<имя>"
        / None - что показать в статусе."""
        g = self._group
        self._group_cancel_wait()
        g.update(running=False, auto=False, pause=False, chain_left=0, queue=[],
                 next=None, hero_skipped=False, first=False)
        self._refresh_busy_buttons()           # цепочка кончилась - кнопки снова доступны
        txt = ""
        if reason == "paused":
            txt = t("st_group_paused")
        elif reason == "limit":
            txt = t("st_group_limit", n=g["limit"])
        elif reason and reason.startswith("wait:"):
            txt = t("st_group_wait_hero", name=reason[5:])
        if not self.generating:
            self.gen_status.configure(text=txt)

    def _group_cancel(self):
        """«Стоп»/смена режима: убить цепочку; набранную во время генерации
        реплику героя вернуть в поля ввода (чтобы текст не пропал)."""
        g = self._group
        pend = g.get("pending_hero")
        g["pending_hero"] = None
        if pend:
            act, reply, _to = pend
            if act and not self.act_box.get("1.0", "end").strip():
                self.act_box.insert("1.0", act)
            if reply and not self.reply_box.get("1.0", "end").strip():
                self.reply_box.insert("1.0", reply)
        self._group_stop_chain(None)

    def _group_check_ready(self) -> bool:
        """Модель выбрана и состав сцены корректен (иначе - сообщение)."""
        if self._no_model(self.model_var.get()):
            messagebox.showwarning(t("pick_model_title"), t("pick_model_msg"))
            return False
        err = self._group_roster()["err"]
        if err:
            messagebox.showwarning(t("group_err_title"), t(f"group_err_{err}"))
            return False
        return True

    # ---- реплика героя ----
    def _on_send_group(self):
        if self._rebuilding:
            return
        action, reply = self._read_input()
        if not action and not reply:
            return
        if not self._group_check_ready():
            return
        if self._group_roster()["hero_muted"]:
            messagebox.showinfo(t("group_err_title"), t("group_err_hero_muted_send"))
            return
        to = self._group_to_name()
        g = self._group
        if g.get("wait_job") and not self.generating:
            # пауза между репликами: ответ героя уходит сразу, цепочка - заново
            self._group_stop_chain(None)
            self._group_hero_turn(action, reply, to)
            return
        if self.generating or g["running"]:
            # герой вмешался посреди цепочки: его реплика встанет СРАЗУ после
            # текущей, цепочка после неё начнётся заново (отвечает адресат)
            g["pending_hero"] = (action, reply, to)
            g["pause"] = True
            self._clear_input()
            self.gen_status.configure(text=t("st_group_pending"))
            self._sync_group_ui()
            return
        self._group_hero_turn(action, reply, to)

    def _group_hero_turn(self, action, reply, to):
        """Записать реплику героя и запустить ответы персонажей."""
        r = self._group_roster()
        canon = "\n".join(p for p in (f"*{action}*" if action else "", reply) if p)
        entry = {"role": "user", "content": canon, "speaker": r["hero"], "to": to}
        self.history.append(entry)
        inf = self._collect_inference_config(for_request=True)
        av = self._photo_for("protagonist") if inf.show_avatars else ""
        self._clear_input()
        self._append_chat("\n\n")
        self._begin_turn(av)
        self._append_chat(group_chat.label(entry, lang=i18n.get_lang()) + "\n", self._speaker_tag)
        if action:
            self._append_chat(*self._action_piece(action))
        if reply:
            if action:
                self._append_chat("\n")
            self._append_chat(reply + "\n")
        self._end_turn()
        self._group_back.pop("protagonist", None)        # заговорил сам - его уже видят
        queue = group_chat.after_hero(to, r["active"], self.history)
        g = self._group
        g.update(running=True, auto=False, pause=False,
                 chain_left=group_chat.MANUAL_CHAIN, next=queue.pop(0),
                 queue=queue, hero_skipped=False, first=True, pending_hero=None)
        self._group_run_next()

    # ---- автодиалог / шаг ----
    def _on_group_auto(self):
        g = self._group
        if g["running"]:
            if g.get("wait_job") and not self.generating:
                self._group_stop_chain("paused")  # идёт пауза между репликами - встаём сразу
                self._sync_group_ui()
                return
            g["pause"] = True                    # мягкая пауза после текущей реплики
            self._sync_group_ui()
            return
        self._group_start_free(auto=True)

    def _on_group_step(self):
        if self._group["running"] or self.generating or self._rebuilding:
            return
        self._group_start_free(auto=False)

    def _group_start_free(self, auto: bool):
        """Персонажи говорят сами: «▶ Авто» (до лимита реплик) или «⏭ Шаг»
        (одна реплика). Кто первым - group_chat.pick_start."""
        if self.generating or self._rebuilding or not self._group_check_ready():
            return
        r = self._group_roster()
        if r["solo"]:                        # остальные заглушены: самому по себе говорить некому
            messagebox.showinfo(t("group_err_title"),
                                t("group_err_muted_noauto", muted=", ".join(r["muted_names"]),
                                  active=r["solo"]))
            return
        speaker, skipped = group_chat.pick_start(r["active"], r["hero"], self.history)
        if r["hero_muted"]:
            skipped = False                  # к герою не обращаются - и «промолчал» не говорим
        limit = group_chat.clamp_turns(self._group_turns_var.get()) if auto else 1
        self._group_turns_var.set(str(group_chat.clamp_turns(self._group_turns_var.get())))
        self._group.update(running=True, auto=auto, pause=False, chain_left=limit, limit=limit, done=0,
                           queue=[], next=speaker, hero_skipped=skipped, first=True)
        self._group_run_next()

    # ---- цепочка реплик ----
    def _group_apply_limit(self):
        """Автодиалог идёт по ТЕКУЩЕМУ значению поля «Лимит реплик»: его можно
        поднять или опустить на ходу. Считаются все реплики с нажатия «▶ Авто»."""
        g = self._group
        if g["auto"]:
            g["limit"] = group_chat.typed_turns(self._group_turns_var.get()) or g["limit"]
            g["chain_left"] = g["limit"] - g["done"]

    def _group_run_next(self):
        g = self._group
        if g["pause"]:
            self._group_stop_chain("paused")
            return
        self._group_apply_limit()
        if g["auto"] and g["chain_left"] <= 0 and time.monotonic() - self._group_turns_edited < 2:
            g["wait_job"] = self.after(700, self._group_wait_done)   # число ещё печатают («5» из «50»)
            return
        if g["chain_left"] <= 0:
            self._group_stop_chain("limit" if g["auto"] else None)
            return
        speaker = g["next"]
        if not speaker or not self._group_begin_turn(speaker, g.get("hero_skipped", False)):
            self._group_stop_chain(None)
            return
        g["hero_skipped"] = False
        g["first"] = False

    def _group_begin_turn(self, speaker: str, hero_skipped: bool = False) -> bool:
        """Собрать запрос реплики `speaker` и запустить воркер. False - не
        вышло (нет модели, плохой состав сцены, отмена в проверке контекста)."""
        if not self._group_check_ready():
            return False
        r = self._group_roster()
        lang = i18n.get_lang()
        inf = self._collect_inference_config(for_request=True)
        think, _nudge = self._resolve_reasoning(inf.think)   # structured: просьбы рассуждать в промпте нет
        self._dyn_limit = inf.dyn_limit()
        digest_window = inf.digest_window or 0
        block = next((b for b, name, _o in r["in_scene"] if group_chat.same(name, speaker)), None)
        if block is None:
            return False                      # заглушён или убран из сцены - не говорит
        # у каждого персонажа может быть своя модель - и свои рекомендованные
        # параметры / размышления этой модели
        model = self._model_for(block)
        inf = self._collect_inference_config(for_request=True, model=model, block=block)
        think, _nudge = self._resolve_reasoning(inf.think, model)
        others = ([] if r["hero_muted"] else [r["hero"]]) + [
            n for n in r["active"] if not group_chat.same(n, speaker)]
        in_scene = [o for _b, _n, o in r["in_scene"]]
        # ОБЩИЙ system-промпт (одинаков для всех говорящих -> кэш промпта Ollama),
        # «чей ход» - в конце единственного user-сообщения
        system_prompt = build_group_system_prompt(
            in_scene, r["hero_obj"],
            environment=self.active.get("environment"),
            scenario=self._stage_prompt_scn(self.active.get("scenario")),
            system_config=self.active.get("system_config"),
            extra_details=self.dialogue_details_box.get("1.0", "end").strip(), lang=lang)
        sp = system_prompt
        recent = list(self.history)
        if digest_window > 0:
            # память + живой хвост (с перекрытием - см. recent_start)
            sp = system_prompt + memory_block(self.chat_digest, lang)
            # втроём круг длиннее - и хвост длиннее (4 реплики на персонажа)
            recent = self.history[recent_start(
                self.digested_upto, max(MEM_KEEP_RAW_ENTRIES, 4 * len(r["active"]))):]
        # длина реплики - случайная на каждый ход (короткая/средняя/развёрнутая),
        # см. group_chat.pick_length; смотрим по ВСЕЙ истории, не только по хвосту
        # средняя длина - ползунок на панели «Сцена» (все потолки от неё)
        avg = group_chat.clamp_reply_len(self._group_len_var.get())
        length = group_chat.pick_length(self.history, speaker, avg=avg)
        speech_cap, np_cap = group_chat.length_limits(length, avg)
        self._quiet_cancel()
        messages = [{"role": "system", "content": sp},
                    {"role": "user", "content": group_chat.build_user_message(
                        recent, speaker, r["hero"], lang, hero_skipped=hero_skipped,
                        length=length, avg=avg, hero_muted=r["hero_muted"],
                        back=self._group_back_names(r))}]
        messages = self._stage_inject(messages, lang)
        messages = self._wd_inject(messages, lang)
        opts = inf.to_options()
        # реплика короткая: без потолка модель иногда уходила в бесконечный повтор
        # внутри JSON (минуты ожидания, «стена текста»); потолок - по классу длины,
        # меньший лимит из Settings сохраняем
        cur_np = opts.get("num_predict")
        opts["num_predict"] = (min(cur_np, np_cap)
                               if isinstance(cur_np, int) and cur_np > 0
                               else np_cap)
        if self._group.get("first"):
            # размер контекста проверяем на ПЕРВОЙ реплике цепочки (диалог выбора
            # без «сжать пример»: он завязан на режим «Диалог»)
            if self._preflight_context(messages, inf, opts, allow_compress=False) in (
                    "cancel", "compress"):
                return False
        targets = self._dyn_targets(inf)
        self._dyn_queues = [q for _c, q in targets]    # куда `_fold_segment` кладёт сводки
        # собеседник остался один (мьют) - «всем» в списке адресатов не нужно
        allow_all = len(others) >= 2
        group = {"speaker": speaker, "others": others, "lang": lang, "block": block,
                 "targets": targets, "length": length, "speech_cap": speech_cap,
                 "action_cap": group_chat.action_limit(avg), "allow_all": allow_all}
        # в Logs видно, какая длина выпала этому ходу (проверка рандома)
        self.log_queue.put(self._fmt_log_entry(
            f"GROUP: {speaker} - length {length} (speech <= {speech_cap} chars, "
            f"num_predict {opts['num_predict']})", ""))
        av = self._photo_for(block) if inf.show_avatars else ""
        self.stop_event = threading.Event()
        self._emo_blocks = self._emotion_blocks()
        self._set_generating(True)
        self.gen_status.configure(text=t("st_group_turn", name=speaker))
        threading.Thread(
            target=self._generate_worker,
            args=(model, messages, self.stop_event, opts, think,
                  inf.keep_alive or None,
                  group_chat.group_schema(others, lang, allow_all=allow_all), True,
                  digest_window, "\n\n", inf.digest_prompt, inf.stall_seconds(), av, None),
            kwargs={"think_timeout": inf.think_seconds(), "group": group},
            daemon=True).start()
        return True

    def _group_after_turn(self, info: dict):
        """(главный поток) Реплика закончена: решить, что дальше."""
        g = self._group
        if not g["running"]:
            return                                    # остановили («Стоп»)
        pend = g["pending_hero"]
        if pend:                                       # герой вмешался: его реплика первой
            g["pending_hero"] = None
            self._group_stop_chain(None)
            self._group_hero_turn(*pend)
            return
        if not info.get("ok"):
            self._group_stop_chain(None)
            return
        if not info.get("stage_done") and self._stage_tick(
                info.get("model") or self.model_var.get(),
                lambda: self._group_after_turn({**info, "stage_done": True})):
            return                                     # судья думает / автопауза этапа
        g["chain_left"] -= 1
        g["done"] += 1
        self._group_apply_limit()
        r = self._group_roster()
        left = group_chat.back_tick(self._group_back_names(r), info["speaker"], info.get("to", ""))
        blocks = {n: b for b, n, _o in r["in_scene"]} | {r["hero"]: "protagonist"}
        self._group_back = {blocks[n]: k for n, k in left.items()}
        kind, who = group_chat.after_char(info["speaker"], info.get("to", ""),
                                          r["active"], r["hero"], g["queue"],
                                          self.history, hero_muted=r["hero_muted"])
        if kind == "stop":                    # остальные заглушены: цепочка закончилась
            self._group_stop_chain(None)
            return
        if kind == "hero":
            self._group_stop_chain("wait:" + info["speaker"])
            return
        if g["queue"] and group_chat.same(g["queue"][0], who):
            g["queue"].pop(0)
        else:
            silent = group_chat.overlooked(who, info["speaker"], r["active"], self.history)
            if silent:                         # третий давно молчит: он, потом адресат
                g["queue"] = [who]
                who = silent
        g["next"] = who
        delay = group_chat.clamp_reply_delay(self._group_delay_var.get())
        if delay <= 0 or g["pause"] or g["chain_left"] <= 0:
            self._group_run_next()
            return
        # пауза между репликами (ползунок): успеть прочитать
        g["wait_job"] = self.after(delay * 1000, self._group_wait_done)
        self.gen_status.configure(text=t("st_group_next_in", n=delay))

    # ------------------------------------------------ «детальный сценарий» ----
    # Этапы сценария (scenario_stages): в промпт - только пройденные/текущий этап,
    # у конца запроса - короткое напоминание о текущем; после каждой реплики
    # персонажа («Диалог», «Группа») - счётчик и, если надо, скрытый запрос «судье».
    def _stage_fix(self):
        scn = self._stage_scn()
        n = len(getattr(scn, "stages", []) or [])
        self._stage = scenario_stages.clean_state(self._stage, n, len(self.history))

    def _stage_prompt_scn(self, scn):
        """Копия сценария с номером текущего этапа (для prompt_builder)."""
        if not scenario_stages.active(scn):
            return scn
        self._stage_fix()
        c = copy.copy(scn)
        c.current_stage = self._stage["idx"]
        return c

    def _stage_inject(self, messages, lang):
        """Заметка о текущем этапе у конца запроса (в историю чата не попадает)."""
        scn = self.active.get("scenario")
        if not scenario_stages.active(scn) or self.mode_value in ("chat", "story"):
            return messages
        self._stage_fix()
        return scenario_stages.inject_reminder(
            messages, scenario_stages.reminder(scn, self._stage, lang))

    def _stage_refresh(self):
        bar = getattr(self, "_stage_bar", None)
        if bar is None:
            return
        scn = self._stage_scn()
        if (not scenario_stages.active(scn) or self.mode_value == "chat"
                or self.mode_value == "story" and not self._story_parts_var.get()):
            if bar.winfo_manager():
                bar.pack_forget()
            return
        if not bar.winfo_manager():
            bar.pack(side="left", padx=PAD, pady=PAD_TIGHT, after=self.active_label)
        self._stage_fix()
        st = self._stage
        n = len(scn.stages)
        stage = scn.stages[st["idx"]]
        if st["done"]:
            txt = t("stage_done_lbl", n=n)
        else:
            replies = scenario_stages.replies_since(self.history, st["start"])
            title = stage["title"] or t("stage_untitled", i=st["idx"] + 1)
            if len(title) > 28:
                title = title[:27] + "…"
            if self.mode_value == "story":
                _p, done, g, _total, _w = self._story_numbers(scn)
                cnt = t("stage_paras_cnt", n=done, need=g["target"])
            elif scenario_stages.mode_of(scn) == "replace" and stage["check"]:
                cnt = f"{replies} ({stage['min']}–{stage['max']})"
            else:
                cnt = f"{replies}/{stage['min']}"
            txt = t("stage_bar_lbl", i=st["idx"] + 1, n=n, title=title, cnt=cnt)
            if st["paused"]:
                txt += "  " + t("stage_paused_lbl")
        self._stage_label.configure(
            text=txt, text_color=("#B04A00", "#FFA040") if st["paused"] else ("gray10", "gray90"))

    def _stage_apply(self, what):
        scn = self._stage_scn()
        if not scenario_stages.active(scn) or what in ("none", "check"):
            self._stage_refresh()
            return
        if what in ("advance", "finish"):
            self._stage = scenario_stages.advance(self._stage, len(self.history), len(scn.stages))
            if what == "finish":
                self.gen_status.configure(text=t("st_stage_done"))
            else:
                st = scn.stages[self._stage["idx"]]
                self.gen_status.configure(text=t(
                    "st_stage_next", title=st["title"] or t("stage_untitled", i=self._stage["idx"] + 1)))
        elif what == "pause":
            self._stage = {**self._stage, "paused": True}
            self.gen_status.configure(text=t("st_stage_pause"))
        self._stage_refresh()

    def _stage_tick(self, model, cont):
        """(главный поток) Персонаж ответил. -> True, если продолжение (`cont`)
        будет вызвано позже (ждём «судью» / автопауза в «Группе»)."""
        scn = self.active.get("scenario")
        if not scenario_stages.active(scn) or self.mode_value not in ("dialogue", "group"):
            return False
        self._stage_fix()
        if self._stage.get("fresh"):
            self._stage = {**self._stage, "fresh": False}   # о переходе уже сказали
        replies = scenario_stages.replies_since(self.history, self._stage["start"])
        what = scenario_stages.decide(scn, self._stage, replies)
        if what != "check":
            self._stage_apply(what)
            return False
        self._stage_token += 1
        tok = self._stage_token
        self._stage_conts[tok] = (cont, replies, self._stage["idx"])
        stage = scn.stages[self._stage["idx"]]
        msgs = scenario_stages.judge_messages(stage, self.history, i18n.get_lang())
        opts, keep_alive = self._last_req.get(model) or ({}, None)
        o = {k: v for k, v in (opts or {}).items() if k == "num_ctx"}   # без перезагрузки модели
        o.update(temperature=0, num_predict=8)
        self.gen_status.configure(text=t("st_stage_judge"))
        self._stage_refresh()

        def work():
            txt = self._run_hidden(model, msgs, o, keep_alive,
                                   t("log_stage_judge_req"), t("log_stage_judge_resp"))
            self.token_queue.put(("__STAGE_JUDGE__", tok, scenario_stages.parse_judge(txt)))
        threading.Thread(target=work, daemon=True).start()
        return cont is not None

    def _stage_judge_done(self, tok, yes):
        entry = self._stage_conts.pop(tok, None)
        if entry is None:
            return
        cont, replies, idx = entry
        scn = self.active.get("scenario")
        if tok == self._stage_token and scenario_stages.active(scn) \
                and self._stage.get("idx") == idx and not self._stage.get("done"):
            what = scenario_stages.after_judge(scn, self._stage, yes, replies)
            if what == "none" and self.gen_status.cget("text") == t("st_stage_judge"):
                self.gen_status.configure(text="")
            self._stage_apply(what)
            if what == "pause" and self.mode_value == "group":
                self._group_stop_chain(None)          # автодиалог ждёт игрока
                self.gen_status.configure(text=t("st_stage_pause"))
                return
        if cont:
            cont()

    def _on_stage_next(self):
        scn = self._stage_scn()
        if not scenario_stages.active(scn):
            return
        if self._sr is not None:                       # рассказ пишется: дальше - после этой части
            self._sr["skip"] = True
            self.gen_status.configure(text=t("st_story_skip"))
            return
        self._story["missing"], self._story["grace"] = "", 0
        self._stage_fix()
        self._stage_token += 1                         # ответ «судьи» в пути - уже неважен
        if self._stage["done"]:
            return
        self._stage_apply("finish" if self._stage["idx"] >= len(scn.stages) - 1 else "advance")

    def _on_stage_back(self):
        scn = self._stage_scn()
        if not scenario_stages.active(scn) or self._sr is not None:
            return
        self._story["missing"], self._story["grace"] = "", 0
        self._stage_fix()
        self._stage_token += 1
        if self._stage["done"]:
            self._stage = {**self._stage, "done": False, "paused": False,
                           "start": len(self.history), "fresh": True}
        else:
            self._stage = scenario_stages.back(self._stage, len(self.history))
        self._stage_refresh()

    def _group_wait_done(self):
        g = self._group
        g["wait_job"] = None
        if g["running"]:
            self._group_run_next()

    def _group_cancel_wait(self):
        job = self._group.get("wait_job")
        self._group["wait_job"] = None
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass

    # -------------------------------------- предпроверка контекста ----
    def _preflight_context(self, messages, inf, opts, allow_compress=True):
        """Прикинуть, влезет ли запрос в num_ctx. Возвращает:
        None - продолжать (влезает / выбрано «как есть»); "increase" -
        num_ctx поднят (уже в `opts`); "compress" - запустить сжатие;
        "cancel" - не отправлять."""
        # только что сжали пример и сами перезапустили генерацию - второй
        # раз «Сжать пример» не предлагаем (защита от зацикливания).
        just = getattr(self, "_just_compressed", False)
        self._just_compressed = False
        ctx = inf.num_ctx
        # запас под ответ - РЕАЛЬНЫЙ лимит запроса (в «Группе» он 220-450, а не
        # 2048 по умолчанию: из-за этого окно выскакивало при num_ctx 16384)
        np_ = opts.get("num_predict") if isinstance(opts, dict) else None
        if not (isinstance(np_, int) and np_ > 0):
            np_ = inf.num_predict if (inf.num_predict and inf.num_predict > 0) else 2048
        need = estimate_tokens(messages) + np_
        if ctx is not None and need <= int(ctx * 0.95):
            return None
        if ctx is None and need <= 4000:
            return None                  # маленький запрос - дефолта модели хватит
        # уже выбрали «Отправить как есть» при этом num_ctx, и запрос с тех пор
        # вырос не больше чем на 10% - не спрашиваем снова на каждой реплике
        ok = getattr(self, "_ctx_proceed", None)
        if ok and ok[0] == ctx and need <= ok[1] * 1.1:
            return None
        suggested = next_num_ctx(need)
        if ctx is not None and suggested <= ctx:
            # оценка у самой границы: «поднять до 16384» при 16384 бессмысленно -
            # предлагаем следующую ступень
            suggested = next_num_ctx(ctx + 1)
        choice = self._ask_context_choice(need, ctx, suggested,
                                          allow_compress=allow_compress and not just)
        if choice == "proceed":
            self._ctx_proceed = (ctx, need)
        if choice == "increase":
            _kind, w = self._inf_widgets["num_ctx"]
            w.delete(0, "end")
            w.insert(0, str(suggested))
            opts["num_ctx"] = suggested
            try:
                self.store.save_settings(self._collect_inference_config())
            except Exception:
                pass
            self._append_chat("\n" + t("ctx_increase_note", n=suggested) + "\n")
            return "increase"
        if choice in ("compress", "proceed"):
            return "compress" if choice == "compress" else None
        return "cancel"

    def _ask_context_choice(self, need, ctx, suggested, allow_compress=True):
        """Модальное окно с вариантами + отмена. -> строка/None."""
        win = ctk.CTkToplevel(self)
        win.title(t("ctx_warn_title"))
        win.geometry("560x320")
        win.transient(self)
        res = {"v": None}

        msg = (t("ctx_warn_msg", need=need, ctx=ctx) if ctx is not None
               else t("ctx_warn_msg_unknown", need=need))
        ctk.CTkLabel(win, text=msg, justify="left", anchor="w",
                     wraplength=520).pack(fill="x", padx=PAD_SEC, pady=(PAD_SEC, PAD))
        box = ctk.CTkFrame(win, fg_color="transparent")
        box.pack(fill="x", padx=PAD_SEC, pady=(0, PAD_SEC))

        def pick(v):
            res["v"] = v
            try:
                win.grab_release()
            except tk.TclError:
                pass
            win.destroy()

        ctk.CTkButton(box, text=t("ctx_btn_increase", n=suggested),
                      command=lambda: pick("increase")).pack(fill="x", pady=(0, PAD_TIGHT))
        if allow_compress:
            ctk.CTkButton(box, text=t("ctx_btn_compress"), fg_color="gray30",
                          hover_color="gray40",
                          command=lambda: pick("compress")).pack(fill="x", pady=(0, PAD_TIGHT))
        ctk.CTkButton(box, text=t("ctx_btn_proceed"), fg_color="#8a3a3a",
                      hover_color="#a34a4a",
                      command=lambda: pick("proceed")).pack(fill="x", pady=(0, PAD_TIGHT))
        ctk.CTkButton(box, text=t("cancel"), fg_color="gray25", hover_color="gray35",
                      command=lambda: pick(None)).pack(fill="x")
        win.protocol("WM_DELETE_WINDOW", lambda: pick(None))

        def _grab():
            if win.winfo_exists():
                try:
                    win.grab_set()
                except tk.TclError:
                    pass
                win.lift()
                win.focus_force()
        win.after(80, _grab)
        self.wait_window(win)
        return res["v"]

    # ------------------------------ «Сжать пример» ----
    # Задача НЕ «ужать максимально» (как память), а сжать РОВНО настолько,
    # чтобы результат влез в контекст будущей генерации, сохранив как можно
    # больше конкретики. Целевой объём сводки считается от num_ctx - чем
    # больше контекст, тем подробнее итог (см. _compress_example).
    @staticmethod
    def _size_chunks(msgs, budget=3000):
        """Разбить список сообщений на куски так, чтобы оценка каждого не
        превышала `budget` токенов (одно гигантское сообщение = свой кусок).
        Так запрос сжатия точно влезает в контекст независимо от размера
        примера."""
        chunks, cur, tok = [], [], 0
        for m in msgs:
            mt = estimate_tokens([m])
            if cur and tok + mt > budget:
                chunks.append(cur)
                cur, tok = [], 0
            cur.append(m)
            tok += mt
        if cur:
            chunks.append(cur)
        return chunks

    @staticmethod
    def _text_chunks(text, budget_chars=7000):
        """Свободный текст (вставленный диалог/история/детали) -> куски ≤
        budget по символам. Границы ищем по абзацам, потом по строкам, и
        только совсем длинную строку режем жёстко."""
        # разбить на минимальные единицы: абзацы -> строки -> жёстко
        units = []
        for para in re.split(r"\n\s*\n", text):
            para = para.strip("\n")
            if not para.strip():
                continue
            if len(para) <= budget_chars:
                units.append(para)
                continue
            for ln in para.split("\n"):
                if len(ln) <= budget_chars:
                    units.append(ln)
                else:
                    units += [ln[i:i + budget_chars]
                              for i in range(0, len(ln), budget_chars)]
        chunks, cur = [], ""
        for u in units:
            if cur and len(cur) + len(u) + 1 > budget_chars:
                chunks.append(cur)
                cur = ""
            cur = (cur + "\n" + u) if cur else u
        if cur:
            chunks.append(cur)
        return chunks or [text]

    def _split_oversized_entries(self, entries, budget):
        """Перед `_size_chunks`: если ОДНА запись истории сама по себе
        больше `budget` (обычный случай в story-режиме - один ассистентский
        ход может быть хоть на 120 абзацев), `_size_chunks` кладёт её
        целиком в свой кусок, а не дробит - и такой кусок сам по себе может
        не влезть в контекст скрытого запроса. Режем текст такой записи на
        части (см. `_text_chunks`), каждая становится своей псевдо-записью
        той же роли - тогда `_size_chunks` сможет группировать их как обычно."""
        out = []
        budget_chars = max(500, int(budget * 2.2))   # грубо, с запасом на токенизацию
        for m in entries:
            content = m.get("content") or ""
            if estimate_tokens([m]) <= budget or len(content) <= budget_chars:
                out.append(m)
                continue
            for piece in self._text_chunks(content, budget_chars):
                out.append({"role": m.get("role"), "content": piece})
        return out

    def _example_box(self):
        """Поле «Дополнительные детали» текущего режима (там пользователь
        обычно и держит большой пример)."""
        return (self.story_details_box if self.mode_value == "story"
                else self.dialogue_details_box)

    def _compress_example(self, model, inf, preview):
        """Сжать САМЫЙ КРУПНЫЙ источник примера - `self.history` ИЛИ поле
        «Дополнительные детали» - под ЦЕЛЕВОЙ ОБЪЁМ, вычисленный от `num_ctx`
        (чтобы итог занял почти весь оставшийся контекст = максимум
        деталей), подставить результат на место оригинала и сразу запустить
        генерацию. Оригинал -> backup на сессию.

        `preview` - список сообщений будущего запроса генерации (с примером);
        по нему считаем «оверхед» = всё, кроме примера."""
        if self.generating or self._rebuilding:
            return
        box = self._example_box()
        box_text = box.get("1.0", "end").strip()
        hist_msgs = list(self.history)
        hist_chars = sum(len(m.get("content") or "") for m in hist_msgs)
        if not hist_msgs and not box_text:
            return
        use_box = len(box_text) > hist_chars

        example_tok = max(1, estimate_tokens([{"content": box_text}]) if use_box
                          else estimate_tokens(hist_msgs))
        overhead_tok = max(400, estimate_tokens(preview) - example_tok)
        reply_tok = inf.num_predict if (inf.num_predict and inf.num_predict > 0) else 2048
        eff_ctx = max(int(inf.num_ctx or 0), MEM_MIN_NUM_CTX)

        # сколько токенов итоговая сводка может занять в запросе генерации
        target = int(eff_ctx * 0.85) - overhead_tok - reply_tok
        target = max(1200, min(target, int(example_tok * 0.85)))

        # Раскладка на N запросов. Два ограничения: (1) на один запрос
        # генерируем не больше COMPRESS_CHUNK_OUT_CAP токенов (короткий шаг,
        # виден прогресс, работает «Стоп»); (2) вход куска + его выход
        # должны влезть в eff_ctx.
        usable = int(eff_ctx * 0.88) - 500
        n = max(1, -(-target // COMPRESS_CHUNK_OUT_CAP))
        while n < 40:
            per_out = -(-target // n)
            chunk_in = -(-example_tok // n)
            if chunk_in + per_out + 400 <= usable:
                break
            n += 1
        per_out = max(300, -(-target // n))
        chunk_in = max(1200, -(-example_tok // n))
        words = max(60, int(per_out / 1.6))              # ориентир для промпта

        if use_box:
            chunks = self._text_chunks(box_text, int(chunk_in * 2.5))
            tgt, src_len = "box", len(box_text)
        else:
            pre = ("Пользователь: ", "Ассистент: ")
            chunks = ["\n".join((pre[0] if m["role"] == "user" else pre[1])
                                + (m.get("content") or "") for m in grp)
                      for grp in self._size_chunks(hist_msgs, chunk_in)]
            tgt, src_len = "history", len(hist_msgs)

        self._rebuilding = True
        self.stop_event = threading.Event()
        for b in (self.send_btn, self.clear_btn, self._clear_all_btn,
                  self._mem_rebuild_btn):
            b.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self._append_chat(t("compress_start_note"))
        self.gen_status.configure(text=t("st_compress", i=0, n=len(chunks)))
        threading.Thread(
            target=self._compress_worker,
            args=(model, chunks, words, per_out, tgt, src_len,
                  inf.to_options(), inf.keep_alive or None, self.stop_event),
            daemon=True).start()

    def _compress_worker(self, model, chunks, words, per_out, target, src_len,
                         options, keep_alive, stop_event):
        total = max(1, len(chunks))
        # запас на возможные <think> reasoning-модели + сам ответ
        opts = {**(options or {}), "temperature": 0.3, "num_predict": per_out + 400}
        opts["num_ctx"] = max(int(opts.get("num_ctx") or 0), MEM_MIN_NUM_CTX)
        opts.pop("stop", None)
        cut = int(per_out * 2.5)                          # запасной подрез, символов
        try:
            parts, good = [], 0
            for i, chunk in enumerate(chunks, 1):
                if stop_event.is_set():
                    break
                self.token_queue.put(("__COMPRESS_PROGRESS__", i, total))
                seen = [0]

                def _tick(nchars, nthink, _i=i, _seen=seen):
                    v = max(nchars, nthink)
                    if v - _seen[0] < 200:            # не спамим очередь
                        return
                    _seen[0] = v
                    self.token_queue.put(("__COMPRESS_TICK__", _i, total,
                                          nchars, nthink))

                text = self._run_hidden(
                    model,
                    build_compress_messages(chunk, words, lang=i18n.get_lang()),
                    opts, keep_alive,
                    t("log_compress_request", model=model, i=i, n=total),
                    t("log_compress_response", model=model, i=i, n=total),
                    stop_event=stop_event, on_tick=_tick)
                if text and text.strip():
                    parts.append(text.strip())
                    good += 1
                elif not stop_event.is_set():             # не сжалось - берём сырой кусок
                    parts.append(chunk[:cut].strip())     #   подрезанным, чтобы не потерять
            summary = "\n\n".join(p for p in parts if p)
            ok = bool(summary.strip()) and (good > 0 or stop_event.is_set())
            self.token_queue.put(("__COMPRESS_DONE__",
                                  summary if ok else None, target, src_len,
                                  stop_event.is_set()))
        except Exception as e:
            self.log_queue.put(self._fmt_log_entry(t("log_mem_error", model=model), str(e)))
            self.token_queue.put(("__COMPRESS_DONE__", None, target, src_len, False))

    # ------------------------------------- «Продолжить историю»: пересказ ----
    def _start_story_recap(self, model, inf, keep_turns=STORY_RECAP_KEEP_RAW_TURNS):
        """Пересобрать self.story_recap по ходам self.history, ещё не
        учтённым (после self.story_recap_upto) и не входящим в «последние
        STORY_RECAP_KEEP_RAW_TURNS ходов» (те остаются сырыми - см.
        _build_recent в _on_send), отдельным скрытым запросом (может быть
        несколько, если не влезает в контекст - см.
        STORY_RECAP_CHUNK_FRACTION). Только для story; вызывается из
        _on_send ПЕРЕД тем, как строить сам запрос генерации."""
        if self.generating or self._rebuilding:
            return
        start_idx = self.story_recap_upto   # фиксируем ДО фонового потока
        fold_to = max(start_idx, len(self.history) - keep_turns * 2)
        new_entries = list(self.history[start_idx:fold_to])
        if not new_entries:
            return
        eff_ctx = max(int(inf.num_ctx or 0), MEM_MIN_NUM_CTX)
        chunk_budget = max(800, int(eff_ctx * STORY_RECAP_CHUNK_FRACTION))
        split_entries = self._split_oversized_entries(new_entries, chunk_budget)
        chunks = self._size_chunks(split_entries, chunk_budget)

        self._rebuilding = True
        self.stop_event = threading.Event()
        for b in (self.send_btn, self.clear_btn, self._clear_all_btn,
                  self._mem_rebuild_btn):
            b.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.gen_status.configure(text=t("st_story_recap", i=0, n=len(chunks)))
        threading.Thread(
            target=self._story_recap_worker,
            args=(model, chunks, start_idx, self.story_recap, inf.to_options(),
                  inf.keep_alive or None, self.stop_event),
            daemon=True).start()

    def _story_recap_worker(self, model, chunks, start_idx, known, options,
                            keep_alive, stop_event):
        """Фоновый поток: последовательно сворачивает `chunks` (группы ходов
        self.history) в краткий пересказ, начиная с уже известного `known`
        (та же механика, что у бегущей памяти диалога -
        build_segment_summary_messages: каждый шаг получает уже собранное
        как «не повторяй» и досказывает только новое). Если пересказ
        разросся - под конец ужимает его самого одним запросом
        (build_consolidation_messages). `upto` двигаем ТОЛЬКО на реально
        обработанные ходы - если прервали «Стоп» на середине, необработанный
        хвост остаётся для следующего раза, а не теряется молча."""
        total = max(1, len(chunks))
        opts = self._mem_opts(options, 500)
        lang = i18n.get_lang()
        names = self._mem_names()
        recap = known
        done_entries = 0
        try:
            for i, chunk in enumerate(chunks, 1):
                if stop_event.is_set():
                    break
                self.token_queue.put(("__STORY_RECAP_PROGRESS__", i, total))
                text = self._run_hidden(
                    model, build_segment_summary_messages(recap, chunk, lang=lang, **names),
                    opts, keep_alive,
                    t("log_story_recap_request", model=model, i=i, n=total),
                    t("log_story_recap_response", model=model, i=i, n=total),
                    stop_event=stop_event)
                increment = (text or "").strip()
                if increment:
                    recap = (recap + "\n\n" + increment) if recap else increment
                elif not stop_event.is_set():
                    # не получилось сжать - берём сырой кусок урезанным,
                    # чтобы хотя бы не потерять события совсем (как в
                    # "Сжать пример")
                    pre = ("Пользователь: ", "Ассистент: ")
                    raw = "\n".join(
                        (pre[0] if m.get("role") == "user" else pre[1])
                        + (m.get("content") or "") for m in chunk)
                    raw = raw[:1500].strip()
                    if raw:
                        recap = (recap + "\n\n" + raw) if recap else raw
                done_entries += len(chunk)

            # пересказ разросся (много «Продолжить» подряд) - ужимаем его
            # самого ОДНИМ финальным запросом, чтобы не расти без предела
            if not stop_event.is_set() and recap and estimate_tokens(
                    [{"content": recap}]) > STORY_RECAP_CONSOLIDATE_TOKENS:
                self.token_queue.put(("__STORY_RECAP_PROGRESS__", total, total))
                c_text = self._run_hidden(
                    model, build_consolidation_messages("", [recap], lang=lang, **names),
                    self._mem_opts(options, 900), keep_alive,
                    t("log_story_recap_consolidate_request", model=model),
                    t("log_story_recap_consolidate_response", model=model),
                    stop_event=stop_event)
                if c_text and c_text.strip():
                    recap = c_text.strip()

            self.token_queue.put(("__STORY_RECAP_DONE__", recap,
                                  start_idx + done_entries, stop_event.is_set()))
        except Exception as e:
            self.log_queue.put(self._fmt_log_entry(t("log_mem_error", model=model), str(e)))
            self.token_queue.put(("__STORY_RECAP_DONE__", None, start_idx, False))

    def _is_dup_speech(self, speech: str) -> bool:
        """Речевая часть почти совпадает с одной из последних реплик персонажа
        в `self.history` (самой этой реплики там ещё нет). Логика - в
        prompt_builder.is_duplicate_speech (её же покрывают тесты)."""
        return is_duplicate_speech(speech, self.history, window=DUP_WINDOW,
                                   ratio=DUP_RATIO, min_len=DUP_MIN_LEN)

    def _generate_worker(self, model, messages, stop_event, options, think,
                         keep_alive, response_format=None, structured=False,
                         digest_window=0, reply_sep="", digest_prompt="",
                         stall_timeout=0, avatar_file="", dyn_char=None, think_timeout=0,
                         group=None):
        self._last_req[model] = (options, keep_alive)   # для «судьи» этапа (тот же num_ctx)
        orig_messages = list(messages)    # неизменный исходный запрос
        base_messages = orig_messages     # что уйдёт СЛЕДУЮЩЕЙ попыткой
        base_options = options            # для пересборки памяти - без anti-dup правок
        full_reply = ""
        had_error = False
        attempt = 0
        stall_retries = 0     # сколько раз уже перезапрашивали из-за тишины модели
        think_retries = 0     # ...и из-за слишком долгих размышлений
        sep_pushed = False    # reply_sep в чат отдаём один раз за весь вызов
        story_prefix = ""   # чистый текст, уже принятый из попыток, оборванных
                             # из-за зацикливания (не-structured режим)

        def _parse(text):
            """(to, action, speech): «Группа» - с адресатом по списку участников."""
            if group is not None:
                return group_chat.parse_reply(text, group["others"], group["lang"])
            a_, s_ = parse_structured_reply(text)
            return "", a_, s_

        def on_request(payload):
            # payload - ровно тот словарь, что уходит в requests.post(json=...);
            # картинки (base64) в логе заменяются короткой пометкой.
            shown = payload
            if any(m.get("images") for m in payload.get("messages") or []):
                shown = dict(payload, messages=[
                    dict(m, images=[t("log_image_stub", kb=len(i) * 3 // 4 // 1024)
                                    for i in m["images"]]) if m.get("images") else m
                    for m in payload["messages"]])
            self.log_queue.put(self._fmt_log_entry(
                t("log_request", model=model),
                json.dumps(shown, ensure_ascii=False, indent=2)))

        # --- цикл с авто-перегенерацией: повтор реплики (structured) или
        # зацикливание текста на паре абзацев (обычный стрим - диалог без
        # разбивки, история, чат) ---
        while True:
            buffer = []
            think_buffer = []
            loop_kept = None      # find_repeat_loop() поймал цикл - что сохранить
            stalled = False       # модель замолчала дольше stall_timeout
            think_stalled = False  # модель размышляет дольше think_timeout

            def on_thinking(text, _tb=think_buffer):
                if not _tb:
                    self.token_queue.put("__THINKING__")
                _tb.append(text)

            msgs = base_messages
            try:
                for chunk in chat_stream(model, msgs, options=options, think=think,
                                         keep_alive=keep_alive, stop_event=stop_event,
                                         on_request=on_request, on_thinking=on_thinking,
                                         response_format=response_format,
                                         strip_inline_think=not structured,
                                         stall_timeout=stall_timeout,
                                         think_timeout=think_timeout):
                    if not buffer:
                        self.token_queue.put("__ANSWERING__")
                        if not structured and reply_sep and not sep_pushed:
                            self.token_queue.put(reply_sep)
                            if reply_sep:     # диалог: аватарка + смена эмотикона
                                self.token_queue.put(("__TURN__", avatar_file))
                            sep_pushed = True
                    buffer.append(chunk)
                    if group is not None and sum(map(len, buffer)) > group_chat.STREAM_CHAR_GUARD:
                        # «стена текста» внутри JSON: обрываем стрим (то, что пришло,
                        # разберётся как оборванный JSON и будет подрезано)
                        self.log_queue.put(self._fmt_log_entry(
                            "GROUP: reply too long - stream cut", ""))
                        break
                    if not structured:
                        self.token_queue.put(chunk)   # structured копит и парсит в конце
                        if "\n" in chunk:
                            loop_kept = find_repeat_loop(
                                "".join(buffer), tail_check=LOOP_TAIL_CHECK,
                                window=LOOP_WINDOW, ratio=LOOP_RATIO,
                                min_block_len=LOOP_MIN_BLOCK_LEN,
                                min_hits=LOOP_MIN_HITS)
                            if loop_kept is not None:
                                break   # закрываем стрим прямо на месте цикла
            except OllamaThinkTimeoutError:
                think_stalled = True    # не ошибка: обработаем ниже (перезапрос)
            except OllamaStallError:
                stalled = True    # не ошибка: обработаем ниже (перезапрос)
            except OllamaError as e:
                self.token_queue.put(f"\n{t('err_inline', err=e)}\n")
                self.log_queue.put(self._fmt_log_entry(t("log_error", model=model), str(e)))
                had_error = True

            if think_buffer:
                self.log_queue.put(self._fmt_log_entry(
                    t("log_thinking", model=model), "".join(think_buffer)))
            full_reply = "".join(buffer)

            # --- модель замолчала посреди ответа (чаще всего на этапе
            # «размышляет»): обрываем и шлём тот же запрос заново, если
            # пользователь сам не нажал «Стоп». Текст, успевший попасть в чат
            # до зависания, откатываем (__TRIM__ - ровно len(full_reply)
            # символов, как при зацикливании); новый seed - чтобы
            # фиксированный seed не завёл в то же самое зависание.
            if stalled and not stop_event.is_set():
                if stall_retries < STALL_MAX_RETRIES:
                    stall_retries += 1
                    if full_reply and not structured:
                        self.token_queue.put(("__TRIM__", len(full_reply)))
                    self.token_queue.put(
                        ("__RETRY_STALL__", stall_retries, STALL_MAX_RETRIES,
                         stall_timeout))
                    self.log_queue.put(self._fmt_log_entry(
                        t("log_retry_stall", s=stall_timeout,
                          i=stall_retries, n=STALL_MAX_RETRIES),
                        full_reply or t("empty_reply")))
                    options = {**options, "seed": random.randint(1, 2**31 - 1)}
                    continue
                msg = t("stall_gaveup_err", n=STALL_MAX_RETRIES, s=stall_timeout)
                self.token_queue.put(f"\n{t('err_inline', err=msg)}\n")
                self.log_queue.put(self._fmt_log_entry(
                    t("log_retry_stall_gaveup", n=STALL_MAX_RETRIES), msg))
                had_error = True

            # --- модель РАЗМЫШЛЯЕТ слишком долго и ответ не начался (токены
            # размышления идут, поэтому «молчание» не сработало): обрываем и
            # шлём заново с новым seed. Со 2-й попытки - с think=False, если
            # у модели есть capability "thinking" (иначе Ollama вернёт 400):
            # так ответ точно пойдёт, пусть и без размышлений.
            if think_stalled and not stop_event.is_set():
                if think_retries < THINK_MAX_RETRIES:
                    think_retries += 1
                    # 2-я и последующие попытки - БЕЗ размышлений (см. ниже)
                    no_think = think_retries >= 2
                    self.token_queue.put(
                        ("__RETRY_THINK__", think_retries, THINK_MAX_RETRIES,
                         think_timeout, no_think))
                    self.log_queue.put(self._fmt_log_entry(
                        t("log_retry_think", s=think_timeout, i=think_retries,
                          n=THINK_MAX_RETRIES) + (t("log_retry_think_off") if no_think else ""),
                        ("".join(think_buffer)[-1500:]) or t("empty_reply")))
                    # Одинаковые повторы с новым seed зацикливались так же: на КАЖДОМ
                    # повторе меняем сэмплинг (против петель), а на 2-м и дальше
                    # отключаем размышления: официальным think=False (если у модели
                    # есть capability thinking; иначе Ollama вернёт 400) И убирая
                    # просьбу рассуждать из самого промпта - для моделей без
                    # capability это единственный способ их отключить.
                    options = {**options, "seed": random.randint(1, 2**31 - 1),
                              "temperature": min(float(options.get("temperature") or 0.8), 0.8),
                              "repeat_penalty": max(float(options.get("repeat_penalty") or 0), 1.12),
                              "repeat_last_n": max(int(options.get("repeat_last_n") or 0), 256)}
                    if no_think:
                        if think is not False and self._think_off_ok(model):
                            think = False
                        orig_messages = strip_reasoning(orig_messages)
                        base_messages = orig_messages
                    continue
                msg = t("think_gaveup_err", n=THINK_MAX_RETRIES, s=think_timeout)
                self.token_queue.put(f"\n{t('err_inline', err=msg)}\n")
                self.log_queue.put(self._fmt_log_entry(
                    t("log_retry_think_gaveup", n=THINK_MAX_RETRIES), msg))
                had_error = True

            # --- модель ТОЛЬКО размышляла и сама закончила ход без ответа
            # (Omega-Arsenal: ход обрывается посреди английского «плана»).
            # Без этого в чат уходил «(пустой ответ)». Перезапрос сразу без
            # размышлений: тот же механизм, что и после долгих размышлений.
            if (think_buffer and not full_reply.strip() and not had_error
                    and not stalled and not think_stalled and not stop_event.is_set()
                    and think_retries < THINK_MAX_RETRIES):
                think_retries += 1
                self.token_queue.put(("__RETRY_EMPTY__", think_retries, THINK_MAX_RETRIES))
                self.log_queue.put(self._fmt_log_entry(
                    t("log_retry_empty", i=think_retries, n=THINK_MAX_RETRIES),
                    "".join(think_buffer)[-1500:]))
                options = {**options, "seed": random.randint(1, 2**31 - 1)}
                if think is not False and self._think_off_ok(model):
                    think = False
                orig_messages = strip_reasoning(orig_messages)
                base_messages = orig_messages
                continue

            # Финальная подстраховка: если генерация закончилась САМА (EOS),
            # инкрементальная проверка внутри цикла могла пропустить именно
            # ХВОСТ - она срабатывает только когда в очередном чанке есть
            # "\n", а последний чанк ответа модели обычно приходит БЕЗ
            # завершающего перевода строки. Раз уж поток и так уже
            # закончился, проверяем весь текст целиком ещё раз - без этого
            # повтор в самом последнем абзаце вообще никогда не ловился.
            if not structured and not had_error and not stop_event.is_set() \
                    and loop_kept is None and full_reply:
                loop_kept = find_repeat_loop(
                    full_reply, tail_check=LOOP_TAIL_CHECK, window=LOOP_WINDOW,
                    ratio=LOOP_RATIO, min_block_len=LOOP_MIN_BLOCK_LEN,
                    min_hits=LOOP_MIN_HITS)

            if had_error or stop_event.is_set():
                break

            if structured:
                _to, _a, _sp = _parse(full_reply)
                if _sp and attempt < DUP_MAX_RETRIES and self._is_dup_speech(_sp):
                    attempt += 1
                    self.token_queue.put(("__RETRY_DUP__", attempt, DUP_MAX_RETRIES))
                    self.log_queue.put(self._fmt_log_entry(
                        t("log_retry_dup", i=attempt, n=DUP_MAX_RETRIES), _sp))
                    options = {**options,
                               "repeat_last_n": max(int(options.get("repeat_last_n") or 0), 512),
                               "temperature": min(1.2, float(options.get("temperature") or 0.7) + 0.15),
                               "seed": random.randint(1, 2**31 - 1)}
                    base_messages = orig_messages + [
                        {"role": "user", "content": t("retry_dup_nudge")}]
                    continue
                if _sp and attempt >= DUP_MAX_RETRIES and self._is_dup_speech(_sp):
                    self.log_queue.put(self._fmt_log_entry(
                        t("log_retry_dup_gaveup"), _sp))
                break

            # --- не-structured: реакция на пойманное зацикливание ---
            if loop_kept is not None and attempt < LOOP_MAX_RETRIES:
                # визуально откатываем ТОЛЬКО то, что показала эта попытка
                # (ровно len(full_reply) символов - именно столько сырых
                # чанков этой попытки ушло в chat_box), вставляем взамен
                # чистый кусок без повтора и пробуем продолжить с него.
                self.token_queue.put(("__TRIM__", len(full_reply)))
                if loop_kept:
                    self.token_queue.put(loop_kept + "\n\n")
                story_prefix = (story_prefix + "\n\n" + loop_kept) if story_prefix \
                    else loop_kept
                attempt += 1
                self.token_queue.put(("__RETRY_LOOP__", attempt, LOOP_MAX_RETRIES))
                self.log_queue.put(self._fmt_log_entry(
                    t("log_retry_loop", i=attempt, n=LOOP_MAX_RETRIES), full_reply))
                options = {**options,
                           "repeat_last_n": max(int(options.get("repeat_last_n") or 0), 512),
                           "temperature": min(1.2, float(options.get("temperature") or 0.7) + 0.15),
                           "seed": random.randint(1, 2**31 - 1)}
                base_messages = orig_messages + [
                    {"role": "assistant", "content": story_prefix},
                    {"role": "user", "content": t("retry_loop_nudge")}]
                continue

            if loop_kept is not None:
                # лимит перегенераций исчерпан, а генерация всё ещё
                # зацикливается - не сохраняем повтор в историю/чат вообще,
                # обрезаем по последнему чистому месту и сдаёмся (только
                # в Logs - в тексте истории/диалога это ничем не отмечаем).
                self.token_queue.put(("__TRIM__", len(full_reply)))
                self.log_queue.put(self._fmt_log_entry(
                    t("log_retry_loop_gaveup"), full_reply))
                full_reply = loop_kept
                if full_reply:
                    self.token_queue.put(full_reply + "\n")
            if story_prefix:
                full_reply = story_prefix + ("\n\n" + full_reply if full_reply else "")
            break

        # --- финализация ---
        stopped = stop_event.is_set()

        got_reply = False
        g_to = ""
        if structured:
            g_to, action, speech = _parse(full_reply)
            if group is not None and not g_to:
                # «все» или адресат не пришёл (ответ оборван): по обращению в
                # тексте, иначе (поля не было) - тому, кто говорил последним;
                # при мьюте говорить можно ТОЛЬКО с героем - «все» не бывает
                guess = group_chat.guess_to(speech, group["others"], self.history,
                                            use_last=not group_chat.has_to(full_reply))
                if not guess and not group.get("allow_all", True) and group["others"]:
                    guess = group["others"][0]
                if guess:
                    g_to = guess
                    self.log_queue.put(self._fmt_log_entry(
                        f"GROUP: addressee taken from the text - {guess}", ""))
            if group is not None:                   # без повторов предложений и не длиннее лимита
                # модель написала «сценарий» с подписанными репликами других
                # участников - оставляем только слова говорящего
                speech, cut_foreign = group_chat.cut_foreign_lines(
                    speech, [group["speaker"]] + list(group["others"]))
                if cut_foreign:
                    self.log_queue.put(self._fmt_log_entry(
                        "GROUP: lines of other participants cut from the reply", ""))
                action, speech = group_chat.tidy_reply(
                    action, speech, group.get("speech_cap") or group_chat.MAX_SPEECH_CHARS,
                    group.get("action_cap") or group_chat.MAX_ACTION_CHARS)
            canon = "\n".join(p for p in (
                f"*{action}*" if action else "", speech) if p)
            entry = {"role": "assistant", "content": canon}
            if group is not None:                   # «Группа»: кто говорил и кому
                entry.update(speaker=group["speaker"], to=g_to)
            if canon:
                self.history.append(entry)
                got_reply = True
            self.token_queue.put(reply_sep or "\n\n")   # два отступа перед ходом персонажа
            if reply_sep and (action or speech or full_reply.strip()):
                self.token_queue.put(("__TURN__", avatar_file,
                                      group["block"] if group is not None else "character"))
                if group is not None:
                    self.token_queue.put((group_chat.label(entry, lang=group["lang"]) + "\n",
                                          self._speaker_tag))
            if action:
                self.token_queue.put(self._action_piece(action))
            if speech:
                if action:
                    self.token_queue.put("\n")           # отступ между действием и речью
                self.token_queue.put((speech + "\n", None))
            if not action and not speech and full_reply.strip():
                self.token_queue.put((full_reply.strip() + "\n", None))
        else:
            # частичный/полный текст уходит в историю обычной репликой
            if full_reply:
                self.history.append({"role": "assistant", "content": full_reply})
                got_reply = True

        # Если лимит перегенераций (повтор реплики / зацикливание) был
        # исчерпан - об этом уже залогировано в Logs в момент обнаружения
        # (см. выше, КАПСОМ в заголовке). В текст диалога/истории умышленно
        # НЕ пишем: заметное сообщение прямо в реплике ломает иммерсивность.

        # Генерация ничего не дала (ошибка / «Стоп» до первого токена):
        # убираем висячую реплику user, иначе следующий ход даст два
        # user подряд и chat-шаблон модели упадёт (роли должны чередоваться).
        if (not got_reply and group is None and self.history
                and self.history[-1]["role"] == "user"):
            self.history.pop()

        self.log_queue.put(self._fmt_log_entry(
            t("log_response", model=model) + (t("stopped_suffix") if stopped else ""),
            full_reply if full_reply else t("empty_reply")))

        # Эмоция реплики для эмотикона - до запросов памяти (они ждут его в
        # _run_hidden): картинка должна смениться сразу после реплики.
        emo_block = group["block"] if group is not None else "character"
        if got_reply and not stopped and not had_error and emo_block in self._emo_blocks:
            self._emotion_ask(model, base_options, keep_alive, emo_block)

        # Пересобрать память, ЕСЛИ перешли новый N-ходовой рубеж (не
        # каждый ход). Блокируем UI ещё чуть-чуть - это отдельный
        # короткий запрос к той же модели.
        # «Диалог»: память собирается ПОСЛЕ реплики тихими задачами (quiet.py,
        # _quiet_kick), «Отправить» её не ждёт. «Группа» - пока по-старому: реплики
        # цепочки идут подряд, тихого времени между ними нет.
        folded = False
        if got_reply and digest_window > 0 and group is not None:
            folded = self._maybe_update_digest(model, base_options, keep_alive,
                                               digest_window, digest_prompt)
        # Динамическая память персонажа: НЕ в тот же ход, когда только что
        # собиралась память диалога (два скрытых запроса подряд - слишком
        # долгое ожидание) и не после каждой сводки, а когда их накопилось
        # DYN_MIN_NEW (т.е. вдвое реже); при сохранении диалога обновляется
        # независимо от порога (_dyn_flush_worker).
        if group is not None and got_reply and not stopped and not folded:
            # «Группа»: у каждого персонажа своя очередь; за реплику обновляем
            # ОДНОГО - у кого накопилось больше (так обновления чередуются)
            ready = [(c, q) for c, q in group["targets"]
                     if len(q) >= dynamic_memory.DYN_MIN_NEW]
            if ready:
                c, q = max(ready, key=lambda cq: len(cq[1]))
                self._dyn_update(model, base_options, keep_alive, c, q)

        if stopped:
            self.token_queue.put(f"\n{t('stopped_by_user')}\n")
        if group is not None:
            # вместо __DONE__: обработчик сам завершит ход и решит, что дальше
            self.token_queue.put(("__GROUP_TURN__", {
                "ok": bool(got_reply and not had_error and not stopped),
                "speaker": group["speaker"], "to": g_to, "model": model}))
            return
        if got_reply and not had_error and not stopped:
            self.token_queue.put(("__REPLY_OK__", model))   # «Диалог»: счётчик этапа
        self.token_queue.put("__DONE__")

    # ------------------------------------------------ бегущая память ----
    # Послойная схема (см. константы MEM_* и prompt_builder):
    #   * каждый N-ходовой сегмент сжимается РОВНО ОДИН раз (_fold_segment)
    #     -> добавляется в self.mem_segments; повторно не пересобирается;
    #   * когда недавних сводок > MEM_SEGMENTS_KEEP, самые старые вливаются
    #     в self.mem_head отдельным запросом (уплотнение);
    #   * вход КАЖДОГО скрытого запроса ограничен (голова + пара коротких
    #     блоков / N ходов) и от длины диалога не зависит -> сборщик не
    #     ломается на многочасовых сессиях;
    #   * self.digested_upto двигается ВСЕГДА (даже при сбое запроса), иначе
    #     хвост для следующего рубежа рос бы и запрос переставал влезать.
    def _reset_memory(self):
        """Полный сброс бегущей памяти (кнопки «Очистить» / «Очистить всё»)."""
        self.mem_head = ""
        self.mem_segments = []
        self.digested_upto = 0
        self.dyn_new = []
        self.dyn_q = {}
        self._dyn_queues = None
        self._render_memory()

    def _render_memory(self) -> str:
        """mem_head + сегменты -> строка self.chat_digest (её показывает окно
        памяти и подставляет в промпт _on_send). Держится в синхроне."""
        parts = []
        if self.mem_head.strip():
            parts.append(self.mem_head.strip())
        parts.extend(s.strip() for s in self.mem_segments if s and s.strip())
        self.chat_digest = "\n\n".join(parts)
        return self.chat_digest

    def _mem_opts(self, options, num_predict):
        o = {**(options or {}), "temperature": 0.2, "num_predict": num_predict}
        o["num_ctx"] = max(int(o.get("num_ctx") or 0), MEM_MIN_NUM_CTX)
        o.pop("stop", None)               # стоп-строки чата памяти только мешают
        return o

    def _run_hidden(self, model, msgs, options, keep_alive, req_title, resp_title,
                    stop_event=None, on_tick=None, response_format=None):
        """Один скрытый запрос к модели (память / сжатие). -> текст (str, м.б.
        пустой) либо None при сетевой ошибке. Из фонового потока. <think>
        гасится. `on_tick(nchars, thinking)` - пинги прогресса по мере
        стрима (для счётчика). `stop_event` - прервать по «Стоп»."""
        emo = self._emo_thread             # эмоция реплики - первой, остальные за ней
        if emo is not None and emo is not threading.current_thread() and emo.is_alive():
            emo.join(15)
        think = False if self._think_off_ok(model) else None
        self.log_queue.put(self._fmt_log_entry(
            req_title,
            json.dumps({"model": model, "messages": msgs, "options": options,
                        "think": think,
                        **({"format": response_format} if response_format else {})},
                       ensure_ascii=False, indent=2)))
        parts = []
        thinking = [0]

        def _on_think(txt):
            thinking[0] += len(txt or "")
            if on_tick:
                on_tick(0, thinking[0])

        try:
            for ch in chat_stream(model, msgs, options=options, think=think,
                                  keep_alive=keep_alive, stop_event=stop_event,
                                  on_thinking=_on_think,
                                  response_format=response_format):
                parts.append(ch)
                if on_tick:
                    on_tick(sum(len(p) for p in parts), thinking[0])
        except OllamaError as e:
            self.log_queue.put(self._fmt_log_entry(t("log_mem_error", model=model), str(e)))
            return None
        result = "".join(parts).strip()
        self.log_queue.put(self._fmt_log_entry(resp_title, result or t("log_empty")))
        return result

    def _mem_names(self) -> dict:
        """Имена для запросов памяти: hero - главный герой (пусто, если не
        задан), character - собеседник, только «Диалог» (в «Группе» реплики
        подписаны сами, в «Истории» роли не про персонажей)."""
        def name(block):
            return (getattr(self.active.get(block), "name", "") or "").strip()
        return {"hero": name("protagonist"),
                "character": name("character") if self.mode_value == "dialogue" else ""}

    def _fold_segment(self, model, seg, a, b, options, keep_alive, digest_prompt,
                      quiet=False, dyn=True):
        """Сжать ОДИН сегмент истории (`seg` = history[a:b]) в сводку, добавить
        в mem_segments; затем при переполнении - влить старые сводки в
        mem_head. Из фонового потока. `quiet=True` - не слать маркеры статуса
        памяти (используется при «Сжать пример», у него свой счётчик)."""
        if not quiet:
            self.token_queue.put("__MEMORY_BUILDING__")
        ta, tb = a // 2 + 1, b // 2
        names = self._mem_names()
        msgs = build_segment_summary_messages(
            self._render_memory(), seg, system_prompt=digest_prompt,
            lang=i18n.get_lang(), clothes=self._wd_clothes, **names)
        text = self._run_hidden(
            model, msgs, self._mem_opts(options, 500), keep_alive,
            t("log_mem_seg_request", model=model, a=ta, b=tb),
            t("log_mem_seg_response", model=model, a=ta, b=tb))
        got = bool((text or "").strip())
        summary = (self._wd_check_summary((text or "").strip(), self._wd_mem_state)
                   or t("mem_segment_stub", a=ta, b=tb))
        self.mem_segments.append(summary)
        if got and dyn:
            # новая сводка ждёт обработки в динамической памяти персонажа
            # (персонажей): «Диалог» - dyn_new, «Группа» - очередь каждого
            for q in (self._dyn_queues if self._dyn_queues is not None else [self.dyn_new]):
                q.append(summary)
                del q[:-dynamic_memory.DYN_NEW_MAX_ITEMS]

        while len(self.mem_segments) > MEM_SEGMENTS_KEEP:
            overflow = self.mem_segments[0]
            c_text = self._run_hidden(
                model,
                build_consolidation_messages(self.mem_head, [overflow],
                                             lang=i18n.get_lang(), **names),
                self._mem_opts(options, 900), keep_alive,
                t("log_mem_consolidate_request", model=model),
                t("log_mem_consolidate_response", model=model))
            if c_text and c_text.strip():
                self.mem_head = c_text.strip()
                self.mem_segments.pop(0)
            elif len(self.mem_segments) > MEM_SEGMENTS_MAX:
                # уплотнение стабильно не даётся - грубо приклеиваем, лишь бы
                # память не росла без предела (следующее удачное уплотнение сожмёт)
                self.mem_head = (self.mem_head + "\n\n" + overflow).strip()
                self.mem_segments.pop(0)
            else:
                break                     # попробуем на следующем рубеже

        self._render_memory()
        if not quiet:
            self.token_queue.put("__MEMORY__")
        return got

    def _maybe_update_digest(self, model, options, keep_alive, N, digest_prompt):
        """-> True, если собирали память диалога (хоть один запрос ушёл)."""
        boundary = digest_boundary(len(self.history), N)
        if boundary <= self.digested_upto:
            return False
        step = max(2, N * 2)
        start, self.digested_upto = self.digested_upto, boundary
        while start < boundary:
            end = min(start + step, boundary)
            self._fold_segment(model, list(self.history[start:end]), start, end,
                               options, keep_alive, digest_prompt)
            start = end
        return True

    def _rebuild_digest(self):
        if self.generating or self._rebuilding:
            return
        self._quiet_reset()
        self._wd_mem_clothes()
        model = self._model_for()
        if self._no_model(model):
            messagebox.showwarning(t("memory_title"), t("pick_model_msg"))
            return
        inf = self._collect_inference_config(for_request=True)
        K = inf.digest_window or 0
        N = K if K > 0 else 6
        n = len(self.history)
        fold_to = (n - 2 * K) if K > 0 else n
        fold_to -= fold_to % 2
        if fold_to <= 0:
            messagebox.showinfo(t("memory_title"), t("mem_nothing"))
            return
        self._rebuilding = True
        self._mem_rebuild_btn.configure(state="disabled")
        self.gen_status.configure(text=t("st_memory"))
        threading.Thread(
            target=self._rebuild_digest_worker,
            args=(model, fold_to, N, inf.to_options(),
                  inf.keep_alive or None, inf.digest_prompt),
            daemon=True).start()

    def _rebuild_digest_worker(self, model, fold_to, N, options, keep_alive,
                               digest_prompt=""):
        """Пересобрать память с нуля: пройти history[:fold_to] тем же послойным
        механизмом сегментами по N ходов. Вход каждого запроса ограничен,
        поэтому глубина истории пересборку не ломает."""
        prev_head, prev_segs = self.mem_head, list(self.mem_segments)
        self.mem_head, self.mem_segments = "", []
        step = max(2, N * 2)
        total = max(1, (fold_to + step - 1) // step)
        try:
            done, start = 0, 0
            while start < fold_to:
                end = min(start + step, fold_to)
                done += 1
                self.token_queue.put(("__MEMORY_PROGRESS__", done, total))
                self._fold_segment(model, list(self.history[start:end]), start, end,
                                   options, keep_alive, digest_prompt, dyn=False)
                start = end
            self.token_queue.put(("__DIGEST_REBUILT__", True, fold_to))
        except Exception as e:
            self.mem_head, self.mem_segments = prev_head, prev_segs
            self._render_memory()
            self.log_queue.put(self._fmt_log_entry(
                t("log_mem_error", model=model), str(e)))
            self.token_queue.put(("__DIGEST_REBUILT__", False, self.digested_upto))

    def _poll_queue(self):
        """Тик опроса очередей (каждые 50 мс). Исключение при обработке одного
        элемента НЕ должно останавливать опрос: иначе интерфейс навсегда
        «замирал» бы (статус генерации не снимается, ответы не выводятся).
        Ошибка пишется в Logs, элемент считается обработанным, опрос продолжается."""
        try:
            if not getattr(self, "_rebuilding_ui", False):
                self._poll_queue_once()
        except Exception:
            try:
                self._append_log(self._fmt_log_entry("INTERNAL ERROR", traceback.format_exc()))
            except Exception:
                pass
        finally:
            try:
                self.after(50, self._poll_queue)
            except tk.TclError:
                pass                               # окно уже закрыто

    def _poll_queue_once(self):
        # Подряд идущие куски обычного текста (токены стрима) склеиваем в ОДНУ
        # вставку + один see("end") за тик: Tk-Text на длинном абзаце считает
        # перенос строк заново при каждой вставке, и вставка по токену
        # заметно тормозила интерфейс.
        pending = []

        def flush():
            if pending:
                text = "".join(pending)
                pending.clear()
                self._append_chat(text)
        try:
            while True:
                item = self.token_queue.get_nowait()
                if isinstance(item, str) and not (item.startswith("__") and item.endswith("__")):
                    pending.append(item)
                    continue
                flush()
                if item == "__DONE__":
                    self._set_generating(False)
                    self._append_chat("\n")
                    self._end_turn()                 # ход с аватаркой закончен
                    if self._q_reply_ok:             # «Диалог»: реплика готова - тихие задачи
                        model_ok, self._q_reply_ok = self._q_reply_ok, None
                        self._quiet_kick(model_ok)
                    if self._sr is not None:         # «История» по частям: следующий шаг
                        self._story_after_part()
                elif item == "__THINKING__":
                    self.gen_status.configure(text=t("st_think"))
                elif item == "__ANSWERING__":
                    self.gen_status.configure(text=self._sr["status"] if self._sr else t("st_answer"))
                elif item == "__MEMORY_BUILDING__":
                    self.gen_status.configure(text=t("st_memory"))
                elif item == "__MEMORY__":
                    if self._right_tabs.get() == self._tab_memory:
                        self._refresh_memory_box()
                elif isinstance(item, tuple) and item and item[0] == "__MEMORY_PROGRESS__":
                    _, i, n = item
                    self.gen_status.configure(text=t("st_memory_progress", i=i, n=n))
                elif isinstance(item, tuple) and item and item[0] == "__COMPRESS_PROGRESS__":
                    _, i, n = item
                    self.gen_status.configure(text=t("st_compress", i=i, n=n))
                elif isinstance(item, tuple) and item and item[0] == "__COMPRESS_TICK__":
                    _, i, n, nchars, nthink = item
                    if nchars:
                        key = "st_compress_out"
                        val = max(1, nchars // 6)      # ~символов на слово
                    else:
                        key = "st_compress_think"
                        val = max(1, nthink // 6)
                    self.gen_status.configure(text=t(key, i=i, n=n, w=val))
                elif isinstance(item, tuple) and item and item[0] == "__COMPRESS_DONE__":
                    _, summary, target, src_len, stopped = item
                    self._rebuilding = False
                    for b in (self.send_btn, self.clear_btn, self._clear_all_btn,
                              self._mem_rebuild_btn):
                        b.configure(state="normal")
                    self.stop_btn.configure(state="disabled")
                    self.gen_status.configure(text="")
                    if summary and target == "box":
                        box = self._example_box()
                        self._details_backup = box.get("1.0", "end")
                        box.delete("1.0", "end")
                        box.insert("1.0", summary)
                        self._append_chat(t("compress_stopped_note") if stopped
                                          else t("compress_ok_note_box", chars=src_len))
                        self._just_compressed = True
                        self.after(60, self._on_send)
                    elif summary:
                        self._history_backup = list(self.history)
                        self.history = [{"role": "user",
                                         "content": t("compressed_history_intro")
                                         + "\n\n" + summary}]
                        self._reset_memory()
                        # «Сжать пример» заменил всю историю целиком - старый
                        # пересказ story-режима ей больше не соответствует
                        # (индексы/содержимое не те); соберётся заново по
                        # новой, уже сжатой истории при следующем «Продолжить».
                        self._reset_story_recap()
                        self._update_send_btn_label()
                        self._append_chat(t("compress_stopped_note") if stopped
                                          else t("compress_ok_note", msgs=src_len))
                        if self._right_tabs.get() == self._tab_memory:
                            self._refresh_memory_box()
                        self._just_compressed = True
                        self.after(60, self._on_send)
                    elif stopped:
                        self._append_chat(t("compress_cancelled_note"))
                    else:
                        self._append_chat(t("compress_fail_note"))
                        messagebox.showwarning(t("compress_fail_title"),
                                               t("compress_fail_note").strip())
                elif isinstance(item, tuple) and item and item[0] == "__STORY_RECAP_PROGRESS__":
                    _, i, n = item
                    self.gen_status.configure(text=t("st_story_recap", i=i, n=n))
                elif isinstance(item, tuple) and item and item[0] == "__STORY_RECAP_DONE__":
                    _, recap, upto, stopped = item
                    self._rebuilding = False
                    for b in (self.send_btn, self.clear_btn, self._clear_all_btn,
                              self._mem_rebuild_btn):
                        b.configure(state="normal")
                    self.stop_btn.configure(state="disabled")
                    self.gen_status.configure(text="")
                    sr_on = self._sr is not None
                    if sr_on and (recap is None or stopped):
                        self._story_end("")
                    if recap is None:
                        self._append_chat(t("story_recap_fail_note"))
                        messagebox.showwarning(t("story_recap_fail_title"),
                                               t("story_recap_fail_note").strip())
                    elif not recap.strip() and stopped:
                        # остановили ДО того, как хоть что-то пересказалось -
                        # реально отменили, ничего не продвигаем и не шлём
                        self._append_chat(t("story_recap_cancelled_note"))
                    else:
                        self.story_recap = recap
                        self.story_recap_upto = upto
                        self._update_send_btn_label()
                        if stopped:
                            # частично пересказали и остановились - именно
                            # остановились: НЕ продолжаем автоматически в
                            # генерацию, иначе «Стоп» ничего бы не стопал
                            self._append_chat(t("story_recap_stopped_note"))
                        elif sr_on:
                            self._story_step()
                        else:
                            self.after(60, self._on_send)
                elif item == "__DYN_BUILDING__":
                    self.gen_status.configure(text=t("st_dyn_memory"))
                elif isinstance(item, tuple) and item and item[0] == "__DYN_MEMORY__":
                    self._apply_dyn_memory(item[1], item[2])
                elif isinstance(item, tuple) and item and item[0] == "__DYN_FLUSH_DONE__":
                    self._rebuilding = False
                    for b in (self.send_btn, self.clear_btn, self._clear_all_btn,
                              self._mem_rebuild_btn, self.sessions_btn):
                        b.configure(state="normal")
                    self.gen_status.configure(text="")
                    if self._right_tabs.get() == self._tab_memory:
                        self._refresh_memory_box()
                    then, self._dyn_then = self._dyn_then, None
                    if then is not None:
                        then(item[1])
                elif isinstance(item, tuple) and item and item[0] == "__RETRY_DUP__":
                    # НЕ в чат/историю (ломает иммерсивность реплики) -
                    # только статус (заметно, но проходяще; постоянная
                    # запись, капсом в заголовке, уже ушла в Logs)
                    _, i, n = item
                    self.gen_status.configure(text=t("st_retry_dup", i=i, n=n))
                elif isinstance(item, tuple) and item and item[0] == "__TURN__":
                    self._begin_turn(item[1])        # аватарка перед репликой персонажа
                    # и следующий эмотикон его владельца («Группа» - один из двух персонажей)
                    blk = item[2] if len(item) > 2 else "character"
                    self._emote_advance(blk, step=blk not in self._emo_blocks)
                elif isinstance(item, tuple) and item and item[0] == "__EMOTION__":
                    self._emotion_done(*item[1:])
                elif isinstance(item, tuple) and item and item[0] == "__REPLY_OK__":
                    if self.mode_value == "dialogue":
                        self._stage_tick(item[1], None)
                        self._q_reply_ok = item[1]          # тихие задачи - после __DONE__
                    elif self._sr is not None:
                        self._story_part_ok()
                elif isinstance(item, tuple) and item and item[0] == "__STORY_HIDDEN__":
                    self._story_hidden_done(*item[1:])
                elif isinstance(item, tuple) and item and item[0] == "__QUIET__":
                    self._quiet_done(*item[1:])
                elif isinstance(item, tuple) and item and item[0] == "__WD_SUGGEST__":
                    self._wd_suggest_done(*item[1:])
                elif isinstance(item, tuple) and item and item[0] == "__STAGE_JUDGE__":
                    self._stage_judge_done(item[1], item[2])
                elif isinstance(item, tuple) and item and item[0] == "__GROUP_TURN__":
                    self._set_generating(False)       # то же, что __DONE__, + планировщик реплик
                    self._append_chat("\n")
                    self._end_turn()
                    self._group_after_turn(item[1])
                    # учёт одежды - когда цепочка реплик закончилась (иначе мешал бы следующей)
                    if item[1].get("ok") and not self._group_running():
                        self._quiet_kick(item[1].get("model") or self._model_for())
                elif isinstance(item, tuple) and item and item[0] == "__RETRY_THINK__":
                    _, i, n, secs, no_think = item
                    self.gen_status.configure(
                        text=t("st_retry_think_off" if no_think else "st_retry_think",
                               s=secs, i=i, n=n))
                elif isinstance(item, tuple) and item and item[0] == "__RETRY_EMPTY__":
                    _, i, n = item
                    self.gen_status.configure(text=t("st_retry_empty", i=i, n=n))
                elif isinstance(item, tuple) and item and item[0] == "__RETRY_STALL__":
                    # только статус (запись в Logs уже сделал воркер) - в чат
                    # ничего не пишем, как и у остальных авто-перезапросов
                    _, i, n, secs = item
                    self.gen_status.configure(text=t("st_retry_stall", s=secs, i=i, n=n))
                elif isinstance(item, tuple) and item and item[0] == "__RETRY_LOOP__":
                    _, i, n = item
                    self.gen_status.configure(text=t("st_retry_loop", i=i, n=n))
                elif isinstance(item, tuple) and item and item[0] == "__TRIM__":
                    # откатить последние n символов чата (текст этой же
                    # генерации, который сама генерация только что и вывела -
                    # никакой чужой текст так не затронуть, см. _generate_worker)
                    _, n = item
                    if n > 0:
                        self.chat_box.configure(state="normal")
                        self.chat_box.delete(f"end-{n + 1}c", "end-1c")
                        self.chat_box.configure(state="disabled")
                elif isinstance(item, tuple) and item and item[0] == "__DIGEST_REBUILT__":
                    _, ok, upto = item
                    if ok:
                        self.digested_upto = upto
                    else:
                        messagebox.showwarning(t("memory_title"), t("mem_failed"))
                    self._rebuilding = False
                    self._mem_rebuild_btn.configure(state="normal")
                    self.gen_status.configure(text="")
                    if self._right_tabs.get() == self._tab_memory:
                        self._refresh_memory_box()
                elif isinstance(item, tuple):
                    text, tag = item
                    self._append_chat(text, tag)
                else:
                    self._append_chat(item)
        except queue.Empty:
            pass
        flush()
        try:
            while True:
                self._append_log(self.log_queue.get_nowait())
        except queue.Empty:
            pass
