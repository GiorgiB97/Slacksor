import asyncio
from bleak import BleakScanner, BleakClient

async def main():
    print("Looking for E01...")
    device = await BleakScanner.find_device_by_name(
        "E01",
        timeout=20
    )

    if device is None:
        print("E01 not found. Press Reset and try again.")
        return

    print(f"Found: {device.name} ({device.address})")

    async with BleakClient(device, timeout=20) as client:
        print("\nConnected:", client.is_connected)

        for service in client.services:
            print(f"\nSERVICE: {service.uuid}")

            for char in service.characteristics:
                print(f"  CHARACTERISTIC: {char.uuid}")
                print(f"    Properties: {', '.join(char.properties)}")

                for descriptor in char.descriptors:
                    print(f"    Descriptor: {descriptor.uuid}")

asyncio.run(main())
