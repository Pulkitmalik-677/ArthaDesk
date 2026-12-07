"""Keep F5 independent of the currently open Markdown/Python file."""
import json
from pathlib import Path

import pytest

from pattern_intelligence.settings import PROJECT_ROOT


@pytest.mark.parametrize('folder', [PROJECT_ROOT, PROJECT_ROOT.parent])
def test_dashboard_launcher_targets_module_and_project_python(folder):
    data=json.loads((folder / '.vscode' / 'launch.json').read_text(encoding='utf-8'))
    launch=next(config for config in data['configurations'] if config['name']=='PatternLens: Live chart + socket')
    assert launch['type']=='debugpy' and launch['request']=='launch'
    assert launch['module']=='pattern_intelligence.cli' and 'program' not in launch
    assert '${file}' not in json.dumps(launch)
    assert launch['args']==['serve','--host','127.0.0.1','--port','8035']
    expand=lambda value:Path(value.replace('${workspaceFolder}',str(folder)))
    assert expand(launch['cwd']).resolve()==PROJECT_ROOT.resolve()
    assert expand(launch['env']['PYTHONPATH']).resolve()==(PROJECT_ROOT / 'src').resolve()
    assert expand(launch['python']).resolve()==(PROJECT_ROOT / '.venv' / 'Scripts' / 'python.exe').resolve()


def test_dedicated_workspace_opens_project_with_extension_recommendations():
    folder=PROJECT_ROOT.parent
    data=json.loads((folder / 'ArthaDesk.code-workspace').read_text(encoding='utf-8'))
    assert len(data['folders'])==1
    assert (folder / data['folders'][0]['path']).resolve()==PROJECT_ROOT.resolve()
    assert {'ms-python.python','ms-python.debugpy'} <= set(data['extensions']['recommendations'])


def test_parent_start_task_uses_existing_launcher():
    folder=PROJECT_ROOT.parent
    data=json.loads((folder / '.vscode' / 'tasks.json').read_text(encoding='utf-8'))
    task=next(item for item in data['tasks'] if item['label']=='PatternLens: Live chart + socket')
    args=task['args']
    script=Path(args[args.index('-File')+1].replace('${workspaceFolder}',str(folder)))
    assert script.resolve()==(PROJECT_ROOT / 'run.ps1').resolve() and script.is_file()
    assert args[args.index('-Action')+1]=='serve'
    assert args[args.index('-Port')+1]=='8035'


@pytest.mark.parametrize('folder',[PROJECT_ROOT,PROJECT_ROOT.parent])
def test_arthadesk_launcher_targets_combined_platform_without_current_file(folder):
    data=json.loads((folder/'.vscode/launch.json').read_text(encoding='utf-8'))
    launch=next(c for c in data['configurations'] if c['name']=='ArthaDesk: Investor platform (news + charts)')
    assert launch['module']=='pattern_intelligence.cli' and '${file}' not in json.dumps(launch)
    assert launch['args']==['serve','--host','127.0.0.1','--port','8037']
    expand=lambda v:Path(v.replace('${workspaceFolder}',str(folder))).resolve()
    assert expand(launch['cwd'])==PROJECT_ROOT.resolve()
    assert expand(launch['python'])==(PROJECT_ROOT/'.venv/Scripts/python.exe').resolve()
    tasks=json.loads((folder/'.vscode/tasks.json').read_text(encoding='utf-8'))['tasks']
    task=next(t for t in tasks if t['label']=='ArthaDesk: Test news (server on 8037)')
    assert task['args'][task['args'].index('-Action')+1]=='test-news'


def test_arthadesk_workspace_preserves_existing_project_path():
    workspace=json.loads((PROJECT_ROOT.parent/'ArthaDesk.code-workspace').read_text(encoding='utf-8'))
    assert (PROJECT_ROOT.parent/workspace['folders'][0]['path']).resolve()==PROJECT_ROOT.resolve()
