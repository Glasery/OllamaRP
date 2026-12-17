"""
Tiger-Gemma-12B-v3 (GGUF от TheDrummer) скачан БЕЗ чат-шаблона: в Ollama у
него TEMPLATE `{{ .Prompt }}` и нет стоп-токена. Модель видит переписку без
разметки ролей Gemma и в обычном режиме сама дописывает «реплики
пользователя» (<|im_start|>user ...).

Скрипт создаёт в Ollama ВТОРУЮ запись `tiger-gemma-12b-v3-chatfix` - те же
веса (файл модели не копируется, места на диске почти не занимает), но с
шаблоном Gemma 3, взятым у Fallen-Gemma3 (та же базовая модель), и стопом
<end_of_turn>. Исходный Tiger не меняется. Удалить: `ollama rm tiger-gemma-12b-v3-chatfix`.
"""
import os
import subprocess
import sys
import tempfile

import requests

SRC = "hf.co/TheDrummer/Tiger-Gemma-12B-v3-GGUF:Q5_K_M"
TPL_FROM = "hf.co/TheDrummer/Fallen-Gemma3-12B-v1-GGUF:Q5_K_M"
NAME = "tiger-gemma-12b-v3-chatfix"


def main():
    show = requests.post("http://localhost:11434/api/show", json={"model": TPL_FROM}, timeout=30).json()
    tpl = show.get("template") or ""
    if "<start_of_turn>" not in tpl:
        print("Не нашёл шаблон Gemma 3 у", TPL_FROM)
        sys.exit(1)
    mf = f'FROM {SRC}\nTEMPLATE """{tpl}"""\nPARAMETER stop "<end_of_turn>"\n'
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "Modelfile")
        with open(p, "w", encoding="utf-8") as f:
            f.write(mf)
        r = subprocess.run(["ollama", "create", NAME, "-f", p])
    sys.exit(r.returncode)


if __name__ == "__main__":
    main()
