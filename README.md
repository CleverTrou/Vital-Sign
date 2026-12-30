<!-- markdownlint-disable-next-line MD033 MD041 -->
<img src="assets/icon/vitalsign-256.png" width="96" height="96" alt="Vital Sign icon: a heart inside a green ring">

# Vital Sign

Live heart rate + SpO2 overlay for OBS, read directly from your own devices:
Viatom/Wellue rings and fingertip oximeters, any standard Bluetooth
heart-rate strap or pulse oximeter, and smartwatches. No cloud service, no
account, no Pulsoid.

```text
ring / oximeter / strap --BLE------\
                                    bridge.py --WebSocket--> overlay.html (OBS Browser Source)
watch (HDS app) -------your Wi-Fi-/
```

> This is a hobby project for putting vitals on a stream overlay, not a
> medical device or diagnostic tool. The devices it reads are
> consumer-grade, not clinical-grade -- don't use readings from this to
> make health decisions.

![Overlay showing heart rate, SpO2, and a 5-minute BPM trend graph](docs/preview.png)

*Mockup with simulated readings, shown against a dark background for
contrast — `overlay.html`'s actual background is fully transparent, so in
OBS only the panel itself is visible over your stream/game.*

## Supported devices

| Device | `--source` | Shows | Status |
| --- | --- | --- | --- |
| Checkme O2 Max | `viatom` | HR + SpO2 | **Verified** on real hardware |
| O2Ring, Checkme O2, KidsO2, SleepU and other original-protocol Viatom/Wellue rings | `viatom` | HR + SpO2 | Same protocol as the O2 Max (per [`viatom-ble`](https://github.com/ecostech/viatom-ble)); untested here |
| O2Ring S, SleepHQ O2 Pro and other second-generation ("OxyII") Viatom rings | `oxyii` | HR + SpO2 | Built from published protocol notes and tested against simulated replies; untested on a real ring. Falls back to heart rate only if the ring ignores the live-data request |
| Viatom PC-60FW fingertip oximeter and OEM twins (OxySmart, ...) | `pc60` | HR + SpO2 | Decoder tested against frames captured from a real PC-60FW; untested on a device here |
| Pulse oximeters with the standard Bluetooth PLX service | `plx` | HR + SpO2 | Built from the Bluetooth spec; untested |
| Heart-rate straps and watches with the standard Bluetooth heart-rate service (Polar, Garmin HRM, Wahoo, Coospo, watches in "broadcast HR" mode...) | `hrs` | HR | Connection verified against the O2 Max's own heart-rate service |
| Smartwatches that broadcast heart rate over Bluetooth: Garmin (built in), Wear OS and others through a broadcast app, Apple Watch through an iPhone relay app (see [Smartwatches](#smartwatches)) | `hrs` | HR | Same code path as any heart-rate strap; the apps themselves untested here |
| Apple Watch, or Wear OS where the app supports the watch, via the Health Data Server app | `hds` | HR | Tested with simulated requests in the format HDS's own receiver accepts; untested with the real app |
| None (simulated readings) | `demo` | HR + SpO2 | For laying out the overlay without hardware |

Every Viatom ring also offers the standard heart-rate service, so `hrs`
works with them too (heart rate only). If you try a device that isn't
listed and it works, or a listed one that doesn't, an issue with what you
saw is genuinely useful -- this table only claims what has been confirmed.

Not sure what you have? `bridge.py --list-devices` scans and prints the
exact `--source` value for every supported device in range.

## Platform support

- **macOS** — **Verified** against a real Checkme O2 Max.
- **Windows 10/11** — Implemented (auto-discovery, `.ps1` start/stop scripts)
  but **not yet run against real hardware** — see the platform-specific notes
  throughout this README and the comments in `start_bridge.ps1`/`stop_bridge.ps1`.
- **Linux** — Untested, but Bleak (the Bluetooth library underneath) is well
  supported there, and `viatom-ble`'s primary development target is a
  Raspberry Pi — just use the `.sh` scripts and adjust the
  Bluetooth-permission step below.

If you test on Windows or Linux, opening an issue (or a PR) with what did or
didn't work is genuinely useful — this list reflects what's been confirmed,
not just what should theoretically work.

## Combining sources (fallbacks)

`--source` can be given more than once. Sources are used in the order you
list them, and **each number comes from the first source that has a live
value for it**. So:

```bash
python3 bridge.py --source viatom --source hds
```

shows heart rate and SpO2 from the ring while it's on your finger. If you
take it off, or it runs flat, the overlay switches to the watch's heart
rate within a couple of seconds, shows `--` for SpO2, and after 30 seconds
narrows to heart rate alone. It switches back as soon as the ring has a
reading again. "Live" means a reading within the
last 15 seconds (`--fresh-seconds`).

## Smartwatches

Watches supply heart rate only: neither route below carries SpO2, which
watches measure in occasional spot checks or during sleep rather than as a
live stream. There are two ways to get a watch's heart rate to the bridge,
neither involving Pulsoid.

1. **Bluetooth heart-rate broadcast** -- `--source hrs`. The most widely
   compatible route, and the same code path as a chest strap: anything that
   presents the standard Bluetooth heart-rate service works.
   - **Garmin** watches have it built in (*Broadcast Heart Rate*).
   - **Wear OS, Galaxy** and other watches need a heart-rate broadcast app
     from their app store.
   - **Apple Watch** can't broadcast on its own, so an iPhone relay app
     (ECHO, HeartCast, HR Broadcast...) poses as the heart-rate sensor,
     fed by the watch.

   These are third-party features and apps that this project hasn't tested
   individually. With ECHO for Apple Watch, for example:
   1. Install ECHO on the iPhone (its watch app installs alongside).
   2. Start a workout in ECHO so it begins broadcasting, and keep ECHO open
      on the iPhone the first time: iOS limits what a backgrounded app can
      advertise, so the Mac may not see it otherwise.
   3. Scan for devices (the control app's *Scan for devices…*, or
      `bridge.py --list-devices`). The iPhone appears as an `hrs` device;
      add it, or use the printed `--source hrs:<ADDRESS>`.
   4. Start the bridge. The Mac connects over Bluetooth, so the iPhone has
      to stay within Bluetooth range of it.

   ECHO's free tier stops each workout at 20 minutes; Echo Pro removes that.
   ECHO ends its broadcast if another workout app starts on the watch.
2. **Health Data Server (HDS) app** -- `--source hds`. The watch sends each
   reading straight to your computer over Wi-Fi, so it doesn't have to be in
   Bluetooth range. In the watch app, set the server to
   `http://<this computer's IP>:3476` -- LAN or Tailscale IP, *with* the
   `http://` -- then press start. (The control app shows the exact address
   to use.) This is the same thing the app's own desktop receiver
   ([hds_desktop](https://github.com/Rexios80/hds_desktop)) does;
   `bridge.py` replaces it. HDS is a paid app for **Apple Watch** and
   **Wear OS**, with a caveat for Wear OS: the HDS project says its Wear OS
   app works on Wear OS 2 and sends heart rate only, and most current Wear
   OS watches (Pixel Watch, Galaxy Watch4 and later) run Wear OS 3 or newer
   -- so check that it supports yours, or use option 1. Not yet confirmed
   with the real app on either platform: on one Apple Watch it crashed on
   start with "Bad URL" when given an address without `http://`.

HDS sends over the network, so `bridge.py` has to accept incoming
connections for it -- see [Security & privacy](#security--privacy) for what
that listener does and doesn't accept. On macOS, allow incoming
connections for Python if the firewall asks.

## Control app

![The Vital Sign control window: status and Start/Stop at the top, the live readings with the connection status beside them, the source list, the overlay styles with switches for heart rate, SpO2, zone and graph, the overlay's path with a Copy path button, and a collapsed log](docs/control-window.png)

A small window for starting and stopping the bridge, watching the live
numbers, and choosing sources and the overlay's look without editing files.
From the top:

- **Header:** the bridge's status, Restart, and one Start/Stop button.
- **Readout:** the live readings -- heart rate, SpO2 with its severity color
  and marker, the heart-rate zone, and the 5-minute trend -- whichever of
  them are switched on. It's laid out like the Classic style whatever style
  OBS shows. Beside it: the connection status and which
  source each number comes from. It dims when readings stop, like the
  overlay.
- **Sources:** top is preferred, the rest are fallbacks. Scan for Bluetooth
  devices, add a watch (HDS app) or demo readings from **Add**, reorder with
  ↑/↓, remove. With HDS listed, the exact address to give the watch app is
  shown underneath.
- **Overlay style:** pick one of the five styles, what to show, and your
  maximum heart rate for the zones (see [Styles and zones](#styles-and-zones)).
  Changes show in OBS right away.
- **OBS overlay:** the full path to `overlay.html`, with **Copy path**, for
  the Local file box of an OBS Browser Source (see "Add the overlay to OBS"
  below).
- **Recent log:** the latest line; click it to expand the last few.

To open it:

- **macOS:** open `Vital Sign.app` in this folder.
- **Windows:** double-click `Vital Sign.cmd`, or run
  `powershell.exe -ExecutionPolicy Bypass -File create_shortcut.ps1` once
  for "Vital Sign" shortcuts (here and on the Desktop) that carry the app
  icon. (Unverified on real Windows so far, like the rest of the Windows
  support.)
- **Any platform:** `.venv/bin/python3 gui.py`.

On macOS, double-clicking `VitalSignBridge.app` also opens this window, after
starting the bridge if it isn't running (the window opens even if that start
fails, so you can see why), so either icon gets you here. Opening the
app again while the window is up, or from the Dock, brings it forward.
OBS's start action reaches `VitalSignBridge.app` through `open -a`, which
macOS reports differently from a double-click, so that stays headless and
never pops a window over your stream.

It's a front end to the same pieces OBS automation uses: source changes are
written to `config.sh`/`config.ps1`, and Start/Stop run
`start_bridge`/`stop_bridge`, so the app and Advanced Scene Switcher always
agree. The overlay's look is written to `overlay.json`. Closing the window leaves the bridge running -- a stream shouldn't
lose its overlay because a settings window closed. Use Stop for that.

On macOS, Bluetooth permission is asked for "Vital Sign" the first time a
scan or the bridge runs from the app, for the same reason
`VitalSignBridge.app` exists (see [Automatic startup](#automatic-startup)).

Accessibility caveat: the window is built with Tk, whose current version
doesn't expose its controls to VoiceOver or other assistive tech. Everything
it does is also available from the command line and the config files.

To retake the screenshot above after changing the window, run
`.venv/bin/python tools/screenshot_control_window.py` on a Mac.
It opens the window with demo readings and placeholder values in place of
your IP address and folder, starts nothing, and leaves your config alone.

## Styles and zones

![The five overlay styles: Classic, Minimal, Rings, Monitor and Bar, each showing 128 bpm in zone 2, 98% SpO2 and a graph](docs/styles.png)

Choose a style and what it shows in the control app. The overlay in OBS
changes at once, with nothing to refresh or restart.

- **Classic:** the panel shown at the top of this page.
- **Minimal:** no panel; outlined text straight over your scene.
- **Bar:** everything on one line, for the top or bottom edge. A wide, low
  Browser Source such as 800x60 suits it best.
- **Rings:** a dial each for heart rate (filling toward your maximum) and SpO2.
- **Monitor:** a bedside monitor. **Its trace is decoration, not an ECG:**
  these devices only report a heart rate, so the overlay draws one made-up
  beat at that rate. With reduced motion turned on in the system settings,
  it shows the ordinary graph instead.

Heart rate, SpO2, the zone and the graph can each be switched off, as long as
one stays on. The zone starts switched off.

**Zones** are shares of your maximum heart rate. Set yours in the control app
(190 until you do); 220 minus your age is a common, rough estimate.

| Zone | Share of maximum | With a maximum of 190 |
| --- | --- | --- |
| Rest | under 50% | under 95 bpm |
| Z1 Warm-up | 50-60% | 95-113 |
| Z2 Easy | 60-70% | 114-132 |
| Z3 Moderate | 70-80% | 133-151 |
| Z4 Hard | 80-90% | 152-170 |
| Z5 Max | 90% and up | 171 and up |

While the zone is shown, the heart and the graph take its color. Dropping
back a zone takes 2 bpm more than entering it, so a heart rate on the
boundary doesn't make the colors flicker.

**Without the control app:** the settings live in `overlay.json` next to
`bridge.py`. The bridge picks up changes within a second. Anything left out
keeps its default, and if the file has a mistake, the overlay keeps its last
look and `bridge.log` says what's wrong.

```json
{
  "style": "rings",
  "show": { "hr": true, "spo2": true, "zone": true, "trend": false },
  "max_hr": 185
}
```

## Brand

![The macOS icon in its six appearances: Default, Dark, Clear light, Clear dark, Tinted light, Tinted dark](assets/icon/appearances.png)

**Icon.** The overlay's heart inside a green SpO2-style gauge, on a midnight
plate. The gauge is decorative and never shows live data.

- macOS 26 and later get a layered [Icon Composer](https://developer.apple.com/icon-composer/)
  icon (`assets/icon/VitalSign.icon`) that follows the system's Default,
  Dark, Clear and Tinted appearances (above). macOS 11-15 show its Default
  rendering.
- `assets/icon/vitalsign.icns` (classic macOS) and `vitalsign.ico` (Windows,
  with simplified art at 16-24 px) come from the SVG masters in
  `assets/icon/src/`.
- To change the icon, edit the sources and run `python3 tools/build_icons.py`
  (macOS with Xcode 26+, `librsvg` and ImageMagick). It regenerates every
  icon file and installs them into both app bundles.

**Type.** [Atkinson Hyperlegible](https://www.brailleinstitute.org/freefont/),
designed by the Braille Institute for readers with low vision, for the
wordmark, the control window and the overlay's numbers. It's bundled in
`assets/fonts/` (SIL Open Font License, `OFL.txt`) and loaded only by Vital
Sign itself: the control window registers it for its own process, and the
overlay loads it by relative path. Nothing is installed system-wide, and
both fall back to the system font if it's missing. Logs and source
addresses stay monospaced (Menlo / Consolas).

**Color.** One brand color, Pulse `#ff4d6d`, used for heart rate and the
mark. Green, yellow and red mean SpO2 severity and nothing else, so the
brand never reads as a warning. Heart-rate zones run from slate through
blue, violet and pink to Pulse, which keeps clear of those. The overlay itself stays unbranded: no
logo or wordmark over a streamer's content.

**Social preview.** `docs/social-preview.png` is the 1280×640 picture
GitHub shows when the repo is linked. Its layout is `tools/social-preview.html`,
and it includes the control window screenshot, so retake that first if the
window changed. Then run `python3 tools/make_social_preview.py` (needs Chrome
or Chromium) and upload the result in the repo's **Settings → General →
Social preview**. GitHub doesn't read it from the repo.

## How it works

- [`bridge.py`](bridge.py) runs every configured source at once and merges
  them ([`vitalsign/merge.py`](vitalsign/merge.py)). It re-broadcasts the
  result as JSON over a local WebSocket (`ws://localhost:8765`).
- Original-protocol Viatom rings go through
  [`viatom-ble`](https://github.com/ecostech/viatom-ble) (MIT, cross-platform
  via [Bleak](https://github.com/hbldh/bleak)), which polls the ring every 2
  seconds -- the path verified against a real Checkme O2 Max.
- Every other Bluetooth protocol shares one connect/reconnect loop in
  [`vitalsign/ble.py`](vitalsign/ble.py). The byte-level decoding for each
  lives in [`vitalsign/protocols.py`](vitalsign/protocols.py) and is
  unit-tested against captured or spec-defined frames (`tests/`).
- Discovery reads each device's advertisement to pick its protocol. Viatom
  rings of both generations advertise the same manufacturer ID and the
  standard heart-rate service but not which protocol they speak, so for
  those the bridge connects once briefly and checks which protocol service
  the ring actually has. (The original version of this check guessed from
  the advertisement alone and mistook a real O2 Max for a second-generation
  ring.)
- With no `--source`, `bridge.py` scans for exactly one supported device and
  uses it, so a one-device setup needs no configuration. If several are in
  range it keeps waiting and logs them, so you can pin one.
- [`overlay.html`](overlay.html) is a self-contained page (no external
  requests, no build step) that connects to that WebSocket and renders a
  beating heart icon + BPM + SpO2, with a transparent background sized for
  compositing in OBS. It fades out and shows a status line if the bridge
  disconnects or the device comes off. With no SpO2 for 30 seconds -- a
  heart-rate-only source such as a watch or strap, or a ring that's been
  taken off -- the SpO2 half of the panel hides, so the widget narrows to
  heart rate alone (at the same size, not scaled up to fill the box). It
  comes back as soon as an SpO2 value arrives. The delay is
  `SPO2_HIDE_MS` in `overlay.html`. If SpO2 is the only thing switched on,
  it stays.
- The bridge watches `overlay.json` and sends the style, the switches and the
  maximum heart rate to every open overlay over the same WebSocket, also
  through the tunnel to [OBS on another computer](#obs-on-another-computer).
  It works out the zone too ([`vitalsign/zones.py`](vitalsign/zones.py)) and
  sends it with each reading, so the overlay and the control app always agree.
- A BPM trend sparkline (last 5 minutes) sits below the numbers, entirely
  client-side — `bridge.py` doesn't buffer any history, `overlay.html` just
  keeps a rolling window of the same readings it already gets over the
  WebSocket. A freshly (re)loaded overlay starts with an empty graph that
  spans the full width from its first readings, and settles into a rolling
  5-minute window once it has that much history; nothing survives a reload. The window
  length lives in one constant (`TREND_WINDOW_MS`) if you want it longer
  or shorter.

## Setup

Needs Python 3.11 or newer.

**macOS / Linux:**

```bash
cd /path/to/vital-sign   # wherever you cloned this repo
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

On macOS, the first BLE scan will prompt for Bluetooth permission for your
terminal — grant it in *System Settings → Privacy & Security → Bluetooth*.
On Linux, add your user to the `bluetooth` group so BLE doesn't need `sudo`
(`sudo usermod -aG bluetooth $USER`, then log out and back in).

**Windows 10/11** (PowerShell; unverified against real hardware — see
[Platform support](#platform-support)):

```powershell
cd C:\path\to\vital-sign   # wherever you cloned this repo
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If `Activate.ps1` refuses to run, PowerShell's default execution policy is
blocking it — see the execution-policy note in
[Automatic startup](#automatic-startup).

### 1. Run the bridge

**Make sure the device is NOT currently connected to its phone app**
(ViHealth, O2Insight_Pro, a fitness app...) — BLE only allows one active
connection, so quit/disconnect those apps first (fine, since you'd use
this for streaming, not overnight CPAP-sync sessions). Then, for a one-off
manual run (useful the first time, to watch the logs and confirm readings
look sane):

```bash
python3 bridge.py -v          # macOS/Linux
python bridge.py -v           # Windows
```

With no `--source`, it scans for a supported device and connects to it if
it's the only one in range — see it happen in the verbose log. To pick a
device, or to combine several, see what's in range and the exact value to
use for each:

```bash
python3 bridge.py --list-devices
python3 bridge.py --source viatom:<ADDRESS> --source hds   # e.g. ring + watch fallback
python3 bridge.py --source demo                          # no hardware: simulated readings
```

`python3 bridge.py --help` lists every source type. The older
`--address <ADDRESS>` still works and means `--source auto:<ADDRESS>`.

For everyday use, use the start/stop scripts instead (idempotent — safe to
call repeatedly, tracks their own PID, logs to `bridge.log`):

```bash
./start_bridge.sh   # macOS/Linux: launches bridge.py in the background if not already running
./stop_bridge.sh    # macOS/Linux: stops it if running; no-ops otherwise
```

```powershell
.\start_bridge.ps1  # Windows equivalents
.\stop_bridge.ps1
```

These are what the automatic-startup section below wires into OBS. If you
want specific sources (`SOURCES`), a pinned device, or a non-default port
for these scripts, copy `config.sh.example`/`config.ps1.example` to
`config.sh`/`config.ps1` and edit it — otherwise skip this, the defaults
(auto-discover, port 8765) just work.

### 2. Add the overlay to OBS

In OBS: **Sources → + → Browser Source**

- Check **Local file**, point it at the full path to `overlay.html` in
  wherever you cloned this repo. The control app shows that path under
  **OBS overlay**; **Copy path** puts it on the clipboard to paste into the
  Local file box.
- Width/height: **`600x180`** is a reasonable starting box, but any size
  works — the whole overlay scales to fit whatever box you set (see
  "Customizing the overlay" below), so a smaller box just renders smaller
  rather than clipping, and a bigger one scales up to fill as much of it
  as it can without distorting proportions (an aspect ratio very
  different from the overlay's own will still leave some dead space on
  one axis — uniform scaling can't avoid that, only avoid clipping).
  Pick whatever reads well at your stream's actual resolution.
- Check **Shutdown source when not visible** OFF (so it keeps its WebSocket
  connection warm across scene switches)
- The background is transparent — no chroma key needed

Reload the browser source (right-click → *Interact*/*Refresh*) any time you
restart `bridge.py`.

### OBS on another computer

The bridge has to run on the computer your Bluetooth device can reach, but
OBS doesn't: it can be a separate streaming PC, or a cloud gaming PC in a
data center. Set `TUNNEL_HOST` in `config.sh`, and `start_bridge.sh` opens
an SSH tunnel to that computer next to the bridge (`stop_bridge.sh` closes
it). The tunnel makes *that* computer's `localhost:8765` lead back to this
one's, so `overlay.html` there connects exactly as it would here and needs
no changes. macOS and Linux only for now: the Windows `.ps1` scripts don't
open a tunnel.

On the computer running OBS:

1. Run an SSH server that has your public key. On Windows that's the
   built-in **OpenSSH Server** optional feature; on macOS, *Remote Login*.
   Port forwarding is allowed by default; if the server turns it off
   (`AllowTcpForwarding no`), the log says the forward failed.
2. Make sure this computer can reach it. Across the internet, a VPN such as
   Tailscale is the easy way; nothing needs to be opened to the public.
3. Copy `overlay.html` and the `assets/fonts` folder there, keeping them
   side by side, and add the overlay as a local-file Browser Source as in
   step 2 above. After updating Vital Sign, copy `overlay.html` again: an
   older copy keeps working but ignores new settings such as the style.

On this computer, put the connection details in `~/.ssh/config` and name
that alias in `config.sh`:

```text
# ~/.ssh/config
Host streaming-pc
  HostName 100.64.0.10        # its address; a Tailscale IP works
  User you
  IdentityFile ~/.ssh/streaming_pc_key
  IdentitiesOnly yes
```

```bash
# config.sh
TUNNEL_HOST="streaming-pc"
```

Check it once by hand with `ssh streaming-pc` before relying on it. The
tunnel runs with `BatchMode`, so ssh never stops to ask for a password or
passphrase (nobody would be there to answer when OBS automation starts
it): use a key that doesn't need one, or an agent that's already
unlocked. Then press **Restart** in the control app, or run
`./start_bridge.sh`. Running it again opens the tunnel without restarting
a bridge that's already running.

The tunnel's progress goes to `bridge.log`, so it shows in the control
app's log:

- **"Tunnel open: OBS on … can reach the overlay"**: working. The overlay
  there reconnects by itself within a couple of seconds.
- **"Tunnel to … failed: …"**: the reason, written once. It keeps retrying
  (every 5 seconds at first, backing off to once a minute) until it
  connects, so you can start the bridge before the other computer is on.
  If the other computer stops or restarts, the tunnel notices within about
  45 seconds and reconnects when it's back.
- **"REMOTE HOST IDENTIFICATION HAS CHANGED"**: the other computer has a
  new host key. Cloud gaming PCs get one every time they're rebuilt. The
  tunnel refuses rather than trust it silently; once you're sure it's the
  same machine, run `ssh-keygen -R <its address>` and Restart. A host it
  has never seen is remembered automatically the first time.
- **"remote port forwarding failed"**: something on the other computer
  already holds port 8765, often the previous connection that hasn't timed
  out yet (it retries), or a bridge running there too.

## Automatic startup

Stock OBS has no "run a command when X happens" hook, so this uses the free
[Advanced Scene Switcher](https://obsproject.com/forum/resources/advanced-scene-switcher.395/)
plugin instead of an OBS Python script — it avoids matching OBS's embedded
Python version to a venv containing `bleak`/`websockets`, which is a common
source of "script failed to load" errors unrelated to your actual code.

Advanced Scene Switcher can trigger on more than just scene changes; pick
whichever condition actually matches when you want the device connected:

- **Streaming/Recording condition (recommended default)** — starts the
  bridge exactly when you go live or start recording, stops it when you
  stop, regardless of how many scenes you have or switch between. This is
  usually the better fit even if you *do* have multiple scenes, since you
  typically want the device connected for the whole stream, not just one
  particular scene.
- **Scene condition** — only if you specifically want the overlay/BLE
  connection tied to one particular scene rather than the whole
  stream/recording (e.g. it only makes sense during a "workout" scene, not
  during a "chatting" scene). Requires an actual scene *transition* to
  fire — if the overlay's scene is your only scene, or you never leave it,
  this condition never triggers, since there's nothing to transition
  from/to. Use the Streaming/Recording condition instead in that case.

**Install:**

You're about to bypass a Gatekeeper/SmartScreen warning below, so verify the
download first rather than trusting it blind — GitHub publishes a SHA256
digest for every release asset, so you have something concrete to check
against. Look it up with `--repo` (a bare `gh release view WarmUpTill/SceneSwitcher`
is wrong — that treats the repo name as a *tag* and fails):

```bash
gh release view --repo WarmUpTill/SceneSwitcher --json assets --jq '.assets[] | "\(.name): \(.digest)"'
```

Then hash the exact file you downloaded and compare it against the matching
line above (or the digest shown on the asset's own entry on the
[releases page](https://github.com/WarmUpTill/SceneSwitcher/releases)).
`gh release view` with no tag resolves to whatever is newest, so don't
hardcode a version number here either — it'll drift the moment a new
release ships. Use the literal filename you actually see in your
downloads folder, not a wildcard (which can silently match an old
download from a previous version instead):

```bash
shasum -a 256 ~/Downloads/advanced-scene-switcher-<version>-macos-universal.pkg      # macOS -- replace <version> with what you downloaded
Get-FileHash "$env:USERPROFILE\Downloads\advanced-scene-switcher-<version>-windows-x64-Installer.exe" -Algorithm SHA256  # Windows -- same
```

- macOS: download the `.pkg`, right-click it and choose *Open* to bypass
  Gatekeeper on an unnotarized installer, and follow the prompts.
- Windows: download the `-windows-x64-Installer.exe`, run it, and click
  *More info → Run anyway* if SmartScreen blocks it (same unnotarized-
  installer situation as macOS's Gatekeeper, different dialog).

Either way, restart OBS afterward — *Advanced Scene Switcher* will appear
under the **Tools** menu.

**Configure** (Tools → Advanced Scene Switcher → Macro tab):

1. **New macro** — name it e.g. `vital-sign`.
2. **Condition** — pick one:
   - *Streaming/Recording (recommended)*: add a **Streaming** condition,
     state = **Stream running**. If you also want it running for local
     recordings without streaming, add a **second condition** to the *same*
     macro — **Recording**, state = **Recording running** — and set its
     **Logic type** to **Or**, not the default And. This matters: with two
     *separate* macros instead (one per condition, each with its own Else
     Action), stopping the stream while a recording is still going would
     trigger that macro's Else Action and kill the bridge out from under the
     still-running recording, and vice versa. One macro with an Or means the
     Else Action (stop) only fires once *neither* is active.
   - *Scene*: add a **Scene** condition, set to the scene that contains your
     `overlay.html` browser source. Only do this instead of (not in addition
     to) the above if you specifically want it tied to one scene rather than
     the whole stream — see the note above on why this needs an actual scene
     transition to fire.
3. **Action** → add a **Run** action (System category) pointing at your
   start script (see platform notes below for the exact path/arguments).
4. **Else Action** → add a **Run** action pointing at your stop script the
   same way.

   (Advanced Scene Switcher runs the main actions while the condition is
   true and the "Else Actions" once it becomes false — so e.g. going live
   starts the bridge, ending the stream stops it.)
5. Set **"Perform actions:"** (near the top of the macro editor) to **"only
   when result changes"** — without it (i.e. left on "always"), the
   start/stop actions fire on every condition re-check instead of once per
   transition. (The scripts are idempotent either way, so this mostly just
   avoids log spam and unnecessary PID checks.) Confirmed against the
   installed plugin's own strings — this field has been renamed across
   versions, so if neither label matches what you see, look for whatever
   controls how often actions run relative to the condition's state.
6. Check the box to enable the macro, and hit **Start** in the General tab
   if the plugin isn't already running.

Exact field names may differ slightly by version — the "Run" action under
System is what you want.

**macOS Action (start) — use the wrapper app, not `start_bridge.sh` directly:**

- Path: `/usr/bin/open`
- Arguments: `-a "/path/to/vital-sign/VitalSignBridge.app"`

This is not optional cosmetics — pointing the Action directly at
`start_bridge.sh` will crash with a macOS privacy (TCC) error the moment it
tries to touch Bluetooth. When OBS spawns a Bluetooth-touching process as a
direct subprocess, macOS holds *OBS* responsible for that access, and
OBS.app's own `Info.plist` has no Bluetooth usage description — so instead
of prompting, macOS hard-crashes the process (you'll see `Responsible: OBS`
and `Namespace TCC` in the crash report if this happens). `VitalSignBridge.app`
is a minimal wrapper (tracked in this repo) with its own `Info.plist`
declaring Bluetooth usage; launching it via `open -a` makes it its own
independent process as far as macOS's privacy system is concerned, so its
own permission is what gets checked instead of OBS's. It just execs
`start_bridge.sh` — see `VitalSignBridge.app/Contents/MacOS/VitalSignBridge`.
Confirmed working end-to-end against a real running OBS instance (BLE
connect + the actual overlay browser source both came up clean).

**macOS Else Action (stop)** — `stop_bridge.sh` directly, full path, no
wrapper needed (stopping never touches Bluetooth, so TCC doesn't care who's
responsible for it).

**Linux path**: the full path to `start_bridge.sh`/`stop_bridge.sh`, no
arguments needed — the shebang line makes them directly executable, and
Linux doesn't have anything equivalent to the macOS TCC issue above.

**Windows path**: `.ps1` files aren't directly executable the way `.sh`
files are (no shebang-equivalent, and PowerShell's default execution policy
blocks scripts outright), so point the Run action at `powershell.exe`
itself and pass the script as an argument:

- If the Run action has one combined command-line field:
  `powershell.exe -ExecutionPolicy Bypass -File "C:\path\to\start_bridge.ps1"`
  (and the `stop_bridge.ps1` equivalent for the Else Action)
- If it has separate Path/Arguments fields: Path = `powershell.exe`,
  Arguments = `-ExecutionPolicy Bypass -File "C:\path\to\start_bridge.ps1"`

`-ExecutionPolicy Bypass` scopes to that single `powershell.exe` process —
it doesn't touch your system's persistent execution policy, so there's no
lasting change from using it here. That said, `Bypass` skips a real safety
check (it'll run *any* script unprompted), so only point it at a script
path you actually trust — fine for `start_bridge.ps1`/`stop_bridge.ps1` in
your own clone of this repo, not a pattern to reuse for arbitrary scripts.

Check `bridge.log` (and, on Windows, `bridge.out.log`) if the overlay
doesn't light up after the condition triggers — it'll show whether the BLE
connection attempt happened at all.

## Troubleshooting

- **Overlay stuck on "Bridge offline"**: `bridge.py` isn't running, or the
  port doesn't match — both default to `8765`.
- **"Connecting…" or "Waiting for device…" forever**: the device is
  probably still connected to its phone app (ViHealth, O2Insight_Pro...).
  Force-quit that app/disconnect Bluetooth from it. Viatom rings also only
  advertise for a short while after waking, so wake it (put it on, or press
  its button). `bridge.py` keeps retrying, so there's no need to restart it.
- **"Not worn" while the device is on**: it's the device's own report.
  On a Checkme O2 Max showing "Error 4" or a blinking sensor, that's a
  ring-sensor fault: the ring sensor or its cable needs replacing, not the
  wrist unit.
- **Readings look off (stuck at 0, or don't match the device's own display)**:
  run with `-v` and compare. For original-protocol Viatom rings the byte
  offsets live in the installed `viatom_ble/protocol.py` (`_IDX_SPO2` etc.);
  for everything else in [`vitalsign/protocols.py`](vitalsign/protocols.py).
  An issue with a verbose log is the fastest way to get a device's layout
  fixed.
- **Device battery draining fast while streaming**: expected — a held BLE
  connection keeps the radio active the whole session, same as the official
  app would. Viatom rings are disconnected after 5 minutes of "not worn" so
  they can power down.
- **"Several matching devices in range"** in the log: auto-discovery found
  more than one, so it waits rather than guess. Pin the one you want with
  `--source KIND:ADDRESS` (the log and `--list-devices` print it), or
  `SOURCES` in `config.sh`/`config.ps1`.
- **"has no oxyii service … try --source viatom:…"** (or similar): the
  `--source` type you forced doesn't match the device; use the one
  suggested.
- **HDS watch readings never arrive**: check the watch app's server
  address is this computer's current IP and port `3476`, that both are on
  the same network (or Tailscale), and that the firewall allows incoming
  connections for Python. `bridge.log` says "rejected a request from …" if
  a request arrived from an address outside your private network ranges;
  add that network with `--hds-allow CIDR` only if you know why it's there.
- **(Windows) `start_bridge.ps1` does nothing / "running scripts is
  disabled"**: PowerShell's execution policy is blocking it. Run it directly
  via `powershell.exe -ExecutionPolicy Bypass -File start_bridge.ps1` to
  confirm that's the cause — see the execution-policy note above for the
  permanent fix when wiring it into Advanced Scene Switcher.
- **(Windows) `bridge.log` looks empty after a run**: check
  `bridge.out.log` too — Start-Process splits stdout/stderr into separate
  files there, and both get overwritten (not appended) on every start,
  unlike the `.sh` scripts.
- **(macOS) OBS/Python crashes with a "Namespace TCC" / privacy error
  mentioning `NSBluetoothAlwaysUsageDescription` and `Responsible: OBS`**:
  you've pointed Advanced Scene Switcher's Action directly at
  `start_bridge.sh` instead of the `VitalSignBridge.app` wrapper — see the
  macOS Action instructions above for why that specific combination
  (OBS as parent, no wrapper) always crashes on Bluetooth access, and isn't
  something a code fix on our end can work around.
- **Overlay shows "Bridge offline" specifically inside OBS, but a plain
  browser tab pointed at the same `overlay.html` connects fine**: check
  `bridge.log` for `InvalidOrigin` — OBS's embedded browser can send a
  different `Origin` header for local-file sources than a regular browser
  does (this happened once already; see the `ALLOWED_ORIGINS` comment in
  `bridge.py`). `ALLOWED_ORIGINS` is a real access control, not just a
  compatibility shim, so don't add a rejected origin to it reflexively —
  confirm it's actually your own OBS instance's local-file rendering (a
  `file://`-style or `http://absolute`-style value, not an arbitrary
  `http(s)://` origin), and never add a wildcard.

## Customizing the overlay

`overlay.html` is a single file — edit the CSS variables at the top
(`--hr-color`, `--zone-0` to `--zone-5`, `--spo2-good/warn/bad`) or the
layout directly. No build step;
just refresh the OBS browser source after saving. To use a different
typeface, change `body`'s `font-family` (and drop the `@font-face` rules if
you no longer want the bundled one).

Everything (the panel and the status pill) lives inside `#stage`, which
`rescaleStage()` scales and centers as one unit to fit whatever OBS
Browser Source box you set — computed as `min(window width / stage's
natural width, window height / stage's natural height)`, so it shrinks to
fit a small box and grows to fill a large one without distorting
proportions or clipping either way. "Natural size" here accounts for
`.status`'s out-of-flow overhang below `.panel` (see its CSS comment),
not just `.panel` itself — otherwise a height-constrained box could scale
`.panel` to fill 100% of the available height and push the status pill
below it entirely outside the viewport. This replaced an
earlier fix for the same underlying clipping problem (anchoring the
panel to one side so overflow only ever cut into the low-priority SpO2
label, never the heart/HR — see the git history on this section if
you're curious) — scaling to fit is strictly better since nothing
overflows in the first place, and it fixed a second bug for free: the
status pill used to be centered against the *viewport* independently of
the panel, so the two drifted apart whenever the panel wasn't centered.
`.hr-trend-line`/`.hr-trend-dot` deliberately don't use
`vector-effect="non-scaling-stroke"` for the same reason — the line
weight should scale up/down with everything else, not stay a fixed
2 screen-pixels regardless of box size.

If you resize the ring icon, fonts, or padding, you don't need to touch
the scaling logic at all — `rescaleStage()` measures `#stage`'s natural
size dynamically (via a `ResizeObserver` on both `.panel` and the status
pill, since either one changing size can change the natural size) rather
than assuming a fixed reference size, so it keeps working from whatever
the CSS actually produces.

To hide the BPM trend graph, switch off **Graph** in the control app.
To change the window length, edit `TREND_WINDOW_MS` (currently 5 minutes).

To add a style of your own: add an id and a name to `STYLES` in
[`vitalsign/display.py`](vitalsign/display.py), the same id to `STYLES` in
`overlay.html`'s script, and a `body[data-style="..."]` block next to the
others in its CSS. For its thumbnail and the picture under
[Styles and zones](#styles-and-zones), give it a size in `SHEET` in
`tools/make_style_images.py` and run that with `.venv/bin/python` (needs
Chrome or Chromium, and ImageMagick). `tests/test_overlay.py` checks every
style with every combination of switches in headless Chrome, and is skipped
if there's no Chrome.

## Security & privacy

- **Nothing leaves your machine** unless you set `TUNNEL_HOST`.
  `bridge.py` binds its WebSocket server to `localhost` only — it's never
  reachable from your network, let alone the internet. There's no cloud
  service, account, or API key involved anywhere in this project.
- **The tunnel to a remote OBS sends your readings to that computer, and
  nowhere else.** They travel inside your SSH connection, which is
  encrypted and authenticated by your own key, and arrive on that
  computer's `localhost`. No port is opened on either network, as long as
  that computer's SSH server leaves `GatewayPorts` at its default of `no`.
  With `GatewayPorts yes`, the forwarded port listens on all of its
  network interfaces whatever the tunnel asks for, so check `sshd_config`
  there. Anything running on that computer can read `localhost:8765` while
  the tunnel is up, the same as on this one, so only tunnel to a computer
  you'd trust to run the bridge itself.
- **The HDS listener is the one network-facing part, and only when you ask
  for it** (`--source hds`). It listens on port 3476 on all interfaces,
  because the watch reaches your computer over Wi-Fi or Tailscale. It only
  accepts requests from private address ranges (LAN, link-local, Tailscale
  — see `DEFAULT_ALLOWED_NETWORKS` in [`vitalsign/hds.py`](vitalsign/hds.py)),
  so a public IPv6 address doesn't expose it to the internet. It only takes
  small heart-rate messages (anything over 4 KB is refused) and never sends
  readings back. It refuses anything a web page could send (only `PUT`, and
  nothing carrying a browser `Origin` header), so a site open in your
  browser can't post fake numbers to it. HDS itself has no authentication,
  so a device on your own network *could* send fake heart-rate numbers to
  your overlay; it can't read anything.
- **Auto-discovery trusts what's in range.** Bluetooth heart-rate and
  oximeter devices aren't paired or authenticated, so with plain `auto`
  (or `hrs` with no address) a device someone else advertises nearby could
  be picked up. For streaming somewhere public, pin your own device with
  `KIND:ADDRESS` (`--list-devices` prints it).
- **The WebSocket also checks the `Origin` header**, restricted to what
  `overlay.html` actually sends when loaded as a local file — both `null`
  (what a generic browser sends for `file://`) and `http://absolute` (what
  OBS's embedded browser sends for local-file browser sources specifically
  — confirmed against a real running OBS instance) — plus no-Origin-header
  clients (plain scripts/CLI tools). This stops an unrelated webpage open in
  a regular browser tab from quietly opening a WebSocket to this port and
  reading your live vitals in the background — see the `ALLOWED_ORIGINS`
  comment in `bridge.py`.
- **What's excluded from git** (see `.gitignore`): `config.sh`/`config.ps1`
  (contain your device's BLE address — a device identifier, not a secret, but
  no reason to publish it), `overlay.json` (your maximum heart rate), `bridge.log`/`bridge.out.log` (may contain
  historical readings), and `.bridge.pid`/`.tunnel.pid`. Only the `.example` templates
  are tracked.
- **BLE pairing**: connecting means the device briefly can't be reached by
  its own app (BLE allows one central connection at a time). No pairing
  credentials are stored beyond what Bleak needs to maintain the connection
  for that session. Second-generation Viatom rings are read without their
  authentication handshake; the bridge only ever sends the live-values
  request, never commands that change settings or read recorded files.
- If you fork this and add your own integrations (e.g. pushing to a cloud
  service), audit what you're sending — heart rate and SpO2 are health data
  even in a casual streaming context.

## Accessibility

`overlay.html` doesn't rely on color alone to signal SpO2 severity — low
readings get a small ▲/⚠ marker badge next to the number, in addition to
the color change, so the state is legible without color perception. The
heart-rate zone is likewise spelled out by name, with one filled segment per
zone, next to its color. The heartbeat pulse animation and the Monitor
style's moving trace respect `prefers-reduced-motion`. `aria-live` regions and labels are included for
the (secondary) case of opening the file directly in a browser tab rather
than through OBS, which renders to video and isn't accessible to assistive
tech regardless of the page's own markup. The BPM trend sparkline is
`aria-hidden` — it's a supplementary view of the same number already
announced live, and no meaningful trend can be read aloud from a shape
usefully anyway; the current BPM value carries the information.

## Credits

- [`viatom-ble`](https://github.com/ecostech/viatom-ble) (MIT) — the
  reverse-engineered Viatom/Wellue BLE protocol and client this project is
  built on.
- [Bleak](https://github.com/hbldh/bleak) (MIT) — the cross-platform BLE
  library everything here uses under the hood.
- Protocol research that the other decoders are written from (no code
  copied): [SomnoTrace](https://github.com/ilyakruchinin/SomnoTrace)'s
  O2Ring S / OxyII notes, [sza2/viatom_pc60fw](https://github.com/sza2/viatom_pc60fw)'s
  PC-60FW packet notes, and the PC-60FW frames captured in
  [pedasmith/BluetoothDeviceController](https://github.com/pedasmith/BluetoothDeviceController)
  that the PC-60 tests use.
- [Health Data Server](https://github.com/Rexios80/hds_overlay) — the watch
  app whose local-network message format the `hds` source accepts.
- [Advanced Scene Switcher](https://github.com/WarmUpTill/SceneSwitcher) —
  the OBS plugin used for scene-triggered automation.
- [Atkinson Hyperlegible](https://www.brailleinstitute.org/freefont/)
  (Braille Institute, SIL Open Font License 1.1) — the bundled typeface.
- The icon and control-window design are original artwork made for this
  project with Claude Design.

## License

[MIT](LICENSE).
