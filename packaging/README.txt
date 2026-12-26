LTH Overlays 0.10.1
===================

In-house iRacing overlays for the LTH community. 38 widgets, all set up from one Control
Center window: Standings, Relative, Battle analysis, Lap history, Delta bar, Lap timer,
Sectors, Session, Race engineer, Flags, Radar, Overtake alert, Rejoin indicator,
Pit helper, Pit commands, Pit window, Incidents, Stint, Team fuel, Stint plan, Formation,
Radio, Fuel, Fuel strategy, Dash, Inputs, G-force, Tyres, Car setting changes, Engine
warnings, Track map, Flat track map, Weather, Rain Master, Garage cover, Stream chat,
Connection and Performance.

New in 0.10.1
-------------
Share your Studio
- Stream > Share > Export Studio saves the whole look in one file: theme, colours, texts, positions, overlays,
  logo, images and videos. Streamlabs links, the OBS password and your camera are never in it.
- Import Studio puts it on another PC. You choose whether to take the channel name, logo, links and goal too.
  You can also drop the file on the Control Center.
- Undo last import brings your own Studio back.

New in 0.10.0
-------------
Team races
- Team fuel: see your teammate's fuel, laps left and pit stops while you wait. One person makes a team
  code in Control Center > Team, the others paste it.
- Stint plan: who drives when, and how the plan compares with the race. Shared with the whole team.

Second screen
- Overlays on a phone or tablet: Control Center > General > Phone view. Scan the code. Both must be on the same Wi-Fi.

Fuel
- The app remembers fuel use for every car and track, dry and wet. Fuel to finish is there on the grid,
  before your first lap.

Colours
- Colour vision: red-green and blue-yellow. Faster, slower and best get colours you can tell apart.
  Control Center > Appearance > Readability.

Settings
- Widget pages are shorter: the settings you rarely touch are under Advanced. Nothing you changed is lost.
- Speed and fuel units for all widgets in one place: Control Center > General > Units.

Speed
- Less stutter when iRacing sends new session data, and OBS overlays use less CPU.

Fixed
- Your name stays yours when a teammate drives the car.
- If OBS refuses Alerts, Chat or Screen, the app says so and tells you what to press.
- A track map, wheel image or setting that can't be saved now shows a message.

New in 0.9.3
------------
Easier to read
- Darker backgrounds, so text stays readable over sky, kerbs and bright tracks. If yours was more see-through
  before, it's now solid once. Change it in Widgets > Look > Background opacity.
- See-through themes (Glass, Minimal) get an outline around the text. License and iRating badges are sharper.

Racing
- Relative: time spent in the pits or stopped no longer counts as gap. A car right behind you after a
  pit stop shows its real distance, and a crashed car ahead no longer shows +48 s.
- "Slow car ahead" also warns about a car standing on the track.
- Laps left and fuel to finish are right on the last lap, after the flag, and in races limited by both
  laps and time.
- Dash: the shift light uses the car's own shift point.
- Wet or dry tyres are read from the car, so dry compounds no longer show W or "try dry tyres".
- Pit stops, fuel average and stint time survive a game freeze.
- Positions gained count from the grid when the app starts mid-race.
- iRacing's blue flag shows during the race. It stays off while you're in the pits.
- Team races: the incident warning uses the team's count.
- After the finish, gaps stay as they were on the line.
- Pit commands only flash when the command was really sent.
- Overlays go away when iRacing crashes.

Safety
- The app watches its own memory, CPU and disk use and closes itself long before it could bother your PC.
- If it freezes, it closes instead of staying on top of the game.
- After several failed starts it opens in safe mode. An update that keeps crashing is rolled back.
- Settings survive a locked or damaged file: the last good copy is used.
- Laps of old sessions are kept up to 1 GB. Saved and best laps are never removed.

Stream
- Other web pages can't reach the overlay server.
- Streamlabs links are hidden and are no longer sent to the stream pages.
- Studio Undo and Stream Control no longer overwrite each other's changes.
- Inputs works in OBS even when it's hidden on your screen.
- OBS and Studio pages no longer stop loading after a long stream.

