# -*- coding: utf-8 -*-
"""多智能体注册表: 每个智能体 = 人设 × 状态视图 × 扳机
新增智能体只需在 AGENTS 里加一条配置, 然后 python agents.py <id> 生成其专属简报
视图键引用 deep state 的顶层键; 表引用 tables/ 下切好的表名
官职生命周期(2026-09-13 逆向定案): spec["官职"] = OFFICER_GUAN_ZHI 数值 id(角色.guanzhi 字段),
  spec["职类"] = ROLE_TYPE 数值(1=CHENG_ZI 朝臣/9=NeiTin 内廷/5=TAI_YI 太医)。⚠️ guanzhi 数值在
  不同职类下指向不同官职表(officerGuanZhi/neitin/taiYiGuanZhi),如 11=太傅(朝臣) 也=司礼监掌印(内廷)
  也=太医院某职——解析任职者必须 (职类,官职) 二元组,单看 guanzhi 会绑错人(真档踩过)。
  任命 = guanzhi=官职id; 罢免 = 写回 0(赋闲); 死亡 = 其人离开 dataMap——三者 holder_of 全覆盖。
  任职者在 → 正常奏对(persona 注入其人); 空缺 → 空缺态(chat 短路话术) + 动作停权(validate 拒)。
  多人同衔取第一个(有人担任即在任); YZG2_OFFICE_BIND env 可覆写官职 id(测试/运维,职类仍取 spec)。
"""
import glob, json, os, time

ROOT = os.environ.get("YZG2_ROOT") or os.path.dirname(os.path.abspath(__file__))
BRIEFS = os.path.join(ROOT, "briefs")

AGENTS = {
    # ---- 已实现的基准 ----
    "chancellor": {
        "名号": "丞相",
        "官职": 13,                          # OFFICER_GUAN_ZHI.ChengXiang(真档: 李善长在任)
        "职类": 1,                           # ROLE_TYPE.CHENG_ZI 朝臣 → officerGuanZhi 表
        "人设表": "cd_Actors__mingchen",   # 绑定玩家任命的名臣 → persona 卡
        "视图": ["UserInfoManager", "roleManagr", "cityMap", "paixiData", "guanZhiData", "shiLiMap"],
        "朝臣过滤": ["zhiwu", "loyal", "paixi"],
        "算块": ["现任重臣", "官职空缺", "俸禄税制", "人事变动", "朱批近录", "君臣旧账", "朝会议程"],
        "扳机": ["month_tick", "war", "tanFang", "keju"],
        "口吻": "局势判断→建议→请陛下圣裁;白话为先,数字与建议直说,文言只作见礼请安的点缀",
    },
    # ---- 示例: 兵部尚书 (军事视图) ----
    "bingbu": {
        "名号": "兵部尚书",
        "官职": 5,                           # OFFICER_GUAN_ZHI.BingBu
        "职类": 1,                           # 朝臣口径(内廷 5=御用监掌印,太医 5=太医院职,别混)
        "人设表": "cd_Actors__mingchen",
        "视图": ["roleManagr", "cityMap", "fightData", "chuZhenData", "shiLiMap", "userjunTuan", "warData"],
        "朝臣过滤": ["兵部", "将军", "游击", "总兵", "都督"],
        "算块": ["现任重臣", "君臣旧账", "朝会议程"],
        "扳机": ["war", "cityChange", "month_tick"],
        "口吻": "军情奏报→兵力对比→进退方略;白话为先,兵额军情直说,文言只作点缀",
    },
    # ---- 示例: 史官 (叙事视图, 读本纪数据) ----
    "shiguan": {
        "名号": "起居注史官",
        "官职": None,                        # 无官职体系(话术角色), 恒活
        "人设表": None,                     # 无名臣绑定, 固定人设
        "固定人设": "秉笔直书的起居注史官, 只记录不评论, 偶尔引用先帝旧事",
        "视图": ["UserInfoManager", "roleManagr", "EventLockMap", "deadMap", "benji"],
        "附加数据": {"本纪": "schema_capture/0912_232603_pid111.json"},
        "算块": ["现任重臣", "朱批近录", "人事变动", "君臣旧账", "朝会议程"],
        "扳机": ["month_tick", "death", "war", "marriage"],
        "口吻": "史笔记录体, 「某年某月, 帝…」;浅近文言, 忌生僻典故, 每条后附白话小注",
    },
    # ---- 示例: 太监总管 (宫廷视图) ----
    "taijian": {
        "名号": "司礼监掌印太监",
        "官职": 11,                          # neitin 表.司礼监掌印(职类 9 才指向它;朝臣 11=太傅)
        "职类": 9,                           # ROLE_TYPE.NeiTin 内廷
        "人设表": "cd_Actors__mingchen",
        "视图": ["palaceData", "UserInfoManager", "roleManagr", "nvguanData", "houGongDiaoChaData"],
        "朝臣过滤": [],
        "算块": ["现任重臣", "派系版图", "君臣旧账", "朝会议程"],
        "扳机": ["month_tick", "palace", "feizi", "health"],
        "口吻": "伺候体己话, 打探消息, 提醒圣体;要紧消息用大白话说清, 别绕文",
    },
    # ---- 御史中丞 (监督视角: 弹劾玩法初版) ----
    "yushi": {
        "名号": "御史中丞",
        "官职": 29,                          # 御史中丞(四品,编制1;游戏内上朝弹劾贪污者即此职)
        "职类": 1,                           # 朝臣口径(t1)
        "人设表": "cd_Actors__mingchen",
        "视图": ["UserInfoManager", "roleManagr", "paixiData"],
        "算块": ["现任重臣", "弹劾素材", "朱批近录", "君臣旧账", "朝会议程"],
        "扳机": ["month_tick", "chufa", "paixi_case"],
        "口吻": "弹劾奏报→证据罗列→请陛下圣裁;白话为先, 赃私数目与证据直说, 文言只作点缀",
    },
    # ---- 可继续扩展 ----
    # "hubu":    户部尚书  视图: money/cityMap(民心税收)
    # "ditanmei":敌国谋士  视图: shiLiMap(他国) — 唯一立场与玩家对立的智能体
    # "taifu":   太傅      视图: 子女/传承数据
}

