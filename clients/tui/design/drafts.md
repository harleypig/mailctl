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
2. Nothing is asked. The lower line says "Saving the draft ...". **The user
   can go on typing.**
3. The status line says "Draft saved in Drafts.", and the title row says when.

### 2.2 Saving, and leaving

1. On a changed form: Escape. "Keep this message?" opens.
2. `s`. The draft is saved, the form closes, and Mail says "Draft saved in
   Drafts.".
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
| mailctl is too old to know the method (`-32601`) | a popup says so. The form is as it was |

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
| `k`, `Y` | the second question | leave the draft; delete it for good | new |

`y` does nothing in the keep question. It meant "discard" there, and must not
now be a guess at "yes, keep it".

### 3.2 Where each is listed

| | Menu | `?` | `Ctrl+P`, also found by | Tip |
|---|---|---|---|---|
| Save as a draft | the form's Message menu, after Review | yes | `mail draft save` | on the form |
| Edit draft... | Mail's Message menu, first of the group with New message, in the drafts folder alone | yes | `mail draft` | in the drafts folder |
| Delete this draft... | the form's Message menu, last, where a draft is stored. No key | yes | `mail draft discard` | no |
| Delete this draft for good... | Mail's Message menu, in place of "Delete for good..." | yes | `mail draft discard` | no |

At 80x24 the Message menu in the drafts folder must be whole, with "Reply as"
offered too: 23 rows, all there are.

**`e` outside the drafts folder** opens nothing and says so on the status
line. It is offered by the folder's `role`, `drafts`, not by the message's
flag: mailctl's draft methods take a UID of that folder alone.

### 3.3 The list and the message

- **The state column shows `d`** for a message with the flag `\Draft`, in
  whatever folder, in place of `r` or `u`. `f` follows as before. An unread
  one is still bold. The column stays two wide.
- A message in the drafts folder without that flag keeps `r` or `u`.
- The message's own line of marks says "draft" as a word, first.

### 3.4 The screens

```text
 Mail ── c, r, R, A, or e on a draft ──> Form ── Ctrl+S ──> Review ── y ──> ...
   ^                                     |  ^ Ctrl+D saves, and stays
   └── unchanged: at once ───────────────┤
   └── s, or d ──── Keep this message? <─┘ Esc
```

There is one form. A draft is a third kind of what it already does twice.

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
 Bcc      bo@shop.example.test  (kept as it is)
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
 Bcc      bo@shop.example.test  (kept as it is)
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
| Bcc, between Cc and Subject | everybody in it, folded as on the review, then "(kept as it is)" |
| Headers, after Bcc | each added header, name and value, then "(kept as it is)" |

Bcc and Headers are words, not fields: Tab passes them by. The review and the
outcomes have the same two rows, in the same places, without the brackets.

### 4.3 A draft that holds more than mailctl keeps

