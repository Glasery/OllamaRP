"""Живой тест этапа 3: память диалога и список одежды заодно.
Тот же сценарий «забытой вещи» (57 ходов, цепочка на щиколотке с 5-го хода, серьги в
шкатулке с 7-го), но в диалогах со списком (N) сводка памяти работает как теперь в
приложении: получает список и правило «одежду ведёт список»
(prompt_builder.SEGMENT_CLOTHES_RULE), а фразы «снятая вещь на ней» вычёркивает код
(wardrobe.strip_gone_claims). Диалоги без списка (A) - память как раньше.

  venv\\Scripts\\python.exe tools/wardrobe_stage3_test.py ВЫХОД.json СЕКУНД МОДЕЛЬ items32 N1,A1
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(HERE, "model_bench"), HERE]
import wardrobe_memory_test as wm                                   # noqa: E402  (ставит свои подмены)
import session as bs                                                # noqa: E402
import wardrobe                                                     # noqa: E402
import wardrobe_long_test as wl                                     # noqa: E402

CUR = {"state": None, "gone": None}
DROPS = []
_note = wl.note_text


def note_text(state, gone, lag=0):
    CUR["state"] = {w: list(v) for w, v in state.items()}
    CUR["gone"] = {w: list(v) for w, v in (gone or {}).items()}
    return _note(state, gone, lag)


_build = bs.build_segment_summary_messages


def build(known, seg, **kw):
    if CUR["state"]:
        kw["clothes"] = wardrobe.worn_text(CUR["state"])
    return _build(known, seg, **kw)


class Session(wm.Session):
    def __init__(self, *a, **k):
        CUR["state"] = CUR["gone"] = None            # новый диалог
        super().__init__(*a, **k)

    def _run_hidden(self, kind, msgs, options, *a, **k):
        text, ev = super()._run_hidden(kind, msgs, options, *a, **k)
        if kind.startswith("segment") and CUR["state"] and text:
            text, dropped = wardrobe.strip_gone_claims(text, CUR["state"], CUR["gone"])
            ev["dropped"] = dropped
            DROPS.extend(dropped)
            if dropped:
                print("  вычеркнуто из сводки:", dropped, flush=True)
        return text, ev


wl.note_text = note_text
bs.build_segment_summary_messages = build
wm.cl.Session = Session

if __name__ == "__main__":
    wl.main()
