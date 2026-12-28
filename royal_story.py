"""宗人府岁时。月结发礼单，名册只读，选择经同一御批队列办结。"""
from copy import deepcopy
import hashlib
import json
import random
import re

import rolegen
from core.role_state import is_present
from harem import _saved_number as number, teacher_issue


TITLES = {'draw': '抓周礼', 'school': '七岁入学', 'crown': '加冠礼', 'adult': '公主成人礼',
          'marry': '御前议婚', 'remarry': '续弦', 'title': '赐封号', 'lesson': '书房争执'}


def rng_for(*parts):
    data = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return random.Random(hashlib.sha256(data.encode()).digest())


def roles(state):
    return (state.get('roleManagr') or {}).get('dataMap') or []


def identity(role):
    return {k: role.get(k) for k in ('id', 'type', 'name', 'icon', 'shengmu_id', 'birthMonth')}


def live(role):
    return (is_present(role) and type(role.get('id')) is int and role['id'] >= 0
            and number(role.get('state')) in (0, 140) and number(role.get('shouming')) is not None)


def record(state, child, text):
    user = state['UserInfoManager']
    events = child.setdefault('royal_log', [])
    events.append({'year': user.get('year'), 'month': user.get('month'), 'text': text})
    del events[:-64]


def add_role(state, person):
    user = state['UserInfoManager']
    high = max((r['id'] for r in roles(state) + (user.get('suicong') or [])
                if isinstance(r, dict) and type(r.get('id')) is int), default=0)
    counters = state.setdefault('G_Global', {})
    counters['role_uid'] = max(number(counters.get('role_uid')) or 0, high) + 1
    person['id'] = counters['role_uid']
    state['roleManagr']['dataMap'].append(person)
    return person


def young_mode(state):
    return number(state['UserInfoManager'].get('zinvycOpen')) == 1


def due(state, child):
    """原 cfg[7/8]。旧档无历史标记时只补当龄礼仪、尚未延师的入学和成年事务。"""
    age, kind = number(child.get('age')), child.get('type')
    if (not live(child) or type(age) is not int or age < 0 or kind not in (3, 7, 50, 51)
            or sum(1 for r in roles(state) if isinstance(r, dict) and r.get('id') == child['id']) != 1):
        return []
    pending = child.get('royal_due') or []
    favor = number(child.get('chongai')) or 0
    mode = young_mode(state)
    boy = kind in (3, 50)
    events = []
    draw_age = 2 if mode else 3
    if ((boy or mode) and not child.get('zz_wupin_id')
            and number(child.get('zhuanzhou', child.get('_zhuazhou', 0))) == 0
            and age >= draw_age and ('draw' in pending or (age == draw_age and favor >= (20 if mode else 6)))):
        events.append('draw')
    if boy and age >= 7 and number(child.get('_7sui', 0)) == 0:
        if age == 7 or 'school' in pending or number(child.get('taifuId', -1)) == -1:
            events.append('school')
    if boy and age >= 10 and number(child.get('jiaguan', 0)) == 0:
        if 'crown' in pending or ((age == 10 or 'jiaguan' in child) and favor > 50):
            events.append('crown')
    if kind == 7 and age >= (17 if mode else 16) and number(child.get('chengnian', 0)) == 0:
        events.append('adult')
    if kind in (3, 7, 50) and age >= (17 if kind == 7 and mode else 16) and 'adult' not in events:
        spouse = child.get('duixiang')
        married = number(child.get('marriage', 0))
        if not spouse and married in (0, 1):
            events.append('remarry' if married else 'marry')
        elif (isinstance(spouse, dict) and spouse.get('name') and kind == 3 and child.get('shenfen') != 8
              and not child.get('huangZiFengWang') and not child.get('fenghao')):
            events.append('title')
    if child.get('royal_lesson'):
        events.append('lesson')
    return events


def birthday(state, child, step):
    if not live(child):
        return
    kind, age = child['type'], number(child.get('age'))
    if kind in (3, 50) and age in (3, 10):
        field, op = ('jiaguan', 'crown') if age == 10 else ('zhuanzhou', 'draw')
        if (not (op == 'draw' and young_mode(state)) and not child.get(field)
                and op not in due(state, child) and number(child.get('chongai')) is not None):
            child[field] = 1
            text = TITLES[op] + '从简，未达亲临所需宠爱。'
            record(state, child, text)
            step.note(child['name'] + ' · ' + text)
    events = due(state, child)
    if events:
        child['royal_due'] = events
        step.note('宗人府待办 · ' + child['name'] + ' · ' + '、'.join(TITLES[op] for op in events))


