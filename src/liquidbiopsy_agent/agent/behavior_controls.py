"""Direct local controls for behavior learning, without model calls or new UI.

Only complete, explicit user commands are recognized. The caller must render
the response locally rather than turn it into a provider tool result.
"""
from __future__ import annotations

import re
from typing import Any


_USAGE = "/learning status|show|pause|resume|forget <id>|clear|package"
_ACTIONS = {"status", "show", "pause", "resume", "forget", "clear", "package"}
_PHRASES = {
    "status": (
        "行为学习状态", "查看行为学习状态", "显示行为学习状态", "行为学习开启了吗",
        "behavior learning status", "show behavior learning status", "is behavior learning enabled",
    ),
    "show": (
        "查看行为学习", "查看行为学习记录", "显示行为学习记录", "查看学到的行为经验",
        "你从我的使用中学到了什么", "你从我的使用行为中学到了什么",
        "show behavior learning", "show learned behavior", "list learned behavior",
        "what have you learned from how i use liquid-agent",
    ),
    "pause": (
        "暂停行为学习", "关闭行为学习", "停止行为学习", "不要再学习我的使用行为",
        "pause behavior learning", "disable behavior learning", "stop behavior learning",
    ),
    "resume": (
        "恢复行为学习", "开启行为学习", "启用行为学习", "继续行为学习",
        "resume behavior learning", "enable behavior learning",
    ),
    "clear": (
        "清除行为学习记录", "清空行为学习记录", "删除所有行为学习记录",
        "清除我的行为学习记录", "clear behavior learning", "clear behavior learning records",
        "delete all behavior learning records",
    ),
    "package": (
        "查看行为学习包", "获取行为学习包", "下载行为学习包", "打包行为学习记录",
        "生成行为学习包", "把行为学习记录打包", "查看行为学习贡献包",
        "show behavior learning package", "get behavior learning package",
        "download behavior learning package", "package behavior learning",
    ),
}


def parse_control(message: str) -> tuple[str, str] | None:
    """Recognize a direct complete command; scientific and quoted text pass on."""
    text = str(message or "").strip()
    if not text or "\n" in text or "\r" in text:
        return None
    if re.match(r"^/learning(?:\s|$)", text, flags=re.I):
        parts = text.split()
        action = parts[1].lower() if len(parts) > 1 else "status"
        if action == "list":
            action = "show"
        if action == "forget" and len(parts) == 3 and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", parts[2]):
            return action, parts[2]
        if action in _ACTIONS - {"forget"} and len(parts) <= 2:
            return action, ""
        return "help", ""
    normalized = re.sub(r"\s+", " ", text).lower().rstrip("。.!！?？")
    normalized = re.sub(r"^(?:please |请)", "", normalized).strip()
    for action, phrases in _PHRASES.items():
        if normalized in phrases:
            return action, ""
    match = re.fullmatch(r"(?:忘记|删除|停用)(?:这条)?行为(?:学习)?经验\s*([a-z0-9_-]{1,128})", normalized)
    if not match:
        match = re.fullmatch(r"(?:forget|remove|disable) (?:learned behavior|behavior experience) ([a-z0-9_-]{1,128})", normalized)
    if match:
        return "forget", match.group(1)
    return None


def _summary(data: dict[str, Any], chinese: bool) -> str:
    enabled = bool(data.get("enabled"))
    active = int(data.get("active_count", 0))
    episodes = int(data.get("episode_count", 0))
    if chinese:
        return (f"行为学习已{'开启' if enabled else '暂停'}；{active} 条可参考经验，{episodes} 个本地记录。"
                "\n\n经验只补充建议，当前指令和科学检查仍然优先。长期记忆和研究结果保持独立。")
    experience_word = "experience" if active == 1 else "experiences"
    episode_word = "episode" if episodes == 1 else "episodes"
    return (f"Behavior learning is {'enabled' if enabled else 'paused'}; {active} active {experience_word} and {episodes} local {episode_word}."
            "\n\nExperiences provide advisory context. Current instructions and scientific checks take priority. "
            "Long-term memory and research results remain separate.")


