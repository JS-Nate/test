import asyncio
import time
import datetime as dt

from bleak import BleakClient, BleakScanner

from shared.bus import write_module_state

HR_CHARACTERISTIC_UUID = "00002a37-0000-1000-8000-00805f9b34fb"

TARGET_EMIT_HZ = 1.0
EMIT_INTERVAL = 1.0 / TARGET_EMIT_HZ

last_emit_t = 0.0
last_hr_value = None

device_name = None
device_address = None


def parse_hr(data: bytearray):
    if not data or len(data) < 2:
        return None

    hr_format = data[0] & 0x01

    if hr_format == 0:
        return data[1]

    if len(data) >= 3:
        return int.from_bytes(data[1:3], byteorder="little")

    return None


def publish_hr(hr_value: int):
    global last_emit_t

    now = time.time()
    if now - last_emit_t < EMIT_INTERVAL:
        return

    last_emit_t = now

    payload = {
        "ts": dt.datetime.utcnow().isoformat() + "Z",
        "module": "hr",
        "hr_bpm": int(hr_value),
        "device_name": device_name,
        "device_address": device_address,
        "source": "ble",
        "hz": TARGET_EMIT_HZ,
    }

    write_module_state("hr", payload)


def make_notify_handler():
    def _handler(sender: int, data: bytearray):
        global last_hr_value

        hr_value = parse_hr(data)

        if hr_value is None:
            return

        last_hr_value = hr_value
        publish_hr(hr_value)

    return _handler


async def find_coospo_hw706(timeout=10):
    devices = await BleakScanner.discover(timeout=timeout)

    for d in devices:
        if d.name and "HW706" in d.name:
            return d

    return None


async def monitor_heart_rate():
    global device_name, device_address

    while True:

        dev = await find_coospo_hw706(timeout=10)

        if dev is None:
            print("[hr] HW706 not found. Retrying in 5s...")
            await asyncio.sleep(5)
            continue

        device_name = dev.name
        device_address = dev.address

        await asyncio.sleep(1.5)

        try:
            print(f"[hr] Connecting to {device_name} ({device_address})...")

            async with BleakClient(dev, timeout=15) as client:

                print("[hr] Connected. Subscribing to HR notifications...")

                await client.start_notify(
                    HR_CHARACTERISTIC_UUID,
                    make_notify_handler()
                )

                while True:
                    await asyncio.sleep(1)

        except Exception as e:
            print(f"[hr] Connection error: {e}")

        print("[hr] Disconnected. Reconnecting in 3s...\n")
        await asyncio.sleep(3)


if __name__ == "__main__":
    try:
        asyncio.run(monitor_heart_rate())
    except KeyboardInterrupt:
        print("\n[hr] Stopped by user.")