"""立后时核对生母、皇子排行与换后保留身份（cd_roleAuthority__cfg[14]）。"""

_NAMES = {4: '公主', 5: '庶子', 6: '嫡子', 7: '嫡长子', 8: '太子', 13: '太孙'}


def change_queen_children(children, old, new):
    """只处理宗人府在世直系子女。母亲名下的 zinv 可能含养子，不用它推定生母。"""
    mothers = {m['id']: m for m in (old, new) if m and type(m.get('id')) is int and m['id'] >= 0}
    children = [c for c in children if c['type'] in (3, 7)]
    sons = [c for c in children if c['type'] == 3 and type(c.get('shengmu_id')) is int
            and c['shengmu_id'] == new['id']]
    # reOrderShenFen 依 orderNum 排序。多人排行不全时只更新确定的嫡庶，不猜长幼。
    orders = [s.get('orderNum') for s in sons]
    first = None
    if len(sons) == 1:
        first = sons[0]
    elif orders and all(type(x) is int and x >= 0 for x in orders) and orders.count(min(orders)) == 1:
        first = sons[orders.index(min(orders))]
    result = []
    for c in children:
        mid = c.get('shengmu_id')
        mother = mothers.get(mid) if type(mid) is int else None
        before = after = c.get('shenfen')
        previous = c.get('muqin_weifen')
        if not mother:
            reason = '生母资料不全，沿用原籍' if type(mid) is not int or mid < 0 else '非此次改立所涉子女'
        else:
            c['muqin_weifen'] = mother['weifen']
            if before in (8, 13):
                reason = '保留储位'
            elif c['type'] == 7:
                after, reason = 4, '公主'
            elif mother is old:
                after, reason = 5, '旧后所生'
            else:
                after = 7 if first is c else 6
                reason = '新后所生' if first else '新后所生，排行待核'
            if before != after:
                c['shenfen'] = after
        result.append({'编号': c['id'], '姓名': c.get('name'), '生母': mother.get('name') if mother else None,
                       '原身份': _NAMES.get(before, '未详'), '现身份': _NAMES.get(after, '未详'),
                       '原母位': previous, '现母位': c.get('muqin_weifen'), '说明': reason})
    return result
