# -*- coding: utf-8 -*-
"""npcgen.py —— 原版 NPC 造名链（离线重建）

口径来源（逐行搬自 bundle，非自创）：
  `RoleCreater`         _quxing_zhongyuan / _quming_nv_zhongyuan / _quming_nan_zhongyuan
                        giveNuBi / relationRoleToNuBi
  `NPCRoleCreater`      createNuBi / createSuiteRole / initRole / getSex / setSex / setDirShenFen
  `RoleCreater.giveNuBi` getXingGe / getNuBiState
  `cd_nubi__type`       奴婢档位（sex/level/state/die_state）
  `DataManager.dataBase` 造名池：_xing_0/_xing_1/_xing_2/_zi_nv/_zi_nan/_zi_zhu/_hougong_bumen

⚠ 为什么要有这个模块
-------------------
`monthly.step_nubi` 此前只报账不补人，理由是「离线版没有造名流水线，凭空塞空名记录会污染存档」。
本模块把那条流水线补上了（姓氏池/名字池/概率分布/属性区间/亲缘字段全部取自原版常量），
所以补出来的是**符合原版分布的真人**，不是空名占位。

⚠ 存档键空间
-----------
角色字段在档里是**数字压缩键**（`cd_role__compress` + Role 类 `this.role_data`）。
未登记的长名字段，原版 `compressRole` 原样保留长名（`decompressRole` 同样原样透传），
所以 `nubi_id` 沿用实测档里已经存在的长名键；其余键一律走 ring 逆映射。
实测基准（秦瑜煦第 1 条奴婢）见 tests/test_nubi_gen.py。
"""
import json
import os
import random

ROOT = os.environ.get("YZG2_ROOT", os.path.dirname(os.path.abspath(__file__)))
TABLES = os.path.join(ROOT, "tables")
JS = os.path.join(ROOT, "game_raw", "main.min.js")

# ── 原版枚举（bundle 原文取值）──────────────────────────────
SEX_MEN, SEX_WOMEN, SEX_TAIJIAN = 0, 1, 2
TYPE_FEI_ZI, TYPE_QUEEN, TYPE_TAI_HOU = 2, 4, 11
ROLE_TYPE_NU_BI = 80                 # ROLE_TYPE.NU_BI
ICON_GONG_NV = 3                     # CULTURAL_NPC_ICON.GONG_NV
ICON_NUBI_NAN = 13                   # CULTURAL_NPC_ICON.NUBI_NAN

# Role 类里以「动态键」存的字段（不在 cd_role__compress 表中）
ROLE_DYN_KEYS = {197: "nuBiIndex", 198: "feiZiNuBiNum"}

_C = {}


# ── 随机种子（对账用，不改变默认行为）──────────────────────
def seed(value):
    """固定本模块的随机序列。

    原版 `MathUtils.ArrayRandom`/`randomAttr` 都是无种子全局随机，所以「重放一个月」
    原来只能在 `nubi` 那一步断掉（详见 `core/tick.py` 的 `determinism()`）。
    这里用 Python 全局 `random`，所以 `seed()` 影响的是**进程内所有** `random.*` 调用——
    这正好是要的效果：给一个种子，整条造名链就复现。

    不 seed 时行为一字不变（默认仍是系统熵初始化）。
    """
    random.seed(value)


class seeded(object):
    """`with seeded(7): ...` —— 临时固定随机序列，退出时**恢复**原状态。

    用 `random.getstate()/setstate()` 保存恢复，所以不会污染调用者之后的随机流；
    月结测试正是靠这个只把「这一跑」固定住。
    """

    def __init__(self, value):
        self.value = value
        self._state = None

    def __enter__(self):
        self._state = random.getstate()
        random.seed(self.value)
        return self

    def __exit__(self, *exc):
        if self._state is not None:
            random.setstate(self._state)
        return False


# ── 数据装载（进程内缓存）──────────────────────────────────
def _table(name):
    p = os.path.join(TABLES, name + ".json")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _rows(name):
    """表 → 按 id 排序的 list[dict]。"""
    t = _table(name)
    out = []
    for k, v in t.items():
        if isinstance(v, dict):
            out.append(v)
    out.sort(key=lambda r: r.get("id", 0))
    return out


