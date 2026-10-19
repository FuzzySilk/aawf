"""Minimal host-installed provider: python -m aawf run hello --single
--provider examples.custom_provider:create_provider --output runs/custom

This is a protocol example, not a model. Replace next() with your model client.
"""
from aawf import Decision, Usage


class ExampleProvider:
    def estimate(self, context, max_output_tokens):
        return Usage(10, 10)

    async def next(self, context, max_output_tokens):
        last = context["last_result"]
        if last is None:
            return Decision("publish_artifact", {"type": "summary", "title": "Protocol example",
                                                "content": context["task"]["objective"]}, Usage(5, 5))
        return Decision("complete_agent", {"summary": "Example provider returned the objective.",
                                           "artifacts": [last["id"]]}, Usage(5, 5))


def create_provider():
    return ExampleProvider()