def _lines(child, source, indices, user):
    table = {r['id']: r for r in rolegen.table('cd_huangZi__' + source)}
    label = {3: '皇子', 7: '公主', 50: '皇孙', 51: '皇孙女'}[child['type']]
    values = {'皇上称呼': '母皇' if user.get('sex') == 1 else '父皇', '皇子名': child['name'],
              '皇子': label + child['name'], '皇儿': child['name']}
    result = []
    for i in indices:
        line = table[i]['duihua']
        for key, value in values.items():
            line = line.replace('【' + key + '】', value)
        result.append(line)
    return result


def _draw(state, child, rng):
    from plotevent import _attr_cmp_chain
    pool = rolegen.table('cd_zinvyangcheng__zhuazhouwupin')
    if not young_mode(state):
        classic = {r['duihua'] for r in rolegen.table('cd_huangZi__zhuazhou') if 29 <= r['id'] <= 45}
        pool = [r for r in pool if r['name'].lstrip('小') in classic]
    ids = [rng.choice(pool)['id']]
    if young_mode(state) and child.get('xingge') == 29:
        ids = []
    elif young_mode(state) and ids[0] in (1, 7) and rng.randrange(2):
        ids = [1, 7]
    row = next(r for r in rolegen.table('cd_zinvyangcheng__zhuazhoupingjia')
               if r['neirong'] == ids and (not r['tiaojian'] or any(
                   _attr_cmp_chain(child, part[2:]) for part in r['tiaojian'])))
    names = [r['name'] for r in pool if r['id'] in ids]
    return ids, '、'.join(names) or '酣睡', rng.choice(row['pingjia'])


def marriage_pool(state, child):
    rng = rng_for(identity(child), 'marriage', child.get('royal_marriages', 0))
    creator = rolegen.Creator(deepcopy(state), rng)
    girl = child['type'] == 7
    love = rng.randrange(12) < 2
    pool = []
    for _ in range(24):
        person = creator.wife(child, sex=0 if girl else 1)
        if person['name'] == child['name'] or any(r['name'] == person['name'] for r in pool):
            continue
        person.update(age=max(18, person['age']), shenfen=11 if girl else 9, state=0)
        pool.append(person)
        if len(pool) == 3:
            break
    return love, pool


def auto_teacher(state, child):
    creator = rolegen.Creator(deepcopy(state), rng_for(identity(child), 'school'))
    return creator.create(1, register=False)


def current_teacher(state, child):
    tid = number(child.get('taifuId'))
    if type(tid) is not int or tid < 0:
        return None
    matches = [r for r in roles(state) if isinstance(r, dict) and type(r.get('id')) is int and r['id'] == tid]
    return matches[0] if len(matches) == 1 and not teacher_issue(matches[0]) else None


def describe(state, child, op):
    user = state['UserInfoManager']
    name = child['name']
    event = {'op': op, 'title': TITLES[op]}
    if op == 'draw':
        mother = next((r for r in roles(state) if live(r) and r['type'] in (2, 4)
                       and r['id'] == child.get('shengmu_id')), None)
        lines = [(mother['name'] if mother else '侍婴宫女') + '已将彩毯铺好。',
                 '书册、弓箭与印章依次摆开。' + name + '伸手探向毯上……']
        choices = {'attend': '亲临抓周'}
    elif op == 'school':
        lines = _lines(child, 'sevenAge', [0, 1, 2, 3], user)
        if number(child.get('age')) > 7:
            lines[2] = name + '已过入学之年，今日补行拜师礼。'
        assigned = current_teacher(state, child)
        choices = {'keep': '沿用现师 · ' + assigned['name']} if assigned else {}
        choices.update(auto='自动安排 · ' + auto_teacher(state, child)['name'], manual='手动安排')
    elif op == 'crown':
        lines = ['宗族长老齐集殿前，礼部已备好冠服。', name + '向御座行礼，静候训诫。']
        choices = {'court': '礼部加冠', 'personal': '亲自操办 · 宠爱 +50'}
    elif op == 'adult':
        special = (number(child.get('chongai')) or 0) > 50
        lines = [name + '换上礼服，向御座辞别幼时旧称。', '尚宫奉上玉簪，请陛下为公主簪发。' if special else '宗人府呈上公主成年礼册。']
        choices = {'adult': '亲簪玉簪 · 宠爱 +25' if special else '记入成年册'}
    elif op in ('marry', 'remarry'):
        love, pool = marriage_pool(state, child)
        lines = _lines(child, 'marriage', [0, 1] if op == 'marry' else [34, 35], user)
        lines += ['前缘已尽，宗人府来请续弦。' if op == 'remarry' else '礼部呈上三份婚书。',
                  '孩儿心有所属，愿与' + pool[0]['name'] + '结为连理。' if love else '婚姻大事，愿听圣裁。']
        choices = {str(i): ('允其心愿 · ' if love and i == 0 else '赐婚 · ') + p['name'] + ' · ' + str(p['age']) + '岁'
                   for i, p in enumerate(pool)}
    elif op == 'title':
        lines = [name + '携新婚眷属入殿谢恩。', '宗人府请拟王号，录入玉牒。']
        choices = {'grant': '册封为王'}
    else:
        dispute = child['royal_lesson']
        lines = [dispute['text'], '师长请代为分忧。' if dispute['shield'] else '请陛下裁示。']
        choices = {'reflect': '抄书自省 · 培养 +1', 'warn': '当面训诫 · 宠爱 −1'}
        if dispute['shield']:
            choices['shield'] = '允师代过 · 免罚'
    event.update(lines=lines, choices=choices)
    return event


