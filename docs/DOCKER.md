# In Docker

mailctl is published as one image, `ghcr.io/harleypig/mailctl`, which you
run instead of installing. It carries all three ways to use mailctl: the
command line, the API, and the terminal UI. Pull it, and check that it
runs:

```bash
docker pull ghcr.io/harleypig/mailctl
docker run --rm --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" ghcr.io/harleypig/mailctl --version
```

- **Docker pulls the build for your machine.** The image is published for
  `linux/amd64` and `linux/arm64`.
- **The tag picks the release.** Each release is tagged three ways: its
  version, such as `1.1.0`; its minor line, such as `1.1`, which moves to
  each fix; and `latest`, which moves to the highest release, so a fix to
  an older line leaves it alone. What each tag means is part of the [v1
  promise][promise]. With no tag, as in the commands on this page, Docker
  takes `latest`. A script that should run the same image every time names
  the version: `ghcr.io/harleypig/mailctl:1.1.0`.
- **`docker pull` again to update.** Docker keeps the image it pulled and
  never checks for a newer one by itself.

A run that talks to the server needs two things from the host: your config
directory, and your password in a file. This is the one pattern to use:

```bash
docker run --rm \
  --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" \
  -v "$HOME/.config/mailctl:/config/mailctl" \
  -v "$HOME/.config/mailctl/password:/run/secrets/mailctl-password:ro" \
  -e MAILCTL_PASSWORD_FILE=/run/secrets/mailctl-password \
  ghcr.io/harleypig/mailctl server test
```

- **The config directory is a mount, and the image refuses to run without
  it.** It holds `config.toml`, the baselines, and the backup mailctl writes
  before every change to a filter set. A backup written inside the
  container is gone when the container is, so any command other than
  `--help`, `--version`, and `help` stops with exit 2 unless
  `/config/mailctl` is a mount; a help word after `--` does not count. That
  holds for `api` and `tui` too (below), where only `--help` or `-h` given
  alone, and `--version` alone for `api`, run without it. A backup anywhere
  outside that mount is refused too, whatever set it: `--backup-dir`,
  `MAILCTL_BACKUP_DIR` in an env file or the environment, `backup_dir` in
  `config.toml`, or `filterset backup --output`. That refusal is mailctl's
  own, through `MAILCTL_BACKUP_ROOT`, which the image sets to
  `/config/mailctl` and a `docker run -e` cannot change. The path is
  resolved first, so `..` or a symlink inside the mount cannot lead out of
  it.
- **Make the directory and the file before the first run.** Docker turns
  a missing one into an empty directory owned by root, and the run fails
  on it.
- **`--user "$(id -u):$(id -g)"` is what makes the password file readable.**
  The file's mode survives the mount, so a `0600` file is still `0600`
  inside and passes mailctl's mode check. What breaks without `--user` is
  ownership: the file belongs to your uid, the image's default user has a
  different one, and it cannot read the file at all. The image also refuses
  to run as root, which would let a backup land anywhere.
- **`--security-opt no-new-privileges` stops anything in the container
  gaining privileges**, such as through a setuid program like `su`; mailctl
  never needs to, so it costs nothing on top of running as your own user.
- **Use the password file, not a command or the prompt.** `--password-cmd`
  runs its command inside the container, where your password manager does
  not exist. The interactive prompt has no terminal under a plain
  `docker run`; `docker run -it` gives it one, which is fine by hand and
  useless from cron. `MAILCTL_PASSWORD_FILE` outranks a `password_file` or
  `password_cmd` in `config.toml`, so one `config.toml` serves both
  mailctl installed from a copy of the repository and the image.
- **If mailctl refuses the password file, fix the file on your host.** The
  refusal names the path inside the container and says
  `chmod 600 /run/secrets/mailctl-password`, but that file is mounted
  read-only. Run `chmod 600 ~/.config/mailctl/password` on the host instead.
- **On WSL or Docker Desktop, keep the password file on the Linux
  filesystem.** A file on a Windows drive (`/mnt/c/...`, or a Windows path
  shared into Docker Desktop) shows mode `0777` whatever you set, and
  mailctl refuses it. That refusal is deliberate and has no exception: put
  the file under your Linux home and `chmod 600` it there.

**The first word picks what runs**: `tui` runs the terminal UI, `api` runs
the API, and anything else goes to the command line, as above. Neither word
is a mailctl command. Each takes the same mounts and settings, and every
refusal above holds for each.

```bash
docker run --rm -it \
  --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" \
  -v "$HOME/.config/mailctl:/config/mailctl" \
  -v "$HOME/.config/mailctl/password:/run/secrets/mailctl-password:ro" \
  -e MAILCTL_PASSWORD_FILE=/run/secrets/mailctl-password \
  ghcr.io/harleypig/mailctl tui
```

- **The terminal UI needs both `-i` and `-t`.** Without `-t` the image
  refuses it, exit 2. With `-t` alone it opens but takes no keys, so it
  cannot even be quit; the image cannot tell, so give both. It starts the
  API inside the same container and works through it, so it reaches the
  server exactly as the command line does, and its `--api` option is
  refused. Without a password file it asks for the password in a masked
  field. `q` quits.
- **Save the TUI's settings to keep them.** Choose "Save settings to file"
  in the View menu, and the theme and the rest go to
  `/config/mailctl/tui.toml`, in the directory you mounted. What you change
  and do not save lasts until you quit: the file the TUI otherwise remembers
  it in cannot be written in the image.
- **The API is for a program outside the container.** Run the same command
  with `-i` in place of `-it` and `api` in place of `tui`; the API reads
  one JSON-RPC message per line on stdin and answers on stdout until
  `shutdown` or the end of its input.

**To uninstall, remove the image**, and every version tag of it you
pulled; `docker image ls ghcr.io/harleypig/mailctl` lists them. Every
`docker run` above uses `--rm` and mounts only directories from your host,
so no container or volume is left behind:

```bash
docker image rm ghcr.io/harleypig/mailctl
```

Your config directory, backups, and password file were on the host all
along, so they stay; the README's [Uninstalling][uninstall] says what they
hold and how to remove them.

## Building it yourself

A copy of the repository is the way to develop and test. The
`Dockerfile` at its top builds the same image a release publishes, for
your machine alone:

```bash
make image                          # or: docker build -t mailctl:dev .
docker run --rm --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" mailctl:dev --version
```

`make image` tags it `mailctl:dev`; `make image IMAGE=NAME` names it
otherwise. Use that name in place of `ghcr.io/harleypig/mailctl` in any
command on this page. `docker image rm mailctl:dev` removes it. Docker also
keeps the build cache: `docker builder prune` clears it, but for every
image you have built, not only this one.

[promise]: ../RELEASING.md#what-v1-promises
[uninstall]: ../README.md#uninstalling
