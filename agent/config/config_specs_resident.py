"""常驻托盘形态（v2.7）的可改配置项（10 项）。

为什么单独一个模块（同 `config_specs_llm.py` 的先例）：
`config_specs.py` 已贴近 900 行门禁，一个配置域塞不进去；本模块只有数据，
解析/校验/落盘分派全在既有链路（`config_kinds` / `config_store`），不新增逻辑。

分级口径（与计划文档 A.2 一致）：
- `enabled` / `wake_on_start` 涉及「常驻本体与麦克风常开」，归 confirm；
- `particle_*` / `idle_hide_seconds` / `default_terminal` 是纯表达层，归 auto；
- `particle_*` 是 Qt 装配期快照（改完需重启常驻进程），故 restart；
  其余项运行期现读，归 live。

@author aceFelix
@since 2026-12-02
"""

from __future__ import annotations

from agent.config.config_specs import (
    APPLY_LIVE,
    APPLY_RESTART,
    TIER_CONFIRM,
    ConfigSpec,
)

#: 终端选择器的可选值（与 launcher 的探测顺序一致）
TERMINAL_CHOICES: tuple[str, ...] = (
    "auto", "cmd", "powershell", "pwsh", "gitbash", "wt",
)

RESIDENT_SPECS: tuple[ConfigSpec, ...] = (
    ConfigSpec(
        "resident_enabled", "resident", "enabled", "resident_enabled", "bool",
        "Переключатель постоянного трея", "При включении доступен python -m agent.resident в трее (выкл = полностью как раньше)",
        tier=TIER_CONFIRM, apply_mode=APPLY_RESTART, default=False,
    ),
    ConfigSpec(
        "resident_wake_on_start", "resident", "wake_on_start",
        "resident_wake_on_start", "bool",
        "Голосовая готовность в трее", "При включении трей сразу переходит в режим ожидания пробуждения (микрофон всегда включён; расход энергии и приватность — на вас)",
        tier=TIER_CONFIRM, apply_mode=APPLY_RESTART, default=False,
    ),
    ConfigSpec(
        "particle_theme", "resident", "particle_theme", "resident_particle_theme", "enum",
        "Тема частиц", "Цвет реактора: jarvis=электрик-синий / friday=неоново-зелёный",
        apply_mode=APPLY_RESTART, choices=("jarvis", "friday"), default="jarvis",
    ),
    ConfigSpec(
        "particle_style", "resident", "particle_style",
        "resident_particle_style", "enum",
        "Стиль частиц", "reactor=реактор в стиле SVG / particles=текущие три слоя частиц",
        apply_mode=APPLY_RESTART, choices=("reactor", "particles"), default="reactor",
    ),
    ConfigSpec(
        "particle_size", "resident", "particle_size", "resident_particle_size", "int",
        "Диаметр реактора（px）", "Сторона окна частиц; больше — красивее и прожорливее CPU, максимум 480",
        apply_mode=APPLY_RESTART, lo=120, hi=480, default=360,
    ),
    ConfigSpec(
        "particle_fps", "resident", "particle_fps", "resident_particle_fps", "int",
        "Частота кадров частиц", "Прозрачное окно использует программную композицию; выше 30 загрузит CPU на максимум, предел — 30",
        apply_mode=APPLY_RESTART, lo=10, hi=30, default=30,
    ),
    ConfigSpec(
        "idle_hide_seconds", "resident", "idle_hide_seconds",
        "resident_idle_hide_seconds", "float",
        "Секунды тишины до скрытия", "После стольких секунд без речи окно частиц полностью скрывается (скрытие останавливает таймер и не нагружает CPU)",
        apply_mode=APPLY_LIVE, lo=0.0, hi=60.0, default=3.0,
    ),
    ConfigSpec(
        "default_terminal", "resident", "default_terminal", "resident_default_terminal",
        "enum",
        "Терминал по умолчанию", "Какой терминал открывает ярлык на рабочем столе; auto=определять по cmd→powershell→pwsh→gitbash→wt",
        apply_mode=APPLY_LIVE, choices=TERMINAL_CHOICES, default="auto",
    ),
    ConfigSpec(
        "default_workdir", "resident", "default_workdir", "resident_default_workdir", "str",
        "Стартовая папка терминала", "Папка, в которой ярлык открывает терминал; пусто = использовать глобальный workdir",
        apply_mode=APPLY_LIVE, default="",
    ),
    ConfigSpec(
        "log_max_kb", "resident", "log_max_kb", "resident_log_max_kb", "int",
        "Лимит лога резидента（KB）", "При превышении размера resident.log ротируется в .1",
        apply_mode=APPLY_LIVE, lo=64, hi=10240, default=512,
    ),
)

__all__ = ["RESIDENT_SPECS", "TERMINAL_CHOICES"]
