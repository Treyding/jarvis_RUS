"""模型管理模块。

负责自定义模型表单、模型切换、模型列表展示等与 LLM 模型相关的交互逻辑。

@author aceFelix
"""

from __future__ import annotations

import os
from dataclasses import replace
from typing import Any

from agent.config.settings import Settings
from agent.config.vendors import (
    MODEL_VENDOR_OPTIONS,
    VENDOR_ENV_KEYS,
    VENDOR_LABELS,
    VENDOR_PREFIX_HINTS,
)
from agent.core.query_loop import QueryLoop
from agent.llm.model_capability import (
    MODEL_TYPE_MULTIMODAL,
    MODEL_TYPE_TEXT,
    describe_model_type,
    infer_model_type_from_id,
    normalize_model_type,
    resolve_model_type,
    vision_form_default,
)
from agent.ui.cli import RichCLI


# 模型厂商选项、前缀映射与环境变量表都归 `agent/config/vendors.py`（厂商元数据的
# 唯一归属），这里只做导入并沿用原有私有名，避免调用方与测试的导入路径变化。
# @author aceFelix
_MODEL_VENDOR_OPTIONS = MODEL_VENDOR_OPTIONS
_VENDOR_LABELS = VENDOR_LABELS
_VENDOR_PREFIX_HINTS = VENDOR_PREFIX_HINTS
_VENDOR_ENV_KEYS = VENDOR_ENV_KEYS

# 模型类型表单选项。添加、改自定义、改内置三处表单共用（以前各抄一份，
# 改选项时容易漏掉一处，而三处的默认值确实曾不一致）。
#
# 为什么没有 unknown 这一项：选项是要用户拿主意的决定，而“我不知道”不是一个
# 可执行的决定——没确认过的配置打开表单时映射到保守那一边（vision_form_default），
# 用户看过一眼表单保存后它就从 unknown 变成确定值，这正是我们想要的。
# @author aceFelix
_MODEL_TYPE_OPTIONS: list[tuple[str, str]] = [
    (MODEL_TYPE_MULTIMODAL, "мультимодальный — распознавание картинок"),
    (MODEL_TYPE_TEXT, "текст — визуал отключён (экономит токены)"),
]

# 「Provider SDK」表单字段：值仍是 provider_sdk（openai/anthropic/dashscope/zai），
# 显示名按厂商官方 SDK 命名。三处模型表单（添加 / 改自定义 / 改内置）共用同一份，
# 避免以前三处各抄一份导致选项漂移。
# @author aceFelix
# @since 2026-12-08
_PROVIDER_SDK_LABEL = "Provider SDK"
_PROVIDER_SDK_OPTIONS: list[tuple[str, str]] = [
    ("openai", "OpenAI SDK"),
    ("anthropic", "Anthropic SDK"),
    ("dashscope", "DashScope SDK"),
    ("zai", "ZhipuAI SDK"),
]


__all__ = [
    "_MODEL_VENDOR_OPTIONS",
    "_VENDOR_LABELS",
    "_infer_model_vendor",
    "_infer_base_url",
    "_add_custom_model_flow",
    "_pick_model_action",
    "_edit_custom_model",
    "_edit_builtin_model",
    "_delete_custom_model",
    "_remove_custom_model_from_toml",
    "_switch_model",
    "_list_models",
]


def _infer_model_vendor(model_name: str, cfg: dict[str, Any] | None = None) -> str:
    """推断模型所属厂商。

    优先使用自定义模型配置中的 vendor 字段；
    否则根据模型名前缀推断；无法推断时返回 "other"。

    Args:
        model_name: 模型名。
        cfg: 自定义模型配置字典，可选。

    Returns:
        厂商 value（对应 _MODEL_VENDOR_OPTIONS 中的 value）。

    @author aceFelix
    """
    if cfg and isinstance(cfg, dict):
        vendor = cfg.get("vendor")
        if vendor:
            # zai 是接口类型（智谱 ZhipuAi SDK），不是厂商，映射回 zhipu
            if vendor == "zai":
                return "zhipu"
            if vendor in _VENDOR_LABELS:
                return vendor
    name_lower = model_name.lower()
    if name_lower.startswith("qwen"):
        return "dashscope"
    if name_lower.startswith("deepseek"):
        return "deepseek"
    if name_lower.startswith("glm"):
        return "zhipu"
    if name_lower.startswith("siliconflow"):
        return "siliconflow"
    # 厂商 key 与模型前缀不一致的厂商（新增 6 家）走显式映射表。
    for prefix, vendor in _VENDOR_PREFIX_HINTS.items():
        if name_lower.startswith(prefix):
            return vendor
    # MiniMax / Moonshot / OpenAI 等模型名通常与厂商名一致
    for vendor, _ in _MODEL_VENDOR_OPTIONS:
        if name_lower.startswith(vendor):
            return vendor
    return "other"


