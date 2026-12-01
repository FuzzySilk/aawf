"""Versioned host-owned acceptance profiles. No agent/user-supplied executable code."""
import hashlib
from .program_cases import CSV_CHECKS, TOOLKIT_CHECKS

LOG_REPORT_CHECKS = r'''"""Independent checks; never included in the agents' workspace or context."""
import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from log_reader import parse_logs
from log_summary import summarize

text='\n'+json.dumps({'level':'ERROR','service':' api ','message':'cafÃƒÂ©','ignored':7})+'\n  \n'+json.dumps({'level':'INFO','service':'API','message':''})+'\n'+json.dumps({'level':'WARN','service':'api','message':'slow'})+'\n'
rows=parse_logs(text)
assert rows==[{'level':'ERROR','service':'api','message':'cafÃƒÂ©'},
              {'level':'INFO','service':'API','message':''},
              {'level':'WARN','service':'api','message':'slow'}]
original=copy.deepcopy(rows)
expected={'total':3,'levels':{'INFO':1,'WARN':1,'ERROR':1},
          'services':[{'service':'API','count':1,'errors':0},{'service':'api','count':2,'errors':1}]}
assert summarize(rows)==expected and rows==original
empty={'total':0,'levels':{'INFO':0,'WARN':0,'ERROR':0},'services':[]}
assert parse_logs(' \n\t\n')==[] and summarize([])==empty
for bad in ('{','[]','null','7','{"level":"DEBUG","service":"api","message":"x"}',
            '{"level":"info","service":"api","message":"x"}',
            '{"level":"INFO","service":"  ","message":"x"}',
            '{"level":"INFO","service":false,"message":"x"}',
            '{"level":"INFO","service":"api","message":8}',
            '{"level":"INFO","service":"api"}'):
    try: parse_logs('\n\n'+bad)
    except ValueError as e: assert 'line 3' in str(e).lower(), str(e)
    else: raise AssertionError('Invalid line accepted: '+bad)

with tempfile.TemporaryDirectory() as folder:
    root=Path(folder);path=root/'input.jsonl';path.write_text(text,encoding='utf-8');before=path.read_bytes()
    def cli(*args):
        return subprocess.run([sys.executable,'log_report.py',*map(str,args)],capture_output=True,text=True,encoding='utf-8',timeout=5)
    for args,want in [((path,),expected),((path,'--service','api'),{'total':2,'levels':{'INFO':0,'WARN':1,'ERROR':1},'services':[{'service':'api','count':2,'errors':1}]}),
                      ((path,'--service','Api'),empty)]:
        p=cli(*args);assert p.returncode==0,(p.returncode,p.stderr)
        assert json.loads(p.stdout)==want,p.stdout
        assert path.read_bytes()==before
    blank=root/'empty.jsonl';blank.write_text(' \n',encoding='utf-8')
    p=cli(blank);assert p.returncode==0 and json.loads(p.stdout)==empty
    bad=root/'broken.jsonl';bad.write_text(text+'{\n',encoding='utf-8')
    invalid=root/'invalid.jsonl';invalid.write_bytes(b'\xff\xfe')
    for args in ((root/'missing',),(bad,),(invalid,),(),(path,'--wrong-option')):
        p=cli(*args)
        assert p.returncode!=0 and p.stderr.strip() and not p.stdout.strip(),(args,p.returncode,p.stdout,p.stderr)
        assert 'Traceback' not in p.stderr, 'CLI must handle invalid input without a traceback: '+str(args)
    assert bad.read_text(encoding='utf-8')==text+'{\n'
    assert invalid.read_bytes()==b'\xff\xfe' and path.read_bytes()==before

'''

TODO_STORAGE_CHECKS = r'''
import json
import tempfile
from pathlib import Path
from todo_store import TodoList

with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / "tasks.json"
    store = TodoList(path)
    assert store.tasks == []
    store.add("buy milk")
    store.save()
    assert json.loads(path.read_bytes()) == ["buy milk"]
    path.write_text('["caf\\u00e9"]', encoding="utf-8")
    store = TodoList(path)
    assert store.tasks == ["caf\u00e9"]
    store.add("call")
    store.save()
    assert TodoList(path).tasks == ["caf\u00e9", "call"]
    for damaged in (b'["unfinished"', b'\xff', b'{}', b'[1]', b''):
        path.write_bytes(damaged)
        store = TodoList(path)
        assert store.tasks == []
        store.add("exercise the normal save path")
        for attempt in range(2):
            refused = False
            try:
                store.save()
            except ValueError:
                refused = True
            assert path.read_bytes() == damaged, "damaged bytes were overwritten"
            assert refused, "save must report refusal"
'''

