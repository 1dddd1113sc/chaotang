# -*- coding: utf-8 -*-
"""core/tick.py —— 月结 24 步的"可快照 / 可重放"外壳

`monthly.run()` 是一把梭：一次跑完 24 步，中途出错只记一条 `!! 该步异常`。
这对玩家无所谓，对**对账**不够用：一步改了哪些字段、改前改后各是什么、
同一份存档重跑是否得到同一个结果——这些都得能单独问出来。

本模块**不重写任何一步**。它在外面加三件东西：

    month(deep)      照旧调 monthly.run，另附「跑前/跑后」的状态指纹
    stepwise(deep)   一步一跑，给出每步自己的指纹和它的 report/notes
    replay(digests)  拿上一次的指纹列表逐条比对，同一个存档必须同一串指纹

"一步一跑"的做法是把 `monthly.STEPS` 临时替成 `[(key, label)]` 再调 `run()`，
跑完在 `finally` 里还原。**不要**用进程内缓存或改 monthly 源码：
那样一来 `py tools/run_all_tests.py` 那 596 条就不再是在测真实的月结了。

`deep` 一律是**解码后的 dict**，会被就地修改——传副本进来。

原版依据
--------
月结的 62 个监听者与 24 步的对应关系在 `monthly.STEPS` / `monthly.SKIPPED` /
`monthly.coverage()` 里，来源是 bundle 的 `UserInfoManager.monthUpdate()`。
本模块只关心"顺序执行 + 可观测"，不改顺序（顺序是复刻出来的事实）。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import monthly  # noqa: E402


def digest(deep) -> str:
    """状态指纹：sha1(canonical json)。同一份状态必须同一个串，否则无从对账。"""
    blob = json.dumps(deep, sort_keys=True, ensure_ascii=False,
                      default=_default)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


def _default(o):
    """解码出来的 deep 里偶有非 JSON 原生对象（date/set），退化成字符串。"""
    return str(o)


def steps() -> list:
    """月结步骤表 `[(key, label), ...]`，24 条，顺序即执行顺序。"""
    return list(monthly.STEPS)


def month(deep, advance_clock=True, apply=True) -> dict:
    """跑一个月。返回 monthly.run 的结果，外加 `digest_before` / `digest_after`。"""
    before = digest(deep)
    out = monthly.run(deep, advance_clock=advance_clock, apply=apply)
    out = dict(out)
    out["digest_before"] = before
    out["digest_after"] = digest(deep)
    out["changed"] = before != out["digest_after"]
    return out


def stepwise(deep, advance_clock=True, apply=True) -> list:
    """一步一跑，逐条返回 `{i, key, label, digest_before, digest_after, changed, report, steps}`。

    `advance_clock` 只对第一步生效——`run()` 每调一次就会推进一格时间，
    24 次都传 True 会凭空多走两轮年月。
    """
    out = []
    orig = monthly.STEPS
    try:
        for i, (key, label) in enumerate(orig):
            monthly.STEPS = [(key, label)]
            d0 = digest(deep)
            try:
                r = monthly.run(deep, advance_clock=(advance_clock and i == 0),
                                apply=apply)
                report, notes = r.get("report"), r.get("steps") or []
            except Exception as e:                     # 与 run() 同款兜底
                report, notes = None, [{"说明": ["!! %s: %s" % (type(e).__name__, e)]}]
            d1 = digest(deep)
            out.append({
                "i": i, "key": key, "label": label,
                "digest_before": d0, "digest_after": d1,
                "changed": d0 != d1,
                "report": report, "steps": notes,
            })
    finally:
        monthly.STEPS = orig
    return out


def step_digests(deep, advance_clock=True, apply=True) -> list:
    """只要指纹序列 `[(key, digest_after), ...]`——对账时比 report 更可靠。"""
    return [(s["key"], s["digest_after"])
            for s in stepwise(deep, advance_clock=advance_clock, apply=apply)]


def replay(digests, deep, advance_clock=True, apply=True) -> dict:
    """按上一次的指纹序列重跑并逐条比对。

    返回 `{ok, mismatches:[{i, key, want, got}], first_bad}`。
    `first_bad` 是**第一处**不一致的下标：从那里往后通常全错（状态已经分叉），
    上游那一步才是要查的对象。
    """
    got = step_digests(deep, advance_clock=advance_clock, apply=apply)
    want = list(digests)
    mism = []
    for i, (pair_w, pair_g) in enumerate(zip(want, got)):
        if pair_w != pair_g:
            mism.append({"i": i, "key": pair_g[0],
                         "want": pair_w[1], "got": pair_g[1]})
    return {"ok": not mism and len(want) == len(got),
            "mismatches": mism,
            "first_bad": mism[0]["i"] if mism else None,
            "want_n": len(want), "got_n": len(got)}


def determinism(deep, repeats=2, advance_clock=True, apply=True, seed=None) -> dict:
    """同一份存档跑 N 次，找出**指纹不稳定**的步骤。

    分两层，因为「顺序跑」的比较会传染：

    * `first_bad` —— 顺序连跑时第一处分叉的下标。它之后每步都不同了
      （状态已经分叉），所以它才是要查的对象；
    * `unstable` —— **单步隔离**跑（每步都从同一份 pristine 副本开跑）仍不稳定的步，
      这才是真正的随机源。

    `seed` 给了就**每跑一遍都重置**（`npcgen.seeded`），于是随机源被钉住、
    `stable` 应当为 True——这是"重放一个月"的前置条件：先证明给种子就复现，
    再谈存档差分。不给 `seed` 则保持原样，随机源会自己暴露出来。

    返回 `{stable, first_bad, unstable:[{key, digests|错误}], n, seed}`。
    """
    n = max(2, repeats)

    def _pmap():
        """(动笔前先定好) 每跑一遍的随机上下文。"""
        if seed is None:
            return _nullctx()
        import npcgen
        return npcgen.seeded(seed)

    # 第一层：顺序连跑，找第一次分叉
    seqs = []
    for _ in range(n):
        with _pmap():
            seqs.append(step_digests(copy.deepcopy(deep), advance_clock=advance_clock,
                                     apply=apply))
    first_bad = None
    for idx, (key, _) in enumerate(seqs[0]):
        if len({s[idx][1] for s in seqs}) > 1:
            first_bad = {"i": idx, "key": key}
            break

    # 第二层：单步隔离，找"自己就会随机"的步
    unstable = []
    for key, _label in steps():
        seen, err = [], None
        for _ in range(n):
            d = copy.deepcopy(deep)
            try:
                with _pmap():
                    seen.append(_run_one(d, key, apply=apply)[1])
            except Exception as e:
                err = "%s: %s" % (type(e).__name__, e)
                break
        if err:
            unstable.append({"key": key, "error": err})
        elif len(set(seen)) > 1:
            unstable.append({"key": key, "digests": seen})
    return {"stable": first_bad is None and not unstable,
            "first_bad": first_bad, "unstable": unstable, "n": n,
            "seed": seed}


class _nullctx(object):
    """不给种子时的空上下文（代替 `npcgen.seeded`，保持随机流原样）。"""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _run_one(deep, key, apply=True):
    """只跑一步，返回 `(digest_before, digest_after)`。时间不推进。"""
    orig = monthly.STEPS
    try:
        monthly.STEPS = [kv for kv in orig if kv[0] == key]
        if not monthly.STEPS:
            raise KeyError("没有这一步：%s" % key)
        d0 = digest(deep)
        monthly.run(deep, advance_clock=False, apply=apply)
        return d0, digest(deep)
    finally:
        monthly.STEPS = orig


if __name__ == "__main__":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    import make_brief

    deep, src = make_brief.deep_state()
    print("数据源:", src)
    print("步数:", len(steps()))

    rows = stepwise(copy.deepcopy(deep))
    print("\n== 逐步骤指纹（apply=True）==")
    for r in rows:
        print("  %2d %-14s %s %s" % (r["i"], r["key"],
                                     "改动" if r["changed"] else "不变",
                                     r["digest_after"][:12]))

    det = determinism(copy.deepcopy(deep))
    print("\n确定性:", "稳定" if det["stable"] else "不稳定")
    if det["first_bad"]:
        print("   顺序连跑第一处分叉: [%d] %s" % (det["first_bad"]["i"],
                                                  det["first_bad"]["key"]))
    for u in det["unstable"]:
        print("   单步隔离就随机:", u["key"], u.get("error") or
              [d[:10] for d in u.get("digests") or []])

    det2 = determinism(copy.deepcopy(deep), seed=20260910)
    print("\n给种子后确定性:", "稳定" if det2["stable"] else "仍不稳定", "(seed=%s)" % det2["seed"])
    if det2["first_bad"]:
        print("   第一处分叉: [%d] %s" % (det2["first_bad"]["i"],
                                          det2["first_bad"]["key"]))
    for u in det2["unstable"]:
        print("   仍随机:", u["key"], u.get("error") or
              [d[:10] for d in u.get("digests") or []])
