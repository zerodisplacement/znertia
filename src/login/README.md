# Login (greetd + cage + gtkgreet)

The graphical login runs `greetd` on the Plymouth VT, with `cage` as the kiosk
compositor and `gtkgreet` as the only client. The ZNERTIA look (ANSI Shadow
wordmark, monochrome outlined boxes, pure black canvas) is plain GTK3 CSS:
`src/theme-system/templates/greetd/gtkgreet.css.template` rendered by the
theme engine, plus the wordmark and arrow assets in `src/branding/`.

## One-form patch

Stock `gtkgreet` asks for the username on one screen and the password on the
next. `gtkgreet-onestep.patch` adds a password entry to the initial screen and
hands its value to the first PAM secret prompt automatically, so both fields
and the Log in button appear together.

Build it against the Debian `gtkgreet` sources (version 0.8):

```sh
git clone https://git.sr.ht/~kennylevinsen/gtkgreet
cd gtkgreet
git apply /path/to/gtkgreet-onestep.patch
meson setup build -Dman-pages=disabled
ninja -C build
install -m 0755 build/gtkgreet/gtkgreet /usr/local/bin/gtkgreet-znertia
```

Then point greetd at `/usr/local/bin/gtkgreet-znertia` instead of
`/usr/bin/gtkgreet` in `/etc/greetd/config.toml`.