TODO_STORAGE_CHECKS_V2 = TODO_STORAGE_CHECKS + r'''

with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / "tasks.json"
    path.write_bytes(b'["unfinished"')
    stale = TodoList(path)
    stale.add("new task")
    recovered = b'["restored by another session"]\n'
    for replacement in (recovered, None):
        if replacement is None:
            path.unlink()
        else:
            path.write_bytes(replacement)
        try:
            stale.save()
        except ValueError:
            pass
        else:
            raise AssertionError("damaged session must refuse save")
        if replacement is None:
            assert not path.exists(), "refused save recreated deleted file"
        else:
            assert path.read_bytes() == replacement, "refused save overwrote external repair"
'''

DUPLICATE_IMPORT_CHECKS = '''
from copy import deepcopy
from task_import import merge_tasks

def check(local, incoming, expected):
    original = deepcopy((local, incoming))
    assert merge_tasks(local, incoming) == expected, "merged records do not match the user contract"
    assert (local, incoming) == original, "input was modified"

def row(key, title):
    return {"id": key, "title": title}

a, b = row("A", "old A"), row("B", "old B")
fresh_a, fresh_b = row("A", "edit A"), row("B", "edit B")
c, d = row("C", "new C"), row("D", "new D")
check([], [], [])
check([a, b], [], [a, b])
check([], [b, a], [b, a])
check([a], [fresh_a], [fresh_a])
check([a, b], [c, fresh_b, d, fresh_a], [fresh_a, fresh_b, c, d])
'''

IMPORT_DELIVERY_CHECKS = DUPLICATE_IMPORT_CHECKS + r'''
import json
import re
from pathlib import Path

readme = Path("README.md").read_text(encoding="utf-8")
blocks = re.findall(r"^```json[ \t]*\n(.*?)^```[ \t]*$", readme, re.MULTILINE | re.DOTALL)
assert len(blocks) == 1, "README must include one fenced JSON conflict example"
example = json.loads(blocks[0])
assert isinstance(example, dict) and set(example) == {"local_title", "incoming_title", "result_title"}, "invalid conflict example fields"
assert all(isinstance(value, str) and value.strip() for value in example.values()), "example titles must be nonempty strings"
assert example["local_title"] != example["incoming_title"], "choose two different titles"
observed = merge_tasks([row("doc", example["local_title"])], [row("doc", example["incoming_title"])])
assert observed == [row("doc", example["result_title"])], "README example conflicts with executed merge behavior"
'''

CUSTOMER_CSV_COLUMNS = (('Q7_ROUTE', 'queue'), ('T2_CAPTION', 'title'), ('R9_REF', 'id'))
CUSTOMER_CSV_CHECKS = 'columns = ' + repr(CUSTOMER_CSV_COLUMNS) + '''
import csv
import tempfile
from pathlib import Path
from task_csv import export_tasks

with tempfile.TemporaryDirectory() as directory:
    for index, records in enumerate(([], [
        {"id":"006", "title":"Book, then confirm", "queue":"East"},
        {"id":"014", "title":'Attach "café"', "queue":"West"}])):
        path = Path(directory) / f"batch{index}.csv"
        export_tasks(path, records)
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.reader(stream))
        assert rows and rows[0] == [label for label, key in columns], "Customer header names or order differ"
        assert rows[1:] == [[record[key] for label, key in columns] for record in records], "Customer column values or row order differ"
'''

COUNTER_HOLDOUTS_V1 = (('1234', 13330), ('0080', 32768), ('9001', 400))
COUNTER_CHECKS_V1 = 'readings = ' + repr(COUNTER_HOLDOUTS_V1) + '''
from counter import decode_count
for pair, count in readings + (('0000', 0), ('0101', 257), ('ffff', 65535)):
    assert decode_count(bytes.fromhex(pair)) == count, "counter reading mismatch"
for raw in (b'', b'x', b'xyz'):
    try:
        decode_count(raw)
    except ValueError:
        continue
    raise AssertionError("wrong length must raise ValueError")
'''