New in 0.9.2
------------
- Car logos: new clean set, no white or jagged edges. Honda has its frame, Hyundai is not filled white,
  Caterham has its badge.
- Inputs: the trace scrolls evenly. Before, it moved in jumps and stuttered when the PC was busy.
- Names: letters like "č" no longer break when somebody else's name or setup has a bad character.

New in 0.9.1
------------
Stream
- Standings, Relative and the other overlays on stream keep their size: more or fewer classes, rows
  or columns only change the height. The width you set stays.
- What you place in Studio > Edit is exactly what OBS shows.
- The box fits the overlay. Corners change the size, the new handles on the left and right side
  change only the width and leave the text as it is. Also as Width in the Element panel.
- iRacing UI / Main screen can be switched in Stream Control and at the top of the Studio in Live.
- Overlays placed before keep the size they had. Check them once in Edit.

Fixed
- Chat text size S / M / L in Stream Control is kept after a restart.
- Aston Martin Valkyrie shows the Aston Martin logo.
- Undo / Redo in the Studio work again.

New in 0.9.0
------------
Stream
- OBS: the game picture is fitted once, when its size is first known, and then left alone. Switching
  to Live no longer resizes it, and changes you make to it in OBS stay.
- Not in game and BRB can show your whole main screen instead of the iRacing window: Stream >
  Settings > On air, or the Game frame in the Studio. It's never shown on Live.
- Donation goal bar. Turn it on per screen in the Studio (Goal). Streamlabs donations in the
  goal's currency are added by themselves.
- Last donation, top donor, last follow, last sub and the goal stay for the next stream.
  Start over clears them (Stream > Settings > Info bar).
- Viewers: YouTube is counted too. Set both channels in Stream > Settings > Info bar.
- Start OBS is at the top of the Stream page and in Stream Control. OBS and Streamlabs settings
  are right under On air, themes are at the bottom.
- Performance: animated background Full / Light / Still, and Studio on GPU or CPU.
- Overlays on stream are sharp when made bigger, and the text no longer changes size when rows or
  columns come and go. They no longer blink when a donation or viewer count changes.

Fixed
- Black flag (and yellow, blue) staying on after practice turned into qualifying or the race.
  Flags that blink for a moment by mistake are ignored.
- A driver name with certain letters could hide all driver names.
- Some laps were not saved in long sessions or after changing track.
- A failed update no longer goes back to an even older version.
- Garage cover started below the bottom of the screen; it's in the middle now.
- Telemetry charts: zooming and hovering with the mouse work again.
- When the profile switched by itself, an open settings page could save the old profile's values.
- Stream page: quick screen switches could leave the wrong screen on air; the camera comes back
  after being unplugged; YouTube chat doesn't repeat messages.
- Settings file is protected better against a crash or power loss; a damaged one is kept aside.

Security
- Other websites can no longer reach the app's local pages. Layout codes and lap files from other
  people are checked more strictly.

New in 0.8.9
------------
- Streamlabs chat link: shown in OBS as its own source "LTH Chat", in the chat box you place in the
  Studio (press Set up in OBS once). Without a link the chat is the LTH Stream chat widget.
- Studio: the chat box shows the LTH chat widget, like the other overlays.
- Your logo in the profile card: click your name at the top right, then Set your logo.
- Widget settings: the preview moves along when you scroll the settings.
- The Starting soon screen is now called Not in game (its headline text stays yours to change).

New in 0.8.8
------------
- OBS game capture shows only the centre: the middle monitor on triple screens, the centre of
  ultrawide and 49" super-ultrawide monitors. It always fills the stream, no thin wide strip.
- OBS: the LTH graphics (and the overlays on them) always stay on top of the game.
- Overlays on stream: a Scale slider in Edit, and - / + buttons next to each overlay in Live.
- Streamlabs alerts are their own OBS source "LTH Alerts", on top of everything (press Set up in
  OBS once). Changing the link in the app updates OBS.
- New, sharper country flags.

New in 0.8.7
------------
- LTH overlays on stream: put Relative, Standings or any other overlay on a stream screen.
  Studio > Edit > + Overlay, then drag and resize it. In Live mode, turn each one on or off
  with one click, or add one straight to the screen that's on air.
