"""jarvis 本体版本自检与升级（Phase 1：检查 + 提示 + 一键升级）。

职责：
1. 查询 PyPI 上 ``jarvis-agent`` 的最新发布版本（纯 HTTP，失败静默返回 None）。
2. 用 ``~/.jarvis/update_check.json`` 做 24 小时节流，避免每次启动都打网络。
3. 识别当前安装渠道（pip / uv tool / editable / 未安装），给出对应的升级命令。
4. 提供启动时的后台非阻塞检查，以及 ``/update`` 命令用的一键升级。

设计取舍：
- **只检查不自动改文件**：Windows 上运行中的进程镜像会被锁定，无法在进程内
  直接替换自身；自动套用（退出后由子进程安装）留待 Phase 2。本阶段只做
  "检出 → 提示 → 用户确认后升级（重启生效）"，风险最低。
- 网络异常、离线、超时一律静默降级，绝不阻塞或刷屏。

@author aceFelix
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

# PyPI 包名与元数据地址（与 pyproject.toml 的 project.name 保持一致）
_PACKAGE = "jarvis-agent"
_PYPI_JSON_URL = f"https://pypi.org/pypi/{_PACKAGE}/json"
# GitHub Releases 基地址：CI 在 tag 上上传 Jarvis-Setup-<ver>.exe 与同名 .sha256
_RELEASE_BASE = "https://github.com/aceFelix/jarvis/releases/download"
# GitCode Release：国内直连，CI 会同步同一份安装器与 .sha256
_GITCODE_RELEASE_BASE = "https://gitcode.com/acefelix/jarvis/releases/download"
_GITCODE_RELEASES_API = "https://api.gitcode.com/api/v5/repos/acefelix/jarvis/releases?per_page=20"
# GitHub 下载加速镜像：官方直连失败时依次尝试（国内网络常见 443 超时/重置）
_MIRROR_PREFIXES = (
    "https://ghproxy.net/",
    "https://gh-proxy.com/",
    "https://ghfast.top/",
)
# 安装器写下的标记文件（位于安装根目录）
_INSTALL_MARKER = "install.json"
# 平台判定：安装器静默升级依赖 PowerShell/离屏进程，仅 Windows 可用
_IS_WINDOWS = os.name == "nt"
# 网络请求超时（秒）：启动时后台执行，短超时防止长时间挂起
_HTTP_TIMEOUT_SECONDS = 1.5
# 检查节流窗口：24 小时内不重复请求 PyPI
_CHECK_INTERVAL_SECONDS = 24 * 60 * 60
# 一键升级的子进程超时（秒）
_UPGRADE_TIMEOUT_SECONDS = 600


def current_version() -> str:
    """获取**当前正在运行**的 jarvis 版本。

    优先 ``agent.__version__``（实际被执行的代码里写的那个），元数据只当回退。

    为什么要把顺序倒过来（2026-11-03 实机）：旧实现先读 `importlib.metadata.version()`，
    而 editable 安装（`pip install -e`）下那份 dist-info 停在装包那天，于是启动横幅出现
    「发现新版本 2.3.4（当前 2.2.2）」——用户跑的代码其实已经是 2.3.4，那个“当前版本”
    是个假数字，还会把用户推向 `/update`（对 editable 环境有害，见 `start_background_check`）。
    正常 pip 安装下两处本来就要求一致（发版时三处双写 + 版本一致测试），所以优先读
    代码内版本对普适安装也没有影响。

    @return 版本字符串，最坏情况返回 "0.0.0"
    """
    try:
        from agent import __version__ as running_version
    except ImportError:
        # 极早期 / 异常打包下 `agent.__version__` 可能取不到，交给下面的元数据回退
        running_version = ""
    if running_version:
        return running_version
    try:
        from importlib.metadata import version

        return version(_PACKAGE)
    except Exception:
        return "0.0.0"


def _dist_available() -> bool:
    """判断 ``jarvis-agent`` 是否以包形式安装（而非直接跑源码）。"""
    try:
        from importlib.metadata import distribution

        distribution(_PACKAGE)
        return True
    except Exception:
        return False


def latest_version(timeout: float = _HTTP_TIMEOUT_SECONDS) -> str | None:
    """查询最新版本：PyPI 优先，失败后回退 GitCode Release。

    В локальной сети часто нет доступа к pypi.org, но GitCode доступен; None возвращается, только если оба недоступны.

    @param timeout: таймаут одного запроса в секундах
    @return строка последней версии; None, если недоступно
    """
    pypi = _latest_from_pypi(timeout)
    if pypi:
        return pypi
    return _latest_from_gitcode(max(timeout, 4.0))


def _latest_from_pypi(timeout: float) -> str | None:
    """从 PyPI JSON 取最新版本（异常返回 None）。"""
    try:
        req = urllib.request.Request(
            _PYPI_JSON_URL,
            headers={"User-Agent": f"jarvis/{current_version()}"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        latest = data.get("info", {}).get("version")
        return str(latest) if latest else None
    except Exception:
        return None


def _latest_from_gitcode(timeout: float = 4.0) -> str | None:
    """从 GitCode Releases 列表取最高版本（列表返回顺序不可靠，按版本号取 max）。"""
    try:
        req = urllib.request.Request(
            _GITCODE_RELEASES_API,
            headers={"User-Agent": f"jarvis/{current_version()}"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            rows = json.loads(resp.read().decode("utf-8"))
        tags = []
        for row in rows if isinstance(rows, list) else []:
            tag = str(row.get("tag_name") or "").strip()
            if tag.startswith("v") and len(tag) > 1:
                tags.append(tag[1:])
        return max(tags, key=_version_key) if tags else None
    except Exception:
        return None


def _version_key(ver: str) -> tuple:
    """把版本号解析成可比较的元组（宽松，非严格 PEP 440）。

    Числовые сегменты сравниваются как целые, суффикс предрелиза (например, rc1) сохраняется, чтобы ``2.1.10 > 2.1.9``.

    @param ver: строка версии
    @return сравнимый кортеж
    """
    parts: list[tuple[int, int, str]] = []
    for seg in re.split(r"[.\-+]", ver):
        if not seg:
            continue
        m = re.match(r"^(\d+)(.*)$", seg)
        if m:
            parts.append((0, int(m.group(1)), m.group(2)))
        else:
            parts.append((1, 0, seg))
    return tuple(parts)


def is_newer(latest: str, current: str) -> bool:
    """判断 latest 是否比 current 更新。

    Предпочтительно использовать packaging для строгого сравнения PEP 440; при недоступности — откат к мягкому сравнению.

    @param latest: последняя версия
    @param current: текущая версия
    @return True означает наличие обновления
    """
    try:
        from packaging.version import parse as _parse

        return _parse(latest) > _parse(current)
    except Exception:
        try:
            return _version_key(latest) > _version_key(current)
        except Exception:
            return False


def _cache_path() -> Path:
    """节流缓存文件路径：``~/.jarvis/update_check.json``。"""
    return Path.home() / ".jarvis" / "update_check.json"


def _read_cache() -> dict:
    """读取节流缓存；不存在或损坏时返回空字典。"""
    try:
        with _cache_path().open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_cache(latest: str) -> None:
    """写入节流缓存（记录检查时间戳与最新版本）。失败静默。"""
    try:
        path = _cache_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "latest": latest}, f)
    except Exception:
        pass


def check_for_update(force: bool = False) -> tuple[bool, str, str]:
    """综合节流缓存判断是否有新版本。

    @param force: True 时忽略节流，强制联网查询
    @return (是否有新版本, 当前版本, 最新版本)
    """
    cur = current_version()
    cache = _read_cache()
    latest: str | None = None

    fresh = cache.get("latest") and (time.time() - float(cache.get("ts", 0)) < _CHECK_INTERVAL_SECONDS)
    if fresh and not force:
        latest = str(cache["latest"])
    else:
        latest = latest_version()
        if latest:
            _write_cache(latest)
        else:
            # 离线：回退用上次缓存的最新版本，仍可提示（不写入新时间戳）
            cached_latest = cache.get("latest")
            latest = str(cached_latest) if cached_latest else None

    if not latest:
        return False, cur, cur
    return is_newer(latest, cur), cur, latest


def _is_editable_install() -> bool:
    """判断是否为 editable 安装（``pip install -e .`` 开发模式）。

    通过包元数据的 direct_url.json 中的 dir_info.editable 标记识别，
    开发模式绝不能被自动升级覆盖。

    @return True 表示 editable 安装
    """
    try:
        from importlib.metadata import distribution

        raw = distribution(_PACKAGE).read_text("direct_url.json")
        if raw:
            return bool(json.loads(raw).get("dir_info", {}).get("editable"))
    except Exception:
        pass
    return False


def detect_installer() -> str:
    """识别当前安装渠道。

    @return "installer" / "pip" / "uv" / "editable" / "unknown"
    """
    # Windows 安装器渠道优先：venv 里没有 pip，pip 升级一定失败，
    # 必须走“下载新版 Setup → 退出后打开安装器”的路径（P2）。
    if install_root() is not None:
        return "installer"
    if not _dist_available():
        return "unknown"  # запуск из исходников, не установлен как пакет
    if _is_editable_install():
        return "editable"
    # uv tool 的隔离 venv 位于 .../uv/tools/<pkg>
    prefix = str(Path(sys.prefix)).replace("\\", "/").lower()
    if "/uv/tools/" in prefix:
        return "uv"
    return "pip"


def install_root() -> Path | None:
    """定位安装器安装根目录（含 ``install.json`` 且 installer=jarvis-setup）。

    优先用安装器写入的 ``JARVIS_INSTALL_DIR``，其次从 ``sys.executable``
    （``<app>\\runtime\\venv\\Scripts\\python.exe``）向上找。

    @return 安装根目录；非安装器安装时为 None
    """
    candidates: list[Path] = []
    env_root = os.environ.get("JARVIS_INSTALL_DIR")
    if env_root:
        candidates.append(Path(env_root))
    try:
        candidates.extend(Path(sys.executable).resolve().parents[:5])
    except Exception:
        pass
    for cand in candidates:
        marker = cand / _INSTALL_MARKER
        try:
            if not marker.is_file():
                continue
            data = json.loads(marker.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        if data.get("installer") == "jarvis-setup":
            return cand
    return None


def installer_setup_url(latest: str) -> str:
    """拼出 GitHub Releases 上对应版本的安装器地址（保留兼容）。"""
    return f"{_RELEASE_BASE}/v{latest}/Jarvis-Setup-{latest}.exe"


def installer_setup_urls(latest: str) -> list[str]:
    """安装器下载地址：GitCode（国内快）→ GitHub → 加速镜像。"""
    name = f"Jarvis-Setup-{latest}.exe"
    github = f"{_RELEASE_BASE}/v{latest}/{name}"
    gitcode = f"{_GITCODE_RELEASE_BASE}/v{latest}/{name}"
    return [gitcode, github] + [prefix + github for prefix in _MIRROR_PREFIXES]


def cached_latest() -> str | None:
    """读取 24h 内的缓存版本（不联网，供启动时询问升级）。"""
    cache = _read_cache()
    latest = cache.get("latest")
    if not latest:
        return None
    if time.time() - float(cache.get("ts", 0)) >= _CHECK_INTERVAL_SECONDS:
        return None
    return str(latest)


def _http_download(
    url: str, dest: Path, timeout: float = 120.0, on_progress=None
) -> None:
    """下载 URL 到本地文件（异常向上抛）。

    @param on_progress: необязательный callback (скачано байт, всего байт); если всего неизвестно — 0.
    """
    req = urllib.request.Request(url, headers={"User-Agent": f"jarvis/{current_version()}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp, dest.open("wb") as fh:
        try:
            total = int(resp.headers.get("Content-Length") or 0)
        except Exception:
            total = 0
        done = 0
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            fh.write(chunk)
            done += len(chunk)
            if on_progress is not None:
                try:
                    on_progress(done, total)
                except Exception:
                    pass


def _sha256_matches(path: Path, sha_text: str) -> bool:
    """校验 sha256 文件内容（首列为摘要）。"""
    expected = (sha_text.strip().split() or [""])[0].lower()
    if len(expected) != 64:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest() == expected


def _spawn_deferred_installer(setup: Path, app_dir: Path, log: Path) -> None:
    """启动新版安装器（由安装器自己等待当前进程退出，/WAITPID）。

    旧实现用后台 PowerShell 等进程退出再启动安装器；实测该后台子进程可能
    不存活，导致“下载成功但永远没升级”。现在直接启动安装器，等待逻辑放进
    安装器 InitializeSetup（/WAITPID），GUI 进程不依赖父进程存活。

    升级使用 ``/SILENT``：跳过向导勾选与“下一步”，但保留 Inno 的安装进度窗口；
    安装器已对静默模式跳过自定义依赖页，依赖统一由 ``PrepareToInstall`` 执行。
    不传 ``CREATE_NO_WINDOW``，避免把进度窗口一起藏掉。
    """
    debug = Path(tempfile.gettempdir()) / "jarvis-upgrade-spawn.log"
    pid = os.getpid()
    try:
        with debug.open("a", encoding="utf-8") as fh:
            fh.write(f"[{time.strftime('%F %T')}] spawn {setup} waitpid={pid}\n")
        subprocess.Popen(
            [
                str(setup),
                "/SILENT",
                "/NORESTART",
                f"/DIR={app_dir}",
                f"/LOG={log}",
                f"/WAITPID={pid}",
            ],
            close_fds=True,
        )
        with debug.open("a", encoding="utf-8") as fh:
            fh.write("spawned ok\n")
    except Exception as e:
        try:
            with debug.open("a", encoding="utf-8") as fh:
                fh.write(f"spawn failed: {e}\n")
        except Exception:
            pass
        raise


def run_installer_upgrade(
    latest: str | None = None, on_progress=None
) -> tuple[bool, str]:
    """安装器渠道升级：下载新版 Setup → 校验 sha256 → 退出后静默安装。

    @param latest: 目标版本；缺省时联网查询 PyPI
    @return (是否已安排升级, 说明文字)
    """
    if not _IS_WINDOWS:
        return False, "Текущая система не поддерживает обновление через установщик."
    root = install_root()
    if root is None:
        return False, "Каталог установки установщика (install.json) не обнаружен, автообновление невозможно."
    ver = latest or latest_version()
    if not ver:
        return False, "Не удалось получить номер последней версии (офлайн или сеть ограничена)."

    url = installer_setup_url(ver)
    setup = Path(tempfile.gettempdir()) / f"Jarvis-Setup-{ver}.exe"
    sources = installer_setup_urls(ver)
    sha_text = ""
    source = ""
    last_error = ""
    for candidate in sources:
        try:
            _http_download(candidate, setup, on_progress=on_progress)
            req = urllib.request.Request(
                candidate + ".sha256",
                headers={"User-Agent": f"jarvis/{current_version()}"},
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                sha_text = resp.read().decode("utf-8", "replace")
            if _sha256_matches(setup, sha_text):
                source = candidate
                break
            last_error = "ошибка проверки sha256"
        except Exception as e:
            last_error = str(e)
    else:
        try:
            setup.unlink(missing_ok=True)
        except Exception:
            pass
        return False, (
            f"Ошибка загрузки нового установщика: {last_error}"
            "（Пробовали GitCode, GitHub и локальные ускоряющие зеркала; также можно вручную скачать с "
            "https://gitcode.com/acefelix/jarvis/releases скачать вручную）"
        )

    log = Path(tempfile.gettempdir()) / f"jarvis-upgrade-{ver}.log"
    try:
        _spawn_deferred_installer(setup, root, log)
    except Exception as e:
        return False, f"Не удалось запустить процесс обновления: {e}"
    if "gitcode.com" in source:
        via = "GitCode"
    elif source == url:
        via = "GitHub напрямую"
    else:
        via = f"зеркало {source.split('/')[2]}"
    return True, (
        f"Новая версия {ver} скачана через {via} и прошла проверку sha256, установщик обновления запущен.\n"
        "После выхода из jarvis появится окно прогресса установки, выбирать компоненты или нажимать «Далее» не требуется.\n"
        f"После завершения повторный запуск `jarvis --version` должен показать {ver}.\n"
        f"Если через 1 минуту всё ещё старая версия, проверьте лог установки {log} и "
        f"{Path(tempfile.gettempdir()) / 'jarvis-upgrade-spawn.log'}。"
    )


def upgrade_command() -> list[str] | None:
    """返回当前渠道下的一键升级命令。

    注意：``pip install -U jarvis-agent`` 只升级主包本身，已安装的 extras
    依赖不会被卸载（功能保留）；新版本为某个 extras 新增的依赖不会被自动拉取。

    @return 升级命令列表；不支持自动升级（editable/unknown）时为 None
    """
    installer = detect_installer()
    if installer == "uv":
        return ["uv", "tool", "upgrade", _PACKAGE]
    if installer == "pip":
        return [sys.executable, "-m", "pip", "install", "-U", _PACKAGE]
    return None


def run_upgrade(on_progress=None, latest: str | None = None) -> tuple[bool, str]:
    """执行一键升级（阻塞，供 /update 命令调用）。

    安装器渠道：复用调用方已经解析出的 ``latest``，避免二次查询拿到旧版本；
    pip/uv 渠道：直接跑包管理器升级命令。

    @param on_progress: 下载进度回调
    @param latest: 已解析的目标版本；安装器渠道必须优先使用它
    @return (是否成功/已安排, 子进程输出)
    """
    if detect_installer() == "installer":
        return run_installer_upgrade(latest=latest, on_progress=on_progress)
    cmd = upgrade_command()
    if cmd is None:
        installer = detect_installer()
        if installer == "editable":
            return False, "Текущая установка в режиме разработки (pip install -e .), автообновление пропущено, выполните git pull вручную."
        return False, "Не удалось определить способ установки (возможно, не установлен как пакет), обновите вручную."
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=_UPGRADE_TIMEOUT_SECONDS,
        )
    except Exception as e:  # таймаут / исполняемый файл не найден и т.п.
        return False, f"Ошибка выполнения команды обновления: {e}"
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return proc.returncode == 0, output


def format_command(cmd: list[str]) -> str:
    """把命令列表拼成可直接粘贴执行的命令行（含空格的路径加引号）。

    Windows venv 下 `sys.executable` 常带空格（如 `Program Files`），直接 join 拼出来的
    命令用户粘回去执行不了。

    @author aceFelix
    """
    return " ".join(f'"{part}"' if " " in part else part for part in cmd)


def start_background_check(ui) -> None:
    """启动时后台检查新版本并提示（非阻塞）。

