# mailctl-tui

A terminal UI for mailctl. It starts the `mailctl-api` command and drives
mailctl through it, so it shows only what mailctl's API returns. Why it is
built this way is [ADR 0009](../../adr/0009-python-textual-tui-as-a-separate-package.md).

With it you can read, search, move, delete, mark and flag mail, write and
reply to mail, change your folders, and add, change, order, switch off, remove
and apply filters. [docs/TUI.md](../../docs/TUI.md) is the guide to using it.
The shortest way to a new filter:

1. **Read** a message like the ones you want filtered, by choosing it in
   Mail. Opening it marks it read; `U` marks it unread again.
2. **Add a filter like it** (`a`). mailctl fills in what identifies the
   message, its mailing list or else its sender, and you choose what the
   filter does. Only the options your mail host supports are on the form.
3. **See what would change** (`Ctrl+S`): the change to the filter set, any
   filter that would stop the new one from running, and the folder it would
   create.
4. **Save it** (`y`), or go back (`Escape`). Saving backs the filter set up
   first and shows where the copy went.
5. **Go on to mail already here** (`Enter`), or finish (`Escape`). A
   filter alone acts only on new mail.

An alert from the mail server is shown as it arrives, whichever screen
is up, and Account lists them all. Account also checks the connection,
tests what each server offers, and sets when opening a message marks it
read. Where mailctl has no password configured, the TUI asks for it in a
masked field and hands it to mailctl; it keeps no copy. A password command
(`password_cmd`) cannot ask on the terminal under the TUI. Any wait shows
what it is doing and its seconds, and Escape stops it. While a message or a
reply is being sent, Escape only tries to stop it, and the screen stays until
the answer comes. If mailctl stops, `Ctrl+R` on the screen saying so starts it
again.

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

## Keys

While you type in a field, letters, digits and signs are text; the other
keys still work. The arrows, `PgUp` and `PgDn` move through any list or
text, and `Tab` goes to the next part of the screen. A key your mail host
does not support is not offered.

### On every screen

| Key | Does |
|-----|------|
| `1`, `2`, `3` | Goes to Mail, Filters or Account |
| `?` | Lists the screen's keys and these ones |
| `Ctrl+P` | Lists what can be done here, searchable |
| `F10`, `F9` | Opens the menus |
| `Alt+O` | Opens the Folder menu |
| `Alt+M` | Opens the Message menu |
| `Alt+S` | Opens the Search menu |
| `Alt+F` | Opens the Filter menu |
| `Alt+V` | Opens the View menu |
| `Alt+G` | Opens the Go menu |
| `Alt+H` | Opens the Help menu |
| `q` | Quits |
| `Ctrl+Q`, `Ctrl+C` | Quits, from a field, a popup or a wait too |

### Mail

| Key | Does |
|-----|------|
| `c` | Writes a new message, from anywhere in Mail |
| `r` | Replies to the message, from the list or the message |
| `R` | Replies to everyone on the message |
| `A` | Replies from the address the message was sent to, where that is not your mailbox's own |
| `a` | Adds a filter for mail like this message |
| `u` | Shows the message's raw source, or leaves it |
| `U` | Marks the message unread, or read; during the delay before it is marked read, keeps it unread |
| `f` | Flags the message, or unflags it |
| `m` | Moves the message to the folder you choose |
| `M` | Moves every message listed, or every one that matches; asks first |
| `Delete` | Moves the message to the trash folder; asks first where it would be gone for good |
| `D`, `Shift+Delete` | Deletes the message for good; asks first |
| `X` | Deletes every message listed, or every one that matches; asks first |
| `/` | Opens the search form |
| `n` | Runs the last search again, keeping your place |
| `Ctrl+R` | Reads the folders and the list again, keeping your place |
| `t` | Shows or hides the folder tree |
| `>`, `<`, `=` | Makes the folder column wider, narrower, or its usual width |
| `v` | Puts the message beside the list, or under it |
| `Escape` | Stops a wait; goes from the message to the list; from the list or the tree, leaves a search |

### Mail, in the folder tree

| Key | Does |
|-----|------|
| `Enter` | Lists the folder's messages; on a folder that holds only folders, shows or hides them |
| `Space` | Shows or hides the folders inside it |
| `+`, `-` | Shows the folders inside it; hides them |
| `Right`, `l` | Shows the folders inside it, or goes into it |
| `Left`, `h` | Hides the folders inside it, or goes up to the one it is in |
| `j`, `k` | Goes down or up a row |
| `g`, `G` | Goes to the first or the last folder |
| `N` | Makes a folder; asks first |
| `e` | Renames the folder, or moves it under another; asks first |
| `w` | Hides the folder in webmail, or shows it there again |

