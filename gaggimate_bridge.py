#!/usr/bin/env python3

import asyncio
import logging
import os

import paho.mqtt.client as mqtt
import websockets


GAGGIMATE_HOST = os.environ["GAGGIMATE_HOST"]
GAGGIMATE_PORT = os.getenv("GAGGIMATE_PORT", "80")

MQTT_HOST = os.environ["MQTT_HOST"]
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_USERNAME = os.getenv("MQTT_USERNAME")
MQTT_PASSWORD = os.getenv("MQTT_PASSWORD")
MQTT_TOPIC = os.getenv("MQTT_TOPIC", "gaggimate/gaggia/ws")

WS_URL = f"ws://{GAGGIMATE_HOST}:{GAGGIMATE_PORT}/ws"

WS_RETRY_DELAY = 1
MQTT_RETRY_DELAY = 1


logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(message)s",
)

logger = logging.getLogger("gaggimate-bridge")


class MqttPublisher:
    def __init__(self) -> None:
        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2
        )

        if MQTT_USERNAME:
            self.client.username_pw_set(
                MQTT_USERNAME,
                MQTT_PASSWORD,
            )

        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect

        self.client.reconnect_delay_set(
            min_delay=MQTT_RETRY_DELAY,
            max_delay=MQTT_RETRY_DELAY,
        )

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata,
        flags,
        reason_code,
        properties,
    ) -> None:
        if reason_code.is_failure:
            logger.warning(
                "MQTT connection failed: %s",
                reason_code,
            )
            return

        logger.info(
            "Connected to MQTT broker %s:%s",
            MQTT_HOST,
            MQTT_PORT,
        )

    def _on_disconnect(
        self,
        client: mqtt.Client,
        userdata,
        disconnect_flags,
        reason_code,
        properties,
    ) -> None:
        logger.warning(
            "Disconnected from MQTT broker: %s",
            reason_code,
        )

    def start(self) -> None:
        logger.info(
            "Connecting to MQTT broker %s:%s",
            MQTT_HOST,
            MQTT_PORT,
        )

        self.client.connect_async(
            MQTT_HOST,
            MQTT_PORT,
            keepalive=60,
        )

        self.client.loop_start()

    def publish(self, message: str) -> None:
        if not self.client.is_connected():
            return

        result = self.client.publish(
            MQTT_TOPIC,
            payload=message,
            qos=0,
            retain=False,
        )

        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            logger.warning(
                "MQTT publish failed: %s",
                mqtt.error_string(result.rc),
            )

    def stop(self) -> None:
        self.client.loop_stop()
        self.client.disconnect()


async def websocket_loop(
    mqtt_publisher: MqttPublisher,
) -> None:
    while True:
        try:
            logger.info(
                "Connecting to GaggiMate WebSocket %s",
                WS_URL,
            )

            async with websockets.connect(
                WS_URL,
                ping_interval=20,
                ping_timeout=20,
            ) as websocket:
                logger.info(
                    "Connected to GaggiMate WebSocket",
                )

                async for message in websocket:
                    mqtt_publisher.publish(message)

        except Exception as exc:
            logger.warning(
                "WebSocket connection lost: %s",
                exc,
            )

        logger.info(
            "Retrying WebSocket connection in %s second",
            WS_RETRY_DELAY,
        )

        await asyncio.sleep(WS_RETRY_DELAY)


async def main() -> None:
    mqtt_publisher = MqttPublisher()
    mqtt_publisher.start()

    try:
        await websocket_loop(mqtt_publisher)
    finally:
        mqtt_publisher.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Stopping")
