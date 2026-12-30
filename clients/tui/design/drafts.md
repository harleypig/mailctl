# TUI: save, resume, send and discard drafts

Design spec for #544 - drafts in the TUI. The third of its kind, after
`reply.md` and `new-message.md` beside it. Built on master `c1f8552`, with
both forms and the draft methods of the API as merged (#792 - drafts in the
core, the CLI and the API).

**How to read it.** "As built" means the TUI at `c1f8552`. Where this says "as
the reply" or "as a new message", the built code and that spec hold. Where
this differs from either, this one wins. `docs/API.md` *Drafts* is the
contract and wins over all three.

**Words are exact.** Section 7 lists every string that is new or changed. The
writer may improve one, but not past its length, and not away from what it
says.

**"Drafts" in a mockup is the folder's own name**, as mailctl gives it.
People, addresses and numbers are samples.

## 1. Who and what for

A person who is writing in the TUI and can't, or won't, finish now; and the
same person later, here or in another mail program, going on.

They must be able to:

1. put what they are writing away in one key, and go on writing or leave;
2. find it again, open it, and go on where they were;
3. send it, and know afterwards whether anything is left in the drafts folder;
4. throw it away, knowing that it is for good.

Two things weigh more than the rest. **Nothing the user wrote is lost without
their saying so**, also where a save fails. And **nobody gets a message twice
because a sent draft was still lying there**.

## 2. Flows

### 2.1 Saving, and going on

1. On the form of a reply, a new message or a draft: `Ctrl+D`.
2. Nothing is asked, but where the save would leave out something the draft
   holds (4.11). The lower line says "Saving the draft ...". **The user can go
   on typing.**
3. The status line says "Draft saved in Drafts.", and the title row says when.

### 2.2 Saving, and leaving

1. On a changed form: Escape. "Keep this message?" opens.
2. `s`. The form takes no more typing, the draft is saved, the form closes,
   and Mail says "Draft saved in Drafts.".
3. If the save fails, the form stays, whole, and says why.

A form with nothing changed since it was opened or last saved closes at once.

### 2.3 Resuming

1. In Mail, open the drafts folder. Each draft has `d` in its state column.
2. `e` on one, from the list or the message.
3. The form opens at once, headed "Draft", saying "Opening the draft ...",
   then filled in. The focus is in the text; in To where nobody is in To, Cc
   or Bcc.
4. The user goes on writing. `Ctrl+D`, `Ctrl+S` or Escape, as on any form.

### 2.4 Sending a draft

1. On a form that is a draft: `Ctrl+S`.
2. **If anything was changed since it was saved, it is saved first**, since
   mailctl sends a draft as it is stored. The lower line says so.
3. The review, with one row more: what becomes of the draft. `y`.
4. The outcome, with the same row. Enter goes back to Mail.

### 2.5 Discarding

- **From the list or the message**, in the drafts folder: `D`. One question,
  and only a capital `Y` deletes.
- **From the form, with changes**: Escape, `d`. Where a draft is stored, one
  question more: leave that draft, or delete it too (4.5).
- **From the form, changed or not**: "Delete this draft..." in the Message
  menu.

### 2.6 First run and empty states

| What is so | What happens |
|---|---|
| `capabilities.send` is not true | none of this exists: no key, menu entry, list mark or tip |
| the drafts folder is empty | the list pane says "No drafts. A message you are writing can be saved here." and that `c` writes one |
| the account has no drafts folder | the first save is refused. A popup names the setting (5.7). The form is as it was |
| mailctl is too old to know drafts | none of this exists but the `d` in the list, and Mail does all it does today (3.5) |

## 3. Finding it

### 3.1 Keys, and why these are free

Checked against `offer.py` at `c1f8552`: every key of Mail, its tree, list
and message, of the form, the review, the outcomes and the questions, and the
keys that work anywhere.

| Key | Where | Does | Before |
|---|---|---|---|
| `Ctrl+D` | the form, in any part | Save as a draft | the text box's and the fields' own "delete the next character". `Delete` still does that |
| `e` | Mail's list and message, in the drafts folder | Edit draft... | nothing there. In the tree `e` renames a folder, and still does |
| `D`, `Shift+Delete` | the same | Delete this draft for good... | "Delete for good...", here with a draft's own question |
| `Delete` | the same | moves it to the trash folder | the same; unchanged |
| `s`, `d` | the keep question | save; discard | nothing: the question had `y` |
| `k`, `Y` | the second question | keep the saved draft; delete it for good | new |
| `y` | the question of 4.11 | save without what is named | new |
| `r`, `R`, `A` | Mail's list and message, on a draft in the drafts folder | say that `e` opens it | a reply to the draft |

`y` does nothing in the keep question. It meant "discard" there, and must not
now be a guess at "yes, keep it".

### 3.2 Where each is listed

| | Menu | `?` | `Ctrl+P`, also found by | Tip |
|---|---|---|---|---|
| Save as a draft | the form's Message menu, after Review | yes | `mail draft save` | on the form |
| Edit draft... | Mail's Message menu, first of the group with New message, in the drafts folder alone | yes | `mail draft show` | in the drafts folder |
| Delete this draft... | the form's Message menu, last, where a draft is stored. No key | yes | `mail draft discard` | no |
| Delete this draft for good... | Mail's Message menu, in place of "Delete for good..." | yes | `mail draft discard` | no |

**Each of the four is in `Ctrl+P` wherever its menu has it**, one with no key
too, and is shown there with that command as its command line. "Delete this
draft for good..." never shows `mail delete --discard`: on an older mailctl
(3.5) that one belongs to the built "Delete for good...", and only there.

**The tip on `e` comes forward**, as the one for an unread message does, when
the drafts folder is listed and the highlight is on a draft: it is the first
that the list, or the message, shows at its turn.

**On a draft in the drafts folder the three replies are not offered**: not in
the menu, `?`, `Ctrl+P` or a tip. Nobody answers their own unfinished message,
and who presses `r` there most likely wants to go on writing. The keys say so:
`r: this is a draft. e opens it to go on writing.` It goes by the folder's
role **and** the flag `\Draft`. A message there without the flag may be one
the user received, and keeps its replies, as does a draft in any other folder.

At 80x24 the Message menu must be whole. On a draft it is 20 rows; on a
message without the flag, with "Reply as" offered, 23, all there are.

**`e` outside the drafts folder** opens nothing and says so on the status
line. It is offered by the folder's `role`, `drafts`, not by the message's
flag: mailctl's draft methods take a UID of that folder alone.

### 3.3 The list and the message

- **The state column shows `d`** for a message with the flag `\Draft`, in
  whatever folder, in place of `r` or `u`. `f` follows as before. An unread
  one is still bold. The column stays two wide.
- A message in the drafts folder without that flag keeps `r` or `u`.
- The message's own line of marks says "draft" as a word, first. `d` alone
  could be read as "deleted", so `docs/TUI.md` explains it with the others.

### 3.4 The screens

```text
 Mail ── c, r, R, A, or e on a draft ──> Form ── Ctrl+S ──> Review ── y ──> ...
   ^                                     |  ^ Ctrl+D saves, and stays
   └── unchanged: at once ───────────────┤
   └── s, or d ──── Keep this message? <─┘ Esc
```

There is one form. A draft is a third kind of what it already does twice.

### 3.5 An older mailctl

An older mailctl loses nothing in Mail that it has today. `initialize` can't
say whether it knows drafts (D-2), so the TUI asks once each time mailctl is
started, when the drafts folder is first listed: `mail.draft.show` with no
parameters. `-32601` means that it doesn't. `-32602` means that it does; that
answer needs no mail server and no password, and any other counts as the same.
**The answer is never shown, whatever it is**: no popup, no words, no mark on
the list. Where `capabilities.send` is not true, nothing is asked at all.

**Where it doesn't know them**, until mailctl is started again:

- in the drafts folder `D` is the built "Delete for good...", with its own
  question and `mail.delete`; the replies are back; there is no "Edit
  draft...", no tip for it, and `e` says that mailctl is too old;
- on a form `Ctrl+D` is dimmed and says that mailctl is too old, the first
  time in a popup (below). The keep and quit questions have no `s`, and `d`
  discards, as `y` does today.

Any draft method answered `-32601` teaches it too. For `D`, pressed before the
answer is there, the built question then opens by itself, about the message
that `D` was pressed on (5.11). **For `s` in either question, and for the
first `Ctrl+D` after mailctl was started, a popup says that mailctl is too
old**, and the form stays: the user asked for the message to be kept, or to
leave, and got neither, so a line that the next tip replaces is not enough.
The first `Ctrl+D` gets it also where the question above had already told the
TUI, since nothing told the user. After one such popup `Ctrl+D` has the status
line's words alone, until mailctl is started again.

## 4. Layout

### 4.1 The form, once saved

```text
  Message   View   Go   Help                          you@example.org  F10 menus
 New message          Saved as a draft at 14:02
 From     │ you@example.org                                                 ▼ │
          Your mailbox's own address.
 To       │ Ann Buyer <ann@shop.example.test>                                 │
 Cc       │                                                                   │
 Subject  │ Quote for 40 units                                                │
 ║ Hello Ann,                                                                 ║
 ║                                                                            ║
 ║ Could you quote 40 units, delivered in March?                              ║
 ║                                                                            ║
 ║ You                                                                        ║
 ║                                                                            ║
 ║                                                                            ║
 ║                                                                            ║
 ║                                                                            ║
 ║                                                                            ║
 ║                                                                            ║
 ║                                                                            ║
────────────────────────────────────────────────────────────────────────────────
  Review  Ctrl+S     Save  Ctrl+D     Cancel  Esc
────────────────────────────────────────────────────────────────────────────────
 Draft saved in Drafts.

```

```text
  Message   View   Go   Help      you@example.org  F10 menus
 New message          Saved as a draft at 14:02
 From     │ you@example.org                             ▼ │
          Your mailbox's own address.
 To       │ Ann Buyer <ann@shop.example.test>             │
 Cc       │                                               │
 Subject  │ Quote for 40 units                            │
 ║ Hello Ann,                                             ║
 ║                                                        ║
 ║ Could you quote 40 units, delivered in March?          ║
 ║                                                        ║
 ║ You                                                    ║
 ║                                                        ║
 ║                                                        ║
 ║                                                        ║
────────────────────────────────────────────────────────────
  Review  Ctrl+S     Save  Ctrl+D     Cancel  Esc
────────────────────────────────────────────────────────────
 Draft saved in Drafts.

```

- **The right half of the title row says how the form stands to its draft**:
  nothing before the first save; "Saved as a draft at 14:02" while nothing is
  changed since; "Changed since it was saved" after. It takes no row of its
  own. A form opened with `e` says nothing there until something is changed.
  **These words are always whole, with two blanks before them at least**; a
  title too long for that is cut, with "…".
- "Reply", "Reply to everyone" and "New message" keep their titles after a
  save. A form opened with `e` is headed "Draft".
- The three buttons are whole at 60 columns.

### 4.2 A draft that was opened

Here one that answers a message and carries a Bcc:

```text
  Message   View   Go   Help                          you@example.org  F10 menus
 Draft
 Answers  A message in INBOX. It will be marked answered.
 From     │ you@example.org                                                 ▼ │
          Your mailbox's own address.
 To       │ ann@shop.example.test                                             │
 Cc       │                                                                   │
 Bcc      bo@shop.example.test  (can't be changed here)
 Subject  │ Re: Quote for 40 units                                            │
 ║ Hello Ann,                                                                 ║
 ║                                                                            ║
 ║ Could you quote 40 units, delivered in March?                              ║
 ║                                                                            ║
 ║ You                                                                        ║
 ║                                                                            ║
 ║                                                                            ║
 ║                                                                            ║
 ║                                                                            ║
 ║                                                                            ║
────────────────────────────────────────────────────────────────────────────────
  Review  Ctrl+S     Save  Ctrl+D     Cancel  Esc
────────────────────────────────────────────────────────────────────────────────
 Ctrl+D saves this as a draft.

```

```text
  Message   View   Go   Help      you@example.org  F10 menus
 Draft
 Answers  A message in INBOX. It will be marked answered.
 From     │ you@example.org                             ▼ │
          Your mailbox's own address.
 To       │ ann@shop.example.test                         │
 Cc       │                                               │
 Bcc      bo@shop.example.test  (can't be changed here)
 Subject  │ Re: Quote for 40 units                        │
 ║ Hello Ann,                                             ║
 ║                                                        ║
 ║ Could you quote 40 units, delivered in March?          ║
 ║                                                        ║
 ║ You                                                    ║
 ║                                                        ║
────────────────────────────────────────────────────────────
  Review  Ctrl+S     Save  Ctrl+D     Cancel  Esc
────────────────────────────────────────────────────────────
 Ctrl+D saves this as a draft.

```

Rows that only a draft can have, each only where there is something in it:

| Row | Says |
|---|---|
| Answers, first | where the message it answers is, and that it will be marked answered; or that it can't be found, so none will be |
| Bcc, between Cc and Subject | everybody in it, folded as on the review, then "(can't be changed here)" |
| Headers, after Bcc | each added header, name and value, then "(can't be changed here)" |

Bcc and Headers are words, not fields: Tab passes them by. To drop one, the
user copies the text into a new message, or changes the draft in another mail
program; `docs/TUI.md` says so. The review and the
outcomes have the same two rows, in the same places, without the brackets.

### 4.3 A draft that holds more than mailctl keeps

```text
  Message   View   Go   Help                          you@example.org  F10 menus
 Draft
 ! This draft holds what mailctl can't keep: 1 file (quote.pdf). It can't be
   sent from here. Ctrl+D saves a draft you can send, without that.
 From     │ you@example.org                                                 ▼ │
          Your mailbox's own address.
 To       │ ann@shop.example.test                                             │
 Cc       │                                                                   │
 Subject  │ Quote for 40 units                                                │
 ║ Hello Ann,                                                                 ║
 ║                                                                            ║
 ║ Could you quote 40 units, delivered in March?                              ║
 ║                                                                            ║
 ║ You                                                                        ║
 ║                                                                            ║
 ║                                                                            ║
 ║                                                                            ║
 ║                                                                            ║
 ║                                                                            ║
────────────────────────────────────────────────────────────────────────────────
  Review  Ctrl+S     Save  Ctrl+D     Cancel  Esc
────────────────────────────────────────────────────────────────────────────────
 Ctrl+D saves this as a draft.

```

