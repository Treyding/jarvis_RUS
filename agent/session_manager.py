"""会话管理模块。

负责会话标题生成、自动保存、手动保存、加载、列表展示等会话生命周期管理。

@author aceFelix
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from agent.core.message import Message, TextContent, ThinkingContent, ToolResultContent, ToolUseContent
from agent.ui.cli import RichCLI


__all__ = [
    "_sanitize_title",
    "_rename_session_file",
    "_generate_title_from_first_user",
    "_generate_session_title",
    "advance_session",
    "_auto_save",
    "_save_session",
    "_load_session",
    "_load_by_name",
    "_load_by_picker",
    "_render_session",
    "_list_sessions",
]


def _sanitize_title(title: str) -> str:
    """标题文件名安全化：去标点、换空格为连字符，截断到 15 字。"""
    title = title.strip()[:15]
    title = re.sub(r'[^\w\s\u4e00-\u9fff-]', '', title).strip()
    title = re.sub(r'\s+', '-', title)
    return title


def _sync_meta_name(path: Path, new_name: str) -> None:
    """重命名后回写会话文件内部的 meta.name 为新名。

    list_sessions сообщает список по meta.name внутри файла, load_session находит файл по имени;
Смена только имени файла без синхронизации внутреннего meta: список показывает старое имя, загрузка по старому имени падает
（"Сессия не существует или пуста"）。Ошибки чтения/записи молча пропускаются (не влияют на результат переименования)。

    @author aceFelix
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return
        data.setdefault("meta", {})["name"] = new_name
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:
        pass


def _rename_session_file(old_name: str, title: str) -> str:
    """重命名会话文件。返回最终可用的新名称。

Если целевое имя файла уже существует, автоматически добавляется номер（-2、-3…）, чтобы избежать конфликта заголовков
Прямой откат к старому имени с меткой времени ломает генерацию заголовка. После перемещения синхронно записывается обратно внутрь файла
meta.name, чтобы отображаемое в списке имя совпадало с именем файла (загрузка по имени из списка).
    """
    from agent.core.memory.store import sessions_dir

    title = _sanitize_title(title)
    if not title:
        return old_name
    if title == old_name:
        return title

    old_path = sessions_dir() / f"{old_name}.json"
    if not old_path.exists():
        # 旧文件不存在（未落盘）：直接用新标题，后续保存会按新名创建
        return title

    new_path = sessions_dir() / f"{title}.json"
    if not new_path.exists():
        # 直接改名：历史会话文件与文件名一对一，无指针特例
        # （auto-latest 恢复指针已下线）。@author aceFelix
        old_path.rename(new_path)
        _sync_meta_name(new_path, title)
        return title

    # 目标已存在：追加序号 -2、-3…（最多尝试 99 次）
    for n in range(2, 100):
        candidate = f"{title}-{n}"
        candidate_path = sessions_dir() / f"{candidate}.json"
        if not candidate_path.exists():
            old_path.rename(candidate_path)
            _sync_meta_name(candidate_path, candidate)
            return candidate

    # 极端情况兜底：保留原名称
    return old_name


