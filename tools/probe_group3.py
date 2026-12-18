"""«Группа» на троих: живое окно приложения + поддельный сервер Ollama."""
import sys, os
SP = os.path.dirname(os.path.abspath(__file__))
src = open(SP + "/probe_group.py", encoding="utf-8").read()
exec(src.split("# ---------- 1) проверка состава ----------")[0])

labels = lambda: app.active_label.cget("text")
menu = lambda: list(app._group_to_menu.cget("values"))
# 1) по умолчанию третьего нет - сцена прежняя
check("слот третьего виден, выбран «—»", app.block_rows["character3"].winfo_manager() != ""
      and app.block_menus["character3"][1].get() == gui.NONE_CHOICE and app.active["character3"] is None)
check("без третьего: адресаты прежние", menu() == ["Ксана", "Лайрис", "Всем"], menu())
check("без третьего: в строке сцены его нет", "Третий" not in labels(), labels())
check("без третьего: его «Заглушить» неактивно", str(app._mute_switches["character3"].cget("state")) == "disabled")

# 2) выбираем третьего
st.upsert_character(Character(name="Мира", personality="весёлая воровка"))
app._after_manager_change("character3")
app.block_menus["character3"][1].set("Мира"); app._on_select_preset("character3", "Мира")
MI = app.active["character3"]
check("третий выбран: адресаты", menu() == ["Ксана", "Лайрис", "Мира", "Всем"], menu())
check("третий в строке сцены", "Третий: Мира" in labels(), labels())
PLAN.clear(); PLAN.update({"Ксана": ["все"], "Лайрис": ["все"], "Мира": ["Виктар"]})
n = hero("Привет всем", "Всем"); pump(lambda: idle() and len(REQS) >= n + 3, 600)
check("«Всем»: ответили все трое", speakers(n)[:3] == ["Ксана", "Лайрис", "Мира"], speakers(n))
check("в промпте три карточки", all(x in REQS[n]["system"] for x in ("надменная эльфийка", "весёлая воровка", "Ксана")))
check("system-промпт одинаков для всех троих (кэш)", len({r["system"] for r in REQS[n:n + 3]}) == 1)
check("адресаты третьей: герой, две другие, все", REQS[n + 2]["enum"] == ["Виктар", "Ксана", "Лайрис", "все"], REQS[n + 2]["enum"])
n = hero("Мира, ты тут?", "Мира"); pump(lambda: idle() and len(REQS) > n, 400)
check("обращение к третьей: отвечает она, ждём героя", speakers(n) == ["Мира"], speakers(n))

# 3) двое говорят только друг с другом - третья всё равно вступает
PLAN.clear(); PLAN.update({"Ксана": ["Лайрис"], "Лайрис": ["Ксана"], "Мира": ["Ксана"]})
app._group_turns_var.set("12"); n = len(REQS); app._on_group_auto()
pump(lambda: idle() and len(REQS) >= n + 12, 1200)
sp = speakers(n)
check("автодиалог 12 реплик, третья не забыта", len(sp) == 12 and sp.count("Мира") >= 2, sp)
check("никто не говорит дважды подряд", all(a != b for a, b in zip(sp, sp[1:])), sp)