```text
  Message   View   Go   Help      you@example.org  F10 menus
 Draft
 ! This draft holds what mailctl can't keep: 1 file
   (quote.pdf). It can't be sent from here. Ctrl+D saves
   a draft you can send, without that.
 From     │ you@example.org                             ▼ │
          Your mailbox's own address.
 To       │ ann@shop.example.test                         │
 Cc       │                                               │
 Subject  │ Quote for 40 units                            │
 ║ Hello Ann,                                             ║
 ║                                                        ║
 ║ Could you quote 40 units, delivered in March?          ║
 ║                                                        ║
 ║ You                                                    ║
────────────────────────────────────────────────────────────
  Review  Ctrl+S     Save  Ctrl+D     Cancel  Esc
────────────────────────────────────────────────────────────
 Ctrl+D saves this as a draft.

```

One `!` line names everything, in the order of 5.4. `Ctrl+S` is dimmed here,
and `Ctrl+D` asks before it leaves the file out (4.11).

### 4.4 The keep question

It takes the place of "Discard this reply?" and "Discard this message?". Whole
at 40x15. The focus is on "Keep writing"; Escape, `n` and Enter do that.

```text
┌─ Keep this message? ─────────────────┐
│                                      │
│ What you wrote is not kept anywhere. │
│                                      │
│  Keep writing  Esc                   │
│  Save as a draft  s                  │
│  Discard  d                          │
└──────────────────────────────────────┘
```

After a try that may have been sent:

```text
┌─ Keep this message? ─────────────────┐
│                                      │
│ This message may have been sent.     │
│ What is here may be the only record  │
│ of it.                               │
│                                      │
│  Keep writing  Esc                   │
│  Save as a draft  s                  │
│  Discard  d                          │
└──────────────────────────────────────┘
```

The buttons stand side by side where they fit, and under one another where
they don't.

**This question, the second one and the quit question take no key for their
first half second**, but `Ctrl+Q` and `Ctrl+C`. Escape and then `d`, `d` in
quick keys is a habit from other programs, and would throw the message away
unread.

**Two questions wait longer, until they have stood for one second without a
key** (5.1), since they can open in the middle of a sentence: 4.11, and the
quit question where plain `q` opened it. That `q` may be the first letter of
"quite good", whose `d` would quit. In these two Escape works at once: it only
goes back.

**The quit question about a send has no pause at all**, whichever key opened
it: `d` is no key there, and its `y` works at once, as built.

### 4.5 The second question

After `d`, only where a draft is stored:

```text
┌─ Delete the draft too? ──────────────┐
│                                      │
│ Your changes since 14:02 will be     │
│ lost. The draft can stay in Drafts.  │
│ Capital Y deletes it for good.       │
│                                      │
│  Keep writing  Esc                   │
│  Keep the saved draft  k             │
└──────────────────────────────────────┘
```

For a draft that was opened and not saved since, the first words are "Your
changes since you opened it will be lost."

Whole at 40x15. Escape, `n` and Enter go back to the form. The line with `Y`
is words, not a button (4.6). Where the stored message is not marked as a
draft, "It is not marked as a draft, so it may be a message you received."
stands above the buttons.

### 4.6 Deleting one from Mail

```text
┌─ Delete this draft for good? ────────┐
│                                      │
│ To:      ann@shop.example.test       │
│ Subject: Quote for 40 units          │
│                                      │
│ It is not marked as a draft, so it   │
│ may be a message you received.       │
│                                      │
│ It cannot be brought back. Capital Y │
│ deletes it for good.                 │
│                                      │
│  Close  Esc                          │
└──────────────────────────────────────┘
```

Whole at 40x15. The focus is on Close, and Enter never deletes: as in the
built "Delete for good...", the line with `Y` is words, not a button, so
neither Tab nor the mouse can reach it. The line on not being marked stands
only where that is so. Where the draft holds files, a line names them: "It
holds 1 file (quote.pdf)."

### 4.7 The review

```text
  Message   View   Go   Help                          you@example.org  F10 menus
 Send this message?
 From     you@example.org
 To       ann@shop.example.test
 Cc       Nobody
 Bcc      bo@shop.example.test
 Subject  Re: Quote for 40 units
 Copy     Will be kept in Sent
 Answered The original will be marked answered
 Draft    Will be removed from Drafts

 Hello Ann,

 Could you quote 40 units, delivered in March?

 You



────────────────────────────────────────────────────────────────────────────────
  Back  Esc     Send message  y
────────────────────────────────────────────────────────────────────────────────
 y sends, Esc goes back.

```

```text
  Message   View   Go   Help      you@example.org  F10 menus
 Send this message?
 From     you@example.org
 To       ann@shop.example.test
 Cc       Nobody
 Bcc      bo@shop.example.test
 Subject  Re: Quote for 40 units
 Copy     Will be kept in Sent
 Answered The original will be marked answered
 Draft    Will be removed from Drafts

 Hello Ann,

 Could you quote 40 units, delivered in March?

────────────────────────────────────────────────────────────
  Back  Esc     Send message  y
────────────────────────────────────────────────────────────
 y sends, Esc goes back.

```

A draft that will stay:

```text
  Message   View   Go   Help                          you@example.org  F10 menus
 Send this message?
 From     you@example.org
 To       ann@shop.example.test
 Cc       Nobody
 Bcc      bo@shop.example.test
 Subject  Re: Quote for 40 units
 Copy     Will be kept in Sent
 Answered The original will be marked answered
 Draft    Will stay in Drafts
        ! The draft holds formatting, which mailctl can't keep. It is sent as
          plain text.

 Hello Ann,

 Could you quote 40 units, delivered in March?

 You

────────────────────────────────────────────────────────────────────────────────
  Back  Esc     Send anyway  y
────────────────────────────────────────────────────────────────────────────────
 1 to check (!), 0 further down. y sends, Esc goes back.

```

```text
  Message   View   Go   Help      you@example.org  F10 menus
 Send this message?
 From     you@example.org
 To       ann@shop.example.test
 Cc       Nobody
 Bcc      bo@shop.example.test
 Subject  Re: Quote for 40 units
 Copy     Will be kept in Sent
 Answered The original will be marked answered
 Draft    Will stay in Drafts
        ! The draft holds formatting, which mailctl can't
          keep. It is sent as plain text.

 Hello Ann,

────────────────────────────────────────────────────────────
  Back  Esc     Send anyway  y
────────────────────────────────────────────────────────────
 1 to check (!), 0 further down. y sends, Esc goes back.

```

With cautions 17, 14 and 16 together:

```text
  Message   View   Go   Help      you@example.org  F10 menus
 Send this message?
 ! An earlier copy of this draft was gone from Drafts. It
   may have been sent from another program. This one is
   saved: you can leave it and look in your sent mail
   first. Capital Y sends it.
 ! Not in this message: 1 file (quote.pdf). The earlier
   draft has that, and was left in Drafts. Esc goes back.
 ! The earlier draft is still in Drafts. Don't send that
   one.
 From     you@example.org
 To       ann@shop.example.test
 Cc       Nobody
 Subject  Quote for 40 units
 Copy     Will be kept in Sent
────────────────────────────────────────────────────────────
  Back  Esc     Send anyway  Y
────────────────────────────────────────────────────────────
 3 to check (!), 0 further down. Y sends, Esc goes back.

```

The body has 13 rows at 60x20, and the three take 8 of them. **What asks for
`Y` stands first, and To is on screen without scrolling.** Rows below To give
way first: with the longest list of 5.4 and both sentences of 16 the three
take 11, and To is the last row on screen. Only with caution 1 or 18 above
them too, or with a long folder name, can To be further down.

**Until the review takes `y`** (5.5) its button is dimmed, and the last line
says so. Everything else is as drawn:

```text
────────────────────────────────────────────────────────────
  Back  Esc     Send anyway  Y
────────────────────────────────────────────────────────────
 3 to check (!), 0 further down. Y works in a second.

```

With nothing to check it reads "y works in a second, Esc goes back.". After
the second the line is as drawn further up.

**Once a key, or a click on the send button, was dropped**, the line goes on
saying that nothing went, until the review closes:

| | With nothing to check | With cautions |
|---|---|---|
| until the review takes `y` | "Not sent yet. Wait a second, then press y." | the same words, with `Y` where that is the key |
| from then on | "Not sent yet. y sends, Esc goes back." | "3 to check (!), 0 further down. Not sent yet: Y sends." |

It says "yet", so that nobody reads it as word of an earlier try.

### 4.8 Sent, and the draft is still there

```text
  Message   View   Go   Help                          you@example.org  F10 menus
 Message sent
 ! Do not send it again.
 Copy     Not kept
        ! mailctl said: the message was sent, but no copy could be put in Sent.
          The draft in Drafts still has the text.
 Draft    Still in Drafts
        ! mailctl said: the message was sent, and draft 13 is still in
          'Drafts': no copy of the message is known to have been kept, so
          mailctl left the draft there. Do not send the draft again.

 From     you@example.org
 To       ann@shop.example.test
 Cc       Nobody
 Subject  Quote for 40 units

 Hello Ann,

 Could you quote 40 units, delivered in March?
────────────────────────────────────────────────────────────────────────────────
  Done  Esc
────────────────────────────────────────────────────────────────────────────────
 Enter goes back to Mail.

```

```text
  Message   View   Go   Help      you@example.org  F10 menus
 Message sent
 ! Do not send it again.
 Copy     Not kept
        ! mailctl said: the message was sent, but no copy
          could be put in Sent.
          The draft in Drafts still has the text.
 Draft    Still in Drafts
        ! mailctl said: the message was sent, and draft 13
          is still in 'Drafts': no copy of the message is
          known to have been kept, so mailctl left the
          draft there. Do not send the draft again.

 From     you@example.org
 To       ann@shop.example.test
────────────────────────────────────────────────────────────
  Done  Esc
────────────────────────────────────────────────────────────
 Enter goes back to Mail.

```

The draft row and its `!` stand above the message, on screen without scrolling
at both sizes.

### 4.9 Already sent

```text
┌─ Already sent ───────────────────────────────────────────┐
│                                                          │
│ This draft seems to have been sent already: a message in │
│ 'Sent' is this one, perhaps with an earlier text. Its    │
│ UID is 212; h in Mail shows a message's UID.             │
│ Nothing was sent now.                                    │
│                                                          │
│ Compare the two. If the message is what you wanted,      │
│ delete the draft: D in the list. To send a changed text, │
│ copy it into a new message.                              │
│                                                          │
│  Close  Esc                                              │
└──────────────────────────────────────────────────────────┘
```

It stands over the form, at 60x20 whole. For that it is as wide as drawn, 58
columns, wherever the screen has them, and never as narrow as its buttons
would let it be.

### 4.10 Quitting

```text
┌─ Quit? ──────────────────────────────┐
│                                      │
│ What you wrote is not kept anywhere. │
│                                      │
│  Stay  Esc                           │
│  Save as a draft and quit  s         │
│  Quit without saving  d              │
└──────────────────────────────────────┘
```

While a save is under way:

```text
┌─ Quit? ──────────────────────────────┐
│                                      │
│ The draft is still being saved. If   │
│ you quit now, what you wrote is      │
│ printed in the terminal.             │
│                                      │
│  Stay  Esc                           │
│  Quit now  d                         │
└──────────────────────────────────────┘
```

Where mailctl has stopped, on its screen or under it, with something unsaved:

```text
┌─ Quit? ──────────────────────────────┐
│                                      │
│ mailctl stopped, so this can't be    │
│ saved now. Quitting prints what you  │
│ wrote in the terminal.               │
│                                      │
│  Stay  Esc                           │
│  Quit now  d                         │
└──────────────────────────────────────┘
```

Whole at 40x15. The focus is on Stay.

### 4.11 Saving without something

Before the first save that would leave out a file, an address or characters:

```text
┌─ Save without this? ─────────────────┐
│                                      │
│ The new draft will not hold 1 file   │
│ (quote.pdf).                         │
│                                      │
│ The earlier draft has that, and      │
│ stays in Drafts.                     │
│                                      │
│  Keep writing  Esc                   │
│  Save without it  y                  │
└──────────────────────────────────────┘
```

Whole at 40x15 but where a name folds; there the words scroll and the buttons
stay. The focus is on "Keep writing"; Escape, `n` and Enter do that, and
nothing was saved. Where an address is among what is left out, a line more:
"To write to that address, type it on the form."

**It takes no key until it has stood for one second without one**, as 5.1 has
it, whichever key asked for it: `Ctrl+D` is pressed in the middle of a
sentence, and the `y` of a word would accept it. Escape works at once: it
keeps everything.

## 5. Interaction model

### 5.1 What a save sends

A save is `mail.draft.save.plan`, then `mail.draft.save.execute` at once.

**The first save of a new message or a reply** sends every field of the form,
as its own plan would (`new-message.md` 5.3). For a reply also `answers`,
`folder` and `uidvalidity` of the original; `to` only where the user changed
it, and `cc` always. The text goes whole, the quote as it stands.

**From then on the form belongs to that draft.** It holds the `uid` and
`uidvalidity` of the result, and each later save sends them as `replaces` and
`uidvalidity`, **with only the fields changed since the last save**. What is
left out, mailctl keeps: the names in To and Cc, Bcc, and the added headers.

- **Bcc and `headers` are never sent for a stored draft**, so a save never
  changes them.
