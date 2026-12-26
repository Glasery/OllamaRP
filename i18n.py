"""
Локализация интерфейса (RU / EN).

Единая точка правды по языку приложения. `get_lang()` / `set_lang()` -
текущий язык; `t(key, **fmt)` - строка интерфейса по ключу.

Для данных, которые уже описаны по-русски в других чистых модулях
(`blocks.BLOCK_SPECS`, `inference_spec.INFERENCE_FIELDS`), тут лежат
ТОЛЬКО английские переводы, а русский берётся из исходного модуля. Так
эти модули и их тесты не трогаются.

Скрытые промпты (`prompt_builder`) переведены в самом `prompt_builder`
через параметр `lang=` - здесь их нет.
"""

_lang = "ru"


def get_lang() -> str:
    return _lang


def set_lang(value) -> str:
    global _lang
    _lang = "en" if str(value).strip().lower() in ("en", "eng", "english") else "ru"
    return _lang


def t(key: str, **fmt) -> str:
    entry = _UI.get(key)
    if not entry:
        return key
    s = entry.get(_lang) or entry.get("ru") or key
    return s.format(**fmt) if fmt else s


# --- строки интерфейса ------------------------------------------------------
_UI = {
    # верхняя панель
    "app_title": {"ru": "Ollama RP", "en": "Ollama RP"},
    "model_label": {"ru": "Модель:", "en": "Model:"},
    "refresh_models": {"ru": "Обновить список", "en": "Refresh list"},
    "about": {"ru": "О приложении", "en": "About"},
    "help": {"ru": "Помощь", "en": "Help"},
    "faq": {"ru": "FAQ", "en": "FAQ"},
    "download_models": {"ru": "Скачать модели", "en": "Download models"},
    "open_cmd": {"ru": "Запустить cmd", "en": "Open cmd"},
    # окно «Скачать модели» (model_catalog_ui.py)
    "mc_broken": {"ru": "связь с Ollama прервалась. Проверьте, что она запущена, и нажмите «Скачать» "
                        "ещё раз: скачивание продолжится с того же места.",
                  "en": "the connection to Ollama was lost. Check that it is running and press Download "
                        "again: it will continue from the same place."},
    "mc_title": {"ru": "Проверенные модели",
                 "en": "Tested models"},
    "mc_intro": {"ru": "Эти модели проверены на длинном ролевом диалоге (40 реплик, русский язык). Скорость измерена на RTX 3080 10 ГБ и 32 ГБ ОЗУ, на другом компьютере она будет иной.",
                 "en": "These models were tested on a long roleplay dialogue (40 turns, in Russian). Speed was measured on an RTX 3080 10 GB with 32 GB of RAM; it will differ on another computer."},
    "mc_group_best": {"ru": "Советуем",
                      "en": "Recommended"},
    "mc_group_ok": {"ru": "Можно попробовать",
                    "en": "Worth a try"},
    "mc_group_bad": {"ru": "Проверены, но не советуем",
                     "en": "Tested, not recommended"},
    "mc_size": {"ru": "{gb} ГБ",
                "en": "{gb} GB"},
    "mc_reply": {"ru": "Ответ ≈{s} с",
                 "en": "Reply ≈{s} s"},
    "mc_tps": {"ru": "{n} токенов/с",
               "en": "{n} tokens/s"},
    "mc_memory": {"ru": "сборка памяти {s} с за 40 реплик",
                  "en": "memory building {s} s per 40 turns"},
    "mc_ram": {"ru": "в работе занимает {gb} ГБ",
               "en": "uses {gb} GB when running"},
    "mc_untested": {"ru": "Ещё не проверена, скорость не измерена · в работе займёт примерно {gb} ГБ (расчёт)",
                    "en": "Not tested yet, speed not measured · will use about {gb} GB when running (estimate)"},
    "mc_download": {"ru": "Скачать",
                    "en": "Download"},
    "mc_stop": {"ru": "Остановить",
                "en": "Stop"},
    "mc_installed": {"ru": "✓ Установлена",
                     "en": "✓ Installed"},
    "mc_page": {"ru": "Страница модели",
                "en": "Model page"},
    "mc_library": {"ru": "Другие модели (сайт Ollama)",
                   "en": "Other models (Ollama site)"},
    "mc_free": {"ru": "Свободно на диске: {gb} ГБ",
                "en": "Free disk space: {gb} GB"},
    "mc_confirm": {"ru": "Скачать {name} ({gb} ГБ)?",
                   "en": "Download {name} ({gb} GB)?"},
    "mc_no_space": {"ru": "Не хватает места на диске: модель занимает {gb} ГБ, свободно {free} ГБ.",
                    "en": "Not enough disk space: the model takes {gb} GB, {free} GB is free."},
    "mc_starting": {"ru": "Начинаю скачивание…",
                    "en": "Starting the download…"},
    "mc_progress": {"ru": "Скачано {pct}%: {done} из {total} ГБ. Окно можно закрыть.",
                    "en": "{pct}% downloaded: {done} of {total} GB. You can close this window."},
    "mc_checking": {"ru": "Проверяю файл, это может занять пару минут…",
                    "en": "Checking the file, this may take a couple of minutes…"},
    "mc_stopping": {"ru": "Останавливаю…",
                    "en": "Stopping…"},
    "mc_stopped": {"ru": "Остановлено. Нажмите «Скачать», чтобы продолжить с того же места.",
                   "en": "Stopped. Press Download to continue from the same place."},
    "mc_error": {"ru": "Не скачалось: {err}",
                 "en": "Download failed: {err}"},
    "cheatsheet_title": {"ru": "Шпаргалка по командам Ollama",
                         "en": "Ollama command cheat sheet"},
    "cmd_failed_title": {"ru": "Командная строка", "en": "Command line"},
    "cmd_failed_msg": {"ru": "Не удалось открыть командную строку:\n{err}",
                       "en": "Could not open a command line:\n{err}"},
    "lang_label": {"ru": "Язык:", "en": "Language:"},
    "no_models": {"ru": "модели не найдены", "en": "no models found"},
    "ollama_unreachable": {
        "ru": "Не удалось подключиться к Ollama. Проверь, что она запущена "
              "(команда 'ollama serve' или иконка в трее).",
        "en": "Could not connect to Ollama. Make sure it is running "
              "('ollama serve' or the tray icon).",
    },
    "lang_busy_title": {"ru": "Язык", "en": "Language"},
    "lang_busy": {"ru": "Дождись окончания генерации, потом переключай язык.",
                  "en": "Wait until generation finishes, then switch the language."},

    # вторая строка (активные пресеты)
    "active_chat": {
        "ru": "Режим Chat — без ролплея и промптов; на ответ влияют только "
              "Настройки и модель",
        "en": "Chat mode — no roleplay or prompts; only Settings and the model "
              "affect the reply",
    },
    "lbl_you": {"ru": "Вы", "en": "You"},
    "lbl_character": {"ru": "Персонаж", "en": "Character"},
    "lbl_character2": {"ru": "Второй", "en": "Second"},
    "lbl_character3": {"ru": "Третий", "en": "Third"},
    "lbl_characters": {"ru": "Персонажи", "en": "Characters"},
    "lbl_location": {"ru": "Локация", "en": "Location"},
    "lbl_scenario": {"ru": "Сценарий", "en": "Scenario"},
    "lbl_configuration": {"ru": "Конфигурация", "en": "Configuration"},
    "lbl_protagonist": {"ru": "Главный герой", "en": "Protagonist"},
    "lbl_size": {"ru": "Размер", "en": "Length"},

    # левая колонка
    "tab_scene": {"ru": "Сцена", "en": "Scene"},
    "tab_settings": {"ru": "Настройки", "en": "Settings"},
    "scene_presets": {"ru": "Пресеты сцены", "en": "Scene presets"},
    "configure_btn": {"ru": "Настроить", "en": "Manage"},
    "add_btn": {"ru": "Добавить", "en": "Add"},
    "story_chars_label": {"ru": "Персонажи (история)", "en": "Characters (story)"},
    "story_size_label": {"ru": "Размер истории", "en": "Story length"},
    "extra_details_label": {"ru": "Дополнительные детали (опционально)",
                            "en": "Additional details (optional)"},
    "none_hint": {"ru": "«{none}» — блок не участвует в промпте",
                  "en": "«{none}» — the block is left out of the prompt"},
    "no_chars": {"ru": "(персонажи не добавлены)", "en": "(no characters added)"},
    "unnamed": {"ru": "(без имени)", "en": "(unnamed)"},
    "chat_mode_note": {
        "ru": "Режим Chat: ролплей, сцена и память отключены.\n\n"
              "На ответ влияют только вкладка Настройки и сама модель —\n"
              "чистый тест параметров без влияния твоих промптов.\n\n"
              "Настройки — на вкладке Настройки, вывод запросов — в Logs.",
        "en": "Chat mode: roleplay, scene and memory are off.\n\n"
              "Only the Settings tab and the model itself shape the reply —\n"
              "a clean parameter test with none of your prompts.\n\n"
              "Parameters are on the Settings tab, request dumps go to Logs.",
    },

    # вкладка настроек
    "gen_params": {"ru": "Параметры генерации", "en": "Generation parameters"},
    "mp_off": {"ru": "Выключено: для всех моделей действуют поля ниже.",
               "en": "Off: the fields below apply to every model."},
    "mp_none": {"ru": "Для этой модели рекомендаций нет — действуют поля ниже.",
                "en": "No recommendations for this model — the fields below apply."},
    "mp_verified": {"ru": "✔ Для этой модели подобрано стендом: {params}. Поля ниже к ней не применяются.",
                    "en": "✔ Tuned for this model by the test bench: {params}. The fields below do not apply to it."},
    "mp_card": {"ru": "Для этой модели — советы из её карточки (стендом ещё не проверено): {params}. "
                      "Поля ниже к ней не применяются.",
                "en": "For this model — advice from its model card (not yet checked by the bench): {params}. "
                      "The fields below do not apply to it."},
    "settings_intro": {
        "ru": "Уходят в модель с каждым запросом. Пустое поле = параметр не "
              "отправляется, действует значение по умолчанию модели. «Optimal» "
              "— рекомендованные значения (они же стоят по умолчанию при первом "
              "запуске).",
        "en": "Sent to the model with every request. An empty field = the "
              "parameter is not sent and the model's own default applies. "
              "«Optimal» restores the recommended values (also the defaults on "
              "first launch).",
    },
    "save_settings": {"ru": "Сохранить настройки", "en": "Save settings"},
    "optimal_btn": {"ru": "Optimal", "en": "Optimal"},
    "clear_btn": {"ru": "Очистить", "en": "Clear"},
    "settings_saved_title": {"ru": "Настройки", "en": "Settings"},
    "settings_saved_msg": {"ru": "Параметры генерации сохранены.",
                           "en": "Generation parameters saved."},

    # центральная колонка
    "mode_dialogue": {"ru": "Диалог", "en": "Dialogue"},
    "mode_story": {"ru": "История", "en": "Story"},
    "mode_chat": {"ru": "Чат", "en": "Chat"},
    "mode_group": {"ru": "Группа", "en": "Group"},
    "hint_group": {
        "ru": "Группа: два персонажа говорят сами, вы — молчаливый наблюдатель",
        "en": "Group: two characters talk by themselves, you are a silent observer"},
    "hint_dialogue": {"ru": "Диалог с одним персонажем — реплики по очереди",
                      "en": "Dialogue with one character — turn by turn"},
    "hint_story": {"ru": "Генерация истории по заранее заданным параметрам",
                   "en": "Story generation from preset parameters"},
    "hint_chat": {"ru": "Тестовый чат: возможности модели с разными параметрами",
                  "en": "Test chat: the model's behaviour under different parameters"},
    "dlg_action_label": {"ru": "Твоё действие (в чат уйдёт курсивом)",
                         "en": "Your action (shown in italics in the chat)"},
    "dlg_reply_label": {"ru": "Твоя реплика (только речь)",
                        "en": "Your line (speech only)"},
    "story_input_label": {"ru": "Указания к истории / правки (необязательно)",
                          "en": "Story directions / edits (optional)"},
    "chat_msg_label": {"ru": "Сообщение", "en": "Message"},
    "chat_attach_btn": {"ru": "🖼 Картинка", "en": "🖼 Image"},
    "chat_attach_clear": {"ru": "✕", "en": "✕"},
    "chat_attach_pick": {"ru": "Выберите картинку", "en": "Choose an image"},
    "chat_attach_files": {"ru": "Картинки", "en": "Images"},
    "chat_attached": {"ru": "📎 {names}", "en": "📎 {names}"},
    "chat_attach_none_title": {"ru": "Модель не видит картинки",
                               "en": "The model can't see images"},
    "chat_attach_none": {
        "ru": "Модель «{model}» не умеет работать с картинками: в Ollama у неё нет "
              "отметки vision.\n\nКартинки понимают, например, omega-arsenal-vision "
              "и Ministral. Выберите такую модель в главном меню.",
        "en": "The model \"{model}\" can't work with images: Ollama doesn't mark it "
              "as vision.\n\nPick a vision model (e.g. omega-arsenal-vision or "
              "Ministral) in the main menu."},
    "chat_attach_bad": {"ru": "Не удалось открыть картинку:\n{err}",
                        "en": "Couldn't open the image:\n{err}"},
    "chat_img_note": {"ru": "[картинка: {name}]", "en": "[image: {name}]"},
    "log_image_stub": {"ru": "<картинка, {kb} КБ>", "en": "<image, {kb} KB>"},
    "hint_send_group": {
        "ru": "Ctrl+Enter — реплика героя · ▶ Авто — персонажи говорят сами · » Шаг — одна реплика",
        "en": "Ctrl+Enter — hero's line · ▶ Auto — characters talk by themselves · » Step — one line"},
    "group_action_label": {"ru": "Действие героя (курсивом)", "en": "Hero's action (italics)"},
    "group_to_label": {"ru": "Кому:", "en": "To:"},
    "group_to_all": {"ru": "Всем", "en": "Everyone"},
    "group_auto_btn": {"ru": "▶ Авто", "en": "▶ Auto"},
    "group_pause_btn": {"ru": "‖ Пауза", "en": "‖ Pause"},
    "group_pausing_btn": {"ru": "‖ …", "en": "‖ …"},
    "group_step_btn": {"ru": "» Шаг", "en": "» Step"},
    "group_turns_label": {"ru": "Лимит реплик автодиалога", "en": "Auto-dialogue line limit"},
    "group_len_label": {"ru": "Средняя длина реплики", "en": "Average line length"},
    "group_len_value": {"ru": "~{n} симв.", "en": "~{n} chars"},
    # тихие задачи
    "st_quiet_memory": {"ru": "Память собирается в фоне…", "en": "Memory is being built in the background…"},
    "st_quiet_dyn": {"ru": "Память персонажа обновляется в фоне…",
                     "en": "Character memory is being updated in the background…"},
    # «Кто во что одет»
    "wd_track": {"ru": "Следить за одеждой", "en": "Track clothes"},
    "emo_track": {"ru": "Следить за эмоциями (эмотикон по эмоции реплики)",
                  "en": "Track emotions (emoticon by the emotion of the line)"},
    "wd_show": {"ru": "▸ Одежда", "en": "▸ Clothes"},
    "wd_hide": {"ru": "▾ Скрыть", "en": "▾ Hide"},
    "wd_suggest": {"ru": "Предложить по сценарию", "en": "Suggest from the scenario"},
    "wd_suggesting": {"ru": "Подбираю…", "en": "Thinking…"},
    "wd_help": {
        "ru": "Кто во что одет - вещи через запятую в поле каждого человека. Сюда же - украшения и "
              "всё, что закреплено или вставлено. Модель видит список в каждом запросе и раз в 3 "
              "реплики сама его обновляет (после реплики, ждать не нужно). Можно править в любой "
              "момент; список хранится с диалогом, «Очистить» возвращает его к началу.",
        "en": "Who wears what - items separated by commas in each person's field. Jewellery and anything "
              "fastened or inserted go here too. The model sees the list in every request and "
              "updates it itself every 3 lines (after the line, no waiting). Edit it any time; "
              "the list is saved with the dialogue, “Clear” returns it to the start."},
    "wd_title": {"ru": "Одежда", "en": "Clothes"},
    "wd_no_names": {"ru": "Сначала выберите героя и персонажа на сцене.",
                    "en": "Choose the hero and the character on the scene first."},
    "wd_replace_q": {"ru": "Заменить текущий список одежды новым?",
                     "en": "Replace the current clothes list with a new one?"},
    "wd_suggest_fail": {"ru": "Модель не предложила одежду. Попробуйте ещё раз или впишите сами.",
                        "en": "The model did not suggest clothes. Try again or type them yourself."},
    "log_wd_req": {"ru": "ОДЕЖДА: запрос учёта", "en": "CLOTHES: tracking request"},
    "log_wd_resp": {"ru": "ОДЕЖДА: ответ учёта", "en": "CLOTHES: tracking reply"},
    "log_wd_mem_drop": {"ru": "ОДЕЖДА: из сводки памяти вычеркнуто (снятая вещь «на ней»)",
                        "en": "CLOTHES: removed from the memory summary (a removed item “worn”)"},
    "log_wd_sug_req": {"ru": "ОДЕЖДА: запрос начальной одежды", "en": "CLOTHES: starting clothes request"},
    "log_wd_sug_resp": {"ru": "ОДЕЖДА: начальная одежда", "en": "CLOTHES: starting clothes"},
    "group_len_help": {
        "ru": "Сколько в среднем говорит персонаж за реплику (символов речи). Длина всё равно "
              "меняется от хода к ходу: короткая / средняя / развёрнутая реплика, на короткую "
              "фразу - чаще короткий ответ. Действие и лимит токенов подстраиваются сами.",
        "en": "How much a character says per line on average (characters of speech). The length "
              "still varies from turn to turn: short / medium / longer line, a short remark more "
              "often gets a short answer. The action and the token limit adjust by themselves."},
    "group_turns_help": {
        "ru": "Сколько реплик подряд персонажи говорят сами после «▶ Авто» (1–200). Автодиалог "
              "сам останавливается раньше, если к вам обращаются: ответьте или нажмите «▶ Авто» / «» Шаг».",
        "en": "How many lines in a row the characters say by themselves after “▶ Auto” (1–200). The "
              "auto-dialogue stops earlier by itself when someone addresses you: answer or press “▶ Auto” / “» Step”."},
    "group_err_title": {"ru": "Режим «Группа»", "en": "“Group” mode"},
    "group_err_missing": {
        "ru": "Выберите двух персонажей: «Персонаж» и «Второй персонаж».",
        "en": "Pick two characters: “Character” and “Second character”."},
    "group_err_same_char": {
        "ru": "Выбран один и тот же персонаж дважды — выберите разных.",
        "en": "The same character is chosen twice — pick different ones."},
    "group_err_name_clash": {
        "ru": "Имя персонажа совпадает с именем героя — модель различает участников по именам. "
              "Переименуйте одного из них.",
        "en": "A character has the same name as the hero — the model tells the participants "
              "apart by name. Rename one of them."},
    "group_mute_label": {"ru": "Заглушить", "en": "Mute"},
    "group_mute_hero_label": {"ru": "Заглушить: к герою не обращаются",
                              "en": "Mute: nobody addresses the hero"},
    "group_err_hero_needs_two": {
        "ru": "Героя можно заглушить, только когда в сцене хотя бы два персонажа: иначе "
              "говорить будет не с кем. Сначала включите заглушённого персонажа.",
        "en": "The hero can be muted only while at least two characters are in the scene: "
              "otherwise nobody can talk. Unmute the character first."},
    "group_err_hero_muted_char": {
        "ru": "Герой заглушён — если заглушить и этого персонажа, оставшемуся будет не с кем "
              "говорить. Сначала снимите «Заглушить» с героя.",
        "en": "The hero is muted — muting a character too would leave the other one "
              "with nobody to talk to. Unmute the hero first."},
    "group_err_hero_muted_send": {
        "ru": "Герой заглушён: персонажи говорят друг с другом и к нему не обращаются. "
              "Чтобы сказать что-то, снимите «Заглушить» с героя.",
        "en": "The hero is muted: the characters talk to each other and don't address "
              "them. Unmute the hero to say something."},
    "st_group_hero_muted": {
        "ru": "🔇 Герой заглушён — к нему не обращаются",
        "en": "🔇 The hero is muted — nobody addresses them"},
    "group_delay_label": {"ru": "Пауза между репликами", "en": "Pause between lines"},
    "group_delay_value": {"ru": "{n} с", "en": "{n} s"},
    "group_delay_off": {"ru": "без паузы", "en": "no pause"},
    "group_delay_help": {
        "ru": "Сколько секунд ждать после реплики персонажа, прежде чем заговорит "
              "следующий, — чтобы успеть прочитать. На ваши реплики не влияет: "
              "если вы ответите во время паузы, ваш ответ уйдёт сразу.",
        "en": "How many seconds to wait after a character's line before the next one "
              "speaks — time to read. Your own lines are not delayed: answering during "
              "the pause sends your line right away."},
    "st_group_next_in": {"ru": "⏳ следующая реплика через {n} с",
                         "en": "⏳ next line in {n} s"},
    "group_err_both_muted": {
        "ru": "Нельзя заглушить всех персонажей — кто-то должен отвечать. Сначала включите другого.",
        "en": "You cannot mute every character — someone has to answer. Unmute another one first."},
    "st_group_muted_some": {
        "ru": "🔇 {muted} заглушён(а): в сцене остаются {active}",
        "en": "🔇 {muted} is muted: {active} stay in the scene"},
    "st_group_muted": {
        "ru": "🔇 {muted} заглушён(а): автодиалог недоступен, герой общается только с {active}",
        "en": "🔇 {muted} is muted: auto-dialogue is unavailable, the hero talks only to {active}"},
    "group_err_muted_noauto": {
        "ru": "Заглушены: {muted}. Автодиалог и «» Шаг» недоступны, пока в сцене один персонаж. "
              "Герой общается только с «{active}». Отключите «Заглушить», чтобы продолжить.",
        "en": "Muted: {muted}. Auto-dialogue and “» Step” are unavailable while only one character is in the scene. "
              "The hero talks only to “{active}”. Turn off “Mute” to continue."},
    "st_group_muted_noauto": {
        "ru": "🔇 Один из персонажей заглушён — автодиалог недоступен. Отключите мьют, чтобы продолжить",
        "en": "🔇 One of the characters is muted — auto-dialogue is unavailable. Unmute to continue"},
    "st_group_turn": {"ru": "💬 говорит {name}…", "en": "💬 {name} is speaking…"},
    "st_group_wait_hero": {
        "ru": "‖ {name} обращается к вам — ответьте или нажмите «▶ Авто» / «» Шаг»",
        "en": "‖ {name} addresses you — answer or press “▶ Auto” / “» Step”"},
    # «детальный сценарий» (этапы)
    "stg_switch": {"ru": "Детальный сценарий (по этапам)", "en": "Detailed scenario (stages)"},
    "stg_mode_label": {"ru": "Этапы:", "en": "Stages:"},
    "stg_mode_append": {"ru": "дополняют", "en": "add up"},
    "stg_mode_replace": {"ru": "заменяют", "en": "replace"},
    "stg_hint_append": {
        "ru": "Каждый новый этап добавляется к прежним и становится главным. Модель видит "
              "пройденные этапы и текущий, будущие — никогда. Следующий этап добавляется "
              "сам через заданное число ответов персонажа.",
        "en": "Each new stage is added to the previous ones and becomes the main one. The model "
              "sees past stages and the current one, never future ones. The next stage is added "
              "by itself after the given number of character replies."},
    "stg_hint_replace": {
        "ru": "Новый этап заменяет прежний: модель видит только текущий. Переход — по числу "
              "ответов или по условию (его проверяет короткий скрытый запрос; персонаж условие "
              "не видит, чтобы не бежать к нему).",
        "en": "A new stage replaces the previous one: the model sees only the current one. It "
              "moves on after a number of replies or when a condition is met (checked by a short "
              "hidden request; the character does not see the condition, so it won't rush to it)."},
    # «История» по частям (story_run)
    "story_parts": {"ru": "Писать по частям, с проверками", "en": "Write in parts, with checks"},
    "stage_paras_cnt": {"ru": "абзацев {n}/{need}", "en": "paragraphs {n}/{need}"},
    "story_few_paras": {"ru": "абзацев {n} из {need}", "en": "paragraphs {n} of {need}"},
    "stg_view_label": {"ru": "Настройки для:", "en": "Settings for:"},
    "stg_view_dialogue": {"ru": "Диалог и Группа", "en": "Dialogue and Group"},
    "stg_view_story": {"ru": "История", "en": "Story"},
    "stg_hint_story": {
        "ru": "Рассказ пишется по этапам. После каждого ответа модели считаются абзацы этапа и "
              "проверяется, всё ли произошло. Не хватает — ещё один запрос на продолжение, и так до "
              "«Макс. дописываний». Пустое поле — приложение решает само по «Размеру истории».",
        "en": "The story is written stage by stage. After every model reply the paragraphs of the stage "
              "are counted and the events are checked. If something is missing, one more request "
              "continues the text, up to “Max. extra requests”. An empty field means the app decides "
              "by itself from “Story length”."},
    "stg_paras": {"ru": "Минимум абзацев:", "en": "Min. paragraphs:"},
    "stg_regen": {"ru": "Макс. дописываний:", "en": "Max. extra requests:"},
    "stg_auto": {"ru": "авто", "en": "auto"},
    "stg_check_story": {"ru": "Проверять события и условие", "en": "Check the events and the condition"},
    "stg_onmax_story": {"ru": "Если дописывания кончились, а этап не выполнен:",
                        "en": "If extra requests ran out and the stage is not done:"},
    "stg_cond_story": {"ru": "Что должно случиться к концу этапа", "en": "What must happen by the end of the stage"},
    "st_story_plan": {"ru": "🗺 составляю план истории…", "en": "🗺 planning the story…"},
    "st_story_part": {"ru": "✍ этап {i}/{n}, часть {p} · абзацев {w} из ~{total}",
                      "en": "✍ stage {i}/{n}, part {p} · paragraphs {w} of ~{total}"},
    "st_story_judge": {"ru": "⚖ проверяю, всё ли из этапа написано…",
                       "en": "⚖ checking the stage is fully written…"},
    "st_story_skip": {"ru": "➜ после этой части — следующий этап", "en": "➜ next stage after this part"},
    "st_story_done": {"ru": "✔ история закончена", "en": "✔ the story is finished"},
    "story_pause": {
        "ru": "[Пауза: этап не выполнен. Не хватает: {what}. Впишите указание и нажмите "
              "«Продолжить историю» или «Дальше ▶».]",
        "en": "[Paused: the stage is not done. Missing: {what}. Type a direction and press "
              "“Continue story”, or press “Next ▶”.]"},
    "story_repeat_err": {
        "ru": "[Модель повторяет уже написанное. Впишите указание, что должно случиться, и нажмите "
              "«Продолжить историю».]",
        "en": "[The model keeps repeating itself. Type what should happen next and press “Continue story”.]"},
    "story_net_err": {"ru": "[Не удалось составить план: Ollama не ответила. Попробуйте ещё раз.]",
                      "en": "[Could not make a plan: Ollama did not answer. Try again.]"},
    "log_story_plan_req": {"ru": "ИСТОРИЯ: план - запрос", "en": "STORY: plan - request"},
    "log_story_plan_resp": {"ru": "ИСТОРИЯ: план - ответ", "en": "STORY: plan - response"},
    "log_story_judge_req": {"ru": "ИСТОРИЯ: проверка этапа - запрос", "en": "STORY: stage check - request"},
    "log_story_judge_resp": {"ru": "ИСТОРИЯ: проверка этапа - ответ", "en": "STORY: stage check - response"},
    "stg_n": {"ru": "Этап {i}", "en": "Stage {i}"},
    "stg_title": {"ru": "Название", "en": "Title"},
    "stg_desc": {"ru": "Что происходит (это видит модель)", "en": "What happens (the model sees this)"},
    "stg_cond": {"ru": "Условие перехода (персонаж его не видит)",
                 "en": "Condition to move on (the character does not see it)"},
    "stg_check": {"ru": "Проверять условие", "en": "Check the condition"},
    "stg_after": {"ru": "Следующий этап — через ответов:", "en": "Next stage after replies:"},
    "stg_min": {"ru": "Мин. ответов:", "en": "Min. replies:"},
    "stg_min_nocheck": {"ru": "Перейти дальше через ответов:", "en": "Move on after replies:"},
    "stg_max": {"ru": "Макс.:", "en": "Max.:"},
    "stg_onmax": {"ru": "Если к макс. условие не выполнено:", "en": "If the condition is unmet at max.:"},
    "stg_onmax_advance": {"ru": "перейти дальше", "en": "move on"},
    "stg_onmax_pause": {"ru": "пауза", "en": "pause"},
    "stg_onmax_stay": {"ru": "остаться на этапе", "en": "stay on the stage"},
    "stg_add": {"ru": "+ Добавить этап", "en": "+ Add stage"},
    "stg_empty": {"ru": "Этапов пока нет.", "en": "No stages yet."},
    "stage_next_btn": {"ru": "Дальше ▶", "en": "Next ▶"},
    "stage_untitled": {"ru": "Этап {i}", "en": "Stage {i}"},
    "stage_bar_lbl": {"ru": "Этап {i}/{n}: {title} · {cnt}",
                      "en": "Stage {i}/{n}: {title} · {cnt}"},
    "stage_done_lbl": {"ru": "Этапы пройдены ({n}/{n})", "en": "All stages done ({n}/{n})"},
    "stage_paused_lbl": {"ru": "⏸ затянулся", "en": "⏸ overran"},
    "st_stage_done": {"ru": "✔ все этапы сценария пройдены", "en": "✔ all scenario stages done"},
    "st_stage_next": {"ru": "➜ новый этап: {title}", "en": "➜ new stage: {title}"},
    "st_stage_pause": {"ru": "⏸ условие этапа не выполнено", "en": "⏸ stage condition not met"},
    "st_stage_judge": {"ru": "⚖ проверяю условие этапа…", "en": "⚖ checking the stage condition…"},
    "log_stage_judge_req": {"ru": "ЭТАП: проверка условия - запрос",
                            "en": "STAGE: condition check - request"},
    "log_stage_judge_resp": {"ru": "ЭТАП: проверка условия - ответ",
                             "en": "STAGE: condition check - response"},
    "st_group_paused": {"ru": "‖ автодиалог на паузе", "en": "‖ auto-dialogue paused"},
    "st_group_limit": {
        "ru": "⏹ лимит реплик ({n}) — «▶ Авто», чтобы продолжить",
        "en": "⏹ line limit ({n}) reached — “▶ Auto” to continue"},
    "st_group_pending": {
        "ru": "⏳ ваша реплика встанет сразу после текущей",
        "en": "⏳ your line goes in right after the current one"},
    "dyn_state_off": {"ru": "Выкл", "en": "Off"},
    "dyn_state_read": {"ru": "Чтение", "en": "Read"},
    "dyn_state_update": {"ru": "Обновление", "en": "Update"},
    "hint_send_dialogue": {
        "ru": "Ctrl+Enter — отправить · достаточно заполнить одно из полей",
        "en": "Ctrl+Enter — send · filling in just one field is enough",
    },
    "hint_send_story": {
        "ru": "Ctrl+Enter — сгенерировать · пусто = «напиши / продолжай историю»",
        "en": "Ctrl+Enter — generate · empty = “write / continue the story”",
    },
    "hint_send_chat": {
        "ru": "Ctrl+Enter — отправить · без system-промпта, влияют только Настройки",
        "en": "Ctrl+Enter — send · no system prompt, only Settings apply",
    },
    "send": {"ru": "Отправить", "en": "Send"},
    "generate_story": {"ru": "Сгенерировать историю", "en": "Generate story"},
    "continue_story_btn": {"ru": "Продолжить историю", "en": "Continue story"},
    "stop": {"ru": "Стоп", "en": "Stop"},
    "clear_all": {"ru": "Очистить всё", "en": "Clear all"},
    "export": {"ru": "Экспорт…", "en": "Export…"},
    "sessions_btn": {"ru": "Сохранения…", "en": "Saves…"},

    # сохранённые диалоги (sessions_ui.py / gui._session_*)
    "sess_title": {"ru": "Сохранённые диалоги", "en": "Saved dialogues"},
    "sess_intro": {
        "ru": "Сохраняет текущий диалог целиком: чат, историю, память, выбранные "
              "пресеты, режим, модель и недописанные поля. «Загрузить» вернёт всё "
              "ровно с этого места — в том числе после перезапуска приложения.",
        "en": "Saves the current dialogue as a whole: chat, history, memory, selected "
              "presets, mode, model and unsent input. “Load” brings everything back "
              "exactly from that point — also after restarting the app."},
    "sess_name_label": {"ru": "Название сохранения", "en": "Save name"},
    "sess_save_new": {"ru": "Сохранить как новое", "en": "Save as new"},
    "sess_load": {"ru": "Загрузить", "en": "Load"},
    "sess_overwrite": {"ru": "Перезаписать", "en": "Overwrite"},
    "sess_delete": {"ru": "Удалить", "en": "Delete"},
    "sess_empty": {"ru": "Сохранений пока нет.", "en": "No saves yet."},
    "sess_info": {"ru": "{mode} · реплик в истории: {turns} · {saved}",
                  "en": "{mode} · history entries: {turns} · {saved}"},
    "sess_nothing": {"ru": "Пока нечего сохранять — диалог пуст.",
                     "en": "Nothing to save yet — the dialogue is empty."},
    "sess_busy": {"ru": "Дождитесь конца генерации (или нажмите «Стоп»), потом сохраняйте и загружайте.",
                  "en": "Wait for the generation to finish (or press “Stop”) before saving or loading."},
    "sess_saved": {"ru": "Сохранено: «{name}».", "en": "Saved: “{name}”."},
    "sess_overwrite_q": {"ru": "Перезаписать сохранение «{name}» текущим диалогом?",
                         "en": "Overwrite the save “{name}” with the current dialogue?"},
    "sess_delete_q": {"ru": "Удалить сохранение «{name}»? Это нельзя отменить.",
                      "en": "Delete the save “{name}”? This cannot be undone."},
    "sess_replace_q": {"ru": "Текущий диалог будет заменён сохранённым «{name}». Продолжить?\n\n(Чтобы не потерять текущий, сначала сохраните его.)",
                       "en": "The current dialogue will be replaced with the save “{name}”. Continue?\n\n(Save the current one first if you want to keep it.)"},
    "sess_err": {"ru": "Не удалось: {err}", "en": "Failed: {err}"},
    "sess_err_read": {"ru": "Сохранение «{name}» не читается: {err}",
                      "en": "The save “{name}” cannot be read: {err}"},
    "sess_loaded": {"ru": "Загружено: «{name}». Можно продолжать.",
                    "en": "Loaded: “{name}”. You can continue."},
    "sess_restored_presets": {
        "ru": "Эти пресеты были удалены после сохранения — восстановлены из сохранения: {names}.",
        "en": "These presets were deleted after the save — restored from the save: {names}."},
    "sess_model_missing": {
        "ru": "Модель «{model}» из сохранения не установлена — оставлена текущая.",
        "en": "The save's model “{model}” is not installed — the current one is kept."},
    "sess_dyn_q": {
        "ru": "Обновить динамическую память персонажа «{name}» перед сохранением?\n\n"
              "Чтобы не потерять последние события, сначала обновится память диалога, "
              "затем динамическая память (два запроса подряд — может занять время).\n\n"
              "Да — обновить и сохранить\nНет — сохранить без обновления\nОтмена — не сохранять",
        "en": "Update the dynamic memory of “{name}” before saving?\n\n"
              "So that the latest events are not lost, the dialogue memory is updated first, "
              "then the dynamic memory (two requests in a row — may take a while).\n\n"
              "Yes — update and save\nNo — save without updating\nCancel — do not save"},
    "sess_dyn_failed": {
        "ru": "Динамическую память обновить не удалось (смотрите Logs) — диалог сохранён без обновления.",
        "en": "The dynamic memory could not be updated (see Logs) — the dialogue was saved without it."},
    "sess_dyn_nomodel": {
        "ru": "Не выбрана модель — динамическая память не обновлена, диалог сохранён как есть.",
        "en": "No model selected — the dynamic memory was not updated, the dialogue was saved as is."},
    "sess_default_name": {"ru": "{who} — {date}", "en": "{who} — {date}"},

    # правая колонка
    "tab_logs": {"ru": "Logs", "en": "Logs"},
    "tab_memory": {"ru": "Память", "en": "Memory"},
    "tab_logs_short": {"ru": "Логи", "en": "Logs"},
    "logs_hint": {
        "ru": "Дословные запросы к модели и её полные ответы — как есть, без правок.",
        "en": "Verbatim requests to the model and its full replies — as is, unedited.",
    },
    "mem_prompt_btn": {"ru": "Промпт памяти", "en": "Memory prompt"},
    "mem_rebuild_btn": {"ru": "Пересобрать", "en": "Rebuild"},
    "mem_apply_btn": {"ru": "Применить", "en": "Apply"},
    "memory_hint": {
        "ru": "Сжатая «память» прошлых событий — раз в N ходов собирается "
              "скрытым запросом.",
        "en": "A compressed “memory” of past events — rebuilt by a hidden "
              "request every N turns.",
    },

    # статус генерации
    "st_wait": {"ru": "⏳ ждём модель…", "en": "⏳ waiting for the model…"},
    "st_think": {"ru": "💭 размышляет…", "en": "💭 thinking…"},
    "st_answer": {"ru": "✍ отвечает…", "en": "✍ replying…"},
    "st_memory": {"ru": "🧠 собираю память…", "en": "🧠 building memory…"},
    "st_memory_progress": {"ru": "🧠 память {i}/{n}", "en": "🧠 memory {i}/{n}"},
    "st_dyn_memory": {"ru": "🧠 обновляю динамическую память персонажа…",
                      "en": "🧠 updating the character's dynamic memory…"},

    # динамическая память персонажа (dynamic_memory.py, форма пресета, gui._dyn_*)
    "dyn_states_label": {
        "ru": "Динамическая память персонажа: ", "en": "Character's dynamic memory: "},
    "dyn_enable": {
        "ru": "Динамическая память персонажа",
        "en": "Character's dynamic memory"},
    "dyn_hint": {
        "ru": "Персонаж запоминает самое важное между диалогами (только собеседник, не герой). "
              "Выкл — память не используется; Чтение — идёт в промпт персонажа, но не обновляется "
              "(можно пробовать сцену, не засоряя память); Обновление — читается и обновляется. "
              "Приложение само обновляет память по ходу диалога, держа три раздела: отношения, "
              "изменения персонажа, важные события и факты. Опирается на "
              "память диалога (в Settings «Размер истории» больше 0). Предел размера (в Settings) — "
              "дальше память не растёт. Текст можно править руками (заголовки «### ...» разделов "
              "лучше сохранять). «Очистить» и промпт применятся после «Сохранить».",
        "en": "The character remembers what matters between dialogues (companions only, not the hero). "
              "Off — the memory is not used; Read — it goes into the character's prompt but is not "
              "updated (try a scene without polluting the memory); Update — it is read and updated. "
              "The app updates it during the dialogue, keeping three sections: "
              "relationships, character changes, key events and facts. Relies on the "
              "dialogue memory (Settings “History size” above 0). The size limit (in Settings) — "
              "it never grows beyond. You can edit the text by hand (better keep the “### ...” "
              "section headings). “Clear” and the prompt take effect after “Save”."},
    "dyn_clear": {"ru": "Очистить динамическую память", "en": "Clear dynamic memory"},
    "dyn_prompt_btn": {"ru": "Промпт динамической памяти…", "en": "Dynamic memory prompt…"},
    "dyn_prompt_dlg_title": {"ru": "Промпт динамической памяти персонажа",
                             "en": "Character dynamic memory prompt"},
    "dyn_prompt_dlg_help": {
        "ru": "Правила, по которым модель ведёт динамическую память ЭТОГО персонажа "
              "(какие разделы и что в них записывать, насколько кратко). Формат ответа "
              "(JSON с тремя разделами) добавляется автоматически и здесь не правится. "
              "{limit} подставится предел размера. «Сбросить к стандартному» — вернуть "
              "встроенные правила. Применится после «Сохранить» в форме персонажа.",
        "en": "The rules by which the model keeps THIS character's dynamic memory (which "
              "sections, what to put in them, how brief). The answer format (JSON with "
              "three sections) is added automatically and is not edited here. {limit} is "
              "replaced by the size limit. “Reset to default” brings back the built-in "
              "rules. Applied after “Save” in the character form."},
    "log_dyn_request": {"ru": "ЗАПРОС (динамическая память: {name}) -> {model}",
                        "en": "REQUEST (dynamic memory: {name}) -> {model}"},
    "log_dyn_response": {"ru": "ОТВЕТ (динамическая память: {name}) <- {model}",
                         "en": "REPLY (dynamic memory: {name}) <- {model}"},
    "log_dyn_same": {"ru": "ДИНАМИЧЕСКАЯ ПАМЯТЬ «{name}»: без изменений",
                     "en": "DYNAMIC MEMORY “{name}”: unchanged"},
    "log_dyn_updated": {"ru": "ДИНАМИЧЕСКАЯ ПАМЯТЬ «{name}»: обновлена ({chars} симв.)",
                        "en": "DYNAMIC MEMORY “{name}”: updated ({chars} chars)"},
    "log_dyn_failed": {"ru": "ДИНАМИЧЕСКАЯ ПАМЯТЬ «{name}»: ответа нет — повторим позже",
                       "en": "DYNAMIC MEMORY “{name}”: no reply — will retry later"},
    "st_compress": {"ru": "🗜 сжимаю пример {i}/{n}", "en": "🗜 compressing the example {i}/{n}"},
    "st_compress_out": {"ru": "🗜 пример {i}/{n} · ~{w} слов",
                        "en": "🗜 example {i}/{n} · ~{w} words"},
    "st_compress_think": {"ru": "🗜 пример {i}/{n} · модель думает…",
                          "en": "🗜 example {i}/{n} · model thinking…"},
    "st_retry_dup": {"ru": "🔁 реплика повторилась · перегенерация {i}/{n}",
                     "en": "🔁 the line repeated · regenerating {i}/{n}"},
    "st_retry_loop": {"ru": "🔁 текст зациклился · перегенерация {i}/{n}",
                      "en": "🔁 the text got stuck in a loop · regenerating {i}/{n}"},
    "st_retry_stall": {"ru": "⏱ модель молчит {s} с · повторный запрос {i}/{n}",
                       "en": "⏱ the model went silent for {s}s · resending {i}/{n}"},
    "st_retry_think": {"ru": "🧠 размышления дольше {s} с · повторный запрос {i}/{n}",
                       "en": "🧠 thinking for over {s}s · resending {i}/{n}"},
    "st_retry_think_off": {"ru": "🧠 размышления дольше {s} с · повтор {i}/{n} без размышлений",
                           "en": "🧠 thinking for over {s}s · resend {i}/{n} with thinking off"},
    "mp_think_locked": {"ru": "\nРазмышления у этой модели выключены всегда, при любом Reasoning: "
                              "иначе она пишет длинный английский план перед каждым ответом.",
                        "en": "\nThinking is always off for this model, whatever Reasoning says: "
                              "otherwise it writes a long plan before every reply."},
    "mp_think_off": {"ru": "\nРазмышления у этой модели выключены (при Reasoning «как у модели»): "
                           "иначе она пишет длинный английский план перед каждым ответом.",
                     "en": "\nThinking is off for this model (with Reasoning set to “model default”): "
                           "otherwise it writes a long plan before every reply."},
    "char_model_label": {"ru": "Модель персонажа", "en": "Character's model"},
    "char_model_default": {"ru": "По умолчанию (модель из главного меню)",
                           "en": "Default (model from the main menu)"},
    "char_model_missing": {"ru": "{name} (не установлена)", "en": "{name} (not installed)"},
    "char_model_hint": {
        "ru": "В «Диалоге» и «Группе» этот персонаж отвечает выбранной моделью. Параметры "
              "генерации берутся рекомендованные для этой модели (галочка в Settings), "
              "иначе - из Settings. Не установленная модель не используется - тогда "
              "работает модель из главного меню.",
        "en": "In Dialogue and Group this character replies with the chosen model. Sampling "
              "uses that model's recommended parameters (checkbox in Settings), otherwise "
              "Settings. A model that is not installed is skipped - the main menu model is used."},
    "char_params_label": {"ru": "Свои параметры генерации (необязательно)",
                          "en": "Own sampling parameters (optional)"},
    "char_params_hint": {
        "ru": "Пустое поле - берётся значение модели (рекомендованное, серым в поле) или из "
              "Settings. Заполненное - только для этого персонажа, поверх них. Работает там "
              "же, где модель персонажа, и выключается галочкой «Игнорировать модели "
              "персонажей».",
        "en": "Empty field - the model's (recommended, grey in the field) or Settings value is "
              "used. A filled one applies to this character only, on top of them. Works where "
              "the character's model works; off with “Ignore characters' models”."},
    "char_params_clear": {"ru": "Очистить параметры", "en": "Clear parameters"},
    "char_params_bad": {"ru": "{key}: «{value}» - не число.", "en": "{key}: “{value}” is not a number."},
    "char_model_one": {"ru": "Модель персонажа", "en": "Character's model"},
    "char_model_many": {"ru": "Модели персонажей", "en": "Characters' models"},
    "ignore_char_models": {"ru": "Игнорировать модели персонажей",
                           "en": "Ignore characters' models"},
    "st_retry_empty": {"ru": "🧠 модель только размышляла · повтор {i}/{n} без размышлений",
                       "en": "🧠 the model only thought · resend {i}/{n} with thinking off"},
    "st_story_recap": {"ru": "📖 пересказываю историю кратко… {i}/{n}",
                       "en": "📖 summarizing the story so far… {i}/{n}"},

    # предупреждение о нехватке контекста
    "ctx_warn_title": {"ru": "Не хватает контекста", "en": "Context is too small"},
    "ctx_warn_msg": {
        "ru": "Запрос ≈ {need} токенов, а размер контекста (num_ctx) = {ctx}. "
              "Всё, что не влезло, Ollama отбросит с начала — модель может "
              "потерять пример и упасть с ошибкой чередования ролей.\n\n"
              "Что сделать:",
        "en": "The request is ≈ {need} tokens, but the context size (num_ctx) "
              "= {ctx}. Whatever does not fit is dropped from the start by "
              "Ollama — the model may lose the example and fail with a "
              "role-alternation error.\n\nWhat to do:",
    },
    "ctx_warn_msg_unknown": {
        "ru": "Запрос ≈ {need} токенов. Размер контекста (num_ctx) не задан — "
              "у модели по умолчанию он обычно небольшой (2048–4096), и "
              "запрос может не влезть.\n\nЧто сделать:",
        "en": "The request is ≈ {need} tokens. Context size (num_ctx) is not "
              "set — a model's own default is usually small (2048–4096) and "
              "the request may not fit.\n\nWhat to do:",
    },
    "ctx_btn_increase": {"ru": "Поднять num_ctx до {n}",
                         "en": "Raise num_ctx to {n}"},
    "ctx_btn_compress": {"ru": "Сжать пример",
                         "en": "Compress the example"},
    "ctx_btn_proceed": {"ru": "Продолжить как есть",
                        "en": "Continue as is"},
    "ctx_increase_note": {
        "ru": "num_ctx поднят до {n} (проверь, что модель столько "
              "поддерживает; вырастет расход RAM/VRAM, модель перезагрузится).",
        "en": "num_ctx raised to {n} (check the model supports it; RAM/VRAM "
              "use grows and the model reloads).",
    },
    "compress_start_note": {
        "ru": "\n🗜 Сжимаю пример, чтобы уместить его в контекст. На большой "
              "модели это может занять несколько минут — счётчик и «~слов» "
              "справа сверху показывают, что работа идёт. Кнопка «Стоп» "
              "прерывает и берёт то, что уже сжато.\n",
        "en": "\n🗜 Compressing the example to fit the context. On a large "
              "model this can take a few minutes — the counter and “~words” "
              "at the top right show it is working. The “Stop” button "
              "interrupts and keeps what is already done.\n",
    },
    "compress_stopped_note": {
        "ru": "⏹ Остановлено — беру то, что успело сжаться. Запускаю генерацию…\n",
        "en": "⏹ Stopped — using what got compressed. Starting generation…\n",
    },
    "compress_cancelled_note": {
        "ru": "⏹ Сжатие отменено (ничего не успело сжаться). Пример не изменён.\n",
        "en": "⏹ Compression cancelled (nothing was compressed). The example "
              "is unchanged.\n",
    },
    "compress_ok_note": {
        "ru": "✓ Пример ({msgs} сообщений) сжат в краткое содержание "
              "(оригинал сохранён на эту сессию). Запускаю генерацию…\n",
        "en": "✓ The example ({msgs} messages) is compressed into a summary "
              "(the original is kept for this session). Starting generation…\n",
    },
    "compress_ok_note_box": {
        "ru": "✓ Пример из «Дополнительных деталей» ({chars} симв.) сжат в "
              "краткое содержание прямо в поле (оригинал сохранён на эту "
              "сессию). Запускаю генерацию…\n",
        "en": "✓ The example from “Additional details” ({chars} chars) is "
              "compressed into a summary right in the field (the original is "
              "kept for this session). Starting generation…\n",
    },
    "compress_fail_note": {
        "ru": "✗ Не удалось сжать пример (модель вернула ошибку или пусто). "
              "Подними num_ctx или уменьши текст вручную.\n",
        "en": "✗ Could not compress the example (the model errored or returned "
              "nothing). Raise num_ctx or trim the text by hand.\n",
    },
    "compress_fail_title": {"ru": "Сжатие не удалось", "en": "Compression failed"},

    # «Продолжить историю»: пересказ перед генерацией продолжения
    "story_recap_stopped_note": {
        "ru": "⏹ Остановлено — беру то, что успело пересказаться.\n",
        "en": "⏹ Stopped — using what got summarized so far.\n",
    },
    "story_recap_cancelled_note": {
        "ru": "⏹ Пересказ отменён (ничего не успело пересказаться).\n",
        "en": "⏹ Summarizing cancelled (nothing was summarized yet).\n",
    },
    "story_recap_fail_note": {
        "ru": "✗ Не удалось пересказать историю (модель вернула ошибку). "
              "Нажми «Продолжить историю» ещё раз, чтобы повторить попытку.\n",
        "en": "✗ Could not summarize the story (the model errored). Press "
              "“Continue story” again to retry.\n",
    },
    "story_recap_fail_title": {"ru": "Пересказ не удался", "en": "Summary failed"},
    "compressed_history_intro": {
        "ru": "Краткое содержание того, что было раньше (основа для продолжения):",
        "en": "Summary of what came before (basis for continuing):",
    },

    # диалоги подтверждения / сообщения
    "clear_dlg_title": {"ru": "Очистить диалог", "en": "Clear dialogue"},
    "clear_dlg_msg": {
        "ru": "Сбросить текущий диалог и память? Выбранные пресеты останутся.",
        "en": "Reset the current dialogue and memory? Selected presets stay.",
    },
    "clear_all_title": {"ru": "Очистить всё", "en": "Clear all"},
    "clear_all_msg": {
        "ru": "Сбросить чат, память и лог? Выбранные пресеты и настройки останутся.",
        "en": "Reset the chat, memory and log? Selected presets and settings stay.",
    },
    "export_menu_title": {"ru": "Экспорт", "en": "Export"},
    "export_empty": {"ru": "Пока нечего экспортировать — история пуста.",
                     "en": "Nothing to export yet — the history is empty."},
    "export_dlg_title": {"ru": "Экспорт диалога / истории",
                         "en": "Export dialogue / story"},
    "export_nothing": {"ru": "Пока нечего экспортировать — пусто.",
                       "en": "Nothing to export yet — it is empty."},
    "export_logs_dlg_title": {"ru": "Экспорт лога", "en": "Export the log"},
    "export_memory_dlg_title": {"ru": "Экспорт памяти", "en": "Export the memory"},
    "ft_txt": {"ru": "Текст (.txt)", "en": "Text (.txt)"},

    # вкладки «Фото» в боковых панелях (только диалог)
    "tab_photo": {"ru": "Фото", "en": "Photo"},
    "gallery_del_btn": {"ru": "✕", "en": "✕"},
    "gallery_del_all_btn": {"ru": "✕ все", "en": "✕ all"},
    "gallery_del_title": {"ru": "Галерея", "en": "Gallery"},
    "gallery_del_q": {"ru": "Удалить фото {i} из {n} из галереи?\nФайл будет удалён, вернуть его нельзя.",
                      "en": "Delete photo {i} of {n} from the gallery?\nThe file is deleted and can't be restored."},
    "gallery_del_all_q": {"ru": "Удалить все фото ({n}) из галереи «{name}»?\nФайлы будут удалены, вернуть их нельзя.",
                          "en": "Delete all {n} photos from the gallery of \"{name}\"?\nThe files are deleted and can't be restored."},
    "photo_panel_none": {
        "ru": "Не выбран пресет блока «{title}».",
        "en": "No preset is selected for “{title}”."},
    "photo_panel_empty": {
        "ru": "В галерее «{name}» нет фото.\nДобавьте их: «Настроить» блока «{title}».",
        "en": "The gallery of “{name}” is empty.\nAdd photos via “Manage” of the “{title}” block."},
    "gallery_counter": {"ru": "{i} / {n}", "en": "{i} / {n}"},
    "gallery_prev": {"ru": "Предыдущее фото", "en": "Previous photo"},
    "gallery_next": {"ru": "Следующее фото", "en": "Next photo"},
    # кнопка в верхней панели: режим эмотиконов (все / только собеседник / скрыты)
    # подпись кнопки = ТЕКУЩИЙ режим; клик переключает по кругу
    "emotes_mode_all": {"ru": "Эмотиконы: все", "en": "Emoticons: all"},
    "emotes_mode_companion": {"ru": "Эмотиконы: только собеседник",
                              "en": "Emoticons: companion only"},
    "emotes_mode_hidden": {"ru": "Эмотиконы: скрыты", "en": "Emoticons: hidden"},

    # фото персонажа / героя (форма пресета)
    "photo_label": {"ru": "Аватар — одно фото для чата (необязательно)",
                    "en": "Avatar — one photo for the chat (optional)"},
    "gallery_label": {
        "ru": "Галерея — несколько фото, только вкладка «Фото» (необязательно)",
        "en": "Gallery — several photos, only the “Photo” tab (optional)"},
    "gallery_add": {"ru": "Добавить фото…", "en": "Add photos…"},
    "emotes_label": {
        "ru": "Эмотиконы — PNG-силуэты на ПРОЗРАЧНОМ фоне (необязательно)",
        "en": "Emoticons — PNG silhouettes on a TRANSPARENT background (optional)"},
    "emotes_hint": {
        "ru": "Рисуются поверх интерфейса и меняются на каждый ответ в чате. "
              "Другие файлы (JPG, PNG без прозрачности) не загрузятся.",
        "en": "Drawn over the interface, switching with every reply in the chat. "
              "Other files (JPG, PNG without transparency) will not load."},
    "emotes_tags_hint": {
        "ru": "Под картинкой можно выбрать эмоцию — тогда после реплики персонажа "
              "приложение покажет подходящую (галка «Следить за эмоциями» на "
              "вкладке «Сцена»). «—» — без подписи.",
        "en": "Pick an emotion under a picture — after the character's line the app "
              "will show a matching one (the “Track emotions” box on the "
              "“Scene” tab). “—” means no label."},
    "log_emotion_req": {"ru": "ЭМОЦИЯ реплики - запрос ({name})",
                        "en": "EMOTION of the line - request ({name})"},
    "log_emotion_resp": {"ru": "ЭМОЦИЯ реплики - ответ ({name})",
                         "en": "EMOTION of the line - response ({name})"},
    "emotes_add": {"ru": "Добавить эмотиконы…", "en": "Add emoticons…"},
    "list_empty": {"ru": "пока пусто", "en": "empty so far"},
    "list_remove_tip": {"ru": "Убрать", "en": "Remove"},
    "emote_err_title": {"ru": "Не все эмотиконы добавлены",
                        "en": "Not all emoticons were added"},
    "emote_err_not_png": {
        "ru": "«{name}» — это не PNG. Эмотиконы — только PNG на прозрачном фоне.",
        "en": "“{name}” is not a PNG. Emoticons must be PNG on a transparent background."},
    "emote_err_no_alpha": {
        "ru": "«{name}» — PNG без прозрачности (нет альфа-канала): фон не прозрачный.",
        "en": "“{name}” is a PNG without transparency (no alpha channel): the background is not transparent."},
    "emote_err_not_transparent": {
        "ru": "«{name}» — фон не прозрачный (прозрачных пикселей меньше 5 %).",
        "en": "“{name}” has no transparent background (fewer than 5 % transparent pixels)."},
    "emote_err_other": {
        "ru": "«{name}» — не удалось открыть как картинку: {err}",
        "en": "“{name}” could not be opened as an image: {err}"},
    "emote_err_footer": {
        "ru": "\nОстальные файлы (если были) добавлены.",
        "en": "\nThe other files (if any) were added."},
    "photo_pick": {"ru": "Выбрать фото…", "en": "Choose photo…"},
    "photo_change": {"ru": "Заменить фото…", "en": "Change photo…"},
    "photo_remove": {"ru": "Убрать фото", "en": "Remove photo"},
    "photo_none": {"ru": "нет фото", "en": "no photo"},
    "photo_dlg_title": {"ru": "Выбор фото", "en": "Choose a photo"},
    "ft_images": {"ru": "Изображения", "en": "Images"},
    "photo_err_title": {"ru": "Фото не загружено", "en": "Photo not loaded"},
    "photo_err_msg": {"ru": "Не удалось открыть файл как картинку:\n{err}",
                      "en": "Could not open the file as an image:\n{err}"},
    "photo_need_pillow": {
        "ru": "Для фото нужен пакет Pillow. Установите его командой:\n\n"
              "pip install pillow\n\nи перезапустите приложение.",
        "en": "Photos need the Pillow package. Install it with:\n\n"
              "pip install pillow\n\nand restart the app."},
    "ft_docx": {"ru": "Word (.docx)", "en": "Word (.docx)"},
    "export_docx_err": {
        "ru": "Для .docx нужен пакет python-docx.\nУстанови его "
              "(pip install python-docx) или сохрани как .txt.",
        "en": "The .docx format needs the python-docx package.\nInstall it "
              "(pip install python-docx) or save as .txt.",
    },
    "export_save_err": {"ru": "Не удалось сохранить:\n{err}",
                        "en": "Could not save:\n{err}"},
    "export_saved": {"ru": "Сохранено:\n{path}", "en": "Saved:\n{path}"},
    "pick_model_title": {"ru": "Ollama RP", "en": "Ollama RP"},
    "pick_model_msg": {"ru": "Сначала выбери модель.", "en": "Pick a model first."},
    "memory_title": {"ru": "Память", "en": "Memory"},
    "mem_nothing": {"ru": "Пока нечего сворачивать — история короткая.",
                    "en": "Nothing to fold yet — the history is short."},
    "mem_failed": {
        "ru": "Не удалось собрать память (модель вернула ошибку или пусто). "
              "Старая память оставлена без изменений.",
        "en": "Could not build the memory (the model errored or returned "
              "nothing). The old memory is left unchanged.",
    },

    # экспортируемый текст
    "note_prefix": {"ru": "указание", "en": "direction"},
    "story_gen_marker": {"ru": "--- Генерация истории ---",
                         "en": "--- Story generation ---"},
    "story_cont_marker": {"ru": "--- Продолжение ---", "en": "--- Continuation ---"},
    "you_prefix": {"ru": "Ты", "en": "You"},
    "model_prefix": {"ru": "Модель", "en": "Model"},
    "err_inline": {"ru": "[Ошибка: {err}]", "en": "[Error: {err}]"},
    "stopped_by_user": {"ru": "[Остановлено пользователем]",
                        "en": "[Stopped by the user]"},
    "empty_reply": {"ru": "(пустой ответ)", "en": "(empty reply)"},
    "stopped_suffix": {"ru": " (остановлен)", "en": " (stopped)"},
    "write_story": {"ru": "Напиши историю.", "en": "Write the story."},
    "continue_story": {
        "ru": "Продолжай историю дальше по сюжету. Не пересказывай и не "
              "повторяй уже написанные сцены, реплики и обороты - переходи "
              "к следующему событию, развивай отношения и сюжет вперёд.",
        "en": "Continue the story further along the plot. Do not retell or "
              "repeat scenes, lines or phrasing already written - move on "
              "to the next event, develop the relationship and the plot "
              "forward.",
    },

    # авто-перегенерация при повторе реплики персонажа (structured-режим).
    # НЕ пишется в чат/историю (ломает иммерсивность) - только статус
    # генерации (заметно, но проходяще) и Logs (постоянная запись,
    # заголовок КАПСОМ, чтобы бросался в глаза среди обычных запросов).
    "log_retry_dup_gaveup": {
        "ru": "ПОВТОР РЕПЛИКИ — ЛИМИТ ПЕРЕГЕНЕРАЦИЙ ИСЧЕРПАН, оставлен "
              "последний вариант <- (речь)",
        "en": "DUPLICATE LINE — REGENERATION LIMIT REACHED, keeping the "
              "last attempt <- (speech)"},
    "retry_dup_nudge": {
        "ru": "Твоя прошлая прямая речь получилась почти дословным повтором "
              "уже сказанного ранее. Дай СОВЕРШЕННО другую по формулировке "
              "реплику: другие слова, другой ход мысли, другая интонация. "
              "Смысл сцены сохрани, но фразу построй заново.",
        "en": "Your last spoken line was an almost word-for-word repeat of "
              "something already said earlier. Give a COMPLETELY different "
              "line: different wording, different train of thought, different "
              "tone. Keep the scene's meaning, but build the phrase anew."},
    "log_retry_dup": {"ru": "ПОВТОР РЕПЛИКИ — перегенерация {i}/{n} <- (речь)",
                      "en": "DUPLICATE LINE — regeneration {i}/{n} <- (speech)"},

    # авто-перегенерация при зацикливании текста (длинные истории/диалоги).
    # Тоже не пишется в чат/историю - только статус и Logs (см. коммент
    # выше про повтор реплики - та же логика).
    "log_retry_loop_gaveup": {
        "ru": "ЗАЦИКЛИВАНИЕ ТЕКСТА — ЛИМИТ ПЕРЕГЕНЕРАЦИЙ ИСЧЕРПАН, обрезано "
              "до последнего чистого места <- (оборванный ответ)",
        "en": "TEXT LOOP — REGENERATION LIMIT REACHED, trimmed to the last "
              "clean point <- (aborted reply)"},
    "retry_loop_nudge": {
        "ru": "Продолжи текст СРАЗУ с этого места, без вступлений и повторов "
              "уже написанного. Введи что-то новое: развитие сцены, новую "
              "деталь или реплику — не пересказывай и не перефразируй то, "
              "что уже было.",
        "en": "Continue the text RIGHT from this point, with no preamble and "
              "no repeating what's already written. Introduce something new "
              "- a development, a new detail or line - do not retell or "
              "rephrase what already happened."},
    # зависание модели (тишина дольше таймаута из Settings): статус + Logs;
    # в чат - только если попытки кончились (тогда ответа нет вообще)
    "log_retry_stall": {
        "ru": "ЗАВИСАНИЕ МОДЕЛИ — тишина {s} с, повторный запрос {i}/{n}",
        "en": "MODEL STALLED — silent for {s}s, resending {i}/{n}"},
    "log_retry_think": {
        "ru": "ДОЛГИЕ РАЗМЫШЛЕНИЯ — ответ не начался за {s} с, повторный запрос {i}/{n}",
        "en": "THINKING TOO LONG — no reply started within {s}s, resending {i}/{n}"},
    "log_retry_think_off": {
        "ru": " (размышления отключены для этой и следующих попыток)",
        "en": " (thinking is switched off for this and the following attempts)"},
    "log_retry_empty": {
        "ru": "ПУСТОЙ ОТВЕТ ПОСЛЕ РАЗМЫШЛЕНИЙ — модель закончила ход без ответа, "
              "повторный запрос {i}/{n} без размышлений",
        "en": "EMPTY REPLY AFTER THINKING — the model ended its turn without a reply, "
              "resending {i}/{n} with thinking off"},
    "log_retry_think_gaveup": {
        "ru": "ДОЛГИЕ РАЗМЫШЛЕНИЯ — ЛИМИТ ПОВТОРНЫХ ЗАПРОСОВ ИСЧЕРПАН ({n}), ответ не получен",
        "en": "THINKING TOO LONG — RESEND LIMIT REACHED ({n}), no reply received"},
    "think_gaveup_err": {
        "ru": "модель размышляет слишком долго: {n} повторных запросов подряд без ответа "
              "(лимит {s} с, настраивается в Settings). Попробуйте переформулировать "
              "реплику или выключить «Reasoning» в Settings.",
        "en": "the model thinks for too long: {n} resends in a row with no reply "
              "(limit {s}s, set in Settings). Try rephrasing your line or turning "
              "“Reasoning” off in Settings."},
    "log_retry_stall_gaveup": {
        "ru": "ЗАВИСАНИЕ МОДЕЛИ — ЛИМИТ ПОВТОРНЫХ ЗАПРОСОВ ИСЧЕРПАН ({n}), ответ не получен",
        "en": "MODEL STALLED — RESEND LIMIT REACHED ({n}), no reply received"},
    "stall_gaveup_err": {
        "ru": "модель молчит: {n} повторных запросов подряд без ответа "
              "(таймаут {s} с, настраивается в Settings)",
        "en": "the model keeps going silent: {n} resends in a row with no "
              "reply (timeout {s}s, set in Settings)"},
    "log_retry_loop": {"ru": "ЗАЦИКЛИВАНИЕ ТЕКСТА — перегенерация {i}/{n} <- (оборванный ответ)",
                       "en": "TEXT LOOP — regeneration {i}/{n} <- (aborted reply)"},

    # заголовки блоков лога
    "log_request": {"ru": "ЗАПРОС -> {model}", "en": "REQUEST -> {model}"},
    "log_response": {"ru": "ОТВЕТ <- {model}", "en": "REPLY <- {model}"},
    "log_error": {"ru": "ОШИБКА <- {model}", "en": "ERROR <- {model}"},
    "log_thinking": {"ru": "РАЗМЫШЛЕНИЯ <- {model}", "en": "REASONING <- {model}"},
    "log_mem_request": {"ru": "ЗАПРОС (память) -> {model}",
                        "en": "REQUEST (memory) -> {model}"},
    "log_mem_response": {"ru": "ОТВЕТ (память) <- {model}",
                         "en": "REPLY (memory) <- {model}"},
    "log_mem_error": {"ru": "ПАМЯТЬ: ОШИБКА <- {model}",
                      "en": "MEMORY: ERROR <- {model}"},
    "log_mem": {"ru": "ПАМЯТЬ <- {model}", "en": "MEMORY <- {model}"},
    "log_mem_no_move": {"ru": "(модель вернула пусто - рубеж не сдвигаем)",
                        "en": "(model returned nothing - boundary not advanced)"},
    "log_mem_seg_request": {"ru": "ЗАПРОС (память: ходы {a}–{b}) -> {model}",
                            "en": "REQUEST (memory: turns {a}–{b}) -> {model}"},
    "log_mem_seg_response": {"ru": "ОТВЕТ (память: ходы {a}–{b}) <- {model}",
                             "en": "REPLY (memory: turns {a}–{b}) <- {model}"},
    "log_mem_consolidate_request": {"ru": "ЗАПРОС (память: уплотнение) -> {model}",
                                    "en": "REQUEST (memory: consolidate) -> {model}"},
    "log_mem_consolidate_response": {"ru": "ОТВЕТ (память: уплотнение) <- {model}",
                                     "en": "REPLY (memory: consolidate) <- {model}"},
    "log_compress_request": {"ru": "ЗАПРОС (сжатие примера {i}/{n}) -> {model}",
                             "en": "REQUEST (compress example {i}/{n}) -> {model}"},
    "log_compress_response": {"ru": "ОТВЕТ (сжатие примера {i}/{n}) <- {model}",
                              "en": "REPLY (compress example {i}/{n}) <- {model}"},
    "log_story_recap_request": {"ru": "ЗАПРОС (пересказ истории {i}/{n}) -> {model}",
                                "en": "REQUEST (story recap {i}/{n}) -> {model}"},
    "log_story_recap_response": {"ru": "ОТВЕТ (пересказ истории {i}/{n}) <- {model}",
                                 "en": "REPLY (story recap {i}/{n}) <- {model}"},
    "log_story_recap_consolidate_request": {
        "ru": "ЗАПРОС (пересказ истории: уплотнение) -> {model}",
        "en": "REQUEST (story recap: consolidate) -> {model}"},
    "log_story_recap_consolidate_response": {
        "ru": "ОТВЕТ (пересказ истории: уплотнение) <- {model}",
        "en": "REPLY (story recap: consolidate) <- {model}"},
    "mem_segment_stub": {"ru": "[ходы {a}–{b}: сводку собрать не удалось]",
                         "en": "[turns {a}–{b}: summary unavailable]"},
    "log_empty": {"ru": "(пусто)", "en": "(empty)"},
    "log_field_request": {"ru": "ЗАПРОС (поле «{attr}») -> {model}",
                          "en": "REQUEST (field “{attr}”) -> {model}"},
    "log_field_error": {"ru": "ОШИБКА (поле «{attr}») <- {model}",
                        "en": "ERROR (field “{attr}”) <- {model}"},
    "log_field_response": {"ru": "ОТВЕТ (поле «{attr}») <- {model}",
                           "en": "REPLY (field “{attr}”) <- {model}"},

    # контекстное меню
    "ctx_cut": {"ru": "Вырезать", "en": "Cut"},
    "ctx_copy": {"ru": "Копировать", "en": "Copy"},
    "ctx_paste": {"ru": "Вставить", "en": "Paste"},
    "ctx_select_all": {"ru": "Выделить всё", "en": "Select all"},

    # окно правки промпта памяти
    "mem_prompt_dlg_title": {"ru": "Промпт генерации памяти",
                             "en": "Memory generation prompt"},
    "mem_prompt_dlg_help": {
        "ru": "Этим текстом инструктируется модель при пересборке памяти (роль "
              "system). «Сбросить к стандартному» — вернуть встроенный вариант.",
        "en": "This text instructs the model when rebuilding the memory (the "
              "system role). “Reset to default” brings back the built-in one.",
    },

    # окна пресетов (preset_ui.py)
    "editing": {"ru": "Редактирование", "en": "Editing"},
    "new_preset": {"ru": "Новый пресет", "en": "New preset"},
    "preset_win_title": {"ru": "{verb} — {title}", "en": "{verb} — {title}"},
    "generate": {"ru": "Сгенерировать", "en": "Generate"},
    "save": {"ru": "Сохранить", "en": "Save"},
    "cancel": {"ru": "Отмена", "en": "Cancel"},
    "reset_default": {"ru": "Сбросить к стандартному", "en": "Reset to default"},
    "preset_name_title": {"ru": "Пресет", "en": "Preset"},
    "preset_name_msg": {"ru": "Укажите имя / название пресета.",
                        "en": "Enter a name / title for the preset."},
    "gen_title": {"ru": "Генерация", "en": "Generation"},
    "gen_pick_model": {"ru": "Сначала выбери модель в главном окне.",
                       "en": "Pick a model in the main window first."},
    "gen_field_err": {"ru": "Не удалось сгенерировать поле:\n{err}",
                      "en": "Could not generate the field:\n{err}"},
    "gen_empty": {"ru": "Модель вернула пустой ответ.",
                  "en": "The model returned an empty reply."},
    "presets_win_title": {"ru": "Пресеты — {title}", "en": "Presets — {title}"},
    "dbl_click_edit": {"ru": "Двойной клик — редактировать",
                       "en": "Double-click to edit"},
    "create": {"ru": "Создать", "en": "New"},
    "edit": {"ru": "Редактировать", "en": "Edit"},
    "delete": {"ru": "Удалить", "en": "Delete"},
    "close": {"ru": "Закрыть", "en": "Close"},
    "pick_preset_title": {"ru": "Пресеты", "en": "Presets"},
    "pick_preset_msg": {"ru": "Выберите пресет в списке.",
                        "en": "Select a preset in the list."},
    "delete_preset_title": {"ru": "Удалить пресет", "en": "Delete preset"},
    "delete_preset_msg": {"ru": "Удалить «{name}»?", "en": "Delete “{name}”?"},

    # справочные окна
    "info_close": {"ru": "Закрыть", "en": "Close"},
    "about_title": {"ru": "О приложении — Ollama RP", "en": "About — Ollama RP"},
    "help_title": {"ru": "Помощь — установка и первый запуск",
                   "en": "Help — setup and first launch"},
    "faq_title": {"ru": "FAQ — частые вопросы", "en": "FAQ — common questions"},
}


