"""Память диалога и список одежды: повтор сохранённых диалогов из тестов одежды.

Каждый диалог режется на куски по 6 ходов (как в приложении, N=6), каждый кусок
сворачивается в сводку дважды: как сейчас (base) и с правилом «кто во что одет
ведёт список» (rule, prompt_builder.SEGMENT_CLOTHES_RULE + список на конец куска).
«Уже известно» - предыдущие сводки того же варианта (последние 3).

Считаем по предложениям сводок:
- wear  - про то, кто что носит / снял / надел (то, что правило запрещает);
- gift  - подарки и где оставили вещи (то, что правило разрешает и должно беречь);
- всего предложений и символов (не стала ли сводка беднее).

Запуск: venv\\Scripts\\python.exe tools/memory_clothes_bench.py OUT.json MODEL
"""
import json
import os
import re
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import ollama_client as oc            # noqa: E402
import prompt_builder as pb           # noqa: E402
import wardrobe                       # noqa: E402
import clothes_test                   # noqa: E402

T = os.path.join(ROOT, "tools")
SOURCES = [("wardrobe_long2_results.json", "N1"), ("wardrobe_long2_results.json", "N2"),
           ("wardrobe_long2_results.json", "N3"), ("wardrobe_memory_results.json", "N1")]
HERO, CHAR = clothes_test.H, clothes_test.M
N = 6
WEAR = re.compile(r"надел|надев|наде[тв]|надет|одел|одет|одев|облач|сня[влт]|снят|сним|стянул|стащил|стяг|замени|"
                  r"натянул|разул|разде|переоде|носит|носил|на ней|на нём|на ногах|на ушах|на шее|"
                  r"на запясть|на щиколот|на пальце|в плаще|в платье|в жилете|в тапочках|в сапогах|"
                  r"закута|кута", re.I)
GIFT = re.compile(r"подар|вручил|отдал|отдала|передал|оставил|положил|убрал|спрятал|шкатул|верстак|"
                  r"почин|починит|почист|потерял|сломал", re.I)
CLOTH = re.compile(r"плащ|шапк|перчат|платье|сапог|тапоч|серьг|серёж|сереж|кольц|цепоч|бубен|жилет|"
                   r"шарф|рубашк|брюк|часы|одежд|украшен", re.I)


FIX_LIST = True
VARIANTS = [v for v in (sys.argv[3].split(",") if len(sys.argv) > 3 else ["base", "rule"])]


# вариант rule2 (снятое называли в правиле явно) проверен 2026-12-21 и убран из
# приложения: ошибку «серьги на ней» не остановил; её вычёркивает код -
# wardrobe.strip_gone_claims (на 108 сводках: 7 из 7 ошибок, лишних - 0).
def gone_text(states, now):
    """Снятое к концу куска: всё, что было в списке раньше, а сейчас нет
    (как `_wd_gone` в приложении)."""
    parts = []
    for who, items in now.items():
        seen = []
        for st in states:
            for x in st.get(who, []):
                if x not in seen:
                    seen.append(x)
        g = [x for x in seen if x not in items]
        if g:
            parts.append(f"{who}: {', '.join(g)}")
    return "; ".join(parts)


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?…])\s+|\n+", text or "") if s.strip()]


def dialogue(file, key):
    rows = json.load(open(os.path.join(T, file), encoding="utf-8"))["talks"][key]["rows"]
    hist, states = [], []
    for r in rows:
        hist.append({"role": "user", "content": r["hero"]})
        hist.append({"role": "assistant", "content": f"*{r['action']}*\n{r['speech']}"})
        st = {w: list(v) for w, v in (r.get("state") or {}).items()}
        if FIX_LIST and r["turn"] >= 7 and CHAR in st:
            # истина сценария: на 7-м ходу мастер убрал серьги в шкатулку и не вернул
            # (в старых прогонах учёт без правила put_on ошибочно «надевал» их снова)
            st[CHAR] = [x for x in st[CHAR] if "серьг" not in x and "серёж" not in x]
        states.append(st)
    return hist, states


def ask(model, msgs):
    opts = {"temperature": 0.2, "num_predict": 500, "num_ctx": 16384}
    out, t0 = [], time.time()
    for ch in oc.chat_stream(model, msgs, options=opts, think=False, keep_alive="30m"):
        if isinstance(ch, str):
            out.append(ch)
    return "".join(out).strip(), time.time() - t0


def score(summary):
    ss = sentences(summary)
    cl = [s for s in ss if CLOTH.search(s)]
    return {"sents": len(ss), "chars": len(summary),
            "wear": [s for s in cl if WEAR.search(s) and not GIFT.search(s)],
            "gift": [s for s in cl if GIFT.search(s)]}


def main():
    out_path, model = sys.argv[1], sys.argv[2]
    res = json.load(open(out_path, encoding="utf-8")) if os.path.exists(out_path) else {"rows": []}
    done = {(r["src"], r["seg"], r["variant"]) for r in res["rows"]}
    for file, key in SOURCES:
        src = f"{file.split('_results')[0]}:{key}"
        hist, states = dialogue(file, key)
        for variant in VARIANTS:
            prev = [r["summary"] for r in res["rows"] if r["src"] == src and r["variant"] == variant]
            for seg, a in enumerate(range(0, len(hist) - len(hist) % (2 * N), 2 * N)):
                if (src, seg, variant) in done:
                    continue
                b = a + 2 * N
                state = states[b // 2 - 1]
                clothes = wardrobe.worn_text(state) if variant != "base" and state else ""
                msgs = pb.build_segment_summary_messages("\n\n".join(prev[-3:]), hist[a:b], lang="ru",
                                                         hero=HERO, character=CHAR, clothes=clothes)
                summary, sec = ask(model, msgs)
                prev.append(summary)
                srcw = "\n".join(m["content"] for m in hist[a:b])
                row = {"src": src, "seg": seg, "variant": variant, "turns": [a // 2 + 1, b // 2],
                       "summary": summary, "sec": round(sec, 1), "clothes": clothes,
                       "src_gift": bool(re.search(r"цепоч|серьг|серёж|кольц", srcw, re.I)
                                        and GIFT.search(srcw)), **score(summary)}
                res["rows"].append(row)
                json.dump(res, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
                print(f"{src:28} seg{seg} {variant:4} wear={len(row['wear'])} gift={len(row['gift'])} "
                      f"sents={row['sents']} {row['sec']}s", flush=True)
    print("\nИТОГ:")
    for v in VARIANTS:
        rows = [r for r in res["rows"] if r["variant"] == v]
        if rows:
            print(f"  {v:4} кусков {len(rows)}: про «что надето» {sum(len(r['wear']) for r in rows)} предл., "
                  f"подарки/где лежит {sum(len(r['gift']) for r in rows)}, всего предложений "
                  f"{sum(r['sents'] for r in rows)}, символов {sum(r['chars'] for r in rows)}")


if __name__ == "__main__":
    main()
