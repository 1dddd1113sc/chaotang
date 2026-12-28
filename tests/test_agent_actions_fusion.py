# -*- coding: utf-8 -*-
"""Action fusion regressions with real IO confined to one temporary directory.

Run: py -3.14 -B -X utf8 -m unittest discover -s tests -p test_agent_actions_fusion.py -v
Uses synthetic archives, a temporary save store, pending/queue/lock, journal and memory.
"""
from __future__ import annotations

from copy import deepcopy
import builtins
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


FIXED_PERMISSIONS = {
    "chancellor": ["adjust_loyalty", "adjust_paixi", "adjust_yeexin", "appoint", "dismiss",
                   "adjust_salary", "adjust_tax", "waijiao", "lianyin", "lianmeng", "chenshu",
                   "maoyi", "suoyao", "kejuxuanju", "zongren"],
    "bingbu": ["adjust_loyalty", "chuzheng", "gongcheng", "reinforce"],
    "yushi": ["chufa_case", "chajan", "paiqian_yushi", "fanren_shifang", "fanren_chusi", "fanren_zhemo"],
    "taijian": ["adjust_loyalty", "faction_action", "adjust_rank", "caipan_buy", "caipan_sell", "yiguan_intel",
                "linxing", "select_consort", "kejuxuanju", "lihou", "feihou", "hg_quanli", "anquan_check", "chuzhen", "zhaomu_taiyi", "lianyao",
                "shangchao", "tuichao", "yizheng", "fanren_shouya", "fanren_shifang", "fanren_chusi",
                "fanren_zhemo", "palace_study", "xiuxi", "shuiyitian", "youyuan"],
    "shiguan": ["zongren", "zeshi", "lichu", "royal_rite"],
}


def synthetic_deep():
    roles = []
    for rid, name, kind, office in (
        (7, "主臣", 1, 13), (8, "兵臣", 1, 5), (9, "御史", 1, 29),
        (10, "内官", 9, 11), (11, "太傅", 1, 11), (12, "候补臣", 1, 0),
        (20, "被议臣", 1, 14),
    ):
        roles.append({"id": rid, "name": name, "type": kind, "guanzhi": office,
                      "state": 0, "shouming": 40, "zhongcheng": 30, "yexin": 25,
                      "paixi": 1 if rid == 20 else 0, "paixi_qingmidu": [30, 40, 50]})
    return {
        "UserInfoManager": {"guohao": "审批测试朝", "xing": "朱", "name": "测试帝",
                            "year": 1, "month": 3, "time": 0, "huihe": 0, "age": 20,
                            "money": 1000000, "huangwei": 1000, "tili": 100, "jiankang": 100},
        "roleManagr": {"dataMap": roles}, "cityMap": [], "countryMap": [],
        "storageData": {"saveData": {}, "uidData": {}},
    }