```text
  Message   View   Go   Help                          you@example.org  F10 menus
 Draft
 ! This draft holds what mailctl can't keep: 1 file (quote.pdf). It can't be
   sent from here. Ctrl+D saves a new draft without that, which can.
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
   (quote.pdf). It can't be sent from here. Ctrl+D saves a
   new draft without that, which can.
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

One `!` line names everything, in the order of 5.4. `Ctrl+S` is dimmed here.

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

### 4.5 The second question

After `d`, only where a draft is stored:

```text
┌─ Delete the draft too? ──────────────┐
│                                      │
│ What you wrote since it was saved is │
│ lost either way. Capital Y deletes   │
│ the draft for good.                  │
│                                      │
│  Keep writing  Esc                   │
│  Leave the draft  k                  │
└──────────────────────────────────────┘
```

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

### 4.8 Sent, and the draft is still there

```text
  Message   View   Go   Help                          you@example.org  F10 menus
 Message sent
 ! Do not send it again.
 Copy     Not kept
        ! mailctl said: the message was sent, but no copy could be put in Sent.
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
 Draft    Still in Drafts
        ! mailctl said: the message was sent, and draft 13
          is still in 'Drafts': no copy of the message is
          known to have been kept, so mailctl left the
          draft there. Do not send the draft again.

 From     you@example.org
 To       ann@shop.example.test
 Cc       Nobody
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
│ This draft seems to have been sent already: message 212  │
│ in 'Sent' is this one, perhaps with an earlier text.     │
│ Nothing was sent now.                                    │
│                                                          │
│ Compare the two. If the message is what you wanted,      │
│ delete the draft: D in the list. To send a changed text, │
│ copy it into a new message.                              │
│                                                          │
│  Close  Esc                                              │
└──────────────────────────────────────────────────────────┘
```

It stands over the form, at 60x20 whole.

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

Whole at 40x15. The focus is on Stay.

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
  nothing changed since the last save. Pressed, it says which.
- To, From or the text may be missing. A draft is allowed to be unfinished.

**Typing goes on during a save.** What was on the form when the key was
pressed is what is saved, and anything typed since counts as changed.
`Ctrl+S`, `Ctrl+D` and "Delete this draft..." wait until it is done.

**Escape during a save** stops the wait, as for every change in Mail, and
opens nothing. If mailctl had begun to write, the answer still counts: the
form takes the new `uid`, and the status line says that the draft was saved.
Until that answer comes the form can't be left but by quitting.

**A save from the keep question** closes the form only on a result.

### 5.2 What a save answers

| The result | The status line | The form remembers |
|---|---|---|
| `replaced` null, or `removed` true | `Draft saved in {Drafts}.` | the draft |
| `removed` false, any reason but `already_gone` | `Draft saved. The earlier copy is still there too.` | the draft, and that an earlier copy stayed |
| `removed` null | `Draft saved. The earlier copy may still be there.` | the same |
| `already_gone` | `Draft saved. The earlier copy was gone already.` | the draft, and that something else changed it |

**An earlier copy that stayed is a `!` line under the title**, with the
reason, until the form closes: `An earlier copy is still in Drafts: {why}.`
Several are one line, with their number and the last reason. With
`already_gone` the line says that another program may have saved or sent it.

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

- "Reply to all" is not there, nor any hint that needs the original.
- The title is "Draft" for a message and for a reply.
- **`answers` null and `in_reply_to` set**: the Answers row says that the
  message can't be found.
- **An answer whose `folder` is not the folder of the row** fills in nothing.
  A popup names both, and says to open the other.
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
| `sendable` false | `It can't be sent from here. Ctrl+D saves a new draft without that, which can.` | dimmed. Pressed, it says to send it with the program that wrote it |

**`Ctrl+D` works on such a draft even with nothing changed**, since what it
saves is another thing than what is stored. The new draft lacks the files, and
the old one stays as it was. From then on:

- the form belongs to the new draft, and `Ctrl+S` works;
- the line reads `Not in this draft: 1 file (quote.pdf). The draft that has it
  is still in Drafts.`, and stays until the form closes;
- the review says the same, as caution 14. So a file is never dropped without
  being named on the screen that asks to send.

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

From `Ctrl+S` to the review the form can't be edited, as built for a plan. It
is only the save of `Ctrl+D` that lets the user type on.

**The review** is drawn from the plan. Its title is the kind's own; for a form
opened with `e`, "Send this message?". The Answered row stands only where
`in_reply_to` is set. New cautions, after those of `reply.md` 5.4 and
`new-message.md` 5.4, which hold:

| # | Under | When | Says |
|---|---|---|---|
| 13 | Draft | `draft.reason` is not null | why it will stay: 7.4 |
| 14 | the title | the form saved this draft without something an earlier one holds | what isn't in this message, and that the earlier draft has it |
| 15 | From | `from.configured` is false, and `from.header` is null | the address is the draft's, not one in the user's settings. Esc goes back to choose another |
| 16 | the title | an earlier copy stayed or may have (5.2) | it is still in Drafts, and not to be sent |
| 17 | the title | the draft was gone from the folder when it was last saved | it may have been sent from another device or program |

15 never blocks. 1 still asks for `Y`; the rest ask for `y`. With caution 15,
Escape goes to From. A message that can't be marked answered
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
- **Where caution 14 or 16 stood**, the outcome has its line too: the earlier
  copy is still in Drafts, and is not to be sent.
- Left with a draft still there, Mail's status line says so.
- **Not sent**: the form, whole, and the draft as it was stored. The line on
  what is kept reads `What you wrote is saved as a draft in {Drafts}.`
- **May have been sent**: the same line, and the way on is to ask the
  recipient, then to delete the draft or to send it.

