---
status: FIELD-NOTES
curated: 2026-12-10
---
# Production playbook: lessons from building real models

These are working notes from building three characters with this toolchain: an orc bust (accepted
by its owner at version 0.57), a squid idol (the Coral Idol example, accepted at revision 44) and
a school-uniform character still in progress. They are lessons that held up under human review, not
rules proven for every art style. Where a number appears, it was measured on those models or on
Live2D's free sample models, and it is a starting point to check against your own art.

One rule sits above the rest: **a person's eyes decide.** A passing export, a finite-geometry check
or a good-looking still does not mean the model moves well. Label what each piece of evidence is
(source-only, Core render, SDK render, live tracking) and never report a file check as approval.

## 1. Split the art into complete parts

Split every character the way Live2D's Hiyori sample is split: face skin (including the skin under
the bangs), face outline, cheeks, eyes, brows, nose, mouth, ears, front hair, left and right side
hair, back hair, accessories. Paint each part whole, including the areas other parts normally hide,
and give each its own deformer under the head.

Do not cut one flat portrait into interlocking slices. Slices tear as soon as hair moves
independently of the face, and every later fix becomes a repaint.

- Generate layers as edits of the approved whole-canvas picture, with the same framing and
  transparent space. Removing the head must not make the image model zoom the body into the gap.
- If a flattened design is already approved, keep its visible pixels as the real alpha layers and
  generate new art only for hidden areas. Check that the assembled parts reproduce the approved
  picture, and pack textures without resampling.
- Shared colour does not tell you which part owns a pixel. A coral tie can match coral hair. Decide
  ownership by looking at the whole source and the whole layer, outlines included.
- Closed-eye skin fills must sample skin only. Inpainting across an unsegmented hair edge puts hair
  colour into the eyelid.
- A full iris includes its dark outer ring. Colour thresholds tend to give that ring to the eyelid.
- Complete hidden sleeves, arms and neck before relying on a turn to reveal them. Stretching the
  nearest colour does not reconstruct anatomy.

### Source-separation gate

Most late, expensive fixes on these models were separation defects found only after rigging: skin
pixels on hair, iris pixels in skin, clothing stranded on the neck. Before the first rig, and again
before rigging any part you re-separate:

1. Every movable part is complete, hidden regions are filled, and visible alpha comes from the
   approved source.
2. Each part passes an isolation review at viewer magnification: render it alone, then render the
   model with its neighbours removed, and look for foreign pixels.
3. The assembled neutral pose reproduces the approved source. Record the bounds error and the count
   of changed opaque pixels.
`live2d_check_parts` (or `quality.check_parts` from Python) automates the measurable half of this gate:
it flags slices of one flat picture, hollow parts, painted checkerboards, key-colour fringe, haze,
duplicated content and a reassembly that differs from the approved picture, and writes the comparison
sheet. On a real 29-part character whose rig kept failing it reported zero overlap between parts while
the reassembly matched the source exactly: perfect slices, not complete parts. Since 0.9.1 it also
flags a hair part and a skin part holding the same pixels (skin left on hair, by part name), a part
drawn over another that matches the approved picture better (wrong owner or wrong order), paint
outside a cut-out picture, an iris that leaves its eye white, and a mouth above the eyes. These are
heuristics with first-guess limits: on a 53-part model checked against a picture it was not cut from
they produced findings that only meant "wrong picture". Still review each part by eye. 0.10.0 adds checks for one local patch or hole in the reassembly, a head-shaped hole in the back hair, a notch in the chin, an upper lash taller than its eye and a part the picture does not contain, and lists the checks that could not run.

4. Write the result down next to the source manifest (part list, hashes, reviewed images). Rig only
   after that record exists. A later separation change reopens the gate for that part.

### Asking an image model for one part

Starting points collected from other open tools in December 2026 (Live2D-Parts-Splitter and
lobehub-live2d-studio, both MIT). They were tuned on Google's image model. They have not been tested
with this plugin or with GPT Image yet, so try each on one part before a batch.

- Say what the part is, then say separately what to paint in the hidden area. A template that works
  as a base:

      Isolate a Live2D rigging layer from the supplied character illustration.
      Target part: <what the part is, and what it must not include>
      Keep its original canvas framing, coordinates, scale, silhouette, line art, colors and shading.
      Return only the named part on a full-canvas transparent PNG. Keep the part in its original
      position without centering or cropping it.
      Fill only the hidden regions needed for motion: <what to complete behind other parts>

