"""场景见闻、长篇对白和寄雁传书。游标随存档保存，客户端只提交当前选项。"""
import random
import re

import plotevent as pe
import npcgen_dyn
import rolegen
import story_inventory as inventory
import street_story
import xingdou


TABLES = ('luRen__luren_juqing', 'dialoguePlot__duihua', 'jiyanchuanshu__shuxinneirong')


def table(name):
    return pe._load('cd_' + name)


def get(name, key):
    return table(name).get(str(key)) or {}


def turn(state):
    return pe._num(state.get('UserInfoManager', {}).get('huihe'))


def cursor(state, lid):
    return state.get('SceneStories', {}).get(str(lid), {})


def correspondents(state):
    return state.get('PalaceLetters', {})


def contact(state, mid, kind):
    return next((c for c in correspondents(state).values()
                 if c['mid'] == mid and c['kind'] == kind), None)


def named_role(state, mid, kind):
    peer = contact(state, mid, kind)
    if peer and 'joined' not in peer:
        return peer['person']
    return next((r for r in pe._roles(state) + (state.get('UserInfoManager', {}).get('suicong') or [])
                 if isinstance(r, dict) and rolegen._mid(r) == (mid, kind + 1)), None)


def companion(state, role):
    if not role:
        return None
    if role.get('type') == 8:
        return pe._find_role(state, role.get('zhuziId', role.get('zhuzi_id', -1)))
    if role.get('type') == 3:
        return next(iter(pe.story_attendants(state, role)), None)


def role_matches(state, role, chain):
    return all(pe.compare(pe._derive_role_field(chain[i], role, state), chain[i+2], chain[i+1])
               for i in range(0, len(chain)-2, 3))


def matches(state, row, role=None):
    op = row[0]
    user = state.get('UserInfoManager', {})
    if op == 9:
        return npcgen_dyn.weather_of(user) in row[1:]
    if op == 8:
        if any(str(k).startswith('jianbao_nubi') for k in row[1::3]):
            gossip = state.get('G_Global', {}).get('jianbao_nubi') or {}
            if gossip:
                user = dict(user, jianbao_nubi=int(gossip.get('huihe') == turn(state)),
                            jianbao_nubi_shiji=int(gossip.get('reality_bool') == 1),
                            jianbao_nubi_biaoxiang=int(gossip.get('from') == 9))
        if 'is_baijiang' in row or 'is_heijiang' in row:
            user = dict(user, is_baijiang=int(xingdou.known(state, 'bj')),
                        is_heijiang=int(xingdou.known(state, 'hj')))
        return pe._attr_cmp_chain(user, row[1:])
    if op == 46:
        who = role if row[1] == -1 else named_role(state, row[1], int(row[2] == 222))
        if not who:
            return False
        fields = dict(who)
        country = pe._country_row(state, who.get('guishu')) or {}
        fields.update({'country#' + k: v for k, v in country.items()})
        return role_matches(state, fields, row[2 if row[1] == -1 else 3:])
    if op == 79:
        visitor = companion(state, role)
        return bool(visitor) and role_matches(state, visitor, row[1:])
    if op == 58:
        return bool(role) and pe._attr_cmp_chain(role, row[1:])
    if op == 51 and len(row) == 6 and type(row[3]) is int:
        return pe.compare(pe._zhenbao_num(state, row[3]), row[5], row[4])
    if op in (52, 53):
        data = pe._roles(state) if op == 53 else state.get('shiLiMap', [])
        count = sum(1 for r in data if isinstance(r, dict) and role_matches(state, r, row[3:]))
        return pe.compare(count, row[2], row[1])
    if op == 2 and len(row) > 4:
        return all(pe.eval_trigger_row([2, *row[i:i+3]], state, role) for i in range(1, len(row), 3))
    if op == 105:
        return any(str(row[1]) in c['read'] or row[1] in c.get('mail', []) or c.get('pending') == row[1]
                   for c in correspondents(state).values())
    if op == 106:
        return any(row[2] in c['read'].get(str(row[1]), []) for c in correspondents(state).values())
    if op == 107:
        # 与 121 号奖励共用通信簿。通信人编号和城中对白编号不是同一套编号。
        peer = correspondents(state).get(str(row[1]))
        return bool(peer) and pe._attr_cmp_chain(peer, row[2:])
    if op == 108 and len(row) >= 3:
        # 见闻和人物条件共用原版 triggerKaiGuan opcode 语义。
        return pe.eval_trigger_row(row, state, role)
    if op == 110:
        if not role:
            return False
        if pe._num(role.get('huizeng')) > turn(state):
            return bool(inventory.return_pool(state))
        return any(tid == inventory.requested_id(role) and pe._attr_cmp_chain({'isSendRole': 0}, row[1:])
                   for tid, *_ in inventory.stock(state))
    if op == 150:
        mid, _, kind = str(row[2]).partition('#')
        known = named_role(state, int(mid), int(kind or 0))
        return pe.compare(int(bool(known)), row[4], row[3])
    if op == 230:
        return pe._attr_cmp_chain(state.get('G_Global', {}), row[1:])
    return pe.eval_trigger_row(row, state, role)


def allowed(state, lr, role):
    if lr['id'] in (1, 2, 3, 4, 5) and not host_countries(state, lr['id']):
        return False
    if lr['id'] in (6, 7) and not guard(state, lr['id']):
        return False
    if lr['id'] in (15, 16) and role and role.get('storyInquiry'):
        return False
    limits = lr.get('show_limit') or []
    return not limits or any(all(matches(state, row, role) for row in get('luRen__luren_factor', key)['factor'])
                             for key in limits)


