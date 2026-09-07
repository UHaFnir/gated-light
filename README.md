# Gated Light

Some smart bulbs sit behind a regular wall switch or a smart plug. That's great for saving power, but it comes with a small headache: your bulb only exists as a smart device when the switch is actually on. Flip the switch off, and Home Assistant sees a bulb that's just... gone. Flip it back on, and your bulb might not turn on at all, or it might come back at some random brightness, because it's the bulb itself deciding what to do — not you.

Gated Light fixes that. It looks at your relay (the switch or plug) and your bulb together, and gives you back a single, normal-looking light in Home Assistant. You dim it, you turn it on and off, you use it in automations — exactly like any other light. Behind the scenes, Gated Light quietly makes sure that turning the switch back on actually turns the light on too, without ever touching the settings you've chosen on the bulb itself.

## Why you'd want this

- **One light instead of two confusing entities.** Instead of juggling a switch and a bulb that only shows up sometimes, you get one light that's always there and always behaves the way you'd expect.
- **No more "I flipped the switch and nothing happened."** If the bulb doesn't wake up on its own after power comes back, Gated Light gently turns it on for you — no settings changed, no brightness forced, just "on."
- **Your bulb's own settings stay untouched.** If you've already told your bulb what to do when it powers up, Gated Light leaves that alone. It only steps in when nothing happens on its own.
- **A double flip becomes a shortcut.** Turning the switch off and on twice quickly is treated as a deliberate gesture — handy for saying "no really, I want the light on now," for example to override an automatic lighting schedule.

## Installing it

The easiest way is through [HACS](https://hacs.xyz/), the community app store for Home Assistant:

1. Open HACS in your Home Assistant sidebar.
2. Click the three dots in the top right corner and choose "Custom repositories."
3. Paste in this page's address, pick "Integration" as the category, and confirm.
4. Find "Gated Light" in HACS and install it.
5. Restart Home Assistant when it asks you to.

Prefer to do it by hand? Download this repository, and copy the folder `custom_components/gated_light` into the `custom_components` folder of your Home Assistant setup. Restart Home Assistant afterwards.

## Setting it up

1. Go to **Settings → Devices & Services → Add Integration** and search for "Gated Light."
2. Give it a name — this becomes the name of your new light.
3. Pick the switch or plug that cuts the power (the "relay"), and the bulb (or bulbs) behind it.
4. Confirm, and that's it — your new light shows up right away.

You can always come back later and change the relay, the bulbs, or any of the options below, from the integration's settings page.

## What you get

A single light that behaves like any other dimmable light in Home Assistant: it turns on, turns off, dims, and shows up in your dashboards and automations just like the smart bulb would on its own — except it now also reacts properly to the wall switch or plug.

## A few extra touches

- **"Turn the light on if the bulb stays off."** Switched on by default. If the bulb doesn't wake up by itself after the power comes back, Gated Light turns it on for you. It never sets a brightness or color — that part is still entirely up to the bulb (or to whatever you've configured on it). If the bulb does come on by itself, Gated Light doesn't touch it at all. You can turn this off if you'd rather have full manual control.
- **"Switching on twice goes to full brightness."** Also on by default, and tucked away under Advanced Settings. Flip the switch off and on twice in a row, and the light jumps to full brightness — a clear, physical way of saying "I want it bright, right now," for example to cancel out an adaptive lighting schedule for the evening. Turn this off and a double flip behaves just like a single one.
- **Showing the relay and the bulbs as part of the light.** Two more optional settings let you display the real switch and the real bulb(s) inside the light's control panel, the same way a group of lights would show its members. Nothing extra is created — you're just given a shortcut to the underlying devices when you need it.
- **A "switched on twice" trigger for your own automations.** The double-flip gesture above is also available as a device trigger, so you can use it to build your own automations — for instance, telling an adaptive lighting setup to back off for the evening whenever you deliberately flip the switch twice.

## Contributing

Issues and pull requests are welcome.

```bash
python -m pytest tests/ -q     # run the test suite
python -m ruff check custom_components tests   # lint
```

Licensed under the [MIT License](LICENSE).
