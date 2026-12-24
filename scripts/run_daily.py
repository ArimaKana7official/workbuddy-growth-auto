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

try:  # Windows 控制台中文安全输出；reconfigure 不会关闭底层流（比重绑 stdout 安全）
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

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


def launch_client():
    """拉起 WorkBuddy 客户端（登录态失效后需要人工在客户端里重新登录）。"""
    exe_candidates = [
        r"C:\Program Files\WorkBuddy\WorkBuddy.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\WorkBuddy\WorkBuddy.exe"),
    ]
    exe = next((p for p in exe_candidates if os.path.isfile(p)), None)
    if not exe:
        print("（未找到 WorkBuddy.exe，请手动打开客户端）")
        return False
    try:
        subprocess.Popen([exe], close_fds=True)
        print("🚀 已拉起 WorkBuddy 客户端")
        return True
    except Exception as e:
        print("拉起客户端失败：", e)
        return False


def login_state_stale(days=7):
    """检测本机登录态文件是否长期未刷新（预警：长时间不开客户端会被服务端踢下线）。"""
    info = os.path.expandvars(
        r"%LOCALAPPDATA%\CodeBuddyExtension\Data\Public\auth\workbuddy-desktop.info")
    if not os.path.isfile(info):
        return None
    age = (os.path.getmtime(os.path.abspath(info)) - os.path.getmtime(info)) if False else (
        __import__("time").time() - os.path.getmtime(info))
    if age > days * 86400:
        return age / 86400.0
    return None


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
    stale = login_state_stale()
    if stale:
        print("⚠️ 预警：本机 WorkBuddy 登录态已 %.1f 天未刷新。"
              "长期不打开客户端会被服务端吊销 refresh token 导致自动任务全挂，"
              "建议每隔几天打开一次客户端。" % stale)
    # 第一道防线（2026-12-24 根治方案）：WBIPC 通道签到——宿主注入凭据，
    # 只要客户端开着就永远可用，不依赖 wb_refresh_tokens.json 的新鲜度。
    sign_script = os.path.join(SCRIPT_DIR, "wbipc_sign.py")
    if os.path.isfile(sign_script):
        try:
            proc = subprocess.run([sys.executable, sign_script],
                                  capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=180)
            print((proc.stdout or "") + (proc.stderr or ""))
        except Exception as e:
            print("WBIPC 预签到异常（忽略，继续旧通道）:", e)
    print("🚀 run_daily: 目录=%s 参数=%s" % (daily_dir, args))

    code, out = run_main(daily_dir, args)
    print(out)

    if code == 0 or not creds_expired(out):
        sys.exit(code if code == 0 else 1)

    # 凭据失效 → 重新提取 → 重试一次
    if not reextract_tokens(daily_dir):
        launch_client()
        print("⛔ 自愈失败：无法从本机登录态提取新令牌"
              "（客户端可能未登录）。已尝试拉起 WorkBuddy 客户端，"
              "请在其界面完成重新登录后重试。")
        sys.exit(2)

    print("🔁 令牌已更新，重试主流程...")
    code, out = run_main(daily_dir, args)
    print(out)
    if code != 0 and creds_expired(out):
        # 新提取的 RT 仍被吊销 → 本机登录态整体失效（客户端长期未打开被踢下线）
        # 重试已无意义，拉起客户端请求人工重新登录，并把死局原因写清楚
        launch_client()
        print("⛔ 重试后凭据仍失效（refresh token revoked）——本机客户端登录态已整体失效，"
              "通常是客户端长期未打开被服务端踢下线（本次事故：登录态 13 天未刷新）。"
              "已自动拉起 WorkBuddy 客户端，请在客户端里完成重新登录（短信/扫码），"
              "登录成功后重跑本脚本即可恢复；如有漏签可由补签机制补偿。")
        sys.exit(2)
    sys.exit(code)


if __name__ == "__main__":
    main()