def guard(state, lid):
    guards = [r for r in pe._roles(state) if r.get('type') == (221 if lid == 6 else 219)
              and r.get('state', 0) == 0 and pe._num(r.get('shouming'), 1) > 0]
    if guards:
        index = turn(state) % len(guards)
        return next((g for g in guards if g.get('createMonth') == index), guards[index])


def host_countries(state, lid):
    import actions
    from collections import Counter
    user = state['UserInfoManager']
    countries = [c for c in state.get('shiLiMap', []) if isinstance(c, dict) and c.get('name')
                 and type(c.get('id')) is int and c['id'] > 1]
    if lid == 5:
        literature, order = map(int, get('nvguan__cfg', 127)['value'].split(';'))
        cities = [c for c in state.get('cityMap', []) if isinstance(c, dict)]
        own = [c for c in cities if c.get('guishu') == 1]
        sizes = Counter(c.get('guishu') for c in cities)
        if (not own or pe._num(user.get('wenxue')) < literature
                or sum(pe._num(c.get('minxin')) + pe._num(c.get('zhian')) for c in own) < len(own) * order
                or any(sizes[c['id']] > len(own) for c in countries)):
            return []
        return [c for c in countries if sizes[c['id']]]
    if lid == 4 and (user.get('month') != 0 or not any(r.get('type') == 11 and pe._num(r.get('shouming')) > 0
               and pe._num(r.get('age')) > 0 and r['age'] % 10 == 0 for r in pe._roles(state))):
        return []
    return [c for c in countries if pe._num(c.get('_diyi'), 100) < 100 or actions._country_relation(state, c) in (1, 2)]


def visiting_guest(state, lid):
    rng = random.Random(f'{turn(state)}-{lid}')
    country = rng.choice(host_countries(state, lid))
    people = [r for r in country.get('npcs') or [] if isinstance(r, dict) and r.get('name')
              and r.get('type') not in (300, 301) and pe._num(r.get('shouming'), 1) > 0]
    if lid != 5:
        person = rng.choice(people) if people else {'name': country['name'] + '使者'}
        return dict(name=person['name'], guishu=country['id'], icon=person.get('icon'))
    # 来客先存入见闻游标，接受后才分配正式名籍，拒绝不会占用名臣名额。
    from copy import deepcopy
    culture = country.get('_wenhua') or 5
    mid = None
    if rng.randrange(100) < int(get('nvguan__cfg', 129)['value']):
        mid = int(rng.choice(rolegen.data()['mingchen']['data'])['id'])
    guest = rolegen.Creator(deepcopy(state), rng).create(292, culture=culture, mingren_id=mid, register=False)
    guest.update(guishu=country['id'], name=guest.get('name') or country['name'] + '来客')
    return guest


def progress_month(state, step):
    user = state['UserInfoManager']
    progress_letters(state, step)
    for key, occasion in [('liChu', '立储'), ('liHou', '立后')]:
        phase = user.get(key)
        if phase == 1:
            user[key] = 2
            if host_countries(state, 2):
                step.note(occasion + '之喜，外使在鸿胪寺候见。')
        elif phase in (2, 3, 4):
            user[key] = {2: 0, 3: 4, 4: 0}[phase]


# 旧版京城人物与宫中路人的编号有重叠。每名京城人物用独立的存档键，
# 开场后由游标保存所选对白，切换时辰或重读不再抽取。
CITY_BASE = 10000
# npcRole__npc.type uses palace ids, matching luren_palace.palace.
CITY_SCENES = {'yangxin': 20, 'harem': 4, 'suburb': 2, 'city': 0, 'yipinlou': 1,
               'yunhudu': 5, 'garden': 21, 'xishi': 10, 'dongshi': 10,
               'honglu': 15, 'yiguan': 15, 'yuxiaoji': 10}


def city_routes(person):
    """普通对白按子表寻址，长篇剧情按 types 寻址。"""
    import npcTalk
    routes = []
    for cid in person.get('duihuaIds', []):
        cfg = get('npcRoleDialogue__cfg', cid)
        if cfg.get('dialog_type') == 1 and cfg.get('types') and node(1, cfg['types'][0]):
            routes.append(cfg)
        elif cfg.get('dialog_type') == 0 and npcTalk.subtree(cfg.get('name')):
            routes.append(cfg)
    return routes


def available_routes(state, person, env):
    if (not person or person.get('show') or not npcgen_dyn.attr_pass(person.get('attr'), env)
            or not all(matches(state, row) for row in person.get('factor', []))):
        return []
    previous = cursor(state, CITY_BASE + person['id'])
    if person.get('once') and previous.get('done') is not None:
        return []
    started = set(state.get('G_Global', {}).get('cityDialogueStarted', []))
    active = {p.get('cityDialogue') for p in state.get('SceneStories', {}).values()
              if isinstance(p, dict) and p.get('active')}
    return [r for r in city_routes(person) if r['id'] not in active
            and not (r.get('once') and r['id'] in started)
            and all(matches(state, row) for row in r.get('factor', []))]


def city_available(state, person, env):
    return bool(available_routes(state, person, env))


def city_entries(state, scene):
    palace = CITY_SCENES.get(scene)
    if palace is None:
        return []
    env = npcgen_dyn.runtime_env(state)
    result = []
    for person in table('npcRole__npc').values():
        if palace not in person.get('type', []):
            continue
        lid = CITY_BASE + person['id']
        progress = cursor(state, lid)
        resume = bool(progress.get('active'))
        if resume:
            config = get('npcRoleDialogue__cfg', progress.get('cityDialogue'))
        else:
            if person.get('normal') == 1 and not person.get('special'):
                continue
            routes = available_routes(state, person, env)
            if not routes:
                continue
            config = routes[0]
        name = next((s for s in person.get('name', []) if s.strip('?？ ')), '陌生人')
        task = config.get('desc', '街巷见闻').split('-')[-1].split('（')[0]
        result.append(dict(luren_id=lid, kind='event', name=name,
                           task=task, resume=resume, role_id=None, icon=None,
                           juqing=config.get('types', []), narration='', count=0))
    return sorted(result, key=lambda e: not e['resume'])


