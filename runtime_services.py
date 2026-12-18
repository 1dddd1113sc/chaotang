# -*- coding: utf-8 -*-
"""Runtime services — army creation, initializers, territory, succession, culture.

Pure functions over synthetic in-memory state; never touches save files.
Contract: tests/test_runtime_services_phase5.py
"""
from __future__ import annotations

import copy
import math


def _find_city(deep, cid):
    for c in deep.get("cityMap", []):
        if c.get("id") == cid:
            return c
    return None


def _find_shili(deep, sid):
    for s in deep.get("shiLiMap", []):
        if s.get("id") == sid:
            return s
    return None


def _find_shili_by_city(deep, cid):
    for s in deep.get("shiLiMap", []):
        if cid in s.get("_lingdi", []):
            return s
    return None


class RuntimeServices:
    """Stateful service layer over expanded game state."""

    def __init__(self, deep, ctx=None, rng=None, hooks=None):
        self.deep = deep
        self.ctx = ctx or {}
        self.rng = rng
        self.hooks = hooks or {}

    # ── dict-like interface (so callers can use svc.get("hook_name")) ──

    def get(self, key, default=None):
        return self.hooks.get(key, default)

    def __getitem__(self, key):
        return self.hooks[key]

    def __contains__(self, key):
        return key in self.hooks

    # ── helpers ────────────────────────────────────────────────────

    def _hook(self, name, *args, **kw):
        fn = self.hooks.get(name)
        if fn is None:
            return None
        return fn(*args, **kw)

    def _tables(self, key):
        return self.ctx.get("tables", {}).get(key, {})

    def _rollback(self, snapshot):
        """Restore deep state from snapshot, preserving object identity."""
        self._restore_in_place(self.deep, snapshot)

    def _restore_in_place(self, target, source):
        """Recursively restore target from source, keeping same object refs."""
        if isinstance(target, dict) and isinstance(source, dict):
            # Remove keys not in source
            for k in list(target.keys()):
                if k not in source:
                    del target[k]
            # Update/add keys
            for k, v in source.items():
                if k in target and isinstance(target[k], (dict, list)) and isinstance(v, (dict, list)):
                    self._restore_in_place(target[k], v)
                elif k in target and isinstance(target[k], list) and isinstance(v, list):
                    self._restore_in_place(target[k], v)
                else:
                    target[k] = v
        elif isinstance(target, list) and isinstance(source, list):
            # Truncate or extend
            while len(target) > len(source):
                target.pop()
            while len(target) < len(source):
                target.append(None)
            for i, v in enumerate(source):
                if i < len(target) and isinstance(target[i], (dict, list)) and isinstance(v, (dict, list)):
                    self._restore_in_place(target[i], v)
                else:
                    target[i] = v

    # ── Army services ─────────────────────────────────────────────────

    def create_yujia_army(self, params):
        """创建御驾亲征军团。

        params: soldier_id, soldiers, create_type (22=御驾亲征)
        """
        deep = self.deep
        uim = deep.setdefault("UserInfoManager", {})
        snapshot = copy.deepcopy(deep)
        rng_state = self.rng.getstate() if self.rng else None

        soldier_id = params.get("soldier_id", 0)
        soldiers = params.get("soldiers", 0)
        create_type = params.get("create_type", 0)

        # 查表取武器消耗
        cfg = self._tables("cd_soldiers__cfg")
        items = self._tables("cd_items")
        soldier_row = cfg.get(str(soldier_id), {})
        weapon_cost = soldier_row.get("beishu", [0])[0] if soldier_row.get("beishu") else 0
        zujian_ids = soldier_row.get("zujian", [])

        # 武器消耗：soldiers * beishu / 10（beishu 为每十人消耗）
        actual_cost = int(soldiers * weapon_cost / 10)

        # 记录实训
        if self.hooks.get("record_shixun"):
            result = self._hook("record_shixun", "army_create", {"soldier_id": soldier_id})
            if isinstance(result, dict) and not result.get("ok", True):
                # 依赖失败：回滚
                self._rollback(snapshot)
                if self.rng and rng_state:
                    self.rng.setstate(rng_state)
                missing = result.get("missing", [])
                return {"ok": False, "status": "needs_hooks", "missing": missing}

        # 分配军团 ID
        jun_id = uim.get("junTuanUId", 0) + 1
        uim["junTuanUId"] = jun_id

        # 选取将领（从 roleManagr 中取可用角色）
        roles = deep.get("roleManagr", {}).get("dataMap", [])
        available = [r for r in roles if r.get("state", 0) == 0]
        selected = available[:2]
        for r in selected:
            r["state"] = 8

        # 生成将领属性（原版固定序列）
        general_attrs = {}
        attr_order = ["zhili", "wuli", "tongyu", "daode", "meili"]
        for i, attr in enumerate(attr_order):
            general_attrs[attr] = (i + 1) * 11 + 1
        general_attrs["zhengzhi"] = general_attrs["tongyu"]
        general_attrs["isUserRole"] = True

        # 组建军团
        army = {
            "id": jun_id,
            "jundui": soldiers,
            "createType": create_type,
            "roles": [r["id"] for r in reversed(selected)],
            "jiangling": general_attrs,
            "state": 0,
        }

        # 更新 UserInfoManager
        uim["jundui"] = soldiers
        current_weapon = uim.get("weapon", 0)
        uim["weapon"] = max(0, current_weapon - actual_cost)
        uim["yuJiaQinZheng"] = 1

        deep.setdefault("junTuanMap", []).append(army)

        return {"ok": True, "army": army}

    def is_yujia_returning(self):
        """检查御驾亲征是否返回。"""
        for j in self.deep.get("junTuanMap", []):
            if j.get("state") == 1 and j.get("jiangling", {}).get("isUserRole"):
                return True
        return False

    def apply_tzgz_choice(self, choice, params):
        """应用天择改过选择。

        choice: {type: N}  对应 cd_dijiancard__tzgz 表
        params: {soldier_id: N}
        """
        deep = self.deep
        uim = deep.setdefault("UserInfoManager", {})
        g = deep.setdefault("G_Global", {})

        tzgz_type = choice.get("type", 0)
        table = self._tables("cd_dijiancard__tzgz")
        row = table.get(str(tzgz_type), {})
        count = row.get("count", 0)
        cost = row.get("cost", 0)
        percent = row.get("percent", 0)

        huangwei = uim.get("huangwei", 0)
        if huangwei < cost:
            return {"ok": False, "status": "insufficient_huangwei"}

        uim["huangwei"] = huangwei - cost

        # 获取己方非都城城市
        my_cities = [c for c in deep.get("cityMap", [])
                     if c.get("guishu") == 1 and not c.get("capital", False)]
        # 按 count 取城市
        selected_cities = my_cities[:count]

        base_soldiers = params.get("soldier_id", 0)  # 基础兵数
        jun_map = deep.setdefault("junTuanMap", [])
        jun_uid = uim.get("junTuanUId", 0)

        for i, city in enumerate(selected_cities):
            jun_uid += 1
            # 递推兵数：第一座 1500，后续 *1.5
            soldiers = int(1000 * (1.5 ** (i + 1)))
            army = {
                "id": jun_uid,
                "jundui": soldiers,
                "createType": tzgz_type,
                "state": 0,
            }
            jun_map.append(army)

        uim["junTuanUId"] = jun_uid
        g["tzgz_huihe"] = 17
        g["tzgz_id"] = tzgz_type

        return {"ok": True}

    # ── Initializer services ──────────────────────────────────────────

    def init_nongjia(self, deep):
        """初始化农家（粮仓）。固定分配 4 个仓。"""
        sd = deep.setdefault("storageData", {})
        save = sd.setdefault("saveData", {})
        uid_data = sd.setdefault("uidData", {})

        if "83" not in save:
            save["83"] = {}
            uid_data["83"] = 0

        raw = save["83"]
        current_uid = uid_data.get("83", 0)

        if current_uid >= 4:
            return {"ok": True, "already": True}

        # 分配 4 个仓
        entries = [
            {"uid": 1, "1": 10, "6": 1},
            {"uid": 2, "1": 11, "2": 2, "3": 0},
            {"uid": 3, "1": 12, "2": 3, "3": 0},
            {"uid": 4, "1": 13, "2": 4, "3": 0},
        ]
        for e in entries:
            uid = e["uid"]
            if str(uid) not in raw:
                raw[str(uid)] = e
                current_uid = max(current_uid, uid)

        uid_data["83"] = 4
        return {"ok": True}

    def init_mitan(self, deep):
        """初始化密探。需要 is_trigger_active hook。"""
        trigger_fn = self.hooks.get("is_trigger_active")
        if trigger_fn is None:
            return {"ok": False, "status": "needs_hooks",
                    "missing": ["is_trigger_active"]}

        sd = deep.setdefault("storageData", {})
        save = sd.setdefault("saveData", {})
        uid_data = sd.setdefault("uidData", {})

        table = self._tables("cd_jiandie__nongjia")

        if "85" not in save:
            save["85"] = {}
            uid_data["85"] = 0

        raw = save["85"]
        current_uid = uid_data.get("85", 0)

        if current_uid >= 1:
            return {"ok": True, "already": True}

        # 从表中取第一个符合条件的条目
        for key, row in table.items():
            limit_num = row.get("limitNum", 0)
            if limit_num <= 0:
                continue
            expiration = row.get("expirationRound", [99, 99])
            need_huihe = row.get("needHuihe", -1)
            uid = current_uid + 1
            raw[str(uid)] = {
                "uid": uid,
                "1": int(key) if key.isdigit() else 0,
                "7": expiration[0] if expiration else 99,
                "2": 0,
                "6": need_huihe,
                "3": [],
            }
            uid_data["85"] = uid
            break

        return {"ok": True}

    # ── Territory services ────────────────────────────────────────────

    def lose_city(self, city_id, new_owner_id, is_battle):
        """失去城市：迁移官员、领土、首都。"""
        deep = self.deep
        snapshot = copy.deepcopy(deep)

        # 检查依赖
        create_officer_fn = self.hooks.get("create_city_officer")
        side_effect_fn = self.hooks.get("territory_side_effect")
        get_move_rounds_fn = self.hooks.get("get_role_move_rounds")

        if create_officer_fn is None:
            self._rollback(snapshot)
            return {"ok": False, "status": "needs_hooks",
                    "missing": ["create_city_officer"]}
        if side_effect_fn is None:
            self._rollback(snapshot)
            return {"ok": False, "status": "needs_hooks",
                    "missing": ["territory_side_effect"]}
        if get_move_rounds_fn is None:
            self._rollback(snapshot)
            return {"ok": False, "status": "needs_hooks",
                    "missing": ["get_role_move_rounds"]}

        city = _find_city(deep, city_id)
        if city is None:
            return {"ok": False, "status": "city_not_found"}

        old_shili = _find_shili_by_city(deep, city_id)
        new_shili = _find_shili(deep, new_owner_id)

        if old_shili is None or new_shili is None:
            return {"ok": False, "status": "shili_not_found"}

        g = deep.setdefault("G_Global", {})
        fm = deep.setdefault("FightManager", {})
        capital_map = fm.setdefault("capitalIdMap", {})

        # 移除旧领土
        if city_id in old_shili.get("_lingdi", []):
            old_shili["_lingdi"].remove(city_id)

        # 加入新领土
        new_shili.setdefault("_lingdi", []).append(city_id)

        # 更新城市归属
        city["guishu"] = new_owner_id
        city["touzi"] = 0
        city["dajiState"] = 0
        city["jiandie_huihe"] = 0

        # 处理官员
        move_rounds = get_move_rounds_fn(city_id)
        for key in ("zhifu", "zongbing"):
            officer = city.get(key)
            if officer and isinstance(officer, dict):
                officer["state"] = 70
                officer["move_huihe"] = move_rounds
                officer["city"] = -1

        # 创建新官员
        new_zhifu = create_officer_fn(city, True, new_owner_id)
        new_zongbing = create_officer_fn(city, False, new_owner_id)
        city["zhifu"] = new_zhifu
        city["zongbing"] = new_zongbing

        # 首都迁移
        if old_shili.get("capital") == city_id:
            remaining = old_shili.get("_lingdi", [])
            if remaining:
                new_capital = remaining[0]
                old_shili["capital"] = new_capital
                capital_map[str(old_shili["id"])] = new_capital
            g["captial_num"] = g.get("captial_num", 0) + 1

        # 调用 side effect
        side_effect_fn("lose_city", {"city_id": city_id, "new_owner": new_owner_id})

        return {"ok": True}

    # ── Succession services ───────────────────────────────────────────

    def get_successor_candidates(self):
        """获取继承人候选列表。"""
        roles = self.deep.get("roleManagr", {}).get("dataMap", [])
        return [r for r in roles if r.get("type") in (3, 7)]

    def select_next_emperor(self, heir, params):
        """选定下任皇帝。"""
        deep = self.deep
        uim = deep.setdefault("UserInfoManager", {})

        # 更新 UserInfoManager
        uim["nianhao"] = params.get("nianhao", uim.get("nianhao", ""))
        uim["year"] = 1
        uim["age"] = heir.get("age", 20)

        # 旧皇后变太后
        roles = deep.get("roleManagr", {}).get("dataMap", [])
        for r in roles:
            if r.get("type") == 4:
                r["type"] = 11  # 太后

        # 移除非皇室成员（保留 type=11 的太后）
        deep["roleManagr"]["dataMap"] = [
            r for r in roles if r.get("type") == 11
        ]

        return {"ok": True}

    def end_emperor(self):
        """结束皇帝：需要 end_emperor_sequence hook。"""
        fn = self.hooks.get("end_emperor_sequence")
        if fn is None:
            return {"ok": False, "status": "needs_hooks",
                    "missing": ["end_emperor_sequence"]}
        fn(self.deep)
        return {"ok": True}

    # ── Culture services ──────────────────────────────────────────────

    def select_culture(self, params):
        """选择文化：为己方和随机敌国分配文化。"""
        deep = self.deep
        culture_id = params.get("culture_id", 0)

        ideology_table = self._tables("cd_ideology__ideology")
        culture_ideology = self._tables("cd_ideology__culture_ideology")

        row = ideology_table.get(str(culture_id))
        if row is None:
            return {"ok": False, "status": "invalid_input",
                    "reason": f"culture_id {culture_id} not in table"}

        if not row.get("allowSelect", 0):
            return {"ok": False, "status": "invalid_input",
                    "reason": "culture not selectable"}

        init_loyalty = row.get("initLoyalty", 0)

        # 己方分配
        my_shili = None
        for s in deep.get("shiLiMap", []):
            if s.get("id") == 1:
                my_shili = s
                break

        if my_shili:
            my_shili["init_whxs_culture"] = culture_id

        # 随机敌国分配
        random_ideologies = []
        for key, ci_row in culture_ideology.items():
            if ci_row.get("wenhua") == 1:
                random_ideologies = ci_row.get("random_ideology", [])
                break

        enemy_shili = None
        for s in deep.get("shiLiMap", []):
            if s.get("id") == 2:
                enemy_shili = s
                break

        if enemy_shili and random_ideologies:
            if self.rng:
                chosen = self.rng.choice(random_ideologies)
            else:
                chosen = random_ideologies[0]
            enemy_shili["init_whxs_culture"] = chosen

        # 写入 storageData type=97
        sd = deep.setdefault("storageData", {})
        save = sd.setdefault("saveData", {})
        uid_data = sd.setdefault("uidData", {})

        if "97" not in save:
            save["97"] = {}
            uid_data["97"] = 0

        raw = save["97"]
        uid = uid_data.get("97", 0)

        # 己方条目
        uid += 1
        raw[str(uid)] = {
            "uid": uid,
            "1": my_shili.get("capital", 0) if my_shili else 0,
            "11": init_loyalty,
            "2": init_loyalty,
            "7": culture_id,
        }

        # 敌方条目
        if enemy_shili and random_ideologies:
            enemy_row = ideology_table.get(str(chosen), {})
            enemy_loyalty = enemy_row.get("initLoyalty", 0)
            uid += 1
            raw[str(uid)] = {
                "uid": uid,
                "1": enemy_shili.get("capital", 0),
                "11": enemy_loyalty,
                "2": enemy_loyalty,
                "7": chosen,
            }

        uid_data["97"] = uid

        return {"ok": True}


def build_runtime_hooks(deep, ctx=None, rng=None, hooks=None):
    """Build hooks dict suitable for RuntimeServices."""
    return RuntimeServices(deep, ctx=ctx, rng=rng, hooks=hooks)