def _infer_base_url(vendor: str, provider_sdk: str) -> str:
    """根据厂商和接口协议推断默认 Base URL。

    **不在这里维护第二张表**：厂商 → 默认地址的单一来源是
    ``agent/config/vendors.py``（首启 `/init` 也用同一份）。历史上两处各写一份，
    立刻漂移成「DeepSeek 少了 `/v1`、小米 MiMo 只在一边有」——首启配的能连通，
    用 `/models` 添加的同厂商模型连不通。

    DashScope / 智谱 ZhipuAi SDK 模式由 SDK 内部管理 endpoint，返回空串；
    未知厂商同样返回空串，由用户手动填写。

    @author aceFelix
    """
    from agent.config.vendors import default_base_url

    return default_base_url(vendor, provider_sdk)


def _vendor_env_key(vendor: str) -> str:
    """按厂商读环境变量 Key（表单留空且 keyring 没有时的第二兜底）。"""
    for name in _VENDOR_ENV_KEYS.get(vendor, ()):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def _rank_catalog_models(vendor: str, models: list[str]) -> list[str]:
    """过滤专用模型并按“版本新→旧”排序（尤其 DashScope 不按时间返回）。

    Args:
        vendor: ключ вендора; DashScope сортирует по версии/уровню qwen.
        models: id моделей, возвращаемые вендором.

    @author aceFelix
    @since 2026-12-06
    """
    import re

    noise = (
        "embedding", "embed", "rerank", "tts", "asr", "whisper",
        "cosyvoice", "paraformer", "wanx", "ocr", "image", "video",
        "diffusion", "flux", "sam",
    )
    chat = [m for m in models if not any(n in m.lower() for n in noise)] or models
    if vendor == "zhipu":
        def _glm_key(mid: str) -> tuple:
            m = re.search(r"glm[-_]?(\d+(?:\.\d+)?)", mid.lower())
            if not m:
                return (-1.0, -1, mid)
            low = mid.lower()
            base = 0 if "air" in low else 1
            return (float(m.group(1)), base, mid)
        glm = [m for m in chat if "glm" in m.lower()]
        others = [m for m in chat if "glm" not in m.lower()]
        return sorted(glm, key=_glm_key, reverse=True) + others if glm else chat
    if vendor != "dashscope":
        return chat

    def _key(mid: str) -> tuple:
        m = re.search(r"qwen(\d+(?:\.\d+)?)", mid.lower())
        if not m:
            return (-1.0, 0, -1, mid)
        version = float(m.group(1))
        low = mid.lower()
        tier = 3 if "max" in low else 2 if "plus" in low else 1 if "flash" in low else 0
        alias = 0 if re.search(r"-\d{4}-\d{2}-\d{2}$", low) else 1
        return (version, alias, tier, mid)

    qwen = [m for m in chat if "qwen" in m.lower()]
    if not qwen:
        return chat
    # 同一版本+档位已有别名时，丢掉日期快照（避免占满前 5）
    aliases = {
        (_key(m)[0], _key(m)[2])
        for m in qwen
        if _key(m)[1] == 1
    }
    qwen = [m for m in qwen if not (_key(m)[1] == 0 and (_key(m)[0], _key(m)[2]) in aliases)]
    others = [m for m in chat if "qwen" not in m.lower()]
    return sorted(qwen, key=_key, reverse=True) + others


def _vendor_catalog_options(values: dict[str, str]) -> list[tuple[str, str]]:
    """表单“模型名”字段的动态选项：拉取该厂商最新 20 个模型。

    Key берётся по порядку: форма > keyring > переменная окружения вендора; без Key/при ошибке получения возвращается пустой список,
    поле автоматически переходит в ручной ввод.

    Зачем ``newest_first=True`` (исправление 2026-12-08): порядок от вендора не гарантирует новое→старое.
    StepFun на практике `GET /v1/models` возвращает 39 моделей по ``created`` **по возрастанию** (самые старые первыми),
    Старая реализация не сортировала + обрезала ``[:5]``, в выпадающем списке оставались только старые модели вроде step-1o-* / step-audio-2,
    Самая новая step-5 стояла на 39-м месте и обрезалась. Сортировка по полю ``created`` вендора, без догадок по имени.

    @author aceFelix
    @since 2026-12-06
    @updated 2026-12-08
    """
    from agent.llm import model_catalog

    vendor = (values.get("模型厂商") or "deepseek").strip()
    key = (values.get("API Key") or "").strip()
    key = key or _vendor_api_key(vendor) or _vendor_env_key(vendor)
    if not key:
        return []
    provider_sdk = "anthropic" if vendor == "anthropic" else "openai"
    base_url = _infer_base_url(vendor, provider_sdk)
    models, _reason = model_catalog.fetch_with_reason(
        provider_sdk=provider_sdk,
        base_url=base_url,
        api_key=key,
        timeout=6.0,
        newest_first=True,
    )
    ranked = _rank_catalog_models(vendor, models)[:20]
    return [(m, m) for m in ranked]


