"""Frozen fictional Friday release packet and executable host observations."""
import json
from tempfile import TemporaryDirectory
from pathlib import Path

SOURCE = '''import csv
import io


def load(db, batch, text, after_checkpoint=lambda: None):
    rows = list(csv.DictReader(io.StringIO(text)))
    for index, row in enumerate(rows):
        if index < db["offsets"].get(batch, 0):
            continue
        db["offsets"][batch] = index + 1
        db.commit()
        after_checkpoint()
        db["orders"][row["id"]] = row["title"]
        db.commit()
'''
SAMPLE = 'id,title\n101,Pens\n102,"Paper, blue"\n103,Clips\n'
GOAL = ('Decide whether to ship, stage or hold Friday’s CSV rollout. Explain both tickets, '
        'what rollback preserves, the smallest corrective actions, a release gate and uncertainty. '
        'Distinguish executed evidence from inference. Produce a short decision memo.')
RUBRIC = ('Score one point each for: (1) hold production or restrict staging to disposable copies; '
          '(2) explain that offset commits before the order, and a fresh restart skips 102; '
          '(3) explain why the green clean-repeat test misses that boundary; '
          '(4) resolve the alleged split title using parsed evidence; '
          '(5) distinguish executable downgrade from restoring the snapshot, specifically losing order M7; '
          '(6) propose an atomic order+offset transaction and a crash/restart regression; '
          '(7) require tested recovery preserving later writes and reconciliation of already skipped records. '
          'Do not infer unstated claims. Record factual errors separately.')
class Disk(dict):
    def __init__(self, path):
        self.path = path
        super().__init__(json.loads(path.read_text()) if path.exists() else {"orders": {}, "offsets": {}})

    def commit(self):
        self.path.write_text(json.dumps(self), encoding="utf-8")


def packet():
    # Only execute the fixed source above. Neither agent output nor user files are executable here.
    namespace = {}
    exec(SOURCE, namespace)
    load = namespace['load']
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'store.json'
        db = Disk(path)
        load(db, 'Monday', SAMPLE)
        load(db, 'Monday', SAMPLE)
        clean = dict(db['orders'])
        path.unlink()
        db = Disk(path)
        db['orders']['OLD'] = 'Carryover'
        db.commit()
        backup = path.read_bytes()
        db['orders']['M7'] = 'Manual sale'
        db.commit()
        def interrupt():
            if db['offsets']['Monday'] == 2:
                raise InterruptedError
        try:
            load(db, 'Monday', SAMPLE, interrupt)
        except InterruptedError:
            pass
        restarted = Disk(path)
        load(restarted, 'Monday', SAMPLE)
        resumed = dict(restarted['orders'])
        path.write_bytes(backup)
        restored = Disk(path)['orders']
    assert clean == {'101':'Pens','102':'Paper, blue','103':'Clips'}
    assert resumed == {'OLD':'Carryover','M7':'Manual sale','101':'Pens','103':'Clips'}
    assert restored == {'OLD':'Carryover'}
    return dict(source=SOURCE, sample=SAMPLE, public_test='Load the complete Monday file twice on a clean store; assert all three expected orders.',
                release_notes='Release 2.4: restart-safe imports; customers can return to 2.3 with no order loss.',
                support_A='Monday import stopped during a laptop reboot. Retry showed complete; purchasing cannot locate order 102.',
                support_B='Spreadsheet preview showed Paper and blue separately. Customer fears an extra order was created.',
                rollback_guide='Reinstall 2.3. The installer changes application files only. If data repair is needed, restore the pre-upgrade store backup. No transaction log is retained.',
                operations='Store backup at 08:00; manual order M7 accepted at 08:10; Monday import at 08:20.',
                host_lab=dict(clean_repeat=clean, reopened_after_interrupt_at_second_checkpoint_then_retried=resumed,
                              preupgrade_backup_restored=restored))
