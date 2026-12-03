# Duosida EV Charger

<!-- ha-marketplace:exclude-start -->
[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=americodias&repository=duosida-ha&category=integration)
<!-- ha-marketplace:exclude-end -->

Connect Home Assistant to Duosida EV wall chargers over your local network, without the cloud.

Follow your charging sessions: see when the car is charging, how much power it draws, and how much energy each session delivered. Start and stop charging, and change the maximum charging current, for example to follow your solar production. Add the charger's energy counter to the Energy dashboard, or get notified when the car stops charging.

## Supported devices

The following device is known to work with this integration:

- Duosida Mode3 32 A wall charger (SmartChargePI), single-phase, firmware V2.5

Other Duosida chargers that the Duosida app controls in local mode use the same protocol and may also work.

## Prerequisites

- Home Assistant 2026.11 or newer.
- The charger is connected to the same local network as Home Assistant.
- Home Assistant can reach the charger on TCP port 9988.
- To find the charger with a network search, UDP broadcasts on port 48899 must reach it. Otherwise, you need its IP address. You can find it in your router's list of DHCP clients.
- The Duosida app is not connected to the charger in local mode. The charger accepts one local connection at a time.

Reserve the charger's IP address in your router's DHCP settings, so the address stays the same.

## Installation

<!-- ha-marketplace:exclude-start -->
1. Select the **Open your Home Assistant instance** button at the top of this page. It opens this repository in the Marketplace of your Home Assistant, or in HACS on versions before 2026.11.
2. Confirm that you want to add the repository, then download the integration.
3. Restart Home Assistant.

Without the button, add `https://github.com/americodias/duosida-ha` as a custom repository of type **Integration**, then download the integration. To install by hand, copy `custom_components/duosida_ev` into the `custom_components` folder of your Home Assistant configuration, and restart.
<!-- ha-marketplace:exclude-end -->

## Setup

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=duosida_ev)

Go to **Settings** > **Devices & services**, select **Add integration**, and search for **Duosida EV Charger**. Then choose how to find the charger:

- **Search the network**: Home Assistant sends a broadcast on each of its network adapters and lists the chargers that answer. Chargers that are already set up are not listed.
- **Enter the IP address**: For a charger that the search cannot reach, for example one on another subnet. Host names are not supported.

The integration has one option, under **Configure**:

- **Charging switch debounce**: How long, in seconds, the **Charging** switch keeps the state you asked for after a command, while the charger changes state. The default is 30 seconds.

## Entities

The integration creates one device per charger, with its model, firmware version, and serial number.

### Sensors

- **Status**: The charger's state:
  - **Available** (`available`): No vehicle is plugged in.
  - **Preparing** (`preparing`): A vehicle is plugged in, and charging has not started yet.
  - **Charging** (`charging`): The vehicle is charging.
  - **Suspended by the vehicle** (`suspended_ev`): The vehicle is plugged in, but it is not drawing power, for example because its battery is full.
  - **Suspended by the charger** (`suspended_evse`): The charger is not offering power to the vehicle.
  - **Finishing** (`finishing`): The charging session has stopped, and the vehicle is still plugged in.
  - **Reserved** (`reserved`): The charger is reserved.
  - **Inoperative** (`inoperative`): The charger cannot start a charging session.
  - **Faulted** (`faulted`): The charger reports a fault.

  Automations use the value in parentheses; the UI shows the translated name.
- **Voltage**: Line voltage in volts (V).
- **Current**: Charging current in amperes (A).
- **Power**: Charging power in watts (W).
- **Session energy**: Energy delivered during the current charging session in kilowatt-hours (kWh). It goes back to 0 when the vehicle is unplugged.
- **Session start**: When the current charging session started. The value is unknown while there is no session.
- **Total energy**: The charger's energy counter in kilowatt-hours (kWh). Use this sensor when adding the charger to the Energy dashboard.

Diagnostic sensors:

- **Temperature**: Temperature inside the charger in degrees Celsius (°C).
- **Control pilot voltage**: Voltage of the control pilot signal in volts (V). It is about 12 V with no vehicle, 9 V with a vehicle plugged in, and 6 V while charging. Disabled by default.

### Charging control

- **Charging** (binary sensor): On while the vehicle is charging.
- **Charging** (switch): Starts and stops charging.
- **Start charging** and **Stop charging** (buttons): The same commands, for dashboards and scripts.
- **Max charging current**: The maximum current the charger offers the vehicle, from 6 to 32 A. It is read from the charger, so changes made in the Duosida app show up too. It is unknown until the charger answers the first read, or until you set it.

If the charger rejects a command, or the connection is down, the action fails with an error.

### Settings

These configuration entities are disabled by default. The charger does not report them back reliably yet, so each one shows the last value set from Home Assistant, and is unknown before that. The integration never sends a setting on its own, for example when Home Assistant starts.

- **Direct mode**: Plug and charge: charging starts when a vehicle is plugged in.
- **Stop session on vehicle disconnect**: The charging session ends when the vehicle is unplugged.
- **LED brightness**: 0 (off), 1 (low), or 3 (high). The charger does not accept 2; the slider sends 1 instead.
- **Max voltage**: Over-voltage limit, from 265 to 290 V.
- **Min voltage**: Under-voltage limit, from 70 to 110 V.

To use an entity that is disabled by default, enable it from the charger's device page.

