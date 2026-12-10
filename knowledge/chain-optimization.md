# End-to-end chain: optimisation backlog

The current pipeline mostly copies how people do the work (read PDF → BOM → 2D part drawings → routing → MES). These notes collect places where the chain could be redesigned once the human-style flow runs in production. Status tags: `[idea]`, `[trial]`, `[applied]`.

- `[applied]` **Geometry from the 3D model only.** Views are HLR projections of the solid, and dimensions come from its topology (cylinders give holes and bends). The 2D cutting file is checked against the 3D, never the other way round.
- `[applied]` **Automated review gate.** Script checks (drawcheck), automatic text relaxing, and agent visual review against a checklist built from every engineer comment. People get only the residual list.
- `[idea]` **Single source model.** BOM, cutting list, routing, weld list, MES tasks and drawings should all be views of one part/feature model. Today they are separate exports that have to be kept in sync.
- `[idea]` **Process intent in the model.** Bend sequence, weld seams, split seams and machining after welding should be attributes of features, so drawings, routings and checks are derived instead of hand-written rules.
- `[idea]` **Unfold from 3D.** Generate the flat pattern from the solid with the factory K-factor and compare it with the historical cutting DXF. Today the history DXF is the source and 3D only checks it.
- `[idea]` **Feedback → rule → regression test.** Every production or engineer issue should become a rule plus a test case that runs on all projects automatically.
- `[idea]` **Per-factory profiles.** Drawing conventions (view layout, angle style, title block, tolerances) should be data per factory, so a new factory type means a new profile, not code changes.
