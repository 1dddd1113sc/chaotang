"""剧情珍宝按表号计数，预览不改档。两种入库渠道均可能存在。"""
from collections import Counter
import random

import plotevent as pe


def stock(state, include_given=False):
    catalog = pe._load('cd_zhenbao__zhenbao')
    seen = set()
    for manager, keys in [('ZhenBaoManager', ('dataMap', 'zhenbao_datas', 'list', 'zhenbaos', 'bag')),
                          ('ItemManager', ('zhenBaoBag',))]:
        source = state.get(manager) or {}
        for key in keys:
            rows = source.get(key)
            if not isinstance(rows, (dict, list)) or not rows:
                continue
            for item in rows.values() if isinstance(rows, dict) else rows:
                if not isinstance(item, dict) or (not include_given and item.get('roleId', -1) not in (None, -1)):
                    continue
                tid = item.get('tableId', item.get('id', item.get('zbId', item.get('zhenbaoId'))))
                n = item.get('num', 1)
                if type(tid) is not int or type(n) is not int or n < 1 or id(item) in seen:
                    continue
                seen.add(id(item))
                yield tid, item, catalog.get(str(tid)) or item, n
            break


def deposit(state, item):
    manager = state.setdefault('ZhenBaoManager', {})
    rows = next((manager[k] for k in ('dataMap', 'zhenbao_datas', 'list', 'zhenbaos', 'bag')
                 if isinstance(manager.get(k), (dict, list)) and manager[k]), None)
    if rows is None:
        rows = manager.setdefault('dataMap', [])
    if isinstance(rows, dict):
        uid = max((int(k) for k in rows if str(k).isdigit()), default=0) + 1
        rows[str(uid)] = item
    else:
        rows.append(item)


def examined(item):
    return item.get('appraised') or pe._num(item.get('kexindu')) >= 100


def genuine(item):
    return int(bool(item.get('reality_bool', item.get('authentic', True))))


def single(state, tid, unexamined=False, *, selected=None):
    """按单件拆分。已赏赐的物品不再参与鉴宝、祭宝或书信交付。"""
    for key, item, _, n in stock(state):
        if key != tid or (unexamined and examined(item)) or (selected is not None and selected is not item):
            continue
        if n == 1:
            return item
        item['num'] -= 1
        piece = dict(item, num=1)
        piece.pop('uid', None)
        deposit(state, piece)
        return piece


def choices(state, unexamined=False):
    counts, names = Counter(), {}
    for tid, item, row, n in stock(state):
        if unexamined and examined(item):
            continue
        counts[tid] += n
        names[tid] = row.get('name') or str(tid)
    return [[tid, f'{names[tid]} ×{n}'] for tid, n in counts.items()]


def return_pool(state):
    owned = {tid for tid, t, _, _ in stock(state, include_given=True) if genuine(t)}
    return [r for r in pe._load('cd_zhenbao__zhenbao').values()
            if r.get('jianding') == 1 and r['id'] > 0 and r['id'] not in owned]


def return_gift(state, rng):
    pool = return_pool(state)
    if not pool:
        return None
    gift = rng.choice(pool)
    deposit(state, {'id': gift['id'], 'appraised': True, 'reality_bool': 1, 'num': 1, 'from': 9, 'kexindu': 100})
    return gift['name']


def requested_id(role):
    return (role.get('jianbao') or {}).get('id', role.get('jianbao_id'))


def presents(state):
    """同名的待鉴、已鉴真品与赝品分列。选项值由表号和已知品相决定，库存重排后仍指向同一类。"""
    groups = {}
    for tid, item, row, n in stock(state):
        known = examined(item)
        status = (1 + genuine(item)) if known else (3 if item.get('from') == 9 else 0)
        key = tid * 4 + status
        label = ('待鉴', '赝品', '真品', '疑似真品')[status]
        if key not in groups:
            groups[key] = dict(tid=tid, item=item, row=row, count=0, label=label)
        groups[key]['count'] += n
    return groups


