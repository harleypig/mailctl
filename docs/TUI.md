# TUI

`mailctl-tui` is a terminal UI for mailctl, and the API's first client. It
starts `mailctl-api` and shows only what the API returns. It is a package
of its own, in `clients/tui/`, so installing mailctl never pulls in its
terminal library; why it is built this way is [ADR 0009][adr9].

It has three sections, each with a number key: **1 Mail**, **2 Filters**
and **3 Account**. It opens on Mail, and each section stays where you left
it when you go to another.
**Filters** lists the filters in the active filter set, in the order they
run, what each one does, and the ones that cannot fire where they are.
In Filters you can also change the highlighted filter:

* **Turn it off or on** (`t`). An off filter keeps its place in the list,
  and new mail goes past it.
* **Move it** (`m`). Up and Down carry it through the list, and Enter
  shows what the new place would change, including any filter that would
  stop running.
* **Remove it** (`Delete`).

Each then asks before it changes anything: at that question, `y` goes
ahead, and Enter or Escape changes nothing. mailctl backs the filters up
before every change. The TUI cannot restore a backup yet; use
`mailctl filterset restore`. If the filters were changed somewhere else in
the meantime, nothing is sent, and the TUI reads them again so you can
check them before you try again.

**Account** says which account mailctl is connected as, and holds:

* **Check the connection** (`c`): whether the mail server and the filter
  server each answered, then every setting in use and where it came from.
  Where one server fails, the other is still tried. The Help menu has the
  check in every section, and an error popup for a server that did not
  answer offers it as `c`.
* **Test the servers** (`t`, and the Help menu): what each server offers
  mailctl, with the details to copy into a problem report. It stops at the
  first problem, so check the connection first.
* **Mark mail read when you open it**: at once, after a delay of 1 to 60
  seconds, or never. A choice is in force at once and kept for next time.
* The mail server's alerts this session.

A check waits for whatever mailctl is already doing, and names it. Escape
stops the check; once it has answered, `Ctrl+R` runs it again. mailctl reads
its settings when it starts, so start the TUI again after changing one.

**Mail** finds a message and makes a filter for mail like it:

* **Search** (`s` goes to the fields) a folder, or your default one when
  the field is left empty, optionally for mail whose From or Subject holds
  some text. Escape in the results leaves the search and lists the
  folder's newest messages.
* **List more messages** by pressing Down on the last one, or any other key
  that goes further down. mailctl lists 20 at a time unless the search says
  otherwise; the new ones arrive below, and you stay on the message you were
  on. Right on the last message does the same, from the list or from the
  message, and so does "List more messages" in the Search menu, from
  anywhere in the list. mailctl cannot tell beforehand whether there are
  more, so the status line says only that Down looks for them. Escape stops
  the listing. `Ctrl+R` and `n` then read the longer list again; opening the
  folder again, or a new search, lists only as many as it asks for.
* **Read** a message by opening it, which marks it read. Enter or a double
  click opens it, as does Tab or a click into the message, or Left and Right
  once you are in it. Moving through the list only shows each message, and
  leaves it unread. `U` switches the message between read and unread. After
  `U` leaves a message unread, opening it does not mark it again until you
  have been on another message. Account sets whether a message is marked at
  once, after a delay, or never. An attachment is named, never saved.
* **See every header** (`h`) of the message, from the list or the message:
  each one whole and as it was sent, where the usual short list shows only
  the ones your settings name. It stays on as you move from message to
  message, and marks nothing read. `h` again brings back the short list and
  the line you were reading. In the folder tree `h` closes a folder instead;
  from there, choose "Every header" in the Message menu. Above the headers
  are the message's folder, UID and UIDVALIDITY, which name this message in
  a `mailctl` command:

  ```sh
  mailctl mail view 26 --folder INBOX.Lists --uidvalidity 1700
  ```

* **Flag** a message (`f`) to come back to it, from the list or the
  message; `f` again unflags it. The list's first column says `u` for
  unread or `r` for read, then `f` if the message is flagged, and an open
  message has a "Flagged" line under its headers. Flagging does not mark a
  message read.
* **Reload** (`Ctrl+R`) reads the folders and the list again and keeps
  your place: the same message stays highlighted, and scrolled as far
  down as you had read. If that message is gone, the highlight goes to
  the nearest one still listed, and the TUI says so. `n` searches again
  and keeps your place the same way. Opening a folder starts at the top,
  even if it is the one you are in.
