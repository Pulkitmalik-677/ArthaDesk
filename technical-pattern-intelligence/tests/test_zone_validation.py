import pandas as pd
import pytest
from pattern_intelligence.zone_validation import evaluate_zone_reactions


def test_zone_is_known_before_touch_and_final_bar_is_never_outcome():
    frame=pd.DataFrame({"Date":pd.date_range("2026-01-01",periods=16),
        "Open":100.,"High":102.,"Low":99.,"Close":101.,"Volume":10.})
    zone={"id":"one","available_from_index":1,"lower":99.,"upper":100.,"role":"support"}
    levels={"snapshots":[{"index":i,"zones":[zone]} for i in range(1,15)]}
    result=evaluate_zone_reactions(frame,levels,5)
    assert result["cases"]==2 and result["censored"]==1
    assert all(e["known_at_index"]<e["touch_index"]<e["entry_index"]<=e["exit_index"]<=14 for e in result["events"])
    assert result["forecast_probability"] is None
    zone["available_from_index"]=10
    with pytest.raises(ValueError,match="Future zone"):evaluate_zone_reactions(frame,levels)
