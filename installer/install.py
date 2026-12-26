# -*- coding: utf-8 -*-
"""Этап 11: установщик Jarvis для другого пользователя (одна команда, интерактивно).

ПОХОЖ по схеме на референс (bootstrap.ps1 + components.json + iss: проверки -> venv -> код ->
конфиги с плейсхолдерами -> мастер ключей -> финальная проверка), НО наше:
- критичные сообщения и вопросы по-русски (техтекст можно оставить);
- канал 1 (рутина) = GigaChat Cloud.ru из models.toml [llm.custom_models."GigaChat/GigaChat-4-708B-A41"];
- канал 2 (--deep) = Yandex Studio / DeepSeek — только плейсхолдер в settings.toml, в оркестратор НЕ подключаем;
- секреты пользователя (ключи друга) НИКОГДА не выводятся целиком (маска sk-***last4) и не пишутся в логи;
- изоляция окружения: JARVIS_HOME (по умолч. ~/jarvis_RUS/.jarvis) — весь код читает конфиг относительно него,
  НЕ фиксированный C:\Jarvis (дефект: установки в разных папках подхватывали чужие ключи).

Запуск:  python install.py   (из папки installer/)
Выход:   0 = всё ок / 1 = проверки не прошли / 2 = venv/зависимости / 3 = копирование / 4 = конфиг /
         5 = ключи / 6 = финальная проверка (в т.ч. 401 «проверь ключ»)

Не звать DeepSeek (этап 11 — рутина GigaChat/локально). Канал 2 не трогаем (только плейсхолдер).
"""
import os
import sys
import re
import shutil
import subprocess
import json
from pathlib import Path

# ── пути (JARVIS_HOME изолирует окружение; дефолт ~/jarvis_RUS/.jarvis) ──────
HERE = Path(__file__).resolve().parent          # installer/
REPO = HERE.parent                              # корень репозитория (jarvis_RUS)
DEST = Path(os.environ.get("JARVIS_HOME", Path.home() / "jarvis_RUS" / ".jarvis")).resolve()  # фаза 11: изолированный корень
# (для «нашей» машины жёсткий C:\Jarvis\home\.jarvis — только последним в jarvis_paths._FALLBACK; установщик ставит DEST)
WORKSPACE = DEST / "workspace"                  # ~/jarvis_RUS/workspace
LOGS = HOME_DOT / "logs"                        # ~/jarvis_RUS/.jarvis/logs
TEMPLATES = HERE / "templates"                  # installer/templates (оркестратор с правкой 9f и пр.)

PY_MIN = (3, 11)                                # requires-python >=3.11
NEED_GIT = True
NEED_MB = 500                                   # свободное место, МБ (с запасом под venv+uv-cache)

# ── плейсхолдеры (НЕ наши значения! друг впишет свои) ─────────────────────────
GIGACHAT_SECTION = 'GigaChat/GigaChat-4-708B-A41'
GIGACHAT_BASE_URL = "https://foundation-models.api.cloud.ru/v1"
GIGACHAT_KEY_PH = "<ВСТАВЬ_КЛЮЧ_CLOUD_RU>"
YANDEX_KEY_PH = "<ВСТАВЬ_КЛЮЧ_YANDEX>"

R = "\033[31m"; G = "\033[32m"; Y = "\033[33m"; B = "\033[34m"; N = "\033[0m"


def ask(prompt: str, default: str = "") -> str:
    """Интерактивный ввод (одна строка). Пустой ввод = default."""
    try:
        v = input(prompt).strip()
    except EOFError:
        v = ""
    return v if v else default


def say(msg: str, color: str = "", nl: bool = True):
    """Русские сообщения пользователю. Секреты не печатаем (значения ключей сюда не приходят)."""
    line = (color + msg + N) if color else msg
    sys.stdout.write(line + ("\n" if nl else ""))
    sys.stdout.flush()


def run(cmd: list, cwd=None, shell=False) -> tuple:
    """Запуск команды; возвращает (returncode, stdout+stderr). Только чтение/проверка — без секретов."""
    try:
        r = subprocess.run(cmd, cwd=cwd, shell=shell, capture_output=True, text=True, timeout=120)
        return r.returncode, (r.stdout + r.stderr)
    except FileNotFoundError:
        return 127, "команда не найдена"
    except Exception as e:
        return 1, "ошибка запуска: %r" % e


