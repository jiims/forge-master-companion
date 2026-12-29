# Forge Master Companion

One window for forging in Forge Master: Idle RPG. It reads your screen over adb and taps the buttons you
would; it does not touch the game's files, memory or network traffic.

| Page | What it does |
| --- | --- |
| **Equip helper** | Opens the items you forged, judges each one, equips the good ones and sells the rest. Or only tells you what it would do. |
| **Best build** | Scans your account and tells you whether to go ranged or melee, which rolls to replace first and when to switch. |
| **Ascension** | When to ascend pets, mounts, skills and the forge, what you lose at first and how long until you are ahead again. |
| **My build** | Your totals from the in-game profile card, used to judge items by what they do for your damage and survival. |
| **Forge odds** | Drop chances, hammers per item and upgrade cost for every forge level. |
| **Session report** | Items forged, sold and equipped, missions joined, and what dropped against the odds of your forge level. |
| **Progress** | Power, main quest, damage and health over time, and a list of upgrades. |
| **Timers** | Eggs, research and the forge upgrade, read from the game. Opens and starts eggs and research, and upgrades the forge, if switched on. |
| **Daily runs** | Dungeons (sweep or enter, and at which level) and league challenges, now or by themselves. |
| **Settings** | Light or dark look, notifications, and where the files are. |

## Start

1. On a phone: **Settings > Developer options > USB debugging**, plug it in, accept the prompt.
   On an emulator: switch on adb in its settings.
2. Open `ForgeMaster.exe` or `ForgeMaster.bat` and press the round arrow at the top. If an emulator does not show up, use **Connect by
   address** in the menu next to it with the address from its settings, usually `127.0.0.1:5555`.
3. In the game's Auto Forge dialog, set the filter you want and tick **Continue forging when
   target equipment is found**.
4. Try **Only advise** first: open an item yourself and check that the app reads it correctly.
5. Leave the game on its main screen and press **Start**.

Selling cannot be undone. Everything the helper does not equip is sold, except items it cannot
read: there it stops. Automated tapping may be against the game's terms, so use it knowing that.

## Your profile, pets, mounts, presets and tech

- **My profile**: from the game's main screen, *Scan my profile* opens each worn item, the worn mount
  and the three worn pets, reads them and closes them again. Every substat is shown as a percentage of its maximum, once as
  rolled and once counting only the substats ticked on the Equip helper page.
- **Pets and mounts**: *Scan my mounts* and *Scan my pets* open the list and then each
  one you can see; *Watch while I tap* taps nothing and reads whatever you open. Best first.
- **Preset builds**: the fan site's builds, how many rolls of each substat they use, and how many you
  wear. They are for maxed accounts.
- **Tech tree**: enter your levels and get the next upgrades by gain per potion or per hour.
  `forge_master/game/tech.py` documents how gains are estimated.

- *Scan my tech tree* on that page swipes through all three trees (`bot/tech_scanner.py`). A level belongs
  to a node by its row, because the game draws one step of the research order per row, and the percentage
  under the title has to agree. If it does not, nothing is saved.
- **My build**: *Read from the game* opens the profile card behind the small "i" (`bot/build_scanner.py`)
  and reads the totals and the whole list of substats.

Scanning (`forge_master/bot/scanner.py`) never taps while a card is open, except to close it, because
the buttons on a card upgrade the thing or take it off. If a card will not close, the scan stops. Names
are recognised in English only. What was scanned and researched is kept in `progress.json`,
in the settings folder of the user (`paths.py`).

## Missions, locking and rarity

- **Join missions** (bottom left, on by default) watches the main screen for the icon with three figures
  and a lightning bolt (`vision/rally.py`, `bot/missions.py`). It opens it, presses *Collect All* and
  *Join*, waits, presses *Dismiss* and joins the next. *Leave* is never pressed. While the equip helper
  runs it does the same, before any forging, and in the middle of a pile as well: the popup of an item
  leaves the icon in reach. Only an item worth equipping is equipped first. An item that nobody
  answers for 10 seconds, in advice mode or after Stop, is passed over as well: a mission is gone after a minute.
- **Lock good ones for me** (Pets and mounts, off at each start) waits for the Pets or Mounts list to be
  open, checks every unlocked one of the highest rarity in it and presses the open padlock of the good
  ones once. It checks again when the list changes. What is good: the substats ticked on Equip helper,
  each rolled at least 70% of its maximum; both numbers can be changed next to the switch.
