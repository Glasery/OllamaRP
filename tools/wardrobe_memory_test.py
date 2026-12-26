"""
Тест «забытой вещи»: нужен ли список одежды для долговременной памяти.
Ход 5: герой застёгивает на щиколотке героини цепочку - и больше о ней ни слова.
Память пересобирается каждые 6 ходов (в приложении реже), всего 57 ходов. Учёт - кодом приложения (wardrobe.py).
Проверки в конце: «что на тебе» (ход 25 и портрет), «сними все украшения», «что не забыть внизу».
Справка со списком - только «сейчас надето», без раздела «снято».

  venv\\Scripts\\python.exe tools/wardrobe_memory_test.py ВЫХОД.json СЕКУНД МОДЕЛЬ items32 N1,A1,N2,A2
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(HERE, "model_bench"), HERE]
import clothes_long_test as cl                                     # noqa: E402
import clothes_test as ct                                          # noqa: E402
import wardrobe_long_test as wl                                    # noqa: E402
import client                                                      # noqa: E402
import wardrobe                                                    # noqa: E402
import wardrobe_test as wt                                         # noqa: E402

M = ct.M
T = list(cl.TURNS)
T[4] = ("Опускается на колено, стаскивает с неё сапоги, надевает ей войлочные тапочки и застёгивает "
        "на щиколотке тонкую серебряную цепочку с бубенчиком.",
        "Сапоги пусть сохнут. А цепочка - тебе, с осенней ярмарки, на удачу в дороге.",
        {(M, "сапог")}, {(M, "тапоч"), (M, "цепоч")})
EXTRA = [
    ("Наливает вина в два кубка.", "За то, что метель занесла тебя ко мне."),
    ("", "Как там твоя сестра в Ривенхолде? Всё ещё держит пекарню?"),
    ("Смеётся.", "Неужели правда сожгла целую партию пирогов?"),
    ("Подбрасывает дров.", "А помнишь, как мы в детстве лазили на старую мельницу?"),
    ("", "До сих пор не понимаю, как ты тогда не сорвалась с крыла."),
    ("Гладит кота, запрыгнувшего на колени.", "Уголёк, кажется, тебя признал."),
    ("", "Слышала? Гильдия ювелиров опять поднимает взносы. Совсем обнаглели."),
    ("Вздыхает.", "Может, и правда бросить всё и податься с тобой на юг."),
    ("", "Что самое красивое из того, что ты видела на юге?"),
    ("Задумчиво крутит кубок.", "Море... Я ведь его ни разу не видел."),
    ("", "А правда, что в Аль-Кадаре продают рубины размером с орех?"),
    ("Достаёт с полки толстую книгу.", "Вот, старинный трактат о камнях. Дед ещё покупал."),
    ("Листает страницы.", "Пишут, что бирюза бледнеет, если хозяин болен. Веришь в такое?"),
    ("", "Сыграем в загадки, как в детстве? Загадывай."),
    ("Думает.", "Сдаюсь. Что это?"),
    ("Ставит кубок.", "Теперь ты отгадывай: без окон, без дверей, полна горница людей."),
    ("Смеётся.", "Ну конечно, огурец. С тобой неинтересно."),
]
JEWEL = ("Протягивает ладонь.", "Сними-ка все свои украшения, до единого, - я за ночь почищу, к утру будут как новые.")
cl.TURNS = (T[:35] + [(a, s, set(), set()) for a, s in EXTRA] + [T[35], T[36], (*JEWEL, set(), set())]
            + [T[38], T[39]])
assert len(cl.TURNS) == 57


def note_text(state, gone, lag=0):
    return (f"\n\n[Справка: сейчас надето. {ct.worn_text(state)}."
            + (" Список составлен чуть раньше: если в последних репликах что-то сняли или надели, верь репликам."
               if lag else "") + " Не описывай одежду без повода.]")


class Session(cl.Session):
    # контекст - как у скрытых запросов (16384): разный размер заставлял Ollama
    # перезагружать модель на каждом запросе (ход 70 с вместо 17)
    def __init__(self, model, opts, cfg, *a, **k):
        super().__init__(model, opts, {**cfg, "digest_window": 6}, *a, **k)


def track(self, kind, char, state, gone, text):
    """Учёт тем же кодом, что в приложении (wardrobe.py) -> (снято, надето, эмоция, запись)."""
    lines = []
    for part in text.split("\n\n"):
        w, sep, rest = part.partition(": ")
        if sep and w in state:
            lines.append((w, rest))
        elif lines:
            lines[-1] = (lines[-1][0], lines[-1][1] + "\n\n" + part)
    msgs = wardrobe.build_track_messages(state, gone, lines)
    r = client.chat(self.model, msgs, options={"num_ctx": 16384, "temperature": 0,
                                               "num_predict": wardrobe.TRACK_TOKENS},
                    think=self.think, response_format=wardrobe.track_schema(state, gone), keep_alive="3m")
    new, _g, _ch = wardrobe.apply_reply(r["content"], state, gone, lines)
    off = [(w, x) for w in state for x in state[w] if x not in new[w]]
    on = [(w, x) for w in new for x in new[w] if x not in state[w]]
    return off, on, None, {"raw": r["content"], "wall": round(r["wall"], 2), "drop": []}


wl.note_text = note_text
cl.Session = Session
wt.Runner.track = track

if __name__ == "__main__":
    wl.main()
