# mailctl-tui

A terminal UI for mailctl. It starts the `mailctl-api` command and drives
mailctl through it, so it shows only what mailctl's API returns. Why it is
built this way is [ADR 0009](../../adr/0009-python-textual-tui-as-a-separate-package.md).

It shows the filters in the active filter set, in the order they run,
what each one does, and the filters that cannot fire where they are. From
there you can search a folder, read a message, and add a filter for mail
like it:

1. **Search** a folder, or leave the folder empty for your default one,
   optionally for messages whose From or Subject holds some text.
2. **Read** a message by choosing it. That marks it read; `U` marks it
   unread again.
3. **Add a filter like it.** mailctl fills in what identifies the message,
   its mailing list or else its sender, and you choose what the filter
   does: the folder to move it to, and whatever else your mail host
   offers. Only the options your host supports are on the form.
4. **See what would change** before anything does: the change to the
   filter set, any filter that would stop the new one from running, and
   the folder it would create.
5. **Save it, or cancel.** Saving backs the filter set up first and shows
   where the copy went. Mail already delivered is left alone; the filter
   acts on new mail.

An alert from the mail server is shown as it arrives, whichever screen
is up, and Account lists them all. Account also checks the connection,
tests what each server offers, and sets when opening a message marks it
read. Where mailctl has no password configured, the TUI asks for it in a
masked field and hands it to mailctl; it keeps no copy. Any wait shows what
it is doing and its seconds, and Escape stops it; if mailctl stops, `Ctrl+R`
on the screen saying so starts it again.

## Install

mailctl first, then the TUI, each from a checkout of this repository:

```sh
uv tool install .
uv tool install ./clients/tui
```

`pipx install .` then `pipx install ./clients/tui` works as well.

Or, for development, into the repository's `.venv` beside mailctl, each
with its dev tools:

```sh
make install
```

## Run

```sh
mailctl-tui
```

It takes the same connection settings as `mailctl`, from the same places:
the config file, the environment, an env file, or options. Any option it
does not know itself is passed on to `mailctl-api`:

```sh
mailctl-tui --env-file ~/.config/mailctl/work.env
```

`--api COMMAND` starts another command in place of `mailctl-api`.

Textual's debugging variables `TEXTUAL`, `TEXTUAL_DEBUG` and `TEXTUAL_LOG` do
nothing here: they make Textual log every key typed, a password included.

| Screen | Key | Does |
|--------|-----|------|
| Any, outside a text field | `1` to `3` | Goes to Mail, Filters or Account |
| Any, outside a text field | `?` | Lists the screen's keys and the global ones |
| Any | `Ctrl+P` | Lists what can be done here, searchable |
| Any | `Escape` | Goes back; leaves a text field; while a request waits, stops it (the footer says "Stop") |
| Any, outside a text field | `q` | Quits |
| Any | `Ctrl+Q`, `Ctrl+C` | Quits, while waiting too |
| Mail | `s` | Goes to the search fields |
| Mail | `Enter` | Searches, or reads the chosen message |
| Mail | `Ctrl+R` | Reads the folders and the list again, keeping your place |
| Mail | `Escape` | From the list or the folders, leaves a search and lists the folder's newest messages |
| Mail, in the list | `Home`, `End` | Goes to the first or the last message listed, as `g` and `G` do |
| Mail, in the list | `Down`, `j`, `PgDn`, `End`, `G` | On the last message listed, lists more |
| Mail, in the list or the message | `Left`, `Right` | Goes to the message before or after; `Right` on the last one lists more |
| Mail, in the list or the message | `h` | Shows every header of the message, with its folder, UID and UIDVALIDITY; again, the short list |
| Mail | `Escape`, just after more are listed | In a search, says the messages are listed and stays in the search; again leaves it |
| Mail | `U` | Switches the message between read and unread; during the countdown before it is marked read, keeps it unread |
| Mail | `f` | Flags the message, or unflags it |
| Mail | `m` | Moves the message to the folder you choose |
| Mail | `M` | Moves every message listed, or every one that matches, to the folder you choose; asks first |
| Mail, in the folder tree | `N` | Makes a folder: you name it, and it shows what that does; asks first |
| Mail, in the folder tree | `e` | Renames the folder, or moves it under another; asks first |
| Mail, in the folder tree | `w` | Hides the folder in webmail, or shows it there again |
| Message | `a` | Adds a filter for mail like this one |
| Add a filter | `Ctrl+S` | Shows what would change |
| What would change | `y` | Saves it |
| What would change | `Enter` | Goes to the filters once saved |
| Filters, in the list | `Home`, `End` | Goes to the first or the last filter, as `g` and `G` do |
| Filters | `t` | Turns the filter off, or on again; asks first |
| Filters | `m` | Moves the filter in the order: Up and Down carry it, Enter shows what would change; asks first |
| Filters | `Delete` | Removes the filter; asks first |
| Filters | `Ctrl+R` | Reads the filters again, keeping your place |
| Account | `c` | Checks the connection, and shows the settings in use |
| Account | `t` | Tests what each server offers mailctl |
| A check or a test | `Ctrl+R` | Runs it again |
| An error from a server that did not answer | `c` | Checks the connection |

A key shown dimmed cannot be used yet; pressing it says why.

## Test

```sh
make testtui
```

That type-checks the package and runs its tests, which need mailctl
installed in the same `.venv`: one test drives the real API.