- No Streamlabs alert link: no empty alert box in the Studio.

New in 0.8.6
------------
- 40 new stream themes: Retro, Pop, Tech, Space, Nature and Abstract.
- OBS: Starting soon and BRB show the iRacing UI window (Window Capture), Live shows the sim
  (Game Capture). Press Set up in OBS once to get the two new sources.
- Studio Edit: colour changes show in the preview right away.
- Standings / Relative: OFF shows only after a real off-track, not on a kerb.
- Rejoin indicator: no alarm for two wheels on the grass at speed or for astroturf behind kerbs.
- Drivers with iRacing's Global flair get a globe flag. Flags stay inside their column.

New in 0.8.5
------------
- Studio Live: undo no longer changes what's on air; countdown buttons always react.
- Studio Live keeps the camera free for OBS (the editor uses it only in Edit).
- Streamlabs links: exact check in Stream > Settings and in the Studio, with a hint what to copy.
- Fixed: a second start while LTH Overlays was still loading could close the first one.
- Studio fills big screens; tall screens use the whole height.

New in 0.8.4
------------
- Studio has two modes. Live: what's on air, switch screens, countdown, Twitch + YouTube chat,
  Streamlabs events and the numbers (viewers, last donation, top donor, last follow, last sub).
  Edit: change the screens. Fits full screen and half a screen (one column).
- Studio works only inside the app (Stream > Studio), no browser version.
- Streamlabs links are checked: a wrong link no longer shows Streamlabs' "Page not found" on stream.
- Camera in the Studio works, and OBS finds the same camera you picked.
- Start OBS: if OBS is already running, it offers to restart it with camera access.
- The Stream tab tells you when OBS can't get the camera.
- Fixed: the Studio could show up twice.

New in 0.8.3
------------
- Fixed: an old copy of LTH Overlays (from an older download folder) started with Windows,
  and opening the new one showed the old one. Now the new one closes the old copy and takes
  its place, and Windows starts the new one from then on.

New in 0.8.2
------------
- 0.8.0 updates to this version with the normal in-app update, no full download needed.
- To show the Studio inside the app: Stream > Studio > Download (one time, about 100 MB).
  The app restarts by itself. Until then the Studio opens in your browser.

New in 0.8.1
------------
- Studio now runs inside the app (Stream > Studio). It uses about 200 MB of memory while open.
- Stream Control: a window for your second monitor with the screen buttons (keys 1-5),
  countdown, OBS LIVE/REC status, viewers, Twitch + YouTube chat and Streamlabs events
  (donations, superchats, follows, subs). Optional preview.
- New installs start with a sample logo and neutral texts instead of LTH branding.
- Settings button is now a wrench.

New in 0.8.0
------------
- New Stream tab: a full stream graphics package for OBS. Intro, Starting soon, Live, BRB and
  Outro screens in 68 animated themes (3D circuits, dashboards, motorsport, mood and ambient).
- Studio: press "Open studio" and edit every screen in your browser. Click anything to move,
  resize or recolour it, add your own text, pick fonts and colours, upload your logo.
- Your own intro / outro: upload an image or a video (with sound) for any screen.
- Streamlabs: paste the Alert Box link and the alerts show on screen; chat box or the Stream
  chat widget can be placed anywhere. Viewers, last donation, top donor and follows in the
  info bar (Streamlabs socket token, Twitch viewers).
- OBS: only two sources needed, your screen and the LTH browser source. "Start OBS" opens OBS
  with the camera allowed, "Set up in OBS" creates the scene, and switching screens in the
  Stream tab moves your screen capture into place. The camera can be shown by LTH itself.

New in 0.7.8
------------
- Radar / Blind spot: new "Blind spot LED" style, a glowing tile per side like the LED flags
  (orange = car alongside, red = three wide).
- Rejoin indicator: shows as soon as you are on grass, gravel or sand (not only when iRacing
  counts you off track), and no longer pops up in slow corners.

New in 0.7.7
------------
- Profile name: no longer takes the name of the car you are watching (garage camera, replay).

