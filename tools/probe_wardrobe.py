"""«Кто во что одет»: живое окно + поддельный сервер Ollama (без видеокарты)."""
import os
SP = os.path.dirname(os.path.abspath(__file__))
src = open(SP + "/probe_group.py", encoding="utf-8").read().split("# ---------- 1) проверка состава ----------")[0]
OLD = "        if TK_ in props:\n"
assert src.count(OLD) == 1
src = src.replace(OLD, '''        if set(props) == {"items", "new"}:
            WD.append({"user": user, "options": p.get("options"), "props": props})
            t0 = time.time()
            while time.time() - t0 < WD_CFG["delay"]:
                time.sleep(0.05)
            items = {w: {x: ("снято" if x in WD_CFG["off"] else "надето") for x in v["required"]}
                     for w, v in props["items"]["properties"].items()}
            self._chunks([{"message": {"content": json.dumps({"items": items, "new": WD_CFG["new"]},
                                                             ensure_ascii=False)}, "done": False}, {"done": True}]); return
        if props and all(v.get("type") == "array" for v in props.values()) and "Участники:" in user:
            SUG.append({"user": user, "options": p.get("options"), "names": list(props)})
            obj = {n: ["плащ", "сапоги", "кольцо"] for n in props}
            self._chunks([{"message": {"content": json.dumps(obj, ensure_ascii=False)}, "done": False}, {"done": True}]); return
        if set(props) == {"action", "speech"}:
            DLG.append(p); n_ = len(DLG)
            self._chunks([{"message": {"content": json.dumps({"action": DLG_CFG["act"] or f"ждёт {n_}", "speech": f"Ответ номер {n_}, " + "абвгдежзиклмн"[n_ % 13] * 9 + "."}, ensure_ascii=False)}, "done": False}, {"done": True}]); return
''' + OLD)
WD, SUG, DLG = [], [], []
WD_CFG = {"delay": 0.0, "off": [], "new": []}
DLG_CFG = {"act": ""}
exec(src)
KN, HN = KS.name, app.active["protagonist"].name
import i18n  # noqa: E402,F401
import wardrobe  # noqa: E402

wd_idle = lambda: app._q_thread is None or not app._q_thread.is_alive()
last_user = lambda: DLG[-1]["messages"][-1]["content"]


def say(text):
    n = len(DLG)
    app.reply_box.delete("1.0", "end"); app.reply_box.insert("1.0", text); app._on_send()
    ok = pump(lambda: len(DLG) > n and not app.generating and wd_idle(), 400); pump(None, 5)
    return ok


# 1) «Диалог»: блок на сцене, свёрнут
app._on_mode_change("dialogue"); W("structured_dialogue").select()
app.active["character"] = KS; app._refresh_active_label(); pump(None, 5)
check("блок одежды виден в «Диалоге»", app.wardrobe_section.winfo_ismapped())
check("список свёрнут по умолчанию", not app._wd_body.winfo_ismapped())
app._wd_toggle(); pump(None, 5)
check("«▸ Одежда» раскрывает", app._wd_body.winfo_ismapped() and "Скрыть" in app._wd_toggle_btn.cget("text"))
rows = lambda: [n for n, _r, _b in app._wd_rows]
check("по полю на героя и персонажа", rows() == [HN, KN], rows())
app._wd_set_text(f"{KN}: шуба, ничего\nБорис: шапка"); pump(None, 3)
check("чужой в списке - своё поле, вещи на месте", rows() == [HN, KN, "Борис"]
      and app._wd_text() == f"{KN}: шуба\nБорис: шапка", (rows(), app._wd_text()))
app._wd_rows[2][2].delete("1.0", "end"); app._refresh_active_label(); pump(None, 3)
check("очищенное поле ушедшего пропало", rows() == [HN, KN], rows())
app._wd_set_text(f"{HN}: ничего"); pump(None, 3)
check("«ничего» сохраняется", app._wd_text() == f"{HN}: ничего"
      and wardrobe.parse_text(app._wd_text()) == {HN: []}, app._wd_text())