def route(lid):
    lr = get('luRen__luren', lid)
    return get('luRen__luren_dialogue', lr['juqing'][0]) if lr else {}


# 仅修正已核对过上下文的断链，留存原表供比对。键为起点，值为原跳转与修正跳转。
_PLOT_LINKS = {
    4847: ([4848], []),       # 马秀英：三项决定各有去向，没有默认去向。
    11951: ([11952], []),     # 宫女交谈结束，夜访由御花园另一条见闻触发。
    14889: ([14890], [14891]),  # 陆红雪离京的结局提示。
    # 浇水后信笺的五行 nextID 均向前错了三格。
    **{i: ([i - 2], [i + 1]) for i in range(12361, 12366)},
}


def node(kind, nid):
    src = get(TABLES[kind], nid)
    if not src:
        return {}
    text = src.get('duihua', src.get('content', ''))
    if kind == 2 and src.get('name'):
        text = src['name'] + ' · ' + text
    following = src.get(('nextId', 'nextID', 'next')[kind]) or []
    if kind == 1 and src['id'] in _PLOT_LINKS:
        broken, repaired = _PLOT_LINKS[src['id']]
        if following == broken:
            following = repaired.copy()
    return dict(src, content=text, nextId=following,
                btns=src.get('xuanxiang', src.get('btns', [])))


def buttons(state, kind, src, role):
    if kind == 3:
        return src['btns']
    limits = src.get('btn_cond' if kind == 2 else 'btnLimit', [])
    result = []
    for i, b in enumerate(src['btns']):
        if len(b) < 2:
            continue
        if i < len(limits) and limits[i]:
            if kind == 0:
                enabled = matches(state, limits[i], role)
            else:
                name, field = ('dialoguePlot__btnLimit', 'tiaojian') if kind == 1 else ('jiyanchuanshu__factor', 'btn_cond')
                enabled = any(all(matches(state, row, role) for row in get(name, k)[field]) for k in limits[i])
            if not enabled:
                continue
        result.append([b[0], int(b[1] or -1), *b[2:]])
    return result


def next_ids(state, kind, src, role, progress=None):
    if kind == 3:
        return [(i, 1) for i in src['nextId'] if i not in progress['seen']]
    options = []
    for i, nid in enumerate(src['nextId']):
        if kind == 0 and src['id'] == 149 and nid in range(150, 155) and not matches(state, src['nextLimit'][0], role):
            continue
        dest = node(kind, nid)
        if dest and all(matches(state, row, role) for row in dest.get('nextLimit', [])):
            weight = src.get('weight', [])
            options.append((int(nid), weight[i] if i < len(weight) else 1))
    return options


def choose_next(items, seed):
    if not items:
        return None
    ids, weights = zip(*items)
    return random.Random(str(seed)).choices(ids, weights=weights if sum(weights) else None)[0]


def preview(state, lid, role=None, node_id=None):
    progress = cursor(state, lid)
    if progress.get('active'):
        return progress['view']
    config = route(lid)
    if not config:
        return {}
    kind = config['type']
    nid = config['juqing'][progress.get('visits', 0) % len(config['juqing'])] if node_id is None else node_id
    row = node(kind, nid)
    return dict(id=nid, text=pe.subst_vars(row.get('content'), role, state), btns=row.get('btns', []),
                reward=row.get('reward', []), contentReward=row.get('contentReward', []), black=row.get('black', 0))


def start_letters(state, key):
    mid, _, kind = str(key).partition('#')
    mid, kind = int(mid), int(kind or 0)
    cfg = next((r for r in table('jiyanchuanshu__npc').values() if (r['npcID'], r['npcType']) == (mid, kind)), None)
    if not cfg:
        return None
    first = get('jiyanchuanshu__letters', cfg['first_id'])
    name = get(TABLES[2], first['first_id'])['name']
    person = dict(name=name, haogan=0, type=222 if kind else 204, sex=1-kind)
    return state.setdefault('PalaceLetters', {}).setdefault(str(cfg['id']), dict(
        mid=mid, kind=kind, person=person, state=0, read={}, position=-1, mail=[], started=turn(state),
        due=turn(state) + first['huihe'], depart=_departure(cfg, turn(state))))


def _departure(cfg, start):
    low, high = cfg['shouru_huihe']
    return start + random.Random(str((start, cfg['id']))).randint(low, high)


def farewell_id(cfg):
    # 配置 0 的 30 是马秀英首信。29 的署名、正文和 121 号收尾奖励均属娜依莎。
    return 29 if cfg['id'] == 0 and cfg['bye_lette'] == 30 else cfg['bye_lette']


def _period_date(cfg, index, anchor):
    if index >= len(cfg['letter_huihe']):
        return None
    low, high = cfg['letter_huihe'][index]
    rng = random.Random(str((cfg['id'], index, anchor)))
    return anchor + max(1, rng.randint(low, high))


def _legacy_mail(peer, cfg, active=None):
    """旧档已收到的信按续读、待阅、离京信排序。查询时不改档。"""
    numbers = []
    if active and active.get('active'):
        numbers.append(active['letter'])
    if peer.get('pending') is not None:
        numbers.append(peer['pending'])
    if peer.get('state') == 1 and peer.get('joined') is None:
        numbers.append(farewell_id(cfg))
    return [n for n in dict.fromkeys(numbers) if str(n) not in peer['read']]


