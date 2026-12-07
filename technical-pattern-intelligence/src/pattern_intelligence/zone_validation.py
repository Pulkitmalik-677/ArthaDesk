"""Offline reaction study of zones already available BEFORE a touch candle.

This does not infer within-candle price order or promote zone win probabilities.
"""
import numpy as np
from .momentum import wilder_atr


def evaluate_zone_reactions(frame, levels, horizon=5):
    if horizon < 1:
        raise ValueError("Zone horizon must be positive")
    snapshots={int(s["index"]):s for s in levels.get("snapshots",[])}
    atrs=wilder_atr(frame,20)
    events=[];reserved={};censored=0
    completed=len(frame)-2
    for i in range(1,completed+1):
        for zone in snapshots.get(i-1,{}).get("zones",[]):
            if zone.get("available_from_index",i)>i-1:
                raise ValueError("Future zone supplied to reaction study")
            if i<=reserved.get(zone["id"],-1):continue
            bar=frame.iloc[i]
            if bar.Low>zone["upper"] or bar.High<zone["lower"]:continue
            # Reserve per zone even if outcome is censored; no cherry-picking.
            reserved[zone["id"]]=i+horizon
            if i+horizon>completed:
                censored+=1;continue
            entry=float(frame.Open.iloc[i+1]);direction=1 if zone["role"]=="support" else -1
            later=frame.iloc[i+1:i+horizon+1]
            directional=direction*(float(later.Close.iloc[-1])/entry-1)
            favorable=(float(later.High.max())/entry-1 if direction>0 else 1-float(later.Low.min())/entry)
            adverse=(1-float(later.Low.min())/entry if direction>0 else float(later.High.max())/entry-1)
            events.append({"zone_id":zone["id"],"role":zone["role"],"known_at_index":i-1,
                "touch_index":i,"entry_index":i+1,"exit_index":i+horizon,
                "gross_directional_return":directional,"max_favorable_excursion":max(0.,favorable),
                "max_adverse_excursion":max(0.,adverse),
                "atr_at_touch":float(atrs.iloc[i]) if np.isfinite(atrs.iloc[i]) else None})
    values=[e["gross_directional_return"] for e in events]
    return {"policy":"Prior-bar zones only; first eligible touch per zone with horizon-length cooldown; next-open to horizon-close. Different zones can overlap; not independent trials.",
            "horizon":horizon,"cases":len(events),"censored":censored,
            "positive_gross_outcomes":sum(v>0 for v in values),
            "mean_gross_return":float(np.mean(values)) if values else None,"events":events,
            "forecast_probability":None,"execution_costs_validated":False,
            "note":"Descriptive archived reaction study, not an executable strategy, calibrated support strength or portfolio drawdown."}
