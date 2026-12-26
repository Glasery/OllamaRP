"""«История» по частям и шрифт чата: живое окно + поддельный сервер Ollama (без видеокарты).
По частям: probe_story.py 1,2,3 - только эти разделы (можно несколькими процессами сразу)."""
import os
SP = os.path.dirname(os.path.abspath(__file__))
src = open(SP + "/probe_group.py", encoding="utf-8").read().split("# ---------- 1) проверка состава ----------")[0]
OLD = "        if TK_ in props:\n"
assert src.count(OLD) == 1
src = src.replace(OLD, '''        def one(x): self._chunks([{"message": {"content": x}, "done": False}, {"done": True}])
        if set(props) == {"background", "stages"}:
            PLANS.append(p)
            k = props["stages"]["minItems"]
            one(json.dumps({"background": "ИСХОДНОЕ", "stages": [{"title": f"План{i}", "desc": f"Событие{i}", "cond": f"Итог{i}"} for i in range(k)]}, ensure_ascii=False)); return
        if set(props) == {"absent", "done"}:
            JUDGE.append(p); v = CFG["judge"].pop(0) if CFG["judge"] else True
            one(json.dumps({"absent": "" if v else "НЕХВАТКА", "done": v}, ensure_ascii=False)); return
        if "Задание автора" in user:
            PARTS.append(p); k = len(PARTS)
            txt = CFG["text"](k) if CFG["text"] else part_text(k)
            self._chunks([{"message": {"content": txt[i:i + 200]}, "done": False} for i in range(0, len(txt), 200)] + [{"done": True}], delay=CFG["delay"]); return
        if "Выпиши из нового куска" in sysm: RECAP.append(p)
        if "напиши историю целиком" in sysm.lower():
            SINGLE.append(p); one("Короткая история одним куском."); return
''' + OLD)
PLANS, JUDGE, PARTS, RECAP, SINGLE = [], [], [], [], []
CFG = {"judge": [], "text": None, "delay": 0.0}


def part_text(k, n=6):
    import random
    r = random.Random(k)
    w = "лес река камень ветер огонь дорога башня туман сад мост ночь звезда книга нож замок вино хлеб песок гроза тень".split()
    return "\n\n".join(" ".join(r.choice(w) for _ in range(55)).capitalize() + f" ч{k}а{j}." for j in range(n))


exec(src)
import i18n  # noqa: E402
import story_run  # noqa: E402
from models import Scenario  # noqa: E402

task = lambda i=-1: PARTS[i]["messages"][-1]["content"]
system = lambda i=-1: PARTS[i]["messages"][0]["content"]
done = lambda: app._sr is None and not app.generating and not app._rebuilding
chat = lambda: app.chat_box.get("1.0", "end-1c")

want = lambda k: len(sys.argv) < 2 or str(k) in sys.argv[1].split(",")


def run(n=3000):
    app._on_send(); ok = pump(done, n); pump(None, 5); return ok


def fresh(size, scn=None, judge=(), text=None, delay=0.0):
    for x in (PLANS, JUDGE, PARTS, RECAP, SINGLE): x.clear()
    CFG.update(judge=list(judge), text=text, delay=delay)
    app._on_clear()
    app.active["scenario"] = scn; app._story = story_run.blank()
    app.story_size_var.set(i18n.story_size_choices("—")[size])
    app._stage_refresh()


app._on_mode_change("story"); app.story_characters = [KS]; setw("num_ctx", "16384"); setw("num_predict", "")
ST = [{"title": "Встреча", "desc": "Они встретились", "cond": "Они познакомились"},
      {"title": "Ссора", "desc": "Они поссорились", "cond": "Она ушла"},
      {"title": "Мир", "desc": "Они помирились", "cond": "Они обнялись"}]
scn = lambda **k: Scenario.from_dict({"name": "s", "base_scenario": "Деревня зимой.", "staged": True,
                                      "stages": [dict(s, **k) for s in ST]})

