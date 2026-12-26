# -*- coding: utf-8 -*-
"""Этап 11: страница ввода ключей визарда (используется install.py в Inno-режиме --iss).
Скрытый ввод (PasswordChar на стороне Inno; здесь — не-эхо чтение), маска sk-***last4, значения НЕ в логи.
Два поля: Cloud.ru (GigaChat, канал 1 — models.toml) и Yandex (канал 2, --deep — settings.toml)."""
import getpass
import sys

from install import say, GIGACHAT_KEY_PH, YANDEX_KEY_PH, HOME_DOT, substitute_key, mask_key


def key_prompt_iss(text: str, placeholder: str) -> str:
    """Скрытый ввод (getpass — не печатает символы). Возвращает значение (не выводя целиком)."""
    say(text)
    try:
        v = getpass.getpass("  %s: " % placeholder)
    except Exception:
        v = ""
    if v:
        say("  Принят: %s (значение не показано целиком, в логи не пишется)." % mask_key(v))
    else:
        say("  Пропущен (останется плейсхолдер).")
    return v.strip()


def keys_wizard_iss() -> tuple:
    """Версия мастера для Inno (--iss): не печатает ключи, в stdout только pct|text (без значений)."""
    models = HOME_DOT / "models.toml"
    settings = HOME_DOT / "settings.toml"
    g = key_prompt_iss("  Ключ Cloud.ru (канал 1, GigaChat):", GIGACHAT_KEY_PH)
    y = key_prompt_iss("  Ключ Yandex (канал 2, --deep, можно пропустить):", YANDEX_KEY_PH)
    ok = True
    if g and models.exists():
        ok = substitute_key(models, GIGACHAT_KEY_PH, g, "models.toml GigaChat") and ok
    if y and settings.exists():
        ok = substitute_key(settings, YANDEX_KEY_PH, y, "settings.toml yandex") and ok
    return ok, g, y