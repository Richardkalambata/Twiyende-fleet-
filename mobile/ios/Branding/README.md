# Approved native 1024 app icons

Use TwendeRider.svg and TwendeFleet.svg as the production masters. Both contain
only vector paths and solid backgrounds on an exact 1024×1024 canvas. There
are no embedded raster images, filters, gradients or font dependencies.

The t outline is the unchanged first path from public/images/twende-d.svg
(Git blob 0e05f2b0af5362b616b16b00c9dbebb1f88fedb8). The placement matrix
(5.84 0 0 5.84 240 216) was reconstructed against the approved original app
icon to preserve its silhouette and placement at native 1024 coordinates.
The Fleet lettering is a clean vector reconstruction of the approved lettering.

## Export without raster resizing

From mobile/ios/Branding, using Inkscape 1.4:

```bash
inkscape TwendeRider.svg --export-area-page --export-width=1024 --export-height=1024 --export-png-color-mode=RGB_8 --export-png-use-dithering=false --export-png-compression=9 --export-filename=../Twende/Rider/Assets.xcassets/AppIcon.appiconset/AppIcon-1024.png
inkscape TwendeFleet.svg --export-area-page --export-width=1024 --export-height=1024 --export-png-color-mode=RGB_8 --export-png-use-dithering=false --export-png-compression=9 --export-filename=../Twende/Fleet/Assets.xcassets/AppIcon.appiconset/AppIcon-1024.png
```

PNG compression is lossless. Do not apply a bitmap resize, stretch, smoothing
filter, JPEG conversion or dithering after export. The rendering canvas and
output are both exactly 1024×1024. Normal edge antialiasing preserves smooth
curves; shape interiors and backgrounds use exact solid colours.

Before replacing an approved PNG, check its actual dimensions, opacity and
full-size appearance. Preserve the entire rounded t base and the white FLEET
label. Copy the resulting bytes unchanged into the target asset paths.
