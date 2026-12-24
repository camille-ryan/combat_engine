# The restart bar (#2025)

**The server counts, and restarts itself.** `scripts/restart.py --why "..."` asks it. It replaces its own process (`os.execv`), so it keeps its port, folder and settings, and picks up new code. The command only waits and says what happened.

**Who is there.** Every page asks `GET /api/restart` every 2 seconds. No page heard from lately: no wait. A browser slows a hidden tab to one call a minute, so "lately" is 75 seconds, and a page that closes says so.

**It checks the new code first.** If it does not import, nobody is asked and nothing stops.

**Coming back.**
- A new start has a new id. A page that sees one loads itself again. Files are sent with `no-cache`, so they are the new ones.
- A story was only in memory: any restart lost the adventure. It is now kept in `saves/open/` before and after each scene and at each question at the inn. In the middle of a scene, that scene starts over.
- A fight is only in memory too, and stays so. The same fight starts over, and the bar says so first.
- The hero page keeps its picks.

**Only this machine.** The caller must be this machine, the address asked for must be this machine, and the call needs a header another web page cannot send.