* **Move** the message to another folder (`m`), or every message listed or
  all that match (`M`). `m` asks only for the folder. `M` asks for the
  folder, then asks once more before anything moves. When more match than
  are listed, `M` counts them and asks which you mean: the ones listed,
  which it starts on, or all of them. A folder's own list offers every
  message in the folder. The arrows and Space choose, `y` moves them, and
  Escape moves nothing. mailctl moves at most 500 messages in one run
  unless you raise that limit, and the TUI says so when your choice is over
  it. Nothing marks which messages arrived in a move, so to undo one, open
  the folder they went to, search for them, and press `M` there. A folder
  with `only folders` beside it can't take mail yet: choose it, and the TUI
  asks whether to create it. `y` creates it, and after `m` moves the message
  too; after `M` the usual question follows. The folders inside it stay as
  they are.
* **Delete** the message (`Delete`), or every message listed (`X`); `X`
  asks first. When more match than are listed, `X` counts them and asks
  which you mean: the ones listed, which it starts on, or all of them. A
  folder's own list offers every message in the folder. The arrows and
  Space choose, `y` moves them to the trash folder, and Escape deletes
  nothing. Deleting for good takes a capital `Y`; to delete all of them
  for good, type their count first.
* **Add a filter like it** (`a`). mailctl fills the criteria in from the
  message, its List-Id, else its From, as `mail search --like` does, and
  you choose what the filter does. When you change how the values are
  compared, mailctl reads the message again and changes them to fit; a value
  you typed is left alone. If it cannot read them, the comparison goes back
  to what it was. The form offers only what your
  provider declares: where the filter goes, letting later filters see the
  mail, showing a new folder in webmail, and each action. In the list of
  folders, "New subfolder..." lets you name a new one inside a folder you
  have, and adds the mail server's separator for you. Choosing a folder with
  `only folders` beside it ticks "Create the folder if it is missing", so
  that it can take mail.
* **See what would change** (`Ctrl+S`): what the filter matches and does,
  any filter that would keep it from firing, the folder it would create,
  and the diff. `y` saves it, backing the filter set up first and saying
  where; Escape cancels, and nothing is saved. The mail already
  delivered is left alone; `mailctl filter apply` acts on that.

In the folder tree, a `/` after a name marks a folder that holds only other
folders, not mail. Enter on it opens or closes it. To make it take mail as
well, press `N` in the folder tree and give its own place and name.

You can also change your folders, with the cursor in Mail's folder tree or,
from anywhere in Mail, with the Folder menu:

* **Make a folder** (`N`). Choose the folder to put it under, or "Top
  level", and type its name. The TUI adds the mail server's separator and
  shows the full name as you type.
* **Rename a folder** (`e`), or move it under another one. Its mail, and
  the folders inside it, go with it. mailctl changes every filter in use
  that puts mail there, and backs the filters up first; the question names
  each one.
* **Hide a folder in webmail** (`w`), or show it there again. This happens
  at once, since it touches no mail. A hidden folder stays in the tree,
  marked `~`, and filters still put mail in it.

Making or renaming a folder asks first: at that question, `y` goes ahead,
and Enter or Escape goes back to the name with nothing changed. The TUI
does not rename the inbox, a folder the server uses (such as Trash or
Junk), or a folder that holds one of those. It cannot delete a folder.

`?` lists every key of the screen you are on, and `Ctrl+P` lists what you
can do there, searchable by its name or by the `mailctl` command that does
the same (`filter list`, say). `Ctrl+R` reads the screen's data again,
Escape goes back a screen, or out of a text field, and `q` quits outside
a text field; `Ctrl+Q` and `Ctrl+C` quit from any screen. A key that
cannot be used yet is shown dimmed, and pressing it says why. The keys on
each screen are in [clients/tui/README.md][tui].

**Tips fill the upper of the two lines at the bottom** while nothing there
needs your attention. Each names one thing you can do from where you are:
in the folders, the list, the message, Filters, Account or the filter form.
Every third tip is a general one. A tip stays 15 seconds, and waits while a
menu or a popup is open. The first time you go somewhere new, the next tip
comes sooner. "Show a tip" in the Help menu shows the next at once. The
TUI remembers which tips come next, so the next run carries on from there.