if want(1):  # этапы пресета, средний размер: пишет, пока не пройдены все
    fresh(2, scn(), judge=[True, False, True, True])
    check("индикатор этапа виден", app._stage_bar.winfo_manager() == "pack" and "1/3" in app._stage_label.cget("text"),
          app._stage_label.cget("text"))
    check("цепочка дошла до конца", run() and app._stage["done"], app._stage)
    check("план не просили, частей 4 (этап 2 - дважды)", not PLANS and len(PARTS) == 4 and len(JUDGE) == 4,
          (len(PLANS), len(PARTS), len(JUDGE)))
    check("в 1-й части нет будущего", "Они встретились" in task(0) and "поссорились" not in task(0) + system(0)
          and "помирились" not in task(0) + system(0))
    check("замечание редактора ушло в следующую часть", "НЕХВАТКА" in task(2) and "НЕХВАТКА" not in task(3))
    check("концовку просят только в последней", ["концовку" in task(i) for i in range(4)] == [False] * 3 + [True])
    check("в запросе прошлые части дословно", "ч1а0" in json.dumps(PARTS[-1]["messages"], ensure_ascii=False))
    check("роли чередуются", all(a["role"] != b["role"] for a, b in zip(app.history, app.history[1:])) and len(app.history) == 8)
    check("служебного задания нет в истории и чате", "Задание автора" not in chat() + json.dumps(app.history, ensure_ascii=False))
    check("чат = все части, между ними отступ", all(f"ч{k}а{j}." in chat() for k in range(1, 5) for j in range(6))
          and "ч1а5.\n\n" in chat() and "\n\n\n\n" not in chat(), repr(chat()[:200]))
    check("предел ответа задан, num_ctx один и тот же", PARTS[0]["options"]["num_predict"] == story_run.PART_TOKENS
          and {p["options"]["num_ctx"] for p in PARTS + JUDGE} == {16384})
    check("окно свободно", idle() and "закончен" in app.gen_status.cget("text"), app.gen_status.cget("text"))

if want(2):  # закончили -> «Продолжить»: новый план, продолжение
    n = len(PARTS); run()
    check("после конца - план продолжения", len(PLANS) == 1 and len(PARTS) > n and app._story["begin"] == 8
          and "ДАЛЬШЕ" in PLANS[0]["messages"][-1]["content"] and "Событие0" in task(n), (len(PLANS), app._story["begin"]))

if want(3):  # без этапов: план; сценарий заменён исходной ситуацией
    fresh(3, Scenario(name="s", base_scenario="ФИНАЛ-СЕКРЕТ")); run()
    check("план на 5 этапов", len(PLANS) == 1 and len(app._story["plan"]["stages"]) == 5 and app._stage["done"])
    check("сценарий целиком писателю не виден", "ИСХОДНОЕ" in system(0) and "ФИНАЛ-СЕКРЕТ" not in system(0)
          and "ФИНАЛ-СЕКРЕТ" in PLANS[0]["messages"][0]["content"])
    check("объём не меньше заданного", story_run.paras(story_run.text_of(app.history)) >= 23,
          story_run.paras(story_run.text_of(app.history)))

if want(4):  # длинная: старое сворачивается в пересказ, запрос влезает
    fresh(5); setw("num_ctx", "8192"); run(9000)
    check("самая длинная: 10 этапов, ~100 абзацев", app._stage["done"] and len(app._story["plan"]["stages"]) == 10
          and story_run.paras(story_run.text_of(app.history)) >= 85, (app._stage, story_run.paras(story_run.text_of(app.history))))
    check("пересказ собирался", len(RECAP) > 2 and "Сводка" in app.story_recap, len(RECAP))
    big = max(gui.estimate_tokens(p["messages"]) + p["options"]["num_predict"] for p in PARTS)
    check("запросы влезают в контекст", big <= 8192, big)
    setw("num_ctx", "16384")

if want(5):  # короткая сцена / галка выключена - один запрос; этапы одним списком
    fresh(1); run(); check("короткая сцена - один запрос", len(SINGLE) == 1 and not PARTS)
    fresh(3, scn()); app._story_parts_var.set(False); run()
    check("галка выкл: один запрос со всеми событиями", len(SINGLE) == 1 and not PARTS
          and all(s["desc"] in SINGLE[0]["messages"][0]["content"] for s in ST)
          and "НЕ конец" not in json.dumps(SINGLE[0]["messages"], ensure_ascii=False))
    app._story_parts_var.set(True)

if want(6):  # пауза на невыполненном условии и продолжение с указанием
    fresh(2, scn(on_max="pause"), judge=[False] * 4); run()
    check("пауза: ждёт автора", app._stage["paused"] and app._stage["idx"] == 0 and "НЕХВАТКА" in chat() and idle(), app._stage)
    app.story_input.insert("1.0", "ПОЖЕЛАНИЕ"); n = len(PARTS); run()
    check("указание автора дошло", "ПОЖЕЛАНИЕ" in task(n) and "ПОЖЕЛАНИЕ" in chat() and app._stage["done"])