class IsolatedActionsCase(unittest.TestCase):
    if not hasattr(unittest.TestCase, 'enterContext'):
        def enterContext(self, context):
            # Python 3.10 compatibility for the patch and temporary directory contexts.
            result = context.__enter__()
            self.addCleanup(context.__exit__, None, None, None)
            return result

    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory(prefix="yzg2_actions_fusion_"))
        root = Path(self.tmp)
        self.enterContext(patch.dict(os.environ, {
            "YZG2_ROOT": str(ROOT), "YZG2_SAVE_DIR": str(root / "saves"),
            "YZG2_MEM_DIR": str(root / "memory"), "YZG2_JOURNAL": str(root / "journal.jsonl"),
            "YZG2_NO_HISTORY": "1", "YZG2_OFFICE_BIND": "{}", "YZG2_API_MOCK": "1",
        }))
        import actions
        import agents
        import court_memory
        import make_brief
        import save_store
        import state_decoder
        import world_edit
        from yzg2_agent import Agent, api, history_store

        self.actions, self.agents, self.ss = actions, agents, save_store
        self.sd, self.we, self.api, self.Agent = state_decoder, world_edit, api, Agent
        self.cm = court_memory
        self.ss.clear_cache()
        # Synthetic charge for proposal serialization and re-arrest tests.
        self.enterContext(patch.object(actions, '_crime_table', return_value=[
            dict(id=3, zuiming='坐赃', huihe=[8, 10], xingfa='收监')]))
        self.enterContext(patch.object(state_decoder, "load_role_rings", return_value=({}, {})))
        self.enterContext(patch.object(agents, "_office_names", return_value={
            5: "兵部尚书", 11: "太傅", 13: "丞相", 14: "被议职", 29: "御史中丞"}))
        for module, fields in (
            (world_edit, {"PENDING": root / "pending_write.json", "QUEUE": root / "pending_queue",
                          "LOCK": root / ".pending.lock", "JOURNAL": root / "journal.jsonl",
                          "SNAP": root / "snapshots", "CAP": root / "captures"}),
            (actions, {"JOURNAL": root / "journal.jsonl"}),
            (court_memory, {"MEM_DIR": root / "memory", "MEMORY": root / "memory" / "court_memory.jsonl",
                            "CONFIG": root / "memory" / "court_config.json"}),
            (history_store, {"MEM_DIR": root / "memory", "STORE": root / "memory" / "dialogue.jsonl"}),
        ):
            for field, value in fields.items():
                self.enterContext(patch.object(module, field, str(value)))
        self.enterContext(patch.object(make_brief, "deep_state", side_effect=self.current_state))
        self.enterContext(patch.object(save_store, "import_from_captures",
                                      side_effect=AssertionError("capture import in isolated test")))
        self.enterContext(patch.object(api, "_push_event"))

        # Guard every open and destructive file operation, including lock and snapshots.
        self.outside_writes = []
        self.write_paths = []
        original_open, original_io_open = builtins.open, io.open

        def checked_path(path):
            if isinstance(path, int):
                return
            target = os.path.normcase(os.path.abspath(os.fspath(path)))
            allowed = os.path.normcase(os.path.abspath(self.tmp))
            if os.path.commonpath((target, allowed)) != allowed:
                self.outside_writes.append(target)
                raise AssertionError(f"write escaped temporary action scope: {target}")
            self.write_paths.append(target)

        def checked_open(opener, file, mode="r", *args, **kwargs):
            if isinstance(mode, str) and any(flag in mode for flag in "wax+"):
                checked_path(file)
            return opener(file, mode, *args, **kwargs)

        self.enterContext(patch.object(builtins, "open", side_effect=lambda *a, **kw: checked_open(original_open, *a, **kw)))
        self.enterContext(patch.object(io, "open", side_effect=lambda *a, **kw: checked_open(original_io_open, *a, **kw)))
        for name in ("remove", "unlink", "mkdir", "rmdir"):
            original = getattr(os, name)

            def guarded_path(path, *args, _operation=original, **kwargs):
                checked_path(path)
                return _operation(path, *args, **kwargs)

            self.enterContext(patch.object(os, name, side_effect=guarded_path))
        for name in ("rename", "replace"):
            original = getattr(os, name)

            def guarded_move(source, destination, *args, _operation=original, **kwargs):
                checked_path(source)
                checked_path(destination)
                return _operation(source, destination, *args, **kwargs)

            self.enterContext(patch.object(os, name, side_effect=guarded_move))
        self.seed()

    def tearDown(self):
        self.ss.clear_cache()
        self.assertEqual(self.outside_writes, [], "all writes must remain temporary")

    def seed(self, slot="fusion_a", deep=None, activate=True):
        state = deepcopy(synthetic_deep() if deep is None else deep)
        self.sd.compress_state(state)
        arch = {"uid": "fusion", "title_100": json.dumps(state["UserInfoManager"], ensure_ascii=False),
                "data_100": self.sd.encode_state(state)}
        result = self.ss.save(slot, arch, label="动作融合测试", op="test_seed")
        if activate:
            self.ss.set_active(slot)
        return result

    def state(self, slot=None):
        return self.api.sd_decode(self.ss.load(slot or self.ss.active_slot()))

    def current_state(self):
        return self.ss.deep_state_from_store()

    def edit(self, change, slot=None):
        slot = slot or self.ss.active_slot()
        deep = self.state(slot)
        change(deep)
        return self.seed(slot=slot, deep=deep, activate=False)

    @staticmethod
    def role(deep, rid):
        return next(role for role in deep["roleManagr"]["dataMap"] if role["id"] == rid)

    @staticmethod
    def intent(delta=3, target=20, action="adjust_loyalty", **extra):
        return {"action": action, "target_role": target, "delta": delta,
                "rationale": "隔离测试拟办", **extra}

    def stage(self, agent="role:7", intent=None, **extra):
        result = self.api._stage_direct({"agent": agent,
                                        "intent": self.intent() if intent is None else deepcopy(intent), **extra})
        self.assertTrue(result.get("ok"), result)
        self.assertEqual(result.get("op"), "staged")
        return result["card"]

    def approve(self, *cards, **extra):
        return self.api._act_on_pending(True, intents=[deepcopy(c["intent"]) for c in cards], **extra)

    def pending(self):
        return [item for _, doc in self.api._staged_rows()
                for item in doc.get("intents") or [doc.get("intent")] if isinstance(item, dict)]

    def pending_ids(self):
        return {item["_approval_id"] for item in self.pending()}

    def rows(self, path):
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as stream:
            return [json.loads(line) for line in stream if line.strip()]

    def assert_rejected(self, result):
        self.assertIsInstance(result, dict)
        self.assertIs(result.get("ok"), False, result)
        self.assertTrue(result.get("reason"), result)