# --- переводы данных из чистых модулей (только EN; RU = исходный модуль) ----
_BLOCK_TITLE_EN = {
    "protagonist": "Protagonist (You)",
    "character": "Character",
    "character2": "Second character",
    "character3": "Third character (optional)",
    "environment": "Location",
    "scenario": "Scenario",
    "system_config": "Configuration prompt",
}

_FIELD_LABEL_EN = {
    ("protagonist", "name"): "Name",
    ("protagonist", "biography"): "Biography",
    ("protagonist", "appearance"): "Appearance",
    ("protagonist", "personality"): "Personality",
    ("character", "name"): "Name",
    ("character", "biography"): "Biography",
    ("character", "appearance"): "Appearance",
    ("character", "personality"): "Personality",
    ("character", "speech_style"): "Speech style",
    ("character", "typical_phrases"): "Typical phrases (optional, one per line)",
    ("environment", "name"): "Preset name",
    ("environment", "location"): "Location",
    ("environment", "time_of_day"): "Time of day",
    ("environment", "weather"): "Weather",
    ("environment", "atmosphere"): "Atmosphere (optional)",
    ("scenario", "name"): "Preset name",
    ("scenario", "base_scenario"): "Base scenario",
    ("scenario", "additional_params"): "Extra parameters",
    ("system_config", "name"): "Preset name",
    ("system_config", "content"): "General rules for the model",
}