**What was tried is remembered by draft, until the TUI ends**, by folder,
`uidvalidity` and `uid`, and moves to the new `uid` with each save. So a draft
whose send may have gone says so when `e` opens it again, and its review asks
for `Y`. A form that was tried before its first save takes that with it into
the draft. A reply's tries are remembered by its original too, as built.

**`draft_already_sent`**, from the plan or the execute, opens the popup of 4.9
over the form, with `sent_folder` and `sent_uid`. It offers no way to send.
From the execute, the review closes first. Nothing was sent, so no try is
remembered.

### 5.7 When something fails

Every failure leaves the form, its text and its focus. A popup over the form
unless the table says otherwise; its heading is "Save as a draft", and its
first line says "The draft was not saved." but for the two that can't know.

| Code | What it says, beside mailctl's own words |
|---|---|
| `no_drafts_folder` | set `drafts_folder` to the folder for drafts, then start the TUI again |
| `recipient_unreadable`, `address_invalid` | no popup: under the field, as for a review, with the focus there. The status line: `Not saved: correct the address, or clear it.` |
| `draft_characters` | no popup: the status line names the part, and the focus goes there. For `names` and `added headers`, a popup |
| `append_failed`, and any other | mailctl's words, and that `Ctrl+D` tries again |
| `draft_unconfirmed`, `append_unconfirmed` | first line `The draft may have been saved.`; look in Drafts before saving again |
| `no_such_message`, `uidvalidity_changed`, on a save over a draft or a send | no popup: the draft is gone, below. From the execute of a send: "Not sent", as built, and the line below once back on the form |
| `draft_too_deep` | on `e`: mailctl's words, and that another program must open it. No form |
| `-32601` | `This mailctl is too old to save drafts. Update mailctl.` |

**After `draft_unconfirmed` or `append_unconfirmed`**, and after mailctl
stopped during a save, a `!` line under the title says that there may be a
second copy. The form keeps the draft it had. Nothing is tried again by
itself.

**A draft that is gone** was sent, deleted or saved over somewhere else. The
form keeps everything. A `!` line says so. The next `Ctrl+D` saves it as a new
draft: every field, the Bcc and headers that `show` or the last save's plan
gave, and `answers` where it was known. `Ctrl+S` does that save first, and the
review has caution 17. Nothing is saved again without one of these keys.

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

| In the keep question | |
|---|---|
| `s` | saves, and closes on a result |
| `d`, nothing stored | closes. What was written is gone |
| `d`, a draft is stored | the second question |
| Escape, `n`, Enter | the form, as it was |

| In the second question | |
|---|---|
| `k` | closes. The draft stays as it was last saved |
| `Y` | `mail.draft.discard.plan` and `.execute`, then closes. A failure keeps the form, and says so |
| Escape, `n`, Enter | the form, as it was |

"Delete this draft..." in the menu opens the question of 4.6 over the form,
with a line on the changes where there are any. An earlier copy that stayed is
not deleted with it, and the status line says so.

### 5.9 Quitting

| | Quitting |
|---|---|
| a send is under way, or was sent | as built |
| a save is under way | asks: `A draft is being saved. If you quit now, you may never know whether it was.` |
| nothing changed since the last save | asks nothing. A try that failed or may have gone prints its line, and that the draft is saved |
| changed, or tried and never saved | 4.10. After a try, the words are the built ones |

- `s` saves, and quits on a result only. It prints `Your message is saved as a
  draft in {Drafts}.`
- `d` quits. A stored draft stays as it was last saved. There is no second
  question.
- **After a save that failed, `d` prints the message**, as after "Not sent":
  the user asked for it to be kept. To and Cc are those mailctl last read, as
  built, and left out where it never read any.
- `y` does nothing here now, but where only a send under way is asked about.

### 5.10 Mail, afterwards

**The list is read again when the form closes, if it shows the drafts folder**
and a draft was saved, sent, deleted or found gone. It keeps its place, as
`Ctrl+R` does. The highlight goes to the draft just saved; to the next row
where the draft is gone. Any other folder is left alone, as built.

A draft deleted with `D` leaves the list as a message deleted there does.

### 5.11 From Mail: `D`

