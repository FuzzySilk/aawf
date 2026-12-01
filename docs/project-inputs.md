# Work on an existing Python project

Implemented October 23, 2026. Import an explicitly selected set of source files
into a new run, ask agents to fix or extend the working copy, and review the changes
before applying anything yourself. The original project is never a tool workspace
or Docker mount and is never modified by import or export.

## Dashboard

1. Restart `python -m aawf gui` after updating AAWF. Start Docker Desktop for builds.
2. Enable **Build & test a Python program**.
3. Open **Start from an existing project**. Choose individual files, or choose a
   folder to retain its relative subdirectories. A new selection replaces the old
   selection. Individual-file selection uses filenames without parent directories.
4. Check the listed files and remove anything unrelated. Folder selection skips
   private/generated paths and unsupported extensions before reading contents.
   Select **Review selected import**. Preview is local and makes no model request.
5. Describe the requested change and success criteria, choose a budget, and start.
   Imported text may be read by agents and sent to your configured model provider.
6. After the run stops, open **Changes** to inspect added, modified and deleted
   paths and the unified text diff. **Download changes ZIP** saves the diff, a JSON
   change list and copies of added/modified files. **Download project ZIP** still
   exports the entire current working copy.

Selections stay in page memory, not browser preferences. Reloading clears them.
The saved baseline and working copy persist under the run directory. Continuation
uses these saved files and the same baseline; it never rereads the original project.
Blocked or paused runs can also export partial changes, clearly labeled by run status.

## CLI

Preview an explicit list without credentials or API calls:

```powershell
python -m aawf project-preview [local path omitted] --file calc.py --file test_calc.py --file README.md
```

Import those files into a new run and execute a bounded task:

```powershell
python -m aawf run "Fix the addition bug. Preserve existing interfaces and add regression coverage." --python-sandbox --project-dir [local path omitted] --project-file calc.py --project-file test_calc.py --project-file README.md --output runs/calculator_fix --max-cost 0.50 --timeout 300 --max-output-tokens 4096
```

Use a new output directory outside the original project. The source directory must
exist. Files are read only when explicitly listed; there is no recursive CLI import,
Git checkout, remote fetch, package install or host execution of project code.

After the run stops:

```powershell
python -m aawf changes runs/calculator_fix --output calculator-changes.zip
```

The export command refuses to overwrite an existing ZIP. For a database containing
multiple tasks, `--task TASK_ID` selects the task. Prefer a dedicated directory for
each imported project; working files belong to the directory, not to historical tasks.

## Import and review boundaries

- Up to 200 UTF-8 files, 1 MB per file and 4 MB total. Supported extensions are
  `.py`, `.md`, `.txt`, `.toml`, `.json` and `.csv`. Binary/control-character content
  is rejected. Newlines and UTF-8 text are preserved, including BOMs.
- Hidden paths, environments, repository internals, build output, run/data/log
  folders, credential filenames and unsupported extensions are excluded/rejected.
  Unsafe paths, case aliases, file/directory collisions, links, reparse points and
  hard-linked CLI source files are rejected. Browser uploads copy the selected
  bytes; the server receives no original filesystem path to follow.
- Common private-key/token formats and quoted credential assignments are rejected.
  This is a conservative heuristic, not a comprehensive secret scanner: it can
  reject harmless examples and miss other sensitive content. Review the actual
  files yourself; exclude private data even if preview accepts it.
- The original selected text and its fingerprint are kept in an audited host record,
  outside the agents' editable `files/` directory. Export checks audit integrity
  and compares the baseline record with its original audit event. This detects
  accidental changes, not an adversary able to rewrite the entire database.
- Agents receive the selected-file manifest and can read the confined working copy.
  Imported documentation is task data and grants no tools or permissions. Python
  execution still uses disposable offline Docker containers. Review, source binding,
  budget limits and repair gates are unchanged.
- Only selected files participate in the diff. Empty-file additions/deletions are
  represented in `changes.json` even when the text patch has no lines. Deleted
  paths are recorded, but the current agent tool set has no delete-file action.
- Exports never apply patches or overwrite the original. Review before copying or
  applying changes, especially if the original has changed since import. Run status
  describes the saved run; later edits to its working files are not approved by an
  earlier verification. The machine-readable export records whether verification
  applies to the current source snapshot.

## Pinned GitHub inputs and reviewed application

The host CLI can prepare a selected project directory directly from a public GitHub
commit using `project-fetch`. The source manifest records the revision and file
hashes. Use `project-apply` with a changes ZIP, a checkout, and one selected file
to preview an addition, modification or deletion. Applying that exact file requires
the digest from its preview. The checkout must match the original bytes or already
contain the proposed result. Agents have no access to the destination checkout.
See the [command examples](../README.md#import-selected-files-from-github).
