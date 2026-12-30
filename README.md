# mailctl

[![Tests][badge-ci]][ci]
[![License: MIT][badge-license]](#license)
[![Version][badge-version]][tags]
[![Python][badge-python]][pyproject]

mailctl manages the filters and the mail on one mailbox:

- **Filters that reach old mail too.** Merge a filter into the account's
  active filter set without disturbing the filters already there, and apply
  the same criteria to the mail already delivered, by hand or from cron or
  a systemd timer.
- **Mail and folders.** Find, count, read, and mark messages, build a
  filter from a message you already have, and manage the folders mail is
  filed into.
- **MXroute today, other providers later.** It works with an MXroute
  mailbox now. Support for other mail providers can be added, and the
  commands you use stay the same.
- **The command line, and more.** Everything is a `mailctl` command, so it
  can be scripted. There is also a terminal UI, and an API other programs,
  such as a desktop or web app, can be built on.

## Why this exists

A server-side filter only ever sees **new** mail. Write a filter in webmail
and every message already in the mailbox stays exactly where it was. mailctl
does both halves, as two commands that take the same criteria: `filter add`
saves the filter, and `filter apply` acts on the mail already there.

It exists for a second reason too: webmail's filter and search screens are
too restricted, and mailctl is meant to replace them, not work within them.
Filters you made in webmail are kept when mailctl changes the filter set.

## Sending mail

`mailctl mail send` sends a new message, and `mailctl mail reply` answers
one you have, from the mailbox's own address or from the address the message
was sent to, such as an alias. The API and the terminal UI can do both.
`mailctl mail draft` saves a message to finish later, in the drafts folder
your other mail programs use, and sends or discards one; the API can too, and
the terminal UI is to follow. Adding a signature is planned. Forwarding a
message you are reading, attaching a file to a message you send, an address
book, and saving or opening an attachment come later; today an attachment is
named, never saved or opened.
[#499][i499] tracks this.

Forwarding one message is not the server forwarding all mail for an
address somewhere else. MXroute's own forwarders do that, and mailctl
leaves it to them ([docs/MXROUTE.md][mxroute]).

## Installation

You need Docker, and a mail account on MXroute. mailctl is published as
one image, `ghcr.io/harleypig/mailctl`, for `linux/amd64` and
`linux/arm64`. It holds all three ways to use mailctl: the command line,
the terminal UI, and the API.

```bash
docker pull ghcr.io/harleypig/mailctl
docker run --rm ghcr.io/harleypig/mailctl --version  # prints the version
```

With no tag, Docker takes `latest`. Each release is also tagged with its
version, such as `1.2.1`, and its minor line, such as `1.2`. To stay on a
release or a minor line, name its tag after the image name, as in
`ghcr.io/harleypig/mailctl:1.2`, both in the commands above and in the
function below.

To type `mailctl` rather than the whole `docker run`, add this function to
your shell's startup file, such as `~/.bashrc`:

```bash
mailctl() {
  docker run --rm -it \
    --security-opt no-new-privileges \
    --user "$(id -u):$(id -g)" \
    -v "$HOME/.config/mailctl:/config/mailctl" \
    -v "$HOME/.config/mailctl/password:/run/secrets/mailctl-password:ro" \
    -e MAILCTL_PASSWORD_FILE=/run/secrets/mailctl-password \
    ghcr.io/harleypig/mailctl "$@"
}
```

It hands the container your config directory and your password file, both
made in *Configuration* below. Make them before the first run: Docker
turns a missing one into an empty directory owned by root. `-it` is for
use at a terminal; [docs/DOCKER.md][docker] says what each option does,
and how to run the image from a script.

Then:

- **The command line:** `mailctl` and a command, as in *Quick start*.
- **The terminal UI:** `mailctl tui`, and `q` quits. [docs/TUI.md][tui]
  is its guide, and `?` lists the keys of the screen you are on.
- **The API, for a program:** the same `docker run` with `-i` in place of
  `-it`, and `api` after the image name. [docs/API.md][api] is the
  protocol.

Installing from a copy of this repository, with `pipx` or `uv`, is under
[Contributing](#contributing).

### Uninstalling

Remove the image, and every version tag of it you pulled;
`docker image ls ghcr.io/harleypig/mailctl` lists them:

```bash
docker image rm ghcr.io/harleypig/mailctl
```

Then delete the `mailctl` function from your shell's startup file. Every
run used `--rm`, so no container is left behind.

That removes mailctl and nothing else. Your config directory stays:
`~/.config/mailctl/`, the one the function mounts. It holds
`config.toml`, your saved baselines, and, in `backups/`, the backups
mailctl writes before every change to a filter set. A backup may be the
only copy of a filter set you once had, so keep the directory unless you
are sure you no longer need it. A password file or env file you made
stays too, and so does a backup directory you set elsewhere with
`backup_dir` or `MAILCTL_BACKUP_DIR`.

To remove the config directory anyway, and everything in it:

```bash
rm -r ~/.config/mailctl
```

An install from a copy of this repository, under
[Contributing](#contributing), runs on your own machine instead, so its
config directory is `$XDG_CONFIG_HOME/mailctl/` where `XDG_CONFIG_HOME`
is set, and `~/.config/mailctl/` where it is not.

## Configuration

mailctl reads its settings from `~/.config/mailctl/`, the directory the
function above mounts. Make it, and an empty password file in it that only
you can read:

```bash
mkdir -p ~/.config/mailctl
install -m 600 /dev/null ~/.config/mailctl/password
```

Open the password file in an editor and write your password into it and
nothing else. Written in an editor, it never sits in your shell's
history. mailctl refuses a password file anyone else can read, so leave
its mode at 600.

Then create `~/.config/mailctl/config.toml` with your server and your full
email address:

```toml
host = "mail.example-server.mxrouteXX.com"   # your MXroute server
user = "you@yourdomain.com"                  # the full address
```

Your server's name is the same as your domain's primary MX record, and
MXroute's panel shows it on the Email Clients page.

The password itself is never written in `config.toml`. Installed from a
copy of the repository rather than run from the image, mailctl can also
run a command that prints the password, or ask for it each time. Every
other setting is in [docs/CONFIGURATION.md][configuration].

## Quick start

First check that mailctl can reach your account. This shows each setting
and where it came from, then connects; it changes nothing:

```bash
mailctl config test
```

These only read your mail and filters; nothing changes:

```bash
mailctl folder list                      # your folders
mailctl mail search --limit 10           # the ten newest messages in INBOX
mailctl mail senders --since 2026-10-01  # who sent you the most since then
mailctl filter list                      # the filters you already have
```

`mail senders` counts at most 5000 messages, so `--since` keeps it to
recent mail; pick your own date.

### When you want to change something

Before your first change to a mailbox you care about,
[docs/VERIFYING.md][verify] takes you from commands that touch nothing to
ones that move mail.

A filter is three steps: look first, save it, then apply it to the mail
already there:

```bash
# Show what would change, without changing it. --create-folder makes
# Lists/News if you do not have it yet.
mailctl filter add --from newsletter@example.com --move-to Lists/News \
    --create-folder --dry-run

# Save the filter. It acts on new mail only.
mailctl filter add --from newsletter@example.com --move-to Lists/News \
    --create-folder

# Move the matching mail already delivered. It shows the messages and asks
# before moving any.
mailctl filter apply --from newsletter@example.com --move-to Lists/News
```

Every command, by task, is in [docs/USAGE.md][usage].

## Documentation

[docs/README.md][docs] is the index: configuration, usage, safety, output
for scripts, the API, the terminal UI, Docker, MXroute specifics, known
limits, and the error codes.

## Contributing

Work happens in a copy of this repository, and needs Python 3.11 or
newer. Make the copy:

```bash
git clone https://github.com/harleypig/mailctl.git
cd mailctl
```

To install mailctl from it rather than run the image:

```bash
pipx install .        # or, with uv: uv tool install .
mailctl --version     # prints the version if the install worked
```

The terminal UI installs from the same copy; [docs/TUI.md][tui] says how.
Remove an install with the tool that made it, from any directory:
`pipx uninstall mailctl`, or `uv tool uninstall mailctl`. That removes the
`mailctl` and `mailctl-api` commands; what stays behind is as
[Uninstalling](#uninstalling) says.

Then develop inside a `.venv` at the copy's root that `make install`
creates with `uv`:

```bash
make install    # mailctl and the TUI, with their dev tools, into .venv
make test       # the offline test suite
make testtui    # the terminal UI's type-check and tests
make teste2e ROUTE=pipx  # installed by pipx, uv, or docker, then run
```

`make` alone formats, lints, type-checks, and tests. Changes land through a
pull request against `master`, which needs the `Lint` and `Test` checks
to pass; [docs/CI.md][ci-doc] says what runs on it, and
[RELEASING.md][releasing] covers tags and what v1 promises.

## License

MIT. The full text is in [LICENSE](LICENSE).

## Acknowledgements

mailctl is built on [sievelib][sievelib] for ManageSieve and Sieve, and
[IMAPClient][imapclient] for IMAP; the terminal UI on [Textual][textual].

[badge-ci]: https://github.com/harleypig/mailctl/actions/workflows/test.yml/badge.svg
[badge-license]: https://img.shields.io/badge/license-MIT-blue.svg
[badge-python]: https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2Fharleypig%2Fmailctl%2Fmaster%2Fpyproject.toml
[badge-version]: https://img.shields.io/github/v/tag/harleypig/mailctl?label=version
[ci]: https://github.com/harleypig/mailctl/actions/workflows/test.yml
[ci-doc]: docs/CI.md
[api]: docs/API.md
[configuration]: docs/CONFIGURATION.md
[docker]: docs/DOCKER.md
[docs]: docs/README.md
[i499]: https://github.com/harleypig/mailctl/issues/499
[imapclient]: https://github.com/mjs/imapclient
[mxroute]: docs/MXROUTE.md
[pyproject]: pyproject.toml
[releasing]: RELEASING.md
[sievelib]: https://github.com/tonioo/sievelib
[tags]: https://github.com/harleypig/mailctl/tags
[textual]: https://github.com/Textualize/textual
[tui]: docs/TUI.md
[usage]: docs/USAGE.md
[verify]: docs/VERIFYING.md