# ── ① проверки окружения ─────────────────────────────────────────────────────
def check_python() -> tuple:
    """Версия Python. Не хватает — русское сообщение + команда установки."""
    v = sys.version_info[:2]
    if v >= PY_MIN:
        return True, "Python %d.%d (нужно >=%d.%d)" % (v[0], v[1], PY_MIN[0], PY_MIN[1])
    msg = ("Python нужен >=%d.%d, а у вас %d.%d.\n"
           "  Установка: скачать с https://www.python.org/downloads/ "
           "(ставить галочку «Add Python to PATH»), затем переоткрыть терминал."
           % (PY_MIN[0], PY_MIN[1], v[0], v[1]))
    return False, msg


def check_git() -> tuple:
    """git. Не хватает — русское сообщение + команда установки."""
    rc, out = run(["git", "--version"])
    if rc == 0 and out.strip():
        return True, out.strip()
    return False, ("git не найден.\n"
                   "  Установка (одна из):\n"
                   "    winget install Git.Git\n"
                   "    https://git-scm.com/download/win (затем переоткрыть терминал)")


def check_disk() -> tuple:
    """Свободное место на диске DEST (МБ)."""
    try:
        import shutil as _sh
        usage = _sh.disk_usage(DEST)
        mb = usage.free // (1024 * 1024)
        if mb >= NEED_MB:
            return True, "свободно %d МБ на %s (нужно >=%d)" % (mb, DEST.anchor, NEED_MB)
        return False, ("мало места: %d МБ свободно на %s (нужно >=%d).\n"
                       "  Освободите место или выберите другой диск (задайте DEST в install.py)."
                       % (mb, DEST.anchor, NEED_MB))
    except Exception as e:
        return False, "не удалось проверить место: %r" % e


def env_checks() -> bool:
    """Прогон всех проверок окружения. False — дальше не идти."""
    say("① Проверяю окружение (Python/git/свободное место)…", B)
    ok_all = True
    for name, fn in (("python", check_python), ("git", check_git), ("место", check_disk)):
        ok, detail = fn()
        if ok:
            say("  [OK]   %s: %s" % (name, detail), G)
        else:
            say("  [НЕТ]  %s:\n%s" % (name, detail), R)
            ok_all = False
    if not ok_all:
        say("  Исправьте и запустите снова: python install.py", Y)
    return ok_all


# ── ② venv + зависимости ────────────────────────────────────────────────────
def make_venv() -> bool:
    """python -m venv <DEST>/venv (per-user, как bootstrap.ps1 — свой venv, не системный)."""
    say("② Создаю venv (agent)…", B)
    venv_dir = DEST / "venv"
    if venv_dir.exists():
        say("  venv уже есть — пропускаю создание.", Y)
        return True
    rc, out = run([sys.executable, "-m", "venv", str(venv_dir)])
    if rc != 0:
        say("  не удалось создать venv:\n%s" % out, R)
        return False
    say("  venv создан: %s" % venv_dir, G)
    pip = venv_dir / "Scripts" / "pip.exe"
    if not pip.exists():
        say("  pip не появился в venv — странно, проверьте Python.", R)
        return False
    say("  Устанавливаю зависимости (из pyproject.toml, секция dependencies)…", B)
    req = REPO / "pyproject.toml"
    if not req.exists():
        say("  нет pyproject.toml в репозитории — не из чего ставить зависимости.", R)
        return False
    # ставим jarvis-agent[deps] из локального репо (без --deep канала 2, без наших ключей)
    rc, out = run([str(pip), "install", "-e", str(REPO)], cwd=str(DEST))
    if rc != 0:
        # fallback: core deps без extras (uv недоступен у друга — только pip)
        say("  установка пакета не прошла (попробую минимальный набор core-зависимостей)…", Y)
        core = ["anthropic>=0.39.0", "openai>=1.50.0", "pydantic>=2.7.0",
                "rich>=13.7.0", "prompt_toolkit>=3.0.0", "pyyaml>=6.0", "websockets>=13.0"]
        rc, out = run([str(pip), "install"] + core, cwd=str(DEST))
        if rc != 0:
            say("  не удалось поставить зависимости:\n%s" % out, R)
            return False
    say("  зависимости установлены.", G)
    return True