def load_agent(agent_id):
    a = AGENTS.get(agent_id)
    if not a:
        raise SystemExit(f"未知智能体: {agent_id}, 可选: {list(AGENTS)}")
    return a

def office_of(agent_id):
    """智能体绑定的官职 id(guanzhi 数值); env YZG2_OFFICE_BIND 优先(测试/运维覆写)"""
    try:
        eb = json.loads(os.environ.get("YZG2_OFFICE_BIND", "") or "{}")
    except Exception:
        eb = {}
    if agent_id in eb:
        v = eb[agent_id]
        return None if v is None else int(v)
    v = AGENTS.get(agent_id, {}).get("官职")
    return None if v is None else int(v)

def role_type_of(agent_id):
    """智能体绑定的职类(ROLE_TYPE 数值,决定 guanzhi 指向哪张官职表); 不随 env 覆写"""
    return AGENTS.get(agent_id, {}).get("职类")

def holder_of(deep, office, role_type=None):
    """按 (职类, guanzhi) 找任职者; 空缺返回 None。
    ⚠️ 必须二元组匹配: guanzhi 数值在不同职类下指向不同官职表(11=太傅/司礼监掌印/太医院职)。
    罢免=guanzhi 写回 0、死亡=其人离开 dataMap——两种情况这里都自然查无此人。
    多人同衔取第一个: 语义是「此职有人担任即在任」。"""
    if office is None:
        return None
    from core.role_state import is_present
    for r in ((deep or {}).get("roleManagr") or {}).get("dataMap") or []:
        if not is_present(r) or r.get("guanzhi") != office:
            continue
        if role_type is not None and r.get("type") != role_type:
            continue
        return r
    return None

# 视图压缩白名单: 原始城池条目 ~180 字段、角色全字段几十键,直接进视图就是 1.1MB,
# 工具返回被硬截(还能截断在 JSON 中间),briefs/*.json 兜底档更是上 MB —— LLM 读不完也读不快。
ROLE_FIELDS = ("id", "name", "type", "guanzhi", "zhiwu", "zhongcheng", "yexin", "paixi",
               "age", "wuli", "zhili", "meili", "tongshuai", "zhengzhi", "caiyi", "daode")
