# Evidence for checkpoint 2 preparation

- [github-ci.json](github-ci.json): GitHub run `44730472773`, revision
  `f42b851e20575f1de2c3efdf5018cb018018ea57`; both `offline` and `docker` completed
  successfully. This records the published implementation, not a future commit
  containing these preparation documents.
- [rehearsal.json](rehearsal.json): fresh Fedora → Ubuntu live CLI rehearsal on
  runtime `b117d62`, four model requests, **16 checks passed**, **18,112 reported
  tokens**, and three independently inspected clean releases. Full prompts and
  events concern only the newly created teaching fixture. This is neither a new
  full BAF campaign nor proof of manual GUI/oral rehearsal.
- [rehearsal-initial.json](rehearsal-initial.json): retained first report from the
  first three requests. The temporary rehearsal assertion inspected `event.error`
  rather than `event.result.error` and therefore falsely rejected the read-only
  check. Its recorded `WriteFile` result contains the actual command error, and
  the forbidden file was absent. The final report corrects that assertion from
  unchanged events, records the reason, and appends the fresh cancellation run;
  the first three model requests were not repeated or replaced.

The live checks show a server write appearing on Fedora, a subsequent Fedora
edit being read by the server, a real rejected write in read-only mode, and
cancellation after a command created its start marker. That marker survives
cancellation; its delayed output does not appear. Each release was followed by
`scripts.inspect_remote` for that workspace: no mount, directory, lease or
container remained. Original fixture files on Fedora were retained.

The local GUI client token was synchronized with the existing Ubuntu client
token in the ignored `.env` (0600). No token or API key is included here. The
GUI procedure in [the presentation guide](../../cp2-defense.md) uses a small
port-extraction example; the automated rehearsal uses literal version strings
to verify the same read/write and local-edit path without an extraction checker.