def _migrate_letters(peer, cfg, now, active):
    """旧档的 position 指待阅期。保留已投递的信和原到期时间，只迁移一次。"""
    if 'mail' in peer:
        return
    peer['mail'] = _legacy_mail(peer, cfg, active)
    peer.pop('pending', None)
    due = peer.get('due')
    if due is None or peer.get('state') or peer.get('joined') is not None:
        peer['due'] = None
        return
    index = peer['position']
    if 'depart' not in peer:
        peer['depart'] = _departure(cfg, now)
    if index < 0:
        first = get('jiyanchuanshu__letters', cfg['first_id'])
        peer['started'] = due - first['huihe']
        if peer['mail']:
            index = 0
            due = _period_date(cfg, index, peer['started'])
    elif peer['mail']:
        index += 1
        due = _period_date(cfg, index, due)
    peer.update(position=index, due=due)


def _deliver(peer, letter, step):
    lid = letter['id']
    if lid not in peer['mail'] and str(lid) not in peer['read']:
        peer['mail'].append(lid)
        step.note(peer['person']['name'] + '来信《' + letter['name'] + '》，请往养心殿查看。')


def progress_letters(state, step):
    now = turn(state)
    for key, peer in correspondents(state).items():
        cfg = get('jiyanchuanshu__npc', key)
        if not cfg or peer.get('state') or peer.get('joined') is not None:
            continue
        _migrate_letters(peer, cfg, now, cursor(state, -1 - int(key)))
        # 首信独立到达。后续每一期从上次排期计算，读信和续读不改变日历。
        # 条件在投递时确定。月结重放只看到尚未处理的期次。
        while peer['due'] is not None and peer['due'] <= min(now, peer['depart']):
            index, anchor = peer['position'], peer['due']
            if index < 0:
                _deliver(peer, get('jiyanchuanshu__letters', cfg['first_id']), step)
                anchor = peer['started']
            elif index < len(cfg['letter_id']):
                for number in cfg['letter_id'][index]:
                    letter = get('jiyanchuanshu__letters', number)
                    if letter and all(matches(state, r, peer['person']) for r in letter['conditions']):
                        _deliver(peer, letter, step)
                        break
            peer['position'] = index + 1
            peer['due'] = _period_date(cfg, index + 1, anchor)
        if now >= peer['depart']:
            peer.update(state=1, due=None)
            _deliver(peer, get('jiyanchuanshu__letters', farewell_id(cfg)), step)


def incoming(state, key):
    """只读查询，未迁移的旧档仍能在首次月结前打开已送达的信。"""
    peer = correspondents(state).get(str(key))
    cfg = get('jiyanchuanshu__npc', key)
    if not cfg or not peer:
        return None
    if 'mail' in peer:
        if peer['mail']:
            return get('jiyanchuanshu__letters', peer['mail'][0])
        return None
    received = _legacy_mail(peer, cfg)
    if received:
        return get('jiyanchuanshu__letters', received[0])
    if peer.get('due') is None or peer['due'] > turn(state):
        return None
    if peer['state'] or peer.get('joined') is not None or peer.get('lastSentTurn') == turn(state):
        return None
    index = peer['position']
    if index >= len(cfg['letter_id']):
        return None
    ids = [cfg['first_id']] if index < 0 else cfg['letter_id'][index]
    for n in ids:
        letter = get('jiyanchuanshu__letters', n)
        if letter and str(n) not in peer['read'] and all(matches(state, r, peer['person']) for r in letter['conditions']):
            return letter
    return None


def inbox(state):
    entries = []
    for key, peer in correspondents(state).items():
        lid = -1 - int(key)
        active = cursor(state, lid)
        letter = get('jiyanchuanshu__letters', active['letter']) if active.get('active') else incoming(state, key)
        if letter:
            entries.append(dict(kind='letter', name=peer['person']['name'], task=letter['name'],
                                unread=max(1, len(peer['mail'] if 'mail' in peer else
                                                  _legacy_mail(peer, get('jiyanchuanshu__npc', key), active))),
                                luren_id=lid, resume=bool(active.get('active'))))
    return entries


def file_letter(state, lid, progress):
    key = -1-lid
    cfg = get('jiyanchuanshu__npc', key)
    peer = correspondents(state)[str(key)]
    _migrate_letters(peer, cfg, turn(state), progress)
    number = progress['letter']
    peer['read'][str(number)] = list(progress['seen'])
    if number in peer['mail']:
        peer['mail'].remove(number)


def enlist(state, row):
    mid, kind, office = row[1], row[2] if len(row) > 2 else 0, row[3] if len(row) > 3 else 2
    peer = contact(state, mid, kind)
    if not peer or 'joined' in peer or peer['state']:
        return '未达入册条件'
    import royal_story
    existing = next((r for r in pe._roles(state) + (state['UserInfoManager'].get('suicong') or [])
                     if isinstance(r, dict) and rolegen._mid(r) == (mid, kind + 1)), None)
    if existing:
        return existing['name'] + '已在册'
    creator = rolegen.Creator(state, random.Random(mid))
    person = creator.create(office, mingren_id=mid, register=False)
    if rolegen._mid(person)[0] != mid:
        return '名籍有异，未入册'
    person.update(state=0, haogan=peer['person'].get('haogan', 0))
    if office == 2:
        import harem
        person['gongdian'], _ = harem.balanced_palace_for_consort(state)
    royal_story.add_role(state, person)
    if office == 8:
        state['roleManagr']['dataMap'].pop()
        state['UserInfoManager'].setdefault('suicong', []).append(person)
    peer.update(state=2, joined=person['id'], due=None)
    return person['name'] + '已入' + {2:'后宫', 1:'朝臣名册', 8:'随从名册', 5:'太医院'}[office]