## Upgrading from 1.x

Version 2.0 changes some entities. Entity IDs and history are kept.

- **Status values are new.** Update automations and templates that compare the status:

  | 1.x | 2.0 |
  |---|---|
  | `Available` | `available` |
  | `Preparing` | `preparing` |
  | `Charging` | `charging` |
  | `SuspendedEV` | `suspended_ev` |
  | `Cooling` | `suspended_evse` |
  | `Finished` | `finishing` |
  | `Holiday` | `reserved` |
  | `Unknown` | `unknown` (no value) |
  | — | `inoperative`, `faulted` |

- **Session time is replaced by Session start**, a timestamp. A duration changed only because time passed. For the duration of a session in progress, use a template such as `{{ now() - states('sensor.duosida_ev_charger_session_start') | as_datetime }}`.
- **Removed:** the Model, Manufacturer, and Firmware sensors (they are on the device page), and the L2/L3 voltage and current sensors, which never had values.
- **Entity names are translated** into the language of your Home Assistant. Names you changed yourself stay.
- **Device ID:** 1.0 manual setups stored a placeholder device ID. On the first connection after the upgrade, the integration moves the entry, its entities, and its device to the charger's own ID. From then on, if another Duosida charger answers at the charger's address, the integration reports it instead of showing its data.
- The setup form has no port field: the charger always uses port 9988.

## Automation examples

### Notify when the car stops charging

```yaml
alias: "Notify when the car stops charging"
triggers:
  - trigger: state
    entity_id: sensor.duosida_ev_charger_status
    from: "charging"
actions:
  - action: notify.send_message
    target:
      entity_id: notify.my_device
    data:
      message: >
        The car stopped charging after
        {{ states('sensor.duosida_ev_charger_session_energy') }} kWh.
```

### Follow the solar production

Set the charging current from the power your solar panels produce, between 6 and 32 A.

```yaml
alias: "Charge with solar power"
triggers:
  - trigger: state
    entity_id: sensor.solar_power
conditions:
  - condition: state
    entity_id: sensor.duosida_ev_charger_status
    state: "charging"
actions:
  - action: number.set_value
    target:
      entity_id: number.duosida_ev_charger_max_charging_current
    data:
      value: >
        {{ [6, [(states('sensor.solar_power') | float(0) / 230) | round(0, 'floor'), 32] | min] | max }}
    continue_on_error: true
```

## Data updates

The integration keeps a connection open to the charger, and the charger pushes its status to Home Assistant about every 10 seconds.

If the connection drops, or stays open without a status for a minute, the integration reconnects. The charger keeps a closed connection busy for about 30 seconds and refuses connections that come too quickly, so the integration waits about 35 seconds after a connection ends, and 1 to 5 minutes between failed attempts. The maximum charging current is read once per connection and then every 10 minutes.

## Known limitations

- The charger accepts one local connection at a time. While Home Assistant is connected, the Duosida app cannot connect to it in local mode, and neither can other software.
- The settings other than the maximum charging current are not read from the charger yet.
- **Voltage** and **Current** are reported for one phase. Three-phase chargers have not been tested.
- **Total energy** is the charger's own counter, and it starts again from 0 when the charger loses power. The Energy dashboard counts this as a meter reset, so the energy already recorded is kept.

## Troubleshooting

### "No chargers found on the network"

The search uses a broadcast, which only reaches devices on the same network as Home Assistant. Routers do not forward broadcasts from one network to another, and a Home Assistant container without host networking cannot send them to your network.

1. Make sure the charger is powered on and connected to your network.
2. Add the integration again, and select **Enter the IP address**.

### "Failed to connect", or the entities are unavailable

The charger accepts a single local connection. It refuses Home Assistant while another app is connected, and it can refuse new connections for several minutes after a connection ended abruptly.

1. Make sure the charger is powered on, and that Home Assistant can reach it on TCP port 9988.
2. Close the Duosida app if it is connected to the charger in local mode, and stop any other software that connects to the charger.
3. Wait a few minutes. Home Assistant keeps retrying.
4. If the charger still refuses connections, switch it off at its circuit breaker for a minute, then switch it back on.

### "Another charger answered at this address"

The charger's IP address changed, and another Duosida charger now uses its old address.

1. Reserve the charger's IP address in your router's DHCP settings.
2. Add the integration again, and select **Search the network** or **Enter the IP address** with the charger's new address. Home Assistant recognizes the charger and updates the address of the existing entry.

### Debug logs

To see what the integration and the library do, add this to your `configuration.yaml` and restart:

```yaml
logger:
  logs:
    custom_components.duosida_ev: debug
    duosida_ev: debug
```

When you [open an issue](https://github.com/americodias/duosida-ha/issues), include your Home Assistant version, the integration version, the charger model and firmware, and the relevant log lines. Remove the charger's serial number and your IP addresses first.

## Removing the integration

Go to **Settings** > **Devices & services**, select **Duosida EV Charger**, and delete the entry. Home Assistant closes its connection, and the charger accepts connections from the Duosida app again. Then remove the integration from the Marketplace or HACS, or delete its folder.

## Credits

- Built on the [duosida-ev](https://github.com/americodias/duosida-ev) Python library.
- Inspired by [jello1974/duosidaEV-home-assistant](https://github.com/jello1974/duosidaEV-home-assistant).

## License

MIT. See [LICENSE](LICENSE).
