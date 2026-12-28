"""市井对白子表。按本次来访固定分支，报价与对白游标一起存档。"""
import json
import random
from collections import Counter
from copy import deepcopy

import npcTalk
import plotevent as pe
import rolegen
import story_inventory as inventory


def materials(state, create=False):
    bag = (state.get('ItemManager') or {}).get('materialBag')
    if isinstance(bag, dict) and isinstance(bag.get('idMap'), (list, dict)):
        return bag['idMap']
    return state.setdefault('materialBag', []) if create else state.get('materialBag', [])


def balance(state, tid):
    bag = materials(state)
    if isinstance(bag, list):
        value = bag[tid] if 0 <= tid < len(bag) else 0
    elif isinstance(bag, dict):
        value = bag.get(str(tid), bag.get(tid, 0))
    else:
        return None
    return value if type(value) is int and value >= 0 else None


def adjust(state, amounts):
    totals = {}
    for tid, amount in amounts.items():
        if type(tid) is not int or not 0 <= tid < 512 or type(amount) is not int:
            return False
        owned = balance(state, tid)
        if owned is None or owned + amount < 0:
            return False
        totals[tid] = owned + amount
    bag = materials(state, True)
    for tid, total in totals.items():
        if isinstance(bag, list):
            bag.extend([0] * (tid + 1 - len(bag)))
            bag[tid] = total
        else:
            bag[tid if tid in bag else str(tid)] = total
    return True


def _tree(progress):
    cfg = npcTalk.dialogue_cfg()[progress['cityDialogue']]
    return npcTalk.subtree(cfg['name'])


def _rng(p, key):
    return random.Random(str((p['cityNpcId'], p['cityDialogue'], p['visits'], key)))


def start(state, progress, cfg):
    tree = _tree(progress)
    rng = _rng(progress, 'start')
    parts = []
    for kind in cfg.get('types', []):
        pool = [i for i, r in tree.items() if r.get('type') == kind and r.get('content')]
        if pool:
            parts.append(rng.choice(pool))
    if cfg['name'] == 'bukuai2':
        progress['thief'] = rolegen.Creator(deepcopy(state), rng).follower(register=False)
    if cfg['name'] == 'biwu':
        progress['arena'] = 23 if pe._num(state['UserInfoManager'].get('wuli')) > 300 else 81
    progress['parts'] = parts[1:]
    return parts[0] if parts else min(tree)


def _trade(state, p, nid, row):
    rng = _rng(p, nid)
    catalog = pe._load('cd_material__item')
    if p['cityDialogue'] == 23 and nid == 33:
        candidates = []
        for product in catalog.values():
            needs = product.get('needId') or []
            count = product.get('needNum', 0)
            if len(needs) == 1 and count > 0 and (balance(state, needs[0]) or 0) >= count:
                candidates.append((needs[0], count, product))
        if not candidates:
            return dict(reason='暂无足量的可兑换材料。')
        tid, count, product = candidates[0]
        return dict(items=[[tid, -count], [product['id'], 1]], price=0,
                    label=f"{catalog[str(tid)]['name']} ×{count} 换 {product['name']} ×1")
    for key in ('apimaterial', 'apiweapon', 'apizhenbao'):
        raw = row.get(key)
        if not raw or raw == '1':
            continue
        cfg = json.loads(raw)
        if key == 'apizhenbao':
            if cfg.get('delete'):
                available = [(tid, r) for tid, _, r, _ in inventory.stock(state) if r.get('_xingji') in cfg['lvs']]
                if not available:
                    return dict(reason='库中没有可用的四至八星珍宝。')
                tid, item = available[0]
                person = rolegen.Creator(deepcopy(state), rng).follower(sex=int(bool(cfg.get('mingfei'))), register=False)
                return dict(payment=tid, follower=person, price=0, label=f"交付【{item['name']}】一件，救下{person['name']}，安置入随从府")
            pool = [r for r in pe._load('cd_zhenbao__zhenbao').values() if r.get('_xingji') in cfg['lvs']]
            gift = rng.choice(pool)
            return dict(treasure=gift['id'], price=abs(rng.randint(*sorted(cfg['money']))), label='珍宝【' + gift['name'] + '】')
        if not cfg.get('ids'):
            continue
        counts = Counter()
        for _ in range(cfg.get('goodNum', 1)):
            group = rng.choices(cfg['ids'], weights=cfg.get('gailv'))[0]
            counts[rng.choice(group)] += rng.randint(*cfg['num']) if cfg.get('num') else 1
        if key == 'apiweapon':
            tid, qty = next(iter(counts.items()))
            item = pe._load('cd_items')[str(tid)]
            return dict(weapon=item['name'], count=qty, price=item['price'] * qty, label=f"{item['desc']} ×{qty}")
        label = '、'.join(f"{catalog[str(k)]['name']} ×{n}" for k, n in counts.items())
        price = sum(catalog[str(k)]['cost'] * n for k, n in counts.items())
        return dict(items=[[k, n] for k, n in counts.items()], price=price, label=label)


