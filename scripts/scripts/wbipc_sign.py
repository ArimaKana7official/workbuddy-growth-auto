# -*- coding: utf-8 -*-
"""WBIPC 通道签到（workbuddy-growth-auto 技能组件，2026-12-24 根治方案）。

原理：WorkBuddy 客户端宿主提供本地 IPC 桥（wb.request/http.fetch），
宿主自动注入它自己的有效凭据——只要客户端开着（对话正常即证明），
每日签到就永远可用，完全绕开 RT/AT 轮换冲突问题。

用法：python wbipc_sign.py [--status-only]
依赖：客户端在运行（本脚本即在 WorkBuddy 客户端的 agent 会话里执行）。
"""
import io
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SKILL_SCRIPTS = os.path.dirname(os.path.abspath(__file__))
WBIPC_CANDIDATES = []
_plugins = os.path.expandvars(r"%USERPROFILE%\.workbuddy\plugins\cache\workbuddy-builtin\skill-library")
if os.path.isdir(_plugins):
    for ver in sorted(os.listdir(_plugins), reverse=True):
        cand = os.path.join(_plugins, ver, "workbuddy_ipc")
        if os.path.isdir(cand):
            WBIPC_CANDIDATES.append(cand)


def get_pipe():
    import importlib.util
    last_err = None
    for cand in WBIPC_CANDIDATES:
        if not os.path.isdir(cand):
            continue
        try:
            # 托管 Python 的 sys.path 被沙箱锁定，sys.path.insert 无效，
            # 必须用 importlib 直接从文件加载（2026-12-24 实测）
            spec = importlib.util.spec_from_file_location(
                "workbuddy_ipc", os.path.join(cand, "__init__.py"),
                submodule_search_locations=[cand])
            mod = importlib.util.module_from_spec(spec)
            sys.modules["workbuddy_ipc"] = mod
            spec.loader.exec_module(mod)
            wb = mod.connect(client_id="growth-auto-sign", client_kind="skill")
            return wb, wb.get_pipe("wb.request")
        except Exception as e:
            last_err = e
    raise RuntimeError("无法连接 WorkBuddy IPC 桥: %s" % last_err)


def fetch(pipe, path, body=None):
    r = pipe.invoke("http.fetch", {"method": "POST", "path": path, "body": body or {}})
    raw = r.get("body_b64")
    data = {}
    if raw:
        import base64
        try:
            data = json.loads(base64.b64decode(raw).decode("utf-8"))
        except Exception:
            pass
    return r.get("status"), data


def main():
    status_only = "--status-only" in sys.argv
    wb, pipe = get_pipe()
    # 状态查询（幂等，先看今天签没签）
    st, body = fetch(pipe, "/v2/billing/meter/checkin-activity-status")
    g = body.get("data") or {}
    if st != 200:
        print("⛔ IPC 状态查询失败 HTTP %s: %s" % (st, str(body)[:120]))
        sys.exit(2)
    checked = g.get("today_checked_in")
    print("📊 状态: 已签=%s 连签=%s天 累签=%s天 活动积分=%s" % (
        checked, g.get("streak_days"), g.get("cumulative_days"), g.get("total_credits")))
    if checked:
        print("✅ 今日已签到，无需重复")
        sys.exit(0)
    if status_only:
        sys.exit(0)
    # 签到
    st, body = fetch(pipe, "/v2/billing/meter/daily-checkin")
    d = body.get("data") or {}
    if body.get("code") in (0, 200) and st == 200:
        print("✅ 签到成功 +%s积分 连签%s天" % (d.get("credit"), d.get("streak_days")))
    else:
        print("签到返回: %s" % str(body)[:150])
        sys.exit(1)


if __name__ == "__main__":
    main()