- **Rarity first**: a higher age replaces a lower one whatever the substats, and never the reverse.
  Substats decide between equals. It can be switched off on Equip helper.

Never seen on a real phone so far: the closed padlock of an unworn pet, a fight in progress, the
rewards after *Collect All*, and how the Rallies screen is closed.

Missions also go first during scans, and beside the battles of Best build. While a long list is read the main
screen is visited every 20 seconds, because the icon only shows there. A fight and one tech tree (about half a
minute) are not interrupted.

"Use these swaps on the Equip helper" on Best build names parts and substats (`domain/swaps.py`). A named part is
only replaced by one with the new substat instead of the old one, before Rarity first is asked.

## Best build

**Scan and recommend** reads the worn items, mount, pets and the profile card, then fights main quest battles
near the furthest one your account can win, with the battle engine of the 1vcian site (`game/advisor.py`,
`tools/engine/advisor.ts`). For ranged and for melee it replaces one item roll at a time and measures how much
weaker the account could get and still win. That takes about 40 seconds on two cores.

- 100% is the account today, and differences under 5% count as a tie.
- New rolls are taken to be as good as yours are on average, and a weapon of the other kind to be of the same age.
- Pets and the mount stay as they are, and **Rarity first** is left as the player set it.
- What a fairy adds counts as long as the profile card shows it. Scan again when it leaves.
- These are estimates: the engine is not the game's own.

## Ascension, progress and Discord

- **Ascension** (`game/ascension.py`): the scan reads eggshells, clock winders, coins, the forge level and whether
  a summon level is the highest. How often a kind was ascended follows from its main stats (x50 each time).
  What you earn a day is typed in. The plan replaces what is worn by new
  things of one rarity at level 1 and takes the lowest rarity that is no weaker than today; the currency is what
  gives enough of them 4 times out of 5. Substats are taken to stay as good as they are. How a summon level below the
  highest looks in the game was not known, so that one may have to be typed in.
- **Progress** (`domain/history.py`) gets a point from every scan of the account, and the main quest battle also when
  the helper or the missions start with the main screen open. Readings within an hour are one point.
- **Discord** (`discord.py`): paste a channel's webhook URL in Settings, and pick what goes there: stopped or stuck, item equipped, item to review, egg ready, research done, forge upgraded. It goes there
  too. The URL is kept in `progress.json` in the settings folder. Whoever has it can post in the channel.

## Memory of the emulator

Measured on BlueStacks 5.22 (27 December 2026): each `screencap` leaves about 0.25 to 0.4 MB behind in `HD-Player.exe`,
raw or PNG, and nothing but a restart of BlueStacks frees it. Without this app it stayed flat. So whatever only waits takes a
picture every 5 seconds, or every second if the player picks that in Settings (`Live.watch_every`; `WATCH_PAUSE` in
`bot/missions.py` and `NO_LIST_PAUSE` in `bot/scanner.py` are what counts without a window). `memory.Watch` says when to
warn: with less than so many percent left of what Windows can give, or with more than so many GB in all programs of
`memory.EMULATORS` together. `_check_memory` in `ui/app.py` asks it, and writes the biggest programs to the log every 10 minutes. One case is not explained: 42.6 GB after a night, several times what was measured.

## Accessibility

`theme.use` takes the text size in percent, stronger contrast and the colours without green and red, and makes the look
from them. Font sizes in the style sheet follow by themselves; one written anywhere else has to go through `theme.px`, and
a fixed width or height that holds words through `theme.make_room`. `tests/test_accessibility.py` goes through every page at
every size for words that are cut, and for fields without a name for screen readers. A label names the field beside it with
`setBuddy`.

## Light and dark

Both looks use one font and one layout, so that nothing moves when the look changes. `test_nothing_moves_when_the_look_changes`
goes through every page for it. The tiles of *My profile* and *Pets & mounts* are the exception: they are built anew.

## Updates

`update.py` asks GitHub for the latest release and takes the asset that ends in `-windows.zip`. So a new version is out as
soon as a release with a higher number (`v1.3`) and that zip is published, and `__version__` in the zip has to be the same number.