def node(state, p, nid, opening=False):
    tree = _tree(p)
    row = tree.get(nid)
    if not row:
        return {}
    rng = _rng(p, nid)
    cfg_id = p['cityDialogue']
    text = row.get('content') or ''
    choices = []
    if opening:
        quote = _trade(state, p, nid, row)
        if quote:
            p['quote'] = quote
    quote = p.get('quote')
    if quote:
        detail = quote.get('reason') or quote['label'] + (f"，共 {quote['price']} 两" if quote['price'] else '')
        text = text.replace('【】', '') + '\n' + detail
    for button in row.get('btns', []):
        targets = [i for i in button[1:] if type(i) is int and i in tree]
        if cfg_id == 6 and nid == 21 and button[0] == '上':
            targets = [p['arena']]
        if cfg_id == 5 and nid == 8:
            targets = [22 if button[0] == '告知官府' else 23]
        if targets:
            choices.append([button[0], rng.choice(targets)])
    following = [i for i in row.get('nextID', []) if i in tree]
    if cfg_id == 5:
        thief = p['thief']
        text = text.replace('【飞贼】', thief['name'])
        if nid == 59:
            ability = (thief.get('wuli', 0) + thief.get('zhili', 0)) / 2
            weights = [9, 1, 9] if ability >= 85 else [1, 6, 1] if ability <= 55 else [1, 1, 1]
            following = rng.choices([5, 7, 8], weights)
        if nid == 10 and rng.randrange(100) < 8:
            following = [61]
        if nid == 11:
            following = [17 if thief.get('wuli', 0) >= 80 else 18]
    if not following and not choices and p.get('parts'):
        following = [p['parts'][0]]
    if opening and p.get('receipt'):
        text = p.pop('receipt')
    return dict(id=nid, content=text, btns=choices, nextId=following)


def _register_follower(state, person, rng):
    creator = rolegen.Creator(state, rng)
    role = creator.register(deepcopy(person))
    return role['name'] + '已入随从府。'


def settle(state, p, nid, answer, nxt, changes):
    user = state['UserInfoManager']
    rng = _rng(p, nid)
    cfg_id = p['cityDialogue']
    note = ''
    if answer and answer[0] in ('买', '购买', '赎走', '兑换'):
        q = p.get('quote') or {}
        if not q or q.get('reason'):
            return q.get('reason') or '货单有变，请重新询价。'
        price = q['price']
        if price and pe._num(user.get('money')) < price:
            return f'国库不足 {price} 两，可改选或稍后续谈。'
        if 'items' in q and not adjust(state, dict(q['items'])):
            return '材料不足或库存有变，请核对后再试。'
        if 'payment' in q:
            if not inventory.consume(state, {q['payment']: 1}):
                return '这件珍宝已不在库中。'
            _register_follower(state, q['follower'], rng)
        if 'treasure' in q:
            inventory.deposit(state, dict(id=q['treasure'], num=1))
        if 'weapon' in q:
            user[q['weapon']] = pe._num(user.get(q['weapon'])) + q['count']
        if price:
            user['money'] = pe._num(user['money']) - price
            changes.append(dict(who='国库', attr='money', delta=-price))
        note = '交易完成，' + q['label'] + (f'，实付 {price} 两。' if price else '。')
    elif cfg_id == 5:
        if nxt == 14:
            note = _register_follower(state, p['thief'], rng)
        elif nxt == 22:
            gain = rng.randint(10000, 100000)
            user['money'] = pe._num(user.get('money')) + gain
            note = f'飞贼已交官府，获赏银 {gain} 两。'
        elif nxt in (17, 23):
            pool = [r for r in pe._load('cd_zhenbao__zhenbao').values() if r.get('flag') in ('大臣', '通用')]
            gifts = rng.sample(pool, rng.randint(1, 2) if nxt == 23 else 1)
            for gift in gifts:
                inventory.deposit(state, dict(id=gift['id'], num=1))
            note = '获得珍宝' + '、'.join(r['name'] for r in gifts) + '。'
            if nxt == 23:
                gain = rng.randint(100, 200)
                user['baoli'] = pe._num(user.get('baoli')) + gain
                note += f'暴戾增加 {gain}。'
    elif cfg_id == 6 and nxt in (45, 93):
        import royal_story, harem
        palace, _ = harem.balanced_palace_for_consort(state)
        candidate = rolegen.Creator(deepcopy(state), rng).create(2, name='董小薰', register=False)
        candidate.update(xing='董', meili=89, state=0, gongdian=palace, jianjie='比武招亲时入宫。')
        royal_story.add_role(state, candidate)
        note = '董小薰已入宫。'
    if note:
        changes.append(dict(who='见闻', attr='记事', note=note))
        p['receipt'] = note
    if answer:
        p.pop('quote', None)
    if p.get('parts') and p['parts'][0] == nxt:
        p['parts'].pop(0)