def snapshot(state, child):
    spouse = child.get('duixiang')
    return {'events': [describe(state, child, op) for op in due(state, child)],
            'history': child.get('royal_log', []), 'spouse': spouse.get('name') if isinstance(spouse, dict) else None,
            'title': child.get('fenghao'), 'favor': child.get('chongai'), 'skills': child.get('royal_skills', [])}


def validate(intent, state):
    import actions
    target = number(intent.get('target_role'))
    found = [r for r in roles(state) if isinstance(r, dict) and r.get('id') == target]
    if type(target) is not int or len(found) != 1:
        return False, '请核对宗室名籍'
    child = found[0]
    op, choice = intent.get('op'), intent.get('choice')
    if op not in due(state, child) or intent.get('target_name', child['name']) != child['name']:
        return False, '该项礼仪已办、尚未到龄或名籍有变，请重取名册'
    event = describe(state, child, op)
    if not isinstance(choice, str) or choice not in event['choices']:
        return False, '请在本次礼单中选定一项'
    decision = event['choices'][choice]
    facts = dict(child=identity(child), rank=child.get('shenfen'), op=op, choice=choice, decision=decision)
    if op == 'title':
        title = intent.get('title')
        if not isinstance(title, str) or not re.fullmatch('[一-鿿]{1,4}', title) or '王' in title or title in ('皇帝', '太子'):
            return False, '请填写一至四个汉字的封号，无需加“王”字'
        if any(is_present(r) and r.get('fenghao') in (title, title + '王') for r in roles(state)):
            return False, '此封号已有专属，请另拟'
        facts.update(title=title, spouse=identity(child['duixiang']))
        decision = '册为' + title + '王'
    elif op in ('marry', 'remarry'):
        if intent.get('wedding') not in ('court', 'personal'):
            return False, '请选定大婚仪程'
        facts.update(marriages=child.get('royal_marriages', 0), wedding=intent['wedding'])
        decision += '，' + ('亲自操办' if intent['wedding'] == 'personal' else '礼部筹备')
    elif op == 'school':
        facts.update(previous=child.get('taifuId'))
        if choice == 'keep':
            facts.update(mentor=identity(current_teacher(state, child)))
        reason = actions.zeshi_reason(child, state)
        if reason:
            return False, reason
        if choice == 'manual':
            ok, info = actions._validate_zeshi(intent, state)
            if not ok:
                return False, info
            facts.update(pair=intent['_zeshi_pair'])
            decision += ' · ' + intent['teacher_name']
    elif op == 'lesson':
        facts.update(lesson=child['royal_lesson'])
    if not actions._bind_order(intent, **facts):
        return False, '礼单已变，请重新拟办'
    intent.update(target_role=target, target_name=child['name'])
    intent['御批指引'] = child['name'] + ' · ' + event['title'] + ' · ' + decision
    return True, {'index': roles(state).index(child), 'decision': decision}


def favor(child, delta):
    child['chongai'] = max(0, (number(child.get('chongai')) or 0) + delta)


def enroll(state, child, teacher):
    if 'school' not in due(state, child):
        return False
    child.update(_7sui=1, taifu_kaiguan=1)
    if child.get('peiyang') is None:
        child['peiyang'] = 0
    favor(child, 25)
    record(state, child, '拜' + teacher['name'] + '为师，入学读书，宠爱 +25。')
    finish(child, 'school')
    return True


