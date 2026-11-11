# -*- coding: utf-8 -*-
"""带凭据自愈的每日主流程 runner（workbuddy-growth-auto 技能组件）。

用法：
    python run_daily.py                     # 默认 --gap 2.0
    python run_daily.py --query             # 只读试跑（同样带自愈）
    python run_daily.py --daily-dir <路径>   # 指定 WorkBuddy-Daily 目录

流程：
    1. 运行 WorkBuddy-Daily/workbuddy_daily.py（透传全部参数）
    2. 检测输出中的凭据失效特征（401 / invalid_grant / refresh token is invalid）
    3. 失效则调用同目录 gen_tokens.py 从本机 WorkBuddy 客户端加密登录态
       重新提取令牌（token 不回显），然后重试主流程一次
    4. 重试仍失败 → 退出码 2，提示需人工登录客户端

说明：invalid_grant 意味着 refresh token 已被服务端吊销/过期，
任何接口侧手段都无法恢复，唯一途径是客户端重新登录后重新提取——
因此自愈只在「客户端仍在线、令牌库过期」的场景下有效。
"""
import io
import os
import subprocess
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
FAIL_SIGNATURES = (
    "invalid_grant",
    "refresh token is invalid",
    "Authorization Required",
    "401",
)


def find_daily_dir(cli_arg=None):
    if cli_arg:
        return os.path.abspath(cli_arg)
    candidates = [
        os.path.join(os.getcwd(), "WorkBuddy-Daily"),
        os.path.join(os.path.dirname(SCRIPT_DIR), "WorkBuddy-Daily"),
        os.path.abspath(os.path.join(SCRIPT_DIR, "..", "..", "..", "..", "WorkBuddy-Daily")),
    ]
    for p in candidates:
        if os.path.isfile(os.path.join(p, "workbuddy_daily.py")):
            return p
    return None


def run_main(daily_dir, extra_args):
    env = dict(os.environ, WB_DAILY_NO_REAL_DESKTOP="1", PYTHONIOENCODING="utf-8")
    cmd = [sys.executable, os.path.join(daily_dir, "workbuddy_daily.py")] + extra_args
    proc = subprocess.run(
        cmd, env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, out


def creds_expired(out):
    return any(sig in out for sig in FAIL_SIGNATURES)


def reextract_tokens(daily_dir):
    """从本机客户端登录态重新生成 wb_refresh_tokens.json。"""
    print("🔑 检测到凭据失效，尝试从本机客户端登录态重新提取令牌...")
    cmd = [sys.executable, os.path.join(SCRIPT_DIR, "gen_tokens.py"), daily_dir]
    proc = subprocess.run(
        cmd, capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    print(out.strip())
    return proc.returncode == 0 and "OK" in out


def main():
    args = sys.argv[1:]
    daily_dir = None
    if "--daily-dir" in args:
        i = args.index("--daily-dir")
        daily_dir = args[i + 1]
        del args[i:i + 2]
    daily_dir = find_daily_dir(daily_dir)
    if not daily_dir:
        print("未找到 WorkBuddy-Daily 目录，请先克隆或用 --daily-dir 指定")
        sys.exit(1)
    if not args:
        args = ["--gap", "2.0"]
    print("🚀 run_daily: 目录=%s 参数=%s" % (daily_dir, args))

    code, out = run_main(daily_dir, args)
    print(out)

    if code == 0 or not creds_expired(out):
        sys.exit(code if code == 0 else 1)

    # 凭据失效 → 重新提取 → 重试一次
    if not reextract_tokens(daily_dir):
        print("⛔ 自愈失败：无法从本机登录态提取新令牌"
              "（客户端可能未登录）。请打开 WorkBuddy 客户端登录后重试。")
        sys.exit(2)

    print("🔁 令牌已更新，重试主流程...")
    code, out = run_main(daily_dir, args)
    print(out)
    if code != 0 and creds_expired(out):
        print("⛔ 重试后凭据仍失效，请人工检查客户端登录状态。")
        sys.exit(2)
    sys.exit(code)


if __name__ == "__main__":
    main()
