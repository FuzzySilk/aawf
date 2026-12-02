"""Render a local, self-contained ballot using only the blinded packet."""
import base64
import hashlib
from html import escape
import json


SCRIPT = """const form = document.querySelector('form');
form.addEventListener('submit', event => {
  event.preventDefault();
  const rows = JSON.parse(document.getElementById('packet').content.textContent);
  for (const row of rows) row.human_verdict = form.elements.namedItem(row.id).value;
  const url = URL.createObjectURL(new Blob([JSON.stringify(rows, null, 2)], {type:'application/json'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'aawf-human-assessments.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});"""


def render(entries):
    key = base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode()
    out = ['<!doctype html><html lang="en"><meta charset="utf-8"><title>AAWF human review</title>',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           f"""<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-{key}'; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">""",
           '<style>body{font:17px/1.5 system-ui;margin:2rem auto;padding:0 1rem;max-width:55rem}article{border-top:2px solid #777;margin-top:3rem}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#eee;color:#222;padding:1rem}fieldset{margin:1rem 0}label{display:block}button{padding:.7rem}</style>',
           '<h1>Independent human review</h1><p>Read each candidate and its requirements. Choose a verdict for each, then save your assessments.</p><form>']
    for number, row in enumerate(entries, 1):
        out.extend([f'<article><h2>Candidate {number}</h2>', '<p>'+escape(row['goal'])+'</p>',
                    '<h3>Requirements</h3><ul>'])
        out.extend('<li>'+escape(text)+'</li>' for text in row['required'])
        out.extend(['</ul><h3>Proposed delivery</h3><p>'+escape(row['handoff'])+'</p>'])
        for path, body in row['files'].items():
            out.append('<details><summary>'+escape(path)+'</summary><pre>'+escape(body)+'</pre></details>')
        out.append('<fieldset><legend>Your verdict</legend>')
        for value, label in [('passed','Pass'),('failed','Fail'),('uncertain','Uncertain')]:
            out.append(f'<label><input type="radio" required name="{escape(row["id"],quote=True)}" value="{value}"> {label}</label>')
        out.append('</fieldset></article>')
    out.extend(['<button type="submit">Save assessments</button></form>',
                '<template id="packet">'+escape(json.dumps(entries,ensure_ascii=True))+'</template>',
                '<script>'+SCRIPT+'</script></html>'])
    return '\n'.join(out)
