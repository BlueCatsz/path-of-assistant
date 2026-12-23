# Overlay checks without a real screen (Linux)

One command, about a minute:

```bash
cd backend && .venv/bin/python tests/overlay_desktop/check_overlay.py
```

It starts invisible KDE desktops, each with a copy of the app, the overlay and a stand-in for the game. Then it presses
keys and clicks like a player, and checks what happens: who has the keyboard, which copies are read, clicks through the
locked bar, the drawer, the settings, moving, two screens, and the app's Overlay button.

Your desktop, clipboard, game and app are not touched. The copy of the app has a made-up build (`build.xml`), none of
your chats, settings or keys, and cannot ask an AI or look up prices.

**Run it** after a change to `backend/overlay_linux.py`, `backend/app/overlay_linux_start.py` or the overlay's page. After
a change to the page, build it first (`NEXT_PUBLIC_API_URL="" npm run build` in `frontend/`).

**It needs** KDE Plasma 6 (`kwin`, `systemsettings`, `xdg-desktop-portal-kde`), `cmake`, a C++ compiler, `qt6-base`,
`kwayland`, `xorg-xwayland`, and what the overlay itself needs. These are the names on Arch Linux. It does not run on
GitHub: `pytest` there covers the parts without a window (`test_overlay_linux.py`, `test_overlay_linux_start.py`).

**It cannot check** the real game, gamescope, real screens and graphics drivers, or other desktops than KDE.

## When a check fails

Pictures and logs of the last run are in `~/.cache/poa-overlay-check/<part>/`. The clicks go to fixed places, so a new
layout of the page needs new numbers at the top of `check_overlay.py`.

To look around yourself, keep one part's desktop open:

```bash
.venv/bin/python tests/overlay_desktop/check_overlay.py --part drawer --keep
/usr/bin/python3 tests/overlay_desktop/desktop.py ~/.cache/poa-overlay-check/drawer stop
```

`app_copy.py` starts only the copy of the app, also with another build (`--build`).
