"""召对常用问话和本人近况。只读本轮名册，不生成行动意图。"""
from __future__ import annotations

ROYAL = {3: '皇子', 7: '公主', 90: '养子', 150: '养女', 50: '皇孙', 51: '皇孙女',
         52: '皇外孙', 53: '皇外孙女'}
OFFICES = {
    'chancellor': ('国库几何', '眼下何职空缺？', '有可荐之才否'),
    'bingbu': ('军务近况', '军费与兵额如何？', '国库几何'),
    'shiguan': ('宗人府礼单有哪些？', '可立储人选有哪些？', '可聘师傅有哪些？'),
    'yushi': ('有何贪墨疑点？', '忠野风险如何？', '各派在职多少人？'),
    'taijian': ('本届还有几位秀女候旨？', '驿馆何时有新客？', '今日还余几个时段？'),
}


def prompts(role, person, deep):
    import actions
    if role in OFFICES:
        return OFFICES[role]
    kind = person.get('type')
    if kind == 10:
        return ('平身，报上姓名与家世', '方才进殿时在想什么？', '平日读过何书，有何所长',
                '入宫之后有何心愿', '可记得上次何时相见？')
    if kind in (2, 4):
        return ('近日身体可好？', '入宫之后有何心愿', '可记得上次何时相见？', '平日有何所长？')
    if kind in ROYAL:
        return ('近来功课如何？', '如今师从何人？', '今年几岁了？', '培养进度如何？')
    if kind == 8 and person.get('from') == 42:
        return ('请说说你的来历。', '有何所长？', '眼下有何差事？')
    office = actions.permission_profile(role, deep)
    if office in OFFICES:
        return ('报上姓名与职分。', *OFFICES[office])
    return ('报上姓名与职分。', '有何所长？', '今年几岁了？')


def title(person):
    from .persona import office_name
    kind = person.get('type')
    if kind in ROYAL:
        return '太子' if person.get('shenfen') == 8 else ROYAL[kind]
    if kind == 8:
        return '驿馆来客' if person.get('from') == 42 else '随从'
    if kind == 10:
        return '储秀美人'
    if kind in (2, 4):
        return '皇后' if kind == 4 else '后宫妃嫔'
    office, _ = office_name(kind, person.get('guanzhi'))
    return office or person.get('zhiwu') or {1: '朝臣', 5: '御医', 6: '内侍', 9: '内官',
                                             11: '太后', 60: '江湖人士'}.get(kind, '在册人物')


def personal_facts(person, deep):
    if not person:
        return {}
    kind = person.get('type')
    facts = {'office': title(person)}
    if kind in ROYAL:
        from royal_story import current_teacher
        mentor = current_teacher(deep, person)
        facts['teacher'] = (mentor['name'] if mentor else '尚未延师'
                            if person.get('taifuId') in (None, -1, '-1', '') else '师傅名籍待核')
        if type(person.get('peiyang')) in (float, int):
            facts['training'] = person['peiyang']
    if kind == 8 and person.get('from') == 42:
        import actions
        intro = person.get('jianjie')
        if isinstance(intro, str) and intro.strip():
            facts['intro'] = intro.strip()[:160]
        duty = actions.duty_absences(deep).get(person.get('id'))
        if duty:
            facts['duty'] = str(duty['op']) + '，尚余' + str(duty['left']) + '回合'
    return facts


def office_brief(question, role, deep):
    """阁臣快捷问话复用各府的实际读数，不能仅凭问题改变职分。"""
    import actions
    import agents
    from . import tools
    q = question.strip().rstrip('。！？?!')
    if q not in {text.rstrip('。！？?!') for group in OFFICES.values() for text in group}:
        return ''
    office = actions.permission_profile(role, deep)
    if office == 'bingbu':
        if q == '军务近况':
            return '臣查得本朝军务实数如下，均据当前存档。' + tools._val_military_budget(lambda: deep)
        if q == '军费与兵额如何':
            return '臣据当前存档核算：' + tools._val_military_budget(lambda: deep)
        if q == '国库几何':
            return '臣查得' + '，'.join(f"{key}{value}" for key, value in tools.get_fact(
                '国库现银', state_provider=lambda: deep).items()) + '。'
    if office == 'chancellor':
        if q == '国库几何':
            return '臣查得' + '，'.join(f"{key}{value}" for key, value in tools.get_fact(
                '国库现银', state_provider=lambda: deep).items()) + '。'
        if q == '眼下何职空缺':
            report = tools.list_offices(top=5, state_provider=lambda: deep)
            if '错误' in report:
                return '臣未能查得官职空缺，容核实后再奏。'
            vacancies = report.get('空缺') or report.get('名册') or []
            return ('臣查得眼下空缺：' + '、'.join(str(item.get('官职') if isinstance(item, dict) else item)
                                                    for item in vacancies[:5]) + '。'
                    if vacancies else '臣查得眼下没有缺员。')
    if office == 'yushi':
        if q not in ('有何贪墨疑点', '忠野风险如何', '各派在职多少人'):
            return ''
        from core.role_state import is_present
        live = [r for r in (deep.get('roleManagr') or {}).get('dataMap', []) if is_present(r)]
        cases = agents.censor_cases(dict(deep, roleManagr={'dataMap': live}), top=5)
        if q == '各派在职多少人':
            return '臣查过在职名册，' + '、'.join(f"{p['派系']}{p['在职朝臣']}人" for p in cases['派系版图']) + '。'
        key = '贪墨疑点' if '贪墨' in q else '忠野风险'
        names = '、'.join(str(p['名']) for p in cases[key])
        return (f'臣查得{key}，请先核查{names}。这些仅是线索，尚未定案。' if names else
                f'据当前在职名册，暂未查得{key}。')
    if office == 'taijian':
        if q == '本届还有几位秀女候旨':
            import harem
            rows = (deep.get('roleManagr') or {}).get('dataMap') or []
            pending = [r['name'] for r in rows if isinstance(r, dict) and harem.candidate_status(deep, r) == 'pending']
            return (f'本届尚有{len(pending)}位秀女候旨，其中有' + '、'.join(pending[:4]) + '。去留候陛下御批。'
                    if pending else '储秀殿眼下没有待裁定的秀女。')
        if q == '驿馆何时有新客':
            inn = actions._yiguan_status(deep)
            return ('驿馆已有新客候见，请陛下移驾京城驿馆。' if inn['ready'] else
                    f"下回新客在第{inn['next_at']}回合到，尚需{inn['cooldown']}回合。")
        if q == '今日还余几个时段':
            import timesys
            phase = (deep.get('UserInfoManager') or {}).get('time')
            if type(phase) is int and phase in range(len(timesys.PHASES)):
                return f'眼下是{timesys.PHASES[phase]}，本月尚余{len(timesys.PHASES)-phase}个时段。'
            return '时辰尚未核准，请陛下稍候。'
    if office == 'chancellor' and q == '有可荐之才否':
        roster = tools.list_offices(top=5, state_provider=lambda: deep)
        if '错误' in roster:
            return '臣未能查得候补名册，容核实后再奏。'
        idle = roster.get('可补之人', [])[:3]
        if not idle:
            return '眼下未查得可补缺的赋闲朝臣。'
        return '臣按忠诚与政治合看，荐请陛下考察' + '、'.join(
            f'{r[1]}（名册第{r[0]}号）' for r in idle) + '。任命还须另旨御批。'
    return ''


