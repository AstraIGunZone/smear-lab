# Contributing to Smear Lab

A tiny scene is usually more useful than an entire production file. For a bug, give the exact Blender version, the selected profile, the two pose frames, smear frame, duration, strength, and whether you used a pin group or automatic detail protection. Say whether the problem first appears while generating, editing, scrubbing or rendering. Include the exact message if Blender shows one. If possible, reproduce it with a new file containing one mesh. Don't share private artwork to demonstrate a bug.

## Working on the extension

The add-on lives under `extension/`. Build and install the packaged ZIP when checking a change. Importing a script in the Python Console isn't a test of what an artist installs.

Use Python **3.11+** to run the release script. From the source root, run the geometry tests, then the integration tests in a fresh, disposable Blender process. Finally, build and validate the installer:

```sh
python3 -m unittest discover -s tests -p test_smear_math.py
blender -b -t 2 --factory-startup --disable-autoexec --python-exit-code 1 --python tests/test_blender.py
python3 scripts/release.py
blender --command extension validate dist/smear_lab-1.1.0.zip
```

If Blender is not on your PATH, use its full executable path in the test and validation commands, and set the `BLENDER_BIN` environment variable to that path for the release script. On Windows, `py -3` can replace `python3`. See the [release checklist](docs/release-checklist.md) for what to verify before distributing a change.

The release script uses isolated temporary Blender preferences and no network: it builds the installable extension with Blender's native tooling, installs it, restarts Blender, generates a pinned trail through the installed operator, removes the extension and restarts to verify removal. It rejects mismatched runtime files between the two ZIPs. Use `--source-only` when you only need an archive of the source.

### Check the bundled scene

With the release ZIP installed and enabled (prefer a disposable Blender profile), run:

```sh
blender -b --offline-mode --disable-autoexec -t 2 demo/Apricot-Dash.blend --python-exit-code 1 --python tests/verify_demo.py
```

The check opens the shipped scene, regenerates the trail through the installed add-on and compares the result with the baked mesh. It also renders flat material IDs to check that protecting an eye doesn't leave a duplicate surface. The verification does not save over the example.

To rebuild the example and its preview, run these from a **copy** of the unpacked source. The Blender scene itself needs no external art. The playback and poster builder additionally use Pillow and FFmpeg; these are not required to use the extension.

```sh
blender -b --factory-startup --disable-autoexec -t 4 --python-exit-code 1 --python demo/build_demo.py -- --output demo
blender -b --disable-autoexec -t 4 demo/Apricot-Dash.blend --python-exit-code 1 --python demo/render_playback.py -- --output demo/.frames
python3 demo/make_preview.py --plates demo/.frames --output demo/Apricot-Dash-preview.png --mp4 demo/Apricot-Dash-v1.1.mp4
```

The movie compares identical cameras on the same frame. It includes both real-time playback and a labeled slow replay. The off pass excludes the generated collection; the on pass leaves the scene's keyed visibility intact.

## Keep these guarantees

- Never edit the source object's mesh, rig or animation to create an effect.
- If poses cannot be matched, stop with a useful message. Don't silently pair unrelated vertices.
- A one-frame smear is invisible on both adjacent frames, in the viewport and in renders.
- Cleanup identifies generated output by its tag, not by guessing from a mesh or collection's display name.
- Generating an effect should not require a service, a download or a user account.

Use only assets that you made or are licensed to redistribute. Explain how another contributor can recreate the result. Runtime code and changes to it use the license in [LICENSE](LICENSE).
