"""第一批「模型与上下文」的可改配置项（12 项）。

为什么单独一个模块（2026-11）：

- `config_specs.py` 只剩 33 行余量就到 900 行门禁，12 项塞不进去；
- 这批字段**落盘位置不统一**：8 项在 `models.toml`（模型域），4 项在 `settings.toml`。
  把"哪个文件"写成表里的一列（`store`），比让调用方临时判断可靠——同一个口径问题
  在 `apply_mode` 上已经踩过一次（判错就是"以为改了其实没有"）。

**不要在这里写逻辑**：本模块只有数据。解析与校验在 `config_kinds.py`，落盘分派在
`config_store.py`。

@author aceFelix
"""

from __future__ import annotations

from agent.config.config_specs import (
    APPLY_LLM,
    APPLY_LIVE,
    STORE_MODELS,
    STORE_SETTINGS,
    TIER_CONFIRM,
    ConfigSpec,
)


def _provider_names() -> tuple[str, ...]:
    """提供商可选值：优先从注册表取，取不到回退已知集合。

    不在导入期强依赖注册表：配置层被 `--help`、文档生成等轻量入口导入时，
    不该因为 provider 模块的额外依赖（sdk 缺失）而整体起不来。
    """
    try:
        from agent.llm import provider_sdk_registry

        for attr in ("PROVIDERS", "PROVIDER_SDK_REGISTRY"):
            table = getattr(provider_sdk_registry, attr, None)
            if isinstance(table, dict) and table:
                return tuple(sorted(str(k) for k in table))
            if isinstance(table, (list, tuple)) and table:
                names = [getattr(x, "name", None) for x in table]
                if all(names):
                    return tuple(sorted(str(n) for n in names))
    except Exception:  # noqa: BLE001 - см. docstring
        pass
    return ("anthropic", "dashscope", "deepseek", "mock", "openai_compatible", "zai", "zhipu")


_PROVIDERS = _provider_names()

#: 思考强度档位（与 thinking.py 的取值一致）
_THINKING_EFFORTS = ("low", "medium", "high")

LLM_SPECS: tuple[ConfigSpec, ...] = (
    # ---- 模型域（models.toml）----
    ConfigSpec(
        "vendor", "llm", "vendor", "vendor", "enum",
        "Текущий провайдер модели", "Смена провайдера = смена набора моделей и тарификации; ошибка приведёт к сбою запроса",
        tier=TIER_CONFIRM, apply_mode=APPLY_LLM, store=STORE_MODELS, choices=_PROVIDERS,
    ),
    ConfigSpec(
        "model", "llm", "model", "model", "str",
        "Текущая модель", "Имя модели для следующего запроса; ошибка в имени будет отклонена эндпоинтом",
        tier=TIER_CONFIRM, apply_mode=APPLY_LLM, store=STORE_MODELS,
    ),
    ConfigSpec(
        "max_tokens", "llm", "max_tokens", "max_tokens", "int",
        "Лимит ответа за раз", "Максимальная длина ответа; меньше — обрежет длинные ответы, больше — дороже",
        tier=TIER_CONFIRM, apply_mode=APPLY_LLM, store=STORE_MODELS,
        lo=256, hi=384000, default=4096,
    ),
    ConfigSpec(
        "temperature", "llm", "temperature", "temperature", "float",
        "Температура сэмплирования", "Ниже — стабильнее, выше — разнообразнее; около 0 — для правки кода, около 1 — для мозгового штурма",
        tier=TIER_CONFIRM, apply_mode=APPLY_LIVE, store=STORE_MODELS, lo=0.0, hi=2.0,
    ),
    ConfigSpec(
        "enable_thinking", "llm", "enable_thinking", "enable_thinking", "bool",
        "Включить размышление", "При отключении процесс размышления не выводится: сложные задачи заметно хуже, но быстрее и дешевле",
        tier=TIER_CONFIRM, apply_mode=APPLY_LLM, store=STORE_MODELS, default=True,
    ),
    ConfigSpec(
        "thinking_budget", "llm", "thinking_budget", "thinking_budget", "int",
        "Бюджет токенов размышления", "Дольше думает — дороже; превышение бюджета обрезается, мысль резко обрывается",
        tier=TIER_CONFIRM, apply_mode=APPLY_LLM, store=STORE_MODELS,
        lo=0, hi=64000, default=2000,
    ),
    ConfigSpec(
        "custom_models", "llm", "custom_models", "custom_models", "model_table",
        "Пользовательская модель", "Подключить модель вне встроенного списка; добавляйте/удаляйте по одному, не заменяйте всю таблицу",
        tier=TIER_CONFIRM, apply_mode=APPLY_LLM, store=STORE_MODELS,
    ),
    # ---- 设置域（settings.toml）----
    # 注：`thinking_effort` 与 `default_vendor` **本批不开**。实测它们既不在
    # settings_domains 的映射里，也不在 settings.example.toml 里——写了没人读，
    # 属于"改完以为生效"的典型。要开得先给它们一个真源（映射 + 示例 + 读取点）。
    ConfigSpec(
        "profile_refine_model", "memory", "profile_refine_model", "profile_refine_model", "str",
        "Модель для извлечения профиля", "Извлечение предпочтений обычно поручают дешёвой модели; пусто — следовать основной модели",
        tier=TIER_CONFIRM, apply_mode=APPLY_LLM, store=STORE_SETTINGS,
    ),
    ConfigSpec(
        "profile_refine_provider_sdk", "memory", "profile_refine_provider_sdk",
        "profile_refine_provider_sdk", "enum",
        "Провайдер для извлечения профиля", "В паре с предыдущим; пусто — следовать основной модели",
        tier=TIER_CONFIRM, apply_mode=APPLY_LLM, store=STORE_SETTINGS,
        choices=("",) + _PROVIDERS,
    ),
)