class TestCurrentPermissions(IsolatedActionsCase):
    def test_fixed_five_permission_matrix_matches_current_contract(self):
        self.assertEqual(self.actions.PERMISSIONS, FIXED_PERMISSIONS)
        for agent, expected in FIXED_PERMISSIONS.items():
            with self.subTest(agent=agent):
                self.assertEqual(self.actions.permissions_for(agent, self.state()), expected)
        self.assertEqual(self.actions.permissions_for("unknown", self.state()), [])

    def test_dynamic_name_role_and_numeric_aliases_use_exact_current_profile(self):
        deep = self.state()
        for rid, name, profile in ((7, "主臣", "chancellor"), (8, "兵臣", "bingbu"),
                                   (9, "御史", "yushi"), (10, "内官", "taijian")):
            for ref in (rid, str(rid), f"role:{rid}", f"name:{name}"):
                with self.subTest(ref=ref):
                    self.assertEqual(self.actions.canonical_agent(ref, deep), f"role:{rid}")
                    self.assertEqual(self.actions.permission_profile(ref, deep), profile)
                    self.assertEqual(self.actions.permissions_for(ref, deep), FIXED_PERMISSIONS[profile])
        for ref in ("role:11", "name:太傅", "role:12", True):
            self.assertEqual(self.actions.permissions_for(ref, deep), [])

    def test_transfer_immediately_revokes_old_menu_and_uses_new_type_office(self):
        deep = self.state()
        person = self.role(deep, 7)
        for kind, office, expected in ((1, 5, "bingbu"), (9, 11, "taijian"),
                                       (1, 11, None), (5, 11, None), (9, 0, None)):
            person.update(type=kind, guanzhi=office)
            with self.subTest(kind=kind, office=office):
                self.assertEqual(self.actions.permission_profile("role:7", deep), expected)
                self.assertEqual(self.actions.permissions_for("name:主臣", deep),
                                 FIXED_PERMISSIONS.get(expected, []))
                self.assertNotIn("adjust_tax", self.actions.permissions_for("role:7", deep))

    def test_intent_claims_do_not_grant_an_unheld_office(self):
        intent = self.intent(agent="role:11", type=9, guanzhi=11, permission_profile="taijian")
        ok, reason = self.actions.validate(intent, self.state())
        self.assertFalse(ok)
        self.assertTrue(reason)
        result = self.api._stage_direct({"agent": "role:11", "intent": intent})
        self.assert_rejected(result)
        self.assertEqual(self.pending(), [])

    def test_critical_holder_can_act_but_dead_or_exhausted_holder_is_inactive(self):
        for agent in ("chancellor", "role:7"):
            for state, lifespan, expected in ((2, 30, True), (1, 30, False), ("1", 30, False), (0, 0, False)):
                deep = self.state()
                self.role(deep, 7).update(state=state, shouming=lifespan)
                with self.subTest(agent=agent, state=state, lifespan=lifespan):
                    ok, _ = self.actions.validate(self.intent(agent=agent), deep)
                    self.assertEqual(ok, expected)


