"""LLM 错误分类 —— 将原始 API 异常映射为用户可操作提示。

E-01 改进项：解决 LLM 错误信息不友好（如智谱 405 返回原始 HTML）的问题。

设计：
- classify() 根据 HTTP 状态码和错误消息关键词分类
- 返回 (category, user_message) —— category 供下游选恢复动作，user_message 直接给用户看
- user_message 包含 原始错误 + 通俗解释 + 操作建议

category 必须一路带到 ProviderError（用 `to_provider_error()`），否则下游只能靠匹配
文案子串选动作——那种耦合会让“改一句提示语”变成“静默关掉一条恢复路径”。

@author aceFelix
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any

from agent.utils.mask import mask_error_message

if TYPE_CHECKING:  # 仅为类型注解引入，避开与 base 的循环导入（运行时在函数内 import）
    from agent.llm.base import ProviderError


class ErrorCategory(str, Enum):
    AUTH = "auth"              # 鉴权失败（API Key 无效/过期）
    RATE_LIMIT = "rate_limit"   # 限流（QPS 超限/配额用尽）
    MODEL_NOT_FOUND = "model_not_found"  # 模型不存在/无权访问
    CONTEXT_TOO_LONG = "context_too_long"  # 上下文超长
    NETWORK = "network"         # 网络超时/连接失败
    SERVER_ERROR = "server_error"  # 服务端错误（5xx）
    BAD_REQUEST = "bad_request"  # параметрошибка（4xx）
    UNKNOWN = "unknown"         # 未分类


@dataclass
class ClassifiedError:
    """分类后的错误信息。"""
    category: ErrorCategory
    user_message: str    # 给用户看的中文消息（含原始错误 + 解释 + 建议）
    raw_message: str     # 原始错误消息（调试用）


def _extract_raw(exc: Exception) -> str:
    """从异常中提取原始错误消息，**含 __cause__ 链**。

    为什么必须往下挖（2026-10 排查教训）：openai SDK 会把底层 httpx 异常
    包成 ``APIConnectionError("Connection error.")``，而真正的原因——是 DNS
    解析失败、TLS 握手失败、还是服务端在响应前直接断开——**只存在于 cause 链
    里**。只取 ``str(exc)`` 的结果是所有连接类故障长得一模一样，界面上全都
    显示“请检查网络”，而用户那边网络明明是好的。

    @author aceFelix
    """
    msg = str(exc)
    # OpenAI SDK 的错误带有状态码和详情
    if hasattr(exc, "body") and isinstance(exc.body, dict):
        err = exc.body.get("error", {})
        code = err.get("code", "")
        detail = err.get("message", "")
        if code or detail:
            return f"[{code}] {detail}" if code else detail
    # HTTP 状态码
    if hasattr(exc, "status_code"):
        base = f"HTTP {exc.status_code}: {msg}" if msg else f"HTTP {exc.status_code}"
    else:
        base = msg

    # 顺着 cause/context 链把底层原因一起带出来
    chain: list[str] = []
    cur = exc.__cause__ or exc.__context__
    depth = 0
    while cur is not None and depth < 4:
        text = str(cur).strip()
        if text and text not in base:
            chain.append(f"{type(cur).__name__}: {text}")
        cur = cur.__cause__ or cur.__context__
        depth += 1
    if chain:
        base = f"{base} <- " + " <- ".join(chain)
    return base


def classify(exc: Exception) -> ClassifiedError:
    """将 LLM API 异常分类为可操作提示。

    Args:
        exc: 原始异常（openai.APIError / HTTPError 等）

    Returns:
        ClassifiedError，包含分类、用户消息和原始消息（已脱敏）

    @author aceFelix
    """
    raw = mask_error_message(_extract_raw(exc))
    raw_lower = raw.lower()
    status = getattr(exc, "status_code", 0) or 0

    # ── 厂商侧 5xx / 过载（HTTP 状态码是强证据，因此优先于关键词表）──
    # 为什么单独一条、而且放在最前面（2026-11-03 实机）：DeepSeek 过载时返回
    # `503 service_unavailable_error`「Service is too busy」，旧实现把 502/503/504 归进了
    # 下面的 NETWORK 兜底，于是界面叫用户「检查网络连接 / base_url / HTTP_PROXY」，而
    # 用户网络明明正常、请求也确实发出去并拿到了对方响应。专为 5xx 写的 SERVER_ERROR
    # 分支就在十几行之后，却因为被抢先命中而一次都没执行过。
    # 放最前面还避开两处误伤：504 的文案里常带 "timeout"，若让 timeout 分支先命中，
    # 就把厂商网关超时说成用户侧超时；关键词表里还有个 "token"，可能把带 token 字样的
    # 5xx 误判成上下文超长。
    if status in (502, 503, 504) or any(kw in raw_lower for kw in (
        "service_unavailable", "service is too busy", "server busy", "overloaded",
        "bad gateway", "gateway time", "temporarily unavailable", "upstream"
    )):
        return ClassifiedError(
            category=ErrorCategory.SERVER_ERROR,
            raw_message=raw,
            user_message=_build(
                raw, "сервис вендора временно недоступен",
                "вендор сам вернул 5xx/перегрузку — запрос уже ушёл и ответ получен, "
                "это не ваша сеть, base_url или прокси (смотреть HTTP_PROXY бессмысленно).\n"
                "можно повторить позже или /model <модель другого вендора> для временного переключения.\n"
                "чтобы jarvis сам переключался на резервного при сбое вендора — включите vendor_fallback в конфигурации."
            ),
        )

    # ── 鉴权失败 ──
    if status == 401 or any(kw in raw_lower for kw in (
        "invalid_api_key", "unauthorized", "authentication", "incorrect api key",
        "auth", "token", "key not found"
    )):
        return ClassifiedError(
            category=ErrorCategory.AUTH,
            raw_message=raw,
            user_message=_build(
                raw, "сбой авторизации",
                "API-ключ недействителен, истёк или не задан.\n"
                "проверьте переменные DASHSCOPE_API_KEY / OPENAI_API_KEY / ANTHROPIC_API_KEY.\n"
                "или выполните /models, чтобы проверить настройку API-ключа текущей модели."
            ),
        )

    # ── 限流 ──
    if status == 429 or any(kw in raw_lower for kw in (
        "rate_limit", "too many requests", "quota", "throttle",
        "запрос слишком частый", "ограничение частоты", "частота"
    )):
        return ClassifiedError(
            category=ErrorCategory.RATE_LIMIT,
            raw_message=raw,
            user_message=_build(
                raw, "запрос ограничен по частоте",
                "превышена частота вызовов API или исчерпана квота.\n"
                "повторите позже или проверьте остаток квоты API-аккаунта.\n"
                "можно ввести /model <имя> и переключиться на другую модель."
            ),
        )

    # ── 模型不存在 ──
    if status == 404 or any(kw in raw_lower for kw in (
        "model_not_found", "model does not exist", "not found",
        "no such model", "deployment"
    )):
        return ClassifiedError(
            category=ErrorCategory.MODEL_NOT_FOUND,
            raw_message=raw,
            user_message=_build(
                raw, "модель недоступна",
                "текущей модели нет или нет права доступа.\n"
                "попробуйте:\n"
                "  /models → посмотреть список доступных моделей\n"
                "  /model <имя> → переключиться на другую модель"
            ),
        )

    # ── 上下文超长 ──
    if any(kw in raw_lower for kw in (
        "context_length", "too long", "reduce length",
        "prompt_too_long", "maximum context", "token",
        "контекст", "превышен"
    )):
        return ClassifiedError(
            category=ErrorCategory.CONTEXT_TOO_LONG,
            raw_message=raw,
            user_message=_build(
                raw, "контекст слишком длинный",
                "число токенов истории превысило лимит контекстного окна модели.\n"
                "jarvis автоматически сожмёт и повторит. При повторных ошибках — /compact для ручной компрессии."
            ),
        )

    # ── 网络：先分清「真超时」与「连接被对端断开」──
    # 两者提示差别很大：超时才可能是本地网络/代理；连接被断多半是上游服务端
    # 或中间网关主动关的，让用户去查 HTTP_PROXY 是纯误导。实机 2026-10：
    # 用户网络实测完全正常，界面上却一直在让他“检查网络连接”。
    # @author aceFelix
    if "timeout" in raw_lower or "timed out" in raw_lower:
        return ClassifiedError(
            category=ErrorCategory.NETWORK,
            raw_message=raw,
            user_message=_build(
                raw, "Запрос превысил время ожидания",
                "Ждали ответ API (запрос ушёл, но модель так и не начала отвечать).\n"
                "С моделями с рассуждением это бывает чаще — рассуждение долгое.\n"
                "Разок можно повторить; если повторяется — переключитесь на /model <модель без рассуждения>."
            ),
        )
    if any(kw in raw_lower for kw in (
        "disconnected", "remote protocol", "server disconnected",
        "connection reset", "broken pipe", "eof occurred",
        "incomplete", "peer closed", "stream closed"
    )):
        return ClassifiedError(
            category=ErrorCategory.NETWORK,
            raw_message=raw,
            user_message=_build(
                raw, "соединение прервано",
                "сервер оборвал соединение до завершения ответа. Обычно это временный сбой вышестоящего узла или шлюза\n"
                "таймаут простоя, не проблема вашей сети (смотреть HTTP_PROXY сейчас бессмысленно).\n"
                "обычно помогает один повтор; если рвётся всякий раз в одном месте — передайте логи сопровождающему."
            ),
        )
    if any(kw in raw_lower for kw in (
        "connection error", "connect failed", "connection refused",
        "ssl", "dns", "name resolution", "proxy"
    )):
        return ClassifiedError(
            category=ErrorCategory.NETWORK,
            raw_message=raw,
            user_message=_build(
                raw, "сетевая ошибка",
                "не удалось подключиться к API или таймаут.\n"
                "проверьте сетевое соединение и правильность base_url.\n"
                "при использовании прокси проверьте переменную HTTP_PROXY."
            ),
        )
    if 500 <= status < 600:
        return ClassifiedError(
            category=ErrorCategory.SERVER_ERROR,
            raw_message=raw,
            user_message=_build(
                raw, "ошибка сервера",
                "временный сбой LLM API. Обычно кратковременный, восстановится сам.\n"
                "если повторяется — /model <резервная> для перехода к другому вендору."
            ),
        )
    if 400 <= status < 500:
        return ClassifiedError(
            category=ErrorCategory.BAD_REQUEST,
            raw_message=raw,
            user_message=_build(
                raw, "ошибка параметров запроса",
                "некорректный формат запроса к API.\n"
                "возможно, модель не поддерживает формат инструментов или не совпали типы параметров.\n"
                "попробуйте /model с совместимой моделью."
            ),
        )

    # ── 未分类 ──
    return ClassifiedError(
        category=ErrorCategory.UNKNOWN,
        raw_message=raw,
        user_message=_build(raw, "сбой вызова", "LLM API вернул нераспознанную ошибку."),
    )


def _build(raw: str, title: str, explanation: str) -> str:
    """构造用户可读的错误消息。

    格式：原始错误 + 分类标题 + 通俗解释
    """
    return (
        f"исходная ошибка: {raw}\n"
        f"\n[ {title} ]\n"
        f"{explanation}"
    )


def effective_category(exc: BaseException) -> str:
    """取 ProviderError 的 category；缺失时从用户文案回退推断。

    为什么必须留回退：仓内与测试里都存在 `ProviderError("网络错误: timeout")` 这种裸
    构造（ScriptedProvider 场景），它们没有 category。若只认 category，这些调用点的
    重试行为会静默变化。回退仅用于兜底：有 category 时一律以 category 为准。

    回退表里的文案必须与 classify() 各分支的标题一致（两边改动要同步）。

    @author aceFelix
    """
    cat = str(getattr(exc, "category", "") or "")
    if cat:
        return cat
    text = str(exc).lower()
    if any(kw in text for kw in ("сетевая ошибка", "запрос таймаут", "соединение прервано")):
        return ErrorCategory.NETWORK.value
    if "запрос ограничен по частоте" in text:
        return ErrorCategory.RATE_LIMIT.value
    if any(kw in text for kw in ("сервис вендора временно недоступен", "ошибка сервера")):
        return ErrorCategory.SERVER_ERROR.value
    if "сбой авторизации" in text:
        return ErrorCategory.AUTH.value
    if "модель недоступна" in text:
        return ErrorCategory.MODEL_NOT_FOUND.value
    if "контекст слишком длинный" in text:
        return ErrorCategory.CONTEXT_TOO_LONG.value
    return ""


def to_provider_error(exc: Exception) -> ProviderError:
    """把原始异常分类后包成 ProviderError，并**带上 category**。

    四个 Provider 的 except 分支以前各写一遍
    `raise ProviderError(classify(e).user_message)`，分类结果就在这一步被丢成了字符串。
    统一收到这个工厂里：新加 Provider 不会漏传 category，下游（query_loop）也能拿到
    结构化分类，而不是去匹配中文文案。（aceFelix，2026-11-03）

    @author aceFelix
    """
    from agent.llm.base import ProviderError

    classified = classify(exc)
    return ProviderError(classified.user_message, classified.category.value)
