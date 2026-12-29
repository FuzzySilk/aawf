"""Host-selected model routes. Both reservation and dispatch use the same backend."""
import re

from .models import positive
from .providers import REASONING_EFFORTS

ROLES = ('lead', 'worker', 'synthesizer', 'verifier')


def model_routes(value):
    if not isinstance(value, dict) or set(value) - set(ROLES):
        raise ValueError('Choose a model route for a known agent role')
    result = {}
    for role, spec in value.items():
        if not isinstance(spec, dict) or set(spec) - {'model', 'input_price', 'output_price', 'reasoning_effort'}:
            raise ValueError('Role routes accept only model, prices and reasoning effort')
        model = spec.get('model')
        if not isinstance(model, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,199}', model) or model.startswith('sk-'):
            raise ValueError('Supply a model ID for each enabled role route')
        for key in ('input_price', 'output_price'):
            positive(spec.get(key), key)
        effort = spec.get('reasoning_effort')
        if effort is not None and effort not in REASONING_EFFORTS:
            raise ValueError('Unknown reasoning effort for role route')
        result[role] = {**spec, 'reasoning_effort': effort}
    return result


class RoleProvider:
    def __init__(self, default, overrides, workers=None):
        if set(overrides) - set(ROLES):
            raise ValueError('Unknown model route role')
        self.routes = {role: overrides.get(role, default) for role in ROLES}
        self.workers = workers or {}

    def manifest_routes(self):
        return {**self.routes, **{f'Worker {n}': backend for n, backend in self.workers.items()}}, None

    def backend(self, context):
        agent = context['agent']
        if agent['role'] == 'worker' and self.workers:
            number = str(agent['fixed_worker_number'])
            if number in self.workers:
                return self.workers[number]
        return self.routes[agent['role']]

    def estimate(self, context, max_output_tokens):
        return self.backend(context).estimate(context, max_output_tokens)

    async def next(self, context, max_output_tokens):
        return await self.backend(context).next(context, max_output_tokens)