class TestProposalApproval(IsolatedActionsCase):
    def test_dynamic_taijian_cannot_repeat_linxing_for_same_consort_in_game_month(self):
        # 司礼监真人入口会在拟办阶段归一为 role:<id>。月闸必须沿用这个
        # 真人身份，否则固定的 taijian 字面量会漏掉上一笔真人临幸记录。
        self.edit(lambda deep: deep["roleManagr"]["dataMap"].append({
            "id": 30, "name": "待幸妃", "type": 2, "weifen": 0,
            "state": 0, "shouming": 40, "age": 20, "chongai": 0,
        }))
        intent = {"action": "linxing", "agent": "role:10",
                  "target_role": 30, "rationale": "月闸回归"}
        first = self.stage(agent="role:10", intent=intent)
        self.assertTrue(self.approve(first).get("ok"))

        second = self.api._stage_direct({"agent": "role:10", "intent": deepcopy(intent)})
        self.assertFalse(second.get("ok"), second)
        self.assertIn("本月已侍寝", second.get("reason", ""))

    def test_staging_does_not_change_save_or_record_execution(self):
        before = deepcopy(self.ss.load("fusion_a"))
        card = self.stage(agent="name:主臣")
        self.assertEqual(self.ss.load("fusion_a"), before)
        self.assertEqual(self.role(self.state(), 20)["zhongcheng"], 30)
        self.assertFalse(os.path.exists(self.we.JOURNAL))
        self.assertFalse(os.path.exists(self.cm.MEMORY))
        self.assertEqual(card["intent"]["agent"], "role:7")
        self.assertEqual(card["intent"]["_save_slot"], "fusion_a")
        self.assertEqual(card["intent"]["_proposer"]["role"], "role:7")
        self.assertEqual(card["intent"], self.pending()[0])
        self.assertEqual(card["summary"]["intent"], card["intent"])
        self.assertEqual(json.loads(self.api._staged_rows()[0][1]["raw"]), before["arch"])

    def test_complex_card_and_pending_preserve_all_parameters(self):
        parameters = {"action": "chufa_case", "target_role": 20, "verdict": "严重处罚", "level": 4,
                      "刑": "下狱", "rationale": "核验案卷后拟办",
                      "case_context": {"charges": ["甲", "乙"], "evidence": [{"id": 3, "confirmed": True}],
                                       "review": {"witnesses": [7, 8], "summary": "保留完整复杂参数"}}}
        before = deepcopy(self.ss.load("fusion_a"))
        card = self.stage(agent="name:御史", intent=parameters)
        for location in (card["intent"], card["summary"]["intent"], self.pending()[0]):
            for key, value in parameters.items():
                self.assertEqual(location[key], value)
            self.assertIn("御批指引", location)
            self.assertIn("代价", location)
        self.assertIsInstance(card.get("proposal"), dict)
        for key, value in parameters.items():
            if key != "action":
                self.assertEqual(card["proposal"]["params"][key], value)
        self.assertEqual(self.ss.load("fusion_a"), before)

    def test_runtime_stage_uses_current_context_and_direct_path_remains_compatible(self):
        agent = self.Agent.__new__(self.Agent)
        agent.role_id, agent._history_scope = "role:7", "fusion_a"
        agent._turn_context = {"deep": self.state(), "slot": "fusion_a"}
        before = deepcopy(self.ss.load("fusion_a"))
        staged, rejected = agent._stage([self.intent(agent="yushi")])
        self.assertEqual(rejected, [])
        self.assertEqual(len(staged), 1)
        self.assertEqual(staged[0]["agent"], "role:7")
        self.assertEqual(self.ss.load("fusion_a"), before)
        self.edit(lambda d: self.role(d, 7).update(guanzhi=5))
        after = deepcopy(self.ss.load("fusion_a"))
        staged, rejected = agent._stage([self.intent()])
        self.assertEqual(staged, [])
        self.assertEqual(len(rejected), 1)
        self.assertEqual(self.ss.load("fusion_a"), after)
        self.stage(agent="role:7")

    def test_approval_applies_to_real_temporary_save_and_records_real_receipt(self):
        before = self.ss.load("fusion_a")["rev"]
        card = self.stage()
        result = self.approve(card, expect_rev=before)
        self.assertTrue(result.get("ok"), result)
        self.assertEqual(result["rev"], before + 1)
        self.assertEqual(self.role(self.state(), 20)["zhongcheng"], 33)
        self.assertEqual(self.pending(), [])
        self.assertTrue(result.get("memory_recorded"))
        self.assertEqual(self.rows(self.cm.MEMORY)[0]["kind"], "准")
        journal = next(row for row in self.rows(self.we.JOURNAL) if row.get("op") == "adjust_loyalty")
        self.assertEqual(journal["slot"], "fusion_a")
        self.assertEqual(journal["intent"]["_actor_role"], "role:7")
        self.assertEqual(journal["intent"]["_game_clock"], "1-3")
        self.assertNotIn("_approval_id", json.dumps(self.state(), ensure_ascii=False))
        self.assertNotIn("_proposer", json.dumps(self.state(), ensure_ascii=False))

    def test_unstaged_or_publicly_tampered_card_is_rejected_without_consumption(self):
        card = self.stage()
        candidates = [self.intent(delta=4, agent="role:7"),
                      {**card["intent"], "_approval_id": "invented-id"},
                      {**card["intent"], "delta": 9},
                      {**card["intent"], "rationale": "换过内容"},
                      {**card["intent"], "target_role": 8}]
        before = deepcopy(self.ss.load("fusion_a"))
        for intent in candidates:
            with self.subTest(intent=intent):
                self.assert_rejected(self.api._act_on_pending(True, intents=[intent]))
                self.assertEqual(self.ss.load("fusion_a"), before)
                self.assertEqual(self.pending_ids(), {card["approval_id"]})

    def test_duplicate_and_replayed_approval_are_rejected(self):
        card = self.stage()
        before = deepcopy(self.ss.load("fusion_a"))
        self.assert_rejected(self.approve(card, card))
        self.assertEqual(self.ss.load("fusion_a"), before)
        self.assertTrue(self.approve(card).get("ok"))
        after = deepcopy(self.ss.load("fusion_a"))
        self.assert_rejected(self.approve(card))
        self.assertEqual(self.ss.load("fusion_a"), after)

    def test_server_binding_is_used_instead_of_client_private_metadata(self):
        card = self.stage()
        altered = deepcopy(card)
        altered["intent"].update(_proposer={"role": "role:999"}, _save_slot="other",
                                  _actor_role="role:999", _game_clock="99-99")
        result = self.approve(altered)
        self.assertTrue(result.get("ok"), result)
        self.assertEqual(result["applied"][0]["_proposer"]["role"], "role:7")
        self.assertEqual(result["applied"][0]["_save_slot"], "fusion_a")
        self.assertEqual(result["applied"][0]["_actor_role"], "role:7")

    def test_switching_active_slot_blocks_old_card_and_explicit_old_stage(self):
        card = self.stage()
        self.seed(slot="fusion_b")
        before_a, before_b = deepcopy(self.ss.load("fusion_a")), deepcopy(self.ss.load("fusion_b"))
        self.assert_rejected(self.approve(card, slot="fusion_a"))
        self.assert_rejected(self.api._stage_direct({"agent": "role:7", "intent": self.intent(), "slot": "fusion_a"}))
        self.assertEqual(self.ss.load("fusion_a"), before_a)
        self.assertEqual(self.ss.load("fusion_b"), before_b)
        self.assertEqual(self.pending_ids(), {card["approval_id"]})
        self.ss.set_active("fusion_a")
        self.assertTrue(self.approve(card, slot="fusion_a").get("ok"))

    def test_dynamic_proposer_rename_transfer_class_death_and_dynasty_invalidate_card(self):
        mutations = {
            "rename": lambda d: self.role(d, 7).update(name="更名臣"),
            "transfer": lambda d: self.role(d, 7).update(guanzhi=5),
            "class": lambda d: self.role(d, 7).update(type=9, guanzhi=11),
            "death": lambda d: self.role(d, 7).update(state=1),
            "dynasty": lambda d: d["UserInfoManager"].update(name="继位帝"),
        }
        for label, mutate in mutations.items():
            with self.subTest(change=label):
                self.seed(slot=f"change_{label}")
                card = self.stage()
                self.edit(mutate)
                before = deepcopy(self.ss.load(self.ss.active_slot()))
                self.assert_rejected(self.approve(card))
                self.assertEqual(self.ss.load(self.ss.active_slot()), before)
                self.assertIn(card["approval_id"], self.pending_ids())

    def test_fixed_office_successor_does_not_inherit_predecessors_card(self):
        card = self.stage(agent="chancellor")

        def replace_holder(deep):
            self.role(deep, 7)["guanzhi"] = 0
            self.role(deep, 12)["guanzhi"] = 13

        self.edit(replace_holder)
        before = deepcopy(self.ss.load("fusion_a"))
        self.assert_rejected(self.approve(card))
        self.assertEqual(self.ss.load("fusion_a"), before)
        self.assertIn(card["approval_id"], self.pending_ids())
        replacement = self.stage(agent="chancellor")
        self.assertEqual(replacement["intent"]["_proposer"]["role"], "role:12")
        self.assertTrue(self.approve(replacement).get("ok"))

    def test_revision_conflict_preserves_card_for_explicit_current_revision(self):
        card = self.stage()
        old_rev = self.ss.load("fusion_a")["rev"]
        current = self.edit(lambda d: d["UserInfoManager"].update(money=999999))
        result = self.approve(card, expect_rev=old_rev)
        self.assert_rejected(result)
        self.assertTrue(result.get("conflict"))
        self.assertEqual(self.pending_ids(), {card["approval_id"]})
        self.assertTrue(self.approve(card, expect_rev=current["rev"]).get("ok"))

    def test_queued_cards_are_consumed_individually_and_other_cards_survive(self):
        first = self.stage(intent=self.intent(delta=1))
        second = self.stage(intent=self.intent(delta=2, target=7))
        third = self.stage(intent=self.intent(delta=3, target=8))
        self.assertEqual(len(self.api._staged_rows()), 3)
        self.assertTrue(self.approve(second).get("ok"))
        self.assertEqual(self.pending_ids(), {first["approval_id"], third["approval_id"]})
        after_second = deepcopy(self.ss.load("fusion_a"))
        rejected = self.api._act_on_pending(False, intents=[first["intent"]], note="本案暂缓")
        self.assertTrue(rejected.get("ok"), rejected)
        self.assertEqual(self.ss.load("fusion_a"), after_second)
        self.assertEqual(self.pending_ids(), {third["approval_id"]})
        self.assertTrue(self.approve(third).get("ok"))
        self.assertEqual(self.pending(), [])
        self.assertEqual(self.role(self.state(), 20)["zhongcheng"], 30)
        self.assertEqual(self.role(self.state(), 7)["zhongcheng"], 32)
        self.assertEqual(self.role(self.state(), 8)["zhongcheng"], 33)
        self.assertEqual([row["kind"] for row in self.rows(self.cm.MEMORY)], ["准", "驳", "准"])

    def test_stale_receipt_follows_queued_card_when_browser_consumes_its_predecessor(self):
        browser = dict(slot='game_100', channel='browser', t=100,
                       intent={'action': 'adjust_loyalty', 'agent': 'chancellor'})
        self.we._atomic_write(str(self.we.PENDING), browser)
        first = self.stage(intent=self.intent(delta=1))
        second = self.stage(intent=self.intent(delta=2, target=7))
        original = self.ss.apply_intents

        def approve_during_promotion(*args, **kwargs):
            result = original(*args, **kwargs)
            self.assertTrue(result['applied'])
            self.assertEqual(self.we.browser_pending(), browser)
            self.assertNotEqual(self.api._staged_rows()[0][0], self.we.PENDING)
            self.assertTrue(self.we.finish_browser_order('game_100', 100, False)['ok'])
            path, promoted = self.api._staged_rows()[0]
            self.assertEqual(path, self.we.PENDING)
            self.assertEqual(promoted['intent']['_approval_id'], first['approval_id'])
            return result

        with patch.object(self.ss, 'apply_intents', side_effect=approve_during_promotion):
            self.assertTrue(self.approve(first)['ok'])
        self.assertIsNone(self.we.browser_pending())
        self.assertEqual(self.pending_ids(), {second['approval_id']})
        self.assert_rejected(self.approve(first))
        self.assertEqual(self.role(self.state(), 20)['zhongcheng'], 31)
        self.assertTrue(self.approve(second)['ok'])
        self.assertEqual(self.pending(), [])

    def test_rearrest_keeps_month_limit_but_invalidates_old_case_orders(self):
        deep = self.state()
        self.role(deep, 20).update(type=214, state=10, guanzhi=0,
                                   zuolao_data={'type': 3, 'stayTime': 9})
        self.seed(deep=deep)

        def order(action, **extra):
            actor = 'taijian' if action == 'fanren_shouya' else 'yushi'
            return self.stage(agent=actor, intent=dict(action=action, target_role=20, **extra))

        previous = order('fanren_chusi')
        self.assertTrue(self.approve(order('fanren_zhemo'))['ok'])
        self.assertTrue(self.approve(order('fanren_shifang'))['ok'])
        with patch('random.randint', return_value=9):
            self.assertTrue(self.approve(order('fanren_shouya', crime_id=3))['ok'])
        saved = self.state()
        self.assertEqual(self.role(saved, 20)['zuolao_data']['stayTime'], 9)
        self.assertTrue(self.api._prison_state(saved)['prisoners'][0]['punished'])
        ok, reason = self.actions.validate(dict(action='fanren_zhemo', target_role=20, agent='taijian'), saved)
        self.assertFalse(ok)
        self.assertIn('本月已', reason)
        rejected = self.approve(previous)
        self.assert_rejected(rejected)
        self.assertIn('案卷已变', rejected['reason'])
        self.assertEqual(self.state(), saved)
        saved['UserInfoManager']['month'] += 1
        self.assertFalse(self.api._prison_state(saved)['prisoners'][0]['punished'])

    def test_consuming_one_item_of_multi_intent_pending_preserves_its_sibling(self):
        first, second = self.stage(), self.stage(intent=self.intent(target=8))
        rows = self.api._staged_rows()
        combined = deepcopy(rows[0][1])
        combined["intents"] = [first["intent"], second["intent"]]
        self.we._atomic_write(rows[0][0], combined)
        os.remove(rows[1][0])
        self.assertTrue(self.approve(first).get("ok"))
        self.assertEqual(self.pending_ids(), {second["approval_id"]})
        remaining = self.api._staged_rows()[0][1]
        self.assertEqual(remaining["intent"], second["intent"])
        self.assertTrue(self.approve(second).get("ok"))
        self.assertEqual(self.pending(), [])


