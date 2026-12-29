---
name: run-on-the-desktop
description: Run work on Camille's desktop over Tailscale — the three things that break because its SSH shell is wsl.exe, and how to verify a detached job actually started
---

The MacBook has no CUDA. The desktop has an **RTX 4070 Ti SUPER, 16 GB**,
so anything wanting a GPU — a torch model, a 14B, a fine-tune — goes there.
It is on Tailscale and `~/.ssh/config` already has the alias `desktop`.

**Three things break, all for one reason**, and this has been rediscovered
from scratch at least four times in one session. The reason: the host's
SSH default shell is **`wsl.exe`**, and OpenSSH runs a remote command as
`<shell> -c "…"`. `wsl.exe` has no `-c`, so anything that relies on it
fails.

## 1. A remote command fails — drive the shell over stdin

```
ssh desktop 'uname -a'
    Invalid command line argument: -c
```

Send the commands as **input** instead. With no command, sshd starts the
shell interactively and it reads stdin:

```bash
printf 'uname -a\npython3 --version\nexit\n' | ssh -T desktop
```

Add `-o BatchMode=yes -o ConnectTimeout=10` so a prompt cannot hang the
session, and pipe through `tr -d '\0'` — the replies come back with nulls
interleaved.

## 2. `scp` fails — send files in a heredoc

```
scp file desktop:dir/
    scp: Received message too long
    scp: Ensure the remote shell produces no output …
```

Same cause. Use a quoted heredoc through the stdin shell, which also
creates directories in the same pass:

```bash
{ echo 'mkdir -p ~/work'
  echo 'cat > ~/work/thing.py <<"ENDOFFILE"'
  cat thing.py
  echo 'ENDOFFILE'
  echo 'wc -c ~/work/thing.py'      # read the size back, see §4
  echo exit
} | ssh -T desktop
```

**Quote the delimiter** (`<<"ENDOFFILE"`), or the remote shell expands
`$`, backticks and backslashes in the file.

## 3. A backgrounded job dies — hold the session open from THIS side

`nohup … &` is not enough. Nor is `setsid`. Three launches died this way,
each reporting nothing.

* `nohup … &` dies when the piped shell reaches EOF and takes its children.
* **`setsid` also dies**, because the problem is one layer up: **WSL2 tears
  the distro down when the last session closes.** Detaching from the shell
  does not help if the whole Linux instance is going away. One launch got
  as far as downloading two dozen CUDA wheels and was then killed
  mid-download, with no error in the log.

`remote.py` holds a connection for the job it launches (#2509). For anything
else, **keep the SSH pipe open and background it locally** instead. The
remote job runs in the foreground of a session that stays up:

```bash
cat > job.sh <<'EOF'
cd ~/work
<the long command>
echo "EXIT=$?"
exit
EOF
nohup ssh -T -o BatchMode=yes -o ServerAliveInterval=30 desktop \
      < job.sh > job.log 2>&1 &
```

`ServerAliveInterval` stops an idle pipe being dropped, and `EXIT=$?` is
the only way to tell "finished" from "killed" — see §4.

## 4. Verify it started. Do not assume

**This is the rule the other three exist to serve.** A dead launch is
silent — no error, no output, and the job simply is not there. The tells:

* `pgrep -af` shows the process, or it never ran;
* the log file **exists and is non-empty**. A 0-byte log is the signature
  of a launch that died at EOF, and an *absent* log means the command
  never executed at all.

Check both before waiting on anything. A long download looks identical to
a job that died thirty seconds in.

## What is on the machine

```bash
printf 'python3 --version\ncommand -v uv\nnvidia-smi --query-gpu=name,memory.total --format=csv,noheader\nexit\n' | ssh -T desktop | tr -d '\0'
```

WSL2 Linux, `uv` already installed under `~/.local/bin`. Prefer
`uv run --with <pkg>` so nothing is installed into a project — the same
treatment `data/` work gets here, and reversible.

**`llm.py`'s `http://desktop.tailnet.ts.net:11434` is a placeholder**, not
the host. The real one is in `~/.ssh/config`; ask `tailscale status` for
what is actually up, because the desktop is sometimes offline.

## Pin the same versions on both sides

A local-versus-desktop comparison is only a comparison if the stack
matches. Resolve the environment once and pass the same pins to both — a
fresh resolve on each machine can pick different versions and quietly
measure two different things.
