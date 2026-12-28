"""L03 太医院。预估、拟办和结算共用同一套医术与病级，结诊与诊单留存分开。"""
import random

import actions
from core.role_state import is_present


def _records(state):
    rows = state.get("chuZhenData")
    return [r for r in rows if isinstance(r, dict) and actions._city_int(r.get("huihe")) > 0] \
        if isinstance(rows, list) else []


def _roster(state):
    rows = (state.get("roleManagr") or {}).get("dataMap") or []
    unique = {}
    for role in rows:
        if is_present(role) and type(role.get("id")) is int:
            uid = role["id"]
            unique[uid] = None if uid in unique else role
    return {uid: role for uid, role in unique.items() if role}


def _disease(role):
    sid = actions._num(role.get("shengbing"))
    if type(sid) is not int or sid <= 0:
        return None
    spec = actions._role_event_disease().get(sid, {})
    return {"id": sid, "name": spec.get("name") or "病名待核", "lv": spec.get("lv")}


def clinic(state):
    """供名册与服务端复核共用，仅提供已入档的出诊结果。"""
    records = _records(state)
    busy = {actions._num(r.get("taiYi", r.get("taiyi"))): actions._city_int(r["huihe"])
            for r in records if not r.get("result")}
    patients = {r["illId"] for r in records if r.get("visit") and not r.get("result")}
    rows = []
    for uid, role in _roster(state).items():
        illness = _disease(role)
        doctor = role.get("type") == actions.RT_TAIYI
        if not doctor and not illness:
            continue
        level = actions._yishu_lv(role)
        row = {k: role.get(k) for k in ("id", "name", "type", "exp", "yishu", "shouming")}
        row.update(shengbing=illness["id"] if illness else 0, bingLv=illness["lv"] if illness else 0,
                   disease=illness["name"] if illness else "", yishuLv=level)
        if doctor:
            legacy_busy = role.get("state") in (21, 22) or actions._city_int(role.get("outCallstate")) > 0
            row.update(expLv=actions._yishu_lv({"exp": role.get("exp")}),
                       rates=list(actions._FINE_GAI_LV[level]),
                       unavailable="已在出诊" if uid in busy or legacy_busy else "御医抱恙" if illness else "")
        if illness:
            row["reason"] = ("已遣医，待月结" if uid in patients else
                             "此症无常规诊疗档次" if illness["lv"] not in (1, 2, 3, 4) else "")
        rows.append(row)
    return {"roles": rows, "visits": [{"id": r["id"], **r["visit"], "result": r.get("result")}
                                      for r in reversed(records) if r.get("visit")]}


def validate(intent, state):
    uid, did = actions._num(intent.get("target_role")), actions._num(intent.get("taiyi"))
    if type(uid) is not int or type(did) is not int or uid == did:
        return False, "须分别指定病人和御医"
    if not isinstance(state.get("chuZhenData", []), list):
        return False, "出诊记录异常，请核对存档"
    rows = {r["id"]: r for r in clinic(state)["roles"]}
    patient, doctor = rows.get(uid), rows.get(did)
    if not patient or not patient["shengbing"]:
        return False, "病人已离册或并无疾患"
    if patient["reason"]:
        return False, patient["reason"]
    if not doctor or doctor["type"] != actions.RT_TAIYI:
        return False, "须选派一名在册御医"
    if doctor["unavailable"]:
        return False, doctor["unavailable"]
    level, severity = doctor["yishuLv"], patient["bingLv"]
    rate = doctor["rates"][severity - 1]
    visit = dict(patient=patient["name"], doctor=doctor["name"], disease=patient["disease"],
                 severity=severity, level=level, rate=rate, illness=patient["shengbing"])
    if (intent.get("target_name", patient["name"]) != patient["name"] or
            not actions._bind_order(intent, patient_id=uid, doctor_id=did, **visit)):
        return False, "病情或医患名籍已变，请重新拟办"
    intent.update(target_role=uid, target_name=patient["name"], taiyi=did)
    intent["治愈率"] = f"预计 {rate}%"
    intent["御批指引"] = (f"遣{doctor['name']}（医术 {level} 级）诊治{patient['name']}的"
                        f"{patient['disease']}（病 {severity} 级），预计治愈率 {rate}%。耗一时辰，月结见效。")
    return True, visit