class TestQuotaFusion(IsolatedActionsCase):
    @staticmethod
    def companion_intent(target=21, actor="taijian"):
        return {"action": "linxing", "agent": actor, "target_role": target,
                "rationale": "隔离陪侍测试"}

    def seed_companion(self, slot="fusion_a"):
        if not self.ss.exists(slot):
            self.seed(slot=slot, activate=slot == "fusion_a")
        def add_person(deep):
            deep["roleManagr"]["dataMap"].extend([
                {"id": 21, "name": "成妃", "type": 2, "weifen": 1,
                 "age": 22, "state": 0, "shouming": 50,
                 "chongai": 0, "jingyan": 0},
                {"id": 22, "name": "贤妃", "type": 2, "weifen": 1,
                 "age": 24, "state": 0, "shouming": 50,
                 "chongai": 0, "jingyan": 0},
            ])
        self.edit(add_person, slot=slot)

    def test_same_batch_ten_ten_one_applies_twenty_and_keeps_rejected_card(self):
        cards = [self.stage(intent=self.intent(delta=value)) for value in (10, 10, 1)]
        before_rev = self.ss.load("fusion_a")["rev"]
        result = self.approve(*cards)
        self.assertTrue(result.get("ok"), result)
        self.assertEqual(len(result["applied"]), 2)
        self.assertEqual(len(result["rejected"]), 1)
        self.assertIn("本月超限", result["rejected"][0]["reason"])
        self.assertEqual(result["rev"], before_rev + 1)
        self.assertEqual(self.role(self.state(), 20)["zhongcheng"], 50)
        self.assertEqual(self.pending_ids(), {cards[2]["approval_id"]})
        self.assert_rejected(self.approve(cards[2]))
        actual = [row for row in self.rows(self.we.JOURNAL) if row.get("op") == "adjust_loyalty"]
        self.assertEqual(len(actual), 2)
        self.assertEqual(len(self.rows(self.cm.MEMORY)), 2)

    def test_fixed_role_and_name_entries_share_one_person_monthly_quota(self):
        for actor in ("chancellor", "role:7"):
            card = self.stage(agent=actor, intent=self.intent(delta=10))
            result = self.approve(card)
            self.assertTrue(result.get("ok"), result)
            self.assertEqual(result["applied"][0]["_actor_role"], "role:7")
        for actor in ("chancellor", "role:7", "name:主臣", "7", 7):
            with self.subTest(actor=actor):
                result = self.api._stage_direct({"agent": actor, "intent": self.intent(delta=1)})
                self.assert_rejected(result)
                self.assertIn("本月超限", result["reason"])
        self.assertEqual(self.role(self.state(), 20)["zhongcheng"], 50)

    def test_same_person_and_month_in_other_slot_has_independent_quota(self):
        for _ in range(2):
            card = self.stage(intent=self.intent(delta=10))
            self.assertTrue(self.approve(card).get("ok"))
        self.seed(slot="fusion_b")
        card = self.stage(agent="chancellor", intent=self.intent(delta=10))
        result = self.approve(card)
        self.assertTrue(result.get("ok"), result)
        self.assertEqual(self.role(self.state("fusion_b"), 20)["zhongcheng"], 40)
        self.assertEqual(self.role(self.state("fusion_a"), 20)["zhongcheng"], 50)
        self.ss.set_active("fusion_a")
        result = self.api._stage_direct({"agent": "role:7", "intent": self.intent(delta=1)})
        self.assert_rejected(result)
        self.assertIn("本月超限", result["reason"])

    def test_game_month_change_resets_numeric_quota(self):
        cards = [self.stage(intent=self.intent(delta=10)) for _ in range(2)]
        self.assertTrue(self.approve(*cards).get("ok"))
        self.edit(lambda d: d["UserInfoManager"].update(month=4))
        card = self.stage(agent="name:主臣", intent=self.intent(delta=10))
        result = self.approve(card)
        self.assertTrue(result.get("ok"), result)
        self.assertEqual(result["applied"][0]["_game_clock"], "1-4")
        self.assertEqual(self.role(self.state(), 20)["zhongcheng"], 60)

    def test_new_dynasty_in_same_slot_does_not_inherit_old_numeric_quota(self):
        cards = [self.stage(intent=self.intent(delta=10)) for _ in range(2)]
        self.assertTrue(self.approve(*cards).get("ok"))
        self.edit(lambda d: d["UserInfoManager"].update(name="继位帝"))
        card = self.stage(intent=self.intent(delta=1))
        self.assertTrue(self.approve(card).get("ok"))
        self.assertEqual(self.role(self.state(), 20)["zhongcheng"], 51)

    def test_companionship_is_person_scoped_across_agent_and_job_aliases(self):
        self.seed_companion()
        first = self.stage(agent="taijian", intent=self.companion_intent(actor="taijian"))
        self.assertTrue(self.approve(first).get("ok"))
        for actor in ("role:10", "name:内官", "10", 10, "taijian"):
            with self.subTest(actor=actor):
                intent = self.companion_intent(actor=actor)
                result = self.api._stage_direct({"agent": actor, "intent": intent})
                self.assert_rejected(result)
                self.assertIn("本月已侍寝", result["reason"])
        self.assertEqual(self.actions.harem_monthly_usage(self.state())["linxing"], {21})

    def test_companionship_approval_batch_and_rejection_only_consume_approved_intents(self):
        self.seed_companion()
        discarded = self.stage(agent="taijian", intent=self.companion_intent(target=22))
        first = self.stage(agent="taijian", intent=self.companion_intent(target=21))
        second = self.stage(agent="taijian", intent=self.companion_intent(target=21))
        rejected = self.api._act_on_pending(False, intents=[discarded["intent"]], note="另择吉日")
        self.assertTrue(rejected.get("ok"), rejected)
        self.assertEqual(self.actions.harem_monthly_usage(self.state())["linxing"], set())
        approved = self.approve(first, second)
        self.assertTrue(approved.get("ok"), approved)
        self.assertEqual(len(approved["applied"]), 1)
        self.assertEqual(len(approved["rejected"]), 1)
        self.assertIn("本月已侍寝", approved["rejected"][0]["reason"])
        receipt = next(row for row in self.rows(self.we.JOURNAL)
                       if row.get("op") == "linxing")
        self.assertEqual(receipt["intent"]["_game_clock"], "1-3")
        self.assertEqual(receipt["intent"]["_save_slot"], "fusion_a")
        self.assertEqual(self.actions.harem_monthly_usage(self.state())["linxing"], {21})

    def test_monthly_quota_follows_pre_action_clock_when_approval_crosses_month(self):
        self.seed_companion()
        def last_slot(deep):
            deep["UserInfoManager"].update(month=3, time=3)
        self.edit(last_slot)
        card = self.stage(agent="taijian", intent=self.companion_intent())
        result = self.approve(card)
        self.assertTrue(result.get("ok"), result)
        self.assertEqual(self.state()["UserInfoManager"]["month"], 4)
        self.assertEqual(result["applied"][0]["_game_clock"], "1-3")
        self.assertEqual(self.actions.harem_monthly_usage(self.state())["linxing"], set())
        next_month = self.stage(agent="taijian", intent=self.companion_intent(actor="taijian"))
        self.assertTrue(self.approve(next_month).get("ok"))
        self.assertEqual(self.actions.harem_monthly_usage(self.state())["linxing"], {21})

    def test_companionship_quota_isolated_by_slot_and_dynasty(self):
        self.seed_companion()
        first = self.stage(agent="taijian", intent=self.companion_intent())
        self.assertTrue(self.approve(first).get("ok"))
        self.seed_companion(slot="fusion_b")
        self.ss.set_active("fusion_b")
        second = self.stage(agent="taijian", intent=self.companion_intent(actor="taijian"),
                            slot="fusion_b")
        self.assertTrue(self.approve(second, slot="fusion_b").get("ok"))
        self.ss.set_active("fusion_a")
        self.edit(lambda deep: deep["UserInfoManager"].update(name="新帝"))
        self.assertEqual(self.actions.harem_monthly_usage(self.state())["linxing"], set())