9.      Выполнить сетевой запрос в фоновом потоке，при обнаружении обновления вывести через ``ui.info`` одну строку подсказки。
    任何异常都吞掉，绝不影响启动。

    @param ui: 具备 ``info(text)`` 方法的 UI 对象（通常是 RichCLI）
    """
    def _run() -> None:
        try:
            has_update, cur, latest = check_for_update()
            if not has_update:
                return
            # 文案必须按安装渠道给：以前这里硬编码「运行 /update，或手动执行
            # pip install -U」，可 editable（开发模式）下 /update 会被 run_upgrade 拒绝，
            # 而用户真去手动执行 `pip install -U` 更糟——它把 editable 安装换成 PyPI
            # 正式版，**直接覆盖掉源码树里尚未发布的修改**。渠道判断系统里本来就有
            # （`upgrade_command` 对 editable/unknown 返回 None），只是这条提示路径
            # 没去用它。（2026-11-03）@author aceFelix
            cmd = upgrade_command()
            if cmd is None:
                if detect_installer() == "installer":
                    ui.info(
                        f"Найдена новая версия {latest} (текущая {cur})."
                        "Запустите /update для автоматической загрузки и обновления (вступит в силу после выхода)."
                    )
                    return
                ui.info(
                    f"Найдена новая версия {latest} (текущая {cur}). Текущая среда — режим разработки (исходники),"
                    f"Автообновление перезапишет локальный код, обновитесь через git pull."
                )
                return
            ui.info(
                f"Найдена новая версия {latest} (текущая {cur})."
                f"Запустите /update для обновления или выполните вручную: {format_command(cmd)}."
            )
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True, name="jarvis-update-check").start()