- A field the user emptied is sent empty: `[]`, or `""`.
- **`Ctrl+D` is dimmed** where there is nothing to save: on a form with
  nothing in To, Cc, Subject or the text; on a reply as it opened; and with
  nothing changed since the last save. Pressed, it says which. Two forms with
  nothing changed are exempt: one whose draft holds what mailctl can't keep
  (5.4), and one whose draft was found gone (5.7). **A stored draft that was
  emptied** has words of its own, from `Ctrl+D` and from `s`: "nothing is
  written yet" would be untrue, and mailctl refuses to save it
  (`draft_empty`). One that still has a Bcc is not empty, and is saved.
- To, From or the text may be missing. A draft is allowed to be unfinished.

**Typing goes on during a save by `Ctrl+D`, and by that alone.** What was on
the form when the key was pressed is what is saved, and anything typed since
counts as changed. `Ctrl+S`, `Ctrl+D` and "Delete this draft..." wait until it
is done.

**Nothing takes the keys of somebody typing.** During such a save, the
password prompt, a failure's popup and the "mailctl stopped" screen wait until
no key has come for one second. Until then the letters go on into the text,
and the lower line says `mailctl needs you: stop typing for a second.` What
then opens drops every key but `Ctrl+Q` and `Ctrl+C` **until it has stood for
one second without a key**, however long that takes; not for a fixed second,
as an outcome does. **Plain `q` is dropped with the rest**, also on the
"mailctl stopped" screen, where it quits later: to a typist it is a letter,
and it would take them out of the TUI, with what they type next going to the
shell. Once a key was dropped the lower line has the same words again,
until keys are taken. So the end of a sentence never goes to the server as a
password, and no popup closes unread, unless the user first left what opened
alone for a whole second. A paste counts as a key. Nor does the focus move to
a field at fault where something was typed since `Ctrl+D`: the words under the
field and the status line are there, and the focus stays.

**The "mailctl stopped" screen takes the whole of this rule wherever a form is
open**, with a save under way or none: mailctl can stop at any moment, and the
user may be in the middle of a word. It waits for the pause, and once open it
drops every key but `Ctrl+Q` and `Ctrl+C`, `Ctrl+R` too, for its second. Where
nobody was typing it opens at once, and still has that second.

**Four things take no key for their second though nothing waited for them to
open**: the question of 4.11, and a quit question that plain `q` opened, which
both let Escape by (4.4); the review (5.5), which lets more keys by; and the
"mailctl stopped" screen where it comes over a password prompt, whatever the
prompt was for. That one starts its second afresh when it opens, also where
the prompt's own had ended: whoever was typing a password is typing still.

**Escape, `Ctrl+S` and `Ctrl+D` don't wait for the pause**, nor do `y` and `Y`
on a review, which then send nothing. Pressed while a
failure's popup or the "mailctl stopped" screen waits, each shows it at once
and does nothing else: no question, no review and no second save before the
user has read that the first one failed. That key counts as the last one
typed, so what opens takes keys a second after it. While the password prompt
waits, `Ctrl+S` and `Ctrl+D` show it in the same way, and Escape stops the
save, as below, so that no prompt opens.

**A save by `s`, in the keep question or the quit question, shuts the form**
as a plan does: every key but Escape, `Ctrl+Q` and `Ctrl+C` is dropped until
the answer. The form closes on that answer, and a letter typed meanwhile would
be lost with it. It closes only on a result; on anything else it opens again,
whole.

**Escape during a save** stops the wait, as for every change in Mail, and
opens nothing. If mailctl had begun to write, the answer still counts: the
form takes the new `uid`, and the status line says that the draft was saved.
If the answer is a failure, it is told as any other. Until the answer comes
the form can't be left but by quitting, and Escape again says `Esc: waiting to
hear whether the draft was saved.` After an `s`, Escape also calls off the
leaving or the quitting: whatever the answer, the form stays.

### 5.2 What a save answers

| The result | The status line | The form remembers |
|---|---|---|
| `replaced` null, or `removed` true | `Draft saved in {Drafts}.` | the draft |
| `removed` false, any reason but `already_gone` | `Draft saved. The earlier copy is still there too.` | the draft, and that an earlier copy stayed |
| `removed` null | `Draft saved. The earlier copy may still be there.` | the same |
| `already_gone` | `Draft saved. The earlier copy was gone already.` | the draft, and that something else changed it |

**An earlier copy that stayed is a `!` line under the title**, with the
reason: `An earlier copy is still in Drafts: {why}.` Several are one line,
with their number and the last reason. With `already_gone` the line says that
another program may have saved or sent it. Both are remembered by draft
(5.14), so they stand again when `e` opens it later.

If the form closed with that save, Mail's status line has the words above.

### 5.3 Resuming

`mail.draft.show` with the `uid` and `uidvalidity` of the row. The form opens
at once. Keys typed while it waits are dropped, all of them; Escape stops it
and goes back to Mail.

| Field | Holds |
|---|---|
| From | `from.address`. One that is not in the list stands under "Another address...". Null: unset, "Choose an address" |
| To, Cc | the addresses alone, separated by a comma and a blank. The names stay in the draft while the field is not changed |
| Subject, text | `subject`, `body` |

- **The form opens at its top**, with every `!` line from its first word, also
  where the part with the focus is then below the screen, as at 40x15. The
  first key typed into that part, or a Tab, brings it on screen.
- "Reply to all" is not there, nor any hint that needs the original.
- The title is "Draft" for a message and for a reply.
- **`answers` null and `in_reply_to` set**: the Answers row says that the
  message can't be found.
- **An answer whose `folder` is not the folder of the row** fills in nothing.
  A popup names both, and says to open the other (7.5).
- `e` changes nothing on the server and marks nothing.

### 5.4 What mailctl can't keep

From `lost`. One `!` line under the title, naming each that is so:

| In `lost` | Named as |
|---|---|
| `attachments` | `{n} files ({name}, {name})`; up to two names, then "and N more"; a part with no name is "a part with no name" |
| `unreadable` | `an address in {To} that can't be read ({text})` |
| `characters` | `characters that can't be read` |
| `formatting` | `formatting` |

`headers` is not named: another program's notes to itself, which the user
never wrote. `h` in Mail shows them.

What stands after it depends on what the user can do:

| | The line ends | `Ctrl+S` |
|---|---|---|
| `sendable` true: formatting alone | `It is sent as plain text, and this draft stays.` | works |
| `sendable` false | `It can't be sent from here. Ctrl+D saves a draft you can send, without that.` | dimmed. Pressed, it says to send it with the program that wrote it |

**`Ctrl+D` works on such a draft even with nothing changed**, since what it
saves is another thing than what is stored.

**A save that would leave out a file, an address or characters asks first**
(4.11), whether by `Ctrl+D`, by `s` in the keep question or by `s` in the quit
question. Escape goes back to the form from each of them, and nothing is
saved, left or quit. `y` goes on with what was asked. It is asked once: a form
where `y` was said does not ask again, also where that save failed. Formatting
alone needs no question: the words stay, and nobody misses them unawares.

The new draft lacks what was named, and the old one stays as it was. From then
on:

- the form belongs to the new draft, and `Ctrl+S` works;
- the line reads `Not in this draft: 1 file (quote.pdf). The earlier draft has
  that, and was left in Drafts.`;
- the review says the same, as caution 14. Caution 16 stands under it and
  means the same draft: the one that has the file is always one of those 16
  is about. So both call it "the earlier draft" (T-28);
- **the second sentence is left out**, of the line and of the caution, once
  that draft was deleted or moved from this TUI, was found gone, or can't be
  found because the folder's numbers changed. What is missing is still named;
- **both are remembered by draft until the TUI ends** (5.14). The new draft's
  own `lost` is empty, so nothing else could tell. Closed and opened again,
  here, it still says so on the form and on the review.

So until the TUI ends, nothing is left out without being named on the screen
that asks to send. After a restart nothing can tell (D-6).

**`marked_as_draft` false** adds its own `!` line: the message isn't marked as
a draft, may be one the user received, and stays whatever is done here.

### 5.5 Sending

**A form that never was a draft sends as built**, by `mail.send` or
`mail.reply`. One that is or was a draft sends by `mail.draft.send`, and by
nothing else: the other methods would leave out Bcc, added headers and the
message it answers.

`Ctrl+S` waits for From, for somebody in To, Cc **or Bcc**, and for text.
Then:

1. Changed since the last save: the save of 5.1, with "Saving the draft first
   ..." for its wait. If it fails, there is no review, and the form says why.
2. `mail.draft.send.plan`, and the review.

From `Ctrl+S` to the review the form can't be edited, as built for a plan, and
every key but Escape, `Ctrl+Q` and `Ctrl+C` is dropped, plain `q` among them.
It is only the save of `Ctrl+D` that lets the user type on.

**The review takes no `y` and no `Y` until it has stood for one second with no
key typed.** This holds for every review that asks to send: of a reply, a new
message and a draft, after `Ctrl+S` and after `p`. Keys are dropped while the
review is on its way, but whoever is typing may not have looked up, and the
`y` of "you" would send it.

- The second starts when the review is first seen, and starts again with each
  key typed: a letter, a digit, a sign, a blank, Enter, Backspace, `Delete` or
  a paste. **All of these are dropped meanwhile**, whatever they do later: `q`
  does not quit, and `?` and `1` open nothing. A click on the send button is
  dropped too, but starts nothing again.
- `Ctrl+Q`, `Ctrl+C`, Escape, `F10` and the keys that scroll work at once, and
  start nothing again: none of them sends, and reading is what the second is
  for. `Tab`, `Shift+Tab`, `Ctrl+S`, `Ctrl+D`, `Ctrl+P` and `F1` do here what
  they do as built, and start nothing again either.
- **After that second the review takes its keys. One of the keys above that
  does nothing on it starts the second again**, with the button dimmed and the
  line of 4.7: whoever stopped for a second to think is typing still, and the
  `y` of "thank you" comes after six such keys. `y`, `Y` and every key that
  the review has a use for do what they do, and start nothing again.
- `q` is one of those: it opens the quit question, which waits a second of its
  own (4.4).
- What the screen shows is 4.7.

**The review** is drawn from the plan. Its title is the kind's own; for a form
opened with `e`, "Send this message?". The Answered row stands only where
`in_reply_to` is set. New cautions, after those of `reply.md` 5.4 and
`new-message.md` 5.4, which hold:

| # | Under | When | Says |
|---|---|---|---|
| 13 | Draft | `draft.reason` is not null | why it will stay: 7.4 |
| 14 | the title | the form saved this draft without something an earlier one holds | what isn't in this message, and that the earlier draft has it, where it still does (5.4) |
| 15 | From | `from.configured` is false, and `from.header` is null | the address is the draft's, not one in the user's settings. Esc goes back to choose another |
| 16 | the title | another copy is or may be in the folder: 5.2, or a save nobody can vouch for (5.7) | it is there, or may be, and is not to be sent |
| 17 | the title | the draft was once found gone from the folder (5.2, 5.7) | it may have been sent from another program; where to look; that `Y` sends |
| 18 | the title | this draft was sent from here, and stayed (5.6) | when; that `Y` sends it again |

**16 stands on every review where it is so, also that of a form that sends by
`mail.send` or `mail.reply`.** After a first save that may have worked, the
form holds no draft and sends as built, and the copy that may lie in Drafts
has a Message-ID of its own: mailctl can't catch it being sent later.

**17 asks for a capital `Y`, as 1 does**: both mean that somebody may have the
message already. A gone draft saved anew has another Message-ID, so mailctl
can't catch that second send either. 18 asks for it too. 15 never blocks. The
others ask for `y`. The order under the title is 1, 18, 17, 14, 16. With
caution 15, Escape goes to From. A message that can't be marked answered
(`original_unknown`) is a plain row, as every such row is.

**Sending** is the built send, with `mail.draft.send.execute`: once for a
plan, never repeated by the password loop or the retries.

### 5.6 The outcomes

Judged as built. The Draft row, from the result's `draft`:

| `draft` | Row | Under it |
|---|---|---|
| `removed` true | `Removed from {Drafts}` | |
| `reason` `already_gone` | `Was gone from {Drafts} already` | |
| `removed` false | `Still in {Drafts}` | `!`, "mailctl said:" and `notice`, whole |
| `removed` null | `Not known` | the same |
| absent, as after an error with `data.sent` true | `Not known` | `!` `Nobody can say whether the draft was removed.` |

- **`draft` counts among what is unfinished**, beside `copy` and `answered`.
  So "Do not send it again." stands at the top wherever a draft is or may be
  left. A login refused in `draft.error` counts as one in the other two.
- **Where the draft is still there, no line says that the text is the only
  copy** or is lost on leaving. Under Copy stands instead `The draft in
  {Drafts} still has the text.`
- **Where caution 14 or 16 stood**, the outcome has its line too, under the
  title: the other copy is, or may be, in Drafts, and is not to be sent. Not
  for a 14 that had lost its second sentence (5.4): no copy is known to be
  there. This holds for a form that sent by `mail.send` or `mail.reply` as
  well, though it has no Draft row.
- Left with a draft still there, or with a copy that is or may be there,
  Mail's status line says so.
- **Not sent**: the form, whole, and the draft as it was stored. The line on
  what is kept reads `What you wrote is saved as a draft in {Drafts}.`
