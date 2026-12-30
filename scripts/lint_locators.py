#!/usr/bin/env python
"""定位器 / 等待规范检查（可在本地或 CI 直接运行，存在 ERROR 时退出码为 1）

用法：
    python scripts/lint_locators.py                 # 检查 pageobjects / testservices / testcases
    python scripts/lint_locators.py path/to/dir     # 检查指定目录

规则（对应 README「定位器与等待规范」）：
    E1 hashed-class   依赖前端构建哈希类名（如 u-button___PWPB-Zh8），前端重新构建即失效 → 优先 get_by_role / 文本 / data-test-id
    E2 time-sleep     pageobjects / testservices 中禁止 time.sleep（用 expect / wait_for 事件等待）
    E3 fixed-wait     wait_for_timeout(>500) 属于固定等待，慢机器不够快、快机器白等
    W1 nth            依赖位置索引 nth(N>0)，DOM 顺序变化即失效
    W2 hash-like      疑似哈希后缀类名（如 s-designer-foot_toggle_Utwjx），需人工确认
    W3 force-click    click(force=True) 会跳过可操作性检查，可能掩盖遮挡 / 不可见问题
    W4 tag-filter     locator("div"/"span"/"label"...).filter(has_text=...) 全页扫描标签再按文本过滤，慢且容易多匹配
    W5 nth-child      依赖列 / 位置序号 :nth-child(N)，DOM 顺序变化即失效
    W6 swallow        pageobjects 中 except Exception 后直接 return 默认值，可能把页面/定位异常当成业务结果
行尾加 `# lint: allow <rule>` 可豁免（多行语句写在语句首行或所在行均可），例如：
    time.sleep(poll_interval)  # lint: allow time-sleep —— 轮询接口状态
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIRS = ("pageobjects", "testservices", "testcases")
ALLOW_TAG = re.compile(r"#\s*lint:\s*allow\s+([a-z\-,s]+)")

RULES = {
    "hashed-class": ("E1", "error", "依赖前端构建哈希类名，重新构建即失效，请改用 role / 文本 / 稳定属性"),
    "time-sleep": (
        "E2",
        "error",
        "禁止 time.sleep 固定等待，请使用 expect(...).to_* / wait_for / wait_for_api_response",
    ),
    "fixed-wait": ("E3", "error", "wait_for_timeout 超过 500ms 属于固定等待，请改为事件等待"),
    "nth": ("W1", "warning", "依赖位置索引 nth(N)，DOM 顺序变化即失效，建议用 filter(has_text=...) 收窄"),
    "hash-like": ("W2", "warning", "疑似哈希后缀类名，请确认是否为稳定类名"),
    "force-click": ("W3", "warning", "click(force=True) 跳过可操作性检查，可能掩盖元素被遮挡 / 不可见的问题"),
    "tag-filter": (
        "W4",
        "warning",
        "全页扫描标签再 filter(has_text)，范围大且易多匹配；优先 get_by_role / get_by_text(exact=True) 或先锁定容器",
    ),
    "nth-child": ("W5", "warning", "依赖列 / 位置序号 :nth-child(N)，DOM 顺序变化即失效"),
    "swallow": (
        "W6",
        "warning",
        "except Exception 后直接返回默认值，可能把页面 / 定位异常当成业务结果；只捕获 PlaywrightTimeoutError",
    ),
}

CHECKS = [
    ("hashed-class", re.compile(r"___[A-Za-z0-9-]{6,}")),
    ("hash-like", re.compile(r"""_[A-Z][a-z0-9]{3,7}(?=['"\s\[\)])|_[A-Z][A-Za-z0-9]{3,7}-[A-Za-z0-9]{2,4}(?=['"])""")),
    ("time-sleep", re.compile(r"\btime\.sleep\(|(?<!\.)\bsleep\(")),
    ("fixed-wait", re.compile(r"wait_for_timeout\(\s*(\d+)")),
    ("nth", re.compile(r"\.nth\(\s*(\d+)")),
    ("force-click", re.compile(r"\.(?:click|dblclick|tap|hover|check|uncheck)\([^)]*force\s*=\s*True")),
    ("tag-filter", re.compile(r"""\.locator\(\s*["'](div|span|label|a|td|tr|ul|li|p|input)["']\s*\)\s*\.filter\(""")),
    ("nth-child", re.compile(r":nth-child\(\s*\d+\s*\)")),
]
SWALLOW = re.compile(r"except\s+Exception(\s+as\s+\w+)?\s*:")
DEFAULT_RETURN = re.compile(r"^\s*(return\s+(0|False|None|\"\"|\[\]|\{\})\b|pass\b)")
PAGEOBJECT_DIRS = ("pageobjects",)
THRESHOLD_FIXED_WAIT = 500
THRESHOLD_NTH = 0


def allowed_on(lines, idx):
    """本行或同一多行语句首行（最多向上看 3 行）标注的豁免规则集合"""
    for back in range(0, 4):
        j = idx - back
        if j < 0:
            break
        m = ALLOW_TAG.search(lines[j])
        if m:
            return {r.strip() for r in m.group(1).split(",")}
        if back and lines[j].rstrip().endswith(":"):
            break
    return set()


def check_file(path: Path):
    findings = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return findings
    for idx, line in enumerate(lines):
        code_only = line.split("#", 1)[0]
        allowed = allowed_on(lines, idx)
        for rule, pattern in CHECKS:
            m = pattern.search(code_only)
            if not m:
                continue
            if rule == "fixed-wait" and int(m.group(1)) <= THRESHOLD_FIXED_WAIT:
                continue
            if rule == "nth" and int(m.group(1)) <= THRESHOLD_NTH:
                continue
            if rule in allowed:
                continue
            code, level, msg = RULES[rule]
            findings.append(
                (level, f"{path.relative_to(ROOT)}:{idx + 1}: [{code} {rule}] {msg}  <-  {line.strip()[:90]}")
            )
        # W6 只针对 pageobjects：except Exception 紧跟 return 默认值 / pass
        if path.parts and path.parts[0] in PAGEOBJECT_DIRS and SWALLOW.search(code_only):
            nxt = lines[idx + 1] if idx + 1 < len(lines) else ""
            if "swallow" not in allowed_on(lines, idx) and (
                DEFAULT_RETURN.match(code_only.split(":", 1)[-1]) or DEFAULT_RETURN.match(nxt)
            ):
                code, level, msg = RULES["swallow"]
                findings.append(
                    (level, f"{path.relative_to(ROOT)}:{idx + 1}: [{code} swallow] {msg}  <-  {line.strip()[:90]}")
                )
    return findings


def main(argv):
    targets = [ROOT / d for d in (argv or DEFAULT_DIRS)]
    files = [p for t in targets for p in (t.rglob("*.py") if t.is_dir() else [t]) if p.exists()]
    findings = [f for p in sorted(files) for f in check_file(p)]
    errors = [f for f in findings if f[0] == "error"]
    warnings = [f for f in findings if f[0] == "warning"]
    for _, text in findings:
        print(text)
    print(f"\n检查 {len(files)} 个文件：{len(errors)} 个 ERROR，{len(warnings)} 个 WARNING")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
