# TUI

`mailctl-tui` is a terminal UI for mailctl: in it you read, sort, write and
reply to your mail, and manage your filters. It starts `mailctl-api` and shows
only what that returns. It is a package of its own, in `clients/tui/`, so
installing mailctl never pulls in its terminal library; why it is built this
way is [ADR 0009][adr9].

This guide says what you can do in it. The keys, screen by screen, are in
[clients/tui/README.md][keys], and how to install it is at the
[end](#installing-it).

## Finding your way

There are three sections, each with a number key: **1 Mail**, **2 Filters**
and **3 Account**. It opens on Mail, and each section stays where you left
it when you go to another.

* **`F10` opens the menus**, starting with the one for the part of the
  screen you are in. `F9` does the same, for a terminal that keeps `F10` for
  itself, and the mouse works too. An entry marked `(not now)` cannot be
  used yet, and pressing its key says why.
* **`?` lists every key** of the screen you are on.
* **`Ctrl+P` lists what you can do there.** Type to search it, by name or by
  the `mailctl` command that does the same (`filter list`, say).
* **`Tab` and `Shift+Tab`** go from one part of the screen to the next: the
  folders, the list and the message in Mail.
* **`Escape` goes back**, or stops what mailctl is doing.
* **`q` quits**, but not while you type in a field. `Ctrl+Q` and `Ctrl+C`
  quit from anywhere.

A question waits for `y`, and Escape changes nothing. Enter changes nothing
there either, but for two saves: a filter with nothing to check first, and
your settings.

## Mail

The folders are on the left, the messages of the open folder on the right,
and the highlighted message under them.

### The folders

Enter opens the highlighted folder. The number beside a folder is how many
messages it holds, read and unread. A number of 1000 or more is shortened
and rounded down where the column is too narrow for it: `1k`, `12k`, `2m`. A
folder with no number is empty, or its row has no room for one. The marks
beside a name mean:

| Mark | Meaning |
|------|---------|
| `+` | Has folders inside it, not shown; Space shows them |
| `-` | Its folders are shown; Space hides them |
| `~` | Hidden in webmail |
| `/` after the name | Holds only other folders, not mail |

Enter on a folder marked `/` shows or hides the folders inside it. To make
it take mail as well, press `N`, choose the folder it is in, or "Top level",
and type its name again.

`t` hides the folders and shows them again. `>` and `<` make their column
wider and narrower, and `=` gives it its usual width; you can also drag its
edge. With more folders than fit, the thick part of that edge shows which
are in view, and the wheel or the arrow keys scroll them. `v` puts the
message beside the list instead of under it.

You can change your folders with these keys in the folder tree, or with the
Folder menu from anywhere in Mail:

* **Make a folder** (`N`). Choose the folder to put it under, or "Top
  level", and type its name. The TUI adds the character your mail server
  puts between folder names, and shows the full name as you type.
* **Rename a folder** (`e`), or move it under another one. Its mail, and
  the folders inside it, go with it. mailctl changes every filter in use
  that puts mail there, and backs the filters up first; the question names
  each one.
* **Hide a folder in webmail** (`w`), or show it there again. This happens
  at once, since it touches no mail. Filters still put mail in a hidden
  folder.

**The folders and their numbers are read again every minute** while you are
on Mail, so new mail shows without a key. This waits until you have pressed
nothing for three seconds, stops for anything you do, and moves nothing you
are looking at. The list of messages is not read again: when the open folder
holds more or fewer messages than when you opened it, the lower of the two
bottom lines says `Folder changed; Ctrl+R lists it.` To have the folders
read more or less often, or never, set `refresh_folders_every` in
[your settings file](#your-settings-file).

Making or renaming a folder shows what it does, then asks. Enter or Escape
there goes back to the name with nothing changed. The TUI does not rename
the inbox, a folder the server uses (such as Trash or Junk), a folder that
holds one of those, or one that holds only folders. It cannot delete a
folder.

### Reading

Moving through the list shows each message and leaves it unread. **Opening a
message marks it read**: press Enter, double-click it, or go into it with
Tab or a click. Left and Right go to the message before or after, and once
you are in a message they open the message they go to.

* **Read or unread** (`U`) switches the message between the two. After `U`
  leaves a message unread, opening it does not mark it again until you have
  been on another message. You choose [when a message is marked](#account):
  at once, after a delay, or never.
* **Flag** a message you want to come back to with `f`, from the list or
  the message; `f` again unflags it. Flagging does not mark it read.
* **See every header** (`h`), from the list or the message: each one whole
  and as it was sent. It stays on as you go from message to message, and
  `h` again brings back the short list. Above the headers are the message's
  folder, UID and UIDVALIDITY, which name this message in a `mailctl`
  command:

  ```sh
  mailctl mail view 26 --folder INBOX.Lists --uidvalidity 1700
  ```

* **See the raw source** (`u`), and `u` again to leave it.

The first column of the list says `u` for unread, `r` for read, or `d` for a
[draft](#drafts), then `f` if the message is flagged. An attachment is named,
never saved.

### Listing more

The list starts with the newest 20 messages. **Press Down on the last one
to list more**; they arrive below, and you stay on the message you were on.
Right on the last message does the same, as does "List more messages" in the
Search menu. mailctl cannot tell beforehand whether there are more, so the
status line says only that there may be.

**Reload** (`Ctrl+R`) reads the folders and the list again and keeps your
place, and the longer list. If your message is gone, the highlight goes to
the nearest one still listed, and the TUI says so. The next `Delete`, `D`,
`m`, `U` or `f` then does nothing but say `Not done: the highlight moved.`,
so that you do not act on the wrong message. Check, and press it again.

### Finding mail

**`/` opens the search form.** Each row, which the screen calls a match, is
a header, or the message body, and the text to look for in it. Fill in as
many rows as you need and press Enter; empty rows are left out. You choose:

* whether any row has to match, or every row;
* whether your text appears anywhere in the header, is the whole of it, or
  is a pattern, where `*` stands for any text and `?` for one character;
* the folder to search;
* how many messages to list: as many as usual, 100, 500, 1000, or every
  match.

`Ctrl+N` adds a row, `Ctrl+Y` removes the one you are in, and `Ctrl+L`
clears the form and lists the folder's newest messages. The form opens
again with your last search in it, and `n` runs that search again.

**To find more mail like the message shown, pick from its headers.** Each
row's list of headers shows that message's values beside the names. From the
row's text, `Shift+Tab` then Enter opens the list. Then:

* Enter picks the header alone, and you type the text;
* Right, then Enter, picks the header and its value.

With the mouse, click the header or the value.

Nothing is filled in until you pick it. In the open list, type part of a
header's name to go to it. The TUI asks mailctl for the part of the header
worth searching for, such as `noreply@github.com` from
`GitHub <noreply@github.com>`, so there can be a short wait. If you press
Enter during it, the search runs when the value arrives; Escape stops the
wait. If you change how the values are compared, a picked value changes to
fit, unless you have edited it. A value that came back with your last search
stays as it is.

A header with several addresses goes in whole, and finds only mail sent to
exactly those people, so the form says to keep just one. For a subject that
starts with `Re:`, the form says how to find the first message too.

**Escape in the results leaves the search** and lists the folder's newest
messages. When nothing matches, buttons offer to show the whole folder or
change the search.

### Moving and deleting

* **Move the message** (`m`). A list of folders opens. Type part of a name
  to find it, and Enter moves the message there at once.
* **Move every message listed** (`M`). Choose the folder, then `y` moves
  them.
* **Delete the message** (`Delete`). It goes to the trash folder at once.
  Where it would be gone for good instead, as in the trash folder itself or
  with mailctl's `delete_mode` setting at `"discard"`, the TUI asks first.
* **Delete the message for good** (`D`, or `Shift+Delete`). It asks first.
* **Delete every message listed** (`X`). It asks first.

**A delete that cannot be undone takes a capital `Y`**; a lower-case `y`
does nothing. To delete every match for good, type their count first.

**These keys work from the list and the message, not from the folder tree**,
where they do nothing but say so. Tab goes from the tree to the list. While
you are in the tree, the bottom line is about the folder highlighted there:
`Trash  Enter opens it.` means that the list still shows another folder.

**`M` and `X` ask which messages you mean** when more match than are listed:
only the ones listed, which is chosen to begin with, or every one that
matches. For a folder's own list, that is every message in the folder. The
arrows and Space choose.

mailctl moves or deletes at most 500 messages in one run, and the TUI says
so when there are more. Where it asks which messages you mean, your choice
raises the limit for this run. Where there is nothing to choose, `l` raises
it, and the TUI still asks before anything goes.

**In the list of folders to move to, `only folders` marks one that cannot
take mail yet**, the same as `/` in the folder tree. Choose it, and the TUI
asks whether to create it, which makes it a folder that takes mail. The
folders inside it stay as they are.

Nothing marks which messages arrived in a move. To undo a large one, open
the folder they went to, search for them, and press `M` there.

### Writing a new message

Press `c` anywhere in Mail, whatever is highlighted. The form opens with your
mailbox's own address in From and the cursor in To. If mailctl does not know
your own address, choose one in From first.

**To, and some text, must be filled in** before you can go on. Put a comma
between addresses, with or without names: `Ann <ann@example.com>,
bob@example.com`. A list pasted with one address on each line gets its commas
by itself. Cc and Subject may stay empty. The review points out an empty
subject, and Escape there takes you to it.

`Ctrl+S` shows the whole message to check, `y` sends it, and then the TUI says
what became of it. Choosing From, using your own editor, the review and what
follows a send work as they do for a reply, [below](#replying), but for two
things:

* **After a try that may have been sent**, the form and the review name whom
  that try was to, even if you have changed To since. Ask them before you send
  again.
* **If you quit after a message that was not sent, or may have been**, and is
  not saved as a draft, the TUI prints its To, Cc and Subject in the terminal
  as well as its text. To and Cc are as mailctl last checked them, and a line
  says so if you have changed them since. If mailctl never checked them, they
  are left out, and a line says that.

### Replying

There are three ways to start, from the list or the message:

* **Reply** (`r`): from your mailbox's own address, to the address the
  message asks for replies at. Where the message was sent to another of your
  addresses, a line under From names it, and you can choose it there.
* **Reply to all** (`R`): the same, with everyone else on the message in Cc.
* **Reply as the address it was sent to** (`A`): from an alias or another
  address that the message was sent to. It is offered only where that is not
  your mailbox's own address. The menu shows it as `Reply as` and the
  address. The message shows the address on its `Sent to` line.

The original is quoted in the text. Write above it, or anywhere in it. To
leave it out, select all the text with `F7`, then press Backspace.

`Ctrl+E` opens the text in your own editor, the one `$VISUAL` or `$EDITOR`
names; an editor with a window of its own must be told to wait, as in
`code --wait`. Two things to know about using your own editor:

* The text is in a private temporary file while the editor is open, removed
  when it closes. If the TUI is killed meanwhile, the file stays.
* The file holds the quoted original, which somebody else wrote. Some editors
  obey modelines, which are settings written in the text itself. Such an
  editor obeys any in the original too.

**From** lists the addresses mailctl knows you can send from. "Another
address..." takes one that is not listed. A line under From says what your
mail host documents about the address you chose. An address it does not allow
can still be tried.

**To and Cc** can be changed, with a comma between addresses. "Reply to all"
puts everyone else in Cc or takes them out again, and leaves what you typed.
If you change To in a reply to all, the address the message asked for replies
at moves to Cc, and a line says so. Take it out if it should not get the
reply.

**`Ctrl+S` shows the whole reply before it goes**: who it is from, who gets
it, and every line of the text. Anything to check first is marked `!`. `y`
sends the reply; Escape goes back to change it. Nothing is sent without
`y`.

**The review takes `y` only once you have typed nothing for a second**, so
that a word you were still typing sends nothing. That holds for a message and
a draft too. The bottom line says when `y` works. Escape works at once.

**Then it says what became of the reply:**

* **Sent.** It also says whether a copy was kept and the original marked as
  answered. If either failed, the reply was still sent: do not send it again.
* **Not sent.** This try sent nothing to anybody. Your text is kept while the
  reply is open. `p` opens the review again, to check the reply and send it,
  and `f` goes to an address that was refused.
* **May have been sent.** Your mail server never said. Ask the recipient: if
  they have it, discard the reply. If not, send it again from the form; the
  review then asks for a capital `Y`.

Escape while a message or a reply is being sent tries to stop it. Once it has
been sent, it cannot be stopped.

**Leaving a message or a reply, or quitting, asks first** if you wrote
something that is not saved. You can save it as a [draft](#drafts), throw it
away, or go on writing.

**Quitting can print what you wrote in the terminal**, so you can keep it. It
does so for:

* a message or a reply that was not sent, or may have been, unless it is saved
  as a draft;
* a reply that can't be sent because the message it answers is gone, unless
  you have saved it as a draft since;
* a draft that could not be saved, or may not have been.

If you save and quit, it prints one line that names your drafts folder.

**Pressing `q` on a review asks before it quits**, and the question then takes
no key until you have typed nothing for a second. Escape closes it at once.

**If the message you are answering is gone**, the reply can't be sent as an
answer. `Ctrl+D` saves it as a draft, which you can then send. It answers no
message, and none is marked as answered.

### Drafts

**`Ctrl+D` saves what you are writing** in your drafts folder, where your
other mail programs find it too. The form stays open. Its top row says when it
was saved, and whether you have changed it since. Saving again replaces the
draft, so there is only one.

**To go on with a draft**, open the drafts folder, where a draft is marked
`d`, and press `e`. `Ctrl+S` works as in any message: mailctl saves what you
changed and shows the whole message, and `y` sends it. Once it is sent,
mailctl takes the draft out of the folder.

**To throw one away**, press `D` in the list, then a capital `Y`. It is gone
for good. `Delete` moves it to the trash folder instead. From the open form,
use "Delete this draft..." in the Message menu. If you have changed it,
Escape, then `d`, then a capital `Y` does the same. `k` in place of the `Y`
keeps the draft as it was last saved, without your changes since.

**Some things in a draft can't be changed here**: a Bcc and any added headers
are shown, kept, and sent. To drop one, copy the text into a new message, or
use the program that wrote the draft. If you change To or Cc, the names beside
the addresses in that field are lost.

**A draft from another program may hold more than mailctl can keep**: attached
files, formatting, or an address mailctl can't read. The form says what.

* A draft with only formatting is sent as plain text, and the draft stays in
  the folder. Delete it once the message is sent.
* One with a file can't be sent from here as it is. `Ctrl+D` asks, then saves
  a new draft without the file and leaves the first one where it was.
* Until you quit, the TUI remembers what a draft was saved without, and says
  so on the form and on the review.

**A `!` line about another copy means that another draft of this message is,
or may be, in the folder.** Don't send that one. It is there because your mail
server did not remove it, or because it holds something mailctl can't keep,
such as a file. Look in the drafts folder, and delete it if you do not need
what it holds. After sending, "the draft is still there" means that the
message went: delete the draft, and do not send it again.

**If a draft is gone when you save or send it**, it may have been sent or
deleted in another program. Your text is still on the form, and `Ctrl+D` saves
it as a new draft. The review then asks for a capital `Y`, because it may have
been sent already.

**If mailctl needs you while you type**, such as for the password, it waits
until you have stopped for a second, and the bottom line says so.

## Filters

The list shows the filters in the active filter set, the one your mail server
runs, in the order they run: whether each is on, what it matches, what it
does, and whether the filters after it still see the mail. `!` beside a filter
means it can never run where it is, and `?` that it may not. The heading
counts the broken filters, those that can never run or that mailctl cannot
read, and the `!` key goes to the next one.

The highlighted filter is shown whole below the list, and Enter goes into
it. `u` shows its raw source. `+` and `-` make the list taller and shorter,
and `=` gives it its usual height.

* **Add a filter** (`a`), or **change** the highlighted one (`e`, or a
  double click). Both open [the form](#the-filter-form). A filter that
  mailctl cannot read whole cannot be changed here, and the TUI says why.
* **Turn it off or on** (`t`). An off filter keeps its place in the list,
  and new mail goes past it.
* **Move it** (`m`). Up and Down carry it through the list, and Enter
  shows what the new place would change, including any filter that would
  stop running.
* **Apply it to mail already here** (`x`). See
  [below](#applying-a-filter-to-mail-already-here).
* **Remove it** (`Delete`).

Each asks before it changes anything, and mailctl backs the filters up
before every change to them. The TUI cannot restore a backup; use
`mailctl filterset restore`. If the filters were changed somewhere else in
the meantime, nothing is sent, and the TUI reads them again so you can check
them before you try again.

### The filter form

**`a` on a message in Mail makes a filter for mail like it.** mailctl fills
in what identifies the message: its mailing list, or else its sender. `a` on
Filters opens the form empty.

* **Name** is what the filter is called.
* **When** says which mail it matches, in rows like the search form's. In a
  form made from a message, changing how the values are compared makes
  mailctl read the message again and change the values it filled in to fit;
  a value you typed is left alone. If it cannot read the message, the
  comparison goes back to what it was.
* **Then** says what it does: move the mail to a folder, mark it read, keep
  it in the inbox too, or delete it for good. It also says whether later
  filters see the mail.
* **Where it goes**, for a new filter, is its place among the others.

The form offers only what your mail host supports. To file into a new
folder, choose "New folder..." and type its name, or "New subfolder..." to
put it inside one you have. Either one ticks "Create the folder if it is
missing", as does choosing a folder with `only folders` beside it.

The line at the bottom says what is still needed. `Ctrl+O` puts the form
back as it was, after asking. Escape leaves the form without asking, and
what you typed is gone.

**`Ctrl+S` shows what would change.** Nothing is saved yet. You see what the
filter matches and does, any folder it would create, and, on lines marked
`!`, anything to check first, such as a filter before it that would keep it
from running. `v` shows the change line by line. Then:

* `y` saves the filter, and says where the backup went. Enter saves it too,
  but only when there is nothing to check first.
* **A filter that deletes mail for good takes a capital `Y`**; Enter and a
  lower-case `y` save nothing, and say why. Each new message it matches is
  gone at once: it does not go to Trash and cannot be brought back. With
  "Keep it in the inbox too" ticked as well, no mail is lost, and Enter saves.
* Escape goes back to the form, and nothing is saved.

A saved filter acts on new mail as it arrives. **Enter then goes on to the
mail already here**, where you
[choose where to look](#applying-a-filter-to-mail-already-here); Escape
finishes.

### Applying a filter to mail already here

Choose where to look: the folder open in Mail, your default folder, or every
folder. Enter looks, and changes nothing. The next screen, the plan, says
how many messages match and what would happen to them:

* `y` carries it out. Enter never does.
* Where the filter deletes mail for good, type the count, then a capital
  `Y`.
* Where more messages match than mailctl changes in one run, nothing is
  changed until `l` raises the limit for this run.
* Escape goes back. Once it has started, Escape stops it, and what has been
  changed stays changed.

If it fails part way, the TUI says what was done and what was not, and `p`
makes a fresh plan for the rest.

## Account

Account says which account mailctl is connected as, and holds:

* **Check the connection** (`c`): whether the mail server and the filter
  server each answered, then every setting in use and where it came from.
  Where one server fails, the other is still tried. An error popup for a
  server that did not answer offers it as `c`.
* **Test the servers** (`t`): what each server offers mailctl, with the
  details to copy into a problem report. It stops at the first problem, so
  check the connection first.
* **Addresses you can send from**, and what your mail host documents about
  each. To add one, list it in mailctl's `send_as` setting and start the TUI
  again.
* **Mark mail read when you open it**: at once, after a delay of 1 to 60
  seconds, or never. A choice is in force at once and kept for next time.
  During a delay the seconds left show near the bottom of the screen, `U`
  keeps the message unread, and leaving it early marks nothing. If your mail
  server refuses to mark a message in a folder, the TUI says so once and
  stops marking there until that folder is listed again.
* **The mail server's alerts** this session.

The Help menu has the check and the test in every section. A check waits for
whatever mailctl is already doing, and names it. Escape stops the check;
once it has answered, `Ctrl+R` runs it again. mailctl reads its settings when
it starts, so start the TUI again after changing one.

**About**, in the Help menu, says which versions of the TUI, mailctl and
their libraries are in use. `mailctl-tui version` prints the same.

## What the bottom two lines say

**The upper line says what just happened**, or what the screen is waiting
for you to do. The rest of the time it shows a tip: one thing you can do from
where you are. A tip stays 15 seconds, and "Show a tip" in the Help menu
shows the next at once.

**The lower line says what mailctl is doing.** Once a request has taken a
moment, it shows a moving mark and the seconds so far, such as
`⠋ Opening the message in 'INBOX' ... 4 s  Esc stops it`. Your keys still work
meanwhile. Escape gives you the screen back at once, and when mailctl
answers, the TUI says what came of it: that nothing was changed or, where a
save had already started, that it finished. Going to another section stops
what the screen was reading; a save is left to finish. While a message or a
reply is being sent, Escape only tries to stop it, and the screen stays until
the answer comes.

## When something goes wrong

**If mailctl runs a command for your password** (`password_cmd`), that
command cannot ask you anything on the terminal under the TUI, which has the
terminal itself. One that tries fails, and the TUI says that the password
command failed. Use a command that asks in a window of its own. Or set no
command, and the TUI asks you for the password.

**If a later read of the folders fails**, no popup opens. The lower line says
how old the numbers are, such as `Counts from 14:05; retrying.`, until a read
works. Two failures are not tried again by themselves:

* **After a login that was refused, or may have been**, the TUI does not read
  the folders again by itself until a login works. The line says
  `Login refused; Ctrl+R tries again.`, or `Login failed` where the server
  did not say why. Where the password came from a file, a command or a
  setting, it says `Login refused; counts from 14:05.`
* **After a secure connection to the mail server fails**, the TUI does not
  read them again by itself until that server answers. The line says
  `No connection; Ctrl+R tries again.`

**A connection that fails is tried again**, up to three times, after 2, 4
and 8 seconds, as long as mailctl had not yet sent your login. The lower line
says `Connection failed, retry 1 of 3` meanwhile, and Escape stops it. When
the tries run out, a popup says why the connection failed. A change, such as
a save or a move, is never sent twice.

**If a server refuses your login**, or may have refused it, the TUI sends
nothing more to either server until you ask, so a wrong password is not sent
over and over. Where mailctl has no password configured, the TUI asks for it
in a masked field, hands it to mailctl, and keeps no copy. If the server
refuses it, the prompt comes back saying so; if it is refused later, `Ctrl+R`
asks for it again.

Where mailctl has the password from a file, a command or a setting, it reads
it once, when it starts. **Correct the password, then quit with `q` and start
the TUI again.** `Ctrl+R` still works, but sends the same password once more.

**With no settings to connect with**, the TUI opens on Account, which names
the missing ones and says where to give them.

**If mailctl itself stops**, one screen says so, with the last lines it wrote;
`Ctrl+R` starts it again and `q` quits.

An alert from the mail server shows as it arrives, whichever screen you are
on. Account keeps every alert of the session.

## How it looks

**It fits an 80x24 terminal, and reads without colour.** A list never
scrolls sideways: a cell too long for its column ends in `…`. Every field is
boxed, and the one you are in has doubled sides. With `NO_COLOR` set, no
colour is drawn at all and everything still reads.

**The theme follows your terminal** by default: every word is drawn in
your terminal's own colours. The View menu offers the TUI's own dark and
light themes instead, and choosing one puts it in force at once.

## Your settings file

Your settings file is `tui.toml` in mailctl's configuration directory,
`~/.config/mailctl/` (or `$XDG_CONFIG_HOME/mailctl/`). mailctl's own settings
are beside it, in another file.

What you change as you go, such as the theme, the layout, and when mail is
marked read, is kept from one run to the next in a file of the TUI's own,
`~/.local/state/mailctl/tui-state.toml` (or under `$XDG_STATE_HOME`). The TUI
writes your settings file only when you choose "Save settings to file" in the
View menu.

Where both files give a setting, your settings file wins when the TUI starts,
so save again after a change you want to keep. Saving to a file that is
already there changes only the settings it has; add any other by hand.

In the published image, only your settings file is kept, so save what you
want to keep ([DOCKER.md][docker]).

Each setting is a line of its own:

```toml
theme = "dark"
mark_read_after = 5
```

| Setting | Values | Default |
|---------|--------|---------|
| `theme` | `"terminal"`, `"dark"` or `"light"` | `"terminal"` |
| `layout` | `"stacked"`, the list over the message, or `"side"` | `"stacked"` |
| `folder_width` | The folder column's width in columns, `6` to `40` | `10` |
| `folder_tree` | `"shown"` or `"hidden"` when the TUI starts | `"shown"` |
| `filter_list` | The filter list's height in rows; `0` fits it to the filters | `0` |
| `headers` | The headers a message shows, such as `["From", "Subject"]` | To, Cc, From, Subject and Date |
| `double_click_filter` | `true` or `false`: a double click changes a filter | `true` |
| `double_click_message` | `true` or `false`: a double click opens a message | `true` |
| `double_click_folder` | `true` or `false`: a double click shows or hides the folders inside | `false` |
| `mark_read_after` | Seconds a message is open before it is marked read, `0` to `60`, or `"never"` | `0` |
| `refresh_folders_every` | Seconds from one read of the folders to the next, `30` to `3600`, or `"never"` | `60` |

A settings file the TUI cannot read, or a value it does not know, is ignored
and what it remembers, or else the default, is used. The TUI says so.

More settings are planned ([#727][i727]).

## Installing it

The [published image][docker] has the TUI in it, and `mailctl tui` runs it.
To install it instead, run these from the top of a copy of the repository:

```bash
uv tool install .                   # mailctl, for the mailctl-api command
uv tool install ./clients/tui       # the TUI
mailctl-tui                         # start it

# or start it with an env file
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
[keys]: ../clients/tui/README.md#keys
[tui]: ../clients/tui/README.md
[uninstall]: ../README.md#uninstalling
[docker]: DOCKER.md
[i727]: https://github.com/harleypig/mailctl/issues/727
