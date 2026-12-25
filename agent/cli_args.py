"""CLI 参数定义（从 main.py 拆出，纯声明式，不依赖业务逻辑）。

拆分依据：`main.py` 已到 900 行上限，而 argparse 契约与 REPL 主流程无关；
独立成文件后新增参数不再挤占会话代码的行数预算。

@author aceFelix
@since 2026-12-02
"""

from __future__ import annotations

import argparse


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """解析命令行参数。

    @author aceFelix
    """
    from agent import __version__

    p = argparse.ArgumentParser(
        prog="jarvis",
        description="Персональный AI-агент для ПК",
    )
    p.add_argument(
        "--version",
        action="version",
        version=f"jarvis {__version__}",
        help="Показать версию и выйти",
    )
    p.add_argument(
        "--provider-sdk",
        choices=["mock", "anthropic", "openai"],
        help="Provider SDK (протокол доступа, по умолчанию mock — работает и без key)",
    )
    p.add_argument("--model", help="Имя модели (по умолчанию — провайдер по умолчанию)")
    p.add_argument("--api-key", help="API key (можно через переменную окружения)")
    p.add_argument("--base-url", help="API base URL (для OpenAI-совместимых сервисов)")
    p.add_argument("--workdir", help="Рабочий каталог (по умолчанию текущий)")
    p.add_argument(
        "--mode",
        choices=["default", "plan", "accept_edits", "yolo"],
        help="Режим прав",
    )
    p.add_argument("--max-tokens", type=int, help="Максимум токенов на один раунд")
    p.add_argument("--max-iterations", type=int, help="Максимум итераций инструментов за один диалог")
    p.add_argument("--verbose", action="store_true", help="Подробный вывод (со статистикой)")
    p.add_argument("--debug", action="store_true", help="Режим отладки (печать стека исключений)")
    p.add_argument(
        "--no-boot",
        action="store_true",
        help="Пропустить стартовую анимацию (сразу показать баннер)",
    )
    p.add_argument(
        "--config-show",
        action="store_true",
        dest="config_show",
        help="Показать действующую полную конфигурацию (слитые слои + статус MCP)",
    )
    p.add_argument(
        "--quick",
        action="store_true",
        help="Быстрый запуск: пропустить boot animation / MCP / LSP, лениво грузить harness (для горячей клавиши)",
    )
    p.add_argument(
        "--init",
        nargs="?",
        const="",
        default=None,
        metavar="[full|voice]",
        help="Интерактивный мастер настройки (выбор провайдера → ввод ключа → проверка соединения → сохранение); можно full или voice",
    )
    p.add_argument(
        "--serve",
        action="store_true",
        help="headless API-сервис (для внешних фронтендов jarvis-desktop по WebSocket)",
    )
    p.add_argument(
        "--resident",
        action="store_true",
        help="Запуск в режиме постоянного трея (равносильно python -m agent.resident)",
    )
    p.add_argument(
        "--launcher",
        action="store_true",
        help="Открыть выбор терминала и запустить jarvis в рабочем каталоге по умолчанию (вход с рабочего стола)",
    )
    p.add_argument(
        "--install-shortcut",
        action="store_true",
        help="Создать ярлык JARVIS на рабочем столе",
    )
    p.add_argument(
        "--uninstall-shortcut",
        action="store_true",
        help="Удалить ярлык JARVIS с рабочего стола",
    )
    p.add_argument(
        "--install-autostart",
        action="store_true",
        help="Включить автозапуск: после входа сразу поднимать постоянный трей (без ярлыка)",
    )
    p.add_argument(
        "--uninstall-autostart",
        action="store_true",
        help="Выключить автозапуск",
    )
    p.add_argument(
        "--autostart-status",
        action="store_true",
        help="Показать состояние автозапуска",
    )
    p.add_argument(
        "--update",
        action="store_true",
        help="Проверить и обновить jarvis до последней версии (не входить в диалог, равносильно /update в REPL)",
    )
    p.add_argument(
        "--doctor",
        action="store_true",
        help="Проверить ядро рантайма, зависимости-возможности и состояние конфигурации (LLM SDK ≠ список провайдеров)",
    )
    p.add_argument(
        "--no-identity",
        action="store_true",
        dest="no_identity",
        help="Пропустить три вопроса профиля при первом запуске (имя / пол / обращение)",
    )
    p.add_argument(
        "--no-update-check",
        action="store_true",
        dest="no_update_check",
        help="Пропустить проверку обновлений при запуске (равносильно settings.toml [update] check = false)",
    )
    return p.parse_args(argv)