app._wd_set_text("")

# 2) «Предложить по сценарию»
app._wd_suggest(); pump(lambda: not app._wd_suggesting, 200)
check("предложение: строка на героя и персонажа", app._wd_text() == f"{HN}: плащ, сапоги, кольцо\n{KN}: плащ, сапоги, кольцо",
      app._wd_text())
check("в запросе предложения - имена", SUG and SUG[0]["names"] == [HN, KN], SUG[-1:])
check("контекст как у реплики", (SUG[0]["options"] or {}).get("num_ctx") == app._collect_inference_config(
    for_request=True).to_options().get("num_ctx"), SUG[0]["options"])

# 3) галка выключена - справки нет
say("Привет.")
check("галка выкл: справки нет, учёта нет", "Справка" not in last_user() and not WD)
app._wd_on_var.set(True)
say("Как ты?")
check("галка вкл: справка в конце реплики героя", last_user().endswith("Не описывай одежду без повода.]")
      and f"{KN}: плащ, сапоги, кольцо" in last_user(), last_user()[-300:])
check("в историю справка не попала", all("Справка" not in m["content"] for m in app.history))
check("до 3 реплик учёта нет", not WD)

# 4) третья реплика -> учёт; вещь не названа -> список прежний
WD_CFG["off"] = ["кольцо"]
say("Что нового?")
check("после 3 реплик - запрос учёта", len(WD) == 1 and "Сейчас надето" in WD[0]["user"], len(WD))
check("кольцо не названо в репликах - не снято", "кольцо" in app._wd_text())
check("учтено всё до конца истории", app._wd_upto == len(app.history), (app._wd_upto, len(app.history)))

# 5) названо -> снято; справка «список чуть раньше» на непосчитанных репликах
DLG_CFG["act"] = "снимает кольцо и кладёт на стол"
say("Раз."); check("список только что обновлён - без оговорки", "верь репликам" not in last_user())
say("Два."); check("список отстаёт - справка просит верить репликам", "верь репликам" in last_user())
say("Три.")
check("названо - снято", f"{KN}: плащ, сапоги" in app._wd_text() and app._wd_gone.get(KN) == ["кольцо"],
      (app._wd_text(), app._wd_gone))
DLG_CFG["act"] = ""; WD_CFG["off"] = []

# 6) ответил раньше, чем учёт закончился: учёт прерван, реплику не ждёт, повтор позже
say("А."); say("Б.")
WD_CFG["delay"] = 3.0
n = len(DLG); nwd = len(WD)
app.reply_box.insert("1.0", "В."); app._on_send()
pump(lambda: len(DLG) > n and not app.generating, 300)
check("учёт пошёл после реплики", len(WD) == nwd + 1 and not wd_idle())
t0 = time.time(); n = len(DLG)
app.reply_box.insert("1.0", "Г."); app._on_send()
pump(lambda: len(DLG) > n and not app.generating, 300)
check("новый ход не ждал учёта", time.time() - t0 < 2.5, round(time.time() - t0, 2))
# сразу после реплики: прерванный учёт ничего не записал, повтор (3 с) ещё идёт
check("прерванный учёт не сдвинул счётчик", app._wd_upto < len(app.history) - 2, (app._wd_upto, len(app.history)))
nwd = len(WD)
pump(lambda: wd_idle() and app._wd_upto == len(app.history), 600)     # до 18 с: повтор идёт 3 с
WD_CFG["delay"] = 0.0
# повтор после реплики «Г.» охватил и пропущенное (раньше проверка ждала его только
# после следующего хода и иногда падала, когда повтор успевал закончиться сам)
check("учёт повторился и охватил пропущенное", len(WD) == nwd + 1 and "Г." in WD[-1]["user"]
      and app._wd_upto == len(app.history), (len(WD) - nwd, WD[-1]["user"][-200:]))