In the drafts folder `D` plans `mail.draft.discard`, and the question is drawn
from the plan's `draft`. `Y` executes it; `y` does nothing and says that `Y`
does. In any other folder, and for a search in another folder, `D` is as
built. `X`, `m`, `M` and `Delete` are as built everywhere.

`no_such_message` from the execute: it was gone already; the list is out of
date.

### 5.12 The rest

- **mailctl stops.** The stopped screen's line gains, where a save was under
  way: `The draft may not have been saved.`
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
| Second question | `k` | Leave the draft | its button |
| | `Y` | Delete for good | a line of words |
| | `Escape`, `n`, `Enter` | Keep writing | its button |
| Quit question | `s`, `d` | Save as a draft and quit; Quit without saving | its button |
| Delete question | `Y` | Delete for good | a line of words |

**Tab goes** as built, with Save between Review and Cancel.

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

### 6.3 Checks that change

The build carries these into the two specs, in the same pull request.

| Where | Changes |
|---|---|
| `reply.md` 4.4, 5.7; checks 54, 56, 58, 63 | the discard question is the keep question; `s` and `d`, not `y`; quitting gains `s` |
| `reply.md` 4.9 | `Ctrl+D` is no longer the text box's own; new rows |
| `reply.md` 5.8; checks 44, 45 | a reply sent from a draft counts among its original's tries |
| `reply.md` check 37 | the same holds for `draft` |
| `reply.md` check 52 | the same with `draft.error` |
| `reply.md` check 59 | a form saved as a draft prints its line, not its text |
| `reply.md` check 65; `new-message.md` N54, N74 | the guards visit the screens of this spec |
| `reply.md` check 81 | the README lists these keys too |
| `reply.md` 8.1, and `new-message.md` 11, their rows on the draft question | no longer departures |
| `new-message.md` 2.3, 4.3, 5.6; N44, N45, N52, N61 | as the first row |
| `new-message.md` N46 | as check 59; and a form never tried prints after a failed save |
| `new-message.md` N49 | Tab passes Save |
| `new-message.md` N50, N51 | hold for the rows and buttons of this spec too |

Every other check of the two specs still passes unchanged. N23 and N30 hold: a
message that never was a draft has no Draft row.

## 7. Words

`{...}` is filled in. `{Drafts}` is the folder's name, cut in the middle where
the line would be too long. Lengths are in columns, the longest allowed.

### 7.1 Finding it

| Where | Words | Longest |
|---|---|---|
| menu, `?`, `Ctrl+P` | `Edit draft...` | 40 |
| the same, form | `Save as a draft`; `Delete this draft...` | 40 |
| the same, Mail | `Delete this draft for good...` | 40 |
| tip, drafts folder | `Tip: e goes on writing this draft.` | 58 |
| tip, form | `Tip: Ctrl+D saves this as a draft.` | 58 |
| `e` elsewhere | `e: only a message in the drafts folder can be edited.` | 58 |
| empty drafts folder | `No drafts. A message you are writing can be saved here. c writes one.` | folds |
| a message's marks | `draft` | |

### 7.2 The form