def personal_answer(question, person, deep, venue, me):
    """本人问答只引用当轮名籍。非本人问题留给原有问政和拟办逻辑。"""
    from .bio import attrs_of
    if not person:
        return ''
    q = question.strip().rstrip('。！？?!')
    family = venue == 'zongren'
    guest = venue == 'city'
    if not (family or guest or q in ('报上姓名与职分', '有何所长', '今年几岁了')):
        return ''
    facts = personal_facts(person, deep)
    name = person.get('name') or ''
    if family:
        intro = f'{name}给陛下请安。'
        if '培养' in q:
            return intro + (f"宗人府记下的培养值是{facts['training']}。" if 'training' in facts else '培养进度尚无记载。')
        if any(word in q for word in ('师', '学', '课', '书', '近况')):
            teacher = facts['teacher']
            if teacher == '尚未延师':
                intro += '尚未拜师，正盼陛下指点。'
            elif teacher == '师傅名籍待核':
                intro += '师傅名籍待核，请陛下向宗人府查问。'
            else:
                intro += f'如今跟着{teacher}先生读书。'
            if type(person.get('wenxue')) in (int, float):
                intro += f"册中记着文学{person['wenxue']}。"
            return intro
    if guest:
        if any(word in q for word in ('国库', '军费', '军务', '名册', '朝政')):
            return '在下是驿馆来客，未掌本朝账册，请陛下向当值臣工查问。'
        if any(word in q for word in ('差事', '差遣', '在忙')):
            return f"在下奉派{facts['duty']}。" if 'duty' in facts else '在下眼下没有在册的外派差事。'
    if q == '今年几岁了' or (family or guest) and any(k in q for k in ('岁', '年龄', '年纪')):
        age = person.get('age')
        return f'{name}今年{age}岁。' if type(age) is int and 0 <= age <= 150 else f'{name}的年岁尚未载明。'
    if q == '有何所长' or guest and any(k in q for k in ('擅长', '所长', '学问')):
        labels = {'武':'武艺', '智':'才智', '统':'统率', '政':'政务', '德':'品德', '魅':'仪容', '艺':'才艺', '文':'文学'}
        values = '、'.join(f'{labels.get(k, k)}{v}' for k, v in attrs_of(person, top=3))
        return f'{name}的在册资质为{values}。' if values else f'{name}的才学尚无详载。'
    if guest:
        return f'在下{name}，从西域来，现居京城驿馆。' + facts.get('intro', '')
    return f"{me}{name}，名册所录身份为{facts['office']}。"


def question_kind(question, role, person, deep, venue=''):
    """Only exact offered question buttons earn the local read-only route."""
    q = (question or '').strip()
    offered = prompts(role, person, deep)
    if not any(q.strip() == text or q.rstrip('。！？?!') == text.rstrip('。！？?!')
               for text in offered):
        return ''
    import actions
    office = actions.permission_profile(role, deep)
    kind = (person or {}).get('type')
    if kind in (2, 4, 10):
        return 'palace'
    basic = ('报上姓名与职分', '有何所长', '今年几岁了')
    if q.strip() in basic or q.rstrip('。！？?!') in {text.rstrip('。！？?!') for text in basic}:
        return 'personal'
    if office in OFFICES and q.rstrip('。！？?!') != '报上姓名与职分':
        return 'historian' if office == 'shiguan' else 'office'
    if kind in ROYAL or kind == 8 and (person or {}).get('from') == 42:
        return 'personal'
    return 'office' if office_brief(q, role, deep) else ''