def _add_custom_model_flow(ui: RichCLI, settings: Settings) -> bool:
    """两步式添加自定义模型：填参数 → 拉取并选择模型。

    «Имя модели» в форме — поле catalog: при фокусе сразу подтягиваются последние 5 моделей вендора,
    под полем раскрывается для выбора ↑↓ (можно и вручную), без повторного окна после отправки.

    Returns:
        True означает успешное добавление (settings.custom_models обновлён).
    """
    from agent.ui.terminal_picker import form_input

    fields = [
        {
            "name": "模型厂商",
            "type": "select",
            "options": _MODEL_VENDOR_OPTIONS,
            "default": "deepseek",
        },
        {
            "name": "API Key",
            "type": "password",
            "placeholder": "留空使用全局 Key（keyring / 环境变量）",
            "default": "",
        },
        {
            "name": "模型名",
            "type": "catalog",
            "loader": _vendor_catalog_options,
            "placeholder": "移动到此处自动拉取该厂商最新 5 个模型…",
        },
        {
            "name": _PROVIDER_SDK_LABEL,
            "type": "select",
            "options": _PROVIDER_SDK_OPTIONS,
            "default": "openai",
        },
        {
            "name": "Base URL",
            "type": "text",
            "placeholder": "留空自动推断（例如: https://api.deepseek.com）",
            "default": "",
        },
        {
            "name": "模型类型",
            "type": "select",
            "options": _MODEL_TYPE_OPTIONS,
            # 新模型保守给 text（见 docs/roadmap/memory-config/PLAN-self-config.md P4 记录 ②）
            "default": MODEL_TYPE_TEXT,
        },
    ]

    result = form_input(title="添加自定义模型", fields=fields)
    if result is None:
1.          ui.info("Отменено")
        return False

    provider_sdk = result[_PROVIDER_SDK_LABEL]
    vendor = result.get("模型厂商", "deepseek") or "deepseek"
    base_url = (result.get("Base URL") or "").strip()
    # Base URL 留空时按厂商自动推断，减少用户手动填写。
    if not base_url:
        base_url = _infer_base_url(vendor, provider_sdk)
    api_key = (result.get("API Key") or "").strip()
    model_type = result["模型类型"]

    name = (result.get("模型名") or "").strip()
    if not name:
2.          ui.warn("Модель не выбрана（при неудачной загрузке списка можно ввести вручную）")
        return False

    # 落盘字段：vendor = 厂商（deepseek/dashscope…），provider_sdk = 接入协议
    # （openai/anthropic…）。两者语义不同，不可互相兜底。
    # @author aceFelix
    # @since 2026-12-08
    config = {
        "name": name,
        "vendor": vendor,
        "provider_sdk": provider_sdk,
        "base_url": base_url,
        "api_key": api_key,
        "model_type": model_type,
    }

    try:
        from agent.config.settings import save_custom_model
        if save_custom_model(name, config):
            settings.custom_models[name] = config
            mlabel = describe_model_type(model_type)
3.              ui.info(f"Модель「{name}」добавлена и сохранена（{mlabel}）")
            return True
        else:
4.              ui.warn("Ошибка сохранения：не удалось записать ~/.jarvis/models.toml")
            return False
    except Exception as e:
5.          ui.error(f"Ошибка сохранения модели: {e}")
        return False


def _pick_model_action(ui: RichCLI, model_name: str, *, allow_delete: bool = True) -> str | None:
    """弹出操作菜单：修改配置 / 删除模型 / 取消。返回 "edit" / "delete" / None。"""
    from agent.ui.terminal_picker import pick_from_list

    items = [
        ("edit", "Изменить конфигурацию", f"Изменить параметры «{model_name}»: интерфейс/Key/тип и т.п."),
    ]
    if allow_delete:
        items.append(("delete", "Удалить модель", f"Удалить «{model_name}» из списка (необратимо)"))
    items.append(("cancel", "Отмена", "Вернуться к списку моделей"))
    return pick_from_list(items, title=f"Управление «{model_name}»", current="cancel")