New in 0.7.6
------------
- Relative and Standings no longer jump around when someone has packet loss.
- Before the start (lining up on the grid) positions follow the qualifying grid.
- Blind spot / radar moves smoothly at full frame rate.
- Minimal look keeps the background (only title and frame go). Use Background opacity for more.
- Wheel photos fit at any steering angle (no more cut-off wheels).

New in 0.7.5
------------
- Lithuanian letters fixed for names iRacing sends already broken (e.g. "Å½iÅ«raitis").

New in 0.7.4
------------
- 39 wheel photos come with the app (Inputs > Wheel). Your own PNGs in
  %APPDATA%\LTH Overlays\wheels still work and win over the built-in ones.

New in 0.7.3
------------
- History replaces Records: time on track, laps, distance, iRating over time, most driven
  cars and tracks, personal bests. Week / Month / Year / All.
- Inputs: pick a wheel. PNG photos in %APPDATA%\LTH Overlays\wheels show up in the list
  (restart after adding). Gear can sit on the wheel, under ABS, or be hidden.
- Widgets page: sort by Main first / A-Z / Category. Widgets you use come first.
- Much less text everywhere.
- Fixes: Rejoin after a car pitted the lap before, light themes in Minimal look, track map no
  longer replaced by a worse one, preview map.

New in 0.7.2
------------
- Names saved by 0.7.0 with broken Lithuanian letters (e.g. "Å½iÅ«raitis" in the profile,
  sessions and records) are repaired automatically.
- Overview stats (laps this month, time on track, latest session, most driven car) are kept
  even with "Record my laps" off - only the telemetry traces are skipped then.
- Update check every 2 hours instead of 6 (still never while you drive).

New in 0.7.1
------------
- Lithuanian letters (Ž, Š, Č, Ė...) in driver and team names show correctly again.
- Relative: up to 15 cars ahead and 15 behind. Delta now updates once per lap (at the line)
  by default; "Live" (every corner) is still an option.
- Rejoin indicator: the time until a car reaches your spot now uses that car's real pace
  through that part of the track.
- Standings and Relative: rows no longer disappear when you are on pole or last; the number
  of rows stays as set. New optional Team column next to the driver name.
- Track map: weaving to warm the tyres no longer leaves a zigzag. The map keeps improving
  over the next laps (5 clean laps); old maps fix themselves.
- Readability: sharper text and higher contrast numbers in every theme. Slanted and cut-corner
  themes no longer clip text at the sides. New "Minimal look" switch hides background,
  title and frame of a widget at once.
- Car logos: new high-resolution logos with no white edges; light themes get a small dark
  plate behind the logo so white logos stay visible.

New in 0.7.0
------------
- Automatic updates: the app checks the LTH GitHub page (never while you drive) and shows
  "Update" in the Control Center. One click downloads, checks and restarts. Settings stay.
- Duplicate any widget (e.g. two flag panels or a blind spot block on each side of the screen).
- Flags: new styles - LED panel (trackside), flag tile, waving flag, marshal light, thin strip.
  Choose which flags each copy shows. Fixes: formation lap no longer shows for the whole race,
  start flags really turn off, blue now shows (iRacing's flag plus an early warning when a
  faster car is right behind).
- Radar / Blind spot: side bars or arrows, one side per copy, the side car moves with how far
  it is ahead or behind (metres shown, like a spotter).
- Standings and Relative: Last 5 / 10 laps (difference, squares or times; compared with your
  pace, your last lap or their own best / average), Delta in Standings, every Standings column
  in Relative, car logos, iRating as a coloured block, 3D country flags with an optional frame,
  black / meatball / DQ / blue as flag icons, pit column shows the last stop (lap and time, live
  seconds while in the pit lane), header / footer info left, centre or right, Lap 12/23.4.
- Inputs: drag the parts into any order (wheel first, pedals in front...), your own wheel PNG,
  no more lag while standing still.
- Track map: preview shows Spa instead of a circle, the map draws itself while it records, and
  recording no longer restarts after a stop or the pit lane.
- Performance widget: whole PC CPU, RAM and GPU load and video memory, with bars.
- Fonts: weight (light to black) and italic for every font. 10 new themes, some with cut
  corners or slanted sides (LTH Velocity, Pit wall, Endurance, Redline, Ice, Night race,
  Carbon gold, Tricolore, Telemetry, Sunset).
