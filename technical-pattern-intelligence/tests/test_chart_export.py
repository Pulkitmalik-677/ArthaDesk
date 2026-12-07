import json
import pandas as pd
import pytest
from pathlib import Path
from uuid import uuid4
from pattern_intelligence.chart_export import export_scan_images
from pattern_intelligence.features import add_technical_features
from pattern_intelligence.patterns import PatternDetector


def test_export_preserves_labels_and_refuses_overwrite():
    # Windows sandbox cannot traverse pytest's mode-0700 temp directories.
    tmp_path=Path(__file__).resolve().parents[1]/'artifacts'/'export_tests'/uuid4().hex
    tmp_path.mkdir(parents=True)
    report = {'symbol':'TEST', 'interval':'3m', 'input_candles':[
        {'time':1700000000+i*180,'open':10,'high':12,'low':9,'close':11} for i in range(3)],
        'detected_signals':[{'source':'transparent_rule','bar_index':2,'pattern':name,
                             'shape_score':.8,'context_score':.5} for name in ['A','B']], 'formations':[]}
    path=tmp_path/'scan.json'
    path.write_text(json.dumps(report))
    output=tmp_path/'images'
    result=export_scan_images(path,output)
    assert result['candle_images']==1
    assert (output/'candle_00002.png').exists()
    assert json.loads((output/'manifest.json').read_text())['entries'][0]['labels']==['A','B']
    with pytest.raises(FileExistsError):
        export_scan_images(path,output)


@pytest.mark.parametrize('rows, expected', [
    ([(1221.4,1222.4,1221.2,1221.9),(1221.9,1221.9,1221.,1221.8),(1222.,1222.,1220.6,1220.6)],False),
    ([(10,14.2,9.8,14),(14.6,15,14.4,14.8),(14.5,14.6,10.8,11)],True),
])
def test_evening_star_requires_separated_middle_and_substantial_bodies(rows,expected):
    frame=pd.DataFrame(rows,columns=['Open','High','Low','Close'])
    frame['Date']=pd.date_range('2026-01-01',periods=3)
    frame['Volume']=1000
    events=PatternDetector().detect_at(add_technical_features(frame),2)
    assert ('EveningStar' in {e.pattern for e in events})==expected
