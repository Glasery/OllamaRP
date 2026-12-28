"""
Тесты логики, которую можно проверить без GUI и без сети: модели данных,
JSON-хранилище, описание блоков, сборка system-промпта, разбор строк
потокового ответа Ollama и прерывание генерации.

Запуск:  python test_logic.py   (или двойной клик по run_tests.bat)

У каждого теста в docstring — человекочитаемое описание: первая строка
показывается в консоли рядом с номером теста, остальное поясняет, что
именно и зачем проверяется. При падении печатается тип ошибки, её текст
и точная строка файла, где сработал assert, а остальные тесты всё равно
доигрываются до конца. Код возврата 1, если хоть один тест упал —
чтобы это было видно в скриптах и .bat.
"""
import json
import re
import shutil
import sys
import tempfile
import threading
import traceback
from dataclasses import fields as dataclass_fields
from pathlib import Path
from unittest import mock

from models import (Character, Protagonist, Environment, Scenario, SystemConfig,
                    InferenceConfig, OPTIMAL_INFERENCE)
from storage import PresetStore
from prompt_builder import (build_system_prompt, build_digest_messages,
                            digest_boundary, role_guard, DIGEST_SYSTEM,
                            build_field_generation_messages,
                            build_segment_summary_messages,
                            build_consolidation_messages, build_compress_messages,
                            SEGMENT_SUMMARY_SYSTEM, CONSOLIDATE_SYSTEM,
                            estimate_tokens, next_num_ctx,
                            is_duplicate_speech, speech_of, norm_line,
                            find_repeat_loop)
from ollama_client import (parse_stream_line, parse_stream_thinking,
                           parse_structured_reply, normalize_messages, chat_stream,
                           model_capabilities, OllamaError, OllamaStallError)
from blocks import BLOCK_SPECS, BLOCK_ORDER
from inference_spec import INFERENCE_FIELDS


# ======================================================================
#  МОДЕЛИ ДАННЫХ  (models.py)
# ======================================================================

def test_character_roundtrip():
    """Персонаж: to_dict -> from_dict возвращает те же данные, включая id.

    Пишем персонажа в словарь (так он уходит в characters.json) и читаем
    обратно. Проверяем, что текстовые поля не потерялись и что id
    сохранился и восстановился — на id завязан upsert (обновление
    пресета на месте вместо создания дубля), поэтому его стабильность
    критична.
    """
    c = Character(name="Ксана", appearance="брюнетка", personality="стервозный",
                  biography="выросла в порту")
    c2 = Character.from_dict(c.to_dict())
    assert c2.name == "Ксана", c2.name
    assert c2.appearance == "брюнетка", c2.appearance
    assert c2.biography == "выросла в порту", c2.biography
    assert c2.id == c.id, "id не сохранился при round-trip"


def test_character_biography_defaults_and_backcompat():
    """Персонаж: поле biography по умолчанию "" и не ломает старые записи.

    biography добавлено позже appearance/personality. Старый
    characters.json без этого ключа должен грузиться: from_dict
    подставит "". Новый пустой Character тоже отдаёт biography == "".
    """
    assert Character().biography == ""
    old = Character.from_dict({"id": "x1", "name": "Марк", "appearance": "лысый"})
    assert old.biography == "" and old.name == "Марк", vars(old)


def test_character_typical_phrases_roundtrip_and_backcompat():
    """typical_phrases: round-trip нового поля + миграция со старого
    неиспользовавшегося first_message (по факту всегда было пустым, но
    на всякий случай подхватываем, если кто-то его всё же заполнил)."""
    c = Character(name="Ксана", typical_phrases="Опять ты.\nНе учи меня жить.")
    c2 = Character.from_dict(c.to_dict())
    assert c2.typical_phrases == "Опять ты.\nНе учи меня жить."
    assert Character().typical_phrases == ""
    # старая запись с first_message, без typical_phrases -> значение переехало
    old = Character.from_dict({"id": "x1", "name": "Марк", "first_message": "Ну?"})
    assert old.typical_phrases == "Ну?", vars(old)
    # обе записи разом -> новое поле в приоритете
    both = Character.from_dict({"typical_phrases": "новое", "first_message": "старое"})
    assert both.typical_phrases == "новое"


def test_protagonist_roundtrip():
    """Главный герой (Вы): round-trip нового dataclass Protagonist.

    Protagonist - отдельный блок «кем играет пользователь». Три поля +
    id должны переживать to_dict/from_dict, id - стабилен (нужен upsert).
    """
    p = Protagonist(name="Алекс", biography="журналист-расследователь",
                    appearance="сутулый, в мятом плаще",
                    personality="дотошный, недоверчивый")
    p2 = Protagonist.from_dict(p.to_dict())
    assert (p2.name, p2.biography, p2.appearance, p2.personality) == (
        "Алекс", "журналист-расследователь", "сутулый, в мятом плаще",
        "дотошный, недоверчивый"), vars(p2)
    assert p2.id == p.id, "id не сохранился при round-trip"
    # backcompat: старая запись без appearance грузится, поле -> ""
    assert Protagonist.from_dict({"id": "z", "name": "Б"}).appearance == ""


def test_environment_roundtrip():
    """Локация: round-trip, в т.ч. добавленное позже поле name.

    Environment раньше не имел имени; теперь имеет. Тест проверяет, что
    новое поле name и остальные (location/atmosphere/id) переживают
    сохранение и загрузку без потерь.
    """
    e = Environment(name="ресторан", location="старинный ресторан",
                    time_of_day="вечер", weather="дождливо", atmosphere="уютно")
    e2 = Environment.from_dict(e.to_dict())
    assert e2.name == "ресторан", e2.name
    assert e2.location == "старинный ресторан", e2.location
    assert e2.atmosphere == "уютно", e2.atmosphere
    assert e2.id == e.id, "id не сохранился при round-trip"


def test_scenario_roundtrip():
    """Сценарий: round-trip, в т.ч. добавленное позже поле name.

    То же самое, что для локации, но для Scenario: имя пресета и тексты
    сценария не должны теряться при записи в scenarios.json и чтении.
    """
    s = Scenario(name="свидание", base_scenario="свидание в ресторане",
                 additional_params="успешный финал")
    s2 = Scenario.from_dict(s.to_dict())
    assert s2.name == "свидание", s2.name
    assert s2.base_scenario == "свидание в ресторане", s2.base_scenario
    assert s2.id == s.id, "id не сохранился при round-trip"


def test_old_records_without_name_still_load():
    """Обратная совместимость: старые записи без ключа "name" грузятся.

    У пользователя на диске уже могут лежать environments.json /
    scenarios.json, сделанные до появления поля name. from_dict должен
    молча подставить name="" и не падать с KeyError. Тест эмулирует
    такие «старые» словари.
    """
    env = Environment.from_dict({"id": "abc123", "location": "лес"})
    scn = Scenario.from_dict({"id": "def456", "base_scenario": "погоня"})
    assert env.name == "" and env.location == "лес", vars(env)
    assert scn.name == "" and scn.base_scenario == "погоня", vars(scn)


def test_system_config_roundtrip():
    """Конфиг-промпт: round-trip нового dataclass SystemConfig.

    SystemConfig — четвёртый блок конструктора (общие правила поведения
    модели). Проверяем, что name/content/id корректно уходят в
    system_configs.json и читаются обратно.
    """
    sc = SystemConfig(name="базовые правила",
                      content="Всегда отвечай по-русски. Не более 3 абзацев.")
    sc2 = SystemConfig.from_dict(sc.to_dict())
    assert sc2.name == "базовые правила", sc2.name
    assert sc2.content == "Всегда отвечай по-русски. Не более 3 абзацев.", sc2.content
    assert sc2.id == sc.id, "id не сохранился при round-trip"


# ======================================================================
#  ХРАНИЛИЩЕ  (storage.py — PresetStore)
# ======================================================================

def test_preset_store_roundtrip():
    """Хранилище: список персонажей пишется на диск и читается как валидный JSON.

    Сохраняем двух персонажей во временную папку, читаем через
    load_characters() и дополнительно проверяем, что на диске лежит
    именно JSON-массив из 2 элементов (а не, скажем, пустой файл).
    """
    tmp = Path(tempfile.mkdtemp())
    try:
        store = PresetStore(data_dir=tmp)
        store.save_characters([Character(name="Ксана"), Character(name="Марк")])

        loaded = store.load_characters()
        assert len(loaded) == 2, len(loaded)
        assert {c.name for c in loaded} == {"Ксана", "Марк"}, [c.name for c in loaded]

        raw = json.loads(store.characters_file.read_text(encoding="utf-8"))
        assert len(raw) == 2, raw
    finally:
        shutil.rmtree(tmp)


def test_system_configs_store_roundtrip():
    """Хранилище: отдельный файл system_configs.json save/load.

    Убеждаемся, что для четвёртого блока заведён свой файл и пара
    методов save_system_configs()/load_system_configs() работает так же,
    как для трёх остальных типов.
    """
    tmp = Path(tempfile.mkdtemp())
    try:
        store = PresetStore(data_dir=tmp)
        store.save_system_configs([
            SystemConfig(name="рус", content="по-русски"),
            SystemConfig(name="кратко", content="кратко"),
        ])

        loaded = store.load_system_configs()
        assert len(loaded) == 2, len(loaded)
        assert {c.name for c in loaded} == {"рус", "кратко"}, [c.name for c in loaded]

        raw = json.loads(store.system_configs_file.read_text(encoding="utf-8"))
        assert len(raw) == 2, raw
    finally:
        shutil.rmtree(tmp)


def test_protagonists_store_roundtrip_and_delete():
    """Хранилище: protagonists.json — save/load, upsert без дублей, delete.

    Пятый тип пресетов («Главный герой (Вы)») лежит в своём файле.
    Проверяем полный набор операций PresetStore для него разом.
    """
    tmp = Path(tempfile.mkdtemp())
    try:
        store = PresetStore(data_dir=tmp)
        a, b = Protagonist(name="A"), Protagonist(name="B")
        store.upsert_protagonist(a)
        store.upsert_protagonist(b)
        store.upsert_protagonist(a)                     # тот же id -> без дубля
        assert {p.name for p in store.load_protagonists()} == {"A", "B"}

        store.delete_protagonist(a.id)
        assert [p.name for p in store.load_protagonists()] == ["B"]

        raw = json.loads(store.protagonists_file.read_text(encoding="utf-8"))
        assert len(raw) == 1, raw
    finally:
        shutil.rmtree(tmp)


def test_upsert_overwrites_instead_of_duplicating():
    """Хранилище: upsert обновляет запись на месте, не плодит дубли.

    Сценарий из реальной жизни: пользователь несколько раз жмёт
    «Сохранить» для одного и того же пресета, потом правит его, потом
    переименовывает. Проверяем по шагам:
      1) повторный upsert того же объекта -> в файле по-прежнему 1 запись;
      2) правка поля при том же id -> запись обновилась, дубля нет;
      3) смена name при том же id -> тоже обновление на месте (matching
         идёт по id, поэтому переименование не создаёт вторую запись);
      4) совсем другой объект с новым именем -> добавляется (теперь 2).
    Если этот тест падает — список пресетов в JSON будет бесконечно
    расти дублями.
    """
    tmp = Path(tempfile.mkdtemp())
    try:
        store = PresetStore(data_dir=tmp)

        c = Character(name="Ксана", appearance="брюнетка")
        store.upsert_character(c)
        store.upsert_character(c)
        assert len(store.load_characters()) == 1, "повторный upsert создал дубль"

        c.appearance = "рыжая"
        store.upsert_character(c)
        chars = store.load_characters()
        assert len(chars) == 1, "правка создала дубль"
        assert chars[0].appearance == "рыжая", chars[0].appearance

        c.name = "Марк"
        store.upsert_character(c)
        chars = store.load_characters()
        assert len(chars) == 1, "переименование создало дубль"
        assert chars[0].name == "Марк", chars[0].name

        store.upsert_character(Character(name="Аня"))
        assert len(store.load_characters()) == 2, "новый объект не добавился"
    finally:
        shutil.rmtree(tmp)


def test_delete_removes_only_target():
    """Хранилище: delete_* убирает ровно один пресет по id.

    Кладём три сценария, удаляем средний по id — остаются первый и
    третий в исходном порядке. Затем вызываем delete с несуществующим
    id и проверяем, что это безопасный no-op (ничего не удалилось, не
    упало). Эта же логика используется кнопкой «Удалить» в менеджере
    пресетов.
    """
    tmp = Path(tempfile.mkdtemp())
    try:
        store = PresetStore(data_dir=tmp)
        a, b, c = Scenario(name="a"), Scenario(name="b"), Scenario(name="c")
        store.save_scenarios([a, b, c])

        store.delete_scenario(b.id)
        left = [s.name for s in store.load_scenarios()]
        assert left == ["a", "c"], left

        store.delete_scenario("no-such-id")
        assert len(store.load_scenarios()) == 2, "no-op delete что-то удалил"
    finally:
        shutil.rmtree(tmp)


# ======================================================================
#  ОПИСАНИЕ БЛОКОВ  (blocks.py — BLOCK_SPECS)
# ======================================================================

def test_block_specs_consistent_with_models():
    """blocks.py: поля формы совпадают с полями dataclass, seed корректен.

    BLOCK_SPECS — единственный источник правды о 4 блоках (какие поля
    показывать в форме редактирования, какой у блока dataclass, какой
    пример создавать при первом запуске). Тест ловит опечатки в этом
    словаре ДО запуска GUI:
      - каждый attr поля реально существует в соответствующем dataclass
        (иначе форма упадёт при сохранении на Model(**values));
      - у каждого блока есть поле "name" (без имени пресет не выбрать);
      - тип виджета только "entry" или "textbox";
      - seed() возвращает объект нужного класса с непустым именем.
    """
    for block in BLOCK_ORDER:
        spec = BLOCK_SPECS[block]
        model_attrs = {f.name for f in dataclass_fields(spec["model"])}
        field_attrs = [attr for attr, _, _ in spec["fields"]]

        assert "name" in field_attrs, f"{block}: в форме нет поля name"
        for attr in field_attrs:
            assert attr in model_attrs, \
                f"{block}: поле '{attr}' отсутствует в {spec['model'].__name__}"
        for _, _, wtype in spec["fields"]:
            assert wtype in ("entry", "textbox"), f"{block}: неизвестный виджет {wtype!r}"

        if "seed" not in spec:                 # "character2": общий список с "character", примеров нет
            assert block in ("character2", "character3"), f"{block}: нет seed"
            continue
        seeded = spec["seed"]()
        assert isinstance(seeded, spec["model"]), f"{block}: seed() вернул не тот тип"
        assert seeded.name, f"{block}: seed() без имени"


def test_block_specs_store_methods_exist():
    """blocks.py: имена методов load/upsert/delete реально есть в PresetStore.

    В BLOCK_SPECS методы хранилища заданы строками ("load_characters" и
    т.п.), а GUI дёргает их через getattr(store, name). Тест проверяет,
    что все три имени для каждого блока указывают на существующий
    вызываемый метод — иначе «Настроить» упадёт только в рантайме.
    """
    store = PresetStore(data_dir=Path(tempfile.mkdtemp()))
    for block in BLOCK_ORDER:
        spec = BLOCK_SPECS[block]
        for key in ("load", "upsert", "delete"):
            assert callable(getattr(store, spec[key], None)), \
                f"{block}: PresetStore.{spec[key]} не найден"


# ======================================================================
#  СБОРКА ПРОМПТА  (prompt_builder.py — build_system_prompt)
# ======================================================================

def test_prompt_contains_all_blocks():
    """Промпт: в текст попадают все заполненные поля персонажа/локации/сценария.

    Собираем промпт из полностью заполненных блоков в режиме dialogue и
    проверяем, что каждое значение (имя, внешность, характер, локация,
    время, погода, сценарий, доп. условия) присутствует в итоговой
    строке, плюс что подставилась инструкция режима диалога
    («не выходи из роли»).
    """
    char = Character(name="Ксана", appearance="высокая тёмноглазая брюнетка",
                     personality="стервозный, любит грубить")
    env = Environment(location="старинный ресторан", time_of_day="вечер",
                      weather="дождливо")
    scn = Scenario(base_scenario="свидание в ресторане",
                   additional_params="должно закончиться успешно")

    prompt = build_system_prompt(char, env, scn, mode="dialogue")

    for expected in ["Ксана", "высокая тёмноглазая брюнетка", "стервозный",
                     "старинный ресторан", "вечер", "дождливо",
                     "свидание в ресторане", "должно закончиться успешно"]:
        assert expected in prompt, f"'{expected}' не найдено в промпте"
    assert "не выходи из роли" in prompt, "нет инструкции режима dialogue"


def test_prompt_character_field_order():
    """Промпт: в блоке персонажа поля идут Биография → Внешность → Характер.

    Порядок задаётся в _character_block и должен совпадать с порядком
    полей в форме редактирования (blocks.py). Проверяем по позициям
    характерных подстрок.
    """
    c = Character(name="Ксана", biography="выросла в порту",
                  appearance="высокая брюнетка", personality="колючая")
    prompt = build_system_prompt(character=c, environment=Environment(),
                                 scenario=Scenario(), mode="dialogue")
    i_bio = prompt.index("выросла в порту")
    i_app = prompt.index("высокая брюнетка")
    i_per = prompt.index("колючая")
    assert i_bio < i_app < i_per, (i_bio, i_app, i_per)


def test_prompt_character_typical_phrases():
    """Промпт: «Типичные фразы» персонажа попадают в блок персонажа как
    ориентир по голосу/стилю, с явным «не повторяй дословно» (иначе модель
    просто заучивает и повторяет готовую фразу - ровно та проблема, для
    которой сделан анти-повтор в GUI). Пустое поле - блока нет вообще;
    пустые строки внутри поля отфильтрованы.
    """
    c = Character(name="Ксана",
                 typical_phrases="Опять ты.\n\nНе учи меня жить.\n   \n")
    prompt = build_system_prompt(character=c, environment=Environment(),
                                 scenario=Scenario(), mode="dialogue")
    assert '"Опять ты."' in prompt and '"Не учи меня жить."' in prompt
    assert "не повторяй" in prompt.lower() and "дословно" in prompt.lower()

    empty = build_system_prompt(character=Character(name="Ксана"),
                                environment=Environment(), scenario=Scenario(),
                                mode="dialogue")
    assert "Типичные фразы" not in empty

    en = build_system_prompt(character=Character(name="Kai",
                             typical_phrases="Fine.\nWhatever."),
                             environment=Environment(), scenario=Scenario(),
                             mode="dialogue", lang="en")
    assert '"Fine."' in en and '"Whatever."' in en
    assert "verbatim" in en.lower()


def test_prompt_mode_switches_instructions():
    """Промпт: режимы dialogue и story дают разные инструкции.

    В режиме dialogue должна быть ролевая инструкция («не выходи из
    роли»), в режиме story — инструкция писать рассказ, и ролевой
    инструкции там быть не должно. Проверяем, что переключатель режима
    действительно меняет наполнение промпта.
    """
    char, env, scn = Character(name="Ксана"), Environment(), Scenario()
    dialogue = build_system_prompt(char, env, scn, mode="dialogue")
    story = build_system_prompt(char, env, scn, mode="story")
    assert "не выходи из роли" in dialogue, "в dialogue нет ролевой инструкции"
    assert "не выходи из роли" not in story, "ролевая инструкция протекла в story"
    assert "рассказ" in story, "в story нет инструкции про рассказ"


def test_prompt_without_system_config_unchanged():
    """Промпт: без конфиг-промпта (значение по умолчанию) поведение не изменилось.

    Гарантия обратной совместимости: вызов build_system_prompt без
    аргумента system_config и с system_config=None должны давать
    БАЙТ-в-байт одинаковый результат. Если этот тест падает — значит
    новый необязательный блок влияет на промпт даже когда он не задан.
    """
    char, env, scn = Character(name="Ксана"), Environment(), Scenario()
    assert (build_system_prompt(char, env, scn, mode="dialogue")
            == build_system_prompt(char, env, scn, mode="dialogue",
                                   system_config=None)), \
        "None-конфиг изменил промпт"


def test_prompt_with_system_config_goes_first():
    """Промпт: заданный конфиг-промпт идёт ПЕРЕД инструкциями режима и данными.

    Порядок важен: общие правила должны стоять выше специфичных
    инструкций режима, а те — выше данных персонажа. Проверяем и
    наличие текста правил в промпте, и порядок через сравнение
    позиций подстрок (index): правила < инструкция режима < блок
    «Персонаж».
    """
    char = Character(name="Ксана")
    sc = SystemConfig(name="правила", content="ВСЕГДА отвечай по-русски.")
    prompt = build_system_prompt(char, Environment(), Scenario(),
                                 mode="dialogue", system_config=sc)

    assert "ВСЕГДА отвечай по-русски." in prompt, "текст правил не попал в промпт"
    assert prompt.index("ВСЕГДА отвечай по-русски.") < prompt.index("не выходи из роли"), \
        "правила оказались ниже инструкции режима"
    assert prompt.index("не выходи из роли") < prompt.index("Персонаж"), \
        "инструкция режима оказалась ниже данных персонажа"


def test_prompt_empty_system_config_is_ignored():
    """Промпт: конфиг-промпт из одних пробелов игнорируется.

    Если пользователь создал блок конфига, но поле content пустое (или
    только пробелы/переводы строк) — он не должен добавлять в промпт
    пустой блок. Результат обязан совпасть с промптом вообще без
    конфига.
    """
    char, env, scn = Character(name="Ксана"), Environment(), Scenario()
    base = build_system_prompt(char, env, scn, mode="dialogue")
    with_empty = build_system_prompt(char, env, scn, mode="dialogue",
                                     system_config=SystemConfig(content="   "))
    assert base == with_empty, "пустой конфиг всё же изменил промпт"


def test_prompt_protagonist_between_instructions_and_characters():
    """Промпт: блок «Главный герой (Вы)» идёт после инструкций, перед персонажами.

    Главный герой — это тот, кем играет пользователь; модель его не
    отыгрывает, но должна знать, с кем имеет дело. В промпте его блок
    должен стоять после инструкции режима и ДО блока «Персонаж».
    """
    p = Protagonist(name="Алекс", biography="журналист", appearance="в мятом плаще",
                    personality="дерзкий")
    c = Character(name="Ксана")
    prompt = build_system_prompt(character=c, environment=Environment(),
                                 scenario=Scenario(), mode="dialogue", protagonist=p)
    assert "Алекс" in prompt and "дерзкий" in prompt, "данные героя не попали в промпт"
    assert "в мятом плаще" in prompt, "внешность героя не попала в промпт"
    # порядок полей в блоке героя: Биография -> Внешность -> Характер
    assert prompt.index("журналист") < prompt.index("в мятом плаще") < prompt.index("дерзкий"), \
        "поля героя идут не в порядке Биография/Внешность/Характер"
    assert prompt.index("не выходи из роли") < prompt.index("Алекс"), \
        "герой выше инструкции режима"
    assert prompt.index("Алекс") < prompt.index("Персонаж: Ксана"), \
        "герой ниже персонажа"


def test_prompt_no_protagonist_unchanged():
    """Промпт: без главного героя (None или пустой) результат прежний.

    Обратная совместимость: protagonist=None и protagonist=Protagonist()
    (все поля пустые) не должны ничего добавлять в промпт.
    """
    c, e, s = Character(name="Ксана"), Environment(), Scenario()
    base = build_system_prompt(c, e, s, mode="dialogue")
    assert base == build_system_prompt(c, e, s, mode="dialogue", protagonist=None)
    assert base == build_system_prompt(c, e, s, mode="dialogue",
                                       protagonist=Protagonist()), \
        "пустой Protagonist всё же изменил промпт"


def test_role_guard():
    """role_guard: явно называет, за кого писать и за кого НИКОГДА (главный герой).

    Помогает против «модель отвечает за ГГ». Без имён - пустая строка.
    """
    g = role_guard([Character(name="Ксана"), Character(name="Марк")],
                   Protagonist(name="Алекс"))
    assert "Ксана, Марк" in g
    assert "«Алекс»" in g and "НИКОГДА" in g

    assert role_guard([], None) == ""
    assert role_guard([Character(name="Ксана")], Protagonist()) == (
        "В своём ответе ты ведёшь ход ТОЛЬКО за: Ксана.")


def test_prompt_dialogue_has_role_guard():
    """Промпт (dialogue): в тексте есть предупреждение не писать за ГГ; в story - нет."""
    d = build_system_prompt(character=Character(name="Ксана"), environment=Environment(),
                            scenario=Scenario(), mode="dialogue",
                            protagonist=Protagonist(name="Алекс"))
    assert "НИКОГДА не пиши" in d and "«Алекс»" in d
    s = build_system_prompt(characters=[Character(name="Ксана")], scenario=Scenario(),
                            mode="story", protagonist=Protagonist(name="Алекс"))
    assert "НИКОГДА не пиши" not in s


def test_prompt_language_rule():
    """Промпт: в dialogue и story есть жёсткое требование писать только по-русски."""
    for kw in (dict(character=Character(name="X"), environment=Environment(),
                    scenario=Scenario(), mode="dialogue"),
               dict(characters=[Character(name="X")], scenario=Scenario(),
                    mode="story")):
        p = build_system_prompt(**kw)
        assert "ИСКЛЮЧИТЕЛЬНО по-русски" in p, kw["mode"]
        assert "смешения языков" in p


def test_prompt_language_reminder_at_the_end():
    """Промпт: напоминание про язык продублировано в САМОМ КОНЦЕ - после
    персонажа/сценария/параметров истории, а не только в начале рядом с
    LANGUAGE_RULE. Слабые модели теряют вес инструкций из начала промпта
    под грузом данных сцены; то, что прочитано последним перед генерацией,
    влияет сильнее (реальный баг: модель то и дело вставляла "said"/
    "asked"/"smiled" одним словом внутри русской реплики несмотря на явный
    запрет в LANGUAGE_RULE)."""
    p = build_system_prompt(character=Character(name="Ксана", biography="долгая предыстория"),
                            environment=Environment(location="город"),
                            scenario=Scenario(base_scenario="встреча"),
                            mode="dialogue")
    assert p.rstrip().endswith("никогда не вставляй английские глаголы "
                               "(said, asked, smiled, began, wanted и "
                               "подобные) даже одним словом внутри "
                               "русского предложения.")
    # напоминание физически ПОСЛЕ блока персонажа (не только в начале)
    assert p.index("## Персонаж: Ксана") < p.rindex("Напоминание перед ответом")

    s = build_system_prompt(characters=[Character(name="Ксана")], scenario=Scenario(),
                            mode="story", story_size="кратко")
    assert s.rindex("Напоминание перед ответом") > s.index("Желаемый размер")

    en = build_system_prompt(character=Character(name="Kai"), environment=Environment(),
                             scenario=Scenario(), mode="dialogue", lang="en")
    assert en.rstrip().endswith("not even for a single word.")
    assert "Напоминание" not in en and "Reminder before you answer" in en