_THINK_LABELS_EN = {None: "as in the model", True: "force on", False: "force off"}


# Раньше было 9 пунктов, часть из них - размытые словесные ("развёрнутая
# история", "объёмная новелла") без конкретной цифры, которым модель
# следовала не особо надёжно. Сократили до 5 - у КАЖДОГО чёткий диапазон
# абзацев (числа модель держит куда лучше слов вроде «объёмная») и явное
# требование дойти до финала. Последний пункт заменил «без ограничений по
# длине» - открытый лимит эмпирически провоцировал зацикливание (у модели
# нет ориентира, когда останавливаться); теперь верхняя граница названа
# прямо, и добавлено явное «не повторяйся» - именно в этом самом длинном
# варианте деградация случалась чаще всего.
_STORY_SIZE_RU = [
    "короткая сцена, 3–5 абзацев",
    "рассказ средней длины, 10–15 абзацев",
    "длинный рассказ, 20–30 абзацев, с чёткой завязкой, развитием и финалом",
    "очень длинный рассказ на несколько сцен, 40–60 абзацев, с чёткой "
    "завязкой, развитием по сценам и финалом",
    "максимально длинно и подробно, ориентировочно 80–120 абзацев; "
    "обязательно доведи историю до логического финала, не повторяй уже "
    "написанные абзацы и реплики",
]

