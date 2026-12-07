"""Causal geometry and lifecycle for price structures.

Levels and ATR tolerances are frozen at first recognition. Identities use
pivot timestamps, so moving the history window does not rename a formation.
All transitions use completed closes; the last supplied bar stays provisional.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256

import numpy as np
import pandas as pd


def _point(data, index, price, role):
    return {"bar_index": int(index), "time": pd.Timestamp(data.iloc[index]["Date"]).isoformat(),
            "price": float(price), "role": role}


def _line(data, points, role):
    x = np.array([point[0] for point in points], dtype=float)
    y = np.array([point[1] for point in points], dtype=float)
    slope, intercept = np.polyfit(x, y, 1) if len(points) > 1 else (0., y[0])
    return {"role": role, "slope_per_bar": float(slope), "intercept": float(intercept),
            "anchors": [_point(data, i, p, role) for i, p in points],
            "max_residual": float(np.max(np.abs(y - (slope*x + intercept))))}


def level(line, index):
    return line["intercept"] + line["slope_per_bar"] * index


def build_geometry(event, data, detector):
    index = int(event["bar_index"])
    atr = float(data.iloc[index]["atr_14"])
    if not np.isfinite(atr) or atr <= 0:
        return None, "ATR unavailable"
    scale = int(event.get("geometry_scale", 3))
    highs, lows = detector._confirmed_swings(data, index, scale, scale * 25)
    name = event["canonical_pattern"]
    bottom = name in {"DoubleBottom", "TripleBottom", "InverseHeadAndShoulders"}
    reversal = name in {"DoubleBottom", "TripleBottom", "DoubleTop", "TripleTop", "HeadAndShoulders", "InverseHeadAndShoulders"}
    anchors, lines, checks = [], [], {}
    if reversal:
        count = 2 if name.startswith("Double") else 3
        extrema = (lows if bottom else highs)[-count:]
        opposing = highs if bottom else lows
        if len(extrema) < count or any(b[0]-a[0] < 4 for a,b in zip(extrema, extrema[1:])):
            return None, "Insufficient separated extrema"
        separators = []
        for a, b in zip(extrema, extrema[1:]):
            between = [p for p in opposing if a[0] < p[0] < b[0]]
            if not between:
                return None, "Missing intervening counter-swing"
            pivot = (max if bottom else min)(between, key=lambda p:p[1])
            depth = pivot[1]-max(a[1],b[1]) if bottom else min(a[1],b[1])-pivot[1]
            if depth < atr:
                return None, "Counter-swing smaller than one ATR"
            separators.append(pivot)
        if "Shoulders" in name:
            a,h,b = extrema
            symmetry = min(h[0]-a[0], b[0]-h[0]) / max(h[0]-a[0], b[0]-h[0])
            prominence = min(a[1],b[1])-h[1] if bottom else h[1]-max(a[1],b[1])
            if symmetry < .4 or prominence < .7*atr or abs(a[1]-b[1]) > .85*atr:
                return None, "Shoulder symmetry or head prominence failed"
            checks.update(temporal_symmetry=symmetry, head_prominence_atr=prominence/atr)
        else:
            spread = max(p[1] for p in extrema)-min(p[1] for p in extrema)
            tolerance = .65 if count == 2 else .9
            if spread > tolerance*atr:
                return None, "Extrema alignment failed"
            checks["extrema_spread_atr"] = spread/atr
        neckline = _line(data, separators, "neckline")
        invalidation = (min if bottom else max)(p[1] for p in extrema)
        anchors = [_point(data,i,p,"trough" if bottom else "peak") for i,p in extrema]
        lines = [neckline, _line(data, [(extrema[0][0],invalidation)], "invalidation")]
        checks["counter_swings"] = len(separators)
    elif name in {"AscendingTriangle", "DescendingTriangle", "SymmetricalTriangle", "RisingWedge", "FallingWedge", "RisingChannel", "FallingChannel", "Rectangle"}:
        hi, lo = highs[-3:], lows[-3:]
        if len(hi)<3 or len(lo)<3:
            return None, "Need three contacts on each boundary"
        start, end = max(hi[0][0],lo[0][0]), min(hi[-1][0],lo[-1][0])
        if end-start < 8:
            return None, "Boundaries have insufficient common span"
        upper, lower = _line(data,hi,"upper"), _line(data,lo,"lower")
        if max(upper["max_residual"],lower["max_residual"]) > .45*atr:
            return None, "Boundary fit residual exceeds tolerance"
        widths = [level(upper,k)-level(lower,k) for k in (start,end,index)]
        if min(widths) <= .5*atr:
            return None, "Crossed or collapsed boundaries"
        span=end-start
        dh, dl = upper["slope_per_bar"]*span/atr, lower["slope_per_bar"]*span/atr
        ratio=widths[1]/widths[0]
        fits = {
            "AscendingTriangle": abs(dh)<=.55 and dl>=.75 and ratio<=.82,
            "DescendingTriangle": dh<=-.75 and abs(dl)<=.55 and ratio<=.82,
            "SymmetricalTriangle": dh<=-.75 and dl>=.75 and ratio<=.82,
            "RisingWedge": dh>=.75 and dl>=.75 and ratio<=.82,
            "FallingWedge": dh<=-.75 and dl<=-.75 and ratio<=.82,
            "RisingChannel": dh>=.75 and dl>=.75 and .8<=ratio<=1.25,
            "FallingChannel": dh<=-.75 and dl<=-.75 and .8<=ratio<=1.25,
            "Rectangle": abs(dh)<=.55 and abs(dl)<=.55,
        }
        if not fits[name]:
            return None, "Fitted boundaries do not support this classification"
        inside = [level(lower,k)-.3*atr <= float(data.iloc[k]["Close"]) <= level(upper,k)+.3*atr for k in range(start,end+1)]
        if np.mean(inside)<.85:
            return None, "Price containment below 85%"
        anchors = [_point(data,i,p,"peak") for i,p in hi] + [_point(data,i,p,"trough") for i,p in lo]
        lines=[upper,lower]
        checks.update(containment=float(np.mean(inside)), width_ratio=ratio, upper_residual_atr=upper["max_residual"]/atr, lower_residual_atr=lower["max_residual"]/atr)
    elif name in {"BullishFlag", "BearishFlag"}:
        bullish=name=="BullishFlag"
        tips=highs if bullish else lows
        bases=lows if bullish else highs
        eligible=[p for p in tips if 3<=index-p[0]<=20]
        if not eligible:
            return None,"Flag has no confirmed pole tip within the handle window"
        tip=eligible[-1]
        preceding=[p for p in bases if 3<=tip[0]-p[0]<=20]
        if not preceding:
            return None,"Flag has no preceding pole base"
        base=preceding[-1]
        pole=tip[1]-base[1] if bullish else base[1]-tip[1]
        if pole<3*atr:
            return None,"Flag pole smaller than three ATR"
        pullback=data.iloc[tip[0]+1:index+1]
        retracement=(tip[1]-float(pullback.Low.min()) if bullish else float(pullback.High.max())-tip[1])/pole
        if not .1<=retracement<=.5:
            return None,"Flag pullback outside 10-50% of pole"
        hi=[(i,float(data.iloc[i].High)) for i in range(tip[0]+1,index+1)]
        lo=[(i,float(data.iloc[i].Low)) for i in range(tip[0]+1,index+1)]
        upper,lower=_line(data,hi,"upper"),_line(data,lo,"lower")
        opposite=(upper["slope_per_bar"]<0 and lower["slope_per_bar"]<0) if bullish else (upper["slope_per_bar"]>0 and lower["slope_per_bar"]>0)
        if not opposite or max(upper["max_residual"],lower["max_residual"])>.5*atr:
            return None,"Flag pullback channel fit failed"
        if level(upper,index)<=level(lower,index):
            return None,"Flag boundaries crossed"
        anchors=[_point(data,*base,"pole_base"),_point(data,*tip,"pole_tip")]
        lines=[upper,lower]
        checks.update(pole_atr=pole/atr,retracement_fraction=retracement)
    elif name=="CupAndHandle":
        if not highs:
            return None,"Cup has no confirmed rim"
        right=highs[-1]
        left_candidates=[p for p in highs if 20<=right[0]-p[0]<=100 and abs(p[1]-right[1])<=atr]
        if not left_candidates:
            return None,"Cup rims lack sufficient span or price alignment"
        left=left_candidates[-1]
        troughs=[p for p in lows if left[0]<p[0]<right[0]]
        if not troughs:
            return None,"Cup has no confirmed base"
        trough=min(troughs,key=lambda p:p[1])
        duration=right[0]-left[0]
        position=(trough[0]-left[0])/duration
        depth=min(left[1],right[1])-trough[1]
        if not .25<=position<=.75 or depth<2*atr:
            return None,"Cup depth or centered base failed"
        curve=data.iloc[left[0]:right[0]+1].Close.to_numpy(dtype=float)
        x=np.linspace(-1,1,len(curve))
        coefficients=np.polyfit(x,curve,2)
        fit=np.polyval(coefficients,x)
        total=float(np.sum((curve-curve.mean())**2))
        r2=1-float(np.sum((curve-fit)**2))/max(total,1e-9)
        if coefficients[0]<=0 or r2<.6:
            return None,"Cup lacks a rounded quadratic base fit"
        handles=[p for p in lows if right[0]<p[0]<=index]
        if not handles or not 3<=index-right[0]<=duration/2:
            return None,"Cup handle not yet confirmed or too long"
        handle=min(handles,key=lambda p:p[1])
        pullback=right[1]-handle[1]
        if not .25*atr<=pullback<=.5*depth:
            return None,"Cup handle depth outside tolerance"
        anchors=[_point(data,*left,"left_rim"),_point(data,*trough,"cup_base"),_point(data,*right,"right_rim"),_point(data,*handle,"handle_low")]
        lines=[_line(data,[(right[0],max(left[1],right[1]))],"neckline"),_line(data,[(handle[0],handle[1])],"invalidation")]
        checks.update(cup_depth_atr=depth/atr,rounded_fit_r2=r2,handle_retracement=pullback/depth)
    else:
        return None, "Unrecognised structure family"
    start=min(p["bar_index"] for p in anchors)
    end=max(p["bar_index"] for p in anchors)
    identity = name + "|" + "|".join(sorted(p["time"]+":"+p["role"] for p in anchors))
    return {"formation_id": sha256(identity.encode()).hexdigest()[:20], "anchors": anchors,
            "lines": lines, "start_index": start, "end_index": end,
            "atr_at_detection": atr, "break_buffer": .15*atr,
            "expiry_bars": max(20,2*(end-start)), "checks": checks}, None


def track_formations(observations, data, detector):
    formations, rejected = {}, []
    for event in observations:
        if event["source"] != "price_structure":
            continue
        geometry, reason = build_geometry(event,data,detector)
        if geometry is None:
            rejected.append({"pattern":event["canonical_pattern"],"date":event["date"],"reason":reason})
            event["geometry_review"] = reason
            continue
        key=geometry["formation_id"]
        if key not in formations:
            formation=deepcopy(event)
            formation.update(geometry=geometry,formation_id=key,first_seen=event["date"],first_seen_index=event["bar_index"],observation_count=0,transitions=[])
            formations[key]=formation
        formation=formations[key]
        if formation.get("last_observed") != event["date"]:
            formation["observation_count"]+=1
        formation.setdefault("pivot_scales", [])
        if event.get("geometry_scale",3) not in formation["pivot_scales"]:
            formation["pivot_scales"].append(event.get("geometry_scale",3))
        formation["last_observed"]=event["date"]
    for formation in formations.values():
        advance_lifecycle(formation,data)
    return list(formations.values()), rejected


def advance_lifecycle(formation, data):
    geometry=formation["geometry"]
    lines={line["role"]:line for line in geometry["lines"]}
    direction=int(formation["expected_direction"])
    state="developing"
    first=formation["first_seen_index"]
    formation["transitions"]=[{"state":state,"time":formation["first_seen"],"bar_index":first}]
    # No future candle is used when discovering a formation. Subsequent bars
    # update its lifecycle; the most recent supplied bar cannot confirm it.
    for index in range(first,len(data)-1):
        close=float(data.iloc[index]["Close"])
        buffer=geometry["break_buffer"]
        if "neckline" in lines:
            trigger=level(lines["neckline"],index)
            stop=level(lines["invalidation"],index)
            broken = close>trigger+buffer if direction>0 else close<trigger-buffer
            invalid = close<stop-buffer if direction>0 else close>stop+buffer
        else:
            upper,lower=level(lines["upper"],index),level(lines["lower"],index)
            up,down=close>upper+buffer,close<lower-buffer
            if direction==0:
                broken,invalid=up or down,False
                if broken:
                    formation["breakout_direction"]=1 if up else -1
                    direction=formation["breakout_direction"]
            else:
                broken,invalid=(up,down) if direction>0 else (down,up)
        next_state = "invalidated" if invalid else "breakout_confirmed" if broken and state=="developing" else "expired" if state=="developing" and index-first>=geometry["expiry_bars"] else state
        if next_state!=state:
            state=next_state
            formation["transitions"].append({"state":state,"time":pd.Timestamp(data.iloc[index]["Date"]).isoformat(),"bar_index":index,"close":close})
        if state in {"invalidated","expired"}:
            break
    formation["signal_state"]=state
    formation["lifecycle_note"]="Completed-close transitions; final supplied candle excluded. Geometry frozen at first recognition. Breakout is not a forecast of subsequent returns."