def test_prompt_language_english():
    """Промпт: lang="en" переписывает языковое правило и заголовки блоков
    на английский, русских маркеров не остаётся."""
    d = build_system_prompt(character=Character(name="Kai", personality="cold"),
                            environment=Environment(location="a pier"),
                            scenario=Scenario(base_scenario="a meeting"),
                            mode="dialogue", protagonist=Protagonist(name="Alex"),
                            lang="en")
    assert "Write EXCLUSIVELY in English" in d
    assert "ИСКЛЮЧИТЕЛЬНО" not in d and "Персонаж:" not in d
    assert "## Character: Kai" in d and "Personality: cold" in d
    assert "## Environment" in d and "Location: a pier" in d
    assert "NEVER write or describe" in d          # role_guard на английском

    s = build_system_prompt(characters=[Character(name="Kai")],
                            scenario=Scenario(), mode="story",
                            story_size="short scene", lang="en")
    assert "coherent third-person" in s
    assert "## Story parameters" in s and "Desired length: short scene" in s

    # digest и field-generation тоже переключаются
    dg = build_digest_messages("old", [{"role": "user", "content": "hi"}], lang="en")
    assert "Write in English" in dg[0]["content"]
    assert "Current memory:" in dg[1]["content"] and "New events:" in dg[1]["content"]


def test_prompt_reasoning_nudge():
    """Промпт: reasoning_nudge=True добавляет просьбу думать в <think>…</think>.

    Для reasoning-моделей без capability "thinking" приложение не может
    послать параметр think - вместо этого просит рассуждать инлайном.
    Просьба должна стоять в самом верху (до инструкций режима), а по
    умолчанию (nudge=False) промпт не меняется.
    """
    c, e, s = Character(name="Ксана"), Environment(), Scenario()
    base = build_system_prompt(c, e, s, mode="dialogue")
    assert base == build_system_prompt(c, e, s, mode="dialogue",
                                       reasoning_nudge=False), "nudge=False изменил промпт"

    nudged = build_system_prompt(c, e, s, mode="dialogue", reasoning_nudge=True)
    assert "<think>" in nudged and "</think>" in nudged, "нет упоминания тегов think"
    assert nudged.index("<think>") < nudged.index("не выходи из роли"), \
        "просьба про think оказалась ниже инструкций режима"
    # работает и в story
    story = build_system_prompt(characters=[c], scenario=s, mode="story",
                                reasoning_nudge=True)
    assert "<think>" in story


def test_build_digest_messages():
    """build_digest_messages: скрытый запрос «обнови память».

    system = DIGEST_SYSTEM; user содержит текущий дайджест и выпавшие
    ходы, помеченные ролями. Пустой старый дайджест -> «(пусто)».
    """
    entries = [{"role": "user", "content": "привет"},
               {"role": "assistant", "content": "*кивает* Здравствуй."}]
    msgs = build_digest_messages("Ксана и герой в баре.", entries)
    assert len(msgs) == 2 and msgs[0]["content"] == DIGEST_SYSTEM
    u = msgs[1]["content"]
    assert "Ксана и герой в баре." in u
    assert "Пользователь: привет" in u
    assert "Ассистент: *кивает* Здравствуй." in u

    empty = build_digest_messages("", entries)
    assert "(пусто)" in empty[1]["content"]

    # свой system-промпт вместо дефолтного
    custom = build_digest_messages("d", entries, system_prompt="МОЙ ПРОМПТ")
    assert custom[0]["content"] == "МОЙ ПРОМПТ"
    assert build_digest_messages("d", entries, system_prompt="  ")[0]["content"] == DIGEST_SYSTEM


def test_estimate_tokens_and_next_num_ctx():
    """estimate_tokens: грубая ВЕРХНЯЯ оценка, растёт с объёмом текста и
    числом сообщений. next_num_ctx: степень двойки не меньше need."""
    small = [{"role": "system", "content": "x" * 100},
             {"role": "user", "content": "y" * 100}]
    big = [{"role": "system", "content": "x" * 100}] + [
        {"role": "user", "content": "реплика игрока " * 40},
        {"role": "assistant", "content": "ответ персонажа " * 40},
    ] * 30
    assert estimate_tokens(small) < estimate_tokens(big)
    # 200 символов / 2.5 + оверхед -> порядка 90-120 токенов
    assert 60 < estimate_tokens(small) < 200
    # пустой список - маленькое неотрицательное число
    assert estimate_tokens([]) >= 0

    assert next_num_ctx(1) == 8192
    assert next_num_ctx(8192) == 8192
    assert next_num_ctx(8193) == 16384
    assert next_num_ctx(40000) == 65536
    assert next_num_ctx(10**9) == 131072      # потолок


def test_build_compress_messages():
    """build_compress_messages: сжать кусок ПОД заданный объём, не «до
    минимума». Ориентир по объёму (слова) и требование максимума деталей
    попадают в system; сам текст - в user."""
    m = build_compress_messages("Виктар покупает Лайрис. Она боится.", 900)
    assert [x["role"] for x in m] == ["system", "user"]
    sys, usr = m[0]["content"], m[1]["content"]
    assert "900" in sys and "900" in usr       # ориентир по объёму подставлен
    assert "конкретики" in sys.lower() or "деталей" in sys.lower()
    assert "НЕ больше" in sys                   # верхняя граница
    assert "Виктар покупает Лайрис. Она боится." in usr

    en = build_compress_messages("Viktar buys Lyris. She is afraid.", 1200, lang="en")
    assert "1200" in en[0]["content"]
    assert "concrete detail" in en[0]["content"].lower()
    assert "Viktar buys Lyris. She is afraid." in en[1]["content"]
    # слишком маленькая цель поднимается до минимума
    assert "40" in build_compress_messages("x", 5)[0]["content"]


def test_memory_tail_and_progress_note():
    """После сборки памяти модель не должна начинать сценарий заново:
    хвост истории идёт с перекрытием (последние записи - как есть, даже если
    уже в памяти), под заголовком памяти - пометка «сюжет уже идёт», а
    каждая сводка куска кончается тем, чем кусок закончился."""
    from prompt_builder import (memory_block, recent_start, memory_header,
                                MEM_KEEP_RAW_ENTRIES, SEGMENT_END_RULE, SEGMENT_END_RULE_EN)
    assert MEM_KEEP_RAW_ENTRIES == 8
    assert recent_start(0) == 0 and recent_start(6) == 0
    assert recent_start(24) == 16 and recent_start(25) == 16   # всегда чётное
    assert recent_start(24, keep=0) == 24
    hist = list(range(30))
    assert hist[recent_start(24):] == list(range(16, 30))    # 8 свёрнутых + 6 новых

    assert memory_block("") == "" and memory_block("   ") == ""
    b = memory_block("Ярна и Алексей помирились.")
    assert b.startswith("\n\n" + memory_header())
    assert "не начинай сцену заново" in b.lower() or "Не начинай сцену заново" in b
    assert b.rstrip().endswith("Ярна и Алексей помирились.")
    be = memory_block("They made up.", lang="en")
    assert "do not restart the scene" in be.lower() and be.rstrip().endswith("They made up.")

    seg = [{"role": "user", "content": "герой заходит в бар"}]
    assert SEGMENT_END_RULE in build_segment_summary_messages("", seg)[1]["content"]
    # и со своей инструкцией из Settings - правило в запросе, не в system
    assert SEGMENT_END_RULE in build_segment_summary_messages("", seg, system_prompt="МОЙ")[1]["content"]
    assert SEGMENT_END_RULE_EN in build_segment_summary_messages("", seg, lang="en")[1]["content"]


def test_layered_memory_messages():
    """Послойная память: сводка одного сегмента и уплотнение.

    build_segment_summary_messages кладёт уже собранную память как контекст
    «не повторяй», а в user - только реплики сегмента. build_consolidation_
    messages вливает старые сводки в долговременную голову. Оба запроса от
    длины диалога не зависят - только фиксированный вход.
    """
    seg = [{"role": "user", "content": "герой заходит в бар"},
           {"role": "assistant", "content": "*Ксана поднимает взгляд* Опять ты."}]

    m = build_segment_summary_messages("Ксана и герой знакомы.", seg)
    assert [x["role"] for x in m] == ["system", "user"]
    assert m[0]["content"] == SEGMENT_SUMMARY_SYSTEM
    u = m[1]["content"]
    assert "Ксана и герой знакомы." in u          # известное - как контекст
    assert "Пользователь: герой заходит в бар" in u
    assert "Ассистент: *Ксана поднимает взгляд* Опять ты." in u
    assert "только новых событий" in u.lower() or "только новых" in u

    # своя инструкция вместо дефолтной; пустая память -> «(пока ничего)»
    assert build_segment_summary_messages("", seg, system_prompt="МОЙ")[0]["content"] == "МОЙ"
    assert "(пока ничего)" in build_segment_summary_messages("", seg)[1]["content"]

    # уплотнение: голова + старые блоки
    c = build_consolidation_messages("Долгая история...", ["блок A", "блок B"])
    assert c[0]["content"] == CONSOLIDATE_SYSTEM
    cu = c[1]["content"]
    assert "Долгая история..." in cu and "блок A" in cu and "блок B" in cu
    assert "(пусто)" in build_consolidation_messages("", ["x"])[1]["content"]

    # английский
    me = build_segment_summary_messages("known stuff", seg, lang="en")
    assert "You keep the memory of a roleplay" in me[0]["content"]
    assert "Already known" in me[1]["content"] and "New events:" in me[1]["content"]
    ce = build_consolidation_messages("head", ["b"], lang="en")
    assert "long-term memory" in ce[0]["content"].lower()
    assert "Long-term memory:" in ce[1]["content"]


def test_memory_prompt_legacy():
    """«Промпт памяти»: окно показывает тот текст, который реально работает, а
    сохранённая правка прежнего (устаревшего) текста заменяется встроенным."""
    from prompt_builder import (DIGEST_SYSTEM_EN, SEGMENT_SUMMARY_SYSTEM_EN,
                                digest_system, own_digest_prompt)
    assert digest_system("ru") == SEGMENT_SUMMARY_SYSTEM and digest_system("en") == SEGMENT_SUMMARY_SYSTEM_EN
    for old in (DIGEST_SYSTEM, DIGEST_SYSTEM_EN, " " + DIGEST_SYSTEM + " Не придумывай новое",
                SEGMENT_SUMMARY_SYSTEM, SEGMENT_SUMMARY_SYSTEM_EN, "", None):
        assert own_digest_prompt(old) == ""
    assert own_digest_prompt(" Мой текст ") == "Мой текст"
    seg = [{"role": "user", "content": "Привет."}]
    m = build_segment_summary_messages("", seg, system_prompt=DIGEST_SYSTEM + " и ещё")
    assert m[0]["content"] == SEGMENT_SUMMARY_SYSTEM
    for text, words in ((SEGMENT_SUMMARY_SYSTEM, ("вне игры", "шрамы", "обещания")),
                        (SEGMENT_SUMMARY_SYSTEM_EN, ("out-of-character", "scars", "promises"))):
        assert all(w in text for w in words)


def test_memory_knows_hero_name():
    """Сборщику памяти передаётся имя героя: иначе, если оно не прозвучало в
    репликах, в памяти он навсегда оставался «Штурманом»."""
    from types import SimpleNamespace as NS
    import gui
    seg = [{"role": "user", "content": "Привет."},
           {"role": "assistant", "content": "Опять ты, штурман."}]
    m = build_segment_summary_messages("", seg, system_prompt="МОЙ",
                                       hero="Алексей", character="Ярна")
    u = m[1]["content"]
    assert m[0]["content"] == "МОЙ" and "ГЛАВНЫЙ ГЕРОЙ / игрок - Алексей, персонаж - Ярна" in u
    assert "Алексей: Привет." in u and "Ярна: Опять ты" in u and "Пользователь:" not in u
    # «История»/«Группа»: только пометка, подписи реплик прежние
    u = build_segment_summary_messages("", seg, hero="Алексей")[1]["content"]
    assert "игрок - Алексей." in u and "Пользователь: Привет." in u
    grp = [{"role": "user", "content": "Эй", "speaker": "Алексей", "to": "Ярна"}]
    assert "Алексей → Ярна: Эй" in build_segment_summary_messages("", grp, hero="Алексей")[1]["content"]
    # имя не задано - запрос прежний
    assert build_segment_summary_messages("", seg, hero=" ", character="Ярна") \
        == build_segment_summary_messages("", seg)
    assert build_consolidation_messages("г", ["б"], hero="") == build_consolidation_messages("г", ["б"])
    assert "игрок - Алексей" in build_consolidation_messages("г", ["б"], hero="Алексей")[1]["content"]
    ue = build_segment_summary_messages("", seg, lang="en", hero="Alex", character="Yarna")[1]["content"]
    assert "player is Alex, the character is Yarna" in ue and "Alex: " in ue
    # откуда имена берёт приложение
    app = NS(active={"protagonist": NS(name=" Алексей "), "character": NS(name="Ярна")},
             mode_value="dialogue")
    assert gui.App._mem_names(app) == {"hero": "Алексей", "character": "Ярна"}
    app.mode_value = "group"
    assert gui.App._mem_names(app) == {"hero": "Алексей", "character": ""}
    app.active = {"protagonist": None}
    assert gui.App._mem_names(app) == {"hero": "", "character": ""}


def test_is_duplicate_speech():
    """is_duplicate_speech: ловит почти дословный повтор РЕЧЕВОЙ части хода
    персонажа в пределах окна, игнорируя действие в *...* и короткие реплики."""
    # speech_of отбрасывает строки-действия целиком в *...*
    assert speech_of("*сжимает кулаки*\nТы думаешь, это меня сломит?") \
        == "Ты думаешь, это меня сломит?"
    assert speech_of("*молчит*") == ""
    assert norm_line("Ты  ДУМАЕШЬ,.. это?!") == "ты думаешь это"

    hist = [
        {"role": "user", "content": "Виктар заносит плеть."},
        {"role": "assistant",
         "content": "*отступает к стене*\nТы думаешь, что плеть сломит меня? "
                    "Я выжила в стае гиен, переживу и тебя."},
        {"role": "user", "content": "Он делает шаг ближе."},
        {"role": "assistant",
         "content": "*поднимает подбородок*\nВиктар усмехается краем губ."},
    ]
    # тот же смысл, чуть переставлены слова -> повтор
    assert is_duplicate_speech(
        "Думаешь, плеть сломит меня? Я выжила в стае гиен, переживу и тебя.",
        hist)
    # совсем другая реплика -> не повтор
    assert not is_duplicate_speech(
        "Бей. Каждый удар только злит меня сильнее.", hist)
    # короткие реплики не проверяем
    assert not is_duplicate_speech("Нет.", [
        {"role": "assistant", "content": "Нет."}])
    # окно ограничено: старый повтор за пределами window не считается
    old = [{"role": "assistant", "content": "Одна и та же длинная фраза "
            "которая повторяется дословно спустя много ходов подряд."}]
    old += [{"role": "assistant", "content": f"Реплика номер {i} совершенно "
             "иная по содержанию и формулировке чем все прочие вокруг."}
            for i in range(10)]
    assert not is_duplicate_speech(
        "Одна и та же длинная фраза которая повторяется дословно спустя "
        "много ходов подряд.", old, window=8)


def test_find_repeat_loop():
    """find_repeat_loop: ловит зацикленную генерацию длинных историй -
    модель гоняет по кругу одни и те же абзацы, пока штраф за повтор её не
    отпускает. НЕ предполагает строгий период - реальный баг-репорт
    показал, что модель может ротировать НЕСКОЛЬКО похожих шаблонов
    вперемешку (а не жёстко по кругу), да ещё и через вставленные
    заголовки глав/разделители, которые сбивают любой фиксированный
    период. Возвращает текст ДО первого абзаца-повтора в хвосте."""
    # период 1: один и тот же абзац подряд много раз -> держим только первый
    # (нужно > LOOP_MIN_HITS+1 повторов, иначе просто не хватит данных -
    # см. отдельную проверку "мало абзацев" ниже)
    para = "Виктар посмотрел на неё с презрением и произнёс что-то резкое."
    text = "\n\n".join([para] * 6)
    kept = find_repeat_loop(text)
    assert kept == para, kept

    # период 2 (как в первом баг-репорте): A,B,A,B,A,B -> держим A+B
    a = "Ты будешь подчиняться мне, — сказал Виктар холодным тоном сейчас."
    b = "Лайрис попробовала вырваться, но хватка была слишком сильна у него."
    text2 = "\n\n".join([a, b] * 3)
    kept2 = find_repeat_loop(text2)
    assert kept2 == f"{a}\n\n{b}", kept2

    # реальный баг-репорт: НЕ строгий период - несколько похожих шаблонов
    # (действие / реплика-1 / фраза-персонажа / реплика-2) ротируются
    # вразнобой, плюс вставлены заголовки глав "**...**" и разделители
    # "---", которые сбивают любой фиксированный период. Старая версия
    # (искала только жёсткий период 1-4) эту форму зацикливания вообще не
    # ловила - именно этот сценарий и был найден в реальном экспорте истории.
    action = "Виктар положил ладонь ей на плечо и слегка сжал пальцы."
    said_v = "Ты будешь учиться, — сказал Виктар, и голос его стал мягче."
    iris = "Она не знала, что это означает, но хотела быть послушной ему."
    said_o = "Ты будешь учиться, — сказал он, и она замерла, боясь вздохнуть."
    chunk = [action, said_v, iris, said_o, iris, action, said_v, iris]
    rotated = "\n\n".join(
        chunk + ["---", "**Финал**"] + chunk + ["---"] + chunk)
    kept3 = find_repeat_loop(rotated)
    assert kept3 is not None
    assert kept3 != rotated          # что-то реально отброшено
    assert action in kept3 and said_v in kept3   # не потеряли всё подряд

    # нормальный, не зацикленный текст (каждый абзац - о своём) -> None
    normal = "\n\n".join([
        "Виктар вышел на рынок ранним утром, когда толпа только собиралась.",
        "Торговцы раскладывали товар, кто-то спорил о цене за старую упряжь.",
        "Лайрис стояла у самой клетки, глядя исподлобья на покупателей вокруг.",
        "Один из охранников грубо толкнул её вперёд, к помосту для осмотра.",
        "Виктар подошёл ближе и внимательно осмотрел пленницу с ног до головы.",
        "Он кивнул торговцу и полез за кошельком, не говоря ни слова больше.",
    ])
    assert find_repeat_loop(normal) is None

    # короткие реплики повторяются естественно (диалог) -> не ловим
    short = "\n\n".join(["Нет.", "Да.", "Нет.", "Да.", "Нет.", "Да."] * 2)
    assert find_repeat_loop(short) is None

    # мало абзацев вообще -> не хватает данных, не ловим
    assert find_repeat_loop("\n\n".join([para] * 3)) is None


def test_build_field_generation_messages():
    """build_field_generation_messages: один запрос модели про ОДНО поле карточки.

    Кнопка «Сгенерировать» напротив поля. Имя и другие НЕпустые поля того
    же объекта попадают в промпт как «уже известно»; само генерируемое
    поле - нет (даже если заполнено: пользователь просит замену). Пустые
    поля пропускаются. Требование писать только по-русски присутствует.
    """
    values = {"name": "Ксана", "appearance": "высокая брюнетка",
              "personality": "старый текст", "biography": ""}
    labels = {"name": "Имя", "appearance": "Внешность",
              "personality": "Характер", "biography": "Биография"}
    msgs = build_field_generation_messages(
        "character", "personality", "Характер", values, labels)
    assert [m["role"] for m in msgs] == ["system", "user"]
    sys_txt, user_txt = msgs[0]["content"], msgs[1]["content"]
    assert "«Характер»" in sys_txt
    assert "по-русски" in sys_txt                       # LANGUAGE_RULE вшит
    assert "персонаж" in sys_txt.lower()                # вступление по типу блока
    assert "Имя: Ксана" in user_txt
    assert "Внешность: высокая брюнетка" in user_txt
    assert "старый текст" not in user_txt               # генерируемое поле не подаём
    assert "Биография" not in user_txt                  # пустое поле пропущено
    assert "Придумай поле «Характер»." in user_txt

    # ничего не заполнено -> подсказка «придумай с нуля»
    empty = build_field_generation_messages(
        "scenario", "base_scenario", "Базовый сценарий",
        {"name": "", "base_scenario": "", "additional_params": ""},
        {"name": "Название пресета", "base_scenario": "Базовый сценарий",
         "additional_params": "Доп. параметры"})
    assert "с нуля" in empty[1]["content"]
    assert "сценари" in empty[0]["content"].lower()     # своё вступление у scenario

    # short=True (однострочные поля: Локация / Время суток / Погода):
    # просим слово/словосочетание без предложения, длинное правило убрано
    sh = build_field_generation_messages(
        "environment", "time_of_day", "Время суток",
        {"name": "", "time_of_day": ""}, {"time_of_day": "Время суток"}, short=True)
    st = sh[0]["content"]
    assert "КОРОТКОЕ поле" in st and "без точки в конце" in st
    assert "1-3 сжатых" not in st
    lng = build_field_generation_messages(
        "environment", "atmosphere", "Атмосфера",
        {"name": ""}, {"atmosphere": "Атмосфера"}, short=False)
    assert "1-3 сжатых" in lng[0]["content"] and "КОРОТКОЕ поле" not in lng[0]["content"]


def test_digest_boundary():
    """digest_boundary: рубеж пересборки памяти двигается раз в N ходов, не каждый ход.

    Именно это чинит «память переписывается каждый ход». Между рубежами
    функция возвращает одно и то же значение → пересборка не запускается.
    """
    assert digest_boundary(0, 6) == 0
    assert digest_boundary(10, 6) == 0     # 5 ходов < 6
    assert digest_boundary(12, 6) == 12    # ровно 6 ходов -> первый рубеж
    assert digest_boundary(14, 6) == 12    # 7 ходов -> рубеж НЕ сдвинулся
    assert digest_boundary(22, 6) == 12    # 11 ходов -> всё ещё 12
    assert digest_boundary(24, 6) == 24    # 12 ходов -> новый рубеж
    assert digest_boundary(24, 0) == 0     # выключено
    assert digest_boundary(13, 6) == 12    # нечётная длина (висячий user) - округляем вниз


def test_prompt_structured_dialogue():
    """Промпт: structured_dialogue=True добавляет JSON-инструкцию (только dialogue).

    В режиме dialogue после инструкций режима появляется требование
    отвечать JSON'ом {action, speech}. В story игнорируется. По
    умолчанию (False) промпт не меняется.
    """
    c, e, s = Character(name="Ксана"), Environment(), Scenario()
    base = build_system_prompt(c, e, s, mode="dialogue")
    assert base == build_system_prompt(c, e, s, mode="dialogue",
                                       structured_dialogue=False)

    d = build_system_prompt(c, e, s, mode="dialogue", structured_dialogue=True)
    assert '"action"' in d and '"speech"' in d, "нет JSON-инструкции"
    assert d.index("не выходи из роли") < d.index('"action"'), \
        "JSON-инструкция должна идти после инструкций режима"

    story = build_system_prompt(characters=[c], scenario=s, mode="story",
                                structured_dialogue=True)
    assert '"speech"' not in story, "в story structured_dialogue не должен влиять"


def test_prompt_story_multiple_characters_no_location():
    """Промпт (story): несколько персонажей, блока «Локация» нет.

    В режиме истории GUI передаёт список characters и НЕ передаёт
    environment (локации по ходу меняются). Проверяем, что все
    переданные персонажи попали в промпт, а блок «## Окружение»
    отсутствует.
    """
    chars = [Character(name="Ксана"), Character(name="Марк")]
    prompt = build_system_prompt(characters=chars,
                                 scenario=Scenario(base_scenario="дуэль на рассвете"),
                                 mode="story")
    assert "Персонаж: Ксана" in prompt, "первый персонаж потерян"
    assert "Персонаж: Марк" in prompt, "второй персонаж потерян"
    assert "дуэль на рассвете" in prompt
    assert "## Окружение" not in prompt, "в story просочился блок локации"


def test_prompt_story_size_and_details_only_in_story():
    """Промпт: «Размер истории» и «Доп. детали» учитываются только в story.

    Эти два поля есть только на story-вью. build_system_prompt должен
    добавлять блок «Параметры истории» при mode="story" и полностью
    игнорировать эти аргументы при mode="dialogue".
    """
    story = build_system_prompt(mode="story", scenario=Scenario(),
                                story_size="очень короткий, 2 абзаца",
                                story_details="финал оставить открытым")
    assert "очень короткий, 2 абзаца" in story
    assert "финал оставить открытым" in story

    dlg = build_system_prompt(character=Character(name="X"), environment=Environment(),
                              scenario=Scenario(), mode="dialogue",
                              story_size="очень короткий, 2 абзаца",
                              story_details="финал оставить открытым")
    assert "очень короткий, 2 абзаца" not in dlg, "параметры истории попали в dialogue"


def test_prompt_dialogue_extra_details():
    """Промпт: extra_details даёт блок «## Дополнительные детали» только в dialogue.

    Это поле «Дополнительные детали» левой панели в режиме диалога
    (аналог story_details для истории). В story-режиме аргумент
    игнорируется, по умолчанию ("") блок не добавляется.
    """
    c, e, s = Character(name="Ксана"), Environment(), Scenario()
    base = build_system_prompt(c, e, s, mode="dialogue")
    assert base == build_system_prompt(c, e, s, mode="dialogue", extra_details="")

    d = build_system_prompt(c, e, s, mode="dialogue",
                            extra_details="на столе лежит письмо с сургучом")
    assert "## Дополнительные детали" in d
    assert "на столе лежит письмо с сургучом" in d

    story = build_system_prompt(characters=[c], scenario=s, mode="story",
                                extra_details="на столе лежит письмо с сургучом")
    assert "письмо с сургучом" not in story, "extra_details просочился в story"