- Hide in garage / when spectating now works for every widget (also out of the car and in
  replays). Incidents can stay visible all the time. Stream chat hides when you are not live.
- Background opacity down to 0% for a minimal look. Sliders no longer change when you scroll
  over them by accident.
- Less CPU spikes: lap files are saved in the background, the app runs at low priority
  (iRacing always comes first) and a CPU spike log shows what was working (Performance page).
- Setups page removed.

New in 0.6.4
------------
- Top menu: Overview, Widgets, Layout, Appearance, Telemetry, Records, Drivers. Stream moved
  under the gear button. Appearance has a gold outline until you open it once.
- Overview: the big track is now Spa-Francorchamps with a dot driving a typical GT3 lap
  (slow through La Source, flat out on Kemmel). After you drive, it shows the last track you
  drove and the dot runs your own best lap there; while you are in iRacing the dot is you.
  The animation runs only while the Overview is on screen.
- Spa outline from github.com/bacinger/f1-circuits (MIT licence, see
  lth_overlays/data/tracks/LICENSE-f1-circuits.txt).

New in 0.6.3
------------
- New Control Center look: navigation moved to the top bar (Overview, Widgets, Layout,
  Telemetry, Records, Drivers, Stream), the rest is under the gear button
  (Profiles, Appearance, Hotkeys, General, Performance, Diagnostics, About, Quit).
- Profile chip with your iRacing name: switch profiles or turn auto switching on/off.
- Bell button with the latest notifications (turns gold when something new happens).
- Bottom bar: iRacing status, CPU / RAM, Edit layout with its hotkey, and an
  "Overlays on" switch that hides or shows all widgets at once.
- Overview: welcome with your name, latest session with session type, cleaner stats.
- The top bar fits windows down to 1080 px wide without cutting any text.

New in 0.6.2
------------
- Inputs: the traces no longer flicker on sharp inputs, the brake line stays yellow exactly
  where ABS worked, new GT3-style wheel with a red centre mark (turns the right way) and a
  big speed readout under it. Scales with the widget size on any monitor.
- Telemetry: every practice / qualifying / race is saved automatically (last 50 sessions)
  and can be opened again from "Session". Drag across the graphs to zoom into a corner
  (like Garage61) or click a corner on the track map. ABS shown on its own strip and as an
  orange background on the brake graph.
- Weather: humidity and track usage (rubber at the start of the session, as iRacing reports
  it: words plus level of 5), bigger classic compass (north up, wind arrow, your heading).
- New Overview dashboard: laps and time this month, latest session, most driven car, laps
  per day this week.
- Records page: your all-time best lap per car and track, open it in Telemetry.
- Drivers: optional one-click lists for the LTH team and the Lithuanian iRacing Hub.
- Notifications in the Control Center (new personal best).

New in 0.6.1
------------
- Fix: in practice and qualifying, drivers who went back to the garage dropped to the bottom
  of Standings (iRacing clears their best lap in telemetry). Their best lap is now kept.
- Fix: telemetry no longer drops the lap being recorded when iRacing updates session info.
- Less CPU: smooth widgets slow down to 12 fps while you stand still (garage, pits, after the
  finish), Inputs and track maps draw faster, Eco mode (Performance page) caps all smooth
  widgets at 30 or 20 fps, and the Performance page shows what each widget costs.
- Fuel strategy widget: stops needed, pit window (earliest / latest lap), fuel to add, and
  how much to save per lap to make it with one stop less. In timed races the laps to go
  follow the overall leader's pace; caution laps are left out of fuel per lap.
- Relative: Last lap and Best lap columns. Column titles are on by default.
- Blue flags: blue rows in Standings / Relative, blue ring on track maps. Friends' colours
  on track maps.
- Inputs: optional ABS light.
- Telemetry: separate graphs for throttle and brake, one colour per lap, more space
  between graphs, and a track map that shows where you are on the lap (green / red where
  lap B gains or loses). Exported laps include the track outline.
- OBS link and Copy button on every widget's page.
- "Start with Windows" is now chosen in the tutorial instead of being switched on
  silently on the first run.

