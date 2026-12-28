# Login (greetd + cage + gtkgreet)

The graphical login runs `greetd` on the Plymouth VT, with `cage` as the kiosk
compositor and `gtkgreet` as the only client. The ZNERTIA look (ANSI Shadow
wordmark, transparent sharp-cornered fields, plain monochrome text) is GTK3 CSS:
`src/theme-system/templates/greetd/gtkgreet.css.template` rendered by the
theme engine, plus the wordmark and arrow assets in `src/branding/`.

## One-form patch

Stock `gtkgreet` asks for the username on one screen and rebuilds the window
into a separate password prompt on the next. `gtkgreet-onestep.patch` changes
the flow so the form is stable and single-screen:

- The initial form shows the Username and Password boxes plus the Log in
  button together, all the same width. The boxes have persistent placeholders,
  a user icon, a padlock icon, and sharp corners; transparent backgrounds let
  the login backdrop show through. The fixed `--command` hides the session
  selector entirely so no session-command popup can appear over the password
  field.
- Enter in the username box moves focus to the password box instead of
  submitting an empty password; Log in / Enter with an empty box focuses that
  box rather than entering a broken auth flow.
- Submitting sends `create_session`, and the password is handed to PAM's first
  secret prompt silently. The form is never destroyed or rebuilt, so the boxes
  do not move or flicker while authenticating.
- A rejected password stays on the same form: the password box is cleared,
  focused, and its placeholder explains the error. Retrying either re-answers
  the same PAM session (if greetd re-prompts) or starts a fresh session (after
  an auth error + `cancel_session`), depending on what greetd reports.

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
`/usr/bin/gtkgreet` in `/etc/greetd/config.toml`:

```toml
[default_session]
command = "/usr/bin/cage -d -s -- /usr/local/bin/gtkgreet-znertia --command /usr/local/bin/znertia-session --style /etc/greetd/znertia-greeter.css"
user = "_greetd"
```

`/usr/local/bin/znertia-session` is a tiny generated wrapper that execs
`/usr/bin/start-hyprland` with stdout/stderr redirected to `/dev/null`, so
Hyprland's startup banner and log lines do not flash on tty1 before the
compositor takes over. The installer writes and backs up this wrapper together
with the rest of the greetd configuration.