if want(7):  # «Стоп» посреди части, продолжение с того же этапа
    fresh(2, scn(), delay=0.25)
    app._on_send(); pump(lambda: len(PARTS) == 2 and "ч2а0" in chat(), 900); app._on_stop(); pump(done, 300); pump(None, 5)
    check("стоп останавливает цепочку", len(PARTS) == 2 and idle() and not app._stage["done"], len(PARTS))
    k = app._stage["idx"]; CFG["delay"] = 0.0; run()
    check("продолжение с того же этапа", f"«{ST[k]['title']}»" in task(2) and app._stage["done"] and not PLANS)
    check("роли чередуются после стопа", all(a["role"] != b["role"] for a, b in zip(app.history, app.history[1:])))

if want(8):  # служебное и повторы вычищены с экрана; сплошной повтор - остановка
    P = part_text(1)
    fresh(2, scn(), text=lambda k: "## Часть 1\n\n" + P + "\n\nПродолжение следует...")
    run()
    check("служебные строки убраны", "Часть 1" not in chat() and "следует" not in chat() and "ч1а5." in chat(), repr(chat()[-200:]))
    check("повтор не записан, остановилась сама", len(app.history) == 2 and len(PARTS) == 1 + story_run.MAX_FAILS
          and "повторяет" in chat() and chat().count("ч1а0.") == 1, (len(app.history), len(PARTS), chat().count("ч1а0.")))

if want(9):  # «Дальше ▶» во время письма; отмотка вверх не сбивается
    fresh(3, scn(), judge=[False] * 20, delay=0.2)
    app._on_send(); pump(lambda: len(PARTS) == 2 and "ч2а0" in chat(), 900)
    app._on_stage_next(); app.chat_box.yview_moveto(0.0); pump(lambda: len(PARTS) == 3, 900)
    check("«Дальше» - следующий этап после части", app._stage["idx"] == 1 and "«Ссора»" in task(2), app._stage)
    pump(None, 30); check("отмотали вверх - не дёргает", app.chat_box.yview()[0] < 0.05, app.chat_box.yview())

if want(10):  # сменили режим на ходу: цепочка кончилась
    app._on_mode_change("dialogue"); n = len(PARTS); pump(lambda: not app.generating, 300); pump(None, 40)
    check("смена режима останавливает", app._sr is None and len(PARTS) == n and idle())
    app._on_mode_change("story")

if want(11):  # сохранение: план и этап возвращаются
    fresh(3); run(); snap = json.loads(json.dumps(app._session_snapshot()))
    app._stage = {**app._stage, "done": False}; snap2 = json.loads(json.dumps(app._session_snapshot()))
    import sessions  # noqa: E402
    story = app._story; app._on_clear()
    app._session_apply(sessions.normalize_snapshot(snap2)); pump(None, 5)
    check("план пережил сохранение", app._story == story and app._stage["idx"] == 4 and "5/5" in app._stage_label.cget("text"),
          (app._stage, app._stage_label.cget("text")))
    check("старое сохранение без новых полей", sessions.normalize_snapshot({})["story_parts"] is True)

if want(12):  # шрифт чата
    f = lambda w: w.cget("font").cget("size")
    h0 = app.act_box.cget("height")
    for _ in range(5): app._chat_zoom(1)
    pump(None, 40)
    check("A+ меняет чат и все поля", {f(w) for w in (app.chat_box, app.act_box, app.reply_box, app.story_input, app.chat_msg_box)} == {18})
    check("курсив и имена - того же размера", app._chat_italic.cget("size") == app._chat_bold.cget("size")
          == gui.tkfont.Font(font=app.chat_box._textbox.cget("font")).actual("size"), app._chat_italic.cget("size"))
    check("поля ввода выше", app.act_box.cget("height") > h0)
    check("размер записан", st.load_settings().chat_font == 18, st.load_settings().chat_font)
    app._on_lang_change("EN"); pump(None, 10)
    check("смена языка не сбрасывает", app._chat_fs == 18 and f(app.chat_box) == 18 and app._story_parts_var.get())
    app._on_lang_change("RU"); pump(None, 10)
    app._chat_zoom(0); check("Ctrl+0 - обычный", f(app.chat_box) == 13 and app.act_box.cget("height") == h0)
    if os.environ.get("SHOT"):
        from PIL import ImageGrab
        app._on_mode_change("story"); app._chat_zoom(3); app.attributes("-topmost", True); pump(None, 20)
        x, y = app.winfo_rootx(), app.winfo_rooty()
        ImageGrab.grab((x, y, x + app.winfo_width(), y + app.winfo_height())).save(os.environ["SHOT"])