The keys that act on messages, `m`, `M`, `Delete`, `D`, `X`, `U` and `f`, do
nothing here; `Tab` goes to the list, where they work.

### Mail, in the message list

| Key | Does |
|-----|------|
| `Enter` | Opens the message |
| `j`, `k` | Goes down or up a row |
| `g`, `G`, `Home`, `End` | Goes to the first or the last message listed |
| `Left`, `Right` | Goes to the message before or after |
| `h` | Shows every header of the message, or the short list again |

On the last message, `Down`, `j`, `PgDn`, `End`, `G` and `Right` list more.
In a search, the first `Escape` just after more are listed says so and
stays; a second leaves the search.

### Mail, in the drafts folder

In the list or the message, these keys do this instead of what they do
elsewhere:

| Key | Does |
|-----|------|
| `e` | Opens the draft, to go on writing it |
| `D`, `Shift+Delete` | Deletes the draft for good; asks first |
| `r`, `R`, `A` | Do nothing on a draft; `e` opens it |

### Mail, in the message

| Key | Does |
|-----|------|
| `j`, `k` | Goes down or up a line |
| `g`, `G` | Goes to the top or the bottom |
| `Left`, `Right` | Opens the message before or after; `Right` on the last one lists more |
| `h` | Shows every header of the message, or the short list again |

### The form of a new message or a reply

A draft opens in the same form.

| Key | Does |
|-----|------|
| `Ctrl+S` | Shows the whole message or reply, to check before it is sent |
| `Ctrl+D` | Saves it as a draft, in your drafts folder |
| `Ctrl+E` | Opens the text in your own editor, the one `$VISUAL` or `$EDITOR` names |
| `F7` | Selects all the text; Backspace then clears it, the quoted original too |
| `Tab`, `Shift+Tab` | Goes to the next or the previous part |
| `Enter` | In To, Cc or Subject, goes to the next part; in the text, starts a new line |
| `Escape` | Stops a wait; leaves the form, and asks first if you wrote anything |

### Checking a message or a reply, and after sending it

| When | Key | Does |
|------|-----|------|
| Before it is sent | `y` | Sends it, once nothing was typed for a second |
| Before it is sent | `Y` | The same, when an earlier try may have been sent; it waits for that second too |
| Before it is sent | `Escape` | Goes back to the form, sending nothing |
| While it is being sent | `Escape` | Tries to stop it |
| Not sent | `p` | Opens the review again, to check it and send it |
| Not sent | `f` | Goes to the address that was refused |
| Not sent | `c` | Checks the connection, where that failed |
| Not sent, or may have been sent | `Enter`, `Escape` | Goes back to the form |
| Sent | `Enter`, `Escape` | Goes back to Mail |

### Filters

| Key | Does |
|-----|------|
| `a` | Adds a filter |
| `e` | Changes the filter |
| `t` | Turns the filter off, or on again; asks first |
| `m` | Moves the filter in the order; asks first |
| `x` | Applies the filter to mail already here; asks first |
| `u` | Shows the filter's raw source, or leaves it |
| `!` | Goes to the next broken filter |
| `Delete` | Removes the filter; asks first |
| `Ctrl+R` | Reads the filters again, keeping your place |
| `+`, `-`, `=` | Makes the list taller, shorter, or its usual height |
| `Escape` | Stops a wait; goes from the filter to the list |

### Filters, in the list

| Key | Does |
|-----|------|
| `Enter` | Goes into the filter shown below |
| `j`, `k` | Goes down or up a row |
| `g`, `G`, `Home`, `End` | Goes to the first or the last filter |
| `Left`, `Right` | Goes to the filter before or after |

### Filters, in the filter

| Key | Does |
|-----|------|
| `j`, `k` | Goes down or up a line |
| `g`, `G` | Goes to the top or the bottom |
| `Left`, `Right` | Goes to the filter before or after |

### The filter form

| Key | Does |
|-----|------|
| `Ctrl+S`, `Enter` | Shows what would change |
| `Ctrl+N` | Adds a match |
| `Ctrl+Y` | Removes the match you are in |
| `Ctrl+O` | Puts the form back as it was; asks first |
| `Escape` | Stops a wait; leaves the form, and what you typed is gone |

### Checking a filter before it is saved

