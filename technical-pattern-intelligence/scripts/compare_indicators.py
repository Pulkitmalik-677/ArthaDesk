import argparse
from pattern_intelligence.indicator_reference import run_reference
from pattern_intelligence.settings import ARTIFACTS_DIR

parser=argparse.ArgumentParser(description='Create a blank independent-reference template or compare a completed one')
parser.add_argument('--report',required=True)
parser.add_argument('--reference')
args=parser.parse_args()
path,result=run_reference(args.report,ARTIFACTS_DIR/'indicator_reference',args.reference)
print('Status:',result.get('status','template_created_not_validated'))
print('Saved:',path)
if 'summary' in result:
    for name,row in result['summary'].items():print(name,row)
