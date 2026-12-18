# -*- coding: utf-8 -*-
"""Source-evidenced role creators. Mutates only the supplied expanded state.

Source: raw bundle fadf4fc8, creator bodies and offsets in
``tmp/full-replica-role-evidence/``; static configs/pools are exported in
``replica_data/role_creation.json``. Randomness accepts an injected random() stream.
Registration, followers, and embedded family members deliberately use different roots.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
import random
from functools import lru_cache

ROOT = Path(__file__).resolve().parent
ATTRS = ('wuli', 'zhili', 'daode', 'yexin', 'tongyu', 'zhengzhi', 'meili')
FEMALE_TYPES = frozenset({-1, 2, 4, 10, 11, 12, 15, 195, 197, 301, 303})
SKILL_OFFICER_TYPES = frozenset({0, 1, 207, 208, 292})
ROLE_PATH = 'resource/assets/role/'
_ROLE_ASSET_ROOTS = (
    ROOT / 'web/public/assets',
    ROOT / 'web/dist/assets',
    ROOT / 'mirror/game/resource/assets',
)


@lru_cache(None)
def _role_asset_index():
    """Index original portrait files shipped by the web or mirror asset roots."""
    found = set()
    for assets in _ROLE_ASSET_ROOTS:
        role_root = assets / 'role'
        if not role_root.is_dir():
            continue
        for path in role_root.rglob('*'):
            if path.is_file() and path.suffix.lower() in ('.jpg', '.jpeg', '.png', '.webp'):
                found.add(path.relative_to(assets).as_posix())
    return tuple(sorted(found))


def role_asset_exists(icon):
    """Return whether a saved resource/assets/role path is actually servable."""
    if not isinstance(icon, str) or not icon.strip():
        return False
    rel = icon.replace('\\', '/').lstrip('/')
    prefix = 'resource/assets/'
    if rel.startswith(prefix):
        rel = rel[len(prefix):]
    return rel in _role_asset_index()


def _ordered_by_config_ids(paths, numbers):
    """Prefer configured cultural identifiers while retaining resource-only fallbacks."""
    by_stem = {}
    for path in paths:
        by_stem.setdefault(Path(path).stem, []).append(path)
    ordered = []
    for number in numbers or ():
        for path in by_stem.pop(str(number), ()):
            if path not in ordered:
                ordered.append(path)
    for stem in sorted(by_stem, key=lambda value: (not value.isdigit(),
                                                   int(value) if value.isdigit() else 0,
                                                   value)):
        ordered.extend(sorted(by_stem[stem]))
    return ordered


def cultural_portrait_icon(culture, sex, chooser=None):
    """Choose a real portrait for foreign followers, preferring culture/gender folders."""
    cfg = _row('cd_culture__cfg', culture)
    if not isinstance(cfg, dict) or sex not in (0, 1):
        return None
    slug = next((part for part in reversed(str(cfg.get('icon') or '').split('/')) if part), '')
    if not slug:
        return None
    gender = 'nan' if sex == 0 else 'nv'
    scoped = [rel for rel in _role_asset_index()
              if rel.startswith('role/') and actual_portrait_suffix(rel, gender, slug)]
    if not scoped:
        prefix = 'role/' + str(cfg.get('icon') or '').replace('\\', '/').strip('/')
        scoped = [rel for rel in _role_asset_index() if rel.startswith(prefix)]
    if not scoped:
        return None
    numbers = cfg.get('nanbianhao' if sex == 0 else 'nvbianhao') or ()
    candidates = _ordered_by_config_ids(scoped, numbers)
    chosen = (chooser.choose(candidates)
              if chooser is not None and len(candidates) > 1 else candidates[0])
    return ROLE_PATH + chosen[len('role/'):]


def actual_portrait_suffix(rel, gender, slug):
    """Match .../<gender>/<culture-slug>/<file> without depending on asset namespace."""
    parts = Path(rel).parts
    return len(parts) >= 3 and parts[-3:-1] == (gender, slug)


@lru_cache(None)
def data():
    with (ROOT / 'replica_data/role_creation.json').open(encoding='utf-8') as stream:
        return json.load(stream)


@lru_cache(None)
def table(name):
    with (ROOT / 'tables' / (name + '.json')).open(encoding='utf-8') as stream:
        raw = json.load(stream)
    return list(raw.values()) if isinstance(raw, dict) else raw


def _row(name, ident):
    return next((row for row in table(name) if row.get('id') == ident), None)


def _user(deep):
    for key in ('UserInfoManager', 'InfoManager'):
        if isinstance(deep.get(key), dict):
            return deep[key]
    return deep.setdefault('UserInfoManager', {})


def _roles(deep):
    return (deep.get('roleManagr') or {}).get('dataMap') or []


def _fresh():
    # Only the new-data flag is part of the original RoleDataBase constructor.
    return {'-1': 1}


class JsRandom:
    """Exact MathUtils distributions, including reversed and equal endpoints."""
    def __init__(self, source=None):
        self.source = source if source is not None else random

    def index(self, size):
        return math.floor(self.source.random() * size)

    def between(self, start, stop):
        return start + math.floor(self.source.random() * (stop - start))

    def inclusive(self, start, stop):
        return start + math.floor(self.source.random() * (stop - start + 1))

    def rounded(self, start, stop):
        return math.floor(start + self.source.random() * (stop - start) + .5)

    def choose(self, values):
        if not values:
            return None
        return values[self.index(len(values))]

    def weighted(self, entries):
        # gailvArray materializes r=0;r<weight;r++; fractional weights round up.
        values = [value for value, weight in entries for _ in range(max(0, math.ceil(weight)))]
        return self.choose(values)

    def percent(self, value, lo, hi):
        return self.between(math.floor(value * (.01 * lo)), math.floor(value * (.01 * hi)))


def _culture(deep):
    countries = deep.get('shiLiMap') or deep.get('countryMap') or []
    if isinstance(countries, dict):
        countries = countries.values()
    country = next((c for c in countries if isinstance(c, dict) and c.get('id') == 1), None)
    return country.get('_wenhua', 5) if country else 5


def _init_attrs(role):
    for key in ATTRS:
        role['init' + key] = role.get(key, 0)


def _mid(role):
    value = role.get('mingren')
    if isinstance(value, dict):
        return value.get('id'), value.get('from')
    if isinstance(value, list) and len(value) > 1 and isinstance(value[1], dict):
        return value[1].get('id'), value[1].get('type')
    return role.get('mingren_id', role.get('mingrenId')), role.get('mingren_source')


class Creator:
    def __init__(self, deep, rng=None, hooks=None):
        self.deep = deep
        self.rng = JsRandom(rng)
        self.hooks = hooks or {}
        self.pools = data()['namePools']

    @property
    def user(self):
        return _user(self.deep)

    def hook(self, name, *args, default=None, **kwargs):
        callback = self.hooks.get(name)
        return callback(self.deep, *args, **kwargs) if callback else default

    def effect(self, name, params=None, factor=None):
        callback = self.hooks.get('card_effect')
        if callback:
            return callback(self.deep, name, params=params, factor=factor)
        from card_effects import apply
        enum = data()['enums']['CardOtherAttrType']
        ident = enum.get(name)
        if ident is None:
            raise KeyError('CardOtherAttrType.' + name)
        return apply(self.deep, ident, params=params, factor=factor,
                     ctx={'rng': self.rng.source, 'create_role': self.create})

    def surname(self, culture=5, officer=False):
        if officer and culture not in (5, 6, 7):
            return ''
        if officer and culture == 7:
            cfg = _row('cd_name__cfg', culture)
            weights = cfg['xingwt']
            total = sum(weights)
            roll = self.rng.index(total)
            index = 0
            for index, weight in enumerate(weights):
                roll -= weight
                if roll < 0:
                    break
            return self.rng.choose([cfg['xing1'], cfg['xing2'], cfg['xing3']][index]) or ''
        if culture == 5 or officer and culture == 6:
            key = self.rng.weighted([('_xing_0', 20), ('_xing_1', 4), ('_xing_2', 1)])
            return self.rng.choose(self.pools[key])
        if culture in (6, 7):
            return self.rng.choose(self.pools['_xing_korea' if culture == 6 else '_xing_japan'])
        return ''

    def chinese_name(self, surname, sex, single=False):
        if sex in (0, 2):
            double = self.rng.weighted([(False, 10)] + ([] if single else [(True, 10)]))
            return surname + ((self.rng.choose(self.pools['_zi_zhu']) or '') if double else '') + self.rng.choose(self.pools['_zi_nan'])
        mode = self.rng.weighted([(0, 10), (1, 10), (2, 1)])
        first = self.rng.choose(self.pools['_zi_nv'])
        return surname + first + (self.rng.choose(self.pools['_zi_nv']) if mode == 1 else first if mode == 2 else '')

    def name(self, culture, sex, surname='', single=False):
        forbidden = {r.get('name') for r in table('cd_minganci__renming')}
        while True:
            size = self.rng.index(2)  # _getWenHuaName always consumes this draw.
            value = ''
            if culture in (5, 6):
                value = self.chinese_name(surname, sex, single)
            elif culture == 7:
                cfg = _row('cd_name__cfg', culture)
                value = surname + self.rng.choose(cfg['nvming' if sex == 1 else 'nanming'])
            elif culture == 8:
                value = self.rng.choose(self.pools['xifang_name_nv' if sex == 1 else 'xifang_name_nan'])
            elif culture in (1, 2, 9):
                value = self.rng.choose(self.pools['_alabo_mingzi_nv' if sex == 1 else '_alabo_mingzi_nan'])
            elif culture in (3, 4):
                count = (4 if culture == 4 else 3) - size
                value = ''.join(self.rng.choose(self.pools['_yeman_mingzi']) for _ in range(count))
            if value not in forbidden:
                return value

    def npc_icon(self, ids):
        selection = self.rng.choose([ids] if isinstance(ids, (int, float)) else ids)
        cfg = _row('cd_culture__npc', 2 if selection is None else selection)
        numbers = cfg['iconsId']
        ident = self.rng.choose(numbers) if cfg['lianxu'] == 1 else self.rng.inclusive(numbers[0], numbers[1])
        route = cfg['route'] or 'feizi'
        age = self.rng.inclusive(*cfg['age']) if cfg['age'] else 0
        return {'id': ident, 'iconUrl': ROLE_PATH + route + '/' + str(ident) + '.jpg', 'age': age}

    def cultural_icon(self, culture, sex):
        cfg = _row('cd_culture__cfg', culture) or _row('cd_culture__cfg', 5)
        if sex not in (0, 1):
            return {'id': 0, 'iconUrl': ''}
        return self.npc_icon(cfg['nanbianhao' if sex == 0 else 'nvbianhao'])

    def set_sex(self, role, sex, culture):
        role['sex'] = sex
        role['wenhua'] = culture
        cn = {1: '阿拉伯', 2: '西域', 3: '野蛮', 4: '印度', 5: '中原', 6: '朝鲜', 7: '日本', 8: '欧洲', 9: '波斯'}.get(culture, '-')
        role['jianjie'] = '来自' + cn + '文化圈的名士'
        role['shenfen'] = '侍卫' if sex == 0 else 6 if sex == 2 else '宫女'
        if sex == 1:
            role['jianjie'] = '虚构的美人'
        cfg = _row('cd_culture__cfg', culture)
        icon = self.npc_icon(cfg['nansuicong' if sex == 0 else 'taijian' if sex == 2 else 'nvsuicong'])
        role['icon'] = (cultural_portrait_icon(culture, sex, self.rng)
                        or icon['iconUrl'])
        if icon['age']:
            role['age'] = icon['age']
        role['xing'] = self.surname(culture)
        role['name'] = self.name(culture, sex, role['xing'])

    def random_attributes(self, role, config):
        for attr, interval in data()['configs'][config]['randomRange'].items():
            role[attr] = math.floor(self.rng.between(*interval) if isinstance(interval, list) else interval)

    def personality(self):
        row = self.rng.choose(table('cd_xingge'))
        return row['id'] if row else 1

    def random_attr(self, base, factor=1.5):
        if not base:
            base = 10 + self.rng.index(35)
        return self.rng.between(base, math.floor(base * factor))

    def pregnancy(self, role):
        role['huaiyun_gailv'] = self.rng.index(40) if self.rng.index(100) < 20 else 50 + self.rng.index(30)

    def position(self):
        return self.rng.choose(table('cd_positions__guanzhi'))['name']

    def famous(self, role, ident, female=False):
        if ident is None or ident < 0:
            return False
        kind = 'mingfei' if female else 'mingchen'
        db = data()[kind]
        row = next((r for r in db['data'] if int(r['id']) == int(ident)), None)
        if row is None:
            return False
        finished = self.deep.setdefault('roleCreation', {}).setdefault(kind, {}).setdefault('finishIdMaps', [])
        if ident in finished or any(_mid(r) == (ident, row['type']) for r in _roles(self.deep)):
            return False
        cultures = {'中原': 5, '东亚': 5, '阿拉伯': 1, '西域': 2, '野蛮': 3, '游牧': 3, '蒙古': 3, '印度': 4, '朝鲜': 6, '日本': 7, '欧洲': 8, '罗马': 8, '波斯': 9}
        role.update(wenhua=cultures.get(row.get('wenhua'), 1), xing=row.get('xing', ''), name=row['mingcheng'],
                    sex=1 if int(row.get('xingbie', row.get('xi.gbie', 1))) == 0 else 0)
        personality = next((r['id'] for r in table('cd_xingge')[1:] if r['name'] == row.get('xingge')), None)
        if personality is not None:
            role['xingge'] = personality
        if female:
            role['meili'] = row['meili']
        else:
            for key in ('wuli', 'tongyu', 'zhili', 'zhengzhi', 'yexin', 'daode'):
                role[key] = row.get(key, 0)
            charm = row.get('meili')
            role['meili'] = charm if isinstance(charm, (int, float)) else self.rng.between(50, 90)
        icon = self.hook('famous_icon', role, row, female=female)
        if icon is None:
            if int(row.get('suiji', 0)):
                icon = self.cultural_icon(role['wenhua'], role['sex'])
            else:
                route = ('' if female else 'xin_rencai0/') + row['touxiang0']
                icon = {'id': int(row['touxiang1']) if str(row.get('touxiang1', '')).lstrip('-').isdigit() else 0,
                        'iconUrl': ROLE_PATH + route + '/' + str(row['touxiang1']) + '.jpg'}
        role['icon'] = icon['iconUrl']
        role['iconId'] = icon.get('id', role.get('iconId', 0))
        role['mingren'] = {'id': row['id'], 'from': row['type']}
        finished.append(ident)
        return True

    def officer(self, culture, mid=None, rtype=1, martial=False):
        r = _fresh()
        if not martial:
            r['type'] = rtype
        r.update(paixi=self.rng.index(3), xingge=self.personality(), sex=0, babyIcon=ROLE_PATH + 'luren/29.jpg')
        surnames = 0 if martial else self.effect('card_1484', factor={'attrSign': rtype, 'role': r})
        r['xing'] = self.rng.choose(surnames) if surnames else self.surname(culture, officer=not martial)
        r['name'] = self.name(culture, 0, r['xing'])
        r['wenhua'] = culture
        self.random_attributes(r, 'officer')
        icon = self.cultural_icon(culture, 0)
        r.update(icon=icon['iconUrl'], iconId=icon['id'])
        cn = {1: '阿拉伯', 2: '西域', 3: '野蛮', 4: '印度', 5: '中原', 6: '朝鲜', 7: '日本', 8: '欧洲', 9: '波斯'}.get(culture, '-')
        r['jianjie'] = '' if martial else '来自' + cn + '文化圈的名士'
        if not martial:
            selected = self.user.get('selectRoleLiHui') or {}
            if selected.get('ids') and selected.get('chaodai') == self.user.get('selectJunbenId'):
                ident = self.rng.choose(selected['ids'])
                r.update(icon=ROLE_PATH + selected['route'] + '/' + str(ident) + '.jpg', iconId=ident)
            r['meili'] = self.rng.between(35, 65)
        if mid is not None and mid >= 0:
            self.famous(r, mid)
            if not martial:
                faction = self.effect('card_1569')
                if faction:
                    r['paixi'] = int(faction)
        r.update(state=0, shouming=12 * self.rng.between(40, 80) + self.rng.index(12),
                 age=self.rng.between(16, 48))
        r['fuqin'] = self.name(culture, 0, r['xing'])
        r.update(tizhi=self.rng.between(50, 100), guanzhi=0, shiling=0,
                 birthMonth=self.rng.index(12), createMonth=self.user.get('huihe', 0), zhiwu=self.position())
        if martial:
            r['shenfen'] = '侍卫' if r['sex'] == 0 else '宫女'
            if r['sex'] == 1:
                self.pregnancy(r)
        else:
            _init_attrs(r)
        r.update(jvewei=0, guanzhi=0, city=-1)
        if not martial:
            r['shenfen'] = 0
        return r

    def consort(self, culture, mid=None):
        r = _fresh()
        self.random_attributes(r, 'feiZi')
        if mid is not None and mid >= 0:
            self.famous(r, mid, True)
            for key, base in (('wuli', 85), ('zhili', 100), ('yexin', 80), ('daode', 100), ('zhongcheng', 100)):
                r[key] = self.rng.percent(base, 50, 100)
            r['chongai'] = self.rng.between(50, 100)
            self.hook('init_famous_skin', r)
        else:
            r.update(sex=1, xingge=self.personality())
            icon = self.cultural_icon(culture, 1)
            r.update(icon=icon['iconUrl'], iconId=icon['id'], wenhua=culture)
            r['xing'] = self.surname(culture)
            r['name'] = self.name(culture, 1, r['xing'])
            r['jianjie'] = '虚构的美人'
            for key, base in (('wuli', 65), ('zhili', 60), ('yexin', 100), ('daode', 80)):
                r[key] = self.rng.percent(base, 50, 100)
            r['zhongcheng'] = self.rng.percent(70, 80, 100)
        r['zhenxin'] = self.rng.between(20, 60)
        cfg = next(row for row in table('cd_hougongqingyu__yexin') if r.get('xingge', 0) in row['xingge'])
        r['yexin'] = self.rng.between(cfg['min'], cfg['max'])
        r['age'] = self.rng.between(16, 19)
        r['shouming'] = 12 * self.rng.between(25, 60) + self.rng.index(12)
        if self.rng.index(100) < 10:
            r['shouming'] = 12 * self.rng.between(5, 25) + self.rng.index(12)
        self.effect('card_1675', params=r, factor={'role': r})
        r.update(paixi=self.rng.index(3), state=0, birthMonth=self.rng.index(12), createMonth=self.user.get('huihe', 0))
        self.pregnancy(r)
        r['jiazu'] = '当地望族'
        r['jiazuguimou'] = self.rng.index(90) + 70
        r['fuqin'] = self.name(r.get('wenhua', 5), 0, r.get('xing', ''))
        r['fuqinzhiwu'] = self.position()
        r['babyIcon'] = ROLE_PATH + 'luren/29.jpg'
        cfg = next(row for row in table('cd_lenggong__shenjia') if r.get('xingge', 0) in row['xingge'])
        r['money_max'] = self.rng.inclusive(*cfg['money'])
        _init_attrs(r)
        self.likes(r)
        return r

    def likes(self, role):
        for cfg in table('cd_qingsheng__likecfg'):
            if cfg['sex'] != role.get('sex', 0) or not cfg['age'][0] <= role['age'] <= cfg['age'][1] or role.get('xingge', 0) not in cfg['xingge']:
                continue
            count = self.rng.rounded(*cfg['number'])
            role['like_arr'] = [self.rng.rounded(*cfg['like'][i]) for i in range(count)]
            role['like_unlock_arr'] = [False] * count
            role['like_upd_round'] = 9999  # New Role still has type 999 at this point.
            self.hook('unlock_likes', role)

    def common(self, rtype, mid, culture):
        cfg = next(row for row in table('cd_role__create') if row['type'] == rtype)
        r = _fresh()
        r.update(type=rtype, xingge=self.personality(), birthMonth=self.rng.index(12), createMonth=self.user.get('huihe', 0))
        self.random_attributes(r, 'officer')
        for entry in cfg['attr']:
            r[entry[0]] = entry[1] if len(entry) == 2 else self.rng.between(*entry[1:]) if len(entry) == 3 else self.rng.choose(entry[1:])
        self.set_sex(r, r['sex'], culture)
        _init_attrs(r)
        r['fuqinzhiwu'] = self.position()
        if mid is not None:
            self.famous(r, mid, cfg.get('from') == 1)
        return r

    def suite(self, sex, mid=None, culture=5):
        base = 50 - self.rng.index(15)
        sex = self.rng.choose([1, 0]) if sex is None else sex
        intelligence, force, morality, ambition = [base - self.rng.index(10) for _ in range(4)]
        charm = 50 - self.rng.index(15)
        r = _fresh()
        r['age'] = self.rng.between(16, 19)
        self.set_sex(r, sex, culture)
        r['haogan'] = 0
        for key, value in (('zhili', intelligence), ('wuli', force), ('yexin', ambition), ('daode', morality), ('meili', charm)):
            r[key] = self.random_attr(value)
        r['zhongcheng'] = 60 + self.rng.index(30)
        r['qianli'] = self.rng.between(0, 20)
        r['shouming'] = 12 * (self.rng.index(20) + (20 if r['shenfen'] == 6 else 30))
        r['fuqin'] = self.name(r.get('wenhua', 5), 0, r['xing'])
        low = self.rng.index(2) == 1
        job = self.rng.choose(self._jobs('gongzuo_0' if low else 'gongzuo_1'))
        r['jiazu'] = r['fuqinzhiwu'] = job
        r['jiazuguimou'] = self.rng.between(0, 0) if low else self.rng.between(10, 60)
        r.update(xingge=self.personality(), paixi=self.rng.index(3), babyIcon=ROLE_PATH + 'luren/29.jpg',
                 birthMonth=self.rng.index(12), createMonth=self.user.get('huihe', 0))
        self.pregnancy(r)
        r.update(changeNuBi=1, tongyu=self.rng.between(35, 65), zhengzhi=self.rng.between(35, 65), fuqinzhiwu=self.position(), sex=sex)
        if mid is not None:
            self.famous(r, mid, sex == 1)
            if sex == 1:
                for key in ('wuli', 'zhili', 'daode', 'tongyu', 'zhengzhi', 'zhongcheng'):
                    r[key] = self.rng.inclusive(65, 85)
            r['shenfen'] = '宫女' if sex == 1 else '侍卫'
        _init_attrs(r)
        return r

    def _jobs(self, key):
        row = next((r for r in table('cd_name__name') if r.get('name') == key), None)
        if row is None:
            row = _row('cd_name__name', 5 if key == 'gongzuo_0' else 4)
        return [v for v in row['value'].split(';') if v]

    def eunuch(self, culture, mid):
        r = _fresh()
        r.update(paixi=self.rng.index(3), xingge=self.personality(), babyIcon=ROLE_PATH + 'luren/29.jpg')
        r['xing'] = self.surname(5, officer=True)
        r['name'] = self.chinese_name(r['xing'], 0)
        r['wenhua'] = culture
        self.random_attributes(r, 'officer')
        check = self.rng.between(23, 30)
        r['shiling'] = r['age'] - self.rng.between(23, 30) if r['age'] - check > 0 else 0
        r.update(icon=ROLE_PATH + 'taijian/' + str(self.rng.index(40)) + '.jpg',
                 tizhi=self.rng.between(50, 100), sex=2, birthMonth=self.rng.index(12),
                 createMonth=self.user.get('huihe', 0), guanzhi=0, type=9,
                 shouming=12 * (self.rng.index(20) + 30))
        if mid is not None:
            self.famous(r, mid)
        r['fuqin'] = self.chinese_name(r['xing'], 0)
        return r

    def taihou(self, role):
        role.update(name='太后', zhuziName=self.name(role.get('wenhua', 5), role.get('sex', 0), role.get('xing', '')),
                    shenfen=12, age=self.rng.between(45, 50), role_kuaile=self.rng.index(20) + 60)
        if _mid(role)[0] is None:
            role['age'] = self.user.get('age', 0) + self.rng.between(18, 22)
            icon = self.npc_icon([0, 2 if self.user.get('taihouImgOpen') else 48])
            role['icon'] = icon['iconUrl']
            if icon['age']:
                role['age'] = icon['age']
        role.update(shengchen=self.rng.index(12), shouming=12 * self.rng.between(15, 20) + self.rng.index(12))
        self.hook('taihou_persona', role)

    def create(self, rtype, name=None, mingren_id=None, culture=None, register=True):
        culture = _culture(self.deep) if culture is None else culture
        mid = mingren_id if mingren_id is not None and mingren_id >= 0 else None
        if mid is not None:
            source = 1 if rtype in FEMALE_TYPES else 2
            if any(_mid(r) == (mid, source) for r in _roles(self.deep)):
                mid = None
        if rtype in FEMALE_TYPES:
            role = self.consort(culture, mid)
            bonus = self.effect('meiRenMeiLiAdd') if rtype not in (11, 12, 197, 301, 303, 15) else 0
            if rtype == 10 and mid is None and bonus:
                role['meili'] += bonus
            if rtype in (11, 12):
                self.taihou(role)
        elif rtype in (180, 181, 182, 183):
            role = self.common(rtype, mid, culture)
        elif rtype == 8:
            sex = 0
            fixed = self.effect('suiCongSexFiexd')
            if fixed and mid is None and sex not in fixed:
                sex = self.rng.choose(fixed)
            role = self.suite(sex, mid, culture)
        elif rtype == 9:
            role = self.eunuch(culture, mid)
        elif rtype == 70:
            role = self.suite(0)
            role.update(type=70, birthMonth=self.rng.index(12), createMonth=self.user.get('huihe', 0))
            role['xing'] = self.surname(5, officer=True)
            role['name'] = self.chinese_name(role['xing'], 0)
            role['fuqin'] = self.chinese_name(role['xing'], 0)
            role['shenfen'] = '侍卫'
            icons = self.hook('guard_icons')
            if icons is not None:
                role['icon'] = ROLE_PATH + 'luren/' + str(self.rng.choose(icons)) + '.jpg'
            if mid is not None:
                self.famous(role, mid)
        elif rtype == 20:
            callback = self.hooks.get('create_wangye')
            if callback is None:
                raise NotImplementedError('HuangQinCreate.createWangYe requires family adapter')
            role = callback(self.deep, culture, mid, rng=self.rng.source)
        else:
            role = self.officer(culture, mid, rtype if rtype not in (5, 13) else 1, martial=rtype == 60)
            if rtype in SKILL_OFFICER_TYPES:
                role['zhongcheng'] = role.get('zhongcheng', 100) + self.official_skill(6)
            if rtype in (5, 13):
                role.update(guanzhi=0, tizhi=self.rng.between(50, 100), type=5)
                if mid is None:
                    role['icon'] = ROLE_PATH + 'taiyi/' + str(self.rng.index(data()['constants']['maxTaiYi']) + 1) + '.jpg'
                level = self.hook('building_max', [66, 67, 68, 69], default=0)
                weights = [1, 73 - 3.5 * level, 20 + 2 * level, 5 + level, 1 + .5 * level]
                skill = self.rng.weighted(list(enumerate(weights)))
                if mid is not None:
                    skill = 4
                role['exp'] = _row('cd_roleEvent__level', skill)['exp']
        role['type'] = rtype
        if rtype in (2, 4, 10):
            role['enter_hougong_duration'] = 0
        if name is not None:
            role['name'] = name
        if register:
            self.register(role)
        return role

    def follower(self, sex=0, mingren_id=None, culture=None, register=True):
        """NPC.createUserSuiCong(sex, mid, register, culture)."""
        culture = _culture(self.deep) if culture is None else culture
        mid = mingren_id if mingren_id is not None and mingren_id >= 0 else None
        fixed = self.effect('suiCongSexFiexd')
        if fixed and mid is None and sex not in fixed:
            sex = self.rng.choose(fixed)
        role = self.suite(sex, mid, culture)
        role['type'] = 8
        if register:
            self.register(role)
        return role

    def official_skill(self, skill_type):
        officers = [r for r in _roles(self.deep) if isinstance(r, dict) and r.get('type') == 1 and r.get('guanzhi', 0) > 2]
        rows = [r for r in table('cd_chenZiSkill') if r.get('type') == skill_type]
        if not rows:
            return 0
        officer = next((r for r in officers if r['guanzhi'] == rows[0]['bumen']), None)
        if officer is None:
            return 0
        rows.sort(key=lambda r: r['level'], reverse=True)
        rows = [r for r in rows if r.get('off') or self.effect('chenZiSkillOpen', params=r, factor={'role': officer, 'chenziskill': r})]
        if not rows or self.effect('card_2383', factor={'role': officer}):
            return 0
        add = self.effect('chenZiSkillAdd') or 0
        fixed = self.effect('card_2070', factor={'attrSign': rows[0]['bumen']}) or 0
        def threshold(row):
            value = row['conditionValue']
            if fixed:
                return fixed * self.user.get(row['conditionType'], 0)
            return value + math.floor(self.user.get(row['conditionType'], 0) * add) if add else value
        value = officer.get(rows[0]['conditionType'], 0)
        selected = next((r for r in rows if r['flag'] == 1 and value >= threshold(r)), None)
        if selected is None:
            selected = next((r for r in reversed(rows) if r['flag'] == 0 and threshold(r) >= value), None)
        override = self.effect('chenZiSkillLevelLimit', params=rows, factor={'role': officer, 'chenziskill': selected or {'level': 1, 'flag': 0}})
        if override:
            selected = override
        elif selected:
            boost = self.effect('chenZiSkillLevelAdd', factor={'role': officer, 'chenziskill': selected}) or 0
            if boost:
                selected = rows[max(0, min(len(rows) - 1, rows.index(selected) - int(boost)))]
        if selected is None or self.rng.index(100) >= selected['rate']:
            return 0
        multiplier = (self.effect('guoShiWuShuangEffect') or 0) + (self.effect('mingRenChenZiSkillAdd', params=officer, factor={'role': officer, 'chenziskill': selected, 'roles': officers}) or 0) + self.hook('lingyange_add', 4, False, default=0)
        result = list(selected['add'])
        if multiplier:
            result = [math.ceil(v * (1 + multiplier)) if float(v).is_integer() else float(f'{v * (1 + multiplier):.2f}') for v in result]
        return result[1:] if len(result) > 1 else result[0]

    def uid(self):
        globally = self.deep.setdefault('G_Global', {})
        if 'role_uid' not in globally:
            both = list(_roles(self.deep)) + list(self.user.get('suicong') or [])
            globally['role_uid'] = max([r.get('id', 0) for r in both if isinstance(r, dict) and isinstance(r.get('id', 0), (int, float))] + [0])
        globally['role_uid'] += 1
        return globally['role_uid']

    def register(self, role):
        role['id'] = self.uid()
        if role['type'] == 8:
            role['state'] = 0
            self.user.setdefault('suicong', []).append(role)
            for effect in ('card_1311', 'suiCongAttrAdd'):
                self.effect(effect, params=role, factor={'role': role, 'suicong': role})
            self.effect('card_2001', params=True, factor={'role': role, 'node': 35})
            return role
        self.deep.setdefault('roleManagr', {}).setdefault('dataMap', []).append(role)
        self.hook('create_mingren_skills', role, data()['enums']['ZhengCeSkillType']['CREATE_ROLE'])
        self.default_nubi(role)
        self.family(role)
        if role['type'] in (2, 3, 4, 50):
            value = self.hougong_setting(1, 1, 0, 1)
            if value != 1:
                role['shouming'] = role.get('shouming', 0) + value
        for effect in ('createRoleUserAttrAdd', 'createRoleAttrAdd', 'card_1486', 'card_2538'):
            self.effect(effect, params=role, factor={'role': role})
        self.effect('card_2001', params=True, factor={'role': role, 'node': 47})
        self.hook('record_role_jishi', role, 3)
        return role

    def hougong_setting(self, value, group=1, column=3, multiplier=.01):
        cfg = _row('cd_juqing__hg_set', group)
        settings = self.user.get('hgsetting_data') or {}
        selected = settings.get(str(group), settings.get(group, cfg['auto'])) if isinstance(settings, dict) else settings[group] if len(settings) > group else cfg['auto']
        val = cfg['percent' + str(column)][selected]
        if not val:
            return value
        result = value * val[0] * multiplier
        return min(result, val[1]) if len(val) > 1 and val[1] else result

    def nubi(self, kind, master):
        cfg = _row('cd_nubi__type', kind)
        sex = cfg['sex']
        role = self.suite(sex)
        if sex in (0, 1):
            role['icon'] = self.npc_icon(13 if sex == 0 else 3)['iconUrl']
            if sex == 0:
                role['name'] = self.chinese_name(role['xing'], 0)
        self.pregnancy(role)
        role['changeNuBi'] = 1
        role['fuqin'] = self.chinese_name(role['xing'], 0)
        role['age'] = self.rng.between(16, 25)
        role['nubi_id'] = kind
        role['zhuangtai'] = self.rng.choose(cfg['state'])
        master['feiZiNuBiNum'] = master.get('feiZiNuBiNum', 0) + 1
        role.update(type=80, nuBiIndex=master['feiZiNuBiNum'], zhuziId=master.get('id', -1),
                    zhuziName=master.get('name', ''), zhuZiType=master.get('type', 999))
        master.setdefault('nubi', []).append(role)
        self.hook('record_role_jishi', master, 2, [role])
        return role

    def default_nubi(self, role):
        if role['type'] not in (2, 4, 11):
            return
        cfg = next((r for r in table('cd_nubi__create') if role['type'] in r['type'] and role.get(r['attr'], 0) == r['weifen']), None)
        if cfg is None:
            return
        role['nubi'] = []
        for kind, count in cfg['num']:
            if kind < 5:
                for _ in range(count):
                    self.nubi(kind, role)
        extra = self.effect('nubiNumAdd', params=role, factor={'role': role}) or 0
        for _ in range(max(0, math.ceil(extra))):
            self.nubi(self.rng.choose([r['id'] for r in table('cd_nubi__type')]), role)

    def concubine(self, culture=5, sex=1):
        r = _fresh()
        r.update(xing=self.surname(culture), sex=sex, name='', age=self.rng.index(3) + 15, zinv=[], shouming=self.rng.between(36, 360))
        r['fuqin'] = self.name(culture, 0, r['xing'])
        r.update(jiazu=self.position(), huaiyun_gailv=data()['cdr11']['daChenWifeHuaiYunRate'], huaiyun=0,
                 ziNvMax=data()['cdr11']['daChenWifeZiNvMax'], icon='', iconId=-1, xingge=self.personality(),
                 wenhua=culture, type=193, meili=self.rng.inclusive(50, 80))
        r['name'] = self.name(culture, sex, r['xing'])
        icon = self.cultural_icon(culture, sex)
        r.update(icon=icon['iconUrl'], iconId=icon['id'])
        return r

    def wife(self, role, culture=5, sex=None):
        sex = (1 if role.get('sex', 0) == 0 else 0) if sex is None else sex
        famous = self.effect('createWomenMingFei', params=True, factor={'role': role})
        r = self.create(2, mingren_id=famous, register=False) if famous else self.concubine(culture, sex)
        r.update(age=role.get('age', 0) + self.rng.between(-5, 5),
                 huaiyun_gailv=data()['cdr11']['daChenWifeHuaiYunRate'], ziNvMax=data()['cdr11']['daChenWifeZiNvMax'],
                 type=203, duixiang_id=role.get('id', -1), meili=self.rng.inclusive(50, 80))
        return r

    def child(self, father, mother, age=1, sex=None):
        sex = self.rng.between(0, 2) if sex is None else sex
        famous = self.effect('card_1539', factor={'role': father})
        if famous:
            raise NotImplementedError('card_1539 famous-child selection requires matching adapter')
        r = _fresh()
        r.update(xing=father.get('xing', ''), sex=sex, name='', age=1 if father.get('age', 0) - age < 16 else age,
                 shengmu=mother.get('name', ''), shengmu_id=mother.get('id', -1), fuqin=father.get('name', ''),
                 shengfu_id=father.get('id', -1), shouming=self.rng.between(36, 720))
        r['icon'] = self.npc_icon([7, 8] if sex == 0 else [5, 6])['iconUrl']
        r['childIcon'] = self.npc_icon(9 if sex == 0 else 10)['iconUrl']
        r.update(zinv=[], type=202 if sex == 0 else 200, vrole_id=-1,
                 meili=self.rng.rounded(10, 100), xingge=self.personality())
        r['name'] = self.name(father.get('wenhua', 5), sex, r['xing'])
        r['birthMonth'] = self.user.get('month', 0)
        self.random_attributes(r, 'cardOfficer')
        _init_attrs(r)
        return r

    def family(self, role):
        if role['type'] != 1:
            return
        if role.get('duixiang') or role.get('init_duixiang') or any(r.get('id') == role.get('duixiang_id', -2) for r in _roles(self.deep)):
            return
        concubines = role.get('xiaoqie', role.get('_xiaoqie', []))
        if concubines:
            role['duixiang'] = concubines.pop(0)
            return
        age = role.get('age', 0)
        threshold = data()['cdr11']['daChenGetWifeAge']
        yes = 1 + (5 + age - threshold if age >= threshold else 0)
        no = 1 + (5 + threshold - age if age < threshold else 0)
        if self.rng.index(yes + no) >= yes:
            return
        wife = self.wife(role)
        role['duixiang'] = wife
        count = self.rng.between(1, data()['cdr11']['daChenWifeZiNvMax'])
        start_age = self.rng.between(20, 25)
        for number in range(count + 1):
            child_age = age - start_age - (number + 1) * data()['cdr11']['daChenChildAgeSub']
            if child_age <= 0:
                break
            child = self.child(role, wife, age=child_age)
            role.setdefault('zinv', []).append(child)
            wife.setdefault('zinv', []).append(copy.deepcopy(child))


def create_role(deep, rtype, name=None, mingren_id=None, culture=None, register=True, rng=None, hooks=None):
    return Creator(deep, rng, hooks).create(rtype, name, mingren_id, culture, register)


def create_wife(deep, role, culture=5, sex=None, rng=None, hooks=None):
    return Creator(deep, rng, hooks).wife(role, culture, sex)


def create_child(deep, father, mother, age=1, sex=None, rng=None, hooks=None):
    return Creator(deep, rng, hooks).child(father, mother, age, sex)


def create_nubi(deep, kind, master, rng=None, hooks=None):
    return Creator(deep, rng, hooks).nubi(kind, master)


def get_official_skill_effect(deep, skill_type, rng=None, hooks=None):
    return Creator(deep, rng, hooks).official_skill(skill_type)
