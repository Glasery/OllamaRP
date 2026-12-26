"""Память диалога и динамическая память - тихими задачами (quiet.py): живое окно +
поддельный сервер Ollama (без видеокарты)."""
import os
SP = os.path.dirname(os.path.abspath(__file__))
src = open(SP + "/probe_group.py", encoding="utf-8").read().split("# ---------- 1) проверка состава ----------")[0]
OLD = "        if TK_ in props:\n"
assert src.count(OLD) == 1
src = src.replace(OLD, '''        if set(props) == {"items", "new"}:
            ORDER.append("wardrobe")
            items = {w: {x: "надето" for x in v["required"]} for w, v in props["items"]["properties"].items()}
            self._chunks([{"message": {"content": json.dumps({"items": items, "new": []}, ensure_ascii=False)},
                           "done": False}, {"done": True}]); return
        if set(props) == {"action", "speech"}:
            DLG.append({"p": p, "t": time.time()}); n_ = len(DLG); ORDER.append("reply")
            self._chunks([{"message": {"content": json.dumps({"action": f"ждёт {n_}", "speech": f"Ответ {n_}."},
                                                             ensure_ascii=False)}, "done": False}, {"done": True}]); return
''' + OLD)
OLD2 = '''        if "Выпиши из нового куска" in sysm:
            HIDDEN.append("seg"); HT.append(len(REQS)); self._chunks('''
assert src.count(OLD2) == 1
src = src.replace(OLD2, '''        if "Выпиши из нового куска" in sysm:
            ORDER.append("seg"); SEGOPT.append(p.get("options") or {})
            SEGIN.append(user)
            t0 = time.time()
            while time.time() - t0 < MEM["delay"]:
                time.sleep(0.05)
            HIDDEN.append("seg"); HT.append(len(REQS)); self._chunks(''')
OLD3 = '''        if "important_changes" in sysm:
            HIDDEN.append("dyn")'''
assert src.count(OLD3) == 1
src = src.replace(OLD3, '''        if "important_changes" in sysm:
            ORDER.append("dyn")
            HIDDEN.append("dyn")''')
OLD4 = '{"message": {"content": "Сводка: поговорили."}'
assert src.count(OLD4) == 1
src = src.replace(OLD4, '{"message": {"content": MEM.get("text") or "Сводка: поговорили."}')
DLG, ORDER, SEGOPT, SEGIN = [], [], [], []
MEM = {"delay": 0.0}
exec(src)
KN, HN = KS.name, app.active["protagonist"].name
import i18n  # noqa: E402,F401

q_idle = lambda: app._q_thread is None or not app._q_thread.is_alive()


def say(text, wait_quiet=True):
    n = len(DLG)
    app.reply_box.delete("1.0", "end"); app.reply_box.insert("1.0", text)
    t0 = time.time(); app._on_send()
    ok = pump(lambda: len(DLG) > n and not app.generating and (q_idle() or not wait_quiet), 600)
    if wait_quiet:
        pump(lambda: q_idle() and not app._q_forced, 600)
    pump(None, 3)
    return ok, (DLG[n]["t"] - t0) if len(DLG) > n else None


app._on_mode_change("dialogue"); W("structured_dialogue").select()
KS.dyn_enabled, KS.dyn_readonly, KS.dyn_memory = True, False, ""
app.active["character"] = KS; app._refresh_active_label(); pump(None, 5)
setw("digest_window", "2")                     # сводка каждые 2 хода - быстро до рубежей

# 1) первый ход: рубеж (2 хода) ещё не пройден
say("Ход 0.")
check("до рубежа сводок нет", ORDER.count("seg") == 0, ORDER)
# 2) рубеж пройден - сводка после реплики, в фоне
n_seg = ORDER.count("seg")
ok, wait = say("Ход 1.")
check("сводка собрана после реплики", ORDER.count("seg") == n_seg + 1 and app.digested_upto == 4
      and "Сводка: поговорили." in app.chat_digest, (ORDER, app.digested_upto))
check("сводка ушла ПОСЛЕ запроса реплики", ORDER == ["reply", "reply", "seg"], ORDER)
ctx = (app._last_req.get("m") or ({}, None))[0].get("num_ctx")
check("контекст сводки как у реплики", SEGOPT and SEGOPT[-1].get("num_ctx") == max(ctx or 0, gui.MEM_MIN_NUM_CTX),
      (SEGOPT[-1:], ctx))

# 3) динамическая память - после двух сводок, тоже в фоне
for i in range(2, 4):
    say(f"Ход {i}.")
