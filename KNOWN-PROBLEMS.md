# Known problems and their usual fixes

Still stuck? Open **Settings** in the app, press **Show report** at the bottom, copy it, and add it to a
[bug report](https://github.com/ariftahab/path-of-assistant/issues/new/choose). It holds versions, your desktop, what
the app found and the last errors. It holds no chats, keys, names, builds or folder paths.

## The app does not start

- Read the last lines of `backend/data/server.log` (Linux and macOS).
- Get the report without the app. In the `backend` folder: `.venv/bin/python -m app.system_report`, on Windows
  `.venv\Scripts\python -m app.system_report`.

## No DPS, or "Path of Building 2: not found" in the report

- Install Path of Building 2 and start it once. If it is in an unusual folder, set that folder as `POB2_INSTALL_DIR` in
  `backend/.env` and restart the app.
- **LuaJIT not found** (Linux, macOS): install it. Arch: `luajit`, Debian and Ubuntu: `libluajit-5.1-2`, Fedora: `luajit`,
  macOS: `brew install luajit`.
- **Paused after errors:** Path of Building failed several times in a row. The app tries again after 10 minutes, or at once
  after a restart of the app.

## Zone and level are missing ("Game log: not found")

Set the path of `Client.txt` in **Settings → Game log**. With Steam it is in the game's folder under
`steamapps/common/Path of Exile 2/logs/`.

## The chat does not answer

- **AI program ... (not found):** install the chosen program, or choose another one in **Settings → AI CLI**.
- It is found, but every question fails: run it once in a terminal and sign in there.
- Its quota is used up: choose a fallback in **Settings → Fallback CLI**.

## The taskbar on Linux shows the browser's name and icon

- Run the installer again (`installer/setup.sh`): it writes the menu entry for the browser that opens the app.
- **Chromium on KDE:** still the same if Chromium's own menu entry has the line `StartupWMClass=chromium`, because KDE
  then gives it every Chromium window. Copy `/usr/share/applications/chromium.desktop` to
  `~/.local/share/applications/` and delete that line in the copy. Normal Chromium windows keep their icon.

## The overlay on Linux

| What you see | Fix |
|---|---|
| "Not installed: ..." or "The overlay needs system packages ..." | Install the packages the message names. |
| "This desktop cannot show the overlay" | It needs a Wayland session with layer-shell. KDE Plasma 6 is tested. GNOME and X11 sessions cannot show it; use `http://127.0.0.1:8765/overlay` in a browser there. |
| The key does nothing | It only works while the game or the overlay is in front. The desktop asks once to approve it: open **Settings → Drawer key** in the app and approve or change it there. |
| The bar is on the wrong screen | It moves to the game's screen as soon as the game is in front. Without the game it opens on the screen with the app: click **Quit overlay**, move the app there and open it again. |
| The bar does not react | Click the lit **Quit overlay** button in the app. It also ends an overlay that hangs. |
| Key, copied items and automatic hiding do nothing while the game runs inside gamescope | The overlay does not recognise the game there. Start the game without gamescope. |
| Clicks go through the bar | It is locked. The drawer key unlocks it. |
| Anything else | The overlay's own messages are in `backend/data/overlay.log`. |
