# Plan: one public live2d-rigger project

Decided 2026-12-07 by the owner: this plugin repository is the public project that other people use to
rig Live2D models. The private model workspace keeps only character work in progress; reusable tools
move here. Coral Idol is the published example; the male orc may be published too, art included.

## Done

1. The `l2d` toolkit (build, rebuild-and-compare, acceptance check, Core inspect/domains/render) moved
   here from the workspace. It works on any project folder with `characters/<name>/character.json`;
   paths come from `LIVE2D_PROJECT`, `LIVE2D_VIEWER_DIR`, `LIVE2D_UMAMO_DIR` and `<project>/.l2d/`.
   The workspace keeps a redirect so its commands still work.

2a. (Done 2026-12-10, 0.9.0.) `quality.py` / `live2d_check_parts`: part checks with planted-defect tests.
    From a survey of ten similar tools; candidates still to try, each on a real character first: prompt
    wording for complete parts and hidden areas, close-up crops for eyes and mouth, an eye and mouth
    part checklist, a vision-critic step on the comparison sheet, rotation in registration.

## Next, in order

2. (Done 2026-12-10: `llmwiki/production-playbook.md`.) Still to move: the per-region reference
   studies (eyes and brows, nose, mouth, cheek and chin, ears) once rewritten without private notes.
3. Publish the examples as GitHub Release assets, not in the git tree: Hermes installs clone the
   pinned commit, `CoralIdol.moc3` is 339 MB (183 MB compressed) and GitHub refuses files over
   100 MB. In the tree: a short `examples/README.md` with checksums and the licence.
   - Coral Idol = accepted coral squid v44 (MOC 789105f9..., workspace
     `verification/rebuild46/baseline44`), built with Umamo commit bb482b16. Not the v46 candidate.
   - Orc = accepted v0.57 (MOC 2d80c92d...), small enough (about 15 MB) for a release asset too.
   - Licence: CC0 1.0 (owner, 2026-12-07). The art was generated with OpenAI's GPT Image; say so in
     each README. Packages are built and Core-checked locally (Coral Idol zip with runtime model,
     orc zip with runtime, editable cmo3 and source art). PENDING: owner said 2026-12-07 not to
     upload yet (too big for the current connection); ask again later, do not upload unprompted.
     Coral's editable cmo3 (340 MB) is left out.
   - The catalog description says no sample model is bundled: still true for release assets, but
     mention where the examples are.
4. (ON HOLD, owner 2026-12-10: no bandwidth now; raise it again when the connection is better. Source
   checkout is about 39 MB plus build libraries of unknown size; the 0.6.0 release jar is 144 MB.)
   Umamo: the workspace builds against commit bb482b16 (2026-09-30); the plugin targets the 0.5.0
   release; 0.6.0 came out 2026-12-03. Port the rig sources in a copy, keep bb482b16 as the workspace
   pin until the port is proven. Gate: byte-identical `.moc3`, else Core vertex/render comparison and
   the owner's visual review, labelled unaccepted until then.
5. Workspace migrations, made generic here (2026-12-10): pose regression (`live2d_pose_baseline`, stills
   only), camera views that follow the figure (`view_box` for unnamed drawables), sidecars from data
   (`live2d_write_motion`, `live2d_write_expression`, `live2d_write_physics`, `live2d_adjust_physics`),
   one shared Core session (`corebridge.Session`). Side-by-side review of two builds: `live2d_compare_clips` (standard or rest motion, no captions).
   Not migrated: a custom pose timeline with captions for that comparison; motion clips in the pose
   baseline.
5b. Planners added 2026-12-10 from the similar-tools survey: hair physics now has a writer; head turn
   and blink return numbers only. Turning them into a built rig needs the built-in prototype rig to compile, which it
   does not against the workspace's Umamo checkout (older than 0.4.0); that waits on step 4. The
   head-turn plan moves features inside a still head outline (see VERIFICATION 0.12.0) and needs
   outline and ear motion before it is worth wiring in.
6. Each public push: no Cubism Core or framework files, no Live2D sample files, no home paths or
   email, no VTS scripts or private notes. Re-run `claude plugin validate --strict`,
   `hermes plugins validate`, `../tools/check-plugin-workflows.py`, bump the version, and open a
   catalog pin-bump PR (NousResearch/hermes-agent, `plugin-catalog/live2d-rigger.yaml`) when asked.
