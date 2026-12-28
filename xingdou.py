"""无时之阙。表中价格、冷却与目标均由当前档重新计算。"""
from collections import Counter

import plotevent as pe
import royal_story as royal
import rolegen
import story_inventory as inventory
import card_effects_aggregation as cards


def table(key):
    return pe._load('cd_comxingdou__' + key)


def constant(key):
    return int(next(v['value'] for v in table('cfg').values() if v['flag'] == key))


def es_skills():
    import encounter_story as story
    return [r for r in story.table('defineModel__skill').values() if not r.get('off')]


def known(state, side):
    user = state.get('UserInfoManager') or {}
    flag = 'is_baijiang' if side == 'bj' else 'is_heijiang'
    mid = constant(side + '_mingren')
    obtained = ((state.get('roleCreation') or {}).get('mingchen') or {}).get('finishIdMaps') or []
    return (pe._num(user.get(flag)) == 1 or mid in obtained or
            any(rolegen._mid(r) == (mid, 2) for r in pe._roles(state) + (user.get('suicong') or [])
                if isinstance(r, dict)))


def policies(state):
    raw = (state.get('cardManager') or {}).get('carddatas', cards._storage(state, 59))
    result = {}
    for uid, row in cards._items(raw):
        if not isinstance(row, dict):
            continue
        card = cards._normalize(row, cards.CARD_FIELDS, uid)
        if (card.get('type') in (2, 'ceka') and type(card.get('id')) is int and not card.get('hide_pos')
                and cards._active(card, state['UserInfoManager'].get('huihe', 0))):
            result[card['id']] = row
    return result


def buff(state, source, bid):
    config = pe._load('cd_tanfang__buff')[str(bid)]
    entries = state.setdefault('zhuZuoData', {}).setdefault('commonBuffs', {}).setdefault(str(source), [])
    if config.get('isOnly'):
        entries[:] = [v for v in entries if isinstance(v, dict) and v.get('id') != bid]
    entries.append(dict(id=bid, delay=config.get('delayhuihe', 0), huihe=config.get('huihe') or None,
                        storyTurn=state['UserInfoManager'].get('huihe', 0)))
    return config['desc']


def progress_month(state, step):
    if not table('cfg'):
        step.note('未安装星斗配置，本月跳过星斗事务。')
        return
    user = state['UserInfoManager']
    now = pe._num(user.get('huihe'))
    if known(state, 'hj'):
        save_board(state, task_board(state))
    switches = (state.get('cardEvent') or {}).get('triggerKaiGuan') or {}
    for key in ('1078', '1176'):
        if key in switches or int(key) in switches:
            switches[key] = 0
    if known(state, 'bj'):
        has_item = pe.eval_trigger_row([44, constant('bj_daoju')], state)
        copies = sum(row['fenshen' if has_item else 'fenshen1'] for row in table('fenshen').values()
                     if pe._num(user.get('bj_qinmi')) >= row['qinmi'])
        for _ in range(copies - clone_count(state, 'bj')):
            step.note(make_clone(state, 'bj'))
    for entries in ((state.get('zhuZuoData') or {}).get('commonBuffs') or {}).values():
        for entry in list(entries or []):
            if not isinstance(entry, dict) or 'storyTurn' not in entry or entry['storyTurn'] >= now:
                continue
            entry['storyTurn'] = now
            if entry.get('delay'):
                entry['delay'] -= 1
                continue
            if entry['id'] == 5815:
                for r in pe._roles(state):
                    if royal.live(r) and r['type'] in (2, 4):
                        pe._obj_attr_add(r, ['chongai', 1, 'zhenxin', 1])
                step.note('神女有心 · 在宫妃后宠爱与痴心各增一。')
            elif entry['id'] == 5869:
                for k in ('influence', 'identity', 'visit_envoys', 'visit_traders', 'visit_students', 'visit_actors'):
                    user[k] = pe._num(user.get(k)) + (10 if k in ('influence', 'identity') else 5)
                step.note('明政 · 文化影响力与认同度各增十，来访使节、商队、学生、伶人各增五。')
            if entry.get('huihe'):
                entry['huihe'] -= 1
                if not entry['huihe']:
                    entries.remove(entry)


