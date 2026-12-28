"""宣政殿只读卡效。用本档生效卡和长期效果复算，结盟扣费只在动作落账时执行。"""
from copy import deepcopy
import math

import card_effects as fx
import cardfx_production


def _condition(deep, code, values, params, factor, ctx):
    """本地原版 dealCardEffect431/513/642Func，限于外交卡的条件读取。"""
    if code == 431:
        return all(ctx['get_country_lingdi_by_id'](cid) for cid in values)
    if code == 513:
        country = (factor or {}).get('country')
        if not country:
            return False
        attrs = {key: ctx['get_country_attr_value'](country, key) for key in values[::3]}
        return fx.is_attr_condition(deep, attrs, values, ctx=ctx)
    if code == 642:
        count = sum(fx.is_attr_condition(deep, role, values[2:], ctx=ctx)
                    for role in fx.roles(deep))
        return fx.compare(count, values[1], values[0])
    return fx.execute(deep, code, values, params, factor, ctx)


class DiplomacyCards:
    """一份快照共用一次卡表收集。条件和数值按目标重算，临时登记不写原档。"""

    def __init__(self, state):
        self.enabled = bool((state.get('UserInfoManager') or {}).get('uid'))
        if self.enabled:
            self.deep = deepcopy(state)
            self.ctx = cardfx_production.attach_production_ctx(self.deep, {
                'aggregation_state': {}, 'execute': _condition,
            })

    def _read(self, country, code, sources, effects=None):
        if not self.enabled:
            return 0
        factor = {'country': country}
        if code == 2044:
            factor['attrSign'] = 1
        value = fx.apply(self.deep, code, factor=factor, ctx=self.ctx)
        if not isinstance(value, (int, float)) or not math.isfinite(value) or int(value) != value:
            raise ValueError('卡效数值异常')
        matched, missed = [], []
        if value or effects is not None:
            # card_log 为筛选前的候选项。同一效果可同时有生效卡与未满足条件的卡。
            from card_effects_aggregation import enhance_entry
            records = self.ctx['aggregation_state'].get('card_log', {}).get(str(code), [])
            for item in records:
                selected = enhance_entry(self.deep, item['data'], factor=factor, ctx=self.ctx)
                rows = missed if selected is None else matched
                rows.append(f"{item.get('type')}/{item.get('id')}")
        if value:
            keys = ','.join(matched)
            sources.append(f"{code}（{keys or '增益'}）={int(value)}")
        if effects is not None and (matched or missed or value):
            effects.append(dict(code=code, matched=matched, missed=missed,
                                value=bool(value) if code in (1893, 740) else int(value)))
        return int(value)

    def quote(self, country, relation, *, explain=False):
        sources = []
        try:
            if relation in (1, 2):
                blocked = self._read(country, 1153 if relation == 1 else 598, sources)
                return {'block': bool(blocked), 'source': '、'.join(sources)}
            effects = [] if explain else None
            paid = self._read(country, 1893, sources, effects)
            forced = self._read(country, 740, sources, effects)
            bonus = self._read(country, 1565, sources, effects)
            favor = self._read(country, 2044, sources, effects)
            result = {'paid': bool(paid), 'forced': bool(forced), 'bonus': bonus,
                      'favor': favor, 'source': '、'.join(sources)}
            if explain:
                result['effects'] = effects
            return result
        except (NotImplementedError, ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
            return {'error': f'外交卡效资料待核（{type(exc).__name__}）'}