CITY_FIELDS = ("id", "name", "guishu", "_minxin", "zhian", "_zongbing", "_bingzhong",
               "renkou", "level", "fangyu", "wenhua", "shangye", "nongye")
SHILI_FIELDS = ("id", "name", "_diyi", "_bingzhong", "_jundui", "maxjundui", "_wenhua", "_guowang", "_xingge")
UIM_FIELDS = ("xing", "name", "huangwei", "zhili", "wuli", "meili", "jiankang", "kuaile",
              "money", "year", "season", "month", "guohao", "renkou")

def _pick(row, fields, scalar_only=True):
    if not isinstance(row, dict):
        return row
    out = {}
    for f in fields:
        v = row.get(f)
        if v is None:
            continue
        if scalar_only and not isinstance(v, (int, float, str, bool)):
            continue
        out[f] = v
    return out

def _compact_roles(rm, cap=12):
    """dataMap -> 两级视图: {"dataMap": 重臣详情 cap 名, "全员名籍": 全员紧凑行}。
    只给前几十名时臣工会凭史书底子杜撰当朝人物(真档踩过:答出档内不存在之人)——
    名籍 [id,名,职任,忠诚,野心] 一行约 27 字,数百人不过万余字,点名核对全靠它;
    详情只留在职险臣优先的重臣,其余要细节可检索名册(yzg2_roster name 参数)。"""
    out = {}
    if not isinstance(rm, dict):
        return rm
    for k, v in rm.items():
        if k != "dataMap" or not isinstance(v, list):
            out[k] = v
            continue
        rows = []
        for r in v:
            if not isinstance(r, dict) or not r.get("name"):
                continue
            row = {f: r[f] for f in ROLE_FIELDS if r.get(f) is not None}
            if not row.get("id"):
                continue
            zc, yx = row.get("zhongcheng"), row.get("yexin")
            risky = (yx or 0) > 40 and (zc if zc is not None else 100) < 70
            insvc = bool(row.get("guanzhi"))
            rows.append((0 if (insvc and risky) else 1 if risky else 2 if insvc else 3, row))
        rows.sort(key=lambda t: t[0])
        out["dataMap"] = [t[1] for t in rows[:cap]]
        out["全员名籍"] = [[r["id"], r["name"], r.get("zhiwu") or "",
                          r.get("zhongcheng"), r.get("yexin")] for _, r in rows]
    return out

def _compact_city(c):
    if not isinstance(c, dict):
        return c
    row = _pick(c, CITY_FIELDS)
    return row or c

def _office_names():
    """官职号 -> 名(朝臣表);offices_index 缺失时退空表(素材职名以号代,不致命)"""
    try:
        d = json.load(open(os.path.join(ROOT, "offices_index.json"), encoding="utf-8"))
        return {int(k): v.get("name") for k, v in ((d.get("offices") or {}).get("1") or {}).items()
                if isinstance(v, dict)}
    except Exception:
        return {}

