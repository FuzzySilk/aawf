"""Question-scoped delegations in adaptive research runs."""
from .research import ANSWER, normalize_answer, questions
from .tools import PolicyDenied


def assignment(controller, lead, question_id, blocked_id):
    if lead.id != controller.root_id or lead.role != 'lead':
        raise PolicyDenied('Only the lead may delegate a research question')
    if question_id not in [row['id'] for row in questions(controller.task)]:
        raise PolicyDenied('Select one configured research question')
    workers = [a for a in controller.agents.values()
               if a.parent_id == lead.id and a.snapshot.get('research_question_id') == question_id]
    if not workers and blocked_id is None:
        return None
    if not workers or workers[-1].id != blocked_id or workers[-1].status != 'blocked':
        raise PolicyDenied('This question already has an assignment, or the blocked worker does not own it')
    if any(a['author'] == blocked_id and a['type'] == ANSWER and
           any(row['status'] == 'answered' for row in a['content']['answers'])
           for a in controller.store.records(controller.id, 'artifact')):
        raise PolicyDenied('Inspect the saved cited answer before considering further investigation')
    return workers[-1]

def assemble(controller, lead, title, artifact_ids):
    """Create a new review target from the lead's explicit choice of visible findings."""
    expected = [row['id'] for row in questions(controller.task)]
    if not expected or lead.id != controller.root_id or lead.role != 'lead':
        raise PolicyDenied('Only the research lead may assemble findings')
    if not isinstance(artifact_ids, list) or len(artifact_ids) != len(expected):
        raise PolicyDenied('Select one cited worker finding for every configured question')
    found = controller._read_artifacts(lead, artifact_ids)
    if found['unavailable_ids']:
        raise PolicyDenied('One or more selected findings are unavailable')
    by_question = {}
    for artifact in found['artifacts']:
        worker = controller.agents[artifact['author']]
        question = worker.snapshot.get('research_question_id')
        if (worker.parent_id != lead.id or worker.role != 'worker' or worker.status != 'completed'
                or artifact['type'] != ANSWER or question not in expected or question in by_question):
            raise PolicyDenied('Select a completed assigned worker finding for each distinct question')
        rows = artifact['content']['answers']
        if len(rows) != 1 or rows[0]['question_id'] != question or rows[0]['status'] != 'answered':
            raise PolicyDenied('Each selected finding must answer its assigned question')
        by_question[question] = rows[0]
    originals = [by_question[q] for q in expected]
    answers = []
    for row in originals:
        claims = [dict(text=c['text'], citations=[{k:r[k] for k in ('source_id','start_line','end_line')}
                  for r in c['citations']]) for c in row['claims']]
        answers.append(dict(question_id=row['question_id'], status=row['status'], limitations=row['limitations'], claims=claims))
    content = {'answers': answers}
    if normalize_answer(controller, content)['answers'] != originals:
        raise PolicyDenied('A selected finding differs from the current source or question contract')
    return controller._publish(lead, ANSWER, title, content, evidence=artifact_ids)
