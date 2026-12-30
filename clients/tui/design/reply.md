# TUI: reply, reply to all, reply as the recipient

Design spec for #540, fourth version, after the UX review of the third. It
applies section 3.4.4 of the design agreed on #486 to the TUI as built, on the
API as built (`a86b891`, #782). It stands alone: a builder needs no earlier
version.

Section 9 says what the form relies on in the API. `docs/API.md` *Starting a
reply* and *Sending a reply* are the contract; where this spec and that page
differ, that page wins. Section 8 lists what departs from the agreed design,
section 10 what changed in the third and fourth versions, and section 12 what
the API cannot do.

**Words in the mockups are samples.** Section 7 lists each piece of text as
a slot: what it must say, and its longest length. The writer writes them.
The acceptance checks test what a slot must say, not the sample.

**Built as designed, but for these.** Where this says "today", "as built" or
"at present", it means the TUI before replying was added (`a86b891`).

- An execute of any kind, not only a reply's, is sent once whatever a login
  says (5.5): its plan is used up either way.
- The quoted original also has U+000B, U+000C, U+001C to U+001E and a lone
  carriage return turned into spaces, since the text box ends a line at each
  of those too (4.6).
- mailctl runs in a session of its own, so that `Ctrl+C` in the user's editor
  does not reach it (5.12). It has no terminal there, so a password command
  that asks on the terminal fails at once.
- "A reply was already sent" stands on the next review too, with a `!`, and
  the button reads "Send anyway". The key is still `y`; `Y` is for "may have
  been sent" alone (5.8).
- A plain reply names the alias the message was sent to in a hint under From,
  with no `!`.
- Where the message answered is gone, the form says so for good, above the
  rows that scroll, does not ask mailctl again, and quitting prints the text.
  `Ctrl+D` can now save that text as a draft that answers no message
  ([drafts.md][drafts] 5.7, #544 - drafts).
- The line for somebody moved to Cc who only wrote the message says that they
  wrote it, not that the message asks for replies there.
- `F7`, the text box's own key, is listed as "Select all the text". It is how
  the quoted original is dropped.

**Changed with #542.** A new message is written on this same form
([new-message.md](new-message.md)). Its section 6.5 lists the changes to what
is described here, B-1 to B-10. Each is worked in below and named where it
stands. "The reply was sent" also replaces "the reply has gone", since "gone"
can read as lost.

## 1. Who and what for

A person reading mail in the TUI who wants to answer the message in front of
them, from the mailbox's own address or from the address it was sent to.

They must be able to:

1. see and choose who the reply is from and who gets it, before writing and
   again before sending;
2. write above the quoted original, in place or in their own editor;
3. see exactly what goes, and to whom, before it goes;
4. know afterwards whether it went, and what to do if nobody can say.

Goal 4 weighs most. A reply sent twice, or believed sent when it was not,
cannot be put right from the TUI.

## 2. Flows

### 2.1 Reply (`r`)

1. In Mail, with the focus in the list or the message, `r`.
2. The form opens at once and asks `mail.reply.start` how the reply begins.
   Until the answer comes it says it is opening and drops every key but
   Escape and the quit keys, so that text typed early never reaches Mail's
   own keys.
3. The fields fill. From is the mailbox's own address, the choice whose
   `own` is true. The text box holds two empty lines and then the quoted
   original, and the cursor is on the first of them, so that a blank line is
   left between what the user writes and the quote.
4. The user writes. `Ctrl+S`.
5. The review shows the whole message. `y`.
6. The outcome says it was sent. Enter goes back to the same message, now
   marked answered.

If the start is refused, the form closes and the error popup gives mailctl's
words over the message. Two refusals say more:

- `setting_invalid`: `send_as` holds something that is no address, so no reply
  can be started. mailctl reads its settings as it starts, so the popup says
  to correct the setting, quit, and start the TUI again.
- the method is not known (`-32601`): mailctl is older than the TUI. The
  status line says so, as for every method an older mailctl lacks.

**An error popup of Mail's own waits until the form is closed** (B-7), and
opens over Mail then. A mark may still be on its way as the form opens, and
its popup would take the keys being typed. The review and the outcomes stand
on the form, so it waits for them too. The password prompt does not wait for
the form to close, nor does the "mailctl stopped" screen; but that screen
waits until nobody has typed for a second, and so does the prompt during a
save as a draft ([drafts.md][drafts] 5.1, #544 - drafts). If a delete, a move
or a change to a folder failed and the user quits before its popup was shown,
its words are printed.

### 2.2 Reply to all (`R`)

As 2.1, with "Reply to all" ticked and the others listed in Cc. How the tick
box, To and Cc work together is 5.2.

### 2.3 Reply as the recipient (`A`)

As 2.1, with From on the first `sent_to` address. Offered only where that
entry has a `header` and its `own` is false. That is the `sent_to` of
`mail.view`; `r` and `R` do not depend on it. An address the host's
documentation does not allow gets a caution, never a refusal.

### 2.4 Backing out

"Changed" means that the text differs from how it opened, or that To or Cc
holds anything but what the form put there. Blank lines at the start and end
of the text do not count, nor does how lines end. Changing only From or "Reply
to all" is not a change, though it can make the form fill Cc again.

| Where | Key | What happens |
|---|---|---|
| Form, still opening | Escape | stops the read; back to the message, once any rows being put in are there |
| Form, a list open | Escape | closes the list, and nothing more |
| Form, nothing changed | Escape | back to the message at once |
| Form, changed | Escape | the keep question ([drafts.md][drafts] 4.4, #544 - drafts) |
| Form, waiting for the review | Escape | stops the wait; the form stays |
| Review | Escape | discards the plan; the form as it was, with the focus as below |
| Sending, `message_sent` not yet received | Escape | asks mailctl to stop; the answer decides (5.5) |
| Sending, `message_sent` received | Escape | nothing; it says why |
| Not sent, or may have been sent | Escape or Enter | the form, text intact |
| Sent | Escape or Enter | the message in Mail |

An outcome takes no key for its first second (5.6).

**Escape on the review goes to what a caution is about** (B-5): the first of
From, To and Cc whose caution says "Esc goes back to" gets the focus, From
with its list closed, or the field under it where the address was typed. With
no such caution, the part that had the focus last gets it, before the button
or the menu was used.

### 2.5 Quitting

`Ctrl+Q` and `Ctrl+C` work everywhere. `q` is a letter in a text field. With
the focus outside one, on From's button, the tick box or a button, `q` quits
and `?` opens the key map, as on the filter form.

**Every way of quitting asks first while a changed reply is open**, even
from Filters or Account, and `q` on the "mailctl stopped" screen too. **In
the question `d` quits, and `s` saves a draft first** ([drafts.md][drafts]
4.10, #544 - drafts); `y` quits only while a send is under way. Pressing
`Ctrl+Q` or `Ctrl+C` again does nothing. Escape, `n` and Enter close it.

After a quit the TUI may owe the user a line and their text (5.7).

### 2.6 First run and empty states

- `capabilities.send` not true: `r`, `R` and `A` are in no menu, key list,
  command list or tip, and Account has no Sending group.
- No message listed: `r` and `R` are dimmed and say why, as `a` does.
- The message is still being read: `r` and `R` are dimmed and say so. `A` is
  hidden until `sent_to` is known.
- The focus is in the folder tree: all three do nothing but say to go to the
  list, as `m` does.
- The mailbox's own address is unknown: From is unset, reads "Choose an
  address", and has the focus. `Ctrl+S` is dimmed until one is chosen.
- The original has no text to quote: the text box opens empty.
- To cannot be filled in: it is empty and has the focus, and its caution
  says that nobody can be read from the message and to type an address.

## 3. Information architecture

### 3.1 Where replying is found

| Place | What it shows |
|---|---|
| Message menu, a group of its own after "Raw source" and the marks | Reply, Reply to all, Reply as ADDRESS |
| `?` | the same three, while offered |
| `Ctrl+P` | the same three; also found by `mail reply` |
| The message's headers | a "Sent to" line (3.2) |
| Tips, in the list and the message | one for `r`; one for `A` while it is offered |

`Reply as ADDRESS` is cut in the middle of the address where the menu has no
room for all of it. The full address is in the "Sent to" line and on the
form.

**`A` where it is not offered** is in none of those places. Pressed all the
same, it says on the tip row that the message was sent to the mailbox's own
address, or that no header says which address it was sent to, and that `r`
replies.

### 3.2 The "Sent to" line

Under the message's short headers, where any `sent_to` entry has a `header`
and `own` false:

```text
 Sent to:  sales@example.com (Delivered-To)   A replies from it
```

One line for each `sent_to` entry, in the API's order. "A replies from it"
stands only on the first, and only while `A` is offered. The line is not
part of the user's `headers` setting. It is absent in the raw source.

### 3.3 The screens, and their menus

```text
 Mail ── r R A ──> Form ── Ctrl+S ──> Review ── y ──> Sending ──> Outcome
```

Review, sending and outcome are **one screen that changes state**, as saving
a filter is. All of it sits on Mail's own stack, so another section can be
opened from the Go menu and the reply is still there on coming back.

| Screen | Message menu | Other menus |
|---|---|---|
| Form | Review `Ctrl+S`; Edit in your editor `Ctrl+E`; Cancel `Esc` | Go, Help |
| Review | Back `Esc` | Go, Help |
| Sending | Try to stop `Esc`, until `message_sent` | Go, Help |
| Not sent | Review it and send again `p`, on its button "Review"; Change it `f` where offered; Check the connection `c`, where that failed; Back `Esc` | Go, Help |
| Other outcomes | Back or Done `Esc` | Go, Help |

**Sending is in no menu**, on any screen, as deleting for good is in none:
Enter or a stray click there would send. `?` on the review lists it.

`F10` opens the form's Message menu from inside the text, where `?` is a
letter, so the form's tip names it.

## 4. Layout

The frame is the built one: a menu bar, the body, a rule, the tip row and
the status line. That leaves 20 rows of body at 80x24 and 16 at 60x20.
Fields take one row, with sides drawn as every field here has them.

### 4.1 The form, 80x24

```text
 Message  Go  Help                                       you@example.com
 Reply to ann@shop.example "Ann Buyer"
 From     │ sales@example.com                                      ▼ │
          The message was sent here (Delivered-To). Your host may refuse it
          until a setting there is on.
 To       │ orders@elsewhere.example                                 │
        ! Not ann@shop.example, who wrote it: the message asks for replies
          here. Change To to answer the writer.
 Cc       │                                                          │
 Subject  Re: Quote for 40 units
          [ ] Reply to all
 ║ Hi Ann, 40 units are ...                                          ║
 ║                                                                   ║
 ║ On Wed 17 Dec 2026 09:14, Ann Buyer wrote:                        ║
 ║ > Hello, could you quote 40 units of ...                          ║
 ║                                                                   ║
 ║                                                                   ║
 ║                                                                   ║
 ║                                                                   ║
 ║                                                                   ║
 ─────────────────────────────────────────────────────────────────────
 Review  Ctrl+S   Cancel  Esc
 ─────────────────────────────────────────────────────────────────────
 Ctrl+E opens your own editor. F10 opens the menu.
 INBOX
```

- **The title** names who wrote the message, from `author`: the address
  first, then the name (4.6). Where no author can be read, it says so.
- **From** is never folded away, scrolled off or cut. Its hint is one row,
  or two where the words need them.
- **To and Cc are fields**, holding addresses alone, separated by commas.
  Names are left out because the sender chose them. With more than one
  address in it, a field shows how many at its right end, since one row
  cannot show them all. The count is of separators, so a field holding a
  quote, a bracket or a parenthesis shows none (S-13). The review lists every
  one.
- **Subject is words, not a field.** It is read-only on a reply for now
  (operator). `mail.reply.plan` takes none. The row keeps its place for one.
- **The `!` rows under To** are there only while To is as the message filled
  it in. The user changing To removes them.
- **The rows under Cc** are there only while "Reply to all" is ticked (5.2).
- **The text box** takes the rows that are left, never fewer than three.
  Under that the body scrolls, and the row of buttons stays. While it has
  the focus, the box stays on the screen, and so does "Reply to all", whose
  rows appear above it.
- **A line about an earlier try** can stand under the title (5.8).

Reply to all. The message asks for replies at `orders@shop.example`, and the
user has put Ann in To instead, so the form has moved that address to Cc. The
message was also delivered to `sales@example.com`:

```text
 From     │ you@example.com                                        ▼ │
          Your mailbox's own address.
 To       │ ann@shop.example                                         │
 Cc       │ bo@shop.example, orders@shop.example                   2 │
        ! sales@example.com won't get this reply. The message says it was
          delivered there, so it looks like yours. If this is your address,
          do nothing. If it is someone else's, add it to Cc. (Envelope-to) To
          stop this warning from the next start, add the address to the
          send_as setting in config.toml.
        ! orders@shop.example is now in Cc: the message asks for replies
          there. Take it out if it should not get this reply.
 Subject  Re: Quote for 40 units
          [x] Reply to all
```

### 4.2 The form, 60x20

The same rows in the same order. Labels stay beside their fields. With a
two-row hint, a two-row caution under To and a line about an earlier try, the
text box still has three rows. With rows under Cc as well, the body scrolls.

### 4.3 The review, 80x24

```text
 Message  Go  Help                                       you@example.com
 Send this reply?
 ! An earlier reply may have been sent. Ask ann@shop.example first.
 From     sales@example.com
        ! Your host's documentation says it refuses this address. Esc goes
          back to choose another. https://...
          The recipient may still see you@example.com.
 To       orders@elsewhere.example "Ann Buyer"
        ! Not ann@shop.example, who wrote it: the message asks for replies
          here. Esc goes back to change To.
 Cc       bo@shop.example "Bo"
          cy@shop.example
          di@shop.example "Di"
          and 9 more, all listed below
 Subject  Re: Quote for 40 units
 Copy     Kept in Sent
 Answered The original is marked answered
 ─────────────────────────────────────────────────────────────────────
 Back  Esc   Send anyway  Y
 ─────────────────────────────────────────────────────────────────────
 3 to check (!), 0 further down. Y sends, Esc goes back.
 INBOX
```

Below that, on scrolling: everyone in Cc, then the message.

This mockup shows nearly the worst case. An ordinary reply has no `!` at
all, and its button is "Send reply  y". **With any `!` row on the review the
button says "Send anyway"**, so that sending past a caution is a choice made
in words. Its key is still `y`, and `Y` only where caution 1 stands.

The body scrolls. The buttons and the tip row do not. The focus starts on
the scrolling text, so the arrows, `PgUp`, `PgDn`, `Home` and `End` work at
once. The Send button takes no focus: `y` or a click presses it, and Enter
never does.

Everything is drawn from the plan's `document`, nothing from the form, but
for the rows under Cc that a plan given `cc` cannot know of (5.4):

| Row | From the plan |
|---|---|
| From | `from.address`, whole |
| Host note, plain | `from.documented` is `needs_host_setting`, with `from.reference` unless caution 7 stands: the two and the own address note take five rows at most at 80 columns |
| Own address note, plain | `from.own` is false; the own address is the one of `from_choices` whose `own` is true. With none, no note |
| To, Cc | each entry on a row of its own. More than three: the first three, "and N more", and the whole list lower down. An empty Cc says that nobody is in it |
| Subject | `subject` |
| Copy | `copy.folder`, or none |
| Answered | whether the original is marked, or why not |
| The whole lists of To and Cc | only where folded above |
| The message | `body`, whole |

Each `!` row stands directly under the row it is about (5.4). **The tip row
counts them, and how many are still below the screen**, and the second
number changes as the user scrolls.

### 4.4 The discard question

**This question was replaced (#544 - drafts)**, and so were the keys of the
one asked on quitting: [drafts.md][drafts] 4.4 to 4.10 have both as they are
now. The words on what would be lost are still these.

```text
 ┌ Discard this reply? ───────────────────┐
 │ What you wrote is not kept anywhere.   │
 │                                        │
 │ Keep writing  Esc    Discard  y        │
 └────────────────────────────────────────┘
```

Focus on "Keep writing". Escape, `n` and Enter keep writing. `y` discards.
Whole at 40x15. When quitting asked, the second button says that it quits.

**After a try it says what became of it, and "may have been sent" comes
first** (B-6): where any earlier try may have gone it says that, whatever the
last one did.

### 4.5 Sending, and the outcomes

The review's screen, its title and top rows replaced. From, To, Cc, Subject
and the message stay under them, so the user can read what went.

```text
 Sending                         Sent
 Sending your reply ... 12 s     Reply sent
                                 Copy     Kept in Sent
                                 Answered The original is marked answered

 Sent, something failed after    Not sent
 Reply sent                      Not sent
 ! Do not send it again.         Nothing went to anybody. Your text is
 Copy     Not kept               kept while the reply is open.
        ! This text is the       p opens the review; you send from
          only copy. It is       there.
          lost when you          Esc goes back to the form.
          leave.                 mailctl said: (its words)
          mailctl said: (words)
 Answered ...

 Not sent, after an earlier try that may have been
 Not sent
 This try sent nothing.
 ! An earlier reply, at 14:02, may have been sent. Ask the recipient before
   you send again.
 Your text is kept while the reply is open.
 p opens the review; you send from there.
 mailctl said: (its words)

 May have been sent
 Your reply may have been sent
 ! Ask the recipient before you send it again. No copy is in Sent, and
   that says nothing about whether it went.
 If the recipient has it, discard this reply. If not, send it again from the
 form.
 Your text is kept while the reply is open.
 mailctl said: (its words)
```

**What to do next stands above mailctl's own words**, which can be long. The
outcome scrolls to the top, so its title and next step are on screen without
scrolling at 60x20.

**Two lines are worded anew** (B-10): "If the recipient has it", above, and
the form's status line afterwards, "May have been sent: ask the recipient
before you resend.", which is whole at 60 columns. Where `Y` is needed, `y`
says "y Send: an earlier reply may have been sent; Y sends anyway."

**The buttons are whole at 60x20** (B-1): each is as wide as its words, and
the one for `p` reads "Review  p". Three of them stand beside each other where
an address was refused or the connection failed.

### 4.6 Addresses and names

**The address comes first, always whole**, folded onto a second row rather
than cut. The name follows it in double quotes and is the part cut where
room is short. No name is ever shown without its address. This holds on the
form, the review, the outcomes and in every message.

**What comes from the message was written by a stranger**: `quote`,
`subject`, `author`, `to`, `others`, `others_left_out`, `unreadable`,
`others_unreadable`, and the same in a plan. No value from the API reaches
the terminal, a popup or the printed text by any way but these three.

**1. A one-line value goes through `one_line`.** Today it escapes control
characters (U+0080 to U+009F included), U+202A to U+202E and U+2066 to
U+2069, and makes any line break, U+0085, U+2028 and U+2029 included, a
space. It lets these through. Add them, each shown as its escape:

| Add | Why |
|---|---|
| U+061C, U+200E, U+200F | change the order in which text is read |
| U+200B, U+2060, U+FEFF | have no width, so two different values look alike |

Leave U+200C and U+200D out of it. They shape letters in Persian and join
emoji, and `one_line` draws every subject and name in the TUI. They cannot
disguise an address, since mailctl reads only ASCII ones. **An unreadable
entry is the exception**: it is no address, so there they are escaped too,
which can be the very thing that shows why it could not be read.

**2. A message body goes through `block`**, which gains U+2028 and U+2029,
each shown as its escape: today both pass. It gains nothing else. The marks
and joiners above are ordinary in Persian, Arabic, Hebrew and Thai text and
in the padding of newsletters, and escaping them would bury it. That is less
than `docs/API.md` advises, on purpose: nobody is to judge an address by the
body, and the overrides that reverse a whole run of text are escaped.

**3. The text box holds the quote, so it needs the same care.**

- **Before the quote is put in the box, each U+0085, U+2028 and U+2029 in it
  becomes a space.** Textual's text box ends a line at each of them, and gives
  back a plain line break. What stood after one would then stand on a line of
  its own **without `>`, and be sent as the user's own words**. Seen with
  Textual 8.2.8: `> hi`, U+2028, `pay him` becomes the lines `> hi` and
  `pay him`. A space keeps it on the quoted line.
- **The form therefore judges "changed" against its own starting text**, never
  against `quote`: mailctl knows only the `quote` it gave.
- The box draws each character `block` would escape as one visible stand-in,
  and leaves the text itself unchanged. The cursor must still stand where the
  text is shown, what is sent is what the plan shows, and no such character
  reaches the terminal. (Textual's `TextArea.get_line` is where a line is
  drawn from; the cursor's place is worked out elsewhere, so test both.)
- **To, Cc and "Another address..." do the same** (B-2): each character
  `one_line` would escape is drawn as one stand-in, and the field holds what
  was typed or pasted.

### 4.7 The password prompt during a send

The built prompt, with a line first that says where the reply stands:

- **no `message_sent` yet**: the reply has not been sent; the password is
  needed to send it. Escape sends nothing.
- **after `message_sent`**: the reply was sent. The password is needed only
  to keep the copy or mark the original. Escape skips that.

**Its last line must not read as sending the reply.** "Enter to send it" is
about the password; here it says that Enter uses the password.

Whole at 40x15: that line takes two rows at most. When the built "was not
valid text" line shows, it takes the first line's place. The prompt never
shows an earlier refusal during a send, since the outcome has shown it.

### 4.8 Account, the Sending group

After "Mark mail read when you open it", where `send` is offered, from
`account.sending` in the answer to `initialize`:

```text
 Addresses you can send from
   you@example.com        your mailbox's own
   sales@example.com      your host may refuse it until a setting is on
   me@elsewhere.example   your host's documentation says it refuses it
 To add one, list it in mailctl's send_as setting.
```

Read only; nothing in it takes the focus. An address is never cut: at 60
columns what the host says goes on the next row. What it says comes from
`documented`, in the words of the hint under From. Where `error` is not null
its `message` stands in place of the list, with a line saying that no mail
can be written until the setting is corrected and the TUI started again (B-3).
With no address and no error it says that none is known. `sending` is filled
even where `send` is false, so the group goes by `capabilities.send`, never by
whether there are addresses. Where an older mailctl sends no `sending`, there
is no group.

### 4.9 Keys

| Screen | Key | Does |
|---|---|---|
| Mail, list and message | `r` | Reply |
| | `R` | Reply to all |
| | `A` | Reply as the recipient, where offered |
| Form | `Ctrl+S` | Review |
| | `Ctrl+D` | Save as a draft (#544 - drafts) |
| | `Ctrl+E` | Edit in your own editor, from To, Cc and "Another address..." too (B-8) |
| | `F7` | Select all the text |
| | `Tab`, `Shift+Tab` | Next, previous part |
| | `Enter` | In To or Cc the next part; in the text a new line |
| | `Escape` | Stop, or Cancel |
| Review | `y` | Send |
| | `Y` | Send, after an earlier try that may have been sent |
| | `Escape` | Back |
| Not sent | `p` | Review it and send again, on a fresh plan; its button reads "Review" |
| | `f` | Go and fix the address that was refused |
| | `c` | Check the connection, where that failed |
| | `Enter`, `Escape` | Back to the form |
| May have been sent | `Enter`, `Escape` | Back to the form |
| Sent | `Enter`, `Escape` | Back to the message |
| Keep and quit questions (#544 - drafts) | `s`, `d` | Save as a draft; Discard, or quit without saving |
| | `y` | Quit, while a send is under way |
| | `n`, `Escape`, `Enter` | Keep writing, or stay |

Tab goes From, ("Another address..."), To, Cc, Reply to all, the text, Review,
Save (#544 - drafts), Cancel. The form opens in the text.

`Ctrl+E` and `Ctrl+S` must win over the text box's own keys. The box uses
`Ctrl+E` for the end of the line, as To and Cc do; `End` still does that.
`Ctrl+D` saves the reply as a draft ([drafts.md][drafts], #544 - drafts), and
deletes no character any more; `Delete` does.

## 5. Interaction model

### 5.1 The form

- **From** lists `from_choices` in the API's order, each address with a
  short tag: your mailbox's own, or sent to this address and the header
  that says so. Last comes **"Another address..."**, which opens a field to
  type one. The host does not tell mailctl every alias, so the list can
  miss one.
- **The hint under From** follows the choice:

| `documented` | The hint says |
|---|---|
| `allowed` | whose address it is, no more |
| `needs_host_setting` | the host may refuse it until a setting there is on |
| `not_allowed` | the host's documentation says it refuses this address; it can still be tried |
| `undocumented` | the host does not say whether it allows this |
| typed by hand | the review will say what the host documents |

- **To's cautions** are 3, 4 and 5 of section 5.4, in the same words but for
  how to go back. Each ends with what to do: change To, or type the address
  that could not be read. They come from `author`, `to`,
  `reply_to_unreadable` and `unreadable` in `mail.reply.start`.
- **`Ctrl+S` is dimmed** until the text is changed, and while the text is
  blank. Pressed, it says that nothing is written yet and puts the focus in
  the text.
- **`Ctrl+S` otherwise** sends `mail.reply.plan` with:

| Parameter | Holds |
|---|---|
| `uid`, `folder`, `uidvalidity` | as `mail.reply.start` returned them |
| `text` | the whole text box |
| `quote` | false, always, also where the original had no text |
| `from` | the address shown on the form, always. `as_recipient` is never sent, so what goes is what the user saw |
| `to`, `cc`, `to_all` | by the table in 5.2 |

- **While it waits** the form cannot be edited, and a key typed then is
  dropped.
- **The review opens only if the form is still the screen in front.** If the
  user has opened a menu or gone to another section, the plan is discarded,
  is not asked for again by itself, and the form says to press `Ctrl+S` again.
- **A refused plan** leaves the form as it was:

| Code | The form |
|---|---|
| `text_empty` | says that nothing is written yet, with the focus in the text |
| `address_invalid`, `no_sender` | says it under From, with the focus there |
| `recipient_unreadable` | says which places, under each field `fields` names, with the focus in the first of them (5.3) |
| `no_recipients` | says it under To, with the focus there, even where Cc has somebody |
| `uidvalidity_changed`, `no_such_message` | the error popup, and that the original is gone and the text is still here; `Ctrl+D` saves it as a draft ([drafts.md][drafts] 5.7, #544 - drafts) |
| any other | the error popup, as saving a filter does |

  A line under a field clears when that field changes.

### 5.2 To, Cc and "Reply to all"

**Cc shows who will get a copy, and the user can always edit it.** While the
box is ticked the form keeps Cc filled in, and says at once when it puts
somebody there because To changed.

**Every line pasted is taken** (B-4). In To and Cc a line break becomes a
comma and a blank, and empty lines, and commas and blanks round a break, are
dropped. In "Another address..." it becomes one blank. Line breaks at the
start or the end are dropped.

**What the form puts in Cc while the box is ticked:**

1. each of `others`, as `mail.reply.start` gave them;
2. **if the user has changed To, each address of the first `to` that To no
   longer holds.** The message asked for replies to them, so a reply to all
   should not drop them in silence. The first `to` is that of
   `mail.reply.start`.

From both it leaves out the address the reply is from. From 2 it also leaves
out each address whose `configured` in `from_choices` is true: the user's own.
All comparisons here leave capitals aside. An address Cc already holds is not
put in twice.

**When.** 1 as the box is ticked. 2 as the box is ticked, and each time the
focus leaves To; `Ctrl+S` pressed in To counts as leaving it. Not while the
user is typing there.

**When the form takes out again.** Unticking takes out everything the form put
in, and nothing the user typed. Somebody put back in To leaves Cc, if it was
the form that put them there. Somebody the user took out of Cc stays out until
they are put in To and taken out of it again, or the box is unticked and
ticked.

**The `!` row, caution 11**, stands under Cc from the moment 2 puts somebody
there until they are gone from Cc or are back in To. So whoever is missing
from Cc was taken out by the user, or is named by a row of its own (5 or 9).

**Whether To or Cc "holds" an address** is judged by its pieces between commas
and semicolons: a piece that is the address, or that ends with it in `<` and
`>`. A field with a quote, a parenthesis or a backslash in it is taken to hold
nobody, since a comma there may separate nothing. A miss does no harm: the
person goes in Cc too, and mailctl then keeps them in To alone.

**What goes to `mail.reply.plan`:**

| Reply to all | To | Cc | `to_all` | `cc` |
|---|---|---|---|---|
| not ticked | either | empty | false | left out |
| not ticked | either | not empty | left out | the field |
| ticked | as opened | exactly what the form put there | **true** | left out |
| ticked | as opened | edited | left out | the field |
| ticked | changed | either | left out | the field |

`to` is the field where the user changed To, and is left out otherwise.
"Edited" means that the user has added or taken out anything: ticking the box
after typing a name in Cc leaves it edited, since `to_all` would lose that
name. An address typed back as it was is not an edit. Cc with nothing left in
it, where the table says "the field", is `[]`.

**Editing starts from what would have gone anyway.** With To as it opened,
`others` less the From is exactly the Cc that `to_all: true` gives, so taking
one person out changes nothing else.

**`to_all: true` never goes with a To the user changed.** It would make Cc
from the original's To and Cc alone, and drop whoever was only in its Reply-To
or From. What the form puts in Cc is never less than that list (S-14). The one
cost: To and Cc sent as fields carry addresses without names.

**A field is sent as a list of one string, as typed.** First the form drops
blanks, commas and semicolons from its end, since a comma left there would be
refused as an address that cannot be read. A field with nothing left is sent
as `[]`, never `[""]`.

**The address the reply is from** is taken out of the two lists above, and out
of `others_left_out`, each time From changes, and what it kept out comes back
when it changes again. An address typed by hand counts once its field is left.
Only what the form put in Cc is touched, never what the user typed. (An
address in `from_choices` is never in `others`: the API has left it out
already.)

**The rows under Cc**, while "Reply to all" is ticked, are cautions 5, 9 and
11 of section 5.4, the first two from `others_unreadable` and
`others_left_out`. A person in 9 whom the user has typed in Cc is named in it
no longer. With `others`, `others_unreadable` and `others_left_out` all empty,
ticking adds nothing and says that there is no one else.

### 5.3 An address that cannot be read

`recipient_unreadable` never repeats the address: it may be a password typed
in the wrong field. `fields` is `{"to": [...], "cc": [...]}`, places counted
from 1 across the whole field.

- The line under the field gives the places in words: "The 2nd address in Cc
  can't be read." It also fits a place with nothing in it, as between two
  commas, and two addresses with no comma between them.
- **Where the field holds none of `"`, `(`, `)`, `<`, `>` and `\`**, places
  are the pieces between commas and semicolons, and the form selects the
  first bad one. Otherwise it gives the number alone, and the cursor goes to
  the start of the field: it never points at a guess.
- The TUI puts the address in no message, popup or log. It is on screen in
  the field, where the user typed it.

### 5.4 What the review cautions

Each is a `!` row, directly under the row named here. None stops the reply.
Each one the user can act on says how.

| # | Under | When | Says |
|---|---|---|---|
| 1 | the title | an earlier try may have been sent | ask the recipient; the only one that asks for `Y` |
| 2 | From | `from.documented` is `not_allowed` | the host's documentation says it refuses this; `from.reference`; go back to choose another |
| 3 | To | To is as the message filled it in, and the set of its addresses is not the set of `author`'s, capitals aside | who wrote it, and that the message asks for replies elsewhere; go back to change To. Where no author can be read, says that |
| 4 | To | `reply_to_unreadable` | the address asked for cannot be read, so it goes to the writer |
| 5 | To or Cc, by `unreadable_in` | `unreadable` | who it will not go to, shown safely; go back to type them, unless they have been |
| 6 | To | `only_to_self` | it goes to nobody but the user |
| 7 | From | `from.header` is not null and `from.configured` is false | the message says it was delivered to this address, with the header in brackets, so it looks like the user's; if it is not, go back to choose another |
| 8 | Copy | `copy.reason` is not null | no copy will be kept, and why |
| 9 | Cc | `left_out` | in this order: who will not get the reply; that the message says it was delivered to them, so the address looks like the user's; if it is the user's, do nothing; if it is somebody else's, add it to Cc; the header, in brackets |
| 11 | Cc | the form put an address in Cc because To changed (5.2), and it is in the plan's `cc` | that the message asks for replies there or, of somebody who wrote it, that they did, each their own reason; take them out if they should not get this reply |

There is no caution 10: the third version's is replaced by 11.

Under From, 2 comes before 7. Under To, 3, 4, 5, then 6. Under Cc, 5, 9, then
11.

**Several people under one caution** share its words: a row for each address,
then the words once. The header in 9 is the `header` of the same address in
`from_choices`; where two people have different ones, each stands by its
address.

**`send_as` is explained once**, at the end of the last of cautions 7 and 9,
on the form and on the review: list the address there and the caution does not
come back, which counts from the next start. It stands last, because mailctl
reads the setting only as it starts. It must not read as something to do
before sending.

**7 and 9 say what the message says, not what happened.** The header can be
forged, so "the message says it was delivered there", never "it was".

**A plan asked for with `cc` says nothing of who a reply to all would leave
out**: its `left_out` is empty, and its `unreadable` holds nothing for a field
that was given. So where "Reply to all" is ticked and `cc` was sent, the
review takes these from `mail.reply.start`:

- caution 9 from `others_left_out`, less whoever is in the plan's `to`, `cc`
  or `from`;
- caution 5 for Cc from `others_unreadable`. It is a `!` row as on the form:
  the same entry is the same kind of row in both places. Nobody can tell
  whether the user has typed them since, so its words allow for that.

With "Reply to all" not ticked, neither is shown. Where the user changed To,
cautions 3 and 4, and 5 for To, are gone: they chose who gets it.

**Plain rows, never `!`**: the host may refuse the address until a setting
is on; the own-address note; an original that will not be marked answered. A
mark on every reply from an alias would teach users to skip the marks.

An ordinary reply from an alias that the user listed in `send_as` therefore
has no `!`. From an alias not listed there it has one, number 7, and its
words say how to be rid of it. A reply to all from the mailbox's own address
to a message sent to such an alias has one too, number 9, with the same cure.

**Answering a message the user sent themselves** never names them as somebody
left out: 9 never lists an address whose `configured` is true, and 11 leaves
them out. An alias that `send_as` does not list is not known to be theirs, and
can still be named.

### 5.5 The send

- **`y` works only once the review is on screen.** A `y` typed ahead of it
  sends nothing. One `y` sends one `mail.reply.execute`; later ones do
  nothing. **It takes no `y` and no `Y` until it has stood for one second with
  no key typed**, and says so ([drafts.md][drafts] 4.7 and 5.5, #544 -
  drafts).
- **A key typed after a quit key belongs to the quit question.** `Ctrl+Q`
  then `y`, however fast, never sends a reply.
- **Where caution 1 stands**, the button and the tip show `Y`. A pressed `y`
  sends nothing and says why, and that `Y` sends.
- **The TUI sends `mail.reply.execute` exactly once for one plan, whatever
  comes back.** The first answer to it is the only one that counts, and it is
  judged by 5.6 before anything else in the TUI acts on it.
  - **The app's password loop must not run for it.** `logging_in` in `app.py`
    repeats any request that is refused with `auth_failed` after a prompt.
    Here the plan is used up, so the second answer would be `plan_unknown`,
    which says nothing of the first, and the user would be shown the wrong
    reason. The refusal goes to the outcome; `p` there makes a new plan, and
    mailctl asks for the password again by itself.
  - **`retry.py` must not run for it either**: it is a write. It must also be
    marked as one, since a screen that is left stops its reads and lets its
    writes finish.
  - This holds for any method that sends mail, so `mail.send.execute` comes
    under it when the TUI gains one.
- **`message_sent` counts only for this send**: its `request` is the id of the
  execute. The app's present event hook passes the document on without it.
- **Escape does not end the wait.** The built waits give the screen back at
  once when stopped. This one goes on until its answer comes, since only that
  says whether the reply went.
- **Before `message_sent`**, the wait shows its seconds, and that Esc tries
  to stop it; the menu entry has the same words. Escape sends one
  `$/cancelRequest`. The screen stays, saying that it is trying to stop, until
  the answer comes. No word there may read as stopped, or as not sent.
- **After a minute** it also says that a server can take up to ten minutes
  over a message and that this can be normal. The user may look round the
  other sections, but mailctl answers one request at a time, so what they
  ask for there waits for the send. The words must say both.
- **After `message_sent`**, the title says the reply was sent and the wait
  line says mailctl is keeping the copy. Escape is dimmed; pressed, it says
  the reply was sent.
- **A stop that came too late** is answered with a result. The outcome is
  "Sent", and its first line says it was sent before it could be stopped.
- **A password prompt** opens over it as in 4.7. Declined before the send,
  the outcome is "Not sent". Declined after, it is "Sent, something failed
  after", and a second prompt may follow for the mark.
- **From another section**, when the send ends the status line there says
  how, in a word, and that Mail has the rest. The outcome waits in Mail.

### 5.6 The outcomes

Decide in this order. The first that fits is the outcome.

| # | What arrived | Outcome |
|---|---|---|
| 1 | a result | Sent |
| 2 | an error with `data.sent` true, or any error or end of mailctl after `message_sent` | Sent, the rest unknown |
| 3 | an error with `data.sent` false | Not sent |
| 4 | an error with no `sent` in its `data`, whatever its code | Not sent |
| 5 | anything else: `data.sent` null or any other value, or mailctl ending with no `message_sent` | May have been sent |

Row 4 is the API's promise: such an error stopped before the send began. It is
safe for `plan_unknown` only because no plan is executed twice. **`null` and
absent are not the same**: `null` is row 5. Code that reads both as "no value"
tells a user that a reply which may have gone did not. Row 5 is the default,
so an answer the TUI does not understand is never read as "not sent".

**An outcome takes no key but the quit keys for one second after it is
drawn**, and drops those typed, so an Escape meant to stop the send cannot
dismiss what it became. If the user was in another section, the second
starts when the outcome is first seen. **Leaving an outcome that has a `!`**
puts it in one line on the tip row of the screen behind it.

**Sent.** Copy and Answered each say what happened, from `kept` and
`marked`:

| Value | The row says |
|---|---|
| true | kept in FOLDER; marked answered |
| false, planned so | why, as the review did; no `!` |
| false, with `error` | `!`, and `error.message` |
| null | `!`, that it may or may not be there, and `error.message` |

The planned reasons are `no_mail_connection`, `no_sent_folder`,
`sent_folder_missing` and `sent_folder_parent_only` for the copy, and
`mark_unsupported` for the mark. The writer words each. One the TUI does not
know is said without its code: that it was not kept, or not marked.

Any `!` puts "do not send it again" first. Where no copy was kept, planned
or not, the outcome says the text shown is the only copy and goes when the
user leaves. There is no way back to the form and no send key. On leaving,
the message shows "Answered" if `marked` is true. The TUI sets that in what
it holds and reads nothing again.

**Sent, the rest unknown.** As above, with both rows saying nobody knows.

**Not sent.** That nothing went, and the text is kept until the user quits;
then what to do; then mailctl's own words.

- **After an earlier try that may have been sent, or a reply already sent**
  (5.8), it says so first: that *this* try sent nothing, and that the earlier
  one may have gone, or went, and when. "Nothing went to anybody" is never
  said then. For the first it says to ask the recipient.
- `p` makes a fresh plan with the same values and shows the review, and its
  words say that: "opens the review", never "tries again". Nothing is
  sent without another `y`, or `Y` where caution 1 stands.
- `f` goes to the form with the field to fix focused:
  - `sender_refused`: From, with its list open;
  - `recipients_refused`: To or Cc, whichever holds the first address in
    `fields.recipients`, with a `!` row under each field naming those of it
    that were refused.
- A password refused or declined names `p` as the key that asks again. Where
  mailctl has the password from a setting, it says to correct it, quit, and
  start the TUI again, and that quitting prints the text in the terminal
  (5.7), so nothing written is lost.
- `connection_failed` and `tls_failed` offer the check of the connection.
  **That check does not try the server that sends mail** (section 12), so the
  outcome says that it can come back clean and the send still fail. Closing it
  returns to this outcome.
- `message_unsafe` and `send_refused` say what mailctl says, and offer `p` and
  the way back to the form.
- After a stop by the user it says that the user stopped it.

**May have been sent.** No `p`, no `y`. Enter or Escape goes to the form.

### 5.7 Quitting during and after a send

- **During a send** quitting asks once, whichever section is up. The
  question says that the reply is being sent, or that it was sent and its
  copy may not be kept. Only `y` quits. If the outcome arrives first, the
  question closes by itself and nothing quits.
- **Quitting from an outcome** asks where the text would go back to the form
  ("not sent", "may have been sent"), and the question says that the text will
  be printed where the user quits without saving (#544 - drafts). From "sent"
  it asks nothing. **Where any earlier try may have gone the question says
  that** (B-6), whatever the last one did.
- **After a quit during a send, from an outcome, or from the form after
  one**, the TUI gives back the terminal and prints one line: sent, not
  sent, or may have been sent. During a send it decides by 5.6 only once
  mailctl has ended, so an answer or a `message_sent` that arrives while it is
  closing counts. The TUI waits up to 5 seconds for a change today, and then
  ends mailctl; that end is "may have been sent" with no `message_sent`.
- **The line tells of the earlier try too** where 5.8 still remembers one.
  After a try from this form, one that may have gone comes first, as in the
  question (B-9): the line is then "may have been sent", followed by the words
  that an earlier reply may have been sent, and when. "Not sent" is followed
  by when a reply was already sent, where one was.
- **It prints the text too, under that line**, where quitting would lose it:
  - the outcome was "not sent" or "may have been sent", whether the user
    quits from there, from the form after it, or during the send;
  - the reply was sent and no copy was kept, and the user quits from that
    outcome.

  The text is what the text box held, or the plan's `body` for a sent
  reply, made safe as `block` does.
- **A form never sent from prints nothing.** The question said what is lost.

"Not sent" or "may have been sent", left for the form and then discarded
with `d`, prints nothing either: the user threw the text away.

### 5.8 What the TUI remembers about a message

Until the TUI ends, for each message by folder, UIDVALIDITY and UID, it keeps
three things **apart**. Each that is there stands as a line under the form's
title, in this order.

| Kept | Set by | The form says | The next review |
|---|---|---|---|
| may have gone, and when | an outcome "may have been sent"; the latest time | `!`, an earlier reply may have been sent, and when | caution 1, and `Y` |
| already sent, and when | "sent" with the mark failed or unknown | `!`, a reply was already sent, and when | the same line with its `!`, and `y` |
| last try not sent | "not sent" | the last try was not sent | as usual |

- **"Not sent" never clears or replaces either of the first two.** It says
  what became of one try, and nothing about the one before. So caution 1 and
  `Y` stand on the review that `p` opens, on the one after the form, and after
  the form has been closed and opened again.
- "Last try not sent" goes when the form is closed or another try is made.
- **Only a reply to that message that is known to have been sent clears
  them**: all three, and then the second is set again if its mark failed or is
  unknown.
- Discarding the text clears nothing but the third.

The second is there because nothing else in Mail would show that the message
was answered.

### 5.9 mailctl stops

The built "mailctl stopped" screen opens over whatever is up. With a reply
open it also says that the text is kept until the user quits, and during a
send it gives the outcome by 5.6. With a reply open it also waits until nobody
has typed for a second, and takes no key but `Ctrl+Q` and `Ctrl+C` for its
first second ([drafts.md][drafts] 5.1, #544 - drafts). After `Ctrl+R`:

- a form is as it was, its text and fields kept. One still opening closes to
  the message;
- a review is closed back to the form, since its plan went with mailctl;
- a send shows its outcome.

### 5.10 After a login refused inside a result

A result is a success, and can still hold a refused login: `copy.error` or
`answered.error`, with the code in `fields.met`. `retry.py` looks only at
errors, so today it would take such an answer as proof that the password
**works**. It must count as a login not accepted where `met` is any of:

- `auth_failed`, `password_declined`, `credentials_not_ascii`,
  `credentials_not_utf8`;
- `connection_failed` or `tls_failed`: nothing there says whether the login
  was sent, so it may have been, as `retry.py` already reads them.

Then, as after any other refused login, the folder refresh stops, no read is
retried by itself, and the screens left unread do not read again on their own.
The password is not sent again until the user does something that needs it,
and the prompt then says that the last one was refused, where it was.

**The outcome does not change**: it is "Sent", with a `!` on the row that
failed. Nothing about the login may put "not sent" on screen.

### 5.11 Documents

The TUI's README lists replying among what the TUI does, and its key tables
hold those of 4.9. `docs/TUI.md` has a section on replying: the three ways to
start, how To, Cc and "Reply to all" work together, and what each outcome
means.

### 5.12 The user's own editor

`Ctrl+E` runs `$VISUAL`, else `$EDITOR`. With neither set it is dimmed and
says how to set one. The published image has none, so writing in place must
be enough by itself.

- **The file** holds what the text box holds, the quoted original included,
  with the two empty lines first, so an editor that opens at the top opens
  above the quote. It is UTF-8, in a directory only the user can open,
  readable by the user alone, and named so an editor sees plain text. It is
  removed on return, but for the cases in the table.
- **The command** is split into words as a shell would, so `code --wait`
  works, and run without a shell.
- **While it is open** the TUI gives up the terminal, draws nothing and asks
  the API for nothing by itself. `Ctrl+C` belongs to the editor: it ends
  neither the TUI nor mailctl.
- **On return** the form is redrawn at the terminal's present size, with the
  focus in the text. Whether the text is "changed" is judged against how the
  form opened, never against the file.

| The editor | The text box | It says |
|---|---|---|
| ended with 0, file changed | the file's text, as one step `Ctrl+Z` undoes | that the text was taken |
| ended with 0, file unchanged | as it was | nothing; if it came back within a second, that an editor in its own window must be told to wait |
| ended with 0, file now blank | as it was, until answered | asks whether to use the empty text. `y` takes it, and `Ctrl+Z` still brings the text back. Escape, `n` and Enter keep the text |
| ended with another status | as it was | that the text is unchanged. If the file differs it is kept |
| could not be started | as it was | which command, and why |
| left a file that is not UTF-8, or none | as it was | why. A file that cannot be read is kept |

**Whenever a file is kept, a popup gives its whole path**, folded and never
cut. It stays until it is closed; the tip row is too short and too brief for
it. One newline an editor adds at the end does not count as a change.

## 6. Decisions

- **S-1. The quoted original is in the text box**, as agreed on #486. Users
  trim a quote and answer between its lines. *Beat:* the first version's
  quote added by mailctl, which allowed neither.
- **S-2. No separate view of the original.** The quote in the box shows it,
  and `Ctrl+Z` brings back what was trimmed. *Beat:* the first version's
  `Ctrl+T`, a second thing to scroll and to explain.
- **S-3. Every caution is a row, never a block.** The operator, 2026-12-28.
  *Beat:* the agreed design's dimmed entries for another domain.
- **S-4. `y` sends; Enter never does. `Y` only after a try that may have
  gone.** A capital already means "this cannot be undone" here, and a second
  copy is the one harm the user can still prevent. *Beat:* `Y` for every
  send, which would wear it out.
- **S-5. A `!` is for what is unusual in this reply.** What is true of every
  reply from an alias is a plain row.
- **S-6. A caution stands by its row.** *Beat:* one block of them, which
  makes the reader match each to its address.
- **S-7. Escape during the send waits for the answer.** Elsewhere Escape
  gives the screen back at once. Here the answer decides whether the user
  may send again.
- **S-8. Unknown means may have been sent.** A needless question to the
  recipient costs less than a second copy.
- **S-9. The address before the name, everywhere, and no names in To and
  Cc.** The sender chose the name. Untouched, those fields are not sent back,
  so mailctl still puts the names in the reply itself. *Beat:* "Reply to Ann
  Buyer" as the agreed title.
- **S-10. `A` is hidden where it does not apply but answers when pressed.**
  It keeps D23 and R30 and still explains itself. *Beat:* a silent key.
- **S-11. The user's words outlive every failure**: a kept editor file, a
  question before an empty text is taken, the text printed after a quit.
- **S-12. The form opens before its data.** *Beat:* waiting in Mail, where a
  user already typing would move or delete mail.
- **S-13. The TUI reads no address list itself.** It passes To and Cc as
  typed, less what is trailing, and mailctl says what it cannot read. Counting
  an address or selecting a bad one is done only where the field is plain
  enough that no reader could disagree (5.3). *Beat:* a second reader of
  addresses that could disagree with the one that sends.
- **S-14. The form keeps Cc filled in, in sight, and the user edits it.** What
  is on the form is what goes, and a person moved from To is named as it
  happens, not at the review. *It loses nobody that `to_all` would add*: with
  a new To, `to_all` gives the original's To and Cc, less the user's own
  addresses and the new To. Whoever of those is not in `others` was in the
  first `to`, and the form puts those in. (Read in `others_beside` in
  `compose.py`, and tried on every case of four addresses.) *Beat:* the third
  version's `to_all` with a new To, which loses whoever was only in the
  Reply-To or From; locking Cc while the box is ticked; and planning with
  made-up text to learn the list.
- **S-15. A person left out for a header is a `!`, with both ways out.** The
  sender could have forged the header to drop somebody. It usually is the
  user's own alias, and then nothing need be done now, so `send_as` comes
  last.
- **S-16. The quote is changed as little as keeps it a quote.** Three
  characters become spaces, because the text box would turn them into the
  user's own lines. *Beat:* putting `>` on the new line, which the original
  did not have either and which makes the cursor's lines and the message's
  differ; and leaving them, which puts words in the user's mouth.
- **S-17. Bodies are made less safe than names, on purpose** (4.6). A name
  says who somebody is, and a body does not.
- **S-18. "No `sent`" is "not sent", as the API promises.** *Beat:* the second
  version's "may have been sent" for an unexpected failure without it, which
  would ask the user to bother the recipient over a send that never began.
- **S-19. What may have gone is forgotten only when a reply is known to have
  gone.** *Beat:* the last outcome replacing the one before it, by which one
  failed try would clear the warning about a possible second copy.
- **S-20. "Send anyway" for any `!`, `Y` for one.** The words cost nothing and
  say that there is something to read. The capital is kept for the one harm it
  can still prevent (S-4).

## 7. Content slots

Lengths are columns at the narrowest size where the slot must be whole.
"mailctl" and API words are shown as they come. No slot names a protocol, a
host, a filter language or another mail client, and none is worded as
another client words it.

**The limit of a caution is for its fixed words.** Each address it names has a
row of its own beside that, folded if it must be, and is never cut to make the
words fit.

| Slot | Must say | Longest |
|---|---|---|
| `menu-reply`, `menu-all`, `menu-as` | the action; for `as`, the address | 40 |
| `menu-review`, `menu-edit`, `menu-cancel` | the action | 30 |
| `a-not-offered`, `a-unknown` | why `A` does nothing; `r` replies | 58 |
| `sent-to` | the address and its header | 1 row, folds |
| `form-opening` | the reply is being opened | 40 |
| `form-title` | whom it answers | 1 row, folds |
| `from-hint-*` | the five of 5.1 | 2 rows of 48 |
| `form-tip` | the editor key, and `F10` | 58 |
| `form-empty` | nothing is written yet | 58 |
| `form-not-sent`, `form-maybe`, `form-sent` | the lines of 5.8 | 56 |
| `field-*` | the refusals of 5.1, under a field | 2 rows of 48 |
| `field-place` | which places in To or Cc can't be read (5.3) | 2 rows of 48 |
| `cc-nobody-else` | there is no one else to add | 58 |
| `start-setting` | correct `send_as`, quit, start the TUI again | 3 rows of 56 |
| `no-editor` | which variable to set | 58 |
| `editor-*` | the rows of 5.12 | 58 |
| `editor-empty` | use the empty text? the two answers | 3 rows of 36 |
| `editor-kept` | the file is kept, and its path | a popup; folds |
| `review-title` | asks whether to send | 40 |
| `note-host`, `note-own` | the two plain From rows | 3 rows of 48 |
| `cc-nobody` | nobody is in Cc | 20 |
| `caution-1` to `caution-6`, `caution-8`, `caution-11` | section 5.4 | 3 rows of 48 each, and a row for each person |
| `caution-7`, `caution-9` | section 5.4 | 4 rows of 48 each, and a row for each person |
| `send-as-once` | the sentence on `send_as`, at the end of 7 or 9; once on a screen | 3 rows of 48 |
| `send`, `send-anyway` | the button, without and with a `!` on the review | 20 |
| `more-people` | how many more, and that all are below | 48 |
| `review-tip` | how many to check, how many below the screen, the keys | 58 |
| `use-capital` | why `y` did nothing, and that `Y` sends | 58 |
| `try-to-stop` | the menu entry, and the words beside the wait | 30 |
| `sending`, `stopping`, `keeping` | the three waits; `stopping` says it is trying, never that it has stopped | 40 |
| `sending-long` | can be normal, up to ten minutes; other sections open, but wait | 3 rows of 56 |
| `sent`, `maybe`, `not-sent` | the outcome, as a title | 40 |
| `sent-too-late` | it was sent before it could be stopped | 56 |
| `do-not-resend` | do not send it again | 56 |
| `ask-recipient` | ask before sending again; Sent proves nothing | 3 rows of 56 |
| `not-sent-kept` | nothing went; the text is kept while the reply is open | 2 rows of 56 |
| `check-not-sending` | the check does not try the server that sends | 2 rows of 56 |
| `quit-prints` | correct the password setting, quit, start again; quitting prints the text in the terminal | 3 rows of 56 |
| `not-sent-earlier` | this try sent nothing; an earlier one may have gone, or went, and when | 3 rows of 56 |
| `again-shows-review` | `p` opens the review, and the user sends from there | 40; 2 rows of 56 where a password is asked for first |
| `only-copy` | the only copy; it is lost when you leave | 2 rows of 48 |
| `after-*` | an outcome's `!` in one line, once it is left | 58 |
| `discard-*` | the question, what is lost, two buttons | 36 |
| `quit-sending`, `quit-sent` | what quitting now risks | 3 rows of 36 |
| `password-before`, `password-after` | where the reply stands | 2 rows of 36 |
| `password-enter` | Enter uses the password; what Escape does | 36 |
| `exit-sent`, `exit-not`, `exit-maybe` | the line printed on quitting | 78 |
| `exit-earlier` | an earlier reply may have been sent, or was, and when | 78 |
| `account-sending`, `account-none` | the heading; how to add an address | 56 |
| `account-error` | no reply until the setting is corrected and the TUI started again | 2 rows of 56 |

## 8. Departures from the agreed design

### 8.1 The design

| Agreed on #486 | Here | Why |
|---|---|---|
| Subject can be edited | shown | the operator: read-only on a reply for now, and `mail.reply.plan` takes none |
| An address on another domain is dimmed; `A` opens on the mailbox's own | usable, with a caution | the operator, 2026-12-28: never blocked |
| "sent as X, not Y" on the review | the own address may still be visible | the operator, 2026-12-28 |
| No stop is offered once sending begins | offered until `message_sent` | the API can stop it until then |
| Keys on an action line and in a footer | in the menus, `?`, `Ctrl+P` and "Sent to" | the TUI as built has neither |
| Title names the sender | names the address first | S-9 |

### 8.2 Its acceptance checks that this departs from

To record on #540. Every other check that names replying stands as written.

| Check | What it asks | What holds here |
|---|---|---|
| R10 | nothing is sent without `y` | after a try that may have been sent, `Y` and not `y` |
| R15 | Escape during a wait gives the screen back at once | during a send the screen stays until the answer; a late stop says "sent before it could be stopped" |
| R28 | From comes first on the review | the caution about an earlier try stands above it |
| R28 | the first lines are shown | the whole text is |
| R28 | a From other than the mailbox's own is said in words, "not Y" | the words say that Y may still be visible |
| R28 | once sending, no stop is offered | one is, until `message_sent` |
| R29 | `q` with typed text asks | `q` in a text field is a letter; it asks from outside one, as `Ctrl+Q` does everywhere |
| R30 | `A` is in none of the footer, the action line, `Ctrl+P` | in none of the menus, `?`, `Ctrl+P` and the tips; pressed, it says why |
| R30 | the action line reads "A Reply as ..." | the Message menu does, and the "Sent to" line names the key |
| R30 | on another domain with no login, `A` opens on the mailbox's own address with "Needs a login on ..." | it opens on that address with a caution |

## 9. What the form relies on in the API

Read `docs/API.md` for the whole contract. These are the facts the design
turns on, each checked at `a86b891`.

### 9.1 `mail.reply.start`

Takes `uid`, `folder?` and `uidvalidity?`. A read: no plan, nothing sent,
nothing marked read. It returns `{"version", "reply"}`:

| Field | Holds |
|---|---|
| `folder`, `uid`, `uidvalidity` | the message it answers |
| `author` | who its From names, `{"name", "address"}` each; may be empty |
| `from_choices` | `{"address", "own", "configured", "header", "documented", "reference"}` each: those the message was sent to first, then the mailbox's own, then the `send_as` setting's; may be empty |
| `to` | whom the reply goes to unless told otherwise; may be empty |
| `others` | whom `to_all` adds in Cc, **for that `to`** |
| `others_left_out` | whom `to_all` leaves out only because a delivery header names them |
| `unreadable`, `others_unreadable` | text that could not be read as an address, for `to` and for `others` |
| `reply_to_unreadable` | true where the address asked for could not be read, so `to` is the author |
| `subject` | the reply's subject |
| `quote` | a string ending in a line break, or `null` |

- Refused as `mail.view` is, and with `unsupported` and `setting_invalid`.
  **Never** with `no_sender` or `no_recipients`: the lists are empty instead.
- It does not return the original's whole To and Cc.

### 9.2 `mail.reply.plan`

- `to` and `cc` are lists of strings, each one address or several separated by
  commas or semicolons. `null` or absent means not given.
- An empty string, a blank one, and nothing before or after a separator are
  places that cannot be read: `recipient_unreadable`, before anything is read
  from the server. `to: []` is `no_recipients`, whatever `cc` holds.
- `cc` with `to_all: true` is `-32602`.
- With `to` and `to_all: true`, Cc is everyone in the original's To and Cc,
  less the user's own addresses, the From, and whoever is in the new To.
  **Somebody who was only in its Reply-To or From is in neither.** The form
  never asks for this (5.2).
- Everyone given is kept, even the user's own address. Somebody in both To and
  Cc ends up in To alone, so Cc on the review can be shorter than the field.
- `reply_to_unreadable` is false where `to` was given. `left_out` is empty
  unless `to_all` is true. `unreadable` holds nothing for a field given.
- With `quote` false, a `text` that is only the untouched quote is
  `text_empty`. mailctl cannot tell where the form changed the quote, so the
  form checks first.

### 9.3 `mail.reply.execute`

- A result always has `sent` true. `copy` is `{"kept", "folder", "reason",
  "error"}` and `answered` is `{"marked", "reason", "error"}`.
- An error's `data.sent` is false, `null`, true or absent (5.6).
- The plan is used up as the execute begins, whatever becomes of it.
- A cancel works until the reply is handed over, the login before it included.
- mailctl forgets a typed password that was refused, inside a result too, and
  asks again at the next request.

### 9.4 `account.sending`, in `initialize`

`{"addresses": [{"address", "own", "documented", "reference"}], "error"}`.
The addresses have no `configured`: every one is. `error` is `null` or
`{"message", "code", "fields"}`, and then `addresses` is empty.

## 10. Changes

### 10.1 From the third version to this one

| Where | Change | Reason |
|---|---|---|
| 5.2, 4.1, S-14 | with To changed, the form itself puts whoever was in the first To in Cc, says so at once, and sends `cc` | the third version said that `to_all` with a new To loses nobody. It loses whoever was only in the Reply-To or From |
| 5.2, 4.3, 7 | gone: the "listed again" row, the "added to Cc" row, and caution 10 | nothing is worked out behind the form any more |
| 5.4 no. 11 | new caution, on the form and the review | names who was moved to Cc |
| 5.8, 5.6, 5.7, S-19 | "not sent" no longer replaces "may have been sent" or "already sent"; the outcome and the printed line tell of both | one failed try would have cleared the warning about a second copy |
| 5.4 nos. 7 and 9, S-15 | reworded and reordered, the header last | `send_as` read like something to do before sending |
| 5.4, 7 | `send_as` explained once; limits are for fixed words, with a row for each person | three rows could not hold the words and the people |
| 4.3, S-20 | "Send anyway" with any `!`; the keys as before | the button said "Send reply" beside a caution |
| 5.6, 7 | quitting prints the text, in place of "copy the text first" | the terminal gives no good way to copy, and 5.7 prints it already |
| 5.4 no. 3 | the set of To against the set of authors | two authors and no Reply-To gave a false caution |
| 5.4 no. 5 | a `!` on the review as on the form | the same entry was two kinds of row |
| 3.3, 5.5, 7 | "Try to stop", and "trying to stop" | "Stop" promised what may not happen |
| 4.5, 5.6 | `p` "shows the review again" | "tries again" read as sending |
| 11 | checks 11, 30, 31, 32, 39, 41, 43, 44, 47, 59, 67 to 69, 71, 76 and 80 changed; 82 to 90 new | the rows above |

### 10.2 From the second version to the third

What the table above has since replaced is left out.

| Where | Change | Reason |
|---|---|---|
| 5.4 no. 9, 5.2 | caution 9, people left out for a delivery header | new in the API: `others_left_out`, `left_out` |
| 5.4 | after `cc` is sent, cautions about Cc come from `mail.reply.start` | the plan's `left_out` and `unreadable` say nothing then |
| 5.2 | the chosen From is taken out of `others` and `others_left_out` | the API leaves that to the client |
| 5.1, 5.3 | `recipient_unreadable`, by place, in place of `recipient_invalid`, by text | the API never repeats the address |
| 5.2 | blank fields are `[]`, and trailing separators are dropped | the API refuses `[""]` and a trailing comma |
| 5.1 | `text_empty` as a refusal of the plan | the API can answer it |
| 2.1 | `setting_invalid`, and a method not known, from the start | the API can answer them |
| 2.1, 5.12 | two empty lines above the quote, not one | with one, the user's last line touches the quote |
| 4.6, S-16 | U+0085, U+2028 and U+2029 in the quote become spaces | the text box would break the quoted line there, and the rest would go as the user's own words |
| 4.6 | `block` gains U+2028 and U+2029 | they pass today |
| 4.6 | `one_line` gains U+061C, U+200B, U+200E, U+200F, U+2060 and U+FEFF, but not U+200C or U+200D, which are escaped in an unreadable entry alone | it draws every subject, and those two are ordinary in Persian and emoji |
| 5.5 | the one send spelled out: the password loop, the retries, the `request` of `message_sent`, the wait after Escape | read in `app.py`, `retry.py` and `frame.py`: each would break it as built |
| 5.6, S-18 | an error with no `data.sent` is "not sent", whatever its code | the API's promise |
| 5.6 | the planned reasons listed; `message_unsafe`, `send_refused` | read in the API |
| 5.6 | the check of the connection says that it does not try the sending server | it does not |
| 5.7 | what counts while mailctl is closing | the TUI waits 5 seconds and then ends it |
| 5.10 | `fields.met`: which codes, and that nothing reads again by itself | today such a result counts as a login that worked |
| 4.8 | Account goes by `capabilities.send`, and says what a bad `send_as` stops | `sending` is filled either way, and the start is refused |
| 5.11 | documents | the README says that the TUI sends no mail |
| 9 | what the form relies on, in place of the brief for the change | the change is merged |
| sections 5.4 to 5.10 | renumbered; 5.2 and 5.3 are new, and the editor, which was 5.2, is 5.12 | room for the new ones |

<!-- The checks keep their numbers across the headings: tests name them. -->
<!-- markdownlint-disable MD029 -->

## 11. Acceptance checks

**[changed]** marks a check whose meaning changed in the third version, and
**[new]** one that was new there. **[v4]** marks one changed or new in this
version, whatever it was before. Checks 1 to 66 keep their numbers. "R"
numbers are those of the design agreed on #486, and none has moved.

Against the stub API unless a check says otherwise. "The log" is what the
stub records under `seen`. The base scene: `send` true; mailbox
`you@example.com`; message 41 from `ann@shop.example`, no Reply-To,
`sent_to` `sales@example.com` by `Delivered-To`, `own` false,
`needs_host_setting`, and listed in `send_as`.

**The stub needs**: `mail.reply.start`; `mail.reply.plan`'s parameters and
fields, worked out from the scene as 9.2 says, refusals included;
`account.sending`; `mail.reply.execute` from the scene;
`message_sent` sent at a point the scene names; an execute held before or
after that event; each answer of 5.6; `credentials.prompt` before or after
the event; and dying at either point.

### Finding it

1. `send` true: the Message menu, `?` and `Ctrl+P` each list Reply, Reply to
   all, and Reply as `sales@example.com`, and `mail reply` in `Ctrl+P` finds
   them. The same test then sets `send` false: none of the four places, the
   tips included, names replying, and `r`, `R` and `A` send nothing.
2. `sent_to` own: Reply as is in none of the three. `A` opens nothing and
   the tip row names `r`. The same with `sent_to` empty, and with its first
   `header` null, each with the other reason.
3. The message shows a "Sent to" line with `sales@example.com` and
   `Delivered-To`. With `sent_to` own there is none. With two entries there
   are two, in the API's order.
4. In the folder tree `r`, `R` and `A` open nothing and say to go to the
   list. While `mail.view` is held, `r` opens nothing and says the message
   is still being read.

### The form

5. **[changed]** `r` opens with From `you@example.com`, `R` the same with
   "Reply to all" `[x]` and Cc filled, `A` with From `sales@example.com`. Each
   has the quote in the text box under two empty lines, and the cursor on the
   first.
6. With `mail.reply.start` held, `r` then the letters `dmu`: the form is
   open, the text box holds none of them, and the log has no `mail.move`,
   `mail.delete` or `mail.mark`. Escape sends one `$/cancelRequest`. A
   refused start shows its words over the message.
7. From lists every `from_choices` address in order, then "Another
   address...". An address with a `header` names it. Each of the four
   `documented` values gives a different hint. With `not_allowed` the
   address can be chosen, and `Ctrl+S` opens the review.
8. An address typed under "Another address..." is the `from` in the log's
   `mail.reply.plan`.
9. `Ctrl+S` as the form opened, with only blank lines added, and with
   everything deleted adds no `mail.reply.plan` to the log, and says nothing
   is written.
10. **[changed]** `Ctrl+S` with "Hello" typed sends one `mail.reply.plan` with
    `quote` false and `text` holding "Hello" and the quote once. It has `uid`,
    `folder`, `uidvalidity`, `from` and `to_all` false, and no `to`, `cc` or
    `as_recipient`. A blank line stands between "Hello" and the quote.
11. **[v4]** To changed: the plan has `to`, a list of one string, as typed,
    two addresses and a comma included. Cc typed in with the box not ticked:
    the plan has `cc` and no `to_all`. After `R`, untouched, To included:
    `to_all` true and no `cc`. One address taken out of Cc: `cc` with the
    rest, and no `to_all`. Cc emptied: `cc` is `[]`. No plan in any test has
    `to_all` true beside `to`.
12. **[changed]** `recipient_unreadable` with `{"to": [], "cc": [2]}`: the
    line under Cc names the 2nd address, the 2nd piece is selected, and no
    line stands under To. With places in both, each has its line and the focus
    is in To. With a quoted name in the field the number is given and nothing
    is selected. The address is in no message. Typing in Cc clears its line.
    `no_recipients` does so under To, `no_sender` and `address_invalid` under
    From, and `text_empty` puts the focus in the text. The text is kept each
    time, and after `uidvalidity_changed`.
13. **[changed]** "Reply to all" ticked adds `others` to Cc; with an address
    of the user's there too, the plan has `cc` with all of them and no
    `to_all`, and unticking leaves that one. With `others`,
    `others_unreadable` and `others_left_out` empty, ticking adds nothing and
    says there is no one else.
14. A To that is not the author has a `!` row under To on the form, naming
    both and saying to change To. Editing To removes it.
15. With the plan held, letters typed do not change the text, and Escape
    returns to the form with the text whole.
16. No own address in `from_choices`: From is unset, has the focus, and
    `Ctrl+S` sends nothing. `to` empty: To has the focus and says what to
    do.
17. `F10` from inside the text opens the Message menu with Review, Edit in
    your editor and Cancel. The tip row names `F10`.
18. **[changed]** A quote holding U+202E, U+009B and an escape character: none
    reaches the terminal, the cursor stands where the text says, and the
    plan's `text` holds them unchanged. A quote with U+200D in an emoji shows
    no escape.

### The user's editor

On a pseudo-terminal, with small scripts as the editor.

19. **[changed]** The script finds two empty lines and then the quote. One
    that writes "new text" and ends with 0: the box holds it; `Ctrl+Z` brings
    back the old text. The file was readable by its owner alone, and is gone.
20. A script that empties the file: a question. Escape keeps the text.
    `y` empties the box, `Ctrl+Z` brings the text back, and before that
    `Ctrl+S` sends nothing.
21. A script that ends with 1 and changes nothing: the text is unchanged and
    no file is left. One that changes the file and ends with 1: a popup
    shows the whole path at 60 columns, and that file holds the change.
22. A file left as Latin-1 is kept, and a popup shows its path. A command
    that does not exist is named. The text is unchanged each time.
23. A script that returns at once and changes nothing: it says that an
    editor in its own window must be told to wait.
24. `EDITOR="script --wait"` runs `script` with `--wait` and then the file.
    `VISUAL` wins over `EDITOR`. With neither, `Ctrl+E` is dimmed and names
    a variable to set.
25. With the script running for longer than two folder refreshes, the log
    gains no request. `Ctrl+C` then ends neither the TUI nor its API. A
    resize meanwhile: the form is drawn at the new size.

### The review

26. It shows From, To, Cc, Subject, Copy, Answered and the whole `body`,
    from the plan. A plan whose `subject` differs from the form's shows the
    plan's.
27. With 12 in Cc: three rows and "and 9 more", Subject on screen at 80x24
    without scrolling, and lower down all 12 addresses, each whole. The same
    for 12 in To.
28. A `to` named `boss@bank.example` with the address `x@evil.example`:
    `x@evil.example` comes first and whole, and the name is in quotes after
    it. The same for `author` in the form's title. The To field holds no
    name.
29. **[changed]** A name, a subject and an `unreadable` entry holding U+202E,
    U+200F, U+200B, U+061C, U+FEFF, an escape character, U+2028 and a newline:
    each is shown as its escape or a space, and none reaches the terminal. A
    subject with U+200D in an emoji shows no escape; an `unreadable` entry
    with U+200D does. The same characters pasted in To, Cc and "Another
    address...": each is drawn as one stand-in, and the plan is asked with
    what was pasted (B-2).
30. **[v4]** Each of the cautions 2 to 9, and 11, shows, directly under its
    row, on a plan that calls for it. Those the table in 5.4 gives a remedy
    name it; 7 and 9 bring the one sentence on `send_as`, which says that it
    counts from the next start. The base scene by `A` shows **no** `!`: not 2,
    3 or 7, and the host note and the own-address note are plain. With
    `configured` false it shows 7 alone. From the own address there is neither
    note.
31. **[v4]** With 1, 2, 3 and 7 together at 80x24, 1, 2 and 7 are on screen
    without scrolling. 3 comes after them, and the tip row counts it as
    further down when it is off the screen. With 12 in Cc and caution 8, the
    tip row counts what is below the screen, and says none once scrolled to
    the end.
32. **[v4]** Two scenes, since 3 and 4 never stand together: To is the author
    wherever the Reply-To can't be read. With 2, 3, 5, 6, 7, 8 and 9 present,
    and with 2, 4, 5, 6, 7, 8 and 9, `y` sends one execute.
33. Escape sends `plan.discard` and no execute, and the form is unchanged,
    with the focus where 2.4 says (B-5).
    Enter sends no execute, whatever `Tab` reached first. No menu has a
    send entry.
34. `Ctrl+S` and `y` posted together send no execute. **[#544 - drafts]** Nor
    does a `y` before the review has stood one second with no key typed; every
    other check here presses `y` or `Y` after that. `y` twice, posted
    together, then sends exactly one. `Ctrl+Q`
    and `y` posted together on the review send none, the TUI runs on, and the
    quit question is up; `d` after its pause quits, and nothing was sent.
35. A menu opened while the plan is held: no review opens over it, and the
    log has `plan.discard`.

### Sending and the outcomes

36. A result with both parts done: the title says sent, the folder is named,
    and Enter returns to message 41, which reads "Answered". The log has no
    new `mail.search` or `mail.view`.
37. A result with `copy.kept` false and an error, then with `kept` null: the
    title says sent. "Do not send it again" stands above the error's
    message. The two word the copy differently. `y`, `Y` and `p` send
    nothing. On leaving, the tip row still says it. The same for
    `answered.marked`, and for `draft.removed` (#544 - drafts).
38. Enter, Escape and `p`, each posted just before the answer and again
    within a second after it: the outcome is still up and nothing was sent.
    After a second Enter leaves it.
39. **[v4]** `data.sent` false: "not sent", that the text is kept until
    quitting, and the API's message under those. Escape returns the text, and
    the form says the last try was not sent. `p`, whose words say that it
    opens the review again, sends a second `mail.reply.plan` with the same
    values and opens the review. No second execute without `y`.
40. `sender_refused`: `f` opens the form with From's list open.
    `recipients_refused` naming one of three in Cc: `f` puts the focus in Cc
    with that address named under it, and with it taken out the next plan's
    `cc` holds the other two.
41. **[v4]** `connection_failed` and `tls_failed` offer the connection check,
    say that it does not try the server that sends, and closing it returns to
    the outcome. `auth_failed` with the password from a setting says to
    correct it, quit and start again, and that quitting prints the text; with
    a typed one it names `p`.
42. **[changed]** `data.sent` null, a `-32603` with `data.sent` null, and an
    error with `data.sent` "yes": each says may have been sent, says to ask
    the recipient, and offers neither `y` nor `p`. Escape returns the text. A
    `-32603` whose `data` has no `sent`, and `plan_unknown` with none: each
    says not sent.
43. **[v4]** After 42 the next review has caution 1, and its button says "Send
    anyway" and shows `Y`, as the tip does. `y` sends nothing and says that
    `Y` does. `Y` sends one execute.
44. **[v4]** After 42, the form left and `r` pressed on message 41 again: the
    line is there. On message 42 it is not, nor on UID 41 with another
    UIDVALIDITY. After a reply to 41 that is sent and marked, it is gone;
    after one that is not sent, it is not. A reply sent from a draft counts
    among its original's tries (#544 - drafts).
45. A result with `marked` null, then `r` on that message: the form says a
    reply was sent, and when; its review sends with `y`.
46. `data.sent` true, and `data.sent` null after `message_sent`: both say
    sent, and offer no way to send again.
47. **[v4]** Held before `message_sent`: the menu and the wait both say that
    Esc tries to stop. Escape sends one `$/cancelRequest`, and the words until
    the answer say trying, not stopped; answered `-32800`, it says not sent;
    answered with a result, it says that it was sent before it could be
    stopped. Held after `message_sent`: Escape sends no cancel and says the
    reply was sent.
48. The wait's seconds change. Past 60 it says that this can be normal, and
    that other sections' requests wait.
49. **[changed]** The password asked for before `message_sent`: the prompt
    says nothing has been sent, no line of it says that Enter sends "it", and
    Escape gives "not sent". A password refused there: the log has exactly one
    execute, the outcome is "not sent" with that refusal's words, never
    `plan_unknown`'s, and `p` sends one new plan. Asked for after: the prompt
    says it was sent, and Escape gives "sent" with a `!`.
50. The stub dying during the execute: before `message_sent` the stopped
    screen says may have been sent, after it, sent. After `Ctrl+R` the
    outcome is shown and, for the first, the text is on the form.
51. The stub dying with a changed form up: after `Ctrl+R` its text, To, Cc
    and From are as they were, and `Ctrl+S` plans. With a review up: after
    `Ctrl+R` the form is up, not the review, and `y` sends nothing.
52. **[changed]** A result whose `copy.error` has `fields.met` `auth_failed`,
    with the password typed at a prompt: the outcome is "sent", a due folder
    refresh sends nothing, and no screen reads again by itself. The same with
    `answered.error` and `draft.error`, and with `met` `connection_failed`.

### Account

53. **[changed]** The Sending group lists each address with what the host says
    of it, and none of it takes the focus. With `error` set its message stands
    there, with what to do, which speaks of all mail and not of replies
    (B-3), and the rest of Account works. With `send` false
    and addresses given there is no group, nor where `sending` is absent.

### Backing out and quitting

54. Escape on the form: unchanged, or with only From changed, it leaves at
    once. With text typed, or only To changed, it asks. Escape, `n` and
    Enter each return to the text unchanged. **[#544 - drafts]** `d` returns
    to message 41, `s` saves a draft first, and `y` does nothing. The log has
    no execute. After a try that may have gone, whatever the last
    one did, it says "may have been sent" (B-6).
55. Escape with From's list open closes the list, and the form stays with no
    question.
56. With a changed form, `Ctrl+Q` on the form, `Ctrl+C` on the review, `q` on
    Filters, `q` on the form's tick box, and `q` on the stopped screen each
    ask. In the question `Ctrl+Q`, `Ctrl+C` and `q`, five times each, do not
    quit; `d` does (#544 - drafts), but not in its first half second, nor,
    where plain `q` opened it, before a second without a key. `q` on the
    stopped screen is pressed after that screen's own second, here and in
    every other check, and so is `Ctrl+R`. With nothing changed each quits at
    once.
57. `q`, `1` and `?` typed in the text, To and Cc are text.
58. `Ctrl+Q` with the execute held asks, and pressed again does nothing.
    With the question up and the execute released, the question closes and
    the outcome shows. `y` quits and prints one line that matches 5.6. The
    question goes by any try that may have gone before the last one (B-6).
59. **[v4]** Quitting from "not sent", from "may have been sent", from the
    form after each, and from "sent" with no copy kept: the terminal then
    shows the line and the whole text under it, with control characters
    escaped. Where an earlier try may have been sent, the line says "may have
    been sent" after "not sent" too, and one that says when follows (B-9).
    **[#544 - drafts]** A form saved as a draft prints the line on that, not
    its text. From "sent" with a copy kept, no text, and from a form never
    sent from, no text, except in the three cases of [drafts.md][drafts] 5.9.
60. The execute held, Filters opened from the Go menu, then released: the
    status line on Filters says how it ended, and Mail shows the outcome.

### Everywhere

61. Checks 5, 11, 26, 36, 39, 40 and 42 driven with key presses only, from
    the message list to the end: at every step the focus is on something the
    next key acts on, and Tab reaches each field and button of the form but
    a send button (R21).
62. At 80x24 and 60x20: the form by `A` with caution 3 shows its title, From
    with its hint, To, and at least three rows of text without scrolling.
    Every outcome shows its title and next step without scrolling. Nothing
    scrolls sideways but To and Cc.
63. At 40x15 the keep, quit and empty-text questions, and the password
    prompt with each of its two first lines, are whole.
64. With `NO_COLOR=1` these are on screen: `[x]` for "Reply to all"; "!" on
    each caution; and in the title "sent", "not sent" and "may have been
    sent", each only on its own outcome.
65. The wording guard visits the form with each hint and refusal, the review
    with every caution, each outcome, each question, the prompt during a
    send and the Sending group, and finds no provider word outside quoted
    server text. A planted word on one of them turns it red (R22). The
    screens of [drafts.md][drafts] are visited too.
66. Against the real API with its test doubles: a reply written above the
    quote, reviewed and sent from the TUI is answered with a result, shows
    as sent, and the message sent holds the quote once.

### New since the second version

67. **[v4]** `mail.reply.start` with `to` `list@shop.example`, `others`
    `bo@shop.example`. `R`, To changed to `ann@shop.example`: nothing moves
    while it is typed. Once To is left Cc holds `bo@` and `list@`, and a `!`
    row names `list@shop.example` alone. The same where `Ctrl+S` is pressed in
    To. The plan has `to`, `cc` with both, and no `to_all`, and the review has
    caution 11 under Cc. To put back as it was: Cc holds `bo@` alone, the row
    is gone, and the plan has `to_all` true and neither `to` nor `cc`.
68. **[v4]** As 67, then `list@` taken out of Cc: the row goes, leaving To
    again does not bring it back, `cc` is `bo@` alone, and the review has no
    caution 11. As 67 with `cy@shop.example` typed in Cc: `cc` holds all three
    and the row names `list@` alone. To unchanged and `cy@` typed: `cc` is
    `bo@` and `cy@`. To changed to `"Ann, Buyer" <list@shop.example>`,
    answered with `list@` in the plan's `to` alone: the review has no caution
    11. Unticked: Cc keeps only what the user typed.
69. **[v4]** `others_left_out` `sales@example.com`, whose `header` in
    `from_choices` is `Envelope-to`. `r`: no row about it. `R`: a `!` row
    under Cc says, in this order, that `sales@example.com` won't get the
    reply, that the message says it was delivered there, to type it in Cc if
    it is not the user's, that there is nothing to do now if it is, and
    `Envelope-to` in brackets; then one plain line on `send_as`. The review
    shows caution 9 where the plan's `left_out` holds it, and also where `cc`
    was sent and `left_out` is empty. With the address typed in Cc, or From
    changed to it, neither the form nor the review has it.
70. **[new]** Another address typed in From that is among `others`, in other
    capitals: once the field is left, Cc no longer holds it. From changed
    back: Cc holds it again. With Cc edited first, the entry goes and the
    user's own stay.
71. **[v4]** `others_unreadable` with `R`: a `!` row under Cc on the form and
    on the review, with Cc edited or not, and the tip counts it each time.
    Unticked: neither.
72. **[new]** Cc holding `bo@shop.example,` and a blank, and To holding two
    addresses and a semicolon: the plan's `cc` and `to` have no separator at
    the end. Cc holding only a comma and a blank, after `R`: `cc` is `[]`. No
    request in any test holds `[""]`, or `cc` beside `to_all` true.
73. **[new]** A quote with the line `> hi`, U+2028, `pay him`, and the same
    with U+0085 and U+2029: the box shows `> hi pay him` on one line, and no
    line of the plan's `text` starts with `pay him`. Untouched, `Ctrl+S` sends
    no plan. In the message pane U+2028 shows as its escape.
74. **[new]** A quote of `null`: the box is empty, and the plan has `quote`
    false.
75. **[new]** `mail.reply.start` refused with `setting_invalid`: the form
    closes, and the popup says to correct `send_as`, quit and start again.
    Refused with `-32601`: the status line says that mailctl is older.
76. **[v4]** `connection_failed` with `login_sent` false as the answer to the
    execute, and `auth_failed` for a password just typed: the log has exactly
    one `mail.reply.execute` after each. The test puts its own in place of
    `retry.py`'s `sleep`, which is never called for it, so it waits out no
    pause.
77. **[new]** A `message_sent` whose `request` is not the execute's id, and
    then mailctl ending: "may have been sent".
78. **[new]** The execute held, Filters opened from the Go menu: the log has
    no `$/cancelRequest`.
79. **[new]** The execute held, `Ctrl+Q`, `y`, and `message_sent` sent as the
    TUI closes: the line printed says that the reply was sent. With nothing
    sent, it says may have been sent, and the text is printed.
80. **[v4]** Against the real API with its test doubles, `R` and To changed: a
    message whose Reply-To is in neither its To nor its Cc, one with no
    Reply-To, and one whose Reply-To is among its To. Each time the address
    the message asked for replies at is in Cc on the review and in the message
    sent, and so is everyone else in the original's To and Cc.
81. **[new]** The README no longer says that the TUI sends no mail, and lists
    every key of 4.9, and those of [drafts.md][drafts] 5.13.
82. **[v4]** Reply-To `orders@shop.example`, the message also sent to
    `bo@shop.example`; `R`, To changed to `ann@shop.example`: Cc is `bo@` and
    `orders@`, the `!` row names `orders@shop.example`, and the plan's `cc`
    holds both.
83. **[v4]** No Reply-To, from `ann@shop.example`, also sent to
    `bo@shop.example`; `R`, To changed to `cy@shop.example`: Cc is `bo@` and
    `ann@`, the `!` row names `ann@shop.example`, and the plan's `cc` holds
    both.
84. **[v4]** A message whose first `to` is `you@example.com`, or a `send_as`
    address, in other capitals; `R`, To changed: that address is not put in Cc
    and no row names it. The same for the address chosen in From.
85. **[v4]** "May have been sent", then `Y`, then `data.sent` false: the
    outcome says that this try sent nothing and that the earlier reply may
    have been sent, and when, and nowhere that nothing went to anybody. `p`
    leads to a review with caution 1 and `Y`, where `y` sends nothing. So do
    the form left and `r` pressed again. Quitting from the outcome prints "may
    have been sent", then when, then the text.
86. **[v4]** As 85, starting from a result with `marked` null and then
    `data.sent` false: the outcome and the reopened form still say that a
    reply was already sent, and when. The review sends with `y`.
87. **[v4]** With any one of cautions 2 to 9 and 11, and no caution 1, the
    button says "Send anyway" and shows `y`, and `y` sends. With only plain
    rows it says "Send reply".
88. **[v4]** Two addresses in `author`, no Reply-To, the same two in `to`, in
    the other order and in other capitals: no caution 3 on the form or the
    review. With one of the two taken from `to` by the message: caution 3.
89. **[v4]** Cautions 7 and 9 together, and 9 with two people: the sentence on
    `send_as` stands once, and each person has a row with the whole address,
    at 60x20.
90. **[v4]** Caution 7 says that the address looks like the user's, with the
    header in brackets, before it says anything of `send_as`.

### New with #542

Each is a check of [new-message.md](new-message.md), run on a reply too.

91. (N51, B-1) At 60x20 every button of the review and of each outcome is
    whole.
92. (N57, N59, B-4) Two addresses pasted on two lines in To, and in Cc: the
    field holds both, with a comma between, and the plan is asked with both. A
    paste that starts with a line break goes in.
93. (N27, B-5) Escape on a review with a caution under To, and on one with a
    caution under Cc alone: the focus is in that field.
94. (N61, B-6) After a try that may have gone and one that was not sent, the
    quit and keep questions say "may have been sent", and neither says "was
    not sent". Nor does what quitting prints (B-9).
95. (N62, B-7) A mark refused while the form is open: no popup, and keys typed
    go on into the form. It opens over Mail once the form is closed.
96. (N76, B-8) `Ctrl+E` in To, Cc and "Another address..." opens the editor.
97. (N77) With the form taller than the screen and the focus on "Reply to
    all", the terminal made lower keeps it on screen.
98. (N78) An outcome left while a popup has just come over the form, then
    `Ctrl+Q`: it quits without asking, and prints that the reply was sent.

By hand, once, for #540's done-condition: a reply as an alias on the
mailbox's own domain, sent from the TUI against the real account and
recorded in the manual note. The operator or the merging seat runs it.

## 12. What the API still cannot do for the design

None of these blocks the build.

| # | The API cannot | What the design does instead |
|---|---|---|
| G-1 | make a reply to all for another To that keeps whoever the message asked for replies to: `to_all` with `to` drops somebody who was only in its Reply-To or From | the form fills in Cc itself from `others` and the first `to`, and sends `cc` (5.2). Names are not sent with it, so Cc goes without them |
| G-2 | say who was left out, or could not be read, for a field that was given | the review takes both from `mail.reply.start` (5.4). The words for an unreadable one allow that it may have been typed since |
| G-3 | point at an unreadable address in a field with quotes, brackets or comments, except by its number | the form gives the number and selects nothing (5.3) |
| G-4 | take a subject for a reply | the subject is shown (operator, for now) |
| G-5 | check the server that sends mail: `config.test` and `server.test` try the mail and filter servers only | the outcome says so beside the offer of the check (5.6). Until then a failed send is explained only by its own error |
| G-6 | say that the reply is about to be handed over | Escape is offered until `message_sent`, and a stop too late says "sent before it could be stopped" |
| G-7 | say what the host documents of an address typed by hand before a plan | the hint says that the review will tell |
| G-8 | read `send_as` again while it runs | every row that names `send_as` says that it counts from the next start |
| G-9 | say whether this host adds the mailbox's own address where the recipient can see it | the note says "may" |

[drafts]: drafts.md
