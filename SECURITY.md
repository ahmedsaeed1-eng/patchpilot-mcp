# Security policy

PatchPilot is an explicit-text, local code-quality reviewer. It is not a
security scanner, and a report without findings is not a security guarantee.

## Report a suspected vulnerability in PatchPilot

Use the repository's [private vulnerability reporting page](https://github.com/ahmedsaeed1-eng/patchpilot-mcp/security/advisories/new)
if private reporting is enabled. If it is unavailable, open an ordinary issue
requesting a private contact channel without including sensitive details.
Do not publish credentials, private source, or exploit instructions in issues.

Include the PatchPilot version, operating system, affected component, observed
impact and a concise explanation. Use harmless synthetic examples where
possible. We make no guaranteed response-time or support-level commitment.
Do not investigate other people's systems without authorization.

## Data handling

The tool processes caller-supplied text; it does not need credentials or
workspace permissions. A host application may retain or transmit tool requests
under its own policies. Review the host's settings and redact sensitive input.
