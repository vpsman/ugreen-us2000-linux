# Field notes from one 12 V SBC

## Solid white LED, no DC output

The SBC shut off while the adapter was still on mains. Bypassing the UPS brought the board up immediately. The UPS button was solid white. On the [US2000 P/N 95792 manual's LED chart](https://cdn.shopify.com/s/files/1/0638/9245/5505/files/72W_DC_UPS.pdf?v=1785318524), that means mains mode and at least 95% charge. It cannot tell you whether the load is receiving power.

A full power cycle restored output on this unit. If the host is running, shut it down cleanly first. **Never do this during a firmware transfer.**

1. Disconnect the load from DC OUT, unplug USB data and disconnect DC IN.
2. Hold the UPS button for ten seconds to turn it off.
3. Reconnect the correct DC supply to wake the UPS. Restore the load and USB connections when ready for the host to start.

The adapter in this case was rated 12 V, 60 W (5 A). The manual lists a 12 V, 6 A input for P/N 95792. Check the UPS input rating before choosing an adapter. Confirm that your board accepts 12 V DC, that the connector and polarity match, and that the board and peripherals stay within the UPS output rating.

The reset does not identify the cause. Overload, light-load behaviour and firmware were never isolated. If it happens again, move critical workloads to reliable power and contact UGREEN. An [independently powered USB logger](firmware.md#read-the-ups) may help capture the last readings before a dropout.

## How long did it last?

The battery fell from 100% to 43% over 90 minutes. At that average rate, the estimated time from full to a 20% reserve was `90 × 80 / 57 ≈ 126 minutes`. The actual observation was a clean shutdown near 20%. The exact shutdown time was not recorded.

Treat that as a rough estimate for one workload. Charge gauges can be nonlinear. Measure with your own disks, guests and normal peak load, and leave enough reserve for a slow shutdown.

## Why the board stayed off

After the first low-battery shutdown, reconnecting mains left the board off even though auto power-on was enabled. The host had halted but the UPS had never been told to cut output. The [late poweroff hook](nut.md#restore-power-after-an-outage) completed that sequence. Check boot services and power return independently. A green status in NUT alone cannot verify either one.
