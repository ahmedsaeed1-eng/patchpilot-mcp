# Optional local integrations

These examples are opt-in. They do not activate hooks, run on pull requests,
publish packages, or supply a repository-wide scanner.

## Container

With Docker and BuildKit installed, build from the repository root. The build
requires access to the Python base image and package index for dependencies;
runtime has no such dependency. The image has not been pushed to a registry.
The Docker build recipe uses a base image tag, not an immutable image digest.

```sh
docker build -t patchpilot-mcp:local .
docker run --rm -i --network none --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,size=32m --cap-drop ALL \
  --security-opt no-new-privileges patchpilot-mcp:local
```

This starts the MCP stdio process; an idle process is expected until the host
sends messages. Keep stdin open with `-i`, but do not allocate a terminal
(`-t`). No host directory mounts, ports, tokens or elevated runtime privileges
are necessary. A host with Docker access can use the example configuration in
[mcp/docker.json](mcp/docker.json); do not grant Docker access casually.
The Dockerfile uses UID/GID 10001 for the runtime process. Host-supplied source
still passes through the MCP client under that client's data policies.

## Manual review before committing

PatchPilot provides a **manual-only** pre-commit hook. It is never run by
an installed Git hook, has no filename-discovery step, and does not execute
project code. It requires Git, Bash (Git Bash on Windows where applicable),
Python and pre-commit. Add this entry to your own `.pre-commit-config.yaml`,
replacing the placeholder with a reviewed immutable PatchPilot commit:

```yaml
repos:
  - repo: https://github.com/ahmedsaeed1-eng/patchpilot-mcp
    rev: REPLACE_WITH_REVIEWED_COMMIT_SHA
    hooks:
      - id: patchpilot-staged-diff
        stages: [manual]
```

Explicitly invoke it when you have staged the changes you want reviewed:

```sh
pre-commit run patchpilot-staged-diff --hook-stage manual
```

The separate wrapper invokes Git with external diff and text conversion
disabled, then sends the staged diff through stdin. Empty staged changes are
a no-op. A malformed, unsupported or oversized diff is an error, not a pass.
This checks diff structure and budget; it does **not** review source syntax
unless you independently supply source. For a direct call without pre-commit:

```sh
python -m patchpilot python --path changed.py --complete-module < changed.py
git diff --cached --no-color --no-ext-diff --no-textconv | python -m patchpilot diff
```

A successful exit does not mean all warnings were resolved or tests passed.
Keep source confidential and run actual project tests separately.
See the [pre-commit manual-stage reference](https://pre-commit.com/).
The manifest has been syntax-checked, but this environment does not include
pre-commit itself.

## Manual GitHub Actions example

[manual-quality.yml](manual-quality.yml) can be copied to a trusted PatchPilot
checkout at `.github/workflows/manual-quality.yml`. It accepts a small
original Python sample and display label, installs this checked-out version,
runs a regular code-quality review and exports JSON/SARIF as a GitHub Actions
artifact. It neither walks the caller's workspace nor uses security-scanning
services. It does not upload to GitHub code scanning or any external service.
The sample and artifacts are visible under the repository's access rules;
never supply private source, credentials or confidential material.
The workflow reports error-level findings by failing after retaining the
artifact. It requires no extra write token or outside account.

A workflow-call invocation originating from a manual workflow dispatch is
supported within the same trusted repository. Other event types skip the job.
Do not call it from untrusted projects or override the checkout to arbitrary
code. If copied into another repository, adapt the dependency-install step
to a reviewed, pinned PatchPilot source first.

The workflow is an example, not evidence of a completed GitHub Actions run.

## Optional upload of an already-reviewed SARIF report

[upload-reviewed-sarif.yml](upload-reviewed-sarif.yml) is a separate,
manual-only example for your own GitHub repository. It does not run CodeQL
analysis or any other scanner. Generate a SARIF file locally from your own
ordinary quality review, inspect it for confidential data, and place it at
`quality-report/report.sarif` in the intended repository at the intended
revision. Report labels and line numbers must refer to actual files at that
revision. Do not commit private data merely to use this example.

Copy the workflow to `.github/workflows/upload-reviewed-sarif.yml`.
Run it manually and select the confirmation input. It uses the documented
`github/codeql-action/upload-sarif` action with a job-scoped
`security-events: write` permission; that permission name is required for
GitHub's SARIF ingestion, not a claim of security analysis. GitHub code
scanning availability depends on repository type and configuration. Private
eligible repositories may additionally need `actions: read`; add only if
required. No token or credentials need to be pasted into the workflow.
The workflow does not send reports to another repository or service.

See [GitHub's official SARIF upload guide](https://docs.github.com/en/code-security/how-tos/find-and-fix-code-vulnerabilities/integrate-with-existing-tools/upload-sarif-file).
No GitHub upload has been run or verified for this example.

## MCP host examples

Install PatchPilot in a Python environment, then copy the relevant entry,
preserving other entries. Replace the illustrative path with the absolute
Python executable from the environment; escape Windows backslashes or use
forward slashes. Do not store secrets in these configurations.

- [Claude Desktop](mcp/claude-desktop.json): merge into the
  `mcpServers` object in the Desktop MCP configuration. [MCP Python SDK guide](https://py.sdk.modelcontextprotocol.io/get-started/real-host/).
- [Cursor](mcp/cursor.json): merge into `mcpServers` in `~/.cursor/mcp.json`
  or a project-level `.cursor/mcp.json`. [Cursor documentation](https://cursor.com/docs/mcp).
- [VS Code](mcp/vscode.json): merge into the `servers` object in
  `.vscode/mcp.json` using the editor's MCP configuration.
  [VS Code configuration reference](https://code.visualstudio.com/docs/agents/reference/mcp-configuration)
  and [MCP Python SDK guide](https://py.sdk.modelcontextprotocol.io/get-started/real-host/).

Restart or reload the host as necessary, and approve only the intended tools.
These examples use the same locally tested stdio entry point. They are
configuration references; end-to-end testing in these three desktop hosts
and Docker requires those applications.