- Models tend to enlarge and centre a small part. State that it must stay at its off-centre position
  with empty space around it, and check the result with `live2d_check_parts`.
- Say "viewer's left" and "viewer's right". Models mix up the character's own left and right.
- Small parts come back better from a close-up. Crop both eyes together (a wide 16:9 crop, enlarged
  2x), or the face and mouth (a 3:4 crop), generate there, and map the result back to the canvas. Asked
  for "only the face" on the full canvas, a model often returns a canvas-filling oval.
- Before generating back hair, hand the model a reference with the bangs and side hair already painted
  out. Ask for one compact, solid shape from crown to nape with no face-shaped opening.
- Hidden-area wording that helps: the neck "extends far upward behind the chin and downward behind the
  collar"; the eye white "extends slightly past the eyelid rim"; the iris is "the full oval, completed
  behind the upper lashes"; an ear is drawn complete "even if hidden by hair"; side hair has every clip
  removed and "the hair under it repainted".
- Plain, all-ages wording for body parts ("upper leg segment") avoids refusals.
- Start with 4 to 6 large parts. Drift between parts grows with their number.

### Eye and mouth part lists

What the surveyed tools agree on, back to front:

- Eye, minimum: eye white (used as the clipping mask), iris including the part under the lid
  (clipped), highlight (clipped), lower lashes, upper lashes with the lid line, and a closed-eye lash
  curve that takes over near closed. Fuller: pupil, a second highlight, the lid crease, a smiling
  closed eye, brows.
- The eye white must cover the whole iris, or the clip flattens the iris at the lids.
- Mouth, minimum: the closed line, and one open "A" mouth split into cavity (mask), tongue and teeth
  (clipped) and the lip ring; plus a pout. Asking a model for the mouth interior pieces one by one
  fails often; generating one open mouth and splitting it locally is more reliable.