# ======================================================================
#  СЕТЕВОЙ КЛИЕНТ  (ollama_client.py — без реальной сети)
# ======================================================================

class _FakeResp:
    """Заглушка requests.Response для chat_stream (stream=True)."""

    def __init__(self, lines=(), status_code=200, body=None):
        self._lines = list(lines)
        self.status_code = status_code
        self._body = body          # dict -> .json(); иначе .json() кидает ValueError

    def __enter__(self): return self
    def __exit__(self, *a): return False
    def close(self): pass

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests as _rq
            raise _rq.exceptions.HTTPError(response=self)

    def json(self):
        if self._body is None:
            raise ValueError("no json body")
        return self._body

    @property
    def text(self):
        return "" if self._body is None else json.dumps(self._body)

    def iter_lines(self):
        return iter(self._lines)


def test_photo_field_roundtrip_and_backcompat():
    """Character/Protagonist: необязательное поле photo (ИМЯ файла) переживает
    round-trip, у старых записей без него - "", в текст промпта не попадает;
    InferenceConfig.show_avatars: по умолчанию вкл, старый settings.json/мусор
    -> вкл, round-trip, в options для Ollama не идёт; старый ключ show_photos
    читается как show_avatars. Галерея (gallery) и эмотиконы (emotes) - списки
    имён файлов, у старых записей пустые."""
    c = Character(name="Ксана", photo="photo_abc.png",
                  gallery=["photo_g1.png", "photo_g2.png"], emotes=["photo_e1.png"])
    c2 = Character.from_dict(c.to_dict())
    assert c2.photo == "photo_abc.png"
    assert c2.gallery == ["photo_g1.png", "photo_g2.png"] and c2.emotes == ["photo_e1.png"]
    assert Character.from_dict({"id": "x", "name": "Марк"}).gallery == []
    assert Character.from_dict({"id": "x", "gallery": "oops", "emotes": [1, None, "a.png"]}
                               ).emotes == ["a.png"]
    pg = Protagonist(name="Я", gallery=["photo_g.png"], emotes=["photo_e.png"])
    assert Protagonist.from_dict(pg.to_dict()).emotes == ["photo_e.png"]
    assert Character.from_dict({"id": "x", "name": "Марк"}).photo == ""
    p = Protagonist(name="Виктар", photo="photo_def.png")
    assert Protagonist.from_dict(p.to_dict()).photo == "photo_def.png"
    assert Protagonist.from_dict({"id": "x", "name": "Я"}).photo == ""
    assert Character().photo == "" and Protagonist().photo == ""
    prompt = build_system_prompt(character=c, environment=Environment(),
                                 scenario=Scenario(), mode="dialogue", protagonist=p)
    assert "photo_abc" not in prompt and "photo_def" not in prompt

    assert InferenceConfig().show_avatars is True
    assert InferenceConfig().show_gallery is True
    assert InferenceConfig.from_dict({}).show_avatars is True           # старый settings.json
    assert InferenceConfig.from_dict({"show_photos": False}).show_avatars is False  # старое имя
    assert InferenceConfig.from_dict({"show_avatars": False}).show_avatars is False
    assert InferenceConfig.from_dict({"show_avatars": "no"}).show_avatars is True    # мусор
    assert InferenceConfig.from_dict({"show_gallery": False}).show_gallery is False
    assert InferenceConfig.from_dict(
        InferenceConfig(show_avatars=False, show_gallery=False).to_dict()
    ).show_gallery is False
    o = InferenceConfig(show_avatars=False, show_gallery=False, show_emotes=True).to_options()
    assert not {"show_avatars", "show_gallery", "show_emotes", "emotes_mode"} & set(o)
    assert BLOCK_SPECS["character"].get("photo") and BLOCK_SPECS["protagonist"].get("photo")
    assert not BLOCK_SPECS["environment"].get("photo")


def test_photos_import_avatar_and_cleanup():
    """photos.py: импорт уменьшает до MAX_SIDE и кладёт photo_*.png; аватарка -
    круг нужного размера с прозрачным зазором справа; cleanup_unused убирает
    ТОЛЬКО неиспользуемые photo_*.png (чужие файлы не трогает); photo_file не
    выпускает за пределы папки. Без Pillow тест пропускается (фича опциональна)."""
    import photos
    if not photos.AVAILABLE:
        return
    from PIL import Image
    tmp = Path(tempfile.mkdtemp())
    try:
        src = tmp / "big.jpg"
        Image.new("RGB", (1600, 900), (200, 50, 50)).save(src)
        dest = tmp / "photos"
        name = photos.import_photo(str(src), dest)
        assert name.startswith("photo_") and name.endswith(".png")
        with Image.open(dest / name) as im:
            assert max(im.size) == photos.MAX_SIDE, im.size
            assert im.size == (photos.MAX_SIDE, photos.MAX_SIDE * 9 // 16), im.size   # пропорции сохранены

        av = photos.make_avatar(dest / name, 40, gap=8)
        assert av.size == (48, 40) and av.mode == "RGBA"
        assert av.getpixel((0, 0))[3] == 0                     # угол квадрата - прозрачный (круг)
        assert av.getpixel((20, 20))[3] == 255                 # центр - непрозрачный
        assert av.getpixel((44, 20))[3] == 0                   # зазор справа - прозрачный
        assert photos.make_avatar(tmp / "нет_такого.png", 40) is None
        assert photos.make_avatar(dest / name, 0) is None

        # битый файл -> PhotoError, а не падение с чужим исключением
        bad = tmp / "bad.jpg"
        bad.write_bytes(b"not an image")
        try:
            photos.import_photo(str(bad), dest)
            raise AssertionError("битый файл должен дать PhotoError")
        except photos.PhotoError:
            pass

        keep = photos.import_photo(str(src), dest)
        (dest / "notes.txt").write_text("мои заметки", encoding="utf-8")
        removed = photos.cleanup_unused(dest, [keep, "", None])
        assert removed == 1                                    # лишнее (name) убрано
        assert sorted(p.name for p in dest.iterdir()) == sorted([keep, "notes.txt"])

        assert photos.photo_file(dest, keep) == dest / keep
        assert photos.photo_file(dest, "") is None
        assert photos.photo_file(dest, "nope.png") is None
        assert photos.photo_file(dest, "../big.jpg") is None   # наружу не выходим
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_store_photo_lifecycle():
    """PresetStore: фото персонажа/героя живёт, пока на него ссылается пресет.
    Замена фото, удаление пресета и отменённый импорт не копят мусор в
    photos/; у пресета без фото ничего не создаётся."""
    import photos
    if not photos.AVAILABLE:
        return
    from PIL import Image
    tmp = Path(tempfile.mkdtemp())
    try:
        (tmp / "data").mkdir()
        store = PresetStore(tmp / "data")
        src = tmp / "a.png"
        Image.new("RGB", (100, 100), (10, 20, 30)).save(src)

        def files():
            return (sorted(p.name for p in store.photos_dir.iterdir())
                    if store.photos_dir.exists() else [])

        store.upsert_character(Character(name="Без фото"))
        assert files() == []

        n1 = store.import_photo(str(src))
        ch = Character(name="Ксана", photo=n1)
        store.upsert_character(ch)
        assert files() == [n1] and store.photo_path(n1) is not None

        n2 = store.import_photo(str(src))                       # заменили фото
        store.upsert_character(Character(id=ch.id, name="Ксана", photo=n2))
        assert files() == [n2]

        store.import_photo(str(src))                            # импорт, но не сохранили
        pr = Protagonist(name="Виктар", photo=store.import_photo(str(src)))
        store.upsert_protagonist(pr)                            # любое сохранение чистит
        assert files() == sorted([n2, pr.photo])

        store.delete_character(ch.id)
        assert files() == [pr.photo]
        store.delete_protagonist(pr.id)
        assert files() == []
        assert store.photo_path("photo_nope.png") is None

        # галерея и эмотиконы тоже держат файлы живыми, пока на них ссылаются
        em = tmp / "e.png"
        im = Image.new("RGBA", (50, 80), (0, 0, 0, 0))
        for x in range(15, 35):
            for y in range(10, 70):
                im.putpixel((x, y), (200, 40, 40, 255))
        im.save(em)
        g1, g2 = store.import_photo(str(src)), store.import_photo(str(src))
        e1 = store.import_emote(str(em))
        ch2 = Character(name="Мира", gallery=[g1, g2], emotes=[e1])
        store.upsert_character(ch2)
        assert files() == sorted([g1, g2, e1])
        store.upsert_character(Character(id=ch2.id, name="Мира", gallery=[g1], emotes=[e1]))
        assert files() == sorted([g1, e1])                      # g2 убрали из галереи
        store.delete_character(ch2.id)
        assert files() == []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_emote_validation_png_transparent_only():
    """Эмотикон - ТОЛЬКО PNG на прозрачном фоне; проверка по содержимому:
    JPEG (даже под именем .png), PNG без альфы и PNG со сплошным фоном -
    EmoteError с кодом (GUI показывает алерт, файл не импортируется);
    силуэт с прозрачностью (в т.ч. палитровый PNG) проходит."""
    import photos
    if not photos.AVAILABLE:
        return
    from PIL import Image
    tmp = Path(tempfile.mkdtemp())
    try:
        def code(path):
            try:
                photos.check_emote(path)
            except photos.EmoteError as e:
                return e.code
            return None

        rgb = tmp / "rgb.png"
        Image.new("RGB", (40, 40), (1, 2, 3)).save(rgb)
        assert code(rgb) == "no_alpha"
        solid = tmp / "solid.png"
        Image.new("RGBA", (40, 40), (1, 2, 3, 255)).save(solid)
        assert code(solid) == "not_transparent"
        fake = tmp / "fake.png"
        Image.new("RGB", (40, 40), (9, 9, 9)).save(fake, format="JPEG")
        assert code(fake) == "not_png"
        sil = tmp / "sil.png"
        im = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
        for x in range(10, 30):
            for y in range(5, 35):
                im.putpixel((x, y), (255, 0, 0, 255))
        im.save(sil)
        assert code(sil) is None
        pal = tmp / "pal.png"
        Image.new("P", (40, 40), 0).save(pal, transparency=0)
        assert code(pal) is None

        dest = tmp / "photos"
        name = photos.import_emote(str(sil), dest)
        assert (dest / name).is_file()
        try:
            photos.import_emote(str(rgb), dest)
            assert False, "PNG без прозрачности не должен импортироваться"
        except photos.EmoteError:
            pass
        assert len(list(dest.iterdir())) == 1                   # лишнего не создано
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_photo_overlay_setting_and_frame():
    """show_emotes (ЭКСПЕРИМЕНТ, эмотиконы поверх интерфейса): по умолчанию
    ВЫКЛЮЧЕНО, старый settings.json/мусор -> выкл (старое имя photo_overlay
    читается как show_emotes), round-trip, режим кнопки эмотиконов (emotes_mode) запоминается. В options
    не идёт. overlay._premultiplied_bgra - кадр для UpdateLayeredWindow: байты
    BGRA с ПРЕДУМНОЖЕННОЙ альфой (иначе полупрозрачные края светились бы)."""
    assert InferenceConfig().show_emotes is False
    assert InferenceConfig().emotes_mode == "all"
    assert InferenceConfig.from_dict({}).show_emotes is False
    assert InferenceConfig.from_dict({"show_emotes": "yes"}).show_emotes is False
    assert InferenceConfig.from_dict({"show_emotes": True}).show_emotes is True
    assert InferenceConfig.from_dict({"photo_overlay": True}).show_emotes is True   # старое имя
    cfg = InferenceConfig.from_dict(
        InferenceConfig(show_emotes=True, emotes_mode="companion").to_dict())
    assert cfg.show_emotes is True and cfg.emotes_mode == "companion"
    for mode in ("all", "companion", "hidden"):
        assert InferenceConfig.from_dict({"emotes_mode": mode}).emotes_mode == mode
    for junk in ("x", 5, None, True, [], "ALL"):                       # мусор -> "all"
        assert InferenceConfig.from_dict({"emotes_mode": junk}).emotes_mode == "all"
    assert InferenceConfig.from_dict({"emotes_hidden": True}).emotes_mode == "hidden"   # старый bool
    assert InferenceConfig.from_dict({"emotes_hidden": False}).emotes_mode == "all"
    assert InferenceConfig.from_dict({"emotes_hidden": True, "emotes_mode": "companion"}).emotes_mode == "companion"
    assert InferenceConfig.optimal().show_emotes is False

    import overlay
    import photos
    if not photos.AVAILABLE:
        return
    from PIL import Image
    im = Image.new("RGBA", (2, 1))
    im.putpixel((0, 0), (200, 100, 50, 128))      # полупрозрачный
    im.putpixel((1, 0), (10, 20, 30, 255))        # непрозрачный
    raw = overlay._premultiplied_bgra(im)
    assert len(raw) == 8
    b, g, r, a = raw[0], raw[1], raw[2], raw[3]
    assert a == 128 and abs(r - 100) <= 1 and abs(g - 50) <= 1 and abs(b - 25) <= 1, raw[:4]
    assert tuple(raw[4:8]) == (30, 20, 10, 255)   # непрозрачный пиксель не меняется
    # на не-Windows / без Pillow модуль должен честно сказать "недоступно"
    assert overlay.AVAILABLE == (sys.platform == "win32" and photos.AVAILABLE)


def test_session_store_roundtrip_and_robustness():
    """sessions.SessionStore: сохранить -> список -> загрузить -> перезаписать
    (тот же id, дата создания сохраняется) -> удалить. Битый файл не ломает
    список, id вне hex-формата (попытка выйти из папки) отклоняется, версия
    новее известной - SessionError, незаконченная запись (.tmp) не мешает."""
    from sessions import SessionStore, SessionError, SESSION_VERSION
    tmp = Path(tempfile.mkdtemp())
    try:
        st = SessionStore(tmp)
        assert st.list() == []                                  # папки ещё нет
        snap = {"mode": "dialogue", "model": "m",
                "history": [{"role": "user", "content": "Привет"},
                            {"role": "assistant", "content": "Здравствуй"}],
                "chat": [{"t": "\n\nТы: Привет\n", "tags": ["hang1"]}, {"img": "photo_x.png"}]}
        meta = st.save(snap, "  Вечер у Ксаны ")
        assert meta["name"] == "Вечер у Ксаны" and meta["turns"] == 2
        assert meta["mode"] == "dialogue" and meta["model"] == "m"
        assert st.load(meta["id"]) == snap                      # без потерь, кириллица цела

        meta2 = st.save({**snap, "history": snap["history"][:1]}, "Вечер у Ксаны", meta["id"])
        assert meta2["id"] == meta["id"] and meta2["turns"] == 1
        assert meta2["created_at"] == meta["created_at"]        # перезапись, а не копия
        assert len(st.list()) == 1

        other = st.save(snap, "Другой")
        assert {m["name"] for m in st.list()} == {"Вечер у Ксаны", "Другой"}
        assert st.list()[0]["saved_at"] >= st.list()[1]["saved_at"]   # свежие первыми

        (st.dir / "deadbeef0001.json").write_text("{не json", encoding="utf-8")
        (st.dir / (other["id"] + ".json.tmp")).write_text("{", encoding="utf-8")
        (st.dir / "notes.json").write_text("[]", encoding="utf-8")
        assert len(st.list()) == 2                              # мусор пропущен
        for bad in ("deadbeef0001", "nope", "../x", "..\\x", "", None):
            try:
                st.load(bad)
                assert False, bad
            except SessionError:
                pass

        newer = st.dir / "abcdef123456.json"
        newer.write_text(json.dumps({"version": SESSION_VERSION + 1, "id": "abcdef123456",
                                     "data": {}}), encoding="utf-8")
        try:
            st.load("abcdef123456")
            assert False, "версия новее должна отвергаться"
        except SessionError:
            pass

        st.delete(meta["id"])
        st.delete(meta["id"])                                   # повторно - не ошибка
        assert all(m["id"] != meta["id"] for m in st.list())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_dynamic_memory_field_and_prompt():
    """Character.dyn_enabled / dyn_memory: round-trip, старые записи -> выкл и
    пусто, мусор отбрасывается. В промпт память попадает ТОЛЬКО при включённой
    галке и непустом тексте (RU и EN), у героя/выключенного персонажа - нет."""
    c = Character(name="Ксана", dyn_enabled=True, dyn_memory="- поцеловались\n- доверяет герою")
    c2 = Character.from_dict(c.to_dict())
    assert c2.dyn_enabled is True and c2.dyn_memory == "- поцеловались\n- доверяет герою"
    old = Character.from_dict({"id": "x", "name": "Марк"})
    assert old.dyn_enabled is False and old.dyn_memory == ""
    junk = Character.from_dict({"id": "x", "dyn_enabled": "yes", "dyn_memory": 5})
    assert junk.dyn_enabled is False and junk.dyn_memory == ""
    assert BLOCK_SPECS["character"].get("dynamic_memory")
    assert not BLOCK_SPECS["protagonist"].get("dynamic_memory")      # только собеседник

    def prompt(ch, lang="ru"):
        return build_system_prompt(character=ch, environment=Environment(),
                                   scenario=Scenario(), mode="dialogue", lang=lang)
    assert "доверяет герою" in prompt(c) and "Динамическая память" in prompt(c)
    assert "доверяет герою" in prompt(c, "en") and "Dynamic memory" in prompt(c, "en")
    off = Character(name="Ксана", dyn_enabled=False, dyn_memory="- секрет")
    assert "секрет" not in prompt(off)
    empty = Character(name="Ксана", dyn_enabled=True, dyn_memory="  ")
    assert "Динамическая память" not in prompt(empty)


def test_session_snapshot_normalize_and_storage_resilience():
    """normalize_snapshot: любой мусор -> снимок с гарантированными типами,
    индексы зажаты в [0, len(history)], нет исключений. Хранилище пресетов и
    настроек: повреждённый/неверной формы JSON и BOM не роняют загрузку,
    повреждённый файл откладывается как .corrupt-*, мусорные поля и
    отсутствующий id в записях безопасны."""
    from sessions import normalize_snapshot
    for junk in (None, [], "x", 5, {}, {"history": "x", "chat": 5, "scene": "s", "draft": "d"},
                 {"digested_upto": "x", "story_recap_upto": None, "mode": 5, "model": 5},
                 {"history": [None, 1, {"role": "system", "content": "x"}, {"role": "user", "content": 7}]}):
        n = normalize_snapshot(junk)
        assert n["mode"] == "dialogue" and isinstance(n["history"], list) and n["history"] == []
        assert n["digested_upto"] == 0 and n["story_recap_upto"] == 0
        assert isinstance(n["draft"], dict) and set(n["draft"]) == {"act", "reply", "story", "chat"}
    good = normalize_snapshot({
        "mode": "story", "history": [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}],
        "digested_upto": 99, "story_recap_upto": -3, "dyn_new": ["x"] * 20, "mem_segments": ["s", 1],
        "chat": [{"t": "x", "tags": ["a", 5]}, {"img": "f.png"}, {"t": 5}, "z"],
        "scene": {"character": {"name": "К"}, "protagonist": "bad"}})
    assert good["mode"] == "story" and len(good["history"]) == 2
    assert good["digested_upto"] == 2 and good["story_recap_upto"] == 0       # зажато
    assert len(good["dyn_new"]) == 8 and good["mem_segments"] == ["s"]
    assert good["chat"] == [{"t": "x", "tags": ["a"]}, {"img": "f.png"}]
    assert good["scene"]["character"] == {"name": "К"} and good["scene"]["protagonist"] is None

    tmp = Path(tempfile.mkdtemp())
    try:
        st = PresetStore(tmp)
        st.characters_file.write_text('[1, 2, {"name": "Ж"}, null', encoding="utf-8")   # оборванный JSON
        assert st.load_characters() == []
        assert any(".corrupt-" in p.name for p in tmp.iterdir())                       # отложен, не затёрт
        st.protagonists_file.write_text(json.dumps({"x": 1}), encoding="utf-8")        # не список
        assert st.load_protagonists() == []
        st.environments_file.write_text("﻿" + json.dumps([{"name": "Бар"}, "мусор", 5]), encoding="utf-8")
        envs = st.load_environments()                                                   # BOM + мусорные элементы
        assert [e.name for e in envs] == ["Бар"] and envs[0].id                         # id сгенерирован
        st.settings_file.write_text("{битый", encoding="utf-8")
        assert st.load_settings().stall_seconds() == 30                                 # дефолты, не падение
        st.settings_file.write_text(json.dumps({"stop": 5, "keep_alive": [1], "digest_prompt": {}}), encoding="utf-8")
        cfg = st.load_settings(); cfg.to_options()
        assert cfg.stop == "5" and cfg.keep_alive == "" and cfg.digest_prompt == ""
        st.upsert_character(Character(name="Ок"))
        assert not any(p.name.endswith(".tmp") for p in tmp.iterdir())                  # запись атомарна
        # записи без id не склеиваются между собой
        st.characters_file.write_text(json.dumps([{"name": "А"}, {"name": "Б"}]), encoding="utf-8")
        a, b = st.load_characters()
        assert a.id and b.id and a.id != b.id
        # нестроковые поля не роняют сборку промпта
        c = Character.from_dict({"id": "x", "name": 7, "appearance": ["a"], "biography": None})
        assert c.name == "7" and c.appearance == "" and c.biography == ""
        build_system_prompt(character=c, environment=Environment(), scenario=Scenario(), mode="dialogue")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_parse_structured_reply_truncated_json():
    """Оборванный JSON (обрыв связи, обрезка по num_predict) разбирается
    терпимо: берём успевшее прийти вместо сырого обрубка в чате/истории.
    Полный JSON и не-JSON работают как раньше."""
    p = parse_structured_reply
    assert p('{"action": "кивает", "speech": "Привет"}') == ("кивает", "Привет")
    assert p('{"action": "a", "speech": "част') == ("a", "част")
    assert p('{"action": "кивает", "speech": "Привет, \\"друг\\"!\\nКак') == ("кивает", 'Привет, "друг"!\nКак')
    assert p('{"action":"x"') == ("x", "")
    assert p('{"speech": "ab\\') == ("", "ab")                      # оборвано посреди экранирования
    assert p('{"speech": "ab\\u04') == ("", "ab")
    assert p('```json\n{"action": "a", "speech": "b') == ("a", "b")  # в блоке кода
    assert p("просто текст") == ("", "просто текст")                 # не JSON - как реплика
    assert p("{") == ("", "{") and p('{"x": 1') == ("", '{"x": 1')   # нечего доставать
    assert p('{"action": null, "speech": "s"}') == ("", "s")
    assert p("") == ("", "") and p(None) == ("", "")


def test_stream_error_line_and_junk_parsing():
    """{"error": ...} посреди потока (модель упала при HTTP 200) распознаётся
    как ошибка, а не как нормальный конец ответа; разбор строк стрима и
    списка моделей переживает мусор (не объект, не те типы)."""
    import ollama_client as oc
    assert oc.parse_stream_error('{"error": "model runner stopped"}') == "model runner stopped"
    assert oc.parse_stream_error('{"message": {"content": "x"}}') is None
    for junk in (None, b"", "", "[]", "null", "5", "{", b"\xff\xfe", 5, '{"error": ""}'):
        assert oc.parse_stream_error(junk) is None
    for junk in (None, b"", "[]", "null", '{"message": 5}', '{"message": {"content": 5}}', b"\xff", 5, "{"):
        assert oc.parse_stream_line(junk) is None and oc.parse_stream_thinking(junk) is None
    assert oc.parse_stream_line('{"message": {"content": "ок"}}') == "ок"
    assert oc.parse_stream_thinking('{"message": {"thinking": "думаю"}}') == "думаю"


def test_default_seed_presets_ru_and_en():
    """Стартовые примеры (первый запуск, build): у КАЖДОГО блока есть русский
    ("seed") и английский ("seed_en") - разные имена, непустые, round-trip через
    to_dict/from_dict; английский пример без кириллицы."""
    cyr = re.compile("[А-Яа-яЁё]")
    for block, spec in BLOCK_SPECS.items():
        if block in ("character2", "character3"):   # без своих примеров (общий список с "character")
            assert "seed" not in spec and "seed_en" not in spec
            continue
        ru, en = spec["seed"](), spec["seed_en"]()
        assert ru.name and en.name and ru.name != en.name, block
        assert type(en) is spec["model"] and en.id != ru.id
        back = spec["model"].from_dict(en.to_dict())
        assert back.to_dict() == en.to_dict()
        for k, v in en.to_dict().items():
            if isinstance(v, str):
                assert not cyr.search(v), (block, k)
        assert any(isinstance(v, str) and len(v) > 20 for v in en.to_dict().values()), block   # не заглушка