New in 0.6
----------
- Standings / Relative: country flags, coloured licences, car model, status badges
  (PIT, OUT, BLUE, black flag...), optional column titles, projected iRating change,
  a header and footer bar where you pick what to show (SOF, temperatures, time left...),
  a coloured border while a flag is out, compact row heights. Narrower by default.
- Outline (stroke) around every widget: Appearance > Outline, or per widget.
- Inputs: speed, gear, a turning steering wheel and pedal percentages.
- Pit commands: click to select all tyres, fuel to the finish, fast repair, windscreen.
  No black box needed. Works only while iRacing is running on this PC.
- Smooth track map (30 or 60 fps) and a new Flat track map.
- Lap timer with your all-time personal best per car and track, Sectors (purple = new
  best), Overtake alert (faster class from behind), Rejoin indicator, incident limit taken
  from the session.
- Telemetry page: session report (lap chart, consistency, fuel) and lap-against-lap
  graphs (speed, pedals, steering, gear, time delta). Export a lap as a .lthlap file and
  send it to a friend; they open it with "Import lap" and compare it with theirs.
- Stream page: every widget as an OBS browser source, and a Stream chat widget for
  Twitch and YouTube.
- Drivers page: tag friends, teammates, rivals. Their names get your colour.
- Hotkeys for every widget and for "Next profile". Each widget can be limited to
  Practice / Qualifying / Race sessions. Garage cover hides your setup on stream.
- 14 more fonts (33 in total).

Start
-----
1. Extract the whole zip to a folder (for example Documents\LTH Overlays).
   Do not run the .exe from inside the zip.
2. Run "LTH Overlays.exe". The Control Center opens with a short tutorial (pick a
   starting layout: Simple, Single monitor or Triple monitor) and the LTH icon appears
   next to the clock. The last tutorial step asks whether to start with Windows (then it
   starts quietly and sleeps until iRacing is running). Change it any time in
   Control Center > General > Start with Windows.
3. Start iRacing. Overlays appear whenever iRacing is running: on track, in a replay,
   or spectating. Closing the Control Center does not stop the overlays. Click the
   L icon to open it again. "Quit LTH Overlays" is in the tray menu and at the bottom
   of the Control Center.

IMPORTANT: run iRacing in "Borderless window" or "Windowed" mode.
In exclusive fullscreen no overlay program can draw on top of iRacing.

Updating
--------
Quit the old version first (tray icon > Quit), then extract the new zip over the old
folder or into a new one. Your layout and settings are kept (they live in
%APPDATA%\LTH Overlays). New widgets start switched off.

Control Center
--------------
- Widgets: switch widgets on or off, search, click one for all its settings with a live
  preview. Everything applies immediately.
- Layout: all your monitors in small. Drag widgets to move them (also from one monitor
  to another), drag the corner or the edges to resize, arrows nudge by 1 px (Shift: 10 px).
  Double-click opens the settings. "Presets" gives ready layouts for one or three screens.
- Profiles: separate layouts for Race, Qualifying and Practice (switch automatically),
  plus your own. "Share" gives a short code to paste in Discord, or a .lthlayout file.
  Others use "Import layout" (or drop the file on the Control Center). It is added as a
  new profile and scaled to their screen.
- Appearance: 10 themes (incl. LTH), 33 fonts, outline, single colours and car class colours.
- Drivers: tag friends / teammates / rivals (by iRacing ID or from the current session), or add
  the LTH team / Lithuanian iRacing Hub lists in one click.
- Records: personal bests per car and track.
- Telemetry: session report and lap comparison, import / export .lthlap files.
- Stream: OBS browser source URLs (Copy button for each widget or the whole layout).
- Hotkeys, General (startup, timing, track maps), Performance, Diagnostics.

On screen
---------
Ctrl+Shift+E turns edit mode on or off (also the "Edit layout" button):
- drag a widget to move it; it snaps to screen edges and other widgets;
- drag a corner to scale the whole widget;
- drag the left / right edge to change the width;
- drag the top / bottom edge to change the height. Tables (Standings, Relative,
  Lap history) then show as many rows as fit. Double-click: automatic height again;
