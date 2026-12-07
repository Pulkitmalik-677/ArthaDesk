"""Run the frozen offline transition experiment on a saved scan."""
import argparse
from pattern_intelligence.transition_research import research
from pattern_intelligence.settings import ARTIFACTS_DIR

parser=argparse.ArgumentParser()
parser.add_argument('--report',required=True)
args=parser.parse_args()
directory,result=research(args.report,ARTIFACTS_DIR/'transition_research')
print((directory/'RESULTS.md').read_text(encoding='utf-8'))
print('Artifacts:',directory)