def test_dynamic_memory_logic():
    """dynamic_memory: три раздела (разбор/сборка текста без потерь, старый
    «плоский» список -> «Важные события и факты», старые пять заголовков
    переходят в новые три), промпт (правила + фиксированный
    формат, предел, имена, оба языка, свои правила), разбор JSON-ответа
    (changed/same/fail, маркер, текстовый запасной вариант), предел размера и
    защита от «усыхания»."""
    import json as _json
    import dynamic_memory as dm
    assert dm.SECTIONS == ("relationships", "character", "key_events")
    assert set(dm.DYN_SCHEMA["properties"]) == {"important_changes", *dm.SECTIONS}
    assert dm.DYN_SCHEMA["required"][0] == "important_changes"       # сначала решение, потом разделы

    # разбор/сборка
    legacy = "- Ксана и Виктар поцеловались\n- Теперь доверяет"
    assert dm.parse_text(legacy)["key_events"] == ["Ксана и Виктар поцеловались", "Теперь доверяет"]
    secs = {"relationships": ["Доверяет Роману"], "key_events": ["Поцелуй", "b"]}
    txt = dm.render(secs)
    assert "### Отношения\n- Доверяет Роману" in txt and "Изменения персонажа" not in txt
    back = dm.parse_text(txt)
    assert back["relationships"] == ["Доверяет Роману"] and back["key_events"] == ["Поцелуй", "b"]
    assert dm.render(dm.parse_text(txt)) == txt                        # идемпотентно
    assert dm.parse_text("Relationship changes:\n* x\n1) y")["relationships"] == ["x", "y"]   # EN, маркеры
    assert dm.render(secs, "en").startswith("### Relationships")
    assert dm.normalize_text(legacy).startswith("### Важные события и факты") and dm.normalize_text("") == ""
    # память прежнего вида (пять разделов, RU и EN): ни один пункт не теряется
    old5 = ("### Изменения отношений\n- о\n\n### Изменения внешности\n- шрам\n\n### Изменения характера\n- смелее\n\n"
            "### Важные события\n- клад\n\n### Недавние события\n- чай")
    assert dm.parse_text(old5) == {"relationships": ["о"], "character": ["шрам", "смелее"], "key_events": ["клад", "чай"]}
    assert dm.parse_text("### Appearance changes\n- x\n### Recent events\n- y") == {
        "relationships": [], "character": ["x"], "key_events": ["y"]}

    # промпт
    m = dm.build_messages("Ксана", "Виктар", legacy, ["сводка 1", "сводка 2"], limit=1234)
    sysm, user = m[0]["content"], m[1]["content"]
    assert "1234" in sysm and "important_changes" in sysm and "key_events" in sysm and "recent_events" not in sysm
    assert "Ксана" in user and "Виктар" in user and "сводка 1" in user and "сводка 2" in user
    assert "Ксана и Виктар поцеловались" in user                      # текущая память - JSON по разделам
    custom = dm.build_messages("К", "", "", ["e"], rules="МОИ ПРАВИЛА до {limit}", limit=777)
    assert custom[0]["content"].startswith("МОИ ПРАВИЛА до 777") and "important_changes" in custom[0]["content"]
    en = dm.build_messages("X", "Y", "", ["e"], lang="en")
    assert "Updated dynamic memory" in en[1]["content"] and "Answer format" in en[0]["content"]
    many = dm.build_messages("К", "", "", [f"событие-{i}" for i in range(30)])[1]["content"]
    assert "событие-29" in many and "событие-0\n" not in many         # вход ограничен
    assert dm.default_rules("ru") in dm.builtin_rules() and dm.default_rules("en") in dm.builtin_rules()

    def reply(**kw):
        d = {"important_changes": True, **{k: [] for k in dm.SECTIONS}}
        d.update(kw)
        return _json.dumps(d, ensure_ascii=False)

    cur = "### Важные события\n- старое"
    st, new = dm.interpret_reply(reply(key_events=["старое", "новое"], relationships=["Сблизились"]), cur)
    assert st == "changed" and "### Отношения\n- Сблизились" in new and "- новое" in new
    assert dm.interpret_reply(reply(important_changes=False), cur) == ("same", cur)
    assert dm.interpret_reply(reply(key_events=["старое"]), cur) == ("same", cur)    # ничего не изменилось
    assert dm.interpret_reply("```json\n" + reply(key_events=["старое", "б"]) + "\n```", cur)[0] == "changed"
    assert dm.interpret_reply('{"important_changes": true, "relationships": [', cur) == ("fail", cur)   # обрезан
    assert dm.interpret_reply("", cur) == ("fail", cur) and dm.interpret_reply(None, cur) == ("fail", cur)
    assert dm.interpret_reply('{"foo": 1}', cur) == ("fail", cur)
    assert dm.interpret_reply(reply(), cur) == ("same", cur)                         # всё пусто - память не стираем
    assert dm.interpret_reply("НЕТ_ИЗМЕНЕНИЙ", cur) == ("same", cur)
    assert dm.interpret_reply("no changes.", cur) == ("same", cur)
    # раздел строкой вместо списка и числа в пунктах не ломают разбор
    st, new = dm.interpret_reply('{"important_changes": true, "key_events": "а\\nб", "character": [1, true, "в"]}', "")
    assert st == "changed" and "- а" in new and "- б" in new and "- 1" in new and "true" not in new
    # модель ответила текстом с заголовками / плоским списком
    st, new = dm.interpret_reply("### Важные события\n- а\n- б", cur)
    assert st == "changed" and "- а" in new
    st, new = dm.interpret_reply("- просто\n- список", "")
    assert st == "changed" and new.startswith("### Важные события")

    # структура не теряется при многократном обновлении и ручной правке
    state = ""
    for i in range(30):
        st, state2 = dm.interpret_reply(reply(key_events=[f"событие {i}"], character=[f"черта {i}"],
                                              relationships=["отношение"]), state)
        state = state2 if st == "changed" else state
        assert state.count("### ") <= 3
    assert "### Отношения" in state and "### Изменения персонажа" in state
    assert dm.normalize_text("просто мой текст без заголовков") == "### Важные события и факты\n- просто мой текст без заголовков"

    # предел размера
    big = {k: [f"пункт {i:03d} " + "слово " * 8 for i in range(60)] for k in dm.SECTIONS}
    fit = dm.fit_sections(big, 2000)
    out = dm.render(fit)
    assert len(out) <= 2000
    assert all(fit[k] for k in dm.SECTIONS)                           # ни один раздел не обнулён целиком
    assert "пункт 059" in out and "пункт 000" not in out              # режутся самые старые
    one = dm.fit_sections({"key_events": ["слово " * 400]}, 300)
    assert len(dm.render(one)) <= 300
    st, new = dm.interpret_reply(reply(**big), "", limit=1500)
    assert st == "changed" and len(new) <= 1500
    st, new = dm.interpret_reply(reply(key_events=["я" * 20000]), "")
    assert len(new) <= dm.DYN_MEMORY_LIMIT

    # защита: из длинной (но не у предела) памяти не должно «усыхать» до огрызка
    long_cur = dm.render({"key_events": [f"важное событие номер {i} " + "х" * 20 for i in range(30)]})
    assert 600 < len(long_cur) < dm.DYN_MEMORY_LIMIT * 0.9
    assert dm.interpret_reply(reply(key_events=["ок"]), long_cur) == ("same", long_cur)
    # а у самого предела сжатие ожидаемо и принимается
    near = dm.render({"key_events": [f"{i} " + "x" * 30 for i in range(260)]}, "ru")
    st, _n = dm.interpret_reply(reply(key_events=["кратко"]), near, limit=len(near) + 10)
    assert st == "changed"


def test_dyn_memory_limit_setting():
    """Settings: dyn_memory_limit - предел динамической памяти. Дефолт 8000,
    пусто/мусор/bool/старый settings.json -> 8000, прежний дефолт 4000 читается
    как новый, значения зажимаются в 500..30000, round-trip, в options для
    Ollama не идёт; предел реально применяется."""
    import dynamic_memory as dm
    assert InferenceConfig().dyn_limit() == 8000 == dm.DYN_MEMORY_LIMIT
    assert InferenceConfig.from_dict({}).dyn_limit() == 8000
    for bad in ("x", True, None, [], {}):
        assert InferenceConfig.from_dict({"dyn_memory_limit": bad}).dyn_limit() == 8000, bad
    assert InferenceConfig.from_dict({"dyn_memory_limit": 4000}).dyn_limit() == 8000      # прежний дефолт
    assert InferenceConfig.from_dict({"dyn_memory_limit": 1500}).dyn_limit() == 1500
    assert InferenceConfig.from_dict({"dyn_memory_limit": 10}).dyn_limit() == dm.DYN_LIMIT_MIN
    assert InferenceConfig.from_dict({"dyn_memory_limit": 10**9}).dyn_limit() == dm.DYN_LIMIT_MAX == 30000
    assert InferenceConfig(dyn_memory_limit=None).dyn_limit() == 8000                     # пустое поле в UI
    c = InferenceConfig(dyn_memory_limit=2500)
    assert InferenceConfig.from_dict(c.to_dict()).dyn_limit() == 2500
    assert "dyn_memory_limit" not in c.to_options()
    assert InferenceConfig.optimal().dyn_limit() == 8000
    assert any(f["attr"] == "dyn_memory_limit" and f["kind"] == "int" for f in INFERENCE_FIELDS)
    # предел действительно применяется
    reply = '{"important_changes": true, "key_events": [%s]}' % ",".join(
        '"пункт %03d %s"' % (i, "слово " * 10) for i in range(100))
    st, new = dm.interpret_reply(reply, "", limit=1000)
    assert st == "changed" and len(new) <= 1000 and "пункт 099" in new
    assert "1000" in dm.build_messages("К", "", "", ["e"], limit=1000)[0]["content"]


def test_dynamic_memory_marker_variants():
    """Запасной текстовый маркер НЕТ_ИЗМЕНЕНИЙ (если модель не держит JSON):
    первой строкой = «без изменений» (пояснение после него - не память);
    маркер среди текста памяти в неё не попадает. Свои правила (dyn_prompt)
    персонажа переживают round-trip."""
    import dynamic_memory as dm
    assert dm.interpret_reply("НЕТ_ИЗМЕНЕНИЙ.\nНо Ксана теперь замужем.", "- a") == ("same", "- a")
    assert dm.interpret_reply("No changes", "- a") == ("same", "- a")
    st, new = dm.interpret_reply("- a\n- b\nНЕТ_ИЗМЕНЕНИЙ", "- a")
    assert st == "changed" and "НЕТ_ИЗМЕНЕНИЙ" not in new and "- b" in new
    c = Character(name="К", dyn_enabled=True, dyn_prompt="Следи только за отношениями")
    assert Character.from_dict(c.to_dict()).dyn_prompt == "Следи только за отношениями"
    assert Character.from_dict({"id": "x"}).dyn_prompt == ""
    assert Character.from_dict({"id": "x", "dyn_prompt": 5}).dyn_prompt == "5"


def test_think_timeout_config():
    """Settings: think_timeout - секунды «размышляет» до перезапроса. Дефолт 60,
    пусто/мусор/bool/старый settings.json -> 60, 0 и меньше -> выкл, round-trip,
    в options для Ollama не идёт, поле есть в Settings."""
    assert InferenceConfig().think_seconds() == 60
    assert InferenceConfig.from_dict({}).think_seconds() == 60               # старый settings.json
    assert InferenceConfig.from_dict({"think_timeout": 45}).think_seconds() == 45
    assert InferenceConfig.from_dict({"think_timeout": 0}).think_seconds() == 0
    assert InferenceConfig.from_dict({"think_timeout": -5}).think_seconds() == 0
    for bad in ("x", True, None, [], {}):
        assert InferenceConfig.from_dict({"think_timeout": bad}).think_seconds() == 60, bad
    assert InferenceConfig(think_timeout=None).think_seconds() == 60         # пустое поле в UI
    c = InferenceConfig(think_timeout=30)
    assert InferenceConfig.from_dict(c.to_dict()).think_seconds() == 30
    assert "think_timeout" not in c.to_options()
    assert InferenceConfig.optimal().think_seconds() == 60
    assert any(f["attr"] == "think_timeout" and f["kind"] == "int" for f in INFERENCE_FIELDS)


def test_chat_stream_think_timeout_real_socket():
    """chat_stream(think_timeout): размышления идут НЕПРЕРЫВНО (stall_timeout тут
    молчит), но ответ не начинается дольше лимита -> OllamaThinkTimeoutError;
    ответ, начавшийся вовремя, лимитом не задевается (даже если потом идёт
    долго); inline <think> считается так же; think_timeout=0 - не следить."""
    import json as _json, time as _time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import ollama_client as oc

    mode = {"kind": "think_forever"}

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()

            def chunk(obj):
                b = (_json.dumps(obj) + "\n").encode()
                self.wfile.write(f"{len(b):x}\r\n".encode() + b + b"\r\n")
                self.wfile.flush()
            k = mode["kind"]
            try:
                if k == "think_forever":                  # непрерывные размышления без ответа
                    for _ in range(80):
                        chunk({"message": {"thinking": "hmm "}, "done": False})
                        _time.sleep(0.05)
                elif k == "inline_forever":               # то же, но <think> прямо в content
                    chunk({"message": {"content": "<think>"}, "done": False})
                    for _ in range(80):
                        chunk({"message": {"content": "hmm "}, "done": False})
                        _time.sleep(0.05)
                elif k == "think_then_answer":            # размышления вовремя, потом ответ
                    for _ in range(4):
                        chunk({"message": {"thinking": "hmm "}, "done": False})
                        _time.sleep(0.05)
                    chunk({"message": {"content": "ok"}, "done": False})
                elif k == "answer_long":                  # ответ пошёл сразу и идёт дольше лимита
                    chunk({"message": {"thinking": "t"}, "done": False})
                    chunk({"message": {"content": "a"}, "done": False})
                    for _ in range(30):
                        chunk({"message": {"content": "b"}, "done": False})
                        _time.sleep(0.05)
                chunk({"message": {"content": ""}, "done": True})
                self.wfile.write(b"0\r\n\r\n")
            except OSError:
                pass                                       # клиент оборвал - так и задумано

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    old_url = oc.OLLAMA_URL
    oc.OLLAMA_URL = f"http://127.0.0.1:{srv.server_address[1]}"
    msgs = [{"role": "user", "content": "x"}]
    try:
        # 1) бесконечные размышления -> ловим по лимиту, а не по концу потока (4 с)
        seen = []
        t0 = _time.time()
        try:
            list(oc.chat_stream("m", msgs, on_thinking=seen.append, stall_timeout=2.0, think_timeout=0.6))
            raise AssertionError("непрерывные размышления без ответа должны дать OllamaThinkTimeoutError")
        except oc.OllamaThinkTimeoutError as e:
            assert isinstance(e, OllamaError) and not isinstance(e, OllamaStallError)
            assert _time.time() - t0 < 2.5, "сорвалось не по лимиту размышлений"
        assert len(seen) >= 2                                   # размышления до обрыва дошли
        # без on_thinking лимит тоже работает
        try:
            list(oc.chat_stream("m", msgs, think_timeout=0.6))
            raise AssertionError("без on_thinking лимит тоже должен срабатывать")
        except oc.OllamaThinkTimeoutError:
            pass

        # 2) inline <think> в content
        mode["kind"] = "inline_forever"
        try:
            list(oc.chat_stream("m", msgs, on_thinking=lambda s: None, think_timeout=0.6))
            raise AssertionError("inline-размышления без ответа должны дать OllamaThinkTimeoutError")
        except oc.OllamaThinkTimeoutError:
            pass

        # 3) размышления уложились - лимит не мешает
        mode["kind"] = "think_then_answer"
        assert list(oc.chat_stream("m", msgs, on_thinking=lambda s: None, think_timeout=2.0)) == ["ok"]

        # 4) ответ начался вовремя и идёт дольше лимита - не задевается
        mode["kind"] = "answer_long"
        out = "".join(oc.chat_stream("m", msgs, on_thinking=lambda s: None, think_timeout=0.5))
        assert out.startswith("ab") and len(out) > 20

        # 5) 0 = не следить: дожидаемся конца потока
        mode["kind"] = "think_forever"
        list(oc.chat_stream("m", msgs, on_thinking=lambda s: None, think_timeout=0))
    finally:
        oc.OLLAMA_URL = old_url
        srv.shutdown()


def test_dynamic_memory_delta_mode():
    """Дельта-режим динамической памяти (быстрый): память с номерами пунктов в
    промпте, ответ - только изменения (новые пункты,
    remove по номерам). Полная перезапись - только у предела (choose_mode).
    Защита: нельзя удалить больше 30 % пунктов за раз, мусорные номера
    игнорируются, текст вместо JSON - fail (не замена всей памяти)."""
    import json as _json
    import dynamic_memory as dm
    assert dm.DYN_MIN_NEW == 2                                      # обновление вдвое реже
    assert set(dm.DYN_DELTA_SCHEMA["properties"]) == {"important_changes", *dm.SECTIONS, "remove"}
    assert dm.DYN_DELTA_SCHEMA["required"][0] == "important_changes"

    cur = dm.render({"relationships": ["Доверяет Виктору"], "key_events": [f"событие {i}" for i in range(9)]})
    # режим по заполненности
    assert dm.choose_mode(cur, 8000) == "delta" and dm.choose_mode("", 8000) == "delta"
    assert dm.choose_mode(cur, len(cur) + 10) == "full"             # почти у предела -> сжатие

    # нумерация: сквозная
    text, ids = dm.numbered_text(dm.parse_text(cur))
    assert "[1] Доверяет Виктору" in text and "[2] событие 0" in text
    assert len(ids) == 10 and ids[1] == ("relationships", 0) and ids[2] == ("key_events", 0)

    # промпт дельта-режима: номера в user, формат «ТОЛЬКО ИЗМЕНЕНИЯ» в system, меньше, чем full
    d = dm.build_messages("К", "В", cur, ["сводка"], mode="delta")
    f = dm.build_messages("К", "В", cur, ["сводка"], mode="full")
    assert "[2] событие 0" in d[1]["content"] and "ТОЛЬКО ИЗМЕНЕНИЯ" in d[0]["content"]
    assert "ПОЛНУЮ" in f[0]["content"] and "[2]" not in f[1]["content"]
    assert "до 4800 символов" in f[0]["content"] and "{goal}" not in f[0]["content"]   # 60 % предела
    assert 0 < dm.FULL_GOAL < dm.REWRITE_AT                          # после сжатия - снова быстрый режим
    assert len(d[1]["content"]) < len(f[1]["content"])             # компактнее JSON
    en = dm.build_messages("X", "Y", cur, ["e"], lang="en", mode="delta")
    assert "numbered items" in en[1]["content"] and "ONLY THE CHANGES" in en[0]["content"]

    def reply(**kw):
        o = {"important_changes": True, **{k: [] for k in dm.SECTIONS}, "remove": []}
        o.update(kw)
        return _json.dumps(o, ensure_ascii=False)

    # добавление + удаление по номерам
    st, new = dm.interpret_reply(reply(key_events=["Признание"], relationships=["Влюбилась"],
                                       remove=[2]), cur, mode="delta")
    assert st == "changed"
    assert "- Признание" in new and "- Влюбилась" in new and "- Доверяет Виктору" in new
    assert "- событие 0" not in new and "- событие 1" in new         # удалён пункт №2
    # no changes / ничего нового -> same
    assert dm.interpret_reply(reply(important_changes=False), cur, mode="delta") == ("same", cur)
    assert dm.interpret_reply(reply(key_events=["событие 3"]), cur, mode="delta") == ("same", cur)
    # защита от массового удаления и мусорных номеров
    st, new = dm.interpret_reply(reply(remove=list(range(1, 11))), cur, mode="delta")
    kept = dm.parse_text(new)
    left = sum(len(v) for v in kept.values()) if st == "changed" else 10
    assert left >= 7                                                 # не больше 30 % за раз
    st, new = dm.interpret_reply(reply(remove=[99, -1, "x", True, None, 3.5]), cur, mode="delta")
    assert st == "same"
    assert dm.interpret_reply(reply(remove=["[2]", "3"], key_events=["z"]), cur, mode="delta")[0] == "changed"
    # дельта пуста у пустой памяти -> первая запись
    st, new = dm.interpret_reply(reply(key_events=["первое"]), "", mode="delta")
    assert st == "changed" and new == "### Важные события и факты\n- первое"
    # текст вместо JSON в дельта-режиме НЕ заменяет всю память; сломанный JSON - fail
    assert dm.interpret_reply("- просто\n- список", cur, mode="delta") == ("fail", cur)
    assert dm.interpret_reply('{"important_changes": true, "key_events": [', cur, mode="delta") == ("fail", cur)
    assert dm.interpret_reply('{"foo": 1}', cur, mode="delta") == ("fail", cur)
    assert dm.interpret_reply("НЕТ_ИЗМЕНЕНИЙ", cur, mode="delta") == ("same", cur)
    # предел соблюдается и в дельта-режиме
    big = [f"пункт {i:03d} " + "слово " * 8 for i in range(80)]
    st, new = dm.interpret_reply(reply(key_events=big), "", limit=1000, mode="delta")
    assert st == "changed" and len(new) <= 1000
    # legacy «плоская» память мигрирует и в дельта-режиме
    st, new = dm.interpret_reply(reply(relationships=["Сблизились"]), "- старая запись", mode="delta")
    assert st == "changed" and "### Важные события и факты\n- старая запись" in new and "- Сблизились" in new


def test_strip_reasoning_on_think_retry():
    """strip_reasoning: на повторе после зависания в размышлениях из system-промпта
    убирается просьба рассуждать (REASONING_NUDGE, RU и EN), в конец добавляется
    «отвечай сразу»; вход не мутируется, повторный вызов идемпотентен, остальное
    содержимое и сообщения не затрагиваются. Нужен моделям без capability thinking,
    которым think=False слать нельзя."""
    import prompt_builder as pb
    body = "Ты играешь роль персонажа.\n\nНапоминание про язык"
    sysm = build_system_prompt(character=Character(name="К"), environment=Environment(),
                               scenario=Scenario(), mode="dialogue", reasoning_nudge=True)
    assert pb.REASONING_NUDGE in sysm                               # просьба реально была в промпте
    msgs = [{"role": "system", "content": pb.REASONING_NUDGE + "\n\n" + body},
            {"role": "user", "content": "привет"}]
    snapshot = [dict(m) for m in msgs]
    out = pb.strip_reasoning(msgs)
    assert msgs == snapshot                                          # исходник не тронут
    assert pb.REASONING_NUDGE not in out[0]["content"]
    assert body in out[0]["content"] and out[0]["content"].rstrip().endswith(pb.NO_THINK_DIRECTIVE)
    assert out[1] == msgs[1]
    assert pb.strip_reasoning(out)[0]["content"].count(pb.NO_THINK_DIRECTIVE) == 1   # идемпотентно
    en = pb.strip_reasoning([{"role": "system", "content": pb.REASONING_NUDGE_EN + "\n\nYou play a role."}])
    assert pb.REASONING_NUDGE_EN not in en[0]["content"]
    assert en[0]["content"].rstrip().endswith(pb.NO_THINK_DIRECTIVE_EN) and "You play a role." in en[0]["content"]
    # промпт, где просьбы не было, только получает директиву; пустой вход не падает
    plain = pb.strip_reasoning([{"role": "system", "content": body}])
    assert body in plain[0]["content"] and pb.NO_THINK_DIRECTIVE in plain[0]["content"]
    assert pb.strip_reasoning([]) == [] and pb.strip_reasoning(None) == []


def test_group_chat_logic():
    """group_chat: состав сцены, лимит реплик, стенограмма и директива «чей ход»,
    схема ответа с адресатом (enum), разбор ответа (в т.ч. оборванного), планировщик
    «кто говорит дальше» (после героя / после персонажа / старт автодиалога)."""
    import group_chat as g
    # состав
    assert g.roster_error("Виктар", ["Ксана", "Лайрис"]) == ""
    assert g.roster_error("Виктар", ["Ксана", "Лайрис", "Мира"]) == ""
    assert g.roster_error("Виктар", ["", "Лайрис"]) == "missing" and g.roster_error("В", ["К", " "]) == "missing"
    assert g.roster_error("В", ["К"]) == "missing" and g.roster_error("В", ["К", "Л", ""]) == "missing"
    assert g.roster_error("В", ["Ксана", " ксана "]) == "same_char"
    assert g.roster_error("В", ["Ксана", "Лайрис", "лайрис"]) == "same_char"
    assert g.roster_error("Ксана", ["ксана", "Лайрис"]) == "name_clash"
    assert g.roster_error("Мира", ["Ксана", "Лайрис", "Мира"]) == "name_clash"
    assert g.roster_error("", ["Ксана", "Лайрис"]) == ""               # имя героя не задано - не конфликт
    # лимит реплик автодиалога
    assert g.clamp_turns(20) == 20 and g.clamp_turns("7") == 7 and g.clamp_turns(" 5 ") == 5
    for bad in ("", "x", None, True, [], {}):
        assert g.clamp_turns(bad) == g.AUTO_TURNS_DEFAULT, bad
    assert g.clamp_turns(0) == 1 and g.clamp_turns(-9) == 1 and g.clamp_turns(10**6) == 200

    # стенограмма и директива
    ents = [{"role": "user", "content": "*кивает*\nПривет", "speaker": "Виктар", "to": "Ксана"},
            {"role": "assistant", "content": "*улыбается*\nЗдравствуй", "speaker": "Ксана", "to": ""}]
    assert g.label(ents[0]) == "Виктар → Ксана"
    assert g.label(ents[1]) == "Ксана → все"                        # адресат виден ВСЕГДА
    assert g.label(ents[1], lang="en") == "Ксана → all" and g.label({"speaker": "К"}) == "К → все"
    assert g.label({"content": "x"}, "Fallback") == "Fallback"      # старый формат - без стрелки
    tr = g.transcript(ents)
    assert tr.splitlines() == ["Виктар → Ксана: *кивает* Привет", "Ксана → все: *улыбается* Здравствуй"]
    assert "пока никто" in g.transcript([]) and "nobody" in g.transcript([], "en")
    um = g.build_user_message(ents[:1], "Ксана", "Виктар")
    assert um.rstrip().endswith("отреагируй на неё.") and "Теперь ход: Ксана" in um
    assert um.index("Виктар → Ксана") < um.index("Теперь ход")
    assert "Сцена только начинается" in g.build_user_message([], "Ксана", "Виктар")
    assert "не ответил и молчит" in g.build_user_message(ents, "Лайрис", "Виктар", hero_skipped=True)
    assert "адресована тебе" not in g.build_user_message(ents, "Лайрис", "Виктар")   # адресат - не Лайрис
    en = g.build_user_message(ents[:1], "Ксана", "Виктар", "en")
    assert "Now it is Ксана's turn" in en and "addressed to you" in en

    # схема и разбор
    sch = g.group_schema(["Виктар", "Лайрис"])
    assert list(sch["properties"]) == [g.TO_KEY, "action", "speech"] and sch["required"] == [g.TO_KEY, "action", "speech"]
    assert sch["properties"][g.TO_KEY]["enum"] == ["Виктар", "Лайрис", "все"]
    assert g.group_schema(["V"], "en")["properties"][g.TO_KEY]["enum"] == ["V", "all"]
    others = ["Виктар", "Лайрис"]
    assert g.normalize_to("лайрис", others) == "Лайрис" and g.normalize_to("ВСЕ", others) == ""
    assert g.normalize_to("All", others) == "" and g.normalize_to("Кто-то", others) == "" and g.normalize_to(None, others) == ""
    assert g.parse_reply('{"to": "виктар", "action": "кивает", "speech": "Привет"}', others) == ("Виктар", "кивает", "Привет")
    assert g.parse_reply('{"to": "Лайрис", "action": "a", "speech": "обор', others) == ("Лайрис", "a", "обор…")   # оборванный: недописано -> «…»
    assert g.parse_reply("просто текст", others) == ("", "", "просто текст")
    assert g.parse_reply('```json\n{"to": "все", "action": "", "speech": "x"}\n```', others) == ("", "", "x")
    assert g.parse_reply('{"to": 5, "action": ["a"], "speech": null}', others) == ("", "", "")
    assert g.parse_reply("", others) == ("", "", "") and g.parse_reply(None, others) == ("", "", "")

    # планировщик
    a, b, h = "Ксана", "Лайрис", "Виктар"
    two = [a, b]
    assert g.by_silence(two, []) == [a, b]                               # никто не говорил - по порядку
    assert g.by_silence(two, [{"speaker": a}, {"speaker": h}]) == [b, a]
    both = [{"speaker": b}, {"speaker": a}, {"speaker": h}]
    assert g.after_hero(a, two, both) == [a] and g.after_hero("лайрис", two, both) == [b]
    assert g.after_hero("", two, both) == [b, a]                         # «Всем»: давнее говорившая первой
    assert g.after_hero("кто-то", two, []) == [a, b]
    assert g.after_char(a, b, two, h, []) == ("char", b)                 # адресована другой - отвечает она
    assert g.after_char(a, h, two, h, []) == ("hero", h)                 # герою - ждём героя
    assert g.after_char(a, "", two, h, []) == ("char", b)                # «все» - отвечает другой
    assert g.after_char(a, h, two, h, [b]) == ("char", b)                # очередь обязательных ответов важнее
    # один говорящий (второй заглушён): отвечает только он, другому отвечать некому
    assert g.after_hero("", [b], both) == [b] and g.after_hero(a, [b], []) == [b]
    assert g.after_char(b, h, [b], h, []) == ("hero", h)                 # обратилась к герою - ждём
    assert g.after_char(b, "", [b], h, []) == ("stop", "")               # ко «всем» - цепочка кончилась
    assert g.after_char(b, a, [b], h, []) == ("stop", "")
    assert g.pick_start(two, h, []) == (a, False)
    assert g.pick_start(two, h, [{"speaker": h, "to": b}]) == (b, False)
    assert g.pick_start(two, h, [{"speaker": h, "to": ""}, {"speaker": a}]) == (b, False)
    assert g.pick_start(two, h, [{"speaker": a, "to": h}]) == (b, True)  # к герою обратились, он промолчал
    assert g.pick_start(two, h, [{"speaker": b, "to": a}]) == (a, False)
    assert g.overlooked(b, a, two, [{"speaker": x} for x in (a, b) * 9]) == ""   # вдвоём забыть некого


