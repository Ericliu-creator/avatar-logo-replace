# v0.2 regression checks

No external data, company logo, or real person is used in these fixtures.

Requirements: project's base and tracking requirements, FFmpeg (libx264 and AAC).
Run from the project root with a **new** output directory:

```sh
python qa/regress.py avatar_logo.py /tmp/avatar-logo-regression
```

The command generates the sources, renders through the normal CLI, and saves
measurements and CLI diagnostics in `regression.json`. Outputs are not
overwritten. To generate fixture sources without running the tool, use
`python qa/fixture.py /tmp/avatar-logo-fixtures`.

The 60-frame source uses an analytic, non-linear shoulder-surface
translation/rotation/scale trajectory. Start and end transforms are identical.
The JSON contains truth only for assertion; the normal tracked run receives two
anchor frames, not an oracle track. Tests assert corner error against those
analytical coordinates, localized compositing after H.264 compression, AAC
payload identity, and that a user-marked hand remains in front. A separate test
completely blocks the region and checks an explicit hidden interval and
re-anchor on reveal. There are also textureless and scene-cut fail-closed cases.

The hand-overpaint counterfactual has analytically accurate positions for
every frame (no deliberate drift), but disables the foreground mask. This
separates the effect of masking from tracking. Reported errors apply only to
these synthetic fixtures, not to arbitrary generated videos.