_STORY_SIZE_EN = [
    "short scene, 3–5 paragraphs",
    "medium-length story, 10–15 paragraphs",
    "long story, 20–30 paragraphs, with a clear setup, development and ending",
    "very long multi-scene story, 40–60 paragraphs, with a clear setup, "
    "development across scenes and ending",
    "as long and detailed as possible, roughly 80–120 paragraphs; you MUST "
    "still reach a proper ending, do not repeat paragraphs or lines "
    "already written",
]

_INF_LABEL_EN = {
    "show_avatars": "Avatars: photos next to the lines in the chat",
    "show_gallery": "Gallery: “Photo” tabs in the side panels",
    "show_emotes": "Emoticons over the interface (experimental, Windows)",
    "emote_emotions": "Emoticon by the emotion of the line",
    "structured_dialogue": "Split reply: action + speech (dialogue)",
    "digest_window": "Memory: rebuild every N turns",
    "temperature": "Temperature",
    "top_p": "top_p (nucleus)",
    "top_k": "top_k",
    "min_p": "min_p",
    "repeat_penalty": "Repeat penalty",
    "repeat_last_n": "Repeat-penalty window",
    "presence_penalty": "Penalty for already used words (presence_penalty)",
    "use_model_params": "Recommended parameters for the model",
    "num_predict": "Max tokens in a reply",
    "num_ctx": "Context size (num_ctx)",
    "seed": "Seed",
    "stop": "Stop strings",
    "think": "Reasoning (model's thinking)",
    "keep_alive": "Keep the model in memory",
    "stall_timeout": "“Model is silent” timeout (sec)",
    "think_timeout": "“Thinking” time limit (sec)",
    "dyn_memory_limit": "Character dynamic memory limit (characters)",
}

