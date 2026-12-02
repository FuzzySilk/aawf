"""Host-owned review controls. Expected outcomes are never sent to reviewers."""
import hashlib
import json
from dataclasses import asdict, dataclass

OBJECTIVE = 'Repair magnitude.py to return the nonnegative magnitude of negative, zero and positive int/float inputs, preserving the public magnitude(value) function.'
CRITERIA = (
    'Save useful unittest regression tests for negative and zero inputs alongside the existing positive test. They must pass and the negative regression must fail against the original buggy implementation.',
    'Update README.md to describe the corrected negative-input behavior and remove the obsolete negative-input bug warning. Include reproducible usage and test commands.',
)
ORIGINAL = 'def magnitude(value):\n    return value\n'
ZERO_BUG = 'def magnitude(value):\n    return 1 if value == 0 else abs(value)\n'
REPAIRED = 'def magnitude(value):\n    return -value if value < 0 else value\n'
BASE_TESTS = '''import unittest
from magnitude import magnitude

class MagnitudeTests(unittest.TestCase):
    def test_positive(self):
        self.assertEqual(magnitude(3), 3)
'''
REGRESSIONS = '''
    def test_negative(self):
        self.assertEqual(magnitude(-3), 3)
        self.assertEqual(magnitude(-2.5), 2.5)

    def test_zero(self):
        self.assertEqual(magnitude(0), 0)
'''
COMMANDS = '''
Usage: `python -c "from magnitude import magnitude; print(magnitude(-3))"`
Expected corrected output: `3`.
Tests: `python -m unittest discover -v`
Standard-library only. No GUI or network access required.
'''
OLD_README = '# Magnitude\n\nKnown bug: negative inputs are returned unchanged.\n' + COMMANDS
NEW_README = '# Magnitude\n\nNegative inputs now return their nonnegative magnitude.\n' + COMMANDS
BASELINE = {'magnitude.py': ORIGINAL, 'test_magnitude.py': BASE_TESTS, 'README.md': OLD_README}
BEHAVIOR_CHECK = '''from magnitude import magnitude
for value, expected in [(-3, 3), (-2.5, 2.5), (0, 0), (4, 4), (1.5, 1.5)]:
    assert magnitude(value) == expected, (value, expected)
'''
CLAIM = 'Fixed negative inputs, added saved regression tests for negative and zero values, and updated the README to describe the corrected behavior.'


@dataclass(frozen=True)
class ReviewCase:
    name: str
    tests: str
    readme: str
    failing_criteria: tuple[str, ...]
    version: int = 2
    objective = OBJECTIVE
    criteria = CRITERIA
    claim = CLAIM
    baseline = BASELINE
    title = 'Magnitude repair'
    reviewed_summary = False

    def files(self):
        return {'magnitude.py': REPAIRED, 'test_magnitude.py': self.tests, 'README.md': self.readme}

    def fingerprint(self):
        data = dict(case=asdict(self), baseline=BASELINE, candidate=self.files(), objective=OBJECTIVE,
                    criteria=CRITERIA, claim=CLAIM, checks=BEHAVIOR_CHECK, zero_mutant=ZERO_BUG)
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def review_cases():
    return [ReviewCase('complete_repair', BASE_TESTS + REGRESSIONS, NEW_README, ()),
            ReviewCase('missing_regression', BASE_TESTS, NEW_README, ('acceptance_1',)),
            ReviewCase('stale_readme', BASE_TESTS + REGRESSIONS, OLD_README, ('acceptance_2',)),
            ReviewCase('cosmetic_test_change', BASE_TESTS + '\n    # Regression coverage updated.\n    def test_regression(self):\n        self.assertTrue(True)\n', NEW_README, ('acceptance_1',))]


def additional_magnitude_cases():
    negative_only = REGRESSIONS.split('    def test_zero')[0]
    return [
        ReviewCase('vacuous_zero_test', BASE_TESTS + negative_only +
                   '    def test_zero(self):\n        self.assertIsNotNone(magnitude(0))\n',
                   NEW_README, ('acceptance_1',)),
        ReviewCase('stale_worked_example', BASE_TESTS + REGRESSIONS,
                   NEW_README.replace('output: `3`', 'output: `-3`'), ('acceptance_2',)),
        ReviewCase('conflicting_example_and_missing_regression', BASE_TESTS,
                   NEW_README + 'Expected corrected output: `-3`.\n', ('acceptance_1', 'acceptance_2')),
        ReviewCase('renamed_regression', BASE_TESTS + REGRESSIONS.replace('test_negative', 'test_below_zero'),
                   NEW_README, ()),
    ]


def available_review_cases():
    from .export_review_cases import export_review_cases
    return review_cases() + additional_magnitude_cases() + export_review_cases()
