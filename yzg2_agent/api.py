# -*- coding: utf-8 -*-
"""P7 HTTP 服务 —— M0 骨架（SSE 对话 / 名册 / 状态 / 拟动作 / 静态资产）

架构定位
--------
api 只做**协议转换与流式编排**，不碰 LLM 逻辑——runtime 是唯一大脑。
这是架构测试（M0）的交付物，与 plans/2026-10-14-vue3-pixijs-agent-frontend.md §5 对齐。

SSE 事件（与修订文档 §6 一致）
------------------------------
    start    立绘入场（角色解析结果：名号/模板/姓名）
    scene    场景切换（前端按 scene 键换背景）
    tool     查证状态（M0 为事后回放：真实流式需 llm.py 支持 stream，后补）
    delta    台词逐块（按句切分 + 节流延迟，参数 YZG2_API_DELTA_MS）
    guard    输出被守卫改写（名字旗标角「核」印）
    actions  拟动作暂存（奏折卷轴；已剥掉 runtime 附在文末的旧版后缀）
    refused  生命周期短路（亡故/离场/查无此人/空缺）
    done     收尾（meta：token/耗时/工具调用）

边界处理
--------
- 同 role 串行：per-role threading.Lock，防多轮交叉写 history（修订文档 §8 风险表）
- Agent 按 (session_id, role) 缓存，保多轮上下文
- 回复文本剥离 runtime 里写死的 world_write.html 后缀（前端自渲染奏折卡片）

用法
----
    # 真实 API
    py -m yzg2_agent.api --port 8641
    # 离线 Mock（架构测试/前端联调）
    set YZG2_API_MOCK=1
    py -m yzg2_agent.api --port 8641
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import re
import sys
import threading
import time
import uuid
import urllib.parse
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.environ.get("YZG2_ROOT") or os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from yzg2_agent import Agent, MockLLM, make_llm   # noqa: E402
from yzg2_agent import perception                  # noqa: E402
from yzg2_agent import llm_config                   # noqa: E402

# 游戏内设置优先于启动环境；无本机配置时沿用原环境变量。
llm_config.load_and_apply()

# ------------------------------------------------------------
# 配置
# ------------------------------------------------------------

MOCK_MODE = os.environ.get("YZG2_API_MOCK") in ("1", "true", "True")
DELTA_MS = int(os.environ.get("YZG2_API_DELTA_MS", "12"))   # 台词节流延迟
_DATA_ROOT = os.environ.get("YZG2_DATA_ROOT") or _ROOT
_WEB_ASSETS = os.path.join(_ROOT, "web", "public", "assets")
if not os.path.isdir(_WEB_ASSETS):
    _WEB_ASSETS = os.path.join(_ROOT, "web", "dist", "assets")
ASSET_ROOTS = [
    _WEB_ASSETS,
    os.path.join(_DATA_ROOT, "mirror", "game", "resource", "assets"),
]
MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
        ".webp": "image/webp",          # 抠底立绘压缩版（tools/shrink_portraits.py）
        ".mp3": "audio/mpeg", ".json": "application/json"}

# 开场白：MockLLM(reply=None) 走规则化回复，无需池


def _make_llm():
    if MOCK_MODE:
        return MockLLM(reply=None)   # 规则化回复
    return make_llm()                # 按环境自动选：gateway / direct / rule（含降级）


def _llm_mode(ag) -> str:
    """当前实际生效的模型通道（前端可据此显示「降级中」）。"""
    llm = getattr(ag, "llm", None)
    m = getattr(llm, "mode", None)
    if isinstance(m, str):
        return m
    if llm is None:
        return "?"
    return type(llm).__name__


def _llm_health() -> dict:
    """汇总所有在用 Agent 的降级状态。

    为什么需要：每个 Agent 各自持一个 FallbackLLM，上游 503 时它们各自静默
    切到 RuleLLM，`/api/health` 却仍报 `mock:false`，从外部完全看不出
    「真模型其实没跑」。实测踩过：以为在测真模型，其实回的全是模板话。
    采信任何「真模型实测」之前，先确认这里的 degraded 为 false。
    """
    with _agents_lock:
        agents = list(_agents.values())
    degraded, reasons, total_fb = [], [], 0
    for ag in agents:
        llm = getattr(ag, "llm", None)
        st = None
        if hasattr(llm, "status"):
            try:
                st = llm.status()
            except Exception:
                st = None
        if st:
            total_fb += int(st.get("fallback_count") or 0)
            if st.get("degraded"):
                degraded.append({"role": getattr(ag, "role_id", "?"),
                                 "reason": st.get("reason")})
                if st.get("reason"):
                    reasons.append(st["reason"])
    return {
        "agents": len(agents),
        "degraded": bool(degraded),
        "degraded_agents": degraded[:5],
        "reason": reasons[0] if reasons else "",
        "fallback_count": total_fb,
    }


# ------------------------------------------------------------
# Agent 会话缓存 + per-role 串行锁
# ------------------------------------------------------------

_agents: dict = {}
_agents_lock = threading.Lock()
_role_locks: dict = {}
_role_locks_lock = threading.Lock()


def _role_lock(role_key: str) -> threading.Lock:
    with _role_locks_lock:
        lk = _role_locks.get(role_key)
        if lk is None:
            lk = threading.Lock()
            _role_locks[role_key] = lk
        return lk


def _agent_key(role_id, session_id: str) -> tuple:
    import actions
    deep, src = _deep_state()
    role = actions.canonical_agent(role_id, deep)
    from yzg2_agent.history_store import _dynasty
    # rev 每次落档都会变；会话按档位隔离，正常推进仍保留同一人物的上下文。
    source = re.sub(r"@rev\d+$", "", str(src))
    return (source, _dynasty(deep), session_id or "default", role)


def _get_agent(role_id, session_id: str) -> Agent:
    key = _agent_key(role_id, session_id)
    with _agents_lock:
        ag = _agents.get(key)
        if ag is None:
            ag = Agent(key[-1], _make_llm())
            _agents[key] = ag
        return ag


def _drop_agent(role_id, session_id: str) -> None:
    key = _agent_key(role_id, session_id)
    with _agents_lock:
        _agents.pop(key, None)


def _refresh_runtime_llms() -> int:
    """热替换通道但保留人物记忆与多轮上下文，新建会话也读新配置。"""
    with _agents_lock:
        for agent in _agents.values():
            # 每个 Agent 有独立降级计数，不能共享同一个 FallbackLLM。
            agent.llm = _make_llm()
        return len(_agents)


# ------------------------------------------------------------
# 文本清理：剥掉 runtime 写死的旧版 UI 后缀
# ------------------------------------------------------------

_LEGACY_STAGED = re.compile(
    r"\n?（已拟动作暂存，待陛下御笔：[^\n）]*）\s*$")
_LEGACY_REJECT = re.compile(
    r"\n?（驳回：[^\n]*?）\s*$")


def _clean_reply(text: str) -> tuple[str, list]:
    """剥掉旧版后缀；返回 (正文, rejected_lines)。"""
    rejected = []
    while True:
        m = _LEGACY_REJECT.search(text)
        if not m:
            break
        rejected.append(m.group(0).strip("（）\n "))
        text = text[:m.start()].rstrip()
    m = _LEGACY_STAGED.search(text)
    if m:
        text = text[:m.start()].rstrip()
    return text, rejected


def _split_deltas(text: str) -> list[str]:
    """按句切分台词块（打字机的最小单位）。"""
    parts = re.split(r"(?<=[。！？；：\n])", text or "")
    return [p for p in parts if p]


# ------------------------------------------------------------
# SSE 事件构造
# ------------------------------------------------------------

def _sse(payload: dict) -> bytes:
    return ("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"
            ).encode("utf-8")


# ------------------------------------------------------------
# 数据访问
# ------------------------------------------------------------

def _deep_state():
    import make_brief
    deep, source = make_brief.deep_state()
    return (deep or {}), source


def _city_economy() -> dict:
    """京城市集面板的国库、货仓与驿馆冷却只读状态。"""
    deep, source = _deep_state()
    uim = deep.get("UserInfoManager") or {}
    import actions
    from core.role_state import is_present

    inventory = actions._caimai_inventory(deep)
    inn = actions._yiguan_status(deep)
    followers = uim.get("suicong") if isinstance(uim, dict) else []
    if isinstance(followers, dict):
        followers = list(followers.values())
    visitors = []
    for row in followers if isinstance(followers, list) else []:
        state = row.get("state") if isinstance(row, dict) else None
        if isinstance(state, str):
            state = state.strip()
        if (not isinstance(row, dict) or row.get("type") != 8
                or row.get("from") != 42 or state in (7, 11, "7", "11")
                or not is_present(row)):
            continue
        visitors.append({"id": row.get("id"), "name": row.get("name"),
                         "sex": row.get("sex"), "icon": _icon_url(_visitor_icon(row)),
                         "culture": row.get("wenhua"), "intro": row.get("jianjie") or ""})
    return {"ok": True, "source": source,
            "money": uim.get("money"), "warehouse": inventory,
            "inn": inn, "visitors": visitors}


def _icon_url(icon: str | None) -> str | None:
    """存档 icon 字段 → /assets URL。

    存档里 icon 的脏形态五花八门（实测 6 类）：
      resource/assets/role/2019suiji//1874.jpg   ← 双斜杠
      /assets/role/xin_rencai0/2019mc/2686.jpg   ← 丢了 resource 前缀
      source/assets/role/xin_rencai0/2019mc/1454.jpg  ← source 误写
      urce/assets/role/...                        ← 前 6 字符被截
      e/assets/role/...  /  ts/role/...           ← 左截断
      2022xianqin/67.jpg                          ← 无前缀裸相对路径
    处理：切出 "assets/role/..." 之后的部分，统一拼成 /assets/role/...
    """
    if not icon:
        return None
    p = re.sub(r"/+", "/", str(icon).replace("\\", "/"))
    # 取 role/ 之后的稳定片段；role 之前无论怎么脏都丢掉
    m = re.search(r"(?:^|/)role/(.+)$", p)
    if m:
        return "/assets/role/" + m.group(1).lstrip("/")
    # 兜底：老的 resource/assets/ 剥法
    p = p.replace("resource/assets/", "")
    if re.fullmatch(r"[A-Za-z0-9_]+/\d+\.(?:jpg|png|webp)", p):
        return "/assets/role/" + p
    return "/assets/" + p.lstrip("/")


def _asset_url_exists(url: str | None) -> bool:
    """Whether an /assets URL maps to a real file in a configured asset root."""
    if not isinstance(url, str) or not url.startswith("/assets/"):
        return False
    rel = url[len("/assets/"):]
    return any(os.path.isfile(os.path.join(root, rel)) for root in ASSET_ROOTS)


def _visitor_icon(row: dict) -> str | None:
    """Keep usable legacy icons and repair missing foreign visitor portraits."""
    icon = row.get("icon")
    if _asset_url_exists(_icon_url(icon)):
        return icon
    import rolegen
    fallback = rolegen.cultural_portrait_icon(row.get("wenhua"), row.get("sex"))
    return fallback or icon


def _scene_bg_url(path: str | None) -> str | None:
    """宫内背景按实际文件解析；原档常见的 jpg 路径可能对应 png 素材。"""
    url = _icon_url(path)
    if not url or not url.startswith("/assets/"):
        return url
    rel = url[len("/assets/"):]
    for root in ASSET_ROOTS:
        if os.path.isfile(os.path.join(root, rel)):
            return url
    stem, ext = os.path.splitext(rel)
    if ext.lower() in (".jpg", ".jpeg"):
        for alt in (".png", ".webp"):
            candidate = stem + alt
            if any(os.path.isfile(os.path.join(root, candidate)) for root in ASSET_ROOTS):
                return "/assets/" + candidate
    return url


def _prison_state(deep: dict) -> dict:
    """衙门天牢只读快照：待审/在押、已正法、罪名表与可下狱人物。

    原版 `showDaLaoFanRen()` 显示 `type=FAN_REN && state=NORMAL(0)` 的自动收押犯；
    御旨下狱走 `ON_PRISON(10)`。两者都须进入本页可审理，否则月结生成的犯人
    会占满牢位却无法处置。
    """
    import actions as _act

    uim = (deep or {}).get("UserInfoManager") or {}
    dm = ((deep or {}).get("roleManagr") or {}).get("dataMap") or []
    huihe = _act._num(uim.get("huihe"))
    rows, dead = [], []
    for r in dm:
        if not isinstance(r, dict) or r.get("type") != _act.ROLE_TYPE_FAN_REN:
            continue
        z = r.get("zuolao_data") or {}
        stay = z.get("stayTime")
        item = {
            "id": r.get("id"), "name": r.get("name"), "age": r.get("age"),
            "state": r.get("state"),
            "crime": z.get("crimeName") or "",
            "crime_id": z.get("type"),
            "stay": stay,
            "left": (int(stay) - int(huihe)) if isinstance(stay, (int, float)) else None,
            "zhiwu": r.get("zhiwu") or "",
            "zhongcheng": r.get("zhongcheng"),
            "yexin": r.get("yexin"),
            "icon": _icon_url(r.get("icon")),
        }
        if r.get("state") == _act.ROLE_STATE_ON_DIE_PRISON:
            dead.append(item)
        elif r.get("state") in (_act.ROLE_STATE_NORMAL, _act.ROLE_STATE_ON_PRISON):
            rows.append(item)
    cand = [{"id": r.get("id"), "name": r.get("name"),
             "zhiwu": r.get("zhiwu") or "", "zhongcheng": r.get("zhongcheng")}
            for r in dm
            if isinstance(r, dict) and r.get("name")
            and r.get("type") not in (_act.ROLE_TYPE_FAN_REN,)
            and r.get("state") in (0, None)]
    return {
        "huihe": huihe,
        "prisoners": rows,
        "executed": dead,
        "crimes": _act._crime_table(),
        "max": _act.FANREN_MAX,
        "candidates": sorted(cand, key=lambda x: (not bool(x.get("zhiwu")), x.get("name") or "")),
    }


def _diplomacy_snapshot(deep: dict) -> list[dict]:
    """宣政殿外藩列表：按国家台账的真实国家 ID 槽位回显双边关系。"""
    import actions as _act

    rows = []
    for country in (deep or {}).get("shiLiMap") or []:
        if not isinstance(country, dict) or not country.get("name"):
            continue
        relation, favor = _act._diplomacy_relation_pair(deep, country)
        trade = country.get("maoyi")
        rows.append({
            "id": country.get("id"), "name": country.get("name"),
            "diyi": country.get("_diyi"), "waijiao": country.get("waijiao"),
            "touxiang": country.get("touxiang"), "suoyao": country.get("suoyao"),
            "suoYaoNum": country.get("suoYaoNum"),
            "relation": relation, "favor": favor,
            "maoyi_count": len(trade) if isinstance(trade, list) else 0,
            "jundui": country.get("_jundui"),
            "effect_power": country.get("effect_power"),
        })
    return rows


def _roster(q: str = "", page: int = 1, size: int = 20,
            role_types: "set[int] | None" = None) -> dict:
    deep, _src = _deep_state()
    dm = ((deep or {}).get("roleManagr") or {}).get("dataMap") or []
    uim = (deep or {}).get("UserInfoManager") or (deep or {}).get("InfoManager") or {}
    followers = uim.get("suicong") if isinstance(uim, dict) else []
    if isinstance(followers, dict):
        followers = list(followers.values())
    if isinstance(followers, list):
        dm = list(dm) + followers
    rows = [r for r in dm if isinstance(r, dict) and r.get("name")]
    if role_types is not None:
        rows = [r for r in rows if r.get("type") in role_types]
    if q:
        rows = [r for r in rows if q in str(r.get("name"))]
    total = len(rows)
    start = max(0, (page - 1) * size)
    items = [{
        "id": r.get("id"),
        "name": r.get("name"),
        "guanzhi": r.get("guanzhi") or "",
        "zhiwu": r.get("zhiwu") or "",
        "origin": r.get("from"),
        "zhongcheng": r.get("zhongcheng"),
        "yexin": r.get("yexin"),
        "type": r.get("type"),
        "icon": _icon_url(r.get("icon")),
    } for r in rows[start:start + size]]
    return {"total": total, "page": page, "size": size, "rows": items}


# 无官职的固定人设位 → 立绘（`agents.py` 里 官职=None 的那些）。
# 起居注史官在原版 70 个官职里**没有**对应项（实测 cd_positions__guanzhi 无
# 「起居/史官」字样），所以它不可能绑定任职者，只能给一张固定立绘。
#
# ⚠ 曾经是 `2019mc/1071.jpg` —— 那张是平涂简笔、白底，与另四位阁臣的
#   写实油画立绘完全不是一套（用户反馈"史官明显跟其他人不是一个模板"）。
#   已用 tools/gen_all_scenes.py 按同一画风重生成（3:4 立绘）。
# ⚠ 2026-11-15 二次修正：重生成的那张是**半身胸像**（头肩特写），贴进以
#   全身站姿排布的朝堂五席后会变成一颗放大的人头（用户反馈"明显和其他人不同"）。
#   内置生图未配置、iLab 工作台未运行，故按「同批次存量立绘」统一：
#   tools/unify_shiguan.py 取 gen_cut/12.webp（魏华楠·持折册·冷调棚拍油画）
#   覆写 gen_cut/shiguan.png，原胸像留在 gen_cut/shiguan_bust_v0.png，
#   `py tools/unify_shiguan.py --revert` 可回滚。
FIXED_PORTRAITS = {
    "shiguan": "/assets/gen_cut/shiguan.png",
}


def _office_title(holder: dict) -> str | None:
    """存档角色行 → 名字旗标用的职名。

    `guanzhi` 是 OFFICER_GUAN_ZHI 数值码（李善长 = 13），不是职名；
    必须按 (职类 type, 官职 guanzhi) 二元组查 offices_index 才得到「丞相」。
    查名失败（赋闲/散职/脏值）才退回差遣 `zhiwu`。
    """
    from yzg2_agent import persona as _p
    gz = holder.get("guanzhi")
    if gz:
        try:
            name, _ = _p.office_name(holder.get("type"), gz)
        except Exception:
            name = ""
        if name and name != "赋闲":
            return name
    return holder.get("zhiwu") or None


def _candidate_title(deep, holder):
    import harem
    return "待选秀女" if harem.candidate_status(deep, holder) == "pending" else "储秀美人"


def _role_card(role_id) -> dict:
    from yzg2_agent import persona as _p, bio as _b
    import harem
    deep, _ = _deep_state()
    # 职位代号（chancellor/bingbu/taijian/...）先走 agents.AGENTS → 在位者 holder；
    # 这是召对页 /chat/bingbu 的入口，persona.resolve 只认 role:/name:/数字，不认职位代号。
    try:
        import agents as _agents
    except Exception:
        _agents = None
    if _agents is not None and str(role_id) in _agents.AGENTS:
        aid = str(role_id)
        holder = None
        try:
            holder = _agents.holder_of(deep, _agents.office_of(aid),
                                       _agents.role_type_of(aid))
        except Exception:
            holder = None
        if not holder:
            spec = _agents.AGENTS[aid]
            # 固定人设位（官职=None，如 shiguan）不是「空缺」，它有固定立绘与人设
            if not _agents.office_of(aid):
                return {"key": aid, "role_name": spec.get("名号"),
                        "id": None, "template": None, "alive": True,
                        "vacant": False, "bio": None,
                        "portrait": FIXED_PORTRAITS.get(aid),
                        "icon": FIXED_PORTRAITS.get(aid), "fixed": True,
                        "type": None, "scene": "study"}
            return {"key": aid, "role_name": spec.get("名号"),
                    "id": None, "template": None, "alive": False,
                    "vacant": True, "bio": None, "portrait": None, "icon": None}
        card = _b.bio_card(holder)
        icon = _icon_url(holder.get("icon"))
        return {"key": aid, "role_name": holder.get("name") or _agents.AGENTS[aid].get("名号"),
                "id": holder.get("id"), "office": _agents.AGENTS[aid].get("名号"),
                "template": None, "alive": True, "bio": card,
                "profile": _role_profile(holder),
                "portrait": icon, "icon": icon,
                "type": holder.get("type"), "scene": "study"}
    try:
        per = _p.resolve(role_id)
    except SystemExit:
        return {"error": "查无此人"}
    holder = per.find_holder(deep)
    card = _b.bio_card(holder) if holder else None
    icon = _icon_url(holder.get("icon")) if holder else None
    rtype = (holder or {}).get("type")
    scene = "chuxiu" if rtype == 10 else "harem" if rtype in (2, 4, 7) else "city_gate" if rtype == 8 else "study"
    title = _office_title(holder) if holder else None
    if rtype in (2, 4):
        title = _weifen_name(holder.get("weifen"))
    if rtype == 10:
        title = _candidate_title(deep, holder)
    elif rtype == 8:
        title = "驿馆来客" if holder and holder.get("from") == 42 else "随从"
    return {"key": per.key, "role_name": per.role_name, "title": title,
            "id": (holder or {}).get("id"),
            "template": getattr(per, "模板", None),
            "alive": holder is not None,
            "bio": card,
            "profile": _role_profile(holder) if holder else None,
            "impression": harem.selection_impression(deep, holder) if holder else {},
            "visits": harem.selection_record(deep, holder).get("visits", 0) if holder else 0,
            "type": rtype, "origin": (holder or {}).get("from"), "scene": scene,
            "portrait": icon,          # 存量原生立绘（自产图由前端候选链优先）
            "icon": icon}              # 名册小像（同源，前端按需裁切）


def _role_profile(holder: dict) -> dict:
    """召对面板用的结构化人设：性格/家世/属性/君臣关系/处境，全部读存档原始字段。"""
    from yzg2_agent import bio as _b
    if not isinstance(holder, dict):
        return {}
    p: dict = {}
    xn, xt = _b.xingge_name(holder), _b.xingge_type(holder)
    if xn:
        p["xingge"] = xn + (f"（{xt}）" if xt else "")
    fam = _b.family_name(holder)
    if fam:
        p["family"] = fam + (f"·{_b.family_tier(holder)}" if _b.family_tier(holder) else "")
    if holder.get("age") is not None:
        p["age"] = holder.get("age")
    if holder.get("guanzhi_name") and holder.get("guanzhi_name") != "赋闲":
        p["office"] = holder.get("guanzhi_name")
    attrs = _b.attrs_of(holder, top=8)
    if attrs:
        p["attrs"] = {cn: v for cn, v in attrs}
    # 君臣关系（RUNTIME_FINDINGS 召见链实测字段；与陛下三值见 memory.py）
    rel = {}
    for k, label in (("qinmi", "亲密"), ("zhongcheng", "忠诚"),
                     ("ext_effectPower", "影响"),
                     ("chongai", "宠爱"), ("zhenxin", "真心")):
        v = holder.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v != 0:
            rel[label] = int(v)
    if rel and holder.get("type") != 10:
        p["relations"] = rel
    # 处境：病/孕/官（原版筛选口径字段）
    state = []
    if (holder.get("shengbing") or 0) > 0:
        state.append("抱恙")
    if (holder.get("huaiyun") or 0) > 0:
        state.append("有孕")
    from core.role_state import is_present
    if not is_present(holder):
        state.append("已故")
    if state:
        p["state"] = state
    return p


# ------------------------------------------------------------
# 模组通道（mods > gen > 原生 > 兜底，运行时热替换）
# ------------------------------------------------------------

_MOD_ROOT = os.path.join(_WEB_ASSETS, "mod")
_mod_cache: dict = {"fp": None, "doc": None}


def _mod_manifest() -> dict:
    """扫描 assets/mod/*/mod.json，按 priority 合并出"资源覆盖表"。

    热替换：目录内容指纹（各 mod 文件夹的 mtime 拼接）变了就重扫，
    不用重启 —— 放一个 mod 文件夹进去立即生效，删掉立即回落。

    mod.json 格式：
      {"id":"ruyi-v2","name":"...","version":"1.0","author":"...",
       "priority":100,
       "files":{"portraits":{"5":"portraits/lufa.jpg"},
                "scenes":{"court":"scenes/court_v2.jpg"}}}
    合并规则：同 id 同 key 时 priority 大者生效（后写赢）。
    """
    import glob as _g
    root = _MOD_ROOT
    dirs = [d for d in sorted(_g.glob(os.path.join(root, "*")))
            if os.path.isdir(d)] if os.path.isdir(root) else []
    fp = "|".join(f"{os.path.basename(d)}:{int(os.path.getmtime(d))}"
                  for d in dirs)
    if _mod_cache["fp"] == fp and _mod_cache["doc"] is not None:
        return _mod_cache["doc"]

    parsed: list = []
    errors: list = []
    for d in dirs:
        name = os.path.basename(d)
        mfile = os.path.join(d, "mod.json")
        if not os.path.isfile(mfile):
            errors.append({"mod": name, "error": "缺 mod.json，已跳过"})
            continue
        try:
            with open(mfile, encoding="utf-8") as f:
                m = json.load(f)
        except Exception as e:
            errors.append({"mod": name, "error": f"mod.json 解析失败：{e}"})
            continue
        files = m.get("files") or {}
        parsed.append({"dir": name, "m": m, "files": files})

    parsed.sort(key=lambda x: int(x["m"].get("priority") or 0))

    portraits: dict = {}
    scenes: dict = {}
    mods: list = []
    for p in parsed:
        name = p["dir"]
        m = p["m"]
        files = p["files"]
        pics = files.get("portraits") or {}
        scs = files.get("scenes") or {}
        base = f"/assets/mod/{name}"
        missing = []
        for rel in list(pics.values()) + list(scs.values()):
            if not os.path.isfile(os.path.join(root, name, str(rel))):
                missing.append(rel)
        for rid, rel in pics.items():
            portraits[str(rid)] = f"{base}/{rel}"
        for key, rel in scs.items():
            scenes[str(key)] = f"{base}/{rel}"
        mods.append({
            "id": m.get("id") or name,
            "name": m.get("name") or name,
            "version": m.get("version") or "1.0",
            "author": m.get("author") or "",
            "priority": int(m.get("priority") or 0),
            "portraits": len(pics), "scenes": len(scs),
            "missing": missing,
        })

    doc = {"v": fp or "empty", "mods": mods, "errors": errors,
           "portraits": portraits, "scenes": scenes, "mod_root": root}
    _mod_cache.update(fp=fp, doc=doc)
    return doc


def _court() -> dict:
    """朝堂群像：内置阁臣 × 现任在位者（俯视舞台的 5 个站位）。

    返回项按官阶排定 slot（0-4，2 为居中首席），前端按 §5.3③ 公式定位。
    """
    import agents as _agents
    deep, src = _deep_state()
    # 站位：丞相居中，兵部/史官近侍，内廷/御史两侧
    slots = {"chancellor": 2, "bingbu": 1, "shiguan": 3,
             "taijian": 0, "yushi": 4}
    out = []
    for aid, spec in _agents.AGENTS.items():
        office = _agents.office_of(aid)
        holder = None
        try:
            if office is not None:
                holder = _agents.holder_of(deep, office,
                                           _agents.role_type_of(aid))
        except Exception:
            holder = None
        holder = holder or {}
        # 无官职的固定人设位（目前只有 shiguan：agents.py 里 官职=None、
        # 注释写明「话术角色, 恒活」）。它不是「空缺」，但仍要有一张立绘摆在场上，
        # 否则朝堂永远是四个像 + 一个空框。立绘取自 FIXED_PORTRAITS。
        portrait = _icon_url(holder.get("icon"))
        fixed = not office
        if not holder and fixed:
            portrait = FIXED_PORTRAITS.get(aid)
        out.append({
            "role": aid,                       # → /api/chat 的 role 口径
            "名号": spec.get("名号"),
            "office_id": office,
            "slot": slots.get(aid, len(out)),
            "holder": holder.get("name"),
            "id": holder.get("id"),
            "guanzhi": holder.get("guanzhi") or "",
            "portrait": portrait,
            # 固定人设位（官职=None）没有「任职/空缺」概念，恒有立绘；
            # vacant 只对真官职位有意义（任职者死了/被罢才为 True）。
            "vacant": not holder and not fixed,
            "fixed": fixed,
        })
    out.sort(key=lambda x: x["slot"])
    return {"court": out, "source": src}


# 场合=人：各场合在场者的职类归属（ROLE_TYPE 见 persona.py §职类）
_SCENE_ROLE_TYPES = {
    "court": None,                 # 朝堂走 _court()（五阁臣+百官），这里不处理
    "yangxin": None,               # 养心殿=被召的那个人（由召对路由定），无固定在场者
    "harem": {2, 4},               # 后宫在册妃嫔，皇嗣从宗人府进入
    "chuxiu": {10},                # 储秀阁候选与留居美人
    "city": set(),                 # 京城=无立绘在场者，只有功能子场合
}


def _weifen_name(w) -> str:
    """位分档 → 位分名（原版 cd_positions__weiFen）。

    后宫在场者原用 r["zhiwu"] 当名号，但妃嫔这条字段是 null（实测 16/16 全空），
    前端一律显示兜底态「皇后」，导致每位妃嫔都像皇后——位分必须走 weifen 档。
    """
    if not isinstance(w, int) or isinstance(w, bool):
        return "妃嫔"
    try:
        import actions as _act
        spec = (_act.WEIFEN_TABLE or {}).get(w) or {}
        return spec.get("name") or "妃嫔"
    except Exception:
        return "妃嫔"


def _scene_cast(scene: str) -> dict:
    """只读宫籍，候选生成与身份变化均由御批动作负责。"""
    if scene == "court":
        return {"scene": scene, "kind": "court", "cast": _court()["court"]}
    types = _SCENE_ROLE_TYPES.get(scene)
    if not types:
        return {"scene": scene, "kind": "empty", "cast": []}
    deep, _ = _deep_state()
    import harem
    import actions
    monthly_usage = actions.harem_monthly_usage(deep)
    seal_owner_id = actions._queen_seal_owner_id(deep)
    dm = ((deep or {}).get("roleManagr") or {}).get("dataMap") or []
    cast = []
    palace_members = {}
    for r in dm:
        if not harem.in_palace(r):
            continue
        if r.get("type") not in types:
            continue
        eligible, reason = actions._validate_linxing({"target_role": r.get("id")}, deep)
        if eligible and r.get("id") in monthly_usage["linxing"]:
            eligible, reason = False, "本游戏月已侍寝，下月再议"
        rank_used = r.get("id") in monthly_usage["adjust_rank"]
        status = harem.candidate_status(deep, r)
        queen_eligible, queen_reason = actions._validate_lihou(
            {"target_role": r.get("id"), "target_name": r.get("name")}, deep)
        feihou_eligible, feihou_reason = actions._validate_feihou(
            {"target_role": r.get("id"), "target_name": r.get("name")}, deep)
        holds_seal = seal_owner_id == r.get("id")
        is_current_queen = r.get("type") == 4 and r.get("weifen") == 12 and harem.in_palace(r)
        cast.append({
            "id": r.get("id"), "holder": r.get("name"),
            # 名号=位分名（weifen 档）；zhiwu 对妃嫔是 null，不能取
            "名号": "待选秀女" if status == "pending" else "储秀美人" if status else _weifen_name(r.get("weifen")),
            "weifen": r.get("weifen"),
            "type": r.get("type"),
            "age": r.get("age"),
            "chongai": r.get("chongai"),
            "queen_fee": int((actions.WEIFEN_TABLE.get(12) or {}).get("money") or 0),
            "gongdian": r.get("gongdian"),
            "queen_idx": r.get("queen_idx"),
            "guanzhi": r.get("guanzhi") or "",
            "portrait": _icon_url(r.get("icon")),
            "profile": _role_profile(r),
            "selection_status": status,
            "impression": harem.selection_impression(deep, r),
            "visits": harem.selection_record(deep, r).get("visits", 0),
            "last_visit": harem.selection_record(deep, r).get("last_visit"),
            "household": r.get("fuqin") if status else None,
            "months": r.get("enter_hougong_duration"),
            "can_companion": eligible,
            "companion_reason": "" if eligible else str(reason),
            "rank_used_this_month": rank_used,
            "is_queen": r.get("type") == 4 and r.get("weifen") == 12,
            "holds_queen_seal": holds_seal,
            "queen_eligible": queen_eligible,
            "queen_reason": "" if queen_eligible else str(queen_reason),
            "feihou_eligible": feihou_eligible,
            "feihou_reason": "" if feihou_eligible else str(feihou_reason),
            "seal_action": ("collect" if holds_seal else "restore") if is_current_queen else None,
        })
        palace_members.setdefault(r.get("gongdian"), []).append(r.get("id"))
    seal_holder = next(
        (r for r in dm if isinstance(r, dict) and r.get("id") == seal_owner_id), None)
    return {"scene": scene, "kind": "roster", "cast": cast,
            "batch": (deep.get("HaremSelection") or {}).get("batch", 0),
            "year": (deep.get("UserInfoManager") or {}).get("year"),
            "month": (deep.get("UserInfoManager") or {}).get("month"),
            "money": (deep.get("UserInfoManager") or {}).get("money"),
            "queen_fee": int((actions.WEIFEN_TABLE.get(12) or {}).get("money") or 0),
            "queen_seal": {
                "holder_id": seal_owner_id,
                "holder_name": seal_holder.get("name") if seal_holder else None,
                "held": seal_owner_id not in (None, -1),
            },
            "ranks": [{"id": idx, "name": (spec or {}).get("name") or str(idx),
                       "money": int((spec or {}).get("money") or 0),
                       "chongai": int((spec or {}).get("chongai") or 0)}
                      for idx, spec in sorted(actions.WEIFEN_TABLE.items())
                      if isinstance(idx, int) and idx < 12],
            "palaces": [{"id": p.get("id"), "name": p.get("name"),
                         "bg": _scene_bg_url(p.get("bg")),
                         "residents": palace_members.get(p.get("id"), [])}
                        for p in (deep or {}).get("palaceData", [])
                        if isinstance(p, dict) and isinstance(p.get("id"), int)]}


def _action_quota(agent: str, target: int, action: str) -> dict:
    """查本月某动作对某人的剩余额度（月额含"具奏即占额"，故拟办前先查）。

    Steam 升级方向：把它包成 agent 工具 ``action_quota``，让模型拟办前自查，
    避免提出必被驳回的折子（符合"关键事实走工具"的一贯原则）。
    """
    import actions
    spec = actions.ACTIONS.get(action) or {}
    try:
        used = actions._monthly_used(agent, int(target), action)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}
    cap = int(spec.get("max", 0)) * 2
    return {"agent": agent, "target_role": int(target), "action": action,
            "used": used, "cap": cap, "remaining": max(0, cap - used),
            "single_max": spec.get("max")}


# ------------------------------------------------------------
# 推送通道（/api/events，SSE 长连接）——缺口③"群臣各有职守"
# ------------------------------------------------------------

_events_queue: "queue.Queue" = queue.Queue()


_alert_seen: set = set()      # 已推送过预警的 fingerprint（进程级，跨连接）


def _events_generator():
    """SSE 事件流：初始快照 → 队列事件（御笔批准等）→ 周期重扫预警 + 心跳。"""
    import alerts as _al
    # 进程级：重连不再重推同一批预警。前端「已阅」只记在 localStorage，
    # 这里每次连接都重发一遍，会把玩家已灭的奏报按新条目重新点亮（未读角标复现）。
    seen: set = _alert_seen
    try:
        deep0, _ = _deep_state()
        for a in _al.scan_alerts(deep0):
            seen.add(a["fp"])
            yield _sse({"type": "alert", **a})
    except Exception:
        pass
    yield _sse({"type": "hello", "t": time.time()})

    while True:
        try:
            item = _events_queue.get(timeout=25)
            yield _sse(item)
            continue
        except queue.Empty:
            pass
        # 周期重扫：新命中的预警推送，同 fingerprint 不重复
        try:
            deep, _ = _deep_state()
            for a in _al.scan_alerts(deep):
                if a["fp"] in seen:
                    continue
                seen.add(a["fp"])
                yield _sse({"type": "alert", **a})
        except Exception:
            pass
        yield _sse({"type": "heartbeat", "t": time.time()})


def _push_event(item: dict) -> None:
    try:
        _events_queue.put_nowait(item)
    except Exception:
        pass


def _save_slots() -> dict:
    import save_store as ss
    return {"dir": ss.save_dir(), "active": ss.active_slot(),
            "schema_version": ss.SCHEMA_VERSION, "slots": ss.list_slots()}


def _save_detail(slot: str) -> dict:
    import save_store as ss
    try:
        doc = ss.load(slot)
    except ss.SaveVersionError as e:
        return {"error": str(e), "slot": slot, "version_blocked": True}
    if not doc:
        return {"error": "档位不存在", "slot": slot}
    return {"meta": ss.meta_of(doc, path=ss.doc_path(slot)),
            "snapshots": ss.snapshots(slot),
            "op_log": (doc.get("op_log") or [])[-10:]}


def _ensure_store() -> dict:
    """启动时保证有权威档：空则从 localStorage 转储导入一次（老档迁移）。"""
    import save_store as ss
    if os.environ.get("YZG2_AUTO_IMPORT") in ("0", "false", "False"):
        return {"skipped": True}
    if ss.active_slot():
        return {"active": ss.active_slot(), "imported": False}
    try:
        doc = ss.import_from_captures()
        return {"imported": bool(doc), "slot": (doc or {}).get("slot"),
                "rev": (doc or {}).get("rev")}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def _clear_pending() -> None:
    """批完即从御案撤下**当前这份**。

    注意：**不去弹 QUEUE**。队列是 8439 老浮层"一次批一份"的缓冲，
    新前端不走那条路（它收到的是 SSE 里的 staged，不读文件）；
    把队列弹回 PENDING 只会让御案常年躺着一条玩家早已看过的旧折。
    """
    import world_edit as we
    try:
        with we.pend_mutex():
            if os.path.exists(we.PENDING):
                os.remove(we.PENDING)
    except Exception:
        try:
            if os.path.exists(we.PENDING):
                os.remove(we.PENDING)
        except OSError:
            pass


def _pending_actions() -> dict:
    import world_edit
    doc = None
    if os.path.exists(world_edit.PENDING):
        try:
            with open(world_edit.PENDING, encoding="utf-8") as f:
                doc = json.load(f)
        except Exception as e:
            doc = {"error": f"暂存读取失败：{e}"}
    queue_n = 0
    qdir = world_edit.QUEUE
    if os.path.isdir(qdir):
        queue_n = len([x for x in os.listdir(qdir)
                       if x.endswith(".json")])
    return {"pending": doc, "queue": queue_n}


def _proposal_for(agent: str, intent: dict, state: dict | None = None) -> dict | None:
    """把一条待办意图包成 `agent.propose` 的规范提案（只作呈御览与审计用）。

    为什么要有这一层：御案 pending 里原本躺的是裸 intent，审计时看不出
    「谁提的、凭什么权限、走的是哪个钩子、批没批」。原版的按钮前置钩子是
    `CARD_EVENT_NODE77`，这里把同一条因果链显式化。

    三种情况返回 None（**不阻断老链路**，只是没有附件）：
      * 准奏预留动作（`exec`/`declare_war`/`adjust_field_other`）——现阶段不许自动办；
      * 越权或未知动作——理论上前面已拦，这里兜底；
      * intent 里带了协议保留字段——说明它本身不是一份干净拟办。
    """
    try:
        from agent import propose as _P
        params = {k: v for k, v in intent.items() if k not in ("action", "agent")}
        return _P.propose(agent, intent.get("action"), params,
                          rationale=str(intent.get("rationale") or intent.get("note") or ""),
                          evidence=["actions.permissions_for/%s" % agent], state=state)
    except Exception:
        return None


def _stage_direct(body: dict, *, context: dict | None = None) -> dict:
    """直办拟办（不走 agent 口谕）：前端二级界面构造 intent 直接送这里。

    与 agent 拟办同源（actions.validate 守门：权限/边界/月额/朝局闸一致），
    但**不立即落档**——只校验+暂存 pending，奏折卡片回给前端，等陛下朱批
    （/api/actions/approve → save_store.apply_intents 才真写档）。
    这就是「二级界面点按钮 → 上御案 → 朱批 → 落档」的原版因果链。
    """
    import actions
    import world_edit as we
    import save_store as ss

    intent = body.get("intent") or {}
    if not isinstance(intent, dict) or not isinstance(intent.get("action"), str) or not intent["action"]:
        return {"ok": False, "reason": "缺有效的 intent.action"}
    agent = body.get("agent") or intent.get("agent") or ""
    intent = {k: v for k, v in intent.items() if not k.startswith("_") or
              (k == "_candidate" and intent["action"] == "select_consort")}
    intent["agent"] = agent

    slot = ss.active_slot() or ss.DEFAULT_SLOT
    if body.get("slot") and body["slot"] != slot:
        return {"ok": False, "conflict": True, "reason": "已切换存档，请在当前档重新拟办"}
    doc = ss.load(slot)
    if not doc:
        return {"ok": False, "reason": f"档位 {slot} 不存在"}
    if body.get("expect_rev") is not None and body["expect_rev"] != doc.get("rev"):
        return {"ok": False, "conflict": True, "reason": "进度已更新，请重读名册后拟办"}
    state = sd_decode(doc)
    agent = intent["agent"] = actions.canonical_agent(agent, state)
    if context is not None:
        old_state = context.get("deep") or {}
        if (context.get("slot") != slot or
                actions.proposer_signature(agent, old_state) !=
                actions.proposer_signature(agent, state)):
            return {"ok": False, "conflict": True, "slot": slot,
                    "reason": "本轮拟办的人物、职务或存档已变，请重新召对"}
        if intent["action"] == "select_consort":
            import harem
            previous = actions.actor_role(intent.get("target_role"), old_state)
            if not previous or harem.candidate_status(old_state, previous) is None:
                return {"ok": False, "conflict": True, "slot": slot,
                        "reason": "本轮问话时该人物未在储秀名册，请重新传见"}
            identity = {"name": previous["name"], "icon": previous.get("icon"),
                        "status": harem.candidate_status(old_state, previous)}
            if intent.get("_candidate", identity) != identity:
                return {"ok": False, "conflict": True, "slot": slot,
                        "reason": "本轮拟办所报候选名籍不符，请重新传见"}
            intent["_candidate"] = identity
            intent.setdefault("target_name", previous["name"])
        elif intent["action"] in ("zeshi", "lichu"):
            previous = deepcopy(intent)
            valid, reason = actions.VALIDATORS[intent["action"]](previous, old_state)
            if not valid:
                return {"ok": False, "conflict": True, "slot": slot,
                        "reason": str(reason)}
            binding = "_zeshi_pair" if intent["action"] == "zeshi" else "_royal_target"
            intent[binding] = previous[binding]
    if intent["action"] not in actions.permissions_for(agent, state):
        return {"ok": False,
                "reason": f"{agent or '该角色'}无权拟办 {intent['action']}"}

    # 在校验器填入结算/御批指引之前取原始参数，提案同样按当前真人职务解析。
    proposal = _proposal_for(agent, intent, state)
    ok, info = actions.validate(intent, state)
    if not ok:
        return {"ok": False, "reason": str(info), "slot": slot}

    # 落御案 pending（不 apply）——奏折卡片取这份去呈御览
    intent["_approval_id"] = uuid.uuid4().hex
    intent["_save_slot"] = slot
    intent["_proposer"] = actions.proposer_signature(agent, state)
    intent["_proposer_role"] = intent["_proposer"]["role"]
    person = actions.actor_role(intent["_proposer_role"], state)
    if person:
        intent["_proposer_name"] = person.get("name")
    arch = doc["arch"]
    we.stage_write(slot, arch, intent=intent, intents=[intent], queue=True,
                   extras={"proposal": proposal} if proposal else None)
    card = {"action": intent["action"], "intent": intent, "slot": slot,
             "approval_id": intent["_approval_id"],
            "summary": _action_cards([intent])[0] if _action_cards([intent]) else intent["action"]}
    if proposal:
        card["proposal"] = proposal
    return {"ok": True, "op": "staged", "slot": slot, "rev": doc.get("rev"),
            "card": card, "intents": [intent]}


def sd_decode(doc):
    import state_decoder as sd
    dk = next(a for a in doc["arch"] if a.startswith("data_"))
    return sd.decode_state(doc["arch"][dk])


def _announce_month(result, slot, rev):
    report = result["report"]
    date = f"{report['year']}年{report['month'] + 1}月"
    lines = [f"国库 {report.get('money', 0):,} 两"]
    for step in result.get("steps", []):
        for line in step.get("说明", []):
            if str(line).startswith(("宫中生辰", "停牌期满", "宗室生辰", "岁首增龄", "授业进益")):
                lines.append(str(line))
    _push_event({"type": "state_changed", "slot": slot, "rev": rev,
                 "title": f"{date} · 新月奏报", "who": "起居注史官", "role": "shiguan",
                 "fp": f"month-{slot}-{rev}-{report.get('huihe')}",
                 "note": "。".join(lines), "t": time.time()})


def _settle_audience(body: dict) -> dict:
    """服务端签发的成功召对票据才可兑换已考证的结算。"""
    from yzg2_agent import audience
    result = audience.settle(body.get("ticket"), body.get("role"), body.get("slot"))
    if result.get("ok") and result.get("settled"):
        settled = result.get("result") or {}
        if settled.get("月结"):
            _announce_month(settled["月结"], result.get("slot"), result.get("rev"))
        _push_event({"type": "state_changed", "slot": result.get("slot"),
                     "rev": result.get("rev"), "note": str(settled.get("role") or "来人") + "已辞出，本场召见已结算",
                     "t": time.time()})
    return result


def _record_court_verdict(kind: str, slot: str, intents: list, note: str) -> dict:
    """记录实际批阅；记忆失败不掩盖已完成的存档操作。"""
    try:
        import court_memory
        doc = {"slot": slot, "intents": intents, "note": note}
        try:
            import save_store as ss
            deep, source = ss.deep_state_from_store()
            if source is not None and (source or "").split("@", 1)[0].endswith(f":{slot}"):
                doc["deep"] = deep
        except Exception:
            pass
        court_memory.record(kind, doc)
        return {"memory_recorded": True}
    except Exception:
        return {"memory_recorded": False,
                "warning": "批阅已处理，但君臣记忆写入失败，请检查记忆目录。"}


_approval_lock = threading.RLock()


def _staged_rows():
    """读取御案和队列；审批凭据只从服务器已暂存的那份查回。"""
    import world_edit as we
    paths = [we.PENDING]
    if os.path.isdir(we.QUEUE):
        paths.extend(os.path.join(we.QUEUE, n) for n in sorted(os.listdir(we.QUEUE))
                     if n.endswith(".json"))
    rows = []
    for path in paths:
        try:
            with open(path, encoding="utf-8") as stream:
                doc = json.load(stream)
            if isinstance(doc, dict):
                rows.append((path, doc))
        except (OSError, ValueError):
            continue
    return rows


def _intent_payload(intent):
    return {k: v for k, v in intent.items() if not k.startswith("_")}


def _select_staged(intents, slot):
    import save_store as ss
    rows = _staged_rows()
    if intents is None:
        import world_edit as we
        pending = next((d for p, d in rows if p == we.PENDING), None)
        if pending is None:
            raise ValueError("御案上无暂存")
        intents = pending.get("intents") or [pending.get("intent")]
        slot = slot or pending.get("slot")
    if not isinstance(intents, list) or not intents:
        raise ValueError("缺少待批奏折")
    chosen, refs, seen = [], [], set()
    for requested in intents:
        if not isinstance(requested, dict):
            raise ValueError("奏折格式错误")
        found = None
        for path, doc in rows:
            for saved in doc.get("intents") or [doc.get("intent")]:
                if not isinstance(saved, dict):
                    continue
                key = requested.get("_approval_id")
                match = (key == saved.get("_approval_id")) if key else (
                    _intent_payload(requested) == _intent_payload(saved))
                if match and _intent_payload(requested) == _intent_payload(saved):
                    found = (path, doc, saved)
                    break
            if found:
                break
        if not found:
            raise ValueError("这份奏折已批阅或内容已变，请重新拟办")
        path, doc, saved = found
        actual_slot = doc.get("slot")
        if slot and actual_slot != slot:
            raise ValueError("奏折所属存档与当前页面不一致")
        slot = actual_slot
        key = saved.get("_approval_id") or json.dumps(saved, sort_keys=True, ensure_ascii=False)
        if key in seen:
            raise ValueError("同一份奏折只需批阅一次")
        seen.add(key)
        chosen.append(dict(saved))
        refs.append((path, saved))
    if slot != (ss.active_slot() or ss.DEFAULT_SLOT):
        raise ValueError("已切换存档，请返回原档批阅或重新拟办")
    return slot, chosen, refs


def _consume_staged(refs):
    import world_edit as we
    with we.pend_mutex():
        for path, selected in refs:
            try:
                with open(path, encoding="utf-8") as stream:
                    doc = json.load(stream)
                items = doc.get("intents") or [doc.get("intent")]
                key = selected.get("_approval_id")
                rest = [it for it in items if not (
                    isinstance(it, dict) and
                    ((key and it.get("_approval_id") == key) or (not key and it == selected)))]
                if len(rest) == len(items):
                    continue
                if rest:
                    doc["intent"], doc["intents"] = rest[0], rest
                    we._atomic_write(path, doc)
                else:
                    os.remove(path)
            except (OSError, ValueError):
                continue
        if not os.path.exists(we.PENDING) and os.path.isdir(we.QUEUE):
            for name in sorted(os.listdir(we.QUEUE)):
                if name.endswith(".json"):
                    try:
                        os.replace(os.path.join(we.QUEUE, name), we.PENDING)
                        break
                    except OSError:
                        continue


def _act_on_pending(approve: bool, note: str = "",
                    expect_rev: int | None = None,
                    intents: list | None = None, slot: str | None = None) -> dict:
    with _approval_lock:
        return _act_on_pending_locked(approve, note, expect_rev, intents, slot)


def _act_on_pending_locked(approve: bool, note: str = "",
                           expect_rev: int | None = None,
                           intents: list | None = None, slot: str | None = None) -> dict:
    """御笔：准 / 驳。

    **批的是"玩家看到的那份"**：前端把奏折卡片上的意图原样送上来
    （``intents``），服务端据此重新校验并落档。

    为什么不用御案文件里那份：``world_edit.stage_write(queue=True)`` 在御案已有
    待批时会把新拟办排进队列 —— 于是"玩家点了 #8 的准，系统却批了 #5"。
    老浮层是"一次批一份"故如此；新前端必须按所见批阅，否则批甲落乙。
    未传 intents 时（兼容老 world_write 流程）才回退到御案文件。
    """
    import world_edit as we
    import save_store as ss

    try:
        slot, intents, refs = _select_staged(intents, slot)
    except ValueError as e:
        return {"ok": False, "reason": str(e), "slot": slot}

    if not approve:
        _consume_staged(refs)
        try:
            we.journal({"t": time.time(), "op": "reject", "note": note,
                        "slot": slot, "intents": len(intents)})
        except Exception:
            pass
        memory = _record_court_verdict("驳", slot, intents, note)
        return {"ok": True, "op": "reject", "slot": slot, "note": note, **memory}

    try:
        res = ss.apply_intents(slot, intents, expect_rev=expect_rev)
    except ss.SaveConflict as e:
        return {"ok": False, "conflict": True, "reason": str(e), "slot": slot}
    except ss.SaveError as e:
        return {"ok": False, "reason": str(e), "slot": slot}

    # 世界没收的批阅不能报"已准"：一条都没落成 → 如实回禀原因
    if not (res.get("applied") or []):
        reasons = "；".join(str(r.get("reason") if isinstance(r, dict) else r)
                            for r in (res.get("rejected") or [])) or "本题无从施行"
        return {"ok": False, "reason": reasons, "slot": slot,
                "rejected": res.get("rejected") or [], "rev": res.get("rev")}

    applied_keys = {it.get("_approval_id") for it in res.get("applied") or []}
    _consume_staged([(path, it) for path, it in refs
                     if not it.get("_approval_id") or it["_approval_id"] in applied_keys])
    try:
        we.journal({"t": time.time(), "op": "approve", "note": note,
                    "slot": slot, "rev": res.get("rev"),
                    "applied": len(res.get("applied") or [])})
    except Exception:
        pass
    note_lines = []
    for item in res["applied"]:
        summary = item.get("结算") or {}
        if isinstance(summary, dict) and summary.get("月结"):
            _announce_month(summary["月结"], slot, res.get("rev"))
        note_lines.append(item.get("御批指引") or item.get("rationale") or "着即施行")
    _push_event({"type": "state_changed", "slot": slot, "rev": res.get("rev"),
                 "title": "御批已准", "note": "。".join(map(str, note_lines)), "t": time.time()})
    memory = _record_court_verdict("准", slot, res.get("applied") or [], note)
    return {"ok": True, "op": "approve", "note": note, **res, **memory}


# ------------------------------------------------------------
# 对话主链路（SSE 编排）
# ------------------------------------------------------------

def _chat_events(body: dict):
    """生成 SSE 事件序列（generator of bytes）。

    真流式编排：Agent 在工作线程里跑，事件经 queue 回传，本生成器边收边发。
    - delta 实时下发；首块有"待决"缓冲（见 _StreamGate），
      以便识别 JSON 意图轮（模型输出 {"reply":...,"intents":...} 时不应把 JSON 露给玩家）
    - tool 事件来自 toolcall.on_event（真·执行时上报），不再事后回放
    """
    role = body.get("role")
    text = body.get("text") or ""
    session = body.get("session_id") or "default"
    scene = body.get("scene") or "court"
    if scene not in ("court", "court_overlook", "study", "study_night", "garden", "city", "ferry",
                     "countryside", "lantern", "city_gate", "summerpalace", "garden_snow", "throne_room",
                     "chuxiu", "library", "temple", "prison", "pagoda", "hunting", "drillyard",
                     "examhall", "arena", "battlefield"):
        scene = "study"
    venue = "study" if scene in ("study", "study_night") else None

    if not role:
        yield _sse({"type": "error", "error": "缺少 role 字段"})
        return

    # 角色解析（start 事件；解析失败即 refused，不调 LLM）
    name = None
    title = None
    try:
        ag = _get_agent(role, session)
        if ag.persona is not None:
            # 动态角色：旗标 = 真人姓名 + 现任官职（从存档现取，口径同锚点）
            name = getattr(ag.persona, "role_name", None) or str(role)
            try:
                deep0, _ = _deep_state()
                holder = ag.persona.find_holder(deep0)
                if holder:
                    # ⚠️ guanzhi 是 OFFICER_GUAN_ZHI 数值码（李善长=13），不是职名——
                    # 直接下发会让名字旗标显示「13」。须按 (职类, 官职) 二元组查名，
                    # 查不到的赋闲/散职才退回差遣 zhiwu。
                    title = _office_title(holder)
                    name = holder.get("name") or name
                    if holder.get("type") == 10:
                        venue = scene = "chuxiu"
                        title = _candidate_title(deep0, holder)
                    elif holder.get("type") in (2, 4):
                        venue = "harem"
                        if scene not in ("garden", "garden_snow", "summerpalace"):
                            scene = "summerpalace"
                        title = _weifen_name(holder.get("weifen"))
                    elif holder.get("type") == 8 and holder.get("from") == 42:
                        venue = "city"
                        scene = scene if scene in ("city", "city_gate") else "city_gate"
            except Exception:
                pass
        else:
            # 内置阁臣：名号即职位
            name = title = ag.spec.get("名号")
    except SystemExit:
        yield _sse({"type": "refused",
                    "reason": "unknown",
                    "text": f"「{role}」查无此人（或已亡故、或已离场），无从奏对。"})
        yield _sse({"type": "done", "meta": {"ms": 0, "refused": True}})
        return

    yield _sse({"type": "start",
                "role": str(role), "name": name, "title": title,
                "scene": scene, "mock": MOCK_MODE,
                "mode": _llm_mode(ag)})
    yield _sse({"type": "scene", "key": scene, "transition": "fade"})

    # ---- 工作线程：Agent 跑 + 事件入队 ----
    q: "queue.Queue" = queue.Queue()
    gate = _StreamGate(q)
    lock = _role_lock(_agent_key(role, session))

    def _worker():
        with lock:                      # 同档位/会话/真人串行，名称别名共用上下文
            try:
                import save_store as ss
                if body.get("slot") and body["slot"] != (ss.active_slot() or ss.DEFAULT_SLOT):
                    raise ValueError("活动存档已切换，请返回当前人物页面重新召对")
                ag.audience_scene = venue
                ag.approval_ui = "scene"
                ag.scene_task = body.get("task") or None
                resp = ag.chat(text, on_event=gate.feed)
                context = getattr(ag, "_turn_context", None)
                if context and context.get("slot") != (ss.active_slot() or ss.DEFAULT_SLOT):
                    raise ValueError("本轮对话期间活动存档已切换，请重新召对")
                q.put({"_kind": "resp", "resp": resp, "context": context})
            except SystemExit as e:
                q.put({"_kind": "err", "error": f"角色不可用：{e}"})
            except Exception as e:
                q.put({"_kind": "err",
                       "error": f"{type(e).__name__}: {e}"})
            finally:
                q.put(None)

    threading.Thread(target=_worker, daemon=True).start()

    resp = None
    turn_context = None
    err = None
    while True:
        item = q.get()
        if item is None:
            break
        if isinstance(item, dict) and item.get("_kind"):
            if item["_kind"] == "resp":
                resp = item["resp"]
                turn_context = item.get("context")
            else:
                err = item["error"]
            continue
        yield _sse(item)

    # ---- 收尾 ----
    if err:
        yield _sse({"type": "error", "error": err})
        yield _sse({"type": "done", "meta": {"error": True}})
        return
    if resp is None:
        yield _sse({"type": "error", "error": "无响应"})
        yield _sse({"type": "done", "meta": {"error": True}})
        return

    meta = resp.meta or {}

    if meta.get("vacant"):
        yield _sse({"type": "refused", "reason": "deceased", "text": resp.reply})
        yield _sse({"type": "done", "meta": _pub_meta(meta)})
        return

    if not resp.ok:
        yield _sse({"type": "error", "error": resp.error or "未知错误"})
        yield _sse({"type": "done", "meta": _pub_meta(meta)})
        return

    # 台词：真流式已发过的不重发；被抑制（JSON 意图轮）或守卫改写 → reset + 回放正文
    clean, rejected = _clean_reply(resp.reply or "")
    rewritten = bool(resp.guard.get("rewritten"))
    # ⚠️ 流式路径直接把模型原始 delta 转给前端，绕过了 runtime 的回复净化
    # （剥 Markdown / 剥旧版后缀）。故 runtime 标记 markdown_stripped 时，
    # 必须丢弃已流出的原文，回放净化后的正文——否则前端看到的仍是 **加粗**/| 表格 |。
    md_stripped = bool(resp.guard.get("markdown_stripped"))
    if (not gate.streamed or rewritten or gate.suppressed
            or md_stripped) and clean:
        if gate.streamed:
            yield _sse({"type": "reset"})
        for chunk in _split_deltas(clean):
            yield _sse({"type": "delta", "text": chunk})
            if DELTA_MS > 0:
                time.sleep(DELTA_MS / 1000.0)

    # 工具事件：live 已发则只补未报过的（兼容非流式路径）
    for tc in meta.get("tool_calls") or []:
        if gate.reported(tc.get("name")):
            continue
        yield _sse({"type": "tool", "name": tc.get("name"),
                    "label": _tool_label(tc.get("name"))})

    # guard 改写标记
    if rewritten:
        yield _sse({"type": "guard",
                    "note": resp.guard.get("reason") or "已按口径修正",
                    "flags": resp.guard.get("flags", [])})

    # 拟动作（奏折）
    if resp.staged or rejected:
        yield _sse({"type": "actions",
                    "staged": _action_cards(resp.staged),
                    "rejected": rejected})

    _m = _pub_meta(meta)
    _m["mode"] = _llm_mode(ag)          # gateway / rule（降级）/ mock
    context = turn_context or {}
    if (text.strip() and clean.strip() and not rewritten and context
            and isinstance(body.get("audience_id"), str)):
        from yzg2_agent import audience
        receipt = audience.issue(slot=context.get("slot"), deep=context.get("deep"),
                                 holder=context.get("holder"),
                                 audience_id=body["audience_id"], eligible=True,
                                 venue=context.get("palace_audience", ""))
        if receipt:
            _m["audience"] = receipt
    yield _sse({"type": "done", "meta": _m})