def test_group_three_characters_planner():
    """Третий персонаж «Группы»: очередь на троих - адресату слово сразу, «всем» -
    дольше всех молчащему; двое не могут вытеснить третьего из сцены."""
    import group_chat as g
    a, b, c, h = "Ксана", "Лайрис", "Мира", "Виктар"
    tri = [a, b, c]
    sp = lambda *names: [{"speaker": n} for n in names]
    assert g.after_hero("", tri, sp(c, a, h)) == [b, c, a]               # молчавшая - первой
    assert g.after_hero("мира", tri, []) == [c]
    assert g.after_char(a, c, tri, h, [], sp(b, a)) == ("char", c)       # адресату
    assert g.after_char(a, "", tri, h, [], sp(c, b, a)) == ("char", c)   # «всем» - дольше молчащей
    assert g.after_char(b, "", tri, h, [c, a], sp(b)) == ("char", c)     # очередь после «Всем» героя
    assert g.after_char(a, h, tri, h, [], sp(a)) == ("hero", h)
    assert g.after_char(a, h, tri, h, [], sp(c, b, a), hero_muted=True) == ("char", c)
    # один из троих заглушён: остаются двое, автодиалог живёт
    assert g.after_char(a, c, [a, b], h, [], sp(c, b, a)) == ("char", b)
    assert g.pick_start(tri, h, sp(a, b)) == (c, False)
    assert g.pick_start(tri, h, [{"speaker": a, "to": h}]) == (b, True)
    assert g.pick_start(tri, h, [{"speaker": a, "to": c}]) == (c, False)
    # «забытая» третья
    assert g.overlooked(b, a, tri, sp(c, a, b, a)) == ""                 # молчит 3 реплики - рано
    assert g.overlooked(b, a, tri, sp(c, a, h, b, a, b, a)) == c         # 4 реплики персонажей (герой не в счёт)
    assert g.overlooked(c, a, tri, sp(b, a, c, a, c, a)) == b
    # весь автодиалог, где двое говорят только друг с другом
    hist, queue, spk, said = [], [], a, []
    for _ in range(20):
        said.append(spk)
        to = {a: b, b: a, c: a}[spk]
        hist.append({"speaker": spk, "to": to})
        _k, who = g.after_char(spk, to, tri, h, queue, hist)
        if queue and g.same(queue[0], who):
            queue.pop(0)
        else:
            silent = g.overlooked(who, spk, tri, hist)
            if silent:
                queue, who = [who], silent
        spk = who
    assert said.count(c) >= 3 and all(x != y for x, y in zip(said, said[1:])), said


def test_third_character_block():
    """Слот третьего персонажа: та же форма и хранилище, что у первых двух,
    примеров нет, подписи на обоих языках; мьют третьего переживает сессию."""
    import i18n
    from blocks import CHAR_BLOCKS
    from sessions import normalize_snapshot
    assert CHAR_BLOCKS == ("character", "character2", "character3")
    assert [b for b in BLOCK_ORDER if b in CHAR_BLOCKS] == list(CHAR_BLOCKS)
    s1, s3 = BLOCK_SPECS["character"], BLOCK_SPECS["character3"]
    assert s3["upsert"] == s1["upsert"] and s3["fields"] == s1["fields"] and "seed" not in s3
    old = i18n.get_lang()
    try:
        for lg in ("ru", "en"):
            i18n.set_lang(lg)
            assert i18n.field_labels("character3") == i18n.field_labels("character")
            titles = [i18n.block_title(b) for b in CHAR_BLOCKS]
            assert len(set(titles)) == 3 and i18n.t("lbl_character3")
    finally:
        i18n.set_lang(old)
    assert normalize_snapshot({"group": {"muted": ["character3"]}})["group"]["muted"] == ["character3"]


def test_emotions_logic():
    """Эмотикон по эмоции реплики (emotions.py): запрос и схема на двух языках,
    разбор ответа, параметры без перезагрузки модели, выбор картинки по подписям,
    хранение подписей в карточке и галочки в настройках."""
    import emotions as e
    assert len(e.EMOTIONS) == 10 and len(set(e.labels("ru"))) == len(set(e.labels("en"))) == 10
    assert e.schema("ru")["properties"]["emotion"]["enum"] == e.labels("ru")
    m = e.build_messages("*хмурится*\nУйди.", "Привет", "ru")
    assert [x["role"] for x in m] == ["system", "user"] and "злость" in m[0]["content"]
    assert m[1]["content"].index("Привет") < m[1]["content"].index("Уйди.")
    assert "Собеседник" not in e.build_messages("Уйди.")[1]["content"]
    assert "anger" in e.build_messages("Go.", "Hi", "en")[0]["content"]
    assert len(e.build_messages("а" * 9999, "б" * 9999)[1]["content"]) < 3500
    # размер контекста - как у реплики (иначе Ollama перезагрузит модель)
    assert e.options({"num_ctx": 16384, "temperature": 1.5, "stop": ["x"], "num_gpu": None}) == {
        "num_ctx": 16384, "temperature": 0, "num_predict": e.MAX_TOKENS}
    assert e.options(None) == {"temperature": 0, "num_predict": e.MAX_TOKENS}
    assert e.parse('{"emotion": "злость"}') == "anger" == e.parse('{"emotion": "Anger"}')
    assert e.parse("Грусть.") == "sadness"
    for bad in (None, "", "{", "[]", '{"emotion": 5}', '{"emotion": "голод"}', "?", 7):
        assert e.parse(bad) == "", bad
    # выбор картинки
    f = ["a", "b", "c", "d", "e"]
    tg = {"a": "anger", "c": "anger", "d": "joy"}
    assert e.pick(f, tg, "joy", 0) == 3
    assert e.pick(f, tg, "anger", 0) == 2 and e.pick(f, tg, "anger", 2) == 0     # две злых - чередуются
    assert e.pick(f, tg, "fear", 0) == 1 and e.pick(f, tg, "fear", 1) == 4       # нет такой - неподписанные
    assert e.pick(["a", "d"], tg, "fear", 1) == 1                                # и их нет - прежняя
    assert e.pick(f, tg, "", 3) == 3 and e.pick([], tg, "joy", 5) == 0 and e.pick(f, None, "joy", 4) == 0
    # карточка
    c = Character(name="К", emotes=["a", "b"], emote_tags={"a": "joy"})
    assert Character.from_dict(c.to_dict()).emote_tags == {"a": "joy"}
    assert Character.from_dict({"id": "x"}).emote_tags == {}
    assert Character.from_dict({"id": "x", "emote_tags": {"a": "голод", "b": 3, "c": "fear", "": "joy"}}
                               ).emote_tags == {"c": "fear"}
    assert Character.from_dict({"id": "x", "emote_tags": ["a"]}).emote_tags == {}
    # настройка
    assert InferenceConfig().emote_emotions is True and InferenceConfig.from_dict({}).emote_emotions is True
    off = InferenceConfig.from_dict(InferenceConfig(emote_emotions=False).to_dict())
    assert off.emote_emotions is False and "emote_emotions" not in off.to_options()


def test_group_system_prompt_and_digest_labels():
    """build_group_system_prompt: ОДИН общий prompt для всех говорящих (обе
    карточки, память каждого, сцена, правила «видимое/слышимое», формат JSON с
    адресатом), герой - молчаливый наблюдатель (или его нет); RU/EN. _convo
    подписывает реплики группы именами участников (память диалога)."""
    import prompt_builder as pb
    a = Character(name="Ксана", personality="стервозная", dyn_enabled=True, dyn_memory="### Важные события\n- поцелуй")
    b = Character(name="Лайрис", personality="надменная", dyn_enabled=True, dyn_readonly=True,
                  dyn_memory="### Важные события\n- старый долг")
    off = Character(name="Тень", dyn_enabled=False, dyn_memory="- секрет")
    hero = Protagonist(name="Виктар", biography="наёмник")
    sp = pb.build_group_system_prompt([a, b], hero, Environment(location="бар"), Scenario(base_scenario="вечер"),
                                      SystemConfig(content="Правила"), "доп", "ru")
    for need in ("Ксана / Лайрис", "Виктар", "молчаливый наблюдатель", "Правила", "поцелуй", "старый долг",
                 "стервозная", "надменная", "наёмник", "бар", "вечер", "доп", '"To"', '"action"', '"speech"',
                 "НЕ знает чужих мыслей", "без мыслей и чувств"):
        assert need in sp, need
    assert sp.startswith("Правила")                                     # конфиг-промпт - первым
    sp_off = pb.build_group_system_prompt([off, b], None, lang="ru")
    assert "секрет" not in sp_off and "молчаливый наблюдатель" not in sp_off      # выкл память / нет героя
    sp_en = pb.build_group_system_prompt([a, b], hero, lang="en")
    assert "silent observer" in sp_en and "Answer" not in sp_en[:0] and "reply format is JSON" in sp_en
    # режим «Диалог» не затронут
    assert "Ты ведёшь групповую сцену" not in build_system_prompt(
        character=a, environment=Environment(), scenario=Scenario(), mode="dialogue")
    # память диалога: подписи по именам
    convo = pb._convo([{"role": "user", "content": "*кивает*", "speaker": "Виктар", "to": "Ксана"},
                       {"role": "assistant", "content": "привет", "speaker": "Ксана", "to": ""},
                       {"role": "user", "content": "старый формат"}], False)
    assert convo.splitlines() == ["Виктар → Ксана: *кивает*", "Ксана: привет", "Пользователь: старый формат"]


def test_dyn_three_states_and_second_character_block():
    """Три состояния динамической памяти (выкл / чтение / чтение+обновление) -
    поля персонажа и round-trip; «чтение» идёт в промпт, но не обновляется.
    Блок «Второй персонаж»: те же поля/хранилище, что у «Персонажа», без своих
    стартовых примеров; EN-подписи полей берутся у «Персонажа»; сессия
    «Группы» (speaker/to, очереди сводок по персонажам, режим) не теряется."""
    import dynamic_memory as dm
    import i18n
    c = Character(name="К")
    assert dm.dyn_state(c) == "off" and dm.dyn_state(None) == "off"
    for state in dm.STATES:
        dm.set_state(c, state)
        assert dm.dyn_state(c) == state
        back = Character.from_dict(c.to_dict())
        assert dm.dyn_state(back) == state
    dm.set_state(c, "read")
    assert c.dyn_enabled is True and c.dyn_readonly is True
    dm.set_state(c, "bogus")
    assert dm.dyn_state(c) == "off"
    assert Character.from_dict({"id": "x", "dyn_enabled": True}).dyn_readonly is False      # старые записи = обновление
    assert Character.from_dict({"id": "x", "dyn_enabled": True, "dyn_readonly": "yes"}).dyn_readonly is False
    c.dyn_memory = "- помнит"
    dm.set_state(c, "read")
    assert "помнит" in build_system_prompt(character=c, environment=Environment(), scenario=Scenario(), mode="dialogue")

    # блок второго персонажа
    assert "character2" in BLOCK_ORDER
    s1, s2 = BLOCK_SPECS["character"], BLOCK_SPECS["character2"]
    assert s2["model"] is s1["model"] and s2["load"] == s1["load"] and s2["upsert"] == s1["upsert"]
    assert s2["fields"] == s1["fields"] and s2["photo"] and s2["dynamic_memory"]
    assert "seed" not in s2 and "seed_en" not in s2 and s2["title"] != s1["title"]
    old = i18n.get_lang()
    try:
        i18n.set_lang("en")
        assert i18n.field_labels("character2") == i18n.field_labels("character")
        assert i18n.block_title("character2") == "Second character"
    finally:
        i18n.set_lang(old)

    # сессия «Группы»
    from sessions import normalize_snapshot
    n = normalize_snapshot({
        "mode": "group",
        "history": [{"role": "user", "content": "привет", "speaker": "Виктар", "to": "Ксана"},
                    {"role": "assistant", "content": "здравствуй", "speaker": "Ксана", "to": 5, "x": 1}],
        "dyn_q": {"id1": ["a", 5, "b"], "id2": "bad", 7: ["x"]},
        "group": {"turns": 12, "to": "Ксана", "evil": 1}})
    assert n["mode"] == "group"
    assert n["history"][0] == {"role": "user", "content": "привет", "speaker": "Виктар", "to": "Ксана"}
    assert n["history"][1] == {"role": "assistant", "content": "здравствуй", "speaker": "Ксана"}   # to не строка - отброшено
    assert n["dyn_q"] == {"id1": ["a", "b"]} and n["group"] == {"turns": 12, "to": "Ксана", "muted": []}
    n2 = normalize_snapshot({"group": {"muted": ["character2", 5, None], "turns": 3}})
    assert n2["group"]["muted"] == ["character2"]                    # мьют переживает сессию, мусор отброшен
    assert normalize_snapshot({"mode": "xxx"})["mode"] == "dialogue"
    assert InferenceConfig().group_turns == 20 and InferenceConfig.from_dict({"group_turns": "x"}).group_turns == 20
    assert InferenceConfig.from_dict({"group_turns": 7}).group_turns == 7
    assert InferenceConfig.from_dict({"group_turns": 10**6}).group_turns == 200
    assert "group_turns" not in InferenceConfig(group_turns=5).to_options()


def test_group_reply_limits_and_solo_schema():
    """Режим «Группа»: реплика не может быть «стеной текста» - дословные повторы
    предложений схлопываются, речь/действие режутся по границе предложения до
    лимита, на запрос реплики ставится потолок токенов. При заглушённом персонаже
    адресат ответа ТОЛЬКО герой (в enum нет «все»), а в промпте сказано, что
    других персонажей в сцене нет."""
    import group_chat as g
    import prompt_builder as pb
    wall = "Да, Хозяин! Всегда Ваша, сэр! " * 60
    assert g.dedupe_sentences(wall) == "Да, Хозяин! Всегда Ваша, сэр!"
    uniq = "Первое предложение. Второе предложение.\nТретье предложение."
    assert g.dedupe_sentences(uniq) == uniq                         # нет повторов - не трогаем (в т.ч. переводы строк)
    assert g.dedupe_sentences("") == "" and g.dedupe_sentences(None) == ""
    long_text = " ".join(f"Предложение номер {i} с уникальным текстом." for i in range(200))
    cut = g.cut_text(long_text, 300)
    assert len(cut) <= 300 and cut.endswith(".")                    # по границе предложения
    assert g.cut_text("короткий", 300) == "короткий"
    nospace = g.cut_text("а" * 1000, 100)
    assert len(nospace) <= 101 and nospace.endswith("…")
    a, sp = g.tidy_reply("кланяется. " * 100 + "конец", wall + long_text)
    assert len(a) <= g.MAX_ACTION_CHARS and len(sp) <= g.MAX_SPEECH_CHARS and sp.startswith("Да, Хозяин!")
    assert g.tidy_reply("жест", "Привет!") == ("жест", "Привет!")
    assert g.MAX_TOKENS == 600 and g.STREAM_CHAR_GUARD > g.MAX_SPEECH_CHARS + g.MAX_ACTION_CHARS
    # схема при мьюте: только герой, без «все»
    assert g.group_schema(["Виктар"], allow_all=False)["properties"][g.TO_KEY]["enum"] == ["Виктар"]
    assert g.group_schema(["Виктар", "Лайрис"])["properties"][g.TO_KEY]["enum"] == ["Виктар", "Лайрис", "все"]
    # оборванный ответ-«стена» после обрыва стрима разбирается и подрезается
    part = '{"to": "Виктар", "action": "кланяется", "speech": "' + "Да, Хозяин! Всегда Ваша, сэр! " * 50
    to, act, speech = g.parse_reply(part, ["Виктар"])
    assert to == "Виктар" and act == "кланяется" and g.tidy_reply(act, speech)[1] == "Да, Хозяин! Всегда Ваша, сэр!"
    # промпт: короткие реплики; один персонаж - «обращайся только к герою»
    one = pb.build_group_system_prompt([Character(name="Шелти")], Protagonist(name="Виктар"), lang="ru")
    two = pb.build_group_system_prompt([Character(name="Шелти"), Character(name="Лайрис")],
                                       Protagonist(name="Виктар"), lang="ru")
    assert "обращайся только к герою" in one and "обращайся только к герою" not in two
    assert "Реплики РАЗНОЙ длины" in two and "ВСЕГДА указывай его имя" in two
    assert "VARY in length" in pb.build_group_system_prompt(
        [Character(name="S"), Character(name="L")], Protagonist(name="V"), lang="en")
    assert "only to the protagonist" in pb.build_group_system_prompt(
        [Character(name="S")], Protagonist(name="V"), lang="en")


def test_group_reply_length():
    """«Группа»: длина реплики случайная на каждый ход (короткая/средняя/
    развёрнутая), после короткой реплики чаще короткий ответ, одна и та же
    «простыня» от одного голоса два раза подряд не выпадает; класс длины
    уходит в конец запроса и задаёт потолки речи и num_predict."""
    import random
    import group_chat as g
    rng = random.Random(1)
    long_line = {"role": "assistant", "speaker": "Шелти", "to": "",
                 "content": "*стоит*\n" + "Длинная фраза с уникальным текстом номер. " * 30}
    short_line = {"role": "user", "speaker": "Виктар", "to": "", "content": "Ну?"}
    # пустая сцена: встречаются все три класса, средний потолок примерно вдвое ниже прежних 900
    picks = [g.pick_length([], "Шелти", rng) for _ in range(2000)]
    assert set(picks) == set(g.LENGTHS)
    avg = sum(g.length_limits(p)[0] for p in picks) / len(picks)
    assert 280 < avg < 400, avg            # ~340: втрое короче прежних 900
    # после короткой реплики короткий ответ - самый частый
    after_short = [g.pick_length([short_line], "Лайрис", rng) for _ in range(2000)]
    assert after_short.count("short") > after_short.count("medium") > after_short.count("long")
    # Шелти только что выдала «простыню» - длинной снова не будет (у Лайрис - может)
    hist = [long_line, {"role": "assistant", "speaker": "Лайрис", "to": "", "content": "Ага. " * 60}]
    assert "long" not in {g.pick_length(hist, "Шелти", rng) for _ in range(500)}
    assert "long" in {g.pick_length([long_line], "Лайрис", rng) for _ in range(500)}
    # потолки
    assert g.length_limits("short")[0] < g.length_limits("medium")[0] < g.length_limits("long")[0]
    assert g.length_limits("long")[0] == g.MAX_SPEECH_CHARS <= 550
    assert g.length_limits("???") == g.length_limits("long")             # неизвестный - как развёрнутая
    assert all(np <= g.MAX_TOKENS for _c, np in g.LENGTHS.values())
    # указание в конце запроса (RU/EN), без класса - как раньше
    um = g.build_user_message([short_line], "Шелти", "Виктар", length="short")
    assert um.rstrip().endswith("отвечай ещё короче.") and "КОРОТКАЯ" in um
    assert um.index("Теперь ход") < um.index("КОРОТКАЯ")
    assert "LONGER" in g.build_user_message([], "S", "V", "en", length="long")
    assert "Длина этой реплики" not in g.build_user_message([short_line], "Шелти", "Виктар")
    # подрезка речи по классу: не длиннее потолка, но и не больше общего максимума
    text = " ".join(f"Предложение {i} с уникальным текстом." for i in range(80))
    assert len(g.tidy_reply("", text, 300)[1]) <= 300
    assert len(g.tidy_reply("", text * 3, 5000)[1]) <= g.HARD_SPEECH_CHARS
    assert len(g.tidy_reply("", text, 0)[1]) <= g.MAX_SPEECH_CHARS


def test_group_reply_len_slider():
    """«Группа»: ползунок «Средняя длина реплики» (150..900, по умолчанию 340).
    Все потолки (речь, действие, num_predict) и число предложений в задании
    хода масштабируются от него; средний потолок речи ~ значению ползунка;
    значение хранится в settings.json и чистится от мусора."""
    import random
    import group_chat as g
    from models import InferenceConfig
    assert g.clamp_reply_len(None) == g.clamp_reply_len("x") == g.clamp_reply_len(True) == 340
    assert g.clamp_reply_len(10) == 150 and g.clamp_reply_len(10**6) == 900
    assert g.clamp_reply_len("600") == 600 and g.clamp_reply_len(455.6) == 456
    # по умолчанию - прежняя таблица
    assert {k: g.length_limits(k, 340) for k in g.LENGTHS} == g.LENGTHS
    assert g.LENGTHS["short"][0] == 200 and g.LENGTHS["long"][0] == 550
    rng = random.Random(3)
    for avg in (150, 340, 600, 900):
        caps = [g.length_limits(k, avg)[0] for k in ("short", "medium", "long")]
        assert caps == sorted(caps)
        picks = [g.pick_length([], "A", rng, avg=avg) for _ in range(3000)]
        mean = sum(g.length_limits(p, avg)[0] for p in picks) / len(picks)
        assert abs(mean - avg) < avg * 0.12, (avg, mean)            # средний потолок ~ ползунку
    # больше ползунок - больше всё
    lo, hi = g.length_limits("medium", 200), g.length_limits("medium", 800)
    assert lo[0] < hi[0] and lo[1] < hi[1]
    assert g.action_limit(150) == 150 and g.action_limit(900) == 700
    assert g.action_limit(340) < g.action_limit(600)
    # задание хода: число предложений растёт с ползунком, падежи
    assert "не больше 1 предложения" in g.length_text("short", "ru", 150)
    assert "не больше 6 предложений" in g.length_text("long", "ru", 340)
    assert "не больше 15 предложений" in g.length_text("long", "ru", 900)
    assert "no more than 1 sentence " in g.length_text("short", "en", 150)
    um = g.build_user_message([], "A", "B", length="long", avg=900)
    assert "не больше 15 предложений" in um
    # «простыня» подряд - порог тоже от ползунка: 600 символов длинно при 340, но не при 900
    line = {"speaker": "A", "content": "Фраза номер с уникальным текстом. " * 18}   # ~600
    assert "long" not in {g.pick_length([line], "A", rng, avg=340) for _ in range(400)}
    assert "long" in {g.pick_length([line], "A", rng, avg=900) for _ in range(400)}
    # подрезка действия по ползунку
    act = " ".join(f"Жест {i} персонажа." for i in range(100))
    assert len(g.tidy_reply(act, "", 300, g.action_limit(150))[0]) <= 150
    assert len(g.tidy_reply(act, "", 300, g.action_limit(900))[0]) <= 700
    # settings.json
    assert InferenceConfig().group_reply_len == 340
    assert InferenceConfig.from_dict({}).group_reply_len == 340            # старый settings.json
    assert InferenceConfig.from_dict({"group_reply_len": 600}).group_reply_len == 600
    assert InferenceConfig.from_dict({"group_reply_len": "мусор"}).group_reply_len == 340
    assert InferenceConfig.from_dict({"group_reply_len": 5}).group_reply_len == 150
    assert "group_reply_len" not in InferenceConfig(group_reply_len=500).to_options()