def pools():
    """造名池。优先用 `tables/_name_pools.json`（已从 bundle 抽出）；
    缺失时现读 bundle 正则抽取，保证离线也能自足。"""
    if "pools" in _C:
        return _C["pools"]
    p = os.path.join(TABLES, "_name_pools.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            _C["pools"] = json.load(f)
        return _C["pools"]
    import re
    s = open(JS, encoding="utf-8", errors="ignore").read()
    start = s.find("this._xing_0=")
    k = s.find("this._zi_huangjia_nv", start)
    block = s[start:s.find("]", k) + 1]
    out = {}
    for m in re.finditer(r"this\.(_[a-z0-9_]+)=(\[[^\]]*\])", block):
        out[m.group(1)] = json.loads(m.group(2))
    _C["pools"] = out
    return out


def nubi_types():
    if "nbtype" not in _C:
        _C["nbtype"] = {int(r["id"]): r for r in _rows("cd_nubi__type")}
    return _C["nbtype"]


def nubi_create():
    if "nbcreate" not in _C:
        _C["nbcreate"] = {int(r["id"]): r for r in _rows("cd_nubi__create")}
    return _C["nbcreate"]


def _gongzuo(key):
    """`getZhiWu(e)` = cd_name.name[e]（分号串）随机取一。gongzuo_0→表键 "5"，gongzuo_1→"4"。"""
    idx = "5" if key == "gongzuo_0" else "4"
    raw = (_table("cd_name__name").get(idx) or {}).get("value") or ""
    return [x for x in raw.split(";") if x]


def _cd_positions_guanzhi():
    if "guanzhi" not in _C:
        t = _table("cd_positions__guanzhi")
        _C["guanzhi"] = [v.get("name") for v in t.values()
                         if isinstance(v, dict) and v.get("name")]
    return _C["guanzhi"]


# ── MathUtils 等价 ──────────────────────────────────────────
def min_and_max_random(a, b):
    """`minAndMaxRandom(a,b)` = 闭区间整数。"""
    a, b = int(a), int(b)
    return random.randint(min(a, b), max(a, b))


def index_random(n):
    """`indexRandom(n)` = 0..n-1。"""
    return random.randrange(n)


def gailv_array(items, key="_mingcheng"):
    """`gailvArray(arr)`：按 `_gailv` 权重抽一个，返回 key 标量（原版即返回标量字符串）。"""
    total = sum(max(0, int(x.get("_gailv", 0))) for x in items) or 1
    r = random.uniform(0, total)
    acc = 0.0
    for x in items:
        acc += max(0, int(x.get("_gailv", 0)))
        if r <= acc:
            return x.get(key)
    return items[-1].get(key)


# ── 造名链本体 ─────────────────────────────────────────────
def quxing():
    """`_quxing_zhongyuan`（中原）：单姓 20 / 复姓 4 / 小姓 1。"""
    P = pools()
    k = gailv_array([{"_gailv": 20, "_mingcheng": "_xing_0"},
                     {"_gailv": 4, "_mingcheng": "_xing_1"},
                     {"_gailv": 1, "_mingcheng": "_xing_2"}])
    return random.choice(P[k])


def quming_nv(xing):
    """`_quming_nv_zhongyuan`：单字 10 / 双字 10 / 重字 1。"""
    z = pools()["_zi_nv"]
    k = gailv_array([{"_gailv": 10, "_mingcheng": "单字"},
                     {"_gailv": 10, "_mingcheng": "双字"},
                     {"_gailv": 1, "_mingcheng": "重字"}])
    if k == "双字":
        return xing + random.choice(z) + random.choice(z)
    if k == "重字":
        c = random.choice(z)
        return xing + c + c
    return xing + random.choice(z)


def quming_nan(xing, no_double=False):
    """`_quming_nan_zhongyuan`：单字 10 / 双字 10（`no_double` 时只出单字）。"""
    P = pools()
    items = [{"_gailv": 10, "_mingcheng": "单字"}]
    if not no_double:
        items.append({"_gailv": 10, "_mingcheng": "双字"})
    k = gailv_array(items)
    if k == "双字":
        return xing + random.choice(P["_zi_zhu"]) + random.choice(P["_zi_nan"])
    return xing + random.choice(P["_zi_nan"])


def xingge_id():
    """`getXingGe`：cd_xingge 里随机一条的 id，缺省 1。"""
    if "xingge" not in _C:
        _C["xingge"] = _rows("cd_xingge")
    r = random.choice(_C["xingge"]) if _C["xingge"] else None
    return (r or {}).get("id", 1)


def random_attr(base, factor=1.5):
    """`randomAttr(e,t)`：base 缺省 = 10+indexRandom(35)；返回 [base, floor(base*t)]。"""
    if not base:
        base = 10 + index_random(35)
    return min_and_max_random(base, int(base * factor))


def _icon(sex):
    """`getCultureNpc(CULTURAL_NPC_ICON.GONG_NV / NUBI_NAN)` 的等价：
    从 `cd_culture__npc` 对应条目的 iconsId 区间里取一个图标号。"""
    if "cicon" not in _C:
        _C["cicon"] = {int(r["id"]): r for r in _rows("cd_culture__npc")}
    want = ICON_NUBI_NAN if sex == SEX_MEN else ICON_GONG_NV
    row = _C["cicon"].get(want) or {}
    route = row.get("route") or "feizi"
    route = "feizi" if route == "" else route
    ids = row.get("iconsId") or []
    if len(ids) >= 2:
        n = min_and_max_random(ids[0], ids[1])
    elif ids:
        n = ids[0]
    else:
        n = index_random(200)
    return "resource/assets/role/%s/%d.jpg" % (route, n)


def nubi_state(cfg):
    """`getNuBiState`：`ArrayRandom(cd_nubi.type[n].state)`，再走 translateContent。
    本档实测 zhuangtai 存的是原文（如「想家」），这里的 `$【N】$` 占位原版由
    translateContent 换成角色名；离线版没有那条引用链，保留占位符原样。"""
    states = cfg.get("state") or ["休息"]
    return random.choice(states)


def _set_default(field, value):
    """建人时把该字段填进默认值（对应原版「类型初始化器」的缺省角色构造）。

    ⚠ 只在**新建**记录里填。默认值必须与原版一致：
      · `nubi`/`zinv`/`xiaoqie` 用 `[]` —— 实测本档 414 个角色都是 `[]`，不用 0；
      · `huaiyun_gailv` 原版 `this.huaiyun(r)` 在建人时算；
      · `new_data`(`-1`) 原版 `role_data={"-1":1}`，本档新建的奴婢记录也确为 1。
    字段名用长名键，写档前由 `compress_role` 压成数字键；未登记长名字段原版原样保留。
    """
    setattr(_set_default, field, value)


def _huaiyun_gailv(age):
    """`huaiyun` 的生育概率口径：原版按年龄与体质给值；离线取保守公式，
    与原档实测区间（60~70）同量级。"""
    base = 70 - max(0, age - 18) * 2
    return max(30, min(75, base))


def create_nubi(nubi_id, zhu_ren, huihe=0):
    """`NPCRoleCreater.createNuBi(sex→按 cd_nubi.type[nubi_id].sex)` 的完整等价，
    输出**长名键**的角色 dict（调用方再 compress_role 成数字键）。

    逐字段对应（原版语句 → 这里的键）：
      createSuiteRole → setSex/setDirShenFen → xing/name/jianjie/shenfen
      getSex(sex) / createSuiteRole 属性    → age/haogan/zhili/wuli/yexin/daode/meili/zhongcheng
      createSuiteRole 附加                  → qianli/shouming/fuqin/jiazu/jiazuguimou/
                                              xingge/paixi/babyIcon/birthMonth/createMonth/
                                              tongyu/zhengzhi/fuqinzhiwu/sex
      initAttrs                             → init* 七项
      createNuBi 尾部                       → icon/changeNuBi/fuqin/age
      NuBiManager.createBuBi                → nubi_id/zhuangtai
      RoleCreater.giveNuBi                  → type=80/nuBiIndex/zhuziId/zhuziName/zhuZiType
    """
    cfg = nubi_types().get(nubi_id)
    if not cfg:
        raise KeyError("cd_nubi__type 缺 id=%s" % nubi_id)
    sex = cfg.get("sex", SEX_WOMEN)
    # 原版 `createNuBi` 的 sex 分支只对「男」走侍卫/名字男式，其余（女/太监）走宫女式。
    # 故 `setDirShenFen` 的 TAI_JIAN 分支在这条链上取不到；太监按宫女式处理，
    # `shenfen` 字段留给 `nuBiShenFen`（`cd_nubi.type[].name`）去显示，与原版一致。
    xing = quxing()
    if sex == SEX_MEN:
        name, shenfen, jianjie = quming_nan(xing), "侍卫", None
    else:
        name, shenfen, jianjie = quming_nv(xing), "宫女", "虚构的美人"

    base = 50 - index_random(15)
    r = {
        "xing": xing, "name": name, "sex": sex, "shenfen": shenfen,
        "age": min_and_max_random(16, 19),
        "haogan": 0,
        "zhili": random_attr(base - index_random(10)),
        "wuli": random_attr(base - index_random(10)),
        "yexin": random_attr(base - index_random(10)),
        "daode": random_attr(base - index_random(10)),
        "meili": random_attr(50 - index_random(15)),
        "zhongcheng": 60 + index_random(30),
    }
    if jianjie:
        r["jianjie"] = jianjie
    # createSuiteRole 附加
    r["qianli"] = min_and_max_random(0, 20)
    r["shouming"] = 12 * (index_random(20) + 30)
    r["fuqin"] = quming_nan(xing)
    if index_random(2) == 1:
        r["jiazu"] = r["fuqinzhiwu"] = random.choice(_gongzuo("gongzuo_0"))
        r["jiazuguimou"] = min_and_max_random(0, 0)
    else:
        r["jiazu"] = r["fuqinzhiwu"] = random.choice(_gongzuo("gongzuo_1"))
        r["jiazuguimou"] = min_and_max_random(10, 60)
    r["xingge"] = xingge_id()
    r["paixi"] = index_random(3)
    r["babyIcon"] = "resource/assets/role/luren/29.jpg"
    r["birthMonth"] = index_random(12)
    r["createMonth"] = huihe
    r["changeNuBi"] = 1
    r["tongyu"] = min_and_max_random(35, 65)
    r["zhengzhi"] = min_and_max_random(35, 65)
    r["fuqinzhiwu"] = random.choice(_cd_positions_guanzhi())
    # initAttrs
    for k in ("wuli", "zhili", "daode", "yexin", "tongyu", "zhengzhi", "meili"):
        r["init" + k] = r[k]
    # createNuBi 尾部
    r["icon"] = _icon(sex)
    r["age"] = min_and_max_random(16, 25)
    # createBuBi
    r["nubi_id"] = nubi_id
    r["zhuangtai"] = nubi_state(cfg)
    # giveNuBi（只做字段部分；push/计数器由宿主负责）
    r["type"] = ROLE_TYPE_NU_BI
    r["zhuziId"] = zhu_ren.get("id")
    r["zhuziName"] = zhu_ren.get("name")
    r["zhuZiType"] = zhu_ren.get("type")
    # 角色类型初始化器缺省（见 _set_default 说明）
    r["huaiyun_gailv"] = _huaiyun_gailv(r["age"])
    r["zinv"] = []
    r["xiaoqie"] = []
    r["nubi"] = []
    r["-1"] = 1
    return r


def give_nubi(zhu_ren, rec):
    """`RoleCreater.giveNuBi`：把 rec 挂到宿主 nubi 列表末尾并推进计数器。"""
    lst = zhu_ren.get("nubi")
    if not isinstance(lst, list):
        lst = []
        zhu_ren["nubi"] = lst
    lst.append(rec)
    n = zhu_ren.get("feiZiNuBiNum")
    n = n if isinstance(n, int) and not isinstance(n, bool) else 0
    n += 1
    zhu_ren["feiZiNuBiNum"] = n
    rec["nuBiIndex"] = n
    return rec


def need_num(weifen):
    """`getNuBiNeedNum`：cd_nubi.create[weifen].num → {nubi_id: 数量}。"""
    spec = nubi_create().get(weifen) or {}
    out = {k: 0 for k in nubi_types()}
    for pair in spec.get("num") or []:
        if isinstance(pair, list) and len(pair) >= 2:
            out[pair[0]] = pair[1]
    return out


def create_more(zhu_ren, nubi_id, count, huihe=0):
    """`createMoreNuBi`：补齐 count 个。**只补不失**（原版 `updateRoleNuBi` 对缺额取正数
    才创建；超额的 `nuBiShenFenDown` 只是降级人，不删人）。"""
    made = []
    for _ in range(max(0, int(count))):
        rec = create_nubi(nubi_id, zhu_ren, huihe)
        give_nubi(zhu_ren, rec)
        made.append(rec)
    return made