| Where | Words | Longest |
|---|---|---|
| title | `Draft` | 20 |
| title row, right | `Saved as a draft at {14:02}`; `Changed since it was saved` | 28 |
| button | `Save  Ctrl+D` | 14 |
| wait | `Opening the draft ...`; `Saving the draft ...`; `Saving the draft first ...` | 40 |
| Answers | `A message in {INBOX}. It will be marked answered.` | 2 rows of 48 |
| Answers, not found | `The message can't be found, so none will be marked answered.` | 2 rows of 48 |
| after Bcc and Headers | `(kept as it is)` | 16 |
| what can't be kept | `This draft holds what mailctl can't keep: {list}.` and an ending of 5.4 | folds |
| after a save without it | `Not in this draft: {list}. The draft that has it is still in {Drafts}.` | folds |
| not marked | `This message is not marked as a draft. You may have received it, so it stays where it is.` | folds |
| earlier copy | `An earlier copy is still in {Drafts}: {why}.` | folds |
| several | `{3} earlier copies are still in {Drafts}: {why}.` | folds |
| may be | `An earlier copy may still be in {Drafts}.` | folds |
| `already_gone` | `The earlier copy was gone. Another program may have saved or sent it.` | folds |
| unconfirmed | `The last save may have left a second copy in {Drafts}.` | folds |
| gone | `This draft is no longer in {Drafts}. It may have been sent or deleted elsewhere. Ctrl+D saves it again.` | folds |

### 7.3 The status line, each at most 58

| When | Words |
|---|---|
| saved | the four of 5.2 |
| `Ctrl+D`, empty | `Ctrl+D: nothing is written yet.` |
| `Ctrl+D`, unchanged | `Ctrl+D: nothing has changed since it was saved.` |
| `Ctrl+D` or `Ctrl+S` during a save | `{key}: the draft is still being saved.` |
| `Ctrl+S`, nobody in To, Cc or Bcc | `Ctrl+S: nobody is in To, Cc or Bcc.` |
| `Ctrl+S`, not sendable | `Ctrl+S: send it with the program that wrote it.` |
| address refused by a save | `Not saved: correct the address, or clear it.` |
| `draft_characters` | `Not saved: a character in {the text} can't be read.` |
| failed | `The draft was not saved.` |
| deleted | `The draft was deleted.` |
| deleted, an earlier copy stayed | `Draft deleted. An earlier copy is still there.` |
| `y` where `Y` is needed | `y: a capital Y deletes the draft for good.` |
| left after a send, draft still there | `Sent; the draft is still there. Don't send it again.` |
| the same, not known | `Sent; the draft may still be there. Don't send it again.` |

### 7.4 The review and the outcomes

| Where | Words |
|---|---|
| Draft row | `Will be removed from {Drafts}`; `Will stay in {Drafts}`; the rows of 5.6 |
| 13, `holds_more` | `The draft holds formatting, which mailctl can't keep. It is sent as plain text.` |
| 13, `not_marked_as_draft` | `It is not marked as a draft, so it may be a message you received.` |
| 13, `no_copy_planned` | `No copy of what is sent is kept, so the draft may be all you have of it. mailctl can't tell whether it was sent before.` |
| 13, `remove_unsupported` | `The mail server can't delete one message alone. Don't send the draft again.` |
| 14 | `Not in this message: {list}. The draft that has it stays in {Drafts}. Esc goes back.` |
| 15 | `This address is the draft's, not one in your settings. Your host may refuse it. Esc goes back to choose another.` |
| 16 | `An earlier copy of this draft is still in {Drafts}. Don't send that one.` |
| 17 | `The stored draft was gone. It may have been sent from another program. Look in your sent mail first.` |
| Copy, not kept, the draft still there | `The draft in {Drafts} still has the text.` |
| not sent, may have been sent | `What you wrote is saved as a draft in {Drafts}.` |
| may have been sent, the way on | `If the recipient has it, delete the draft. If not, send it again from the form.` |

An unknown reason: `mailctl gave no reason this TUI knows.` The words after
"mailctl said:" are mailctl's, unchanged.

### 7.5 Questions and popups

As drawn in 4.4 to 4.10. In the keep question the first line is the built
question's: `What you wrote is not kept anywhere.` where nothing is stored;
`What you wrote since {14:02} is not saved.` where a draft is;
`What you wrote since you opened it is not saved.` where it was opened and not
saved yet; and the two for tries, as built. In a reply the heading is `Keep
this reply?`.

### 7.6 Documents

- `clients/tui/README.md`: the key tables gain 5.13.
- `docs/TUI.md`: a section "Drafts" after "Replying": saving, resuming, what a
  draft can lose, sending, and what to do with one still there. "A message or
  a reply you are writing is not saved anywhere" is no longer true, and goes.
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

**The stub needs** the seven draft methods, with a folder that changes as they
run, every reason of `replaced` and `draft`, each error of 5.7, and a hold.

### Finding it

- **DR1.** With Drafts open, the Message menu, `?` and `Ctrl+P` each list
  "Edit draft..." and "Delete this draft for good...", and a tip names `e`. In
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
- **DR5.** At 80x24, in Drafts, with "Reply as" offered, the Message menu is
  whole without scrolling.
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
  status line and the line under the title of 5.2, each its own. After two
  saves under `remove_unsupported` the line says 2.
- **DR15.** To cleared on 13, saved: `to` is `[]`. Saved without touching To:
  no `to`, and the stored name is still there.

### Leaving

