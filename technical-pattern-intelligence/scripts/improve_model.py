import argparse
from pattern_intelligence.model_improvement import improve
from pattern_intelligence.settings import ARTIFACTS_DIR

parser=argparse.ArgumentParser()
parser.add_argument('--report',required=True)
args=parser.parse_args()
directory,result=improve(args.report,ARTIFACTS_DIR/'model_improvement')
print((directory/'RESULTS.md').read_text(encoding='utf-8'))
print('Artifacts:',directory)