def finish(child, op):
    if op in (child.get('royal_due') or []):
        child['royal_due'].remove(op)


def apply(intent, state, info):
    import actions
    child = roles(state)[info['index']]
    user = state['UserInfoManager']
    op, choice = intent['op'], intent['choice']
    result = {'人物': child['name'], '礼仪': TITLES[op], '办理': info['decision']}
    joy = 0
    if op == 'draw':
        ids, items, appraisal = _draw(state, child, rng_for(identity(child), 'draw'))
        child.update(zhuanzhou=1, zz_wupin_id=ids, zz_pingjia=appraisal)
        if '_zhuazhou' in child:
            child['_zhuazhou'] = 1
        favor(child, 25)
        joy = 1
        result.update(所取=items, 评语=appraisal, 宠爱='+25')
    elif op == 'school':
        if choice == 'keep':
            teacher = current_teacher(state, child)
            if teacher is None:
                raise ValueError('现师已不可授业，请重新择师')
            enroll(state, child, teacher)
        else:
            if choice == 'auto':
                teacher = add_role(state, auto_teacher(state, child))
                intent['teacher'] = teacher['id']
            ok, pair = actions._validate_zeshi(intent, state)
            if not ok:
                raise ValueError(pair)
            actions._apply_zeshi(intent, state, pair)
            teacher = roles(state)[pair['teacher_index']]
        result.update(老师=teacher['name'], 宠爱='+25')
    elif op == 'adult':
        child['chengnian'] = 1
        if (number(child.get('chongai')) or 0) > 50:
            favor(child, 25)
            result.update(宠爱='+25')
    elif op == 'crown':
        child['jiaguan'] = 1
        if choice == 'personal':
            favor(child, 50)
        rank = number(child.get('jvewei', 0))
        if type(rank) is int and 0 <= rank < 9:
            child['jvewei'] = rank + 1
            result['爵位'] = rank + 1
    elif op in ('marry', 'remarry'):
        _, pool = marriage_pool(state, child)
        spouse = pool[int(choice)]
        child.update(chengnian=1, marriage=1, duixiang=spouse, royal_wedding=intent['wedding'],
                     royal_marriages=child.get('royal_marriages', 0) + 1)
        result.update(配偶=spouse['name'])
        joy = 2
        if intent['wedding'] == 'personal':
            favor(child, 5)
            result.update(宠爱='+5')
    elif op == 'title':
        child.update(huangZiFengWang=1, fenghao=intent['title'] + '王')
        joy = 2
    elif op == 'lesson':
        child.pop('royal_lesson')
        if choice == 'warn':
            favor(child, -1)
        elif choice == 'reflect':
            child['peiyang'] = (number(child.get('peiyang')) or 0) + 1
    if joy:
        previous = number(user.get('kuaile')) or 0
        user['kuaile'] = min(100, previous + joy)
        result['快乐'] = user['kuaile'] - previous
    finish(child, op)
    if op != 'school':
        record(state, child, ' · '.join(str(v) for k, v in result.items() if k not in ('人物', '快乐', '爵位', '配偶', '宠爱')))
    intent['结算'] = result
    return info