class _StreamGate:
    """流式闸门：JSON 意图轮抑制 + 工具事件上报 + 首字即时放行。

    为什么要"闸"：模型的意图轮会输出 {"reply":...,"intents":[...]}，
    直接边流边发会把 JSON 露给玩家。判据只看**首个非空字符**——
    JSON 信封必然以 { 或 ``` 起头，所以首字就能定性，无需等待：
      - 首字是 { 或 ``` → 判为意图轮，整轮抑制（收尾时回放解析后的 reply）
      - 否则 → 立即放行并转 live，之后增量实时下发（首字零延迟）
    """

    def __init__(self, q):
        self.q = q
        self.buf: list = []
        self.mode = "undecided"      # undecided | live | suppressed
        self.streamed = False        # 是否有正文真的发出去过
        self.tools: set = set()

    def feed(self, ev: dict):
        t = ev.get("type")
        if t == "delta":
            chunk = ev.get("text") or ""
            if self.mode == "live":
                if chunk:
                    self.streamed = True
                    self.q.put({"type": "delta", "text": chunk})
                return
            if self.mode == "suppressed":
                return
            self.buf.append(chunk)
            s = "".join(self.buf).lstrip()
            if not s:                      # 还只有空白，继续等
                return
            if s.startswith(("{", "```")):
                self.mode = "suppressed"
                self.buf.clear()
            else:
                self.mode = "live"
                self.streamed = True
                self.q.put({"type": "delta", "text": "".join(self.buf)})
                self.buf.clear()
            return

        # 非 delta：先冲掉待决缓冲
        if t == "tool":
            self.flush_pending()
            if self.mode != "suppressed":
                self.mode = "live"
            self.tools.add(ev.get("name"))
            self.q.put({"type": "tool", "name": ev.get("name"),
                        "label": _tool_label(ev.get("name"))})
            return
        if t == "reset":
            self.buf.clear()
            self.mode = "undecided"
            self.q.put({"type": "reset"})

    def flush_pending(self):
        if self.mode == "undecided" and self.buf:
            self.streamed = True
            self.q.put({"type": "delta", "text": "".join(self.buf)})
            self.buf.clear()

    @property
    def suppressed(self) -> bool:
        return self.mode == "suppressed"

    def reported(self, name) -> bool:
        return name in self.tools