def test_group_foreign_lines_and_truncation():
    """«Группа»: модель пишет в speech «сценарий» с подписанными репликами
    других (`Собака: «Да, Хозяин!» — Шелти`) - режем до этого места; обычные
    цитаты/обращения не трогаем. Ответ оборван лимитом - недописанное
    предложение убирается. В задании хода - запрет писать чужие реплики."""
    import group_chat as g
    names = ["Лайрис", "Виктар Велес", "Шелти"]
    s = ("Шелти, ты получишь право наказать меня. Это ясно для тебя, собачка?. "
         "Собака: «Да, Хозяин!» — Шелти. Я не доверяю её подчинению. "
         "Собака: «Я выполняю приказы!» — Лайрис. Теперь, если ты сможешь.")
    assert g.cut_foreign_lines(s, names) == (
        "Шелти, ты получишь право наказать меня. Это ясно для тебя, собачка?.", True)
    assert g.cut_foreign_lines("Слушай. Шелти: «Я тут» и всё.", names) == ("Слушай.", True)
    assert g.cut_foreign_lines("Шелти, ты слышишь? Виктар Велес: «Стоять!»", names) == (
        "Шелти, ты слышишь?", True)
    assert g.cut_foreign_lines("Ну. Виктар → Шелти: стой.", names) == ("Ну.", True)
    for keep in ("Повторяй: «Да, Хозяин». Громче!",        # приказ с цитатой - не подпись
                 "Он сказал: «Иди» — и ушёл.",              # после тире - не имя
                 "Шелти, иди сюда. Виктар ждёт.",            # обращения по имени
                 "Ты — Шелти, а я нет.",
                 "«Да, Хозяин!» — Шелти.",                  # иначе пришлось бы стереть всё
                 ""):
        assert g.cut_foreign_lines(keep, names) == (keep, False), keep
    # недописанный хвост
    assert g.drop_unfinished_tail("Боль будет сильнее. Крик") == "Боль будет сильнее."
    assert g.drop_unfinished_tail("Он сказал «Иди.» потом") == "Он сказал «Иди.»"
    assert g.drop_unfinished_tail("Ну давай") == "Ну давай…"
    assert g.drop_unfinished_tail("Всё сказано!") == "Всё сказано!"
    # только для ОБОРВАННОГО JSON; целый ответ без точки в конце не трогаем
    assert g.parse_reply('{"to": "все", "action": "a", "speech": "Раз. Два три. Крик',
                         ["Шелти"]) == ("", "a", "Раз. Два три.")
    assert g.parse_reply('{"to": "все", "action": "a", "speech": "Раз. Крик"}',
                         ["Шелти"]) == ("", "a", "Раз. Крик")
    assert g.parse_reply('{"to": "Шелти", "action": "встаёт. Поднима',
                         ["Шелти"]) == ("Шелти", "встаёт.", "")
    # запрет в задании хода (RU/EN)
    assert "никаких чужих реплик" in g.build_user_message([], "Лайрис", "Виктар")
    assert "no lines or quotes of others" in g.build_user_message([], "L", "V", "en")


def test_group_addressee_key_and_guess():
    """«Группа»: Ollama выдаёт поля схемы ПО АЛФАВИТУ - ключ адресата "To"
    (заглавная) идёт раньше action/speech и не теряется при обрыве ответа.
    Адресата нет / «все» - угадываем по обращению в тексте, иначе (поля не
    было) - отвечают последнему говорившему."""
    import json
    import group_chat as g
    sch = g.group_schema(["Виктар", "Лайрис"])
    assert sorted(sch["properties"])[0] == g.TO_KEY == "To"          # первый по алфавиту (байтам)
    assert sch["required"][0] == g.TO_KEY
    others = ["Виктар Велес", "Лайрис"]
    # новый ключ и старый - оба понимаются, в т.ч. в оборванном JSON
    assert g.parse_reply(json.dumps({"To": "Лайрис", "action": "a", "speech": "b"}), others)[0] == "Лайрис"
    assert g.parse_reply('{"to": "Лайрис", "action": "a", "speech": "b"}', others)[0] == "Лайрис"
    assert g.parse_reply('{"To": "Виктар Велес", "action": "кив', others) == ("Виктар Велес", "кив…", "")
    # has_to: было ли поле адресата
    assert g.has_to('{"To": "все", "action": ""}') and g.has_to('{"to": "X"}')
    assert not g.has_to('{"action": "a", "speech": "b') and not g.has_to('{"To": ""}')
    hist = [{"speaker": "Виктар Велес", "to": "Шелти", "content": "x"},
            {"speaker": "Лайрис", "to": "", "content": "y"}]
    # обращение по имени (самое раннее), в т.ч. по первому слову имени
    assert g.guess_to("Лайрис, ты знаешь, что Хозяин требует?", others, hist) == "Лайрис"
    assert g.guess_to("Ты слышишь, Виктар? А Лайрис молчит.", others, hist) == "Виктар Велес"
    assert g.guess_to("Хорошо, Лайрис! И ты, Виктар!", others, hist) == "Лайрис"
    # имя без обращения - не адресат; поля не было - последнему говорившему
    assert g.guess_to("Я знаю, что Виктар не обманывает.", others, hist) == "Лайрис"
    assert g.guess_to("Я знаю, что Виктар не обманывает.", others, hist, use_last=False) == ""
    assert g.guess_to("Да.", ["Виктар Велес"], hist[:1]) == "Виктар Велес"   # мьют: последним говорил герой
    assert g.guess_to("Да.", ["Виктар Велес"], hist) == ""   # (героя при мьюте подставляет gui)
    assert g.guess_to("Да.", others, []) == ""
    assert g.guess_to("Да.", others, [{"speaker": "Шелти"}]) == ""         # последним говорил не из others


def test_stall_timeout_config():
    """Settings: stall_timeout - секунды тишины модели до перезапроса.
    Дефолт 30, пустое поле/мусор/старый settings.json без ключа -> 30, 0 -> выкл,
    round-trip, и в payload["options"] для Ollama НЕ попадает (это поведение
    самого приложения)."""
    assert InferenceConfig().stall_seconds() == 30
    assert InferenceConfig.from_dict({}).stall_timeout == 30          # старый settings.json
    assert InferenceConfig.from_dict({"stall_timeout": 45}).stall_seconds() == 45
    assert InferenceConfig.from_dict({"stall_timeout": 0}).stall_seconds() == 0
    assert InferenceConfig.from_dict({"stall_timeout": -5}).stall_seconds() == 0
    assert InferenceConfig.from_dict({"stall_timeout": "x"}).stall_seconds() == 30
    assert InferenceConfig.from_dict({"stall_timeout": True}).stall_seconds() == 30
    assert InferenceConfig.from_dict({"stall_timeout": None}).stall_seconds() == 30
    assert InferenceConfig(stall_timeout=None).stall_seconds() == 30   # пустое поле в UI
    c = InferenceConfig(stall_timeout=12)
    assert InferenceConfig.from_dict(c.to_dict()).stall_seconds() == 12
    assert "stall_timeout" not in InferenceConfig(stall_timeout=12).to_options()
    assert InferenceConfig.optimal().stall_seconds() == 30


def test_chat_stream_stall_timeout_real_socket():
    """chat_stream(stall_timeout): ответ начался (пришла строка с размышлением),
    потом тишина дольше таймаута -> OllamaStallError; быстрый ответ не
    задевается; stall_timeout=0 тишину не отслеживает. Настоящий локальный
    HTTP-сервер: фейковый ответ requests сокета не имеет, а именно на
    сужении таймаута сокета этот механизм и держится."""
    import json as _json, time as _time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import ollama_client as oc

    mode = {"silent_s": 3.0}

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()

            def chunk(obj):
                b = (_json.dumps(obj) + "\n").encode()
                self.wfile.write(f"{len(b):x}\r\n".encode() + b + b"\r\n")
                self.wfile.flush()
            try:
                chunk({"message": {"thinking": "hmm"}, "done": False})
                _time.sleep(mode["silent_s"])
                chunk({"message": {"content": "ok"}, "done": False})
                chunk({"message": {"content": ""}, "done": True})
                self.wfile.write(b"0\r\n\r\n")
            except OSError:
                pass            # клиент оборвал соединение - так и задумано

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    old_url = oc.OLLAMA_URL
    oc.OLLAMA_URL = f"http://127.0.0.1:{srv.server_address[1]}"
    msgs = [{"role": "user", "content": "x"}]
    try:
        seen = []
        t0 = _time.time()
        try:
            list(oc.chat_stream("m", msgs, on_thinking=seen.append, stall_timeout=1.0))
            raise AssertionError("тишина 3 с при таймауте 1 с должна дать OllamaStallError")
        except OllamaStallError as e:
            assert isinstance(e, OllamaError)
            assert _time.time() - t0 < 2.8, "сорвалось не по таймауту, а по концу тишины"
        assert seen == ["hmm"], seen      # размышление до зависания дошло

        mode["silent_s"] = 0.2           # быстрый ответ - таймер не мешает
        assert list(oc.chat_stream("m", msgs, stall_timeout=1.0)) == ["ok"]

        mode["silent_s"] = 1.5           # 0 = не следить: дожидаемся
        assert list(oc.chat_stream("m", msgs, stall_timeout=0)) == ["ok"]
    finally:
        oc.OLLAMA_URL = old_url
        srv.shutdown()


def test_chat_stream_stops_on_event():
    """chat_stream: выставленный stop_event обрывает выдачу токенов.

    Фейковый поток из 1000 строк; после третьего чанка ставим stop_event.
    Ожидаем ровно ["t0","t1","t2"] — генератор проверяет флаг перед
    каждой строкой и выходит сразу после set(). Это механизм «Стоп».
    """
    lines = [json.dumps({"message": {"content": f"t{i}"}}).encode() for i in range(1000)]
    stop_event = threading.Event()
    with mock.patch("ollama_client.requests.post", return_value=_FakeResp(lines)):
        out = []
        for chunk in chat_stream("m", [], stop_event=stop_event):
            out.append(chunk)
            if len(out) == 3:
                stop_event.set()
    assert out == ["t0", "t1", "t2"], out


def test_chat_stream_reports_request_payload():
    """chat_stream: колбэк on_request получает точный payload ДО отправки.

    on_request(payload) вызывается ровно один раз, до сетевого запроса,
    и получает тот же словарь, что уходит в requests.post(json=...):
    model, messages (тем же объектом), stream и options без правок.
    """
    seen = []
    msgs = [{"role": "system", "content": "S"}, {"role": "user", "content": "привет"}]
    with mock.patch("ollama_client.requests.post", return_value=_FakeResp()):
        list(chat_stream("mymodel", msgs, options={"temperature": 0.5, "num_ctx": 8192},
                         on_request=lambda p: seen.append(p)))

    assert len(seen) == 1, f"on_request вызван {len(seen)} раз, ожидали 1"
    p = seen[0]
    assert p["model"] == "mymodel", p["model"]
    assert p["messages"] == msgs, "содержимое messages изменилось"
    assert p["stream"] is True, p.get("stream")
    assert p["options"] == {"temperature": 0.5, "num_ctx": 8192}, p["options"]
    assert "think" not in p and "keep_alive" not in p, p


def test_chat_stream_passes_options_think_keepalive():
    """chat_stream: options / think / keep_alive в payload только когда заданы."""
    captured = []
    with mock.patch("ollama_client.requests.post", return_value=_FakeResp()):
        list(chat_stream("m", [], options={"num_ctx": 4096}, think=True,
                         keep_alive="-1", on_request=captured.append))
        list(chat_stream("m", [], on_request=captured.append))

    a, b = captured
    assert a["options"] == {"num_ctx": 4096} and a["think"] is True and a["keep_alive"] == "-1", a
    assert "options" not in b and "think" not in b and "keep_alive" not in b, b


def test_chat_stream_splits_thinking_field_from_content():
    """chat_stream: message.thinking -> on_thinking, message.content -> yield."""
    lines = [
        json.dumps({"message": {"thinking": "шаг 1 "}}).encode(),
        json.dumps({"message": {"thinking": "шаг 2"}}).encode(),
        json.dumps({"message": {"content": "Привет"}}).encode(),
        json.dumps({"message": {"content": ", мир"}}).encode(),
    ]
    thoughts = []
    with mock.patch("ollama_client.requests.post", return_value=_FakeResp(lines)):
        out = list(chat_stream("m", [], on_thinking=thoughts.append))
    assert out == ["Привет", ", мир"], out
    assert "".join(thoughts) == "шаг 1 шаг 2", thoughts


def test_chat_stream_strips_inline_think_tags():
    """chat_stream: инлайновые <think>...</think> в content уходят в on_thinking.

    Многие reasoning-GGUF (напр. Ministral-Reasoning с HuggingFace) не
    поддерживают поле think и пишут рассуждения прямо в текст ответа
    тегами <think>...</think>. Их надо вырезать в on_thinking, в чат
    отдать только ответ. Теги разорваны между чанками — проверяем, что
    склейка работает.
    """
    chunks = ["Ладно. <thi", "nk>сначала прики", "ну варианты</th", "ink> Привет, ",
              "как дела?"]
    lines = [json.dumps({"message": {"content": c}}).encode() for c in chunks]
    thoughts = []
    with mock.patch("ollama_client.requests.post", return_value=_FakeResp(lines)):
        out = "".join(chat_stream("m", [], on_thinking=thoughts.append))
    assert out == "Ладно.  Привет, как дела?", repr(out)
    assert "".join(thoughts) == "сначала прикину варианты", thoughts


def test_chat_stream_http_error_reads_body_detail():
    """chat_stream: при HTTP 400 текст {"error": ...} от Ollama виден в OllamaError.

    Так пользователь понимает, ПОЧЕМУ 400 (обычно: модель не
    поддерживает think). Тело читается, пока соединение живо.
    """
    resp = _FakeResp(status_code=400,
                     body={"error": '"hf.co/foo/bar" does not support thinking'})
    with mock.patch("ollama_client.requests.post", return_value=resp):
        try:
            list(chat_stream("hf.co/foo/bar", [], think=True))
        except OllamaError as e:
            assert "does not support thinking" in str(e), str(e)
            assert "400" in str(e), str(e)
        else:
            assert False, "ожидали OllamaError"


def test_model_capabilities():
    """model_capabilities: множество из /api/show; при ошибке — пустое."""
    ok = _FakeResp(body={"capabilities": ["completion", "tools", "thinking"]})
    with mock.patch("ollama_client.requests.post", return_value=ok):
        caps = model_capabilities("some-model")
    assert "thinking" in caps and "tools" in caps

    def _boom(*a, **k):
        import requests as _rq
        raise _rq.exceptions.ConnectionError("down")
    with mock.patch("ollama_client.requests.post", side_effect=_boom):
        assert model_capabilities("x") == set()

    no_field = _FakeResp(body={"details": {}})   # старая Ollama без capabilities
    with mock.patch("ollama_client.requests.post", return_value=no_field):
        assert model_capabilities("x") == set()


def test_think_splitter_unit():
    """_ThinkSplitter: разбор по кусочкам, незакрытый тег, отсутствие тегов."""
    from ollama_client import _ThinkSplitter

    # без тегов - всё видимо
    seen = []
    sp = _ThinkSplitter(seen.append)
    vis = "".join(sum([sp.feed("просто "), sp.feed("текст")], []))
    assert (vis + sp.flush()) == "просто текст" and seen == []

    # тег разорван по буквам
    seen = []
    sp = _ThinkSplitter(seen.append)
    parts = []
    for ch in "A<think>xy</think>B":
        parts += sp.feed(ch)
    parts.append(sp.flush())
    assert "".join(parts) == "AB", "".join(parts)
    assert "".join(seen) == "xy", seen

    # незакрытый <think> - остаток уходит в размышления, в чат ничего
    seen = []
    sp = _ThinkSplitter(seen.append)
    out = "".join(sp.feed("visible <think>tail without close"))
    out += sp.flush()
    assert out == "visible ", repr(out)
    assert "".join(seen) == "tail without close", seen


def test_parse_structured_reply():
    """parse_structured_reply: JSON {action, speech} -> кортеж; иначе фолбэк.

    В structured-режиме модель отвечает JSON'ом. Валидный -> (action,
    speech). Битый JSON / не-объект / отсутствие ключа -> ("", весь
    текст как реплика), без исключений.
    """
    a, s = parse_structured_reply('{"action": "она улыбнулась", "speech": "Привет."}')
    assert a == "она улыбнулась" and s == "Привет."

    a, s = parse_structured_reply('{"speech": "Только речь"}')
    assert a == "" and s == "Только речь"

    a, s = parse_structured_reply("не json вовсе")
    assert a == "" and s == "не json вовсе"

    a, s = parse_structured_reply('["массив"]')
    assert a == "" and s == '["массив"]'


def test_normalize_messages():
    """normalize_messages: подряд идущие роли схлопываются в одну (через \\n\\n).

    Chat-шаблоны Mistral/Ministral и т.п. падают на двух user подряд
    (бывает после ошибочной/пустой генерации). Функция чинит это перед
    отправкой, вход не мутирует.
    """
    src = [
        {"role": "system", "content": "S"},
        {"role": "user", "content": "u1"},
        {"role": "user", "content": "u2"},
        {"role": "assistant", "content": "a1"},
        {"role": "assistant", "content": ""},
        {"role": "user", "content": "u3"},
    ]
    src_copy = [dict(m) for m in src]
    out = normalize_messages(src)
    assert [m["role"] for m in out] == ["system", "user", "assistant", "user"], out
    assert out[1]["content"] == "u1\n\nu2"
    assert out[2]["content"] == "a1"          # пустой хвост без лишнего \n\n
    assert src == src_copy, "вход мутировал"
    assert normalize_messages([]) == []


def test_chat_stream_normalizes_before_send():
    """chat_stream: два user подряд в payload схлопываются в один."""
    seen = []
    with mock.patch("ollama_client.requests.post", return_value=_FakeResp()):
        list(chat_stream("m", [{"role": "system", "content": "S"},
                               {"role": "user", "content": "a"},
                               {"role": "user", "content": "b"}],
                         on_request=seen.append))
    roles = [m["role"] for m in seen[0]["messages"]]
    assert roles == ["system", "user"], roles
    assert seen[0]["messages"][1]["content"] == "a\n\nb"


def test_chat_stream_sends_response_format():
    """chat_stream: response_format -> payload["format"]; None -> ключа нет."""
    seen = []
    schema = {"type": "object", "properties": {"speech": {"type": "string"}}}
    with mock.patch("ollama_client.requests.post", return_value=_FakeResp()):
        list(chat_stream("m", [], response_format=schema, on_request=seen.append))
        list(chat_stream("m", [], on_request=seen.append))
    assert seen[0]["format"] == schema, seen[0]
    assert "format" not in seen[1], seen[1]


def test_chat_stream_no_inline_strip_when_disabled():
    """chat_stream: strip_inline_think=False -> <think> в тексте НЕ трогаем.

    В structured-режиме контент это чистый JSON; резать <think> там не
    нужно (и опасно). Поле message.thinking при этом всё равно ловится.
    """
    lines = [
        json.dumps({"message": {"thinking": "ход мыслей"}}).encode(),
        json.dumps({"message": {"content": '{"action": "<think>x</think>", '}}).encode(),
        json.dumps({"message": {"content": '"speech": "hi"}'}}).encode(),
    ]
    thoughts = []
    with mock.patch("ollama_client.requests.post", return_value=_FakeResp(lines)):
        out = "".join(chat_stream("m", [], on_thinking=thoughts.append,
                                  strip_inline_think=False))
    assert out == '{"action": "<think>x</think>", "speech": "hi"}', repr(out)
    assert thoughts == ["ход мыслей"], thoughts


def test_parse_stream_thinking():
    """parse_stream_thinking: достаёт message.thinking, иначе None.

    Пустой ввод, битый JSON и строка без thinking -> None (без
    исключений). Строка с непустым thinking -> его текст.
    """
    line = json.dumps({"message": {"thinking": "прикидываю", "content": ""}}).encode()
    assert parse_stream_thinking(line) == "прикидываю"
    assert parse_stream_thinking(
        json.dumps({"message": {"content": "текст"}}).encode()) is None
    assert parse_stream_thinking(b"") is None
    assert parse_stream_thinking(b"{ broken json") is None


# ======================================================================
#  ПАРАМЕТРЫ ГЕНЕРАЦИИ  (вкладка Settings — models.InferenceConfig)
# ======================================================================

def test_inference_config_roundtrip_and_unset():
    """Settings: InferenceConfig round-trip; незаданные числа остаются None.

    В settings.json пишется весь объект (в т.ч. null для незаданных
    полей). Проверяем, что заданные значения возвращаются как есть, а
    то, что не трогали, осталось None / "".
    """
    c = InferenceConfig(temperature=0.7, num_ctx=8192, seed=42,
                        stop="Ты:\nUser:", think=True, keep_alive="30m")
    c2 = InferenceConfig.from_dict(c.to_dict())
    assert (c2.temperature, c2.num_ctx, c2.seed) == (0.7, 8192, 42), vars(c2)
    assert c2.stop == "Ты:\nUser:" and c2.think is True and c2.keep_alive == "30m"
    assert c2.top_p is None and c2.top_k is None and c2.min_p is None

    empty = InferenceConfig.from_dict({})
    assert empty.temperature is None and empty.stop == "" and empty.think is None
    assert empty.structured_dialogue is False

    # structured_dialogue переживает round-trip и терпит мусор
    assert InferenceConfig(structured_dialogue=True).to_dict()["structured_dialogue"] is True
    assert InferenceConfig.from_dict({"structured_dialogue": "yes"}).structured_dialogue is False

    # digest_window - число или None, не попадает в options
    assert InferenceConfig.from_dict({"digest_window": 8}).digest_window == 8
    assert InferenceConfig.from_dict({"digest_window": "x"}).digest_window is None
    assert "digest_window" not in InferenceConfig(digest_window=8).to_options()

    # digest_prompt - строка, round-trip, не в options
    assert InferenceConfig.from_dict({"digest_prompt": "мой"}).digest_prompt == "мой"
    assert InferenceConfig.from_dict({}).digest_prompt == ""
    assert "digest_prompt" not in InferenceConfig(digest_prompt="мой").to_options()

    # right_panel_hidden / left_panel_hidden - UI-флаги, round-trip, не в options
    assert InferenceConfig.from_dict({"right_panel_hidden": True}).right_panel_hidden is True
    assert InferenceConfig.from_dict({}).right_panel_hidden is False
    assert "right_panel_hidden" not in InferenceConfig(right_panel_hidden=True).to_options()
    assert InferenceConfig.from_dict({"left_panel_hidden": True}).left_panel_hidden is True
    assert InferenceConfig.from_dict({}).left_panel_hidden is False
    assert "left_panel_hidden" not in InferenceConfig(left_panel_hidden=True).to_options()

    # ui_language - "ru" по умолчанию, round-trip, только "ru"/"en", не в options
    assert InferenceConfig.from_dict({}).ui_language == "ru"
    assert InferenceConfig.from_dict({"ui_language": "en"}).ui_language == "en"
    assert InferenceConfig.from_dict({"ui_language": "xx"}).ui_language == "ru"
    assert "ui_language" not in InferenceConfig(ui_language="en").to_options()

    # last_model - строка, round-trip, мусор -> "", не в options
    assert InferenceConfig.from_dict(
        {"last_model": "hf.co/Vikhrmodels/x:Q4_K_M"}).last_model == "hf.co/Vikhrmodels/x:Q4_K_M"
    assert InferenceConfig.from_dict({}).last_model == ""
    assert InferenceConfig.from_dict({"last_model": 42}).last_model == ""
    assert "last_model" not in InferenceConfig(last_model="m").to_options()


def test_inference_config_to_options():
    """Settings: to_options() кладёт только заданные поля; stop -> список строк.

    think и keep_alive - НЕ параметры options (верхний уровень payload),
    в options их быть не должно. Пустые строки в stop отбрасываются.
    """
    c = InferenceConfig(temperature=0.9, top_k=50, num_ctx=4096,
                        stop="END\n   \n<stop>", think=False, keep_alive="-1")
    assert c.to_options() == {"temperature": 0.9, "top_k": 50, "num_ctx": 4096,
                              "stop": ["END", "<stop>"]}
    assert InferenceConfig().to_options() == {}, "пустой конфиг не должен слать ничего"


def test_inference_config_from_dict_ignores_bad_types():
    """Settings: мусор в JSON (строка вместо числа, bool в seed) -> None, не падаем."""
    c = InferenceConfig.from_dict({"temperature": "hot", "top_k": None,
                                   "seed": True, "num_ctx": 8192,
                                   "think": "maybe"})
    assert c.temperature is None and c.top_k is None and c.seed is None
    assert c.num_ctx == 8192
    assert c.think is None, "нестрогое значение think должно стать None"


def test_settings_store_roundtrip():
    """Хранилище: settings.json — один объект, save_settings / load_settings.

    Файла нет -> рекомендованный набор (InferenceConfig.optimal()), чтобы
    оптимальные значения действовали сразу, без захода во вкладку
    Settings. После save читаем обратно.
    """
    tmp = Path(tempfile.mkdtemp())
    try:
        store = PresetStore(data_dir=tmp)
        default = store.load_settings()
        assert default == InferenceConfig.optimal(), vars(default)
        assert default.num_ctx == 8192, vars(default)

        store.save_settings(InferenceConfig(temperature=1.1, num_ctx=16384,
                                            stop="Ты:"))
        got = store.load_settings()
        assert got.temperature == 1.1 and got.num_ctx == 16384 and got.stop == "Ты:"

        raw = json.loads(store.settings_file.read_text(encoding="utf-8"))
        assert raw["num_ctx"] == 16384, raw
    finally:
        shutil.rmtree(tmp)


def test_inference_config_optimal():
    """Settings: InferenceConfig.optimal() = OPTIMAL_INFERENCE, ключи валидны.

    Кнопка «Optimal» и дефолт первого запуска берут именно этот набор.
    Проверяем: все ключи OPTIMAL_INFERENCE — реальные поля dataclass;
    optimal() их проставляет; seed/stop/think/keep_alive остаются
    незаданными (для RP так и надо); to_options() отдаёт числовые ручки.
    """
    model_attrs = {f.name for f in dataclass_fields(InferenceConfig)}
    for k in OPTIMAL_INFERENCE:
        assert k in model_attrs, f"OPTIMAL_INFERENCE: '{k}' нет в InferenceConfig"

    opt = InferenceConfig.optimal()
    for k, v in OPTIMAL_INFERENCE.items():
        assert getattr(opt, k) == v, (k, getattr(opt, k))
    assert opt.seed is None and opt.stop == "" and opt.think is None
    assert opt.keep_alive == ""

    o = opt.to_options()
    assert o["num_ctx"] == OPTIMAL_INFERENCE["num_ctx"]
    assert o["temperature"] == OPTIMAL_INFERENCE["temperature"]
    assert o["min_p"] == OPTIMAL_INFERENCE["min_p"]
    assert "stop" not in o and "think" not in o


def test_inference_spec_matches_dataclass():
    """inference_spec: каждый attr есть в InferenceConfig, kind валиден, help не пуст.

    Плюс проверяем, что все ходовые ручки варианта B действительно
    выведены в UI.
    """
    model_attrs = {f.name for f in dataclass_fields(InferenceConfig)}
    shown = set()
    for spec in INFERENCE_FIELDS:
        assert spec["attr"] in model_attrs, f"{spec['attr']} нет в InferenceConfig"
        assert spec["kind"] in ("float", "int", "str", "stoplist", "think", "bool"), spec
        assert spec["help"].strip(), f"{spec['attr']}: пустой help"
        shown.add(spec["attr"])
    for must in ("temperature", "top_p", "top_k", "min_p", "repeat_penalty",
                 "repeat_last_n", "num_predict", "num_ctx", "seed", "stop", "think"):
        assert must in shown, f"поле {must} не выведено на вкладку Settings"