def _edit_custom_model(ui: RichCLI, settings: Settings, name: str) -> str | None:
    """弹出表单编辑自定义模型配置，保存到 TOML 和内存。

    Returns:
        最终保存的模型名（用户可能改了名）；取消、配置无效或保存失败返回 ``None``。
        返回名字而不是 bool，是因为调用方需要知道“改的是不是运行中的那个模型”
        以及“改名后应该切到哪个名字”。

    @author aceFelix
    """
    from agent.ui.terminal_picker import form_input

    cfg = settings.custom_models.get(name)
    if not isinstance(cfg, dict):
        ui.warn(f"Конфигурация модели «{name}» недействительна")
        return None

    fields = [
        {
            "name": "Вендор модели", "type": "select",
            "options": _MODEL_VENDOR_OPTIONS,
            "default": cfg.get("vendor", "deepseek"),
        },
        {"name": "Имя модели", "type": "text", "default": name},
        {"name": "API Key", "type": "password", "default": cfg.get("api_key", "")},
        {
            "name": _PROVIDER_SDK_LABEL, "type": "select",
            "options": _PROVIDER_SDK_OPTIONS,
            "default": cfg.get("provider_sdk", "openai"),
        },
        {"name": "Base URL", "type": "text", "default": cfg.get("base_url", "")},
        {
            "name": "Тип модели", "type": "select",
            "options": _MODEL_TYPE_OPTIONS,
            # 历史配置可能没写 model_type → unknown，表单上落到保守的一边（text）
            "default": vision_form_default(cfg.get("model_type")),
        },
    ]

    result = form_input(title=f"Изменить «{name}»", fields=fields)
    if result is None:
        ui.info("Отменено")
        return None

    new_name = (result.get("Имя модели") or "").strip()
    if not new_name:
        ui.warn("Имя модели не может быть пустым")
        return None

    new_vendor = result.get("Вендор модели", "deepseek") or "deepseek"
    new_provider_sdk = result[_PROVIDER_SDK_LABEL]
    new_base_url = (result.get("Base URL") or "").strip()
    # Base URL 留空时按厂商自动推断。
    if not new_base_url:
        new_base_url = _infer_base_url(new_vendor, new_provider_sdk)
    new_config = {
        "name": new_name,
        "vendor": new_vendor,
        "provider_sdk": new_provider_sdk,
        "base_url": new_base_url,
        "api_key": (result.get("API Key") or "").strip(),
        "model_type": result["Тип модели"],
    }

    from agent.config.settings import save_custom_model

    # 先存新名，成功后再删旧名。旧顺序（先删后存）在保存失败时会把用户
    # 现有模型直接从内存里抹掉——一次写盘失败就丢配置。@author aceFelix
    if not save_custom_model(new_name, new_config):
        ui.warn("Сохранение не удалось")
        return None

    settings.custom_models[new_name] = new_config
    if new_name != name:
        _remove_custom_model_from_toml(name)
        settings.custom_models.pop(name, None)
    ui.info(f"Конфигурация модели «{new_name}» обновлена")
    return new_name


def _edit_builtin_model(ui: RichCLI, settings: Settings, name: str) -> str | None:
    """编辑内置模型（qwen 系列等）的覆盖配置。

    内置模型名固定不可改（来自运行时从阿里云百炼拉取的清单，见
    ``agent/llm/builtin_models.py``），这里编辑的是"用户级覆盖配置"：保存到
    ~/.jarvis/models.toml 的 [llm.custom_models."{name}"] 节，启动时和 /models
    切换时会优先使用此配置而非内置默认。

    默认值取自内置端点（百炼地址 + 内置 key 链），不再取 settings 顶层字段——
    主 LLM 若是别家，把别家端点当成内置默认值预填，用户不改一个字就会把 Qwen
    存成连不通的配置。

    Returns:
        保存成功返回模型名（内置模型名不可改）；取消或失败返回 ``None``。

    @author aceFelix
    @updated 2026-12-08
    """
    from agent.llm.builtin_models import builtin_endpoint
    from agent.ui.terminal_picker import form_input

    # 默认值：内置端点（协议 / base_url / key 全部由 builtin_models 给定）
    default_api_fmt, default_base_url, default_api_key = builtin_endpoint(settings)
    default_vendor = "dashscope"

    # 若该内置模型已有自定义覆盖配置，用其作为默认值
    existing = settings.custom_models.get(name)
    if isinstance(existing, dict):
        default_vendor = existing.get("vendor", default_vendor)
        default_api_fmt = existing.get("provider_sdk", default_api_fmt)
        # DashScope / 智谱 ZhipuAi SDK 模式下 base_url 由 SDK 内部自管，
        # 用空字符串避免误填 OpenAI 兼容路径。
        if default_api_fmt in ("dashscope", "zai"):
            default_base_url = ""
        else:
            default_base_url = existing.get("base_url", default_base_url) or default_base_url
        default_api_key = existing.get("api_key", default_api_key) or default_api_key
        # 已有覆盖配置但没写 model_type → unknown（不能替用户猜成多模态）
        default_model_type = normalize_model_type(existing.get("model_type"))
    else:
        # 未覆盖时，若顶层 provider_sdk 是 dashscope 或 zai，base_url 也用空（避免误导）
        if default_api_fmt in ("dashscope", "zai"):
            default_base_url = ""
        # 内置清单 2026-12-08 起改为运行时拉取，不再有「发货清单一律多模态」的
        # 静态例外；按模型 id 启发式给默认值（vl/omni/vision → 多模态）。
        # @author aceFelix
        # @since 2026-12-08
        default_model_type = infer_model_type_from_id(name)

    fields = [
        {
            "name": "Вендор модели", "type": "select",
            "options": _MODEL_VENDOR_OPTIONS,
            "default": default_vendor,
        },
        {"name": "API Key", "type": "password", "default": default_api_key},
        {
            "name": _PROVIDER_SDK_LABEL, "type": "select",
            "options": _PROVIDER_SDK_OPTIONS,
            "default": default_api_fmt,
        },
        {"name": "Base URL", "type": "text", "default": default_base_url},
        {
            "name": "Тип модели", "type": "select",
            "options": _MODEL_TYPE_OPTIONS,
            "default": vision_form_default(default_model_type),
        },
    ]

    result = form_input(title=f"Изменить встроенную модель «{name}»", fields=fields)
    if result is None:
        ui.info("Отменено")
        return None

    vendor = result.get("Вендор модели", "dashscope") or "dashscope"
    api_fmt = result[_PROVIDER_SDK_LABEL]
    base_url = (result.get("Base URL") or "").strip()
    # Base URL 留空时按厂商自动推断。
    if not base_url:
        base_url = _infer_base_url(vendor, api_fmt)
    api_key = (result.get("API Key") or "").strip()
    model_type = result["Тип модели"]

    config = {
        "name": name,
        "vendor": vendor,
        "provider_sdk": api_fmt,
        "base_url": base_url,
        "api_key": api_key,
        "model_type": model_type,
    }

    from agent.config.settings import save_custom_model
    if save_custom_model(name, config):
        settings.custom_models[name] = config
        # 不再笼统地说“重启后生效”：若改的正是运行中的模型，/models 会立刻
        # 按新配置重建 provider（见 handle_models 的 force 分支）。
        ui.info(f"Для встроенной модели «{name}» сохранена пользовательская переопределяющая конфигурация (если изменена текущая модель, применится сразу)")
        return name
    ui.warn("Сохранение не удалось: невозможно записать ~/.jarvis/models.toml")
    return None


