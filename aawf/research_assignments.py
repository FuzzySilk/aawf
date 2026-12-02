"""Question-scoped delegations in adaptive research runs."""
from .research import ANSWER, questions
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
