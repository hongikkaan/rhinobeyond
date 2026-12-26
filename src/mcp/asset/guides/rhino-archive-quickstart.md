# RhinoBeyond workspace for Rhino 8

설치·업데이트는 [AGENTS.md](https://github.com/hongikkaan/rhinobeyond/blob/Refactoring/AGENTS.md#일상-실행과-최초-설치)를 따른다. 등록된 `src/rhp/RhinoBeyondBridge/plugin-runtime`의 RHP와 인접 의존 파일을 사용한다. Rhino에서 **Beyond**로 패널을 연다. CLI가 필요하면 **RhinoTerminal On**을 실행한다.

The panel reads the installed asset libraries through the daily RhinoBeyond Python environment; it does not need an MCP connection. Included source files remain available if that lookup fails. The structural engine and optional AI workflow use the matching Python package (see below).

The archive opens in a dockable **RhinoBeyond** panel inside Rhino. Its background, text, controls and font follow Rhino appearance settings, including theme changes.
Drag the panel tab beside Layers or Properties, or float it on another monitor.
Rhino remembers its docking position. Use the **Open in browser** arrow in the compact header or the **`BeyondLibraryBrowser`** command for the full-size browser view.
The panel has compact search, coloured model cards and full-width object details.
Thumbnails use the models' assigned material colours, not photographic textures.
Source links and download links open in your browser. The archive runs locally while Rhino stays open. Browsing included files needs no Meshy login, AI subscription or Internet connection after installation. Rhino's licence is separate. **Reload** reads the currently registered assets, including new or refreshed 3DMs. A lookup failure appears above the cards while the included sources remain available.

Search registered models and included source files, inspect available drawing packages, and download 3DM, source GLB, SVG and DXF files. Registration and refresh produce one top-view SVG at 1:50 and one full-size millimetre DXF, both named after the registered 3DM. Existing packages can offer elevations, other scales and A3 SVG sheets. Viewports fit drawings to the screen. Import downloaded DXFs into Rhino using millimetres. GLB downloads retain the source files' numeric-mm convention and Y-up coordinates; prepare and register them as 3DMs before placement.

## Place a model

1. Save the finished model as a **3DM** and register it with RhinoBeyond's `asset_04-register` tool. Enter a name, short asset ID, and category. Pick a suggested category or enter a new one. Add tags and a brief description if useful. For another model format, open or import it into Rhino and save it as a 3DM before registration. Click **Reload** in the Rhino panel to see it.
2. Finish other Rhino commands. Click **Verify & place** (or **Place** for a verified record), then pick a point; object snaps and keyboard entry work.
   You can also drag the card into a viewport and release there. Esc cancels; releasing outside a viewport cancels after a short timeout. Measured bounds, when available, provide an orange size preview.
3. The source origin lands at that point, aligned to world axes. Source units are converted to document units without recentering the source geometry.
   Use Rhino Rotate afterwards if needed. Undo removes the placement.

Placement creates a **Linked** block with **Active** layers, so source layers join the document's layers rather than reference layers. Repeated placements share that canonical 3DM definition. Instances carry the asset ID and metadata identified as a snapshot from placement time. Ordinary Rhino blocks remain ordinary blocks.

The catalogue's **unverified** state means it has not checked the current model bytes. **Verify & place** checks the registered source hash before changing the document. A changed source needs `asset_03-refresh tool(asset_id)` first. To edit an asset, edit and save its canonical 3DM, run `asset_03-refresh` tool to renew measurements and drawings, then update its linked definition in Rhino. **Reload** refreshes the panel list. A drawing package may be present without being verified current.

Native placement is available inside the Rhino panel for registered 3DMs.
Legacy GLBs remain downloadable source files and show **3DM conversion required**.

Karamba results come from your own Karamba installation; RhinoBeyond's automated and browser checks do not establish solver correctness.

Each record includes dimensions, an asset ID, source evidence, generation task IDs, declared licence and known evidence gaps. Dimensions describe generated geometry; drawings are silhouettes, not certified construction details.

Community drawing entries can be catalogue-only; the source link identifies the original file.

Saved selections are browser-local. The Rhino archive uses a fresh loopback port when it starts, so saved selections are not guaranteed across Rhino restarts.
The separately installed Python archive uses a stable configurable port.

## Structural Validation

Choose **Structure** from the RhinoBeyond menu, or run **BeyondStructure** (also available as **BeyondKaramba**). The step-by-step guide is the [Structure workspace tutorial](https://github.com/hongikkaan/rhinobeyond/blob/Refactoring/src/mcp/analysis/guides/tutorial.md).

**RhinoBeyond native** checks line models using the registered checkout's editable Python environment. Prepare `src/engine/.venv` with `src/mcp/rebuild_environment.ps1` using the installation procedure linked above. **Karamba3D** adds shell analysis and uses its own installation and licence. Run `BeyondResults` for member, support and load-combination details and CSV export. Follow the tutorial for solver settings, model assumptions and result limits.

## Optional AI/MCP workflow

Use the daily installation's isolated MCP runtime as described in [beyond connection setup](https://github.com/hongikkaan/rhinobeyond/blob/Refactoring/src/runtime/beyond/SPEC.md#codex와-외부-mcp-클라이언트-사용). Open the saved document in Rhino (`RhinoBeyond` advertises it automatically at startup), then select it from the client's connection tools. `BeyondDisconnect` releases that connection without saving or closing Rhino.
The old port-5000 listener and standalone server start/stop commands are removed from this fork. Browsing the archive itself does not require an MCP connection.

## Troubleshooting

- Native engine unavailable or source mismatch: read the reported path and rebuild the Python environment from the registered checkout using the root installation procedure. The panel requires its local editable package and fixed solver launcher.
- Archive folder missing: reinstall the full Yak package; copying only the RHP is insufficient. Keep its dependencies and `archive` directory together.
- Installed library lookup failed: read the message above the cards, check the daily RhinoBeyond Python environment or manifest, then click **Reload**.
- An installed file changed while browsing: click **Reload**. If placement reports a source mismatch, run `asset_03-refresh tool(asset_id)` before placing it.
  A changed bundled file instead requires restoring that release's archive.
- Optional drawing element says unavailable: its community model is not bundled.
- The library browser loses its connection when Rhino quits. Reopen Rhino and run `BeyondLibrary`.
- Models remain available on disk inside the installed package's `archive/files/generated/models` directory; source records are in `archive/evidence`.

Support: <https://github.com/hongikkaan/rhinobeyond/issues>.

Search **organic** for the detailed natural/textile source models. Object details show recorded triangle counts, topology checks and the generated reference image. Preview colours are RhinoBeyond materials; source-image textures are not baked into these geometry editions.

### Preview display mode

The Preview selector defaults to Follow Rhino viewport inside Rhino. Ghosted, Arctic, Shaded and Rendered are approximated in the thumbnails and enlarged 3D preview. Choose Material colours to keep colour previews. Custom/unsupported modes fall back to material colours. Scene lighting and edge settings are not reproduced; placed objects use Rhino’s actual display mode.
