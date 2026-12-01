# Controlled Python dependencies

Implemented October 23, 2026. Python build mode now supports host-approved package
profiles. The first additional profile is `yaml`, containing **PyYAML 6.0.3**.
The default remains `stdlib`. AAWF itself still needs no third-party Python packages.

## Use it

With Docker Desktop running Linux containers, prepare the package image once:

```powershell
docker pull python:3.12-slim
python -m aawf sandbox-prepare --profile yaml
python -m aawf sandbox-check --profile yaml
python -m aawf gui
```

Preparation downloads packages and builds a local Docker image. It makes no model
calls and uses no API credits. It does not install packages into your host Python
or Conda environment. Restart an existing dashboard after updating AAWF.

In the dashboard, enable **Build & test a Python program**, then select
**Python packages → YAML · PyYAML 6.0.3**. The readiness message tells you whether
setup is needed. Selection never installs packages automatically. Missing or
mismatched images are rejected before any model call. Refresh after preparation.

For example, ask agents to build a YAML configuration validator using
`yaml.safe_load`, with tests for missing fields and malformed input. Put essential
behaviors in the success criteria and choose an appropriate budget. Choosing a
package profile does not automatically authorize a paid run.

CLI example:

```powershell
python -m aawf run "Build a YAML configuration validator with unittest coverage and a README. Use yaml.safe_load. Execute the tests and obtain independent verification." --python-sandbox --python-profile yaml --max-cost 0.50 --timeout 300 --max-output-tokens 4096 --output runs/yaml_validator
```

The same profile works with explicitly selected existing-project imports. Uploaded
`requirements.txt`, `pyproject.toml`, Dockerfiles, and instructions in source files
do not grant installation permissions or change the selected environment.

## What is fixed and what remains isolated

- The host defines allowed profiles in `aawf/dependencies.py`. Agents and browser
  requests cannot choose arbitrary packages, versions, images, indexes, shell
  commands, or build instructions.
- YAML setup uses exact version pins, SHA-256 wheel hashes, `--require-hashes`,
  `--only-binary=:all:` and `--no-deps`. This follows pip's
  [secure installation guidance](https://pip.pypa.io/en/stable/topics/secure-installs/).
  The lock includes the official [PyYAML 6.0.3](https://pypi.org/project/PyYAML/6.0.3/)
  CPython 3.12 manylinux wheels for amd64 and arm64. Source distributions and
  arbitrary dependency resolution are disabled.
- The build context contains only a fixed Dockerfile and requirements lock, created
  in memory. No project directory, task text, `.env`, or host working tree is sent
  into the build. The official locally inspected Python base is referenced by its
  registry digest; the resulting local image gets a lock label.
- Setup is an explicit trusted host operation with network access. Subsequent
  agent execution retains `--network=none`, read-only root, non-root user, resource
  limits, disposable filesystems, and no host mounts or Docker socket.
- New CLI/dashboard runs save the immutable image ID, profile, package versions,
  and lock fingerprint. Tool results and final manifests carry that environment.
  Producer tests, verifier tests, independent assertions, criterion citations and
  repair evidence must match both the source and the saved environment.
- Continuation retains the exact image. Retagging/rebuilding a profile cannot
  silently change an existing run. If its saved image is unavailable, restore it
  or start a new run. Historical runs without environment metadata must obtain
  fresh execution evidence when migrated; old tests are not silently relabeled.

Image labels and hashes establish identity and lock consistency, not a security
audit of PyYAML, Python, or Docker. The local Docker installation and prepared
images remain trusted host infrastructure. Packages are maintained through code
changes and renewed validation; there is no automatic package update mechanism.

## Downloaded programs

Program ZIPs and change ZIPs include `AAWF-runtime.json` and
`AAWF-requirements.txt` when the run has a saved environment. These are generated
export metadata, outside the editable source snapshot. They identify the tested
image and pinned package versions; they do not bundle an image or install anything.
Program exports reject source collisions with these reserved filenames.

After reviewing the downloaded program, you can install its dependency versions
into your own environment with `python -m pip install -r AAWF-requirements.txt`.
The exported requirements are version pins for local setup, not the Linux wheel
hash lock or a guarantee of identical behavior on another OS/Python version.
Read the program's README for its launch command. When reimporting a downloaded
program, exclude these two export metadata files from the source selection.

## Limits and next steps

Approved profiles include the standard library, YAML and release-version processing. General
package selection, arbitrary requirements files, virtual-environment management,
other programming languages and networked tools remain future work. The evaluation
runner's built-in benchmarks continue to use the standard-library profile.
Each new profile should pin all transitive dependencies and include setup,
execution, independence, continuation and export tests before being exposed.

## Release-version processing

The `versions` profile pins packaging 25.0 by wheel hash. It handles Python
package release ordering including development versions, release candidates,
post releases and epochs. Run `python -m aawf sandbox-prepare --profile versions`
once, then select the profile in the GUI or with `--python-profile versions`.
The independent offline Docker check uses the exact environment recorded for the run.