`.github/workflows/release.yml` does that when a new `__version__` is merged into main: GitHub builds the zip and publishes it with the
text of `packaging/release-notes.md`, which has to be about that version.

1. The app downloads the zip to `update` in its own folder, compares the SHA-256 that GitHub gives, and unpacks it to `update/new`.
   A Python without packages goes to `update/run`, since Windows does not move a folder that a program runs from.
2. It starts `install.py` with that Python and closes. `install.py` waits for it to end, stops adb, renames the old folders to
   `update/old` and the new ones into their place, and opens the app. If one can't be moved, all go back. What it did is in
   `update.log` in the settings folder.
3. The new version removes `update`.

`ForgeMaster.exe` is the last to be replaced and may be left out, for example when a virus scanner holds on to it. It is a few lines of
C in `packaging/starter`, compiled in every build, and does what `ForgeMaster.bat` does. `ui/taskbar.py` makes it what the taskbar pins.

A private repository needs a fine-grained token of the player's with *Contents: read*. It is kept in `update.key` in the settings
folder, encrypted for the Windows account (DPAPI), and is not in `progress.json`, the log or bug reports. Never put a token in the
code or the zip. In a public repository, as it is now, no token is needed, and
Settings only shows the box for one when GitHub asks for it.

The update log in Settings comes from `news.py`. Every version needs an entry there and in `CHANGELOG.md`, with the same date; a test compares them.

## Reports and ideas

*Report or idea* at the top of the window (`feedback.py`, `ui/feedback_dialog.py`) opens GitHub's page for a new issue with the
text filled in, and the player sends it there. The app sends nothing itself: that would take a token that may write to the
repository. Windows cuts off addresses over about 2080 characters, so longer text goes to the clipboard. No label is set in the address,
because GitHub answers "not found" to whoever may not set one.

## Bug reports

`bug_report.py`. When something in `BUG_KEYS` (`ui/app.py`) comes up, or an error that nobody caught, the app writes a
zip to `bug reports` beside the application: what happened and where in the code, the log of this and the last session,
the last 200 taps (`device/blackbox.py`), the last 8 or 9 screenshots, and the settings. The same trouble gives one report until
the app is closed, 10 at most, and the newest 15 files stay. A crash of Python itself is noticed at the next start. The
Discord address and the name of the Windows account are left out, and nothing is sent. *Make a report now* in Settings
writes one by hand.

## Smart mode

One of the two ways of *I pick* on the Equip helper (`DecisionEngine._check_upgrade`), and the one at first. The rolls of the ticked substats
are added up for the new and for the worn item, each as a share of its maximum, and the higher sum wins. There is no
minimum roll. *Rarity first* and *Never replace* still come before it.
*Must include both substats* works in both ways: an item with a substat that is not ticked is sold, however well it
rolls. Without it one ticked substat is enough.

The other way, *Minimum perfection*, has the slider: an item needs ticked substats that roll at least that high, and still has
to beat the worn one.

### Targets

In smart mode every ticked substat can have a target for items, pets and mount together (`DecisionEngine._check_targets`,
`_wanted`). While a substat is short, the part of a roll that is still missing counts double. Once it is hit, more of it
counts for nothing, and no swap takes the total back under it. *Rarity first* goes before targets. The totals are those of
the scanned gear, and go on with every item that is put on.

*Best for my build* turns down a gain of less than 3%, which is within what the calculation can be off by, and one that
costs more survival than it gains damage, or the other way round.

## Do everything

One button (in the sidebar and on *Daily runs*) goes through offline reward, eggs, research, forge upgrade, dungeons and
challenges, in that order (`bot/everything.py`). It only runs when pressed, whatever is switched on or off elsewhere, and
leaves out what is not ticked. Missions are joined between the steps, a step that fails does not stop the next, and forging
is not started. The page then says what each step did, and what to improve next. A button with a gem price is never pressed.

## Eggs and research

Only missions are watched all the time. `bot/chores.py` opens a page of the game for nothing but what is switched on:
once at first, and again when its timer is over (`Whereabouts.due`, which outlives the workers). With **Hatch eggs** on it opens ready eggs and starts the first of the list, which is the
highest rarity. With **Research** on it collects what is done and starts the best upgrade of the Tech tree page that
the potions are enough for. Both are off at first. Only blue buttons with
known words are pressed (`vision/hatchery.py`), and the one that starts research, which shows a time and potions and no
word. Never one that costs gems. A window without such a button is closed, and its picture is kept in the diagnostics
folder. The windows are those of the real game (`tests/data/real_*.jpg`). **Not seen yet:** how a finished egg or node
looks. Any word in place of the time counts as finished, and both the word and the picture are tried.

