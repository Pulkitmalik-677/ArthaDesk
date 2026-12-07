import argparse
from pattern_intelligence.engine_audit import audit_report
from pattern_intelligence.settings import ARTIFACTS_DIR

parser=argparse.ArgumentParser(description='Audit indicators on exact saved scan prices without downloading data')
parser.add_argument('--report',required=True)
args=parser.parse_args()
directory,result=audit_report(args.report,ARTIFACTS_DIR/'engine_audits')
print((directory/'AUDIT.md').read_text(encoding='utf-8'))
print('Artifacts:',directory)