def clone_count(state, side):
    mid = constant(side + '_mingren')
    return sum(1 for r in pe._roles(state) if r.get('huan') and rolegen._mid(r)[0] == mid)


def make_clone(state, side):
    mid = constant(side + '_mingren')
    # 用独立名人池取得分身的初始属性，避免复制本体的官位、亲属与授业关系。
    seed = dict(UserInfoManager=dict(state['UserInfoManager']), roleManagr=dict(dataMap=[]))
    rng = royal.rng_for(mid, clone_count(state, side), seed['UserInfoManager'].get('huihe'))
    person = rolegen.Creator(seed, rng).create(1, mingren_id=mid, register=False)
    person.update(huan=1, to_jinchen=1, guanzhi=0, qinmi=seed['UserInfoManager'].get(side + '_qinmi', 0))
    royal.add_role(state, person)
    return person['name'] + '分身已入朝。'


def task_total(g):
    return max(pe._num(g.get('xtwd_num')), sum(pe._num(r.get('times')) for r in g.get('xtwd_data') or []))


def task_board(state):
    """accept 表示本月上榜，state=1 才是已领。查看表单只算预览。"""
    g = state.get('G_Global') or {}
    user = state['UserInfoManager']
    now = pe._num(user.get('huihe'))
    saved = {r['id']: r for r in g.get('xtwd_data') or [] if isinstance(r, dict) and 'id' in r}
    rows = [dict(id=t['id'], times=0, state=0, accept=False) for t in table('hjxtwd').values()]
    for row in rows:
        row.update(saved.get(row['id'], {}))
    active = next((r for r in rows if r['state'] == 1 and r['accept']), None)
    offered = [r for r in rows if r['accept'] and r is not active]
    if g.get('xtwd_turn', now) != now:
        offered = []
    limit = 5 if active else 6
    offered = offered[:limit]
    pool = [r for r in rows if r is not active and r not in offered]
    rng = royal.rng_for('问道', user.get('name'), now)
    offered.extend(rng.sample(pool, min(len(pool), limit - len(offered))))
    for row in rows:
        row['accept'] = row is active or row in offered
        row['state'] = int(row is active)
    return rows


def save_board(state, rows):
    state.setdefault('G_Global', {}).update(xtwd_data=rows, xtwd_turn=pe._num(state['UserInfoManager'].get('huihe')))


def active_task(state):
    for row in (state.get('G_Global') or {}).get('xtwd_data') or []:
        if row.get('accept') and row.get('state') == 1:
            return table('hjxtwd').get(str(row['id']))


def task_event(state, switch):
    task = active_task(state)
    if task and task['factor'][0][1] == switch:
        pe.deal_reward(state, [[13, switch, 1, 1]])


def action_progress(state, before, intent):
    """只按成功落档的本次操作计数，排除随后月结的税收、支出。"""
    task = active_task(state)
    if not task:
        return
    action = intent.get('action')
    if action == 'linxing':
        task_event(state, 1197)
    if action == 'chufa_case' and intent.get('verdict') == '严重处罚':
        task_event(state, 1198)
    if action == 'gongcheng':
        def owners(deep):
            return {c.get('guishu') for c in deep.get('cityMap', []) if isinstance(c, dict)}
        if owners(before) - owners(state) - {None, 0, 1, -1}:
            task_event(state, 1184)
    if pe._num(before['UserInfoManager'].get('money')) - pe._num(state['UserInfoManager'].get('money')) >= 300000:
        task_event(state, 1196)


def submit_task(state, values, rng):
    rows = task_board(state)
    action, tid = next(iter(values.items()))
    row = next(r for r in rows if r['id'] == tid)
    task = table('hjxtwd')[str(tid)]
    user, g = state['UserInfoManager'], state['G_Global']
    # 接取时排除旧进度，提交和放弃均执行表中 clear_kaiguan。
    pe.deal_reward(state, [[13, task['factor'][0][1], 0, 0]])
    row['state'] = int(action == 'task')
    save_board(state, rows)
    if action == 'task':
        return '已接取墟天问道 · ' + task['desc']
    if action == 'abandon':
        return '已放弃墟天问道 · ' + task['desc']
    g['xtwd_num'] = task_total(g) + 1
    row['times'] += 1
    notes = ['墟天问道', task['desc']]
    for key, attr, label in [('reward1', 'hj_hdjx', '混沌决心'), ('reward2', 'hj_tdlj', '天道两极')]:
        awards, weights = zip(*task[key])
        amount = rng.choices(awards, weights=weights)[0]
        if amount:
            user[attr] = pe._num(user.get(attr)) + amount
            notes.append(f'{label} +{amount}')
    return ' · '.join(notes)