- **DR16.** (R35) Escape on a changed new message asks "Keep this message?".
  `s`: the form closes, and Drafts has it with `d`. On a reply, "Keep this
  reply?".
- **DR17.** In that question Escape, `n` and Enter keep everything, and `y`
  does nothing. `d` with nothing stored closes the form, and the log has no
  save.
- **DR18.** `s` with `append_failed`: the form is open, with every field, and
  says that the draft was not saved.
- **DR19.** Escape right after a save closes at once, from a new message, a
  reply and a draft; so does Escape on a draft just opened.
- **DR20.** 13 changed, Escape, `d`: the second question. `k` closes, the log
  has no save and no discard, and 13 is as it was. `Y` instead: one discard
  plan and execute, and 13 is gone. `y` does nothing. Escape: the form, whole.
- **DR21.** "Delete this draft..." from the form's menu, on 13 unchanged: the
  question of 4.6. `Y` deletes and closes the form.
- **DR22.** `Ctrl+Q` on a changed form asks with Stay, `s` and `d`. `s` saves,
  quits, and the terminal names the folder. `s` with the save refused does not
  quit. `d` quits; a stored draft is as it was last saved. Unchanged since a
  save: it quits with no question.
- **DR23.** After `append_failed`, `Ctrl+Q` and `d`: the subject and the text
  are printed.
- **DR24.** `Ctrl+Q` with a save's execute held asks with the words of 5.9.

### Resuming

- **DR25.** (R29) `e` on 14, from the list and from the message: From, To, Cc,
  Subject and the text are as saved; the Answers row names INBOX; Bcc and
  Headers are there with "(kept as it is)", and Tab does not stop on them. The
  log has one `mail.draft.show` and no `mail.mark`.
- **DR26.** `show` held: the form is up with its wait. `d`, `D` and `m` typed
  meanwhile are in no field and in no request. Escape goes back to Mail.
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
  says why. `Ctrl+D` with nothing changed saves; 15 is still there; the line
  says what is not in this draft. `Ctrl+S` now opens a review with caution 14
  that names the file.
- **DR32.** `e` on 16, `Ctrl+S`: no save, one send plan, and caution 13 says
  plain text. Changed first: saved, 16 is still there, and the review has 14.
  Sent: the outcome says that the earlier draft is still there.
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
  popup names the folder and the message, offers no send, and says that
  nothing was sent now. The form is whole after it, with no line for an
  earlier try.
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
- **DR53.** `draft_unconfirmed` and `append_unconfirmed`: "may have been
  saved", never "was not saved", and the line under the title.
- **DR54.** 13 deleted behind the form's back, then `Ctrl+D`: the line says
  that it is gone, and nothing is saved. `Ctrl+D` again: a new draft with
  every field. The same with 14: its Bcc, its header and `answers` are in the
  plan. `Ctrl+S` then has caution 17.
- **DR55.** The stub dying during a save: the stopped screen says that the
  draft may not have been saved. After `Ctrl+R` every field is as it was, and
  nothing was saved by itself.
- **DR56.** The password asked for during a save: its first line is that of
  5.7. Escape: not saved, the form whole.
- **DR57.** `-32601` for the save: the words of 7. Escape still offers `d`.

### Everywhere

- **DR58.** (R21) By key presses alone: `c`, a text, `Ctrl+D`, Escape, to
  Drafts, `e`, a word, `Ctrl+S`, `y`, Enter. And `e`, a word, Escape, `d`,
  `Y`.
- **DR59.** (R19) At 40x15 the keep question, the second question, the delete
  and the quit questions are whole, in every wording but where a file's name
  folds; there the words scroll and the buttons stay.
- **DR60.** At 60x20, with every line of 5.2 and 5.4 that can stand together:
  the text box has three rows, the part with the focus is on screen, and every
  button is whole.
- **DR61.** With `NO_COLOR=1`: `d` in the list; the title row's words; `!` on
  each caution; "Still in" and "Removed from" on their own outcomes alone.
- **DR62.** (R22) The wording guard visits every screen, question and popup of
  this spec, and finds no provider word outside quoted server text. A planted
  word turns it red.
- **DR63.** With Drafts listed: the form closed after a save, a send and a
  delete reads the list once, with the highlight as 5.10 has it. With INBOX
  listed: no `mail.search`.
