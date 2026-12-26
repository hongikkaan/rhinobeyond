# RhinoBeyond drawing pilot

Ten models have plan/front/right silhouettes at 1:50 and 1:100. Open `index.html` for the gallery. Each package contains scaled SVG, full-size millimetre DXF, available A3 sheets, and `drawing.json` with generation evidence and output hashes.

The geometry is derived from the Almond generated asset library (CC BY 4.0).
Attribute **Almond generated asset library**, https://github.com/liangjunglj-cpu/almond-mcp.
No third-party reference drawing files are bundled. `sources.json` contains research candidates; it does not claim they were used to generate these models.

Silhouettes are appropriate for layout and entourage. They do not show inferred construction layers, hidden edges or sections. Front orientation requires review.
Print individual A3 SVGs at actual size and check the 50 mm calibration line.

Call the `asset_00-search_list` tool with `asset_id` to get the stored manifest, package path, and plan SVG resource URI. The `rhinobeyond://assets/{asset_id}/sources` resource returns recorded model sources.