if want(13):  # свой минимум абзацев и предел дописываний
    two = lambda **k: Scenario.from_dict({"name": "s", "base_scenario": "Деревня.", "staged": True, "stages": [dict(ST[0], **k), ST[1]]})
    fresh(0, two(paras=20, regen=5)); run()
    on1 = [i for i in range(len(PARTS)) if "«Встреча»" in task(i)]
    check("минимум 20 абзацев: этап дописан до минимума", len(on1) == 4 and app._stage["done"], on1)
    check("каждый ответ проверен", len(JUDGE) == len(PARTS), (len(JUDGE), len(PARTS)))
    check("всего = минимум + доля второго этапа", story_run.total_paras(0, two(paras=20).stages) == 28)
    fresh(0, two(paras=30, regen=1, on_max="pause")); run()
    check("дописывания кончились - пауза с объяснением", len(PARTS) == 2 and app._stage["paused"] and "абзацев 12 из 30" in chat(),
          (len(PARTS), chat()[-300:]))
    check("мало дописываний - просим части крупнее", "14–16" in task(0) and PARTS[0]["options"]["num_predict"] > story_run.PART_TOKENS, task(0)[:200])
    check("индикатор: абзацы, не реплики", "абзацев 12/30" in app._stage_label.cget("text"), app._stage_label.cget("text"))
    n = len(PARTS); app._on_send(); pump(done, 900); pump(None, 5)
    check("«Продолжить» после паузы даёт ещё попытки", len(PARTS) == n + 1 and app._stage["paused"], len(PARTS))
    fresh(0, two(regen=0), judge=[False]); run()
    check("0 дописываний - одна часть на этап", ["«Встреча»" in task(i) for i in range(len(PARTS))].count(True) == 1 and app._stage["done"], len(PARTS))
    fresh(0, two(check=False)); run()
    check("проверка выключена - редактора не спрашивают", JUDGE and all("Этап: Ссора" in p["messages"][-1]["content"] for p in JUDGE) and app._stage["done"], len(JUDGE))

if want(14):  # редактор этапов: вид «История» / «Диалог»
    s0 = Scenario.from_dict({"name": "ред", "base_scenario": "б", "staged": True, "stages": [dict(ST[0], min=3, max=9, on_max="stay"), ST[1]]})
    dlg = preset_ui.PresetEditDialog(app, "scenario", obj=s0, store=st); pump(None, 10)
    r = lambda i=0: dlg._stg_rows[i]
    check("из «Истории» - поля рассказа", dlg._stg_view == "story" and "paras" in r() and "min" not in r() and not dlg._stg_top.winfo_ismapped())
    check("пусто = авто", r()["paras"].get() == "" and r()["regen"].get() == "")
    r()["paras"].insert(0, "15"); r()["regen"].insert(0, "4")
    if os.environ.get("SHOT"):
        from PIL import ImageGrab
        dlg.attributes("-topmost", True); pump(None, 20)
        dlg._stg_box.master._parent_canvas.yview_moveto(0.42)
        pump(None, 20); x, y = dlg.winfo_rootx(), dlg.winfo_rooty()
        ImageGrab.grab((x, y, x + dlg.winfo_width(), y + dlg.winfo_height())).save(os.environ["SHOT"])
    dlg._stg_view_seg.set("Диалог и Группа"); dlg._stg_view_changed("Диалог и Группа"); pump(None, 5)
    check("«Диалог»: прежние поля", "min" in r() and "paras" not in r() and dlg._stg_top.winfo_ismapped() and r()["min"].get() == "3")
    got = Scenario.from_dict({"name": "x", **dlg._stages_to_save()}).stages
    check("всё сохранилось, чужие поля целы", (got[0]["paras"], got[0]["regen"], got[0]["min"], got[0]["max"], got[0]["on_max"], got[0]["cond"])
          == (15, 4, 3, 9, "stay", ST[0]["cond"]) and got[1]["regen"] is None, got)
    dlg.destroy(); app._on_mode_change("dialogue")
    dlg = preset_ui.PresetEditDialog(app, "scenario", obj=s0, store=st); pump(None, 5)
    check("из «Диалога» - поля диалога", dlg._stg_view == "dialogue"); dlg.destroy(); pump(None, 3)
check("ошибок Tk нет", not TK, TK[:2]); check("окон с ошибками нет", not MSG, MSG[:3])
print("ИТОГ:", "всё зелёное" if not BUGS else f"багов {len(BUGS)}: {BUGS}")
sys.stdout.flush()
os._exit(bool(BUGS))