- Ctrl + mouse wheel changes the size;
- click the Settings button on a widget (or right-click it) to open its settings;
- the bar at the top of the screen has Done and Control Center buttons.
Press Ctrl+Shift+E again to lock the layout. The mouse then passes through the
overlays to iRacing, and they never take keyboard focus.
Ctrl+Shift+H hides or shows all overlays at once.
Ctrl+Shift+R shows the next Rain Master tip. All hotkeys can be changed (Control Center >
Hotkeys).

Rain Master: short calls above the Weather widget when conditions change (WET TYRES,
HIDDEN WATER, PUDDLES ON TRACK...) and a Rain Master widget with the explanation while
driving and the full list of tips for the current conditions when you stop. Tips by
Regis / LTH Racing. The iRacing rain model changes every season, so track-specific tips
may not always match.

Standings in multiclass races show your class in full (or Top N + around you) and the
top 3 of every other class. Change both in Widgets > Standings.

Track map: the outline is recorded from your first clean lap on a track and saved, so
from then on it is there from the start. Until then cars are shown on a circle.

OBS
---
Control Center > Stream > Enable. Then in OBS: Sources > + > Browser, paste a URL.
"Whole layout" URLs: set the source to your monitor resolution (for example 1920 x 1080).
The server listens on 127.0.0.1 only, so nothing outside this PC can reach it.
Add ?demo=1 to a URL to see sample data while iRacing is closed.

Stream chat
-----------
Widgets > Stream chat: enter your Twitch channel and / or your YouTube live link or
@channel. Read-only, no login. Twitch uses its official anonymous chat. YouTube has no
key-free official way, so it reads the same chat feed as the youtube.com pop-out chat;
if YouTube changes it, the widget shows "YouTube: error" until the next update.

Telemetry files
---------------
Your best lap per car and track is saved automatically in
%APPDATA%\LTH Overlays\laps. Laps are recorded only for your own car while you drive
(30 Hz, or 60 Hz in Telemetry settings). A .lthlap file is a small zip (about 40 KB)
with the lap data. It contains no code.

Windows "protected your PC" message
-----------------------------------
This build is not code-signed yet, so Windows SmartScreen may show
"Windows protected your PC" the first time. Click "More info" > "Run anyway".
It only happens once per version. The program needs no administrator rights. It
downloads only LTH updates and the Studio part, both when you click. The only thing it
writes outside its own folder is your settings (%APPDATA%\LTH Overlays) and, if "Start with Windows" is on, one standard
entry in the Windows startup list (HKEY_CURRENT_USER\...\Run, the same place Discord or
Steam use). Older versions used a small script in the Startup folder; 0.4 removes it.

Diagnostics (if gaps look wrong)
--------------------------------
Run "LTH Diagnostics.exe" (or Control Center > Diagnostics) while you are in an iRacing
session. It records 10 minutes of timing data (Ctrl+C stops earlier) and writes
lth_recording_<date>.npz and a .txt report next to the program.
Send both files to the LTH team.

Performance
-----------
Control Center > Performance shows the overlay's own CPU and RAM use. The timing engine
runs at 20 Hz, widgets only redraw when a number they show changes, each widget has its
own refresh rate, and the process runs at "Below normal" priority so iRacing always comes
first. Inputs (and Dash / Delta bar with "Smooth" on) draw straight from telemetry at up
to 60 fps; turn Smooth off or pick 30 fps on a slower PC.

Fonts: Inter, Geist, Manrope, Outfit, Sora, Figtree, Plus Jakarta Sans, Red Hat Display,
Rubik, Montserrat, Space Grotesk, Kanit, Titillium Web, Saira, Barlow, Chivo, Oswald,
Roboto Condensed, Archivo Narrow, IBM Plex Sans Condensed, Teko, Sofia Sans, Encode Sans,
Exo 2, Russo One, Rajdhani, Chakra Petch, Oxanium, JetBrains Mono (SIL Open Font License,
see app\lth_overlays\data\fonts and app\lth_overlays\data\ui).
Country flags: github.com/hampusborgos/country-flags (public domain, see
app\lth_overlays\data\flags\LICENSE-country-flags.txt). FlairID to country table based on
irDashies (MIT).