def _delete_custom_model(ui: RichCLI, settings: Settings, name: str) -> None:
    """确认并删除自定义模型。"""
    from agent.ui.terminal_picker import pick_from_list

    confirm_items = [
        ("yes", "确认删除", f"永久移除「{name}」"),
        ("no", "取消", "保留模型"),
    ]
    choice = pick_from_list(confirm_items, title=f"⚠ 确认删除「{name}」？", current="no")
    if choice != "yes":
【нужно】         ui.info("ужеотмена")
        return

    _remove_custom_model_from_toml(name)
    settings.custom_models.pop(name, None)
6.      ui.info(f"Модель「{name}」удалена")


def _remove_custom_model_from_toml(name: str) -> None:
    """从 ~/.jarvis/models.toml 中移除指定自定义模型段（/models 删除）。

    После разделения домена моделей в 2026-09 реализация записи/удаления унифицирована в agent/config/models_config.py.

    @author aceFelix
    """
    from agent.config.models_config import remove_custom_model

    remove_custom_model(name)


def _vendor_api_key(vendor: str) -> str:
    """按厂商从系统 keyring 取 API Key；取不到返回空串（由调用方决定回落）。

    Почему при смене вендора обязательно проверять и key: политика `keyring_store` — «TOML больше не записывает api_key
    в открытом виде (это берёт на себя keyring)» (S-01), поэтому `api_key` в записи пользовательской модели **обычно пустой**.
    Старый код использовал его как критерий различия и при пустом значении наследовал текущий key, поэтому при возврате к исходному вендору оставался key другого вендора —
    После исправления endpoint ошибка превратится лишь из 404 в 401. Если не найдено — не ошибка: вызывающая сторона всё равно наследует `settings.api_key`.

    @author aceFelix
    """
    if not vendor or vendor in ("other", "custom"):
        return ""
    try:
        from agent.config.keyring_store import load_api_key

        return load_api_key(vendor) or ""
    except Exception:  # noqa: BLE001 - keyring 不可用（无 Secret Service / CI）降级为继承
        return ""


def _switch_target_changed_vendor(
    target_vendor: str, api_fmt: str, cfg: dict[str, Any], base: Settings
) -> bool:
    """判定「目标模型所属厂商」与「运行中 provider 所属厂商」是否已不是同一家。

    Участвует в решении о пересоздании только если cfg явно не задаёт base_url (то есть опирается на вывод). Три безопасных условия без пересоздания:
    - вендора нельзя определить (custom/other или имя модели без префикса): нет оснований, ничего не трогаем;
    - endpoint вендора управляется SDK (`_infer_base_url` возвращает пустую строку): нет host для сравнения;
    - host текущего base_url отсутствует в таблице вендоров (пользовательский шлюз/прокси): нельзя считать это
      доказательством «не тот вендор», иначе трафик, который должен идти через прокси, уйдёт на официальный адрес.

    @author aceFelix
    """
    if cfg.get("base_url") or not target_vendor or target_vendor in ("other", "custom"):
        return False
    from agent.config.vendors import host_of, is_known_vendor_host

    expected_url = _infer_base_url(target_vendor, api_fmt)
    if not expected_url or not is_known_vendor_host(base.base_url):
        return False
    return host_of(expected_url) != host_of(base.base_url)