def rewards(state, rows, role, progress=None):
    deltas = []
    for row in rows:
        if not row:
            continue
        op = row[0]
        note = None
        if op == 187 and progress is not None:
            gift = inventory.return_gift(state, random)
            if gift:
                progress['gift'] = gift
                role['huizeng'] = 0
                note = role['name'] + '回赠【' + gift + '】，已收入内库。'
        elif op == 3 and row[1:3] == [-1, 'huizeng'] and role:
            role['huizeng'] = 0
            continue
        elif op == 4:
            for tid in row[1:]:
                if tid >= 0:
                    inventory.deposit(state, dict(id=tid, num=1))
                    title = get('zhenbao__zhenbao', tid).get('name') or str(tid)
                    deltas.append(dict(who='见闻', attr='记事', note=f'【{title}】已入库。'))
            continue
        elif op == 68:
            tid = row[1]
            title = get('zhenbao__zhenbao', tid).get('name') or str(tid)
            if inventory.consume(state, {tid: row[2]}):
                note = f'已交付【{title}】×{row[2]}。'
            else:
                note = f'库中没有【{title}】。'
        elif op == 22 and len(row) == 5 and isinstance(row[2], str):
            # 程安预警的四种角色，短格式没有名人筛选位。
            for target in pe._roles(state):
                if target.get('type') == row[1] and target.get('state', 0) == 0 and pe._num(target.get('shouming'), 1) > 0:
                    target[row[2]] = max(0, min(100, pe._num(target.get(row[2])) + row[3]))
            continue
        elif op == 119:
            peer = start_letters(state, row[1])
            if peer:
                pe._obj_attr_add(peer['person'], row[2:])
                note = '结识' + peer['person']['name'] + '，请留意养心殿来信。'
        elif op == 120:
            note = enlist(state, row)
        elif op == 121:
            peer = correspondents(state).get(str(row[1]))
            if peer and row[2] == 'state' and (peer.get('joined') is not None or peer.get('state') == 2):
                note = peer['person']['name'] + '已在册，保留入册记录。'
            elif peer:
                peer[row[2]] = row[3]
                if row[2] == 'state' and row[3]:
                    peer['due'] = None
                note = '已更新书信往来记录。'
        elif op == 14 and row[1] != -1:
            # 14 按名人表号与角色类型定位，直接赋值。入册后的 id 是存档名籍号。
            people = pe._roles(state) + (state['UserInfoManager'].get('suicong') or [])
            targets = [r for r in people if isinstance(r, dict) and r.get('type') == row[2]
                       and rolegen._mid(r)[0] == row[1]]
            if len(targets) == 1:
                target = targets[0]
                pe._obj_attr_add(target, row[3:], default_abs=True)
                note = target['name'] + '的名籍已更新。'
        elif op == 234 and len(row) == 3:
            # 水镜见闻与回信只改变相应文化各国的敌意，不能改动盟约或其他国家。
            field, expected, code = row[1].split('$')
            attr, amount, percent, add = row[2].split('$')
            if (field, attr, percent, add) == ('_wenhua', '_diyi', '0', '1'):
                for country in state.get('shiLiMap') or []:
                    if not isinstance(country, dict) or not pe.compare(country.get(field), int(code), int(expected)):
                        continue
                    old = country.get(attr, 0)
                    if not isinstance(old, (int, float)):
                        continue
                    country[attr] = min(99999, max(0, old + int(amount)))
                    delta = country[attr] - old
                    deltas.append(dict(who='见闻', attr='记事',
                                       note=f"{country.get('name', '外邦')} · 敌意 {delta:+}"))
                continue
        elif op == 3 and row[1] != -1:
            target = named_role(state, row[1], int(row[2] == 222))
            if target:
                pe._obj_attr_add(target, row[3:])
                note = target['name'] + ' · 好感 ' + format(row[4], '+')
        elif op == 38 and len(row) >= 3:
            note = xingdou.buff(state, row[1], random.choice(row[2:]))
        elif op == 81 and role:
            target = bound_companion(state, progress) if progress else companion(state, role)
            if not target:
                continue
            for i in range(1, len(row)-3, 4):
                k, v, _, add = row[i:i+4]
                target[k] = pe._num(target.get(k)) + v if add else v
                deltas.append(dict(who=target['name'], attr=k, to=target[k]))
            continue
        elif op == 226:
            state.setdefault('G_Global', {})[row[1]] = row[2]
            note = '鉴宝记录已更新。'
        elif op == 144 and role:
            user = state['UserInfoManager']
            user.update(songli=pe._num(user.get('songli')) + 1, songli_role=dict(role))
            for key in ('liChu', 'liHou'):
                if user.get(key) == 2:
                    user[key] = 3
            state.setdefault('G_Global', {})['lastEnvoyVisit'] = turn(state)
            note = '已记下' + role['name'] + '朝贺。'
        elif op == 145 and role:
            import royal_story
            person = dict(role, type=1, state=0, guanzhi=0, guishu=1, countryOfOrigin=role['guishu'])
            royal_story.add_role(state, person)
            note = person['name'] + '已入朝，现为赋闲。'
        elif op == 2:
            # 见闻、书信的城池效果只作用于本国。
            for key, amount in zip(row[1::2], row[2::2]):
                for city in pe._country_cities(state, 1):
                    city[key] = max(0, pe._num(city.get(key)) + amount)
                deltas.append(dict(who='本国城池', attr=key, delta=amount))
            continue
        elif op == 165 and role and progress:
            # 下一段同案的 217 确认时才收监，避免名籍先变、末段无法续读。
            progress['custody'] = True
            continue
        elif op == 217 and role:
            import actions
            custody = bool(progress and progress.get('custody'))
            actions.open_palace_case(state, role, custody)
            note = role['name'] + ('已收监，' if custody else '已列入暗查，') + '请前往衙门查案。'
        else:
            if op == 15 and row[1] == -1 and role:
                row = [15, role.get('guishu'), *row[2:]]
            if op in ('huangwei','caiyi'):
                row = [1, *row]
            if row[0] == 1 and all(isinstance(k, str) for k in row[1::2]):
                row = [1] + [v for i in range(1, len(row)-1, 2) for v in (row[i], row[i+1], 0)]
            changes, unsupported, _ = pe.deal_reward(state, [row], ctx_role=role)
            deltas.extend(changes)
            if not unsupported:
                continue
        deltas.append(dict(who='见闻', attr='记事', note=note or '此项缺少对应人物或物品，未结算。'))
    return deltas