def gift_reply(state, role, action, choice=None):
    """从索要表选取答话，并按该段 206 对应的受赏人类型结算。"""
    now = state['UserInfoManager']['huihe']
    requested = requested_id(role)
    group = presents(state)[choice] if action == 'shangci' else None
    tid = group['tid'] if group else requested
    row = pe._load('cd_zhenbao__zhenbao').get(str(tid)) or (group['row'] if group else {})
    name = row.get('name') or str(tid)
    item = group['item'] if group else {}
    real = genuine(item)
    source = item.get('from', 9 if real else 0)
    props = {'reality_bool': real, 'kexindu': 100 if examined(item) else pe._num(item.get('kexindu')),
             'from': source, 'isBiaoXiangBeShiJi': int(bool(real) == (source == 9)),
             'yiGuoZhenBao': int(row.get('type') == '贡' and row.get('flag') != '通用')}
    def meets(limits):
        for op, *args in limits:
            if op == 46 and not pe._role_limit_ok([args[1:]], role, deep=state):
                return False
            if op == 211 and not pe._attr_cmp_chain(props, args):
                return False
            if op == 212 and not pe.compare(tid, args[0], requested):
                return False
        return True
    cfg = max((c for c in pe._load('cd_suoyao__startJuqing').values() if meets(c['factor'])),
              key=lambda c: c['lv'])
    rows = pe._load('cd_suoyao__' + cfg['tableName'])
    current = rows[str(random.choice(cfg[action]))]
    lines = []
    while True:
        if current['reward']:
            break
        text = current['content'].replace('{$v:[jianbao:name]}', name)
        lines.append(pe.subst_vars(text, role, state))
        if not current['nextId']:
            break
        valid = [rows[str(i)] for i in current['nextId'] if meets(rows[str(i)]['nextLimit'])]
        # 已鉴定的真伪优先于旧的初判。
        current = valid[0] if props['kexindu'] == 100 else random.choice(valid)
    if group:
        code = current['reward'][0][1]
        effects = pe._load('cd_jianbao__shangci')[str(code)]
        idx = next(i for i, types in enumerate(effects['r_type']) if role['type'] in types)
        pairs = effects['r_reward'][idx]
        # 三处漏分隔符和一处符号错误，按对应结果节点的文字还原。
        pairs = {(6, 0): ['chongai', 6, 'kuaile', 2], (6, 2): ['qinmi', 2, 'zhongcheng', 1],
                 (7, 1): ['chongai', -30, *pairs[1:]],
                 (1, 0): ['chongai', -20, 'kuaile', -10, 'madRound', 2]}.get((code, idx), pairs)
        piece = single(state, tid, selected=item)
        piece.update(roleId=role['id'], event=True)
        for attr, delta in zip(pairs[::2], pairs[1::2]):
            role[attr] = now + delta if attr in ('huizeng', 'madRound') else pe._num(role.get(attr)) + delta
        role['jianbao_name'] = name
        if effects['nubi']:
            state.setdefault('G_Global', {})['jianbao_nubi'] = dict(props, huihe=now + 1, name=role['name'],
                    type=role['type'], jianbaoName=name)
        lines.append(current['content'])
    role['jianbao_evt'] = 0
    if isinstance(role.get('jianbao'), dict):
        role['jianbao']['huihe'] = now
    return '\n'.join(lines)


def progress_month(state, step, rng=random):
    """已验真的珍宝触发当月索宝。同一个人物同一时间只处理一份请求。"""
    from core.role_state import is_present
    now = state['UserInfoManager']['huihe']
    events = pe._load('cd_jianbao__event').values()
    busy = {v.get('rid') for k, v in state.get('SceneStories', {}).items()
            if k in ('10', '11') and v.get('active')}
    for tid, item, row, _ in stock(state):
        if (item.get('event') or not examined(item) or not genuine(item)
                or item.get('from', 9) != 9 or rng.randrange(100) >= 50):
            continue
        limits = [chain for ev in events if not ev['z_factor'] or any(
            pe._attr_cmp_chain(row, f) for f in ev['z_factor']) for chain in ev['r_factor']]
        candidates = [r for r in pe._roles(state) if r.get('id') not in busy and is_present(r)
                      and not pe._derive_role_field('jianbao_evt', r, state)
                      and pe._num(r.get('huizeng')) <= now and pe._role_limit_ok(limits, r, deep=state)]
        if not candidates:
            continue
        role = rng.choice(candidates)
        role.update(jianbao=dict(id=tid, uid=item.get('uid'), huihe=now + 1), jianbao_id=tid,
                    jianbao_name=row.get('name') or str(tid))
        item['event'] = True
        step.note(f"{role['name']}求见，想一睹【{role['jianbao_name']}】。")


def consume(state, requested):
    left = Counter(requested)
    changes = []
    for tid, item, _, n in stock(state):
        take = min(left[tid], n)
        if take > 0:
            changes.append((item, n - take))
            left[tid] -= take
    if any(left.values()):
        return False
    for item, count in changes:
        item['num'] = count
    return True


def offerings(state):
    items = {}
    for tid, _, row, n in stock(state):
        fairy = row.get('type') == '仙'
        stars = 20 if fairy else row.get('_xingji')
        if type(stars) is int and stars > 0:
            items.setdefault(tid, dict(id=tid, name=row.get('name') or str(tid), stars=stars,
                                       fairy=fairy, count=0))['count'] += n
    return list(items.values())


def material_counts(values):
    counts = Counter(values['xian' + str(i)] for i in range(1, 4))
    for group in values['groups']:
        counts.update(group)
    return counts


def check_offerings(items, values):
    groups = values['groups']
    if not isinstance(groups, list) or len(groups) != 6:
        return '需要六组聚灵珍宝。'
    inventory = {item['id']: item for item in items}
    for i, group in enumerate(groups, 1):
        if (not isinstance(group, list) or not 1 <= len(group) <= 20
                or any(type(t) is not int or t not in inventory for t in group)):
            return f'请重新核对第{i}组聚灵珍宝。'
        if sum(inventory[t]['stars'] for t in group) < 20:
            return f'第{i}组聚灵不足二十星。'
    for tid, count in material_counts(values).items():
        if inventory[tid]['count'] < count:
            return inventory[tid]['name'] + '数量不足，仙灵和聚灵共用库存。'
    return ''