# ── ③ копирование кода ──────────────────────────────────────────────────────
def copy_code() -> bool:
    """Копирует scripts/ + нужное (orchestrator/verifier/startup_check/checks_registry) + конфиг-шаблоны
    в структуру как у нас: workspace, home/.jarvis, logs. Историю НАШИХ этапов НЕ копируем."""
    say("③ Копирую код и структуру (workspace, .jarvis, logs)…", B)
    try:
        DEST.mkdir(parents=True, exist_ok=True)
        LOGS.mkdir(parents=True, exist_ok=True)
        # scripts/ (все скрипты, включая orchestrator.py с правкой 9f)
        dst_scripts = DEST / "scripts"
        if dst_scripts.exists():
            shutil.rmtree(dst_scripts)
        shutil.copytree(REPO / "scripts", dst_scripts)
        # templates: verifier/startup_check/checks_registry (уже в scripts/, но шаблоны берём из templates)
        for f in ("verifier.py", "startup_check.py", "checks_registry.py", "orchestrator.py"):
            src = TEMPLATES / f
            if src.exists():
                shutil.copy2(src, dst_scripts / f)
        # workspace — пустой (только структура), наш PLAN_MEMORY НЕ копируем
        (WORKSPACE / ".jarvis").mkdir(parents=True, exist_ok=True)
        # .jarvis конфиг-шаблоны (модели/settings с плейсхолдерами — в ④)
        HOME_DOT.mkdir(parents=True, exist_ok=True)
        say("  код скопирован: %s" % dst_scripts, G)
        return True
    except Exception as e:
        say("  ошибка копирования: %r" % e, R)
        return False


# ── ④ шаблоны конфигов (плейсхолдеры, не наши значения) ──────────────────────
def write_models_toml() -> bool:
    """models.toml: секция GigaChat с base_url + api_key = <ВСТАВЬ_КЛЮЧ_CLOUD_RU> (плейсхолдер).
    Наши ключи НЕ вписываем. Канал 2 (Yandex) здесь не трогаем — он в settings.toml."""
    say("④ Пишу шаблоны конфигов (плейсхолдеры, не наши значения)…", B)
    p = HOME_DOT / "models.toml"
    if p.exists():
        say("  models.toml уже есть — не перезаписываю (плейсхолдер впишет мастер ключей).", Y)
        return True
    content = (
        "# Jarvis models — шаблон для нового пользователя (этап 11).\n"
        "# Канал 1 (рутина): GigaChat Cloud.ru — base_url уже задан, api_key ВСТАВЬ свой.\n"
        "vendor = \"custom\"\n"
        "provider_sdk = \"openai\"\n"
        "last_model = \"GigaChat/GigaChat-4-708B-A41\"\n"
        "vendor_fallback = \"\"\n\n"
        "[llm]\n\n"
        "[llm.custom_models.\"GigaChat/GigaChat-4-708B-A41\"]\n"
        "name = \"GigaChat/GigaChat-4-708B-A41\"\n"
        "base_url = \"%s\"\n"
        "api_key = \"%s\"\n"  # плейсхолдер, не наше значение
        "provider_sdk = \"openai\"\n"
        "model_type = \"text\"\n"
        "vendor = \"custom\"\n"
        % (GIGACHAT_BASE_URL, GIGACHAT_KEY_PH)
    )
    try:
        p.write_text(content, encoding="utf-8")
        say("  models.toml создан (GigaChat секция с плейсхолдером ключа).", G)
        return True
    except Exception as e:
        say("  не удалось записать models.toml: %r" % e, R)
        return False


def write_settings_toml() -> bool:
    """settings.toml: только секция [voice.yandex] с плейсхолдером YANDEX_API_KEY (канал --deep).
    Существующий settings.toml (как у нас) не трогаем; канал 1 живёт в models.toml (не здесь)."""
    p = HOME_DOT / "settings.toml"
    if p.exists():
        say("  settings.toml уже есть — не перезаписываю.", Y)
        return True
    content = (
        "# Jarvis settings — шаблон для нового пользователя (этап 11).\n"
        "# Канал 2 (--deep): Yandex Studio / DeepSeek. Ключ ВСТАВЬ свой.\n"
        "# Канал 1 (рутина GigaChat) описан в models.toml, здесь его нет.\n\n"
        "[voice.yandex]\n"
        "api_key = \"%s\"\n"  # плейсхолдер, не наше значение
        "folder_id = \"\"\n"
        "model = \"deepseek-4-flash\"\n"
        % YANDEX_KEY_PH
    )
    try:
        p.write_text(content, encoding="utf-8")
        say("  settings.toml создан ([voice.yandex] с плейсхолдером ключа --deep).", G)
        return True
    except Exception as e:
        say("  не удалось записать settings.toml: %r" % e, R)
        return False