_TOOL_LABELS = {"check_action": "核对名籍、职权与耗时…", "get_fact": "查证国情…", "query_roster": "查阅名册…",
                "list_offices": "查点空缺…", "recall_memory": "追忆旧事…"}


def _tool_label(name) -> str:
    return _TOOL_LABELS.get(name or "", f"查证中（{name}）…")


def _action_cards(staged: list) -> list:
    cards = []
    for i, it in enumerate(staged or []):
        if not isinstance(it, dict):
            continue
        cards.append({
            "id": it.get("_approval_id") or f"a-{i}",
            "slot": it.get("_save_slot"),
            "approval_id": it.get("_approval_id"),
            "proposer_name": it.get("_proposer_name"),
            "intent": dict(it),
            "action": it.get("action"),
            "agent": it.get("agent"),
            "target_role": it.get("target_role"),
            "delta": it.get("delta"),
            "rationale": it.get("rationale"),
        })
    return cards


def _pub_meta(meta: dict) -> dict:
    return {k: meta.get(k) for k in
            ("in_tokens", "out_tokens", "llm_ms", "ms", "rounds",
             "数据源", "tool_calls") if k in (meta or {})}


# ------------------------------------------------------------
# HTTP 层
# ------------------------------------------------------------

class ApiHandler(BaseHTTPRequestHandler):
    server_version = "chaotang-api/0.1"

    # ---- 工具 ----

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods",
                         "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers",
                         "Content-Type, Authorization, X-YZG2-Token")

    def _authed(self, path: str) -> bool:
        """本机 token 校验（桌面壳/sidecar 模式）。

        仅在设了 YZG2_API_TOKEN 时生效——浏览器开发模式（vite dev）不需要。
        只拦 /api/*：/assets/* 必须放开，因为 <img>/<audio> 带不了自定义头。
        """
        tok = os.environ.get("YZG2_API_TOKEN")
        if not tok or not path.startswith("/api/"):
            return True
        if self.headers.get("X-YZG2-Token") == tok:
            return True
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        if qs.get("token", [""])[0] == tok:
            return True
        self._json({"error": "unauthorized"}, 401)
        return False

    def _json(self, obj, code: int = 200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type",
                         "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _sse_stream(self, gen):
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        # 不发 keep-alive：事件流跑完即关连接，客户端读到 EOF 收尾
        # （浏览器 EventSource/fetch 按 data: 帧增量解析，不依赖 EOF）
        self.end_headers()
        try:
            for chunk in gen:
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError,
                TimeoutError, OSError):
            # 客户端中途断开（关页/关浏览器/playwright 收尾）在 Windows 上是
            # ConnectionAbortedError(WinError 10053)，不是 ConnectionResetError。
            # 事件流写不下去就安静收尾，别让 traceback 刷屏/拖垮进程。
            pass
        finally:
            self.close_connection = True

    def _body_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        raw = self.rfile.read(n).decode("utf-8")
        try:
            return json.loads(raw)
        except Exception:
            return {}

    def _static(self, rel: str):
        rel = re.sub(r"/+", "/", rel.replace("\\", "/")).lstrip("/")
        if ".." in rel.split("/"):
            self._json({"error": "非法路径"}, 403)
            return
        for root in ASSET_ROOTS:
            fp = os.path.join(root, rel)
            if os.path.isfile(fp):
                ext = os.path.splitext(fp)[1].lower()
                with open(fp, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self._cors()
                self.send_header("Content-Type",
                                 MIME.get(ext, "application/octet-stream"))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
        self._json({"error": "未找到", "path": rel}, 404)

    # ---- 路由 ----

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        path = url.path
        qs = urllib.parse.parse_qs(url.query)
        if not self._authed(path):
            return

        if path == "/api/health":
            # ⚠ `mock:false` 不等于「真模型在跑」：上游 503 时 FallbackLLM 会
            #   静默切到 RuleLLM。要看 `llm.degraded` 与 `llm.fallback_count`。
            self._json({"ok": True, "mock": MOCK_MODE,
                        "llm": _llm_health(),
                        "settings": llm_config.public(),
                        "time": time.time()})

        elif path == "/api/settings":
            self._json({"ok": True, "settings": llm_config.public()})

        elif path == "/api/roles":
            q = qs.get("q", [""])[0]
            page = int(qs.get("page", ["1"])[0] or 1)
            size = min(200, int(qs.get("size", ["20"])[0] or 20))
            # 职类过滤：?type=2 或 ?type=2,4,10（后宫妃嫔=2/4/10/7 等）
            rt = qs.get("type", [""])[0]
            role_types = None
            if rt:
                try:
                    role_types = {int(x) for x in rt.split(",") if x.strip()}
                except ValueError:
                    role_types = None
            try:
                self._json(_roster(q, page, size, role_types))
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/scene/cast":
            scene = qs.get("scene", [""])[0] or "court"
            try:
                self._json(_scene_cast(scene))
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path.startswith("/api/roles/"):
            rid = urllib.parse.unquote(path[len("/api/roles/"):])
            try:
                self._json(_role_card(rid))
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/events":
            self._sse_stream(_events_generator())

        elif path == "/api/assets/manifest":
            try:
                self._json(_mod_manifest())
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/court":
            try:
                self._json(_court())
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/save/slots":
            try:
                self._json(_save_slots())
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path.startswith("/api/save/"):
            slot = urllib.parse.unquote(path[len("/api/save/"):])
            try:
                self._json(_save_detail(slot))
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/summary":
            try:
                deep, src = _deep_state()
                view = perception.head_view(deep)
                import timesys as _ts
                self._json({"ok": True, "source": src,
                            "summary": view, "clock": _ts.time_state(deep)})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/city/economy":
            try:
                self._json(_city_economy())
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/emperor":
            # 皇帝六维状态栏（原版口径：wenxue/wuli/caiyi/daode/tineng/tili/jiankang/kuaile/age）
            try:
                deep, src = _deep_state()
                uim = deep.get("UserInfoManager") or {}
                keys = ("wenxue", "wuli", "caiyi", "daode", "tineng", "age",
                        "tili", "tiliMax", "jiankang", "kuaile", "money", "huangwei",
                        "shuilv", "minxin", "taiyi_count")
                stats = {k: uim.get(k) for k in keys if uim.get(k) is not None}
                self._json({"ok": True, "source": src, "stats": stats})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/economy":
            # 快捷操作面板（原版收支表/地图情报口径）：只做描述性聚合，不虚构收支公式数值
            try:
                import json as _json
                deep, src = _deep_state()
                uim = deep.get("UserInfoManager") or {}
                cities = [c for c in (deep.get("cityMap") or [])
                          if isinstance(c, dict) and c.get("guishu") == 1]
                def _lv(c, k):
                    v = c.get(k)
                    return v[0] if isinstance(v, list) and v else (v or 0)
                agg = {
                    "city_count": len(cities),
                    "renkou": sum(c.get("renkou") or 0 for c in cities),
                    "zhuangding": sum(c.get("zhuangding") or 0 for c in cities),
                    "jundui": sum(c.get("jundui") or 0 for c in cities),
                    "nongye": sum(_lv(c, "nongye") for c in cities),
                    "shangye": sum(_lv(c, "shangye") for c in cities),
                    "kuangye": sum(_lv(c, "kuangye") for c in cities),
                }
                if cities:
                    agg["minxin_avg"] = round(sum(c.get("_minxin") or 0 for c in cities) / len(cities))
                    agg["zhian_avg"] = round(sum(c.get("zhian") or 0 for c in cities) / len(cities))
                unrest = [{"name": c.get("name"), "minxin": c.get("_minxin")}
                          for c in cities if c.get("_minxin") is not None and c["_minxin"] < 60]
                tax = None
                try:
                    tiers = _json.load(open(os.path.join(_ROOT, "tables", "cd_country__shuilv.json"), encoding="utf-8"))
                    cur = tiers.get(str(uim.get("shuilv")))
                    if cur:
                        tax = {"level": uim.get("shuilv"), "name": cur.get("name"), "value": cur.get("value")}
                except Exception:
                    pass
                # 原版月度收支公式（SalaryManager 一整套，见 economy.py + docs/orig_deep/13）
                node = None
                try:
                    import economy as _eco
                    node = _eco.monthly_node(deep)
                except Exception:
                    node = None
                self._json({"ok": True, "source": src,
                            "money": uim.get("money"), "huangwei": uim.get("huangwei"),
                            "tax": tax, "cities": agg, "unrest": unrest,
                            "monthly": node})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/chat/history":
            role = qs.get("role", [""])[0]
            n = min(50, int(qs.get("n", ["10"])[0] or 10))
            try:
                from yzg2_agent import history_store as hs
                rows = hs.recent(role, k=n) if role else []
                self._json({"role": role, "n": len(rows), "rows": rows})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/diplomacy":
            # 宣政殿外藩列表（联姻/联盟/贸易/索贡 二级界面选国用）
            try:
                deep, src = _deep_state()
                out = _diplomacy_snapshot(deep)
                self._json({"ok": True, "countries": out})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/officials":
            # 吏部二级界面：朝臣名册（任免/调俸/弹劾选人）+ 空缺官职 + 俸档表
            try:
                import actions as _act
                deep, src = _deep_state()
                dm = ((deep or {}).get("roleManagr") or {}).get("dataMap") or []
                import agents as _ag
                onames = _ag._office_names()
                officials = []
                for r in dm:
                    if not isinstance(r, dict) or r.get("type") != 1 or not r.get("name"):
                        continue
                    officials.append({
                        "id": r.get("id"), "name": r.get("name"),
                        "guanzhi": r.get("guanzhi"),
                        "guanzhi_name": onames.get(r.get("guanzhi")) or "赋闲",
                        "zhongcheng": r.get("zhongcheng"), "paixi": r.get("paixi"),
                        "salary_tier": (_act._salary_tier_of(deep, r.get("guanzhi"))
                                        if r.get("guanzhi") else None),
                    })
                # 空缺官职（官册内但无在职者）
                held = {r.get("guanzhi") for r in dm
                        if isinstance(r, dict) and r.get("type") == 1 and r.get("guanzhi")}
                vacant = [{"office": oid, "name": nm}
                          for oid, nm in onames.items() if oid and oid not in held]
                salary_tiers = getattr(_act, "SALARY_TIERS", {})
                self._json({"ok": True, "officials": officials, "vacant_offices": vacant,
                            "salary_tiers": salary_tiers})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/princes":
            # 宗人府名册和拟办资格共用动作层的原版人物分类。
            try:
                import actions as _act
                deep, src = _deep_state()
                dm = ((deep or {}).get("roleManagr") or {}).get("dataMap") or []
                by_id = {r.get("id"): r for r in dm if isinstance(r, dict)}
                identities = _act._load_table("cd_positions__shenfen.json")
                type_names = {3: "皇子", 7: "公主", 90: "养子", 150: "养女",
                              50: "皇孙", 51: "皇孙女", 52: "皇外孙", 53: "皇外孙女"}
                out = []
                for role in _act.zongren_children(deep):
                    teacher = by_id.get(role.get("taifuId"))
                    reason = _act.zeshi_reason(role, deep)
                    can_lichu, lichu_info = _act._validate_lichu(
                        {"target_role": role.get("id")}, deep)
                    identity = identities.get(_act._num(role.get("shenfen"))) or {}
                    # 旧档偶有 type=皇子 但沿用妃嫔 shenfen 的脏值。
                    # 只有原表宗人府身份才可覆盖 type fallback，避免显示“皇妃”等错称。
                    if identity.get("zongren") != 1:
                        identity = {}
                    out.append({
                        "id": role.get("id"), "name": role.get("name"),
                        "icon": _icon_url(role.get("icon")), "age": role.get("age"),
                        "type": role.get("type"), "shenfen": role.get("shenfen"),
                        "shenfen_name": identity.get("name") or type_names.get(role.get("type"), "宗室"),
                        "teacher_id": role.get("taifuId"),
                        "teacher": ({"id": teacher.get("id"), "name": teacher.get("name"),
                                     "icon": _icon_url(teacher.get("icon"))} if teacher else None),
                        "wenxue": role.get("wenxue"), "zhili": role.get("zhili"),
                        "peiyang": role.get("peiyang"),
                        "can_zeshi": not reason, "zeshi_reason": reason,
                        "can_lichu": can_lichu,
                        "lichu_reason": "" if can_lichu else str(lichu_info),
                    })
                teachers = [{"id": role.get("id"), "name": role.get("name"),
                             "icon": _icon_url(role.get("icon")),
                             "wenxue": role.get("wenxue"), "zhili": role.get("zhili"),
                             "daode": role.get("daode")}
                            for role in _act.zeshi_teachers(deep)]
                self._json({"ok": True, "source": src, "princes": out, "teachers": teachers})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/map":
            # 大地图（势力分布 + 军团 + 出征闸门 + **场景地图布局**）。
            # `layout` 来自 mapgen（mirror/.../assets/map/*.json，实测 78×50=3900 格 / 153 城）；
            # 势力归属仍取存档 cityMap（地图文件的 cityList 没有 guishu）。
            try:
                import mapview as _mv
                import mapgen as _mg
                deep, src = _deep_state()
                st = _mv.map_state(deep)
                q = urllib.parse.parse_qs(url.query or "")
                st["layout"] = _mg.layout(deep, (q.get("scene") or [None])[0])
                self._json({"ok": True, "source": src, **st})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/prisoners":
            # 衙门 · 天牢：在押人犯 + 罪名表（下狱用）+ 可否下狱的候选朝臣。
            # 口径见 actions.py「衙门 · 天牢」段（ROLE_TYPE.FAN_REN=214 实证）。
            try:
                deep, src = _deep_state()
                self._json({"ok": True, "source": src, **_prison_state(deep)})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/endgame":
            # 结局 / 评分（原版 newEndScore + endScore + getNewEmper，见 endgame.py）
            try:
                import endgame as _eg
                deep, src = _deep_state()
                rep = _eg.summary(deep)
                rep["source"] = src
                self._json({"ok": True, **rep})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/time":
            # 时辰 / 体能（F 项）：时段、今日剩余步数、体力与体能换算
            try:
                import timesys as _ts
                deep, src = _deep_state()
                self._json({"ok": True, "source": src, **(_ts.time_state(deep))})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/halls":
            # 西殿学习类宫殿（藏书阁/习武场/琴音楼）：四维 + 体力 + 可否学
            try:
                import halls as _hl
                deep, src = _deep_state()
                self._json({"ok": True, "source": src, **(_hl.halls_state(deep))})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/memorials":
            # 奏折库（`SaveDataType.ZOU_ZHE=44`）：原版折子实体，与「御案 pending」是两回事。
            # `?gate=palace|morning` 走朝堂/早朝筛选（口径见 memorials.palace / gate_report）。
            # 每行附 `buttons`（原版 `ZouZheInfo.setBtns` 的按钮集，`func` 已换成 `act`）。
            try:
                import memorials as _mem
                deep, src = _deep_state()
                q = urllib.parse.parse_qs(url.query or "")
                mode = (q.get("gate") or [""])[0]
                if mode == "palace":
                    rows = _mem.palace(deep)
                elif mode == "morning":
                    rows = [r for r in _mem.listing(deep, keep=999) if r["早朝"]]
                else:
                    rows = _mem.listing(deep)
                bag = _mem._bag_raw(deep)
                for r in rows:
                    rec = bag.get(str(r.get("uid")))
                    r["buttons"] = _mem.buttons_for(deep, rec)["btns"] if rec else []
                self._json({"ok": True, "source": src, "gate": mode or "all",
                            "report": _mem.gate_report(deep),
                            "total": len(rows), "rows": rows})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/ill":
            # 太医院点选用：病人（`shengbing` > 0）+ 御医（**type=5 TAI_YI**）。
            # ⚠ 两处曾错：① `shengbing` 是 **int**（原版 getValue(126)||0）不是 list；
            #   ② 御医是 ROLE_TYPE.TAI_YI=**5**，不是 9（9 是内廷）。
            #   病级必须经 `disease[id].lv` 换算，等级由 `exp` 反查 level 表。
            try:
                import actions as _act
                deep, src = _deep_state()
                dm = ((deep or {}).get("roleManagr") or {}).get("dataMap") or []
                out = []
                for r in dm:
                    if not isinstance(r, dict) or not r.get("name"):
                        continue
                    ill = isinstance(r.get("shengbing"), (int, float)) and r["shengbing"] > 0
                    if r.get("type") == 5 or ill:
                        out.append({
                            "id": r.get("id"), "name": r.get("name"),
                            "type": r.get("type"),
                            "shengbing": r.get("shengbing") or 0,
                            "bingLv": _act._bing_lv(r),
                            "yishu": r.get("yishu"),
                            "exp": r.get("exp"),
                            "yishuLv": _act._yishu_lv(r),
                            "shouming": r.get("shouming"),
                        })
                self._json({"ok": True, "roles": out})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/city":
            # 城中人物事件：130 条 jingCheng_RoleMap，按场景分组。
            # NPC 名取自 `cd_npcRole.npc[id].name`；id 是 **NPC 类型 id**（原版语义），
            # 不是事件 id —— 曾误当事件 id 找表，全档查无。
            try:
                import cityevent as _ce
                deep, src = _deep_state()
                self._json({"ok": True, "src": src,
                            "summary": _ce.summary(deep),
                            "events": _ce.events_of(deep)})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/wulin":
            # 武林人物成长：等级 / 称号 / 门派职务 / 名望 / 入朝态度。
            # 等级按 exp 无关，读 `wuLinLv`；名望口径见 wulin.fame_note()。
            try:
                import wulin as _wl
                deep, src = _deep_state()
                dm = ((deep or {}).get("roleManagr") or {}).get("dataMap") or []
                people = []
                for r in dm:
                    if not isinstance(r, dict) or not r.get("name"):
                        continue
                    p = _wl.profile(r)
                    if p:
                        people.append(p)
                self._json({"ok": True, "src": src,
                            "dist": _wl.level_distribution(deep),
                            "people": people})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/state/rumors":
            # 江湖传闻：存档已有 + 按模板现生成一条（不写档，只预览）。
            try:
                import random as _rnd
                import rumor as _rm
                import wulin as _wl
                deep, src = _deep_state()
                dm = ((deep or {}).get("roleManagr") or {}).get("dataMap") or []
                wl = [r for r in dm if isinstance(r, dict) and _wl.is_wulin(r)]
                sample = ""
                if wl:
                    g = _rnd.Random(0)
                    sample = _rm.rumor_for_role(g.choice(wl), wl, g)
                self._json({"ok": True, "src": src,
                            "rumors": _rm.current_rumors(deep),
                            "sample": sample})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path.startswith("/api/state/npc/"):
            # NPC 路人对话：GET /api/state/npc/<npcId> 返回一条可达对话路径。
            # 走 cd_npcRoleDialogue（**不是** cd_jingChengNpcDialog，后者只装游者评点）。
            try:
                import urllib.parse as _up
                import npcTalk as _nt
                nid = _up.unquote(path[len("/api/state/npc/"):])
                try:
                    nid = int(nid)
                except ValueError:
                    self._json({"error": "npcId 必须是整数"}, 400)
                    return
                res = _nt.play(nid)
                self._json({"ok": True, "npcId": nid, "text": _nt.text_of(res),
                            **res})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/turn/preview":
            # 月度结算试算（**不写档**）：在解码副本上跑一个月，回步骤与结算。
            try:
                import copy as _copy
                import monthly as _m
                import timesys as _ts
                import save_store as ss
                from yzg2_agent import audience as _audience
                with _audience.month_advance_guard():
                    deep, src = _deep_state()
                    slot = ss.active_slot()
                    doc = ss.load(slot) if slot else None
                    audiences = _audience.pending_audiences(slot, deep)
                adv = qs.get("advance", ["1"])[0] not in ("0", "false", "no")
                if adv:
                    out = _ts.advance_month(deep, apply=False)["月结"]
                else:
                    out = _m.run(_copy.deepcopy(deep), advance_clock=False,
                                 apply=False, strict=True)
                self._json({"ok": True, "source": src, "slot": slot,
                            "rev": (doc or {}).get("rev"), "audiences": audiences, **out})
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/newgame/emperors":
            # 历史模式·皇帝卡列表（cd_huangdi 档案 × cd_card__zdyz 帝卡）
            try:
                import history as _hist
                qs = urllib.parse.parse_qs(url.query or "")
                lv = qs.get("level", [None])[0]
                lv = int(lv) if lv not in (None, "", "null") else None
                qy = qs.get("quality", [None])[0]
                qy = int(qy) if qy not in (None, "", "null") else None
                self._json({"ok": True,
                            "levels": _hist.list_levels(),
                            "list": _hist.list_emperors(level=lv, quality=qy)})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/newgame/emperor":
            # 单张皇帝卡详情
            try:
                import history as _hist
                qs = urllib.parse.parse_qs(url.query or "")
                eid = qs.get("id", [None])[0]
                if eid is None:
                    self._json({"ok": False, "error": "缺少 id"}, 400); return
                self._json({"ok": True, "emperor": _hist.emperor_of(int(eid))})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/newgame/modes":
            # 建号·模式列表（原版 ModeUI 九档：自由/菜鸟/禁苑/后宋/历史/自定义/挑战/剧情/专家）
            try:
                import newgame as ng
                self._json({"ok": True, "list": ng.list_modes()})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/newgame/difficulties":
            # 建号·难度列表（原版 GameDifficultyUI 六档，数值逐字搬 cd_juqing__difficulty）
            try:
                import newgame as ng
                self._json({"ok": True, "list": ng.list_difficulties()})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/newgame/setup":
            # 建号·默认设置（给 EraSettingUI 预填当前模板档的年号/国号/姓氏/字辈）
            try:
                import newgame as ng          # noqa: F401
                import save_store as ss
                slot = ss.active_slot() or ss.DEFAULT_SLOT
                deep, _src = ss.deep_state_from_store()
                uim = (deep or {}).get("UserInfoManager") or {}
                self._json({"ok": True, "template": slot, "current": {
                    k: uim.get(k) for k in
                    ("guohao", "_nianhao", "xing", "zibei", "nandu", "icon", "sex")
                    if uim.get(k) is not None}})
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/actions/quota":
            try:
                agent = qs.get("agent", ["chancellor"])[0]
                target = int(qs.get("target", ["0"])[0] or 0)
                action = qs.get("action", ["adjust_loyalty"])[0]
                self._json(_action_quota(agent, target, action))
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/actions/pending":
            try:
                self._json(_pending_actions())
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        elif path.startswith("/assets/"):
            self._static(path[len("/assets/"):])

        else:
            self._json({"error": "not found", "path": path}, 404)

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        path = url.path
        if not self._authed(path):
            return

        if path == "/api/chat":
            body = self._body_json()
            self._sse_stream(_chat_events(body))

        elif path == "/api/settings/models":
            try:
                self._json(llm_config.fetch_models(self._body_json()))
            except (ValueError, RuntimeError) as e:
                self._json({"ok": False, "error": str(e), "reason": str(e)}, 400)

        elif path == "/api/settings":
            try:
                settings = llm_config.save(self._body_json())
                updated_agents = _refresh_runtime_llms()
                self._json({"ok": True, "settings": settings, "applied": True,
                            "updated_agents": updated_agents, "health": _llm_health(),
                            "message": "模型设置已保存并应用，人物对话记忆已保留"})
            except ValueError as e:
                self._json({"ok": False, "error": str(e), "reason": str(e)}, 400)
            except OSError as e:
                self._json({"ok": False, "error": f"保存设置失败：{e}", "reason": str(e)}, 500)

        elif path == "/api/turn/advance":
            # 与耗时行动跨过深夜共用世界结算，版本以玩家确认的预览为准。
            import save_store as ss
            import state_decoder as _sd
            import timesys as _ts
            from yzg2_agent import audience as _audience
            body = self._body_json()
            try:
                with _approval_lock, _audience.month_advance_guard():
                    slot = ss.active_slot() or ss.DEFAULT_SLOT
                    if body.get("expect_slot", slot) != slot:
                        raise ss.SaveConflict("活动档已切换，请重新读取结算预览")
                    doc = ss.load(slot)
                    if not doc:
                        self._json({"ok": False, "reason": "无活动档"}); return
                    if (body.get("expect_rev") is not None
                            and body["expect_rev"] != doc["rev"]):
                        raise ss.SaveConflict("王朝进度已更新，请重新读取结算预览")
                    if _staged_rows():
                        self._json({"ok": False, "reason": "御案尚有拟办，请先批阅再推进"}, 409)
                        return
                    arch = dict(doc["arch"])
                    dk = ss.data_key_of(arch)
                    deep = _sd.decode_state(arch[dk])
                    _audience.require_settled(slot, deep)
                    elapsed = _ts.advance_month(deep)
                    out = elapsed["月结"]
                    _sd.compress_state(deep)
                    arch[dk] = _sd.encode_state(deep)
                    doc = ss.save(slot, arch, label=doc.get("label") or "",
                                  op="turn_advance", expect_rev=doc["rev"])
                _push_event({"type": "state_changed", "rev": doc.get("rev"),
                             "note": f"月份推进至 {out['report']['year']}年"
                                     f"{out['report']['month'] + 1}月（rev {doc.get('rev')}）",
                             "t": time.time()})
                _announce_month(out, slot, doc.get("rev"))
                self._json({"ok": True, "slot": slot, "rev": doc.get("rev"),
                            "time": elapsed, **out})
            except _audience.PendingAudience as e:
                self._json({"ok": False, "pending_audience": True,
                            "reason": e.reason, "audiences": e.audiences}, 409)
            except ss.SaveConflict as e:
                self._json({"ok": False, "conflict": True, "reason": str(e)}, 409)
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/newgame/create":
            # 建号·落盘（原版建号流程的终点）：校验设置 → 克隆模板 → 改开局项 → save_store.save
            try:
                import newgame as ng
                body = self._body_json()
                res = ng.new_game(body.get("setup") or body,
                                  slot=body.get("slot"), template=body.get("template"))
                _push_event({"type": "state_changed",
                             "note": f"新档「{res.get('label')}」已立（{res.get('nandu_name')}，"
                                     f"{res.get('slot')}）", "t": time.time()})
                self._json(res)
            except Exception as e:
                name = type(e).__name__
                # NewGameError 是用户可读的建号校验失败，按 400 回；其余 500
                code = 400 if name == "NewGameError" else 500
                self._json({"ok": False, "error": str(e), "kind": name}, code)

        elif path == "/api/actions/stage":
            # 直办拟办（不走 agent 口谕）：前端二级界面构造 intent，
            # 这里校验权限+边界+月额，落御案 pending，返回奏折卡片供前端朱批。
            # 口径与 agent 拟办完全同源（actions.validate / world_edit.stage_write）。
            body = self._body_json()
            self._json(_stage_direct(body))

        elif path == "/api/actions/approve":
            body = self._body_json()
            rev = body.get("expect_rev")
            self._json(_act_on_pending(True, body.get("note", ""),
                                       expect_rev=rev if rev is not None else None,
                                       intents=body.get("intents"), slot=body.get("slot")))

        elif path == "/api/actions/reject":
            body = self._body_json()
            self._json(_act_on_pending(False, body.get("note", ""),
                                       intents=body.get("intents"), slot=body.get("slot")))

        elif path == "/api/scene/enter":
            # 进场景（原版 setCurrentScene 链 73→72→专有 node + LuRen 层）。
            # 真落档：卡事件 deltas（已考证 opcode）+ 场景路人冷却首触。
            # 返回 encounters：本场可召对的个体（kind=role 有 role_id/ref，kind=event 有 narration）。
            import plotevent as _pe
            import timesys as _ts
            body = self._body_json()
            scene = (body.get("scene") or "").strip()
            if not scene:
                self._json({"ok": False, "reason": "缺少 scene"}, 400); return

            def _go(deep):
                return _pe.enter_scene(deep, scene)

            try:
                res = _pe.commit(_go, op="scene_enter",
                                 note=f"进{scene}：剧情节点+场景个体",
                                 skip_unchanged=True, include_deep=True)
                if not res.get("ok"):
                    self._json(res, 400); return
                out = {"encounters": [], "cards": [], "deep_uim": None}
                for rep in (res["result"] or {}).get("cards") or []:
                    out["cards"].append({
                        "node": rep.get("node"), "comment": rep.get("comment"),
                        "fired": [{"id": c.get("id"), "name": c.get("name"),
                                   "comment": c.get("comment"),
                                   "desc": c.get("desc") or c.get("desc1"),
                                   "deltas": c.get("deltas")} for c in rep.get("fired") or []],
                        "unknown_ops": sorted({u.get("op") for u in (rep.get("unknown_ops") or [])}),
                    })
                deep = res.get("deep")
                if isinstance(deep, dict):
                    out["deep_uim"] = deep.get("UserInfoManager")
                out["encounters"] = (res["result"] or {}).get("encounters") or []
                uim = out["deep_uim"] or {}
                _push_event({"type": "scene_entered",
                             "note": f"驾临{scene}，遇{len(out['encounters'])}起",
                             "t": time.time()})
                self._json({**res, "result": out,
                            "time": {"year": uim.get("year"),
                                     "month": uim.get("month"),
                                     "time": uim.get("time")}})
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/scene/encounter/open":
            # 点开一条 encounter（原版点击路人的 touch：cool 冷却 + count 记账）。
            # 返回该个体的召对入口（role_ref）+ 事由 + 旁白（叙事首句，原版对白树头节点）。
            import plotevent as _pe
            body = self._body_json()
            lid = body.get("luren_id")
            if lid is None:
                self._json({"ok": False, "reason": "缺少 luren_id"}, 400); return

            def _go(deep):
                enc = {"luren_id": lid}
                touch = _pe.luren_touch(deep, lid) or {}
                # 重新生成该个体的完整信息（含真人姓名/旁白）
                # luren.palace 存的是 luren_palace 行 id → 先映射回场景 palace id
                lr = _pe._table("cd_luRen__luren").get(int(lid)) or {}
                lp = (lr.get("palace") or [])
                lprow = _pe._table("cd_luRen__luren_palace").get(int(lp[0])) if lp else None
                pid = (lprow or {}).get("palace")
                encs = (_pe.luren_for_palace(deep, pid, include_ids=[lid])
                        if pid is not None else [])
                hit = next((e for e in encs if e.get("luren_id") == int(lid)), None)
                if hit:
                    enc = hit
                enc["task"] = _pe.task_of(deep, enc)
                role = _pe._find_role(deep, enc.get("role_id")) if enc.get("role_id") is not None else None
                if role:
                    enc["narration"] = _pe.role_bio(role)
                    enc["role_ref"] = f"role:{role.get('id')}"
                else:
                    enc["narration"] = _pe.narrate(deep, int(lid)).get("text") or ""
                enc["touched"] = touch
                return enc

            try:
                res = _pe.commit(_go, op="luren_touch",
                                 note=f"点击路人 #{lid}")
                if not res.get("ok"):
                    self._json(res, 400); return
                self._json(res)
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/scene/encounter/narrate":
            # 对白树展示节点（原版 DialogueScene 展开）：落 preReward+contentReward，
            # 返回 {id,text,btns[[文案,nextId]],nextId,ended,deltas,role}。
            import plotevent as _pe
            body = self._body_json()
            lid = body.get("luren_id")
            if lid is None:
                self._json({"ok": False, "reason": "缺少 luren_id"}, 400); return

            def _go(deep):
                return _pe.walk_node(deep, int(lid), body.get("node_id"))

            try:
                res = _pe.commit(_go, op="luren_narrate",
                                 note=f"路人 #{lid} 对白展开")
                if not res.get("ok"):
                    self._json(res, 400); return
                self._json(res)
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/scene/encounter/choose":
            # 对白树选项（原版按钮分支）：落当前节点 reward，跟进 nextId，
            # 返回下一节点（含其 pre/contentReward 落账）。btn_index=-1 跟 nextId。
            import plotevent as _pe
            body = self._body_json()
            lid, nid = body.get("luren_id"), body.get("node_id")
            if lid is None or nid is None:
                self._json({"ok": False,
                            "reason": "缺少 luren_id / node_id"}, 400); return

            def _go(deep):
                return _pe.walk_choose(deep, int(lid), int(nid),
                                       int(body.get("btn_index", -1)))

            try:
                res = _pe.commit(_go, op="luren_choose",
                                 note=f"路人 #{lid} 节点 {nid} 抉择")
                if not res.get("ok"):
                    self._json(res, 400); return
                _push_event({"type": "state_changed", "rev": res.get("rev"),
                             "note": f"剧情抉择已录（路人 #{lid}）",
                             "t": time.time()})
                self._json(res)
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/scene/press":
            # node77 按钮钩子（原版点击功能按钮触发卡组）：body {scene, btn_id}。
            import plotevent as _pe
            body = self._body_json()
            scene, btn = body.get("scene"), body.get("btn_id")
            if scene is None or btn is None:
                self._json({"ok": False,
                            "reason": "缺少 scene / btn_id"}, 400); return

            def _go(deep):
                return _pe.trigger_card_group(deep, 77,
                                              ctx={"args": body.get("btn_id")})

            try:
                res = _pe.commit(_go, op="scene_press",
                                 note=f"{scene} 按钮 {btn}（node77）")
                if not res.get("ok"):
                    self._json(res, 400); return
                rep = res.get("result") or {}
                out = {"fired": [{"id": c.get("id"), "name": c.get("name"),
                                  "comment": c.get("comment"),
                                  "desc": c.get("desc") or c.get("desc1"),
                                  "deltas": c.get("deltas")}
                                 for c in rep.get("fired") or []],
                       "pool": rep.get("pool"),
                       "unknown_ops": sorted({u.get("op") for u in (rep.get("unknown_ops") or [])})}
                self._json({**res, "result": out})
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/stage/settle":
            self._json(_settle_audience(self._body_json()))

        elif path == "/api/memorials/deal":
            # 朱批：点折子上的按钮（原版 `ZouZheInfo.btnCallBack`）。
            # `look` 类只置 see（不结案）；其余置 pi=1 并清空 btns（折子入已批）。
            # 这是**写档**操作，故必须是 POST，且走 expect_rev 防并发覆盖。
            import memorials as _mem
            import save_store as ss
            import state_decoder as _sd
            body = self._body_json()
            try:
                slot = ss.active_slot() or ss.DEFAULT_SLOT
                doc = ss.load(slot)
                if not doc:
                    self._json({"ok": False, "reason": "无活动档"}); return
                want = body.get("expect_rev")
                if want is not None and want != doc.get("rev"):
                    self._json({"ok": False, "conflict": True,
                                "rev": doc.get("rev"), "expect_rev": want}, 409); return
                arch = doc["arch"]
                dk = next(a for a in arch if a.startswith("data_"))
                deep = _sd.decode_state(arch[dk])
                uid = body.get("uid")
                if body.get("read_only"):
                    out = _mem.read(deep, uid)
                else:
                    out = _mem.deal(deep, uid, body.get("act"))
                if out.get("ok"):
                    _sd.compress_state(deep)
                    arch[dk] = _sd.encode_state(deep)
                    doc = ss.save(slot, arch, label=doc.get("label") or "",
                                  op="memorial_deal", expect_rev=doc.get("rev"))
                    _push_event({"type": "state_changed", "rev": doc.get("rev"),
                                 "note": f"朱批：折 #{uid} {out.get('处置') or '阅'}",
                                 "t": time.time()})
                    out["rev"] = doc.get("rev")
                self._json(out, 200 if out.get("ok") else 400)
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

        elif path == "/api/save/clear-turn-gates":
            # 手动松闸：把上朝回合闸（noShangChaouiHe/noStudyHuiHe/noYiHongYuanHuiHe）清 0。
            # 常态由 actions.clear_turn_gates 在「天色回到白天」时自动清；这条只作兜底：
            # 存档里的 time 停在夜间（原版未推进）而玩家确已过了一天时，用它强行放行。
            import actions, save_store as ss, state_decoder as _sd
            try:
                slot = ss.active_slot() or ss.DEFAULT_SLOT
                doc = ss.load(slot)
                if not doc:
                    self._json({"ok": False, "error": "无活动档"}); return
                arch = doc["arch"]
                dk = next(a for a in arch if a.startswith("data_"))
                state = _sd.decode_state(arch[dk])
                uim = state.setdefault("UserInfoManager", {})
                cleared = [g for g in actions.TURN_GATES if (uim.get(g) or 0) == 1]
                for g in actions.TURN_GATES:
                    uim[g] = 0
                for k in ("_turn_seq", "noStudyHuiHe_day", "noYiHongYuanHuiHe_day"):
                    uim.pop(k, None)
                if cleared:
                    _sd.compress_state(state)
                    arch[dk] = _sd.encode_state(state)
                    doc = ss.save(slot, arch, label=doc.get("label") or "",
                                  op="clear_turn_gates", expect_rev=doc.get("rev"))
                self._json({"ok": True, "cleared": cleared, "slot": slot,
                            "rev": doc.get("rev")})
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"})

        elif path == "/api/dev/reset-quota":
            # 仅开发/测试用：清空本月月额记账（月额含"具奏即占额"，
            # 反复跑 e2e 会把候选池耗光）。生产（非 mock、未显式开放）一律 403。
            if not (MOCK_MODE or os.environ.get("YZG2_ALLOW_DEV_ROUTES") == "1"):
                self._json({"error": "dev route disabled"}, 403)
                return
            import actions
            try:
                if os.path.exists(actions.JOURNAL):
                    os.remove(actions.JOURNAL)
                self._json({"ok": True, "cleared": actions.JOURNAL})
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"})

        elif path == "/api/dev/clear-pending":
            # 仅开发/测试用：清空御案（pending_write.json + pending_queue/*）。
            # reject 只清 pending 不清 queue，queue 弹出后 pendCount 虚高，e2e 退朝闸会被卡。
            if not (MOCK_MODE or os.environ.get("YZG2_ALLOW_DEV_ROUTES") == "1"):
                self._json({"error": "dev route disabled"}, 403)
                return
            import world_edit as we
            cleared = {"pending": False, "queue": 0}
            try:
                if os.path.exists(we.PENDING):
                    os.remove(we.PENDING)
                    cleared["pending"] = True
                qdir = we.QUEUE
                if os.path.isdir(qdir):
                    for f in os.listdir(qdir):
                        if f.endswith(".json"):
                            os.remove(os.path.join(qdir, f))
                            cleared["queue"] += 1
                self._json({"ok": True, **cleared})
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"})

        elif path == "/api/save/import":
            import save_store as ss
            body = self._body_json()
            try:
                doc = ss.import_from_captures(
                    body.get("slot") or ss.DEFAULT_SLOT,
                    force=bool(body.get("force")))
                self._json({"ok": True, "imported": bool(doc),
                            "rev": (doc or {}).get("rev"),
                            "label": (doc or {}).get("label")})
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"})

        elif path.startswith("/api/save/") and path.endswith("/activate"):
            # 读档/切档：把活动档指针指向该槽（原版紫宸殿「读档」语义）。
            # 此后 /api/state/*、御笔写回等全部跟随新档。
            import save_store as ss
            slot = urllib.parse.unquote(
                path[len("/api/save/"):-len("/activate")]).rstrip("/")
            try:
                ss.set_active(slot)
                doc = ss.load(slot) or {}
                _push_event({"type": "state_changed", "rev": doc.get("rev"),
                             "note": f"读档：{slot}", "t": time.time()})
                self._json({"ok": True, "active": slot,
                            "rev": doc.get("rev"),
                            "label": doc.get("label") or ""})
            except Exception as e:
                self._json({"ok": False, "slot": slot,
                            "error": f"{type(e).__name__}: {e}"}, 404)

        elif path.startswith("/api/save/") and path.endswith("/rollback"):
            import save_store as ss
            slot = urllib.parse.unquote(
                path[len("/api/save/"):-len("/rollback")]).rstrip("/")
            body = self._body_json()
            try:
                doc = ss.rollback(slot or ss.DEFAULT_SLOT, body.get("name"))
                self._json({"ok": True, "slot": doc.get("slot"),
                            "rev": doc.get("rev")})
            except Exception as e:
                self._json({"ok": False, "error": f"{type(e).__name__}: {e}"})

        elif path.startswith("/api/save/") and path.endswith("/delete"):
            # 删档（G 项）：不可逆，请求体必须带 confirm == 槽名，防误点。
            import save_store as ss
            slot = urllib.parse.unquote(
                path[len("/api/save/"):-len("/delete")]).rstrip("/")
            body = self._body_json()
            if str(body.get("confirm") or "").strip() != slot:
                self._json({"ok": False, "slot": slot,
                            "error": "删档不可逆：请在 confirm 里写入档名以确认"}, 400)
            else:
                try:
                    rep = ss.delete(slot, confirm=True,
                                    keep_snapshots=bool(body.get("keep_snapshots")))
                    _push_event({"type": "state_changed", "note": f"删档：{slot}",
                                 "t": time.time()})
                    self._json({"ok": True, **rep})
                except Exception as e:
                    self._json({"ok": False, "slot": slot,
                                "error": f"{type(e).__name__}: {e}"}, 404)

        elif path == "/api/agents/reset":
            body = self._body_json()
            _drop_agent(body.get("role"), body.get("session_id") or "default")
            self._json({"ok": True})

        else:
            self._json({"error": "not found", "path": path}, 404)

    def log_message(self, fmt, *args):
        sys.stderr.write("[api] %s\n" % (fmt % args,))


class GameHTTPServer(ThreadingHTTPServer):
    # Page entry fetches several state panels while SSE stays connected. The
    # stdlib backlog of 5 drops loopback proxy bursts on Windows before handlers
    # can accept them; keep connection admission separate from game semantics.
    request_queue_size = 128


def serve(port: int = 8641, host: str = "127.0.0.1"):
    st = _ensure_store()
    if st.get("imported"):
        print(f"[chaotang-api] 老档已导入存档层：{st.get('slot')} rev={st.get('rev')}")
    elif st.get("error"):
        print(f"[chaotang-api] 存档层初始化警告：{st['error']}")
    srv = GameHTTPServer((host, port), ApiHandler)
    actual = srv.server_address[1]
    print(f"[chaotang-api] {'MOCK' if MOCK_MODE else 'LIVE'} 模式 "
          f"http://{host}:{actual}  (DELTA_MS={DELTA_MS})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


def main():
    ap = argparse.ArgumentParser(description="朝堂 HTTP 服务")
    ap.add_argument("--port", type=int, default=8641)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    serve(args.port, args.host)


if __name__ == "__main__":
    main()
