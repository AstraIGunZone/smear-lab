# Smear Lab

Make editable one-frame smears in Blender. Stretch the motion, not the face.

**[Download the Blender add-on](https://github.com/AstraIGunZone/smear-lab/releases/download/v1.1.0/smear_lab-1.1.0.zip)** · [Watch the real Blender playback](https://github.com/AstraIGunZone/smear-lab/releases/download/v1.1.0/Smear.Lab.1.1.-.Blender.Playback.mp4) · [Get the full source and editable demo](https://github.com/AstraIGunZone/smear-lab/releases/download/v1.1.0/smear-lab-1.1.0-source.zip)

![Same pose and camera: the original Apricot finch above and a longer tail with an unchanged face below.](Apricot-Dash-preview.png)

## Install and try it

1. Leave the installer ZIP zipped. In Blender, go to **Edit → Preferences → Get Extensions → ⋯ → Install from Disk** and select it.
2. Select an animated mesh in Object Mode. Press **N** and open **Smear Lab**.
3. Set two nearby pose frames, pick a smear frame between them, and click **Generate Smear**. Step through the neighboring frames to see the effect.

The default **Graphic Trail** creates separate editable trailing geometry. It doesn't rewrite the source animation. To protect a face or logo, put those vertices in a weighted group and select it under **Pin Group**. **Classic Snapshot** keeps the original whole-shape mode.

The add-on targets Blender 4.2 or newer. Release verification used Blender 4.3.2: 28 geometry tests and 21 Blender integration tests passed. No account, network access, or external packages are required.

[Extension source](extension/) · [Full source, tests, guide and demo files](https://github.com/AstraIGunZone/smear-lab/releases/tag/v1.1.0) · [Report an issue](https://github.com/AstraIGunZone/smear-lab/issues) · [GPL-3.0-or-later license](LICENSE)

If you try it, share the Blender version, your result, and the step you got stuck on. Firsthand feedback is especially welcome.