def skill_ids(state):
    glob = cards._global(state)
    old = state.get('G_Global') or {}
    ids = glob.get('18', glob.get('cardTianMingIds', old.get('18', old.get('cardTianMingIds', []))))
    if isinstance(ids, str):
        ids = ids.replace(',', '#').split('#')
    return [int(v) for v in ids if str(v).strip().isdigit()] if isinstance(ids, list) else []


def activity_form(state, side, result, select):
    """把墟天问道的任务状态映射成可提交的界面表单。"""
    if side == '天命所归':
        due = pe._num((state.get('G_Global') or {}).get('tmsg_huihe'))
        if due > pe._num(state['UserInfoManager'].get('huihe')):
            result['reason'] = f'天命所归冷却至第{due}回合。'
            return
        known_ids = set(skill_ids(state))
        select('skill', '选择天命技能', [[v['id'], v['name']] for v in es_skills() if v['id'] not in known_ids], '暂无可用天命技能。')
    elif side == '一化千身':
        user = state['UserInfoManager']
        rows = table('hjfenshen')
        current = clone_count(state, 'hj')
        cfg = rows.get(str(current))
        if not cfg:
            result['reason'] = '黑酱分身已达上限。'
        elif pe._num(user.get('hj_tdlj')) < cfg['cost']:
            result['reason'] = f"天道两极不足，需要{cfg['cost']}。"
        elif pe._num(user.get('hj_qinmi')) < cfg['qinmi']:
            result['reason'] = f"黑酱亲密度不足，需要{cfg['qinmi']}。"
        elif task_total(state.get('G_Global') or {}) < cfg['task']:
            result['reason'] = f"需要完成{cfg['task']}个墟天问道任务。"
        else:
            result['label'] += f" · 消耗天道两极 {cfg['cost']}，现有 {user['hj_tdlj']}"
    elif side == '祭宝参天':
        items = inventory.offerings(state)
        if sum(r['count'] for r in items if r['fairy']) < 3 or sum(r['count'] * r['stars'] for r in items) < 180:
            result['reason'] = '须备三件仙灵，另需六组各满二十星的珍宝。'
            return
        result['label'] += ' · 三件仙灵与六组聚灵材料换取天道两极 +1'
        xians = [[r['id'], f"{r['name']} ×{r['count']}"] for r in items if r['fairy']]
        for i in range(1, 4):
            select('xian' + str(i), f'仙灵{i}', xians, '仙灵不足。')
        result['fields'].append(dict(key='groups', label='六合聚灵', materials=items))
    elif side == '墟天问道':
        task = active_task(state)
        if task:
            _, switch, goal, _ = task['factor'][0]
            kg = (state.get('cardEvent') or {}).get('triggerKaiGuan') or {}
            done = kg.get(str(switch), kg.get(switch, 0))
            result['label'] += f" · {task['desc']}（{done}/{goal}） · {task['rewardDesc']}"
            if all(pe.eval_trigger_row(f, state) for f in task['factor']):
                select('claim', '已达成', [[task['id'], '领取奖励']], '')
            else:
                select('abandon', '可改选返回并保留进度', [[task['id'], '放弃任务并清除进度']], '')
        else:
            eligible = [table('hjxtwd')[str(r['id'])] for r in task_board(state) if r['accept']]
            select('task', '接取一项', [[v['id'], v['desc']] for v in eligible], '本月暂无任务。')
    else:
        result['reason'] = '该活动只可在黑酱处办理。'


def candidates(state):
    people = [r for r in pe._roles(state) if isinstance(r, dict)]
    counts = Counter(r.get('id') for r in people if type(r.get('id')) is int)
    return [r for r in people if royal.live(r) and counts[r['id']] == 1]