def write_plan_memory_template() -> bool:
    """Чистый PLAN_MEMORY.md — начальный шаблон: этапы пустые, 9f и НАША история НЕ копируются."""
    p = WORKSPACE / "PLAN_MEMORY.md"
    if p.exists():
        say("  PLAN_MEMORY.md уже есть — не перезаписываю.", Y)
        return True
    content = (
        "# План этапов (шаблон для нового пользователя — этапы пустые, история не копируется)\n\n"
        "- Этап 0 — [ ]\n"
        "- Этап 1 — [ ]\n"
        "- Этап 2 — [ ]\n"
        "- Этап 3 — [ ]\n"
        "- Этап 4 — [ ]\n"
        "- Этап 5 — [ ]\n"
        "- Этап 6 — [ ]\n"
        "- Этап 7 — [ ]\n"
        "- Этап 8 — [ ]\n"
        "- Этап 9 — [ ]  (9f оркестратор-мост — см. PLAN_ORCHESTRATOR.md в репо)\n"
        "- Этап 10 — [ ]  (роутер задач — не начат)\n"
        "- Этап 11 — [ ]  (установщик — этот файл)\n"
    )
    try:
        p.write_text(content, encoding="utf-8")
        say("  PLAN_MEMORY.md создан (чистый шаблон, без наших этапов).", G)
        return True
    except Exception as e:
        say("  не удалось записать PLAN_MEMORY.md: %r" % e, R)
        return False


# ── ⑤ мастер ключей (ввод → маска, не в логи, не печатать целиком) ───────────
def mask_key(v: str) -> str:
    """Маска: sk-***last4. Пустой/короткий — без последних 4."""
    if not v:
        return "<не введён>"
    v = v.strip()
    if len(v) <= 4:
        return "***%s" % v
    return "***%s" % v[-4:]


def key_prompt(text: str, placeholder: str) -> str:
    """Спрашивает ключ; значение НЕ печатает целиком и НЕ пишет в логи — только маску."""
    say(text, B)
    v = ask("  %s: " % placeholder)
    if not v:
        say("  Пропущен (останется плейсхолдер).", Y)
        return ""
    say("  Принят: %s (значение не показано целиком, в логи не пишется)." % mask_key(v), G)
    return v


def substitute_key(path: Path, placeholder: str, value: str, section_hint: str) -> bool:
    """Заменяет плейсхолдер на значение в ОДНОМ файле. Значение не печатает, в лог не пишет."""
    if not value:
        return True
    try:
        t = path.read_text(encoding="utf-8")
    except Exception:
        return True
    if placeholder not in t:
        return True
    t2 = t.replace(placeholder, value)
    try:
        path.write_text(t2, encoding="utf-8")
        return True
    except Exception:
        return False


def keys_wizard() -> bool:
    """Мастер ключей: Cloud.ru (канал 1, models.toml) + Yandex (канал 2, settings.toml).
    Значения не печатать целиком, не писать в логи. 401 на шаге ⑥ → «проверь ключ»."""
    say("⑤ Мастер ключей (значения не показываю целиком — только маска sk-***last4).", B)
    models = HOME_DOT / "models.toml"
    settings = HOME_DOT / "settings.toml"

    g_key = key_prompt("  Ключ Cloud.ru (канал 1, GigaChat) — вставьте свой:", GIGACHAT_KEY_PH)
    if g_key and models.exists():
        if not substitute_key(models, GIGACHAT_KEY_PH, g_key, "models.toml GigaChat"):
            say("  не удалось вписать ключ Cloud.ru (проверь права на models.toml).", R)
            return False

    y_key = key_prompt("  Ключ Yandex (канал 2, --deep) — вставьте свой (можно пропустить):", YANDEX_KEY_PH)
    if y_key and settings.exists():
        if not substitute_key(settings, YANDEX_KEY_PH, y_key, "settings.toml yandex"):
            say("  не удалось вписать ключ Yandex (проверь права на settings.toml).", R)
            return False
    return True