- **Not sent, with the password from a setting refused** (`auth_failed`): the
  built words end by saying that quitting prints the text. A draft that was
  sent as stored prints one line and no text (5.9), so after "Correct the
  password setting, quit, and start the TUI again." stands `Quitting loses
  nothing: e on the draft opens it again.` A message that is no draft keeps
  the built words.
- **May have been sent**: the same line, and the way on is to ask the
  recipient, then to delete the draft or to send it.

**What was tried is remembered by draft, until the TUI ends** (5.14). So a
draft whose send may have gone says so when `e` opens it again, and its review
asks for `Y`. A reply's tries are remembered by its original too, as built.

**`draft_already_sent`**, from the plan or the execute, opens the popup of 4.9
over the form, with `sent_folder` and `sent_uid`. It offers no way to send.
From the execute, the review closes first. Nothing was sent, so no try is
remembered.

### 5.7 When something fails

Every failure leaves the form, its text and its focus. A popup over the form
unless the table says otherwise; its heading is "Save as a draft", and its
first line says "The draft was not saved." but for the three that can't know.

| Code | What it says, beside mailctl's own words |
|---|---|
| `no_drafts_folder` | set `drafts_folder` to the folder for drafts, then start the TUI again |
| `recipient_unreadable`, `address_invalid` | no popup: under the field, as for a review, with the focus there (but see 5.1). The status line: `Not saved: correct the address, or clear it.` From `s`, in either question, the same: nothing closes and nothing quits |
| `draft_empty` | no popup: the status line's words for an emptied draft (7.3), from `Ctrl+D` and from `s` |
| `draft_characters` | no popup: the status line names the part, and the focus goes there. For `names` and `added headers`, a popup |
| `append_failed`, and any other | mailctl's words, and that `Ctrl+D` tries again |
| `draft_unconfirmed`, `append_unconfirmed`, and `-32603` from the execute | first line `The draft may have been saved.`; that another mail program can show whether it is in Drafts, and that saving again may leave two |
| `no_such_message`, `uidvalidity_changed`, on a save over a draft or a send | no popup: the draft is gone, below. From the execute of a send: "Not sent", as built, and the line below once back on the form |
| `draft_too_deep` | on `e`: mailctl's words, and that another program must open it. No form |
| the original of a reply is gone (`no_such_message`, `uidvalidity_changed`), on a save that gives `answers` | the line of "A reply whose original is gone", below. The form stays, also after `s` |
| `-32601` | by the key: on a save, a popup with `This mailctl is too old to save drafts. Update mailctl.`, from `s`, and from the first `Ctrl+D` even where the TUI knew it already (3.5); on `e`, the status line's `This mailctl is too old to open drafts. Update mailctl.`; on `D` nothing is said, and the built delete goes on (3.5) |

**A save nobody can vouch for** is one of the three codes of that row, or
mailctl stopping during a save. A `!` line under the title says that a copy
may be in Drafts, and not to send that one. The form keeps the draft it had,
or none. Nothing is tried again by itself. The line, caution 16 and the
outcome's line stand from then on, **whatever is saved or sent after it and by
whatever method** (5.14). The words don't send the user to look in Drafts from
here: that list is behind the form.

**A draft that is gone** was sent, deleted or saved over somewhere else. The
form keeps everything. A `!` line says so. The next `Ctrl+D` saves it as a new
draft: every field, the Bcc and headers that `show` or the last save's plan
gave, and `answers` where it was known. `Ctrl+S` does that save first. Nothing
is saved again without one of these keys. **That it was gone is remembered
with the new draft** (5.14), through any number of saves, and after the form
was closed: its line stays under the title, and every review has caution 17.
So the user can leave to look in their sent mail, as the caution says, and
come back to a draft that still warns.

**After `uidvalidity_changed`** the draft may well be there still, under
another number. The line says that instead, and both cautions follow: 17, and
16 with "may be". A plan of a save, a send or a delete that names another
folder than the draft's is dropped, never executed, and taken as this code:
mailctl was started again with another drafts folder.

**A reply whose original is gone** before the reply was ever saved, or while
its own draft was gone, can't be a reply any more, but it can be kept, and
sent as a message. It is found by `Ctrl+D` or `s`, or by the plan of `Ctrl+S`
(`reply.md` 5.1). Either way:

1. One `!` line stands on the form from then on: `The message you are
   answering is gone. Ctrl+D saves your reply as a draft, which you can then
   send. It will answer no message.` On a reply it is in the row above the
   title, which never scrolls away; on a draft opened with `e`, under the
   title. The popup says the same after mailctl's words. Nothing is saved by
   itself.
2. The next `Ctrl+D`, or `s`, sends every field, with To, Cc and Subject as
   the form shows them, and no `answers`. Until then `Ctrl+S` is dimmed.
3. Once saved, the line reads `This answers no message: the one you were
   answering is gone.` It stands under the title, on a reply too, until the
   form closes. The title stays "Reply to ...": it is how the user knows which
   one this is.
4. `Ctrl+S` works, by `mail.draft.send`. The review has the Answered row,
   plain and without `!`: `No message: the one you were answering is gone`.

Opened later with `e` it is a draft that answers nothing, and says nothing of
it: there is nothing left to do. Quitting before step 2 asks with `s` and `d`,
and `d` prints the text, as built. Where mailctl is too old for drafts, the
built words stand (`reply.md` 5.1).

**`remove_unsupported`**, on deleting: the popup says that the mail server
can't delete one message alone, and that `Delete` in the list moves the draft
to the trash folder. Nothing was deleted. On such a server each save leaves
the copy before it, and the line of 5.2 counts them.

**The password** is asked for as for any request. Its first line during a save
is `The draft is not saved yet. Saving it needs the password.` Declined: not
saved, and the form stays.

### 5.8 Leaving the form

"Changed" is what it is as built, but **since the form was opened or last
saved, whichever is later**.

| The form | Escape |
|---|---|
| not changed, never tried | closes |
| not changed since it was saved, last try not sent | closes: the draft has it all |
| not changed since it was saved, a try may have gone | closes; what was tried is remembered (5.6) |
| changed, or tried and never saved | the keep question |
| its draft was found gone, and it was not saved anew | the keep question, changed or not: the form holds all that is left |

| In the keep question | |
|---|---|
| `s` | asks 4.11 first where that is due. Then saves, with the form shut, and closes on a result |
| `d`, nothing stored, or the draft was found gone | closes. What was written is gone, and Mail's status line says so |
| `d`, a draft is stored | the second question |
| Escape, `n`, Enter | the form, as it was |

| In the second question | |
|---|---|
| `k` | closes. The draft stays as it was last saved, and Mail's status line says so |
| `Y` | `mail.draft.discard.plan` and `.execute`, then closes. A failure keeps the form, and says so |
| Escape, `n`, Enter | the form, as it was |

"Delete this draft..." in the menu opens the question of 4.6 over the form,
with a line on the changes where there are any. An earlier copy that stayed is
not deleted with it, and the status line says so.

### 5.9 Quitting

| | Quitting |
|---|---|
| a send is under way, or was sent | as built, with no pause before `y` (4.4) |
| a save is under way | the second question of 4.10: Stay and `d`. It closes by itself once the answer is there, as built for a send |
| mailctl has stopped, or stops while the question is up, and something is unsaved | the third question of 4.10: no `s`, which could save nothing |
| nothing changed since the last save | asks nothing. A try that failed or may have gone prints its line, and that the draft is saved |
| changed, or tried and never saved, or its draft was found gone | 4.10. After a try, with nothing stored, the first words are those of 7.5: only quitting without saving prints now |

- `s` asks 4.11 first where that is due, then saves with the form shut, and
  quits on a result only. It prints `Your message is saved as a draft in
  {Drafts}.` **After a try that may have gone, the built lines for that stand
  above it**: the TUI started next remembers no try.
- `d` quits. A stored draft stays as it was last saved. There is no second
  question.
- **`d` prints the message in three cases more than built**: after a save that
  failed or that nobody can vouch for, during a save, and where mailctl has
  stopped. During a save it prints the line above alone only where the answer
  still came, was a result, and nothing was typed since. The line over the
  message says which it is (7.5).
- **To and Cc are printed from the last plan that gave a result**, of a save
  or of a send, whatever became of it after: a plan is where mailctl checks
  them, so a save whose execute then failed has them too. A plan that was
  refused gave none, and those of the plan before it stand. A draft opened
  with `e` starts with those of `mail.draft.show`. **What stands in the fields
  is never printed**: it may be a password typed in the wrong place. So a line
  says what is missing, above `To:`. It is read with the TUI gone, so it names
  the fields:
  - To or Cc on the form is no longer what that plan was asked with: `To and
    Cc as mailctl last checked them. Later changes are not shown.`
  - neither a plan nor `mail.draft.show` ever gave a result, and something
    stands in To or Cc: `What you typed in To and Cc is not printed: mailctl
    never checked it.`, and no `To:` or `Cc:` line.
  - Neither is so: no such line.

  This holds wherever quitting prints a new message or a draft, after a try to
  send as well.
- **A draft's Bcc and added headers are printed too**, where it has any: a
  `Bcc:` line after `Cc:`, then each header as `{name}: {value}`, then
  `Subject:`. They came from mailctl and can't be typed here, so nothing in
  them can be a password, and where the draft is gone nothing else has them.
  They are those of 5.7: of `show`, or of the last save's plan.
- **The form decides whether it prints as a reply or as a draft.** One opened
  with `r`, `R` or `A` prints its text alone, as built, also once it was saved
  as a draft. One opened with `e` prints as a draft, also where it answers a
  message.
- `y` does nothing here now, but where only a send under way is asked about.

### 5.10 Mail, afterwards

**The list is read again when the form closes, if it shows the drafts folder**
and a draft was saved, sent, deleted or found gone. It keeps its place, as
`Ctrl+R` does. Any other folder is left alone, as built.

**The highlight goes to the draft just saved only where the user was on that
draft**: the form was opened with `e` on it, and the highlight was not moved
since the form closed. What the guard on a highlight that moved does then
("Not done: the highlight moved.", #591 - the highlight guard) goes by the row
they were on:

- **it has gone from the list**, as after most saves: the guard does not hold
  the next key back. The user has just left that very message;
- **it is still there**, since the save could not remove the earlier copy
  (5.2): the guard holds back one key. Two rows now look alike, and a `Delete`
  meant for the old copy must not take the new text.

**In every other case the highlight stays on the message it was on**, and the
guard is as built:

- a new message or a reply was saved: the new draft is in the list, and the
  highlight is where it was before `c`. The next key acts on that message;
- the user moved after the form closed, before the list was read: the
  highlight stays where they moved it;
- the message under the highlight is not there any more, as after a send: the
  highlight goes to the next row, and the guard holds back one key.

**`e` on a message ends the guard for it**, as Enter does: whoever opened it
has seen it. So after a send, `e` on the next draft, Escape or `k`, and then
`D` asks at once.

A draft deleted with `D` leaves the list as a message deleted there does.

### 5.11 From Mail: `D`

In the drafts folder `D` plans `mail.draft.discard` (but see 3.5), and the
question is drawn from the plan's `draft`. `Y` executes it; `y` does nothing
and says that `Y` does. In any other folder, and for a search in another
folder, `D` is as built. `X`, `m`, `M` and `Delete` are as built everywhere.

`no_such_message` from the execute: it was gone already; the list is out of
date.

**Every act names the message by the row its key was pressed on**: folder,
`uidvalidity` and `uid`, held from that key to the end, wherever the highlight
goes meanwhile. That includes the built delete that takes over on an older
mailctl (3.5). **A plan about another folder is refused**, as `e` refuses such
an answer (5.3): where the plan's `draft.folder` is not the row's folder, no
question opens, `plan.discard` drops it, and a popup headed "Delete this
draft" has the words of 7.5. The same number there is another message.

### 5.12 The rest

- **mailctl stops.** The stopped screen's line gains, where a save was under
  way: `The draft may not have been saved.` It is a save nobody can vouch for
  (5.7). What it says of the form (7.4) is worked out as the screen opens,
  after the pause: what was typed meanwhile is not in the draft.
- **Another section** may be opened during a save. The save goes on, and the
  status line there says how it ended.
- **Characters** in what a draft holds are made safe as in `reply.md` 4.6:
  file names, header values, the text of an address that can't be read.
- **`NO_COLOR`**: `d` in the list, the words in the title row, `!`, and the
  outcome's words carry everything.
- **`Ctrl+E`** works on a draft as on any form.

### 5.13 Keys, added

| Screen | Key | Does | Where it is listed |
|---|---|---|---|
| Mail: list, message, in the drafts folder | `e` | Edit draft... | Message menu, `?`, `Ctrl+P`, a tip |
| | `D`, `Shift+Delete` | Delete this draft for good... | Message menu, `?`, `Ctrl+P` |
| Form | `Ctrl+D` | Save as a draft | Message menu, `?`, `Ctrl+P`, its button, a tip |
| Keep question | `s` | Save as a draft | its button |
| | `d` | Discard | its button |
| | `Escape`, `n`, `Enter` | Keep writing | its button |
| Second question | `k` | Keep the saved draft | its button |
| | `Y` | Delete for good | a line of words |
| | `Escape`, `n`, `Enter` | Keep writing | its button |
| Quit question | `s`, `d` | Save as a draft and quit; Quit without saving | its button |
| | `d`, during a save or with mailctl stopped | Quit now | its button |
| Save without this? | `y` | Save without it | its button |
| | `Escape`, `n`, `Enter` | Keep writing | its button |
| Delete question | `Y` | Delete for good | a line of words |

**Tab goes** as built, with Save between Review and Cancel.

### 5.14 What the TUI remembers of a draft

By folder, `uidvalidity` and `uid`, **until the TUI ends**, whether the form
is open or closed. Each stands as a line under the form's title, in this
order.

| Kept | Set by | The next reviews |
|---|---|---|
| each try that may have gone, as built | a send, 5.6 | caution 1, `Y` |
| that it was sent and stayed, and when | an outcome "sent" whose `draft` is not known to be removed, 5.6 | caution 18, `Y` |
| that it was found gone | `already_gone`; a draft that is gone, 5.7 | caution 17, `Y` |
| what was left out | a save without a file, an address, characters or formatting, 5.4 | caution 14 |
| that another copy is, or may be, there | `replaced`, 5.2; a save nobody can vouch for, 5.7 | caution 16 |

- **It moves to the new `uid` with each save**, and what a save adds is added
  to it. Nothing a save does clears any of it.
- A form with no draft yet holds it itself, and takes it into the draft with
  the first save. If it is sent before that, its review and outcome have it.
- It ends with the draft: removed after a send, or deleted here.
- **A copy whose number is known, deleted or moved from this TUI, is
  struck**: nobody can send it by mistake now.
- "Last try not sent" goes when the form closes, as built.

## 6. What the build touches

### 6.1 Reused

The write form, the review and outcome screen, `Sending`, `judge`, `Tries` and
`Past`, `FromSelect`, `Popup`, the password prompt, and Mail's own `ask` with
its retries and waits. A third `Kind` holds a draft's methods and words.

### 6.2 Where the built code would go wrong

- `Sending.unfinished()` looks at `copy` and `answered` alone. A draft left
  behind would show as plain "Message sent".
- `Sending.login_refused()` looks at the same two.
- `not_marked()` has no words for `original_unknown`.
- `Ctrl+D` is bound in `ReplyText` and `MailField` by Textual, as `Ctrl+E`
  was.
- "This text is the only copy. It is lost when you leave." is false with a
  draft still stored.
- A form that sends a stored draft by `mail.send` would drop its Bcc and
  headers without a word.
- The password prompt and the "mailctl stopped" screen open at once, whatever
  is being typed (`on_api_request`, `show_stopped`), and a new `Input` takes
  the focus.
- `untried_question()` asks on the "mailctl stopped" screen too, and quitting
  from it prints nothing.
- `show_stopped` waits for a pause, and guards the screen, only during a save
  by `Ctrl+D`. mailctl can stop with a form open and no save.

### 6.3 Checks that change

The build carries these into the two specs, in the same pull request.

| Where | Changes |
|---|---|
| `reply.md` 2.5, 4.4, 4.9, 5.7 but for its first point; checks 54, 56, 63 | the discard question is the keep question; `s` and `d`, not `y`; quitting gains `s`, but not on the stopped screen; each takes no key for its first half second, and a quit question that plain `q` opened none but Escape until one second without a key (4.4) |
| `reply.md` 5.5, first point; checks 34, 43 and every other that presses `y` or `Y` on a review. `new-message.md` 5.5; N28, and every other that does | the review takes neither until it has stood one second with no key typed (5.5 here). They press it after that second, and hold as they are from there. Pressed twice together after it, one execute |
| `new-message.md`, by hand, step 4 | `y` is pressed once the last line says that `y` sends |
| `reply.md` 5.1, on an original that is gone | where mailctl knows drafts, `Ctrl+D` saves the text as a draft that answers no message (5.7) |
| `reply.md` 5.7, `new-message.md` 7.5: the words on quitting after a try | "Quitting without saving prints ..." (7.5) |
| `new-message.md` 5.6 and 7.7, on To and Cc; N46 | they are those of the last plan that gave a result, of a save too, under one of two lines; a draft's Bcc and added headers are printed too (5.9) |
| `reply.md` 5.5, on a key after a quit key; check 34. `new-message.md` N64 | `Ctrl+Q` and `y` posted together on the review: nothing is sent, the TUI runs on, and the quit question is up. `d` after the pause quits, and nothing was sent |
| `reply.md` 2.1, on what does not wait | during a save by `Ctrl+D` the prompt waits for a pause, and the stopped screen does wherever a form is open (5.1). A stopped screen that comes over a password prompt opens at once. Either way it takes no key but `Ctrl+Q` and `Ctrl+C` until a second without one |
| `reply.md` 5.9; checks 50, 51, 56. `new-message.md` 5.7; N45, N47, and every other that presses a key on the stopped screen with a form open | they press it, `q` and `Ctrl+R` too, once that screen has stood a second without a key (5.1). In the question that `q` opened there, `d` a second later (4.4) |
| `reply.md` 2.5, `new-message.md` 2.4, on what quits | `d` quits, and `s` once it is saved; `y` only while a send is under way |
| `reply.md` 2.1 to 2.3, 3 | the three replies are not offered on a draft in the drafts folder |
| `reply.md` 4.9 | `Ctrl+D` is no longer the text box's own; new rows |
| `reply.md` 5.8; checks 44, 45 | a reply sent from a draft counts among its original's tries |
| `reply.md` check 37 | the same holds for `draft` |
| `reply.md` check 52 | the same with `draft.error` |
| `reply.md` check 59 | a form saved as a draft prints its line, not its text; a reply never sent from prints its text in the three cases of 5.9 |
| `reply.md` check 65; `new-message.md` N54, N74 | the guards visit the screens of this spec |
| `reply.md` check 81 | the README lists these keys too |
| `reply.md` 8.1, and `new-message.md` 11, their rows on the draft question | no longer departures |
| `new-message.md` 2.3, 2.4, 4.3, 5.6; N44, N45, N52, N61 | as the first row |
| `new-message.md` 5.5, "as long as the form" | until the TUI ends, once it is a draft (5.14) |
| `new-message.md` 5.6; N46 | as check 59: a form never tried prints in the three cases of 5.9 |
| `new-message.md`, by hand, step 5 | Escape asks "Keep this message?". Escape keeps everything, and `d` goes back to Mail |
| `new-message.md`, by hand, step 6 | `d` quits, not `y`. The terminal still shows nothing of the message |
| `new-message.md` N49 | Tab passes Save |
| `new-message.md` N50, N51 | hold for the rows and buttons of this spec too |

Every other check of the two specs still passes unchanged. **58, 79 and N63
hold as they are**: they press `y` in the quit question about a send, which
has no pause. 41 and N69 hold for a message that is no draft; one that is has
other words (5.6). N23 and N30 hold: a message that never was a draft has no
Draft row. After a save nobody can vouch for it has caution 16 and its line on
the outcome, which neither check meets.

## 7. Words

`{...}` is filled in. `{Drafts}` is the folder's name, cut in the middle where
the line would be too long. Lengths are in columns, the longest allowed.

### 7.1 Finding it

| Where | Words | Longest |
|---|---|---|
| menu, `?`, `Ctrl+P` | `Edit draft...` | 40 |
| the same, form | `Save as a draft`; `Delete this draft...` | 40 |
| the same, Mail | `Delete this draft for good...` | 40 |
| tip, drafts folder | `Tip: e opens this draft to go on writing.` | 58 |
| tip, form | `Tip: Ctrl+D saves this as a draft.` | 58 |
| `e` elsewhere | `e: only a message in the drafts folder can be edited.` | 58 |
| `e`, mailctl too old | `e: this mailctl is too old to open drafts.` | 58 |
| `Ctrl+D`, the same, after the popup of 3.5 | `Ctrl+D: this mailctl is too old to save drafts.` | 58 |
| `r`, `R`, `A` on a draft | `{r}: this is a draft. e opens it to go on writing.` | 58 |
| empty drafts folder | `No drafts. A message you are writing can be saved here. c writes one.` | folds |
| a message's marks | `draft` | |

### 7.2 The form

| Where | Words | Longest |
|---|---|---|
| title | `Draft` | 20 |
| title row, right | `Saved as a draft at {14:02}`; `Changed since it was saved` | 28 |
| button | `Save  Ctrl+D` | 14 |
| wait | `Opening the draft ...`; `Saving the draft ...`; `Saving the draft first ...` | 40 |
| something waits for a pause | `mailctl needs you: stop typing for a second.` | 58 |
| Answers | `A message in {INBOX}. It will be marked answered.` | 2 rows of 48 |
| Answers, not found | `The message can't be found, so none will be marked answered.` | 2 rows of 48 |
| after Bcc and Headers | `(can't be changed here)` | 24 |
| title row, both | the title is cut with "…" to leave two blanks before the words on the right | |
| what can't be kept | `This draft holds what mailctl can't keep: {list}.` and an ending of 5.4 | folds |
| after a save without it | `Not in this draft: {list}. The earlier draft has that, and was left in {Drafts}.` The second sentence only where that is so (5.4) | folds |
| not marked | `This message is not marked as a draft. You may have received it, so it stays where it is.` | folds |
| earlier copy | `An earlier copy is still in {Drafts}: {why}.` | folds |
| several | `{3} earlier copies are still in {Drafts}: {why}.` | folds |
| may be | `An earlier copy may still be in {Drafts}.` | folds |
| `already_gone` | `The earlier copy was gone. Another program may have saved or sent it.` | folds |
| a save nobody can vouch for | `A copy of this may be in {Drafts}. Don't send that one.` | folds |
| the original of a reply is gone | `The message you are answering is gone. Ctrl+D saves your reply as a draft, which you can then send. It will answer no message.` | folds |
| the same, once saved | `This answers no message: the one you were answering is gone.` | folds |
| gone | `This draft is no longer in {Drafts}. It may have been sent or deleted elsewhere. Ctrl+D saves it again.` | folds |
| sent, and stayed | `This draft was sent at {14:10} and stayed in {Drafts}. Don't send it again.` | folds |
| gone, saved anew | `An earlier copy of this draft was gone from {Drafts}. It may have been sent from another program.` | folds |
| `uidvalidity_changed` | `The numbers in {Drafts} changed, so this draft can't be found again. It may still be there, or have been sent. Ctrl+D saves it as a new draft.` | folds |