With **Upgrade the forge** on it takes a finished upgrade and presses *Tier Up* while the coins last.
Each look is one step that ends on the main screen, so that missions can come in between.

`bot/dailies.py` uses up dungeon keys and challenge tickets when their icons have a red dot (`vision/dailies.py`).
Opponents are rated in `game/arena.py`: a guess at the chance to win from both power scores, times the stars.
The screens of a fight and of its result have not been seen yet: known words on blue buttons are pressed, a window
that stays still is closed by its X, and what is not known is kept as a picture in the diagnostics folder.

Timers are read with *Read from the game* on the Timers page, and by what is switched on for its own page. The number
on the anvil fills in Hammers on Forge odds. The sleeping hammer on the main screen opens the Offline Reward window,
whose rates tell what an hour away brings; it is only tapped when the forge is read with the button on Forge odds.

The equipped skills are told by their drawings on the Skills page (`vision/skill_icons.py`), and what they do is
worked out from their levels until their popups have been read.

## Game explorer

`bot/explorer.py`, started in Settings: opens each page and window that is known, keeps a picture of it and, in
`log.json`, the words on it with their places and what was tapped to get there. It taps ways in and out only, and
packs everything into `reports/explorer/ForgeMaster-screens-*.zip`.

## Skills, report, timers and notifications

- **Skills** (`game/skills.py`) are read with the profile card, or typed in on My build. Their numbers are
  taken as printed in the popup, assuming that those include level, ascension and the tech tree but not the
  Skill Damage and Skill Cooldown substats. One example from the game agrees with that.
- **Session report** (`domain/session.py`) counts an item once, also when its tap was lost and it was judged
  again. Only items the helper sees count: what the game's own auto forge sells first is missing, so high
  tiers look more common than they are.
- **Notifications** (`ui/alerts.py`) come while the app is open: when the helper stops by itself, when it has
  not got on for a minute, when it equips an item of your highest tier, and when a timer is done.

## When the connection is lost

While the equip helper runs, or missions or locking are on, the black "Connection Lost" page is tapped until
the game comes back (every 8 seconds at first, then up to a minute apart). The Offline Reward window that
follows is collected and closed, and forging starts from the main screen (`bot/reconnect.py`,
`vision/connection.py`). Both are recognised in English only. After two minutes without a connection there is a
notification.

## What changed against forge-master-auto-equip

* **It equipped or sold the item after the one it judged.** The screenshot that comes back with a
  tap often still shows the old popup. The loop judged it again and tapped again, and that second
  tap hit the next item. Now an item is answered once, the app waits until it is gone, and it
  looks again right before every equip.
* **Forged items were left lying in the pile.** The app tapped the middle of the screen, which is
  the fanned edge of the pile. Now it finds the front card, and opens waiting items before forging.
* **Items were judged unreadable and sold.** Only popups with exactly two substats on both items
  could be read. Items with one substat or none work now, and an unreadable item is never sold.
* **Good items lost to useless ones.** A perfect roll of a substat you never picked no longer
  counts in favour of the item you wear.
* A dialog the helper did not open itself is never confirmed.

## Development

    pip install -r requirements.txt pytest
    python -m pytest
    packaging/build_portable.sh OUTPUT_DIR      # Windows zip, built on Linux
    python tools/extract_game_data.py PATH_TO_FM   # after a game update
    python tools/extract_ascension_data.py PATH_TO_FM
    python tools/build_engine.py PATH_TO_FM        # the same; needs node

`tests/test_loop_against_a_game.py` plays the loop against a simulated game that animates, and
`tests/test_end_to_end.py` does the same with recorded screens and real OCR.

## Forge prices

Odds, prices and times come from the game's files (`game/data/game.json`). A player's table of all 50 levels (27 December 2026) has the
same prices and times, and the same odds but for rounding to one decimal. The gems for skipping a wait are only in that table
(`_GEMS` in `game/forge.py`). A gem is worth about 7 minutes at every level, so less waiting, through the tech tree, is taken to cost fewer.
