# TNS Help Desk video

The short project overview video was created locally with the `brag` workflow and Hyperframes.

- `brag.mp4` — 24-second H.264/AAC video, 1280×720, 24 fps.
- `brag.jpg` — selected cover frame, also baked into the MP4 opening.
- `brag-plan.md` — concept and scene-by-scene storyboard.
- `composition-brief.md` — rendering brief.
- `composition/` — editable Hyperframes composition and its original generated audio bed.
- `share-copy.txt` — suggested caption.

The example ticket and reporting bars are fictional/illustrative. SLA timing is labeled provisional. No real employee information is included.

To re-render from this folder, install Node.js 22+ and FFmpeg, then run from `composition/`:

```powershell
npm run check
npm run render
```

Hyperframes is pinned in `composition/package.json`.