### 7.3 The status line, each at most 58

| When | Words |
|---|---|
| saved | the four of 5.2 |
| `Ctrl+D`, empty | `Ctrl+D: nothing is written yet.` |
| `Ctrl+D` or `s`, a stored draft emptied | `The draft is empty now. Delete it, or write something.` |
| `Ctrl+D`, unchanged | `Ctrl+D: nothing has changed since it was saved.` |
| `Ctrl+D` or `Ctrl+S` during a save | `{key}: the draft is still being saved.` |
| "Delete this draft..." chosen in the menu during a save | `Delete this draft...: the draft is still being saved.` |
| the same, while a review is being prepared | `Delete this draft...: the review is being prepared.` |
| Escape again during a save | `Esc: waiting to hear whether the draft was saved.` |
| `Ctrl+S`, nobody in To, Cc or Bcc | `Ctrl+S: nobody is in To, Cc or Bcc.` |
| `Ctrl+S`, not sendable | `Ctrl+S: send it with the program that wrote it.` |
| `Ctrl+S`, the original gone and nothing saved since | `Ctrl+S: the original is gone. Ctrl+D first, then send.` |
| address refused by a save | `Not saved: correct the address, or clear it.` |
| `draft_characters` | `Not saved: a character in {the text} can't be read.` |
| failed | `The draft was not saved.` |
| deleted | `The draft was deleted.` |
| deleted, an earlier copy stayed | `Draft deleted. An earlier copy is still there.` |
| Mail's, after `d` | `Your message was discarded.`; `Your reply was discarded.` |
| Mail's, after `k` | `The saved draft was kept, without your last changes.` |
| `y` where `Y` is needed | `y: a capital Y deletes the draft for good.` |
| left after a send, draft still there | `Sent; the draft is still there. Don't send it again.` |
| the same, not known | `Sent; the draft may still be there. Don't send it again.` |
| left after a send, another copy there or maybe there | `Sent. The drafts folder may hold a copy. Don't send it.` |

### 7.4 The review and the outcomes

| Where | Words |
|---|---|
| the last line, before the review takes `y` | `y works in a second, Esc goes back.`; with cautions `{3} to check (!), {0} further down. {Y} works in a second.` At most 58 |
| the same, once a key was dropped | `Not sent yet. Wait a second, then press {y}.` |
| the last line after that, until the review closes | `Not sent yet. {y} sends, Esc goes back.`; with cautions `{3} to check (!), {0} further down. Not sent yet: {Y} sends.` At most 58 |
| Answered, on a reply saved after its original was gone | `No message: the one you were answering is gone` |
| Answered, `original_unknown` | after the built words on why it will not be marked: `the message this one answers can't be found.` |
| Draft row | `Will be removed from {Drafts}`; `Will stay in {Drafts}`; the rows of 5.6 |
| 13, `holds_more` | `The draft holds formatting, which mailctl can't keep. It is sent as plain text.` |
| 13, `not_marked_as_draft` | `It is not marked as a draft, so it may be a message you received.` |
| 13, `no_copy_planned` | `No copy of what is sent is kept, so the draft may be all you have of it. mailctl can't tell whether it was sent before.` |
| 13, `remove_unsupported` | `The mail server can't delete one message alone. Don't send the draft again.` |
| 14 | `Not in this message: {list}. The earlier draft has that, and was left in {Drafts}. Esc goes back.` The second sentence only where that is so (5.4) |
| 15 | `This address is the draft's, not one in your settings. Your host may refuse it. Esc goes back to choose another.` |
| 16 | `The earlier draft is still in {Drafts}. Don't send that one.`; with several, `{2} earlier drafts are still in {Drafts}. Don't send those.`; where nobody knows, `A copy of this may be in {Drafts}. Don't send that one.` Both, where both are so |
| 18 | `This draft was sent already, at {14:10}. Capital Y sends it again.` |
| 17 | `An earlier copy of this draft was gone from {Drafts}. It may have been sent from another program. This one is saved: you can leave it and look in your sent mail first. Capital Y sends it.` |
| Copy, not kept, the draft still there | `The draft in {Drafts} still has the text.` |
| not sent, may have been sent | `What you wrote is saved as a draft in {Drafts}.` |
| not sent, the password from a setting, a draft | the built line on correcting it, then `Quitting loses nothing: e on the draft opens it again.` 3 rows of 56 |
| the tip row, sent, a reply saved after its original was gone | `Enter goes back to Mail.` There is no message to go back to |
| stopped screen, a draft with nothing changed since it was saved | `Your message is still open, and it is saved as a draft in {Drafts}.` In a reply, "reply" for "message" |
| stopped screen, no draft stored, or changed since, or during a save | the built line: `Your message is still open, and what you wrote is kept until you quit.`; in a reply, `Your reply is still open, and its text is kept until you quit.` |
| may have been sent, the way on | `If the recipient has it, delete the draft. If not, send it again from the form.` |

An unknown reason: `mailctl gave no reason this TUI knows.` The words after
"mailctl said:" are mailctl's, unchanged.

### 7.5 Questions and popups

As drawn in 4.4 to 4.11. In the keep question the first line is the built
question's: `What you wrote is not kept anywhere.` where nothing is stored;
`What you wrote since {14:02} is not saved.` where a draft is;
`What you wrote since you opened it is not saved.` where it was opened and not
saved yet; and the two for tries, as built. After a save nobody can vouch for,
with nothing stored, `What you wrote may not be kept anywhere.` In a reply the
heading is `Keep this reply?`.