def conversation(state, lid):
    # 人物 attr 和 factor 仅用于出场判定。剧情奖励已由对应节点执行。
    progress = cursor(state, lid)
    config = get('npcRoleDialogue__cfg', progress.get('cityDialogue'))
    if not config:
        return
    records = state.setdefault('G_Global', {})
    if config.get('once'):
        started = set(records.get('cityDialogueStarted', []))
        started.add(config['id'])
        records['cityDialogueStarted'] = sorted(started)
    if config.get('dialog_type') == 1:
        records['cityDialogue_' + str(config['id'])] = {'state': 0}
    records['lastCityDialogue'] = config['id']


def bound_companion(state, progress):
    if not progress or 'visitor' not in progress:
        return None
    rid, name, kind = progress['visitor']
    role = pe._find_role(state, rid)
    if role and role.get('name') == name and role.get('type') == kind:
        return role


def bound(state, progress):
    if 'guest' in progress:
        return progress['guest']
    if progress.get('peer') is not None:
        return correspondents(state)[str(progress['peer'])]['person']
    if 'rid' in progress:
        r = pe._find_role(state, progress['rid'])
        if r and r.get('name') == progress['name'] and r.get('type') == progress['type'] and pe._num(r.get('shouming'), 1) > 0:
            return r
    return None


def fail(text):
    return {'ok': False, 'reason': text}


def current_view(state, progress):
    view = progress['view']
    if progress['kind'] != 0:
        return view
    forms = {}
    for i, option in enumerate(progress['options']):
        op = xingdou.action(view['id'], option)
        if op:
            forms[str(i)] = xingdou.form(state, op)
        elif len(option) > 2:
            form = special_form(state, view['id'], option, progress)
            if form:
                forms[str(i)] = form
    return dict(view, forms=forms) if forms else view


def special_form(state, nid, answer, progress):
    _, _, fn, *args = answer
    money = pe._num(state['UserInfoManager'].get('money'))
    if nid == 32 and fn == 'jianbaoFunc':
        choices = inventory.choices(state, unexamined=True)
        return dict(label='鉴定一件珍宝 · 费银五千两', fields=[dict(key='treasure', label='珍宝', items=choices)],
                    reason='库中暂无待鉴珍宝。' if not choices else '国库不足五千两。' if money < 5000 else '')
    if fn == 'zenglishibingFunc' and args == [1]:
        return dict(label='赠银 · 每五百两增加五点亲密和好感', fields=[dict(key='money', label='银两', min=500, max=int(money))],
                    reason='' if money >= 500 else '国库不足五百两。')
    if fn == 'zenglishibingFunc' and args == [2]:
        choices = inventory.choices(state)
        return dict(label='赠送一件珍宝', fields=[dict(key='treasure', label='珍宝', items=choices)],
                    reason='' if choices else '库中无宝可赠。')
    if args == ['shangci']:
        role = bound(state, progress)
        choices = []
        for key, group in inventory.presents(state).items():
            mark = '所求 · ' if group['tid'] == inventory.requested_id(role) else ''
            title = group['row'].get('name') or str(group['tid'])
            choices.append([key, f"{mark}{title} · {group['label']} ×{group['count']}"])
        return dict(label='选择赏赐之物 · 仅送一件', fields=[dict(key='gift', label='珍宝', items=choices)],
                    reason='' if choices else '库中暂无可赐珍宝。')


def enter(state, progress, nid, changes):
    kind = progress['kind']
    role = bound(state, progress)
    while nid is not None and nid not in progress['seen']:
        src = street_story.node(state, progress, nid, opening=True) if kind == 3 else node(kind, nid)
        if not src:
            return fail('未找到后续对白。')
        progress['seen'].append(nid)
        for field in (() if progress.get('paid') == nid else ('preReward', 'contentReward')):
            changes.extend(rewards(state, src.get(field, []), role, progress))
        options = buttons(state, kind, src, role)
        possible = next_ids(state, kind, src, role, progress)
        if src['content'] or options or not possible:
            break
        # 无正文的路由节点不占一段，也不能漏掉离开时的奖励。
        changes.extend(rewards(state, src.get('reward', []), role, progress))
        nid = choose_next(possible, (progress['visits'], nid))
    else:
        return fail('该剧情分支已读，请重新载入见闻。')
    progress['step'] += 1
    progress['options'] = options
    text = src['content']
    if progress.get('countryName'):
        text = text.replace('{$v:[random_country_name]}', progress['countryName'])
    if kind == 0 and nid in (1, 4) and 'guest' in progress:
        text = role['name'] + ' · ' + text
    if progress.get('gift'):
        text = text.replace('{$v:[zhenbao:name]}', progress['gift'])
    if 'visitor' in progress:
        other = bound_companion(state, progress)
        text = re.sub(r'\{\$v:\[role1:(\w+)\]\}', lambda m: pe._role_var(other, m[1], state), text)
    if any(r and r[0] == 217 for r in src.get('reward', [])):
        text = f"确认后将{role['name']}的通敌案移交衙门{'收监调查' if progress.get('custody') else '暗查'}。"
    text = progress.pop('outcome', '') or pe.subst_vars(text, role, state)
    text = re.sub(r'</?font\b[^>]*>', '', text, flags=re.I)
    text = re.sub(r'\{objValue:\[user:(\w+)\]\}', lambda m: str(state['UserInfoManager'].get(m[1], 0)), text)
    if not options and src['btns']:
        text += '（当前没有符合条件的选项。）'
    view = dict(id=nid, text=text or '此处暂无后续。', ended=False, step=progress['step'],
                btns=[b[:2] for b in options], nextId=[n for n, _ in possible],
                role={k: role.get(k) for k in ('id','name','icon')} if role and 'rid' in progress else None,
                black=src.get('black', 0), deltas=changes)
    progress['view'] = dict(view, deltas=[])
    return dict(current_view(state, progress), deltas=changes)