def _clean_title_source(text: str) -> str:
    """标题取材清洗：去掉代码块、行内代码、URL 与绝对路径。

2026-11-09 на практике: пользователь ввёл「jarvsi помоги мне спарсить https://ailhz.top/...」，
При прямом взятии первых 15 символов получается ``jarvsi помоги мне спарсить htt`` — заголовок загрязнён обрывком URL.
Сначала удалить эти «непригодные для заголовка» фрагменты, затем обрезать до 15 символов.

    Args:
        text: исходный ввод пользователя.

    Returns:
        очищенный текст; если после очистки пусто (например, пользователь отправил только ссылку), вернуть исходный текст,
        чтобы не получить пустой заголовок.
    """
    cleaned = re.sub(r"```.*?```", " ", text, flags=re.S)
    cleaned = re.sub(r"`[^`]*`", " ", cleaned)
    cleaned = re.sub(r"(?:https?|ftp)://\S+", " ", cleaned)
    cleaned = re.sub(r"\b[A-Za-z]:\\[^\s]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or text.strip()


async def _generate_title_from_first_user(
    ui: RichCLI, messages: list[Message], old_name: str
) -> str:
    """第 1 轮对话结束后：取用户第一条消息的前 15 字作为标题。"""
    try:
        first_user_text = ""
        for m in messages:
            if getattr(m, "role", "") == "user":
                text = m.get_text() if hasattr(m, "get_text") else ""
                text = text.strip()
                if text:
                    first_user_text = text
                    break

        if not first_user_text:
            return old_name

        # 先剥 URL/代码/路径再截，避免标题切在链接上（2026-11-09 实机）@author aceFelix
        source = _clean_title_source(first_user_text)
        title = source[:15]
        title = _rename_session_file(old_name, title)
        if title != old_name:
            ui.info(f"📝 Заголовок сессии сгенерирован: {title}")
        return title
    except Exception:
        return old_name


async def _generate_session_title(
    ui: RichCLI, provider, model: str, messages: list[Message], old_name: str
) -> str:
    """第 2 轮对话结束后：用 LLM 根据前两轮对话生成标题。返回新名称（失败则返回旧名）。

    只取前两轮 user/assistant 消息（最多 4 条）喂给 LLM，不污染上下文。
    标题限制 15 字以内，去标点，作文件名时安全截断。
    """
    try:
        # 取前两轮 user/assistant 消息（最多 4 条），跳过 tool 消息
        dialog_lines: list[str] = []
        for m in messages:
            role = getattr(m, "role", "")
            if role in ("user", "assistant"):
                text = m.get_text() if hasattr(m, "get_text") else ""
                text = text.strip()[:200]
                if text:
                    who = "Пользователь" if role == "user" else "Джарвис"
                    dialog_lines.append(f"{who}: {text}")
            if len(dialog_lines) >= 4:
                break

        if not dialog_lines:
            return old_name

        dialog_text = "\n".join(dialog_lines)
        prompt = (
            "Сгенерируй заголовок сессии по следующему диалогу, не длиннее 15 символов.\n"
            "Требование: выводи только текст заголовка, без пояснений, знаков препинания и кавычек,"
            "Не повторяй вопрос или слова пользователя.\n\n"
            f"Диалог: \n{dialog_text}\n\n"
            "Заголовок:"
        )

        msgs = [Message(role="user", content=[TextContent(text=prompt)])]

        # 标题生成不需要深度思考，临时关闭避免模型输出冗余 reasoning/echo
        old_thinking = provider.is_thinking_enabled()
        title_text = ""
        try:
            provider.set_thinking_enabled(False)
            # 注意: system 不能传空字符串——DeepSeek 等 Anthropic 兼容端点
            # 对空 system 会静默返回空文本（实测 system='' 无输出）。
            # 传一句简短的角色说明即可规避。
            events = provider.stream(
                model=model,
                system="Ты — помощник по генерации заголовков сессий, выводи только заголовок, без пояснений.",
                messages=msgs,
                tools=[],
                max_tokens=100,
                temperature=0.3,
            )
            async for event in events:
                if hasattr(event, "text") and event.text:
                    title_text += event.text
        finally:
            provider.set_thinking_enabled(old_thinking)

        # 去除模型可能带出的 "标题：" 前缀、引号等多余字符
        title_text = title_text.strip()
        for prefix in ("Заголовок：", "Заголовок:", "Заголовок сессии：", "Заголовок сессии:", "Title:", "Title："):
            if title_text.startswith(prefix):
                title_text = title_text[len(prefix):].strip()
        title_text = title_text.strip("'\"«»")

        title = _rename_session_file(old_name, title_text)
        if title != old_name:
            ui.info(f"📝 Заголовок сессии сгенерирован: {title}")
        return title
    except Exception:
        return old_name


async def advance_session(
    ui: RichCLI,
    messages: list[Message],
    *,
    session_name: str,
    dialog_count: int,
    title_generated: bool,
    provider: Any = None,
    model: str = "",
    workdir: str = "",
    settings: Any = None,
) -> tuple[str, int, bool]:
    """一轮对话结束后的统一收尾：轮数 +1、增量保存、按需生成标题。

    **文本 REPL 与终端 ``/voice`` 共用这一套口径**（2026-11-09 用户要求：
    语音会话此前直接沿用启动时的时间戳名字，从不生成标题）。规则：

    - 第 1 轮：取用户首句的前 15 字做标题（不调 LLM，零延迟）；
    - 第 2 轮：用前两轮对话让 LLM 生成 ≤15 字标题（需 provider）；
    - 已有标题（``/load`` 恢复、用户改名）则不再生成；
    - 每轮都增量落盘，语音轮也会即时保存（此前只在退出时保存）。

    Args:
        ui: 终端 UI（标题生成成功时打印一行提示）。
        messages: 本会话完整消息列表（保存与标题生成的来源）。
        session_name: 当前会话名（通常是时间戳）。
        dialog_count: 本轮之前的已完成轮数。
        title_generated: 是否已有标题（True 时跳过生成）。
        provider: LLM provider；第 2 轮 LLM 标题需要，缺省时跳过第 2 轮标题。
        model: 模型名。
        workdir: 工作目录（写入会话元信息）。
        settings: 设置对象；传入时顺带触发画像记忆提炼。

    Returns:
        ``(session_name, dialog_count, title_generated)`` 更新后的三元组。

    @author aceFelix
    """
    if not messages:
        return session_name, dialog_count, title_generated

    dialog_count += 1
    _auto_save(
        ui,
        messages,
        workdir=workdir,
        model=model,
        provider=getattr(settings, "vendor", "") or "",
        session_name=session_name,
        verbose=False,
        dialog_count=dialog_count,
        title_generated=title_generated,
        settings=settings,
    )

    if dialog_count == 1 and not title_generated:
        session_name = await _generate_title_from_first_user(ui, messages, session_name)
    elif (
        dialog_count == 2
        and len(messages) >= 4
        and not title_generated
        and provider is not None
    ):
        title_generated = True
        session_name = await _generate_session_title(
            ui, provider, model, messages, session_name
        )
    return session_name, dialog_count, title_generated


def _auto_save(
    ui: RichCLI,
    messages: list[Message],
    *,
    workdir: str = "",
    model: str = "",
    provider: str = "",
    session_name: str = "",
    verbose: bool = True,
    dialog_count: int = 0,
    title_generated: bool = False,
    settings: Any = None,
    final: bool = False,
    refine_wait: float = 0.0,
) -> None:
    """保存会话到指定名称（增量刷新，每次对话后都会调用）。

    session_name 为空时使用时间戳自动命名。
    dialog_count/title_generated 随会话持久化，供 /load 恢复后续计。
    历史：曾额外写一份 auto-latest.json 作为启动自动恢复指针，但它是
    全局单文件、不区分项目目录，多项目并行使用时互相覆盖且列表里以
    "幽灵"条目出现，自动恢复特性已整体下线（会话靠左栏 /load 手动恢复）。

    settings 传入时顺带触发画像记忆提炼（Phase 1a）：
    后台异步 + 水位增量（只喂新消息），不影响保存路径。

    final=True 表示"本次是会话终态"（退出 / 切会话）：无视提炼节流，只要求有新增量；
    受 `profile_refine_on_exit` 开关控制。
    refine_wait > 0 时阻塞等待提炼线程（上限该秒数）——仅退出路径传，
    否则 daemon 线程会被进程退出直接带走（2026-11-17）。
    """
    if not messages:
        return
    try:
        from agent.core.memory.store import save_session, user_jarvis_dir
        jarvis_dir = user_jarvis_dir()
        jarvis_dir.mkdir(parents=True, exist_ok=True)
        # 写入独立的会话文件
        save_session(
            session_name, messages,
            workdir=workdir,
            model=model,
            provider=provider,
            dialog_count=dialog_count,
            title_generated=title_generated,
        )
        if verbose:
            ui.info(f"Сессия автоматически сохранена ({session_name[:40]})")
    except Exception:
        pass
    # 画像记忆提炼：后台异步，失败静默（绝不影响会话保存）
    if settings is not None:
        try:
            from agent.core.memory.profile_refiner import maybe_refine_async

            force = bool(final and getattr(settings, "profile_refine_on_exit", True))
            maybe_refine_async(
                messages, session_name, settings, force=force,
                wait_seconds=refine_wait if final else 0.0,
            )
        except Exception:
            pass


def _save_session(ui: RichCLI, settings: Any, cmd: str, messages: list[Message],
                  dialog_count: int = 0, title_generated: bool = False) -> None:
    """/save [name] — 保存当前会话（记录轮数与标题状态供恢复）。"""
    from agent.core.memory.store import save_session

    # 解析名字: /save myname → myname; /save → auto-<timestamp>
    parts = cmd.split(None, 1)
    if len(parts) > 1 and parts[1].strip():
        name = parts[1].strip()
    else:
        name = f"auto-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

    if not messages:
7.          ui.warn("Текущий диалог пуст，сохранение не требуется")
        return

    path = save_session(
        name, messages,
        workdir=settings.workdir,
        model=settings.model or "",
        provider=settings.vendor,
        dialog_count=dialog_count,
        title_generated=title_generated,
    )
8.      ui.info(f"Сессия сохранена: {name}（{len(messages)} сообщений）→ {path}")


def _load_session(ui: RichCLI, settings: Any, cmd: str, messages: list[Message]) -> None:
    """已废弃，保留签名兼容。"""
    pass  # deprecated, использовать _load_by_name / _load_by_picker


def _load_by_name(ui: RichCLI, settings: Any, name: str, messages: list[Message]) -> dict | None:
    """/load <name> — 直接加载指定会话。

    Returns:
        加载恢复信息 {session_name, dialog_count, title_generated}，
        供 REPL 恢复轮数计数与标题状态；失败返回 None。

    @author aceFelix
    """
    from agent.core.memory.store import load_session

    session = load_session(name)
    if not session:
        ui.error(f"Сессия не существует: {name} (используйте /sessions для просмотра списка сохранённых сессий)")
        return None

    messages.clear()
    messages.extend(session.messages)
    ui.info(f"Сессия загружена: {name} ({len(session.messages)} сообщений, "
            f"сохранена в {session.meta.workdir})")
    _render_session(ui, session.messages)
    return {
        "session_name": session.meta.name,
        "dialog_count": session.meta.dialog_count,
        "title_generated": session.meta.title_generated,
    }


def _load_by_picker(ui: RichCLI, messages: list[Message]) -> dict | None:
    """/load（无参数）— 终端内联选择（↑↓ Enter Esc，不弹窗）。

    Returns:
        加载恢复信息 {session_name, dialog_count, title_generated}；取消/失败返回 None。

    @author aceFelix
    """
    from agent.core.memory.store import list_sessions, load_session

    sessions = list_sessions()
    if not sessions:
        ui.info("Нет сохранённых сессий. Используйте /save [name], чтобы сохранить текущую сессию.")
        return None

    # 转 pick_from_list 格式 [(value, label, description), ...]
    items = []
    for s in sessions:
        created = ""
        ts = ""
        try:
            created = datetime.fromtimestamp(s.created_at).strftime("%m-%d %H:%M")
        except Exception:
            pass
        try:
            ts = datetime.fromtimestamp(s.updated_at).strftime("%m-%d %H:%M")
        except Exception:
            pass
        items.append((
            s.name,
            s.name,
            f"{s.message_count} сообщений  создано {created} · обновлено {ts}",
        ))

    from agent.ui.terminal_picker import pick_from_list
    picked = pick_from_list(items, title="Загрузить сессию")
    if picked is None:
        return None

    session = load_session(picked)
    if not session:
        ui.error(f"Ошибка загрузки сессии: {picked}")
        return None

    messages.clear()
    messages.extend(session.messages)
    ui.info(f"Сессия загружена: {picked} ({len(session.messages)} сообщений)")
    _render_session(ui, session.messages)
    return {
        "session_name": session.meta.name,
        "dialog_count": session.meta.dialog_count,
        "title_generated": session.meta.title_generated,
    }


def _render_session(ui: RichCLI, msgs: list[Message]) -> None:
    """回放已加载会话的消息到终端。"""
    for msg in msgs:
        if msg.role == "user":
            # 用户消息可能是 TextContent（用户输入）或 ToolResultContent（工具结果）
            text = "".join(
                b.text for b in msg.content if isinstance(b, TextContent)
            )
            tool_results = [b for b in msg.content if isinstance(b, ToolResultContent)]
            if text.strip():
                ui.info(f"👤 {text}")
            for tr in tool_results:
                ui.tool_result(
                    f"工具({tr.tool_use_id[:8]})",
                    tr.tool_use_id,
                    tr.content,
                    is_error=tr.is_error,
                )
        elif msg.role == "assistant":
            # 思考过程
            thinking = "".join(
                b.text for b in msg.content if isinstance(b, ThinkingContent)
            )
            if thinking:
                ui.assistant_thinking(thinking)
                ui._end_thinking()
            # 正式文本
            texts = [b for b in msg.content if isinstance(b, TextContent)]
            for t in texts:
                if t.text.strip():
                    ui.info(f"🤖 {t.text}")
            # 工具调用
            for b in msg.content:
                if isinstance(b, ToolUseContent):
                    ui.tool_use(b.name, b.input, b.id)


def _list_sessions(ui: RichCLI) -> None:
    """/sessions — 列出所有已保存会话。"""
    from agent.core.memory.store import list_sessions

    sessions = list_sessions()
    if not sessions:
        ui.info("Нет сохранённых сессий. Используйте /save [name], чтобы сохранить текущую сессию.")
        return

    if ui._console:
        from rich.table import Table
        table = Table(title="Сохранённые сессии", show_lines=False)
        table.add_column("Название", style="cyan", no_wrap=True)
        table.add_column("Сообщений", justify="right", style="green")
        # 标题命名不含时间戳，靠这两列回答“哪个会话是什么时候的”
        table.add_column("Создано", style="dim")
        table.add_column("Обновлено", style="dim")
        table.add_column("Рабочий каталог", style="dim")
        for s in sessions:
            created = datetime.fromtimestamp(s.created_at).strftime("%Y-%m-%d %H:%M")
            ts = datetime.fromtimestamp(s.updated_at).strftime("%Y-%m-%d %H:%M")
            table.add_row(s.name, str(s.message_count), created, ts, s.workdir)
        ui._console.print(table)
    else:
        for s in sessions:
            created = datetime.fromtimestamp(s.created_at).strftime("%Y-%m-%d %H:%M")
            ts = datetime.fromtimestamp(s.updated_at).strftime("%Y-%m-%d %H:%M")
            print(f"  {s.name}  ({s.message_count} сообщений, создано {created}, обновлено {ts})  {s.workdir}")