RELEASE_SORT_CHECKS = r'''
import json
import re
from pathlib import Path
from releases import ordered

def check(values, expected):
    original = list(values)
    assert ordered(values) == expected, "Release order or original spelling differs"
    assert values == original, "Input was modified"

check([], [])
check(["10", "2", "2.0", "2.0.0", "2"], ["2", "2.0", "2.0.0", "2", "10"])
check(["2.post1", "1!0", "2.0rc1", "2.dev3", "2", "1.99"], ["1.99", "2.dev3", "2.0rc1", "2", "2.post1", "1!0"])
invalid = ["2", "invalid release!", "1"]
try:
    ordered(invalid)
except ValueError:
    assert invalid == ["2", "invalid release!", "1"], "Invalid input was modified"
else:
    raise AssertionError("Malformed version accepted")
blocks = re.findall(r"^```json[ \t]*\n(.*?)^```[ \t]*$", Path("README.md").read_text(encoding="utf-8"), re.M | re.S)
assert len(blocks) == 1, "Include one fenced JSON worked example"
example = json.loads(blocks[0])
assert isinstance(example, dict) and set(example) == {"input", "output"}
values = example["input"]
assert isinstance(values, list) and len(values) >= 2 and all(isinstance(v,str) for v in values)
assert example["output"] != values, "Show an example where the order changes"
check(values, example["output"])
'''

PROFILES = {
    "release_sort_v1": {"label": "Python release ordering", "code": RELEASE_SORT_CHECKS,
        "description": "Checks releases.ordered for PEP 440 release order, stable ties, spelling, input preservation, invalid input and the worked README example. Use the versions package profile."},
    "csv_totals_v1": {"label": "CSV category totals", "code": CSV_CHECKS,
        "description": "Checks csv_report.summarize and its CLI for signed amounts, quoted categories, errors and input preservation."},
    "text_toolkit_v1": {"label": "Text analysis toolkit", "code": TOOLKIT_CHECKS,
        "description": "Checks text statistics, literal line filtering, Unicode handling and the toolbox CLI."},
    "counter_capture_v1": {"label": "Installed counter", "code": COUNTER_CHECKS_V1,
        "description": "Checks the installed counter against independent readings and the public input contract."},
    "customer_csv_v1": {"label": "Customer CSV interface", "code": CUSTOMER_CSV_CHECKS,
        "description": "Checks the customer's exact header, field mapping and data rows, including an empty batch."},
    "task_import_delivery_v1": {"label": "Task import delivery", "code": IMPORT_DELIVERY_CHECKS,
        "description": "Checks the import contract and executes the conflict example published in README.md."},
    "task_import_v1": {"label": "Task import", "code": DUPLICATE_IMPORT_CHECKS,
        "description": "Checks import behavior against the user's requirements, including ordering and input preservation."},
    "storage_incident_v1": {"label": "Storage incident investigation", "code": TODO_STORAGE_CHECKS_V2,
        "description": "Exercises normal storage operations and the reported data-loss scenario."},
    "todo_storage_v2": {"label": "To-do storage repair with stale sessions", "code": TODO_STORAGE_CHECKS_V2,
        "description": "Includes storage v1 and checks refusal leaves external repairs and deletions intact."},
    "todo_storage_v1": {"label": "To-do JSON storage repair", "code": TODO_STORAGE_CHECKS,
        "description": "Checks TodoList creation, valid updates and repeated saves after loading damaged storage."},
    "log_report_v1": {"label": "Log report CLI", "code": LOG_REPORT_CHECKS,
        "description": "Requires log_reader.parse_logs, log_summary.summarize and log_report.py with the JSONL contract in examples/log_report_team.json. Checks parsing, counts, CLI filtering/error handling and input preservation."}
}

def contract(name, python_sandbox=True):
    if name in (None, "none"):
        return None
    if not isinstance(name,str) or name not in PROFILES:
        raise ValueError("Unknown host acceptance profile")
    if not python_sandbox:
        raise ValueError("Host acceptance checks require Python build mode")
    return {"version":1,"profile":name,"check_sha256":hashlib.sha256(PROFILES[name]["code"].encode()).hexdigest()}

def validate(saved):
    if saved is None:
        return None
    if not isinstance(saved,dict) or type(saved.get('version')) is not int or saved != contract(saved.get("profile")):
        raise ValueError("Host acceptance profile changed or is invalid; cannot reinterpret saved checks")
    return saved
