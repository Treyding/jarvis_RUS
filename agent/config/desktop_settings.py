"""桌面壳暴露的设置项：白名单 schema、校验、外科式落盘与运行时生效。

背景（aceFelix）：设置面板协议（settings.get/set）原仅暴露 proactive_tts_enabled，
第一批扩至简报/截止日期/TTS 语速音量等高频组（桌面壳设置面板分组渲染）。

**阶段 12 P2 改造（2026-10-27）**：本模块不再自己写一份字段表。原先的
`DESKTOP_SETTING_SPECS`（7 项）与 `config_specs.CONFIG_SPECS`（模型侧真源表）
是同一批字段的两份抄写，任一处漏改就会出现"面板能改"与"模型能改"两张名单
各说各话（实测就抓到过：感知总开关在协议两侧叫两个名字）。现在字段、类型、
范围、TOML 节/字段全部从真源表**派生**：

- `DESKTOP_SETTING_SPECS` = 真源表里标了 ``PANEL_DESKTOP`` 的那几项；
- `validate_setting` / `save_setting` / `_toml_literal` 转发给 config_specs 的
  通用实现（同一份范围检查与字面量渲染，两处口径不可能再分叉）。

对外 API 一个不变（`DESKTOP_SETTING_SPECS` / `SPEC_BY_KEY` / `SCHEDULE_KEYS` /
`validate_setting` / `read_setting` / `apply_setting` / `save_setting`）——server
与既有测试都照旧调用；`read_setting` 刻意仍保留自己的"属性缺失返回 None"
口径（面板据此显离线态），不跟着 config_specs 回落出厂缺省。
密钥（api_key 等）、自由路径与极客参数一律不进真源表的桌面面板集。

@author aceFelix
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agent.config.config_specs import (
    PANEL_DESKTOP,
    ConfigSpec,
    panel_specs,
    save_value,
    toml_literal,
    validate_value,
)


@dataclass(frozen=True)
class SettingSpec:
    """单个桌面可改设置项的元数据（由真源表派生，不另写一份）。

    Attributes:
        key / section / field / attr / kind / lo / hi: 与 ``ConfigSpec`` 同口径的视图。
        source: 对应的真源项——校验/落盘直接拿它转发，避免二次转换失真。
    """

    key: str  # ключ протокола (имя поля payload settings.get/set)
    section: str  # имя секции settings.toml
    field: str  # имя поля settings.toml
    attr: str  # имя атрибута экземпляра Settings
    kind: str  # bool / int / float / time
    lo: float | None = None  # нижняя граница числа (включительно)
    hi: float | None = None  # верхняя граница числа (включительно)
    source: ConfigSpec | None = None  # исходный элемент (обязателен при выводе, в тестовой заглушке можно опустить)


def _derive(spec: ConfigSpec) -> SettingSpec:
    """真源项 → 面板视图（字段一一对应，不额外推断）。"""
    return SettingSpec(
        spec.key, spec.section, spec.field, spec.attr, spec.kind, spec.lo, spec.hi, spec
    )


#: 面板可改项（顺序即真源表顺序；新增一项只改 config_specs 一处）
DESKTOP_SETTING_SPECS: tuple[SettingSpec, ...] = tuple(
    _derive(s) for s in panel_specs(PANEL_DESKTOP)
)

SPEC_BY_KEY: dict[str, SettingSpec] = {s.key: s for s in DESKTOP_SETTING_SPECS}

# 改动后需 ProactiveHub 重注册调度任务的键（调度任务是启动时快照，不重注册不生效）
SCHEDULE_KEYS = frozenset(
    {"briefing_enabled", "briefing_time", "deadline_enabled", "deadline_check_time"}
)


def validate_setting(key: str, value: Any) -> Any:
    """按真源表校验设置值并返回规范化值；未知键/类型不符/超范围抛 ValueError。

    Ошибка неизвестного ключа использует формулировку этого модуля ("неподдерживаемый параметр") — панель по ней различает
    "Опечатка в ключе" и "недопустимое значение" — при переадресации сохранять эту семантику.
    """
    spec = SPEC_BY_KEY.get(key)
    if spec is None or spec.source is None:
        raise ValueError(f"不支持的设置项 {key}")
    return validate_value(spec.source, value)


def read_setting(settings: Any, spec: SettingSpec) -> Any:
    """读取设置项运行时值（属性缺失返回 None，桌面壳据此显离线态）。

    Отличие от `config_specs.read_value` **намеренное**: там при отсутствии атрибута возвращается заводское значение по умолчанию
    (для модели и терминала — "фактически действующее значение"), здесь возвращается None (для панели — "не получено/не подключено").
    """
    value = getattr(settings, spec.attr, None)
    if value is None:
        return None
    if spec.kind == "bool":
        return bool(value)
    if spec.kind == "int":
        return int(value)
    if spec.kind == "float":
        return float(value)
    return str(value)


def apply_setting(settings: Any, spec: SettingSpec, value: Any) -> None:
    """把值写进运行时 Settings 实例（每次播报/判定现读的项立即生效）。"""
    setattr(settings, spec.attr, value)


def _toml_literal(spec: SettingSpec, value: Any) -> str:
    """设置值转 TOML 字面量（转发真源表的渲染：float 保留小数点）。"""
    if spec.source is None:
        raise ValueError(f"{spec.key} 缺少真源项，无法渲染 TOML 字面量")
    return toml_literal(spec.source, value)


def save_setting(spec: SettingSpec, value: Any) -> bool:
    """外科式落盘单个设置项到 ~/.jarvis/settings.toml（实现委派 config_specs）。

    True означает успех; при сбое IO возвращается False (вызывающий по этому признаку сообщает об ошибке, не меняя runtime).

    @author aceFelix
    """
    if spec.source is None:
        return False
    return save_value(spec.source, value)
