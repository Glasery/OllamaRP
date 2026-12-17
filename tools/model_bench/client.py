"""
Клиент Ollama для стенда: тот же payload, что у приложения
(`ollama_client.chat_stream`: normalize_messages, options/keep_alive/format),
но дополнительно возвращает тайминги (загрузка, время до первого токена,
скорость) и финальную статистику Ollama (eval_count и т.п.).
"""
import json
import time

import requests

import ollama_client as oc

URL = oc.OLLAMA_URL


class BenchError(Exception):
    pass


def chat(model, messages, options=None, keep_alive=None, response_format=None,
         stall_timeout=30.0, connect_timeout=600.0, think=None, think_timeout=0):
    """Один потоковый запрос /api/chat. -> dict:
       content, thinking, ttft (сек от отправки до первого токена ответа),
       wall (сек всего), stalled (модель замолчала > stall_timeout),
       error (текст или ""), stats (поля финальной строки Ollama),
       app_timeout_risk (первый байт позже 120 с - в приложении был бы обрыв)."""
    payload = {"model": model, "messages": oc.normalize_messages(messages), "stream": True}
    if options:
        payload["options"] = options
    if keep_alive:
        payload["keep_alive"] = keep_alive
    if response_format is not None:
        payload["format"] = response_format
    if think is not None:
        payload["think"] = think
    out = {"think_stalled": False, "think_s": None, "content": "", "thinking": "", "ttft": None, "first_byte": None, "wall": None,
           "stalled": False, "error": "", "stats": {}, "app_timeout_risk": False}
    parts, think = [], []
    t0 = time.perf_counter()
    try:
        resp = requests.post(f"{URL}/api/chat", json=payload, stream=True,
                             timeout=connect_timeout)
    except requests.exceptions.RequestException as e:
        out["error"] = f"connect: {e}"
        out["wall"] = time.perf_counter() - t0
        return out
    try:
        if resp.status_code >= 400:
            out["error"] = f"HTTP {resp.status_code}: {oc._error_detail(resp)}"
            return out
        armed = False
        think_t0 = None
        try:
            for raw in resp.iter_lines():
                if out["first_byte"] is None:
                    out["first_byte"] = time.perf_counter() - t0
                if not armed and stall_timeout:
                    armed = oc._arm_read_timeout(resp, stall_timeout)
                if not raw:
                    continue
                try:
                    obj = json.loads(raw)
                except ValueError:
                    continue
                if obj.get("error"):
                    out["error"] = f"ollama: {obj['error']}"
                    break
                msg = obj.get("message") or {}
                if msg.get("thinking"):
                    if think_t0 is None and not parts:
                        think_t0 = time.perf_counter()
                    think.append(msg["thinking"])
                c = msg.get("content") or ""
                if c:
                    if out["ttft"] is None:
                        out["ttft"] = time.perf_counter() - t0
                        if think_t0 is not None:
                            out["think_s"] = round(out["ttft"] - (think_t0 - t0), 2)
                    parts.append(c)
                # как ollama_client.chat_stream(think_timeout=): размышляет дольше лимита,
                # а ответ не начался -> обрываем
                if (think_timeout and think_t0 is not None and not parts
                        and time.perf_counter() - think_t0 > think_timeout):
                    out["think_stalled"] = True
                    out["think_s"] = round(time.perf_counter() - think_t0, 2)
                    break
                if obj.get("done"):
                    out["stats"] = {k: obj.get(k) for k in (
                        "done_reason", "total_duration", "load_duration",
                        "prompt_eval_count", "prompt_eval_duration",
                        "eval_count", "eval_duration")}
        except requests.exceptions.RequestException as e:
            if armed and oc._is_read_timeout(e):
                out["stalled"] = True
            else:
                out["error"] = f"stream: {e}"
    finally:
        resp.close()
        out["content"] = "".join(parts)
        out["thinking"] = "".join(think)
        out["wall"] = time.perf_counter() - t0
        fb = out["first_byte"]
        out["app_timeout_risk"] = bool(fb is not None and fb > 120)
    return out


def unload(model):
    """Выгрузить модель из памяти (keep_alive=0), чтобы следующая грузилась
    в свободную видеопамять."""
    try:
        requests.post(f"{URL}/api/generate", json={"model": model, "keep_alive": 0},
                      timeout=120)
    except requests.exceptions.RequestException:
        pass


def loaded_models():
    try:
        return [m.get("name") for m in requests.get(f"{URL}/api/ps", timeout=10)
                .json().get("models", [])]
    except Exception:
        return []


def ps_info():
    """Сколько модели в видеопамяти: [(name, size, size_vram)]."""
    try:
        return [(m.get("name"), m.get("size"), m.get("size_vram"))
                for m in requests.get(f"{URL}/api/ps", timeout=10).json().get("models", [])]
    except Exception:
        return []


def version():
    try:
        return requests.get(f"{URL}/api/version", timeout=10).json().get("version", "?")
    except Exception:
        return None


def installed():
    try:
        return [m.get("name") for m in requests.get(f"{URL}/api/tags", timeout=10)
                .json().get("models", [])]
    except Exception:
        return []


def capabilities(model):
    """Как ollama_client.model_capabilities: множество capability модели."""
    try:
        return set(requests.post(f"{URL}/api/show", json={"model": model}, timeout=30)
                   .json().get("capabilities") or [])
    except Exception:
        return set()