def _legacy_street(lid, progress):
    return (lid >= CITY_BASE and progress.get('active') and progress.get('kind') == 1
            and (progress.get('cityNpcKind') == 'ordinary' or pe._num(progress.get('cityDialogue')) < 0))


def open_story(state, lid, role_id=None):
    old = cursor(state, lid)
    if _legacy_street(lid, old):
        # 旧版用负号占位并把配置号当作长篇段落号，无法按旧段落安全续读。
        person = get('npcRole__npc', lid - CITY_BASE)
        routes = [cfg for cfg in city_routes(person) if cfg['dialog_type'] == 0]
        if not routes or role_id is not None:
            return fail('旧版见闻没有对应的市井对白。')
        cfg = routes[0]
        progress = dict(active=True, kind=3, seen=[], visits=old.get('visits', 1), step=0,
                        cityDialogue=cfg['id'], cityNpcId=person['id'])
        nid = street_story.start(state, progress, cfg)
        state['SceneStories'][str(lid)] = progress
        return enter(state, progress, nid, [dict(who='见闻', attr='记事', note='旧版市井对白已从本人的首段恢复。')])
    if old.get('active'):
        if 'rid' in old and not bound(state, old):
            return fail('当事人已离场，无法继续。')
        return current_view(state, old)
    progress = dict(active=True, seen=[], visits=old.get('visits', 0)+1, step=0)
    if lid >= CITY_BASE:
        person = get('npcRole__npc', lid - CITY_BASE)
        configs = available_routes(state, person, npcgen_dyn.runtime_env(state))
        if role_id is not None or not configs:
            return fail('此人已离场或尚未赴约。')
        config = random.Random(str((lid, turn(state), old.get('visits', 0)))).choice(configs)
        progress.update(cityDialogue=config['id'], cityNpcId=person['id'])
        if config['dialog_type'] == 0:
            progress['kind'] = 3
            nid = street_story.start(state, progress, config)
        else:
            progress['kind'] = 1
            nid = config['types'][0]
    elif lid < 0:
        key = -1-lid
        letter = incoming(state, key)
        if not letter:
            return fail('此信已阅或尚未送达。')
        progress.update(kind=2, peer=key, letter=letter['id'])
        nid = letter['first_id']
    else:
        cfg = route(lid)
        lr = get('luRen__luren', lid)
        if not cfg or not lr['palace'] or lr.get('off'):
            return fail('此地没有这段见闻。')
        if old.get('done') is not None and (cfg['type'] == 1 or turn(state) < old['done'] + max(1, lr['cool'])):
            return fail('这段见闻已办结。')
        role = pe._find_role(state, role_id) if role_id is not None else None
        if lid in (6, 7):
            role = guard(state, lid)
            if not role or role_id not in (None, role['id']):
                return fail('值守人员已经轮换，请重新入场。')
            progress.update(rid=role['id'], name=role['name'], type=role['type'])
        elif lid == 12:
            progress['guest'] = dict(state.get('G_Global', {}).get('jianbao_nubi') or {})
        elif lr.get('role_limit'):
            if not role or not pe._role_limit_ok(lr['role_limit'], role, state['UserInfoManager'].get('month'), state):
                return fail('人物身份已变，请重新入场。')
            progress.update(rid=role_id, name=role['name'], type=role['type'])
            if lid in (13, 14):
                other = companion(state, role)
                if not other:
                    return fail('皇子或侍从已经离场。')
                progress['visitor'] = [other['id'], other['name'], other['type']]
                names = [c['name'] for c in state.get('shiLiMap', []) if isinstance(c, dict)
                         and c.get('name') and c.get('id') not in (0, 1)]
                progress['countryName'] = random.choice(names) if names else '异国'
        elif role_id is not None:
            return fail('此事与当前人物无关。')
        if not allowed(state, lr, role):
            return fail('时机已过，请重新入场。')
        if 1 <= lid <= 5:
            progress['guest'] = visiting_guest(state, lid)
        progress['kind'] = cfg['type']
        nid = cfg['juqing'][(progress['visits']-1) % len(cfg['juqing'])]
        pe.luren_touch(state, lid)
    state.setdefault('SceneStories', {})[str(lid)] = progress
    return enter(state, progress, nid, [])


def resume(state, lid, nid=None):
    progress = cursor(state, lid)
    if _legacy_street(lid, progress) or not progress.get('active') or nid not in (None, progress['view']['id']):
        return fail('请从本场见闻入口展开对白。')
    return current_view(state, progress)


