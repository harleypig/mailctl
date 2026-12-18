# TUI

`mailctl-tui` is a terminal UI for mailctl, and the API's first client. It
starts `mailctl-api` and shows only what the API returns. It is a package
of its own, in `clients/tui/`, so installing mailctl never pulls in its
terminal library; why it is built this way is [ADR 0009][adr9].

It has four sections, named with their number keys on every screen:
**1 Mail**, **2 Filters**, **3 Folders** and **4 Account**. It opens on
Mail, and each section stays where you left it when you go to another.
**Filters** lists the filters in the active filter set, in the order they
run, what each one does, and the ones that cannot fire where they are.
Folders and Account are not built in the TUI yet, and each says which
`mailctl` commands do their work meanwhile. **Mail** finds a message and
makes a filter for mail like it:

* **Search** (`s` goes to the fields) a folder, or your default one when
  the field is left empty, optionally for mail whose From or Subject holds
  some text.
* **Read** a message by choosing it with Enter. It stays unread, and an
  attachment is named, never saved.
* **Add a filter like it** (`a`). mailctl fills the criteria in from the
  message, its List-Id, else its From, as `mail search --like` does, and
  you choose what the filter does. The form offers only what your
  provider declares: where the filter goes, letting later filters see the
  mail, showing a new folder in webmail, and each action.
* **See what would change** (`Ctrl+S`): what the filter matches and does,
  any filter that would keep it from firing, the folder it would create,
  and the diff. `y` saves it, backing the filter set up first and saying
  where; Escape cancels, and nothing is saved. The mail already
  delivered is left alone; `mailctl filter apply` acts on that.

`?` lists every key of the screen you are on, and `Ctrl+P` lists what you
can do there, searchable by its name or by the `mailctl` command that does
the same (`filter list`, say). `Ctrl+R` reads the screen's data again,
Escape goes back a screen, or out of a text field, and `q` quits outside
a text field; `Ctrl+Q` and `Ctrl+C` quit from any screen. A key that
cannot be used yet is shown dimmed, and pressing it says why. While a
message or a filter like it is opening, the status line says so and
Escape stops waiting; going to another section stops it too. The keys on
each screen are in [clients/tui/README.md][tui]. An alert from the mail
server is shown as it arrives on the line under the sections, whichever
screen is up, and kept on the Filters screen; so is a setting still under
mailctl's old name. Where mailctl
has no password configured, the TUI asks for it in a masked field, hands
it to mailctl, and keeps no copy.

```bash
uv tool install .                   # mailctl, for the mailctl-api command
uv tool install ./clients/tui       # the TUI
mailctl-tui
mailctl-tui --env-file ~/.config/mailctl/work.env
```

pipx installs them the same way, from the same copy:

```bash
pipx install .                      # mailctl
pipx install ./clients/tui          # the TUI
```

The TUI runs the `mailctl-api` it finds on `PATH`, so mailctl has to be
installed as well. It takes mailctl's settings from the same places: any
argument it does not know itself is passed on to `mailctl-api`, as
`--env-file` is above. `--api COMMAND` starts another command in place of
`mailctl-api`.

To uninstall the TUI, and mailctl too if you no longer use it:

```bash
uv tool uninstall mailctl-tui       # the TUI
uv tool uninstall mailctl           # mailctl, unless you still use it
```

or, where pipx installed them:

```bash
pipx uninstall mailctl-tui          # the TUI
pipx uninstall mailctl              # mailctl, unless you still use it
```

Your config directory and backups stay where they were; the README's
[Uninstalling][uninstall] says what is left and how to remove it.

Installing it for development, and `make testtui`, which type-checks it
and runs its tests, are in [clients/tui/README.md][tui].

[adr9]: ../adr/0009-python-textual-tui-as-a-separate-package.md
[tui]: ../clients/tui/README.md
[uninstall]: ../README.md#uninstalling