def censor_cases(deep, top=8):
    """御史弹劾素材(只读推演,不写档): 贪墨疑点/忠野风险/派系版图/东厂近录/御史自察。
    口径全出自已逆向定案的机制(docs/gameplay/01-朝政百官.md):
      贪墨额 = 10×实权(shiling)×(100-道德)^2 —— 只列在职朝臣中道德偏低者,估算取整到万两;
      造反风险带 = (野心>80且忠诚<70) 或 (>60且<60) 或 (>40且<50);
      派系 = 南山/东海/西湖 三家(游戏内建,存档不落名,按角色行 paixi 归堆)。"""
    if not deep:
        return {}
    dm = ((deep.get("roleManagr") or {}).get("dataMap") or [])
    oname = _office_names()

    def _row(r):
        return {"名": r.get("name"), "官": oname.get(r.get("guanzhi")) or r.get("guanzhi"),
                "忠诚": r.get("zhongcheng"), "野心": r.get("yexin"),
                "道德": r.get("daode"), "派系": r.get("paixi")}

    in_office = [r for r in dm if isinstance(r, dict) and r.get("type") == 1
                 and r.get("guanzhi") and r.get("name")]
    tan, risk = [], []
    for r in in_office:
        row = _row(r)
        d_ = r.get("daode")
        if isinstance(d_, (int, float)) and d_ <= 60:
            sl = r.get("shiling") or 0
            row["估贪墨万两"] = round(10 * sl * (100 - d_) ** 2 / 10000)
            tan.append(row)
        zc, yx = r.get("zhongcheng"), r.get("yexin")
        if isinstance(zc, (int, float)) and isinstance(yx, (int, float)):
            if (yx > 80 and zc < 70) or (yx > 60 and zc < 60) or (yx > 40 and zc < 50):
                risk.append(row)
    tan.sort(key=lambda x: -x.get("估贪墨万两", 0))
    risk.sort(key=lambda x: -(x.get("野心") or 0))
    派系版图 = []
    for fid, fname in enumerate(("南山", "东海", "西湖")):
        members = [_row(r) for r in in_office if r.get("paixi") == fid]
        members.sort(key=lambda x: -(x.get("野心") or 0))
        派系版图.append({"派系": fname, "在职朝臣": len(members), "要员": members[:4]})
    rec = ((deep.get("paixiData") or {}).get("recorderList") or [])[-6:]
    东厂近录 = [{"案": x.get("params"), "涉派系": x.get("paixi")}
               for x in rec if isinstance(x, dict)]
    out = {"贪墨疑点": tan[:top], "忠野风险": risk[:top],
           "派系版图": 派系版图, "东厂近录": 东厂近录}
    h = holder_of(deep, 29, 1)
    if h:
        # 游戏机制: 中丞自身道德过低则上朝不作为——风宪官先正己身,故呈御览
        out["御史自察"] = {"现任": h.get("name"), "道德": h.get("daode"),
                          "忠诚": h.get("zhongcheng"), "野心": h.get("yexin")}
    return out

def current_court(deep):
    """现任重臣(身份自锚): 五阁臣所绑官职的现任者一览——阁臣自报家门、互称同僚皆有据,
    换档新朝名字自动跟上(人设里的现任名只作定档示例,以此块为准;空缺示(空缺),不冒认)。"""
    out = {}
    for aid, spec in AGENTS.items():
        off = office_of(aid)
        if off is None:
            continue
        h = holder_of(deep, off, role_type_of(aid))
        out[spec["名号"]] = (h or {}).get("name") or "(空缺)"
    return out


# 推演块(只读算块)注册表: spec["算块"] 按名取算器,通用 project() 之外的家伙什
BLOCKS = {"弹劾素材": censor_cases, "现任重臣": current_court}

def journal_digest(deep=None, top=8):
    """朱批近录(回响链): world_journal 尾部拟办 → 「某臣 拟 某事(对象)·候批/已领批」。
    候批判定(_still_pending): 意图仍在御案(pending_write/pending_queue)上=候朱批,已不在=已领批。
    阁臣下轮奏对由此听得到朝堂最近的处置/任免回声——弹劾处置(甲案)与任免(乙案)的回响出口。"""
    jp = os.path.join(ROOT, "world_journal.jsonl")
    if not os.path.isfile(jp):
        return []
    rows = []
    for line in open(jp, encoding="utf-8", errors="ignore"):
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("op") in ("rebase", "rollback"):
            continue
        rows.append((e.get("t"), e.get("op"), e.get("agent"), e.get("intent", {})))
    cut = _rebase_cutoff()
    if cut:   # 换档切面: 重挂基线前落账的拟办属前朝,不入本朝近录
        rows = [r for r in rows if (r[0] or 0) > cut]
    out = []
    ACT_DESC = {"chufa_case": "奏请处置弹劾案", "appoint": "荐任", "dismiss": "奏罢",
                "adjust_loyalty": "调整忠诚", "adjust_yeexin": "论野心", "adjust_paixi": "亲派系",
                "adjust_salary": "调俸禄", "adjust_tax": "调国税", "faction_action": "派系差事"}
    for t, op, agent, it in rows[-top:][::-1]:
        name = AGENTS.get(agent, {}).get("名号", agent or "?")
        tgt = it.get("target_name") or it.get("target_role") or ""
        if it.get("target_office"):
            tgt += f"({it['target_office']})"
        if not tgt and it.get("派系"):
            tgt = it["派系"] + "派"
        if op == "adjust_tax" and not tgt:
            tgt = "全国"
        verdict = it.get("verdict", "")
        desc = ACT_DESC.get(op, op)
        status = "候御笔" if _still_pending(t, it) else "已领批"
        when = time.strftime("%m-%d %H:%M", time.localtime(t)) if t else "?"
        out.append(f"{when} {name}{desc}:{tgt}{('·' + verdict) if verdict else ''}·{status}")
    return out