def dispatch(intent, state, visit):
    records = state.setdefault("chuZhenData", [])
    roles = (state.get("roleManagr") or {}).get("dataMap") or []
    patient = next(r for r in roles if isinstance(r, dict) and r.get("id") == intent["target_role"])
    doctor = next(r for r in roles if isinstance(r, dict) and r.get("id") == intent["taiyi"])
    uim = state.get("UserInfoManager") or {}
    rid = 1 + max((actions._city_int(r.get("id")) for r in records if isinstance(r, dict)), default=0)
    old_state = doctor.get("state", 0)
    patient["taiYiId"] = doctor["id"]
    doctor["state"] = 21
    doctor["outCallstate"] = 1
    doctor["outCall_huihe"] = 1
    saved_visit = {**visit, "_doctor_state": old_state}
    records.append({"id": rid, "taiYi": intent["taiyi"], "illId": intent["target_role"],
                    "bingState": 0, "pi": False, "huihe": 24, "info": intent["御批指引"],
                    "time": f"{uim.get('year', 1)}年 {actions._city_int(uim.get('month'))+1}月",
                    "visit": saved_visit})
    intent["结算"] = {"出诊": f"{visit['doctor']}已赴{visit['patient']}处", "诊单": rid,
                    "病况": f"{visit['disease']}（病 {visit['severity']} 级），待月结判定"}
    return visit


def progress_month(state, step, *, apply):
    """仅在正式月结处理新派出的一次诊疗。旧记录保留原期限，不追算经验。"""
    if not isinstance(state.get("chuZhenData"), list):
        return
    records = _records(state)
    if not apply:
        if any(r.get("visit") and not r.get("result") for r in records):
            step.note("御医出诊待正式月结判定，预览不判疗效")
        return
    roles = _roster(state)
    active_doctors = set()
    active_patients = set()
    released_doctors, released_patients = set(), set()
    for rec in records:
        visit = rec.get("visit")
        if not visit or rec.get("result"):
            rec["huihe"] = actions._city_int(rec["huihe"]) - 1
            if rec.get("huihe", 0) > 0 and not rec.get("result"):
                active_doctors.add(actions._city_int(rec.get("taiYi")))
                if rec.get("visit"):
                    active_patients.add(actions._city_int(rec.get("illId")))
            else:
                released_doctors.add(actions._city_int(rec.get("taiYi")))
                released_patients.add(actions._city_int(rec.get("illId")))
            continue
        patient, doctor = roles.get(rec["illId"]), roles.get(rec["taiYi"])
        before = f"{visit['disease']}（病 {visit['severity']} 级）"
        status, after, gain = "医患名籍或病情已变，撤诊", "待核", 0
        if (doctor and doctor["name"] == visit["doctor"] and doctor.get("type") == actions.RT_TAIYI
                and patient and patient["name"] == visit["patient"]
                and actions._num(patient.get("shengbing")) == visit["illness"]):
            # docs/orig_deep/17 §6，按派出时查表的基础率判定。未接入的用度、奶妈加成不推算。
            cured = random.randrange(100) < visit["rate"]
            gain = random.randint(1, 2)
            released_doctors.add(actions._city_int(rec.get("taiYi")))
            released_patients.add(actions._city_int(rec.get("illId")))
            if cured:
                gain += random.randint(20, 30)
                loss = actions._role_event_disease()[visit["illness"]].get("lifetimedown", 0)
                patient.update(shengbing=0, shengbing_huihe=0, shengbing_chixu=0,
                               add_shouming=-0.2 * loss)
                status, after = "已治愈", "无疾患"
            else:
                status, after = "未治愈，可再遣医", before
            doctor["exp"] = actions._city_int(doctor.get("exp")) + gain
        rec["result"] = dict(before=before, after=after, status=status, exp=gain)
        step.note(f"御医{visit['doctor']}出诊，{visit['patient']} {before} → {after}，{status}")
    for uid in released_doctors - active_doctors:
        doctor = roles.get(uid)
        if doctor:
            settled = next((r.get("visit", {}) for r in records
                            if actions._city_int(r.get("taiYi")) == uid and r.get("result")), {})
            doctor.update(state=settled.get("_doctor_state", 0), outCallstate=0, outCall_huihe=0)
    for uid in released_patients - active_patients:
        patient = roles.get(uid)
        if patient and actions._city_int(patient.get("taiYiId"), -1) in released_doctors:
            patient["taiYiId"] = -1
    state["chuZhenData"] = [r for r in records if r["huihe"] > 0]