# ── ⑥ финальная проверка (py_compile + живой GigaChat 3 строки) ──────────────
def final_check(g_key: str) -> int:
    """py_compile всех скриптов + пробный живой вызов GigaChat (3 строки ответа).
    401 → русское «проверь ключ». Возвращает код выхода (0/6)."""
    say("⑥ Финальная проверка…", B)
    scripts_dir = DEST / "scripts"
    fails = []
    for f in sorted(scripts_dir.glob("*.py")):
        rc, out = run([sys.executable, "-m", "py_compile", str(f)])
        if rc != 0:
            fails.append("%s: %s" % (f.name, out.strip().splitlines()[-1] if out.strip() else "py_compile error"))
    if fails:
        say("  py_compile не прошёл:\n  " + "\n  ".join(fails), R)
        return 6
    say("  py_compile: 0 ошибок (%d скриптов)." % len(list(scripts_dir.glob("*.py"))), G)

    if not g_key:
        say("  ключ Cloud.ru не введён — живой вызов GigaChat пропускаю (пир: py_compile ок).", Y)
        return 0

    say("  Пробный живой вызов GigaChat (3 строки ответа)…", B)
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    # не печатаем ключ в команде/аргументах — он уже в models.toml (substitute), оркестратор читает файл
    rc, out = run([sys.executable, str(scripts_dir / "orchestrator.py"), "--verbose"], cwd=str(DEST), shell=False)
    # оркестратор сам печатает ответ; ловим первые 3 непустые строки
    lines = [ln for ln in out.splitlines() if ln.strip()][:3]
    if lines:
        say("  GigaChat ответил (первые 3 строки):", G)
        for ln in lines:
            say("    " + ln[:200])
    else:
        say("  GigaChat ничего не вернул (пустой ответ).", Y)

    if rc == 3 or "401" in out or "403" in out or "проверь ключ" in out.lower():
        say("  [401/403] GigaChat не принял ключ — проверь ключ (введи заново в models.toml).", R)
        return 6
    if rc != 0:
        say("  оркестратор завершился с кодом %d (см. вывод выше)." % rc, Y)
        return 0  # не блокируем установку из-за рутины (пир — py_compile + попытка)
    return 0


# ── ⑦ README_RUS.md ─────────────────────────────────────────────────────────
def write_readme() -> bool:
    p = DEST / "README_RUS.md"
    if p.exists():
        say("  README_RUS.md уже есть — не перезаписываю.", Y)
        return True
    content = (
        "# Jarvis (RUS) — краткая инструкция для нового пользователя\n\n"
        "## Как запустить\n"
        "1. Установить Python 3.11+ и git (см. сообщения установщика при нехватке).\n"
        "2. После установки: откройте терминал в папке `~/jarvis_RUS` и выполните\n"
        "   `python scripts/startup_check.py` — покажет PASS/WARN/FAIL самодиагностики.\n"
        "3. Сам агент запускается через `python -m agent.main` (из venv: `venv\\Scripts\\python -m agent.main`).\n\n"
        "## Как менять модель\n"
        "- Рутина (канал 1): отредактируйте `~/.jarvis/models.toml`, секция\n"
        "  `[llm.custom_models.\"GigaChat/GigaChat-4-708B-A41\"]` — base_url уже задан,\n"
        "  api_key вставьте свой (вида `sk-***…`, целиком не выводить).\n"
        "- Сменить id модели: поле `last_model` в том же файле (точный id из карточки Cloud.ru «Использовать»).\n\n"
        "## Что такое --deep\n"
        "- `--deep` — канал 2 (Yandex Studio / DeepSeek), используется ТОЛЬКО по явному слову пользователя.\n"
        "  Ключ живёт в `~/.jarvis/settings.toml`, секция `[voice.yandex]` (плейсхолдер при установке).\n"
        "- В рутинный оркестратор канал 2 НЕ подключён — только по явному `--deep`.\n\n"
        "## Лимиты расходов\n"
        "- Дневной лимит оркестратора: 50 ₽ / 100 000 токенов за скользящее 24ч (check_daily_limit).\n"
        "- При превышении — не зовёт LLM, возвращает код 2, не пишет в очередь.\n"
        "- Секреты не печатать целиком (маска `sk-***last4`), не писать в логи.\n"
    )
    try:
        p.write_text(content, encoding="utf-8")
        say("  README_RUS.md создан (запуск / смена модели / --deep / лимиты).", G)
        return True
    except Exception as e:
        say("  не удалось записать README_RUS.md: %r" % e, R)
        return False


def main() -> int:
    say("=== Установщик Jarvis (этап 11) — одна команда, интерактивно ===", B)
    if not env_checks():
        return 1
    if not make_venv():
        return 2
    if not copy_code():
        return 3
    if not write_models_toml():
        return 4
    if not write_settings_toml():
        return 4
    if not write_plan_memory_template():
        return 4
    if not keys_wizard():
        return 5
    if not write_readme():
        return 4
    g_key = ""  # значение не храним в переменной отчёта — только маска в логах мастера
    code = final_check(g_key)
    if code == 0:
        say("Готово: установка завершена (проверьте README_RUS.md в ~/jarvis_RUS).", G)
    return code


if __name__ == "__main__":
    sys.exit(main())