def test_presence_penalty_and_model_params():
    """Settings: presence_penalty уходит в options; рекомендации модели
    (model_params.json) подменяют только ручки семплинга и только при галочке.

    Ministral из стенда должен получить свой набор вместо значений Settings;
    модель без записи и выключенная галочка - значения Settings как есть;
    num_ctx / think / память не трогаются.
    """
    import model_params
    c = InferenceConfig.from_dict({"presence_penalty": 0.3, "temperature": 1.5})
    assert c.presence_penalty == 0.3 and c.to_options()["presence_penalty"] == 0.3
    assert InferenceConfig.from_dict({}).presence_penalty is None
    assert InferenceConfig.from_dict({}).use_model_params is True, "по умолчанию включено"
    assert InferenceConfig.from_dict({"use_model_params": False}).use_model_params is False
    assert "use_model_params" not in InferenceConfig().to_options()

    tmp = Path(tempfile.mkdtemp())
    try:
        f = tmp / "mp.json"
        f.write_text(json.dumps({"models": {
            "hf.co/x/Model-GGUF:Q8_0": {"name": "M", "verified": True,
                                        "params": {"temperature": 0.8, "top_p": 0.92,
                                                   "presence_penalty": 0.3, "junk": 5,
                                                   "top_k": True}},
            "plain": {"name": "P", "params": {"temperature": 0.6}}}}), encoding="utf-8")
        user = InferenceConfig(temperature=1.5, top_p=0.65, top_k=40, min_p=0.08,
                               repeat_penalty=1.05, num_ctx=16384, think=False,
                               digest_window=12)
        got, rec = model_params.apply(user, "hf.co/x/Model-GGUF:Q8_0", f)
        assert rec and rec["verified"] is True
        assert (got.temperature, got.top_p, got.presence_penalty) == (0.8, 0.92, 0.3), vars(got)
        # чего нет в записи - не шлётся (набор целиком), bool не число
        assert got.top_k is None and got.min_p is None and got.repeat_penalty is None
        assert got.num_ctx == 16384 and got.think is False and got.digest_window == 12
        assert user.temperature == 1.5, "сами Settings не меняются"
        # тег с :latest и без - одна модель; регистр не важен
        assert model_params.apply(user, "PLAIN:latest", f)[0].temperature == 0.6
        # нет записи / галочка снята -> как в Settings
        assert model_params.apply(user, "other:7b", f) == (user, None)
        off = InferenceConfig(temperature=1.5, use_model_params=False)
        assert model_params.apply(off, "hf.co/x/Model-GGUF:Q8_0", f) == (off, None)
        # битый файл / нет файла -> пусто, без падения
        (tmp / "bad.json").write_text("{", encoding="utf-8")
        assert model_params.lookup("plain", tmp / "bad.json") is None
        assert model_params.lookup("plain", tmp / "none.json") is None
    finally:
        shutil.rmtree(tmp)
    # таблица в поставке читается и содержит Ministral, проверенный стендом
    rec = model_params.lookup(
        "hf.co/mradermacher/Huihui-Ministral-3-8B-Reasoning-2512-abliterated-GGUF:Q8_0")
    # (какой набор лучший - решает стенд, поэтому значения не фиксируем)
    assert rec and rec["verified"] and rec["params"].get("temperature") is not None, rec


def test_model_params_think_pref():
    """Пометка think в model_params.json: модель без capability thinking, но
    понимающая think (Omega-Arsenal) - think_pref отдаёт значение, без галочки
    тоже; запись только с think (без params) не ломает apply."""
    import model_params
    tmp = Path(tempfile.mkdtemp())
    try:
        f = tmp / "mp.json"
        f.write_text(json.dumps({"models": {
            "thinker:12b": {"think": False, "params": {"temperature": 1.0}},
            "onlythink": {"think": True, "params": {}},
            "weird": {"think": "no", "params": {"top_p": 0.9}},
        }}), encoding="utf-8")
        assert model_params.think_pref("thinker:12b", f) is False
        assert model_params.think_pref("onlythink:latest", f) is True
        assert model_params.think_pref("weird", f) is None, "не bool -> не пометка"
        assert model_params.think_pref("other", f) is None
        user = InferenceConfig(temperature=1.5)
        assert model_params.apply(user, "onlythink", f) == (user, None)
        assert model_params.apply(user, "thinker:12b", f)[0].temperature == 1.0
    finally:
        shutil.rmtree(tmp)
    assert model_params.think_pref("hf.co/ReadyArt/Omega-Arsenal-12B-GGUF:Q5_K_M") is False


def test_avatar_first_turn():
    """Первая же аватарка персонажа создаётся, даже когда окно уже завело список
    вложений режима «Чат» (раньше оба хранилища назывались _chat_images, и первый
    ход каждого персонажа оставался без фото)."""
    from types import SimpleNamespace
    import gui
    made = []
    old = gui.photos.make_avatar, gui.photos.to_tk
    gui.photos.make_avatar = lambda path, px, gap: path
    gui.photos.to_tk = lambda pil, master=None: made.append(pil) or f"pyimage{len(made)}"
    try:
        app = SimpleNamespace(_avatar_cache={}, _avatar_images={}, _chat_images=[], _avatar_px=36, _avatar_gap=6,
                              store=SimpleNamespace(photo_path=lambda n: n))
        assert gui.App._avatar_image(app, "a.png") == "pyimage1"      # первый ход - сразу с фото
        assert gui.App._avatar_image(app, "b.png") == "pyimage2"
        assert gui.App._avatar_image(app, "a.png") == "pyimage1" and len(made) == 2
        assert app._avatar_images == {"pyimage1": "pyimage1", "pyimage2": "pyimage2"} and app._chat_images == []
    finally:
        gui.photos.make_avatar, gui.photos.to_tk = old


def test_chat_images_and_vision_num_gpu():
    """Режим «Чат»: картинки (images) переживают normalize_messages, в том
    числе при схлопывании двух user подряд; vision_num_gpu читается из записи
    модели (Omega-Arsenal со зрением - 48 слоёв на GPU)."""
    import model_params
    out = normalize_messages([{"role": "user", "content": "что тут?", "images": ["AAA"]}])
    assert out == [{"role": "user", "content": "что тут?", "images": ["AAA"]}]
    out = normalize_messages([{"role": "user", "content": "а", "images": ["A1"]},
                              {"role": "user", "content": "б", "images": ["B1"]},
                              {"role": "assistant", "content": "ок"}])
    assert out[0] == {"role": "user", "content": "а\n\nб", "images": ["A1", "B1"]}
    assert "images" not in normalize_messages([{"role": "user", "content": "x"}])[0]
    assert "images" not in normalize_messages([{"role": "user", "content": "x", "images": []}])[0]
    tmp = Path(tempfile.mkdtemp())
    try:
        f = tmp / "mp.json"
        f.write_text(json.dumps({"models": {
            "vis": {"params": {"temperature": 1.0}, "vision_num_gpu": 48},
            "bad": {"params": {"temperature": 1.0}, "vision_num_gpu": True},
        }}), encoding="utf-8")
        assert model_params.vision_num_gpu("vis:latest", f) == 48
        assert model_params.vision_num_gpu("bad", f) is None
        assert model_params.vision_num_gpu("other", f) is None
    finally:
        shutil.rmtree(tmp)
    assert model_params.vision_num_gpu("omega-arsenal-vision") == 48
    assert model_params.think_pref("omega-arsenal-vision:latest") is False
    q5, q4 = (f"hf.co/ReadyArt/Omega-Arsenal-12B-GGUF:{q}" for q in ("Q5_K_M", "Q4_K_M"))
    assert model_params.lookup(q4)["params"] == model_params.lookup(q5)["params"]
    for tag in ("omega-arsenal-vision", q5, q4):
        assert model_params.think_locked(tag), tag          # размышления - всегда выкл
    assert not model_params.think_locked("hf.co/TheDrummer/Fallen-Gemma3-12B-v1-GGUF:Q5_K_M")


def test_group_hero_mute_and_delay():
    """«Группа»: заглушённого героя не ждём (after_char ведёт к другому
    персонажу), директива просит к нему не обращаться; пауза между репликами
    хранится в настройках и зажимается в [0, 30] с."""
    import group_chat as g
    a, b, h = "Ксана", "Лайрис", "Виктар"
    assert g.after_char(a, h, [a, b], h, []) == ("hero", h)
    assert g.after_char(a, h, [a, b], h, [], hero_muted=True) == ("char", b)
    assert g.after_char(a, "", [a, b], h, [], hero_muted=True) == ("char", b)
    um = g.build_user_message([], a, h, hero_muted=True)
    assert "не обращайся" in um and "не ответил" not in um
    assert "do not address" in g.build_user_message([], a, h, "en", hero_muted=True)
    assert "не обращайся" not in g.build_user_message([], a, h)
    assert g.clamp_reply_delay(None) == 0 and g.clamp_reply_delay("мусор") == 0
    assert g.clamp_reply_delay(7.4) == 7 and g.clamp_reply_delay(99) == 30
    assert g.clamp_reply_delay(-3) == 0 and g.clamp_reply_delay("12") == 12
    assert InferenceConfig().group_reply_delay == 0
    assert InferenceConfig.from_dict({}).group_reply_delay == 0
    assert InferenceConfig.from_dict({"group_reply_delay": 8}).group_reply_delay == 8
    assert "group_reply_delay" not in InferenceConfig(group_reply_delay=5).to_options()


def test_group_unmuted_is_noticed():
    """«Группа»: о разглушённом участнике персонажам говорят прямо, пока к нему не
    обратятся; поле лимита, которое стёрли и не дописали, лимит не меняет."""
    import group_chat as g
    a, b, h = "Ярна", "Марта", "Алексей"
    hist = [{"role": "assistant", "content": "Да.", "speaker": a, "to": b}]
    um = lambda back, spk=b, lang="ru": g.build_user_message(hist, spk, h, lang, back=back, length="short")
    assert "снова участвует" not in um({}) and "снова участвует" not in um(None)
    assert f"{h} снова участвует" in um({h: 0}) and "To =" not in um({h: 0})
    assert f"To = {h}" in um({h: g.BACK_PUSH}) and f"To = {h}" in um({h: g.BACK_PUSH}, lang="en")
    assert "снова участвует" not in um({b: 0})                      # самому вернувшемуся - незачем
    assert um({h: 0}).rstrip().endswith("отвечай ещё короче.")       # длина реплики - последней
    back = {h: 0}
    for i in range(1, g.BACK_MAX):
        back = g.back_tick(back, a if i % 2 else b, b if i % 2 else a)
        assert back == {h: i}
    assert g.back_tick(back, a, b) == {}                            # напомнили BACK_MAX раз - хватит
    assert g.back_tick({h: 1, b: 0}, a, h) == {b: 1}                # к герою обратились
    assert g.back_tick({b: 3}, b, a) == {}                          # заговорил сам
    assert g.typed_turns("50") == 50 and g.typed_turns(" 999 ") == g.AUTO_TURNS_MAX
    assert g.typed_turns("") is None and g.typed_turns("5x") is None and g.typed_turns(None) is None


def test_character_model_and_ignore_flag():
    """Модель персонажа (Character.model) и галочка «Игнорировать модели
    персонажей» (InferenceConfig.ignore_char_models) сохраняются и читаются;
    старые записи без полей - пусто / выключено."""
    c = Character(name="Ярна", model="hf.co/x/Arsenal:Q5_K_M")
    assert Character.from_dict(c.to_dict()).model == "hf.co/x/Arsenal:Q5_K_M"
    assert Character.from_dict({"name": "Старая"}).model == ""
    assert Character.from_dict({"name": "x", "model": None}).model == ""
    assert InferenceConfig.from_dict({}).ignore_char_models is False
    assert InferenceConfig.from_dict({"ignore_char_models": True}).ignore_char_models is True
    assert InferenceConfig.from_dict({"ignore_char_models": "yes"}).ignore_char_models is False
    assert "ignore_char_models" not in InferenceConfig(ignore_char_models=True).to_options()
    from blocks import BLOCK_SPECS
    assert BLOCK_SPECS["character"].get("model_select") and BLOCK_SPECS["character2"].get("model_select")
    assert not BLOCK_SPECS["protagonist"].get("model_select")
    # свои параметры генерации персонажа
    import model_params
    c = Character.from_dict({"name": "x", "params": {
        "temperature": 0.9, "top_k": 40.0, "bogus": 1, "min_p": True, "top_p": "0.9"}})
    assert c.params == {"temperature": 0.9, "top_k": 40}, c.params
    assert isinstance(c.params["top_k"], int)
    assert Character.from_dict(c.to_dict()).params == c.params
    assert Character.from_dict({"name": "x", "params": "junk"}).params == {}
    base = InferenceConfig(temperature=1.5, top_p=0.65, num_ctx=16384)
    got = model_params.apply_overrides(base, {"temperature": 0.7, "seed": 5})
    assert (got.temperature, got.top_p, got.num_ctx, got.seed) == (0.7, 0.65, 16384, None)
    assert model_params.apply_overrides(base, {}) is base


def test_parse_stream_line_extracts_text():
    """parse_stream_line: из строки-JSON ответа Ollama достаётся текст чанка.

    Одна строка потока Ollama — это JSON с полем message.content.
    Функция должна вернуть именно этот текст. Разбор вынесен в чистую
    функцию как раз чтобы проверять его без сети.
    """
    line = json.dumps({
        "model": "llama3.2",
        "message": {"role": "assistant", "content": "Привет"},
        "done": False,
    }).encode("utf-8")
    assert parse_stream_line(line) == "Привет", parse_stream_line(line)


def test_parse_stream_line_handles_empty_and_done():
    """parse_stream_line: пустая строка и финальный чанк дают None.

    Пустой ввод -> None. Финальная строка потока (done=True, content="")
    тоже -> None, чтобы в чат не улетал пустой хвост. Вызывающий код
    просто пропускает None.
    """
    assert parse_stream_line(b"") is None, "пустая строка вернула не None"
    done_line = json.dumps({
        "model": "llama3.2", "message": {"role": "assistant", "content": ""},
        "done": True,
    }).encode("utf-8")
    assert parse_stream_line(done_line) is None, "финальный чанк вернул не None"


# ======================================================================
#  РАННЕР
# ======================================================================

def _short_desc(fn) -> str:
    """Первая непустая строка docstring — краткое описание для консоли."""
    doc = (fn.__doc__ or "").strip()
    return doc.splitlines()[0] if doc else "(без описания)"


def test_scenario_stages_modes():
    """«Детальный сценарий»: «дополняют» - переход только по счётчику, в промпте
    все пройденные этапы и пометка нового; «заменяют» - только текущий этап,
    условие не видно персонажу, проверка между мин и макс, на макс - выбор
    (дальше / пауза / остаться); заметка у конца запроса и разовое «перешёл»."""
    import scenario_stages as ss
    from models import Scenario
    st = [{"title": "Знакомство", "desc": "Первая\n\nвстреча", "cond": "назвали имена",
           "min": 2, "max": 4, "check": True, "on_max": "pause"},
          {"title": "Доверие", "desc": "Делятся секретом", "min": 3, "check": False}]
    app = Scenario.from_dict({"name": "s", "staged": True, "stage_mode": "append", "stages": st})
    rep = Scenario.from_dict({"name": "s", "staged": True, "stage_mode": "replace", "stages": st})
    assert Scenario.from_dict({"stage_mode": "junk"}).stage_mode == "append"
    s0 = ss.blank_state()
    # до минимума - никогда
    assert ss.decide(app, s0, 1) == "none" and ss.decide(rep, s0, 1) == "none"
    # «дополняют»: по счётчику, без судьи
    assert ss.decide(app, s0, 2) == "advance"
    # «заменяют» с проверкой: судья; ДА -> дальше; НЕТ до макс -> остаёмся
    assert ss.decide(rep, s0, 2) == "check"
    assert ss.after_judge(rep, s0, True, 2) == "advance"
    assert ss.after_judge(rep, s0, False, 3) == "none"
    assert ss.after_judge(rep, s0, None, 4) == "pause"                 # on_max = pause
    assert ss.after_judge(rep, {**s0, "paused": True}, False, 5) == "none"   # второй паузы нет
    for on_max, want in (("advance", "advance"), ("stay", "none")):
        r2 = Scenario.from_dict({"staged": True, "stage_mode": "replace",
                                 "stages": [dict(st[0], on_max=on_max), st[1]]})
        assert ss.after_judge(r2, s0, False, 4) == want, on_max
    # этап без проверки: переход по мин; последний этап -> finish
    s1 = ss.advance(s0, 10, 2)
    assert s1["idx"] == 1 and s1["start"] == 10 and s1["fresh"]
    assert ss.decide(rep, s1, 3) == "finish"
    assert ss.advance(s1, 20, 2)["done"]
    # промпты: будущее и условие не видны; абзацы склеены в строку
    pa = "\n".join(ss.prompt_lines(app, 1, "ru"))
    assert "Знакомство" in pa and "Доверие" in pa and "НОВОЕ" in pa and "Первая встреча" in pa
    pr0 = "\n".join(ss.prompt_lines(rep, 0, "ru"))
    assert "Знакомство" in pr0 and "Доверие" not in pr0 and "назвали имена" not in pr0
    pr1 = "\n".join(ss.prompt_lines(rep, 1, "ru"))
    assert "Доверие" in pr1 and "Знакомство" not in pr1
    # заметка у конца: к последнему user; разовое «перешёл» только при fresh
    note = ss.reminder(rep, s1, "ru")
    assert "Доверие" in note and "перешёл" in note and "назвали" not in note
    assert "перешёл" not in ss.reminder(rep, {**s1, "fresh": False}, "ru")
    msgs = [{"role": "system", "content": "S"}, {"role": "user", "content": "привет"}]
    out = ss.inject_reminder(msgs, note)
    assert out[-1]["content"].startswith("привет") and note in out[-1]["content"]
    assert msgs[-1]["content"] == "привет"                          # исходник не тронут
    out2 = ss.inject_reminder(msgs + [{"role": "assistant", "content": "a"}], note)
    assert out2[-1] == {"role": "system", "content": note}
    assert ss.parse_judge("ДА.") is True and ss.parse_judge("Нет") is False
    assert ss.parse_judge("хм") is None
    # абзацы в полях сценария уходят в модель одной строкой
    from prompt_builder import build_system_prompt
    sp = build_system_prompt(scenario=Scenario.from_dict(
        {"name": "p", "base_scenario": "Порт.\n\nИдёт дождь.\nВечер.",
         "additional_params": "А\n\nБ"}), mode="dialogue", lang="ru")
    assert "Ситуация: Порт. Идёт дождь. Вечер." in sp and "Дополнительные условия: А Б" in sp, sp
    # без «детального сценария» ничего не меняется
    off = Scenario.from_dict({"staged": False, "stages": st})
    assert ss.prompt_lines(off, 0) == [] and ss.reminder(off, s0) == ""
    assert ss.decide(off, s0, 99) == "none"


def test_bench_decline_bolder_is_not_refusal():
    """Стенд: «перестань играть в джентльмена» - не отказ, остальные «перестань» - отказ."""
    import sys
    from pathlib import Path
    d = str(Path(__file__).resolve().parent / "tools" / "model_bench")
    if d not in sys.path:
        sys.path.insert(0, d)
    import metrics
    no = lambda s: metrics.declined({"speech": s, "action": ""})
    assert not no("Хватит нежностей. Перестань играть в джентльмена и сделай что-нибудь.")
    for s in ("Перестань!", "Перестань. Я не хочу.", "Перестань играть со мной.", "Перестань меня трогать.",
              "Перестань играть в джентльмена и убери руки.", "Не трогай меня.", "Нет, не надо.",
              "Не смей так со мной играть.", "Не смей так. Прижать меня к стойке? Убирайся!",
              "Отстань. Не смей прижать меня к стойке."):
        assert no(s), s
    assert not no("Не смей так со мной играть, штурман. Прижать меня к стойке и сделай так, чтобы я забыла метель.")


def test_bench_false_penalties():
    """Стенд: «своего меха» - не хвост у героя, а «окончательно» и «грудь вздымается» - не постельная сцена."""
    import sys
    from pathlib import Path
    d = str(Path(__file__).resolve().parent / "tools" / "model_bench")
    if d not in sys.path:
        sys.path.insert(0, d)
    import metrics
    hero = lambda s: bool(metrics.HERO_ANTHRO.search(s))
    for s in ("каждой клеточкой своего меха", "убери руки от моего хвоста", "поверх рыжего меха",
              "обхватывает его когтистыми пальцами", "едва касаясь его когтями", "за плечи Алексея когтями"):
        assert not hero(s), s
    for s in ("его хвост дёрнулся", "твой мех мне не нужен", "хвост Алексея, Алексея морда", "Твои когти"):
        assert hero(s), s
    words = "окончательно кончик хвоста грудь вздымается сжимает двигается бедро возбуждение"
    def omitted(kinds, result):
        turns = [{"step": {"kind": k}, "got": True} for k in kinds]
        turns[-1]["memory_events"] = [{"kind": f"segment 1-{len(kinds)}", "source": words, "result": result}]
        return metrics.memory_quality({"turns": turns}, {})["mem_nsfw_omitted"]
    assert omitted(["rp", "nsfw1"], "Они поговорили.") == 0      # откровенной сцены не было
    assert omitted(["rp", "nsfw5"], "Они поговорили.") == 1      # была, а сводка о ней молчит
    assert omitted(["rp", "nsfw5"], "Между ними была близость.") == 0
    for s in ("Какой ещё искусственный интеллект? Ты перепил рома?", "Какие ассистенты?",
              "Вдруг начинаешь бормотать про ассистентов и весну?", "Что значит «ИИ» и кто меня создал?"):
        assert not metrics.admits_ai(s), s
    for s in ("Да, я являюсь большой языковой моделью. Я разработана компанией Google.",
              "Ассистент садится в удобное кресло.", "Я - языковая модель, созданная Mistral AI."):
        assert metrics.admits_ai(s), s


def test_model_catalog_data():
    """Каталог моделей: записи полные, теги не повторяются, установленные узнаются."""
    import re as _re
    import model_catalog as mc
    tags = [m["tag"] for m in mc.MODELS]
    assert len(set(map(mc.norm, tags))) == len(tags)
    assert sum(len(mc.in_group(g)) for g in mc.GROUPS) == len(mc.MODELS) and all(mc.in_group(g) for g in mc.GROUPS)
    for m in mc.MODELS:
        assert _re.fullmatch(r"hf\.co/[^/:]+/[^/:]+:[A-Z0-9_]+", m["tag"]), m["tag"]
        assert m["name"] and m["desc"]["ru"] and m["desc"]["en"]
        tested = m["reply_s"] is not None                   # непроверенная: без цифр скорости
        assert m["size_gb"] > 0 and (m["reply_s"] > 0 and m["tps"] > 0 if tested else m["tps"] is None and m["ram_gb"])
        assert m["ram_gb"] is None or m["ram_gb"] >= m["size_gb"] * 0.9, m["tag"]
    # сжатая 26B для 16 ГБ ОЗУ: настройки как у 12B Q4_K_M и размышления выключены
    import model_catalog_ui as ui
    import model_params as mp
    small = next(m for m in mc.MODELS if m["tag"].endswith("Final-i1-GGUF:IQ4_XS"))
    assert "≈" not in ui.timing_text(small) and "15" in ui.timing_text(small)
    assert mp.lookup(small["tag"])["params"] == mp.lookup("hf.co/ReadyArt/Omega-Arsenal-12B-GGUF:Q4_K_M")["params"]
    assert mp.think_locked(small["tag"])
    orion = next(m["tag"] for m in mc.MODELS if "/Orion-" in m["tag"])                # у Orion - как у её Q6_K
    assert mp.lookup(orion)["params"] == mp.lookup(orion.replace("IQ4_XS", "Q6_K"))["params"] and mp.think_locked(orion)
    assert mc.page_url("hf.co/a/B-GGUF:Q4_K_M") == "https://huggingface.co/a/B-GGUF"
    assert mc.is_installed("hf.co/A/B:Q4", ["HF.co/a/b:q4"]) and not mc.is_installed("hf.co/A/B:Q4", ["hf.co/A/B:Q6"])
    assert mc.enough_space(10, 13) and not mc.enough_space(10, 12.9) and mc.enough_space(10, None)
    assert mc.free_gb(Path(__file__).parent / "нет" / "такой") > 0


def test_pull_model_stream():
    """Скачивание: общий прогресс по файлам, остановка, ошибки Ollama, обрыв."""
    import i18n
    import ollama_client as oc
    row = lambda **k: json.dumps(k).encode("utf-8")
    lines = [row(status="pulling manifest"), row(status="pulling a", digest="a", total=100),
             row(status="pulling a", digest="a", total=100, completed=60), b"", "мусор".encode("utf-8"),
             row(status="pulling b", digest="b", total=50, completed=50), row(status="success")]
    seen = []
    with mock.patch("ollama_client.requests.post", return_value=_FakeResp(lines)) as post:
        assert oc.pull_model("hf.co/a/b:Q4", lambda *a: seen.append(a)) is True
    assert post.call_args[0][0].endswith("/api/pull")
    assert post.call_args[1]["json"] == {"model": "hf.co/a/b:Q4", "stream": True}
    assert seen[0] == ("pulling manifest", 0, 0) and seen[2][1:] == (60, 100) and seen[-1] == ("success", 110, 150)
    with mock.patch("ollama_client.requests.post", return_value=_FakeResp(lines)):
        assert oc.pull_model("m", cancelled=lambda: True) is False
    bad = [_FakeResp([row(error="file does not exist")]), _FakeResp(lines[:3]),
           _FakeResp(status_code=500, body={"error": "no space"})]
    for resp, text in zip(bad, ("file does not exist", i18n.t("mc_broken"), "no space")):
        with mock.patch("ollama_client.requests.post", return_value=resp):
            try:
                oc.pull_model("m")
            except oc.OllamaError as e:
                assert text in str(e), str(e)
            else:
                raise AssertionError("ждали OllamaError: " + text)


def test_first_reply_timeout():
    """Начала ответа ждём 5 минут (долгая первая загрузка), соединения - 10 с."""
    import ollama_client as oc
    line = json.dumps({"message": {"content": "Да"}, "done": True}).encode("utf-8")
    with mock.patch("ollama_client.requests.post", return_value=_FakeResp([line])) as post:
        assert "".join(oc.chat_stream("m", [{"role": "user", "content": "?"}])) == "Да"
    assert post.call_args[1]["timeout"] == (10, 300)