**Waiting never takes your keys.** Once a request has taken a moment, the
status line shows what it is doing, a moving indicator and the seconds so
far, such as `⠋ Opening message 3 in 'INBOX' ... 4 s  Esc stops it`, and
the footer names Escape "Stop". Escape asks mailctl to stop and gives you
the screen back at once; when mailctl answers, the status line says what
came of it: "Stopped; nothing was changed", or, where a save had already
started writing, that it finished, with what it did. Going to another
section stops what the screen was reading; a save is left to finish.
Quitting never waits long for a request that does not answer.

**A connection that fails is tried again**, up to three times, after 2, 4
and 8 seconds, as long as mailctl had not yet sent your login. The status
line says `Connection failed, retry 1 of 3` meanwhile, and Escape stops it.
When the tries run out, a popup says why the connection failed. If a server
refuses your login, or may have refused it, the TUI sends nothing more to
either server until you ask, so a wrong password is not sent over and
over. A change, such as a save or a move, is never sent twice.

**It fits an 80x24 terminal, and reads without colour.** A list never
scrolls sideways: each column gets a share of the width, a cell too long
for its column ends in `…`, and on Filters the filter under the cursor is
shown whole below the list. Every field is boxed, empty or not, and the
one with the focus has doubled sides; a toggle reads `[x]` or `[ ]`; the
cursor row is drawn by more than its colour; and the search fields keep
their labels once they hold text. Below 70 columns the add form puts its
labels above their fields. With `NO_COLOR` set, no colour is drawn at all
and every state still reads.

**The theme follows your terminal** by default: every word is drawn in
your terminal's own colours, so its text is as legible as the rest of
your terminal. `Ctrl+P` then `theme` offers the TUI's own dark and light
themes instead, each with text at 4.5:1 or better and the focused field's
border at 3:1 or better; choosing one puts it in force at once.

**Your settings file** is `tui.toml` in mailctl's configuration directory,
`~/.config/mailctl/` (or `$XDG_CONFIG_HOME/mailctl/`), beside mailctl's own
settings, which never read it. The TUI writes it only when you choose "Save
settings to file" in the View menu. What you change as you go, the theme and
when mail is marked read among them, is kept from one run to the next in a
file of the TUI's own, and a setting in your settings file wins over it when
the TUI starts. A settings file it cannot read, or a theme it does not offer,
is set aside for the defaults, and the status line says so. In the published
image your settings file is `/config/mailctl/tui.toml`, in the directory the
image requires you to mount, so it is kept ([DOCKER.md][docker]). The TUI's
own file cannot be written there, so of what you change as you go, only what
you save to your settings file is kept.

**`mark_read_after`** in your settings file is the choice Account shows: how
many seconds a message is open before it is marked read. `0`, the default,
marks it at once, and `60` is the longest. While it counts down, the upper of
the two lines at the bottom shows the seconds left, `U` keeps the message
unread, and leaving the message before the end marks nothing.
`mark_read_after = "never"` leaves every message as it is until you press `U`. If your mail server refuses
to mark a message in a folder, the TUI says so once and stops marking there
until that folder is listed again.

**Other values may become settings later.** Each one in the TUI's source is
marked where it sits, with a proposed name and a first guess of simple or
advanced. `git grep -n 'TODO: #601 - ' -- clients/tui/src`, run in a checkout
of mailctl, lists them all; [#601][i601] says what each one is.

**Errors show where you are looking**, in mailctl's own words: on the
form that sent them, until you change a field, or on the status line.
Where mailctl has no password configured, the TUI asks for it in a masked
field, hands it to mailctl, and keeps no copy. If the server refuses it,
the prompt comes back saying so; if you cancel it, the screen says which
key asks again, and once you log in anywhere, what the refusal left
unread is read again.

An alert from the mail server is shown as it arrives on the line under
the sections, whichever screen is up, counting any others; Account lists
every alert this session, and Filters keeps them too. A setting still
under mailctl's old name shows on the same line. Started with no settings
to connect with, the TUI opens on Account, naming the missing ones and
where to give them. If mailctl itself stops, one screen says so, with the
last it wrote; `Ctrl+R` starts it again and `q` quits.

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
[docker]: DOCKER.md
[i601]: https://github.com/harleypig/mailctl/issues/601