def teaching_skills(state, child, teacher, by_id, calendar, step):
    """类型24..26共用朝臣技能卡效。11号官缺位时由当前授业者兼领。"""
    if child.get('type') not in (3, 7, 50) or (number(child.get('age')) or 0) < 7:
        return 0
    officers = [r for r in by_id.values() if live(r) and r.get('type') == 1 and r.get('guanzhi') == 11]
    if len(officers) > 1:
        step.note('太傅技能待核 · 同职重号')
        return 0
    master = officers[0] if officers else teacher
    if not live(master):
        return 0
    # 兼领仅供本次查表，不改变任职或授业名籍。卡牌计算同样只在副本上运行。
    clone = deepcopy(state)
    acting = next(r for r in roles(clone) if isinstance(r, dict) and r.get('id') == master['id'])
    for r in roles(clone):
        if isinstance(r, dict) and r.get('type') == 1 and (r.get('guanzhi') == 11 or type(r.get('guanzhi')) is not int):
            r['guanzhi'] = 0
    acting['guanzhi'] = 11
    effects, notes = {}, []
    for kind, key in ((24, 'zhili'), (25, 'daode'), (26, 'wuli')):
        value = number(master.get(key))
        if value is None:
            continue
        acting[key] = value
        rng = rng_for(calendar, identity(child), master['id'], kind)
        effect = rolegen.get_official_skill_effect(clone, kind, rng=rng)
        if type(effect) in (int, float) and effect:
            effects[kind] = effect
            label = {24: ('教学', '误学'), 25: ('师仪', '背德'), 26: ('鼓动', '威严')}[kind][effect < 0]
            notes.append(f'{label} {effect:+}' + ('%' if kind != 24 else ''))
    if notes:
        child['royal_skills'] = [master['name'], *notes]
    else:
        child.pop('royal_skills', None)
    if 24 in effects:
        text = f"{master['name']} · {notes[0]} 培养"
        record(state, child, text)
        step.note('太傅授业 · ' + child['name'] + ' · ' + text)
    rng = rng_for(calendar, identity(child), 'dispute')
    peers = [r for r in by_id.values() if live(r) and r is not child and r.get('type') in (3, 50)
             and 7 <= (number(r.get('age')) or 0) < 16 and current_teacher(state, r) is not None]
    if (peers and number(child['age']) < 16 and not child.get('royal_lesson')
            and rng.randrange(100) < 5 + effects.get(26, 0)):
        peer = rng.choice(peers)
        child['royal_lesson'] = {'text': child['name'] + '与' + peer['name'] + '争论经义，失了礼数。',
                                 'time': calendar, 'shield': rng.randrange(100) < 20 + effects.get(25, 0)}
        step.note('宗人府待办 · ' + child['name'] + ' · 书房争执')
    return effects.get(24, 0)


def conception(state, mother):
    user = state['UserInfoManager']
    n = number(mother.get('huaiyun_gailv'))
    age, emperor = number(mother.get('age')), number(user.get('age'))
    if (not n or n < 0 or not age or not emperor or age < 18 or emperor < 18 or mother.get('type') not in (2, 4)
            or mother.get('sex', 1) != 1 or user.get('sex', 0) != 0 or mother.get('huaiyun')
            or (number(mother.get('huaiyun_hou')) or 0) > 0):
        return False
    odds = n - (age - 20) - (35 if age > 45 else 15 if age > 40 else 0)
    sire = 100 - emperor - (20 if emperor > 50 else 10 if emperor > 40 else 0)
    rng = rng_for(user.get('year'), user.get('month'), identity(mother), 'conception')
    if all(rng.randrange(100) < v for v in (n, sire + (30 if user.get('chunyao') == 1 else 0),
                                           odds + (30 if mother.get('yongyao') else 0))):
        mother.update(huaiyun=10, huaiyun_tongzhi=1, huaiyun_hou=rng.randint(4, 6))
        favor(mother, 35)
        return True
    return False


def pregnancy(state, mother, calendar, step):
    remain = number(mother.get('huaiyun'))
    if type(remain) is not int or remain <= 0:
        rest = number(mother.get('huaiyun_hou'))
        if type(rest) is int and rest > 0:
            mother['huaiyun_hou'] = rest - 1
        return
    if remain == 10:
        step.note('宫中喜讯 · ' + mother['name'] + '有孕。')
    mother['huaiyun'] = remain - 1
    if remain != 1:
        return
    deliver(state, mother, calendar, step)


def deliver(state, mother, calendar, step, sex=None):
    """自然分娩和天佑诞灵共用新生儿名籍、产后休养与玉牒。"""
    user = state['UserInfoManager']
    rng = rng_for(calendar, identity(mother), 'birth')
    creator = rolegen.Creator(state, rng)
    rolled = rng.randrange(2)
    if sex is None:
        sex = rolled
    father = dict(user, age=number(user.get('age')) or 20)
    baby = creator.child(father, mother, age=0, sex=sex)
    baby.update(type=7 if sex else 3, shenfen=4 if sex else (6 if mother['type'] == 4 else 5),
                state=0, guishu=1, jicheng=int(not sex), age=0, taifuId=-1, peiyang=0, chongai=20,
                _7sui=0, zhuanzhou=0, jiaguan=0, marriage=0, chengnian=0, taifu_kaiguan=0)
    add_role(state, baby)
    mother.update(huaiyun=0, huaiyun_hou=rng.randint(4, 6), huaiyun_tongzhi=0)
    record(state, baby, '生母' + mother['name'] + '，诞于宫中。')
    step.note('宗人府报喜 · ' + mother['name'] + '诞下' + ('公主' if sex else '皇子') + baby['name'] + '，已入玉牒。')
    return baby
