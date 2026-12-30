"""
登录态管理（跨 worker / 跨用例复用）

流程：
1. 先尝试直接带 storage_state 打开应用中心；平台已登录时会自动跳过登录页
2. 校验失败再执行真实登录（login_fn），成功后 context.storage_state(path=state_file)
3. 首次登录用 filelock 跨进程文件锁串行化，避免 N 个 worker 同时登录触发风控：
   - 拿到锁的 worker 登录并写入 state 文件
   - 等锁的 worker 拿到锁后先重新尝试读取 state 文件（可能已被别的 worker 登录好）
"""

import json
import os
import tempfile
from pathlib import Path

import filelock
from playwright.sync_api import BrowserContext, Page

from utils.logger_util import WorkerLogger

logger = WorkerLogger.get_logger()

_STATE_LOADED_ATTR = "_uitest_state_loaded"


def _mark_state_loaded(context: BrowserContext) -> None:
    setattr(context, _STATE_LOADED_ATTR, True)


def _is_state_loaded(context: BrowserContext) -> bool:
    return getattr(context, _STATE_LOADED_ATTR, False)


def mark_state_loaded(context: BrowserContext) -> None:
    """context 创建时已带 storage_state 的话调用方打标记，避免重复注入"""
    _mark_state_loaded(context)


def _seed_local_storage(page: Page, origins: list) -> int:
    """把 state 文件里的 localStorage 写回页面（平台的 Authorization / refreshtoken 存在这里，不在 cookie 里）

    只靠 add_cookies 无法注入 localStorage，需要先打开一次对应 origin 再 evaluate 写入。
    """
    seeded = 0
    for origin in origins:
        items = [[i.get("name"), i.get("value")] for i in origin.get("localStorage", []) if i.get("name")]
        if not items:
            continue
        try:
            page.goto(f"{origin.get('origin')}/", wait_until="commit", timeout=30000)
            seeded += page.evaluate(
                "items => { let n = 0; for (const [k, v] of items) { localStorage.setItem(k, v); n++; } return n; }",
                items,
            )
        except Exception as e:
            logger.warning(f"注入 localStorage 失败，将重新登录: {e}")
            return 0
    if seeded:
        logger.info(f"已注入 localStorage 登录态 {seeded} 项")
    return seeded


def _apply_state_file(context: BrowserContext, state_file, page: Page = None) -> bool:
    """把 state 文件里的 cookie + localStorage 注入当前 context（context 创建时文件可能还不存在）"""
    if not state_file.exists():
        return False
    if _is_state_loaded(context):
        return True
    try:
        with open(state_file, "r", encoding="utf-8") as f:
            state = json.load(f)
        if state.get("cookies"):
            context.add_cookies(state["cookies"])
        if page is not None:
            _seed_local_storage(page, state.get("origins", []))
        _mark_state_loaded(context)
        logger.info(f"已加载登录态: {state_file.name}（{len(state.get('cookies', []))} cookies）")
        return True
    except Exception as e:
        logger.warning(f"加载登录态失败，将重新登录: {e}")
        return False


def _try_validate(page: Page, validate_selector: str, validate_timeout: int) -> bool:
    try:
        page.goto("/", wait_until="commit")
        page.wait_for_selector(validate_selector, timeout=validate_timeout)
        logger.info(f"登录态有效（{validate_selector}）: {page.url}")
        return True
    except Exception as e:
        logger.info(f"登录态无效或已过期: {type(e).__name__}: {e}")
        return False


def _save_state(context: BrowserContext, state_file) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    # 读者无需持锁，也不会读到写入一半的状态文件。
    with tempfile.NamedTemporaryFile(dir=state_file.parent, delete=False) as tmp:
        temp_path = Path(tmp.name)
    try:
        context.storage_state(path=str(temp_path))
        os.replace(temp_path, state_file)
    finally:
        temp_path.unlink(missing_ok=True)
    _mark_state_loaded(context)
    logger.info(f"登录态已保存: {state_file}")


def ensure_authenticated(
    page: Page,
    context: BrowserContext,
    login_fn,
    *,
    state_file,
    lock_file,
    validate_selector: str,
    validate_timeout: int = 15000,
    lock_timeout: int = 300,
) -> bool:
    """确保 context 处于登录态；返回 True 表示已有有效登录态，False 表示本次执行了登录"""
    has_state = _apply_state_file(context, state_file, page)
    if has_state and _try_validate(page, validate_selector, validate_timeout):
        return True

    lock_file.parent.mkdir(parents=True, exist_ok=True)
    lock = filelock.FileLock(str(lock_file), timeout=lock_timeout)
    with lock:
        # 等锁期间可能已被其他 worker 登录
        if (
            not has_state
            and _apply_state_file(context, state_file, page)
            and _try_validate(page, validate_selector, validate_timeout)
        ):
            return True

        logger.info("开始执行登录流程")
        login_fn()
        if not _try_validate(page, validate_selector, validate_timeout):
            raise RuntimeError(
                f"登录后未在 {validate_timeout}ms 内检测到 {validate_selector}，请检查账号或 validate_selector"
            )
        _save_state(context, state_file)
    return False
