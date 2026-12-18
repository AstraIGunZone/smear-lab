# Smear Lab

Smear fast movement without giving a character a second face. **Graphic Trail** creates editable trailing geometry for a single pose. Your animated mesh supplies the face and leading silhouette. The trail lives on a separate object with its own visibility keys; the source mesh, rig and animation stay intact.

## Watch the effect

Play [Apricot Dash](demo/Apricot-Dash-v1.1.mp4) to see the finch in motion. Open the [Blender scene](demo/Apricot-Dash.blend) from the unpacked source ZIP to step through the same animation yourself. The generated trail is baked into the scene, so you can inspect it without installing the add-on.

![Apricot Dash: the same finch, pose and camera with the Smear Lab effect off and on.](demo/Apricot-Dash-preview.png)

## Install the extension

1. Download **`smear_lab-1.1.0.zip`** and leave it zipped. The **`-source.zip`** contains code, tests and the demo, not an installer.
2. In Blender, open **Edit → Preferences → Get Extensions**. Open the menu in the upper right, choose **Install from Disk**, select the installer ZIP and confirm. If needed, enable **Smear Lab** in Preferences → Add-ons.
3. If you're upgrading from v1.0, use the new installer over the old one. Existing baked smears stay unchanged until you explicitly regenerate or remove them.
4. In the **3D Viewport**, press **N** to open the Sidebar and choose the **Smear Lab** tab. Use **Object Mode**.

## Make a trail

Select one animated mesh. Choose two nearby poses across a fast part of its movement, put the **Smear Frame** between them and leave **Duration** at **1**. Choose **Graphic Trail**. Click **Generate Smear**, then **Preview Frame**. Step one frame forward and back: the original keeps moving while the trail flashes only on the chosen frame.

**Keep a face or logo crisp:** create a vertex group on the source mesh, assign those vertices a weight of **1.0**, then select it under **Pin Group** in the Smear Lab panel before you generate. Leave the trailing surfaces unassigned, or use lower weights at the border for a softer transition. **Protect Small Islands** is useful for small, disconnected pieces; it cannot recognize facial features painted onto a continuous surface. The [artist guide](docs/artist-guide.md) shows both options.

**Want the old effect?** Choose **Classic Snapshot** for the full-mesh stretch used in v1.0. Existing baked meshes aren't rewritten when you install the update.

The manifest targets **Blender 4.2 or newer**; this release was tested with **4.3.2**. Generation is local and doesn't need an account, network or external packages.

[Controls and troubleshooting](docs/artist-guide.md) · [Verification results](docs/release-verification.md) · [Build or contribute](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [GPL-3.0-or-later](LICENSE)