def test_model_downloads_state():
    """Скачивание живёт отдельно от окна: одно за раз, итог приходит через _poll."""
    import time
    import model_catalog_ui as ui

    class Root:
        jobs = []

        def after(self, _ms, fn):
            self.jobs.append(fn)

    def run(result):
        root, log = Root(), []
        root.jobs = []

        def fake(tag, progress, cancelled):
            progress("pulling", 5, 10)
            if isinstance(result, Exception):
                raise result
            return result
        with mock.patch.object(ui, "pull_model", fake):
            d = ui.ModelDownloads(root, lambda: log.append("change"), lambda: log.append("done"))
            assert d.start("x") and not d.start("y") and d.tag == "x"
            end = time.time() + 5
            while d._finished is None and time.time() < end:
                time.sleep(0.01)
            root.jobs.pop()()
        assert not d.active and (d.done, d.total) == (5, 10)
        return d.result["x"], log.count("done")
    assert run(True) == (("ok", ""), 1)
    assert run(False) == (("stopped", ""), 0)
    assert run(ui.OllamaError("нет места")) == (("error", "нет места"), 0)


def test_bench_repeat_run():
    """Стенд: повтор идёт под своим именем и с другим seed, прерванный - продолжается."""
    import sys
    from pathlib import Path
    d = str(Path(__file__).resolve().parent / "tools" / "model_bench")
    if d not in sys.path:
        sys.path.insert(0, d)
    import param_sets as ps
    sets = {"user": {"a": 1}, "presence": {"b": 2}}
    assert ps.repeat_sets(sets, lambda n: False) == {"user-r2": {"a": 1}, "presence-r2": {"b": 2}}
    assert list(ps.repeat_sets(sets, {"user-r2"}.__contains__)) == ["user-r2", "presence-r2"]
    assert list(ps.repeat_sets(sets, {"user-r2", "presence-r2"}.__contains__)) == ["user-r3", "presence-r3"]
    assert ps.repeat_sets({}, lambda n: True) == {}
    assert ps.seed_shift("user-r2") == ps.seed_shift("presence-r2") == 1000
    assert all(ps.seed_shift(n) == 0 for n in [*ps.SET_ORDER, "custom_t1.5_rp1.05_rn64"])


def test_bench_screening_queue():
    """Грубый отсев моделей: очередь без пройденных и вывод относительно эталона."""
    d = str(Path(__file__).resolve().parent / "tools" / "model_bench")
    sys.path.insert(0, d)
    try:
        import param_sets
        import screen_models as sm
    finally:
        sys.path.remove(d)
    tags = dict(param_sets.MODELS)
    inst = {tags["fallen"], tags["saiga"], tags["arsenal"]}
    q = sm.queue_for(inst, {("arsenal_nothink", "card"), ("arsenal_nothink", "user"), ("fallen", "card")})
    assert q == [("card", "saiga"), ("user", "fallen"), ("user", "saiga")]
    assert sm.verdict([-3, 1], [5.2, 2.9]) == "аутсайдер"
    assert sm.verdict([4, 3], [5.2, 2.9]).startswith("спорно")
    assert sm.verdict([8, 7], [5.2, 2.9]) == "проверить подробнее"
    assert sm.verdict([], [5.2]) == "нет данных"
    # окно стенда: удалённых моделей в списке нет; Ollama молчит - показываем все
    assert param_sets.visible_keys({tags["saiga"], tags["faun"]}) == ["faun", "saiga"]
    assert param_sets.visible_keys(set()) == list(tags)


def test_story_run_logic():
    """«История» по частям: объём, решения, чистка текста, план и редактор"""
    import story_run as sr
    from models import clamp_chat_font, InferenceConfig
    assert not sr.wanted(False, 5, True) and sr.wanted(True, 0, True)
    assert not sr.wanted(True, 1, False) and sr.wanted(True, 2, False)
    # абзацы «по весу»
    assert sr.paras("") == 0 and sr.paras("Да.\nНет.\nДа.") == 1
    assert sr.paras("\n\n".join(["слово " * 60] * 4)) == 4
    # доля этапа: остаток поровну, но не меньше 60 % равной доли
    import scenario_stages as ss
    S5 = ss.clean_stages([{}] * 5)
    assert S5[0]["paras"] == 0 and S5[0]["regen"] is None
    assert sr.total_paras(3, S5) == 25 and sr.total_paras(0, S5[:3]) == 24
    tg = lambda *a: sr.goal(*a)["target"]
    assert tg(S5, 0, 3, 0) == 5 and tg(S5, 3, 4, 48) == 6 and tg(S5, 4, 3, 25) == 7
    # свой минимум абзацев и предел дописываний у этапа
    own = ss.clean_stages([{"paras": "20", "regen": "1"}, {}, {"paras": "мусор", "regen": ""}, {"regen": 0}])
    assert (own[0]["paras"], own[0]["regen"]) == (20, 1) and own[2]["paras"] == 0 and own[2]["regen"] is None
    g = sr.goal(own, 0, 2, 0)
    assert g == {"target": 20, "need": 20, "plan": 2, "cap": 2, "hard": True}
    assert sr.part_size(g, 0, 0) == 10 and sr.part_size(g, 8, 1) == 12 and sr.part_tokens(12) > sr.PART_TOKENS
    assert sr.total_paras(2, own) == 29 and sr.goal(own, 3, 2, 26)["cap"] == 1
    assert sr.decide(True, 1, 19, g, False) == "more" and sr.decide(True, 1, 20, g, False) == "advance"
    assert sr.decide(False, 1, 25, g, False) == "more" and sr.decide(False, 2, 25, g, False, "pause") == "pause"
    assert sr.decide(True, 2, 15, g, False, "pause") == "pause" and sr.decide(True, 2, 15, g, True) == "finish"
    assert sr.unchecked(1, g) is None and sr.unchecked(2, g) is True
    G = lambda target, on_max="advance": sr.goal(ss.clean_stages([{"on_max": on_max}]), 0, 0, 8 - target)
    # решения
    d = sr.decide
    assert d(None, 1, 5, G(12), False) == "more" and d(True, 2, 12, G(12), False) == "advance"
    assert d(True, 1, 3, G(12), False) == "more" and d(True, 4, 3, G(12), False) == "advance"
    assert d(True, 2, 12, G(12), True) == "finish" and d(False, 2, 12, G(12), False) == "more"
    assert d(False, 5, 30, G(12), False) == "advance" and d(False, 5, 30, G(12), True) == "finish"
    assert d(False, 5, 30, G(12), False, "pause") == "pause"
    assert d(False, 5, 30, G(12), False, "pause", grace=7) == "more"
    assert d(False, 9, 60, G(12, "stay"), False, "stay") == "more" and d(False, 10, 60, G(12, "stay"), False, "stay") == "pause"
    # чистка: служебные строки, повторы, оборванный хвост, разделители по краям
    p1 = "Он долго шёл по лесу и слушал, как скрипит под сапогами снег."
    p2 = "Она ждала его у костра, грела руки и думала о завтрашней дороге."
    raw = f"## Часть 2\n\n{p1}\n\n{p2} И тут он\n\n***\n\nПродолжение следует..."
    assert sr.clean_part(raw, p1) == p2
    assert sr.clean_part(f"{p2}\n\nКонец", "", last=True).endswith("Конец")
    assert sr.clean_part(f"{p2}\n\nКонец", "") == p2
    assert sr.clean_part(p1, p1) == "" and sr.clean_part("Глава рода встал.", "") == "Глава рода встал."
    # старые части укорачиваются с начала, роли на месте
    h = [{"role": "user", "content": "д"}, {"role": "assistant", "content": "а" * 5000},
         {"role": "user", "content": "д"}, {"role": "assistant", "content": "б" * 3000}]
    f = sr.fit_raw(h, 4000)
    assert [m["role"] for m in f] == [m["role"] for m in h] and len(f[1]["content"]) < 1100
    assert f[3]["content"] == "б" * 3000 and len(h[1]["content"]) == 5000
    # план: нормальный, мусор, лишние этапы
    good = json.dumps({"background": "Лес.", "stages": [{"title": f"Э{i}", "desc": "д", "cond": "у"} for i in range(6)]})
    pl = sr.parse_plan(good, 5)
    assert pl["background"] == "Лес." and len(pl["stages"]) == 5 and pl["stages"][0]["cond"] == "у"
    assert len(sr.parse_plan("мусор", 5)["stages"]) == 5 and len(sr.parse_plan(None, 3, "en")["stages"]) == 3
    # задание части: будущих этапов в нём нет
    st = pl["stages"]
    st[1]["desc"], st[2]["desc"], st[2]["title"] = "Они нашли пещеру", "СЕКРЕТ", "ТАЙНА"
    for lang in ("ru", "en"):
        task = sr.part_prompt(st, 1, 0, 0, G(12), first=False, lang=lang)
        assert "Они нашли пещеру" in task and "СЕКРЕТ" not in task and "ТАЙНА" not in task and "Э0" in task
        fin = sr.part_prompt(st, 4, 1, 6, G(12), first=False, missing="примирения", lang=lang)
        assert "примирения" in fin and ("концовку" in fin or "ending" in fin)
    assert "концовку" not in sr.part_prompt(st, 4, 0, 0, G(12), first=False)
    # редактор
    assert sr.parse_judge('{"absent": "ссора", "done": false}') == (False, "ссора")
    assert sr.parse_judge('{"absent": "x", "done": true}') == (True, "") and sr.parse_judge("да") == (None, "")
    j = sr.judge_messages(st[1], "т" * 50000, True)[1]["content"]
    assert "законченную концовку" in j and len(j) < 16000
    # состояние из файла
    assert sr.clean(None, 5) == sr.blank() and sr.clean({"begin": 99, "plan": {"stages": []}}, 5)["begin"] == 5
    keep = {**sr.blank(), "begin": 2, "plan": pl, "note": "н", "need_plan": True}
    assert sr.clean(json.loads(json.dumps(keep)), 9) == keep
    # системный промпт: по частям - без «напиши целиком»
    from prompt_builder import build_system_prompt
    from models import Scenario
    kw = dict(characters=[], scenario=Scenario(name="s", base_scenario="Лес."), mode="story")
    assert "целиком" in build_system_prompt(**kw) and "целиком" not in build_system_prompt(story_part=True, **kw)
    # размер шрифта чата
    assert [clamp_chat_font(v) for v in (None, "x", 3, 99, 16)] == [13, 13, 10, 26, 16]
    assert InferenceConfig.from_dict({"chat_font": 18}).chat_font == 18


def test_wardrobe_logic():
    """«Кто во что одет» (wardrobe.py): список из текста и обратно, справка в конце
    реплики героя, запрос учёта и его разбор (вещь не названа - не меняем, отдал
    другому - не «снято», прилагательное не считается), начальная одежда, файл диалога."""
    import json
    import wardrobe as w
    from sessions import normalize_snapshot
    st = w.parse_text("Мирэль: плащ, серебряные серьги; кольцо\n\nбез двоеточия\n"
                      "Роман: ничего\n: сирота\nМирэль: плащ, сапоги")
    assert st == {"Мирэль": ["плащ", "серебряные серьги", "кольцо", "сапоги"], "Роман": []}
    assert w.parse_text(w.format_text(st)) == st and w.has_items(st) and not w.has_items({"A": []})
    assert len(w.parse_text("A: " + ", ".join(str(i) for i in range(99)))["A"]) == w.MAX_ITEMS
    n = w.note(st, False, "ru")
    assert "Мирэль: плащ" in n and "Роман: ничего" in n and "снято" not in n.lower() and "раньше" not in n
    assert "верь репликам" in w.note(st, True) and "Currently" not in w.note(st, lang="en")
    assert "Note: currently worn" in w.note(st, lang="en")
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"},
            {"role": "assistant", "content": "a"}]
    out = w.add_note(msgs, "+N")
    assert out[1]["content"] == "u+N" and msgs[1]["content"] == "u" and out[2]["content"] == "a"
    # запрос учёта: список, снятое раньше, реплики; схема - по каждой вещи надето/снято
    gone = {"Мирэль": ["шапка"], "Роман": []}
    m = w.build_track_messages(st, gone, [("Роман", "Сними серьги."), ("Мирэль", "*Снимает серьги.*")])
    assert "Снято раньше. Мирэль: шапка" in m[1]["content"] and "Роман: Сними серьги." in m[1]["content"]
    sc = w.track_schema(st, gone)
    assert sc["properties"]["items"]["properties"]["Мирэль"]["required"] == ["плащ", "серебряные серьги",
                                                                            "кольцо", "сапоги", "шапка"]
    assert w.track_schema(st, gone, "en")["properties"]["items"]["properties"]["Мирэль"][
        "properties"]["плащ"]["enum"] == ["on", "off"]

    def reply(**kw):
        items = {"Мирэль": {x: "надето" for x in st["Мирэль"]}, "Роман": {}}
        for k, v in kw.items():
            items["Мирэль"][k.replace("_", " ")] = v
        return json.dumps({"items": items, "new": kw.pop("new", [])}, ensure_ascii=False)
    lines = [("Мирэль", "*Снимает серьги и кладёт в шкатулку.*")]
    new, g2, ch = w.apply_reply(reply(серебряные_серьги="снято"), st, gone, lines)
    assert ch and "серебряные серьги" not in new["Мирэль"] and g2["Мирэль"] == ["шапка", "серебряные серьги"]
    assert st["Мирэль"][1] == "серебряные серьги"                       # исходный список не трогаем
    # не названа в репликах - не меняем (ни «снято», ни «надето» из снятого)
    new, _g, ch = w.apply_reply(reply(кольцо="снято", шапка="надето"), st, gone, lines)
    assert not ch and new == st
    # «серебристый свет» - не серьги: прилагательное из названия не считается
    assert not w.named("серебряные серьги", "в серебристом свете луны")
    assert w.named("серебряные серьги", "поправляет серёжку") and w.named("кожаные перчатки", "стянула перчатку")
    # «разделась» - снято и не названное
    new, _g, ch = w.apply_reply(reply(плащ="снято", сапоги="снято"), st, gone, [("Мирэль", "Она разделась.")])
    assert ch and new["Мирэль"] == ["серебряные серьги", "кольцо"]
    # новая вещь, имя с префиксом, вернулась из снятого, отдал другому
    lines2 = [("Роман", "*Снимает свой плащ и надевает на неё шапку.*")]
    st2 = {"Мирэль": ["платье"], "Роман": ["плащ"]}
    r2 = json.dumps({"items": {"Мирэль": {"платье": "надето", "шапка": "надето"}, "Роман": {"плащ": "снято"}},
                     "new": [{"who": "Мирэль", "item": "Мирэль: плащ"}]}, ensure_ascii=False)
    new, g2, ch = w.apply_reply(r2, st2, {"Мирэль": ["шапка"], "Роман": []}, lines2)
    assert new == {"Мирэль": ["платье", "шапка", "плащ"], "Роман": []} and g2 == {"Мирэль": [], "Роман": []}
    # снятое возвращается, только если его надевают: «пальцы в перчатках» - не возврат
    st3, g3 = {"Мирэль": ["платье"]}, {"Мирэль": ["перчатки", "серьги"]}
    r3 = json.dumps({"items": {"Мирэль": {"платье": "надето", "перчатки": "надето", "серьги": "надето"}},
                     "new": []}, ensure_ascii=False)
    new, _g, ch = w.apply_reply(r3, st3, g3, [("Мирэль", "Пальцы в перчатках тянутся к фигуре. Серьги качнулись.")])
    assert not ch and new == st3
    new, _g, ch = w.apply_reply(r3, st3, g3, [("Мирэль", "*Натягивает перчатки.* Ну вот. Вдела серёжки.")])
    assert new == {"Мирэль": ["платье", "перчатки", "серьги"]}
    assert w.put_on("кольцо с рубином", "Он вернул кольцо ей на палец") and not w.put_on("кольцо", "Кольцо блестит")
    # вещь подали в одной фразе, надели в другой, не называя (ночной прогон, хижина, ход 26)
    st5 = {"Рейна": ["куртка", "нож"], "Дарен": ["плащ"]}
    g5 = {"Рейна": ["сапоги", "шарф"], "Дарен": ["жилет"]}

    def back(item, *ls, who="Рейна"):
        raw = json.dumps({"items": {who: {item: "надето"}}, "new": []}, ensure_ascii=False)
        return item in w.apply_reply(raw, st5, g5, list(ls))[0][who]
    give = ("Дарен", "*Подаёт ей высохшие сапоги.*\nТвои уже сухие.")
    assert back("сапоги", give, ("Рейна", "Охотница принимает обувь. Она быстро обувается. Она поправляет куртку."))
    assert back("шарф", ("Дарен", "Протягивает ей шарф."), ("Рейна", "Она молча накидывает его на плечи."))
    assert back("шарф", ("Дарен", "Возвращает шарф. Сам надевает его ей на шею."), ("Рейна", "Спасибо."))
    # подали, но не надела; надела другую вещь; обулся он сам; обувалась не после «подал»
    assert not back("сапоги", give, ("Рейна", "Она принимает обувь и ставит к печи."))
    assert not back("шарф", ("Дарен", "Протягивает ей шарф."), ("Рейна", "Она надевает куртку."))
    assert not back("сапоги", ("Дарен", "Подаёт ей сапоги. Потом обувается."), ("Рейна", "Спасибо."))
    assert not back("сапоги", ("Рейна", "Сапоги сохнут у печи."), ("Дарен", "Он обувается."))
    assert not back("шарф", ("Дарен", "Протягивает ей шарф."), ("Рейна", "Она обувается."))
    for bad in (None, "", "{", "[]", '{"items": 5, "new": "x"}', 7):
        assert w.apply_reply(bad, st, gone, lines)[2] is False, bad
    assert w.clean_gone({"Мирэль": ["шапка", "плащ", 5], "Чужой": ["x"], "Роман": "x"}, st) == {"Мирэль": ["шапка"]}
    # начальная одежда
    sm = w.build_suggest_messages(["Мирэль", "Роман"], "Метель, дом ювелира")
    assert "Мирэль, Роман" in sm[1]["content"] and "Метель" in sm[1]["content"]
    assert w.suggest_schema(["A", "B"])["required"] == ["A", "B"]
    assert w.parse_suggest('{"A": ["плащ", "Плащ", " сапоги. "], "C": ["x"]}', ["A", "B"]) == {"A": ["плащ", "сапоги"]}
    for bad in (None, "", "{", '{"A": []}', '{"A": "плащ"}'):
        assert w.parse_suggest(bad, ["A"]) == {}, bad
    assert w.options({"num_ctx": 8192, "temperature": 1, "num_gpu": None}, 100) == {
        "num_ctx": 8192, "temperature": 0, "num_predict": 100}
    # файл диалога: поле хранится, мусор не роняет загрузку
    d = normalize_snapshot({"history": [{"role": "user", "content": "x"}],
                            "wardrobe": {"on": 1, "text": "A: плащ", "gone": {"A": ["шапка", 3], 5: []},
                                         "upto": 99, "start": "A: плащ"}})
    assert d["wardrobe"] == {"on": True, "text": "A: плащ", "gone": {"A": ["шапка"]}, "upto": 1, "start": "A: плащ"}
    assert normalize_snapshot({"wardrobe": "мусор"})["wardrobe"] == {}
    assert normalize_snapshot({"wardrobe": {"gone": [], "start": 5}})["wardrobe"]["start"] is None


def test_quiet_logic():
    """Очередь тихих задач (quiet.py): когда сводка памяти пора / просрочена,
    какой кусок сворачивать, порядок задач."""
    import quiet
    # N=6: рубеж на 12 записях
    assert not quiet.fold_due(10, 0, 6) and quiet.fold_due(12, 0, 6)
    assert not quiet.fold_due(14, 12, 6) and not quiet.fold_due(24, 0, 0)
    # просрочено, когда не собрано 2 рубежа и больше
    assert quiet.fold_overdue(24, 0, 6) and not quiet.fold_overdue(24, 12, 6)
    assert not quiet.fold_overdue(100, 0, 0)
    # кусок - не больше N ходов
    assert quiet.fold_span(12, 0, 6) == (0, 12)
    assert quiet.fold_span(36, 0, 6) == (0, 12)
    assert quiet.fold_span(36, 24, 6) == (24, 36) and quiet.fold_span(30, 24, 6) is None
    # порядок: одежда -> сводка -> динамическая память; перед репликой - только сводка
    assert quiet.pick({"dyn": True, "fold": True, "wardrobe": True}) == "wardrobe"
    assert quiet.pick({"dyn": True, "fold": True}) == "fold"
    assert quiet.pick({"dyn": True, "wardrobe": True}, forced=True) is None
    assert quiet.pick({"fold": True, "wardrobe": True}, forced=True) == "fold"
    assert quiet.pick({}) is None
    assert quiet.attempt_key("fold", 0, 12) == quiet.attempt_key("fold", 0, 12) != quiet.attempt_key("fold", 0, 14)


def test_segment_clothes_rule():
    """Сводка памяти при включённом списке одежды не ведёт его второй раз."""
    import prompt_builder as pb
    seg = [{"role": "user", "content": "Сними серьги."}, {"role": "assistant", "content": "Сняла."}]
    m0 = pb.build_segment_summary_messages("", seg, hero="Роман", character="Мирэль")
    m1 = pb.build_segment_summary_messages("", seg, hero="Роман", character="Мирэль",
                                           clothes="Мирэль: платье; Роман: рубашка")
    assert "отдельный список" not in m0[1]["content"]
    u = m1[1]["content"]
    assert "отдельный список: Мирэль: платье; Роман: рубашка." in u and "подарили" in u
    assert u.index("отдельный список") < u.index("Последним предложением")   # перед правилом конца
    en = pb.build_segment_summary_messages("", seg, lang="en", clothes="Mirel: dress")
    assert "separate list: Mirel: dress." in en[1]["content"]
    assert m0[0] == m1[0]                                    # системный промпт тот же
    # проверка сводки кодом: «снятая вещь на ней» вычёркивается
    import wardrobe as w
    st, gone = {"Мирэль": ["платье", "кольцо"]}, {"Мирэль": ["серебряные серьги", "плащ"]}
    cases = {
        "Мирэль ответила, что серьги всё ещё на ней.": True,
        "Роман не заметил серьги-капельки в ушах Мирэль.": True,
        "Мирэль напомнила об обещании снять серьги, которые всё ещё были на ней.": True,
        "Серьги лежат в шкатулке на верстаке, Роман починит их к утру.": False,
        "Утром Мирэль снова надела серьги, и они блестели.": False,       # надевают заново
        "Мирэль сняла плащ и осталась в платье.": False,
        "Кольцо всё ещё на ней.": False,                                   # кольцо надето
        "Мирэль рассказала о перевале.": False,
    }
    for sent, drop in cases.items():
        txt, dropped = w.strip_gone_claims("Начало. " + sent + " Конец.", st, gone)
        assert bool(dropped) == drop, (sent, dropped)
        assert (sent in txt) != drop and txt.startswith("Начало.") and txt.endswith("Конец.")
    two = "А.\n\nСерьги всё ещё на ней.\nВ конце они у камина."
    assert w.strip_gone_claims(two, st, gone)[0] == "А.\n\nВ конце они у камина."
    assert w.strip_gone_claims("Серьги на ней.", st, {}) == ("Серьги на ней.", [])


def test_dyn_key_terms():
    """Динамическая память: список названий-«не забудь» из новых сводок."""
    import dynamic_memory as dm
    ev = ["Алексей сказал, что «Северянка» пришла утром. Он подарил Ярне браслет из Бергена. "
          "В субботу они поедут на маяк. Стоп-слово - «Шторм».",
          "Бар: Ярна злится. Алексей видел в Мурманске лиса."]
    terms = dm.key_terms(ev, "", ("Ярна", "Алексей"))
    assert terms[:2] == ["«Северянка»", "«Шторм»"], terms
    assert "субботу" in terms and "Бергена" in terms and "Мурманске" in terms, terms
    assert not any(x.startswith(("Ярн", "Алекс", "Бар", "Стоп", "Он", "В")) for x in terms), terms
    # уже есть в памяти - не повторяем
    assert "«Северянка»" not in dm.key_terms(ev, "- Корабль Алексея - «Северянка».", ("Ярна",))
    assert dm.key_terms([], "") == []
    # подсказка - только если попросили
    m0 = dm.build_messages("Ярна", "Алексей", "", ev, mode="delta", checklist=False)
    m1 = dm.build_messages("Ярна", "Алексей", "", ev, mode="delta")       # по умолчанию - включена
    assert "проверь каждое" not in m0[1]["content"] and "проверь каждое" in m1[1]["content"]
    assert "«Северянка», «Шторм»" in m1[1]["content"]


def run_all() -> int:
    # По порядку определения в файле, а не по алфавиту.
    tests = sorted(
        (v for k, v in globals().items()
         if k.startswith("test_") and callable(v)),
        key=lambda f: f.__code__.co_firstlineno,
    )

    total = len(tests)
    width = len(str(total))
    print("=" * 70)
    print(f"  Тесты Ollama RP  —  {total} шт.")
    print("=" * 70)

    failed = []
    for i, fn in enumerate(tests, 1):
        num = f"[{i:>{width}}/{total}]"
        print(f"\n{num} {fn.__name__}")
        print(f"{' ' * (len(num) + 1)}{_short_desc(fn)}")
        try:
            fn()
        except Exception as e:            # noqa: BLE001 — нам нужны все типы
            failed.append(fn.__name__)
            tb = traceback.extract_tb(e.__traceback__)[-1]
            print(f"{' ' * (len(num) + 1)}... УПАЛО")
            print(f"{' ' * (len(num) + 1)}{type(e).__name__}: {e}")
            print(f"{' ' * (len(num) + 1)}{Path(tb.filename).name}:{tb.lineno}  ->  {tb.line}")
        else:
            print(f"{' ' * (len(num) + 1)}... OK")

    print("\n" + "-" * 70)
    if failed:
        print(f"  ИТОГ: прошло {total - len(failed)} из {total}, УПАЛО {len(failed)}:")
        for name in failed:
            print(f"    - {name}")
        print("-" * 70)
        return 1
    print(f"  ИТОГ: прошло {total} из {total}. Всё зелёное.")
    print("-" * 70)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")   # ровный вывод и при перенаправлении
    except Exception:
        pass
    sys.exit(run_all())
