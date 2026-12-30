# TUI: write a new message

Design spec for #542, second version: the first, with the findings of its UX
review. It is the sibling of `clients/tui/design/reply.md`: the same form,
review and outcomes, less what only a reply has. Built on master `48c4fb9`,
with the reply as merged (#784).

**How to read it.** A builder needs this file and the built reply. Where this
says "as the reply", it means the built code and, for the reasons, the section
of `reply.md` named beside it. Where the two specs differ, this one wins for a
new message. `docs/API.md` *Sending a new message* is the contract, and wins
over both. **"As built" and "today" mean the TUI before #542** (`48c4fb9`).

**Words are exact.** Section 7 lists every string that is new or changed. The
writer may improve one, but not past its length, and not away from what it
says.

**Section 13 lists where the build differs.**

**Mockups** were drawn with the TUI's own line folding, at the sizes named.
The account and the people in them are samples.

## 1. Who and what for

A person in Mail who wants to write to somebody, not in answer to a message.

They must be able to:

1. start from anywhere in Mail, whatever is highlighted, or with nothing
   listed;
2. say who it is from, who gets it, what it is about, and what it says;
3. see exactly what goes, and to whom, before it goes;
4. know afterwards whether it went, and what to do if nobody can say.

As with a reply, goal 4 weighs most. One thing weighs more here than there:
**everything on this form was typed by the user**. A wrong address is their
typing slip, not the sender's choice, and nothing in Mail can fill the form in
again once it is lost.

## 2. Flows

### 2.1 Writing and sending

1. In Mail, `c`. The focus may be in the folder tree, the list or the
   message.
2. The form opens at once, filled in, headed "New message". From is the
   mailbox's own address. To, Cc, Subject and the text are empty. The focus is
   in To. **Nothing is asked of mailctl**: what the form needs came with
   `initialize` (section 5.1). So there is no "Opening ..." state.
3. The user fills it in. `Ctrl+S`.
4. The review shows the whole message. `y`.
5. The outcome says that it was sent. Enter goes back to Mail, with the focus
   where it was when `c` was pressed, and the same folder, message and scroll
   position.

### 2.2 When the form can't be opened

| What is so | `c` does |
|---|---|
| `capabilities.send` is not true | nothing. It is in no menu, key list, command list or tip |
| `account.sending.error` is not null | opens no form. A popup gives mailctl's words and says to correct `send_as` (7.2) |
| `account.sending` is absent, as from an older mailctl | opens no form. The status line says that mailctl is too old |
| Mail is changing something it must finish: a message moved or deleted, a folder made or renamed | dimmed; the status line says why |
| the filter form is about to open, after `a` | dimmed; the status line says what is waited for, and that Escape stops it |

The second is checked before the form opens because the plan would be refused
later with the same `setting_invalid`, after the user had written the text.

**A read under way in Mail does not stop `c`**, unlike `r`: a new message
needs nothing that is being read. Opening the form stops that read, as going
to another section does, and it starts again on coming back. **A mark does not
stop `c` either, and may still be on its way.** Marking a message read, unread
or flagged runs in the background, and opening the form does not stop it. As
built, a mark that failed would open its popup over the form, and the keys
being typed would go to the popup. So an error popup of Mail's own waits until
the form is closed, and opens over Mail then, with the words it has today. The
review and the outcomes stand on the form, so it waits for them too. The built
app keeps a popup back in this way already, while a menu is open.

Two things do come over the form, because they can't wait: the password
prompt, where that mark needs it, and the screen that says mailctl stopped.
The form is whole after both.

**What waits is not lost where it matters.** A delete, a move or a change to a
folder that failed left mail or folders other than the user thinks. So its
popup is shown when the form closes, also where mailctl stopped meanwhile, and
if the user quits first its words are printed (5.6). A read or a mark that
failed is shown when the form closes too, but it is not printed, and it goes
when mailctl stops. `c` waits for a change, so such a popup seldom stands
behind the form; one that waits for a menu to close is printed the same way.

### 2.3 Backing out

"Changed" means that To, Cc, Subject or the text holds anything but blanks.
Choosing another address in From's list is not a change. Typing one under
"Another address..." is.

| Where | Key | What happens |
|---|---|---|
| Form, a list open | Escape | closes the list, and nothing more |
| Form, nothing changed | Escape | back to Mail at once |
| Form, changed | Escape | the keep question ([drafts.md][drafts] 4.4, #544 - drafts) |
| Form, waiting for the review | Escape | stops the wait; the form stays |
| Review | Escape | discards the plan; the form as it was, with the focus where 5.4 says |
| Sending, before `message_sent` | Escape | asks mailctl to stop; the answer decides |
| Sending, after `message_sent` | Escape | nothing; it says why |
| Not sent, or may have been sent | Escape or Enter | the form, everything in it intact |
| Sent | Escape or Enter | Mail |

An outcome takes no key but the quit keys for its first second, as the reply.

### 2.4 Quitting

As the reply (`reply.md` 2.5 and 5.7), for a changed new message as for a
changed reply: `Ctrl+Q` and `Ctrl+C` everywhere, `q` outside a text field, and
from any section. `d` quits, and `s` saves a draft first; `y` quits only while
a send is under way (#544 - drafts). What the terminal shows afterwards is
5.6.

### 2.5 First run and empty states

- **No message listed, an empty folder, or a search with no result**: `c`
  works as always.
- **The mailbox's own address is not known** (no entry in
  `account.sending.addresses` has `own` true): From is unset, reads "Choose an
  address", and has the focus. `Ctrl+S` is dimmed until one is chosen.
  "Another address..." is always there, so the form is usable with an empty
  list.
- **Another message or reply is already open**: it stands over Mail, so `c`
  cannot be reached. Coming back to Mail from another section shows it.

## 3. Finding it

### 3.1 Where `c` appears

| Place | What it shows |
|---|---|
| Message menu, first in the group that holds the replies | `New message...  c` |
| `?` in Mail | `c`, New message... |
| `Ctrl+P` in Mail | New message... ; also found by `mail send` |
| Tips, in Mail's own list, so for the tree, the list and the message alike | `Tip: c writes a new message.` |

**One more row and no new line in the menu.** At 80x24 the Message menu with
"Reply as" takes 21 of the 23 rows under the menu bar today. One more entry
fits; an entry with a dividing line of its own would leave no room for the
next. At 60x20 the menu scrolls already.

With the focus in the tree `F10` opens the Folder menu, and New message is in
the Message menu, one Right away. It is not repeated in the Folder menu: it
does nothing to a folder.

### 3.2 Where `c` is not offered

| Where | Why |
|---|---|
| Filters | the agreed key table gives writing to Mail alone, and `1` goes there in one key |
| Account | `c` there is "Check the connection" already |
| The form | in a text field it is a letter. Outside one it does nothing: one message is written at a time |
| The review, and the outcomes | the same; and on "Not sent" `c` checks the connection, as on the reply's |

### 3.3 The screens

```text
 Mail ── c ──> Form ── Ctrl+S ──> Review ── y ──> Sending ──> Outcome
                ^                    |                          |
                └────── Esc ─────────┴──── not sent, or may ────┘
                                           have been sent
```

They stand on Mail's own stack, so another section can be opened from the Go
menu and the message is still there on coming back. Review, sending and
outcome are one screen in three states, as the reply's.

## 4. Layout

### 4.1 The form

As it opens, 80x24. The focus is in To:

```text
  Message   View   Go   Help                         you@example.org  F10 menus
 New message
 From     │ you@example.org                                                ▼ │
          Your mailbox's own address.
 To       ║ addresses, separated by commas                                  ║
 Cc       │                                                                 │
 Subject  │                                                                 │
 │                                                                            │
 │                                                                            │
 │                                                                            │
 │                                                                            │
 │                                                                            │
 │                                                                            │
 │                                                                            │
 │                                                                            │
 │                                                                            │
 │                                                                            │
 │                                                                            │
 │                                                                            │
────────────────────────────────────────────────────────────────────────────────
  Review  Ctrl+S     Cancel  Esc
────────────────────────────────────────────────────────────────────────────────
 Ctrl+E opens your own editor. F10 opens the menu.

```

Filled in, from an alias, with the focus in the text:

```text
  Message   View   Go   Help                         you@example.org  F10 menus
 New message
 From     │ sales@example.org                                              ▼ │
          One of your addresses. Your host may refuse it until a setting
          there is on.
 To       │ Ann Buyer <ann@shop.example.test>                               │
 Cc       │                                                                 │
 Subject  │ Quote for 40 units                                              │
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
────────────────────────────────────────────────────────────────────────────────
  Review  Ctrl+S     Cancel  Esc
────────────────────────────────────────────────────────────────────────────────
 Ctrl+E opens your own editor. F10 opens the menu.

```

After one try that may have been sent and another that was not, with an
address that can't be read:

```text
  Message   View   Go   Help                         you@example.org  F10 menus
 New message
 ! An earlier try, at 14:02, may have reached ann@shop.example.test,
   bo@shop.example.test.
 The last try was not sent.
 From     │ you@example.org                                                ▼ │
          Your mailbox's own address.
 To       ║ ann@shop.example.test, bo                                       ║
        ! The 2nd address in To can't be read. Correct it.
 Cc       │                                                                 │
 Subject  │ Quote for 40 units                                              │
 │ Hello Ann,                                                                 │
 │                                                                            │
 │ Could you quote 40 units, delivered in March?                              │
 │                                                                            │
 │ You                                                                        │
 │                                                                            │
 │                                                                            │
 │                                                                            │
────────────────────────────────────────────────────────────────────────────────
  Review  Ctrl+S     Cancel  Esc
────────────────────────────────────────────────────────────────────────────────
 Ctrl+E opens your own editor. F10 opens the menu.

```

The same three at 60x20:

```text
  Message   View   Go   Help     you@example.org  F10 menus
 New message
 From     │ you@example.org                            ▼ │
          Your mailbox's own address.
 To       ║ addresses, separated by commas              ║
 Cc       │                                             │
 Subject  │                                             │
 │                                                        │
 │                                                        │
 │                                                        │
 │                                                        │
 │                                                        │
 │                                                        │
 │                                                        │
 │                                                        │
────────────────────────────────────────────────────────────
  Review  Ctrl+S     Cancel  Esc
────────────────────────────────────────────────────────────
 Ctrl+E opens your own editor. F10 opens the menu.

```

```text
  Message   View   Go   Help     you@example.org  F10 menus
 New message
 From     │ sales@example.org                          ▼ │
          One of your addresses. Your host may refuse it
          until a setting there is on.
 To       │ Ann Buyer <ann@shop.example.test>           │
 Cc       │                                             │
 Subject  │ Quote for 40 units                          │
 ║ Hello Ann,                                             ║
 ║                                                        ║
 ║ Could you quote 40 units, delivered in March?          ║
 ║                                                        ║
 ║ You                                                    ║
 ║                                                        ║
 ║                                                        ║
────────────────────────────────────────────────────────────
  Review  Ctrl+S     Cancel  Esc
────────────────────────────────────────────────────────────
 Ctrl+E opens your own editor. F10 opens the menu.

```

```text
  Message   View   Go   Help     you@example.org  F10 menus
 New message
 ! An earlier try, at 14:02, may have reached
   ann@shop.example.test, bo@shop.example.test.
 The last try was not sent.
 From     │ you@example.org                            ▼ │
          Your mailbox's own address.
 To       ║ ann@shop.example.test, bo                   ║
        ! The 2nd address in To can't be read. Correct
          it.
 Cc       │                                             │
 Subject  │ Quote for 40 units                          │
 │ Hello Ann,                                             │
 │                                                        │
 │ Could you quote 40 units, delivered in March?          │
────────────────────────────────────────────────────────────
  Review  Ctrl+S     Cancel  Esc
────────────────────────────────────────────────────────────
 Ctrl+E opens your own editor. F10 opens the menu.

```

- **The title** is "New message", and does not change as Subject is typed.
- **To has a hint in it while it is empty**: that commas go between addresses.
  It is not a value. To is empty.
- **To and Cc** show how many addresses they hold, as the reply's do.
- **Subject is a field here**, in the row where the reply has words. One that
  is longer than its field scrolls in it; the review folds it whole.
- **There is no "Reply to all"** and no row in its place.
- **The text box** takes the rows that are left, never fewer than three. Under
  that the rows scroll and the buttons stay. Whatever has the focus stays on
  the screen, also when the terminal gets lower.
- **Where a Bcc row goes when #785 lands:** between Cc and Subject, on the
  form, the review and the outcomes.

### 4.2 The review

80x24:

```text
  Message   View   Go   Help                         you@example.org  F10 menus
 Send this message?
 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units
 Copy     Will be kept in Sent

 Hello Ann,

 Could you quote 40 units, delivered in March?

 You






────────────────────────────────────────────────────────────────────────────────
  Back  Esc     Send message  y
────────────────────────────────────────────────────────────────────────────────
 y sends, Esc goes back.

```

With three things to check. The From is an address that the host's
documentation does not allow:

```text
  Message   View   Go   Help                         you@example.org  F10 menus
 Send this message?
 ! An earlier try, at 14:02, may have reached ann@shop.example.test,
   bo@shop.example.test. Ask them first.
 From     help@example.test
        ! Your host's documentation says it refuses this address. Esc goes
          back to choose another.
          https://host.example/aliases
          The recipient may still see you@example.org.
 To       ann@shop.example.test "Ann Buyer"
 Cc       bo@shop.example.test
 Subject  None
        ! This message has no subject. Esc goes back to add one.
 Copy     Will be kept in Sent

 Hello Ann,

 Could you quote 40 units, delivered in March?

────────────────────────────────────────────────────────────────────────────────
  Back  Esc     Send anyway  Y
────────────────────────────────────────────────────────────────────────────────
 3 to check (!), 0 further down. Y sends, Esc goes back.

```

At 60x20:

```text
  Message   View   Go   Help     you@example.org  F10 menus
 Send this message?
 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units
 Copy     Will be kept in Sent

 Hello Ann,

 Could you quote 40 units, delivered in March?

 You


────────────────────────────────────────────────────────────
  Back  Esc     Send message  y
────────────────────────────────────────────────────────────
 y sends, Esc goes back.

```

```text
  Message   View   Go   Help     you@example.org  F10 menus
 Send this message?
 ! An earlier try, at 14:02, may have reached
   ann@shop.example.test, bo@shop.example.test. Ask them
   first.
 From     help@example.test
        ! Your host's documentation says it refuses this
          address. Esc goes back to choose another.
          https://host.example/aliases
          The recipient may still see you@example.org.
 To       ann@shop.example.test "Ann Buyer"
 Cc       bo@shop.example.test
 Subject  None
        ! This message has no subject. Esc goes back to
          add one.
────────────────────────────────────────────────────────────
  Back  Esc     Send anyway  Y
────────────────────────────────────────────────────────────
 3 to check (!), 0 further down. Y sends, Esc goes back.

```

| Row | From the plan |
|---|---|
| the title, then a line for each earlier try that may have gone | 5.5 |
| From, with the host's notes and the own-address note | `from`, `from_choices`; as the reply |
| To, Cc | `to`, `cc`; more than three fold as the reply's |
| Subject | `subject`; "None" where it is empty |
| Copy | `copy` |
| The whole lists of To and Cc, where folded above | as the reply |
| The message | `body`, whole |

**There is no "Answered" row.** Everything is drawn from the plan's
`document`, nothing from the form: From, To and Cc on the review are exactly
the addresses the message goes from and to. Somebody typed in both To and Cc
is in To alone, and somebody typed twice is there once. That is mailctl's
doing, and the review shows the result.

### 4.3 The discard question

**This question was replaced (#544 - drafts)**, and so were the keys of the
one asked on quitting: [drafts.md][drafts] 4.4 to 4.10 have both as they are
now. The words on what would be lost are still these.

```text
 ┌─ Discard this message? ─────────────┐
 │                                     │
 │ What you wrote is not kept          │
 │ anywhere.                           │
 │                                     │
 │  Keep writing  Esc      Discard  y  │
 └─────────────────────────────────────┘
```

Whole at 40x15. The focus is on "Keep writing". Escape, `n` and Enter keep
writing. `y` discards.

### 4.4 Sending

80x24, and 60x20:

```text
  Message   View   Go   Help                         you@example.org  F10 menus
 Sending
 Sending your message ... 12 s

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units

 Hello Ann,

 Could you quote 40 units, delivered in March?

 You





────────────────────────────────────────────────────────────────────────────────
  Try to stop  Esc
────────────────────────────────────────────────────────────────────────────────
 Esc tries to stop it.

```

```text
  Message   View   Go   Help     you@example.org  F10 menus
 Sending
 Sending your message ... 12 s

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units

 Hello Ann,

 Could you quote 40 units, delivered in March?

 You

────────────────────────────────────────────────────────────
  Try to stop  Esc
────────────────────────────────────────────────────────────
 Esc tries to stop it.

```

Once mailctl says that the server took it, Escape is no longer offered:

```text
  Message   View   Go   Help                         you@example.org  F10 menus
 Message sent
 Keeping the copy ... 13 s

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units

 Hello Ann,

 Could you quote 40 units, delivered in March?

 You





────────────────────────────────────────────────────────────────────────────────

────────────────────────────────────────────────────────────────────────────────


```

```text
  Message   View   Go   Help     you@example.org  F10 menus
 Message sent
 Keeping the copy ... 13 s

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units

 Hello Ann,

 Could you quote 40 units, delivered in March?

 You

────────────────────────────────────────────────────────────

────────────────────────────────────────────────────────────


```

### 4.5 The outcomes

**Sent**, and its copy kept:

```text
  Message   View   Go   Help                         you@example.org  F10 menus
 Message sent
 Copy     Kept in Sent

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units

 Hello Ann,

 Could you quote 40 units, delivered in March?

 You





────────────────────────────────────────────────────────────────────────────────
  Done  Esc
────────────────────────────────────────────────────────────────────────────────
 Enter goes back to Mail.

```

```text
  Message   View   Go   Help     you@example.org  F10 menus
 Message sent
 Copy     Kept in Sent

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units

 Hello Ann,

 Could you quote 40 units, delivered in March?

 You

────────────────────────────────────────────────────────────
  Done  Esc
────────────────────────────────────────────────────────────
 Enter goes back to Mail.

```

**Sent, and no copy kept:**

```text
  Message   View   Go   Help                         you@example.org  F10 menus
 Message sent
 ! Do not send it again.
 Copy     Not kept
        ! This text is the only copy. It is lost when you leave. mailctl
          said: the message was sent, but no copy could be put in Sent.

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units

 Hello Ann,

 Could you quote 40 units, delivered in March?

 You


────────────────────────────────────────────────────────────────────────────────
  Done  Esc
────────────────────────────────────────────────────────────────────────────────
 Enter goes back to Mail.

```

```text
  Message   View   Go   Help     you@example.org  F10 menus
 Message sent
 ! Do not send it again.
 Copy     Not kept
        ! This text is the only copy. It is lost when you
          leave. mailctl said: the message was sent, but
          no copy could be put in Sent.

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units

 Hello Ann,

────────────────────────────────────────────────────────────
  Done  Esc
────────────────────────────────────────────────────────────
 Enter goes back to Mail.

```

**Sent, and the rest unknown**, as where mailctl ended after the server took
the message:

```text
  Message   View   Go   Help                         you@example.org  F10 menus
 Message sent
 ! Do not send it again.
 Copy     Not known
        ! Nobody can say whether a copy was kept.
 mailctl said: mailctl ended

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units

 Hello Ann,

 Could you quote 40 units, delivered in March?

 You


────────────────────────────────────────────────────────────────────────────────
  Done  Esc
────────────────────────────────────────────────────────────────────────────────
 Enter goes back to Mail.

```

```text
  Message   View   Go   Help     you@example.org  F10 menus
 Message sent
 ! Do not send it again.
 Copy     Not known
        ! Nobody can say whether a copy was kept.
 mailctl said: mailctl ended

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units

 Hello Ann,

 Could you quote 40 units, delivered in March?
────────────────────────────────────────────────────────────
  Done  Esc
────────────────────────────────────────────────────────────
 Enter goes back to Mail.

```

**Not sent**, here for an address that was refused:

```text
  Message   View   Go   Help                         you@example.org  F10 menus
 Not sent
 Nothing went to anybody.
 What you wrote is kept while this message is open.
 p opens the review; you send from there.
 f goes to the address to change.
 Esc goes back to the form.
 mailctl said: the mail server refused a recipient. Nothing was sent.

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units

 Hello Ann,

 Could you quote 40 units, delivered in March?

 You
────────────────────────────────────────────────────────────────────────────────
  Back  Esc     Review  p     Change the address  f
────────────────────────────────────────────────────────────────────────────────
 Enter goes back to the form.

```

```text
  Message   View   Go   Help     you@example.org  F10 menus
 Not sent
 Nothing went to anybody.
 What you wrote is kept while this message is open.
 p opens the review; you send from there.
 f goes to the address to change.
 Esc goes back to the form.
 mailctl said: the mail server refused a recipient.
 Nothing was sent.

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units

────────────────────────────────────────────────────────────
  Back  Esc     Review  p     Change the address  f
────────────────────────────────────────────────────────────
 Enter goes back to the form.

```

**Not sent, after an earlier try that may have been:**

```text
  Message   View   Go   Help                         you@example.org  F10 menus
 Not sent
 This try sent nothing.
 ! An earlier try, at 14:02, may have reached ann@shop.example.test. Ask them
   before you send again.
 What you wrote is kept while this message is open.
 p opens the review; you send from there.
 Esc goes back to the form.
 mailctl said: could not connect to the mail server. Nothing was sent.

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units

 Hello Ann,

 Could you quote 40 units, delivered in March?

────────────────────────────────────────────────────────────────────────────────
  Back  Esc     Review  p
────────────────────────────────────────────────────────────────────────────────
 Enter goes back to the form.

```

```text
  Message   View   Go   Help     you@example.org  F10 menus
 Not sent
 This try sent nothing.
 ! An earlier try, at 14:02, may have reached
   ann@shop.example.test. Ask them before you send again.
 What you wrote is kept while this message is open.
 p opens the review; you send from there.
 Esc goes back to the form.
 mailctl said: could not connect to the mail server.
 Nothing was sent.

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units
────────────────────────────────────────────────────────────
  Back  Esc     Review  p
────────────────────────────────────────────────────────────
 Enter goes back to the form.

```

**May have been sent:**

```text
  Message   View   Go   Help                         you@example.org  F10 menus
 Your message may have been sent
 ! Ask the recipient before you send it again. No copy is in the folder for
   sent mail, and that says nothing about whether it went.
 If the recipient has it, discard this message. If not, send it again from
 the form.
 What you wrote is kept while this message is open.
 Esc goes back to the form.
 mailctl said: the connection was lost before the server answered.

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
 Subject  Quote for 40 units

 Hello Ann,

 Could you quote 40 units, delivered in March?

 You
────────────────────────────────────────────────────────────────────────────────
  Back  Esc
────────────────────────────────────────────────────────────────────────────────
 Enter goes back to the form.

```

```text
  Message   View   Go   Help     you@example.org  F10 menus
 Your message may have been sent
 ! Ask the recipient before you send it again. No copy is
   in the folder for sent mail, and that says nothing
   about whether it went.
 If the recipient has it, discard this message. If not,
 send it again from the form.
 What you wrote is kept while this message is open.
 Esc goes back to the form.
 mailctl said: the connection was lost before the server
 answered.

 From     you@example.org
 To       ann@shop.example.test "Ann Buyer"
 Cc       Nobody
────────────────────────────────────────────────────────────
  Back  Esc
────────────────────────────────────────────────────────────
 Enter goes back to the form.

```

**A try that may have reached many people** is folded as the review folds its
rows. On the review its whole list stands lower down:

```text
  Message   View   Go   Help                         you@example.org  F10 menus
 Send this message?
 ! An earlier try, at 14:02, may have reached ann@shop.example.test,
   bo@shop.example.test, cy@shop.example.test and 2 more. Ask them first.
 From     you@example.org
 To       dee@shop.example.test
 Cc       Nobody
 Subject  Quote for 40 units
 Copy     Will be kept in Sent

 The try at 14:02 may have reached (5)
   ann@shop.example.test
   bo@shop.example.test
   cy@shop.example.test
   eve@shop.example.test
   fay@shop.example.test

 Hello Ann,

────────────────────────────────────────────────────────────────────────────────
  Back  Esc     Send anyway  Y
────────────────────────────────────────────────────────────────────────────────
 1 to check (!), 0 further down. Y sends, Esc goes back.

```

```text
  Message   View   Go   Help     you@example.org  F10 menus
 Send this message?
 ! An earlier try, at 14:02, may have reached
   ann@shop.example.test, bo@shop.example.test,
   cy@shop.example.test and 2 more. Ask them first.
 From     you@example.org
 To       dee@shop.example.test
 Cc       Nobody
 Subject  Quote for 40 units
 Copy     Will be kept in Sent

 The try at 14:02 may have reached (5)
   ann@shop.example.test
   bo@shop.example.test
   cy@shop.example.test
────────────────────────────────────────────────────────────
  Back  Esc     Send anyway  Y
────────────────────────────────────────────────────────────
 1 to check (!), 0 further down. Y sends, Esc goes back.

```

What to do next stands above mailctl's own words, and is on screen without
scrolling at both sizes.

**Every button is whole at 60 columns.** On the built reply they are not: at
60x20 "Review it and send again  p" pushes the third button off the edge
("Change t"). So on this screen, for both a reply and a new message, that
button reads **"Review  p"**, and a button is no wider than its words need
(today each is 16 columns at least). The menu entry keeps its longer words.

### 4.6 The password prompt

As the reply (`reply.md` 4.7), with the words of 7.6. Whole at 40x15.

### 4.7 Characters that must not reach the terminal

The rules of `reply.md` 4.6 hold: addresses and names are drawn as plain text,
never as markup, the address first and whole, the name after it in quotes.

**One thing is new: Subject takes any character the user pastes**, and so does
every other field. As built, a field passes a pasted escape character to the
terminal as it is (seen in To, with `ESC [31m`, U+202E and U+009B). So:

- in To, Cc, Subject and "Another address..." each character that `one_line`
  would escape is drawn as one visible stand-in, as the text box does;
- the value itself is unchanged, and the plan is asked with it;
- the cursor stands where the text is shown.

The reply's form has the same fields and gets the same cure.

## 5. Interaction model

### 5.1 From

**The list holds `account.sending.addresses`, in its order**: the mailbox's
own address, then those of the `send_as` setting. Last comes "Another
address...", which opens a field to type one.

That is also exactly what the plan's `from_choices` would list, and
`mail.send.plan` takes any plain address as `from`. So nothing is offered that
the API would refuse to plan, and an address the list lacks can still be
typed.

- **What stands beside each**: "your mailbox's own" for the one whose `own` is
  true, and nothing for the rest. No header names any of them.
- **The hint under From** is the reply's, by `own` and `documented`. A line
  that names an address the original was sent to never stands here.
- **An address the host's documentation does not allow** is chosen like any
  other. The hint and the review say so. It is never refused.

### 5.2 To, Cc and Subject

- To and Cc take addresses with or without names, separated by commas, as the
  user types them.
- **Enter** in To, Cc, Subject or "Another address..." goes to the next part.
  From Subject that is the text.
- **Pasted lines are all taken.** As built, a field keeps the first line of
  what is pasted and says nothing of the rest: two addresses on two lines put
  in one, and a paste that starts with a line break puts in none.
  - In **To and Cc** a line break becomes a comma and a blank. Empty lines,
    and commas and blanks around a line break, are dropped, so no empty place
    is made between two addresses.
  - In **Subject** a line break, with the blanks around it, becomes one blank.
  - In **"Another address..."**, which takes one address, the same as Subject.
    mailctl says if that can't be read.
  - Line breaks at the start or the end of what is pasted are dropped in all
    four. What is pasted goes in at the cursor, or over what is selected.
- **Subject may be empty.** The form says nothing of it. The review does
  (5.4).

### 5.3 `Ctrl+S`

**It is dimmed, on its button and in the menu, until** From has an address, To
holds something, and the text is not blank. To holds something where anything
is left once blanks, commas and semicolons are dropped from its end.

Pressed, or its button chosen, while it is dimmed, it says what is missing and
puts the focus there. It names the first of these that is so:

| Missing | The status line | The focus |
|---|---|---|
| an address to send from | `Ctrl+S: choose the address to send from first.` | From, or the field under it |
| anybody in To | `Ctrl+S: nobody is in To.` | To |
| text | `Ctrl+S: nothing is written yet.` | the text |

These are the three things that the API would refuse (`no_sender`,
`no_recipients`, `text_empty`). Anything more, as an address that cannot be
read, is mailctl's to say.

**Otherwise it sends `mail.send.plan`**, all of it from the form:

| Parameter | Holds |
|---|---|
| `from` | the address shown, always |
| `to` | a list of one string: the field, less the separators and blanks at its end |
| `cc` | the same; `[]` where nothing is left |
| `subject` | the field as typed; `""` where it is empty. Always sent |
| `text` | the whole text box |

While it waits, the form cannot be edited, and the review opens only if the
form is still in front, as the reply.

**A refused plan** leaves the form as it was:

| Code | The form |
|---|---|
| `recipient_unreadable` | says which places, under each field that `fields` names, with the focus in the first; selects the address where the field is plain enough (`reply.md` 5.3). It never repeats what was typed, which may be a password |
| `no_recipients` | says it under To, with the focus there |
| `address_invalid`, `no_sender` | says it under From, with the focus there |
| `text_empty` | the status line, with the focus in the text |
| any other | the error popup, over the form |

A line under a field goes when that field changes.

### 5.4 What the review cautions

Each is a `!` row under the row it is about. None stops the message. The
numbers are the reply's; 12 is new.

| # | Under | When | Says |
|---|---|---|---|
| 1 | the title | an earlier try from this form may have been sent | when, to whom, and to ask them first; the only one that asks for `Y` |
| 2 | From | `from.documented` is `not_allowed` | the host's documentation says it refuses this address, with `from.reference`; go back to choose another |
| 8 | Copy | `copy.reason` is not null | no copy will be kept, and why |
| 12 | Subject | `subject` is empty | there is no subject; go back to add one |

**Plain rows**, never `!`: that the host may refuse the address until a
setting is on, and that the recipient may still see the mailbox's own address.

**With any `!` the button says "Send anyway"**, and its key is `y`. Where 1
stands its key is `Y`, and a `y` sends nothing and says why. Enter never
sends, Tab never reaches the button, and no menu and no command list holds
sending.

**Escape goes to what the caution is about**, since that is what its words
promise. As built it goes to the text always. The first that is so:

| On the review stood | The focus |
|---|---|
| caution 12 | Subject |
| caution 2 | From, with its list closed; or the field under it, where the address was typed |
| neither | the part that had the focus last, before the button or the menu was used |

3 to 7, 9 and 11 are about an original and never stand here. **The review does
not say that a message goes only to the user**: the plan of a new message does
not tell, and writing to oneself on purpose is ordinary.

### 5.5 The send, and what is remembered

**The send is the reply's in every respect** (`reply.md` 5.5, 5.6 and 5.10),
with `mail.send.execute` in place of `mail.reply.execute`:

- one `y` sends one execute; it is sent once for a plan, whatever comes back.
  Neither the password loop nor the retries repeat it;
- the review takes no `y` and no `Y` until it has stood for one second with no
  key typed ([drafts.md][drafts] 4.7 and 5.5, #544 - drafts);
- the first answer decides, by the table in `reply.md` 5.6;
- Escape before `message_sent` asks to stop, and waits for the answer;
- "sent", "not sent" and "may have been sent" are told apart, and what is not
  understood may have been sent.

**The result has no `answered`, and that must read as nothing owed**, never as
a part that failed or is not known. "Do not send it again" depends on the copy
alone.

**What is remembered lives as long as the form**, not as long as the TUI. Once
the message is a draft, it lives until the TUI ends (#544 - drafts;
[drafts.md][drafts] 5.14):

| Kept | Set by | The form says, under its title | The next review |
|---|---|---|---|
| each earlier try that may have gone: when, and the To of its plan | "may have been sent" | `!`, one line for each, oldest first | caution 1, and `Y` |
| last try not sent | "not sent" | the last try was not sent | as usual |

- **"Not sent" never clears a try that may have gone.**
- Two such tries to the same people in To are one line, with the later time.
- **The line names everybody in To, up to three, then "and N more".** On the
  review the whole list stands lower down, under "The try at {14:02} may have
  reached (N)", after the folded lists of To and Cc. The form and the outcome
  have only the folded line.
- **Those names are from that try's own plan.** The user can
  change To after it, so the To on the form now may be somebody who never
  could have got it.
- Once a message is sent, its form is gone, so there is nothing to come back
  to and no "already sent" line. "Sent" with a `!` leaves a line on Mail's
  status line: that a copy may not have been kept, and not to send it again.
  It names the copy, the only thing that can have failed here. The reply's
  "not all was done" could be read as somebody not getting the message.
- `c` pressed after a message was discarded opens an empty form that
  remembers nothing. It is another message.

### 5.6 Quitting, and what is printed

The questions are the reply's, worded for a message (7.5). **Each says the
first of these that is so:**

| | Quitting asks | Leaving the form asks |
|---|---|---|
| 1 | a send is under way: being sent, or sent with its copy still to keep | it can't be asked then |
| 2 | the message was sent: nothing, and it quits | the same: the form is gone |
| 3 | any try may have gone: "may have been sent" | the same |
| 4 | the last try was not sent: "was not sent" | the same |
| 5 | changed, never tried: "not kept anywhere" | the same |
| 6 | not changed: nothing, and it quits | nothing, and it closes |

3 stands before 4, whatever the last try did. As built the reply asks by the
last try alone, and its question can say "was not sent" of a reply that
somebody may have.

What the TUI prints once the terminal is back:

| Outcome | Prints |
|---|---|
| never tried | nothing; the question said what is lost |
| sent, copy kept | the line |
| sent, no copy kept or not known | the line, then the message |
| not sent, and no earlier try may have gone | the line, then the message |
| any try may have gone | the line for "may have been sent", a line for each such try, then the message |
| the outcome was left and the form has not closed yet | as sent, copy kept |

**Above all of it stand Mail's changes that failed** and were not shown yet
(2.2), a line each and then a blank one. The message comes last, so its text
can be copied whole.

**"The message" is more than its text here.** The user typed the rest too, and
nothing else holds it:

```text
Your message was not sent.

To: ann@shop.example.test
Cc: bo@shop.example.test
Subject: Quote for 40 units

Hello Ann,
...
```

- To and Cc are those of the last plan that gave a result, of a try or of a
  save as a draft (#544 - drafts), so only what mailctl could read as
  addresses is printed. What stands in the fields now may be a password typed
  in the wrong place, and is not printed.
- **Where To or Cc on the form is no longer what that plan was asked with**,
  one line above "To:" says that they are as mailctl last checked them, and
  that later changes are not shown (7.7). It never says what the change was.
  Where no plan ever gave a result, another line says that what was typed is
  not printed ([drafts.md][drafts] 5.9).
- A draft opened with `e` prints its Bcc and added headers too, after Cc
  ([drafts.md][drafts] 5.9, #544 - drafts).
- Subject and the text are the form's, or the plan's for a message that was
  sent. An empty Cc or Subject has no line.
- All of it is made safe as on screen.

### 5.7 The rest, as the reply

- **mailctl stops** (`reply.md` 5.9): the stopped screen says that the message
  is still open, or how the send ended. After `Ctrl+R` the form is as it was.
  A review closes back to the form.
- **The user's own editor** (`reply.md` 5.12): `Ctrl+E`, from any part of the
  form. The file opens empty where nothing is written. **Where the text box
  was blank and the file comes back blank, nothing is asked and nothing is
  said**: there is no text to lose. Only the text goes to the editor, never
  the addresses or the subject.
- **Nothing in Mail is read again** after a message is sent. A copy shows in
  an open Sent folder after `Ctrl+R`, as a reply's does.

### 5.8 Keys

| Screen | Key | Does | Where it is listed |
|---|---|---|---|
| Mail: tree, list, message | `c` | New message... | Message menu, `?`, `Ctrl+P`, a tip |
| Form | `Ctrl+S` | Review... | Message menu, `?`, `Ctrl+P`, its button |
| | `Ctrl+D` | Save as a draft (#544 - drafts) | Message menu, `?`, `Ctrl+P`, its button, a tip |
| | `Ctrl+E` | Edit in your editor | Message menu, `?`, `Ctrl+P`, the tip row |
| | `F7` | Select all the text | Message menu, `?`, `Ctrl+P` |
| | `F10` | the menu | the tip row |
| | `Enter` | in a field, the next part; in the text, a new line | `?` |
| | `Tab`, `Shift+Tab` | next, previous part | |
| | `Escape` | Cancel, or Stop | Message menu, `?`, its button |
| Review | `y` | Send message, or Send anyway | `?`, its button, the tip row |
| | `Y` | Send anyway, where caution 1 stands | the same |
| | `Escape` | Back | Message menu, `?`, its button |
| | arrows, `PgUp`, `PgDn`, `Home`, `End` | scroll | |
| Sending | `Escape` | Try to stop, until `message_sent` | Message menu, `?`, its button, the tip row |
| Not sent | `p` | Review it and send again | Message menu, `?`, its button |
| | `f` | Change the address, where one was refused | the same |
| | `c` | Check the connection, where that failed | the same |
| | `Enter`, `Escape` | Back to the form | Message menu, `?`, its button |
| May have been sent | `Enter`, `Escape` | Back to the form | the same |
| Sent | `Enter`, `Escape` | Done | the same |
| Keep and quit questions (#544 - drafts) | `s`, `d` | Save as a draft; Discard, or Quit without saving | its button |
| | `y` | Quit, while a send is under way | its button |
| | `n`, `Escape`, `Enter` | Keep writing, or Stay | its button |

**Tab goes** From, ("Another address..."), To, Cc, Subject, the text, Review,
Save (#544 - drafts), Cancel.

**Keys typed right after `c` never act on Mail**, where `d`, `m` or `D` would
move or delete the message highlighted. They go into To, in order, or are
dropped; dropping is all or none, so that a name never arrives with its first
letters missing.

## 6. What is reused, what differs, what is gone

R34 asks for one form, so that the two do not drift apart. Build it as the
reply's form with its reply-only parts left out, not as a copy.

### 6.1 Reused as it is

| Built part | Used for |
|---|---|
| `replybox.py`: the text box, `InSight`, `Shutter` | the text; keeping the focus in sight; an outcome's first second |
| `editor.py` | `Ctrl+E`, but for the blank case of 5.7 and the file's name (7.7) |
| `FromSelect`, "Another address...", `from_hint` | From |
| `count_words`, `tidied`, `places_words`, `place_of`, `refused_words` | To and Cc |
| `Sheet`, `who`, `people_rows`, `whole_lists`, `count_marks` | the review's rows, and the count of `!` |
| `judge`, `Outcome`, `Sending`, `carry_out` | the one send, and what became of it |
| `DiscardScreen`, `QuitScreen`, the password prompt | the questions, with other words |

### 6.2 What differs

| Part | The reply | A new message |
|---|---|---|
| How the form is filled | `mail.reply.start` | `account.sending`, already in hand |
| Methods | `mail.reply.plan`, `mail.reply.execute` | `mail.send.plan`, `mail.send.execute` |
| First focus | the text | To |
| Subject | words | a field, and caution 12 |
| `Ctrl+S` waits for | From and changed text | From, To and text |
| `to` and `cc` | sent where changed | always sent |
| What was tried is kept | by message, until the TUI ends | by form, until it closes |
| Whom an earlier try names | nobody; the review names the plan's To | the To of that try |
| Printed on quitting | the text | To, Cc, Subject and the text |
| After it is sent | the message, now marked | Mail, where `c` was pressed |
| An empty To | `Ctrl+S` asks for the plan, and mailctl refuses it; said under To | `Ctrl+S` is dimmed; said on the status line. The reply's To is filled in when it opens, so it stays as it is |

### 6.3 What is gone

The quoted original; "Reply to all" and everything it puts in Cc; the
"Answered" row on the review and the outcomes; the hint that names the address
the message was sent to; the line that says the message is gone, and
`uidvalidity_changed` and `no_such_message` with it; cautions 3 to 7, 9 and
11; the sentence on `send_as` that goes with 7 and 9; the "Opening the reply"
state; and "A reply was already sent".

### 6.4 Where the built code would go wrong if only the method were changed

Read in the code at `48c4fb9`. Each is a check in section 8.

- `Sending.settled("answered", ...)` is false for a result with no `answered`.
  `unfinished()` would then be true, and **every message sent would say "Do
  not send it again"**, with "Answered  Not known".
- `review_rows` in `replysend.py` prints "The original will be marked
  answered" where the plan has no `answered`.
- `app.reply_form()` finds a `ReplyScreen` alone. It decides whether quitting
  asks, what is printed, and what the stopped screen says.
- `carry_out` names `mail.reply.execute`, and `ran_anyway` compares with
  `mail.reply.plan`: a plan that arrives late would never be discarded.
- `self.replies` is kept by folder, UIDVALIDITY and UID, which a new message
  has none of. Every new message under one key would share a warning.

### 6.5 Changes to the built reply, and to Account

Everything the developer of this form changes on a screen that is there
already. Nothing else of the reply moves. `reply.md` and its checks change
with it, in the same pull request.

| # | What changes | On | In `reply.md` |
|---|---|---|---|
| B-1 | the button for `p` reads "Review  p", and a button on the review and the outcomes is as wide as its words | the reply's outcomes | the mockups of 4.5; the button beside `p` in 4.9; a check that every button is whole at 60x20 |
| B-2 | characters that act on the terminal are drawn as a stand-in in To, Cc and "Another address..." (4.7) | the reply's form | 4.6; check 29 |
| B-3 | Account says that no mail, not no reply, can be written while `send_as` is wrong | Account | 4.8; check 53 |
| B-4 | pasted lines are all taken in To, Cc and "Another address..." (5.2) | the reply's form | 5.2; a new check, as N57 and N59 |
| B-5 | Escape on the review goes to the first field, of From, To and Cc, whose caution says "Esc goes back to"; else to the part that had the focus last | the reply's form | 2.4; check 33; a new check, as N27, with a caution under To and one under Cc |
| B-6 | the quit and keep questions go by any try that may have gone, before the last one | the reply's questions | 5.7 and 4.4; checks 54 and 58; a new check, as N61 |
| B-7 | an error popup of Mail's waits until the form is closed; one of a change that failed is printed on quitting (2.2) | the reply's form, review and outcomes | 2.1; new checks, as N62 and N75 |
| B-8 | `Ctrl+E` opens the editor from To, Cc and "Another address..." too, where it went to the end of the line | the reply's form | 4.9; a new check, as N76 |
| B-9 | what quitting prints opens with "may have been sent" where the question did | the reply | 5.7; checks 59, 85 and 94 |
| B-10 | some words, below | the reply's review, outcome and status lines | 4.5; 4.9 |

B-5 on the reply takes in every caution whose words say "Esc goes back to":
under From, To or Cc, in that order, the first that has one gets the focus.
The reply has such cautions under To and Cc too, and each made the same
promise.

B-6 keeps the reply's words: "Your reply may have been sent. Quitting prints
its text in the terminal." and "A reply may have been sent. This text may be
the only record of it."

B-10, the words that are now the same for both or fit their row:

- `y` where `Y` is needed: "y Send: an earlier reply may have been sent; Y
  sends anyway.", where the command was named "Send reply";
- under "may have been sent": "If the recipient has it, discard this reply.",
  where it was "If they have it";
- the form's status line after it: "May have been sent: ask the recipient
  before you resend.", where the last words were cut off at 60 columns.

## 7. Words

Lengths are the longest a string may be, in columns, at the narrowest size
where it must be whole. A string not listed here is the reply's, unchanged.
`{...}` is filled in.

### 7.1 Finding it

| Where | Words | Longest |
|---|---|---|
| menu, `?`, `Ctrl+P` | `New message...` | 40 |
| tip | `Tip: c writes a new message.` | 58 |
| status, while Mail changes something | `c: mail or a folder is changing; try again when it's done.` | 58 |
| status, the filter form about to open | `c: waiting for mailctl; Esc stops it.` (the reply's) | 58 |
| status, an older mailctl | `This mailctl is too old to write mail. Update mailctl.` | 58 |

### 7.2 The popup where `send_as` can't be read

| Part | Words |
|---|---|
| heading | `New message` |
| status line, and first line | `Couldn't start the message` |
| mailctl's words | `account.sending.error.message` |
| what to do | `No message can be written until mailctl's send_as setting is corrected. mailctl reads it as it starts, so correct it, then quit and start the TUI again.` |

Account's Sending group says the same of replies alone today. It becomes: `No
mail can be written until the setting is corrected and the TUI started again.`

### 7.3 The form

| Where | Words | Longest |
|---|---|---|
| title | `New message` | 40 |
| hint in an empty To | `addresses, separated by commas` | 44 |
| dimmed `Ctrl+S` | the three of 5.3 | 58 |
| under To, `no_recipients` | `Nobody is in To. Type an address.` (the reply's) | 2 rows of 48 |
| earlier try, up to three in To | `An earlier try, at {14:02}, may have reached {address}, {address}.` | folds |
| earlier try, more in To | `An earlier try, at {14:02}, may have reached {address}, {address}, {address} and {2} more.` | folds |
| last try | `The last try was not sent.` (the reply's) | 56 |
| popup, plan refused | heading `Review the message`; `Couldn't prepare the review` | 40 |

### 7.4 The review, sending and the outcomes

| Where | Words | Longest |
|---|---|---|
| review, title | `Send this message?` | 40 |
| button | `Send message  y`, `Send anyway  y`, `Send anyway  Y` | 20 |
| caution 1 | the line of 7.3, then `Ask them first.` | folds |
| that try's whole list, where folded | `The try at {14:02} may have reached ({5})` | 56 |
| Subject, empty | `None` | 20 |
| caution 12 | `This message has no subject. Esc goes back to add one.` | 2 rows of 48 |
| caution 8 | `There will be no copy of this message once it is sent.` | 2 rows of 48 |
| `y` where `Y` is needed | `y: it may have been sent already; Y sends anyway.` | 58 |
| wait | `Sending your message ... {12} s` | 56 |
| wait, after Escape | `Trying to stop the message ... {12} s` | 56 |
| Escape after `message_sent` | `Esc: the message was sent; it can't be stopped.` | 58 |
| title, once it has gone | `Message sent` | 40 |
| title | `Not sent` (the reply's) | 40 |
| title | `Your message may have been sent` | 40 |
| not sent | `What you wrote is kept while this message is open.` | 56 |
| not sent, earlier try | the line of 7.3, then `Ask them before you send again.` | folds |
| may have been sent | `If the recipient has it, discard this message. If not, send it again from the form.` | 2 rows of 56 |
| not sent, the password from a setting | the reply's line on correcting it, then `Quitting prints your message in the terminal.` | 3 rows of 56 |
| tip row, sent | `Enter goes back to Mail.` | 58 |
| button, `p` | `Review  p` | 16 |
| Mail's status, left with a `!` | `Sent; a copy may not have been kept. Don't send it again.` | 58 |
| form's status, may have been sent | `May have been sent: ask the recipient before you resend.` | 58 |
| form's status, not sent after an earlier try | `Not sent now, but it may have been sent earlier.` | 58 |
| status in another section | `Message sent`, `Message not sent` or `Your message may have been sent`, then `; Mail has the rest.` | 58 |

### 7.5 The questions, and the stopped screen

| Where | Words |
|---|---|
| keep, heading | `Keep this message?` (#544 - drafts) |
| keep, never tried | `What you wrote is not kept anywhere.` (the reply's) |
| keep, after "not sent", with no try that may have gone | `Your message was not sent. It is lost if you discard it.` |
| keep, where any try may have gone | `This message may have been sent. What is here may be the only record of it.` |
| quit, while sending | `Your message is being sent. If you quit now, you may never know whether it was sent.` |
| quit, once it has gone | `The message was sent, but its copy may not be kept if you quit now.` |
| quit, not sent, with no try that may have gone | `Your message was not sent. Quitting without saving prints it in the terminal.` (#544 - drafts) |
| quit, where any try may have gone | `Your message may have been sent. Quitting without saving prints it in the terminal.` (#544 - drafts) |
| stopped screen | `Your message is still open, and what you wrote is kept until you quit.` |
| stopped screen, during a send | `Message sent.`, `Message not sent.` or `Your message may have been sent.`, then the line above unless it was sent |

Each question is whole at 40x15.

### 7.6 The password prompt during a send

| When | Words | Longest |
|---|---|---|
| before `message_sent` | `The message is not sent yet. Sending it needs the password.` | 2 rows of 36 |
| after it | `Message sent. The password is only to keep a copy.` | 2 rows of 36 |

The last line is the reply's.

### 7.7 Printed on quitting

| When | Words | Longest |
|---|---|---|
| sent | `Your message was sent.` | 78 |
| sent, no copy or not known | `Your message was sent. A copy may not have been kept, so here it is:` | 78 |
| not sent | `Your message was not sent.` | 78 |
| may have been sent | `Your message may have been sent. Ask the recipient before you send it again.` | 78 |
| each try that may have gone | `The try at {14:02} may have reached {address}.`, with more in To as in 7.3 | folds |
| a change of Mail's that failed | the popup's short words, a colon, then its first line | folds |
| above `To:`, where To or Cc was changed since | `To and Cc as mailctl last checked them. Later changes are not shown.` (#544 - drafts) | 78 |
| in place of `To:` and `Cc:`, where something stands there and no plan gave a result | `What you typed in To and Cc is not printed: mailctl never checked it.` (#544 - drafts) | 78 |
| the message | a `To:`, a `Cc:` and a `Subject:` line, a blank line, then the text | |

The editor's file is `message.txt`, in a directory whose name starts with
`mailctl-message-`.

### 7.8 Documents

- The TUI's README: "reply to mail" becomes "write and reply to mail", and its
  key table gains `c`, "Writes a new message, from anywhere in Mail".
- `clients/tui/design/reply.md`: the lines and checks of 6.5.
- `docs/TUI.md`, beside the new section below, wherever it speaks of replies
  alone: its first sentence ("read, sort and reply to your mail"); "Escape
  while a reply is being sent"; "A reply you are writing is not saved
  anywhere", with what quitting asks and prints; and "While a reply is being
  sent, Escape only tries to stop it", under what waiting looks like. Each
  says a message or a reply, and what quitting prints of a new message.
- `docs/TUI.md`: a section "Writing a new message" before "Replying": how to
  start, what must be filled in, that an empty subject is asked about, and
  that the review, the outcomes and the editor are as for a reply.

## 8. Acceptance checks

Against the stub API unless a check says otherwise. "The log" is what the stub
records under `seen`. N numbers are this spec's; plain ones are `reply.md`'s;
R numbers are those of the design agreed on #486.

**The base scene**: `send` true. `account.sending` lists `you@example.org`
(`own`, `allowed`), `sales@example.org` (`needs_host_setting`) and
`help@example.test` (`not_allowed`). A folder with one message.

**The stub needs** `mail.send.plan`, its document worked out from the
parameters as `docs/API.md` says, refusals included and with no `answered`;
and `mail.send.execute`, with every step that `sends` gives the reply's: an
event, a hold, a prompt, dying, each error, and what differs in the result.

### Finding it

- **N1.** The Message menu, `?` and `Ctrl+P` in Mail each list "New
  message...", and `mail send` typed in `Ctrl+P` finds it. The same test sets
  `send` false: none of them does, no tip names it, and `c` opens nothing.
- **N2.** (R34) `c` opens the form from the folder tree, from the list and
  from the message, and with an empty folder, and with a search that found
  nothing.
- **N3.** On Filters `c` opens nothing. On Account it runs the connection
  check. Neither section's `?` lists New message.
- **N4.** With `mail.view` held, `c` opens the form, and the log gains a
  `$/cancelRequest`. After Escape on the untouched form, `mail.view` is asked
  for again and the message shows.
- **N5.** With `mail.delete.execute` held, and with `folder.create.execute`
  and a folder's rename held, `c` opens nothing, and the words are true of
  each. With the filter form about to open it opens nothing, and says that
  Escape stops the wait.
- **N6.** `account.sending.error` set: `c` opens no form; the popup holds its
  message and names `send_as`; the log has no `mail.send.plan`. Account's
  group says that no mail can be written.
- **N7.** `account.sending` absent: `c` opens no form, and the status line
  says that mailctl is too old.
- **N8.** At 80x24, with "Reply as" offered, every entry of the Message menu
  is on screen without scrolling.

### The form

- **N9.** (R27, R34) `c`: the title is "New message"; From is
  `you@example.org` and is on screen at 80x24; To, Cc, Subject and the text
  are empty; there is no "Reply to all"; the focus is in To. The log has
  gained no request.
- **N10.** `c` and then `d`, `m`, `u`, posted together: the log has no
  `mail.delete`, `mail.move` or `mail.mark`, and To holds `dmu` or nothing.
- **N11.** From lists the three addresses in order, then "Another address...".
  Each `documented` value gives its own hint, and none names a message.
- **N12.** (R27) Each of the three chosen, and one typed under "Another
  address...": that address is `from` in the log's `mail.send.plan` and is the
  From on the review. `help@example.test` is never refused by the TUI.
- **N13.** No entry with `own` true: From is unset and has the focus. The same
  with an empty list. `Ctrl+S` sends no plan and says to choose an address.
- **N14.** `Ctrl+S` on the form as opened, with To alone, with the text alone,
  with To holding only a comma and a blank, and with blank lines for text: no
  plan each time. The status line names what is missing, and the focus is
  there.
- **N15.** To, Cc, Subject and text filled in: one `mail.send.plan` with `to`
  and `cc` each a list of one string as typed, `subject`, `text` and `from`,
  and nothing else. With Cc empty `cc` is `[]`. `ann@shop.example.test,` in To
  goes without its comma. No request in any test holds `[""]`.
- **N16.** An empty Subject goes as `""`.
- **N17.** `recipient_unreadable` with `{"to": [2], "cc": [1]}`: a line under
  each field gives the place, the focus is in To with the second address
  selected, and what was typed is in no message, popup or status line. With a
  quoted name in To, nothing is selected. Typing in To clears its line alone.
- **N18.** `no_recipients`, `no_sender`, `address_invalid`, `text_empty` and
  `setting_invalid` as the plan's answer: each is said where 5.3 has it, and
  every field is as it was.
- **N19.** With the plan held, typing changes nothing, and Escape gives the
  form back whole. A menu opened meanwhile: no review opens over it, and the
  log has `plan.discard`.
- **N20.** A subject pasted with `ESC [31m`, U+202E and U+009B: none reaches
  the terminal, on the form or the review; the plan's `subject` holds what was
  pasted. The same for To, on this form and the reply's.
- **N21.** `Ctrl+E` with an empty text box: the file is empty and its owner
  alone can read it. Left empty, no question. Given "Hello": the box holds it,
  and To, Cc and Subject are as they were. Then emptied: the question comes.

### The review

- **N22.** It shows From, To, Cc, Subject, Copy and the whole text, all from
  the plan: one whose `to` differs from the field shows the plan's.
- **N23.** (R34) No row and no word of the review or of any outcome says
  "Answered", "original" or "reply".
- **N24.** The same address in To and Cc, and twice in To: the review has it
  once, in To, as the plan does.
- **N25.** `"[bold]Ann[/]" <ann@shop.example.test>` in To: the address stands
  first and whole, and the name after it, in quotes, with its brackets shown.
- **N26.** An empty Subject: the row reads "None" with caution 12 under it,
  the button says "Send anyway" and shows `y`, and `y` sends one execute.
  Escape instead: the focus is in Subject, from the text and from Cc alike,
  and with caution 2 there too.
- **N27.** From `help@example.test`: caution 2 with its link. From
  `sales@example.org`: plain rows, no `!`, and the button says "Send message".
  `copy.reason` set: caution 8. Escape after caution 2: the focus is on From,
  its list closed; with the address typed, in the field under it. After
  neither 2 nor 12, with `Ctrl+S` pressed in Cc: in Cc.
- **N28.** Enter sends nothing, whatever Tab reached first. No menu has an
  entry that sends, nor has `Ctrl+P`. `Ctrl+S` and `y` posted together send
  nothing, nor does a `y` before the review has stood one second with no key
  typed (#544 - drafts); every other check here presses `y` or `Y` after that.
  `y` twice then sends one execute.
- **N29.** Escape sends `plan.discard` and no execute, and every field is as
  it was.

### Sending and the outcomes

- **N30.** A result with the copy kept: "Message sent", the folder named, no
  `!`, and **no "Do not send it again"**. Enter goes back to Mail with the
  focus in the pane where `c` was pressed, for each of the three. The status
  line says nothing of it, and the log has no new `mail.search`, `mail.view`
  or `mail.mark`.
- **N31.** `copy.kept` false with an error, then `null`: "Message sent" both
  times, "Do not send it again" above mailctl's words, and the two worded
  apart. `y`, `Y` and `p` send nothing. The copy left out as planned: no `!`,
  and the line on the only copy stands. Left with a `!`, Mail's status line
  says that a copy may not have been kept, and nowhere "not all was done".
- **N32.** `data.sent` false: "Not sent". Escape gives back every field, and
  the form says that the last try was not sent. `p` sends one new
  `mail.send.plan` with the same values and opens the review. No second
  execute without `y`.
- **N33.** `data.sent` null, and mailctl ending before `message_sent`: "may
  have been sent", with neither `p` nor `y`. Escape gives back every field,
  with a `!` line that has the time and `ann@shop.example.test`.
- **N34.** After N33, To changed to `bo@shop.example.test`: the review's
  caution 1 names `ann@shop.example.test`, not `bo@`. With two in To at the
  first try, and then To changed: both are named, and the new one is not. `y`
  sends nothing and says that `Y` does. `Y` sends one execute.
- **N35.** After N33, `Y` and then `data.sent` false: "This try sent nothing",
  the earlier try named, and nowhere "Nothing went to anybody". The next
  review still asks for `Y`. After a second try that may have gone, to `bo@`:
  two lines. To `ann@` again: one, with the later time.
- **N36.** After N33, discarded, then `c`: the form has no line under its
  title, and its review sends with `y`.
- **N37.** `data.sent` true, and any error after `message_sent`: "Message
  sent", the copy not known, "Do not send it again", and no way to send.
- **N38.** `sender_refused`: `f` opens the form with From's list open.
  `recipients_refused` naming one of two in Cc: `f` goes to Cc, and the line
  under it names that one.
- **N39.** `auth_failed` for a password just typed, and `connection_failed`
  with `login_sent` false: the log has exactly one `mail.send.execute` after
  each, and the outcome has that refusal's words, never `plan_unknown`'s.
- **N40.** Held before `message_sent`: Escape sends one `$/cancelRequest`, and
  the words say trying. Answered `-32800`: not sent, and that the user stopped
  it. Answered with a result: sent before it could be stopped. Held after
  `message_sent`: Escape sends nothing and says that the message was sent.
- **N41.** The password asked for before `message_sent`, and after: the
  prompt's first line says which, and names no reply. Escape gives "Not sent",
  and "Message sent" with a `!`.
- **N42.** Enter, Escape and `p`, posted just before an outcome comes and in
  its first second, do nothing.
- **N43.** The execute held and Filters opened: no `$/cancelRequest`.
  Released: the status line there says how it ended, and Mail shows the
  outcome.

### Leaving

- **N44.** Escape leaves at once on the form as opened, with another From
  chosen, and with blanks alone typed. With one letter in To, Cc, Subject or
  the text, each by itself, and with an address typed under "Another
  address...", it asks. Escape, `n` and Enter keep everything. `d` goes back
  to Mail (#544 - drafts), and the log has no execute.
- **N45.** With a changed form, `Ctrl+Q` on the form, `Ctrl+C` on the review,
  `q` on Filters and `q` on the stopped screen each ask, and only `d` quits,
  or `s` once it is saved (#544 - drafts). `q` and `Ctrl+R` on that screen are
  pressed after its first second, here and in every other check, and `d` a
  second after the `q`.
  With nothing changed, each quits at once. `q`, `c`, `1` and `?` typed in To,
  Cc, Subject and the text are text.
- **N46.** Quitting from "Not sent", and from the form after it: the terminal
  shows the line, To, Cc, Subject and the text. After a To that the plan took
  was changed to `hunter2`, that word is not printed. After N33 the line says
  "may have been sent". To corrected after the try: the addresses of the last
  plan that gave a result, with the one line above them that says so. To as it
  was: no such line.
  From "Message sent" with a copy kept, the line alone; with none, the message
  too. From a form never tried, nothing, except in the three cases of
  [drafts.md][drafts] 5.9 (#544 - drafts).
- **N47.** The stub dying with a changed form up: after `Ctrl+R` From, To, Cc,
  Subject and the text are as they were, and `Ctrl+S` plans.
- **N48.** The stub dying during the execute, before and after `message_sent`:
  the stopped screen says may have been sent, and sent.

### Everywhere

- **N49.** (R21) `c`, To, Cc, Subject, the text, `Ctrl+S`, `y` and Enter, from
  the folder tree back to it, by key presses alone. The same to "Not sent" and
  back, and to "may have been sent" and back. Tab reaches From, To, Cc,
  Subject, the text, Review, Save (#544 - drafts) and Cancel in that order,
  and never a send button.
- **N50.** At 80x24 and 60x20, with a line for an earlier try, one for the
  last, and a refusal under To and under Cc: the text box has three rows at
  least, and whichever part has the focus is on screen. Every outcome shows
  its title and next step without scrolling.
- **N51.** At 60x20 every button of the review and of each outcome is whole,
  for a new message and for a reply.
- **N52.** At 40x15 the keep and quit questions in each wording, and the
  password prompt with each first line, are whole.
- **N53.** With `NO_COLOR=1`: `!` is on each caution, and each outcome's title
  is on that outcome alone.
- **N54.** (R22) The wording guard visits the screens of [drafts.md][drafts],
  the form with each hint and refusal, the review with cautions 1, 2, 8 and
  12, each outcome, each question, the popup of N6, and both prompts, and
  finds no provider word outside quoted server text. A planted word on one of
  them turns it red.
- **N55.** Against the real API with its test doubles: a message with a To, a
  Cc and a subject, written and sent from the TUI, is answered with a result
  and shows as sent with no `!`. The message sent has those headers and holds
  the text once.
- **N56.** Every check of `reply.md` still passes, but for the words of the
  `p` button.

### Added after the UX review

- **N57.** Pasted in To, and again in Cc: two addresses on two lines, on lines
  ended with CR LF, with an empty line between them, and with a comma at the
  end of the first. Each time the field holds `ann@shop.example.test,
  bo@shop.example.test`, and the plan is asked with both.
- **N58.** Two lines pasted in Subject: one line, with one blank between them.
- **N59.** A paste that starts with a line break, in To, Cc, Subject and
  "Another address...": what follows goes in. A line break alone puts in
  nothing. A paste in the middle of a field, and over a selection, goes there.
- **N60.** Five in To at a try that may have gone, then To changed to one: the
  form, the review and the next "Not sent" name three "and 2 more". The review
  lists all five lower down, each whole, at 60x20 too. With three, all are
  named and there is no list.
- **N61.** After a try that may have gone and one that was not sent, on the
  outcome and on the form: `Ctrl+Q` asks with "may have been sent" and Escape
  on the form with "may have been sent". Neither says "was not sent". What
  quitting prints opens with "may have been sent" and names the earlier try.
  The same on a reply, for both questions.
- **N62.** `U` in the list with `mail.mark.execute` held, then `c`: the form
  opens. The mark refused: no popup, and keys typed go on into To. After
  Escape the popup opens over Mail with mailctl's words. The same with the
  review up when it is refused, and with `f` for the flag, and on a reply.
  mailctl asking for the password for that mark: the prompt opens, and the
  form is whole after it.
- **N63.** (58, 79) `Ctrl+Q` with the execute held asks, and pressed again
  does nothing. With the question up and the execute released, it closes and
  the outcome shows. `y` with `message_sent` sent as the TUI closes: the line
  printed says that the message was sent. With nothing sent: may have been
  sent, with the message under it.
- **N64.** (34) `Ctrl+Q` and `y` posted together on the review: no execute,
  the TUI runs on, and the quit question is up. `d` after its pause quits
  (#544 - drafts).
- **N65.** (59) A subject, a name in To and a text, each holding an escape
  character, U+202E and U+009B, printed on quitting from "Not sent": each is
  shown as its escape, and none reaches the terminal.
- **N66.** (42) A `-32603` whose `data` has no `sent`, and `plan_unknown` with
  none: not sent. `data.sent` "yes": may have been sent, with neither `y` nor
  `p`.
- **N67.** (77) A `message_sent` whose `request` is not the execute's, and
  then mailctl ending: may have been sent.
- **N68.** (52) A result whose `copy.error` has `fields.met` `auth_failed`,
  with the password typed at a prompt: "Message sent", a due folder refresh
  sends nothing, and no screen reads again by itself. The same with `met`
  `connection_failed`.
- **N69.** (41) `auth_failed` with the password from a setting: it says to
  correct the setting, quit and start again, and that quitting prints the
  message. `connection_failed`: `c` opens the check, which says that it does
  not try the server that sends, and closing it returns to the outcome.
- **N70.** (27) With 12 in To: three rows and "and 9 more", Subject on screen
  at 80x24 without scrolling, and lower down all 12, each whole. The same for
  12 in Cc.
- **N71.** (48) The wait's seconds change. Past 60 it says that this can be
  normal, and that other sections' requests wait.
- **N72.** A filled form, Filters opened from the Go menu, then `1`: From, To,
  Cc, Subject, the text and the focus are as they were.
- **N73.** With `send` true the tip that names `c` comes round in Mail with
  the focus in the tree, in the list and in the message.
- **N74.** No "reply" and no "original" in anything the TUI writes on: the
  form with each hint, refusal and `Ctrl+S` refusal; the keep and quit
  questions; both password prompts; the stopped screen; the status line in
  Mail and in another section; and what quitting prints. A planted "reply" on
  each kind turns the check red.

### Added after the review of the build

- **N75.** With the form open, a delete told to have failed part way, and a
  mark refused: no popup. Quitting, from the form and from "Not sent", prints
  the delete's words first and never the mark's. The same words refused of
  both are printed once, as the delete's. mailctl stopping meanwhile and
  started again: the delete's popup opens as the form closes, the mark's does
  not. A delete that fails while a menu is open, then `Ctrl+Q`: printed.
- **N76.** `Ctrl+E` in To, Cc, Subject and "Another address..." opens the
  editor, and `End` still goes to the end of the line. On a reply too.
- **N77.** At 60 columns, with the form taller than the screen and the focus
  in Subject: the terminal made lower keeps Subject on screen. The same for
  "Reply to all" on a reply.
- **N78.** An outcome left while a popup has just come over the form, then
  `Ctrl+Q`: it quits without asking, and prints that the message was sent. The
  same for a reply.

### By hand

The note that #542's *Done when* asks for. Whoever ships the change runs it
and writes down what each step showed. An agent runs it in a real terminal
with the TUI started on the API with its test doubles, and leaves out only
what 4 says of the Sent folder and the recipient. With a real mailbox it is
the operator's to run, writing to an address of their own.

1. **Where to go.** Start the TUI. It opens on Mail. Press Tab until the
   folders have the focus.
2. **What to do.** Press `c`. Type your own address in To. Leave Subject
   empty. Tab to the text and write two lines. Press `Ctrl+S`. **Success:**
   the form was headed "New message", with your mailbox's address in From. The
   review is headed "Send this message?", shows To, "Nobody" in Cc, "None" in
   Subject with a `!` line under it, and both lines of text. The button reads
   "Send anyway y". No line speaks of a reply.
3. Press Escape. **Success:** the cursor is in Subject. Type "Test from
   mailctl", then `Ctrl+S`. The `!` is gone, and the button reads "Send
   message y".
4. Once the last line says that `y` sends, a second after the review opened,
   press `y`. **Success:** "Message sent", with "Kept in" and the folder's
   name. Enter goes back to Mail with the focus in the folders. The message is
   in that folder after `Ctrl+R`, once, and arrives once.
5. **What failure looks like.** Press `c`, type `nobody` in To and a word in
   the text, and press `Ctrl+S`. **Success:** no review. A line under To says
   which address can't be read, and the cursor is there. Press Escape: it asks
   "Keep this message?". Escape keeps everything, and `d` goes back to
   Mail.
6. Press `c`, fill in To and the text, and press `Ctrl+Q`. **Success:** it
   asks. `d` quits, and the terminal shows nothing of the message, as the
   question said.

It has failed if a message was sent that no `y` or `Y` asked for, if "Do not
send it again" stands under a copy that was kept, or if a step shows other
words than these.

## 9. Decisions

- **M-1. The form opens from what `initialize` gave, and asks nothing.** The
  list and the host's words are the same as the plan's `from_choices`. *Beat:*
  a start method like the reply's, which would add a wait and an API change
  for facts already in hand.
- **M-2. From holds the own address, the `send_as` addresses and "Another
  address..."**, since that is what the API lists and what it takes. *Beat:*
  adding addresses that messages were sent to: only a message's headers name
  them, and here there is no message.
- **M-3. A bad `send_as` is said before the form opens.** *Beat:* letting the
  plan refuse, which comes after the user has written everything.
- **M-4. `c` works while Mail is reading.** Mail reads the highlighted message
  after every move, so a key that waited for that would fail often and for no
  reason the user can see. *Beat:* dimming it as `r` is dimmed.
- **M-5. The focus starts in To**, the first thing that must be filled in.
  *Beat:* the text, as in a reply, whose recipients are filled in already.
- **M-6. An empty To dims `Ctrl+S`; an empty Subject does not.** The API
  refuses the first and takes the second. *Beat:* asking the API about an
  empty To, to hear what the form can see.
- **M-7. An empty Subject is a `!` on the review**, so the button says "Send
  anyway". It is unusual and easy to miss, and Escape mends it. `mailctl mail
  send` says it too. *Beat:* a line on the form, which would stand there from
  the start, before the user had come to the field; and a popup, one more
  question on the way to a review that is itself the question.
- **M-8. What may have gone is remembered by the form.** Text, To and Subject
  are the only things that make it the same message, and they go when the form
  closes. *Beat:* remembering it until the TUI ends, which would ask for `Y`
  over an unrelated message and teach the user to press it.
- **M-9. The caution names whom that try was to.** *Beat:* the reply's way,
  the To of the plan now on the review. A user told that a try may have gone
  can change To, and would then be told to ask the wrong person.
- **M-10. Quitting prints To, Cc and Subject too**, with the addresses from
  the last plan. *Beat:* the text alone, as for a reply, whose recipients and
  subject the original still holds; and the fields as they stand, which could
  put a mistyped password in the terminal.
- **M-11. Message to oneself is not pointed out.** The API does not tell, and
  the TUI does not work out addresses by itself. *Beat:* comparing To with
  From in the TUI, a second reader of addresses.
- **M-12. "Try", not "message", for an earlier attempt.** "An earlier message
  may have been sent" reads as some other mail. *Beat:* the reply's "An
  earlier reply", which has no such second sense.
- **M-13. The entry stands in the Message menu, with the replies.** Writing is
  one group, and a row is all the menu has room for. *Beat:* a menu of its own
  for one entry, and the Folder menu.
- **M-14. The `p` button is shortened, for the reply too.** It is one screen,
  and its third button is cut off at 60 columns. *Beat:* leaving it, since `f`
  and `c` are named in the words above: the button is the mouse's only way.
- **M-15. A failed mark's popup waits for the form to close.** It is about
  another message, and nothing is lost by hearing of it a little later.
  *Beat:* letting it open over the form, where it takes the keys being typed;
  and dimming `c` until the mark is done, which would make `c` fail at random
  after `U`.
- **M-16. What quitting prints opens with "may have been sent" wherever any
  try may have gone**, as the question before it does. *Beat:* the reply's
  way, "was not sent" and then a line that takes it back.
- **M-17. The earlier try's line names To alone, not Cc.** To is whom the
  message was for, and one answer settles it for everybody: a message goes to
  all of them or to none. *Beat:* both, twice the names in a line that must
  stay short.

## 10. Needs from the API

**Nothing blocks the build, and no change is assumed.** What the API cannot
do, and what the design does instead:

| # | The API cannot | Instead |
|---|---|---|
| A-1 | read `send_as` again while it runs | the popup of 7.2 says to start the TUI again |
| A-2 | say what the host documents of an address typed by hand, before a plan | the hint says that the review will tell, as the reply |
| A-3 | say that every recipient is the user's own | nothing is said (M-11) |
| A-4 | check the server that sends mail | the outcome says so beside the offer of the check, as the reply |
| A-5 | send to Bcc (#785) | no row; its place is in 4.1 |

## 11. Departures from the agreed design

| Agreed on #486 | Here | Why |
|---|---|---|
| 3.4.5: an address on another domain is dimmed | chosen, with a caution | the operator: never blocked |
| R28: "nothing is sent until `y`" | `Y` after a try that may have been sent | as the reply |
| R28: "once sending, the footer offers no stop" | one is offered until `message_sent` | as the reply: the API can stop it until then |
| R34: To is empty | it is, with a hint drawn in it | it says that commas separate |
| an address that can't be read is refused with what was typed | its place is given, in the TUI's words | mailctl never repeats what was typed, which may be a password |
| the review says that the recipient sees the own address too | that they "may still see" it | as the reply: nobody can say what a host does with it |
| R28: the review shows the first lines | it shows the whole text | as the reply: what goes is what is shown |
| nothing of the terminal after quitting | the recipients, the subject and the text are printed there | nothing else holds them (M-10) |

## 12. Questions only the operator can answer

None.

## 13. Where the build differs

Built as designed, but for these.

- **A refused key's line on the status line names its command too**, where it
  fits: "Ctrl+S Review...: nobody is in To.", and "y Send: it may have been
  sent already; Y sends anyway.". Every screen of the TUI words such a line
  that way, and drops the command's name where the whole would be too wide.
  The reason after the colon is as in 7.
- **Escape on the form asks first after any try**, even with every field
  emptied since: the form then holds the only word of whom that try was to.
- **A tab in To, Cc, Subject or "Another address..." is drawn as a blank**,
  not as a stand-in, as the review draws it. It is kept as typed.
- **N62 is tested by two routes.** mailctl answers one request at a time, so a
  mark that is held also holds the plan and a reply's start. With the review
  up, and on a reply, the test hands Mail the refusal itself. N75 does so for
  the delete too, since `c` waits for one.

[drafts]: drafts.md