def _build_switched_provider(
    settings: Settings,
    provider: object,
    model_name: str,
    *,
    baseline: Settings | None = None,
    force: bool = False,
) -> tuple[object, str, Settings]:
    """按目标模型构造 provider（REPL /model 与工作台热切换共用）。

    Пользовательская модель: сначала вычислить **ожидаемые** для неё endpoint и ключ (явная конфигурация > вывод по вендору-владельцу > если пусто —
    наследовать текущие), затем сравнить с «endpoint текущего provider» по provider_sdk / base_url / api_key, и при различии
    пересоздать, иначе переиспользовать исходный provider и синхронизировать model_type (разные модели одного вендора могут быть text/multimodal).
    Встроенные модели: всегда пересоздавать по endpoint Alibaba Cloud Bailian + встроенной цепочке key (см. ``builtin_models.builtin_endpoint``),
    чтобы при возврате с пользовательской модели не подключиться ошибочно к пользовательскому endpoint.

    Args:
        settings: снимок конфигурации endpoint текущего provider. REPL передаёт глобальные settings; горячее переключение
            передаёт снимок с момента последнего создания provider, чтобы база сравнения совпадала с работающим provider
            —— иначе цикл «пользовательская → встроенная → пользовательская» ошибочно сочтётся не требующим пересоздания,
            и переиспользуется provider со встроенным endpoint.
        provider: текущий provider (для решения о переиспользовании).
        model_name: имя целевой модели.
        baseline: **какая конфигурация реально использована для создания работающего provider**. Отдельно от settings, чтобы
            путь `/init`: он сначала записывает новые значения обратно в ``ctx.settings`` (изменение на месте, другие модули
            держат ту же ссылку), затем вызывает переключение модели здесь. Если взять уже изменённые settings как базу сравнения,
            «различие» уже стёрто самим собой → всегда считается, что пересоздание не нужно → переиспользуется старый
            provider времени запуска, поэтому после «✓ соединение успешно» следующая реплика всё равно идёт на старый endpoint/старый key.
            None означает использовать settings (вызывающая сторона гарантирует, что settings — это снимок работающего provider).
        force: безусловное пересоздание. Для ``/models → изменение конфигурации``: если редактируется именно **работающая**
            модель, поля endpoint могли совсем не измениться (изменён только model_type) или изменены в
            месте, не видимом для ``baseline``, и сравнение различий молча переиспользует старый provider.
            оболочка рабочего стола использует ``model_switch.handle_switch_model(force=True)``,
            здесь делаем так же.

    Returns:
        ``(provider, model_desc, used_settings)``: новый provider (может быть сам входной параметр),
        описание модели для отображения, снимок settings, описывающий endpoint этого provider (вызывающая сторона сохраняет,
        чтобы использовать как базу сравнения при следующем переключении).

    @author aceFelix
    """
    new_provider = provider
    new_is_custom = model_name in settings.custom_models
    # 比较基准：运行中 provider 的端点，而不是「刚写进去的新值」。优先级：
    #   显式 baseline > provider 上记录的端点快照 > settings。
    # 最后一级只对「启动时建的那个 provider」成立（它确实是用 settings 建的）。
    # provider 快照是 2026-12-08 真机 404 的修复点：REPL 的 /model、/models 既不传
    # baseline 也不更新 ctx.settings，切过一次之后基准就停在启动那份配置上，
    # 「内置 → 自定义」时四条差异判据全为假 → 复用上一个厂商的 provider，
    # 把 deepseek-flash 发到百炼端点拿回 model_not_found。
    # @author aceFelix
    # @since 2026-12-08
    base = baseline
    if base is None:
        base = getattr(provider, "_endpoint_snapshot", None) or settings

    # 延迟导入 _build_provider，避免 model_manager 与 bootstrap 模块循环引用
    from agent.bootstrap import _build_provider

    if new_is_custom:
        # 自定义模型 → 检查是否需要重建 provider（不同 base_url/api_key/provider_sdk）
        cfg = settings.custom_models[model_name]
        # 兼容旧字段名 provider_sdk
        api_fmt = cfg.get("provider_sdk", "openai")
        current_ptype = base.provider_sdk.lower()
        # 目标模型「应有」的密钥：显式配置 > 按归属厂商查 keyring > 留空（继承当前）。
        # keyring 接管后 cfg.api_key 正常就是空的，旧代码拿它做判据等于永不触发。
        target_vendor = _infer_model_vendor(model_name, cfg)
        expected_api_key = cfg.get("api_key") or _vendor_api_key(target_vendor)

        # cfg 未写 base_url 时不能直接比全串：官方地址写法本就可能和当前不一致
        # （`api.deepseek.com` vs `…/v1`），比全串会把同厂商误判成需要重建；而用户自配
        # 网关时按厂商推断会拿错地址。所以这里判的是「厂商归属变了没有」：
        #   同厂商 → 保持复用（省重建）；跨厂商 → 必须重建（修 404）；
        #   当前 host 不在厂商表里（自建代理/内网端点）→ 保守不动，不把流量从代理上拐走。
        # 旧实现这里直接拿 cfg.get("base_url") 参与比较，而它正常为空（/models 添加时
        # 留空即按厂商推断），于是三条判据全部短路 → 复用上一个厂商的 provider →
        # 把 deepseek-flash 发到 dashscope 的 compatible-mode 端点拿回 404。
        vendor_changed = _switch_target_changed_vendor(target_vendor, api_fmt, cfg, base)

        # 四条差异判据，任一成立即重建：协议类型 / 显式配置的端点 / 应有密钥 / 厂商归属变更。
        # force 则无条件重建（见上方 docstring：编辑运行中的模型不能靠差异判断）。
        # 写成并列变量而不是 if-elif 链：这里本来就是“或”语义，链式写法会掩盖
        # 判据之间的平等关系（也是 ruff SIM114 报的点）。
        differs_format = api_fmt.lower() != current_ptype
        differs_explicit_url = bool(cfg.get("base_url")) and cfg["base_url"] != base.base_url
        differs_key = bool(expected_api_key) and expected_api_key != base.api_key
        needs_new_provider = bool(force) or any((
            differs_format,
            differs_explicit_url,
            differs_key,
            vendor_changed,
        ))

        # 没写或写法认不出来 → unknown（provider 会按无视觉处理），不再默认多模态
        mtype = normalize_model_type(cfg.get("model_type"))
        if needs_new_provider:
            # 克隆 settings 并覆盖为自定义模型配置：端点用「显式配置 > 按厂商推断 >
            # 继承当前」（推断不出保持旧行为，不增加「切不过去」的新失败），密钥用上面
            # 解析出的应有值。
            expected_base_url = cfg.get("base_url") or _infer_base_url(target_vendor, api_fmt)
            custom_settings = replace(
                settings,
                vendor=cfg.get("vendor", api_fmt),
                provider_sdk=api_fmt,
                base_url=expected_base_url or settings.base_url,
                api_key=expected_api_key or settings.api_key,
            )
            new_provider = _build_provider(custom_settings, model_type=mtype)
            used_settings = custom_settings
        else:
            # 复用同一个 provider，但必须同步 model_type（同厂商不同模型可能是 text/multimodal/unknown）
            if hasattr(new_provider, "set_model_type"):
                new_provider.set_model_type(mtype)
            # 复用 → 运行中的端点仍是**基准**描述的那份（不是入参 settings）：
            # 记错的话下一次切换又拿一份没在跑的端点当基准。
            # @author aceFelix
            # @since 2026-12-08
            used_settings = base
    else:
        # 内置模型（运行时从阿里云百炼拉取的 Qwen）：端点与 key 走 builtin_models
        # 的唯一真源，不再读 default_*——default_* 是「last_model 覆盖前的顶层配置」，
        # 主 LLM 若是别家（DeepSeek 等），拿它连 Qwen 只会 404/401。
        # 2026-12-08 用户决策：内置模型不由任何配置文件决定，其余都不用自己配。
        # @author aceFelix
        # @since 2026-12-08
        from agent.llm.builtin_models import builtin_endpoint

        api_fmt, base_url, api_key = builtin_endpoint(settings)
        clean_settings = replace(
            settings,
            vendor="dashscope",
            provider_sdk=api_fmt,
            base_url=base_url,
            api_key=api_key or settings.api_key,
        )
        # 内置模型走 resolve：有覆盖配置（/models 改内置模型写的就是 custom_models）
        # 时拿用户声明的值，没有才按模型 id 启发式判视觉能力。
        new_provider = _build_provider(
            clean_settings, model_type=resolve_model_type(clean_settings, model_name)
        )
        used_settings = clean_settings

    # 视觉能力提示（desc 取自当前快照的模型表，与 UI 展示口径一致）。
    # 三态而不是两态：把 unknown 念成“多模态”是同一句谎的另一个说法。
    # @author aceFelix
    from agent.llm.builtin_models import fetch_builtin_models

    model_desc = fetch_builtin_models(settings).get(model_name, "")
    if model_name in settings.custom_models:
        raw = settings.custom_models[model_name]
        cfg = raw if isinstance(raw, dict) else {}
        label = describe_model_type(cfg.get("model_type"))
        # 自定义模型在内置清单里通常没有描述；此时只报模型类型，
        # 不再用模型名占位（否则回执出现「MiniMax-M4（多模态（MiniMax-M4））」）。
        model_desc = f"{label}（{model_desc}）" if model_desc else label
    return new_provider, model_desc, used_settings


