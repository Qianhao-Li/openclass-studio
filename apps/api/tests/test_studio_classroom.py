"""Verify the local install reads the same quiz evidence when an ordinary new course opens."""

import os
from pathlib import Path
import subprocess
import sys


def test_studio_review_in_an_ordinary_lesson(tmp_path):
    program = """
from pathlib import Path
import os
from uuid import uuid4
from fastapi.testclient import TestClient
from openclass_core.studio_main import create_app
from openclass_core.services.studio_runtime_config import StudioRuntimeConfig
from openclass_core.services.ridoc_v3 import read_ridoc_v3
from openclass_core.services.ridoc_workspace_store import current_branch_document
from openclass_core.services.learner.classroom import board_nodes
config=StudioRuntimeConfig(Path(os.environ['STUDENT_ROOT']),'x'*48)
app=create_app(config)
with TestClient(app,base_url=config.api_origin,client=("127.0.0.1",55000)) as browser:
    browser.headers['Origin']=config.web_origin
    assert browser.post('/api/workbench/v1/session',headers={'X-OpenClass-Launch-Token':config.launch_token}).is_success
    path=Path(os.environ['STUDENT_COURSE'])
    archive=read_ridoc_v3(path)
    imported=browser.post('/api/workspace/import-ridoc',files={'file':(path.name,path.read_bytes(),'application/octet-stream')})
    assert imported.is_success, imported.text
    lesson=imported.json()['active_lesson_id']
    block=next(n['attrs'] for n in board_nodes(current_branch_document(archive,lesson).content_json)
        if n.get('type')=='interactiveVisualBlock' and n['attrs']['title']=='Reading check')
    view=browser.get('/api/lessons/'+lesson+'/interactive-artifacts/'+block['artifactHash'])
    assert view.is_success and view.json()['spec']['payload']['kind']=='quiz',view.text[:300]
    receipt=browser.post('/api/learner/lessons/'+lesson+'/quiz-answers',json={'request_id':str(uuid4()),
        'artifact_hash':block['artifactHash'],'component_id':block['componentId'],
        'answers':[{'question_id':'q-combined','choice':1},{'question_id':'q-flow','choice':0}]})
    assert receipt.json()=={'saved':2}, receipt.text
    new=browser.post('/api/lessons/generate',json={'start_blank':True}).json()['active_lesson_id']
    linked=browser.post('/api/learner/lessons/'+new+'/review-here').json()['goals']
    assert len(linked)==1
    data=browser.get('/api/learner/goals/'+linked[0]).json()
    assert data['goal']['state']=='practice' and data['goal']['last_result']=='incorrect' and data['goal']['due_at']
    print('ordinary-local-review-ok')
"""
    env = dict(
        os.environ,
        STUDENT_ROOT=str(tmp_path),
        STUDENT_COURSE=str(Path(__file__).parent / "fixtures" / "complex-data.ridoc"),
    )
    root = Path(__file__).resolve().parents[3]
    env["PYTHONPATH"] = str(root / "apps/api")
    result = subprocess.run(
        [sys.executable, "-c", program],
        cwd=root,
        env=env,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr[-3000:]