def action(nid, option):
    if not option:
        return None
    if nid == 1600 and option[0] == '天命所归':
        return ('天命所归', 0)
    if nid == 3200 and option[0] == '墟天问道':
        return ('墟天问道', 0)
    if len(option) < 3:
        return None
    if nid in (1630, 3230):
        return ('white' if nid == 1630 else 'black', option[3])
    if nid in (1600, 3200) and option[0] not in ('拜访', '离开'):
        return (option[0], 0)


def price(state, side, key):
    white = side == 'white'
    cfg = table('tianci' if white else 'hjtianci')[str(key)]
    data = 'tianci_data' if white else 'huntianci_data'
    attr, unit = ('bj_njzn', '逆境执念') if white else ('hj_hdjx', '混沌决心')
    records = state.get('G_Global', {}).get(data) or {}
    rec = records.get(str(key), records.get(key, 0))
    count = rec.get('times', 0) if isinstance(rec, dict) else pe._num(rec)
    due = rec.get('huihe', 0) if isinstance(rec, dict) else 0
    available = pe._num(state['UserInfoManager'].get(attr))
    reason = ''
    if (not cfg['regot'] or '唯一' in cfg['name']) and count >= (cfg.get('max') or 1):
        reason = '已达领取上限。'
    elif due > state['UserInfoManager'].get('huihe', 0):
        reason = f'冷却至第{due}回合。'
    elif available < cfg['cost']:
        reason = unit + '不足。'
    return cfg, data, attr, count, f"{cfg['name']} · 需{unit}{cfg['cost']}，现有{available}", reason


def form(state, op):
    side, key = op
    user = state['UserInfoManager']
    g = state.get('G_Global', {})
    now = user.get('huihe', 0)
    fields = []
    result = dict(label=side, fields=fields, reason='')
    if key:
        *_, result['label'], result['reason'] = price(state, side, key)
        if result['reason']:
            return result

    def select(k, label, items, empty):
        if not items:
            result['reason'] = empty
        fields.append(dict(key=k, label=label, items=items))

    def target(label, test):
        select('role', label, [[r['id'], f"{r['name']} · {r.get('age', '未知')}岁"]
                               for r in candidates(state) if test(r)], '暂无合适的' + label + '。')

    if side == '天道试炼':
        if g.get('tdsl_huihe', 0) > now:
            result['reason'] = f"试炼冷却至第{g['tdsl_huihe']}回合。"
        elif g.get('tdsl_num', 0) >= constant('bjtdsl_times') and not pe.eval_trigger_row([44, constant('bj_daoju')], state):
            result['reason'] = '本局试炼次数已用尽。'
        else:
            result['label'] += ' · 未满十六岁将直接长至十六岁，能力 +50，六维 +10'
            target('皇子或公主', lambda r: r.get('type') in (3, 7) and not r.get('tdsl')
                   and type(r.get('age')) is int and r['age'] >= 0)
    elif side == 'white':
        if key == 1:
            for i, label in [(1, '地域'), (2, '性别')]:
                select('filter' + str(i), label, [[v['id'], v['name']] for v in table('czdx').values()
                                                 if v['type'] == i], '无可用设置。')
        elif key == 4:
            import harem
            result['reason'] = harem.selection_block(state)
        elif key == 6:
            if not home_cities(state):
                result['reason'] = '缺少本国驻地。'
            elif not pe._num(user.get('bj_qinmi')) or pe._num(user.get('huangwei')) <= 0:
                result['reason'] = '请先拜访白酱并积累皇威。'
        elif key == 11 and not any(r['type'] in (3, 7) for r in candidates(state)):
            result['reason'] = '暂无可培养的皇嗣。'
    elif side == 'black':
        if key == 2:
            select('card', '在用策卡', [[cid, c.get('name') or str(cid)] for cid, c in policies(state).items()],
                   '当前没有正在使用的策卡。')
        elif key == 3:
            target('有孕妃后', lambda r: r['type'] in (2, 4) and pe._num(r.get('huaiyun')) > 0)
            select('sex', '诞育', [[0, '皇子'], [1, '公主']], '')
        elif key == 4:
            target('妃后', lambda r: r['type'] in (2, 4))
        elif key == 5:
            target('随从人选', lambda r: r['type'] == 212 or (r['type'] in (302, 303) and pe._num(r.get('age')) >= 16
                                                      and pe._num(r.get('mingrenId')) > 0))
        elif key == 6:
            target('入朝皇嗣', lambda r: r['type'] in (3, 7) and pe._num(r.get('age')) >= 16 and r.get('state') == 0)
        if key in (4, 10):
            fields.append(dict(key='age', label='新年龄（14 至 99）', min=14, max=99))
    else:
        activity_form(state, side, result, select)
    return result


