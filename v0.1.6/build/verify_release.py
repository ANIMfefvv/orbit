"""发布核对脚本：确认一个版本真的「发齐了」。

检查内容：
  1. 版本目录 vX.Y.Z/ 存在，config.VERSION 与之一致
  2. README / 官网 / CHANGELOG / KNOWN_ISSUES / CI workflow 都指向当前版本
  3. git：tag 存在并指向当前提交，已推送到 origin（联网时）
  4. GitHub Actions：该 tag 的 workflow run 成功（联网时）
  5. GitHub Release：挂在 tag 上，且 4 个平台资产齐全（联网时）

用法：
  python build/verify_release.py                 # 版本取 orbit/core/config.py 的 VERSION
  python build/verify_release.py --offline       # 只查本地：目录、版本一致性、git tag
  python build/verify_release.py --tag v0.1.6 --json
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent  # vX.Y.Z/build
VERSION_DIR = HERE.parent
REPO_ROOT = VERSION_DIR.parent
sys.path.insert(0, str(VERSION_DIR))

from orbit.core import config  # noqa: E402

USER_AGENT = f"Orbit-Release-Verifier/{config.VERSION}"


def _ver_tuple(tag: str) -> str:
    return tag[1:] if tag.startswith("v") else tag


# ── 单项检查 ──
def check_version_dir(tag: str) -> tuple[bool, str]:
    want = _ver_tuple(tag)
    problems = []
    if VERSION_DIR.name != tag:
        problems.append(f"脚本所在版本目录是 {VERSION_DIR.name}，不是 {tag}")
    if config.VERSION != want:
        problems.append(f"config.VERSION={config.VERSION}，应为 {want}")
    if problems:
        return False, "；".join(problems)
    return True, f"{tag}/ 存在，config.VERSION={config.VERSION}"


def check_doc_consistency(tag: str) -> tuple[bool, list[str]]:
    """README / 官网 / CHANGELOG / KNOWN_ISSUES / CI 是否全部指向当前版本。"""
    ver = _ver_tuple(tag)
    problems: list[str] = []

    def read(rel: str) -> str:
        p = REPO_ROOT / rel
        if not p.exists():
            problems.append(f"缺少文件 {rel}")
            return ""
        return p.read_text(encoding="utf-8", errors="replace")

    for rel in ("README.md", "README.en.md", "docs/index.html", "docs/download.html", "docs/docs.html", "docs/changelog.html"):
        text = read(rel)
        if text and ver not in text:
            problems.append(f"{rel} 未提到版本 {ver}")

    changelog = read("CHANGELOG.md")
    if changelog and f"## [{ver}]" not in changelog:
        problems.append(f"CHANGELOG.md 缺少 `## [{ver}]` 段落")

    issues = read("KNOWN_ISSUES.md")
    if issues and ver not in issues:
        problems.append(f"KNOWN_ISSUES.md 未更新到 {ver}")

    wf = read(".github/workflows/build.yml")
    if wf:
        if f"working-directory: {tag}" not in wf:
            problems.append(f"build.yml 未使用 working-directory: {tag}")
        # 每个 job 都要有 timeout-minutes（防某个平台打包卡死 15 分钟拖垮整个发布）
        if wf.count("timeout-minutes:") < 4:
            problems.append("build.yml 的 job 缺少 timeout-minutes 兜底")
        # CI 里不能再引用旧版本目录 / 旧版本产物名
        stale = sorted({m for m in re.findall(r"v\d+\.\d+\.\d+", wf) if m != tag})
        if stale:
            problems.append("build.yml 仍引用旧版本号：" + "、".join(stale))
    if problems:
        return False, problems
    return True, [f"README/官网/CHANGELOG/KNOWN_ISSUES/CI 均为 {ver}"]


def _git(*args: str, timeout: float = 20.0) -> tuple[int, str, str]:
    try:
        r = subprocess.run(["git", *args], cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=timeout, errors="replace")
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except Exception as exc:
        return 127, "", str(exc)


def check_git_tag(tag: str) -> tuple[bool, str]:
    rc, out, _ = _git("tag", "-l", tag)
    if rc != 0 or out.strip() != tag:
        return False, f"本地没有 tag {tag}"
    rc2, sha, _ = _git("rev-list", "-n", "1", f"refs/tags/{tag}")
    if rc2 != 0 or not sha:
        return False, f"无法解析 tag {tag} 的提交"
    rc3, _head, _ = _git("merge-base", "--is-ancestor", sha, "HEAD")
    on_main = rc3 == 0
    rc4, head, _ = _git("rev-parse", "HEAD")
    extra = "（tag 即 HEAD）" if head.startswith(sha) else ("（tag 在 main 历史中）" if on_main else "（注意：tag 不在当前分支历史中）")
    return True, f"tag {tag} → {sha[:7]}{extra}"


def _http_json(url: str, timeout: float = 25.0):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _repo_slug() -> str:
    url = str(getattr(config, "REPO_URL", "")).rstrip("/")
    parts = url.split("github.com/")
    return parts[1] if len(parts) == 2 else "ANIMfefvv/orbit"


def check_remote_tag(tag: str) -> tuple[bool, str]:
    rc, out, err = _git("ls-remote", "--tags", "origin", f"refs/tags/{tag}", timeout=45.0)
    if rc != 0:
        return False, f"git ls-remote 失败：{err[:120]}"
    return (bool(out.strip()), "远程 origin 已有该 tag" if out.strip() else f"远程 origin 还没有 tag {tag}（未推送）")


def check_actions(tag: str) -> tuple[bool, str]:
    slug = _repo_slug()
    rc, sha, _ = _git("rev-list", "-n", "1", f"refs/tags/{tag}")
    try:
        data = _http_json(f"https://api.github.com/repos/{slug}/actions/runs?event=push&per_page=30")
    except Exception as exc:
        return False, f"查询 GitHub Actions 失败：{exc}"
    runs = [r for r in data.get("workflow_runs", []) if r.get("head_branch") == tag]
    if not runs:  # 兜底：按提交 SHA 找（tag run 已被清理时）
        runs = [r for r in data.get("workflow_runs", []) if r.get("head_sha") == sha]
    if not runs:
        return False, f"GitHub Actions 没有 tag {tag}（{sha[:7]}）触发的 run"
    runs.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    r = runs[0]
    status, concl = r.get("status"), r.get("conclusion")
    if status != "completed":
        return False, f"最新 run #{r.get('run_number')} 仍在进行（status={status}）"
    if concl != "success":
        return False, f"最新 run #{r.get('run_number')} 结论={concl}（{r.get('html_url')}）"
    return True, f"run #{r.get('run_number')} 成功（{r.get('html_url')}）"


def _asset_ok(name: str, ver: str) -> str:
    n = name.lower()
    if n.startswith("orbit-setup-") and n.endswith(".exe") and ver in n:
        return "windows-installer"
    if "portable" in n and n.endswith(".zip") and ver in n:
        return "windows-portable"
    if "macos" in n and n.endswith(".zip") and ver in n:
        return "macos"
    if "linux" in n and (n.endswith(".tar.gz") or n.endswith(".zip")) and ver in n:
        return "linux"
    return ""


def check_release(tag: str) -> tuple[bool, str]:
    slug = _repo_slug()
    ver = _ver_tuple(tag)
    try:
        rel = _http_json(f"https://api.github.com/repos/{slug}/releases/tags/{tag}")
    except Exception as exc:
        return False, f"查询 Release 失败（可能还没发布）：{exc}"
    assets = rel.get("assets") or []
    found: dict[str, str] = {}
    for a in assets:
        kind = _asset_ok(str(a.get("name") or ""), ver)
        if kind:
            found[kind] = str(a.get("name"))
    want = ["windows-installer", "windows-portable", "macos", "linux"]
    missing = [w for w in want if w not in found]
    if missing:
        return False, f"Release 资产不全，缺：{', '.join(missing)}；现有：{', '.join(a.get('name', '?') for a in assets)}"
    if rel.get("draft"):
        return False, "Release 还是草稿状态"
    parts = "；".join(f"{k}→{found[k]}" for k in want)
    return True, f"Release 已发布，4 个资产齐全：{parts}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="verify-release", description="Orbit 轨道 · 发布核对")
    ap.add_argument("--tag", default=f"v{config.VERSION}", help="要核对的 tag（默认 v+当前版本号）")
    ap.add_argument("--offline", action="store_true", help="只做本地检查（目录 / 版本一致性 / 本地 git tag）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)
    tag = args.tag
    results: list[tuple[str, str, bool, bool, str]] = []  # (key, label, ok, skipped, detail)

    ok, detail = check_version_dir(tag)
    results.append(("version_dir", "版本目录与 config.VERSION", ok, False, detail))

    ok, details = check_doc_consistency(tag)
    results.append(("docs", "文档 / 官网 / CI 版本一致性", ok, False, "；".join(details)))

    ok, detail = check_git_tag(tag)
    results.append(("git_tag", "本地 git tag", ok, False, detail))

    if args.offline:
        results.append(("remote_tag", "远程 tag", True, True, "离线模式跳过"))
        results.append(("actions", "GitHub Actions", True, True, "离线模式跳过"))
        results.append(("release", "GitHub Release 资产", True, True, "离线模式跳过"))
    else:
        ok, detail = check_remote_tag(tag)
        results.append(("remote_tag", "远程 tag", ok, False, detail))
        ok, detail = check_actions(tag)
        results.append(("actions", "GitHub Actions", ok, False, detail))
        ok, detail = check_release(tag)
        results.append(("release", "GitHub Release 资产", ok, False, detail))

    failed = [r for r in results if not r[2] and not r[3]]
    if args.json:
        print(
            json.dumps(
                {
                    "tag": tag,
                    "ok": not failed,
                    "checks": [{"key": k, "label": lb, "ok": ok, "skipped": sk, "detail": d} for k, lb, ok, sk, d in results],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"Orbit 轨道 发布核对 · {tag}")
        for _k, label, ok, skipped, detail in results:
            mark = "SKIP" if skipped else ("PASS" if ok else "FAIL")
            print(f"[{mark}] {label}" + (f" — {detail}" if detail else ""))
        print(f"===== {'全部通过' if not failed else f'{len(failed)} 项未通过'} =====")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())