def _still_pending(t, intent):
    """该拟办是否仍在御案上(候朱批): pending_queue 与 pending_write 里的意图逐条对内容。"""
    def _in(doc):
        its = doc.get("intents") or ([doc.get("intent")] if doc.get("intent") else [])
        for it in its:
            if not isinstance(it, dict):
                continue
            if (it.get("t") == t or (it.get("action") == intent.get("action")
                                     and it.get("agent") == intent.get("agent")
                                     and it.get("target_role") == intent.get("target_role")
                                     and it.get("verdict", "") == intent.get("verdict", ""))):
                return True
        return False
    for p in [os.path.join(ROOT, "pending_write.json")] + \
             sorted(glob.glob(os.path.join(ROOT, "pending_queue", "q*.json"))):
        try:
            if _in(json.load(open(p, encoding="utf-8"))):
                return True
        except Exception:
            continue
    return False

def vacant_offices(deep, top=12):
    """官职空缺(乙案): 朝臣官册 ∩ 在任统计 → 空缺职清单,丞相荐人看缺一目了然。
    只列官册有名之职(赋闲 id=0 除外),在任按 (type=1,guanzhi) 计。"""
    if not deep:
        return {}
    oname = _office_names()
    held = {r.get("guanzhi") for r in (((deep.get("roleManagr") or {}).get("dataMap")) or [])
            if isinstance(r, dict) and r.get("type") == 1 and r.get("guanzhi")}
    vacant = [{"官职": n} for oid, n in sorted(oname.items()) if oid and oid not in held]
    return {"空缺职数": len(vacant), "空缺": vacant[:top]}

def salary_tax_view(deep, top=12):
    """俸禄税制(㉗㉘): 全国唯一税率 + 在职朝臣官职的现行俸档——丞相调俸调税的账本。
    俸档出 storageData 俸囊(键"3",缺省4=常俸),月俸=官职基俸×(1±档成)。"""
    if not deep:
        return {}
    import actions as _act
    uim = deep.get("UserInfoManager") or {}
    cur = uim.get("shuilv")
    cur = 2 if isinstance(cur, bool) or not isinstance(cur, int) else cur
    t = _act.TAX_TIERS.get(cur) or {}
    oname = _office_names()
    rows, seen = [], set()
    for r in ((deep.get("roleManagr") or {}).get("dataMap") or []):
        if not (isinstance(r, dict) and r.get("type") == 1 and r.get("guanzhi") and r.get("name")):
            continue
        off = r.get("guanzhi")
        if off in seen:
            continue
        seen.add(off)
        tier = _act._salary_tier_of(deep, off)
        pct = (_act.SALARY_TIERS.get(tier) or {}).get("percent") or 0
        base = (_act._OFFICER_TABLE.get(off) or {}).get("gongzi") or 0
        rows.append({"官职": oname.get(off) or off, "现任": r.get("name"),
                     "俸档": tier, "档名": _act._tier_name(pct),
                     "月俸约": int(round(base * (100 + pct) / 100.0))})
    rows.sort(key=lambda x: -x["月俸约"])
    return {"国税档": {"档": cur, "税率": "%s(%d%%)" % (t.get("name", "?"), t.get("value", 0))},
            "俸禄": rows[:top],
            "口径": "俸禄九档(0=减半俸,4=常俸,8=加倍半俸),一职一月一调;国税五档,一月一调"}

