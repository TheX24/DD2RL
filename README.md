# DD2RL

Use a DrunkDeer magnetic keyboard as an Xbox 360 controller. Press a key a little and the stick moves a little. Press it all the way for full throttle.

![The DD2RL window: an Xbox controller with a keycap on each control](assets/window.png)

DD2RL is short for DrunkDeer to Roller. It runs on Linux and Windows. It is not made by DrunkDeer.

## Linux setup

You do steps 1 to 3 once.

1. Download DD2RL:

   ```bash
   git clone https://github.com/TheX24/DD2RL.git && cd DD2RL
   ```

2. Install the packages (Fedora names):

   ```bash
   sudo dnf install python3-evdev python3-hidapi python3-pyside6
   ```

3. Let DD2RL use the keyboard without root:

   ```bash
   sudo install -m644 packaging/70-dd2rl.rules /etc/udev/rules.d/ && sudo udevadm control --reload && sudo udevadm trigger --subsystem-match=input --subsystem-match=hidraw --subsystem-match=misc
   ```

4. Start DD2RL:

   ```bash
   python3 DD2RL.pyw
   ```

Step 3 also lets any program you run read what you type on the DrunkDeer keyboard. To undo it, delete `/etc/udev/rules.d/70-dd2rl.rules`.

## Windows setup

Version 2.0 has not been tested on Windows yet.

1. Install Python 3.
2. On GitHub, select **Code**, then **Download ZIP**, and unpack the file.
3. Install the packages:

   ```bash
   pip install hidapi vgamepad keyboard PySide6
   ```

4. If the ViGEmBus driver installer opens, accept it.
5. Double-click `DD2RL.pyw`.

If mapped keys still type in your game, run DD2RL as administrator.

## Play

1. Pick your game at the top left.
2. Press **End** to turn the controller on. You can also click the switch at the top right.
3. Press **End** again to get your keyboard back.

While the controller is on, the game does not see the mapped keys or the on/off key. All other keys type as usual.

## Set up a game

| To | Do this |
| --- | --- |
| Add a game | Click **New game…**. It starts as a copy of the game on screen. |
| Map a key | Click a control, then press the key. |
| Remove a key | Right-click its control. |
| Rename or delete a game | Click **⋯**. |
| Change the on/off key | Click the **On/off key** keycap, then press the new key. |

Changes save by themselves.

The keycaps sink and fill as you press, even while the controller is off. The ruler at the bottom shows the depth in millimetres. Drag its two handles:

| Handle | What it does |
| --- | --- |
| Ignore below | Shallower presses do nothing. Move it right if a resting finger moves the stick. |
| Full press | The depth that counts as 100%. Move it left for more sensitive keys. |

Sticks and triggers follow the depth. Buttons press at 2.0 mm.

## Keyboards

Only the G75 has been tried on real hardware. The other models come from DrunkDeer's web driver.

| Model | Notes |
| --- | --- |
| G75, G75 JP | |
| G65, G65 Lite | |
| G60 | It has no End or arrow keys. Choose another on/off key first. |
| A75, A75 ISO, A75 Pro, A75 Ultra, A75 Master, X60 | Choose another on/off key first, because DD2RL does not know where End is. Keys in the right-hand column show as `#14`, `#35` and so on. They work as inputs, but the game still sees them as typing. |

## Problems

| Problem | What to do |
| --- | --- |
| A key does the wrong thing, or nothing | Run `python3 DD2RL.pyw --keys` and press the key. It shows the name DD2RL reads and how deep you pressed. |
| "This model is not supported yet" | [Open an issue](https://github.com/TheX24/DD2RL/issues) with the ID from the message. |
| The window says to run the Linux setup command | Do steps 2 and 3 of [Linux setup](#linux-setup), then restart DD2RL. |
| A trigger never reaches 100% | Move the **Full press** handle left. |

## Profiles

Each game is one JSON file in `~/.config/dd2rl/profiles` (Windows: `%APPDATA%\dd2rl\profiles`). Config files from DD2RL 1.x also work: copy them into that folder.

To open a game directly, run `python3 DD2RL.pyw --profile "Forza Horizon 6"`.

## Work on DD2RL

| Folder | What is in it |
| --- | --- |
| `dd2rl/` | The program |
| `profiles/` | The games a new install starts with |
| `packaging/` | The Linux permission rule |
| `tests/` | Tests that need no keyboard and no root access |
| `assets/` | Pictures |

Run the tests:

```bash
python3 -m unittest discover tests
```

## License

GPL-3.0. See [LICENSE](LICENSE).
