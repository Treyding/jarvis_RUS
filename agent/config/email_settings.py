"""邮箱服务配置：读取、校验、外科式落盘与运行时生效。

背景（aceFelix）：管家服务「邮箱服务」面板需要让桌面前端查看当前发件邮箱、修改
邮箱账号并配置 SMTP 服务信息（host/port/账号/授权码/发件人/默认收件人）。
W2（阶段 9）加了 IMAP **收件**配置（mail 事件源只需读信封头），同一张 [email]
表、同一套 secret 口径。

为什么不复用 desktop_settings.py 的白名单：
- 那边只支持 bool/int/float/time，且注释明确「密钥（api_key 等）一律不入 SCHEMA」；
- 其 `_toml_literal` 用 f'"{value}"' 不做转义，无法安全写入含引号/反斜杠的授权码。
故本模块独立承载 email 域配置，遵循与模型编辑 `has_key` 相同的安全范式：
- 读：`read_email_config` **不回传授权码明文**，只回 `has_password` 布尔；
- 写：`email.config.set` 中授权码**留空 = 保持原值**（与 ModelEditPayload.api_key 同口径）。

字段映射真源：`EMAIL_FIELDS`（协议键 → settings.toml [email] 字段 + Settings 属性 + 类型）。
落盘走 `agent/config/toml_writer.py` 的通用「单节多字段」外科式写入（与桌面设置
面板、W2 感知面板共用一份实现，保留注释与其他字段/节）。

@author aceFelix
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agent.config.toml_writer import bool_literal, save_section, str_literal


@dataclass(frozen=True)
class EmailField:
    """单个邮箱配置项的元数据。"""

    key: str  # 协议键（email.config.get/set payload 字段名）
    field: str  # settings.toml [email] 表字段名
    attr: str  # Settings 实例属性名
    kind: str  # bool / int / str
    secret: bool = False  # True=授权码类，读不回传明文、写留空=保持


# 协议键顺序即前端表单渲染顺序
EMAIL_FIELDS: tuple[EmailField, ...] = (
    EmailField("enabled", "enabled", "email_enabled", "bool"),
    EmailField("smtp_host", "smtp_host", "email_smtp_host", "str"),
    EmailField("smtp_port", "smtp_port", "email_smtp_port", "int"),
    EmailField("smtp_user", "smtp_user", "email_smtp_user", "str"),
    EmailField("smtp_password", "smtp_password", "email_smtp_password", "str", secret=True),
    EmailField("sender", "sender", "email_sender", "str"),
    EmailField("default_recipient", "default_recipient", "email_default_recipient", "str"),
    # 收件（W2 mail 源）：imap_password 可与 smtp_password 相同（163/QQ 同一个授权码），
    # 留空时源回退到 smtp_password，所以不强制用户录两遍。
    EmailField("imap_host", "imap_host", "email_imap_host", "str"),
    EmailField("imap_port", "imap_port", "email_imap_port", "int"),
    EmailField("imap_user", "imap_user", "email_imap_user", "str"),
    EmailField("imap_password", "imap_password", "email_imap_password", "str", secret=True),
    EmailField("imap_mailbox", "imap_mailbox", "email_imap_mailbox", "str"),
)

FIELD_BY_KEY: dict[str, EmailField] = {f.key: f for f in EMAIL_FIELDS}

# SMTP 端口合法区间（含）
PORT_MIN = 1
PORT_MAX = 65535


def read_email_config(settings: Any) -> dict[str, Any]:
    """读取邮箱配置运行时值（两类授权码都只回布尔，绝不回明文）。

    Args:
        settings: глобальный экземпляр Settings.

    Returns:
        Значения runtime несекретных полей + `has_password` (настроен ли код авторизации SMTP)
        + `has_imap_password` (доступные учётные данные IMAP: собственные или резервный код авторизации SMTP)
        + `imap_ready` (host/аккаунт/учётные данные все на месте; панель показывает “приём готов”).
    """
    result: dict[str, Any] = {}
    for f in EMAIL_FIELDS:
        if f.secret:
            continue
        value = getattr(settings, f.attr, None)
        if f.kind == "bool":
            result[f.key] = bool(value)
        elif f.kind == "int":
            result[f.key] = int(value) if value is not None else None
        else:
            result[f.key] = "" if value is None else str(value)
    smtp_password = bool(getattr(settings, "email_smtp_password", ""))
    imap_password = bool(getattr(settings, "email_imap_password", ""))
    result["has_password"] = smtp_password
    # IMAP 允许回退到 SMTP 授权码，所以“有凭据”= 两者任一已配
    result["has_imap_password"] = imap_password or smtp_password
    # 主机名也允许回退：未显式配 imap_host 时按 smtp_host 推断（163/QQ 等厂商
    # 是同域前缀互换）。不这么做，面板会在“已启用 + 授权码已配”的同时显示
    # “收件未就绪”，而用户根本不知道还差一个 host——2026-10 实机就是这个困惑。
    # 推导口径与 resolve_account 共用一份（derive_imap_host）。
    # @author aceFelix
    from agent.core.mail.imap import derive_imap_host

    imap_host = str(getattr(settings, "email_imap_host", "") or "").strip()
    if not imap_host:
        imap_host = derive_imap_host(str(getattr(settings, "email_smtp_host", "") or ""))
    result["imap_ready"] = bool(
        imap_host
        and str(getattr(settings, "email_imap_user", "")
                or getattr(settings, "email_smtp_user", "") or "").strip()
        and result["has_imap_password"]
    )
    # 面板文案用：告诉用户实际在用哪个 IMAP 主机（显式配的值或推导出来的值）
    result["imap_host_effective"] = imap_host
    return result


def validate_email_config(data: dict[str, Any]) -> dict[str, Any]:
    """校验 email.config.set 的入参并返回规范化后的补丁（仅含实际提交的键）。

    Правила:
    - неизвестные ключи игнорируются (протокол принимает только поля из EMAIL_FIELDS);
    - несоответствие типа / порт вне диапазона вызывают ValueError (ответ ok=false);
    - код авторизации — secret (и SMTP, и IMAP): **пустая строка = сохранить исходное значение** (не включать в патч),
      в патч попадает только непустая строка; не-строка (None и т.п.) также считается «не изменено».

    Args:
        data: payload протокола (может содержать одно или несколько полей настройки почты).

    Returns:
        Нормализованный патч ``{key: value}``; может быть пустым dict (вызывающий по этому определяет «нет действительных изменений»).
    """
    patch: dict[str, Any] = {}
    for key, value in data.items():
        field = FIELD_BY_KEY.get(key)
        if field is None:
            continue
        if field.secret:
            # 授权码留空 = 保持不变（明文不回传、不覆盖）
            if isinstance(value, str) and value != "":
                patch[key] = value
            continue
        if field.kind == "bool":
            if not isinstance(value, bool):
                raise ValueError(f"{key} 必须为布尔值")
            patch[key] = value
        elif field.kind == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{key} 必须为整数")
            if value < PORT_MIN or value > PORT_MAX:
                raise ValueError(f"{key} 必须在 {PORT_MIN}-{PORT_MAX} 之间")
            patch[key] = value
        else:  # str
            if not isinstance(value, str):
                raise ValueError(f"{key} 必须为字符串")
            patch[key] = value
    return patch


def apply_email_config(settings: Any, patch: dict[str, Any]) -> None:
    """把规范化补丁写进运行时 Settings 实例（SendEmailTool 每次现读，立即生效）。"""
    for key, value in patch.items():
        setattr(settings, FIELD_BY_KEY[key].attr, value)


def _toml_literal(field: EmailField, value: Any) -> str:
    """配置值转 TOML 字面量（字符串转义由 toml_writer.str_literal 统一承担）。"""
    if field.kind == "bool":
        return bool_literal(bool(value))
    if field.kind == "int":
        return str(int(value))
    return str_literal(str(value))


def save_email_config(patch: dict[str, Any]) -> bool:
    """外科式落盘多个邮箱配置项到 ~/.jarvis/settings.toml 的 [email] 表。

    Реализация делегируется toml_writer.save_section (если секция есть — замена/вставка по полям, если отсутствует — добавление,
    если файла нет — создание минимального файла). True означает успех; при сбое IO возвращается False (вызывающий
    по этому признаку сообщает об ошибке, не меняя runtime).
    """
    lines = {
        FIELD_BY_KEY[k].field: _toml_literal(FIELD_BY_KEY[k], v) for k, v in patch.items()
    }
    return save_section("email", lines)