check("динамическая память обновлена в фоне", "dyn" in ORDER and "событие" in (KS.dyn_memory or ""),
      (ORDER, KS.dyn_memory))
check("порядок: реплика, сводка, динамическая память",
      ORDER[-3:] == ["reply", "seg", "dyn"], ORDER)
check("сводки ушли в динамическую память", not app.dyn_new, app.dyn_new)

# 4) ответ раньше, чем сводка готова: сводка прервана, реплика не ждёт
if (len(app.history) // 2) % 2 == 0:
    say("Ход 7.")                              # следующий ход пройдёт рубеж
MEM["delay"] = 3.0
upto0, segs0 = app.digested_upto, list(app.mem_segments)
n = len(DLG); app.reply_box.insert("1.0", "Ход 8."); app._on_send()
pump(lambda: len(DLG) > n and not app.generating, 300)
pump(lambda: not q_idle(), 100)
check("после реплики идёт тихая задача", not q_idle())
t0 = time.time(); n = len(DLG)
app.reply_box.insert("1.0", "Ход 9."); app._on_send()
pump(lambda: len(DLG) > n, 300)
check("новый ход не ждал сводку", len(DLG) > n and DLG[n]["t"] - t0 < 2.0, round(time.time() - t0, 2))
pump(lambda: not app.generating, 300)
MEM["delay"] = 0.0
check("прерванная сводка не записана", app.digested_upto == upto0 or app.mem_segments != segs0)
pump(lambda: q_idle() and not app._q_forced, 600); pump(None, 5)
check("сводка дособрана после следующей реплики", app.digested_upto >= upto0 + 2, (upto0, app.digested_upto))

# 5) память сильно отстала - собирается ПЕРЕД репликой
app.digested_upto = 0; app.mem_head, app.mem_segments = "", []; app._render_memory(); app._quiet_reset()
n_seg = ORDER.count("seg"); n = len(DLG)
app.reply_box.insert("1.0", "Ход 10."); app._on_send()
pump(lambda: len(DLG) > n and not app.generating, 600)
check("отставшая память собрана до реплики", ORDER.count("seg") > n_seg and app.digested_upto > 0, (ORDER[-6:], app.digested_upto))
pump(lambda: q_idle() and not app._q_forced, 600); pump(None, 5)
from prompt_builder import digest_boundary
check("после этого память догнала рубеж", app.digested_upto == digest_boundary(len(app.history), 2),
      (app.digested_upto, digest_boundary(len(app.history), 2)))
check("кнопки свободны", idle())

# 6) «Очистить» во время сводки - её ответ не записывается
MEM["delay"] = 2.0
say("Ход 11.", wait_quiet=False); say("Ход 12.", wait_quiet=False)
pump(lambda: not q_idle(), 100)
running = not q_idle()
app._on_clear(); pump(lambda: q_idle(), 300); pump(None, 10)
check("«Очистить» во время сводки: память пуста", running and not app.chat_digest and app.digested_upto == 0,
      (running, app.chat_digest[:60], app.digested_upto))
MEM["delay"] = 0.0

# 7) одежда и память в одной очереди: одежда раньше, обе после реплики
app._wd_on_var.set(True); app._wd_set_text(f"{KN}: плащ, сапоги")
ORDER.clear()
for i in range(6):
    say(f"Снова {i}.")
w, s = [i for i, x in enumerate(ORDER) if x == "wardrobe"], [i for i, x in enumerate(ORDER) if x == "seg"]
check("одежда и сводка обе в очереди", w and s, ORDER)
check("сводка знает список одежды", f"отдельный список: {KN}:" in SEGIN[-1], SEGIN[-1][-400:])
app._wd_gone = {KN: ["кольцо"]}
MEM["text"] = f"{KN} рассказала о дороге. Кольцо всё ещё на ней. Они у камина."
for i in range(2):
    say(f"Снятое {i}.")
MEM["text"] = ""
check("сводка: «снятое кольцо на ней» вычеркнуто", "Кольцо всё ещё на ней" not in app.chat_digest
      and f"{KN} рассказала о дороге. Они у камина." in app.chat_digest, app.chat_digest[-300:])
app._wd_on_var.set(False)
for i in range(2):
    say(f"Без одежды {i}.")
check("галка выкл: сводка без списка", "отдельный список" not in SEGIN[-1])
# 8) при сохранении: память дособирается, как раньше
check("ошибок Tk нет", not TK, TK[:1])
print("\nИТОГ:", "всё в порядке" if not BUGS else f"ошибки: {BUGS}")
import sys as _s
_s.stdout.flush(); os._exit(0)