def faction_map(deep, top=4):
    """派系版图(㉙): 南山/东海/西湖三派在职人数与要员——司礼监遣差事的账本。
    派系存档不落名,按角色行 paixi 归堆(0/1/2 三家,与弹劾素材同口径)。"""
    if not deep:
        return {}
    oname = _office_names()
    dm = ((deep.get("roleManagr") or {}).get("dataMap") or [])
    三派 = []
    for fid, fname in enumerate(("南山", "东海", "西湖")):
        members = [r for r in dm if isinstance(r, dict) and r.get("paixi") == fid
                   and r.get("type") == 1 and r.get("guanzhi") and r.get("name")]
        members.sort(key=lambda r: -(r.get("yexin") or 0))
        三派.append({"派系": fname, "人数": len(members),
                     "要员": [{"名": r.get("name"), "官": oname.get(r.get("guanzhi")) or "",
                               "野心": r.get("yexin"), "忠诚": r.get("zhongcheng")} for r in members[:top]]})
    return {"三派": 三派,
            "差事": "打压/挑拨对派,离间/谋害对人;同差同人/同派一月一遣,御批后照指引于游戏内遣随从"}

def _live_events(tail=40):
    p = os.path.join(ROOT, "live_events.jsonl")
    if not os.path.isfile(p):
        return []
    try:
        lines = open(p, encoding="utf-8", errors="ignore").read().strip().splitlines()
    except Exception:
        return []
    out = []
    for ln in lines[-tail:]:
        try:
            out.append(json.loads(ln))
        except Exception:
            continue
    return out


def _since_rebase(evs):
    """换档切面: 最后一次「重挂基线」(live_diff 换档记号 key=rebase:*)之后的事件才算本朝——
    前朝的入朝/拜官/月事不串进新朝简报。窗口内无记号则全量(本朝未换过档)。"""
    for i in range(len(evs) - 1, -1, -1):
        if str(evs[i].get("type")) == "baseline" and str(evs[i].get("key", "")).startswith("rebase:"):
            return evs[i + 1:]
    return evs


def _rebase_cutoff():
    """最后一次重挂基线的时刻(unix 秒): 此前落账的拟办属前朝,不入本朝朱批近录。无则 None。"""
    for e in reversed(_live_events(tail=120)):
        if str(e.get("type")) == "baseline" and str(e.get("key", "")).startswith("rebase:"):
            try:
                return time.mktime(time.strptime(e.get("t"), "%Y-%m-%d %H:%M:%S"))
            except Exception:
                return None
    return None

def personnel_changes(deep=None, top=8):
    """人事变动(乙案): live_events 尾部人事类事件聚合(入朝/离场/拜官/去职/改任),近期一目了然。
    事件口径对齐 live_diff.diff(): type ∈ role_new/role_gone/appoint/dismiss;t 为字符串时刻。"""
    keep = ("role_new", "role_gone", "appoint", "dismiss")
    evs = [e for e in _since_rebase(_live_events(tail=80)) if str(e.get("type", "")) in keep]
    return [{"事": e.get("text"), "时": str(e.get("t") or "")[:10]}
            for e in evs[-top:]][::-1]

def court_agenda(deep, top=2):
    """朝会议程(丙案): 最新「新月至」之后的本月事件按域归堆——人事/军情/民生/风纪。
    五臣视图皆挂,朝会开场后各自有备而来。事件口径对齐 live_diff.diff()。
    换档切面: 重挂基线之后才算本朝(前朝月事不作本月之界)。"""
    evs = _since_rebase(_live_events(tail=60))
    recent = []
    for e in reversed(evs):
        if str(e.get("type", "")) == "month":
            break
        recent.append(e)
    recent.reverse()
    if not recent:
        return {}
    buckets = {"人事": ("role_new", "role_gone", "appoint", "dismiss"),
               "军情": ("war", "march"),
               "民生": ("city", "minxin_drop", "minxin_low", "zhian_low", "money"),
               "风纪": ("huangwei", "rebel_risk")}
    out = {}
    for dom, kinds in buckets.items():
        items = [e.get("text") or "" for e in recent if str(e.get("type", "")) in kinds]
        if items:
            out[dom] = items[-top:]
    return {"本月议题": out, "事数": len(recent)}

