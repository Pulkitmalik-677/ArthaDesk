import copy
import numpy as np
import pandas as pd

from pattern_intelligence.formations import advance_lifecycle, build_geometry, track_formations
from pattern_intelligence.patterns import PatternDetector
from pattern_intelligence.features import add_technical_features


def history():
    data=pd.DataFrame({"Date":pd.date_range("2026-01-01",periods=24),"Open":105.,"High":106.,"Low":104.,"Close":105.,"Volume":1000.,"atr_14":1.})
    return data


class FixedSwings:
    def _confirmed_swings(self,data,index,*args):
        return [(6,110.),(16,110.2)],[(11,103.),(20,104.)]


def event(index=19):
    return {"source":"price_structure","canonical_pattern":"DoubleTop","pattern":"DoubleTop",
            "bar_index":index,"date":f"2026-01-{index+1:02d}","expected_direction":-1}


def test_geometry_requires_real_intervening_swing():
    geometry,error=build_geometry(event(),history(),FixedSwings())
    assert error is None and geometry["lines"][0]["role"]=="neckline"
    class Shallow(FixedSwings):
        def _confirmed_swings(self,data,index,*args):
            return [(6,110.),(16,110.2)],[(11,109.5),(20,104.)]
    assert build_geometry(event(),history(),Shallow())[0] is None


def test_same_pivots_are_one_formation_with_completed_close_lifecycle():
    data=history()
    data.loc[21,"Close"]=102.
    data.loc[23,"Close"]=112.  # latest bar must not invalidate yet
    formations,rejected=track_formations([event(19),event(20)],data,FixedSwings())
    assert not rejected and len(formations)==1
    formation=formations[0]
    assert formation["observation_count"]==2
    assert formation["signal_state"]=="breakout_confirmed"
    data.loc[22,"Close"]=112.
    advance_lifecycle(formation,data)
    assert formation["signal_state"]=="invalidated"
    assert [t["state"] for t in formation["transitions"]]==["developing","breakout_confirmed","invalidated"]


def test_future_prices_do_not_change_identity_or_frozen_geometry():
    data=history()
    before,_=build_geometry(event(),data,FixedSwings())
    data.loc[20:,"Close"]=900.
    after,_=build_geometry(event(),data,FixedSwings())
    assert before==after


def test_identity_and_price_levels_survive_a_shifted_history_window():
    from pattern_intelligence.formations import level
    data=history()
    original,_=build_geometry(event(),data,FixedSwings())
    class Shifted(FixedSwings):
        def _confirmed_swings(self,*args):
            return [(3,110.),(13,110.2)],[(8,103.),(17,104.)]
    shifted,_=build_geometry({**event(),"bar_index":16},data.iloc[3:].reset_index(drop=True),Shifted())
    assert original["formation_id"]==shifted["formation_id"]
    assert level(original["lines"][0],19)==level(shifted["lines"][0],16)


def test_unbroken_formation_expires():
    data=pd.concat([history(),history().assign(Date=pd.date_range("2026-02-01",periods=24))],ignore_index=True)
    formations,_=track_formations([event()],data,FixedSwings())
    assert formations[0]["signal_state"]=="expired"


def test_plateau_is_not_many_pivots():
    data=history()
    data.loc[8:11,"High"]=110.
    highs,_=PatternDetector._confirmed_swings(data,20)
    assert [p[0] for p in highs if p[1]==110.]==[8]


def test_confirmed_pivots_are_prefix_invariant():
    data=add_technical_features(history())
    expected=PatternDetector._confirmed_swings(data,18)
    changed=copy.deepcopy(data)
    changed.loc[19:,"High"]=999.
    changed.loc[19:,"Low"]=0.
    assert PatternDetector._confirmed_swings(changed,18)==expected


def test_flag_requires_pole_and_bounded_opposing_channel():
    data=history()
    for i in range(11,16):
        high=109.8-.4*(i-11)
        data.loc[i,["Open","High","Low","Close"]]=[high-.4,high,high-.8,high-.4]
    class Pole:
        def _confirmed_swings(self,*args):
            return [(10,110.)],[(4,100.)]
    candidate={**event(15),"canonical_pattern":"BullishFlag","expected_direction":1}
    geometry,error=build_geometry(candidate,data,Pole())
    assert error is None and geometry["checks"]["pole_atr"]==10
    data.loc[15,"Low"]=100.
    assert build_geometry(candidate,data,Pole())[0] is None


def test_cup_requires_rounded_base_and_confirmed_shallow_handle():
    data=pd.concat([history(),history()],ignore_index=True)
    data["Date"]=pd.date_range("2026-01-01",periods=len(data))
    for i,price in enumerate(100+10*np.linspace(-1,1,31)**2,start=4):
        data.loc[i,["Open","High","Low","Close"]]=[price,price+.2,price-.2,price]
    class Cup:
        def _confirmed_swings(self,*args):
            return [(4,110.2),(34,110.2)],[(19,99.8),(38,107.)]
    candidate={**event(41),"canonical_pattern":"CupAndHandle","expected_direction":1}
    geometry,error=build_geometry(candidate,data,Cup())
    assert error is None and geometry["checks"]["rounded_fit_r2"]>.99
    class Deep(Cup):
        def _confirmed_swings(self,*args):
            return [(4,110.2),(34,110.2)],[(19,99.8),(38,101.)]
    assert build_geometry(candidate,data,Deep())[0] is None
