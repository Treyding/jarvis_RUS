"""会话相关命令处理器。

包含 /save, /load, /loads, /sessions, /memory 等命令。

@author aceFelix
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from agent.session_manager import (
    _load_by_name,
    _load_by_picker,
    _list_sessions,
    _save_session,
)
from agent.ui.terminal_picker import pick_from_list

if TYPE_CHECKING:
    from agent.commands.router import CommandContext


async def handle_save(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /save [name]。"""
    _save_session(ctx.ui, ctx.settings, stripped, ctx.messages,
                  dialog_count=ctx.dialog_count, title_generated=ctx.title_generated)
    return True


async def handle_load(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /load <prefix>：前缀匹配加载会话。

    加载后把恢复信息（轮数/标题状态）存到 ctx.last_load_info，
    由 REPL 主循环应用到 _dialog_count/_title_generated/_session_name。
    """
    parts = stripped.split(None, 1)
    if len(parts) > 1 and parts[1].strip():
        want = parts[1].strip().lower()
        from agent.core.memory.store import list_sessions

        sessions = list_sessions()
        exact = next((s for s in sessions if s.name.lower() == want), None)
        if exact:
            info = _load_by_name(ctx.ui, ctx.settings, exact.name, ctx.messages)
            if info:
                ctx.last_load_info = info
        else:
            matches = [s for s in sessions if s.name.lower().startswith(want)]
            if not matches:
9.                  ctx.ui.warn(f"Нет подходящей сессии: {want}（используйте /sessions для просмотра сохранённого списка）")
            elif len(matches) == 1:
                info = _load_by_name(ctx.ui, ctx.settings, matches[0].name, ctx.messages)
                if info:
                    ctx.last_load_info = info
            else:
                match_items = [
                    (s.name, s.name, f"{s.message_count} 条消息 | {s.workdir or '(无)'}")
                    for s in matches
                ]
                picked = pick_from_list(match_items, title=f"「{want}」匹配 {len(matches)} 个会话")
                if picked:
                    info = _load_by_name(ctx.ui, ctx.settings, picked, ctx.messages)
                    if info:
                        ctx.last_load_info = info
    else:
10.          ctx.ui.warn("Использование: /load <префикс имени сессии>（используйте /sessions для просмотра и выбора сессии）")
    return True


async def handle_loads(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /loads /sessions /ls-sessions：列出并选择已保存会话。"""
    _load_by_picker(ctx.ui, ctx.messages)
    return True


async def handle_sessions(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /sessions：列出所有已保存会话。"""
    _list_sessions(ctx.ui)
    return True


def _show_memory_file(ui, settings) -> None:
    """/memory file — 查看长期记忆文件（MEMORY.md）。"""
    from agent.core.memory.store import get_memory_files, load_long_term_memory

    files = get_memory_files(settings.workdir)
    ui.info("Файлы долгосрочной памяти:")
    for label, path in files.items():
        exists = "✓" if path and path.exists() else "✗"
        ui.info(f"  [{label}] {exists} {path}")

    mem = load_long_term_memory(settings.workdir)
    if mem:
        ui.info("Текущее загруженное содержимое памяти:")
        if ui._console:
            ui._console.print(mem)
        else:
            print(mem)
    else:
        ui.info("(Долгосрочной памяти пока нет. Можно вручную создать указанные файлы и записать туда информацию, которую нужно запомнить.)")


def _format_last_refine(state) -> str:
    """把台账里的上轮提炼计数拼成一行人话（P1d 遥测；无记录返回空串）。

    只做展示：让人能看出"提炼确实跑了、卡在哪一步"（例如 rejected 不为 0
    说明候选被硬闸拦下，noop 多说明重复事实被正确跳过）。
    @author aceFelix
    """
    report = getattr(state, "last_report", None) or {}
    ts = float(getattr(state, "last_refine_ts", 0.0) or 0.0)
    if not ts:
        return ""
    when = time.strftime("%m-%d %H:%M", time.localtime(ts))
    if not report:
        return f"Последнее извлечение {when}: новых фактов не добавлено"
    labels = (
        ("extracted", "抽取"),
        ("added", "新增"),
        ("updated", "обновлено"),
        ("deleted", "удалить"),
        ("merged", "合并"),
        ("noop", "пропустить"),
        ("rejected", "отказ"),
        ("memory_md_skip", "长期重复跳过"),
        ("conflict", "疑冲突"),
    )
    parts = [f"{name} {int(report.get(key, 0))}" for key, name in labels if report.get(key)]
    return f"Последнее извлечение {when}: {' / '.join(parts)}"


def _show_persona(ui, settings, *, rebuild: bool = False) -> None:
    """/memory persona — 查看常驻人设卡；rebuild 时先同步重建再展示。"""
    from agent.core.memory import profile_persona

    if not getattr(settings, "profile_enabled", False):
11.          ui.warn("Память профиля не включена（settings.toml [memory] profile_enabled）")
        return
    if not getattr(settings, "profile_persona_enabled", True):
12.          ui.warn("Карточка персонажа не включена（settings.toml [memory] profile_persona_enabled）")
        return
    if rebuild:
        profile_persona.maybe_rebuild_async(settings, force=True, wait_seconds=20.0)
        try:
            from agent.prompts.system import reload_profile_cache

            reload_profile_cache()
        except Exception:
            pass

    persona = profile_persona.load_persona()
    if persona is None:
13.          ui.info("Карточка персонажа не построена（нужны действительные записи профиля；при сбое построения старая карточка сохранится，можно повторить позже）")
        return
    when = (
        time.strftime("%m-%d %H:%M", time.localtime(persona.built_at))
        if persona.built_at
        else "-"
    )
    ui.info(
        f"人设卡：{persona.token_count} tokens / 上限 {persona.token_limit} · "
        f"来源 {persona.source_count} 条 · 构建于 {when}"
    )
    text = profile_persona.render_persona(persona)
    console = getattr(ui, "_console", None)
    if console:
        console.print(text)
    else:
        print(text)


def _show_profile(ui, settings, session_name: str = "") -> None:
    """/memory — 画像记忆列表（Phase 1a）+ 上轮提炼遥测（P1d）+ 权重展示。"""
    from agent.core.memory import profile_ledger
    from agent.core.memory.profile_store import (
        CATEGORY_LABELS,
        DORMANT_WEIGHT_FLOOR,
        ProfileStore,
    )

    store = ProfileStore()
    weighted = store.weighted_entries()
    entries = [e for _, e in weighted]
    # 遥测先展示：库为空时也能看出"最近一次提炼是否跑过、拒了多少"
    telemetry = _format_last_refine(profile_ledger.load_state(session_name))
    if not entries:
        ui.info(
            "画像记忆为空。和贾维斯聊聊你的习惯与偏好（如\"我习惯熬夜写代码\"），"
            "会话结束后会自动提炼入库；也可用 /memory add <内容> 手动添加。"
        )
        if telemetry:
            ui.info(f"  {telemetry}")
        return

    dormant = sum(1 for w, _ in weighted if w < DORMANT_WEIGHT_FLOOR)
    limit = getattr(settings, "profile_inject_token_limit", 300)
    mode = getattr(settings, "profile_inject_token_budget_mode", "pseudo") or "pseudo"
    extra = f", из них {dormant} спящих" if dormant else ""
    ui.info(
        f"Память профиля ({len(entries)} записей{extra}, отсортировано по весу;"
        f"Лимит внедрения {limit} token, режим {mode}):"
    )
    if telemetry:
        ui.info(f"  {telemetry}")
    # P6：人设卡状态一眼可见（不展开卡片，避免刷屏；完整卡用 /memory persona）
    try:
        from agent.core.memory import profile_persona

        ps = profile_persona.status(settings)
        if ps["exists"]:
            when = time.strftime("%m-%d %H:%M", time.localtime(ps["built_at"])) if ps["built_at"] else "-"
            ui.info(
                f"  Карточка личности: {ps['token_count']} tokens · {ps['source_count']} источников · "
                f"Построено {when} (см. /memory persona)"
            )
        else:
            ui.info("  Карточка личности: не создана (будет создана автоматически при выходе или через /memory persona rebuild)")
    except Exception:
        pass
    for weight, e in weighted:
        label = CATEGORY_LABELS.get(e.category, e.category)
        src = e.source_session or "-"
        # 提及次数 > 0 时才展示：这是“被反复确认”的事实，比单纯置信度更能说明分量
        seen = f" | упоминаний: {e.ref_count}" if e.ref_count else ""
        # 权重 = 置信度 × 新鲜度；低于阈值标“休眠”（不注入但仍在库里）
        state = " | 休眠" if weight < DORMANT_WEIGHT_FLOOR else ""
        ui.info(
            f"  [{e.id}] {label} | {e.content}\n"
            f"      Уверенность {e.confidence:.2f} | Вес {weight:.2f}{state} | Источник {src}{seen}"
        )
    # P2b：被新事实取代的旧条目不再展示，但告诉用户它们还在（历史可追）
    history_n = len(store.entries(include_invalidated=True)) - len(entries)
    if history_n:
        ui.info(f"  (Ещё {history_n} записей были заменены новыми фактами и сохранены как история)")


def _rebuild_system_prompt(ctx) -> None:
    """画像增删后重建 system prompt，让变更在当前会话立即生效。"""
    try:
        from agent.prompts.system import compose_system_prompt, reload_profile_cache

        reload_profile_cache()
        # 口径（workdir / enable_thinking / append 段 / 视觉段）全部从 ctx.settings 现读，
        # 走统一入口避免漏拼用户自定义段。
        ctx.loop._system = compose_system_prompt(ctx.settings, ctx.registry)
    except Exception:
        pass  # 重建失败不影响命令本身


async def _sync_profile_to_kg(ctx, confirm: bool) -> None:
    """/memory sync：把本地画像同步到 aceFelix 知识图谱（P2 画像双向同步反向链路）。

    流程：临时连接图谱 MCP server → 本地画像汇总成交给 ingest_text 抽取管线：
    - 无 yes：dry_run=True 预览（将新建哪些实体/关系、跳过哪些重复）
    - 有 yes：dry_run=False 正式写入（管线写入前自动备份，可回滚）
    管线查重保证幂等：已在图谱中的条目自动跳过，重复执行不会产生重复实体。
    """
    if not getattr(ctx.settings, "profile_bridge_enabled", False):
        ctx.ui.warn(
            "知识图谱画像桥未开启。在 settings.toml 中添加：\n"
            "  [profile_bridge]\n  enabled = true\n"
            "（前提：~/.jarvis/mcp.json 已配置 acefelix-knowledge server）"
        )
        return

    from agent.core.extensions.mcp_client import MCPClient, load_mcp_config
    from agent.core.extensions.profile_bridge import sync_to_kg

    server = getattr(ctx.settings, "profile_bridge_server", "acefelix-knowledge")
    config = load_mcp_config()
    if server not in config:
14.          ctx.ui.warn(f"~/.jarvis/mcp.json: MCP server [{server}] не настроен，синхронизация невозможна")
        return

    # 临时连接目标 server（命令低频显式触发，不复用启动时长驻连接，避免线程/循环归属问题）
    client = MCPClient()
    if not client.available:
15.          ctx.ui.warn("mcp SDK не установлен（pip install mcp）")
        return
    conn = await client.connect(server, config[server])
    if conn is None:
16.          ctx.ui.warn(f"Не удалось подключиться к MCP server графа [{server}]，проверьте установку зависимостей бэкенда")
        return

    try:
        outcome = await sync_to_kg(client, ctx.settings, dry_run=not confirm)
    finally:
        await client.disconnect_all()

    if not outcome["ok"]:
17.          ctx.ui.warn(f"Синхронизация не удалась: {outcome['error']}")
        return

    result = outcome["result"]
    # 门禁拦截（密度/价值预判）：直接展示原因，无写入也无预览
    if "rejected" in str(result.get("gate", "")):
18.          ctx.ui.info(f"Конвейер извлечения графа отклонил эту синхронизацию: {result['gate']}")
        return

    created_e = result.get("created_entities", [])
    created_r = result.get("created_relations", [])
    dup_e = result.get("skipped_duplicate_entities", [])
    dup_r = result.get("skipped_duplicate_relations", [])
    pending = result.get("pending_review", [])
    skipped_r = result.get("skipped_relations", [])

    def _fmt_entities(items):
        return "、".join(f"{e['name']}[{e['type']}]" for e in items if isinstance(e, dict))

    def _fmt_relations(items):
        return "、".join(
            f"{r.get('source')} → {r.get('type')} → {r.get('target')}"
            for r in items if isinstance(r, dict)
        )

    if not confirm:
        # 预览模式：展示将写入的内容，等用户 /memory sync yes 确认
        if not created_e and not created_r:
            ctx.ui.info(
                f"预览：无新增内容（本地画像已在图谱中，"
                f"跳过重复实体 {len(dup_e)} 个、重复关系 {len(dup_r)} 条）"
            )
            return
        ctx.ui.info(
            "同步预览（尚未写入）：\n"
            f"  新增实体 {len(created_e)} 个: {_fmt_entities(created_e)}\n"
            f"  新增关系 {len(created_r)} 条: {_fmt_relations(created_r)}\n"
            f"  跳过重复实体 {len(dup_e)} 个、重复关系 {len(dup_r)} 条"
        )
        if pending:
19.              ctx.ui.info(f"  Ожидают ручного подтверждения: {len(pending)}（тип не в белом списке，не будет записан）")
        if skipped_r:
20.              ctx.ui.info(f"  Пропущено недействительных связей: {len(skipped_r)}（тип не в белом списке/конечная точка не существует）")
21.          ctx.ui.info("Для подтверждения записи введите: /memory sync yes")
        return

    # 确认写入模式：展示实际写入结果（图谱为唯一事实源，写入前管线已自动备份）
    ctx.ui.info(
        f"已同步到知识图谱：新增实体 {len(created_e)} 个、关系 {len(created_r)} 条"
        f"（跳过重复实体 {len(dup_e)} 个、重复关系 {len(dup_r)} 条）"
    )
    if created_e:
22.          ctx.ui.info(f"  Сущности: {_fmt_entities(created_e)}")
    if created_r:
23.          ctx.ui.info(f"  Связи: {_fmt_relations(created_r)}")
    if pending:
24.          ctx.ui.info(f"  Ещё {len(pending)} ожидают ручного подтверждения（тип не в белом списке），можно обработать в веб-интерфейсе графа")
25.      ctx.ui.info("Граф автоматически сохранён в резервную копию，для отката можно выполнить операцию в веб-интерфейсе；новый профиль автоматически внедрится в system prompt при следующем запуске")


async def handle_memory(ctx: "CommandContext", stripped: str) -> bool:
    """处理 /memory 系列命令。

    /memory              查看画像记忆（Phase 1a 自动提炼的用户偏好/习惯）
    /memory add <文本>    手动添加画像条目（深重复则并入已有条目）
    /memory del <id>     删除指定条目
    /memory clear yes    清空全部画像（需 yes 二次确认）
    /memory refine       立即提炼新增量（不等节流；只喂水位之后的消息）
    /memory dedup [yes]  画像去重整理（预览可归并的深重复条数，yes 执行）
    /memory sync         同步本地画像到知识图谱（先预览，/memory sync yes 确认写入）
    /memory events [n]   查看事件轨最近 n 条（临时事项，默认 5、最多 50；不注入对话）
    /memory persona      查看常驻人设卡（P6）
    /memory persona rebuild  立即重建人设卡（正常退出时也会自动重建）
    /memory file         查看长期记忆文件（MEMORY.md，旧功能保留）
    """
    from agent.core.memory.profile_store import ProfileStore

    parts = stripped.split(None, 1)
    sub = parts[1].strip() if len(parts) > 1 else ""

    if not sub:
        _show_profile(ctx.ui, ctx.settings, session_name=getattr(ctx, "session_name", ""))
        return True

    action, _, rest = sub.partition(" ")
    action = action.lower()
    rest = rest.strip()

    if action == "file":
        _show_memory_file(ctx.ui, ctx.settings)
        return True

    if action == "persona":
        _show_persona(ctx.ui, ctx.settings, rebuild=(rest.lower() == "rebuild"))
        return True

    if action == "events":
        # P2c：事件轨只做查看；默认不注入 system prompt（临时事项不该长期占预算）
        from agent.core.memory import profile_events

        limit = 5
        if rest.isdigit():
            limit = max(1, min(50, int(rest)))
        events = profile_events.recent_events(limit=limit)
        if not events:
            ctx.ui.info(
                "事件轨为空。带明确时间边界的临时事项（如“下周三面试”）会在提炼时留痕，"
                "默认不注入对话。"
            )
            return True
26.          ctx.ui.info(f"Последние {len(events)} событий（не истекли，по умолчанию не внедряются）:")
        for ev in events:
            when = time.strftime("%m-%d %H:%M", time.localtime(ev.ts))
            expire = (
                f" | 到期 {time.strftime('%m-%d %H:%M', time.localtime(ev.expire_at))}"
                if ev.expire_at
                else ""
            )
            ctx.ui.info(f"  {when} [{ev.category}] {ev.content}{expire}")
        return True

    if action == "refine":
        if not getattr(ctx.settings, "profile_enabled", False):
27.              ctx.ui.warn("Память профиля не включена（settings.toml [memory] profile_enabled）")
            return True
        if len(ctx.messages) < 2:
28.              ctx.ui.warn("В текущей сессии слишком мало сообщений，сначала поговорите с Джарвисом，потом извлекайте")
            return True
        from agent.core.memory.profile_refiner import maybe_refine_async

        # 走 force 增量路径：只提炼水位之后的新消息，成功后推进水位。
        # 旧实现直接调 refine_session 把整个会话重喂一遍，既费 token 又让
        # 来源字段变成 "manual-refine"，与自动提炼的口径不一致。
        sid = str(getattr(ctx, "session_name", "") or "manual-refine")
        started = maybe_refine_async(list(ctx.messages), sid, ctx.settings, force=True)
        if started:
29.              ctx.ui.info("Запущено фоновое извлечение новых сообщений（подаётся только прирост，история не перезапускается）")
        else:
30.              ctx.ui.info("Нет новых сообщений для извлечения（или извлечение уже выполняется）")
        return True

    if action == "sync":
        await _sync_profile_to_kg(ctx, confirm=(rest.lower() == "yes"))
        return True

    if action == "add":
        if not rest:
31.              ctx.ui.warn("Использование: /memory add <что запомнить>（например /memory add привычка писать код на GLM）")
            return True
        from agent.core.memory.profile_store import ProfileEntry

        entry = ProfileEntry.new(rest, "other", confidence=0.99, source_session="manual")
        # 走查重入口：用户反复口述同一件事时并入已有条目，不再叠加重复记忆
        kept, merged = ProfileStore().merge_or_add(entry)
        _rebuild_system_prompt(ctx)
        if merged:
32.              ctx.ui.info(f"Объединено с похожей памятью: [{kept.id}] {kept.content}（дублирующая запись не добавлена）")
        else:
33.              ctx.ui.info(f"Запомнено: {rest}（[{kept.id}]）действует уже в текущей сессии")
        return True

    if action == "del":
        if not rest:
34.              ctx.ui.warn("Использование: /memory del <id>（id посмотреть через /memory）")
            return True
        if ProfileStore().delete(rest):
            _rebuild_system_prompt(ctx)
35.              ctx.ui.info(f"Удалена запись профиля {rest}")
        else:
36.              ctx.ui.warn(f"Запись не найдена: {rest}（id посмотреть через /memory）")
        return True

    if action == "clear":
        if rest.lower() != "yes":
37.              ctx.ui.warn("Очистка всего профиля необратима。Для подтверждения введите: /memory clear yes")
            return True
        from agent.core.memory import profile_events, profile_persona

        n = ProfileStore().clear()
        # 人设卡与事件轨也是画像派生数据：只清 profile.json 会留下“已清空但
        # 仍在注入旧人设卡 / events 还能看到旧行程”的不一致（2026-11-19 修复）。
        persona_dropped = profile_persona.discard()
        events_removed = profile_events.clear_events()
        _rebuild_system_prompt(ctx)
38.          ctx.ui.info(f"Память профиля очищена（{n} записей）")
        if persona_dropped:
39.              ctx.ui.info("Постоянная карточка персонажа сброшена（после следующего извлечения будет создана заново）")
        else:
40.              ctx.ui.warn("Карточка персонажа не сброшена（возможно，сейчас перестраивается），повторите /memory clear yes позже")
        if events_removed:
41.              ctx.ui.info(f"Лента событий очищена（{events_removed} временных пунктов）")
        return True

    if action == "dedup":
        # 两段式与 clear/sync 同体例：先只读预演条数，yes 才真删改画像库
        store = ProfileStore()
        groups = store.duplicate_group_report()
        if not groups:
42.              ctx.ui.info("В памяти профиля нет глубоких дубликатов для объединения，упорядочивание не требуется。")
            return True
        total = sum(len(g) - 1 for g in groups)
        if rest.lower() != "yes":
43.              ctx.ui.info(f"Найдено {len(groups)} групп глубоких дубликатов памяти，можно объединить {total} записей：")
            for g in groups:
                ctx.ui.info("  「" + g[0].content + "」 × " + str(len(g)))
44.              ctx.ui.info("Для подтверждения упорядочивания введите: /memory dedup yes（ручные записи manual сохраняются в приоритете）")
            return True
        n = store.dedup_all()
        _rebuild_system_prompt(ctx)
45.          ctx.ui.info(f"Объединено {n} дублирующихся записей памяти（{len(groups)} групп），хранилище профиля стало чище。")
        return True

    ctx.ui.warn(
        "用法: /memory [add <内容> | del <id> | clear yes | dedup [yes] | refine | sync | file]\n"
        "  /memory              查看画像\n"
        "  /memory add <文本>    手动添加\n"
        "  /memory del <id>     删除条目\n"
        "  /memory clear yes    清空全部\n"
        "  /memory dedup        归并深重复记忆（先预览，加 yes 执行）\n"
        "  /memory refine       立即提炼当前会话\n"
        "  /memory persona      查看常驻人设卡；persona rebuild 立即重建\n"
        "  /memory sync         同步画像到知识图谱（先预览，加 yes 确认写入）\n"
        "  /memory file         查看 MEMORY.md 长期记忆文件"
    )
    return True
