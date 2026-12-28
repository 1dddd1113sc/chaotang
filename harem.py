# -*- coding: utf-8 -*-
"""储秀名册与裁定。人物仍保存在原角色表，扩展区只记录选秀履历。"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
from pathlib import Path

from core.role_state import is_present


CONSORT_TYPES = (2, 4)
NORMAL_STATES = (None, 0, 140, "0", "140")
DECISIONS = {"admit": "册入后宫", "retain": "留居储秀阁", "dismiss": "退选出宫"}

# 原版 cd_xuanxiu.jishi 的核看条目，保留来源编号，把日常描写改为本届候见动作。
# 每条短答与同一段表现相配，供人物被追问时据实承接。
_SELECTION_IMPRESSIONS = {
    10: (
        "秀女{0}上前见礼，停在殿中候问，举止得体。",
        "回陛下，方才依礼见驾，只想着把眼前的礼数做好。陛下有何垂问，定当据实回话。",
    ),
    187: (
        "秀女{0}在殿前收住步子，依礼进退，站定后静候问话。",
        "回陛下，方才先顾着站定见礼，怕进退间失了分寸。如今已候在御前，愿听陛下垂问。",
    ),
    194: (
        "秀女{0}见礼时微微一笑，随即收敛笑意，静候问话。",
        "回陛下，方才见驾，心里既紧张又有些欢喜，便不自觉露了笑意。此刻自当专心回话。",
    ),
    206: (
        "秀女{0}从容步入殿中，站定见礼，进退之间颇有风姿。",
        "回陛下，方才只想着稳住步子、行好这一礼。若陛下愿听，眼下便可从姓名家世问起。",
    ),
    236: (
        "秀女{0}入殿时顾盼生辉，站定后便收住目光，敛手见礼。",
        "回陛下，方才入殿，目光一时随殿中景象流转，站定后便收了心神，静候陛下垂问。",
    ),
    263: (
        "秀女{0}行礼后抬眼候问，目光沉稳，气态端庄。",
        "回陛下，方才把心神放在见礼上，站定后便安静候旨。陛下所问，自当稳妥回禀。",
    ),
    305: (
        "秀女{0}应声上前，报姓名时口齿清楚，停顿也利落。",
        "回陛下，方才听见传唤，便想着先把姓名说清楚，再一件件答陛下所问。",
    ),
    330: (
        "秀女{0}入殿见礼，眉眼温和，报上姓名时语气也轻缓。",
        "回陛下，方才只想着诚心见礼、好好回话。说得慢些，也是怕漏听了陛下的垂问。",
    ),
    345: (
        "秀女{0}行礼干脆，站定后神色镇定，等着御前发问。",
        "回陛下，既已到了御前，便该把话说清楚。方才先行好礼，此刻愿坦然回话。",
    ),
    418: (
        "秀女{0}从容见礼，轻声报上姓名，神情温和。",
        "回陛下，方才见驾，想着先安定心神，诚心行礼。陛下愿问什么，便从什么说起。",
    ),
    431: (
        "秀女{0}随内侍入殿，颔首应声，待人和气。",
        "回陛下，方才内侍引路，便应声致意。到了御前，也盼能心平气和地答好陛下所问。",
    ),
    436: (
        "秀女{0}入殿时神态放松，行礼后便安静候问。",
        "回陛下，方才想着既已进殿，先把这一礼行好，旁的便等陛下垂问再说。",
    ),
    453: (
        "秀女{0}见礼后浅浅一笑，原本拘着的神情也舒展开来。",
        "回陛下，方才见驾虽有些紧张，行过礼便稍稍安心了。眼前能好好回话，心中便有几分欢喜。",
    ),
    484: (
        "秀女{0}轻声报上姓名，行礼后便安静站定。",
        "回陛下，方才心里有些拘谨，声音便轻了些。容稍定心神，陛下所问定当据实回答。",
    ),
    494: (
        "秀女{0}行礼时微微垂首，开口有些拘谨，瞧着怯场。",
        "回陛下，方才到了御前，一时有些怯场，便不自觉垂下头。承蒙垂问，心里已经安定些了。",
    ),
    515: (
        "秀女{0}停步敛手，一一做完见礼的动作，这才立定候问。",
        "回陛下，方才想着每个动作都该认真做好，便把心神放在了见礼上。如今已站定，愿听陛下垂问。",
    ),
    540: (
        "秀女{0}行礼时认真收正手势，站定后仍留心自己的步子。",
        "回陛下，方才怕手势与步子失了规矩，便多留意了些。眼下先把礼行周全，再认真回话。",
    ),
    568: (
        "秀女{0}入殿行礼，神色淡淡，报了姓名便敛声候问。",
        "回陛下，方才只想着先见礼候问，话便少了些。陛下若有垂问，自当据实作答。",
    ),
    587: (
        "秀女{0}入殿时眉眼带笑，报上姓名的语气也明快。",
        "回陛下，方才听见传唤，心里一欢喜，报姓名时也轻快了些。陛下若愿听，便一件件说来。",
    ),
    589: (
        "秀女{0}脚步轻快，走到御前才收住步子，认真行了一礼。",
        "回陛下，方才应声入殿，脚步便轻快了些。到了御前，自当先站稳见礼，再听陛下垂问。",
    ),
    622: (
        "秀女{0}在殿中小心站定，双手收拢，轻声报上姓名。",
        "回陛下，方才心里有些发紧，生怕举止有失，便多留了几分小心。容稍定心神，再细细回话。",
    ),
    649: (
        "秀女{0}行礼后略一迟疑，像要开口，又把话收了回去。",
        "回陛下，方才不知该从何处说起，怕抢了陛下的问话，便又收住了口。如今愿听陛下垂问。",
    ),
    666: (
        "秀女{0}入殿时一步一停，依着礼数站定，动作有些拘板。",
        "回陛下，方才心里只记着依礼站定，便一步步照着做，显得拘板了些。陛下垂问，自当认真回禀。",
    ),
    703: (
        "秀女{0}慢慢走入殿中，到了候问处才站定，动作略显迟缓。",
        "回陛下，方才脚步慢了些，是一时有些松懈，礼数上自当留心。如今已在御前，愿听陛下垂问。",
    ),
}


def in_palace(role):
    return is_present(role) and role.get("state") in NORMAL_STATES


def selection_record(state, role):
    records = (state.get("HaremSelection") or {}).get("records") or {}
    record = records.get(str(role.get("id"))) or {}
    if record.get("name") != role.get("name") or record.get("icon") != role.get("icon"):
        return {}
    return record


def candidate_status(state, role):
    if role.get("type") != 10 or not in_palace(role):
        return None
    status = selection_record(state, role).get("status")
    return status if status in ("pending", "retained") else "resident"


def selection_impression(state, role):
    """本届候见印象。已有履历原样追述，旧候选按本人条件稳定取文，读取保持只读。"""
    if not isinstance(role, dict) or role.get("type") not in (2, 4, 10) or not in_palace(role):
        return {}
    record = selection_record(state, role)
    saved = record.get("impression")
    if isinstance(saved, dict) and isinstance(saved.get("text"), str) and saved["text"].strip():
        return dict(saved)
    if role.get("type") != 10:
        return {}

    import rolegen
    from plotevent import _attr_cmp_chain

    identity = json.dumps([role.get("id"), role["name"], role.get("icon"),
                           record.get("batch"), record.get("round")], ensure_ascii=False)
    index = int.from_bytes(hashlib.sha256(identity.encode("utf-8")).digest()[:8], "big")
    # 原版 type 2 为性情，1 为魅力，0 为通用。46 可带多组属性比较，须全部满足。
    try:
        rows = rolegen.table("cd_xuanxiu__xuanxiu")
    except FileNotFoundError:
        # 无选秀数据包时仍可读本人资质，不虚构候见印象。
        return {}
    rules = sorted(rows, key=lambda row: row["type"], reverse=True)
    for rule in rules:
        if not all(row[0] == 46 and row[1] == -1 and _attr_cmp_chain(role, row[2:])
                   for row in rule["factor"]):
            continue
        stories = [story for story in rule["juqing"] if story in _SELECTION_IMPRESSIONS]
        if not stories:
            continue
        story_id = stories[index % len(stories)]
        text, reply = _SELECTION_IMPRESSIONS[story_id]
        impression = {"rule_id": rule["id"], "story_id": story_id,
                      "text": text.format(role["name"]), "reply": reply, "adapted": True}
        if record.get("batch") is not None:
            impression["batch"] = record["batch"]
        return impression
    return {}


def selection_story(state, role):
    """同一人同一届的殿选记事固定，宫籍或问话变动不重抽。"""
    if not candidate_status(state, role):
        return None
    import rolegen
    from plotevent import _attr_cmp_chain
    from royal_story import rng_for
    saved = selection_record(state, role)
    if saved.get('story'):
        return saved['story']
    rng = rng_for(role['id'], role['name'], role.get('icon'), saved.get('batch'), 'selection')
    rules = [r for r in rolegen.table('cd_xuanxiu__xuanxiu') if r['juqing'] and all(
        row[:2] == [46, -1] and _attr_cmp_chain(role, row[2:]) for row in r['factor'])]
    stories = {r['id']: r['content'] for r in rolegen.table('cd_xuanxiu__jishi')}
    entries = []
    for kind in sorted({r['type'] for r in rules}):
        rule = rng.choice([r for r in rules if r['type'] == kind])
        key = rng.choice(rule['juqing'])
        text = _item_names(stories[key], rng).replace('{0}', role['name'])
        if role['name'] not in text:
            text = role['name'] + ' · ' + text
        entries.append({'rule': rule['id'], 'id': key, 'text': text})
    return {'entries': entries, 'batch': saved.get('batch')}


def _item_names(text, rng):
    import rolegen
    def choose(match):
        return rng.choice(rolegen.table('cd_fenlei__fenlei' + match[1]))['desc']
    return re.sub(r'\$【(\d+)】\$', choose, text)


STORY_CHOICES = {'praise': ('嘉勉', 'chongai', '宠爱'), 'study': ('勉学', 'jingyan', '经验')}


def companionship_reason(role):
    """原版 getShiQinMap 的状态与停牌条件，供名册和动作校验共用。"""
    if not in_palace(role):
        return "此人现不在可召见的宫籍中"
    try:
        age = int(role.get("age"))
    except (TypeError, ValueError, OverflowError):
        return "年岁资料不全，暂不能安排侍寝"
    if isinstance(role.get("age"), bool) or age < 18:
        return "尚未成年"
    if role.get("type") not in CONSORT_TYPES:
        if role.get("type") != 10 or role.get("liupai") is not True:
            return "尚未册入后宫"
    for key, reason in (("shengbing", "正在病中"), ("huaiyun", "身怀有孕"),
                        ("tingpai", "正在停牌期间"), ("madRound", "神志未清"),
                        ("stopchongxinghuihe", "正在静养期间"),
                        ("gongdou_stopchongxinghuihe", "宫规暂禁侍寝")):
        try:
            if float(role.get(key) or 0) > 0:
                return reason
        except (TypeError, ValueError):
            return "人物状态待核实"
    return ""


def selection_block(state):
    for row in (state.get('roleManagr') or {}).get('dataMap') or []:
        if isinstance(row, dict) and candidate_status(state, row) == 'pending':
            return '尚有秀女候旨，请先裁定本届去留。留居者可日后再召。'
    return ''


def _palace_catalog(state):
    """按存档顺序返回可用的真实宫室，忽略缺号、重号与无效记录。"""
    catalog = []
    seen = set()
    for palace in state.get('palaceData') or []:
        if not isinstance(palace, dict):
            continue
        palace_id = palace.get('id')
        if type(palace_id) is not int or palace_id < 0 or palace_id in seen:
            continue
        name = palace.get('name')
        name = name.strip() if isinstance(name, str) and name.strip() else f'宫室{palace_id}'
        catalog.append((palace_id, name))
        seen.add(palace_id)
    return catalog


def balanced_palace_for_consort(state):
    """为新册妃嫔挑选当前有效住客最少的宫室；只读，不修改旧档。"""
    catalog = _palace_catalog(state)
    if not catalog:
        return None, None
    counts = {palace_id: 0 for palace_id, _name in catalog}
    for row in (state.get('roleManagr') or {}).get('dataMap') or []:
        if (not isinstance(row, dict) or row.get('type') not in CONSORT_TYPES
                or not in_palace(row)):
            continue
        palace_id = row.get('gongdian')
        if type(palace_id) is int and palace_id in counts:
            counts[palace_id] += 1
    # 同住客数时依存档宫室顺序取第一间；异常状态、-1 与缺失居所均不计作有效住客。
    palace_id, palace_name = min(
        enumerate(catalog), key=lambda item: (counts[item[1][0]], item[0]))[1]
    return palace_id, palace_name


_SELECTION_PORTRAIT_POOLS = (
    # 2026-12-18 逐张核看的新池：42 张统一风格的成年中原女子殿选立绘。
    # 池量可覆盖四届十人殿选，旧人物用过的图会排到队尾，避免连续批次撞脸。
    ('tangxuan', tuple((number, f'{number:02d}') for number in range(1, 43))),
    # 旧档兼容池。原版 2019suiji 混有男性、异域人物和带字图，仅保留已核看的 12 张。
    ('2019suiji', tuple(
        (face, str(face))
        for face in (142, 163, 275, 509, 575, 583, 726, 1283, 1583, 1851, 1874, 1932)
    )),
)


def _complete_portrait_pool(assets_root, folder, approved):
    """整池核验原图与透明立绘；缺任何一张就整池弃用，避免无审核混搭。"""
    role_dir = assets_root / 'role' / folder
    cut_dir = assets_root / 'role_cut' / folder
    entries = []
    for face, stem in approved:
        original = role_dir / f'{stem}.jpg'
        cutout = cut_dir / f'{stem}.png'
        if (original.is_file() and original.stat().st_size > 0
                and cutout.is_file() and cutout.stat().st_size > 0):
            entries.append((folder, face, stem))
    return entries if len(entries) == len(approved) else []


def _portrait_pool(state):
    """返回（来源目录, 编号）整池；优先 tangxuan，资源不齐才整池回落旧池。"""
    root = Path(os.environ.get('YZG2_ROOT') or Path(__file__).resolve().parent) / 'web'
    pool = []
    for folder, approved in _SELECTION_PORTRAIT_POOLS:
        for build in ('public', 'dist'):
            entries = _complete_portrait_pool(
                root / build / 'assets', folder, approved)
            if entries:
                pool = entries
                break
        if pool:
            break
    if not pool:
        return []
    used = set()
    for row in (state.get('roleManagr') or {}).get('dataMap') or []:
        if not is_present(row) or row.get('type') not in (2, 4, 10):
            continue
        icon = re.sub(r'/+', '/', str(row.get('icon') or '').replace('\\', '/'))
        match = re.search(r'/role/([^/]+)/(\d+)\.(?:jpe?g|png|webp)(?:$|[?#])',
                          icon, re.IGNORECASE)
        if match:
            used.add((match[1], int(match[2])))
    random.shuffle(pool)
    pool.sort(key=lambda entry: (entry[0], entry[1]) in used)
    return pool


def record_meeting(state, person):
    import timesys
    record = dict(selection_record(state, person))
    impression = selection_impression(state, person)
    if impression:
        record["impression"] = impression
    clock = timesys.time_state(state)
    record.update(name=person['name'], icon=person.get('icon'),
                  visits=int(record.get('visits') or 0) + 1,
                  last_visit=[clock['年'], clock['月'], clock['时辰序号']])
    state.setdefault('HaremSelection', {}).setdefault('records', {})[str(person['id'])] = record


def _saved_number(value):
    if type(value) is int:
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    return int(number) if number.is_integer() else number


def teacher_issue(teacher):
    """名册、史官、入学礼和月结共用同一师职判断。旧档可能仅存师承。"""
    if (not is_present(teacher) or not isinstance(teacher.get('name'), str)
            or type(teacher.get('type')) is not int or teacher['type'] != 1
            or _saved_number(teacher.get('shouming')) is None
            or _saved_number(teacher.get('state')) not in (0, 140)):
        return '已不在可授业名籍中'
    if 'guanzhi' in teacher and _saved_number(teacher['guanzhi']) not in (14, 15):
        return '已离任，请另择师傅'
    return ''


def _progress_teaching(state, child, by_id, calendar, step):
    """HuangZiCreater.huangZiUpdate 的基础培养及已有派系记录。"""
    # 此处已通过同月结算保护。新月停课或未触发技能时不能沿用上月结果。
    child.pop('royal_skills', None)
    if child.get('type') not in (3, 7, 50) or _saved_number(child.get('state')) not in (0, 140):
        return
    teacher_id = _saved_number(child.get('taifuId'))
    if type(teacher_id) is not int or teacher_id < 0:
        return
    teacher = by_id.get(teacher_id)
    issue = teacher_issue(teacher)
    if issue:
        step.note(f"授业待核 · {child['name']}的老师{issue}")
        return
    cultivation = _saved_number(child.get('peiyang'))
    if cultivation is None or cultivation < 0:
        step.note(f"授业待核 · {child['name']}的培养记录缺失或异常")
        return
    choices = 1
    faction = _saved_number(child.get('paixi'))
    from actions import FACTION_NAMES
    if type(faction) is int and 0 <= faction < len(FACTION_NAMES):
        for field in ('zhili', 'wuli', 'daode'):
            ability = _saved_number(teacher.get(field))
            if ability is not None and ability > 80:
                choices += 1
        intimacy = teacher.get('paixi_qingmidu')
        if isinstance(intimacy, list) and faction < len(intimacy):
            previous = _saved_number(intimacy[faction])
            if previous is not None:
                intimacy[faction] = previous + 1
                step.field(f"{teacher['name']}·派系亲密", previous, intimacy[faction])
    # 同一档年月与师生身份固定抽签，预览、刷新和实际提交取同一项。
    identity = json.dumps([calendar, child.get('id'), child.get('name'), child.get('icon'),
                           teacher.get('id'), teacher.get('name'), teacher.get('icon')],
                          ensure_ascii=False, separators=(',', ':'))
    draw = int.from_bytes(hashlib.sha256(identity.encode('utf-8')).digest()[:8], 'big')
    import royal_story
    bonus = royal_story.teaching_skills(state, child, teacher, by_id, calendar, step)
    gain = max(-cultivation, 1 + draw % choices + bonus)
    child['peiyang'] = cultivation + gain
    step.field(f"{child['name']}·培养", cultivation, child['peiyang'])
    step.note(f"授业进益 · {child['name']}随{teacher['name']}习业，培养 +{gain}")


def progress_month(state, step):
    """SceneEventManager.roleAgeAdd 与皇嗣基础授业；同朝同年月仅结算一次。"""
    import royal_story
    uim = state['UserInfoManager']
    year, month = _saved_number(uim.get('year')), _saved_number(uim.get('month'))
    if type(year) is not int or year < 0 or type(month) is not int or not 0 <= month < 12:
        step.note('宫中岁时待核，生辰与授业暂未结算')
        return
    calendar = [uim.get('guohao'), uim.get('xing'), uim.get('name'), year, month]
    progress = state.get('PalaceMonthProgress')
    if isinstance(progress, dict) and progress.get('last_month') == calendar:
        return
    roles = (state.get('roleManagr') or {}).get('dataMap') or []
    by_id = {}
    for row in roles:
        if isinstance(row, dict) and type(row.get('id')) is int and row['id'] >= 0:
            # 名籍重号时无法确定师生归属，避免按列表顺序误写其中一人。
            by_id[row['id']] = row if row['id'] not in by_id else None
    birthdays, child_birthdays, new_year_ages, returned = [], [], [], []
    children = (3, 7, 90, 150, 50, 51, 52, 53)
    for row in list(roles):
        if (not is_present(row) or not isinstance(row['name'], str)
                or row.get('type') not in (2, 4, 10, *children)
                or _saved_number(row.get('state')) in (1, 7, 11, 413)):
            continue
        is_child = row['type'] in children
        if is_child and (type(row.get('id')) is not int or by_id.get(row['id']) is not row
                         or _saved_number(row.get('shouming')) is None
                         or type(_saved_number(row.get('state'))) is not int):
            continue
        age, birth = _saved_number(row.get('age')), _saved_number(row.get('birthMonth'))
        birthday = type(birth) is int and 0 <= birth < 12 and birth == month
        year_start = row.get('birthMonth') is None and month == 0
        if (birthday or year_start) and type(age) is int and age >= 0:
            row['age'] = age + 1
            step.field(f"{row['name']}·年龄", age, row['age'])
            if birthday:
                if is_child:
                    child_birthdays.append(f"{row['name']}满{row['age']}岁")
                else:
                    birthdays.append(row['name'])
                turn = _saved_number(uim.get('huihe'))
                if row['age'] == 16 and type(turn) is int and turn >= 0:
                    row['adultRound'] = turn
            else:
                new_year_ages.append(f"{row['name']}增至{row['age']}岁")
        if is_child:
            if birthday or year_start:
                royal_story.birthday(state, row, step)
            _progress_teaching(state, row, by_id, calendar, step)
            continue
        if not in_palace(row):
            continue
        if row['type'] in CONSORT_TYPES and by_id.get(row.get('id')) is row:
            royal_story.pregnancy(state, row, calendar, step)
        # 旧档没有入宫时长时，保留原来的缺省值。
        if candidate_status(state, row) != 'pending' and type(row.get('enter_hougong_duration')) is int:
            row['enter_hougong_duration'] += 1
        for field in ('tingpai', 'stopchongxinghuihe', 'gongdou_stopchongxinghuihe'):
            value = row.get(field)
            if type(value) in (int, float) and value > 0:
                row[field] = max(0, value - 1)
                if field == 'tingpai' and not row[field]:
                    returned.append(row['name'])
    if birthdays:
        step.note('宫中生辰 · ' + '、'.join(birthdays))
    if child_birthdays:
        step.note('宗室生辰 · ' + '、'.join(child_birthdays))
    if new_year_ages:
        step.note('岁首增龄 · ' + '、'.join(new_year_ages))
    if returned:
        step.note('停牌期满 · ' + '、'.join(returned))
    state['PalaceMonthProgress'] = {'last_month': calendar}


def begin_selection(state):
    """原版常规十人候选，登记后跨刷新、跨月保留，不以读名单触发生成。"""
    import rolegen
    portrait_pool = _portrait_pool(state)
    if not portrait_pool:
        raise RuntimeError('殿选肖像素材未就绪，请检查已核看的角色图资源')
    selection = state.setdefault("HaremSelection", {})
    selection["batch"] = int(selection.get("batch") or 0) + 1
    records = selection.setdefault("records", {})
    uim = state.get("UserInfoManager") or {}
    roles = (state.get('roleManagr') or {}).get('dataMap') or []
    global_info = state.setdefault('G_Global', {})
    highest = max((r['id'] for r in roles + (uim.get('suicong') or [])
                   if isinstance(r, dict) and type(r.get('id')) is int), default=0)
    global_info['role_uid'] = max(int(global_info.get('role_uid') or 0), highest)
    creator = rolegen.Creator(state)
    created = []
    for index in range(10):
        role = creator.create(10, culture=5, register=False)
        role.update(age=random.randint(18, 24), liupai=False)
        entry = portrait_pool[index % len(portrait_pool)]
        if isinstance(entry, tuple):
            source, face, stem = entry
        else:
            source, face, stem = '2019suiji', entry, str(entry)
        role.update(iconId=face, icon=f'{rolegen.ROLE_PATH}{source}/{stem}.jpg')
        creator.register(role)
        records[str(role["id"])] = {
            "name": role["name"], "icon": role.get("icon"),
            "batch": selection["batch"], "status": "pending",
            "round": uim.get("huihe", 0),
        }
        records[str(role["id"])]["impression"] = selection_impression(state, role)
        created.append({"id": role["id"], "name": role["name"]})
    return {"届次": selection["batch"], "新进候选": created, "人数": len(created)}


def validate_selection(intent, state):
    op = intent.get("op")
    if not isinstance(op, str) or op not in DECISIONS:
        return False, "选秀裁定须为 admit、retain 或 dismiss"
    target = intent.get("target_role")
    if not re.fullmatch(r"[0-9]{1,16}", str(target)):
        return False, "请先选定储秀阁候选人"
    target = int(target)
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    index = next((i for i, r in enumerate(roles)
                  if isinstance(r, dict) and r.get("id") == target), None)
    if index is None or candidate_status(state, roles[index]) is None:
        return False, "此人已离开待选名册，请重新读取储秀阁"
    role = roles[index]
    status = candidate_status(state, role)
    if op == "retain" and status in ("retained", "resident"):
        return False, f"{role['name']} 已留居储秀阁，可继续问话或册入后宫"
    if op != "dismiss" and isinstance(role.get("age"), (int, float)) and role["age"] > 25:
        return False, "已超过原版储秀阁入选年龄，请裁定退选"
    identity = {'name': role['name'], 'icon': role.get('icon'), 'status': status}
    if intent.get('target_name', role['name']) != role['name']:
        return False, '候选人姓名已经变更，请重新传取名册'
    if intent.get('_candidate', identity) != identity:
        return False, '候选人或名籍已经变更，请重新传取名册'
    choice = intent.get('response')
    if choice is not None:
        if not isinstance(choice, str) or choice not in STORY_CHOICES or op == 'dismiss':
            return False, '请核对殿选记事批语'
        story = selection_story(state, role)
        if story.get('reply') or intent.get('entries') != [r['id'] for r in story['entries']]:
            return False, '该份记事已批或已变，请重新传见'
    intent['_candidate'] = identity
    intent['target_name'] = role['name']
    intent["target_role"] = target
    intent["御批指引"] = f"{DECISIONS[op]}：{role['name']}"
    if choice:
        intent["御批指引"] += ' · ' + STORY_CHOICES[choice][0]
    return True, {"index": index, "op": op}


def apply_selection(intent, state, info):
    role = state["roleManagr"]["dataMap"][info["index"]]
    op = info["op"]
    previous = dict(selection_record(state, role))
    impression = selection_impression(state, role)
    if impression:
        previous["impression"] = impression
    story = dict(selection_story(state, role))
    response = intent.get('response')
    if response:
        reply, field, label = STORY_CHOICES[response]
        role[field] = (_saved_number(role.get(field)) or 0) + 1
        story.update(reply=reply, reward=label + ' +1')
    previous['story'] = story
    assigned_palace = (None, None)
    if op == "admit":
        assigned_palace = balanced_palace_for_consort(state)
        # 原版 saveFeiZi：转 FEI_ZI 并设真心 10..30；初始位分沿角色表。
        role["type"] = 2
        role["weifen"] = 0
        role["zhenxin"] = random.randint(10, 30)
        role["liupai"] = False
        role.setdefault("enter_hougong_duration", 0)
        if assigned_palace[0] is not None:
            role["gongdian"] = assigned_palace[0]
    elif op == "dismiss":
        # 保留家世和姓名供世界演化，退出宫籍后不再混入后宫或候场池。
        role["type"] = 212
        role["liupai"] = False
    records = state.setdefault("HaremSelection", {}).setdefault("records", {})
    records[str(role["id"])] = {
        **previous, "name": role["name"], "icon": role.get("icon"),
        "status": {"admit": "admitted", "retain": "retained", "dismiss": "dismissed"}[op],
        "decision_round": (state.get("UserInfoManager") or {}).get("huihe", 0),
    }
    destination = "后宫" if op == "admit" else "储秀阁" if op == "retain" else "出宫归家"
    settlement = {"人物": role["name"], "裁定": DECISIONS[op], "去向": destination}
    if op == "admit" and assigned_palace[1]:
        settlement.update({"去向": f"后宫·{assigned_palace[1]}",
                           "移居宫室": assigned_palace[1]})
    if response:
        settlement['殿选记事'] = story['reply'] + ' · ' + story['reward']
    intent["结算"] = settlement
    return info