class TestInvalidActionInput(IsolatedActionsCase):
    def test_malformed_intent_and_action_name_return_structured_validation_failure(self):
        for intent in (None, True, [], "adjust_loyalty", {}, {"action": None},
                       {"action": []}, {"action": {}}, {"action": True}, {"action": 1}):
            with self.subTest(intent=intent):
                ok, reason = self.actions.validate(intent, self.state())
                self.assertIs(ok, False)
                self.assertIsInstance(reason, str)
                self.assertTrue(reason)

    def test_invalid_delta_returns_failure_without_save_or_pending(self):
        before = deepcopy(self.ss.load("fusion_a"))
        for value in (float("nan"), float("inf"), -float("inf"), True, False,
                      "NaN", "Infinity", "-inf", None, "", [], {}, 0, 11):
            with self.subTest(delta=value):
                result = self.api._stage_direct({"agent": "role:7", "intent": self.intent(delta=value)})
                self.assert_rejected(result)
                self.assertEqual(self.ss.load("fusion_a"), before)
                self.assertEqual(self.pending(), [])

    def test_invalid_target_returns_failure_without_save_or_pending(self):
        before = deepcopy(self.ss.load("fusion_a"))
        for value in (float("nan"), float("inf"), -float("inf"), True, False,
                      "NaN", "inf", None, "", [], {}, -1, 99999, 20.5, "20.5"):
            with self.subTest(target=value):
                result = self.api._stage_direct({"agent": "role:7", "intent": self.intent(target=value)})
                self.assert_rejected(result)
                self.assertEqual(self.ss.load("fusion_a"), before)
                self.assertEqual(self.pending(), [])

    def test_invalid_paixi_index_returns_failure_without_save_or_pending(self):
        before = deepcopy(self.ss.load("fusion_a"))
        for value in (float("nan"), float("inf"), -float("inf"), True, False,
                      "NaN", "inf", None, "", [], {}, -1, 3, 1.5, "1.5"):
            with self.subTest(paixi_index=value):
                result = self.api._stage_direct({"agent": "role:7", "intent":
                                                self.intent(delta=1, action="adjust_paixi", paixi_index=value)})
                self.assert_rejected(result)
                self.assertEqual(self.ss.load("fusion_a"), before)
                self.assertEqual(self.pending(), [])

    def test_invalid_or_missing_saved_numeric_field_is_not_assumed_zero(self):
        for value in (float("nan"), float("inf"), True, None, "30", "missing"):
            with self.subTest(saved_value=value):
                deep = self.state()
                target = self.role(deep, 20)
                if value == "missing":
                    del target["zhongcheng"]
                else:
                    target["zhongcheng"] = value
                ok, reason = self.actions.validate(self.intent(agent="role:7"), deep)
                self.assertFalse(ok)
                self.assertTrue(reason)
                self.assertEqual("zhongcheng" in target, value != "missing")

    def test_apply_batch_rejects_invalid_numbers_with_structured_results(self):
        invalid = [self.intent(delta=float("nan"), agent="role:7"),
                   self.intent(delta=float("inf"), agent="role:7"),
                   self.intent(delta=True, agent="role:7"),
                   self.intent(target=True, agent="role:7"),
                   self.intent(target=float("inf"), agent="role:7"),
                   self.intent(action="adjust_paixi", delta=1, paixi_index=True, agent="role:7")]
        before = deepcopy(self.ss.load("fusion_a"))
        result = self.ss.apply_intents("fusion_a", invalid)
        self.assertEqual(result["applied"], [])
        self.assertEqual(len(result["rejected"]), len(invalid))
        self.assertEqual(result["rev"], before["rev"])
        self.assertEqual(self.ss.load("fusion_a"), before)
        self.assertFalse(os.path.exists(self.we.JOURNAL))

    def test_finite_numeric_strings_are_normalized_and_bounded(self):
        card = self.stage(agent="7", intent=self.intent(delta="2.5", target="20"))
        self.assertEqual(card["intent"]["delta"], 2.5)
        self.assertEqual(card["intent"]["target_role"], 20)
        result = self.approve(card)
        self.assertTrue(result.get("ok"), result)
        self.assertEqual(self.role(self.state(), 20)["zhongcheng"], 32.5)
        card = self.stage(intent=self.intent(action="adjust_paixi", delta="1", paixi_index="2.0"))
        self.assertIs(type(card["intent"]["paixi_index"]), int)
        self.assertEqual(card["intent"]["paixi_index"], 2)
        self.assertTrue(self.approve(card).get("ok"))
        self.assertEqual(self.role(self.state(), 20)["paixi_qingmidu"], [30, 40, 51])


if __name__ == "__main__":
    unittest.main()
