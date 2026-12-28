"""人员名册、人物卡、召对、当前差事和只读问答的隔离联调。"""
import json
import unittest
from unittest.mock import patch
from test_agent_actions_fusion import IsolatedActionsCase, synthetic_deep


class TestAgentPersonIdentity(IsolatedActionsCase):
    def setUp(self):
        super().setUp()
        from yzg2_agent.llm import RuleLLM
        from yzg2_agent import audience
        self.enterContext(patch.object(self.api, '_make_llm', side_effect=RuleLLM))
        self.enterContext(patch.object(self.api, '_agents', {}))
        self.enterContext(patch.object(self.api, 'DELTA_MS', 0))
        self.enterContext(patch.object(audience, '_TICKETS', {}))
        self.enterContext(patch.object(audience, '_AUDIENCES', {}))
        deep = synthetic_deep()
        deep['roleManagr']['dataMap'].append(dict(id=34, name='皇子甲', age=9, type=3, sex=0,
            state=0, shouming=800, taifuId=20, peiyang=0, wenxue=76))
        deep['UserInfoManager'].update(suicong=[{'id':45, 'name':'主臣', 'type':8, 'from':42,
            'state':0, 'shouming':600, 'jianjie':'习历法', 'zhili':77}], huihe=6, yizhan_zm_huihe=4)
        self.seed(deep=deep)

    def events(self, role=None, question=None, **body):
        payload = dict(role=role, text=question, slot='fusion_a', scene='study',
                       session_id='person-tests', audience_id='person-' + str(role))
        payload.update(body)
        return [json.loads(msg[6:]) for msg in self.api._chat_events(payload)]

    def answer(self, role, question):
        events = self.events(role, question)
        self.assertEqual(events[0]['type'], 'start', events)
        self.assertEqual(events[-1]['type'], 'done', events)
        self.assertFalse(any(e['type'] in ('guard','error','refused','actions') for e in events), events)
        answer = ''.join(e['text'] for e in events if e['type'] == 'delta')
        self.assertTrue(answer, events)
        self.assertNotIn('余事', answer)
        return answer

    def test_name_collision_is_not_resolved_by_office_or_row_order(self):
        self.assertTrue(self.api._role_card('name:主臣')['ambiguous'])
        self.assertEqual(self.events('name:主臣', '现任何职？')[0]['reason'], 'ambiguous')
        self.assertEqual([r['id'] for r in self.api._roster(q='主臣')['rows']], [7,45])
        self.assertEqual(self.api._role_card('role:7')['title'], '丞相')
        self.assertEqual(self.api._role_card('role:45')['title'], '驿馆来客')
        self.assertEqual(self.api._agents, {})
        state = self.state()
        self.assertFalse(self.actions.permissions_for('name:主臣', state))
        self.assertFalse(self.actions.permissions_for('role:45', state))
        self.assertIn('appoint', self.actions.permissions_for('role:7', state))
        state['UserInfoManager']['suicong'][0]['id'] = 7
        self.assertFalse(self.actions.permissions_for('role:7', state))

    def test_royal_study_reads_current_teacher_and_keeps_zero(self):
        card = self.api._role_card('role:34')
        self.assertEqual(card['profile']['teacher'],'被议臣')
        self.assertEqual(card['profile']['training'],0)
        for q, fact in zip(card['prompts'], ('文学76','被议臣','9岁','培养值是0'), strict=True):
            self.assertIn(fact, self.answer('role:34', q))
        self.edit(lambda s: self.role(s,20).update(guanzhi=0))
        self.assertEqual(self.api._role_card('role:34')['profile']['teacher'], '师傅名籍待核')
        self.assertIn('师傅名籍待核', self.answer('role:34', '如今师从何人？'))
        self.edit(lambda s: self.role(s,20).update(shouming=0))
        self.assertFalse(self.api._roster(q='被议臣')['rows'])

    def test_visitor_answers_from_own_facts_and_assignment(self):
        card = self.api._role_card('role:45')
        for q, fact in zip(card['prompts'], ('习历法','77','没有在册'), strict=True):
            self.assertIn(fact, self.answer('role:45', q))
        self.edit(lambda s: s.update(factionMissions=[{'actor':45,'op':'巡城'}]))
        self.assertIn('巡城', self.answer('role:45', '眼下有何差事？'))
        self.assertNotIn('1000000',self.answer('role:45','国库几何'))
        self.assertFalse(self.pending())

    def test_all_five_office_shortcuts_query_without_writes(self):
        before = self.state()
        for aid, terms in {'chancellor':('国库','缺','候补臣'), 'bingbu':('军','军','国库'),
            'shiguan':('礼','没有可另立为太子的人选','可聘'), 'yushi':('贪墨','忠野','南山'),
            'taijian':('秀女','10回合','时段')}.items():
            card = self.api._role_card(aid)
            for question, term in zip(card['prompts'], terms, strict=True):
                with self.subTest(role=aid, question=question):
                    self.assertIn(term,self.answer(aid,question))
        self.assertEqual(self.state(),before)
        self.assertFalse(self.pending())

    def test_role_card_revision_and_court_shortcuts_keep_seat_order(self):
        card = self.api._role_card('role:34')
        save = self.ss.load('fusion_a')
        self.assertEqual(card['save_rev'], save['rev'])
        self.assertEqual(card['save_slot'], 'fusion_a')
        for ref in ('shiguan', 'role:7', 'name:主臣', 'role:999'):
            with self.subTest(ref=ref):
                item = self.api._role_card(ref)
                self.assertEqual(item['save_rev'], save['rev'])
                self.assertEqual(item['save_slot'], 'fusion_a')
        court = self.api._court()
        self.assertEqual(court['save_rev'], save['rev'])
        self.assertEqual(court['slot'], 'fusion_a')
        self.assertEqual([entry['slot'] for entry in court['court']], [0, 1, 2, 3, 4])
        for entry in court['court']:
            self.assertEqual(entry['save_rev'], save['rev'])
            self.assertEqual(entry['save_slot'], 'fusion_a')
            if not entry['vacant']:
                self.assertTrue(entry['prompts'], entry)
        from yzg2_agent.person_brief import prompts
        self.assertEqual(tuple(next(entry['prompts'] for entry in court['court'] if entry['role'] == 'chancellor')), prompts('chancellor', self.role(self.state(), 7), self.state()))

    def test_first_turn_accepts_current_card_with_or_without_explicit_save_slot(self):
        for key in ('chancellor', 'shiguan', 'name:皇子甲', 'role:45', 'role:12'):
            card = self.api._role_card(key)
            for explicit in (True, False):
                with self.subTest(role=key, explicit=explicit):
                    options = dict(expected_person_id=card['id'], expected_rev=card['save_rev'],
                                   session_id='fresh-' + str(explicit) + key)
                    if explicit:
                        options['save_slot'] = card['save_slot']
                    events = self.events(key, card['prompts'][0], **options)
                    self.assertEqual(events[-1]['type'], 'done', events)
                    self.assertTrue(any(e['type'] == 'delta' and e.get('text') for e in events), events)
                    self.assertFalse(any(e['type'] in ('refused','actions','error') for e in events), events)
        self.assertFalse(self.pending())

    def test_expected_person_rejects_switch_before_model_and_mid_turn(self):
        body = dict(role='chancellor', text='传旨调忠', slot='fusion_a', session_id='expected-tests',
                    expected_person_id=7, expected_rev=self.ss.load('fusion_a')['rev'])
        with patch.object(self.api, '_get_agent', wraps=self.api._get_agent) as get_agent:
            wrong = self.events(**dict(body, expected_person_id=8))
            self.assertEqual(wrong[-1]['type'], 'done')
            self.assertTrue(wrong[-1]['meta']['refused'])
            self.assertFalse(any(event['type'] == 'start' for event in wrong))
            get_agent.assert_not_called()

            self.edit(lambda deep: (self.role(deep, 7).update(guanzhi=0), self.role(deep, 12).update(guanzhi=13)))
            changed = self.events(**body)
            self.assertIn('person_changed', [event.get('reason') for event in changed])
            get_agent.assert_not_called()

            self.edit(lambda deep: self.role(deep, 7).update(guanzhi=13))
            from yzg2_agent import runtime
            original = runtime.Agent.chat

            original_chat = self.api._get_agent

            def swapped(role, session):
                current = original_chat(role, session)

                def raced_chat(*args, **kwargs):
                    self.edit(lambda deep: self.role(deep, 7).update(guanzhi=0))
                    self.edit(lambda deep: self.role(deep, 12).update(guanzhi=13))
                    return original(current, *args, **kwargs)

                current.chat = raced_chat
                return current

            with patch.object(self.api, '_get_agent', side_effect=swapped) as during_turn:
                raced = self.events(**dict(body, expected_rev=self.ss.load('fusion_a')['rev']))
            during_turn.assert_called_once()
            self.assertEqual(self.role(self.state(), 7)['guanzhi'], 0)
            self.assertIn('person_changed', [event.get('reason') for event in raced])
            self.assertFalse(self.pending())

    def test_expected_revision_rejects_same_person_after_state_update(self):
        original = self.ss.load('fusion_a')['rev']
        self.edit(lambda deep: deep['UserInfoManager'].update(money=123))
        events = self.events('shiguan', '宗人府礼单有哪些？', expected_rev=original,
                             save_slot='fusion_a', expected_person_id=None)
        self.assertEqual(events[0]['reason'], 'person_changed')
        self.assertFalse(self.pending())

    def test_expected_slot_alone_blocks_old_page_after_switch(self):
        self.seed(slot='fusion_b')
        events = self.events('shiguan', '宗人府礼单有哪些？', save_slot='fusion_a')
        self.assertEqual(events[0]['reason'], 'person_changed')
        self.assertFalse(self.pending())

    def test_shortcut_answers_never_call_online_model_or_stage_intents(self):
        from yzg2_agent.llm import MockLLM
        from yzg2_agent.runtime import Agent
        for aid, prompt in (('chancellor', '国库几何'), ('bingbu', '军费与兵额如何'),
                            ('bingbu', '军务近况'), ('chancellor', '眼下何职空缺'),
                            ('chancellor', '有可荐之才否'), ('yushi', '有何贪墨疑点'),
                            ('yushi', '忠野风险如何'), ('yushi', '各派在职多少人'),
                            ('taijian', '本届还有几位秀女候旨'), ('taijian', '驿馆何时有新客'),
                            ('taijian', '今日还余几个时段')):
            with self.subTest(aid=aid, prompt=prompt):
                model = MockLLM(fail=AssertionError('快捷查询不得调用在线模型'))
                agent = Agent(aid, model)
                agent.approval_ui = 'scene'
                result = agent.chat(prompt)
                self.assertTrue(result.ok, result)
                self.assertTrue(result.meta.get('read_only'), result.meta)
                self.assertEqual(result.reply and result.intents, [])
                self.assertEqual(result.staged, [])
        for rid, venue, prompt, term in (
            ('role:34', 'zongren', '如今师从何人？', '被议臣'),
            ('role:45', 'city', '有何所长？', '才智77'),
        ):
            person = Agent(rid, MockLLM(fail=AssertionError('本人查询不得调用在线模型')))
            person.audience_scene = venue
            result = person.chat(prompt)
            self.assertTrue(result.meta.get('read_only'))
            self.assertIn(term, result.reply)
            self.assertFalse(self.pending())
        palace = self.edit(lambda deep: deep['roleManagr']['dataMap'].append(
            dict(id=46, name='待选甲', type=10, state=0, shouming=600, age=18,
                 wenxue=66, caiyi=64, fuqin='林父', shenfen=0, weifen=0)))
        candidate = Agent('role:46', MockLLM(fail=AssertionError('宫籍问答不得调用在线模型')))
        candidate.audience_scene = 'chuxiu'
        result = candidate.chat('平日读过何书，有何所长')
        self.assertTrue(result.meta.get('read_only'))
        self.assertIn('资质', result.reply)
        self.assertFalse(self.pending())
        # 近似问句不命中快捷只读白名单，仍交原模型逐轮判断。
        generic = Agent('chancellor', MockLLM(fail=AssertionError('应调用原模型')))
        with self.assertRaises(AssertionError):
            generic.chat('国库几何？再说说')


if __name__ == '__main__':
    unittest.main()
