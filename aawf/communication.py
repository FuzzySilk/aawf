"""V3 communication boundaries across host-managed result-bearing channels."""
from .organization import OrganizationV3
from .store import canonical
from .tools import PolicyDenied


def allows_message(policy, root_id, sender, recipient):
    if sender.id == recipient.id or 'verifier' in (sender.role, recipient.role):
        return False
    return policy == 'direct_peer' or (policy == 'coordinator_mediated' and root_id in (sender.id, recipient.id))


class CommunicationPolicy:
    def __init__(self, controller):
        self.c = controller
        config = controller.task.organization
        self.config = config if isinstance(config, OrganizationV3) else None

    @property
    def restricted(self):
        return self.config and self.config.communication != 'direct_peer'

    def validate_host(self):
        from .presets import validate_artifact_only
        validate_artifact_only(self.c.task.context)
        if self.c.private_sources:
            if (self.c.tools is not self.c.private_sources.registry or self.c.program_delivery or
                    self.c.context_provider or any(self.c.task.context.get(key) for key in
                    ('artifact_only', 'python_sandbox', 'web_research', 'project_input', 'fixed_file_assignments',
                     'operator_file_approval', 'required_files', 'research_contract'))):
                raise ValueError('Private source workspaces require dedicated tools and context')
            return
        if (self.restricted or self.c.task.context.get('artifact_only')) and (self.c.tools.names() or self.c.context_provider or self.c.program_delivery):
            raise ValueError('Restricted communication requires artifact-only execution with no shared tools or custom context provider; separate workspace visibility is not implemented')

    def message_allowed(self, sender, recipient):
        return allows_message(self.config.communication, self.c.root_id, sender, recipient)

    def record_visible(self, agent, record, *, artifact=False):
        if record.get('author') == agent.id:
            return True
        author = self.c.agents.get(record.get('author'))
        if agent.role == 'verifier':
            if not agent.verification_target:
                return False
            target = self.c._artifact(agent.verification_target)
            if not artifact:
                return (target['type'] == 'claim_review' and
                        self.claim_view(record) in target['content'].get('claims', []))
            return (record['id'] == target['id'] or
                    (record['id'] in target.get('evidence', []) and author and author.role != 'verifier'))
        if artifact and self.c.private_sources and record['type'] == 'private_source_snapshot':
            if self.config.communication == 'isolated':
                return agent.id == self.c.root_id and bool(author and author.status == 'completed')
            return any(m['to'] == agent.id and record['id'] in m['artifact_refs']
                       for m in self.c.store.records(self.c.id, 'message'))
        if agent.id == self.c.root_id:
            return self.config.communication != 'isolated' or bool(author and author.status == 'completed')
        if self.config.communication == 'direct_peer':
            return True
        if self.config.communication == 'coordinator_mediated' and artifact:
            return any(m['from'] == self.c.root_id and m['to'] == agent.id and record['id'] in m['artifact_refs']
                       for m in self.c.store.records(self.c.id, 'message'))
        return False

    @staticmethod
    def claim_view(record):
        # Other reviewers' prior verdict/resolution fields are not review inputs.
        return {key: record[key] for key in ('id', 'author', 'claim', 'evidence', 'contradictions')}

    def prepare_claim_review(self, agent, content):
        if (not isinstance(content, dict) or set(content) != {'claim_ids'}
                or not isinstance(content['claim_ids'], list) or not 1 <= len(content['claim_ids']) <= 100
                or any(not isinstance(ref, str) for ref in content['claim_ids'])
                or len(set(content['claim_ids'])) != len(content['claim_ids'])):
            raise ValueError('claim_review content requires only claim_ids: 1..100 unique visible claim IDs')
        claims = [self.c.store.get(self.c.id, 'claim', ref) for ref in content['claim_ids']]
        if any(not self.record_visible(agent, claim) or self.c.agents[claim['author']].role == 'verifier' for claim in claims):
            raise PolicyDenied('Claim review scope requires visible solver-authored claims')
        return {'claim_ids': list(content['claim_ids']), 'claims': [self.claim_view(claim) for claim in claims]}

    def require_artifact(self, agent, record):
        if self.config and not self.record_visible(agent, record, artifact=True):
            raise PolicyDenied('Artifact is outside your communication-policy visibility')

    def roster_row(self, agent, row):
        if not self.config:
            return row
        if agent.role == 'verifier':
            return None
        if agent.id == self.c.root_id or row['id'] == agent.id:
            if self.config.communication == 'isolated' and row['id'] != agent.id and row['status'] != 'completed':
                return {**row, 'summary': ''}
            return row
        if self.config.communication == 'direct_peer':
            return row
        if self.config.communication == 'coordinator_mediated' and row['id'] == self.c.root_id:
            return {**row, 'summary': ''}
        return None

    def usage(self):
        messages = self.c.store.records(self.c.id, 'message')
        if self.c.task.context.get('relay_evidence'):
            messages.extend(self.c.store.records(self.c.id, 'relay'))
        return {'messages': len(messages), 'bytes': sum(len(canonical(m).encode('utf-8')) for m in messages)}

    def admit_messages(self, records):
        if not self.config:
            return
        usage = self.usage()
        if usage['messages'] + len(records) > self.config.max_messages:
            raise PolicyDenied('Cumulative message delivery limit reached; continue useful work without sending more messages')
        if usage['bytes'] + sum(len(canonical(r).encode('utf-8')) for r in records) > self.config.max_message_bytes:
            raise PolicyDenied('Cumulative message byte limit reached; continue useful work without sending more messages')

    def restore_check(self):
        if self.config:
            self.validate_host()
            self.admit_messages([])
            from .evidence_lineage import restore_check
            restore_check(self.c)
            from .peer_messages import packet
            for artifact in self.c.store.records(self.c.id, 'artifact'):
                if 'host_evidence' in artifact:
                    author = self.c.agents.get(artifact['author'])
                    source = packet(self.c, author) if author else None
                    if not source or artifact['host_evidence'] != [source]:
                        raise ValueError('Saved artifact conflicts with assigned evidence')
            for message in self.c.store.records(self.c.id, 'message'):
                sender, recipient = self.c.agents.get(message['from']), self.c.agents.get(message['to'])
                if not sender or not recipient or not self.message_allowed(sender, recipient):
                    raise ValueError('Saved messages conflict with the immutable communication policy')
                if 'reply_to' in message or 'response' in message:
                    from .request_tracker import link
                    link(self.c, dict(message), message.get('reply_to'), message.get('response'))
                if 'host_evidence' in message:
                    source = packet(self.c, sender)
                    if not source or message['host_evidence'] != [source]:
                        raise ValueError('Saved message conflicts with assigned evidence')

    def context(self):
        usage = self.usage()
        return {'policy': self.config.communication,
                **({'source_handoffs': 'Edits stay private. Use snapshot_file(path), then send the snapshot ID '
                    'in artifact_refs on an allowed route. Read received bytes using read_artifacts. '
                    'Your local file stays unchanged until you write it. Isolated workers complete their '
                    'investigations with the snapshot ID for the lead.'} if self.c.private_sources else {}),
                'remaining_messages': self.config.max_messages - usage['messages'],
                'remaining_message_bytes': self.config.max_message_bytes - usage['bytes'],
                'instruction': 'Topology applies to messages, artifact/claim reads, roster summaries, waits and context recall. '
                    'Direct peers may communicate without a lead relay, including in fixed mode. Coordinator-mediated workers '
                    'read peers only through explicit lead artifact handoffs. Isolated workers see only their own results; '
                    'the lead collects completed-worker results. Verifiers cannot exchange messages or read other review conclusions. '
                    'For claim conflicts, publish a claim_review artifact with content {"claim_ids": [...]} and declare its '
                    'producer evidence, then request verification of that artifact. The host supplies the claim snapshots. '
                    'The assigned verifier may resolve only those unchanged claims using its own published evidence. '
                    'Broadcast spends one delivery per recipient. Messages can wake an active peer wait but never start or restart an agent; existing turns, '
                    'tokens, dollars and deadline still bound every action.'}