def validate(spec, values):
    if spec['reason']:
        return spec['reason']
    if not isinstance(values, dict) or set(values) != {f['key'] for f in spec['fields']}:
        return '请填写本项所需的选择。'
    for field in spec['fields']:
        if 'materials' in field:
            return inventory.check_offerings(field['materials'], values)
        v = values[field['key']]
        if type(v) is not int or (v not in [x[0] for x in field['items']] if 'items' in field
                                  else not field['min'] <= v <= field['max']):
            return '请重新选择' + field['label'] + '。'
    return ''


def trial(state, child, rng, step):
    user, g = state['UserInfoManager'], state.setdefault('G_Global', {})
    # 每个跨过的年龄都发礼单，保留先前尚未御批的礼仪。只改该皇嗣，不推进全局时钟。
    for age in range(child['age'] + 1, 17):
        child['age'] = age
        royal.birthday(state, child, step)
    child.update(tdsl=1, nengliValue=pe._num(child.get('nengliValue')) + 50)
    for key in ('zhili', 'wuli', 'tongyu', 'daode', 'zhengzhi', 'meili'):
        child[key] = pe._num(child.get(key)) + 10
    traits = [r for r in pe._load('cd_xingge').values() if r['id'] != child.get('xingge') and r.get('name')]
    trait = rng.choice(traits)
    child['xingge'] = trait['id']
    bid = rng.choice(list(table('tdsl').values()))['buffId']
    desc = buff(state, 106, bid)
    g.update(tdsl_num=g.get('tdsl_num', 0) + 1, tdsl_huihe=user.get('huihe', 0) + constant('bjtdsl_cd'))
    note = f"{child['name']}完成天道试炼，现年{child['age']}岁，性格转为{trait['name']}。能力 +50，六维各 +10。星斗 · {desc}"
    royal.record(state, child, note)
    due = royal.due(state, child)
    if due:
        note += '。宗人府待办 · ' + '、'.join(royal.TITLES[k] for k in due)
    return note


def home_cities(state):
    return [c for c in state.get('cityMap') or [] if isinstance(c, dict) and c.get('guishu') == 1
            and type(c.get('id')) is int]


def create_army(state, rng):
    import mapview
    user = state['UserInfoManager']
    cities = home_cities(state)
    home = next((c for c in cities if c['id'] == user.get('my_capital')), cities[0])
    creator = rolegen.Creator(state, rng)
    officers = [royal.add_role(state, creator.create(1, register=False)) for _ in range(3)]
    size = min(300000, int(user['bj_qinmi'] * user['huangwei'] * 500))
    aid = max([pe._num(a.get('id')) for a in mapview._armies(state)] + [0]) + 1
    army = dict(id=aid, guishu=1, name='天降雄师', roleId=officers[0]['id'], roleName=officers[0]['name'],
                roles=[r['id'] for r in officers], chengshi_id=home['id'], bingzhong=34, jundui=size,
                maxjundui=size, shiqi=100, xunlian=100, state=0)
    groups = state.setdefault('userjunTuan', [])
    group = next((a for a in groups if isinstance(a, dict) and a.get('countryId') == 1), None)
    if group is None:
        group = dict(countryId=1, junTuanMap=[])
        groups.append(group)
    group.setdefault('junTuanMap', []).append(dict(data=army))
    return f"{army['roleName']}领军{size}，进驻{home.get('name', home['id'])}。"