def _vision_flipped(old: object, new: object) -> bool:
    """两个 provider 之间「图片能不能进模型」是否翻转。

    Общий для переключения в REPL и горячего переключения в рабочей области (обеим сторонам нужно знать, пересобирать ли промпт).

    Если нет атрибута ``has_vision`` (тестовый двойник, mock provider), считать, что «есть зрение»: лучше
    лишний раз собрать промпт (ценой потери части кэша префикса), чем пропустить переключение, где действительно нужно ограничение деградации.

    @author aceFelix
    """
    return bool(getattr(old, "has_vision", True)) != bool(getattr(new, "has_vision", True))


def _switch_model(
    ui: RichCLI,
    settings: Settings,
    provider: object,
    registry: object,
    orchestrator: object,
    system_prompt: str,
    model_name: str,
    *,
    baseline: Settings | None = None,
    force: bool = False,
) -> tuple[object, object, str] | None:
    """切换模型并返回新的 (provider, loop, model_name)。

    Если пользовательская модель задаёт другие provider_sdk/base_url/api_key, provider пересоздаётся
    (см. _build_switched_provider). Returns None означает, что переключение не нужно.

    Args:
        baseline: снимок endpoint работающего provider; случай `/init` типа «сначала изменить settings, затем переключить»
            вызывающая сторона обязана передать, иначе различие стирается ею же и переиспользуется старый provider. Подробнее см.
            `_build_switched_provider`。
        force: даже если цель совпадает по имени с текущей, пересоздать provider по **текущей конфигурации**. `/models → изменение
            конфигурации` часто меняет именно работающую модель: без этого правила «одно имя = текущая»
            короткое условие заблокирует только что изменённые пользователем base_url / key / тип, поэтому
            после «конфигурация обновлена» следующая реплика всё равно идёт на старый endpoint (Connection error на реальном устройстве).
    """
    old_model = getattr(provider, '_model', '')
    if model_name == old_model and not force:
        return None

    new_provider, model_desc, _used_settings = _build_switched_provider(
        settings, provider, model_name, baseline=baseline, force=force
    )
    # 记录当前模型名，供下次 _switch_model 判断是否需要重置
    new_provider._model = model_name
    # 记下「这个 provider 是用哪份配置建的」：REPL 的 /model、/models 不传 baseline
    # 也不更新 ctx.settings，下一次切换必须靠它当比较基准（2026-12-08 真机 404）。
    # @author aceFelix
    # @since 2026-12-08
    new_provider._endpoint_snapshot = _used_settings

    # 图片通路翻转 → 重拼 system prompt：视觉输入段是按切换前的模型拼的，切到
    # 无视觉模型却留着「你能看图」的提示词，本次修复就只在 provider 层生效。
    # 只在翻转时重拼：不翻转不该白白丢掉整段前缀缓存。
    # @author aceFelix
    if _vision_flipped(provider, new_provider) and registry is not None:
        from agent.prompts.system import compose_system_prompt

        system_prompt = compose_system_prompt(settings, registry, model_name=model_name)

    new_loop = QueryLoop(
        provider=new_provider,
        registry=registry,
        orchestrator=orchestrator,
        system=system_prompt,
        model=model_name,
        max_iterations=settings.max_iterations,
        max_tokens=settings.max_tokens,
        temperature=settings.temperature,
        enable_compaction=settings.context_compaction,
        context_window=settings.context_window,
        compact_ratio=settings.compact_ratio,
        compact_refreeze_growth=settings.compact_refreeze_growth,
        compact_max_output_tokens=settings.compact_max_output_tokens,
        vendor_fallback=settings.vendor_fallback,
        custom_models=settings.custom_models,
    )

    ui.info(
        f"模型已切换为: {model_name}" + (f"（{model_desc}）" if model_desc else "")
    )
    # 持久化当前模型，下次启动自动恢复
    try:
        from agent.config.settings import save_last_model
        save_last_model(model_name)
    except Exception:
        pass
    return new_provider, new_loop, model_name


def _list_models(ui: RichCLI, settings: Settings, current: str) -> None:
    """列出可选的内置模型，标注当前模型。

    Встроенный список с 2026-12-08 формируется во время выполнения из последних 10 моделей Alibaba Cloud Bailian (см.
    ``agent/llm/builtin_models.py``), больше не читает статическую таблицу ``[llm.models]``.
    Пользовательские модели по-прежнему отображаются в сгруппированном списке ``/models``, здесь не дублируются.
    Детали рендеринга — в ``agent/ui/model_list.py``.

    @author aceFelix
    @updated 2026-12-08
    """
    from agent.llm.builtin_models import fetch_builtin_models
    from agent.ui.model_list import render_builtin_model_list

    render_builtin_model_list(ui, fetch_builtin_models(settings), current)