say("Д.")

# 7) пользователь правит список, пока идёт учёт - его правка главнее
say("Е."); say("Ж.")
WD_CFG.update(delay=1.0, off=["плащ"]); DLG_CFG["act"] = "снимает плащ"
n = len(DLG); app.reply_box.insert("1.0", "З."); app._on_send()
pump(lambda: len(DLG) > n and not app.generating, 300)
app._wd_set_text(f"{HN}: свитер\n{KN}: платье, плащ")
pump(wd_idle, 200); pump(None, 5)
check("правка пользователя не затёрта", app._wd_text() == f"{HN}: свитер\n{KN}: платье, плащ", app._wd_text())
WD_CFG.update(delay=0.0, off=[]); DLG_CFG["act"] = ""

# 8) сохранение диалога и загрузка
snap = json.loads(json.dumps(app._session_snapshot(), ensure_ascii=False))
check("в снимке есть одежда", snap["wardrobe"]["on"] and snap["wardrobe"]["text"] == app._wd_text()
      and snap["wardrobe"]["start"] == f"{HN}: плащ, сапоги, кольцо\n{KN}: плащ, сапоги, кольцо", snap["wardrobe"])
text, upto, gone = app._wd_text(), app._wd_upto, dict(app._wd_gone)
app._wd_on_var.set(False); app._wd_set_text("мусор"); app._wd_upto = 0
app._session_apply(snap); pump(None, 5)
check("загрузка вернула список, галку и счётчик", app._wd_on_var.get() and app._wd_text() == text
      and app._wd_upto == upto and app._wd_gone == gone, (app._wd_text(), app._wd_upto, app._wd_gone))

# 9) смена языка не теряет поле
app._on_lang_change("EN"); pump(None, 10)
check("EN: список и галка на месте", app._wd_text() == text and app._wd_on_var.get()
      and app._wd_toggle_btn.cget("text") in ("▸ Clothes", "▾ Hide"), app._wd_text())
app._on_lang_change("RU"); pump(None, 10)

# 10) «Очистить» - список к началу
app._on_clear(); pump(None, 5)
check("«Очистить» вернул начальный список", app._wd_text() == f"{HN}: плащ, сапоги, кольцо\n{KN}: плащ, сапоги, кольцо"
      and app._wd_upto == 0 and app._wd_gone == {}, app._wd_text())

# 11) «Группа»: справка в запросе реплики
app._on_mode_change("group"); pump(None, 5)
check("блок одежды виден в «Группе»", app.wardrobe_section.winfo_ismapped())
check("галка эмоций - на «Сцене» у одежды и это настройка emote_emotions",
      app._emo_chk.winfo_ismapped() and app._inf_widgets["emote_emotions"][1] is app._emo_chk
      and app._emo_chk.master is app.wardrobe_section)
app._emo_chk.deselect()
check("снятая галка эмоций уходит в настройки", app._collect_inference_config().emote_emotions is False)
app._emo_chk.select()
check("в «Группе» поля и у второго персонажа", len(rows()) >= 3 and rows()[:2] == [HN, KN], rows())
check("колесо мыши не крутит ползунки «Группы»",
      not app._group_len_slider._canvas.bind("<MouseWheel>"))
n0 = hero("Здравствуйте.", KN)
pump(lambda: len(REQS) > n0 and idle(), 400)
check("«Группа»: справка в запросе", any("Справка: сейчас надето" in r["user"] for r in REQS[n0:]), REQS[-1]["user"][-200:])
app._on_mode_change("story"); pump(None, 5)
check("в «Истории» блока нет", not app.wardrobe_section.winfo_ismapped())

check("ошибок Tk нет", not TK, TK[:2])
print("\nИТОГ:", "всё в порядке" if not BUGS else f"{len(BUGS)} ошибок: {BUGS}")
sys.stdout.flush(); os._exit(0)