| Key | Does |
|-----|------|
| `y` | Saves the filter, unless it deletes mail for good |
| `Y` | Saves a filter that deletes mail for good |
| `Enter` | Saves it as `y` does, but only with nothing to check first; once saved, goes on to mail already here; after a save that was refused, goes back to the form |
| `v` | Shows or hides the change line by line |
| `Escape` | Stops a wait; goes back to the form, saving nothing; once saved, finishes |

### Applying a filter to mail already here

| Key | Does |
|-----|------|
| `y` | Carries out the plan |
| `Y` | Deletes the mail for good, once its count is typed |
| `l` | Raises the limit for this run |
| `p` | Makes a fresh plan |
| `Escape` | Stops a wait; goes back |

### The search form

| Key | Does |
|-----|------|
| `Ctrl+S`, `Enter` | Searches |
| `Ctrl+L` | Clears the search and lists the folder |
| `Ctrl+N` | Adds a match |
| `Ctrl+Y` | Removes the match you are in |
| `Escape` | Closes the form |

### Account

| Key | Does |
|-----|------|
| `c` | Checks the connection, and shows the settings in use |
| `t` | Tests what each server offers mailctl |
| `Escape` | In the box for the seconds, puts back the number in use |

### Popups and menus

`Escape` closes each of these, but for the "mailctl stopped" screen.

| Popup | Key | Does |
|-------|-----|------|
| Move to folder, Move all listed | `Enter` | Chooses the folder; for one message, moves it there |
| The question before moving all listed | `y` | Moves them |
| The question before moving all listed | `n` | Closes it, moving nothing |
| The question before a delete | `y` | Moves the mail to the trash folder |
| The question before a delete | `Y` | Deletes the mail for good |
| The question before a delete | `n` | Closes it, deleting nothing |
| New folder, Rename folder | `Enter` | Shows what would change |
| The question before a folder changes | `y` | Changes it |
| New subfolder, on the filter form | `Enter` | Uses this folder |
| The question about a name the mail server uses for a folder of its own | `y` | Creates it anyway |
| Move filter | `Up`, `k` | Carries the filter up |
| Move filter | `Down`, `j` | Carries the filter down |
| Move filter | `Home`, `g` | Carries it to the first place |
| Move filter | `End`, `G` | Carries it to the last place |
| Move filter | `Enter` | Shows what the new place would change |
| The question before a filter changes | `y` | Changes it |
| Reset the form | `y` | Puts the form back as it was |
| Keep this message, Keep this reply | `s` | Saves it as a draft |
| Keep this message, Keep this reply | `d` | Discards it |
| Keep this message, Keep this reply | `Enter`, `n` | Goes on writing |
| Delete the draft too | `k` | Keeps the saved draft, without the last changes |
| Delete the draft too, Delete this draft | `Y` | Deletes the draft for good |
| Delete the draft too, Delete this draft | `Enter`, `n` | Closes it, deleting nothing |
| Save without this | `y` | Saves the draft without what mailctl can't keep |
| Save without this | `Enter`, `n` | Goes on writing, saving nothing |
| Quitting with something written | `s` | Saves it as a draft, then quits |
| Quitting with something written | `d` | Quits without saving |
| Quitting while a message or a reply is being sent | `y` | Quits |
| Use the empty text | `y` | Empties the text, as your editor left it |
| Over the limit | `l` | Raises the limit for this run |
| Save settings to file | `y` | Saves them, as `Enter` does |
| Check the connection, Test the servers | `Ctrl+R` | Runs it again |
| An error from a server that did not answer | `c` | Checks the connection |
| The key list | `?`, `q` | Closes it |
| A menu | `Up`, `Down` | Goes to the entry above or below |
| A menu | `Left`, `Right` | Goes to the menu beside it |
| A menu | `Enter` | Chooses the entry |
| mailctl stopped | `Ctrl+R` | Starts mailctl again |

A question about what you wrote takes no key for its first half second, so
that a letter typed right after `Escape` answers nothing. "Save without this",
and the question that a plain `q` opens, take none but `Escape` until you have
typed nothing for a second.

An error, a check, About, and the question before a folder changes also
scroll with `Up`, `Down`, `PgUp`, `PgDn`, `Home` and `End`.

A key that cannot be used yet is marked `(not now)` in `?` and the menus;
pressing it says why.

## Test

```sh
make testtui
```

That type-checks the package and runs its tests, which need mailctl
installed in the same `.venv`: one test drives the real API.

## Settings still to come

Each value in the source that may become a setting is marked where it sits,
with a proposed name and a first guess of simple or advanced. To list them,
run this in a checkout of mailctl:

```sh
git grep -n 'TODO: #601 - ' -- clients/tui/src
```

[#727](https://github.com/harleypig/mailctl/issues/727) tracks the work.