The popup after a save nobody can vouch for: `The draft may have been saved.`,
mailctl's words, then `Another mail program can show whether it is in
{Drafts}. If you save again, there may be two.`

The quit question after a try, with nothing stored. In a reply, "reply" stands
for "message", and "prints its text" for "prints it", as built:

| When | The first words |
|---|---|
| not sent | `Your message was not sent. Quitting without saving prints it in the terminal.` |
| any try may have gone | `Your message may have been sent. Quitting without saving prints it in the terminal.` |
| a reply whose original is gone | `The message you are answering is gone. Quitting without saving prints your text in the terminal.` |

The outcome "Not sent" after a refused password setting keeps `Quitting prints
your message in the terminal.`: no save can work before that setting is
right, so quitting without one is the way on.

The popups on another folder:

- after `e` (5.3): `mailctl keeps drafts in '{Drafts}', not in '{Old drafts}'.
  Open '{Drafts}', and press e there.`
- after `D` (5.11), headed "Delete this draft": `Nothing was deleted. mailctl
  keeps drafts in '{Drafts}', and can't delete one in '{Old drafts}' for good.
  Delete moves it to the trash folder.` It names no other folder to go to:
  this message is not there.

What quitting prints, in a reply with "reply" for "message":

| When | The line |
|---|---|
| saved | `Your message is saved as a draft in {Drafts}.` |
| `d` after a save that failed, or with mailctl stopped | `Your message was not saved as a draft.`, then the message |
| `d` during a save, or after one nobody can vouch for | `Your message may not have been saved as a draft.`, then the message |
| `d` during a save by `Ctrl+D` that then worked, with more typed since | `What you wrote last is not in the draft in {Drafts}.`, then the message |

After a try that may have gone, the built lines for it come first. Above
`To:`, where 5.9 has it, stands `To and Cc as mailctl last checked them. Later
changes are not shown.`, or in place of `To:` and `Cc:`, `What you typed in To
and Cc is not printed: mailctl never checked it.` Each is at most 78.

### 7.6 Documents

- `clients/tui/README.md`: the key tables gain 5.13.
- `docs/TUI.md`: a section "Drafts" after "Replying": saving, resuming, what a
  draft can lose, sending, and what to do with one still there. "A message or
  a reply you are writing is not saved anywhere" is no longer true, and goes.
  **The line on the list's first column gains `d` for a draft**, beside `u`,
  `r` and `f`. The section also says how to drop a Bcc or an added header,
  that a To or Cc that was changed loses the names in it, and that what a
  draft was saved without is forgotten when the TUI ends.
  And that a review takes `y` only after a second without typing.
- `reply.md` and `new-message.md`: 6.3.

## 8. Acceptance checks

Against the stub API unless a check says otherwise; "the log" is what it
records under `seen`. **DR numbers are this spec's**, N numbers
`new-message.md`'s, plain ones `reply.md`'s, R numbers those of the design
agreed on #486 - replying and sending.

**The base scene**: `send` true. INBOX with one message. Drafts, `role`
`drafts`, with five: 13, plain, to `ann@shop.example.test` with a name; 14, an
answer to INBOX's message with a Bcc and one added header; 15, with a file;
16, with formatting; 17, with no `\Draft` flag.

**Every check that presses `y` or `Y` on a review does so once the review has
stood a second with no key typed**, but where it says otherwise (5.5). The
same goes for every key but `Ctrl+Q` and `Ctrl+C` on the "mailctl stopped"
screen with a form open (5.1), and for `s` and `d` in a quit question that
plain `q` opened (4.4).

**The stub needs** the seven draft methods, with a folder that changes as they
run, every reason of `replaced` and `draft`, each error of 5.7, and a hold.

### Finding it

- **DR1.** With Drafts open, the Message menu, `?` and `Ctrl+P` each list
  "Edit draft..." and "Delete this draft for good...", and a tip names `e`. On
  13 none lists a reply, and `r`, `R` and `A` open nothing and name `e`; on 17
  the replies are there, and `r` opens one. In
  INBOX none does. With `send` false none does anywhere, and `Ctrl+D` saves
  nothing.
- **DR2.** The form's Message menu and `?` list "Save as a draft", for a
  reply, a new message and a draft. "Delete this draft..." is there only once
  a draft is stored.
- **DR3.** `e` in INBOX's list opens nothing, and the status line says why.
  `e` in the tree on another folder still opens its rename.
- **DR4.** In Drafts, 13 to 16 show `d` and 17 shows `r` or `u`. A flagged
  draft shows `df`. The columns stand where they stood. A `\Draft` message in
  another folder shows `d` too.
- **DR5.** At 80x24, in Drafts, on 17 with "Reply as" offered, and on 13, the
  Message menu is whole without scrolling.
- **DR6.** An empty Drafts shows the words of 7.1. An empty INBOX shows the
  built ones.

### Saving

- **DR7.** (R35) A new message with a text, `Ctrl+D`: one save plan with every
  field, one execute, no question. The form stays, the focus stays, the status
  line names the folder, and the title row has the time.
- **DR8.** (R35) A letter more and `Ctrl+D` again: the plan has `replaces` and
  `uidvalidity` of the first result, and `text` alone beside them. Drafts
  holds one copy.
- **DR9.** `Ctrl+D` in From, To, Cc, Subject and the text saves, and deletes
  no character. `Delete` still deletes the next one.
- **DR10.** A reply, changed, `Ctrl+D`: `answers`, `folder` and `uidvalidity`
  are the original's; `to` is not sent; `cc` is; `text` has the quote once.
  With To changed, `to` is sent.
- **DR11.** `Ctrl+D` on an untouched new message, on an untouched reply, and
  right after a save: no request, and the words say which. With only a
  subject, or only somebody in Cc, it saves.
- **DR12.** The execute held: letters typed go into the text. Released: the
  title row says "Changed since it was saved", and the next save has them.
- **DR13.** The execute held, then Escape: no question opens. Released: the
  status line says that it was saved, and the next save replaces the new
  `uid`.
- **DR14.** `replaced` with each of `holds_more`, `not_marked_as_draft`,
  `remove_unsupported`, `draft_not_removed`, `null` and `already_gone`: the
  status line and the line under the title of 5.2, each its own, and on the
  next review caution 16, or 17 for `already_gone`. After two
  saves under `remove_unsupported` the line says 2.
- **DR15.** To cleared on 13, saved: `to` is `[]`. Saved without touching To:
  no `to`, and the stored name is still there.

### Leaving

- **DR16.** (R35) Escape on a changed new message asks "Keep this message?".
  `s`: the form closes, and Drafts has it with `d`. On a reply, "Keep this
  reply?".
- **DR17.** In that question Escape, `n` and Enter keep everything, and `y`
  does nothing. `d` with nothing stored closes the form, the log has no save,
  and Mail's status line says that the message was discarded.
- **DR18.** `s` with `append_failed`: the form is open, with every field, and
  says that the draft was not saved.
- **DR19.** Escape right after a save closes at once, from a new message, a
  reply and a draft; so does Escape on a draft just opened.
- **DR20.** 13 changed, Escape, `d`: the second question. `k` closes, the log
  has no save and no discard, 13 is as it was, and Mail's status line says
  that the saved draft was kept. `Y` instead: one discard
  plan and execute, and 13 is gone. `y` does nothing. Escape: the form, whole.
- **DR21.** "Delete this draft..." from the form's menu, on 13 unchanged: the
  question of 4.6. `Y` deletes and closes the form.
- **DR22.** `Ctrl+Q` on a changed form asks with Stay, `s` and `d`. `s` saves,
  quits, and the terminal names the folder. `s` with the save refused does not
  quit. `d` quits; a stored draft is as it was last saved. Unchanged since a
  save: it quits with no question.
- **DR23.** After `append_failed`, `Ctrl+Q` and `d`: To, Cc, the subject and
  the text are printed, the first two as the failed save's plan had them, with
  no line above them. After a save to `ann@shop.example.test`, To changed to
  two others and `append_failed`: those two are printed, and Ann is not. To
  changed once more after that: the same two, and the line that changes since
  are not shown.
- **DR24.** `Ctrl+Q` with a save's execute held asks with the second question
  of 4.10. Released, the question closes and the status line says how it
  ended.

### Resuming

- **DR25.** (R29) `e` on 14, from the list and from the message: From, To, Cc,
  Subject and the text are as saved; the Answers row names INBOX; Bcc and
  Headers are there with "(can't be changed here)", and Tab does not stop on
  them. The log has one `mail.draft.show` with a `uid`, and no `mail.mark`.
- **DR26.** The `show` that has a `uid` held, and not the one of 3.5: the form
  is up with its wait. `d`, `D` and `m` typed meanwhile are in no field and in
  no request. Escape goes back to Mail.
- **DR27.** 14 with a letter added, saved: no `bcc`, no `headers` and no
  `answers` in the log, and the stored draft has all three.
- **DR28.** `answers` null with `in_reply_to` set: the row says that the
  message can't be found. With neither, there is no row.
- **DR29.** `from` null: From is unset, and `Ctrl+S` asks for an address. A
  From not in the list: it is there under "Another address...", and saving
  without touching it sends no `from`.
- **DR30.** `no_such_message`, `uidvalidity_changed` and `draft_too_deep` on
  `e`: a popup over Mail and no form. An answer from another folder than the
  row's: a popup that names both, and no form.

### What mailctl can't keep

- **DR31.** `e` on 15: a `!` line names the file, `Ctrl+S` sends nothing and
  says why. `Ctrl+D` with nothing changed asks, naming the file, with no
  request. Escape, `n` and Enter: the form, nothing saved. `y`: saved, and 15
  is still there; the line says what is not in this draft. `Ctrl+D` after a
  letter more asks nothing. `Ctrl+S` opens a review with caution 14 that names
  the file.
- **DR32.** `e` on 16, `Ctrl+S`: no save, one send plan, and caution 13 says
  plain text. Changed first: saved with no question, 16 is still there, and
  the review has 14. Sent: the outcome says that the earlier draft is still
  there.
- **DR33.** Three files: two names "and 1 more". `unreadable` and `characters`
  each have their words. `lost.headers` alone: no line. An escape character,
  U+202E and markup in a file name are drawn safe.
- **DR34.** `e` on 17: a line says that it is not marked. The review has 13
  with that reason.

### Sending

- **DR35.** 13 unchanged, `Ctrl+S`: no save, one `mail.draft.send.plan`. The
  review has "Will be removed from Drafts". `y`: one execute. "Message sent",
  "Removed from Drafts", no `!`. The log has no `mail.send` at all.
- **DR36.** 13 changed, `Ctrl+S`: a save, then the send plan with the **new**
  `uid`, and the review has the new text. Escape: the form, saved. The save
  refused: no send plan and no review.
- **DR37.** A new message saved once, then `Ctrl+S`: `mail.draft.send`. Never
  saved: `mail.send`, and no Draft row on the review or the outcome.
- **DR38.** 14 sent: the Bcc and the header are on the review. The execute's
  result shows "Answered", and INBOX's row says it once it is shown.
- **DR39.** A draft with only a Bcc and a text: `Ctrl+S` works. With nobody
  anywhere: it says so.
- **DR40.** Each `draft.reason` in the plan gives its own words of 7.4, the
  button says "Send anyway", and `y` sends.
- **DR41.** `from.configured` false: caution 15, `y` sends, nothing is
  blocked. Escape: the focus is in From.
- **DR42.** A result with `draft.removed` false, for `no_copy_kept` and for a
  failed removal, and with null: "Message sent", "Do not send it again." at
  the top, the row, and `notice` whole. On screen without scrolling at 60x20.
  Nowhere "This text is the only copy". Mail's status line then says that the
  draft is, or may be, still there. `already_gone`: no `!`.
- **DR43.** `data.sent` true: Draft "Not known", and no way to send.
- **DR44.** `draft_already_sent` from the plan, and from the execute: the
  popup names the folder and the UID, offers no send, and says that
  nothing was sent now. The form is whole after it, with no line for an
  earlier try. At 60x20 the popup is 58 columns wide and whole, without
  scrolling.
- **DR45.** `data.sent` null: "may have been sent", and the line that the
  draft is saved. Escape, Escape, then `e` on that draft again: the `!` line
  with the time, and the review asks for `Y`. The same after one more save.
- **DR46.** `data.sent` false: "Not sent". Escape: the form has every field.
  Drafts still has the draft. Nothing was removed.
- **DR47.** A new message that may have been sent, then `Ctrl+D`: the draft's
  review still has caution 1 and asks for `Y`.
- **DR48.** `draft.error` with `fields.met` `auth_failed` after a typed
  password: "Message sent", and no request goes by itself.

### Discarding from Mail

- **DR49.** `D` on 13: one `mail.draft.discard.plan`, no `mail.delete`. The
  focus is on Close; Enter and `y` delete nothing; `Y` sends one execute, and
  the row is gone. On 17 the question says that it is not marked. On 15 it
  names the file.
- **DR50.** `remove_unsupported`: a popup, nothing deleted, and it names
  `Delete` as the way to the trash folder. From the form's menu the same, and
  the form stays.
- **DR51.** `D` in INBOX, and `Delete`, `X` and `m` in Drafts: `mail.delete`
  and `mail.move`, as built.

### Failures

- **DR52.** Each code of 5.7 on `Ctrl+D`: said where the table has it, every
  field as it was, and nothing sent again by itself. `no_drafts_folder` names
  `drafts_folder`. `recipient_unreadable` repeats nothing that was typed.
- **DR53.** `draft_unconfirmed`, `append_unconfirmed` and `-32603` from the
  execute: "may have been saved", never "was not saved", and the line under
  the title. Escape then: "What you wrote may not be kept anywhere."
- **DR54.** 13 with a letter added, deleted behind the form's back, `Ctrl+D`:
  the line says that it is gone, and nothing is saved. `Ctrl+D` again: a new
  draft with every field. The same with 14: its Bcc, its header and `answers`
  are in the plan. `Ctrl+S` then has caution 17, `y` sends nothing and says
  that `Y` does, and `Y` sends.
- **DR55.** The stub dying during a save: the stopped screen says that the
  draft may not have been saved. After `Ctrl+R` every field is as it was, and
  nothing was saved by itself.
- **DR56.** The password asked for during a save: its first line is that of
  5.7. Escape: not saved, the form whole.
- **DR57.** `-32601` for the save, from `Ctrl+D`: a popup, "The draft was not
  saved." and the words of 5.7. The same from `s` in the keep question and in
  the quit question: the popup is over the form, every field is as it was, and
  the TUI runs on. After it Escape on the form offers `d` and no `s`, and
  `Ctrl+D` says so on the status line with no popup.

### Everywhere

- **DR58.** (R21) By key presses alone: `c`, a text, `Ctrl+D`, Escape, to
  Drafts, `e`, a word, `Ctrl+S`, `y`, Enter. And `e`, a word, Escape, `d`,
  `Y`.
- **DR59.** (R19) At 40x15 the keep question, the second question, that of
  4.11, the delete and the quit questions are whole, in every wording but
  where a file's name folds; there the words scroll and the buttons stay.
- **DR60.** At 60x20, with every line of 5.4 and 5.14 that can stand together:
  the text box has three rows, the part with the focus is on screen, and every
  button is whole. The review with cautions 17, 14 and 16 together: the
  words "Capital Y sends it" and the To row are on screen without scrolling,
  the button shows `Y`, and the status line counts 3 and 0 further down.
- **DR61.** With `NO_COLOR=1`: `d` in the list; the title row's words; `!` on
  each caution; "Still in" and "Removed from" on their own outcomes alone.
- **DR62.** (R22) The wording guard visits every screen, question and popup of
  this spec, and finds no provider word outside quoted server text. A planted
  word turns it red.
- **DR63.** With Drafts listed: the form closed after a save, a send and a
  delete reads the list once. `e` on 14, a letter, Escape, `s`: the highlight
  is on the saved draft, and `Delete` at once moves that one. 13 sent: the
  highlight is on the next row, and the first `Delete` is not done and says
  that the highlight moved. With INBOX
  listed: no `mail.search`.
- **DR64.** Filters opened during a save: no `$/cancelRequest`, and the status
  line there says how it ended.
- **DR65.** Against the real API with its test doubles: a message saved,
  opened, changed, saved, and sent from the TUI. Drafts is empty after it, the
  sent folder has one, and the message has the last text once.
- **DR66.** Every check of the two other specs passes, but as 6.3 changes
  them.

### From the test of this design

- **DR67.** After `removed` false, and after `removed` null, `Ctrl+S`: caution
  16 is on the review, each with its own words, and the button says "Send
  anyway". Sent: the outcome has the line under its title, and so has Mail's
  status line after Enter.
- **DR68.** A new message, `Ctrl+D` answered `draft_unconfirmed`, `Ctrl+S`:
  the log has `mail.send.plan`, and the review has caution 16 and no Draft
  row. Sent: the outcome names the copy. The same on a reply, and with
  `append_unconfirmed` and `-32603` from the execute. The same with `Ctrl+D`
  again before `Ctrl+S`: that save works, the send is `mail.draft.send`, and
  16 is still there. The same after the stub died during the save and
  `Ctrl+R`.
- **DR69.** `e` on 15, `Ctrl+D`, `y`, Escape; `e` on the new draft: "Not in
  this draft" names the file, though `lost` is empty. `Ctrl+S`: caution 14
  names it, and 16 under it begins "The earlier draft is still in". Where a
  later save left its copy too, 16 begins "2 earlier drafts are". The same
  after a letter more and one more save. The same with an address that can't
  be read, whose question has the line on typing it.
- **DR70.** `e` on 15, a letter, Escape, `s`: 4.11 asks, naming the file, and
  the log has no save. Escape: the form, open. `s` and `y`: saved and closed.
  The same by `Ctrl+Q`, `s`: Escape leaves the TUI running with the form up;
  `y` saves, quits and prints the line.
- **DR71.** After DR54's second `Ctrl+D`: a letter more, `Ctrl+S`. The save
  finds the draft, and caution 17 still stands and asks for `Y`. Instead
  Escape, then `e` on the new draft: the line is under the title, and the
  review has 17 with `Y`. The same after `already_gone`.
- **DR72.** The execute of an `s` save held, and `abc` and Enter typed: they
  are in no field. Released: the form closes, and the draft is what stood
  there at `s`. Released with `append_failed`: the form is open, whole,
  without `abc`, and typing works. Both again from the quit question.
- **DR73.** `Ctrl+Q` during a held save offers Stay and `d`, no `s`. `d`: the
  terminal has "may not have been saved" and the message. With the result in
  before mailctl ended and nothing typed since: the saved line, and no
  message. The stub dead with a changed form up, `q` on the stopped screen: no
  `s`, and `d` prints the message. With the form unchanged since a save: no
  question.
- **DR74.** `Ctrl+D`, the plan held; `credentials.prompt` arrives while
  letters and an Enter come at five a second: no prompt opens, all of them are
  in the text, and the lower line asks for a pause. One second after the last
  the prompt is up; a letter and Enter in its first second leave it up and
  empty, and no reply was sent to the prompt. Again, with a pause of 1.2
  seconds, in which the prompt opens, then letters for three seconds and an
  Enter: the prompt is up and empty, the lower line asks for a pause, and no
  reply was sent to it. A second later a password and Enter are taken. Both
  the same with `append_failed` and its popup, and with the stub dying: `q`
  typed in the text opens no question. `recipient_unreadable` while letters
  come: the focus stays in the text.
- **DR75.** A new message whose try may have gone, then `Ctrl+Q`, `s`: the
  terminal has the built line that it may have been sent, whom it may have
  reached, and then the line that it is saved.
- **DR76.** `bo@` alone in To. Escape, `s`: refused; the form stays, the focus
  is in To with the words under it. `Ctrl+Q`, `s`: the same, and the TUI runs
  on. `bo@` stands nowhere in what is printed or on the status line.
- **DR77.** 13 with To, Subject and text cleared: `Ctrl+D` makes no request
  and says that the draft is empty now. Escape, `s`: the same words, and the
  form stays. The same on 14, which has a Bcc: it is saved.
- **DR78.** The execute held; Escape, Escape: the second says that it waits to
  hear, no question opens, and one `$/cancelRequest` went. Released with
  `append_failed`: "was not saved", the form whole, and Escape now asks. After
  `s` and Escape, released with a result: the form is still open, and the
  status line says that it was saved.
- **DR79.** With every draft method answered `-32601`: listing Drafts sends
  one `mail.draft.show` with no parameters, and listing it again sends none.
  `e` says too old to open drafts. `D` on 13 opens the built question by
  `mail.delete.plan`, and `Y` deletes. `r` opens a reply. The Message menu is
  today's. On a form with a text the first `Ctrl+D` opens the popup of DR57,
  though the TUI knew already, and sends nothing; the second says too old to
  save drafts on the status line, with no popup. With that first answer held
  and `D` pressed: the built question opens, with no words on age.
- **DR80.** (34, N64) Escape, `d`, `d` posted together on a changed form: the
  keep question is up, and nothing is lost. `d` a second later: the second
  question, or closed. The same for `Ctrl+Q`, `d`, for `Escape`, `s`, and for
  `y` on 4.11, which waits a second (DR100). `Ctrl+Q` and `y` together on the
  review: nothing sent, and the question is up; `d` a second later quits. With
  a send's execute held, `Ctrl+Q`, and `y` as soon as the question is up: it
  quits (79, N63).
- **DR81.** A letter added, `uidvalidity_changed` on `Ctrl+D`: the line says
  that the numbers changed, and not that the draft is gone. After the next
  `Ctrl+D` the review has 16 with "may be", and 17.
- **DR82.** After a save under `holds_more`, the earlier copy deleted in Mail
  with `D`: the draft opened again has no line on another copy, and still has
  "Not in this draft" with what is missing, but not "The earlier draft has".
  Caution 14 the same, and once sent the outcome names no other copy.
- **DR83.** 13 opened and deleted behind the form's back, then `Ctrl+S` with
  nothing changed: the line says that it is gone. Escape asks "Keep this
  message?", and `Ctrl+Q` asks too. `d` closes with no second question.
  `Ctrl+D` instead, still with nothing changed: it is saved as a new draft.
- **DR84.** 13 sent with `no_copy_kept`, then `e` on it: the line says when it
  was sent, and the review has caution 18. `y` sends nothing; `Y` sends.
- **DR85.** `Ctrl+D`, letters typed on, `append_failed` arriving, and Escape
  before any pause: the popup is up at once, and no keep question. A second
  Escape posted with the first leaves the popup up; one a second later closes
  it, and the next asks "Keep this message?". The same with `Ctrl+S`, with no
  review, and with `Ctrl+D`, with no second save; and with the stub dying in
  place of the failure, whose screen is up at once. With `credentials.prompt`
  waiting instead: `Ctrl+D` opens the prompt, and Escape opens none and sends
  one `$/cancelRequest`.
- **DR86.** 13 sent, `auth_failed` with the password from a setting: "Not
  sent" says to correct the setting and that `e` opens the draft again, and
  nowhere that quitting prints the message. `Ctrl+Q` then asks nothing, and
  the terminal has the saved line and no text. A message never saved: the
  built words (41, N69).
- **DR87.** With `send` false, or with Drafts never listed, the log has no
  `mail.draft.show`. The one of 3.5 answered `-32602`, and answered with any
  other error: no popup, and the status line is as without it.

### From the reviews of the built surface

- **DR88.** `Ctrl+S` on a reply, on a new message never saved and on 13, and
  `p` from "Not sent": when the review opens its send button is dimmed and the
  last line has "y works in a second". Left alone for that second, it reads "y
  sends, Esc goes back.". `y` within that second instead sends nothing, and
  the line reads "Not sent yet. Wait a second, then press y.". One second
  after the last key the button is as built, the line reads "Not sent yet. y
  sends, Esc goes back.", still does ten seconds later, and `y` sends one
  execute. With caution 1: the same with `Y`, and after the second the line
  has the count of cautions and "Not sent yet: Y sends.", whole at 60 columns.
- **DR89.** `e` on 13, a letter, `Ctrl+S`, then "thank you very much, quite
  so" and Enter at eight keys a second, going on after the review is up: the
  log has no execute, no question is up, and the review is. The same on a new
  message never saved and on a reply. With the same words pasted: the same.
  Again, with 1.2 seconds without a key once the review is up, then "thank
  you" at eight keys a second: no execute, the button is dimmed, and the line
  says that it is not sent yet. A second after the last key `y` sends.
- **DR90.** During the review's second: Escape goes back to the form, `Ctrl+Q`
  opens the quit question, and `PgDn` scrolls. `PgDn` and then `y`, 1.1
  seconds after the review opened: sent. So with Tab in place of `PgDn`. A
  click on the send button in that second sends nothing.
- **DR91.** `Ctrl+D`, then the stub dying while letters come: they go into the
  text, and no screen opens. A second after the last key the stopped screen is
  up; `q`, `d` and `Ctrl+R` in its first second open no question, quit nothing
  and start nothing. `Ctrl+Q` in that second does open "Quit?". A second
  without a key later, `q` does what it does as built. All of it again with no
  save under way, on a changed form; and with nothing unsaved, where `q` in
  the first second does not end the TUI.
- **DR92.** A password prompt up for two seconds, for a save, and again for a
  listing with no form open. The stub dies while letters come, `q` among them:
  the stopped screen is up, the TUI runs on, and no letter is on the screen or
  in the terminal.
- **DR93.** Drafts listed, 14 highlighted. `c`, a text, Escape, `s`: the new
  draft is listed, and the highlight is still on 14. `Delete` then moves 14,
  and the new draft is there. The same with `D`: its question is about 14.
- **DR94.** `e` on 14, a letter, Escape, `s`, with the list's answer held;
  Down, then released: the highlight is on the row that Down went to, and
  `Delete` moves that message. The saved draft is there.
- **DR95.** 13 sent, Enter; the highlight is on 14. `e`, a letter, Escape,
  `d`, `k`, then `D`: its question opens at once, about 14. The same with `e`
  and Escape alone.
- **DR96.** A new message to `ann@shop.example.test` whose first save's plan
  is refused, `Ctrl+Q`, `d`: no `To:` and no `Cc:` line, and one that says
  that mailctl never checked them. With To and Cc empty: neither line. Saved
  to Ann, then To changed and that save's plan refused: Ann is printed, and
  the line that later changes are not shown. In each
  case of DR23 and of this check a To that holds `hunter2` prints that word
  nowhere. 13 opened, To changed, mailctl stopped, quit with `d`: the
  addresses of `show`, and the line on changes. On a reply: the text alone, as
  built, also where it was saved as a draft and changed since.
- **DR97.** A reply with a letter typed, its original gone, `Ctrl+D`: a popup,
  nothing saved, and one `!` line with the words of 7.2, above the title, on
  screen however far the form is scrolled. `Ctrl+D` again: a save plan with
  every field, the subject as shown, and no `answers`. The line then says that
  it answers no message, under the title, which is still "Reply to ...".
  `Ctrl+S`: the Answered row says that there is no message, with no `!`, and
  `y` sends by `mail.draft.send`. By `s` in the keep question: the popup, and
  the form stays; `s` again saves and closes.
- **DR98.** The same found by `Ctrl+S`: the same line, `Ctrl+S` dimmed with
  the words of 7.3, no second `mail.reply.plan`, and one `Ctrl+D` saves it.
  `Ctrl+Q` there offers `s` and `d`; `d` prints the text. With mailctl too old
  for drafts: the built words, and no word on `Ctrl+D`.
- **DR99.** In `Ctrl+P`: on a form, "Save as a draft" is found by `mail draft
  save`, and once a draft is stored "Delete this draft..." by its name and by
  `mail draft discard`, says that it has no key, and opens the question of
  4.6. In Drafts, "Edit draft..." is found by `mail draft show`, and "Delete
  this draft for good..." by `mail draft discard`, which is the command it
  shows; `--discard` is nowhere on it. With mailctl too old, "Delete for
  good..." shows `mail delete --discard`.
- **DR100.** `e` on 15, `Ctrl+D`, then "yes, by May" at eight keys a second:
  "Save without this?" is up, nothing was saved, and the lower line asks for a
  pause. A second after the last key `y` saves. The same from `s` in the keep
  question. `y` 0.6 seconds after it opened does nothing. Escape 0.3 seconds
  after it opened goes back to the form, and nothing was saved.
- **DR101.** `D` on 13, answered by a plan whose `draft.folder` is another
  folder: no question, a popup that names both, says that nothing was deleted
  and names `Delete`, not another folder to open, and the log has
  `plan.discard` and no execute. The same answer to a save, to `Ctrl+S` and to
  "Delete this draft..." on the form: nothing is executed, and the line of
  `uidvalidity_changed` is under the title.
- **DR102.** `D` on 13 with the plan held, Down, then released: the question
  is about 13, and `Y` deletes 13. The same with the plan answered `-32601`:
  `mail.delete.plan` has 13, and the built question names it.
- **DR103.** A reply to somebody with a name of 60 letters, saved, at 80x24,
  60x20 and 40x15: "Saved as a draft at" and its time are whole, with two
  blanks before them, and the title ends in "…".
- **DR104.** `e` on 15 at 40x15: the `!` line is on screen from "This draft
  holds". A letter typed is in the text, and the text is then on screen.
- **DR105.** Drafts opened from the tree with the highlight on 13, and the
  tips running: the first tip of the list's turn is the one on `e`. In INBOX
  it never comes.
- **DR106.** `e` on 16, a letter, Escape, `s`: the new draft is listed with 16
  still there, and the highlight is on the new one. The first `Delete` is not
  done, and says that the highlight moved; the second moves the new one. The
  same with `e` on 15, and `y` in 4.11. DR63's save of 14, whose row has gone,
  still holds nothing back.
- **DR107.** The review of a changed new message, 1.2 seconds without a key,
  then "quite good" at eight keys a second: "Quit?" is up, the TUI runs on,
  nothing was sent, and the lower line asks for a pause. `d` a second after
  the last key quits. Escape 0.3 seconds after the question opened closes it.
  The same on the stopped screen with a changed form.
- **DR108.** `e` on 14, a letter, a save answered `append_failed`, `Ctrl+Q`,
  `d`: the terminal has To, the Bcc, the added header, the subject and the
  text, in that order. A draft with neither prints no line for them. A reply
  saved as a draft, closed, and opened with `e` prints as a draft.
- **DR109.** PgDn on a review, the stub dying at once, and `y` before a second
  is over: the stopped screen is up, and no send was tried.

### By hand

The note that #544's *Done when* asks for. Whoever ships the change runs it
and writes down what each step showed. With a real mailbox it is the
operator's to run, writing to an address of their own.

1. **Where to go.** Start the TUI, on Mail.
2. **What to do.** Press `c`. Type your own address in To, "Draft test" in
   Subject and a line of text. Press `Ctrl+D`. **Success:** the form stays,
   and the status line says "Draft saved in" and your drafts folder.
3. Open the drafts folder in another mail program. **Success:** the draft is
   there, once, with that text.
4. In the TUI, add a line and press Escape. **Success:** "Keep this message?".
   Press `s`. Open the drafts folder. **Success:** one draft, marked `d`.
5. Press `e`. **Success:** headed "Draft", with both lines. Press `Ctrl+S`.
   **Success:** the review says that the draft will be removed, and after a
   second that `y` sends. Press `y`.
   **Success:** "Message sent" and "Removed from". Enter: the folder no longer
   lists it, and the message arrives once.
6. **What failure looks like.** Save another draft, delete it in the other
   program, add a word in the TUI and press `Ctrl+D`. **Success:** a line says
   that the draft is no longer there, and your text is still on the form.
7. Press `Ctrl+D` again, then `Ctrl+S`. **Success:** the review says that an
   earlier copy was gone and may have been sent, and asks for a capital `Y`.
   Press `y`: nothing is sent. Press Escape twice.
8. In the list, press `D`, then Enter. **Success:** nothing is deleted. `D`,
   then `Y`: it is gone.
9. In the other program, save a draft with a file attached. In the TUI press
   `Ctrl+R`, open it with `e` and press `Ctrl+D`. **Success:** a question
   names the file. Press Escape, then Escape again. **Success:** the form
   closes, and the folder still has that one draft.

It has failed if any text of yours was lost without a question, if two drafts
stand where one should, if a draft that was sent stays without a word, or if a
file was left out and nothing named it.

## 9. Decisions

- **T-1. One form, a third kind.** *Beat:* a screen for drafts, which would
  drift from the other two.
- **T-2. `Ctrl+D` saves at once and asks nothing**, as agreed on #486, but
  for T-18. A save
  can be thrown away. It costs the box its second "delete next character"; the
  `Delete` key has it. *Beat:* `Ctrl+S`, which every hand knows for saving and
  which here has been the review since the reply.
- **T-3. Typing goes on during a save by `Ctrl+D`, not during one by `s`.** A
  save key is pressed in the middle of a sentence; `s` says that the user is
  leaving. *Beat:* shutting the form for both, which would drop letters; and
  for neither, which would lose them with the form.
- **T-4. Once saved, always a draft.** Sending goes by the stored copy, so it
  is removed after, and Bcc, headers and the message it answers go with it.
  *Beat:* sending the form's text and deleting the draft after, two steps of
  the TUI's own in place of mailctl's one, with a message sent twice between
  them if the second fails.
- **T-5. `Ctrl+S` saves a changed draft first, and says so.** mailctl sends
  what is stored. *Beat:* telling the user to save first, a step with one
  answer.
- **T-6. Bcc and added headers are shown and kept, and can't be changed
  here.** Who gets a message must be on the screen that sends it. *Beat:*
  fields for them, which is more than #544 asks; and keeping them unseen.
- **T-7. A draft with files can't be sent until it is saved without them.**
  The save asks, and the review names what was left out. *Beat:* allowing
  `Ctrl+S` to save and send in one go, which would get round mailctl's own
  refusal; and refusing such a draft whole, when its text may be all the user
  wants.
- **T-8. The second question has three answers.** The agreed one, "The draft
  in Drafts is deleted too. y/n", has no way to drop today's changes and keep
  yesterday's draft, and its `n` can be read as either. `k` is "Keep the
  saved draft": "leave" can be read as leaving the form, and "saved" is the
  word everywhere else. *Beat:* it.
- **T-9. Only a capital `Y` deletes a draft for good**, the house rule for
  what can't be undone. *Beat:* `y`, as agreed, one habit away from a loss.
- **T-10. `D` in the drafts folder is a draft's own delete; `Delete` still
  goes to the trash.** One key for "for good" everywhere. *Beat:* a new key;
  and leaving `mail.delete` there, whose question can't say that the message
  is not a draft or what it holds.
- **T-11. `e`, and only in the drafts folder.** `e` is Edit filter in Filters.
  *Beat:* Enter, which reads everywhere else; and going by the `\Draft` flag,
  which would offer what mailctl can't open.
- **T-12. `d` in the state column.** *Beat:* the word `draft`, as agreed:
  three columns more on every folder, taken from Subject, for a mark that
  stands on every row of one folder.
- **T-13. Tries are remembered by draft until the TUI ends.** mailctl catches
  a second send only where a copy was kept, which "may have been sent" lacks.
  *Beat:* by form, as a new message: a draft outlives its form.
- **T-14. A copy that stays, or may have, is told on the form, the review and
  the outcome**, whatever method sends. It is the one thing that can still be
  sent twice. *Beat:* the status line alone, gone at the next tip.
- **T-15. A gone draft is saved anew only when asked.** It may be gone because
  it was sent. *Beat:* saving it again by itself.
- **T-16. A failed save makes quitting print the message.** *Beat:* the built
  silence for a form never tried: the user did ask for it to be kept.
- **T-17. No key of its own for "Delete this draft..." on the form.** Rare,
  and for good. *Beat:* one more control key beside `Ctrl+D`.
- **T-18. A save that leaves something out asks, once.** `Ctrl+D` is pressed
  by habit, and the new draft can't say later what it lacks. *Beat:* the line
  on the form alone, which a user who is leaving never reads; and asking each
  time, which teaches `y`.
- **T-19. What was left out, found gone or perhaps doubled is remembered by
  draft, as tries are.** The warning has to outlive the form, since its own
  advice is to leave and look. *Beat:* a note in the stored draft, which every
  mail program would show and mailctl's API can't write.
- **T-20. During a save nothing opens until the typing pauses.** *Beat:*
  opening at once and dropping keys for a second: a sentence takes longer than
  that, so its end would still land in the password field, and its start would
  be lost. For the same reason what opened takes no key before a second
  without one: people pause in the middle of a sentence. *Beat:* a fixed
  second after it opens.
- **T-21. No replies on a draft.** `r` there is a slip for `e`, and the reply
  would go to the user. *Beat:* leaving them, with a hint nobody sees while a
  form opens over it. A message not marked as a draft keeps them.
- **T-22. The TUI asks mailctl once whether it knows drafts.** *Beat:* finding
  out from the first key that fails: `D` and `r` work today, and an update of
  the TUI alone must not take them away.

- **T-23. The review waits for a second without typing.** `Ctrl+S` is "save"
  in every other program, and is pressed in the middle of a sentence; the
  letter that sends is in the commonest words there are. *Beat:* a fixed
  second, for the reason of T-20; a second that never starts again, which a
  pause to think uses up; and a capital `Y` for every send, which would wear
  out the one that means "somebody may have it already". **Accepted:** after a
  pause of a second, a word that itself starts with `y` still sends. Only
  another key for sending would close that. And the second is measured when a
  key is handled, not when it is pressed: if the TUI itself hangs for more
  than a second, a `y` pressed during the hang can send.
- **T-24. After a save the highlight goes to the draft only for somebody who
  was on it.** *Beat:* always going there and keeping the guard: the guard
  holds back one key, and the second then takes a message the user never
  chose. The guard stays where the earlier copy does, since the next key may
  be meant for that one.
- **T-25. Quitting prints the addresses of the last plan that gave a result,
  and says what it leaves out.** *Beat:* the fields as they stand, which may
  hold a password; and those of the last save that worked, which can be other
  people than the user last wrote to. Bcc and added headers are printed as
  well: the fields' danger is not theirs. *Beat:* a line that says they are
  left out, which is no help once the TUI is gone.
- **T-26. A reply whose original is gone becomes a message, after a second
  `Ctrl+D`.** *Beat:* doing it at the first, unasked: the user would learn
  only later that it answers nothing.
- **T-27. A quit question that plain `q` opened waits as 4.11 does.** A
  control key is pressed on purpose; `q` is a letter as well. *Beat:* the
  fixed half second, which "quite good" outlasts; and a whole second for every
  question, which Escape and `Ctrl+Q` don't need.
- **T-28. Cautions 14 and 16 use one name for one draft.** "The earlier draft
  has that" above "An earlier copy is still in Drafts" read as two messages.
  *Beat:* one caution for both, which needs a third wording for when other
  copies stayed as well; and "copy" in both, since the draft with the file is
  no copy of the one without it.

## 10. Needs from the API

Nothing blocks the build.

| # | The API cannot | Instead |
|---|---|---|
| D-1 | save a field that can't be read as addresses, such as half of one | the save is refused; the form says to correct or clear it |
| D-2 | say in `initialize` that it knows drafts | the TUI asks once, with a request that does nothing (3.5) |
| D-3 | tell of a second send where no copy was kept | T-13, and caution 13 says so |
| D-4 | read `drafts_folder` again while it runs | the popup says to start the TUI again |
| D-5 | say who wrote the message a draft answers, or its subject | the Answers row names its folder |
| D-6 | keep with a draft what the TUI remembers of it (5.14) | it lasts until the TUI ends; see below |
| D-7 | change one address in To and keep the names of the others | a To or Cc that was changed is sent as the form shows it, addresses alone, so the names in it are gone |
| D-8 | say in a list whom a message is to: `mail.search` gives From alone | the drafts list shows From, always the user, so two drafts with one subject differ by date and in the pane beside them. To belongs in that column of the drafts folder once a list carries it |

**After the TUI was started again nothing can tell**, of a draft that `e`
opens: that a file, an address or characters were left out of it; that a send
of it went or may have gone; that an earlier copy was found gone; or that
another copy is, or may be, there. Nor can a second TUI, or another mail
program. mailctl itself still refuses a draft whose copy is in the sent folder
(`draft_already_sent`), but only by the same Message-ID, which a draft saved
anew does not have. While the TUI runs, one thing is out of reach as well: a
copy from a save nobody could vouch for has no known number, so opened by
itself it looks like any draft. That is why the words say not to send it at
the time, on the form, the review and the outcome.

## 11. Departures from the agreed design

| Agreed on #486, 3.4.6 | Here | Why |
|---|---|---|
| "The draft in Drafts is deleted too. y/n" | three answers, `Y` to delete | T-8, T-9 |
| `draft` in State | `d` | T-12 |
| `Keep this message?` for all | `Keep this reply?` on a reply | the form's own word, as built |
| R35: every field as saved | To and Cc show addresses without names | as built for the reply; the names stay in the draft while the field is not changed (D-7) |
| the review: "The draft is removed from Drafts." | a row: "Will be removed from Drafts" | it stands with Copy and Answered |
| R28: everything is reviewed | a save is not | agreed there as the exception |
| `Ctrl+D` saves and asks nothing | it asks once where a file, an address or characters would be left out | T-18 |

## 12. Questions only the operator can answer

None blocks the build. One is offered, since it departs from words the
operator agreed to:

1. **The second question (T-8).** Agreed was one that deletes the stored draft
   or goes back. This adds "Keep the saved draft", for somebody who opened a
   draft, changed it, and wants it as it was. *Recommended: as designed here.*
   To go back to the agreed one, drop `k` from 4.5 and 5.8, and its half of
   DR20.