def settle(state, op, values):
    import monthly
    reason = validate(form(state, op), values)
    if reason:
        raise ValueError(reason)
    side, key = op
    user, g = state['UserInfoManager'], state.setdefault('G_Global', {})
    now = user.get('huihe', 0)
    rng = royal.rng_for(now, side, key, user.get('name'))
    role = pe._find_role(state, values['role']) if 'role' in values else None
    if side == '天道试炼':
        return trial(state, role, rng, monthly.Step(side))
    if not key or side in ('天命所归', '一化千身', '祭宝参天', '墟天问道'):
        return activity(state, side, values, rng)
    cfg, data, attr, count, _, _ = price(state, side, key)
    detail = ''
    if side == 'white':
        if key == 1:
            g['czdx_data'] = dict(wenhua=values['filter1'], sex=values['filter2'])
        elif key == 4:
            import harem
            batch = harem.begin_selection(state)
            detail = f"{batch['人数']}名候选已入殿，请到后宫殿选。"
        elif key == 6:
            detail = create_army(state, rng)
    elif key == 2:
        card = policies(state)[values['card']]
        if '1' in card:
            card.update({'13': 1, '5': now, '8': now})
        else:
            card.update(hide_pos=1, end=now, huihe=now)
        for field in ('isUsingCard', 'isActiveCard'):
            if field in card:
                card[field] = False
        detail = f"策卡 {values['card']} 已终止。"
    elif key == 3:
        step = monthly.Step('天佑诞灵')
        royal.deliver(state, role, [user.get('year'), user.get('month')], step, values['sex'])
        detail = ' '.join(step.notes)
    elif key == 4:
        role.update(age=values['age'], meili=100)
        pe._obj_attr_add(role, ['chongai', 500, 'zhenxin', 500])
        detail = f"{role['name']}现年{role['age']}岁，魅力升至百，宠爱、痴心各增五百。"
    elif key == 5:
        royal.roles(state).remove(role)
        role.update(type=8, guishu=1, state=0)
        user.setdefault('suicong', []).append(role)
        detail = role['name'] + '已入随从名册。'
    elif key == 6:
        role.update(zhuangtai='入朝', state=140)
        detail = role['name'] + '已入朝为官。'
        royal.record(state, role, detail)
    elif key == 10:
        user['age'] = values['age']
        detail = f"陛下现年{user['age']}岁。"
    user[attr] = pe._num(user[attr]) - cfg['cost']
    g.setdefault(data, {})[str(key)] = (count+1 if side == 'white' else
                                       dict(times=count+1, huihe=now + cfg['huihe']))
    unit = '逆境执念' if side == 'white' else '混沌决心'
    return f"{cfg['name']} · {unit} −{cfg['cost']}，余{user[attr]}。{detail}"


def activity(state, side, values, rng):
    user = state['UserInfoManager']
    g = state.setdefault('G_Global', {})
    now = pe._num(user.get('huihe'))
    if side == '天命所归':
        skill = next(r for r in es_skills() if r['id'] == values['skill'])
        ids = skill_ids(state) + [skill['id']]
        glob = cards._global(state)
        if not glob and 'globalData' not in state and not cards._storage(state, 29):
            state['globalData'] = glob
        for target in (glob, g):
            target['18'] = target['cardTianMingIds'] = ids
        g['tmsg_huihe'] = now + constant('bjtmsg_cd')
        return f"天命所归 · 已选「{skill['name']}」，策卡技能已更新。"
    if side == '一化千身':
        cfg = table('hjfenshen')[str(clone_count(state, 'hj'))]
        user['hj_tdlj'] -= cfg['cost']
        return f"一化千身 · 天道两极 −{cfg['cost']} · {make_clone(state, 'hj')}"
    if side == '祭宝参天':
        counts = inventory.material_counts(values)
        if not inventory.consume(state, counts):
            raise ValueError('珍宝数量不足，请重新选取。')
        user['hj_tdlj'] = pe._num(user.get('hj_tdlj')) + 1
        task_event(state, 1188)
        return f'祭宝参天 · 共献祭{sum(counts.values())}件珍宝 · 天道两极 +1。'
    if side == '墟天问道':
        return submit_task(state, values, rng)
    raise ValueError('未识别的星斗活动。')