# 4) заглушение на троих
app._mute_vars["character2"].set(True); app._on_group_mute("character2")
check("заглушена одна из троих: остались двое и «Всем»", menu() == ["Ксана", "Мира", "Всем"], menu())
MSG.clear(); app._group_turns_var.set("4"); n = len(REQS); app._on_group_auto()
pump(lambda: idle() and len(REQS) >= n + 4, 600)
check("автодиалог вдвоём при заглушённой третьей работает", set(speakers(n)) == {"Ксана", "Мира"} and not MSG, (speakers(n), MSG))
check("карточки заглушённой в промпте нет", "надменная эльфийка" not in REQS[-1]["system"])
app._mute_vars["protagonist"].set(True); app._on_group_mute("protagonist")
check("героя можно заглушить, пока в сцене двое", app._group_muted["protagonist"])
MSG.clear(); app._mute_vars["character3"].set(True); app._on_group_mute("character3")
check("при заглушённом герое двоих в сцене не тронуть", MSG and not app._group_muted["character3"], MSG)
app._mute_vars["protagonist"].set(False); app._on_group_mute("protagonist")
app._mute_vars["character3"].set(True); app._on_group_mute("character3")
check("заглушены двое: остаётся одна", menu() == ["Ксана"], menu())
MSG.clear(); app._on_group_auto()
check("авто с одной: предупреждение с именами обеих", MSG and "Лайрис, Мира" in MSG[0], MSG)
MSG.clear(); app._mute_vars["character"].set(True); app._on_group_mute("character")
check("заглушить всех нельзя", MSG and not app._group_muted["character"], MSG)

# 5) сохранение
meta = app.sessions.save(app._session_snapshot(), "tri")
app._on_select_preset("character3", gui.NONE_CHOICE)
check("третью убрали: её заглушение снято", app.active["character3"] is None and not app._group_muted["character3"])
ok = app._session_load(meta["id"])
check("сохранение вернуло третью и заглушения", ok and app.active["character3"].id == MI.id
      and app._group_muted["character2"] and app._group_muted["character3"], app._group_muted)
for b in ("character2", "character3"):
    app._mute_vars[b].set(False); app._on_group_mute(b)
old = app._session_snapshot(); old["scene"].pop("character3")
app._session_apply(old)
check("старое сохранение (без слота) загружается: третьего нет",
      app.active["character3"] is None and menu() == ["Ксана", "Лайрис", "Всем"], menu())

# 6) память и динамическая память
app._on_clear_all(); REQS.clear(); HIDDEN.clear()
for c in (KS, LA, MI):
    dm.set_state(c, "update"); st.upsert_character(c)
app.active.update(character=KS, character2=LA, character3=MI); app._refresh_active_label()
setw("digest_window", "3"); app._group_turns_var.set("16")
PLAN.clear(); PLAN.update({"Ксана": ["Лайрис"], "Лайрис": ["Мира"], "Мира": ["Ксана"]})
app._on_group_auto(); pump(lambda: idle() and len(REQS) >= 16, 1800)
check("память диалога собралась", app.digested_upto > 0 and "seg" in HIDDEN, (app.digested_upto, HIDDEN))
check("динамическая память: очередь на каждую", len(app.dyn_q) == 3, list(app.dyn_q))
check("после сборки в запросе остаются свежие реплики всех троих",
      all(f"{x} →" in REQS[-1]["user"] for x in ("Ксана", "Лайрис", "Мира")), REQS[-1]["user"][:500])

# 7) эмотиконы/фото: справа - говоривший последним из 2-го и 3-го
app._emote_advance("character3")
check("справа третья, когда говорит она", app._side_owner("character") == "character3" and app._owner_side("character2") is None)
app._emote_advance("character2")
check("справа вторая, когда говорит она", app._side_owner("character") == "character2" and app._owner_side("character") == "left")

# 8) язык, режимы
app.block_menus["character3"][1].set("Мира")
app._lang_seg.set("EN"); app._on_lang_change("EN"); pump(lambda: True, 40)
check("EN: третья осталась выбранной", app.block_menus["character3"][1].get() == "Мира" and "Third: Мира" in labels(), labels())
app._lang_seg.set("RU"); app._on_lang_change("RU"); pump(lambda: True, 40)
app._on_mode_change("dialogue")
check("в «Диалоге» слота третьего нет", app.block_rows["character3"].winfo_manager() == "")

print("\nисключений Tk:", len(TK), TK[:2])
print("ИТОГ: багов:", len(BUGS), BUGS)
try: app._on_close()
except Exception: pass