def court_memory_digest(deep=None, top=10):
    """君臣旧账(记性轮): 御笔准驳流水(court_memory.jsonl,插件自家 memory/)的近笔+本月统计。
    与「朱批近录」(拟办是否候批)不同,这里记的是**结果**——陛下准了什么、驳了什么,
    阁臣下轮奏对能带出「上月陛下曾驳臣此议」的旧账人情。"""
    try:
        import court_memory
        scope = None
        if isinstance(deep, dict):
            # 深度档多数不带运行时来源元数据；取不到钥匙时退回旧口径(只分朝)，
            # 传空 scope 反而会把全部旧账滤光。
            scope = (deep.get("_save_source") or "").split("@", 1)[0] or None
        return court_memory.digest(top, deep=deep, scope=scope)
    except Exception:
        return {"本月准": 0, "本月驳": 0, "近笔": []}

BLOCKS.update({"朱批近录": journal_digest, "官职空缺": vacant_offices,
               "人事变动": personnel_changes, "朝会议程": court_agenda,
               "君臣旧账": court_memory_digest,
               "俸禄税制": salary_tax_view, "派系版图": faction_map})

def attach_blocks(view, deep, spec):
    """把 spec 声明的推演块挂进视图(就地改 view 并返回)。只读,不碰存档。"""
    for name in spec.get("算块", []):
        fn = BLOCKS.get(name)
        if fn is not None:
            view[name] = fn(deep)
    return view

def project(deep, spec):
    """按视图权限切片深度状态 — 智能体只能看到自己的视图键。
    巨型容器压白名单(角色/城池/势力/帝况实测占视图体积 95%+),列表截断防爆量。"""
    view = {}
    for k in spec.get("视图", []):
        if k not in deep:
            continue
        v = deep[k]
        if k == "roleManagr":
            view[k] = _compact_roles(v)
        elif k == "cityMap" and isinstance(v, list):
            view[k] = [_compact_city(c) for c in v[:40]]
        elif k == "shiLiMap" and isinstance(v, list):
            view[k] = [_pick(s, SHILI_FIELDS) or s for s in v[:20]]
        elif k == "UserInfoManager" and isinstance(v, dict):
            view[k] = _pick(v, UIM_FIELDS) or v
        elif k in ("EventLockMap", "deadMap") and isinstance(v, list):
            view[k] = v[:30]
        else:
            view[k] = v if not isinstance(v, list) else v[:60]   # 列表截断防爆量
    return view

def write_brief(aid, deep=None, src=None):
    """生成单个智能体兜底简报 briefs/<aid>.json —— manifest 人设里「或读 briefs/<agent>.json」的数据源。
    deep/src 可外部传入(避免 make_brief.rebuild 循环重解档);缺省自行取最新深度状态。"""
    import make_brief
    spec = load_agent(aid)
    if deep is None or src is None:
        deep, src = make_brief.deep_state()
    os.makedirs(BRIEFS, exist_ok=True)
    out = {
        "agent": aid, "名号": spec["名号"], "updated": make_brief.time.strftime("%Y-%m-%d %H:%M:%S"),
        "数据源": src, "口吻": spec.get("口吻"),
        "皇帝": ({k: deep["UserInfoManager"].get(k) for k in ("xing","name","huangwei","jiankang","money","year","season","month")}
                 if deep and isinstance(deep.get("UserInfoManager"), dict) else None),
        "视图数据": attach_blocks(project(deep, spec), deep, spec) if deep else {},
        "事件流": make_brief.events(8),
    }
    # 附加静态数据 (如史官读本纪)
    for label, path in spec.get("附加数据", {}).items():
        try:
            d = json.load(open(os.path.join(ROOT, path), encoding="utf-8"))
            s = (d.get("req", {}).get("data", {}) or {}).get("str", "")
            out["视图数据"][label] = json.loads(s)[:3] if s and s.startswith("[") else s[:800]
        except Exception as e:
            out["视图数据"][label] = f"读取失败: {e}"
    p = os.path.join(BRIEFS, f"{aid}.json")
    json.dump(out, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return p

if __name__ == "__main__":
    import sys
    aid = sys.argv[1] if len(sys.argv) > 1 else "chancellor"
    p = write_brief(aid)
    print(f"{load_agent(aid)['名号']}({aid}) 简报 → {p}")