- **DR64.** Filters opened during a save: no `$/cancelRequest`, and the status
  line there says how it ended.
- **DR65.** Against the real API with its test doubles: a message saved,
  opened, changed, saved, and sent from the TUI. Drafts is empty after it, the
  sent folder has one, and the message has the last text once.
- **DR66.** Every check of the two other specs passes, but as 6.3 changes
  them.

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
   **Success:** the review says that the draft will be removed. Press `y`.
   **Success:** "Message sent" and "Removed from". Enter: the folder no longer
   lists it, and the message arrives once.
6. **What failure looks like.** Save another draft, delete it in the other
   program, add a word in the TUI and press `Ctrl+D`. **Success:** a line says
   that the draft is no longer there, and your text is still on the form.
7. Press `Ctrl+D` again, then Escape. In the list, press `D`, then Enter.
   **Success:** nothing is deleted. `D`, then `Y`: it is gone.

It has failed if any text of yours was lost without a question, if two drafts
stand where one should, or if a draft that was sent stays without a word.

## 9. Decisions

- **T-1. One form, a third kind.** *Beat:* a screen for drafts, which would
  drift from the other two.
- **T-2. `Ctrl+D` saves at once and asks nothing**, as agreed on #486. A save
  can be thrown away. It costs the box its second "delete next character"; the
  `Delete` key has it. *Beat:* `Ctrl+S`, which every hand knows for saving and
  which here has been the review since the reply.
- **T-3. Typing goes on during a save.** A save key is pressed in the middle
  of a sentence. *Beat:* shutting the form as for a plan, which would drop
  letters.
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
  The save names what is dropped, and so does the review. *Beat:* allowing
  `Ctrl+S` to save and send in one go, which would get round mailctl's own
  refusal; and refusing such a draft whole, when its text may be all the user
  wants.
- **T-8. The second question has three answers.** The agreed one, "The draft
  in Drafts is deleted too. y/n", has no way to drop today's changes and keep
  yesterday's draft, and its `n` can be read as either. *Beat:* it.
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
- **T-14. An earlier copy that stays is told on the form, the review and the
  outcome.** It is the one thing that can still be sent twice. *Beat:* the
  status line alone, gone at the next tip.
- **T-15. A gone draft is saved anew only when asked.** It may be gone because
  it was sent. *Beat:* saving it again by itself.
- **T-16. A failed save makes quitting print the message.** *Beat:* the built
  silence for a form never tried: the user did ask for it to be kept.
- **T-17. No key of its own for "Delete this draft..." on the form.** Rare,
  and for good. *Beat:* one more control key beside `Ctrl+D`.

## 10. Needs from the API

Nothing blocks the build.

| # | The API cannot | Instead |
|---|---|---|
| D-1 | save a field that can't be read as addresses, such as half of one | the save is refused; the form says to correct or clear it |
| D-2 | say in `initialize` that it knows drafts | `-32601` is worded (5.7) |
| D-3 | tell of a second send where no copy was kept | T-13, and caution 13 says so |
| D-4 | read `drafts_folder` again while it runs | the popup says to start the TUI again |
| D-5 | say who wrote the message a draft answers, or its subject | the Answers row names its folder |

## 11. Departures from the agreed design

| Agreed on #486, 3.4.6 | Here | Why |
|---|---|---|
| "The draft in Drafts is deleted too. y/n" | three answers, `Y` to delete | T-8, T-9 |
| `draft` in State | `d` | T-12 |
| `Keep this message?` for all | `Keep this reply?` on a reply | the form's own word, as built |
| R35: every field as saved | To and Cc show addresses without names | as built for the reply; the names stay in the draft |
| the review: "The draft is removed from Drafts." | a row: "Will be removed from Drafts" | it stands with Copy and Answered |
| R28: everything is reviewed | a save is not | agreed there as the exception |

## 12. Questions only the operator can answer

None blocks the build. One is offered, since it departs from words the
operator agreed to:

1. **The second question (T-8).** Agreed was one that deletes the stored draft
   or goes back. This adds "Leave the draft", for somebody who opened a draft,
   changed it, and wants it as it was. *Recommended: as designed here.* To go
   back to the agreed one, drop `k` from 4.5 and 5.8, and its half of DR20.
