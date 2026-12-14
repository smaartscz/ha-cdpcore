from __future__ import annotations

from datetime import datetime, timezone

from homeassistant.components.media_player import (
    BrowseMedia,
    MediaClass,
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import CDPcoreCoordinator, build_device_info
from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: CDPcoreCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([CDPcoreMediaPlayer(coordinator, entry)])


_BASE_FEATURES = (
    MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.NEXT_TRACK
    | MediaPlayerEntityFeature.PREVIOUS_TRACK
    | MediaPlayerEntityFeature.BROWSE_MEDIA
    | MediaPlayerEntityFeature.PLAY_MEDIA
)

VOLUME_STEP = 5


class CDPcoreMediaPlayer(CoordinatorEntity[CDPcoreCoordinator], MediaPlayerEntity):
    _attr_has_entity_name = True
    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.RECEIVER
    _attr_media_content_type = MediaType.MUSIC

    def __init__(self, coordinator: CDPcoreCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_player"
        self._attr_device_info = build_device_info(coordinator, entry)
        self._last_elapsed: int | None = None
        self._last_updated: datetime | None = None

    @property
    def _data(self) -> dict:
        return self.coordinator.data or {}

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        features = _BASE_FEATURES
        if not self.coordinator.volume_control:
            return features
        if "muted" in self._data:
            features |= MediaPlayerEntityFeature.VOLUME_MUTE
        if self._data.get("volume") is not None:
            features |= (
                MediaPlayerEntityFeature.VOLUME_SET
                | MediaPlayerEntityFeature.VOLUME_STEP
            )
        return features

    @property
    def volume_level(self) -> float | None:
        if not self.coordinator.volume_control:
            return None
        volume = self._data.get("volume")
        if volume is None:
            return None
        return round(volume / 100.0, 2)

    @property
    def is_volume_muted(self) -> bool | None:
        if not self.coordinator.volume_control:
            return None
        return bool(self._data.get("muted", False))

    @property
    def state(self) -> MediaPlayerState:
        raw = self._data.get("state", "idle")
        if raw == "playing":
            return MediaPlayerState.PLAYING
        if raw == "paused":
            return MediaPlayerState.PAUSED
        if raw == "loaded":
            return MediaPlayerState.IDLE
        return MediaPlayerState.OFF

    @property
    def media_title(self) -> str | None:
        return self._data.get("track_title")

    @property
    def media_artist(self) -> str | None:
        return self._data.get("artist")

    @property
    def media_album_name(self) -> str | None:
        return self._data.get("album")

    @property
    def media_track(self) -> int | None:
        track = self._data.get("track_number")
        return track if track and track > 0 else None

    @property
    def media_duration(self) -> int | None:
        dur = self._data.get("duration")
        return int(dur) if dur else None

    @property
    def media_position(self) -> int | None:
        elapsed = self._data.get("elapsed")
        if elapsed is None:
            return None
        elapsed_int = int(elapsed)
        if elapsed_int != self._last_elapsed or self._last_updated is None:
            self._last_elapsed = elapsed_int
            self._last_updated = datetime.now(timezone.utc)
        return elapsed_int

    @property
    def media_position_updated_at(self) -> datetime | None:
        return self._last_updated

    @property
    def media_image_url(self) -> str | None:
        disc_id = self._data.get("disc_id")
        if not disc_id or not self._data.get("cover_url"):
            return None
        return f"{self.coordinator.base_url}/cover?disc={disc_id}"

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "disc_id": self._data.get("disc_id"),
            "tracks_total": self._data.get("tracks_total"),
            "alsa_device": self._data.get("alsa_device"),
            "audio_state": self._data.get("audio_state"),
            "read_errors": self._data.get("read_errors"),
            "c2_frames": self._data.get("c2_frames"),
            "read_mode": self._data.get("read_mode"),
            "raw_state": self._data.get("state"),
        }

    async def async_media_play(self) -> None:
        await self.coordinator.async_command("/play")

    async def async_media_pause(self) -> None:
        await self.coordinator.async_command("/pause")

    async def async_media_stop(self) -> None:
        await self.coordinator.async_command("/stop")

    async def async_media_next_track(self) -> None:
        await self.coordinator.async_command("/next")

    async def async_media_previous_track(self) -> None:
        await self.coordinator.async_command("/prev")

    async def async_set_volume_level(self, volume: float) -> None:
        if not self.coordinator.volume_control:
            return
        target = max(0, min(100, round(volume * 100)))
        await self.coordinator.async_set_volume(target)
        self.async_write_ha_state()

    async def async_mute_volume(self, mute: bool) -> None:
        if not self.coordinator.volume_control:
            return
        await self.coordinator.async_set_mute(mute)
        self.async_write_ha_state()

    async def async_volume_up(self) -> None:
        if not self.coordinator.volume_control:
            return
        current = self._data.get("volume")
        if current is None:
            return
        await self.coordinator.async_set_volume(min(100, int(current) + VOLUME_STEP))
        self.async_write_ha_state()

    async def async_volume_down(self) -> None:
        if not self.coordinator.volume_control:
            return
        current = self._data.get("volume")
        if current is None:
            return
        await self.coordinator.async_set_volume(max(0, int(current) - VOLUME_STEP))
        self.async_write_ha_state()

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs
    ) -> None:
        """Spustí celé CD (cd_root) nebo konkrétní skladbu podle jejího čísla."""
        if media_id == "cd_root":
            await self.coordinator.async_command("/play")
            return

        track_num = int(media_id)
        await self.coordinator.async_command(f"/play/{track_num}")

    async def async_browse_media(
        self,
        media_content_type: MediaType | str | None = None,
        media_content_id: str | None = None,
    ) -> BrowseMedia:
        """Zobrazí tracklist vloženého CD v Media Browseru Home Assistanta."""
        album = self._data.get("album") or "Audio CD"
        artist = self._data.get("artist")
        root_title = f"{artist} – {album}" if artist else album

        tracks = await self.coordinator.async_get_tracks()
        children: list[BrowseMedia] = []

        for t in tracks:
            num = t["number"]
            title = t.get("title") or f"Track {num}"
            dur = int(t.get("duration") or 0)
            dur_str = f" ({dur // 60}:{dur % 60:02d})" if dur > 0 else ""

            children.append(
                BrowseMedia(
                    media_class=MediaClass.TRACK,
                    media_content_id=str(num),
                    media_content_type=MediaType.MUSIC,
                    title=f"{num:02d}. {title}{dur_str}",
                    can_play=True,
                    can_expand=False,
                    thumbnail=self.media_image_url,
                )
            )

        return BrowseMedia(
            media_class=MediaClass.ALBUM,
            media_content_id="cd_root",
            media_content_type=MediaType.ALBUM,
            title=root_title,
            can_play=True,
            can_expand=True,
            thumbnail=self.media_image_url,
            children=children,
        )