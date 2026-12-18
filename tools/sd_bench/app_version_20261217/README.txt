Вкладка SD для OllamaRP (версия после рефакторинга, 17.12.2026) - снята из
приложения, сохранена здесь на будущее (например, для генерации фонов).

sd_rules.py   - проверки и фильтры
sd_scene.py   - настройки, клиент AUTOMATIC1111, снимок, анкета, сборка промпта
sd_ui.py      - вкладка SD (mixin к gui.App)
app_hooks.diff - правки gui.py, storage.py, models.py, preset_ui.py, i18n.py,
                 test_logic.py поверх коммита 9bc9b5d (git apply app_hooks.diff,
                 затем скопировать три .py в корень приложения)