_INF_HELP_EN = {
    "show_avatars":
        "Dialogue mode only. If the character / protagonist has an AVATAR (one "
        "photo, set in the preset form), a small round avatar is drawn next to "
        "their lines in the chat. Off — the chat looks as before. Applies to "
        "new lines; what is already on screen is not redrawn.",
    "show_gallery":
        "Dialogue mode only. The “Photo” tab on the left (your protagonist) and "
        "on the right (the partner) shows the GALLERY — several photos from the "
        "preset form; flip through them with the arrows. Off — the tabs stay "
        "but are inactive.",
    "show_emotes":
        "Experimental, off by default. EMOTICONS are PNG silhouettes on a "
        "transparent background with different poses/emotions (set in the "
        "preset form). They are drawn in a separate transparent window OVER the "
        "interface: all share one bottom line at the bottom of the screen and "
        "may extend past the app; the protagonist's on the left, the partner's "
        "on the right. With each new reply in the chat (yours — the "
        "protagonist's, the model's — the partner's) the picture switches to "
        "the next one; a single emoticon never changes. They cannot be switched "
        "by hand. The “Emoticons” button at the top right temporarily collapses "
        "them so you can reach the left and right menus. Clicks pass through "
        "the pictures. Windows only.",
    "emote_emotions":
        "Works together with “Emoticons”, for characters only. Label the pictures "
        "with emotions in the character's form — after each of their lines the app "
        "asks the same model, in a separate short hidden request, which emotion "
        "the line shows, and displays a matching picture. The lines themselves are "
        "not affected. Costs about a second of GPU work per line; with no labelled "
        "pictures or with emoticons hidden no requests are sent. If there is no "
        "matching picture, the next unlabelled one is shown. Off — the pictures "
        "simply take turns.",
    "structured_dialogue":
        "Dialogue mode only. The model answers in exactly two parts: "
        "action/feelings (italic in the chat) and, separately, the spoken "
        "line. Works through Ollama's JSON format — reliable, but the reply "
        "appears all at once after generation, with no token streaming. "
        "While it is on, the <think> nudge for models without official "
        "reasoning is disabled (incompatible with JSON). Ignored in Story mode.",
    "digest_window":
        "Every N turns of the dialogue/story a separate hidden request (same "
        "model) builds a short “memory” of everything before that boundary and "
        "prepends it to the prompt. Between boundaries the memory is left "
        "alone — only the turns collected since the last boundary are sent "
        "verbatim. This keeps the context from growing without bound. The "
        "memory can be viewed and edited on the “Memory” tab on the right "
        "(where the “Memory prompt” button sets its own generation prompt). "
        "0/empty — off (send the whole history).",
    "temperature":
        "How random the next-word choice is. Lower (0.2–0.5) — predictable and "
        "dry, close to the most likely continuation. Higher (0.9–1.3) — more "
        "varied and lively, but the risk of incoherence grows. For roleplay "
        "usually 0.7–1.0.",
    "top_p":
        "Keep only the most likely words until their probabilities add up to "
        "p, drop the rest of the tail. 0.9 is a soft cut. Lower — stricter and "
        "safer; closer to 1.0 — allow more unexpected moves.",
    "top_k":
        "Consider only the K most likely words at each step. 20–40 is typical. "
        "0 — no count limit (only temperature / top_p / min_p apply).",
    "min_p":
        "Drop words whose probability is below min_p of the top word's "
        "probability. A modern alternative to top_p: 0.05–0.1 keeps coherence "
        "well at high temperature. 0 — off.",
    "repeat_penalty":
        "How much to lower the probability of words seen recently. 1.0 — no "
        "penalty. 1.03–1.08 — slightly fewer loops. Above 1.1 it often works "
        "against you: it also suppresses common function words and can push "
        "the model toward broken phrasing or another language. If you see "
        "mixed languages, drop it to 1.03–1.05 and narrow the window below.",
    "repeat_last_n":
        "How many recent tokens the repeat penalty looks at. 32–64 is safe. A "
        "wide window (256+) provokes language mixing more strongly. 0 — off, "
        "-1 — the whole context.",
    "presence_penalty":
        "Gently lowers the probability of ANY word that has already appeared, "
        "however many times — the model prefers new words and loops less. 0 or "
        "empty — off. 0.2–0.4 — gentle. Above 0.6 may break the language.",
    "use_model_params":
        "For models checked by the test bench (or with advice from the model "
        "card) the app uses values tuned for THAT model: temperature, top_p, "
        "top_k, min_p, repeat penalty and its window, presence_penalty — the "
        "fields below do not apply to such a model. Other models use the "
        "fields below. The line under the checkbox shows what applies to the "
        "selected model now. Your values are kept: untick it and they work "
        "again. Context size, reply length, stop strings, reasoning and memory "
        "always come from here.",
    "num_predict":
        "Upper limit on the length of a single reply. -1 — no limit (until the "
        "thought ends or a stop string). Set e.g. 300–600 to cut off walls of "
        "text. ~1 token ≈ 0.75 of a word.",
    "num_ctx":
        "How many tokens the model sees at all: the system prompt plus the "
        "whole dialogue. Anything that does not fit is silently dropped from "
        "the start by Ollama. Larger (8192, 16384) — remembers longer, but "
        "noticeably more RAM/VRAM and a model reload when the value changes. "
        "Do not set it above what the model itself supports.",
    "seed":
        "Random generator seed. Empty — every reply is different. A fixed "
        "number — with the same input the reply reproduces exactly (handy for "
        "comparing settings).",
    "stop":
        "If any of these strings appears in the reply, generation stops right "
        "there. One string per line. Example: “You:” so the model does not "
        "continue the dialogue for you. Empty — not used.",
    "think":
        "“as in the model” — auto: a model with official reasoning support "
        "(the “Reasoning: enabled” badge by the model list) thinks; the rest "
        "are left alone. “force on” — make it think: a supported model gets "
        "the think parameter, a model WITHOUT support gets a prompt "
        "instruction to reason in <think>…</think> (as e.g. Ministral-Reasoning "
        "from HuggingFace does). “force off” — forbid it (for supported "
        "models; e.g. qwen3 thinks by default). The reasoning always goes to "
        "the Logs panel, never to the chat.",
    "keep_alive":
        "How long the model stays loaded after a reply. “5m” — default, "
        "“30m”, “-1” — keep loaded permanently (faster next replies, memory "
        "stays used), “0” — unload immediately.",
    "stall_timeout":
        "If a reply that has already started (including the “thinking” stage) "
        "goes silent — the model sends no token for longer than this many "
        "seconds — it is considered hung: the request is aborted and sent "
        "again (up to 3 times, then an error). While the model keeps sending "
        "tokens (thinking or writing) the timer does not fire; the time before "
        "the very first token (model loading, long-prompt processing) does not "
        "count. Empty — 30 s, 0 — off. Every resend is visible in the "
        "generation status and in Logs (an upper-case heading).",
    "think_timeout":
        "If the model thinks for longer than this many seconds and still does not "
        "start to answer (endless thinking, especially at the start of a new "
        "dialogue), the request is aborted and sent again (up to 3 times, then an "
        "error). From the second attempt, if the model supports it, thinking is "
        "switched off entirely so that an answer is sure to come. It differs from "
        "the “model is silent” timeout: this one counts the time while thinking "
        "tokens ARE flowing but there is no answer yet. Empty — 60 s, 0 — off. "
        "Every resend is visible in the generation status and in Logs.",
    "dyn_memory_limit":
        "Maximum size of a character's dynamic memory (the checkbox in the "
        "character's “Manage” form). The memory never grows beyond it: the model "
        "is told to fit in, and the app cuts any excess itself (the oldest "
        "items of the largest section). A larger limit — the character remembers more, but the memory "
        "takes more context on every reply. Empty — 8000, allowed 500 to 30000.",
}