def choose(state, lid, nid, index, selection=None):
    progress = cursor(state, lid)
    if _legacy_street(lid, progress) or not progress.get('active') or progress['view']['id'] != nid:
        return fail('这一段已读，请重新打开见闻续读。')
    kind, role = progress['kind'], bound(state, progress)
    if 'rid' in progress and not role:
        return fail('当事人已离场。')
    if 'visitor' in progress and (not bound_companion(state, progress)
                                  or bound_companion(state, progress) is not companion(state, role)):
        return fail('皇子或侍从的名籍已变。')
    src = street_story.node(state, progress, nid) if kind == 3 else node(kind, nid)
    opts = progress['options']
    if type(index) is not int or not (0 <= index < len(opts) if opts else index == -1):
        return fail('请选择当前列出的选项。')
    answer = opts[index] if opts else None
    if lid == 5 and answer and answer[1] == 5:
        if not role or role['guishu'] not in [c['id'] for c in host_countries(state, lid)]:
            return fail('当前未满足纳贤条件，暂不能入朝。')
        mid = rolegen._mid(role)
        if mid[0] is not None and any(rolegen._mid(r) == mid for r in pe._roles(state)):
            return fail('此人已在册。')
    if lid in (6, 7) and answer and len(answer) > 2 and (not role or guard(state, lid) is not role):
        return fail('值守人员已经轮换，请选择离开。')
    if lid in (15, 16):
        import actions
        if not role or role.get('state') != 0 or not actions.role_present(role):
            return fail('当事人已离宫。')
        if (progress.get('custody') or (answer and answer[0] == '收监调查')) and actions.prison_full(state):
            return fail('天牢已满，请先腾出牢位。')
    if answer and answer not in buttons(state, kind, src, role):
        return fail('此选项的条件已经改变。')
    op = xingdou.action(nid, answer) if kind == 0 and answer else None
    special_spec = special_form(state, nid, answer, progress) if kind == 0 and answer and len(answer) > 2 else None
    if op:
        reason = xingdou.validate(xingdou.form(state, op), selection)
        if reason:
            return fail(reason)
    elif special_spec:
        reason = xingdou.validate(special_spec, selection)
        if reason:
            return fail(reason)
    elif selection is not None:
        return fail('此选项无需额外选择。')
    if kind in (1, 2):
        for row in src.get('reward', []):
            if row and row[0] == 68 and pe._zhenbao_num(state, row[1]) < row[2]:
                title = get('zhenbao__zhenbao', row[1])['name']
                return fail('缺少【' + title + '】，请补齐后续读。')
    changes = [] if progress.get('paid') == nid else rewards(state, src.get('reward', []), role, progress)
    nxt = answer[1] if answer else choose_next(next_ids(state, kind, src, role, progress), (progress['visits'], nid))
    if kind == 3:
        issue = street_story.settle(state, progress, nid, answer, nxt, changes)
        if issue:
            return fail(issue)
    elif op:
        note = xingdou.settle(state, op, selection)
        if nxt > 0:
            progress['paid'] = nxt
            if op[0] == '天道试炼':
                progress['outcome'] = note
            else:
                target = node(kind, nxt)
                for field in ('preReward', 'contentReward', 'reward'):
                    changes.extend(rewards(state, target.get(field, []), role))
        changes.append(dict(who='见闻', attr='记事', note=note))
    elif answer and len(answer) > 2:
        result = special(state, role, answer, selection)
        if lid in (10, 11):
            progress['reply'] = result
        else:
            changes.append(dict(who='见闻', attr='记事', note=result))
    if nxt and nxt > 0 and nxt not in progress['seen']:
        return enter(state, progress, nxt, changes)
    if kind == 2:
        file_letter(state, lid, progress)
    elif kind in (1, 3) and lid >= CITY_BASE:
        conversation(state, lid)
    state['SceneStories'][str(lid)] = dict(done=turn(state), visits=progress['visits'])
    if kind == 2:
        following = next((entry for entry in inbox(state) if entry['luren_id'] == lid), None)
        return dict(ended=True, text='书信已收存。', deltas=changes, next_letter=following)
    return dict(ended=True, text=progress.get('reply') or '此事已毕。', deltas=changes)


def special(state, role, answer, selection):
    user = state['UserInfoManager']
    name, _, fn, *args = answer
    if name == '鉴宝':
        tid = selection['treasure']
        item = inventory.single(state, tid, unexamined=True)
        real = inventory.genuine(item)
        item.update({'appraised': True, 'reality_bool': real, 'kexindu': 100, 'from': 9 if real else 10})
        user['money'] -= 5000
        title = get('zhenbao__zhenbao', tid).get('name') or item.get('name') or str(tid)
        return f'耗银五千两，【{title}】鉴定为' + ('真品。' if real else '赝品。')
    if fn == 'zenglishibingFunc':
        if args == [1]:
            amount = selection['money']
            user['money'] -= amount
            delta = amount // 500 * 5
            role['haogan'] = pe._num(role.get('haogan')) + delta
            label = f'赠银 {amount} 两，好感 +{delta}'
        else:
            tid = selection['treasure']
            inventory.consume(state, {tid: 1})
            delta = (6 + 10 * (role.get('xihao') == tid)) if role['type'] == 221 else 3 * random.randint(2, 6)
            label = '赠予【' + (get('zhenbao__zhenbao', tid).get('name') or str(tid)) + '】'
        role['qinmi'] = pe._num(role.get('qinmi')) + delta
        return f"{role['name']} · {label}，亲密 +{delta}。"
    return inventory.gift_reply(state, role, args[0], (selection or {}).get('gift'))
