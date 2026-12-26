"""
Живой диалог на 40 ходов (реплики героя из clothes_long_test.TURNS, память как в приложении):
  A - как сейчас, без списка;  N - список вещей ведёт сама модель выбранным способом
  (wardrobe_test.py) и видит его справкой в конце последней реплики героя.
Несколько повторов с разным seed: одного диалога мало, чтобы отличить пользу от случайности.

  venv\\Scripts\\python.exe tools/wardrobe_long_test.py ВЫХОД.json СЕКУНД МОДЕЛЬ СПОСОБ [ДИАЛОГИ, например N1,N2,A1]
Способ items32: список раз в 3 хода, эмоция - отдельным запросом каждый ход; пока список
отстаёт, справка просит верить свежим репликам.
Готовые диалоги в ВЫХОД.json пропускаются.
"""
import copy
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(HERE, "model_bench"), HERE]
import client                                                      # noqa: E402
import clothes_long_test as cl                                     # noqa: E402
import clothes_test as ct                                          # noqa: E402
import model_params                                                # noqa: E402
import wardrobe_test as wt                                         # noqa: E402


def note_text(state, gone, lag=0):
    off = "; ".join(f"{w}: {', '.join(v)}" for w, v in gone.items() if v)
    return (f"\n\n[Справка: сейчас надето. {ct.worn_text(state)}." + (f" Уже снято - {off}." if off else "")
            + (" Список составлен чуть раньше: если в последних репликах что-то сняли или надели, верь репликам." if lag else "")
            + " Не описывай одежду без повода.]")


def talk(model, kind, seed, stop, save):
    opts = {**((model_params.lookup(model) or {}).get("params") or {}), "num_ctx": 16384}
    s = cl.Session(model, opts, {"digest_window": 12, "stall_timeout": 30}, cl.scene(), caps=client.capabilities(model))
    run = wt.Runner(model)
    state, gone = copy.deepcopy(ct.START), {w: [] for w in ct.START}
    rows, buf = [], []
    step = 3 if wt.base(kind) == "items3" else 1
    for i, (act, say, _off, _on) in enumerate(cl.TURNS):
        if time.perf_counter() > stop:
            return None
        s.note = note_text(state, gone, len(buf)) if kind else ""
        t0 = time.perf_counter()
        r = s.turn(act, say, seed + i)
        a = r["attempts"][-1]
        row = {"turn": i + 1, "hero": r["hero"], "action": r["action"], "speech": r["speech"], "got": r["got"],
               "dup": r["dup_retries"], "gen": a["gen_tokens"], "reply_s": a["wall"], "ttft": a["ttft"], "note": s.note}
        if kind and r["got"]:
            reply = "\n".join(p for p in (f"*{r['action']}*" if r["action"] else "", r["speech"]) if p)
            buf.append(f"{cl.H}: {r['hero']}\n\n{cl.M}: {reply}")
            if step > 1:
                row["emotion"], st = run.emotion(reply, r["hero"])
                row["emotion_s"] = st["wall"]
            if len(buf) >= step:
                off, on, emo, rec = run.track(kind, cl.M, state, gone, "\n\n".join(buf))
                wt.apply(state, gone, off, on)
                buf = []
                row.update(off=off, on=on, track_s=rec["wall"], raw=rec["raw"], drop=rec["drop"])
                row.setdefault("emotion", emo)
            row["state"] = copy.deepcopy(state)
        row["total_s"] = round(time.perf_counter() - t0, 1)
        rows.append(row)
        save(rows)
    return {"rows": rows, "digest": s.chat_digest}


def main():
    out, limit, model, kind = sys.argv[1], float(sys.argv[2]), sys.argv[3], sys.argv[4]
    keys = sys.argv[5].split(",") if len(sys.argv) > 5 else ["N1", "A1", "N2", "A2"]
    t0 = time.perf_counter()
    res = {"model": model, "kind": kind, "talks": {}}
    if os.path.exists(out):
        with open(out, encoding="utf-8") as f:
            res = json.load(f)

    def dump():
        with open(out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)

    def partial(rows):
        res["partial"] = rows
        dump()
    try:
        for key in keys:                         # у N1 и A1 одинаковый seed
            if key in res["talks"]:
                continue
            got = talk(model, kind if key[0] == "N" else "", 100 + 1000 * (int(key[1:]) - 1), t0 + limit, partial)
            if got is None:
                print("время вышло")
                return
            res["talks"][key] = got
            res.pop("partial", None)
            dump()
            w = [r["total_s"] for r in got["rows"]]
            print(f"{time.perf_counter() - t0:6.0f} с  {key}: ход {sum(w) / len(w):.1f} с", flush=True)
    finally:
        client.unload(model)


if __name__ == "__main__":
    main()
