<div align="center">

# Forge Master Companion

**A Windows app for the mobile game Forge Master: Idle RPG. It reads your screen, tells you which gear is worth keeping, and can do the forging for you.**

[Download for Windows](../../releases/latest) · [Report a bug or an idea](../../issues/new) · [How it decides](#how-it-decides)

![Forge Master Companion, My profile page: every worn item, pet and mount with a score for how well it fits the build](docs/my-profile.png)

</div>

Forge Master Companion is for [Forge Master: Idle RPG](https://apps.apple.com/app/id6746636289) by Lessmore, the one where you start in the Stone Age and forge your way up. Before version 1.8 the app was called Forge Master Helper.

I made it because I was too tired to keep watch of the game when rolling for stats. So now it does the watching.

It connects to your phone or emulator over adb, takes screenshots, reads the numbers on them, and taps the same buttons you would. It doesn't touch the game's files, memory or network traffic.

> [!WARNING]
> **You can lose your account.** Lessmore's [terms of service](https://lessmore.games/terms-of-service/) rule out bots and unauthorised third-party software, and say accounts can be suspended or deleted for it. This app taps the screen for you. Use it knowing that, and not on an account you couldn't stand to lose.

## What it does

**Auto forge and auto equip.** It opens the pile, compares each item with what you're wearing, equips the better one and sells the rest. In *Only advise* mode it judges the items you open and leaves the choice to you.

**Finds your best build.** *Scan and recommend* reads your gear, pets, mount and stats, then simulates main quest battles to find which roll to replace first and whether you should go ranged or melee.

**Scores your gear, pets and mounts.** Every one of them gets a percentage, either for how high it rolled or for how well it fits your build.

**Runs missions, dungeons and the other daily stuff.** It joins missions while it's open. One button goes through the offline reward, eggs, research, the forge upgrade, dungeons and league challenges. It never presses a button with a gem price.

**Tracks drop rates and timers.** You get your real drop rates next to the official forge odds, power over time, timers for eggs and research, and Windows or Discord notifications.

| Equip helper | Best build |
| --- | --- |
| ![Equip helper: the substats to keep, and what happened to each item](docs/equip-helper.png) | ![Best build: which substats to swap first](docs/best-build.png) |
| **Session report** | **Progress** |
| ![Session report: drop rates next to the official odds](docs/session-report.png) | ![Progress: power, main quest, damage and health over time](docs/progress.png) |

<sub>The account in these pictures is made up.</sub>

There are also pages for forge odds, the tech tree, ascension and preset builds, in a light and a dark look. The app itself is in English.

## Getting started

You need 64-bit Windows 10 (1809 or later) or Windows 11.

1. **Get an Android emulator to run the game on your PC**, for example [BlueStacks](https://www.bluestacks.com/apps/strategy/forge-master-on-pc.html). Set its screen to portrait, 1080x1920, which is what the app has been used with most. An Android phone on a USB cable should work too.
2. Install Forge Master: Idle RPG in the emulator from the Play Store, sign in and set the game to English. Scanning only recognises English names.
3. Turn on adb, which lets the app see the screen and tap. In BlueStacks it is called [Android Debug Bridge](https://support.bluestacks.com/hc/en-us/articles/23925869130381-How-to-enable-Android-Debug-Bridge-on-BlueStacks-5) and is under *Settings > Advanced*. On a phone, turn on *Settings > Developer options > USB debugging* and accept the prompt.
4. Download the zip from the [latest release](../../releases/latest) and extract it to a normal folder such as Documents.
5. Open `ForgeMaster.exe` (or `ForgeMaster.bat`, which does the same) and press the round arrow at the top. If your emulator doesn't show up, choose *Connect by address* in the menu beside it. The address is usually `127.0.0.1:5555`.
6. In the game's Auto Forge window, tick *Continue forging when target equipment is found*.
7. Start with **Only advise**. Open a few items yourself and check that the app reads them correctly.
8. Go to the game's main screen and press **Start**.

From version 1.2 the app updates itself: when a new version is out, a bar at the top says so, and **Update now** downloads it and opens it.

Python and adb are included, so there is nothing to install. Windows may warn you about the download because it isn't signed: *More info*, then *Run anyway*.

> [!CAUTION]
> Selling can't be undone. The app sells everything it doesn't equip, so check your settings before you let it run. If it can't read an item, it stops.

## How it decides

*Rarity first* is on by default: an item of a higher age replaces a lower one whatever its substats, and never the other way round. Between two items of the same age, there are three ways to choose:

- **Smart** adds up the rolls of the substats you ticked, each as a share of its maximum. The higher total wins. You can set a target per substat, and once you reach it, more of that substat counts for nothing.
- **Minimum perfection** asks for ticked substats that roll at least as high as the slider says, and the item still has to beat yours.
- **Best for my build** estimates what the swap does to your damage and survival. It turns down gains under 3%, which is about as far as the estimate can be off.

## Good to know

- It has mostly been used on an emulator at 1080x1920. If a screen looks different on your phone, please press **Report or idea** at the top of the app, or open an issue.
- Build advice and win chances are estimates. The battle engine is a community rebuild, not the game's own code.
- Your settings and scans stay on your PC. The app sends a Discord message only if you paste in a webhook address. It asks GitHub whether there is a new version, which you can switch off in Settings. *Report or idea* only opens GitHub in your browser with your text filled in, and you send it from there.
- Bug reports are saved as zips next to the app. They contain screenshots of your game, so look inside before you attach one to a public issue.

## Running from source

Needs Python 3.11 or newer.

```
pip install -r requirements.txt pytest
python -m forge_master
python -m pytest
```

[How it works inside](docs/internals.md) covers the design, the Windows build and what to rerun after a game update.

What changed in each version is in the [changelog](CHANGELOG.md).

## Credits

- [forge-master-auto-equip](https://github.com/KarahanKARA/forge-master-auto-equip) by KarahanKARA. This app started from its code: how it talks to the phone, reads the screen, and loops through the items, and the first version of the window. That code is KarahanKARA's and has no open source licence.
- [Forge Master Calculator & Wiki](https://github.com/1vcian/fm) by 1vcian, for the formulas, game data and battle engine (MIT).
- [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) and [RapidOCR](https://github.com/RapidAI/RapidOCR) for the text recognition models (Apache 2.0).

Forge Master Companion is an unofficial fan project and has nothing to do with Lessmore. Forge Master, its artwork and its data belong to their owners.

This is not an open source licence: please ask before you reuse the code. [LICENSE](LICENSE) has the details.

Made by [Jim](https://github.com/jiims). If it saves you some tapping, a star helps other players find it.