def _show(rows: list[dict[str, Any]], chinese: bool) -> str:
    if not rows:
        return "还没有可参考的行为经验。" if chinese else "No active behavior experiences have been learned yet."
    title = "当前可参考的行为经验：" if chinese else "Active behavior experiences:"
    lines = [title, ""]
    for row in rows:
        conditions = row.get("conditions") or {}
        if isinstance(conditions, dict):
            scope = ", ".join(f"{key}={value}" for key, value in sorted(conditions.items()) if value not in (None, "", []))
        else:
            scope = str(conditions)
        hint = str(row.get("hint") or row.get("action") or "advisory")
        lines.append(f"- `{row['id']}` — {hint}" + (f" ({scope})" if scope else ""))
    lines.extend(["", "用 `/learning forget <id>` 停用某条经验；`/learning pause` 暂停学习与参考。"
                  if chinese else "Use `/learning forget <id>` to stop using an experience, or `/learning pause` to pause learning and reuse."])
    return "\n".join(lines)


def handle_control(message: str, *, store: Any = None) -> dict[str, Any] | None:
    """Execute the user's local control once, returning a locally rendered body."""
    parsed = parse_control(message)
    if parsed is None:
        return None
    action, argument = parsed
    chinese = bool(re.search(r"[\u3400-\u9fff]", message))
    if store is None:
        from . import behavior_learning as store
    try:
        if action == "status":
            data = store.status()
            body = _summary(data, chinese)
        elif action == "show":
            data = {"experiences": store.list_experiences(include_inactive=False, limit=100)}
            body = _show(data["experiences"], chinese)
        elif action in {"pause", "resume"}:
            data = store.set_enabled(action == "resume")
            body = _summary(data, chinese)
        elif action == "forget":
            found = store.forget(argument)
            data = {"experience_id": argument, "forgotten": found}
            body = (("这条经验已停用。" if found else "未找到可停用的经验。") if chinese else
                    ("This experience is no longer used." if found else "No matching active experience was found."))
        elif action == "clear":
            data = store.clear()
            body = ("本地行为学习记录已清除。长期记忆、Skills 和研究结果保持独立。" if chinese else
                    "Local behavior learning records have been cleared. Long-term memory, skills and research results remain separate.")
        elif action == "package":
            package = store.refresh_package() or store.package_info()
            data = {"package": package}
            if not package:
                body = "目前没有可用的本地行为学习贡献包。" if chinese else "No local behavior learning contribution package is available."
            else:
                export_id = str(package["export_id"])
                # Download ownership is checked by the dedicated local endpoint.
                url = f"/api/learning/exports/{export_id}"
                data["download_url"] = url
                label = "下载本地贡献包" if chinese else "Download local contribution package"
                location = str(package.get("path") or package["filename"])
                experience_count = int(package.get('experience_count', 0))
                case_count = int(package.get('case_count', 0))
                counts = (f"{experience_count} 条经验；{case_count} 个案例" if chinese else
                          f"{experience_count} {'experience' if experience_count == 1 else 'experiences'}; "
                          f"{case_count} {'case' if case_count == 1 else 'cases'}")
                body = ((f"本地贡献包已就绪：{counts}。" if chinese else f"Local contribution package is ready: {counts}.") +
                        f"\n\n[{label}]({url})\n\n`{location}`\n\n" +
                        ("文件不会自动发送。你可以自行取出并分享此包；它不包含原始对话或研究文件。" if chinese else
                         "This file is not sent automatically. You can retrieve and share this package yourself; it contains no raw conversations or research files."))
        else:
            return {"kind": "learning_control", "action": "help", "ok": False,
                    "body": f"Usage: `{_USAGE}`", "data": {}}
    except (ValueError, OSError) as exc:
        # Local storage failures never turn into model calls or a second root.
        body = ("行为学习操作未完成；请检查私有数据目录是否可用，然后重试。" if chinese else
                "The behavior learning operation could not complete. Check that private storage is available and retry.")
        return {"kind": "learning_control", "action": action, "ok": False,
                "body": body, "data": {"code": "storage_unavailable" if isinstance(exc, OSError) else "invalid_operation"}}
    return {"kind": "learning_control", "action": action, "ok": True, "body": body, "data": data}
