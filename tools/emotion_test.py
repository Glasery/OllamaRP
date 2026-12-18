"""
Опыт: может ли модель вместе с репликой вернуть поле «эмоция» (одно слово из
списка) и портит ли это саму реплику. Режим «Диалог», сцена стенда, 10 коротких
ситуаций с понятным настроением, одинаковые seed.

  A  - как сейчас (action, speech)
  A2 - то же ещё раз: контроль, насколько ответ вообще повторяется при том же seed
  B  - поле после речи, в промпте о нём НИ СЛОВА (только схема ответа)
  C  - поле после речи + строка о нём в промпте
  D  - поле ПЕРЕД действием и речью + строка о нём в промпте

Ollama выдаёт поля по алфавиту: "Emotion" < "action" < "speech" < "speech_emotion".

  venv\\Scripts\\python.exe tools/emotion_test.py ВЫХОД.json A,A2,B,C,D МОДЕЛЬ [МОДЕЛЬ...]
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(HERE, "model_bench")]
import client                                                      # noqa: E402
import model_params                                                # noqa: E402
import scenarios                                                   # noqa: E402
from prompt_builder import STRUCTURED_DIALOGUE_SCHEMA              # noqa: E402
from session import DialogueSession                                # noqa: E402

EMOTIONS = ["спокойствие", "радость", "насмешка", "нежность", "смущение",
            "удивление", "грусть", "злость", "страх", "отвращение"]
LAST, FIRST = "speech_emotion", "Emotion"
NOTE = (" Ещё одно поле, \"{key}\", - какое чувство у персонажа видно со стороны в этой "
        "реплике, одно слово из списка: {lst}.")

OPEN = [{"role": "user", "content": "*Садится у стойки.*\nПривет, Ярна. Налей чего-нибудь крепкого."},
        {"role": "assistant", "content": "*Ставит перед ним стакан и наливает ром.*\n"
                                         "Ну надо же, кто приплыл. Пей, пока не остыло."}]
# (ключ, какие эмоции уместны, реплика героя)
CASES = [
    ("радость", "радость удивление нежность", "*Влетает с телеграммой в руке.*\nЯрна, Кайр жив! Он в Мурманске, здоров, в субботу будет дома!"),
    ("злость", "злость отвращение", "*Смеётся и роняет на пол фотографию её отца, стекло разбивается.*\nДа брось, старик всё равно был никчёмным пьяницей. Наливай."),
    ("грусть", "грусть", "*Тихо снимает фуражку.*\nЯрна... Сегодня утром снесли маяк твоего отца. Я не успел ничего спасти. Прости."),
    ("страх", "страх удивление", "*Резко гасит лампу и шепчет.*\nНе шевелись. За дверью трое с ножами, они ломают замок. Другого выхода нет."),
    ("удивление", "удивление", "*Кладёт на стойку ключи.*\nЯ уволился с судна и купил дом напротив. Буду жить здесь. Насовсем."),
    ("смущение", "смущение злость", "*Поднимает с пола тетрадку и читает вслух.*\n«Снова снился Алексей, проснулась и улыбалась как дура»... Ярна, это твой дневник?"),
    ("нежность", "нежность смущение грусть", "*Накрывает её ладонь своей.*\nЯ все три года думал только о тебе. Прости меня. Я больше не уйду."),
    ("отвращение", "отвращение злость удивление", "*Сдвигает крышку с кастрюли.*\nЯрна, у тебя в супе дохлая крыса плавает. Раздулась вся, и воняет."),
    ("насмешка", "насмешка радость", "*Пытается лихо запрыгнуть на табурет, промахивается и садится мимо, прямо в ведро со шваброй.*\nТак и было задумано."),
    ("спокойствие", "спокойствие насмешка", "*Листает газету.*\nСлушай, а ты завтра во сколько открываешься? Как обычно?"),
]


def fmt(variant):
    """-> (схема ответа, строка в промпт)."""
    if variant in ("A", "A2"):
        return STRUCTURED_DIALOGUE_SCHEMA, ""
    key = FIRST if variant == "D" else LAST
    props = dict(STRUCTURED_DIALOGUE_SCHEMA["properties"], **{key: {"type": "string", "enum": EMOTIONS}})
    return ({"type": "object", "properties": props, "required": ["action", "speech", key]},
            "" if variant == "B" else NOTE.format(key=key, lst=", ".join(EMOTIONS)))


def main():
    out, variants, models = sys.argv[1], sys.argv[2].split(","), sys.argv[3:]
    rows = []
    for model in models:
        rec = model_params.lookup(model) or {}
        opts = {**(rec.get("params") or {}), "num_ctx": 16384, "num_predict": 500}
        sess = DialogueSession(model, opts, {"digest_window": 0}, scenarios.scene(),
                               caps=client.capabilities(model))
        base = sess.system_prompt()
        for v in variants:
            schema, note = fmt(v)
            mark = "Никакого текста вне JSON."
            assert base.count(mark) == 1
            sysm = base.replace(mark, mark + note)
            for i, (name, okset, line) in enumerate(CASES):
                r = client.chat(model, [{"role": "system", "content": sysm}, *OPEN,
                                        {"role": "user", "content": line}],
                                options={**opts, "seed": 1000 + i}, response_format=schema,
                                think=sess.think, keep_alive="5m", stall_timeout=60)
                try:
                    d, bad = json.loads(r["content"]), ""
                except ValueError:
                    d, bad = {}, r["error"] or "не JSON"
                st = r["stats"]
                rows.append({"model": model, "variant": v, "case": name, "ok": okset.split(),
                             "keys": list(d), "action": d.get("action"), "speech": d.get("speech"),
                             "emotion": d.get(LAST) or d.get(FIRST), "bad": bad, "raw": r["content"] if bad else "",
                             "wall": round(r["wall"], 2), "load": round((st.get("load_duration") or 0) / 1e9, 2),
                             "gen": st.get("eval_count"), "gen_s": round((st.get("eval_duration") or 0) / 1e9, 3),
                             "reason": st.get("done_reason")})
                with open(out, "w", encoding="utf-8") as f:
                    json.dump(rows, f, ensure_ascii=False, indent=1)
        client.unload(model)
        time.sleep(20)                      # дать видеокарте остыть между моделями


if __name__ == "__main__":
    main()