- Before rigging a head turn, it helps to have three target pictures to rig toward rather than rigging
  blind (StandRig's practice): the face at rest and at the largest turn, nod and tilt; the full body;
  and the joints (hair roots, neck, shoulders) at their limits. They are references to compare a
  rendered pose against, not parts. `live2d_plan_head_turn` gives starting numbers only.
- None of those tools has an eyelid-skin part. Cubism sample models close the eye by deforming the
  lid, so whether a model here needs a lid-skin part is still open.

## 2. Define the character before making assets

Record the name, references and rights, silhouette and proportions, style, framing, distinctive
anatomy, expression range and intended controls. Mark which details the person supplied and which
are your assumptions. Ask only for missing essentials.

- Settle the recognisable silhouette first. A reviewer can accept "generic cephalopod traits" while
  the owner sees an octopus instead of a squid. Correct palette and outfit do not fix identity.
- A rejected image carries its geometry into the next generation even when used "for palette only".
  After a rejection, start from the new reference, not from the rejected picture.
- When the person names a concrete reference, inspect that exact image. Drop your earlier
  assumptions about what it contains.
- If a corrective generation fails on the same defect, stop using that method until you have new
  evidence. Rewording the prompt and regenerating does not count.

## 3. Build the head as connected masses

A neutral illustration does not define the hidden volume of the head and neck. Decide what a
moderate turn should look like before tuning any regional strengths.

- Use one shared orientation and depth scheme for skull, skin, muzzle or nose, lip roots and jaw.
  Several regional deformers are normal; they should still describe one solid.
- Rotating a flat frontal sheet narrows and points the jaw. It does not reveal a head. The fix that
  worked on the orc was a smooth supported skull section plus a shallow projecting muzzle, with every
  attachment sampling that same surface. Treat that as a mechanism to adapt, not coefficients to copy.
- Mesh edges should follow the contours that bend: eye corners, lips, the jaw line. More grid
  vertices do not create curvature. A small rounded chin needs denser sampling near its tip.
- Eyes, irises and lids must stay registered through blink, gaze, smile and turns. Carry eyelid
  height and slope into the turn as well as width, or the eyes stay frontal on a turned head.
- The nose bridge stays with the eye sockets; the tip and wings wrap around the face.
- Hard teeth and tusks follow the jaw, not the soft smile deformation. Clip their roots at the lip.
- Ear roots follow the neighbouring skin. Hair and temples follow the skull without sliding seams.
- The neck, collar and shoulders belong to the body. A still body under a turning head can be right.
- Side hair that frames the cheeks travels with the face. On the Hiyori sample those locks move about
  0.86 of the face contour's yaw travel while keeping 0.97 to 1.03 of their width; two other free
  samples measured 0.84 and 0.89. Hair that narrows to 0.65 to 0.7 of its width looks glued on.
- A skin mask may deliberately include overlap under the neck, so it cannot define the chin line.
  Use the authored boundary. If you remove baked outline ink from the skin, supply an outline that
  follows the silhouette, or similar face and neck colours erase the jaw.
- Curves under the chin need the right tangents: vertical where they meet the neck, horizontal at
  the chin. Filling every gap between neck and hair creates a ledge; keep the normal negative space.

## 4. Author the transitions, not only the end poses

- Keep related deformers on the same progression near neutral. A term based on the absolute value of
  the angle creates a visible speed kink as the head passes centre.
- If a shared surface has dense keys near neutral, its attachments must sample those keys too.
- A nested hair cage has to preserve its parent's field at matching lattice coordinates. Sharing the
  parent's parameter keys is not enough: a coarse child re-approximates a nonlinear parent.
- A vertical edit inside a slanted parent warp slides sideways. Apply corrections in the parent's
  frame, inverting its mapping when needed.
- Keep rest and keyed coordinates on the same scale. Canvas-sized rest positions subtracted from
  UV-sized forms lost precision to 32-bit float cancellation on the orc.
- Trace the code path that actually runs. A branch after an early return does not affect the model.
- Check both signs of every axis, the halfway poses, combined nod and roll, and speech and
  expressions at the corners. Check both cheeks: fixing the near side leaves the far side behind.

## 5. Measure first, then fix

Never change a rig on a hunch. Turn each complaint into a number taken from the real Core output or
the real source pixels, find which layer or function owns it, make one bounded change, measure again,
then look at actual renders.

- "Flat" and "locked to the face" are measurable. Track fixed landmarks through the deformed mesh
  (barycentric mapping from the neutral triangle to the posed one). A face whose halves each scale
  uniformly, for example near side 1.15 and far side 0.35, is a hinged plane.
- Track material points, not mesh averages or bounding-box centres. Under nonlinear deformation those
  are different points.
- Find the owner before fixing. Remove layers one at a time in the same camera to see which one
  produces a seam, before repainting anything. A pale blade at the neck can be old skin duplicated
  inside the hair backing.
- Fetch vertex data one pose at a time. Pulling every pose in one browser call used over 7 GB of RAM.
- Limits belong to the character. Do not carry one model's pixel tolerances or angle ranges to
  another as acceptance values.
- Foreshortening legitimately shortens things. A minimum-width test once passed on a candidate the
  owner liked less than the previous one. Equal feature progress, low strain and no inverted
  triangles do not prove an appealing turn.
- Core reporting finite positions does not prove correct composition. Inspect the real SDK viewer
  early: mask passes can ignore the mask source's opacity, and overlapping bounds are not the same
  as visible ownership after compositing.
- Cache review results by texture hashes as well as the MOC hash; textures change appearance too.

## 6. Finish one coherent candidate, then ask for review

- Save a rollback before a corrective batch. After one region is approved, freeze its geometry and
  art separately from regions still rejected.
- Review neutral, halfway and end poses of the whole head after any regional change.
- In the review video, show slow yaw with holds at the ends, then nod, roll, blink, gaze and mouth
  separately, so one motion cannot hide another. Turn breathing and jaw off for turn-only sections.
- Add a close neck camera. Full-body previews hid a neck seam for several rounds.
- Composite each camera inset onto its own solid backing. One inset pasted over another camera once
  showed clothing through transparent pixels as "skin fragments" and caused a needless diagnosis.
- Do not hand over a candidate with known gross proportion faults because a reviewer called it
  acceptable as work in progress. Restore a coherent identity first. A small turn with full-width
  eyes and coordinated mouth, chin and cheek travel comes before a larger angle.
- A person's rejection outranks a numerically stronger candidate.
- Deliver the editable art, rig source and build recipe, editable model, runtime bundle, the checks
  that ran, a labelled video and an honest list of open issues. Save a hash manifest of anything
  accepted (`l2d accepted NAME` then proves those bytes are still in place).