def block_title(block: str) -> str:
    from blocks import BLOCK_SPECS
    if _lang == "en":
        return _BLOCK_TITLE_EN.get(block, BLOCK_SPECS[block]["title"])
    return BLOCK_SPECS[block]["title"]


def field_label(block: str, attr: str) -> str:
    from blocks import BLOCK_SPECS
    if _lang == "en":
        # второй и третий персонажи - те же поля и подписи, что у «персонажа»
        key = ("character" if block in ("character2", "character3") else block, attr)
        if key in _FIELD_LABEL_EN:
            return _FIELD_LABEL_EN[key]
    for a, label, _w in BLOCK_SPECS[block]["fields"]:
        if a == attr:
            return label
    return attr


def field_labels(block: str) -> dict:
    from blocks import BLOCK_SPECS
    return {a: field_label(block, a) for a, _l, _w in BLOCK_SPECS[block]["fields"]}


def think_labels() -> dict:
    from inference_spec import THINK_LABELS
    return dict(_THINK_LABELS_EN) if _lang == "en" else dict(THINK_LABELS)


def think_from_label() -> dict:
    return {label: value for value, label in think_labels().items()}


def story_size_choices(none_choice: str) -> list:
    body = _STORY_SIZE_EN if _lang == "en" else _STORY_SIZE_RU
    return [none_choice] + list(body)


def inf_label(attr: str, ru_default: str) -> str:
    if _lang == "en":
        return _INF_LABEL_EN.get(attr, ru_default)
    return ru_default


def inf_help(attr: str, ru_default: str) -> str:
    if _lang == "en":
        return _INF_HELP_EN.get(attr, ru_default)
    return ru_default
