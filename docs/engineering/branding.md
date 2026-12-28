# ZNERTIA branding source

ZNERTIA's visual identity is a large typographic wordmark, not a conventional
logo. The canonical lettering is **chunky bitmap lettering spelling `ZNERTIA`**
on a black background, off-white lettering, layered shadow outlines with a
subtle offset 3D effect, retro-computing title-screen aesthetic.

The ZNERTIA name and wordmark are project branding; see the
[branding and trademark policy](../../TRADEMARK.md). The assets in this
directory are ZNERTIA project assets, not upstream third-party works.

## Assets

| Path | What it is |
| --- | --- |
| `znertia-wordmark.txt` | Canonical terminal wordmark. **Exact** reference representation used verbatim by the installer (Unicode block + shadow glyphs). |
| `znertia-wordmark.ascii.txt` | Pure-ASCII fallback for terminals/locales that cannot render the Unicode block glyphs. |
| `znertia-wordmark.svg` | Scalable vector wordmark. Same canonical grid; black background; off-white; dimmer shadow layer. |
| `znertia-wordmark.png` | Graphical wordmark for Plymouth. Same lettering, proportions, and identity; black background; off-white; dimmer shadow layer. 1044x180, 8-bit RGB. |
| `tools/render_wordmark.py` | Stdlib-only generator that re-renders `znertia-wordmark.txt` to `znertia-wordmark.png`. No third-party font or imaging library; no unrelated-font typesetting. |
| `plymouth/znertia/` | `znertia` Plymouth theme source (`.plymouth` + `.script` + images). |

## Regenerating the PNG

```sh
python3 src/branding/tools/render_wordmark.py
```

The SVG variant is regenerated with `render_wordmark_svg()`.

## Plymouth theme

Theme `znertia`. Black background, centered wordmark, one minimal loading
indicator, no unnecessary animation, clean transition to graphical login. The
installer deploys `plymouth/znertia/` to `/usr/share/plymouth/themes/znertia`
and selects it. See `installer/lib/plymouth.py`.
