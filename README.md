# SP530E LED Controller for Home Assistant

Controls a BTF-Lighting / BanlanX SP530E over the local network, without cloud and with
the original firmware, when the controller is **powered through a relay** that Home
Assistant already controls.

Relay and controller become a single light:

- **on** closes the relay, waits for the controller to join the network, then applies
  brightness, color, white or effect;
- **off** opens the relay;
- if somebody uses the wall switch, the light follows.

## Limits

- Only one kind of strip is accepted: `0x8E`, "SPI RGBCCT (2)", the only one tried on a
  real controller (firmware V2.0.08).
- One effect, the red and blue wave.
- Color temperatures are nominal: the controller knows a cold/warm mix, not kelvins.
- The controller serves one client at a time. The integration closes the connection after
  every exchange, but an open vendor app can still get in the way.
- The strip configuration (type, color order, behavior at power on) is never written.
  Set it in the vendor app.

## Installation

1. Give the controller a fixed IP address.
2. Copy `custom_components/sp530e` into the `custom_components` folder of Home Assistant,
   or add this repository to HACS as an integration, then restart.
3. Settings → Devices & services → Add integration → *SP530E LED Controller*. Enter a
   name, the address and the relay.

Home Assistant must be able to open TCP port 8587 on the controller.

## Tests

```
python -m pytest
```

They need `pytest-homeassistant-custom-component`.

## Credits

The packet layout and the command numbers come from the work of the
[UniLED](https://github.com/monty68/uniled) project. The code here is new.
